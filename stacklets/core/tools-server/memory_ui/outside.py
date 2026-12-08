"""A link to the outside, drawn as the bookmark panel.

    panel(Outside("Open the page", "https://krusty.example/menu", "krusty.example",
                  "krusty.example/menu"))
    html = draw_panels(to_html(hold_links(text, "To read")), links_in(stored_text), "Open the page")

What is it?
    One drawing for every link to a page outside the memory: what pressing
    it does, the site's name and the address as a reader sees it, opening
    in a new tab. A bookmark's card page uses it for its link, and a
    note's page for each link under "To read", so the same kind of link
    looks the same wherever a card shows it.

How is the address written?
    Without scheme and `www.`, with encoded letters as letters
    (`/wiki/Streifenh%C3%B6rnchen` reads `/wiki/Streifenhörnchen`), and
    without control or direction characters, which could reorder what a
    reader sees. Only the shown address changes: the link keeps what was sent.

Why does the "To read" list pass through a placeholder?
    The markdown renderer (`text.to_html`) cannot draw a panel. The page
    replaces the list's link lines with a placeholder paragraph
    (`hold_links`), renders the markdown, and puts the panels in place of
    the paragraph (`draw_panels`). Only the page's body and a topic's
    entries do this, so the text a link preview reads never holds the
    placeholder. A line under the heading that is no link stays on the
    page, after the panels.

Debt: the pattern for a link line (`_LINK_ITEM`) and the list's bounds
(`links_in`, `hold_links`) are a second reader of the format that
`stack.cards.to_read.render_to_read` writes. A page test pins both.
Trigger: the list gets another line shape (a title, a note per link).
Then the reader moves next to `render_to_read` and this module imports it.

Pure: no I/O.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from html import escape
from urllib.parse import unquote, urlsplit

from stack.cards.sources import TO_READ_HEADING

__all__ = ["Outside", "address", "host", "panel", "translate_heading", "hold_links", "links_in", "draw_panels",
           "take_links"]

# A line of the note's "To read" list: `- <url>` (stack.cards.to_read writes it).
_LINK_ITEM = re.compile(r"^\s*[-*]\s+<?(https?://[^\s>]+)>?\s*$")


@dataclass(frozen=True)
class Outside:
    """The card's link to the outside, drawn as the wiki's bookmark panel:
    what pressing it does (`label`), where it goes, the site's name and the
    address as a reader sees it. A link with a `title` (a bookmark's) shows
    the title in place of the site's name; the address stays below it.

        Outside("Open the page", "https://krusty.example/menu", "krusty.example",
                "krusty.example/menu", title="Krusty's menu")
    """

    label: str
    href: str
    site: str
    address: str
    title: str = ""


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
    shown = unquote(split.netloc.removeprefix("www.") + split.path.rstrip("/"))
    # Control and direction characters (category C) could reorder the address.
    shown = "".join(c for c in shown if not unicodedata.category(c).startswith("C"))
    return shown or url


def panel(o: Outside | None) -> str:
    """The outside link as the wiki's bookmark panel: the order, the site,
    the address."""
    if o is None:
        return ""
    name = (f'<span class="bt-title">{escape(o.title)}</span>' if o.title
            else f'<span class="bt-site">{escape(o.site)}</span>')
    return (f'<a class="target" href="{escape(o.href)}" target="_blank" rel="noopener noreferrer">'
            f'<span class="bt-label">{escape(o.label)}</span>{name}'
            f'<span class="bt-address">{escape(o.address)} <span class="bt-arrow" aria-hidden="true">↗</span>'
            '</span></a>')


# Stands for the list in the markdown, then is replaced by the panels in the HTML.
_MARK = "FSTOREADPANELS"


def _section(text: str, heading: str) -> tuple[int, int] | None:
    """Where the list under `## <heading>` starts (at the newline before the
    heading) and ends (before the next `## `, or the text's end)."""
    start = text.find(f"\n## {heading}\n")
    if start < 0:
        return None
    end = text.find("\n## ", start + 1)
    return start, end if end >= 0 else len(text)


def translate_heading(text: str, heading: str) -> str:
    """The note's text with its stored heading `## To read` (English on
    disk) as `## <heading>`, for the page only."""
    return ("\n" + text).replace(f"\n{TO_READ_HEADING}\n", f"\n## {heading}\n", 1)[1:]


def links_in(text: str, heading: str = TO_READ_HEADING.removeprefix("## ")) -> list[str]:
    """The links of the list under `## <heading>`: the stored "To read" for
    the note's stored text, or the page's translated heading."""
    text = "\n" + text  # a heading on the first line has no newline before it
    found = _section(text, heading)
    if found is None:
        return []
    return [m[1] for line in text[found[0]:found[1]].split("\n") if (m := _LINK_ITEM.match(line))]


def hold_links(text: str, heading: str) -> str:
    """`text`, with its heading translated (`translate_heading`), with the
    list's link lines replaced by the placeholder paragraph. Lines of the
    list that are no link follow it. A list with no link stays as it is."""
    text = "\n" + translate_heading(text, heading)
    found = _section(text, heading)
    if found is None or not links_in(text, heading):
        return text[1:]
    start, end = found
    others = [line for line in text[start:end].split("\n")[2:] if line.strip() and not _LINK_ITEM.match(line)]
    return (text[:start] + f"\n## {heading}\n\n{_MARK}\n\n" + "\n".join(others) + text[end:])[1:]


def draw_panels(html: str, links: list[str], label: str) -> str:
    """`html` with the placeholder paragraph replaced by one panel per link."""
    panels = "".join(panel(Outside(label, url, host(url), address(url))) for url in links)
    return html.replace(f"<p>{_MARK}</p>", panels, 1) if panels else html


def take_links(text: str, heading: str) -> tuple[str, list[str]]:
    """`text` without the link lines of the list under `## <heading>`, and
    those links. A list left with nothing else loses its heading. A topic's
    entry draws the links itself, after its photos, as panels with the
    bookmarks' titles.

        >>> take_links("Words.\\n\\n## To read\\n\\n- <https://a.example/x>\\n", "To read")
        ('Words.\\n', ['https://a.example/x'])
    """
    text = "\n" + text
    found = _section(text, heading)
    links = links_in(text[1:], heading)
    if found is None or not links:
        return text[1:], []
    start, end = found
    others = [line for line in text[start:end].split("\n")[2:] if line.strip() and not _LINK_ITEM.match(line)]
    kept = f"\n## {heading}\n\n" + "\n".join(others) + "\n" if others else ""
    return (text[:start] + kept + text[end:])[1:], links
