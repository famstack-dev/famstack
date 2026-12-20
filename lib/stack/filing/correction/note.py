"""note: a corrected note's reading, from the split correction's result.

    card = card_of(rebuild, prefer_tags=["camping"])
    result = await split.correct(classifier, {**card, "text": prior}, corrections, said=said, ...)
    reading = note_reading(result, rebuild, words=words, prior=prior, todos=True, model="qwen")

A corrected or edited note is corrected in three steps (`split`). The
archivist makes the model calls. This module holds the steps before and
after them, without I/O. `card_of` gives the card fields that the
correction starts from. `note_reading` gives the reading that the filing
core writes from the result.

The text is checked against the note's words. A text that the check
refuses keeps the text that the card shows, with the edits of people. A
to-do is kept only when a correction names one of its words. A wrong
item on a list is worse than a missing item.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from stack.cards.events import text_of
from stack.filing.file import Reading

from ..clean_words import kept_rebuilt
from .apply import substituted

if TYPE_CHECKING:
    from stack.filing.refile import Rebuild

    from .split import CardCorrection

__all__ = ["card_of", "corrections_of", "said_of", "note_reading", "summary_reading"]


def card_of(rebuild: "Rebuild", prefer_tags: list[str] | None) -> dict:
    """The card's fields that the correction starts from.

    The tags are only those that the room of the correction can see
    (``prefer_tags``), because the model must not see a private topic's
    name. The filing core puts the other tags back (`Refile.own_tags`).

        card_of(rebuild, ["camping"])
        # {'title': 'Campsite', 'tags': ['camping'], 'persons': ['homer'], 'date': '2026-11-20'}
    """
    card = {key: rebuild.fields.get(key) for key in ("title", "tags", "persons", "date")}
    tags = [str(t) for t in card.get("tags") or []]
    card["tags"] = [t for t in tags if t in prefer_tags] if prefer_tags is not None else tags
    card["persons"] = [str(p) for p in card.get("persons") or []]
    card["date"] = str(card["date"]) if card.get("date") else None
    return card


def corrections_of(rebuild: "Rebuild") -> list[str]:
    """The replies of `rebuild` with their writer, for the model.

    A hand edit of the text is not a reply: the text that the card shows
    (`Rebuild.current`) already holds it. A reply that a change of the
    record names is not read again, because the card holds what it
    changed. A later correction would otherwise bring back what a person
    removed since."""
    return [e.message() for e in rebuild.unread]


def said_of(rebuild: "Rebuild") -> str:
    """The words of the replies that the model reads for fields (`Rebuild.unread`)."""
    return text_of(rebuild.unread)


def note_reading(result: "CardCorrection", rebuild: "Rebuild", *, card: dict, words: str,
                 prior: str, todos: bool, model: str | None) -> Reading:
    """The reading of a corrected note from the split correction's `result`.

    ``card`` is the card as the correction read it (`card_of`). ``words`` are the note's words. ``prior`` is the clean version that
    the correction showed. ``todos`` is true when the correction asked
    for to-dos, which happens in a topic with a list.

    The text is checked (`_text_after`). A to-do is kept only when a
    correction names it (`_todos`). The reading is marked as corrected,
    because the filing core must keep its people and date as they are.

    A card of a group with a photo or a file keeps the summary and facts
    that follow its clean version. It also keeps the template that made
    them (`Rebuild.summary_template`), because a correction is about the
    person's words.

        note_reading(result, rebuild, words="lunch fri at 12", prior="Lunch on Friday at 12.",
                     todos=False, model="qwen").clean
        # 'Lunch on Friday at 1.' (a reply of `rebuild` says "it's at 1")
    """
    said = text_of(rebuild.events)
    clean, why = _text_after(result.text, rebuild, words=words, prior=prior, said=said,
                             refused=result.refused)
    items = list(result.changes.action_items)
    classification = {**result.fields, "summary": rebuild.summary, "facts": list(rebuild.facts),
                      "action_items": _todos(items, said) if todos else []}
    made_by = _made_by(result)
    if rebuild.summary_template:
        made_by["summary_template"] = rebuild.summary_template
    return Reading(classification, clean or None, why, made_by, model, result.template,
                   unknown=result.unknown, corrected=True, change=rebuild.change(card, result.fields))


def summary_reading(result: "CardCorrection", rebuild: "Rebuild", *, card: dict,
                    model: str | None) -> Reading:
    """The reading of a corrected card that shows a summary: a photo or a link.

    The summary is the card's text. A rewrite replaces it, and each fact
    of the card follows the changed values (`apply.substituted`). The
    photo or the page is not read again, because a correction of one
    field must change nothing else. The reading has no clean version. A
    rewrite that the split correction refused keeps the summary. The
    reading gives the reason, and the answer then says that the text
    stays.

        summary_reading(result, rebuild, model="qwen").classification["summary"]
        # 'Lisa painted the lighthouse.' (a reply said "Lisa painted it, not Bart")
    """
    facts = result.changes.fact_changes
    classification = {**result.fields, "summary": result.text or rebuild.summary,
                      "facts": [substituted(f, facts) for f in rebuild.facts], "action_items": []}
    why = f"{result.refused}; the card keeps the text it shows" if result.refused else ""
    return Reading(classification, None, why, _made_by(result), model,
                   result.template, unknown=result.unknown, corrected=True,
                   change=rebuild.change(card, result.fields))


def _made_by(result: "CardCorrection") -> dict:
    """The sidecar's `made` entry for the prompts of `result`.

    A rebuild with hand edits alone asks no model, so its template is ""
    and the sidecar names no correction prompt."""
    return {"conversation_template": result.template} if result.template else {}


# ── The text and the to-dos ───────────────────────────────────────────


def _todos(items: list, said: str) -> list:
    """The to-dos of the answer that the corrections name.

    An item is kept only when ``said`` holds one of its words with at
    least `_TODO_WORD` letters. ``said`` is the text of the corrections.
    The filter exists because the model also lists the note's own points.
    A wrong item on a list is worse than a missing item. The list's merge
    decides which kept items go on the list.

        _todos(["Call the campsite", "Bart helps"], said="call them")
        # ['Call the campsite']
    """
    spoken = {w.casefold() for w in re.findall(r"\w+", said)}
    return [i for i in items if isinstance(i, str) and i
            and any(w.casefold() in spoken for w in re.findall(r"\w+", i)
                    if len(w) >= _TODO_WORD)]


# The shortest word that ties a to-do to a correction, because short words
# such as "the", "at" and "to" are in nearly every sentence.
_TODO_WORD = 4


def _text_after(text: str | None, rebuild: "Rebuild", *, words: str, prior: str,
                said: str, refused: str = "") -> tuple[str, str]:
    """A corrected note's clean version, and the reason for a refusal.

    The reason is "" when the text is kept. A ``text`` is the model's
    rewrite. The rewrite is checked against the note's words
    (`clean_words.kept_rebuilt`). A value of the text that it starts
    from is no addition, because that text was filed or accepted already.

    No ``text`` changes no text. The card then keeps the text that it
    shows now, with the edits of people. That text is not checked,
    because people wrote or accepted it. A card without a text gets the
    clean version that the correction showed (``prior``).

    A rewrite that the check refuses also keeps the shown text. The
    reason says so. The note's words alone would lose the edits and every
    earlier correction. ``refused`` is the reason of the split
    correction's own check, which compares the rewrite with the shown
    text (`clean_words.rewrite_problems`); that refusal keeps the shown
    text in the same way.

        _text_after(None, rebuild, ...)   # (rebuild.current, "")
    """
    if refused:
        shown = rebuild.current or kept_rebuilt(words, prior, events=said)[0]
        return shown, f"{refused}; the card keeps the text it shows"
    if text:
        clean, why = kept_rebuilt(words, text, events=said, shown=rebuild.current or prior)
        if why and rebuild.current:
            return rebuild.current, f"{why}; the card keeps the text it shows"
        return clean, why
    if rebuild.current:
        return rebuild.current, ""
    return kept_rebuilt(words, prior, events=said)

