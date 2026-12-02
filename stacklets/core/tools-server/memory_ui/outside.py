"""A link to the outside, drawn as the bookmark panel.

    panel(Outside("Open the page", "https://krusty.example/menu", "krusty.example",
                  "krusty.example/menu"))
    links_panels(text, label="Open the page")   # a note's "To read" list as panels

What is it?
    One drawing for every link to a page outside the memory: what pressing
    it does, the site's name and the address as a reader sees it, opening
    in a new tab. A bookmark's card page uses it for its link, and a
    note's page for each link under "To read", so the same kind of link
    looks the same wherever a card shows it.

How is the address written?
    Without scheme and `www.`, and with encoded letters as letters
    (`/wiki/Streifenh%C3%B6rnchen` reads `/wiki/Streifenhörnchen`). Only the
    shown address changes: the link keeps what was sent.

Pure: no I/O.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from html import escape
from urllib.parse import unquote, urlsplit

from stack.cards.sources import TO_READ_HEADING

__all__ = ["Outside", "address", "host", "panel", "hold_to_read", "draw_to_read"]

# A line of the note's "To read" list: `- <url>` (stack.cards.to_read writes it).
_LINK_ITEM = re.compile(r"^\s*[-*]\s+<?(https?://[^\s>]+)>?\s*$")


@dataclass(frozen=True)
class Outside:
    """The card's link to the outside, drawn as the wiki's bookmark panel:
    what pressing it does (`label`), where it goes, the site's name and the
    address as a reader sees it.

        Outside("Open the page", "https://krusty.example/menu", "krusty.example",
                "krusty.example/menu")
    """

    label: str
    href: str
    site: str
    address: str


def host(url: str) -> str:
    """The site of a link without `www.`; "" for what is no web link."""
    return urlsplit(url).netloc.removeprefix("www.") if url.startswith("http") else ""


def address(url: str) -> str:
    """The address as a reader sees it: no scheme, no `www.`, encoded
    letters as letters.

        >>> address("https://www.krusty.example/menu/")
        'krusty.example/menu'
        >>> address("https://de.wikipedia.org/wiki/Streifenh%C3%B6rnchen")
        'de.wikipedia.org/wiki/Streifenhörnchen'
    """
    split = urlsplit(url)
    return unquote(split.netloc.removeprefix("www.") + split.path.rstrip("/")) or url


def panel(o: Outside | None) -> str:
    """The outside link as the wiki's bookmark panel: the order, the site,
    the address."""
    if o is None:
        return ""
    return (f'<a class="target" href="{escape(o.href)}" target="_blank" rel="noopener noreferrer">'
            f'<span class="bt-label">{escape(o.label)}</span>'
            f'<span class="bt-site">{escape(o.site)}</span>'
            f'<span class="bt-address">{escape(o.address)} <span class="bt-arrow" aria-hidden="true">↗</span>'
            '</span></a>')


# Stands for the list in the markdown, then is replaced by the panels in the HTML.
_MARK = "FSTOREADPANELS"


def _links_of(section_text: str) -> list[str]:
    """The links of a note's "To read" list; [] when it has none."""
    start = section_text.find(f"\n{TO_READ_HEADING}\n")
    if start < 0:
        return []
    end = section_text.find("\n## ", start + 1)
    section = section_text[start:end if end >= 0 else len(section_text)]
    return [m[1] for line in section.split("\n") if (m := _LINK_ITEM.match(line))]


def hold_to_read(text: str, heading: str) -> str:
    """The note's text with "## To read" under `heading` (the stored heading
    is English), and its list of links held back for `draw_to_read`. A list
    that holds no link stays as it is. The stored card is not changed."""
    if not _links_of(text):
        return text.replace(f"\n{TO_READ_HEADING}\n", f"\n## {heading}\n", 1)
    start = text.find(f"\n{TO_READ_HEADING}\n")
    end = text.find("\n## ", start + 1)
    return text[:start] + f"\n## {heading}\n\n{_MARK}\n" + (text[end:] if end >= 0 else "")


def draw_to_read(html: str, text: str, label: str) -> str:
    """The page's HTML with the held list drawn as one panel per link of
    `text` (the note's stored text)."""
    panels = "".join(panel(Outside(label, url, host(url), address(url))) for url in _links_of(text))
    return html.replace(f"<p>{_MARK}</p>", panels, 1) if panels else html
