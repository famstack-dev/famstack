"""What an empty diary says: how to start one, and a button into the Memories room.

    empty(context, chat_server="simpson")

The diary is written from the Memories room of the family chat, so a
family with no entry yet needs the room more than a page. The button opens
the room by its alias (`#memories:<chat server name>`) on matrix.to, which
hands it to the chat app the phone has. Without a chat server name there is
no address, and the page shows the text without the button.

Pure: no I/O.
"""

from __future__ import annotations

from html import escape

from memory_home.frame import page_head
from memory_home.items import Context
from memory_home.words import words

__all__ = ["empty", "room_address"]

# The alias of the room the diary is written from.
ROOM_ALIAS = "memories"


def room_address(chat_server: str) -> str:
    """The Memories room's address for the chat server named `chat_server`, "" for none.

        room_address("simpson")   # 'https://matrix.to/#/%23memories:simpson'
    """
    return f"https://matrix.to/#/%23{ROOM_ALIAS}:{chat_server}" if chat_server else ""


def empty(context: Context, *, chat_server: str) -> tuple[str, str]:
    """(the tab's title, the sheet) of a diary with no entry."""
    w = words(context.language)["diary"]
    head = page_head("diary", w["kicker"], w["empty_title"], escape(w["empty_lead"]))
    intro = escape(w["start_intro"]).replace("{room}", f'<b>{escape(w["room"])}</b>')
    hints = "".join(f"<li>{escape(hint)}</li>" for hint in w["start_hints"])
    address = room_address(chat_server)
    button = (f'<p><a class="btn" href="{escape(address)}">{escape(w["open_room"])}</a></p>'
              if address else "")
    start = (f'<section class="start"><p>{intro}</p><ul>{hints}</ul><p>{escape(w["start_end"])}</p>{button}</section>')
    return w["empty_title"], f'<article class="sheet home diary">{head}{start}</article>'
