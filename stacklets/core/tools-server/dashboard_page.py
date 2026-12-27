"""The dashboard's page: its widgets in their shells, and what it loads.

A first version of the dashboard RFC-001 describes, smaller on purpose. It
is one page in core's tools server with one widget (`activity_widget.py`),
rather than a stacklet of its own. The dashboard can later get its own
stacklet (`stacklets/dashboard/`, RFC-001). This module, the widget modules
and `dashboard/` then move there. The access rule's prefix goes with them.

The page is served with every widget already rendered, because it must read
complete without JavaScript. Each widget's script then enhances it
(`dashboard/widgets/README.md` has the contract). Its files are served as
they are, with no build step. Nothing is loaded from outside the house. The
fonts are the memory's, read through the memory's cards API.

Pure: nothing here needs a web framework. It is tested through the server's
routes.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from html import escape
from pathlib import Path
from string import Template
from typing import TYPE_CHECKING

import family_view
from stack import links

if TYPE_CHECKING:
    from devices import Looking, Who

PAGE_DIR = Path(__file__).parent / "dashboard"

# The page's files and what they are. Anything else under /static is not one.
_ASSETS = {
    "tokens.css": "text/css", "dashboard.css": "text/css",
    "widgets/fs-widget.css": "text/css", "widgets/fs-widget.js": "text/javascript",
    "widgets/fs-activity.css": "text/css", "widgets/fs-activity.js": "text/javascript",
    "widgets/fs-stack.css": "text/css", "widgets/fs-stack.js": "text/javascript",
    "widgets/fs-status.css": "text/css", "widgets/fs-status.js": "text/javascript",
    "widgets/service-cards.js": "text/javascript",
    "live.js": "text/javascript",
    "scripts-run.js": "text/javascript",
    "family-bar.js": "text/javascript",
    "first-run.js": "text/javascript", "first-run.css": "text/css",
    "setup.css": "text/css", "setup-page.js": "text/javascript",
    "ai-step.js": "text/javascript", "first-words.js": "text/javascript",
    "copy-value.js": "text/javascript", "sign-in-guide.js": "text/javascript", "devices.js": "text/javascript",
    "allow-step.js": "text/javascript",
    "profile.js": "text/javascript", "profile.css": "text/css",
}
# The components the page builds with (`dashboard/components/`), each served
# under its own name; the gallery beside them is not one.
_COMPONENT = re.compile(r"^components/[a-z-]+\.(js|css|json)$")
_KINDS = {"js": "text/javascript", "css": "text/css", "json": "application/json"}
_FONT = re.compile(r"^[\w.-]+\.woff2$")
SIZES = ("small", "medium", "large")

# The page's own words. The greeting addresses the household the way each
# language does: English by its plural ("Simpsons"), German as "Familie
# Simpson"; `{name}` is that form, set in emphasis.
_PAGE_WORDS = {
    "en": {"title": "Dashboard", "welcome": "Welcome home.", "welcome_named": "Welcome home, {name}",
           "lede": "This Mac is now your family's own server: the chat runs on it, and what you "
                   "add next (photos, letters, memories) stays in this house too.",
           # On the home address the page is read on a phone or another
           # computer, where "This Mac" would name the wrong device.
           "lede_home": "The Mac at home is your family's own server: the chat runs on it, and what "
                        "you add next (photos, letters, memories) stays in this house too.",
           "lede_before_chat": "This Mac is now your family's own server. Start the chat below; "
                               "it and what you add next (photos, letters, memories) stay in this "
                               "house.",
           "doors_label": "Open",
           "doors": {"memory": "Family memory", "photos": "Photos", "docs": "Documents"}},
    "de": {"title": "Übersicht", "welcome": "Willkommen zu Hause.",
           "welcome_named": "Willkommen zu Hause, {name}",
           "lede": "Dieser Mac ist jetzt euer Familienserver. Der Chat läuft hier, und alles, was ihr als Nächstes "
                   "hinzufügt (Fotos, Briefe, Erinnerungen), bleibt ebenfalls bei euch zu Hause.",
           "lede_home": "Der Mac zu Hause ist euer Familienserver. Auf ihm läuft der Chat, und alles, was ihr als "
                        "Nächstes hinzufügt (Fotos, Briefe, Erinnerungen), bleibt bei euch zu Hause.",
           "lede_before_chat": "Dieser Mac ist jetzt euer Familienserver. Starte unten den Chat. Der Chat und alles, "
                               "was ihr danach hinzufügt (Fotos, Briefe, Erinnerungen), bleiben bei euch zu Hause.",
           "doors_label": "Öffnen",
           "doors": {"memory": "Familiengedächtnis", "photos": "Fotos", "docs": "Dokumente"}},
}

# The doors' icons, drawn like the prototype's (stroke, 24 px grid).
_ICONS = {
    "docs": '<path d="M3 13h5l2 3h4l2-3h5"/><path d="M5.5 5h13L21 13v6H3v-6z"/>',
    "memory": '<rect x="3" y="3" width="7.5" height="9" rx="2"/><rect x="13.5" y="3" width="7.5" '
              'height="5" rx="2"/><rect x="13.5" y="11" width="7.5" height="10" rx="2"/>'
              '<rect x="3" y="15" width="7.5" height="6" rx="2"/>',
    "photos": '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="1.8"/>'
              '<path d="M3 17l5-4 4 3 3-2 6 4"/>',
}
# The doors, the memory first. The chat has none: it is the Element app.
_DOOR_ORDER = ("memory", "photos", "docs")


# ── The page ──────────────────────────────────────────────────────────────

def page(widgets: list[str], *, base: str, language: str, who: Who, looking: Looking,
         family: dict | None = None, chat_runs: bool = True,
         doors: dict[str, str] | None = None, settings: str = "") -> bytes:
    """The dashboard for `who` (`devices.Who`): the family as pills, its
    welcome, and `widgets` (each a shell's HTML) in its slots.

    `settings` is the cog at the top right that opens the setup
    (`status_pills` writes it), "" off the Mac's address.

    `doors` maps a service id to its link, for running services only.
    `family` is what `stack family` shows, None when the host API did not
    answer. Only the Mac's address (`who.here`) gets the first run and the
    hint to pick one's name (`family_view.device_data`).

    `looking` is what `devices.looking` makes of `who`. It holds the top
    bar's name on the right: the paired device's person ("Homer Simpson") or a shared
    device's name ("Living room"). It holds the links beside it ("Your
    devices" and "Add a device" on a person's paired device). It holds the
    name the welcome greets ("Welcome home, Homer.").

    While the family is known to be empty the same page on the Mac's
    address is the first run: `first-run.js` sets the family up over it,
    and the page enters when the family is in. Without JavaScript the page
    says how to do it instead. The home address has no first run, because
    it takes no change (`access.mac_only`).
    """
    words = _PAGE_WORDS["de" if language == "de" else "en"]
    first_run = who.here and family_view.is_empty(family)
    device = family_view.device_data(who)
    template = Template((PAGE_DIR / "index.html").read_text(encoding="utf-8"))
    return template.substitute(
        lang=language, base=base, title=escape(words["title"]),
        looking=_who(looking.name, own=who.kind == "person")
                + _menu(looking.menu) + (settings if who.here else ""),
        first_run=" data-first-run" if first_run else "",
        first_run_head=_first_run_head(base) if first_run else "",
        pills=family_view.pills(family, language, picker=device is None),
        welcome=welcome((family or {}).get("name", ""), language, chat_runs=chat_runs,
                        person=looking.greeting, here=who.here, doors=doors or {})
                + (_noscript(language) if first_run else ""),
        page_data=family_view.page_data(language, base, device),
        widgets="\n".join(widgets)).encode()


def _who(name: str, *, own: bool) -> str:
    """The top bar's name on the right, "" for none. A person's own device
    links it to their profile (`/dashboard/me`), which `family-bar.js`
    opens as the pill panel under the top bar; a shared device's name
    links nowhere, because it has no profile."""
    if not name:
        return ""
    said = f'<span class="who">{escape(name)}</span>'
    return f'<a class="who-link" href="/dashboard/me">{said}</a>' if own else said


def _menu(links: Sequence[tuple[str, str]]) -> str:
    """The top bar's links beside the name, "" for none."""
    if not links:
        return ""
    return ('<nav class="who-menu">' + "".join(
        f'<a class="fs-link" href="{escape(href)}">{escape(label)}</a>' for label, href in links)
        + "</nav>")


# What the first run draws with, besides what every page loads.
_FIRST_RUN_STYLES = ("components/brand.css", "components/moment.css",
                     "components/family-editor.css", "first-run.css")


def _first_run_head(base: str) -> str:
    links = "".join(f'<link rel="stylesheet" href="{base}/static/{name}">\n  '
                    for name in _FIRST_RUN_STYLES)
    return links + f'<script type="module" src="{base}/static/first-run.js"></script>'



def _noscript(language: str) -> str:
    return f'<noscript><p class="first-run-noscript">{_e(family_view.WORDS[family_view.language(language)]["noscript"])}</p></noscript>'



def welcome(owner: str, language: str, *, chat_runs: bool = True, person: str = "",
            here: bool = True, doors: dict[str, str] | None = None) -> str:
    """The welcome: the greeting, the lede and the doors.

    `doors` maps a service id to its link, one door for each.

    The greeting names `person` when the device is theirs, else the
    household `owner`. Off the Mac's address (`here` False) the lede calls
    the Mac "the Mac at home", because the reader holds another device.
    Before the chat runs, the sentence on what the Mac is does not say it
    does. It carries the one for after. The setup widget puts that one in
    when the chat comes up. The page needs no reload."""
    words = _PAGE_WORDS["de" if language == "de" else "en"]
    shown = [d for d in _DOOR_ORDER if (doors or {}).get(d)]
    open_doors = "".join(
        f'<li><a class="door" href="{_e(doors[d])}"><span class="door-icon" aria-hidden="true">'
        f'<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" '
        f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{_ICONS[d]}</svg></span>'
        f'<b class="door-title">{_e(words["doors"][d])}</b></a></li>' for d in shown)
    lede = words["lede" if here else "lede_home"]
    later = "" if chat_runs else f' data-once-chat-runs="{_e(lede)}"'
    return (f'<h1 class="greeting">{greeting(owner, language, person=person)}</h1>'
            f'<p class="lede"{later}>{_e(lede if chat_runs else words["lede_before_chat"])}</p>'
            + (f'<ul class="doors" aria-label="{_e(words["doors_label"])}">{open_doors}</ul>'
               if shown else ""))


def greeting(owner: str, language: str, *, person: str = "") -> str:
    """"Welcome home, <em>Simpsons.</em>", as HTML, or "Welcome home,
    <em>Homer.</em>" for `person`, the first name of the person the device
    is paired as; without a name, no hole in it. The served page cannot
    know the time on the device, so the greeting by time of day is
    `family-bar.js`'s, for the same name."""
    words = _PAGE_WORDS["de" if language == "de" else "en"]
    name = person or family_view.called(owner, language)
    if not name:
        return _e(words["welcome"])
    return words["welcome_named"].format(name=f"<em>{_e(name)}.</em>")


def shell(view: dict, content: str, *, name: str, size: str = "", refresh: int = 60) -> str:
    """A widget in its shell, the frame every widget shares: its title,
    its link, and the parts for its states (content, empty, error,
    loading). `view` is the widget's view (its `state`, `src` and words),
    `content` its rendered content, `name` its element (`activity` is
    `<fs-activity>`). `size` fixes the widget's size instead of measuring
    its slot."""
    see_all = view.get("see_all")
    link = (f'<a class="fs-link" data-show="{see_all["show"]}" href="{_e(see_all["href"])}">'
            f'{_e(see_all["label"])}</a>') if see_all else ""
    sized = f' size="{size}"' if size in SIZES else ""
    return (
        f'<fs-widget class="fs-widget" data-widget="{name}" state="{view["state"]}" '
        f'src="{_e(view["src"])}" refresh="{refresh}"{sized}>'
        f'<header class="fs-head"><h2 class="fs-title">{_e(view["title"])}</h2>{link}</header>'
        f'<div class="fs-content" data-state="content">{content}</div>'
        f'<p class="fs-empty" data-state="empty">{_e(view["empty"])}</p>'
        f'<div class="fs-error" data-state="error" role="alert"><p>{_e(view["error"])}</p>'
        f'<a class="fs-retry" href="{_e(view["retry_href"])}">{_e(view["retry"])}</a></div>'
        '<div class="fs-skeleton" data-state="loading" aria-hidden="true">'
        '<span></span><span></span><span></span></div>'
        '</fs-widget>')


def asset(path: str) -> tuple[str, bytes] | None:
    """(content type, bytes) of one of the page's files, or None."""
    kind = _ASSETS.get(path)
    if kind is None and _COMPONENT.match(path) and (PAGE_DIR / path).is_file():
        kind = _KINDS[path.rsplit(".", 1)[1]]
    return (kind, (PAGE_DIR / path).read_bytes()) if kind else None


# ── What a request asks for ──────────────────────────────────────────────

def language_of(accept_language: str) -> str:
    """German for a browser that asks for it first, else English, as the
    card browser decides."""
    first = accept_language.split(",", 1)[0].strip().lower()
    return "de" if first.startswith("de") else "en"


def limit_of(value: str | None, default: int, most: int) -> int:
    try:
        return max(1, min(int(value or default), most))
    except ValueError:
        return default


def card_link(link_prefix: str):
    """The link of a card on the dashboard: its persistent `/go` link, or ""
    for a card with no stable link (a topic, a hand-written page).

    `card` is a card as the memory's history names it, with the logical
    `link` the memory made for it (`stack.links.go_page`). The link lands
    on the card's page, which reads the memory as it is this second, so
    the same link serves this Mac and every other device in the house.
    Every card link on the dashboard is made here.

        >>> card_link("go")({"id": "note-7f3a9c21e4", "link": "/note-7f3a9c21e4"})
        '/go/card/note-7f3a9c21e4'
        >>> card_link("go")({"id": "family/camping.md", "link": ""})
        ''
    """
    return lambda card: links.public(card.get("link") or "", f"/{link_prefix}")



def font_url(base: str, name: str) -> str | None:
    """The cards API's URL of one of the memory's fonts, or None for anything else."""
    return f"{base}/fonts/{name}" if _FONT.match(name) else None


def _e(text: str) -> str:
    return escape(str(text), quote=True)
