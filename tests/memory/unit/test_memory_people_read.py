"""`GET /people` names every person the memory has a card for, to everyone.

No person card is private, wherever its file lies. The other cards of a
person's own folder stay theirs, and the people read tells nothing of them.

The requests go over HTTP to the API as the curator serves it, with the agent's token.
"""

from __future__ import annotations

import json
import urllib.error

import pytest

from tests.memory.unit.instance import AGENT_TOKEN, TOKEN, fetch, running_memory

MOE_NOTE = "note-3c4d5e6f70"
PHOTO = "2026/10/moe.png"


def _person(slug: str, title: str, *fields: str) -> str:
    head = "".join(f"{field}\n" for field in fields)
    return f"---\ntype: person\ncard_id: person-{slug}\ntitle: {title}\n{head}---\n\n# {title}\n"


CARDS = {
    "family/people/bart.md": _person("bart", "Bart Simpson", "account: bart"),
    "family/people/maggie.md": _person("maggie", "Maggie Simpson", "aliases:\n  - Margaret"),
    # Homer's card was moved into his own folder.
    "homer/people/homer.md": _person("homer", "Homer Simpson", "account: homer", "aliases:\n  - Homie",
                                     "description: Safety inspector in sector 7G."),
    # Moe has no account, and his card shows a photo that only Homer has.
    "homer/people/moe.md": _person("moe", "Moe Szyslak", "description: Runs the tavern.")
    + f"\nOwes me ten dollars.\n\n![[/media/{PHOTO}]]\n",
    "homer/notes/moe-birthday.md": f"---\ntype: note\ncard_id: {MOE_NOTE}\ntitle: Party for Moe\n"
                                   "persons:\n  - moe\n---\n\n# Party for Moe\n\nA surprise.\n",
    # Cards of their own for people the family has a card for. A second card gets a numbered id,
    # and a file made by hand has none.
    "bart/people/maggie.md": _person("maggie-2", "Maggot"),
    "homer/people/maggie.md": "---\ntype: person\ntitle: Little one\n---\n\n# Little one\n",
    # Her account is not the name of her file, and Homer's card does not know it.
    "family/people/jacqueline.md": _person("jacqueline", "Jacqueline Bouvier", "account: grandma"),
    "homer/people/jacqueline.md": "---\ntype: person\ntitle: The mother-in-law\n---\n\n# Her\n",
    # Two people who each wrote a page about themselves.
    "marge/about.md": "---\ntype: person\ntitle: Marge Simpson\n---\n\n# Marge\n",
    "patty/about.md": "---\ntype: person\ntitle: Patty Bouvier\n---\n\n# Patty\n",
    # A page that an older release compiled. It is no card.
    "lisa/about.md": "---\ntype: person\ngenerated: true\ntitle: Lisa and her secrets\n---\n\n# Lisa\n",
}
EVERYONE = {"Bart Simpson", "Jacqueline Bouvier", "Maggie Simpson", "Homer Simpson", "Moe Szyslak",
            "Marge Simpson", "Patty Bouvier"}


@pytest.fixture(scope="module")
def memory(tmp_path_factory):
    with running_memory(tmp_path_factory.mktemp("people-read"), CARDS) as running:
        running.keeps_file(PHOTO, b"\x89PNG not really", filename="moe.png", mime="image/png", size=16)
        yield running


def _people(memory, audience: str | None = "bart", token: str = AGENT_TOKEN) -> dict[str, dict]:
    """The answer of `GET /people` by card id."""
    answer = _read(memory, "people", audience, token)
    return {person["id"]: person for person in answer["people"]}


def _read(memory, path: str, audience: str | None = "bart", token: str = AGENT_TOKEN) -> dict:
    with fetch(f"{memory.curator}/{path}", token=token, audience=audience) as answer:
        return json.loads(answer.read())


@pytest.mark.parametrize("audience", ["bart", "homer", "bart,homer", "family"])
def test_every_audience_gets_every_person(memory, audience):
    """A person card in Homer's folder is in the answer for Bart, for a group and for the whole family."""
    people = _read(memory, "people", audience)["people"]

    assert sorted(person["title"] for person in people) == sorted(EVERYONE)


def test_the_admin_gets_the_same_people(memory):
    assert _people(memory, None, TOKEN) == _people(memory)


def test_a_member_whose_card_is_in_their_own_folder_comes_with_their_profile(memory):
    assert _people(memory)["person-homer"]["meta"] == {
        "aliases": ["Homie"], "account": "homer", "description": "Safety inspector in sector 7G."}


def test_a_person_without_an_account_comes_with_their_profile(memory):
    assert _people(memory)["person-moe"]["meta"] == {"description": "Runs the tavern."}


def test_the_answer_tells_nothing_below_the_profile(memory):
    """The card's text, its photo and how many cards link it stay with Homer."""
    moe = _people(memory)["person-moe"]

    assert set(moe) == {"id", "name", "type", "title", "path", "person_page", "meta"}
    assert "ten dollars" not in json.dumps(moe) and "png" not in json.dumps(moe)


@pytest.mark.parametrize("page, card_id, title", [
    ("maggie", "person-maggie", "Maggie Simpson"), ("grandma", "person-jacqueline", "Jacqueline Bouvier")])
def test_the_familys_card_counts_before_a_persons_own_card_of_the_same_person(memory, page, card_id, title):
    """A person with cards in several folders is listed once."""
    slug = card_id.removeprefix("person-")
    people = [p for p in _read(memory, "people")["people"]
              if p["person_page"] == page or p["path"].endswith(f"/{slug}.md")]

    assert [(p["id"], p["title"], p["path"]) for p in people] == [(card_id, title, f"family/people/{slug}.md")]


def test_a_note_about_a_person_stays_in_its_owners_folder(memory):
    def found(audience):
        return {card["id"] for card in _read(memory, "find?type=note", audience)["cards"]}

    assert MOE_NOTE not in found("bart") and MOE_NOTE not in found("family")
    assert MOE_NOTE in found("homer")


@pytest.mark.parametrize("path", [f"card/{MOE_NOTE}", f"media/{PHOTO}"])
def test_a_private_note_and_photo_still_do_not_open_for_another_person(memory, path):
    with pytest.raises(urllib.error.HTTPError) as refused:
        _read(memory, path)

    assert refused.value.code == 404


def test_the_people_are_not_named_without_a_token(memory):
    with pytest.raises(urllib.error.HTTPError) as refused:
        _people(memory, token="")

    assert refused.value.code == 401
