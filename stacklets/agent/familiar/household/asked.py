"""What a message asks to change on a list, as far as rules can read it.

    says_bought("Butter und Eier hab ich.")                       # True: a tick
    left_out(["Milch"], "Pizza gekauft", ["Pizza Teig", "Milch"])  # ["Pizza Teig"]

A model picks the action and the items of a `change_list` call. The prompt
says that bought is a tick, and a model still removes or adds such items.
`list_tool` compares each call with the message before it runs, and a call
that contradicts the message changes nothing.

The rules only refuse a clear contradiction, because a refusal points the
model at another change. The model alone understands a message that asks for
several things, or that no rule reads. An item counts as named only by a
whole word of the message: "Milch" names "Milch 3%", never "Milchreis".

The words are in `phrases/<language>.toml`, under `[words]`.
"""

from __future__ import annotations

import re

from ..kernel import LANGUAGES

__all__ = ["already_open", "left_out", "means_everything", "names_list", "said_in_full",
           "says_bought", "unclear"]

_BOUGHT, _ADDS, _REMOVES, _NEGATED, _EVERYTHING, _GLUE, _SHOPPING, _EVERY_LIST = (
    re.compile(LANGUAGES.words(name), re.I)
    for name in ("bought", "adds", "removes", "negated", "everything", "glue", "shopping",
                 "every_list"))
_WORD = re.compile(r"[^\W\d_]{3,}")
# What German and English add to a word for its plural or case. It counts from
# a stem of four letters, because "Eis" is not "Eisen".
_INFLECTED = re.compile(r"(?:e|n|en|er|ern|s|es)")
_STEM = 4
# "Äpfel" is the plural of "Apfel".
_UMLAUTS = str.maketrans({"ä": "a", "ö": "o", "ü": "u"})


def says_bought(message: str) -> bool:
    """Whether the message only says that items are bought or done.

    >>> says_bought("Hak bitte Milch und Reis ab."), says_bought("Streich Milch von der Liste")
    (True, False)

    A message that also asks for an add or a remove gives False.
    A message with a "not" gives False too:

    >>> says_bought("Milch hab ich, wir brauchen noch Brot"), says_bought("I got no milk")
    (False, False)
    """
    return bool(_BOUGHT.search(message)) and not any(
        other.search(message) for other in (_ADDS, _REMOVES, _NEGATED))


def said_in_full(items: list[str], message: str) -> bool:
    """Whether the message says every word of each item.

    >>> said_in_full(["Milch", "Pizza Teig"], "Pizza Teig und Milch gekauft")
    True
    >>> said_in_full(["Pizza Teig"], "Pizza gekauft"), said_in_full(["Eis"], "Reis gekauft")
    (False, False)
    """
    said = _tokens(message)
    return all(any(_same(word, token) for word in said) for item in items for token in _tokens(item))


def already_open(items: list[str], open_items: list[str]) -> list[str]:
    """The open items that adding `items` would write a second time.

    >>> already_open(["Joghurt", "Eier"], ["Joghurt natur", "Milch"])
    ['Joghurt natur']
    """
    names = [words for item in items if (words := _words(item))]
    return [item for item in open_items if any(_naming(words, item) == words for words in names)]


def left_out(items: list[str], message: str, open_items: list[str]) -> list[str]:
    """The open items the message names and a call on `items` misses, when the call has
    an item that the message does not name. Empty when the call can be right.

    An item the message does not name is no fault by itself, because a person
    says "Klopapier" for "Toilettenpapier":

    >>> left_out(["Toilettenpapier", "Milch"], "Klopapier und Milch gekauft", ["Milch", "Toilettenpapier"])
    []

    The end of a compound names it, unless the word is an open item of its own:

    >>> left_out(["Hafermilch"], "Milch gekauft", ["Hafermilch", "Milch 3%"])
    []
    >>> left_out(["Hafermilch"], "Milch gekauft", ["Hafermilch", "Milch"])
    ['Milch']

    "All but milk" names the item that must stay. Such a message gives none:

    >>> left_out(["Reis"], "Alles gekauft außer Milch", ["Milch", "Reis"])
    []
    """
    said = _said(message)
    if not _asks_one_change(message) or all(_naming(said, item) for item in items):
        return []
    missing = [word for word in said if not any(_naming([word], item) for item in items)]
    missed = [item for item in open_items if _naming(missing, item)]
    if all(_naming(said, item) or _ends_a_compound(said, item) for item in items):
        return [item for item in missed if said_in_full([item], message)]
    return missed


def unclear(items: list[str], message: str, open_items: list[str]) -> dict[str, list[str]]:
    """The person's words that leave open which item is meant, each with the open items it fits.

    A word is unclear when a call on `items` picks one of the items it fits and
    leaves out another. An item said in full is clear and is no choice:

    >>> unclear(["Brot", "Pizza Käse"], "Brot und Pizza gekauft", ["Brot", "Pizza Käse", "Pizza Teig"])
    {'Pizza': ['Pizza Käse', 'Pizza Teig']}
    >>> unclear(["Pizza Käse"], "Pizza Käse gekauft", ["Pizza Käse", "Pizza Teig"])
    {}
    """
    if not _asks_one_change(message):
        return {}
    said, called = _said(message), {item.casefold() for item in items}
    written = {word.casefold(): word for word in _WORD.findall(message)}
    maybe = [item for item in dict.fromkeys(open_items)
             if item.casefold() not in called or not said_in_full([item], message)]
    found = {}
    for picked in maybe:
        names = list(dict.fromkeys(_naming(said, picked)))
        fits = [item for item in maybe if _naming(names, item) == names]
        if names and picked.casefold() in called and any(i.casefold() not in called for i in fits):
            found[" ".join(written.get(name, name) for name in names)] = fits
    return found


def means_everything(items: list[str], message: str) -> bool:
    """Whether a tick of `items` stands for "everything" in the message, which names none of them.

    >>> means_everything(["Milch", "Brot"], "Alles gekauft"), means_everything(["Milch"], "Milch, dann ist alles da")
    (True, False)
    """
    said = _said(message)
    return bool(_EVERYTHING.search(message)) and not any(_naming(said, item) for item in items)


def names_list(message: str, name: str, title: str) -> bool:
    """Whether the message names the list `name` with its `title`, or says "all lists".

    >>> names_list("Alles von der Drogerie gekauft", "drugstore", "Drogerie")
    True
    >>> names_list("Alles vom Einkauf hab ich", "groceries", "Groceries")
    True
    >>> names_list("Alles gekauft", "groceries", "Groceries")
    False
    """
    if _EVERY_LIST.search(message) or (_SHOPPING.search(message) and _SHOPPING.search(f"{name} {title}")):
        return True
    said = _said(message)
    return any(words and all(any(_starts(word, own) for word in said) for own in words)
               for words in (_said(name), _said(title)))


# ── Reading the message ─────────────────────────────────────────────────────

def _asks_one_change(message: str) -> bool:
    """Whether every item the message names is meant for the same change."""
    several = _ADDS.search(message) or (_BOUGHT.search(message) and _REMOVES.search(message))
    return not (several or _NEGATED.search(message) or _EVERYTHING.search(message))


def _said(message: str) -> list[str]:
    """The message's words that can name an item."""
    return [word for word in _words(message) if not _GLUE.fullmatch(word)]


# ── Comparing words ─────────────────────────────────────────────────────────

def _tokens(text: str) -> list[str]:
    """Every word and number of `text`, also the short ones."""
    return re.findall(r"\w+", text.casefold())


def _words(text: str) -> list[str]:
    return _WORD.findall(text.casefold())


def _naming(words: list[str], item: str) -> list[str]:
    """Those of `words` that are a word of `item`."""
    return [word for word in words if any(_same(word, own) for own in _words(item))]


def _ends_a_compound(said: list[str], item: str) -> bool:
    """Whether a word of `item` ends in one of the words `said`: "Hafermilch" for "Milch"."""
    return any(len(word) >= _STEM and own.endswith(word) for word in said for own in _words(item))


def _starts(word: str, own: str) -> bool:
    """Whether `word` is `own` or a compound that starts with it: "Drogerieliste" for "Drogerie"."""
    return _same(word, own) or (len(own) >= _STEM and word.startswith(own))


def _same(a: str, b: str) -> bool:
    """Whether two words are the same but for a plural or case ending."""
    short, long = sorted((a.translate(_UMLAUTS), b.translate(_UMLAUTS)), key=len)
    ending = long.removeprefix(short)
    return a == b or (len(short) >= _STEM and long.startswith(short)
                      and (not ending or bool(_INFLECTED.fullmatch(ending))))
