"""A person has one avatar colour on every page.

Marge's phone reads the Simpsons' memory: a topic with notes filed by Homer
and by Marge, a diary month with an entry of each, and the changes both made.
The host's family lists Homer, Marge, Bart and Lisa in that order. The colour
of a person is their place in that list (`person_tone.py`), so Homer is "0"
and Marge "1" wherever their avatar is drawn: the dashboard's pill, the
profile, a topic entry, a diary entry, the memory's header and the activity
list. A machine's avatar stays grey, and the CSS has a colour for each tone.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tests.dashboard_host import DashboardHost
from tests.memory.unit.instance import running_memory
from tests.memory.unit.simpsons_cards import PEOPLE

from .conftest import tools_server
from .dsl import Browser
from .test_diary_month_entries import _entry as diary_entry

pytestmark = pytest.mark.usefixtures("docker_with_no_containers")

PUBLIC_PORT = tools_server("access").PUBLIC_PORT
TOPIC = "topic-picnic"
DASHBOARD = Path(__file__).parents[3] / "stacklets/core/tools-server/dashboard"


def _note(slug: str, who: str, day: str) -> dict[str, str]:
    """A note of the picnic topic, filed by `who`. The topic is shared: an entry
    of an own topic shows no avatar."""
    card = (f"---\ntype: note\ncard_id: note-{slug}\ntitle: Note {slug}\ndate: \"{day}\"\n"
            f"persons:\n  - {who}\nfiled_by: {who}\n---\n\n# Note {slug}\n\nWords of {who}.\n")
    side = json.dumps({"card_id": f"note-{slug}", "filed_by": who, "sources": [], "made": {"model": ""}})
    return {f"family/picnic/notes/{slug}.md": card, f"family/picnic/notes/{slug}.json": side}


def _files() -> dict[str, str]:
    topic = f"---\ntype: topic\ncard_id: {TOPIC}\ntitle: Picnic\n---\n\n# Picnic\n"
    return (dict(PEOPLE) | {"family/picnic/topic.md": topic}
            | _note("by-homer", "homer", "2026-11-02") | _note("by-marge", "marge", "2026-11-03")
            | diary_entry("d1", sender="homer", on="2026-11-04", at="2026-11-04T08:00:00+00:00")
            | diary_entry("d2", sender="marge", on="2026-11-05", at="2026-11-05T08:00:00+00:00"))


@pytest.fixture(scope="module")
def memory(tmp_path_factory):
    with running_memory(tmp_path_factory.mktemp("tone"), _files()) as running:
        running.edited_in_forgejo(_note("later", "marge", "2026-11-06"), by="marge")
        yield running


@pytest.fixture
def marge(memory, tmp_path, monkeypatch) -> Browser:
    stand_in = DashboardHost.in_state("services", root=tmp_path / "instance")
    monkeypatch.setenv("STACK_API_HOST", "127.0.0.1")
    monkeypatch.setenv("STACK_API_PORT", str(stand_in.serve()))
    monkeypatch.setenv("MEMORY_CARDS_URL", memory.curator)
    monkeypatch.setenv("TIMEZONE", "UTC")
    yield Browser(tools_server("server").app, listener=PUBLIC_PORT, host="192.168.1.20:42000", person="marge")
    stand_in.close()


def test_one_person_has_one_colour_on_every_page_and_two_people_have_two(marge):
    """Given Homer and Marge, when their avatars are read from the pill, the
    profile, a topic entry, a diary entry, the memory's header and the
    activity list, then each person has the same tone on all of them, and
    the two tones differ."""
    pills = marge.opens("/dashboard")
    on_pill = dict(zip(pills.texts("fs-pill-name"), pills.attributes("fs-avatar", "data-tone")))

    topic = marge.opens(f"/memory/topic/{TOPIC}")
    diary = marge.opens("/memory/diary/2026/11")
    on_topic = {"Homer": topic.within("data-entry", "note-by-homer").attributes("avatar", "data-tone")[0],
                "Marge": topic.within("data-entry", "note-by-marge").attributes("avatar", "data-tone")[0]}
    on_diary = {"Homer": diary.within("id", "diary-d1").attributes("avatar", "data-tone")[0],
                "Marge": diary.within("id", "diary-d2").attributes("avatar", "data-tone")[0]}
    on_profile = {name: marge.opens(f"/dashboard/person/{name.lower()}").attributes("fs-avatar", "data-tone")[0]
                  for name in ("Homer", "Marge")}
    in_header = topic.within("class", "me").attributes("avatar", "data-tone")[0]
    activity = marge.opens("/dashboard/api/activity")
    in_activity = {c["who"]["name"]: c["who"]["tone"] for d in json.loads(activity.body)["days"]
                   for c in d["entries"] if c["who"]}

    for name in ("Homer", "Marge"):
        assert {on_pill[name], on_topic[name], on_diary[name], on_profile[name]} == {on_pill[name]}, name
        assert in_activity[name] == on_pill[name], name
    assert in_header == on_pill["Marge"]
    assert on_pill["Homer"] != on_pill["Marge"]


def test_a_person_chip_wears_the_persons_tone_on_a_card_page_and_on_a_topic(marge):
    """Given Homer's note in the picnic topic, when Marge opens the note and
    the topic, then the chip that names Homer carries Homer's tone ("0"),
    not the machine's grey."""
    card = marge.opens("/card/note-by-homer")
    topic = marge.opens(f"/memory/topic/{TOPIC}")

    in_chip = card.within("class", "chiprow").attributes("avatar", "data-tone")
    assert in_chip == ["0"]
    assert "0" in topic.within("class", "chiprow").attributes("avatar", "data-tone")


def test_the_machine_is_grey_and_the_tones_wrap_after_seven_people():
    """Given eight people and a machine, then the first seven have seven
    tones, the eighth starts again at the first, and a machine, or anyone the
    family does not list, is `machine`."""
    import person_tone

    family = {"people": [{"id": f"p{n}"} for n in range(8)]}
    tones = person_tone.tones(family)

    assert [tones[f"p{n}"] for n in range(8)] == ["0", "1", "2", "3", "4", "5", "6", "0"]
    assert person_tone.tone(tones, "a-bot") == person_tone.MACHINE == "machine"


def test_every_tone_has_a_colour_in_the_tokens():
    """Given the stylesheet of tokens, then the number of `--tone-N` colours is
    the number of tones the server hands out, and each has its `data-tone` rule."""
    import person_tone

    tokens = (DASHBOARD / "tokens.css").read_text(encoding="utf-8")
    colours = set(re.findall(r"^\s*--tone-(\d+):", tokens, re.M))
    rules = set(re.findall(r'^\[data-tone="(\d+)"\]', tokens, re.M))

    assert colours == rules == {str(n) for n in range(person_tone.TONES)}
