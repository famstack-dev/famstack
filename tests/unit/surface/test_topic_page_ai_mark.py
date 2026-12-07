"""The mark on an entry names the AI that wrote the entry up.

Marge's phone opens `/memory/topic/<id>` of two fabricated topics: her
quilt (notes the AI wrote, one filed as sent) and a topic with one note
whose sidecar names a model and no prompt template. The words of the mark
follow the AI the stack routes to (`[ai]` in `stack.toml`), in English and
German, and the card page uses the same words. The memory is memory's test
instance, core's tools server answers over HTTP, and the page is read the
way a browser without scripts reads it.
"""

from __future__ import annotations

import time

import pytest

from tests.dashboard_host import DashboardHost
from tests.memory.unit.instance import running_memory
from tests.memory.unit.simpsons_cards import PEOPLE

from .conftest import tools_server
from .test_memory_graph_pages import opens, phone
from .test_topic_page_entries import AI, MADE, QUILT, _note, _topic

UNPROMPTED = "topic-unprompted"


def _files() -> dict[str, str]:
    files = dict(PEOPLE)
    files |= _topic("marge/quilt", QUILT, "Quilt for Lisa")
    files |= _note("marge/quilt", "binding", "Binding corners", "2026-09-04", "Cut the strips.",
                   ["I started on the binding."], AI)
    files |= _note("marge/quilt", "plan", "Quilting plan", "2026-09-03", "Stitch in the ditch first.",
                   ["Stitch in the ditch first."], AI)
    files |= _note("marge/quilt", "fabric", "Fabric run", "2026-09-02", "Spare fat quarters are in the blue box.",
                   ["Spare fat quarters are in the blue box."], None)
    files |= _topic("marge/unprompted", UNPROMPTED, "Model only")
    files |= _note("marge/unprompted", "loose", "Loose note", "2026-09-06", "Sent as it was.",
                   ["Sent as it was."], {"at": MADE, "model": "qwen3"})
    return files


@pytest.fixture(scope="module")
def memory(tmp_path_factory):
    with running_memory(tmp_path_factory.mktemp("topic-ai-mark"), _files()) as running:
        yield running


@pytest.fixture
def host(tmp_path, monkeypatch):
    stand_in = DashboardHost.in_state("services", root=tmp_path / "instance")
    monkeypatch.setenv("STACK_API_HOST", "127.0.0.1")
    monkeypatch.setenv("STACK_API_PORT", str(stand_in.serve()))
    yield stand_in
    stand_in.close()


@pytest.fixture
def tools(memory, host, monkeypatch):
    monkeypatch.setenv("MEMORY_CARDS_URL", memory.curator)
    monkeypatch.setenv("TIMEZONE", "UTC")
    return tools_server("server").app


def marge(tools, topic, language="en"):
    return opens(phone(tools, person="marge", language=language), f"/memory/topic/{topic}")


def entry(page, slug):
    return page.within("data-entry", f"note-{slug}")


AI_ROUTES = {
    "managed": '[ai]\nprovider = "managed"\n',
    "external": '[ai]\nprovider = "external"\nopenai_url = "http://192.168.1.30:11434/v1"\ndefault = "qwen3:8b"\n',
    "unknown": "",
}


@pytest.mark.parametrize("route, hint", [
    ("managed", "Written up by famstack's AI"),
    ("external", "Written up by your family's AI server"),
    ("unknown", "Written up by AI"),
])
def test_the_mark_names_the_ai_the_stack_uses(tools, host, route, hint):
    """AC9: given `[ai] provider` managed, external or not set, then ✦ names
    famstack's AI, the family's own AI server, or just an AI: a family with
    its own AI server is not told famstack's AI wrote its notes."""
    with (host.root / "stack.toml").open("a") as toml:
        toml.write("\n" + AI_ROUTES[route])
    page = marge(tools, QUILT)

    assert entry(page, "binding").attributes("ai-mark", "title") == [hint]
    assert page.texts("key") == [], "the head has no key line: the mark carries the words"


def test_the_mark_names_just_an_ai_when_the_stack_does_not_answer(tools, host):
    """Given a host API that fails `ai recommended show`, then ✦ says
    "Written up by AI" and the page still opens."""
    host.failing.add("ai_recommended")
    page = marge(tools, QUILT)

    assert entry(page, "binding").attributes("ai-mark", "title") == ["Written up by AI"]


@pytest.mark.parametrize("route, hint", [
    ("managed", "Written up by famstack's AI"),
    ("external", "Written up by your family's AI server"),
    ("unknown", "Written up by AI"),
])
def test_the_card_page_names_the_same_ai_as_the_topic_page(tools, host, route, hint):
    """Given `[ai] provider` managed, external or not set, then a note's own
    card page names the same AI beside its date as the topic page: both
    pages take the words of one rule."""
    with (host.root / "stack.toml").open("a") as toml:
        toml.write("\n" + AI_ROUTES[route])
    device = phone(tools, person="marge")
    on_card = opens(device, "/card/note-binding")
    on_topic = entry(opens(device, f"/memory/topic/{QUILT}"), "binding")

    # The card page has ✦ twice, beside the date and before its key line.
    assert set(on_card.attributes("ai-mark", "title")) == set(on_topic.attributes("ai-mark", "title")) == {hint}


# The page waits this long at most for a host API that hangs: its own read
# of the AI's route gives up after about 2 s, far below the 30 s of other reads.
HANGING_HOST_SECS = 5


@pytest.mark.parametrize("address", [f"/memory/topic/{QUILT}", "/card/note-binding"])
def test_a_host_api_that_never_answers_names_just_an_ai_and_keeps_the_page_fast(tools, host, address):
    """Given a host API that takes `ai recommended show` and never answers,
    then the topic page and the card page still answer within seconds, and
    ✦ says "Written up by AI": the AI's route is a detail of the words, so
    it never holds a page."""
    host.stalling.add("ai_recommended")
    started = time.monotonic()
    page = opens(phone(tools, person="marge"), address)
    took = time.monotonic() - started

    assert took < HANGING_HOST_SECS
    assert page.attributes("ai-mark", "title")[0] == "Written up by AI"
    assert any(r.get("cmd") == "ai_recommended" for r in host.asked)


def test_a_model_without_a_prompt_template_gets_no_mark(tools):
    """Given a topic whose one note has a sidecar `made` that names a model
    and no prompt template, then the entry has no ✦: the page decides by the
    card page's rule, not by `made` being there."""
    page = marge(tools, UNPROMPTED)

    assert entry(page, "loose").texts("ai-mark") == []


def test_the_mark_is_german_in_german(tools, host):
    """AC9: given the German language and a stack with no AI route, then the mark reads "von einer KI"."""
    page = marge(tools, QUILT, language="de")

    assert entry(page, "binding").attributes("ai-mark", "title") == ["Aufgeschrieben von einer KI"]


def test_the_mark_names_the_stacks_ai_in_german(tools, host):
    with (host.root / "stack.toml").open("a") as toml:
        toml.write("\n" + AI_ROUTES["managed"])
    page = marge(tools, QUILT, language="de")

    assert entry(page, "binding").attributes("ai-mark", "title") == ["Aufgeschrieben von der KI von famstack"]


def test_the_mark_names_the_family_server_in_german(tools, host):
    with (host.root / "stack.toml").open("a") as toml:
        toml.write("\n" + AI_ROUTES["external"])
    page = marge(tools, QUILT, language="de")

    assert entry(page, "binding").attributes("ai-mark", "title") == ["Aufgeschrieben vom KI-Server deiner Familie"]
