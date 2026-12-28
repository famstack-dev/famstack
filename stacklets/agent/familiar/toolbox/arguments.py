"""How a tool call's arguments read as text: words, items and whole names.

A model writes one array in several ways. Qwen3.5-9B sends it as a text that
holds JSON. Any model can put quotes around a word, or a line break inside
it. The command tool (`familiar.toolbox.tools`) and the typed tools read
these forms here, because a name must be the same item in both.

    texts_of(["Milk", None, "Eggs"])               # ["Milk", "Eggs"]
    whole_texts('["Joghurt natur", "Milch"]')      # ["Joghurt natur", "Milch"]
    args_line(["memory", "list", "show"], ["memory", "list", "show"], "stack")
    # "memory list show"
"""

from __future__ import annotations

import json
import re
import shlex

__all__ = ["args_line", "texts_of", "whole_texts"]

# A chat template's parameter tag that leaked into an argument's value.
_TEMPLATE_TAG = re.compile(r"^\s*<parameter=[^>]*>")


def texts_of(value) -> list[str] | None:
    """A named argument's value as texts, several for a list.

    An empty value and a flag's `true` give no text. The answer is None when
    the value is not text, a number or a list of them."""
    items = value if isinstance(value, list) else [value]
    if not all(v is None or isinstance(v, (str, int, float)) for v in items):
        return None
    texts = (_clean(v) for v in items
             if v is not None and not isinstance(v, bool))
    return [t for t in texts if t]


def whole_texts(value) -> list[str] | None:
    """An array's entries as whole texts, one for each entry, never split or joined.

    A plain text is one entry. An empty entry stays as "", because leaving it
    out would change what the call means. None when an entry is no text or number.

    >>> whole_texts(["Joghurt natur", '"Greek yogurt"', ""])
    ['Joghurt natur', 'Greek yogurt', '']
    >>> whole_texts('["Pizza Teig"]'), whole_texts("Pizza Teig")
    (['Pizza Teig'], ['Pizza Teig'])
    >>> whole_texts([True]) is None
    True
    """
    if isinstance(value, str):
        written = _written_list(_clean(value))
        value = [value] if written is None else written
    entries = value if isinstance(value, list) else [value]
    if any(isinstance(v, bool) or not isinstance(v, (str, int, float)) for v in entries):
        return None
    return [_whole(_clean(v)) for v in entries]


def args_line(value, texts: list[str], tool: str) -> str:
    """The line an `args` value stands for: its words (`texts`, read by
    `texts_of`) quoted and joined, a leading `tool` left out. A text that holds
    the list as JSON is read as the list, any other text is the line.

    >>> words = ["memory", "list", "tick", "groceries", "Joghurt natur"]
    >>> args_line(words, words, "stack")
    "memory list tick groceries 'Joghurt natur'"
    >>> words = ["stack", "memory", "capture", "The tent\\nis in the basement"]
    >>> args_line(words, words, "stack")
    "memory capture 'The tent is in the basement'"

    Quotes around a whole word go, because the runtime quotes each word itself:

    >>> words = ["memory", "list", "add", "groceries", '"Greek yogurt"']
    >>> args_line(words, words, "stack")
    "memory list add groceries 'Greek yogurt'"

    >>> text = '["memory", "list", "tick", "groceries", "Joghurt natur"]'
    >>> args_line(text, [text], "stack")
    "memory list tick groceries 'Joghurt natur'"
    """
    if isinstance(value, str) and (written := _written_list("\n".join(texts))) is not None:
        return args_line(written, texts_of(written) or [], tool)
    if not isinstance(value, list):
        return "\n".join(texts)
    words = [_whole(text) for text in texts]
    return shlex.join(words[1:] if words[:1] == [tool] else words)


# ── One text ────────────────────────────────────────────────────────────────

def _clean(value) -> str:
    return _TEMPLATE_TAG.sub("", str(value)).strip()


def _whole(text: str) -> str:
    """The text on one line, without quotes around all of it."""
    return _unquoted(" ".join(text.split())).strip()


def _written_list(text: str) -> list[str] | None:
    """The words of a text that holds a JSON list of texts; None for anything else."""
    if not text.startswith("["):
        return None
    try:
        words = json.loads(text)
    except ValueError:
        return None
    return words if all(isinstance(word, str) for word in words) else None


def _unquoted(word: str) -> str:
    """The word without one pair of quotes around all of it: `"Greek yogurt"`
    is `Greek yogurt`; `5" nails` stays as it is."""
    if len(word) > 1 and word[0] == word[-1] and word[0] in "\"'":
        return word[1:-1]
    return word
