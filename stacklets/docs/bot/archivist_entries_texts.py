"""archivist_entries_texts: what a topic room says about its `entries` mode.

    from .archivist_entries_texts import topic_welcome, entries_switch_text

    topic_welcome("en", "grouped", display="Camping", minutes=30)
    entries_switch_text("de", "single", minutes=30)

A topic room works in one of two modes (`!config entries`): `single` files
each message at once, `grouped` collects messages in a row into one entry.
The welcome and the answer to a mode switch must describe the mode the room
is in now, so both live here, apart from the room and bot code, which are
past the size a reader can hold. The words are keys in `messages/archivist.yml`.

`minutes` is the admin's `topic_window_minutes`. At 0 each message is its own
note, so a `single` welcome leaves out the hint that offers `grouped`.
"""

from .archivist_texts import t

__all__ = ["topic_welcome", "entries_switch_text"]


def topic_welcome(lang: str, mode: str, *, display: str, minutes: int, link: str = "") -> str:
    """The welcome of a topic room in `mode` ("single" or "grouped").

    With a `link` to the topic's page the welcome shows it. Without one (the
    home address is not known yet) it names the wiki page, as the filed
    notice leaves out its "Open in" line.

    A `single` welcome ends with the line that offers `grouped`, unless
    `minutes` is 0, because then grouping is off for the whole instance.
    """
    page = (t(lang, "welcome_topic_page", display=display, link=link) if link
            else t(lang, f"welcome_topic_wiki_{mode}", display=display))
    text = t(lang, f"welcome_topic_{mode}", display=display, minutes=minutes, page=page)
    if mode == "single" and minutes > 0:
        text += "\n\n" + t(lang, "welcome_topic_single_hint")
    return text


def entries_switch_text(lang: str, mode: str, *, minutes: int) -> str:
    """The answer to `!config entries <mode>`: what the room does now and
    how to go back."""
    return t(lang, f"entries_switched_{mode}", minutes=minutes)
