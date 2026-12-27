"""`stack memory person`: show a person, or add one the family knows.

Every person the family knows has a file, `family/people/<id>.md`
(`stack.people`). Account holders get theirs from `stack up memory`.
Everyone else (a baby, a grandparent, the family doctor) is added with
`stack memory person add`. An admin therefore never writes frontmatter by
hand.

A name is how every reader finds a person: the classifier, the transcription
vocabulary, the memory pages. A name that already belongs to someone is
refused with whose it is, because one person must not be split into two
files.

Each command runs the whole way an instance runs it, in this process. It goes
through core's card door to the curator's API. The curator's card store commits to
its clone and pushes to Forgejo, a bare repository here (`running_memory`,
memory's test instance). A page a test needs first is edited in Forgejo by a
person and pulled by the curator, never written into the clone.
"""

from __future__ import annotations

from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent

from tests.memory.unit.instance import running_memory  # noqa: E402
from stack.people import load_people, resolve  # noqa: E402



from stack.stacklet_code import load  # noqa: E402

person_cli = load(_REPO_ROOT / "stacklets" / "memory", _REPO_ROOT / "stacklets" / "memory" / "cli" / "person.py")

MAGGIE = "family/people/maggie.md"


@pytest.fixture
def store(tmp_path):
    """The family's memory as a person command reaches it, holding Homer and Marge."""
    people = {f"family/people/{pid}.md": f"---\ntype: person\ntitle: {name}\naccount: {pid}\n---\n"
              for pid, name in {"homer": "Homer Simpson", "marge": "Marge Simpson"}.items()}
    with running_memory(tmp_path, people) as memory:
        yield memory


@pytest.fixture
def run(store):
    def _go(*argv):
        return person_cli.run(list(argv), None, store.config)
    return _go


class TestAddingAPerson:
    def test_a_person_without_an_account_gets_a_file_under_their_first_name(self, run, store):
        result = run("add", "Maggie Simpson", "--alias", "Margaret", "--as", "marge")

        assert result["path"] == MAGGIE
        assert store.commits == [(MAGGIE, "marge", "people: marge added Maggie Simpson")]

    def test_every_reader_then_knows_them_by_each_name(self, run, store):
        """The file is in the format the classifier, the diary and the memory pages read."""
        run("add", "Maggie Simpson", "--alias", "Margaret", "--alias", "Mags", "--as", "marge")

        people = load_people(store.vault)
        assert resolve("Margaret", people).id == "maggie"
        assert resolve("Mags", people).id == "maggie"
        assert resolve("Maggie Simpson", people).member is False

    def test_a_name_that_belongs_to_someone_is_refused_with_whose_it_is(self, run, store):
        """A second file for one person would split what is filed about them."""
        result = run("add", "Abraham Simpson", "--alias", "Homer Simpson", "--as", "marge")

        assert result["error"] == "'Homer Simpson' is already a name of Homer Simpson (homer)"
        assert store.commits == []

    def test_a_taken_id_is_refused_until_another_is_given(self, run, store):
        """Two people can share a first name; their files cannot share a name."""
        refused = run("add", "Homer Thompson", "--as", "marge")
        assert refused["error"] == ("'homer' is taken by Homer Simpson; "
                                    "give this person another with --id")

        added = run("add", "Homer Thompson", "--id", "homer-thompson", "--as", "marge")
        assert added["path"] == "family/people/homer-thompson.md"

    def test_an_id_is_lowercase_letters_digits_and_dashes(self, run, store):
        result = run("add", "Grampa", "--id", "Grampa Simpson", "--as", "marge")
        assert "not an id" in result["error"]
        assert store.commits == []

    def test_an_addition_without_a_person_is_refused(self, run, store):
        """Every change is a commit with a person's name on it."""
        result = run("add", "Maggie Simpson")
        assert result["error"] == "say who adds them: add --as <person>, the family member it is for"
        assert store.commits == []


class TestTheVerbs:
    def test_show_finds_a_person_by_any_name_they_go_by(self, run, store):
        assert run("show", "Homer Simpson") == {"ok": True, "person": "homer",
                                                "path": "family/people/homer.md"}

    def test_a_name_nobody_has_answers_with_the_people_there_are(self, run):
        assert run("show", "Moe")["error"] == "no person 'Moe'\n  people: homer, marge"

    def test_a_bare_person_lists_its_verbs(self, run):
        assert run()["verbs"] == ["show", "add"]

    def test_a_name_without_a_verb_points_to_show(self, run):
        """`stack memory person <name>` was the read before `add` existed."""
        result = run("homer")
        assert result["error"] == "to read a person: stack memory person show homer"


class TestACardForTheRoom:
    """`show --audience` prints a person's card with the links they may all read.

    Everyone reads the card, because it is in the shared folder. A note in the
    person's own folder is read for them alone
    (`stack.cards.audience.readable`), and so is the link to it.
    """

    @pytest.fixture
    def cards(self, store):
        store.edited_in_forgejo(
            {"homer/notes/donuts.md": "---\ntype: note\ncard_id: note-1a2b3c4d5e\n"
                                      "title: Donuts in the garage\npersons: [homer]\n---\n\nTwo dozen.\n"})

    def test_a_persons_own_note_is_named_for_that_person_alone(self, run, cards, capsys):
        assert run("show", "homer", "--audience", "homer")["person"] == "homer"
        assert "Donuts in the garage" in capsys.readouterr().out

    @pytest.mark.parametrize("audience", ["marge", "homer,marge"])
    def test_anyone_else_listening_gets_the_card_without_it(self, run, cards, capsys, audience):
        assert run("show", "homer", "--audience", audience)["person"] == "homer"
        shown = capsys.readouterr().out
        assert "Homer Simpson" in shown and "Donuts" not in shown

    def test_without_an_audience_the_admin_reads_every_link(self, run, cards, capsys):
        run("show", "homer")
        assert "Donuts in the garage" in capsys.readouterr().out
