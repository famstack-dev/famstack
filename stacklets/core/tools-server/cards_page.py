"""The memory pages' files, and where a browser's reads and writes go.

This server renders the card pages (`/card/<card id>`) in `memory_ui`.
Their stylesheet and script (`memory_ui/static`) are served as they are.
There is no build step, and no request leaves the house. A browser's own
reads of the memory (`/card/api/<route>`) go to the memory stacklet's
cards API (`stacklets/memory/cards_api.py`) on the stack network. This
server passes them through. A browser never reaches the memory stacklet.

Each caller has its own list of the read routes it may pass, because they
are reached from different places:

    upstream("media/2026/11/x.pdf", {}, routes=BROWSER_ROUTES)  # a phone: passed
    upstream("tree/family", {}, routes=BROWSER_ROUTES)          # a phone: None
    upstream("tree/family", {}, routes=MAC_ROUTES)              # this Mac: passed

`/card/api` is open to every device on the home network. A browser there
reads only the pages' media and fonts (`BROWSER_ROUTES`), because the
pages render on the server. `/cards/api` is for the host's commands and is
published on this Mac only. It reads the whole store (`MAC_ROUTES`). The
pages' own reads on the stack network keep their list in
`memory_ui/memory_api/read.py`.

A change to a card (`PATCH /cards/api/cards/<card id>`) is passed on the
same way. It keeps the headers the memory stacklet decides it by: the
write token, the version it was read at, and who it is by. A read keeps its
token too, because the memory answers none without one but a font.

This server adds no token to a request of this Mac's door and checks none. The client brings
the token, and the memory stacklet refuses a request without it (`stack memory card edit`,
docs/memory-reference.md). A browser has no token. Core therefore reads a photo for a paired
device with its own token and the device's audience (`memory_ui/memory_api/browser_media.py`).

A page's own changes take another road: `PATCH /card/<card id>` and
`POST /card/<card id>/items` (`memory_ui/editing`). That door decides who
the editor is from the paired device and writes with the token core's
environment holds.

Pure: it is tested on its own, because it uses no web framework.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlencode

from stack.memory import CURATOR_URL as MEMORY_CARDS_URL

# The page the old address `/cards` answers (`forwarding_page`).
PAGE_DIR = Path(__file__).parent / "cards"
# The memory pages' files (`memory_ui/static`) and what they are. Anything
# else under /card/static is not one.
STATIC_DIR = Path(__file__).parent / "memory_ui" / "static"
_ASSETS = {"memory.css": "text/css", "memory.js": "text/javascript", "forward.js": "text/javascript",
           "edit.js": "text/javascript", "list.js": "text/javascript", "door.js": "text/javascript"}
# The memory API's read routes this Mac's commands may ask for, through
# `/cards/api` on the listener published on this Mac only: all of them.
MAC_ROUTES = re.compile(r"^(find|people|history|report|card/.+|cards/[^/]+|cards/[^/]+/versions"
                        r"|links/.+|pending|files/.+|tree/.+|paths(/.+)?|fonts/[\w.-]+\.woff2"
                        r"|media/[\w./%-]+|lists(/.+)?)$")
# The read routes a browser on the home network may ask for, through
# `/card/api`: a page's media (`memory_ui/addresses.media_address`) and
# fonts (`memory_ui/static/memory.css`), nothing else. Keep it that narrow,
# because every device in the house reaches it. A media file is read for the
# device's audience. The store's files, paths and sync state know no audience.
# SAFETY: core lends its token to the media reads this pattern lets through.
BROWSER_ROUTES = re.compile(r"^(fonts/[\w.-]+\.woff2|media/[\w./-]+)$")
# The routes a client may change, by method: one card by its id, and the
# card store's writes, and a change of the family's lists.
_WRITE_ROUTES = {"PATCH": re.compile(r"^cards/[^/]+$"), "POST": re.compile(r"^(commits|sync|lists/changes)$")}
# The request headers a request of this Mac's door is decided by, passed on as they came. A read
# of a card asks for markdown with `accept`.
# SAFETY: without the audience, a request would be made as the admin, who sees every card.
FORWARDED = ("authorization", "content-type", "if-match", "famstack-actor", "famstack-audience", "accept")


def asset(name: str) -> tuple[str, bytes] | None:
    """(content type, bytes) of one of the page's files, or None."""
    kind = _ASSETS.get(name)
    return (kind, (STATIC_DIR / name).read_bytes()) if kind else None


def upstream(path: str, query: dict[str, str], base: str = MEMORY_CARDS_URL, *,
             routes: re.Pattern[str]) -> str | None:
    """The memory API's URL for a read of `path`. None when `routes` does not hold it.

    `routes` is the caller's list, `MAC_ROUTES` or `BROWSER_ROUTES`.

    `path` goes into the address as it is. A `?`, `#` or `%` of a name must be encoded in it.

    - The door for this Mac encodes its path (`doors.py`), because a list's name can hold any character.
    - The pages encode the names in the path themselves (`memory_ui/reads.py`).
    - A browser's media file or font can come decoded. Its pattern lets through only letters, digits,
      `_`, `.`, `/` and `-`. None of these ends the path of an address."""
    path = path.strip("/")
    if ".." in path.split("/") or not routes.fullmatch(path):
        return None
    return f"{base}/{path}" + (f"?{urlencode(query)}" if query else "")


def write_upstream(method: str, path: str, base: str = MEMORY_CARDS_URL) -> str | None:
    """The memory API's URL for a change by `method` to `path`, or None if it is not one."""
    path = path.strip("/")
    route = _WRITE_ROUTES.get(method)
    if ".." in path.split("/") or route is None or not route.match(path):
        return None
    return f"{base}/{path}"


def forwarded(headers: Mapping[str, str]) -> dict[str, str]:
    """The headers of a client's request that go on to the memory API (`FORWARDED`)."""
    return {name: headers[name] for name in FORWARDED if name in headers}


def forwarding_page() -> bytes:
    """The page the old address `/cards` answers: its script
    (`memory_ui/static/forward.js`) goes on to the
    card's address, `/cards#card=note-0b6e2d91aa&q=grill` to
    `/card/note-0b6e2d91aa#q=grill`; `/cards` alone stays and says to
    open a card from its link in the chat, as there is no page for all
    cards. A card named by its file's path (`#card=homer/notes/grill.md`)
    goes to `/card/homer/notes/grill.md`, which `memory_ui.pages.landing` sends
    on to its id.

    Why in the browser: the card browser named the open card after the
    `#`, and a browser never sends that part to a server, so only a
    script on the page can read it.
    """
    return (PAGE_DIR / "forward.html").read_bytes()
