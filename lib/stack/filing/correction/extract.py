"""extract: step 1 of a correction, what the corrections name, as field changes.

    messages = extract_messages(card, ["Marge: not Bart, Lisa"], household=["Homer", "Lisa"])
    answer = await classifier.correction_changes(messages)
    changes = read_changes(answer)
    changes.persons_add, changes.persons_remove     # ('Lisa',), ('Bart',)

A person corrects a card with a reply in its thread. The model reads the
filed card and the replies, and answers only what the replies name:

    {"persons": {"add": [...], "remove": [...]}, "title": null, "date": null,
     "tags": {"add": [...], "remove": [...]},
     "content_fact_wrong": false, "fact_changes": [{"old": "...", "new": "..."}]}

The model does not write the card again. Plain code applies the changes
(`apply`), and a second call rewrites the text only when a fact in it is
wrong (`rewrite`). This split exists because a model that answers the
whole card again drifts: it rewrites a title, a tag or a text that nobody
named. A narrow answer leaves nothing to drift.

A question in the thread or a reply that confirms the card names no
change, so the answer is empty and the card stays as it is. An answer
that is not an object, or that lacks a key of the schema or gives one in
another shape, is unreadable (`read_changes` gives None), and the caller
then writes nothing. Part of an answer would apply part of a correction:
`{"persons": ["Lisa"]}` for "not Bart, Lisa" would add Lisa and keep
Bart. The module is pure: it builds the messages and reads the answer,
and the caller makes the model call.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from stack.ai.transcripts import fingerprint
from stack.filing.correction.changes import strings

__all__ = ["EXTRACT_TEMPLATE", "FactChange", "FieldChanges", "extract_messages", "read_changes"]

_SYSTEM = """You extract ONLY the explicit changes requested by a reply to a family card.
Return ONLY a valid JSON object matching this exact schema:
{
  "persons": {"add": [], "remove": []},
  "title": null,
  "date": null,
  "tags": {"add": [], "remove": []},
  "content_fact_wrong": false,
  "fact_changes": [{"old": "", "new": ""}]
}

Rules:
- Read who wrote the reply (the name before the colon, e.g. "Sam: ...").
- If the reply is a question (e.g. "Haben wir das schon überwiesen?", "are they open?") or confirms the card is already right ("passt so", "looks good"), return empty add/remove lists, null title, null date, content_fact_wrong: false, fact_changes: [].
- persons:
  - Only add or remove people explicitly named or referenced by pronoun.
  - "nicht für mich" / "not me" / "for X, not me": add X, remove the writer (the name before the colon). Never add the writer when they say "nicht für mich" or "not me".
  - "only me" / "nur ich": add the writer, remove all other current people on the card.
  - "X, nicht Y" / "X, not Y": add X, remove Y. Leave every other current person untouched.
  - Pick names from the household members list only.
- title: ONLY set when the reply explicitly asks for a new title (e.g. "Der Titel soll ... heißen", "the title should be ...", "rename it to ..."). Otherwise set null. Do NOT invent a new title when only a person or fact changes.
- date: ONLY set ("YYYY-MM-DD") when the reply explicitly states a new date for the card. Otherwise set null.
- tags: ONLY add or remove tags the reply explicitly names. Never invent or drop unmentioned tags.
- content_fact_wrong: set true ONLY when the reply says a fact in the card's text or summary is wrong (wrong weekday, time, price, number, author/painter, location) or adds a new content point. Set false when only metadata (persons, title, date, tags) changes and the text does not contradict the reply.
- fact_changes: when content_fact_wrong is true, list each changed value as {"old": "<old value present in card>", "new": "<new value>"}. If the card's title or text attributes something to the wrong person (e.g. "Zeichnung von Jo" and the reply says "Das hat Sam gemalt, nicht Jo"), set content_fact_wrong: true AND include {"old": "Jo", "new": "Sam"} in fact_changes. When content_fact_wrong is false, return []."""

# The rule added when the card's topic keeps a to-do list.
_TODOS = """- action_items: list each new to-do the reply asks to add, as plain words. Return [] when it asks for none. Never repeat an item of the current list."""

# A short hash of the step's prompt; the card's sidecar records it.
EXTRACT_TEMPLATE = fingerprint(_SYSTEM)


@dataclass(frozen=True)
class FactChange:
    """One value in the card's content that a correction changes, `old` to `new`."""

    old: str
    new: str


@dataclass(frozen=True)
class FieldChanges:
    """What the corrections name, as the model answered it.

    Every field is empty when the corrections name no change: a question,
    or a reply that confirms the card. ``content_fact_wrong`` says a fact
    in the card's text is wrong, and ``fact_changes`` names each value.
    ``action_items`` are the new to-dos, asked only when the card's topic
    keeps a list.

        FieldChanges(persons_add=("Lisa",), persons_remove=("Bart",))
    """

    persons_add: tuple[str, ...] = ()
    persons_remove: tuple[str, ...] = ()
    title: str | None = None
    date: str | None = None
    tags_add: tuple[str, ...] = ()
    tags_remove: tuple[str, ...] = ()
    content_fact_wrong: bool = False
    fact_changes: tuple[FactChange, ...] = ()
    action_items: tuple[str, ...] = ()


def extract_messages(card: Mapping, corrections: Sequence[str], *, household: Sequence[str],
                     kind: str = "note", current_list: str | None = None) -> list[dict[str, str]]:
    """The step 1 messages for `corrections` of `card`.

    ``card`` holds the filed card's ``title``, ``persons``, ``date``,
    ``tags`` and ``text`` (its clean version or its summary).
    ``corrections`` are the replies as `Correction.message` gives them,
    with their writer ("Marge: not Bart, Lisa"), in time order.
    ``household`` are the first names of the person files. ``kind`` names
    the card's kind for the model (`note`, `photo`, `bookmark`,
    `document`). ``current_list`` is the topic's to-do list; given, the
    step also asks for new to-dos.

        extract_messages({"title": "Bart's tent", "persons": ["Bart"]},
                         ["Marge: not Bart, Lisa"], household=["Bart", "Lisa"])
        # [{'role': 'system', ...}, {'role': 'user', 'content': 'Household members: ...'}]
    """
    payload = {
        "kind": kind,
        "title": str(card.get("title") or ""),
        "persons": [str(p) for p in card.get("persons") or []],
        "date": str(card.get("date") or ""),
        "tags": [str(t) for t in card.get("tags") or []],
        "text": str(card.get("text") or ""),
    }
    system = _SYSTEM
    lines = [f"Household members: {json.dumps(list(household), ensure_ascii=False)}",
             f"Filed card:\n{json.dumps(payload, ensure_ascii=False, indent=2)}"]
    if current_list is not None:
        system = f"{_SYSTEM}\n{_TODOS}"
        lines.append(f"Current to-do list:\n{current_list or '(empty)'}")
    lines.append("Reply to card:\n" + "\n".join(corrections))
    return [{"role": "system", "content": system},
            {"role": "user", "content": "\n\n".join(lines)}]


def read_changes(answer: object) -> FieldChanges | None:
    """The field changes of the model's step 1 `answer`; None when it is unreadable.

    The answer must hold every key of the schema in its shape: ``persons``
    and ``tags`` as ``{"add": [...], "remove": [...]}`` with strings,
    ``title`` and ``date`` as a string or null, ``content_fact_wrong`` as
    a boolean, ``fact_changes`` as a list of ``{"old", "new"}`` objects,
    and ``action_items``, when given, as a list of strings. Any other
    answer is unreadable: the model failed, and the caller writes nothing.

    The fact changes count only when ``content_fact_wrong`` is true,
    because the schema asks for them only then. The date is read as the
    model wrote it; `changes.named_changes` takes only `YYYY-MM-DD`.

        read_changes({**EMPTY, "persons": {"add": ["Lisa"], "remove": ["Bart"]}}).persons_add
        # ('Lisa',)
        read_changes({"persons": ["Lisa"]})     # None: a part of an answer
        read_changes("no")                      # None
    """
    if not isinstance(answer, Mapping) or not _whole(answer):
        return None
    persons, tags = answer["persons"], answer["tags"]
    facts = tuple(
        FactChange(str(f.get("old") or "").strip(), str(f.get("new") or "").strip())
        for f in answer["fact_changes"] if f.get("old") or f.get("new")
    ) if answer["content_fact_wrong"] else ()
    return FieldChanges(
        persons_add=tuple(strings(persons["add"])),
        persons_remove=tuple(strings(persons["remove"])),
        title=_text(answer["title"]),
        date=_text(answer["date"]),
        tags_add=tuple(strings(tags["add"])),
        tags_remove=tuple(strings(tags["remove"])),
        content_fact_wrong=answer["content_fact_wrong"],
        fact_changes=facts,
        action_items=tuple(strings(answer.get("action_items"))),
    )


def _whole(answer: Mapping) -> bool:
    """Whether `answer` holds every key of the schema, each in its shape."""
    return (all(_add_remove(answer.get(key)) for key in ("persons", "tags"))
            and all(key in answer and _text_or_null(answer[key]) for key in ("title", "date"))
            and isinstance(answer.get("content_fact_wrong"), bool)
            and isinstance(answer.get("fact_changes"), list)
            and all(isinstance(f, Mapping) and _text_or_null(f.get("old")) and _text_or_null(f.get("new"))
                    for f in answer["fact_changes"])
            and _texts(answer.get("action_items", [])))


def _add_remove(value: object) -> bool:
    """Whether `value` is a list change, ``{"add": [...], "remove": [...]}``."""
    return isinstance(value, Mapping) and _texts(value.get("add")) and _texts(value.get("remove"))


def _texts(value: object) -> bool:
    """Whether `value` is a list of strings."""
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def _text_or_null(value: object) -> bool:
    return value is None or isinstance(value, str)


def _text(value: object) -> str | None:
    """A string value, stripped; None for an empty one or another type."""
    return value.strip() or None if isinstance(value, str) else None
