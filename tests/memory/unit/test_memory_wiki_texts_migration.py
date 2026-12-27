"""A text a person wrote on a wiki page becomes a note: migration memory/0015.

The wiki compiled a part of each page between two markers. A person could
write above and below that part, and the text stayed in the wiki's working
copy only. The migration saves each such text as a note for the page's
readers. It leaves the page as it is.

The framework's runner runs the migrations as `stack up memory` does. The
memory is memory's test instance (`running_memory`). Its working copy of the
wiki holds the pages of a made-up family. `stack memory find` finds the notes
for the people who will see the answer.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from pathlib import Path

import pytest

from stack.cards.audience import readable
from stack.frontmatter import parse
from stacklets.memory.format_check import format_report
from stacklets.memory.graph import load_graph
from stacklets.memory.lib import missing_people, seed_files
from tests.memory.unit.instance import RunningMemory, running_memory
from tests.memory.unit.test_memory_migration_chain import _failure, _migrate
from tests.memory.unit.test_memory_migration_on_a_new_memory import ACCOUNTS

BEGIN, END = "<!-- begin: generated -->", "<!-- end: generated -->"
ANSWER = "<!-- answer: eyJwYWdlIjogIkhvbWVyIn0= -->\n"
REGION = f"{BEGIN}\n\nCompiled by the wiki.\n\n{END}\n"
BOWLING = "My bowling ball is at Barney's until the league starts."


def _page(view: str, title: str, *, above: str = "", below: str = "") -> str:
    """A wiki page as the wiki writes it, with a person's text around its part."""
    return f"---\ntitle: {title}\nview: {view}\n---\n{ANSWER}\n{above}\n\n{REGION}\n{below}\n"


# The welcome the install of releases up to 0.5 wrote into a new memory.
WELCOME = ("---\ntitle: Family Memory\n---\n\n# Family Memory\n\n"
           "Welcome to your family's memory, a living wiki built from the documents\n"
           f"you file and the notes you save.\n\n{BEGIN}\n## Your family overview\n\n"
           f"Nothing has been summarised yet.\n{END}\n")
HOMERS_PAGE = _page("person", "Homer", below=BOWLING)


# ── The memory and its wiki ───────────────────────────────────────────────

@pytest.fixture
def memory(tmp_path) -> Iterator[RunningMemory]:
    """A memory with the seed of an older release and the Simpsons' person
    files, and no wiki yet."""
    files = {**seed_files(), "index.md": WELCOME, **missing_people(ACCOUNTS, [])}
    with running_memory(tmp_path / "data", files, seeded_by="memory-bot",
                        seeded_as="seed") as running:
        yield running


def _old_wiki(memory: RunningMemory) -> Path:
    """The wiki's working copy, as an install from a release with a wiki has it."""
    return memory.root / "memory" / "brain"


def _wiki(memory: RunningMemory, pages: dict[str, str | bytes]) -> None:
    """Put `pages` into the wiki's working copy, byte for byte."""
    for path, text in pages.items():
        at = _old_wiki(memory) / path
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))


def _hashes(brain: Path) -> dict[str, str]:
    """Each file of the working copy and the hash of its bytes."""
    return {str(f.relative_to(brain)): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in sorted(brain.rglob("*")) if f.is_file()}


def _run(memory: RunningMemory, records: Path) -> list[str]:
    """Run the memory's migrations; what they said. No wiki file may change."""
    before = _hashes(_old_wiki(memory))
    outcome, steps, _ = _migrate(memory, records)
    assert "failed" not in outcome, _failure(outcome, steps)
    assert "memory/0015" in outcome["applied"]
    assert _hashes(_old_wiki(memory)) == before
    return steps


def _notes(memory: RunningMemory) -> dict[str, str]:
    """Every note in Forgejo and its text, by path."""
    return {path: text for bucket in ("family", "homer", "marge", "bart", "lisa")
            for path, text in memory.pages(bucket).items()
            if parse(text).get("type") == "note"}


def _finds(memory: RunningMemory, words: str, *, audience: str) -> list[str]:
    """The ids `stack memory find` gives when `audience` will see the answer."""
    try:
        answer = memory.person("homer").runs(
            "memory", "find", [*words.split(), "--audience", audience])
    except SystemExit:
        return []
    return answer.get("cards", [])


def _only_note(memory: RunningMemory) -> tuple[str, str]:
    """The path and text of the one note the memory holds."""
    notes = _notes(memory)
    assert len(notes) == 1, sorted(notes)
    return next(iter(notes.items()))


# ── What is saved, and who finds it ───────────────────────────────────────

def test_a_text_on_a_persons_page_is_a_note_only_they_find(memory, tmp_path):
    """Given a paragraph Homer added to his page, then the migration makes it
    a note that only Homer finds."""
    _wiki(memory, {"homer/about.md": HOMERS_PAGE})
    _run(memory, tmp_path / "records")
    path, text = _only_note(memory)
    assert path.startswith("homer/notes/")
    assert text.rstrip().endswith(BOWLING)
    assert "Compiled by the wiki" not in text and "<!--" not in text
    assert _finds(memory, "bowling ball", audience="homer") == [parse(text)["card_id"]]
    assert _finds(memory, "bowling ball", audience="marge") == []


def test_a_changed_welcome_is_a_note_the_whole_family_finds(memory, tmp_path):
    """Given a welcome the family changed, then the migration makes it a note
    that everyone finds."""
    welcome = WELCOME.replace("Welcome to your family's memory",
                                               "Welcome to Evergreen Terrace")
    _wiki(memory, {"index.md": welcome})
    _run(memory, tmp_path / "records")
    path, text = _only_note(memory)
    assert path.startswith("family/notes/")
    for person in ("homer", "marge", "bart,lisa"):
        assert _finds(memory, "Evergreen Terrace", audience=person) == [parse(text)["card_id"]]


@pytest.mark.parametrize("page, view, folder", [
    ("family/camping/about.md", "topic", "family/camping/notes"),
    ("marge/pottery/about.md", "topic", "marge/pottery/notes"),
    ("family/correspondents/moe-s/about.md", "correspondent", "family/notes"),
    ("family/diary/2026/10.md", "diary", "family/notes"),
    ("bart/notes/index.md", "folder", "bart/notes"),
])
def test_a_text_goes_to_the_notes_beside_its_page(memory, tmp_path, page, view, folder):
    """Given a text on a page, then its note has the page's readers. A
    topic's page has its note in the topic, any other page in the bucket."""
    _wiki(memory, {page: _page(view, "Itchy", above="Ask Otto for the keys.")})
    _run(memory, tmp_path / "records")
    path, _ = _only_note(memory)
    assert path.rsplit("/", 1)[0] == folder
    for audience in (frozenset({"marge"}), frozenset({"bart"}), frozenset({"homer", "marge"})):
        assert readable(path, audience) == readable(page, audience)


def test_pages_whose_paths_read_alike_get_a_note_each(memory, tmp_path):
    """Given two pages whose paths differ only in a slash and a hyphen, then
    both texts are saved."""
    _wiki(memory, {
        "family/correspondents/moe/about.md": _page("correspondent", "Moe", below="Pay cash."),
        "family/correspondents-moe/about.md": _page("folder", "Moe", below="Closed Mondays."),
    })
    _run(memory, tmp_path / "records")
    saved = "\n".join(_notes(memory).values())
    assert len(_notes(memory)) == 2
    assert "Pay cash." in saved and "Closed Mondays." in saved


def test_the_memory_with_the_notes_meets_the_format(memory, tmp_path):
    """Given saved texts, then the format check finds nothing to report."""
    _wiki(memory, {"homer/about.md": HOMERS_PAGE,
                   "family/camping/about.md": _page("topic", "Zelten", below="Tent pegs")})
    _run(memory, tmp_path / "records")
    assert len(_notes(memory)) == 2
    report = format_report(load_graph(memory.vault))
    assert {key: value for key, value in report.items()
            if key not in ("cards", "findings") and value} == {}


# ── Pages in unusual shapes ───────────────────────────────────────────────

@pytest.mark.parametrize("page", [
    pytest.param(HOMERS_PAGE.replace("\n", "\r\n"), id="windows line endings"),
    pytest.param(HOMERS_PAGE.replace("view: person", "type: person\ngenerated: true"),
                 id="a page of an older release"),
    pytest.param(HOMERS_PAGE + "\n" + REGION, id="two generated parts"),
    pytest.param(f"---\ntitle: Homer\nview: person\n---\n\n{BOWLING}\n", id="no marker"),
])
def test_only_the_persons_text_is_saved(memory, tmp_path, page):
    """Given a page in one of these shapes, then the note's text is the
    person's text and nothing else."""
    _wiki(memory, {"homer/about.md": page})
    _run(memory, tmp_path / "records")
    _, text = _only_note(memory)
    body = text.split("\n---\n", 1)[1].strip()
    assert body == f"# {parse(text)['title']}\n\n{BOWLING}"


@pytest.mark.parametrize("lost", [BEGIN, END])
def test_a_page_with_one_marker_is_saved_whole(memory, tmp_path, lost):
    """Given a page that lost one marker, then the whole text is the note.
    The other marker is left out."""
    _wiki(memory, {"homer/about.md": HOMERS_PAGE.replace(lost, "")})
    _run(memory, tmp_path / "records")
    _, text = _only_note(memory)
    assert BOWLING in text and "Compiled by the wiki." in text
    assert "<!--" not in text


# ── What makes no note ────────────────────────────────────────────────────

@pytest.mark.parametrize("pages", [
    pytest.param({}, id="no wiki"),
    pytest.param({"homer/about.md": _page("person", "Homer"),
                  "family/diary/about.md": _page("diary", "Diary")}, id="generated only"),
    pytest.param({"index.md": WELCOME}, id="the shipped welcome"),
    pytest.param({"index.md": WELCOME.replace("\n", "\r\n")},
                 id="the shipped welcome with windows line endings"),
    pytest.param({"family/notes/tent.md": "---\ntype: note\ntitle: Tent\n---\n\n# Tent\n",
                  "README.md": "# The wiki\n",
                  ".obsidian/about.md": HOMERS_PAGE}, id="files that are no pages"),
])
def test_without_a_persons_text_nothing_is_committed(memory, tmp_path, pages):
    """Given no text a person wrote, then the memory holds no note. No commit
    names this migration."""
    _wiki(memory, pages)
    _run(memory, tmp_path / "records")
    assert _notes(memory) == {}
    assert "memory/0015" not in memory.trailers("Migration")


def test_the_first_welcome_counts_after_the_memory_dropped_it(memory, tmp_path):
    """Given a memory without its `index.md`, then the shipped welcome in the
    wiki is still no note. An older release removed that file."""
    _wiki(memory, {"index.md": WELCOME})
    memory.edited_in_forgejo({}, removed=("index.md",))
    _run(memory, tmp_path / "records")
    assert _notes(memory) == {}


# ── Run again, and a page nobody can read ─────────────────────────────────

def test_run_again_makes_no_commit(memory, tmp_path):
    """Given one saved note that was edited and moved, and one that lost its
    frontmatter. When the migrations run again, then this one commits
    nothing. Both notes keep the person's words."""
    _wiki(memory, {"homer/about.md": HOMERS_PAGE, "marge/about.md":
                   _page("person", "Marge", below="Paint the fence.")})
    _run(memory, tmp_path / "records")
    homers, marges = sorted(_notes(memory))
    memory.edited_in_forgejo({
        "homer/notes/2026/ball.md": memory.page(homers).replace("Barney's", "Moe's"),
        marges: "Paint the fence white.\n"}, removed=(homers,))
    _run(memory, tmp_path / "second")
    assert memory.trailers("Migration").count("memory/0015") == 1
    assert "Moe's" in memory.page("homer/notes/2026/ball.md")
    assert memory.page(marges).endswith("Paint the fence white.\n")


def test_an_unreadable_page_is_named_and_the_others_are_saved(memory, tmp_path):
    """Given one page that is no text and one whose frontmatter is broken,
    then the output names both and the other page's text is saved."""
    _wiki(memory, {"homer/about.md": HOMERS_PAGE,
                   "bart/about.md": b"---\nview: person\n---\n\xff\xfe",
                   "lisa/about.md": "---\nview: {person\n---\nSax\n"})
    said = "\n".join(_run(memory, tmp_path / "records"))
    assert _only_note(memory)[0].startswith("homer/notes/")
    assert "bart/about.md" in said and "lisa/about.md" in said
    assert "homer/about.md" not in said
