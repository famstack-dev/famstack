"""changes: a card's fields after a correction, with one guard for tags and people.

    corrected = named_changes(
        {"title": "Fuel receipt", "tags": ["vehicle", "shopping"], "persons": ["Homer"]},
        {"title": "Camper van fuel, March", "tags": {"add": ["travel"], "remove": ["shopping", "vehicle"]},
         "persons": {"remove": ["Homer"]}},
        said="The title is Camper van fuel, March. The tag shopping is wrong, it is travel.",
        people=[Person("homer", "Homer Simpson")])
    corrected.fields
    # {'title': 'Camper van fuel, March', 'tags': ['vehicle', 'travel'], 'persons': ['Homer']}
    corrected.changed     # ('title', 'tags')

The model answers what a correction changes (`extract`). This module
applies that answer to the card's fields (`apply` builds on it).

Most corrections are about a card's content, for example a wrong number
in a transcript. A model can still answer a field change that nobody
asked for, and a value that a person set is then lost without notice. So
every field has one guard: it changes only when the correction names it.

| Field | After the correction |
|---|---|
| title | The model's answer, when the correction holds that title or a word about the title ("call it", "Titel"). |
| date | The model's answer as `YYYY-MM-DD`, when the correction holds a date word: a number, a weekday, a month, "today", "gestern". |
| tags | The model's additions. A tag goes only when the correction names it, by its id or by a name in any language (`tag_names`). |
| persons | Each addition and each explicit removal (`{"remove": [...]}`) of a person that the correction names. |

Any other answer keeps the card's value. A correction names its writer
with `me`, `ich` or `mine`, or with another of their forms (`_WRITER`):
that names the writer, whom `writers` gives. "only me" or "only Marge and
Bart" also removes the others (`_ONLY`), because the correction names
them all at once. A whole list
of people in the answer only adds, because a person goes only by an
explicit remove. A person that the person files do not hold is not added.
`Corrected.unknown` names that person, because the reply tells the
writer. An answer that is not an object changes nothing.

The answer can give a list field as changes (`{"add": [...], "remove":
[...]}`) or as a whole list. A whole list is compared with the card's
list. The module is pure: it has no I/O and calls no model.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from stack.people import Person, resolve

__all__ = ["Corrected", "named_changes", "strings"]

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# The words by which the writer of a correction names themselves.
_WRITER = re.compile(r"(?<!\w)(?:me|mich|mir|ich|mine|meins)(?!\w)", re.IGNORECASE)
# The words by which a correction names its people as the only ones ("only me",
# "it is mine").
_ONLY = re.compile(r"(?<!\w)(?:only|just|alone|nur|allein|alleine|mine|meins)(?!\w)",
                   re.IGNORECASE)
# The words by which a correction talks about the card's title.
_TITLE_WORD = re.compile(
    r"(?<!\w)(?:title|titel|überschrift|heading|rename|renamed|called|call|"
    r"umbenennen|heißen|heissen|heißt|heisst|nenn|nenne|nennen)(?!\w)", re.IGNORECASE)
# The words by which a correction names a date.
_DATE_WORD = re.compile(
    r"\d|(?<!\w)(?:today|tomorrow|yesterday|heute|morgen|gestern|vorgestern|übermorgen|"
    r"date|datum|day|week|weekend|woche|wochenende|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"montag|dienstag|mittwoch|donnerstag|freitag|samstag|sonnabend|sonntag|"
    r"january|february|march|april|may|june|july|august|september|october|november|december|"
    r"januar|februar|märz|mai|juni|juli|oktober|dezember)(?!\w)", re.IGNORECASE)


@dataclass(frozen=True)
class Corrected:
    """A card's fields after a correction.

    ``fields`` holds the card's title, tags, persons and date after the
    correction. ``changed`` names the fields that differ from the filed
    card. ``unknown`` names the people that the answer added and that the
    person files do not hold.

        Corrected({"title": "BBQ", "tags": ["grill"], "persons": ["Marge"]}, ("tags",))
    """

    fields: dict
    changed: tuple[str, ...] = ()
    unknown: tuple[str, ...] = ()


def named_changes(filed: Mapping, answer: object, *, said: str,
                  people: Sequence[Person] = (),
                  tag_names: Mapping[str, Sequence[str]] | None = None,
                  writers: Sequence[str] = ()) -> Corrected:
    """The card `filed` with the changes of `answer`, after the guard.

    No field changes that `said` does not name: see the module's table.

    ``filed`` holds the card's ``title``, ``tags``, ``persons`` and
    ``date``. Its other keys pass through unchanged. ``answer`` is the
    model's answer to the correction. ``said`` is the text of the
    corrections without their writers (`stack.cards.events.text_of`).

    ``people`` are the person files. A person that the answer adds must be
    one of them. ``tag_names`` gives the other names of each tag, for
    example the name of the topic `vehicle` in each language. ``writers``
    are the names of the people who wrote the corrections; "me" names them.

        named_changes({"title": "BBQ", "tags": ["grill"], "persons": ["Marge"]},
                      {"title": "Grill party", "persons": {"remove": ["Marge"]},
                       "tags": {"add": ["party"]}},
                      said="call it Grill party").fields
        # {'title': 'Grill party', 'tags': ['grill'], 'persons': ['Marge']}
        # Marge stays and no tag comes, because the correction names neither.
    """
    fields = dict(filed)
    if not isinstance(answer, Mapping):
        return Corrected(fields)
    fields["title"] = _title(str(filed.get("title") or ""), answer.get("title"), said)
    fields["tags"] = _tags(strings(filed.get("tags")), answer.get("tags"), said, tag_names or {})
    fields["persons"], unknown = _persons(strings(filed.get("persons")), answer.get("persons"),
                                          said, people, writers)
    fields["date"] = _date(filed.get("date"), answer.get("date"), said)
    changed = tuple(k for k in ("title", "tags", "persons", "date")
                    if _differs(filed.get(k), fields[k]))
    if "date" not in filed and fields["date"] is None:
        del fields["date"]
    return Corrected(fields, changed, unknown)


# ── The fields ────────────────────────────────────────────────────────


def _title(title: str, answered: object, said: str) -> str:
    """The answer's title when the correction names it, else the card's.

    The correction names it when it holds the new title, or a word about
    the title.

        _title("Tent", "Lisa's tent", "call it Lisa's tent")    # "Lisa's tent"
        _title("Tent", "Lisa's tent", "Did Lisa pack it?")      # 'Tent'
    """
    if not isinstance(answered, str) or not answered.strip():
        return title
    named = _TITLE_WORD.search(said) is not None or _names(said, answered.strip())
    return answered.strip() if named else title


def _date(date: object, answered: object, said: str) -> object:
    """The answer's date when it is one (`YYYY-MM-DD`) and the correction
    names a date, else the card's."""
    is_date = isinstance(answered, str) and _ISO_DATE.match(answered) is not None
    return answered if is_date and _DATE_WORD.search(said) is not None else date


def _tags(tags: list[str], answered: object, said: str,
          tag_names: Mapping[str, Sequence[str]]) -> list[str]:
    """The card's tags with the answer's additions, without each removed
    tag that the correction names.

    A card's tag counts as answered when one of its names is in the
    answer. An added tag stays as the model wrote it. The write maps a
    topic's name to its id (`stack.filing.vocabulary.Vocabulary.topics`)."""
    def names(tag: str) -> list[str]:
        return [tag, *tag_names.get(tag, ())]

    def among(values: Sequence[str], tag: str) -> bool:
        return any(_holds(values, n) for n in names(tag))

    add, remove = _list_change(tags, answered)
    if isinstance(answered, list):
        add = [a for a in add if not any(_holds(names(t), a) for t in tags)]
        remove = [t for t in tags if not among(strings(answered), t)]
    kept = [t for t in tags
            if not (among(remove, t) and any(_names(said, n) for n in names(t)))]
    added: list[str] = []
    for tag in add:
        if not any(_holds(names(k), tag) for k in kept + added):
            added.append(tag)
    return kept + added


def _persons(persons: list[str], answered: object, said: str,
             people: Sequence[Person], writers: Sequence[str]) -> tuple[list[str], tuple[str, ...]]:
    """The card's people after the answer, and the added names that the
    person files do not hold.

    Each person changes only when the correction names that person, by a
    name or, for its writer, by "me". "only" with a person it names
    removes every other person. A name that the person files do not hold is not added.

        _persons(["Homer", "Marge", "Bart", "Lisa"],
                 {"remove": ["Marge", "Bart", "Lisa"]}, "only me", SIMPSONS, ["Homer"])
        # (['Homer'], ())
        _persons(["Homer"], ["Marge"], "Marge was there too", SIMPSONS, ["Homer"])
        # (['Homer', 'Marge'], ())
        _persons(["Bart"], {"add": ["Lisa"], "remove": ["Bart"]}, "Did Lisa paint it?",
                 SIMPSONS, ["Marge"])
        # (['Bart', 'Lisa'], ()): Bart goes only when the correction names him.
    """
    add, remove = _list_change(persons, answered)
    if isinstance(answered, list):
        remove = []  # A whole list only adds: a person goes only by an explicit remove.
    add = [n for n in add if _person_said(said, n, people, writers)]
    only = _ONLY.search(said) is not None and (
        _WRITER.search(said) is not None or any(_person_named(said, p.id, people) for p in people))
    remove = [n for n in remove if only or _person_said(said, n, people, writers)]
    kept = [p for p in persons if not _same_person_in(remove, p, people)]
    added: list[str] = []
    unknown: list[str] = []
    for name in add:
        person = resolve(name, list(people)) if people else None
        if person is None:
            unknown.append(name)
        elif not _same_person_in(kept + added, person.first_name, people):
            added.append(person.first_name)
    return kept + added, tuple(unknown)


# ── Reading the answer ────────────────────────────────────────────────


def _list_change(current: list[str], answered: object) -> tuple[list[str], list[str]]:
    """What the answer adds to and removes from a list field: its `add`
    and `remove`, or a whole list's difference to `current`."""
    if isinstance(answered, Mapping):
        return strings(answered.get("add")), strings(answered.get("remove"))
    if isinstance(answered, list):
        whole = strings(answered)
        return ([a for a in whole if not _holds(current, a)],
                [c for c in current if not _holds(whole, c)])
    return [], []


def strings(value: object) -> list[str]:
    """A list field's values as strings. A single string is a list of one.

        strings(["Lisa", " ", 7])     # ['Lisa', '7']
        strings("Lisa")               # ['Lisa']
    """
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [str(v).strip() for v in value if isinstance(v, (str, int)) and str(v).strip()]


# ── Whether the correction names it ───────────────────────────────────


def _names(said: str, name: str) -> bool:
    """Whether `name` stands in `said` as a word or phrase of its own.

    Case does not matter. The dashes and underscores of a tag id count as
    spaces."""
    return bool(re.sub(r"[-_]+", " ", name).strip()) and _phrase(name).search(said) is not None


def _phrase(name: str) -> re.Pattern[str]:
    """A pattern that finds `name` as a phrase of its own, in any case.

    Spaces, dashes and underscores between its words all match."""
    words = re.sub(r"[-_]+", " ", name).split()
    pattern = r"[\s\-_]+".join(re.escape(w) for w in words)
    return re.compile(rf"(?<!\w){pattern}(?!\w)", re.IGNORECASE)


def _holds(values: Sequence[str], value: str) -> bool:
    """Whether `values` holds `value`, in any case and with spaces, dashes or
    underscores between its words."""
    return _spaced(value) in {_spaced(v) for v in values}


def _spaced(value: str) -> str:
    return " ".join(re.sub(r"[-_]+", " ", value).casefold().split())


def _person_said(said: str, name: str, people: Sequence[Person], writers: Sequence[str]) -> bool:
    """Whether the correction names the person `name`: by one of their
    names ("Lenny was there too"), or by "me" when they wrote it."""
    return (_person_named(said, name, people)
            or (_WRITER.search(said) is not None and _same_person_in(writers, name, people)))


def _person_named(said: str, name: str, people: Sequence[Person]) -> bool:
    """Whether the correction names the person `name` is, by any of their names."""
    person = resolve(name, list(people)) if people else None
    names = person.all_names() if person else [name]
    return any(_names(said, n) for n in (*names, *([person.id] if person else [])))


def _same_person_in(names: Sequence[str], name: str, people: Sequence[Person]) -> bool:
    """Whether `names` holds the person `name` is, under any of their names."""
    person = resolve(name, list(people)) if people else None
    if person is None:
        return _holds(names, name)
    return any((resolve(n, list(people)) or Person("", "")).id == person.id for n in names)


def _differs(before: object, after: object) -> bool:
    if isinstance(before, list) or isinstance(after, list):
        return sorted(strings(before)) != sorted(strings(after))
    return (before or None) != (after or None)
