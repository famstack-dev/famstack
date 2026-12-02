"""person_tone.py: the one colour a person's avatar wears, on every page.

    tone("homer")   # "3": the same on the dashboard, the profile, the
                    # activity list and the memory's pages

The tone is a hash of the person's id, so it never changes when people join,
leave or are listed in another order, and a page needs no roster to draw it.
The CSS maps a tone to a colour (`--tone-<n>` in `dashboard/tokens.css`);
`TONES` is the number of those colours. A machine's avatar is not a person's
and keeps `MACHINE`, a quiet grey.

Every drawing of a person's avatar asks here, in Python, and the scripts read
the tone the server sent (`GET /api/family`, the person's panel answer),
because a second rule in JavaScript would drift from this one.
"""

from __future__ import annotations

from hashlib import sha1

TONES = 7
MACHINE = "machine"


def tone(person_id: str) -> str:
    """The tone of a person, "0" to "6", from their id."""
    return str(int(sha1(person_id.encode()).hexdigest(), 16) % TONES)
