"""The memory's reads answer from its cards, never from the wiki's pages.

The vault holds the family's cards. An install from a release with a wiki
still has the wiki's working copy in `memory/brain`: the pages it compiled,
and copies of the cards. Here each tree says something different about the
same thing. An answer therefore shows which one was read.

Every command runs through `./stack memory <command>` on memory's test
instance (`running_memory`). The last tests ask the curator's API and the
graph's own rules the same way: by what a caller gets back.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

import pytest

from tests.memory.unit.instance import running_memory

WIKI = "Only the wiki says so"


def _card(kind: str, card_id: str, title: str, text: str = "", more: str = "") -> str:
    return f"---\ntype: {kind}\ncard_id: {card_id}\ntitle: {title}\n{more}---\n\n# {title}\n\n{text}\n"


CARDS = {
    "family/people/homer.md": _card("person", "person-homer", "Homer Simpson", "Works at the plant.",
                                    "aliases:\n  - Homie\naccount: homer\n"),
    "family/people/marge.md": _card("person", "person-marge", "Marge Simpson", "", "account: marge\n"),
    "family/correspondents/duff.md": _card("correspondent", "correspondent-duff", "Duff Insurance"),
    "family/camping/topic.md": _card("topic", "topic-camping", "Camping", "The tent is in the garage."),
    "family/camping/notes/tent.md": _card("note", "note-1a2b3c4d5e", "Tent poles", "Two poles are bent."),
    "family/naehprojekte/topic.md": _card("topic", "topic-naehprojekte", "Sewing", "Curtains first.",
                                          "former_topic_ids:\n  - nahprojekte\n"),
    "homer/bowling-night/topic.md": _card("topic", "topic-bowling-night", "Bowling night",
                                          "The Pin Pals meet at seven.",
                                          "former_topic_ids:\n  - pin-pals\n"),
    "homer/notes/donuts.md": _card("note", "note-5e4d3c2b1a", "Donuts", "Behind the workbench."),
}

# What the wiki has of them: its pages, an old copy, and a copy of a card that is gone.
WIKI_PAGES = {
    "homer/about.md": _card("person", "", "Homer", WIKI, "canonical: Homer\nsynonyms:\n  - Homer J.\n"),
    "family/camping/about.md": _card("topic", "", "Camping", WIKI),
    "family/camping/notes/tent.md": _card("note", "note-1a2b3c4d5e", "Tent poles", WIKI),
    "family/notes/boat.md": _card("note", "note-9f9f9f9f9f", "Boat", "The boat was sold."),
    "family/garden/about.md": _card("topic", "", "Garden", WIKI),
    "family/correspondents/kwik-e-mart/about.md": _card(
        "correspondent", "", "Kwik-E-Mart", WIKI, "kind: correspondent\ncanonical: Kwik-E-Mart\n"),
}


@pytest.fixture
def memory(tmp_path):
    with running_memory(tmp_path, CARDS) as running:
        old_wiki = running.root / "memory" / "brain"
        for path, text in WIKI_PAGES.items():
            (old_wiki / path).parent.mkdir(parents=True, exist_ok=True)
            (old_wiki / path).write_text(text, encoding="utf-8")
        yield running


@pytest.fixture
def told(memory):
    """What `./stack memory <command> <args>` shows, "" for a search that finds nothing."""
    def run(command: str, *args: str) -> str:
        marge = memory.person("marge")
        try:
            marge.runs("memory", command, list(args))
        except SystemExit:  # `search` exits 1 when it finds nothing
            return marge.told
        return marge.told
    return run


# ── search ───────────────────────────────────────────────────────────

def test_a_search_finds_the_card_as_the_vault_has_it(told):
    assert "Tent poles" in told("search", "poles are bent")


@pytest.mark.parametrize("words", [WIKI, "boat was sold"], ids=["a wiki page", "a removed card"])
def test_a_search_finds_nothing_only_the_wiki_has(told, words):
    assert told("search", words) == ""


# ── topic ────────────────────────────────────────────────────────────

def test_a_topic_shows_its_card_and_the_cards_that_link_to_it(told):
    shown = told("topic", "camping")

    assert "The tent is in the garage." in shown and "note-1a2b3c4d5e (Tent poles)" in shown
    assert WIKI not in shown


def test_the_topics_are_the_topic_cards(told):
    assert told("topic").splitlines() == [
        "family/camping/topic.md", "family/naehprojekte/topic.md", "homer/bowling-night/topic.md"]


def test_a_topic_whose_card_is_still_about_md_is_listed_and_opens(tmp_path):
    """An older memory keeps a topic's card as `about.md`. A page of another type there is no topic."""
    cards = {"family/camping/about.md": _card("topic", "topic-camping", "Camping", "The tent is in the garage."),
             "family/garden/topic.md": _card("topic", "topic-garden", "Garden"),
             "family/school/about.md": _card("note", "note-0a0b0c0d0e", "School"),
             "homer/surprise/about.md": _card("topic", "topic-surprise", "Surprise")}
    with running_memory(tmp_path, cards) as running:
        marge = running.person("marge")

        def shown(*args: str) -> str:
            marge.runs("memory", "topic", [*args, "--audience", "marge"])
            return marge.told

        assert shown().splitlines() == ["family/camping/about.md", "family/garden/topic.md"]
        assert "The tent is in the garage." in shown("camping")
        assert "topics: camping, garden" in shown("nothing-here")


def test_the_topics_for_a_room_are_those_its_people_may_read(told):
    assert "bowling-night" not in told("topic", "--audience", "marge")
    assert "homer/bowling-night/topic.md" in told("topic", "--audience", "homer")


def test_a_topic_with_only_a_wiki_page_is_not_found(told):
    assert told("topic", "garden").startswith("no topic 'garden'")


@pytest.mark.parametrize("asked", ["nahprojekte", "family/nahprojekte", "Naehprojekte"])
def test_a_renamed_topic_opens_by_its_old_id(told, asked):
    assert "Curtains first." in told("topic", asked)


@pytest.mark.parametrize("asked", ["bowling-night", "pin-pals", "homer/bowling-night",
                                   "homer/pin-pals", "topic-bowling-night"])
def test_homers_own_topic_answers_marge_as_an_unknown_one(told, asked):
    """By its id, its old id and its card id: the answer never says that it exists."""
    shown = told("topic", asked, "--audience", "marge")

    assert shown == told("topic", "nothing-here", "--audience", "marge").replace("nothing-here", asked)
    assert "Pin Pals" in told("topic", asked, "--audience", "homer")


@pytest.fixture
def two_camping_topics(tmp_path):
    """The family's camping topic, and Homer's own with the same id."""
    own = _card("topic", "topic-camping-2", "Camping", "Homer's secret fishing spot.")
    with running_memory(tmp_path, {**CARDS, "homer/camping/topic.md": own}) as running:
        yield running


@pytest.mark.parametrize("bucket, audience", [("homer", ["--audience", "marge"]), ("nobody", [])],
                         ids=["a bucket Marge may not read", "a bucket that does not exist"])
def test_a_topic_asked_for_in_a_bucket_is_never_another_buckets(two_camping_topics, bucket, audience):
    """The family's topic has the same id, but it is not the one that was asked for."""
    marge = two_camping_topics.person("marge")
    marge.runs("memory", "topic", [f"{bucket}/camping", *audience])
    shown = marge.told
    marge.runs("memory", "topic", [f"{bucket}/nothing-here", *audience])

    assert shown == marge.told.replace("nothing-here", "camping")


def test_a_bucket_picks_one_of_two_topics_with_the_same_id(two_camping_topics):
    opened = [_asked(two_camping_topics, f"/card/topic/{ref}?audience=homer")[1]["id"]
              for ref in ("camping", "family/camping", "homer/camping")]

    assert opened == ["topic-camping", "topic-camping", "topic-camping-2"]


def test_the_api_answers_marge_as_unknown_for_homers_topic_with_a_shared_id(two_camping_topics):
    status, _ = _asked(two_camping_topics, "/card/topic/homer/camping?audience=marge")

    assert status == 404


def test_a_topic_is_shown_while_the_curator_is_down(memory, told, monkeypatch):
    monkeypatch.setitem(memory.config["stack"]["core"], "cards_port", 9)

    assert "The tent is in the garage." in told("topic", "camping")


# ── person show ──────────────────────────────────────────────────────

@pytest.mark.parametrize("name", ["homer", "Homie", "Homer Simpson"])
def test_a_person_shows_their_card(told, name):
    shown = told("person", "show", name)

    assert "Works at the plant." in shown and WIKI not in shown


def test_a_person_shown_to_a_room_links_no_card_the_room_may_not_read(told):
    assert "bowling-night" not in told("person", "show", "homer", "--audience", "marge")


def test_a_person_nobody_has_a_card_for_is_not_found(told):
    assert told("person", "show", "Homer J.").startswith("no person 'Homer J.'")


# ── prompt ───────────────────────────────────────────────────────────

def test_the_prompts_vocabulary_is_the_cards(told):
    shown = told("prompt")

    assert "Duff Insurance" in shown and "Homie" in shown
    assert "Kwik-E-Mart" not in shown and "Homer J." not in shown


# ── The cards' API and the graph ─────────────────────────────────────

def _asked(memory, path: str) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(f"{memory.curator}{path}") as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


@pytest.mark.parametrize("ref", ["topic/nahprojekte", "topic/naehprojekte"])
def test_the_api_opens_a_topic_by_its_old_id_and_its_new_one(memory, ref):
    status, card = _asked(memory, f"/card/{ref}")

    assert (status, card["id"]) == (200, "topic-naehprojekte")


@pytest.mark.parametrize("ref", ["topic/pin-pals", "topic/bowling-night"])
def test_the_api_answers_marge_as_for_an_unknown_topic(memory, ref):
    status, answer = _asked(memory, f"/card/{ref}?audience=marge")
    unknown = _asked(memory, "/card/topic/nothing-here?audience=marge")

    assert (status, json.dumps(answer).replace(ref, "topic/nothing-here")) == (
        unknown[0], json.dumps(unknown[1]))
    assert _asked(memory, f"/card/{ref}?audience=homer")[0] == 200


def test_the_cards_about_a_person_include_their_own_folder(told):
    """Homer's note names nobody, but it is in his folder."""
    assert "note-5e4d3c2b1a" in told("find", "--person", "homer")
