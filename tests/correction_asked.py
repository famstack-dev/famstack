"""What a card's correction showed the model, read back for a test.

    card, replies = asked(classifier.saw_conversation)
    card["title"], replies      # ('Trip', ['Marge: it is Friday, not Thursday'])

A correction asks the model in steps (`stack.filing.correction.split`).
The first step's user message holds the card as filed and the replies
with their writer. Test fakes keep those messages, and a test reads them
back with `asked` to say what the model was shown.
"""

from __future__ import annotations

import json


def asked(messages: list[dict]) -> tuple[dict, list[str]]:
    """The card and the replies of the first step's `messages`."""
    content = messages[1]["content"]
    card = content.split("Filed card:\n", 1)[1]
    card = json.JSONDecoder().raw_decode(card)[0]
    replies = content.split("Reply to card:\n", 1)[1].splitlines()
    return card, replies


def todo_list(messages: list[dict]) -> str | None:
    """The topic's to-do list the first step showed, None when it showed none."""
    content = messages[1]["content"]
    if "Current to-do list:\n" not in content:
        return None
    return content.split("Current to-do list:\n", 1)[1].split("\n\nReply to card:", 1)[0]
