"""The shared context: who is who, for the part of the prompt every room shares.

Calibration fills the static part of the prompt with stable facts the
whole family shares: who is who, the family's lists, its topics. The model
passes those names on to the `stack` commands. Because of this, each is the
name that a command takes. A card goes by its id (`person-homer`), a list
by its name (`stack memory list show market`).

They are read from famstack's memory through its cards API. The cards API
is the read side of the card graph that memory's curator serves on the
stack network (`stacklets/memory/cards_api.py` in famstack): `GET /people`,
`GET /card/<id>` for a person's other names, `GET /find?type=` for the
lists and the topics. Memory can change how it keeps its cards, because
familiar reads no file of memory's and imports none of its code.

Only the family's own cards count, those in its shared folder. Nothing
from one person's folder and no archived list goes in, because every room
reads this prompt.

    lines = shared_context(CardsAPI.from_env())

Why the order is fixed: the lines come in a fixed order, sorted by card
id. The reason is the cache. The local AI engine serves the shared part of
the prompt from its cache only while it stays the same, byte for byte.

Worked example: the Simpsons' memory has four people, the family list
`family/lists/groceries.md` and the topic `family/school/topic.md`.
Lisa's own list `lisa/lists/presents.md` and the archived list
`family/lists/archive/vacation.md` stay out. `shared_context` gives:

    - person-bart: Bart Simpson
    - person-homer: Homer Simpson, also Homie, Dad
    - person-lisa: Lisa Simpson
    - person-marge: Marge Simpson, also Mom
    - list groceries: Groceries
    - topic-school: School
"""

from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request

__all__ = ["CARDS_URL", "EVERY", "SHARED", "TIMEOUT", "CardsAPI", "shared_context"]

# Where code in famstack's bot runner reaches memory's API, as famstack's
# own bots do: `MEMORY_API_URL`, else the curator on the stack network.
CARDS_URL = "http://stack-memory-curator:8090"
# The family's shared folder, famstack's `[core] shared_bucket` by default.
SHARED = "family"
TIMEOUT = 10.0
# Every card of a type: the most `/find` hands out in one answer.
EVERY = 200


class CardsAPI:
    """The reads familiar makes of famstack memory's cards API.

        api = CardsAPI("http://stack-memory-curator:8090")
        api.people()        # [{"id": "person-homer", "title": "Homer Simpson", ...}]

    A request the API does not answer raises `OSError` (`urllib.error.URLError`).
    """

    def __init__(self, url: str, *, timeout: float = TIMEOUT):
        self.url, self.timeout = url.rstrip("/"), timeout

    @classmethod
    def from_env(cls, environ=os.environ) -> CardsAPI:
        """The API at `MEMORY_API_URL`, else at `CARDS_URL` on the stack network."""
        return cls(environ.get("MEMORY_API_URL") or CARDS_URL)

    def people(self) -> list[dict]:
        """`GET /people`: every person card, as `{"id", "title", "path", ...}`."""
        return self._get("people")["people"]

    def card(self, card_id: str) -> dict:
        """`GET /card/<id>`: one card with its `meta`, such as its `aliases`."""
        return self._get(f"card/{urllib.parse.quote(card_id)}")

    def of_type(self, kind: str) -> list[dict]:
        """`GET /find?type=<kind>`: up to `EVERY` cards of a type, such as "list"."""
        return self._get("find", type=kind, limit=EVERY)["cards"]

    # ── Requests ──

    def _get(self, route: str, **query) -> dict:
        url = f"{self.url}/{route}" + (f"?{urllib.parse.urlencode(query)}" if query else "")
        with urllib.request.urlopen(url, timeout=self.timeout) as answer:
            return json.loads(answer.read())


def shared_context(api: CardsAPI, shared: str = SHARED) -> list[str]:
    """One line per person, family list and family topic, in that order.

    The lines are sorted by id. The reason is that the engine serves the
    prompt from its cache only while it stays the same, byte for byte.

    Only cards under `shared` count, and none under an `archive/` folder.
    A request the API does not answer raises `OSError`.

        shared_context(CardsAPI("http://stack-memory-curator:8090"))
        # ["- person-bart: Bart Simpson",
        #  "- person-homer: Homer Simpson, also Homie, Dad", ...,
        #  "- list groceries: Groceries", "- topic-school: School"]
    """
    def ours(card: dict, under: str = "") -> bool:
        return card["path"].startswith(f"{shared}/{under}") and "/archive/" not in card["path"]

    people = sorted(api.people(), key=lambda c: c["id"])
    lines = [_person(card, api.card(card["id"]).get("meta") or {}) for card in people]
    lines += [f"- list {c['name'].split('/', 1)[1]}: {c['title']}"
              for c in sorted(api.of_type("list"), key=lambda c: c["id"]) if ours(c, "lists/")]
    lines += [f"- {c['id']}: {c['title']}"
              for c in sorted(api.of_type("topic"), key=lambda c: c["id"]) if ours(c)]
    return lines


# ── Lines ──


def _person(card: dict, meta: dict) -> str:
    """`- person-homer: Homer Simpson, also Homie, Dad`: the id the commands
    take, the name, and the other names the family calls them."""
    also = [str(a) for a in meta.get("aliases") or [] if str(a) != card["title"]]
    return f"- {card['id']}: {card['title']}" + (f", also {', '.join(also)}" if also else "")
