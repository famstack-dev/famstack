"""`stack memory list show`: what it prints and answers, the history of a list, and whose lists it reads.

Each command runs as `./stack` runs it (`Stack.run_cli_command`), through core's door to the curator's
lists API. The first half pins the output line by line, because the agent's rules and a text room
read these lines. The second half is the history, with the files of the archive.
"""

from __future__ import annotations

import asyncio
import json
import urllib.error

import pytest

from stacklets.memory.bot.cli import lists as nightly
from tests.loopback import a_closed_port
from tests.memory.unit.instance import TOKEN, curator_serving, fetch, git, running_memory

TODAY = "2027-01-01"


def _page(slug: str, title: str, body: str, *fields: str) -> str:
    return "\n".join(["---", "type: list", f"card_id: list-{slug}", f"title: {title}", *fields, "---", "", body])


GROCERIES = _page("groceries", "Groceries", """\
- [ ] Rice
- [x] Bread ✅ 2026-12-31
- [ ] Ice cream [Marge](../people/marge.md) 📅 2027-01-03

## Fridge

- [x] Butter
- [ ] Milk [the recipe](../recipes/pancakes.md)

## Fruit

- [ ] Apples

## Fridge

- [ ] Cheese
""", "description: What we need", "topics:", "  - shopping", "sections:", "  - Fruit", "  - Fridge")

LISTS = {
    "family/lists/groceries.md": GROCERIES,
    "family/lists/packing.md": _page("packing", "Packing list",
                                     "- [x] Tent ✅ 2026-07-02\n- [x] Map\n- [ ] Socks\n", "kind: checklist"),
    "family/lists/fridge.md": _page("fridge", "Kühlschrank-Liste", "- [ ] Eggs\n"),
    "family/lists/changes.md": _page("changes", "What we change", "- [ ] Curtains\n"),
    "family/lists/dates.md": _page("dates", "Dates", "- [ ] Theater 📅 2027-01-02\n- [ ] Dentist 📅 2027-01-20\n",
                                   "kind: calendar"),
    "family/lists/broken.md": "---\ntype: list\n---\n\n- [ ] No title\n",
    "family/lists/chores.md": _page("chores", "Chores", """\
- [ ] Dishes
- [ ] 
- [ ] [Marge](../people/marge.md)
- [x] 
- [x] ✅ 2026-12-31
"""),
    "marge/lists/gifts.md": _page("gifts", "Gifts", "- [ ] Bowling ball\n"),
    "family/lists/gifts.md": _page("gifts", "Gifts for school", "- [ ] Pencils\n"),
    "marge/lists/diary.md": _page("diary", "Secret plans", "- [ ] Donuts\n"),
}
ARCHIVES = {
    "family/lists/archive/groceries/2026-11.md": _page("groceries-2026-11", "Groceries, 2026-11",
                                                       "- [x] Turkey ✅ 2026-11-26\n", "kind: archive"),
    "family/lists/archive/groceries/2026-12.md": _page(
        "groceries-2026-12", "Groceries, 2026-12", """\
- [x] Beer ✅ 2026-12-18
- [x] Coffee ✅ 2026-12-19

## Fridge

- [x] Yogurt [Bart](../../../people/bart.md) ✅ 2026-12-29
""", "kind: archive"),
    "family/lists/archive/gifts/2026-12.md": _page("gifts-2026-12", "Gifts for school, 2026-12",
                                                   "- [x] Ruler ✅ 2026-12-30\n", "kind: archive"),
    "marge/lists/archive/gifts/2026-12.md": _page("gifts-2026-12", "Gifts, 2026-12",
                                                  "- [x] Saxophone ✅ 2026-12-30\n", "kind: archive"),
}


@pytest.fixture
def memory(tmp_path, monkeypatch):
    monkeypatch.setenv("STACK_TODAY", TODAY)
    with running_memory(tmp_path, {**LISTS, **ARCHIVES}) as running:
        yield running


@pytest.fixture
def show(memory):
    """`stack memory list show <words>`: what it printed with its error, and its answer."""
    def _go(*words: str, audience: str | None = None) -> tuple[list[str], dict]:
        homer = memory.person("homer")
        answer = homer.runs("memory", "list", ["show", *words, *(["--audience", audience] if audience is not None else [])])
        return homer.told.splitlines(), answer
    return _go


NAMES = "changes, chores, dates, fridge, gifts, groceries, packing"

# ── What it prints ────────────────────────────────────────────────────────

SHOWN = {
    "the open items, in the order of the file": (("groceries",), [
        "Groceries (family/lists/groceries.md): 5 open, 2 done",
        "- [ ] Rice", "- [ ] Ice cream  (Marge, due 2027-01-03)",
        "## Fridge", "- [ ] Milk", "## Fruit", "- [ ] Apples", "## Fridge", "- [ ] Cheese"]),
    "the ticked ones too": (("groceries", "--all"), [
        "Groceries (family/lists/groceries.md): 5 open, 2 done",
        "- [ ] Rice", "- [x] Bread  (ticked 2026-12-31)", "- [ ] Ice cream  (Marge, due 2027-01-03)",
        "## Fridge", "- [x] Butter", "- [ ] Milk", "## Fruit", "- [ ] Apples", "## Fridge", "- [ ] Cheese"]),
    "a checklist keeps old ticks": (("packing", "--all"), [
        "Packing list (family/lists/packing.md): 1 open, 2 done",
        "- [x] Tent  (ticked 2026-07-02)", "- [x] Map", "- [ ] Socks"]),
    "a list by its title": (("Kühlschrank",), [
        "Kühlschrank-Liste (family/lists/fridge.md): 1 open, 0 done", "- [ ] Eggs"]),
    "checkboxes without words": (("chores",), [
        "Chores (family/lists/chores.md): 3 open, 2 done", "- [ ] Dishes", "- [ ] ", "- [ ]   (Marge)"]),
    "ticked checkboxes without words": (("chores", "--all"), [
        "Chores (family/lists/chores.md): 3 open, 2 done", "- [ ] Dishes", "- [ ] ", "- [ ]   (Marge)",
        "- [x] ", "- [x]   (ticked 2026-12-31)"]),
    "a list called changes": (("changes",), [
        "What we change (family/lists/changes.md): 1 open, 0 done", "- [ ] Curtains"]),
    "the calendar": (("calendar", "--days", "7"), [
        "Dates (family/lists/dates.md): 2 open, 0 done", "- [ ] Sat 2 Jan (tomorrow) Theater"]),
    "the calendar by its own name": (("dates", "--days", "7"), [
        "Dates (family/lists/dates.md): 2 open, 0 done", "- [ ] Sat 2 Jan (tomorrow) Theater"]),
    "a name of no list, spelled as a name": (("Bäcker Liste",), [f"no list 'backer-liste'. Lists: {NAMES}, diary, gifts"]),
    "a name with a question mark": (("what?",), [f"no list 'what'. Lists: {NAMES}, diary, gifts"]),
    "a name with a slash and a percent sign": (("50%/50#",), [f"no list '50-50'. Lists: {NAMES}, diary, gifts"]),
    "a name two folders hold": (("gifts",), [
        "'gifts' is a list in several buckets: family/lists/gifts.md, marge/lists/gifts.md"]),
    "a file that is no list": (("broken",), ["family/lists/broken.md: missing required field for `list`: `title`"]),
}


@pytest.mark.parametrize("name, said", [(".", "no list '.'"), ("..", "no list '..'"),
                                        ("../marge/diary", "no list 'marge-diary'")])
def test_a_path_names_no_list(show, name, said):
    lines, answer = show(name)

    assert answer["error"].startswith(said) and len(lines) == 1


@pytest.mark.parametrize("case", SHOWN)
def test_the_admin_reads_a_list_line_by_line(show, case):
    words, lines = SHOWN[case]

    assert show(*words)[0] == lines


OVERVIEW = [
    "changes: What we change, 1 open", "chores: Chores, 3 open", "dates: Dates (calendar), 2 open", "fridge: Kühlschrank-Liste, 1 open",
    "gifts: Gifts for school, 1 open", "groceries: Groceries, 5 open  (What we need)",
    "packing: Packing list (checklist), 1 open"]


def test_the_admin_reads_every_list(show):
    lines, answer = show()

    assert lines == [*OVERVIEW, "diary: Secret plans, 1 open", "gifts: Gifts, 1 open"]
    assert answer["lists"][5] == {"slug": "groceries", "title": "Groceries", "description": "What we need",
                                  "kind": "todo", "topics": ["shopping"], "open": 5}


def test_a_topic_keeps_its_own_lists(show):
    assert show("--topic", "shopping")[0] == ["groceries: Groceries, 5 open  (What we need)"]
    assert show("--topic", "camping")[0] == ["No list belongs to the topic 'camping'."]


def test_the_answer_as_data(show):
    _, answer = show("groceries")

    assert {key: answer[key] for key in ("slug", "path", "title", "open")} == {
        "slug": "groceries", "path": "family/lists/groceries.md", "title": "Groceries", "open": 5}
    assert set(answer) == {"slug", "path", "title", "open", "items"}
    assert answer["items"][1:3] == [
        {"text": "Ice cream", "done": False, "section": "", "people": ["marge"], "sources": [],
         "due": "2027-01-03", "done_on": ""},
        {"text": "Milk", "done": False, "section": "Fridge", "people": [],
         "sources": ["family/recipes/pancakes.md"], "due": "", "done_on": ""}]


# ── Whose lists ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("audience", ["bart", "marge,bart", ""])
def test_marges_own_lists_are_not_there_and_not_named_for_others(show, audience):
    assert show(audience=audience)[0] == OVERVIEW
    assert show("diary", audience=audience)[0] == [f"no list 'diary'. Lists: {NAMES}"]
    assert show("gifts", audience=audience)[0] == [
        "Gifts for school (family/lists/gifts.md): 1 open, 0 done", "- [ ] Pencils"]


# ── The history ───────────────────────────────────────────────────────────

def test_the_history_has_the_ticks_of_14_days_from_the_list_and_its_archive(show):
    """Coffee was ticked on the first of the 14 days, beer on the day before it. Butter has no day yet."""
    lines, answer = show("groceries", "--history")

    assert lines == [*SHOWN["the open items, in the order of the file"][1], "Ticked in the last 14 days:",
                     "- [x] Butter", "- [x] Bread  (ticked 2026-12-31)",
                     "- [x] Yogurt  (Bart, ticked 2026-12-29)", "- [x] Coffee  (ticked 2026-12-19)"]
    assert [(i["text"], i["section"], i["done_on"]) for i in answer["history"]][2] == ("Yogurt", "Fridge", "2026-12-29")
    assert "Yogurt" not in [i["text"] for i in answer["items"]]


def test_a_tick_is_in_the_history_after_the_night_moved_it_to_the_archive(memory, show, monkeypatch):
    """Given milk ticked three days ago with the command. The night moves it, as the curator runs it."""
    for name, value in {**memory.environ, "SHARED_BUCKET": "family", "TIMEZONE": "UTC"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("STACK_TODAY", "2026-12-29")
    memory.person("marge").runs("memory", "list", ["tick", "groceries", "Milk", "--as", "marge"])
    monkeypatch.setenv("STACK_TODAY", "2026-12-30")
    assert asyncio.run(nightly.run(None, [])) == 0
    monkeypatch.setenv("STACK_TODAY", TODAY)

    assert "Milk" not in " ".join(show("groceries", "--all")[0]), "the night took it off the list"
    lines, answer = show("groceries", "--history")
    assert "- [x] Milk  (ticked 2026-12-29)" in lines
    [milk] = [item for item in answer["history"] if item["text"] == "Milk"]
    assert (milk["section"], milk["sources"]) == ("Fridge", ["family/recipes/pancakes.md"])


def test_a_checkbox_without_words_is_in_the_history(show):
    assert show("chores", "--history")[0][-3:] == [
        "Ticked in the last 14 days:", "- [x] ", "- [x]   (ticked 2026-12-31)"]


def test_the_history_goes_back_as_far_as_the_days_asked_for(show):
    assert "- [x] Turkey  (ticked 2026-11-26)" in show("groceries", "--history", "40")[0]
    assert show("groceries", "--history", "1")[0][-2:] == ["Ticked in the last day:", "- [x] Butter"]


def test_a_list_without_ticks_says_so(show):
    assert show("fridge", "--history", "3")[0][-1] == "Nothing was ticked in the last 3 days."


REFUSED = {
    "no list": (("--history",), "name the list"),
    "no days": (("groceries", "--history", "0"), "from 1 to 9999"),
    "days ahead": (("groceries", "--history=-3"), "from 1 to 9999"),
    "too many days": (("groceries", "--history", "99999999999"), "from 1 to 9999"),
    "no number": (("groceries", "--history", "soon"), "usage"),
    "the calendar": (("calendar", "--history"), "Dates is a calendar"),
}


@pytest.mark.parametrize("case", REFUSED)
def test_a_history_that_cannot_be_read_is_refused(show, case):
    words, said = REFUSED[case]
    lines, answer = show(*words)

    assert said in answer["error"] and len(lines) == 1


class _Recording:
    """The real card store, with the paths of the files that were opened."""

    def __init__(self, store):
        self._store, self.opened = store, []

    def __getattr__(self, name):
        return getattr(self._store, name)

    def read(self, path):
        self.opened.append(path)
        return self._store.read(path)

    def files(self, under):
        found = self._store.files(under)
        self.opened += [file.path for file in found]
        return found


@pytest.mark.parametrize("path", ["/lists", "/lists/gifts", "/lists/gifts?history=14"])
def test_no_file_of_marge_is_opened_for_bart(memory, path):
    """Given a list "gifts" in the shared folder and one in Marge's, both with an archive."""
    store = _Recording(memory.store)
    with curator_serving(store, TOKEN) as url, fetch(f"{url}{path}", audience="bart") as answer:
        text = answer.read().decode()

    assert store.opened and not [opened for opened in store.opened if opened.startswith("marge/")]
    assert "Saxophone" not in text and "Bowling" not in text and "marge/" not in text
    assert ("Ruler" in text) == ("history" in path)


def test_marge_alone_reads_her_own_history(show):
    assert show("diary", "--history", audience="marge")[0] == [
        "Secret plans (marge/lists/diary.md): 1 open, 0 done", "- [ ] Donuts",
        "Nothing was ticked in the last 14 days."]


# ── The requests ──────────────────────────────────────────────────────────

def test_every_list_is_read_in_one_request(memory):
    with fetch(f"{memory.curator}/lists", audience="marge,bart") as answer:
        lists = json.load(answer)["lists"]

    assert [(each["list"], each["kind"], each["open"]) for each in lists[:4]] == [
        ("changes", "todo", ["Curtains"]), ("chores", "todo", ["Dishes", "", ""]),
        ("dates", "calendar", ["Theater", "Dentist"]), ("fridge", "todo", ["Eggs"])]
    assert lists[5]["sections"] == ["Fruit", "Fridge"] and lists[5]["topics"] == ["shopping"]


@pytest.mark.parametrize("path", ["/lists?history=14", "/lists/groceries?days=7", "/lists/groceries?history=",
                                  "/lists/groceries?history=1.5", "/lists/groceries?history=3&history=4"])
def test_a_question_the_api_does_not_know_is_refused(memory, path):
    """An ignored one would answer something else than what was asked."""
    with pytest.raises(urllib.error.HTTPError) as refused, fetch(f"{memory.curator}{path}"):
        pass
    with refused.value as answer:
        assert (answer.code, json.load(answer)["code"]) == (422, "bad_request")


def test_reading_writes_nothing(show, memory):
    before = git(memory.vault, "rev-parse", "HEAD")
    for words in ((), ("groceries", "--all", "--history"), ("calendar",), ("broken",)):
        show(*words)

    assert memory.new_commits() == [] and memory.api.pending().waiting == ()
    assert git(memory.vault, "rev-parse", "HEAD") == before and git(memory.vault, "status", "--porcelain") == ""


# ── When something is down ────────────────────────────────────────────────

def test_a_list_edited_in_forgejo_a_moment_ago_is_read(memory, show):
    memory.edited_in_forgejo({"family/lists/fridge.md": _page("fridge", "Fridge", "- [ ] Ham\n")}, pulled=False)

    assert show("fridge")[0][-1] == "- [ ] Ham"


def test_without_forgejo_the_lists_are_read_from_the_curators_clone(memory, show, capsys):
    with memory.forgejo_down():
        assert show("fridge")[0][-1] == "- [ ] Eggs"
    assert capsys.readouterr().err == ""


def test_a_clone_that_cannot_catch_up_is_read_and_says_so(memory, show, capsys):
    """Given a commit in the clone and another one in Forgejo that change the same line."""
    page = memory.vault / "family/lists/fridge.md"
    memory.edited_in_forgejo({"family/lists/fridge.md": page.read_text().replace("Eggs", "Ham")}, pulled=False)
    page.write_text(page.read_text().replace("Eggs", "Jam"))
    git(memory.vault, "-c", "user.name=x", "-c", "user.email=x@simpson", "commit", "-qam", "by hand")

    assert show("fridge")[0][-1] == "- [ ] Jam"
    assert "could not pull Forgejo's latest (diverged" in capsys.readouterr().err


def test_without_the_curator_the_command_says_what_to_start(memory):
    memory.config["stack"]["core"]["cards_port"] = a_closed_port()
    homer = memory.person("homer")

    answer = homer.runs("memory", "list", ["show", "groceries"])
    assert "stack up core" in answer["error"] and homer.told == answer["error"]
