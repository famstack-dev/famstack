"""The family diary's month page: its head, the days drawn by the timeline, and the empty diary.

    from memory_home import diary

    title, sheet = diary.sheet(answer, context, chat_server="simpson")

`answer` is the memory's overview of the diary (`diary` for the newest
month, `diary/2026-11` for one): the month, its entries, the counts of every
month and who recorded. The months and the days are drawn by
`memory_ui.timeline`, which knows no diary; this package adds what only the
diary knows: its words, the head with the month's facts, the entry as a row
and what an empty diary says.

    head.py    the kicker, the month as the title, and "9 entries so far · recorded by ..."
    empty.py   the getting-started text and the button into the Memories room
    page.py    the sheet that puts them together

Pure: no I/O. The room's address is built from the chat's server name the
caller reads.
"""

from memory_home.diary.page import sheet

__all__ = ["sheet"]
