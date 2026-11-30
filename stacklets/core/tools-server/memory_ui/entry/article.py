"""One entry on a page: the shell that a topic's entries and the diary's month share.

    article("diary-v2", head=head_html, title="First recital", body=body_html,
            foot=foot_html, card_label="Card", anchor="id")
    # '<article class="entry" id="diary-v2"><header class="entry-head">...'

An entry is a card read in full on a page that lists many: a head (who, when,
what kind), the title as a link to the card's page, the body, and a foot with
the page's own links and, at its right end, the link to the card: the card icon
and one short word, small and grey, because the title already links the card. This function draws that frame and nothing inside it. Each page
supplies the parts as HTML, because what an entry shows differs: a topic's
entry has the AI's mark and a fold of messages, the diary's has a recording,
the gist and the quotes.

Why one shell: the topic page and the diary month drew the same frame twice.
The card's link, the title and the foot's closing link live here, so a
change to how an entry looks changes both pages.

The anchor is the attribute that names the entry. A topic keeps `data-entry`.
The diary uses `id`, so `/memory/diary/2026/11#<card id>` lands on the entry.

Pure: no I/O. `head`, `body` and `foot` are HTML the caller has escaped.
"""

from __future__ import annotations

from html import escape

from memory_ui.addresses import card_address
from memory_ui.frame import icon

__all__ = ["article"]


def article(card_id: str, *, head: str, title: str, body: str, foot: str, card_label: str,
            anchor: str = "data-entry") -> str:
    """The entry of the card `card_id` as an `<article>`. `anchor` is the
    attribute that holds the id (`data-entry` or `id`); `title` is plain text
    and is escaped here; `card_label` is the word beside the card icon in the foot's link.

        article("diary-v8", head="<span>Bart</span>", title="An A", body="<p>Got an A.</p>",
                foot="", card_label="Card", anchor="id")
    """
    href = escape(card_address(card_id))
    return (f'<article class="entry" {anchor}="{escape(card_id)}">'
            f'<header class="entry-head">{head}</header>'
            f'<h3 class="entry-title"><a class="internal" href="{href}">{escape(title or card_id)}</a></h3>'
            f'{body}<div class="entry-foot">{foot}'
            f'<a class="entry-card internal" href="{href}">{icon("card", 13)}{escape(card_label)}</a>'
            f'</div></article>')
