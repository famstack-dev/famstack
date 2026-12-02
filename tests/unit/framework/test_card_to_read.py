"""A note lists the links its text messages carry under "To read".

The list is derived from the note's sources each time the card is
rendered, so a rebuild keeps it, and the clean version a rebuild reads
back (`interpretation_of`) never takes the list for the person's words.
"""

from __future__ import annotations

from stack.cards.sources import ORIGINAL, REPLY, Source, interpretation_of
from stack.filing.cards import render_note

BINDING = "https://quilts.example/binding-corners"
T = "2026-11-20T10:00:00+00:00"


def said(event_id: str, quote: str, *, kind: str = "text", role: str = ORIGINAL) -> Source:
    return Source(role, "marge", T, "chat", kind, event_id, quote=quote)


def note(sources: list[Source], clean: str | None = "Blue squares in the middle.") -> str:
    return render_note(frontmatter={"type": "note", "title": "Quilt"}, sources=sources,
                       persons=[], from_path="marge/quilt/notes/q.md", shared_bucket="family",
                       clean=clean)


def section(card: str, heading: str) -> list[str]:
    lines = card.split("\n")
    if heading not in lines:
        return []
    out = []
    for line in lines[lines.index(heading) + 1:]:
        if line.startswith("## "):
            break
        if line.strip():
            out.append(line)
    return out


def test_a_note_lists_the_link_of_a_text_message_before_its_sources():
    """Given a line and a line with a link, then the card lists the link
    under "To read", and the section comes before "Sources"."""
    card = note([said("$l1", "blue squares"), said("$k1", f"Binding video: {BINDING}.")])

    assert section(card, "## To read") == [f"- <{BINDING}>"]
    assert card.index("## To read") < card.index("## Sources")


def test_a_rebuild_reads_the_clean_version_without_the_links():
    """Given a note with a link to read, when a rebuild reads its clean
    version back, then it is the person's words only."""
    card = note([said("$l1", "blue squares"), said("$k1", BINDING)])

    assert interpretation_of(card) == "Blue squares in the middle."


def test_a_note_without_a_link_has_no_to_read_section():
    """Given only lines, then the card has no "To read" heading."""
    assert "## To read" not in note([said("$l1", "blue squares")])


def test_only_an_original_text_message_and_each_link_once_is_listed():
    """Given the same link twice, and a link in a reply and in a photo's
    caption, then the link is listed once and the others not at all."""
    card = note([said("$k1", BINDING), said("$k2", f"again {BINDING}"),
                 said("$r1", "https://quilts.example/reply", role=REPLY),
                 said("$p1", "![p](p.png)\nhttps://quilts.example/caption", kind="image")])

    assert section(card, "## To read") == [f"- <{BINDING}>"]
