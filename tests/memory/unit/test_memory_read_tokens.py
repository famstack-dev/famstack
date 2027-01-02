"""Every read of the curator's API needs a token: who gets in, and what each token opens.

The requests go over HTTP to the API as the curator serves it (`serve_memory`).
The people who will see an answer are in the `Famstack-Audience` header.
"""

from __future__ import annotations

import json
import tomllib
import urllib.error
import urllib.request
from urllib.parse import urlsplit

import pytest

from stack.memory import MemoryAPI
from stacklets.memory.cards import CardStore
from stacklets.memory.serving import serve_memory
from tests.memory.unit.instance import AGENT_TOKEN, TOKEN, door_serving, fetch, running_memory, stop
from tests.memory.unit.simpsons_cards import PEOPLE
from tests.springfield import REPO

SKATE = "note-0a1b2c3d4e"      # in Bart's own folder
SURPRISE = "note-1b2c3d4e5f"   # in Marge's own folder
GRILL = "note-2c3d4e5f60"      # the family's
MEMORY = REPO / "stacklets" / "memory"
FONT = "fonts/inter-latin-wght-normal.woff2"
PARTY = "2026/10/party.png"      # on the note about the surprise party
CAKE = "2026/10/cake.png"        # on that note and on the family's
PNG = b"\x89PNG not really"


def _note(card_id: str, title: str, *photos: str) -> str:
    shown = "".join(f"\n![[/media/{photo}]]\n" for photo in photos)
    return f"---\ntype: note\ncard_id: {card_id}\ntitle: {title}\n---\n\n# {title}\n\nWords.\n{shown}"


CARDS = {**PEOPLE, "bart/notes/2026/10/skate.md": _note(SKATE, "Skate park"),
         "marge/notes/2026/10/surprise.md": _note(SURPRISE, "Surprise party", PARTY, CAKE),
         "family/notes/2026/10/grill.md": _note(GRILL, "Grill", CAKE)}

# The reads that answer for an audience, each also for a card or a page that does not exist.
FOR_AN_AUDIENCE = [
    "find", "find?q=party", f"card/{SURPRISE}", "card/note-ffffffffff", "card/topic/nowhere", f"links/{SURPRISE}",
    "links/note-ffffffffff", "history", "overview/me", "overview/nowhere", "people",
    f"media/{PARTY}", "media/2026/10/nowhere.png"]
# The reads that know no audience, and an address that is no route.
FOR_THE_WRITE_TOKEN = [
    "report", f"cards/{SURPRISE}", "cards/note-ffffffffff", f"cards/{SURPRISE}/items", f"cards/{SURPRISE}/versions",
    "cards/note-ffffffffff/versions", "files/marge/notes/2026/10/surprise.md", "files/nowhere.md", "tree/marge",
    "paths", "paths/marge", "filed-from/$grill/marge/notes", "pending", "commits", "sync", "nowhere", "", "%63ard/x",
    "fonts%2F..%2Fcard/x"]


@pytest.fixture(scope="module")
def memory(tmp_path_factory):
    with running_memory(tmp_path_factory.mktemp("read-tokens"), CARDS) as running:
        for photo in (PARTY, CAKE):
            running.keeps_file(photo, PNG, filename=photo.rsplit("/", 1)[-1], mime="image/png", size=len(PNG))
        yield running


def _asks(base: str, path: str, *, token: str | None = None, audience: str | None = None, method: str = "GET",
          body: bytes | None = None, **headers: str) -> tuple[int, dict]:
    """(status, JSON) of a request to the API at `base`, with `token` as its bearer."""
    sent = {**({} if token is None else {"Authorization": f"Bearer {token}"}),
            **({} if audience is None else {"Famstack-Audience": audience}), **headers}
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{base}/{path}", data=body, method=method,
                                                           headers=sent)) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def _titles(answer: dict) -> set[str]:
    return {card["title"] for card in answer["cards"]}


# ── No token ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("path", FOR_AN_AUDIENCE + FOR_THE_WRITE_TOKEN)
def test_a_read_without_a_token_is_refused_and_tells_nothing(memory, path):
    """A card that does not exist gets the answer of one that does: 401, never 404."""
    for token in (None, "", "guessed"):
        status, answer = _asks(memory.curator, path, token=token)

        assert status == 401, (path, token)
        assert "Surprise" not in json.dumps(answer) and "ffffffffff" not in json.dumps(answer)


def test_an_audience_is_no_token(memory):
    assert _asks(memory.curator, "find", audience="marge")[0] == 401


@pytest.mark.parametrize("path", FOR_AN_AUDIENCE + FOR_THE_WRITE_TOKEN)
def test_the_token_is_checked_before_the_memory_is_read(tmp_path, path):
    """A 401 proves that no read was made, because every read fails before the first clone."""
    with _served(tmp_path, write_token=TOKEN, agent_token=AGENT_TOKEN) as base:
        assert _asks(base, path)[0] == 401


def test_a_curator_without_its_tokens_lets_nobody_in(tmp_path):
    with _served(tmp_path, write_token="", agent_token="") as base:
        for path in ("find", "lists/groceries", f"media/{PARTY}", "pending", "cards/note-ffffffffff"):
            assert _asks(base, path, token="", audience="marge")[0] == 401


# ── The agent's token ─────────────────────────────────────────────────────

def test_the_agent_finds_what_its_audience_may_read(memory):
    status, found = _asks(memory.curator, "find?type=note", token=AGENT_TOKEN, audience="bart")

    assert status == 200 and _titles(found) == {"Skate park", "Grill"}


def test_the_agent_gets_no_card_of_a_person_who_is_not_the_audience(memory):
    assert _asks(memory.curator, f"card/{SURPRISE}", token=AGENT_TOKEN, audience="marge")[1]["title"] == "Surprise party"
    assert _asks(memory.curator, f"card/{SURPRISE}", token=AGENT_TOKEN, audience="bart")[0] == 404


def test_the_shared_folder_as_the_audience_names_every_person(memory):
    status, answer = _asks(memory.curator, "people", token=AGENT_TOKEN, audience="family")

    assert status == 200
    assert {p["title"] for p in answer["people"]} == {"Homer Simpson", "Marge Simpson", "Bart Simpson",
                                                      "Maggie Simpson"}


@pytest.mark.parametrize("audience", [None, "", ",", " , "])
@pytest.mark.parametrize("path", ["find", f"card/{GRILL}", f"links/{GRILL}", "history", "overview/family", "people",
                                  f"media/{CAKE}"])
def test_the_agent_without_an_audience_never_reads_as_the_admin(memory, path, audience):
    assert _asks(memory.curator, path, token=AGENT_TOKEN, audience=audience)[0] == 401


@pytest.mark.parametrize("path", FOR_THE_WRITE_TOKEN)
def test_the_agent_gets_no_read_that_knows_no_audience(memory, path):
    assert _asks(memory.curator, path, token=AGENT_TOKEN, audience="bart")[0] == 401


@pytest.mark.parametrize("method, path, body", [
    ("PATCH", f"cards/{GRILL}", {"fields": {"title": "Eat my shorts"}}),
    ("POST", f"cards/{GRILL}/items", {"op": "add", "text": "Slingshot"}),
    ("POST", "commits", {"kind": "chore(lists)", "title": "x", "by": "bart", "changes": []}),
    ("POST", "sync", {}),
])
def test_the_agent_writes_nothing(memory, method, path, body):
    before = memory.new_commits()

    status, _ = _asks(memory.curator, path, token=AGENT_TOKEN, method=method, body=json.dumps(body).encode(),
                      **{"Famstack-Actor": "bart", "Famstack-Audience": "bart", "If-Match": "x",
                         "Content-Type": "application/merge-patch+json"})

    assert status == 401 and memory.new_commits() == before


# ── The write token ───────────────────────────────────────────────────────

def test_the_write_token_without_an_audience_reads_as_the_admin(memory):
    _, found = _asks(memory.curator, "find?type=note", token=TOKEN)

    assert _titles(found) == {"Skate park", "Surprise party", "Grill"}


def test_the_write_token_with_an_audience_reads_for_it(memory):
    _, found = _asks(memory.curator, "find?type=note", token=TOKEN, audience="bart")

    assert _titles(found) == {"Skate park", "Grill"}


@pytest.mark.parametrize("audience", ["", ",", " , "])
def test_an_audience_that_names_nobody_is_refused_and_never_the_admins_view(memory, audience):
    """The shared folder's name is the one way to ask for the shared cards alone."""
    for path in ("find", f"card/{GRILL}", f"media/{CAKE}", "lists/groceries"):
        assert _asks(memory.curator, path, token=TOKEN, audience=audience)[0] == 401, path

    _, shared = _asks(memory.curator, "find?type=note", token=TOKEN, audience="family")
    assert _titles(shared) == {"Grill"}


@pytest.mark.parametrize("query", ["audience=bart", "audience=", "q=party&audience=bart"])
def test_an_audience_in_the_address_is_refused(memory, query):
    """A caller that names its audience there would else read as the admin."""
    status, answer = _asks(memory.curator, f"find?{query}", token=TOKEN)

    assert status == 401 and "Famstack-Audience" in answer["error"]


# ── A card's media ────────────────────────────────────────────────────────

def _photo(memory, photo: str, *, token: str, audience: str | None) -> tuple[int, bytes]:
    try:
        with fetch(f"{memory.curator}/media/{photo}", token=token, audience=audience) as answer:
            return answer.status, answer.read()
    except urllib.error.HTTPError as e:
        return e.code, b""


@pytest.mark.parametrize("token", [TOKEN, AGENT_TOKEN])
def test_a_photo_goes_to_the_people_who_may_read_a_card_with_it(memory, token):
    assert _photo(memory, PARTY, token=token, audience="marge") == (200, PNG)
    assert _photo(memory, PARTY, token=token, audience="bart") == (404, b"")
    assert _photo(memory, PARTY, token=token, audience="marge,bart") == (404, b"")


def test_a_photo_on_a_private_and_a_shared_card_is_for_everyone(memory):
    for audience in ("bart", "family", "marge,bart"):
        assert _photo(memory, CAKE, token=TOKEN, audience=audience) == (200, PNG), audience


def test_a_host_command_reads_the_file_the_curator_has(memory):
    """The framework's client sends the token. Every host command and the archivist read with it."""
    for api in (MemoryAPI.from_host(memory.config), MemoryAPI.from_container(memory.environ)):
        assert "Surprise party" in api.file("marge/notes/2026/10/surprise.md").text
        assert api.paths("bart") == ["bart/notes/2026/10/skate.md"]


# ── What stays open ───────────────────────────────────────────────────────

def test_a_font_and_forgejos_notice_need_no_token(tmp_path):
    pushed = []
    with _served(tmp_path, write_token=TOKEN, agent_token=AGENT_TOKEN, fonts=MEMORY / "fonts",
                 on_push=lambda: pushed.append("push")) as base:
        with urllib.request.urlopen(f"{base}/{FONT}") as font:
            assert font.headers["Content-Type"] == "font/woff2"
        with urllib.request.urlopen(urllib.request.Request(f"{base}/push", data=b"{}", method="POST")) as answer:
            assert answer.status == 204

    assert pushed == ["push"]


@pytest.mark.parametrize("method, path", [("GET", "push"), ("GET", "push/files/facts.toml"), ("POST", "push/x"),
                                          ("POST", FONT)])
def test_nothing_else_is_open_beside_them(tmp_path, method, path):
    """404 before the first clone proves that no read was made."""
    with _served(tmp_path, write_token=TOKEN, agent_token=AGENT_TOKEN, on_push=lambda: pytest.fail("pushed")) as base:
        assert _asks(base, path, method=method)[0] == 404


def test_the_health_check_reaches_the_curator_without_a_token(tmp_path):
    """`stack up memory` waits for the address in the manifest, before there is a clone."""
    health = urlsplit(tomllib.loads((MEMORY / "stacklet.toml").read_text())["health"]["url"])
    with _served(tmp_path, write_token=TOKEN, agent_token=AGENT_TOKEN, fonts=MEMORY / "fonts") as base, \
            door_serving(base) as port, \
            urllib.request.urlopen(f"http://127.0.0.1:{port}{health.path}") as answer:
        assert answer.status == 200


class _served:
    """The memory's API over a clone that is not there yet; its address."""

    def __init__(self, root, **settings):
        self.server = serve_memory(CardStore(root / "nowhere", remote="origin", server_name="simpson"),
                                   host="127.0.0.1", port=0, **settings)

    def __enter__(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def __exit__(self, *_) -> None:
        stop(self.server)
