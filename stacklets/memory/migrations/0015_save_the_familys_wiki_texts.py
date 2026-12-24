"""Save the texts people wrote on the wiki's pages as notes.

The wiki compiles a part of each page between two markers. A person could
write above and below that part. The text stayed in the wiki's working copy
(`memory/brain`), and nowhere else. A note is a card in the memory, which
people can read without the wiki.

What is saved (`kept_texts`): the text of each page that declares a view,
and of the home page `index.md`. The frontmatter, the compiled part and the
wiki's answer line are left out. A page that lost a marker is saved whole,
because nothing tells its two parts apart. The home page's text is not saved
when it is still the first `index.md` of the memory's history. That text is
the welcome the install wrote.

Where a note goes (`KeptText.path`): into the folder whose readers are the
page's readers, because a path's first folder decides who may read it.

    homer/about.md            homer/notes/
    family/camping/about.md   family/camping/notes/   (a topic's page)
    family/diary/about.md     family/notes/
    index.md                  family/notes/

The card id and the file name come from the page's path. A second run finds
the note by either and writes nothing. It also finds a note that a person
moved.

The memory bot writes the notes through the curator in one commit, as new
files only. If one of them appeared meanwhile, the curator refuses the
commit and writes nothing. The next `stack up memory` reads again. The
migration changes no file of the wiki. It names a page it cannot read and
saves the others. Undo: revert the commit in family/memory.

Debt (arch-check R1): runs on the host and imports the memory's domain, as
every memory migration does. Trigger: the migrations run in the curator's
container. Then the imports are local ones.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from stack.cards import is_view
from stack.cards.lookup import paths_with_card_id
from stack.frontmatter import FrontmatterError, dump, parse
from stack.vault import DEFAULT_SHARED_BUCKET, slug

from ..lib import _commit, brain_path_for, memory_for_migration, run_git

HOME = "index.md"

# The wiki's marks in a page. They are repeated here, because a migration
# must read the old pages also when the wiki's code is gone.
_BEGIN, _END = "<!-- begin: generated -->", "<!-- end: generated -->"
_COMPILED = re.compile(f"{re.escape(_BEGIN)}.*?{re.escape(_END)}", re.DOTALL)
_LONE_MARKER = re.compile(f"{re.escape(_BEGIN)}|{re.escape(_END)}")
_ANSWER_LINE = re.compile(r"^<!-- answer: [A-Za-z0-9+/=]* -->[ \t]*$", re.MULTILINE)
_FRONTMATTER = re.compile(r"\A---\n.*?^---[ \t]*(?:\n|\Z)", re.DOTALL | re.MULTILINE)


def run(ctx):
    memory, vault = memory_for_migration(ctx)
    bucket = ctx.env.get("SHARED_BUCKET") or DEFAULT_SHARED_BUCKET
    kept, unreadable = kept_texts(brain_path_for(ctx.stack.data), vault)
    for page in unreadable:
        ctx.step(f"Memory: cannot read the wiki page {page}; its text is not saved")
    notes = {text.path(bucket): text.note() for text in kept
             if not text.is_saved(vault, bucket)}
    commit = _commit(memory, vault, notes, title="save the texts of the wiki's pages",
                     trailer=ctx.trailer, created=frozenset(notes), kind="notes")
    if notes:
        ctx.step(f"Memory: saved the texts of {len(notes)} wiki page(s) as notes")
    return commit


@dataclass(frozen=True)
class KeptText:
    """What a person wrote on one wiki page, and the note it becomes.

    >>> KeptText("homer/about.md", "Homer", "Mow the lawn.", False).path("family")
    'homer/notes/homer-about-cf37bf.md'
    """

    page: str
    title: str
    text: str
    on_topic: bool

    @property
    def _digest(self) -> str:
        return hashlib.sha256(self.page.encode("utf-8")).hexdigest()

    @property
    def card_id(self) -> str:
        return f"note-{self._digest[:10]}"

    def path(self, shared_bucket: str) -> str:
        """The note's file. The digest keeps apart two pages with one slug."""
        folders = self.page.split("/")[:-1] or [shared_bucket]
        place = folders if self.on_topic else folders[:1]
        name = f"{slug(self.page.removesuffix('.md'))}-{self._digest[:6]}.md"
        return "/".join([*place, "notes", name])

    def is_saved(self, vault: Path, shared_bucket: str) -> bool:
        """Whether an earlier run saved it. A note that a person moved is
        found by its id, and a note that lost its id by its file."""
        return (vault / self.path(shared_bucket)).exists() \
            or bool(paths_with_card_id(self.card_id, root=vault))

    def note(self) -> str:
        """The note's markdown, with the text word for word."""
        # shortcut: a relative link in the text is not rewritten for the
        # note's folder. Upgrade when a family's text holds such links.
        fields = {"type": "note", "card_id": self.card_id, "title": self.title}
        return f"---\n{dump(fields)}\n---\n\n# {self.title}\n\n{self.text}\n"


# ── The rule ──────────────────────────────────────────────────────────────

def kept_texts(brain: Path, vault: Path) -> tuple[list[KeptText], list[str]]:
    """The texts people wrote on the pages in `brain`, and the pages that
    cannot be read. Both are empty without a wiki."""
    kept: list[KeptText] = []
    unreadable: list[str] = []
    for page in _markdown_in(brain):
        try:
            text = _unix_lines((brain / page).read_text(encoding="utf-8"))
            fields = parse(text)
        except (OSError, UnicodeDecodeError, FrontmatterError):
            # A copy of a card is not named, because the memory has the card.
            if page == HOME or not (vault / page).exists():
                unreadable.append(page)
            continue
        if page != HOME and not is_view(fields):
            continue
        written = _written_by_a_person(text)
        if written and not (page == HOME and written == _first_welcome(vault)):
            kept.append(KeptText(page, _title(page, fields), written, _is_topic(page, fields)))
    return kept, unreadable


def _written_by_a_person(text: str) -> str:
    """`text` without its frontmatter, compiled parts and answer lines. A
    marker without its partner goes alone, because the wiki takes a file
    with one for its own page."""
    for wiki_part in (_FRONTMATTER, _COMPILED, _LONE_MARKER, _ANSWER_LINE):
        text = wiki_part.sub("", text)
    return text.strip()


def _first_welcome(vault: Path) -> str:
    """What the memory's first `index.md` said around the compiled part, ""
    without one. It comes from the history, because 0.4 removed the file."""
    _, added, _ = run_git(vault, "log", "--full-history", "--diff-filter=A", "--reverse",
                          "--format=%H", "--", HOME)
    if not added:
        return ""
    _, first, _ = run_git(vault, "show", f"{added.splitlines()[0]}:{HOME}")
    return _written_by_a_person(_unix_lines(first))


# ── Reading a page ────────────────────────────────────────────────────────

def _markdown_in(brain: Path) -> list[str]:
    """The path of each markdown file in `brain`, hidden folders left out."""
    pages = [file.relative_to(brain) for file in sorted(brain.rglob("*.md"))]
    return [page.as_posix() for page in pages
            if not any(part.startswith(".") for part in page.parts)]


def _unix_lines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _title(page: str, fields: dict) -> str:
    """The page's title, marked as the wiki's, so the note is told apart
    from the card the page is about."""
    return f"{str(fields.get('title') or '').strip() or page.removesuffix('.md')} (wiki)"


def _is_topic(page: str, fields: dict) -> bool:
    """Whether `page` is a topic's page in the topic's own folder. Pages of
    0.4 and older name their view in `type`."""
    return "topic" in (fields.get("view"), fields.get("type")) and page.count("/") > 1
