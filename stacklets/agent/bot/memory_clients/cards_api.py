"""The agent's reads of the memory's cards API: for the shared prompt, and for one room.

    shared_context(CardsAPI.from_env())                  # the lines every room shares
    CardsAPI.from_env().for_room(("homer", "marge"))     # `RoomCards`: what these two may read
    match_person("Marge", CardsAPI.from_env().family())  # everyone the name "Marge" fits

Each read says who will see the answer (`audience=homer,marge`), and the API
leaves out what they may not all read. The agent's token gets no answer
without an audience. A read for the whole family names the shared folder
(`Famstack-Audience: family`). The API then answers with that folder's cards alone.

Calibration fills the static part of the prompt with the shared context.
These are stable facts the whole family shares: who is who, the family's lists, its topics. The model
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
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterable
from functools import cached_property

from stack import memory, people, vault
from stack.agent_audience import audience_of

__all__ = ["EVERY", "TIMEOUT", "CardsAPI", "RoomCards", "match_person", "named_people", "shared_context"]

TIMEOUT = 10.0
# Every card of a type: the most `/find` hands out in one answer.
EVERY = 200


class CardsAPI:
    """The reads familiar makes of famstack memory's cards API.

        api = CardsAPI("http://stack-memory-curator:8090", token=token)
        api.people()        # [{"id": "person-homer", "title": "Homer Simpson", ...}]

    `token` is the agent's token of the memory. `shared` is the family's shared
    folder in the memory (`[core] shared_bucket`), and the audience of every
    read that names no other. A request the API does not answer, or refuses,
    raises `OSError` (`urllib.error.URLError`).
    """

    def __init__(self, url: str, *, token: str, shared: str = vault.DEFAULT_SHARED_BUCKET, timeout: float = TIMEOUT):
        self.url, self.shared, self.timeout = url.rstrip("/"), shared, timeout
        self._token = token

    @classmethod
    def from_env(cls, environ=os.environ) -> CardsAPI:
        """The API at `MEMORY_API_URL`, else at `CURATOR_URL` on the stack network.

        `MEMORY_AGENT_TOKEN` is the token, and `SHARED_BUCKET` names the shared folder."""
        return cls(environ.get("MEMORY_API_URL") or memory.CURATOR_URL,
                   token=environ.get("MEMORY_AGENT_TOKEN", ""),
                   shared=environ.get("SHARED_BUCKET") or vault.DEFAULT_SHARED_BUCKET)

    def people(self) -> list[dict]:
        """`GET /people`: every person card in the shared folder, as `{"id", "title", "path", ...}`."""
        return self.get("people")["people"]

    def family(self) -> list[dict]:
        """Every person as `people()` gives them, with their card's `meta`, sorted by card id.

        `meta` holds the `aliases` and the chat `account`. A person without an
        account has none there. One request for each person, because
        `GET /people` leaves `meta` out."""
        return [{**card, "meta": self.card(card["id"]).get("meta") or {}}
                for card in sorted(self.people(), key=lambda c: c["id"])]

    def card(self, card_id: str) -> dict:
        """`GET /card/<id>`: one card with its `meta`, such as its `aliases`."""
        return self.get(f"card/{urllib.parse.quote(card_id)}")

    def of_type(self, kind: str) -> list[dict]:
        """`GET /find?type=<kind>`: up to `EVERY` cards of a type, such as "list"."""
        return self.get("find", type=kind, limit=EVERY)["cards"]

    def for_room(self, people: Iterable[str]) -> RoomCards | None:
        """The memory as `people` may all read it, or None when nobody is named.

        The names are written as the host API's commands get them
        (`stack.agent_audience`), because a brief and a command must read
        the same cards.
        """
        audience = audience_of(people)
        return RoomCards(self, audience) if audience else None

    # ── Requests ──

    def get(self, route: str, *, audience: str = "", **query) -> dict:
        """`GET /<route>` for `audience` (`homer,marge`), the shared folder's name when it is empty."""
        request = urllib.request.Request(f"{self.url}/{route}?{urllib.parse.urlencode(query)}",
                                         headers={"Authorization": f"Bearer {self._token}",
                                                  "Famstack-Audience": audience or self.shared})
        with urllib.request.urlopen(request, timeout=self.timeout) as answer:
            return json.loads(answer.read())


class RoomCards:
    """The memory as the people of one room may read it, for one message.

        room = api.for_room(("homer", "marge"))
        room.lists              # {"groceries": {"title": "Groceries", "topics": [], "open_items": 3, ...}}
        room.topic("camping")   # "camping"
        room.person("homer")    # Homer's card, with its `meta`

    Raises `OSError` for a request the API does not answer.
    """

    def __init__(self, api: CardsAPI, audience: str):
        # SAFETY: a room that names nobody must not read as the whole family.
        if not audience:
            raise ValueError("a room's cards are read for the people in it, and nobody is named")
        self._api, self._audience = api, audience

    @cached_property
    def lists(self) -> dict[str, dict]:
        """The lists by the name `stack memory list` takes. Read once.

        They are sorted by name and hold no archived list. A name that two
        folders share is left out, because the command refuses it."""
        answer = self._api.get("find", type="list", limit=EVERY, audience=self._audience)
        named: dict[str, list[dict]] = {}
        for card in answer["cards"]:
            if not _archived(card):
                named.setdefault(card["name"].split("/", 1)[1], []).append(card)
        return {name: cards[0] for name, cards in sorted(named.items()) if len(cards) == 1}

    def topic(self, topic_id: str) -> str:
        """The id that the topic `topic_id` has now, or "" for no such topic."""
        card = self._card(f"topic/{topic_id}")
        if card is None or card["type"] != "topic":
            return ""
        folder = card["path"].split("/")[1]
        # The API also opens a card by the start of its name, such as
        # `gartenhaus` for `garten`. That is another topic.
        former = card["meta"].get("former_topic_ids") or []
        return folder if topic_id == folder or topic_id in former else ""

    def person(self, name: str) -> dict | None:
        """The person card of the account `name`, or None. A card whose name
        only starts like it is another person's."""
        card = self._card(f"person/{name}")
        return card if card and card.get("person_page") == name.lower() else None

    def _card(self, ref: str) -> dict | None:
        """The card `ref` opens for the room, or None for one it has not."""
        try:
            return self._api.get(f"card/{urllib.parse.quote(ref)}", audience=self._audience)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise


def _archived(card: dict) -> bool:
    return "/archive/" in card["path"]


def shared_context(api: CardsAPI) -> list[str]:
    """One line per person, family list and family topic, in that order.

    The lines are sorted by id. The reason is that the engine serves the
    prompt from its cache only while it stays the same, byte for byte.

    A name that two people share is on neither person's line (`_person`).
    Only cards under `api.shared` count, and none under an `archive/` folder.
    A request the API does not answer raises `OSError`.

        shared_context(CardsAPI("http://stack-memory-curator:8090", token=token))
        # ["- person-bart: Bart Simpson",
        #  "- person-homer: Homer Simpson, also Homie, Dad", ...,
        #  "- list groceries: Groceries", "- topic-school: School"]
    """
    def ours(card: dict, under: str = "") -> bool:
        return card["path"].startswith(f"{api.shared}/{under}") and not _archived(card)

    family = api.family()
    lines = [_person(person, family) for person in family]
    lines += [f"- list {c['name'].split('/', 1)[1]}: {c['title']}"
              for c in sorted(api.of_type("list"), key=lambda c: c["id"]) if ours(c, "lists/")]
    lines += [f"- {c['id']}: {c['title']}"
              for c in sorted(api.of_type("topic"), key=lambda c: c["id"]) if ours(c)]
    return lines


# ── People ──


def match_person(name: str, cards: Iterable[dict]) -> list[dict]:
    """The cards of everyone who goes by `name`, by the family's one rule (`stack.people.matching`).

    `cards` are person cards as `CardsAPI.family` gives them. Two or more
    matches mean that the name is ambiguous. A caller that acts on one person
    asks which one is meant, and never takes the first.

        [marge] = match_person("mom", api.family())
        marge["meta"].get("account")   # "marge"
    """
    return [card for card in cards if people.matching(name, [_declared(card)])]


def named_people(text: str, cards: Iterable[dict]) -> dict[str, list[dict]]:
    """Each name that `text` uses for a person, with the cards of everyone who goes
    by it (`stack.people.named_people`). `cards` are as for `match_person`.

        named_people("Tell Mom hi", api.family())    # {"Mom": [<Marge's card>]}
    """
    cards = list(cards)
    named = people.named_people(text, [_declared(card) for card in cards])
    return {name: match_person(name, cards) for name in named}


def _declared(card: dict) -> people.Person:
    """The person a card declares."""
    aliases = card["meta"].get("aliases") or []
    return people.Person(card["id"].removeprefix("person-"), card["title"], tuple(map(str, aliases)))


# ── Lines ──


def _person(card: dict, family: list[dict]) -> str:
    """`- person-homer: Homer Simpson, also Homie, Dad`: the id the commands
    take, the name, and the other names that mean only this person.

    A name that fits two people in `family` is left out. The model would pick
    one of them from the lines, and `send` asks which one is meant only when
    it gets the shared name itself."""
    also = [str(a) for a in card["meta"].get("aliases") or []
            if str(a) != card["title"] and len(match_person(str(a), family)) < 2]
    return f"- {card['id']}: {card['title']}" + (f", also {', '.join(also)}" if also else "")
