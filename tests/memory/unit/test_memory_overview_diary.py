"""The diary's month answer: one month of the family diary, in one reply.

Driven over real HTTP against memory's test instance (`running_memory`), as
`test_memory_overview.py` is, on diary cards written the way the compile
writes them (`diary_cards.py`). What to assert: the month's entries in
full, oldest day first, the counts of every month by year, who recorded,
that another person's own folder reaches nobody else, and the resting
states. The timeline under it (`overview.timeline`) knows no diary, and
its test reads it with note cards.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, datetime

import pytest

from stacklets.memory.aibox.kinds import diary_entries
from stacklets.memory.aibox.store import BoxStore, state_dir
from stacklets.memory.aibox.turns import Kept, fingerprint
from stacklets.memory.bot.diary.card import Card, files
from stacklets.memory.bot.diary.entries import DISTILL_MIN_WORDS, Entry
from stacklets.memory.bot.diary.sources import sources_of_parts
from stacklets.memory.graph import load_graph
from stacklets.memory.overview.timeline import timeline
from tests.memory.unit.diary_cards import with_parts
from tests.memory.unit.instance import RunningMemory, running_memory
from tests.memory.unit.overview_world import SEEDED, TODAY, ask, ids, overview, person


def _diary(entry_id: str, *, sender: str, sent: str, on: str, body: str, title: str,
           bucket: str = "family", replies: tuple[tuple[str, str], ...] = (),
           duration_ms: int | None = None, **fields) -> dict[str, str]:
    """The two files of the diary card `entry_id`: sent by `sender` at the
    ISO time `sent`, about the day `on`, with its words, its replies and
    the fields of the card (`kind`, `addressee`, `summary`, `quotes`, `confidence`)."""
    at = round(datetime.fromisoformat(sent).timestamp() * 1000)
    ids = [f"${entry_id}"] + [f"${entry_id}-r{n}" for n, _ in enumerate(replies)]
    kind = fields.pop("kind", "text")
    entry = with_parts(Entry(on=date.fromisoformat(on), confidence=fields.get("confidence", "sent"),
                             basis="", kind=kind, sender=sender, body=body, at=at, event_ids=ids,
                             duration_ms=duration_ms, comments=list(replies)))
    card = Card(entry_id=entry_id, on=entry.on, kind=kind, sources=sources_of_parts(entry.parts, media={}),
                title=title, card_id=f"diary-{entry_id}", **{"confidence": "sent", **fields})
    return files(card, bucket=bucket)


def _november() -> dict[str, str]:
    """Nine entries in November 2026, in the order the room sent them (not the
    order of their days), by Lisa, Marge, Homer and Bart: a recording of Lisa's
    with quotes, a gist and a reply; Homer's whose day nobody could tell; Bart's
    sent in January 2027 about a day in November."""
    out: dict[str, str] = {}
    spoken = "Today was my first recital. I was nervous. The sax squeaked once. Everyone clapped."
    rows = [
        ("n6", "marge", "2026-11-20T18:00:00+01:00", "2026-11-20", "Lisa lost a tooth.", "Tooth"),
        ("n1", "homer", "2026-11-03T20:00:00+01:00", "2026-11-03", "Grampa came for lunch.", "Lunch"),
        ("n9", "lisa", "2026-11-28T08:30:00+01:00", "2026-11-28", spoken, "Recital"),
        ("n2", "homer", "2026-11-03T21:30:00+01:00", "2026-11-03", "He left his hat.", "Hat"),
        ("n3", "bart", "2026-11-09T07:00:00+01:00", "2026-11-09", "Skated to school.", "Skate"),
        ("n4", "marge", "2026-11-12T19:00:00+01:00", "2026-11-12", "Pie night.", "Pie"),
        ("n5", "homer", "2026-11-15T10:00:00+01:00", "2026-11-15", "Donut run.", "Donuts"),
        ("n7", "bart", "2026-11-22T12:00:00+01:00", "2026-11-22", "Detention again.", "Detention"),
        ("n8", "lisa", "2026-11-25T16:00:00+01:00", "2026-11-25", "Chess club won.", "Chess"),
    ]
    for entry_id, sender, sent, on, body, title in rows:
        extra: dict = {}
        if entry_id == "n9":
            extra = dict(kind="voice", addressee="bart", summary="Lisa tells how her recital went.",
                         quotes=["The sax squeaked once."], replies=(("bart", "Proud of you!"),),
                         duration_ms=70_000)
        if entry_id == "n5":
            extra = dict(confidence="uncertain")
        if entry_id == "n7":
            extra = {}
            sent = "2027-01-15T12:00:00+01:00"
        out |= _diary(entry_id, sender=sender, sent=sent, on=on, body=body, title=title, **extra)
    return out


def _seed() -> dict[str, str]:
    people = {f"family/people/{p}.md": person(p, p.title()) for p in ("homer", "marge", "bart", "lisa")}
    return (people | _november()
            | _diary("o1", sender="marge", sent="2026-10-31T09:00:00+01:00", on="2026-10-31",
                     body="Halloween.", title="Halloween")
            | _diary("y19", sender="homer", sent="2019-05-04T09:00:00+02:00", on="2019-05-04",
                     body="An old memory.", title="Old")
            # Homer's own folder: Marge never reads it.
            | _diary("own", sender="homer", sent="2026-11-27T09:00:00+01:00", on="2026-11-27",
                     body="A surprise for Marge.", title="Surprise", bucket="homer"))


@pytest.fixture(scope="module")
def diary(tmp_path_factory) -> Iterator[RunningMemory]:
    with pytest.MonkeyPatch.context() as clock, \
            running_memory(tmp_path_factory.mktemp("diary"), _seed(), seeded_at=SEEDED) as memory:
        clock.setenv("STACK_TODAY", TODAY)
        clock.setenv("AIBOX_STATE_DIR", str(tmp_path_factory.mktemp("aibox")))
        yield memory


@pytest.fixture(scope="module")
def empty(tmp_path_factory) -> Iterator[RunningMemory]:
    people = {"family/people/marge.md": person("marge", "Marge")}
    with running_memory(tmp_path_factory.mktemp("nodiary"), people, seeded_at=SEEDED) as memory:
        yield memory


# ── The month's entries ───────────────────────────────────────────────────

def test_a_month_answers_its_nine_entries_oldest_day_first_each_day_in_the_order_sent(diary):
    """Given 9 diary cards in November 2026, when `diary/2026-11` is asked, then
    `entries` holds all 9, oldest day first, a day's entries in the order sent."""
    page = overview(diary, "diary/2026-11")

    assert page["month"] == "2026-11"
    assert ids(page["entries"]) == ["diary-n1", "diary-n2", "diary-n3", "diary-n4", "diary-n5",
                                   "diary-n6", "diary-n7", "diary-n8", "diary-n9"]


def test_an_entry_carries_what_the_wiki_month_page_shows(diary):
    """Given Lisa's recording with a gist, quotes and Bart's reply, then its entry carries
    its id, day, time, sender, for whom, kind and length, title, gist, verified quotes,
    words, replies, sources and made."""
    entry = {e["id"]: e for e in overview(diary, "diary/2026-11")["entries"]}["diary-n9"]

    assert (entry["day"], entry["sender"], entry["addressee"], entry["kind"]) == (
        "2026-11-28", "lisa", "bart", "voice")
    assert datetime.fromisoformat(entry["time"].replace("Z", "+00:00")) == datetime.fromisoformat(
        "2026-11-28T08:30:00+01:00")
    assert entry["duration_ms"] == 70_000
    assert entry["title"] == "Recital"
    assert entry["gist"] == "Lisa tells how her recital went."
    assert entry["moments"] == ["The sax squeaked once."]
    assert entry["body"].startswith("Today was my first recital.")
    assert entry["replies"] == [{"person": "bart", "words": "Proud of you!"}]
    assert [s["person"] for s in entry["sources"]] == ["lisa", "bart"]
    assert entry["made"] == {}


def test_an_entry_whose_day_nobody_could_tell_carries_the_basis_of_its_day(diary):
    """Given Homer's entry whose day the AI could not tell, then it carries the basis of
    its day; an entry that was dated carries none."""
    entries = {e["id"]: e for e in overview(diary, "diary/2026-11")["entries"]}

    assert entries["diary-n5"]["confidence"] == "uncertain"
    assert entries["diary-n5"]["basis"]
    assert entries["diary-n1"]["basis"] == ""


def test_an_entry_recorded_long_after_its_day_carries_the_day_it_was_sent(diary):
    """Given Bart's entry of 22 November sent on 15 January, then it carries the day it
    was sent; an entry sent on its day carries none."""
    entries = {e["id"]: e for e in overview(diary, "diary/2026-11")["entries"]}

    assert entries["diary-n7"]["recorded_on"] == "2027-01-15"
    assert entries["diary-n1"]["recorded_on"] == ""


# ── The counts ────────────────────────────────────────────────────────────

def test_the_counts_of_every_month_by_year_and_who_recorded_in_the_month(diary):
    """Given diary cards in 2019 and 2026, then `months` counts every month with an entry
    by year, newest year first, and `recorded_by` names who recorded in November."""
    page = overview(diary, "diary/2026-11")

    assert page["months"] == [
        {"year": 2026, "count": 10, "months": [{"month": "2026-10", "count": 1},
                                               {"month": "2026-11", "count": 9}]},
        {"year": 2019, "count": 1, "months": [{"month": "2019-05", "count": 1}]}]
    assert page["recorded_by"] == ["homer", "bart", "marge", "lisa"]


def test_diary_without_a_month_answers_the_newest_month_with_an_entry(diary):
    """Given `diary` without a month, then the answer is November 2026."""
    assert overview(diary, "diary")["month"] == "2026-11"


def test_another_persons_own_diary_card_is_in_no_entry_and_no_count(diary):
    """Given Homer's diary card in his own folder, when Marge asks, then it is in no
    entry, no count and not among who recorded."""
    page = overview(diary, "diary/2026-11")

    assert "diary-own" not in ids(page["entries"])
    assert page["months"][0]["months"][1]["count"] == 9


@pytest.fixture(scope="module")
def own_and_broken(tmp_path_factory) -> Iterator[RunningMemory]:
    """Homer's card in the family folder, Marge's in her own folder (nothing else
    of hers in November), and a diary card with no day."""
    files = {f"family/people/{p}.md": person(p, p.title()) for p in ("homer", "marge")}
    files |= _diary("h1", sender="homer", sent="2026-11-03T20:00:00+01:00", on="2026-11-03",
                    body="Donuts.", title="Donuts")
    files |= _diary("m1", sender="marge", sent="2026-11-04T20:00:00+01:00", on="2026-11-04",
                    body="A secret.", title="Secret", bucket="marge")
    files["family/diary/entries/2026/11/broken.md"] = (
        '---\ntype: diary\ncard_id: diary-broken\ntitle: Broken\ndate: "soon"\n---\n\n# Broken\n')
    with running_memory(tmp_path_factory.mktemp("ownbroken"), files, seeded_at=SEEDED) as memory:
        yield memory


def test_a_person_who_recorded_only_in_their_own_folder_is_not_among_who_recorded(own_and_broken):
    """Given Marge's diary card in her own folder and nothing else of hers in November,
    when Homer asks for the month, then Marge is not in `recorded_by`."""
    page = overview(own_and_broken, "diary/2026-11", audience="homer")

    assert page["recorded_by"] == ["homer"]
    assert ids(page["entries"]) == ["diary-h1"]


def test_a_diary_card_that_does_not_parse_is_in_no_entry_and_no_count(own_and_broken):
    """Given a diary card with no day, then it is in no entry, no month count and no
    total: the counts agree with the entries."""
    page = overview(own_and_broken, "diary/2026-11", audience="homer")

    assert ids(page["entries"]) == ["diary-h1"]
    assert page["months"] == [{"year": 2026, "count": 1, "months": [{"month": "2026-11", "count": 1}]}]
    assert page["counts"] == {"diary": 1} and page["total"] == 1


# ── The timeline ──────────────────────────────────────────────────────────

def test_the_timeline_asked_newest_first_answers_the_same_month_newest_day_first():
    """Given the timeline asked for newest first, then the same month comes newest day
    first, a day's entries still in the order sent."""
    dated = [(date(2026, 11, 3), 1, {"id": "a"}), (date(2026, 11, 3), 2, {"id": "b"}),
             (date(2026, 11, 9), 1, {"id": "c"})]

    assert ids(timeline(dated, "2026-11", oldest_first=True)["entries"]) == ["a", "b", "c"]
    assert ids(timeline(dated, "2026-11", oldest_first=False)["entries"]) == ["c", "a", "b"]


def test_the_timeline_knows_no_diary_and_answers_note_cards_in_the_same_shape():
    """Given note cards with their filed day, when the timeline is asked for a month, then
    it answers the same shape: the month, its entries and the months by year."""
    notes = [("note-tent", date(2026, 9, 3)), ("note-stove", date(2026, 9, 4)),
             ("note-play", date(2026, 10, 20))]
    answer = timeline([(day, 0, {"id": note}) for note, day in notes], "2026-09")

    assert answer == {"month": "2026-09", "entries": [{"id": "note-tent"}, {"id": "note-stove"}],
                      "months": [{"year": 2026, "count": 3, "months": [{"month": "2026-09", "count": 2},
                                                                       {"month": "2026-10", "count": 1}]}]}


# ── Resting states ────────────────────────────────────────────────────────

def test_an_empty_diary_answers_no_entries_and_no_months(empty):
    """Given no diary card, when `diary` is asked, then it answers no entries and no months."""
    page = overview(empty, "diary")

    assert (page["entries"], page["months"], page["recorded_by"]) == ([], [], [])


def test_a_month_without_an_entry_answers_its_name_no_entries_and_the_other_counts(diary):
    """Given March 2026 has no entry, then its answer names the month, holds no entry and
    still counts the other months."""
    page = overview(diary, "diary/2026-03")

    assert page["month"] == "2026-03" and page["entries"] == [] and page["recorded_by"] == []
    assert [y["year"] for y in page["months"]] == [2026, 2019]


def test_a_name_that_is_no_month_is_no_page(diary):
    """Given `diary/soon`, then the page does not exist."""
    assert ask(diary, "diary/soon")[0] == 404


# ── The rules the wiki decides ────────────────────────────────────────────

def test_the_answer_distills_exactly_where_the_wiki_does(tmp_path):
    """Given recordings with a gist and no addressee of one word less than, and exactly, the wiki's
    threshold, then only the long one is `distilled`: one rule, so the month page and the wiki agree."""
    words = lambda count: " ".join(["word"] * count)  # noqa: E731
    cards = (_diary("short", sender="lisa", sent="2026-11-02T08:00:00+01:00", on="2026-11-02", kind="voice",
                    body=words(DISTILL_MIN_WORDS - 1), title="Short", summary="A gist.", quotes=[])
             | _diary("long", sender="lisa", sent="2026-11-03T08:00:00+01:00", on="2026-11-03", kind="voice",
                      body=words(DISTILL_MIN_WORDS), title="Long", summary="A gist.", quotes=[])
             | _diary("toone", sender="lisa", sent="2026-11-04T08:00:00+01:00", on="2026-11-04", kind="voice",
                      body=words(DISTILL_MIN_WORDS), title="To one", summary="A gist.", addressee="Bart")
             | _diary("nogist", sender="lisa", sent="2026-11-05T08:00:00+01:00", on="2026-11-05", kind="voice",
                      body=words(DISTILL_MIN_WORDS), title="No gist"))
    people = {"family/people/lisa.md": person("lisa", "Lisa"), "family/people/marge.md": person("marge", "Marge")}
    with running_memory(tmp_path, people | cards, seeded_at=SEEDED) as memory:
        entries = {e["id"]: e for e in overview(memory, "diary/2026-11")["entries"]}

    assert {i: e["distilled"] for i, e in entries.items()} == {
        "diary-short": False, "diary-long": True, "diary-toone": False, "diary-nogist": False}


def test_an_addressee_equal_to_the_sender_is_no_addressee(tmp_path):
    """Given a note Lisa addressed to "lisa" and one to "Bart", then the answer names nobody for the first and Bart
    for the second, as the wiki's page does."""
    cards = (_diary("self", sender="lisa", sent="2026-11-02T08:00:00+01:00", on="2026-11-02", kind="voice",
                    body="Note to self.", title="Self", addressee="Lisa")
             | _diary("bart", sender="lisa", sent="2026-11-03T08:00:00+01:00", on="2026-11-03", kind="voice",
                      body="Hi Bart.", title="Bart", addressee="Bart"))
    people = {"family/people/lisa.md": person("lisa", "Lisa"), "family/people/marge.md": person("marge", "Marge")}
    with running_memory(tmp_path, people | cards, seeded_at=SEEDED) as memory:
        entries = {e["id"]: e for e in overview(memory, "diary/2026-11")["entries"]}

    assert (entries["diary-self"]["addressee"], entries["diary-bart"]["addressee"]) == ("", "Bart")


# ── The month's AI box ────────────────────────────────────────────────────

def _keep(memory: RunningMemory, text: str, month: str = "2026-11", *, written: str = "2026-11-29", leave_out: int = 0) -> None:
    """Keep `text` for `month` the way the writer does, from the entries the whole family may
    read, the newest `leave_out` of them not in the conversation."""
    entries = [e for e in diary_entries(load_graph(memory.vault)) if f"{e.on:%Y-%m}" == month]
    shown = entries[:len(entries) - leave_out]
    _keep_entries(month, Kept(text, written, [fingerprint(e) for e in shown]))


def _keep_entries(month: str, kept: Kept) -> None:
    store = BoxStore(state_dir() / "boxes.json").load()
    store.put("diary-month", month, kept)
    store.save()


@pytest.fixture(autouse=True)
def _box_of(diary):
    """The month's box is read from the store file a test keeps; each test starts without one."""
    (state_dir() / "boxes.json").unlink(missing_ok=True)


def test_a_month_with_a_kept_text_answers_it_with_its_day_and_no_newer_entry(diary):
    """Given November's text written on 29 November from all its entries, when `diary/2026-11`
    is asked, then `box` carries the text, its day and 0 newer."""
    _keep(diary, "Lisa's recital was the month.")

    assert overview(diary, "diary/2026-11")["box"] == {
        "text": "Lisa's recital was the month.", "written": "2026-11-29", "newer": 0}


def test_entries_after_the_text_are_counted_as_newer(diary):
    """Given 2 readable entries the text does not know, then `newer` is 2."""
    _keep(diary, "Lisa's recital was the month.", leave_out=2)

    assert overview(diary, "diary/2026-11")["box"]["newer"] == 2


@pytest.mark.parametrize("who", ["marge", "bart", "homer"])
def test_an_entry_only_one_person_may_read_is_counted_for_no_one(diary, who):
    """Given Homer's own entry after the text, then `newer` is 0 for Marge, for Bart and for Homer:
    the text is the whole family's."""
    _keep(diary, "Lisa's recital was the month.")

    assert overview(diary, "diary/2026-11", who)["box"]["newer"] == 0


def test_no_kept_text_is_no_box(diary):
    assert overview(diary, "diary/2026-11")["box"] is None


def test_a_month_with_fewer_than_three_readable_entries_is_no_box_even_with_a_kept_text(diary):
    """October holds 1 entry the family may read."""
    _keep_entries("2026-10", Kept("Halloween.", "2026-11-01", []))

    assert overview(diary, "diary/2026-10")["box"] is None


def test_asking_for_a_month_writes_nothing(diary):
    """Given no kept text and then a kept one, when the month is asked, then the store file
    is not made and a kept one is not changed."""
    overview(diary, "diary/2026-11")
    assert not (state_dir() / "boxes.json").exists()

    _keep(diary, "Lisa's recital was the month.", leave_out=1)
    before = (state_dir() / "boxes.json").read_bytes()
    overview(diary, "diary/2026-11")
    assert (state_dir() / "boxes.json").read_bytes() == before
