"""person_tone.py: the one colour a person's avatar wears, on every page.

    tones = person_tone.tones(family)       # family: what `stack family` shows
    person_tone.tone(tones, "homer")        # "0": the first person of the list
    person_tone.tone(tones, "a-bot")        # "machine": not in the list

The tone is the person's place in the family list (the order of `stack
family`), counted from 0 and wrapped past `TONES`. Up to `TONES` people
therefore never share a colour, and a person keeps one colour on every page
because every page reads the same list. A hash of the id was tried first: it
gave two people of a family of five the same colour in most families.

The CSS maps a tone to a colour (`--tone-<n>` and `[data-tone]` in
`dashboard/tokens.css`); `TONES` is the number of those colours. Anyone not in
the list, a machine included, wears `MACHINE`, a quiet grey.

Every drawing of a person's avatar asks here, in Python. The scripts read the
tone the server sent (`GET /api/family`, the person's panel answer), except
the first run, whose people have no list yet and count `i % TONES` the same way.
"""

from __future__ import annotations

TONES = 7
MACHINE = "machine"


def tones(family: dict | None) -> dict[str, str]:
    """The tone of each person of `family`, by id; empty when the family is
    not known. A person without an id has no tone.

        tones({"people": [{"id": "homer"}, {"id": "marge"}]})   # {"homer": "0", "marge": "1"}
    """
    people = (family or {}).get("people") or []
    return {p["id"]: str(i % TONES) for i, p in enumerate(people) if p.get("id")}


def tone(of: dict[str, str], person_id: str) -> str:
    """The tone `person_id` has in `of` (from `tones`), `MACHINE` for anyone
    the family does not list."""
    return of.get(person_id, MACHINE)
