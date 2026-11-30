"""The Memories room's "Open the diary" link opens the diary's month page.

The room's bot posts `/go/topic/diary` into the chat, and a chat message
never changes. The link text stays the same, so the resolver sends it to
the memory's diary page (`/memory/diary`, the newest month), and earlier
messages open the same page.

Any other topic lands where it landed before: a shared topic opens in
the wiki. A link to the wiki's diary folder (`/go/topic/family/diary`)
is a shared-topic link too, and it keeps landing in the wiki.

Driven through the tools server's FastAPI app (the Browser DSL), as a
phone on the home network opens a link. The memory is memory's test
instance, as for the other link tests.
"""

from __future__ import annotations

import pytest

from tests.memory.unit.instance import running_memory
from tests.memory.unit.simpsons_cards import VAULT

from .conftest import tools_server
from .dsl import Browser

PUBLIC_PORT = tools_server("access").PUBLIC_PORT
UNKNOWN = "This browser does not know you yet"


@pytest.fixture(scope="module")
def memory(tmp_path_factory):
    with running_memory(tmp_path_factory.mktemp("diary-room-link"), VAULT) as running:
        yield running


@pytest.fixture
def tools(memory, monkeypatch):
    """Core's tools server, reading the memory as it does on an instance."""
    server = tools_server("server")

    monkeypatch.setenv("MEMORY_CARDS_URL", memory.curator)
    monkeypatch.setenv("TIMEZONE", "UTC")
    monkeypatch.setenv("MEMORY_PUBLIC_URL", "http://192.168.1.20:42070")
    return server.app


def phone(app, *, paired: bool = True) -> Browser:
    return Browser(app, listener=PUBLIC_PORT, host="192.168.1.20:42000", paired=paired)


def test_the_rooms_diary_link_opens_the_month_page(tools):
    """Given a paired phone, when it opens `/go/topic/diary`, then it lands
    on the diary's page in the memory."""
    page = phone(tools).opens("/go/topic/diary")
    assert page.status == 302, page
    assert page.location == "/memory/diary"


def test_another_topic_opens_where_it_opened_before(tools):
    """Resting state of the other links: a shared topic stays in the wiki."""
    page = phone(tools).opens("/go/topic/camping")
    assert page.status == 302, page
    assert page.location == "http://192.168.1.20:42070/family/camping/about"


def test_the_shared_topic_link_family_diary_still_opens_the_wiki(tools):
    """Only the lone name `diary` is the room's link. The shared-topic link
    `/go/topic/family/diary` resolves as any shared topic does."""
    page = phone(tools).opens("/go/topic/family/diary")
    assert page.status == 302, page
    assert page.location == "http://192.168.1.20:42070/family/diary/about"


def test_a_browser_that_is_not_paired_still_does_not_know_you(tools):
    """Resting state: the diary link opens nothing for a stranger."""
    page = phone(tools, paired=False).opens("/go/topic/diary")
    assert page.status != 302 or "/memory/diary" not in page.location
    assert UNKNOWN in page.text
