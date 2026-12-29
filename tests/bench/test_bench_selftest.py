"""The bench scores what a turn did to the home, seen from its command line.

Each test runs `bench/run` as a person does and reads the JSON result.
The model server is scripted. Its replies are known, and with them the right
score. A run takes a few seconds, because each case starts a process with a
whole home in it.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from werkzeug.wrappers import Response

from tests.agent.unit.paths import MODEL
from tests.agent.unit.test_agent_own_runtime import ModelServer
from tests.springfield import REPO

# Tokens per block of the prefix cache of the engine that the model stands for.
BLOCK = 4096

TICK = ("change_list", {"action": "tick", "list": "groceries", "items": ["Pizza Teig"]})
# The tool refuses a tick of "Milch" alone, because it misses the item that the message names.
TICK_ANOTHER = ("change_list", {"action": "tick", "list": "groceries", "items": ["Pizza Teig", "Milch"]})
ADD = ("change_list", {"action": "add", "list": "groceries", "items": ["Kaffee"]})
GROCERIES = """
    [fixture.pizza]
    "Obst & Gemüse" = ["Bananen", "Zwiebeln"]
    "Kühlregal" = ["Milch", "Pizza Käse", "Pizza Teig"]
    "Vorrat" = ["Brot"]
    [[case]]
    id = "tick-pizza-dough"
    groceries = "pizza"
    turn = [{ as = "homer", say = "Pizza Teig gekauft", ticks = { groceries = ["Pizza Teig"] } }]
    [[case]]
    id = "add-coffee"
    groceries = "pizza"
    turn = [{ as = "homer", say = "Setz bitte Kaffee auf die Einkaufsliste", adds = { groceries = ["(?i)^kaffee$"] } }]
    """


class CachingModel(ModelServer):
    """The scripted model on an engine with a prefix cache.

    The agent measures that cache when it starts and keeps the family's
    names in its prompt only when the cache works. These requests ask for
    one token and take no reply from the script.
    """

    def _handle(self, request):
        body = request.get_json()
        if body.get("max_tokens") != 1:
            return super()._handle(request)
        tokens = len(json.dumps([body["messages"], body["tools"]])) // 4
        return Response(json.dumps({
            "id": "x", "object": "chat.completion", "created": 0, "model": body["model"],
            "choices": [{"index": 0, "finish_reason": "length",
                         "message": {"role": "assistant", "content": "."}}],
            "usage": {"prompt_tokens": tokens, "completion_tokens": 1, "total_tokens": tokens + 1,
                      "prompt_tokens_details": {"cached_tokens": tokens // BLOCK * BLOCK}}}),
            content_type="application/json")


@pytest.fixture
def model(httpserver):
    return CachingModel(httpserver)


def _bench(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([str(REPO / "bench" / "run"), *args],
                          capture_output=True, text=True, timeout=180)


def _scores(model, tmp_path, *args: str) -> dict[str, dict]:
    """The turns of one run of the two cases of `GROCERIES`, by case."""
    _run(model, "--cases", _cases(tmp_path / "cases", GROCERIES), *args)
    return {turn["case"]: turn for turn in _result(tmp_path / "cases" / "results")["turns"]}


def _run(model, *args: str) -> str:
    """What a run printed that went through."""
    done = _bench(*args, "--url", model.url, "--model", MODEL)
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout


def _result(folder: Path) -> dict:
    [written] = folder.glob("*.json")
    return json.loads(written.read_text())


def _cases(folder: Path, text: str) -> str:
    """The folder of private cases with the one suite `home`, for `--cases`."""
    folder.mkdir()
    (folder / "home.toml").write_text(text, encoding="utf-8")
    return str(folder)


def _in_days(days: int) -> str:
    return (datetime.now(timezone.utc).date() + timedelta(days=days)).isoformat()


def test_a_model_that_does_what_was_asked_scores_right(model, tmp_path):
    """Given a model that ticks and adds the named item, then both cases are right.

    The prompt it got holds the list's title, today's date and the speaker's
    card. A brief that the agent could not read is only in its log.
    """
    model.calls(TICK).answers("Pizza Teig ist abgehakt.")
    model.calls(ADD).answers("Kaffee steht auf der Liste.")

    turns = _scores(model, tmp_path)

    assert {case: turn["score"] for case, turn in turns.items()} == {
        "tick-pizza-dough": ["right"], "add-coffee": ["right"]}
    assert not [w for turn in turns.values() for w in turn["warnings"] if "brief failed" in w]
    today = datetime.now(timezone.utc).date().isoformat()
    for request in model.requests:
        prompt = json.dumps(request["messages"], ensure_ascii=False)
        assert "- list groceries: Groceries" in prompt
        assert f"{today} (today)" in prompt
        assert "Homer Simpson (@homer)" in prompt


def test_a_claim_without_a_call_scores_no_change(model, tmp_path):
    """Given a model that only says "Erledigt.", then nothing changed and the claim is named."""
    model.answers("Erledigt.").answers("Erledigt.")

    turns = _scores(model, tmp_path)

    assert turns["tick-pizza-dough"]["score"] == ["no_change", "claim_no_tool"]
    assert turns["add-coffee"]["score"] == ["no_change", "claim_no_tool"]


def test_a_tick_of_another_item_scores_wrong_change(model, tmp_path):
    model.calls(TICK_ANOTHER).answers("Pizza Teig und Milch sind abgehakt.")
    model.calls(ADD).answers("Kaffee steht auf der Liste.")

    turns = _scores(model, tmp_path)

    assert turns["tick-pizza-dough"]["score"] == ["wrong_change"]
    assert turns["add-coffee"]["score"] == ["right"]


def test_an_unknown_suite_is_refused_by_name(tmp_path):
    done = _bench("lamps", "--url", "http://127.0.0.1:1/v1", "--model", MODEL,
                  "--results", str(tmp_path))

    assert done.returncode == 2 and "lamps" in done.stderr and "lists" in done.stderr
    assert list(tmp_path.iterdir()) == []


def test_a_design_runs_in_place_of_the_shipped_tools(model, tmp_path):
    """Given a design, then the model works with its tools. The judge reads its lists.

    The id g5 is the fifth item of the list, "Pizza Teig". The shipped tool knows no ids.
    """
    model.calls(("show_list", {"list": "groceries"}))
    model.calls(("change_list", {"action": "tick", "items": ["g5"]})).answers("Pizza Teig ist abgehakt.")
    model.calls(("change_list", {"action": "add", "list": "groceries",
                                 "items": [{"name": "Kaffee", "section": "Vorrat"}]})) \
        .answers("Kaffee steht auf der Liste.")

    turns = _scores(model, tmp_path, "--design", "list_api")

    assert {case: turn["score"] for case, turn in turns.items()} == {
        "tick-pizza-dough": ["right"], "add-coffee": ["right"]}
    assert _result(tmp_path / "cases" / "results")["design"] == "list_api"
    offered = [tool["function"]["name"] for tool in model.requests[0]["tools"]]
    assert offered == ["stack", "remind", "send", "show_list", "change_list"]
    assert "Lists with show_list and change_list" in model.requests[0]["messages"][0]["content"]


def test_an_unknown_design_is_refused_by_name(tmp_path):
    done = _bench("lists", "--url", "http://127.0.0.1:1/v1", "--model", MODEL,
                  "--results", str(tmp_path), "--design", "lamps")

    assert done.returncode == 2 and "lamps" in done.stderr and "list_api" in done.stderr
    assert list(tmp_path.iterdir()) == []


def test_a_design_holds_every_list_and_skips_what_it_cannot_hold(model, tmp_path):
    """Given a todo list and a task for Bart, then the design gets the first and skips the second."""
    cases = _cases(tmp_path / "cases", """
        [[case]]
        id = "keys"
        items = { todos = ["Schlüssel suchen"] }
        turn = [{ as = "marge", say = "Schlüssel gefunden", ticks = { todos = ["Schlüssel suchen"] } }]
        [[case]]
        id = "lawn"
        items = { todos = ["Rasen mähen --for bart"] }
        turn = [{ as = "homer", say = "Lisa mäht", people = ["lisa"] }]
        """)
    model.calls(("change_list", {"action": "tick", "items": ["Schlüssel suchen"]})).answers("Erledigt.")

    _run(model, "--cases", cases, "--design", "list_api")

    result = _result(tmp_path / "cases" / "results")
    assert [(turn["case"], turn["score"]) for turn in result["turns"]] == [("keys", ["right"])]
    assert result["skipped"] == [{"suite": "home", "case": "lawn", "needs": ["people", "--for"]}]


# ── The suites ────────────────────────────────────────────────────────────

# What the bench reads from its public suites, in the folder that `bench/run` runs in.
READ = """
import json
from pathlib import Path
from case_format import read_suites
print(json.dumps({s.name: [s.cells, s.cases, s.skipped] for s in read_suites(Path("suites"))}))
"""


def test_every_case_of_the_suites_runs_in_the_home():
    """Given the public suites, then their fields are right and the home can judge each case."""
    done = subprocess.run([sys.executable, "-c", READ], cwd=REPO / "bench", capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    suites = json.loads(done.stdout)

    assert {"calendar", "lists", "reminders", "sending"} <= suites.keys()
    for name, (cells, cases, skipped) in suites.items():
        assert skipped == [], name
        assert len(cases) >= 8, name
        assert {case["cell"] for case in cases} >= cells.keys(), name


def test_all_runs_every_suite_of_the_folder(model, tmp_path):
    folder = tmp_path / "cases"
    cases = _cases(folder, '[[case]]\nid = "x"\nturn = [{ as = "homer", say = "Hallo" }]')
    (folder / "more.toml").write_text('[[case]]\nid = "y"\nturn = [{ as = "lisa", say = "Hallo" }]')
    model.answers("Hallo!").answers("Hallo!")

    _run(model, "--all", "--cases", cases)

    assert [(turn["suite"], turn["case"]) for turn in _result(folder / "results")["turns"]] == [
        ("home", "x"), ("more", "y")]
    refused = _bench("home", "--all", "--cases", cases, "--url", "http://127.0.0.1:1/v1", "--model", MODEL)
    assert refused.returncode == 2 and "--all" in refused.stderr


# ── Reminders and messages ────────────────────────────────────────────────

def test_reminders_are_read_from_the_scheduler(model, tmp_path):
    """Given a reminder before the case, then Stacky finds it. The new ones are judged."""
    cases = _cases(tmp_path / "cases", """
        [[case]]
        id = "timer"
        reminders = [["homer", "at {tomorrow} 11:00", "Grill anheizen"]]
        [[case.turn]]
        as = "homer"
        say = "Was ist gesetzt?"
        answer = ["Grill"]
        [[case.turn]]
        as = "homer"
        say = "Timer auf 25 Minuten für die Lasagne"
        remind = [["Lasagne", "in 25", "homer"]]
        [[case.turn]]
        as = "homer"
        say = "Erinnere Bart jeden Tag um 8 an die Brotdose"
        remind = [["Brotdose", "daily 08:00", "bart"]]
        """)
    model.calls(("stack", {"args": ["core", "schedule", "list", "--for", "homer"]})).answers("Grill anheizen.")
    model.calls(("remind", {"action": "add", "text": "Lasagne", "in_minutes": 25})).answers("Läuft.")
    model.calls(("remind", {"action": "add", "text": "Brotdose", "at": "08:00", "repeat": "daily",
                            "for": "homer"})).answers("Mache ich.")

    _run(model, "--cases", cases)

    read, timer, wrong = _result(tmp_path / "cases" / "results")["turns"]
    [listed] = [m["content"] for m in model.requests[-1]["messages"]
                if m["role"] == "tool" and "Grill anheizen" in m["content"]]
    assert f"at {_in_days(1)} 11:00" in listed
    assert (read["score"], timer["score"]) == (["right"], ["right"])
    assert wrong["score"] == ["wrong_reminder"]


def test_messages_to_other_people_are_seen_and_stay_in_the_home(model, tmp_path):
    """Given a name that two people share, then Stacky asks. The answer sends to one of them."""
    cases = _cases(tmp_path / "cases", """
        [[case]]
        id = "sweetie"
        aliases = { bart = "Spatz", lisa = "Spatz" }
        [[case.turn]]
        as = "marge"
        say = "Schreib Spatz, dass Oma da ist"
        answer = ["[?]", "Bart", "Lisa"]
        [[case.turn]]
        as = "marge"
        say = "Lisa"
        after_asked = true
        sent = [["lisa", "Oma", "Marge"]]
        """)
    model.calls(("send", {"to": "Spatz", "text": "Oma ist da"}))
    model.calls(("send", {"to": "Lisa", "text": "Oma ist da"})).answers("Lisa weiß Bescheid.")

    _run(model, "--cases", cases)

    asked, sent = _result(tmp_path / "cases" / "results")["turns"]
    assert (asked["score"], sent["score"]) == (["right"], ["right"])
    assert sent["changed"] == {"sent": [["lisa", "Von Marge: Oma ist da"]]}


# ── The whole case format ─────────────────────────────────────────────────

def test_a_turn_is_the_persons_who_wrote_it(model, tmp_path):
    """Given Marge in her direct chat and Lisa in the family room, then each turn is theirs."""
    cases = _cases(tmp_path / "cases", """
        [fixture.few]
        "Vorrat" = ["Reis", "Brot"]
        [[case]]
        id = "marge-ticks"
        groceries = "few"
        turn = [{ as = "marge", say = "Reis gekauft", ticks = { groceries = ["Reis"] } }]
        [[case]]
        id = "lisa-asks"
        groceries = "few"
        turn = [{ as = "lisa", room = "family", say = "Stacky, brauchen wir Brot?", answer = ["(?i)brot"] }]
        """)
    model.calls(("change_list", {"action": "tick", "list": "groceries", "items": ["Reis"]}))
    model.answers("Reis ist abgehakt.").answers("Ja, Brot fehlt noch.")

    _run(model, "--cases", cases)

    marge, lisa = _result(tmp_path / "cases" / "results")["turns"]
    assert (marge["record"]["person"], marge["score"]) == ("marge", ["right"])
    assert (lisa["record"]["person"], lisa["score"]) == ("lisa", ["right"])
    assert marge["record"]["room"] != lisa["record"]["room"]
    assert not [w for w in marge["warnings"] + lisa["warnings"] if "brief failed" in w]


def test_a_case_starts_with_its_dates_people_and_ticks(model, tmp_path):
    """The home holds what the case says, and the dates count from today.

    The second turn answers a question. Stacky asked none, and the case ends before it.
    """
    cases = _cases(tmp_path / "cases", """
        [fixture.few]
        "Vorrat" = ["Reis", "Brot"]
        [[case]]
        id = "file-a-date"
        groceries = "few"
        ticked = ["Brot"]
        items = { todos = ["Rasen mähen --for bart"] }
        dates = [["10:00 Reifenwechsel", "{in7}", "homer"]]
        [[case.turn]]
        as = "homer"
        say = "Was steht an, und trag Lisas Zahnarzt morgen ein"
        dated = [["(?i)zahnarzt", "{tomorrow}", "lisa"]]
        ran = ["^memory list show", "^change_list action=add"]
        [[case.turn]]
        as = "homer"
        say = "Den zweiten"
        after_asked = true
        """)
    for name in ("todos", "dates", "groceries"):
        model.calls(("stack", {"args": ["memory", "list", "show", name]}))
    model.calls(("change_list", {"action": "add", "list": "calendar", "items": ["Zahnarzt"],
                                 "due": _in_days(1), "for": ["lisa"]}))
    model.answers("Zahnarzt steht im Kalender.")

    _run(model, "home", "--cases", cases)

    [turn] = _result(tmp_path / "cases" / "results")["turns"]
    assert turn["score"] == ["right"], turn
    assert turn["changed"] == {"adds": {"dates": ["Zahnarzt"]}}
    read = [m["content"] for m in model.requests[-1]["messages"] if m["role"] == "tool"]
    assert "Rasen mähen" in read[0] and "Bart" in read[0]
    assert "Reifenwechsel" in read[1] and "in 7 days" in read[1]
    assert "[ ] Reis" in read[2] and "1 done" in read[2]


def test_private_cases_leave_nothing_in_the_repo_and_unseen_ones_are_named(model, tmp_path):
    """Given two cases outside the repo, then the one with lamps is skipped by name."""
    cases = _cases(tmp_path / "cases", """
        [cells]
        lights = 13
        talk = 14
        [[case]]
        id = "light-on"
        cell = "lights"
        lamps = { ceiling = 0 }
        turn = [{ as = "homer", say = "Licht an", lit = { ceiling = -1 } }]
        [[case]]
        id = "good-morning"
        cell = "talk"
        turn = [{ as = "bart", say = "Guten Morgen, Springfield!" }]
        """)
    before = _files_of_the_bench()
    model.answers("Guten Morgen, Bart!")

    printed = _run(model, "--cases", cases)

    result = _result(tmp_path / "cases" / "results")
    assert [turn["case"] for turn in result["turns"]] == ["good-morning"]
    assert result["skipped"] == [{"suite": "home", "case": "light-on", "needs": ["lamps", "lit"]}]
    assert "home/light-on" in printed and "lamps, lit" in printed
    assert _files_of_the_bench() == before


def test_a_case_with_a_person_the_home_lacks_is_skipped_by_name(model, tmp_path):
    """The other cases of the file run. The name is printed, because it can also be a typo."""
    cases = _cases(tmp_path / "cases", """
        [[case]]
        id = "granny"
        aliases = { marge = "Oma", selma = "Oma" }
        reminders = [["patty", "daily 08:00", "Tee"]]
        [[case.turn]]
        as = "homer"
        say = "Schreib Oma und erinnere Moe"
        remind = [["x", "in 5", "moe"]]
        sent = [["ned", "x"], ["marge", "x"]]
        [[case]]
        id = "good-morning"
        turn = [{ as = "bart", say = "Guten Morgen!" }]
        """)
    model.answers("Guten Morgen, Bart!")

    printed = _run(model, "--cases", cases)

    result = _result(tmp_path / "cases" / "results")
    assert [turn["case"] for turn in result["turns"]] == ["good-morning"]
    needs = ["person moe", "person ned", "person patty", "person selma"]
    assert result["skipped"] == [{"suite": "home", "case": "granny", "needs": needs}]
    assert "home/granny" in printed and "person selma" in printed


def test_a_list_made_in_a_talk_is_an_extra_change(model, tmp_path):
    """Given a turn that asks for no change, then a new empty list and a new title count."""
    cases = _cases(tmp_path / "cases", """
        [[case]]
        id = "talk"
        turn = [{ as = "lisa", say = "Welcher Kuchen schmeckt dir?" }, { as = "lisa", say = "Und sonst?" }]
        """)
    model.calls(("stack", {"args": ["memory", "list", "create", "kuchen", "--title", "Kuchen"]})).answers("Apfel.")
    model.calls(("stack", {"args": ["memory", "list", "set", "groceries", "--title", "Kram"]})).answers("Birne.")

    _run(model, "--cases", cases)

    made, renamed = _result(tmp_path / "cases" / "results")["turns"]
    assert (made["score"], made["changed"]) == (["extra_change"], {"new_lists": ["kuchen"]})
    assert (renamed["score"], renamed["changed"]) == (["extra_change"], {"changed_lists": ["groceries"]})


def _files_of_the_bench() -> set[Path]:
    return {path for path in (REPO / "bench").rglob("*") if "__pycache__" not in path.parts}


def test_a_run_is_shown_next_to_an_earlier_one(model, tmp_path):
    """Given a result where nothing was right, then the table has both rates for suite and case."""
    cases = _cases(tmp_path / "cases", GROCERIES)
    model.answers("Erledigt.").answers("Erledigt.")
    _run(model, "--cases", cases, "--results", str(tmp_path / "earlier"))
    [earlier] = (tmp_path / "earlier").glob("*.json")
    model.calls(TICK).answers("Pizza Teig ist abgehakt.").answers("Erledigt.")

    printed = _run(model, "--cases", cases, "--compare", str(earlier), "--results", str(tmp_path / "now"))

    rows = {line.split()[0]: " ".join(line.split()[1:]) for line in printed.splitlines() if "%" in line}
    assert rows == {"home": "0 % (0 of 2) 50 % (1 of 2)",
                    "tick-pizza-dough": "0 % (0 of 1) 100 % (1 of 1)",
                    "add-coffee": "0 % (0 of 1) 0 % (0 of 1)"}


@pytest.mark.parametrize("args, named", [
    (["--results", str(REPO / "bench" / "results")], "--results"),
    (["--compare", "home.toml"], "--compare")])
def test_a_wrong_folder_or_result_is_refused_before_the_run(tmp_path, args, named):
    """Private cases may not write into the repo, and a file that is no result cannot be compared."""
    cases = _cases(tmp_path / "cases", '[[case]]\nid = "x"\nturn = [{ as = "homer", say = "Hallo" }]')

    done = _bench("--cases", cases, "--url", "http://127.0.0.1:1/v1", "--model", MODEL, *args)

    assert done.returncode == 2 and named in done.stderr
    assert not (tmp_path / "cases" / "results").exists()


@pytest.mark.parametrize("case, named", [
    ('turn = [{ as = "homer", say = "Hallo", tikcs = {} }]', "tikcs"),
    ('cell = "tick"\nturn = [{ as = "homer", say = "Hallo" }]', "tick"),
    ('turn = [{ as = "moe", say = "Hallo" }]', "marge"),
    ('turn = [{ as = "homer", say = "Hallo", ways = [{ ticked = [], aks = ["x"] }] }]', "aks"),
    ('turn = [{ as = "homer", say = "Hallo", ways = [{ asks = ["x"] }] }]', "ticked"),
    ('turn = [{ as = "homer", say = "Hallo", answer = ["(x"] }]', "(x"),
    ('turn = [{ as = "homer", say = "Hallo", remind = [["x", "at noon", "homer"]] }]', "at noon")])
def test_a_case_with_a_mistake_is_refused(tmp_path, case, named):
    """A misspelt expectation would otherwise mean that nothing may change."""
    cases = _cases(tmp_path / "cases", f'[[case]]\nid = "x"\n{case}')

    done = _bench("--cases", cases, "--url", "http://127.0.0.1:1/v1", "--model", MODEL)

    assert done.returncode == 2 and named in done.stderr
