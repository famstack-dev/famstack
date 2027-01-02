"""Core's pages while the memory refuses core's token.

Core gets the token when it starts. It has none when the memory was set up
after that, and an old one when the memory was set up again. The memory then
refuses every read. A page says that the memory does not answer. It never says
that a card is missing, removed or another person's, because it does not know.

Driven through the tools server's FastAPI app, against memory's test instance.
"""

from __future__ import annotations

import json

import pytest

from tests.memory.unit.instance import running_memory
from tests.memory.unit.simpsons_cards import BENCH_PNG, FILE_NOTES, VAULT

from .conftest import app_over, tools_server
from .dsl import Browser

CARDS_PORT = tools_server("access").CARDS_PORT
PUBLIC_PORT = tools_server("access").PUBLIC_PORT

POLICY = "document-3f9a0c1b2d"
GRILL = "note-0b6e2d91aa"    # in Homer's own folder
UNKNOWN = "note-ffffffffff"
NO_ANSWER = "does not answer"


@pytest.fixture(scope="module")
def memory(tmp_path_factory):
    with running_memory(tmp_path_factory.mktemp("refused-token"), {**VAULT, **FILE_NOTES}) as running:
        running.keeps_file(BENCH_PNG, b"\x89PNG not really", filename="bench.png", mime="image/png", size=16)
        yield running


@pytest.fixture(params=["", "outdated"], ids=["no token", "an old token"])
def app(memory, monkeypatch, request):
    """Core over the memory and its repository, where it could look up who owns or removed a card."""
    monkeypatch.setenv("CARDS_WRITE_TOKEN", request.param)
    return app_over(memory, monkeypatch)


@pytest.fixture
def marge(app) -> Browser:
    return Browser(app, listener=PUBLIC_PORT, host="192.168.1.20:42000", person="marge")


@pytest.mark.parametrize("path", [f"/card/{POLICY}", f"/card/{GRILL}", f"/card/{UNKNOWN}", f"/card/{POLICY}/page/1",
                                  "/memory", "/memory/family", "/memory/person/homer", "/memory/search?q=duff"])
def test_a_page_says_that_the_memory_does_not_answer(marge, path):
    page = marge.opens(path)

    assert page.status == 200
    assert NO_ANSWER in page.texts("notice")[0]


@pytest.mark.parametrize("part", ["history", "text"])
def test_a_part_of_a_card_page_says_so_too(marge, part):
    page = marge.opens(f"/card/{POLICY}/{part}")

    assert page.status == 503 and NO_ANSWER in page.text


def test_the_macs_page_reads_the_history_with_the_token_as_well(app):
    """The admin's view reads the versions without reading the card for an audience first."""
    mac = Browser(app, listener=CARDS_PORT, host="127.0.0.1:42002")

    assert NO_ANSWER in mac.opens(f"/card/{POLICY}/history").text


def test_a_preview_and_a_change_answer_that_it_is_down(marge):
    status, _ = marge.reads(f"/memory/preview/{POLICY}")
    changed = marge.client.request("PATCH", f"/card/{POLICY}", content=json.dumps({"fields": {"title": "Duff"}}),
                                   headers={"host": marge.host, "sec-fetch-site": "same-origin", "if-match": "x",
                                            "content-type": "application/json"})

    assert (status, changed.status_code) == (503, 503)


def test_a_photo_does_not_show(marge):
    answer = marge.client.get(f"/card/api/media/{BENCH_PNG}", headers={"host": marge.host})

    assert answer.status_code in (401, 503) and b"PNG" not in answer.content


def test_core_passes_a_clients_read_on_without_its_own_token(memory, monkeypatch):
    """Given core holds the right token, a program on this Mac that sends none is refused."""
    monkeypatch.setenv("MEMORY_CARDS_URL", memory.curator)
    mac = Browser(tools_server("server").app, listener=CARDS_PORT, host="127.0.0.1:42002")

    for path in ("find", f"card/{GRILL}", f"cards/{GRILL}", "tree/homer", "pending", f"media/{BENCH_PNG}"):
        assert mac.client.get(f"/cards/api/{path}", headers={"host": mac.host}).status_code == 401, path


def test_with_the_token_the_same_card_opens(memory, monkeypatch):
    monkeypatch.setenv("MEMORY_CARDS_URL", memory.curator)
    phone = Browser(tools_server("server").app, listener=PUBLIC_PORT, host="192.168.1.20:42000", person="marge")

    photo = phone.client.get(f"/card/api/media/{BENCH_PNG}", headers={"host": phone.host})
    assert (photo.status_code, photo.content) == (200, b"\x89PNG not really")
    assert "The policy covers the car." in phone.opens(f"/card/{POLICY}").text
    assert phone.opens(f"/card/{GRILL}").status in (403, 404)
