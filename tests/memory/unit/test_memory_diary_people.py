"""Who the diary knows: the household as transcription and the cards see it.

Whisper decodes a voice note against the family's names, and the diary
cards list the people a note is about from the same list. A name missing
here is misheard ("Maggie" as "Eggie") and left off the card. The list
therefore comes from the person files (`family/people/`). Until they
exist, it is everyone in users.toml (FAMILY_NAMES). A page of the wiki
adds nobody.
"""

from __future__ import annotations

from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]

from stacklets.memory.bot.diary.extraction import extraction_from
from stack.people.names import card_people, merge_names


class TestTheHouseholdTheDiaryKnows:

    def test_everyone_in_users_toml_once(self):
        assert merge_names("Homer,Marge, Bart,homer") == ["Homer", "Marge", "Bart"]

    def test_no_names_is_an_empty_household(self):
        assert merge_names("") == []


class TestThePeopleACardCanBeAbout:
    """A card names the people a note is about, matched by any name they go by."""

    @staticmethod
    def _person(canonical, *names):
        from types import SimpleNamespace
        return SimpleNamespace(canonical=canonical, all_known_names=lambda: [canonical, *names])

    def test_a_member_without_a_page_is_still_someone_a_card_can_name(self):
        people = card_people([self._person("Marge", "Margie")], ["Homer", "Marge", "Bart"])

        assert people == {"marge": "Marge", "margie": "Marge", "homer": "Homer", "bart": "Bart"}

    def test_before_any_page_the_household_alone(self):
        assert card_people([], ["Homer", "Bart"]) == {"homer": "Homer", "bart": "Bart"}


# ── With person files ──────────────────────────────────────────────

def _diary_household():
    """What the diary command reads of the household,
    `stacklets.memory.bot.cli.diary.household_files`: a module of its
    stacklet's package, which no other stacklet's `cli` shadows."""
    from stacklets.memory.bot.cli.diary import household_files
    return household_files


HOMER = "---\ntype: person\ntitle: Homer Simpson\naccount: homer\n---\n"
MAGGIE = "---\ntype: person\ntitle: Maggie Simpson\naliases:\n  - Margaret\n---\n"


class TestThePersonFilesDecideWhoTheDiaryKnows:
    """Once person files exist, the diary listens for everyone they declare.

    The accounts (FAMILY_NAMES) only stand in until then. Maggie has no
    account; her file makes her known, and her aliases are names whisper
    should expect and a card can use.
    """

    @staticmethod
    def _instance(tmp_path, monkeypatch, people: dict[str, str] | None):
        vault, brain = tmp_path / "vault", tmp_path / "brain"
        (vault / "family").mkdir(parents=True)
        (brain / "media").mkdir(parents=True)
        (brain / "media" / "about.md").write_text(
            "---\ntitle: Margaret\nslug: media\ntype: person\ncanonical: Margaret\n---\n")
        for person_id, text in (people or {}).items():
            (vault / "family" / "people").mkdir(parents=True, exist_ok=True)
            (vault / "family" / "people" / f"{person_id}.md").write_text(text)
        monkeypatch.setenv("MEMORY_VAULT_DIR", str(vault))
        monkeypatch.setenv("BRAIN_REPO_DIR", str(brain))
        monkeypatch.setenv("SHARED_BUCKET", "family")
        monkeypatch.setenv("FAMILY_NAMES", "Homer Simpson,Marge Simpson")
        return _diary_household()

    def test_before_the_files_the_accounts_alone(self, tmp_path, monkeypatch):
        cli = self._instance(tmp_path, monkeypatch, None)
        assert cli.known_names() == ["Homer Simpson", "Marge Simpson"]

    def test_with_files_every_person_and_every_name_they_go_by(self, tmp_path, monkeypatch):
        cli = self._instance(tmp_path, monkeypatch, {"homer": HOMER, "maggie": MAGGIE})
        assert cli.known_names() == [
            "Homer Simpson", "Homer", "Maggie Simpson", "Maggie", "Margaret"]

    def test_a_page_left_over_for_a_folder_is_not_family(self, tmp_path, monkeypatch):
        """The old roster made `media/` a person page; it no longer counts."""
        cli = self._instance(tmp_path, monkeypatch, {"homer": HOMER})
        assert cli.known_names() == ["Homer Simpson", "Homer"]

    def test_a_card_about_margaret_is_about_maggie(self, tmp_path, monkeypatch):
        cli = self._instance(tmp_path, monkeypatch, {"homer": HOMER, "maggie": MAGGIE})
        _topics, people, section, _lang, _declared = cli.bucket_vocabulary("family")
        assert people["margaret"] == "Maggie"
        assert people["maggie simpson"] == "Maggie"
        assert "  - Maggie (Maggie Simpson, Margaret)" in section

    def test_a_card_names_the_person_by_their_id(self, tmp_path, monkeypatch):
        """ADR-017 §4: the card's `persons` holds Maggie's id, whatever name
        the entry used for her."""

        cli = self._instance(tmp_path, monkeypatch, {"homer": HOMER, "maggie": MAGGIE})
        topics, people, _section, _lang, declared = cli.bucket_vocabulary("family")
        read = extraction_from({"persons": ["Margaret", "Homer"]}, topics=topics,
                                          people=people, declared=declared, model="")
        assert read.persons == ["maggie", "homer"] and read.unknown == []
