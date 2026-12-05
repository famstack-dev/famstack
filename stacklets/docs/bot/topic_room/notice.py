"""topic_room.notice: the notice a topic room gets when a group of messages is filed.

    counts = counts_of(messages, todos=2)          # stack.message_groups.counts
    body, html = filed_notice(bot.t, title="Binding corners", counts=counts,
                              topic="Quilt for Lisa", link="https://home/go/topic/marge/quilt#note-1")
    # Filed: **Binding corners** · 6 messages, 2 photos, 1 link, 2 to-dos
    # [Open in Quilt for Lisa ›](https://home/go/topic/marge/quilt#note-1)
    # Reply in this thread to correct or add.
    entry_link(binding, "note-1", "https://home/go")   # "https://home/go/topic/marge/quilt#note-1"

What is it?
    While a person's group is open the room shows only a 📥 on its first
    message (set by the archivist through the collector). When the group
    is filed, the 📥 goes and this one notice says what was filed: the
    entry's title, how many messages, photos, files, links and to-dos it
    holds, a link to the topic page at the entry, and where to correct it.

Why does the envelope list every event id?
    The notice answers the message that closed the group and carries the
    `capture.filed` envelope, so a reply in its thread corrects the entry.
    A stop between the write and the notice files the group again, and the
    filing then finds the card on file. `posted_for`
    (`stack.matrix.messages`) tells from the room's own history whether a notice for these messages is there already, so
    the room never gets a second one. The ids are the messages' event ids,
    which are also the entry's sources.

This module only words the notice. The counts come from
`stack.message_groups.counts`. The words are in the archivist's message
catalogue (`topic_notice_*`, `topic_count_*`), because the room's language
is the stack's. Posting, reactions and the history read belong to the
archivist's desk (`desk.py`).
"""

from __future__ import annotations

from typing import Callable
from urllib.parse import quote

from stack.links import go_card, go_topic, public
from stack.matrix.html import matrix_html
from stack.message_groups.counts import Counts

__all__ = ["entry_link", "filed_notice"]

# The parts of a count line, in the order the notice shows them.
PARTS = ("messages", "photos", "files", "links", "todos")


def filed_notice(t: Callable[..., str], *, title: str, counts: Counts, topic: str,
                 link: str) -> tuple[str, str]:
    """The notice as `(plain body, html)`; `t` is the bot's message catalogue.

    With no `link` (the home address is not known yet) the notice has no
    "Open in" line. A count that is 0 is left out of the line."""
    line = t("topic_notice_filed", title=title, counts=_counts_line(t, counts))
    lines = [line]
    if link:
        lines.append(t("topic_notice_open", topic=topic, link=link) if topic
                     else t("topic_notice_open_entry", link=link))
    lines.append(t("topic_notice_hint"))
    body = "\n\n".join(lines)
    return body, matrix_html(body)


def entry_link(binding, card_id: str, base: str) -> str:
    """The topic page at the entry, for the notice's link. A room with no
    topic links the entry's own card.

    `binding` is the room's topic binding, `base` the home address with its `/go` prefix (`LINK_BASE_URL`).
    Returns the topic page alone when there is no card id, and "" with no
    home address, or with no topic and no card id.

        entry_link(binding, "note-1", "https://home/go")   # "https://home/go/topic/marge/quilt#note-1"
        entry_link(None, "note-1", "https://home/go")      # "https://home/go/card/note-1"
    """
    if not binding:
        return public(go_card({"card_id": card_id}), base) if card_id else ""
    link = public(go_topic(binding.bucket), base)
    return f"{link}#{quote(card_id, safe='')}" if link and card_id else link


def _counts_line(t: Callable[..., str], counts: Counts) -> str:
    """"6 messages, 2 photos, 1 link", from the parts above 0."""
    shown = []
    for part in PARTS:
        n = getattr(counts, part)
        if n:
            shown.append(t(f"topic_count_{part}_{'one' if n == 1 else 'other'}", n=n))
    return ", ".join(shown)
