"""`stack memory list`: the family's lists, changed one item at a time.

The caller names an item, never a line. The command finds it, changes
that line and nothing else, and answers with what happened, because a
whole-page rewrite drops ticks. Whatever
the caller cannot know is refused with the choices it has: an item
that matches several, a section the store list does not have, a person
the family never declared, a list that does not exist.

Each command runs the whole way an instance runs it, in this process:
through core's card door to the curator's API, whose card store commits
to the curator's clone and pushes to Forgejo, a bare repository here
(`running_memory`, memory's test instance). What a test reads back is Forgejo's
file and commits; data a test needs first is edited in Forgejo by a
person and pulled by the curator, never written into the clone.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent

from tests.memory.unit.instance import clone_of, commit_as, running_memory  # noqa: E402



from stack.stacklet_code import load  # noqa: E402

list_cli = load(_REPO_ROOT / "stacklets" / "memory", _REPO_ROOT / "stacklets" / "memory" / "cli" / "list.py")

TODAY = datetime.now(UTC).date().isoformat()
GROCERIES = "family/lists/einkaufsliste.md"
STORE = ["--section", "Gemüse & Obst", "--section", "Milchprodukte & Eier"]
# How the refusal of an unclear tick ends: both ways to answer the question.
ADD_ALL = "Name the item more exactly. If every one is meant, add --all to tick every one."
PEOPLE = {"homer": "Homer Simpson", "marge": "Marge Simpson"}


@pytest.fixture
def store(tmp_path):
    """The family's memory as a list command reaches it, holding the people."""
    people = {f"family/people/{pid}.md": f"---\ntype: person\ntitle: {name}\naccount: {pid}\n---\n"
              for pid, name in PEOPLE.items()}
    with running_memory(tmp_path, people) as memory:
        yield memory


@pytest.fixture
def run(store):
    def _go(*argv):
        return list_cli.run(list(argv), None, store.config)
    return _go


@pytest.fixture
def groceries(run):
    run("create", "einkaufsliste", "--title", "Einkaufsliste",
        "--description", "Was wir im Supermarkt brauchen", *STORE, "--as", "marge")
    return GROCERIES


class TestStartingAList:
    def test_a_new_list_is_a_file_in_the_lists_folder(self, run, store, groceries):
        assert store.text(groceries).startswith("---\ntype: list\ncard_id: list-einkaufsliste\ntitle: Einkaufsliste\n")
        assert store.commits[-1][:2] == (groceries, "marge")

    def test_show_names_every_list_with_what_is_open(self, run, groceries):
        run("add", "einkaufsliste", "Äpfel", "--as", "marge")
        result = run("show")
        assert result["lists"] == [{"slug": "einkaufsliste", "title": "Einkaufsliste",
                                    "description": "Was wir im Supermarkt brauchen",
                                    "kind": "todo", "topics": [], "open": 1}]

    def test_a_list_that_exists_is_not_started_again(self, run, groceries):
        result = run("create", "einkaufsliste", "--title", "Noch eine", "--as", "homer")
        assert "is taken" in result["error"]

    def test_a_list_named_by_its_title_alone_gets_a_slug_from_it(self, run, store):
        result = run("create", "--title", "Garage aufräumen", "--as", "homer")
        assert result["path"] == "family/lists/garage-aufraumen.md"

    def test_a_packing_list_is_started_as_a_checklist(self, run, store):
        """Its ticks stay for the next trip; a todo list would archive them overnight."""
        result = run("create", "packliste", "--title", "Packliste", "--kind", "checklist",
                     "--as", "marge")
        assert "kind: checklist\n" in store.text(result["path"])

    def test_a_list_turns_into_a_checklist(self, run, store, groceries):
        run("set", "einkaufsliste", "--kind", "checklist", "--as", "marge")
        assert "kind: checklist\n" in store.text("family/lists/einkaufsliste.md")

    def test_an_appointment_needs_its_date(self, run, store):
        """A calendar is ordered by date and cleared by it; an entry without one would stay forever."""
        run("create", "termine", "--title", "Termine", "--kind", "calendar", "--as", "marge")
        refused = run("add", "termine", "Elternabend", "--as", "marge")
        assert "needs its date" in refused["error"]
        run("add", "termine", "Elternabend", "--due", "2026-11-17", "--as", "marge")
        run("add", "termine", "Theater", "--due", "2026-11-03", "--as", "marge")
        assert store.text("family/lists/termine.md").index("Theater") < \
            store.text("family/lists/termine.md").index("Elternabend")

    def test_a_slug_is_lowercase_words_and_dashes(self, run):
        assert "not a slug" in run("create", "!!!", "--title", "x", "--as", "marge")["error"]

    def test_a_change_without_a_person_is_refused(self, run, store, groceries):
        commits = len(store.commits)
        result = run("add", "einkaufsliste", "Milch")
        assert result["error"] == "say who adds: add --as <person>, the family member it is for"
        assert len(store.commits) == commits


class TestAddingItems:
    def test_items_land_in_their_section_in_walking_order(self, run, store, groceries):
        run("add", "einkaufsliste", "Joghurt", "--section", "milchprodukte & eier", "--as", "marge")
        run("add", "einkaufsliste", "Äpfel", "--section", "Gemüse & Obst", "--as", "marge")
        body = store.text(groceries).split("---\n", 2)[2]
        assert body == "\n## Gemüse & Obst\n- [ ] Äpfel\n\n## Milchprodukte & Eier\n- [ ] Joghurt\n"

    def test_a_section_the_list_does_not_have_is_refused_with_its_sections(self, run, store,
                                                                        groceries):
        result = run("add", "einkaufsliste", "Joghurt", "--section", "Dairy", "--as", "marge")
        assert result["error"] == ("Einkaufsliste has no section 'Dairy'. "
                                   "Sections: Gemüse & Obst; Milchprodukte & Eier")
        assert "Joghurt" not in store.text(groceries)

    def test_several_items_are_one_commit(self, run, store, groceries):
        commits = len(store.commits)
        result = run("add", "einkaufsliste", "Milch", "Eier", "--as", "marge")
        assert result["summary"] == "added Milch; Eier to Einkaufsliste"
        assert len(store.commits) == commits + 1

    def test_an_item_already_open_is_not_added_twice(self, run, store, groceries):
        run("add", "einkaufsliste", "Milch", "--as", "marge")
        commits = len(store.commits)
        result = run("add", "einkaufsliste", "milch", "--as", "homer")
        assert result["committed"] is False
        assert result["summary"] == "'Milch' is already on Einkaufsliste"
        assert len(store.commits) == commits

    def test_people_and_a_due_date_are_written_as_fields(self, run, store, groceries):
        run("add", "einkaufsliste", "Kuchen für die Schule", "--for", "Marge", "--for", "homer",
            "--due", "2026-10-20", "--as", "marge")
        assert ("- [ ] Kuchen für die Schule [Marge](../people/marge.md) "
                "[Homer](../people/homer.md) 📅 2026-10-20") in store.text(groceries)

    def test_someone_the_family_never_declared_is_refused(self, run, groceries):
        result = run("add", "einkaufsliste", "Bier", "--for", "Barney", "--as", "homer")
        assert result["error"] == "nobody called 'Barney' in the family. People: Homer, Marge"

    def test_a_due_date_is_a_day(self, run, groceries):
        result = run("add", "einkaufsliste", "Milch", "--due", "Friday", "--as", "marge")
        assert "not a date" in result["error"]


class TestKnownItems:
    """An item the household had before goes where it was last bought."""

    @pytest.fixture
    def shops(self, run, store, groceries):
        run("create", "markt", "--title", "Wochenmarkt", "--description", "Samstags: Gemüse, Käse",
            "--section", "Käse", "--as", "marge")
        store.edited_in_forgejo({
            "family/lists/archive/einkaufsliste/2026-10.md":
                "---\ntype: list\ntitle: Einkaufsliste, 2026-10\n---\n\n"
                "## Milchprodukte & Eier\n- [x] Joghurt ✅ 2026-10-03\n- [x] Eier ✅ 2026-10-03\n",
            "family/lists/archive/markt/2026-10.md":
                "---\ntype: list\ntitle: Wochenmarkt, 2026-10\n---\n\n- [x] Eier ✅ 2026-10-10\n"})

    def test_a_known_item_lands_on_its_list_in_its_section_and_spelling(self, run, store, shops):
        result = run("add", "joghurt", "--as", "marge")
        assert result["summary"] == "added Joghurt to Einkaufsliste"
        assert "## Milchprodukte & Eier\n- [ ] Joghurt\n" in store.text(GROCERIES)

    def test_the_latest_purchase_decides_the_list(self, run, store, shops):
        run("add", "Eier", "--as", "marge")
        assert "- [ ] Eier" in store.text("family/lists/markt.md")

    def test_items_known_on_different_lists_go_to_each(self, run, store, shops):
        result = run("add", "Joghurt", "Eier", "--as", "marge")
        assert [r["summary"] for r in result["lists"]] == \
            ["added Joghurt to Einkaufsliste", "added Eier to Wochenmarkt"]

    def test_a_named_list_wins_over_where_it_was_bought(self, run, store, shops):
        run("add", "einkaufsliste", "Eier", "--as", "marge")
        assert "## Milchprodukte & Eier\n- [ ] Eier" in store.text(GROCERIES)

    def test_an_unknown_item_without_a_list_names_every_list(self, run, shops):
        result = run("add", "Kerzen", "--as", "marge")
        assert result["error"] == (
            "no list has had 'Kerzen' before; name the list, or start one with "
            "`stack memory list create <name> --title \"<Title>\"`. Lists: einkaufsliste "
            "(Was wir im Supermarkt brauchen); markt (Samstags: Gemüse, Käse)")

    def test_a_topic_narrows_the_lists(self, run, shops):
        result = run("add", "Kerzen", "--topic", "garten", "--as", "marge")
        assert "no list names the topic 'garten'" in result["error"]


class TestAListIsFoundByWhatTheFamilyCallsIt:
    """A list has a short name (`markt`) and a title (`Wochenmarkt`). People
    say the title, often with "list" after it: "was steht auf der
    Wochenmarkt-Liste?" found nothing, and the agent had to ask back."""

    @pytest.fixture
    def markt(self, run):
        run("create", "markt", "--title", "Wochenmarkt", "--as", "marge")
        run("add", "markt", "Eier", "--as", "marge")

    def test_its_title_finds_it(self, run, markt, capsys):
        run("show", "Wochenmarkt")
        assert "Eier" in capsys.readouterr().out

    def test_its_title_with_list_after_it_finds_it(self, run, markt, capsys):
        run("show", "Wochenmarkt-Liste")
        assert "Eier" in capsys.readouterr().out

    def test_a_change_by_title_lands_on_that_list(self, run, store, markt):
        run("add", "Wochenmarkt", "Honig", "--as", "marge")
        assert "Honig" in store.text("family/lists/markt.md")


class TestTheFamilyCalendar:
    """`calendar` names the family calendar, whatever its file is called.

    "Trag es in den Kalender ein" names no list the family has. The calendar's
    file is called after the household language, or whatever the family named
    it, and on an instance where no letter with a date was ever filed there was
    none at all. The agent, with nowhere to put the appointment, wrote it into
    the diary. One name that always works, and a calendar that is there when
    the first date comes, leave nothing to look up or guess.
    """

    @pytest.fixture
    def run_in(self, store):
        def _go(language, *argv):
            stack = {**store.config["stack"],
                     "core": {**store.config["stack"]["core"], "language": language}}
            return list_cli.run(list(argv), None, {**store.config, "stack": stack})
        return _go

    @pytest.fixture
    def kalender(self, run):
        run("create", "kalender", "--title", "Kalender", "--kind", "calendar", "--as", "marge")
        return "family/lists/kalender.md"

    def test_an_entry_lands_on_the_calendar_the_family_has(self, run, store, kalender):
        result = run("add", "calendar", "10:30 Treff am Bahnhof", "--due", "2026-10-18",
                     "--as", "marge")
        assert result["summary"] == "added 10:30 Treff am Bahnhof to Kalender"
        assert "- [ ] 10:30 Treff am Bahnhof 📅 2026-10-18" in store.text(kalender)

    def test_the_first_entry_starts_the_calendar_in_the_household_language(self, run_in, store):
        result = run_in("de", "add", "calendar", "Elternabend", "--due", "2026-11-17",
                        "--as", "marge")
        page = store.text("family/lists/termine.md")
        assert page.startswith("---\ntype: list\ncard_id: list-termine\ntitle: Termine\n")
        assert "kind: calendar\n" in page and "- [ ] Elternabend" in page
        assert result["summary"] == "added Elternabend to Termine"
        assert len(store.commits) == 1

    def test_an_english_household_gets_dates(self, run_in, store):
        run_in("en", "add", "calendar", "Parent evening", "--due", "2026-11-17", "--as", "marge")
        assert "title: Dates\n" in store.text("family/lists/dates.md")

    def test_an_entry_known_from_another_list_still_goes_on_the_calendar(
            self, run, store, groceries, kalender):
        """The name decides, not where the words were last seen."""
        run("add", "einkaufsliste", "Zahnarzt", "--as", "marge")
        run("add", "calendar", "Zahnarzt", "--for", "homer", "--due", "2026-11-05", "--as", "marge")
        assert "Zahnarzt" in store.text(kalender)

    def test_an_entry_still_needs_its_date(self, run, store):
        refused = run("add", "calendar", "Elternabend", "--as", "marge")
        assert "needs its date" in refused["error"]
        assert store.commits == []

    def test_the_name_works_for_showing_and_ticking(self, run, store, kalender):
        run("add", "calendar", "Elternabend", "--due", "2026-11-17", "--as", "marge")
        assert run("show", "calendar")["title"] == "Kalender"
        run("tick", "calendar", "Elternabend", "--as", "marge")
        assert "- [x] Elternabend" in store.text(kalender)

    def test_ticking_on_a_calendar_that_does_not_exist_starts_nothing(self, run, store):
        refused = run("tick", "calendar", "Elternabend", "--as", "marge")
        assert "no list 'calendar'" in refused["error"]
        assert store.commits == []

    def test_a_list_the_family_called_calendar_is_itself(self, run, store, kalender):
        run("create", "calendar", "--title", "Calendar", "--as", "bart")
        run("add", "calendar", "Comics", "--as", "bart")
        assert "Comics" in store.text("family/lists/calendar.md")

    def test_a_date_without_a_list_is_not_put_on_the_calendar(self, run, store, groceries):
        """Without the name nothing is guessed: the caller is asked which list."""
        result = run("add", "Kerzen", "--due", "2026-10-20", "--as", "marge")
        assert "name the list" in result["error"]
        assert store.text("family/lists/dates.md") == ""


class TestReadingTheCalendar:
    """The calendar answers "what is planned this week" with the weekday already said.

    A model counts weekdays instead of computing them: asked for next week, the
    agent called a Friday "Dienstag". So the store names every entry's weekday
    and how far away it is, and the agent only reads it out.
    """

    @pytest.fixture
    def run_in(self, store):
        def _go(language, *argv):
            stack = {**store.config["stack"],
                     "core": {**store.config["stack"]["core"], "language": language}}
            return list_cli.run(list(argv), None, {**store.config, "stack": stack})
        return _go

    @staticmethod
    def _in(days: int) -> str:
        from datetime import timedelta
        return (datetime.now(UTC).date() + timedelta(days=days)).isoformat()

    @pytest.mark.parametrize("language, printed", [
        ("en", "Mon 19 Oct (in 2 days) 17:00 Turnen Bart"),
        ("de", "Mo 19.10. (in 2 Tagen) 17:00 Turnen Bart"),
    ])
    def test_an_entry_named_the_way_the_calendar_prints_it_is_found(self, run_in, store, language,
                                                                     printed):
        """The agent repeats an entry as `show` printed it, day in front."""
        run_in(language, "add", "calendar", "17:00 Turnen Bart", "--due", "2026-10-19", "--as", "marge")

        result = run_in(language, "remove", "calendar", printed, "--as", "marge")

        assert "error" not in result
        assert result["summary"].startswith("removed 17:00 Turnen Bart")

    def test_each_entry_says_its_weekday_in_the_household_language(self, run_in, capsys):
        run_in("de", "add", "calendar", "Weihnachtsessen", "--due", "2026-12-25", "--as", "marge")
        capsys.readouterr()
        result = run_in("de", "show", "calendar")
        assert "Fr 25.12." in capsys.readouterr().out
        assert result["items"][0]["weekday"] == "Fr"
        run_in("en", "show", "calendar")
        assert "Fri 25 Dec" in capsys.readouterr().out

    def test_today_and_tomorrow_are_named_and_later_days_counted(self, run_in, capsys):
        for days, what in ((0, "Grillfest"), (1, "Treff am Bahnhof"), (3, "Elternabend")):
            run_in("de", "add", "calendar", what, "--due", self._in(days), "--as", "marge")
        capsys.readouterr()
        result = run_in("de", "show", "calendar")
        out = capsys.readouterr().out
        assert "(heute) Grillfest" in out
        assert "(morgen) Treff am Bahnhof" in out
        assert "(in 3 Tagen) Elternabend" in out
        assert [i["in_days"] for i in result["items"]] == [0, 1, 3]

    def test_days_limits_the_calendar_to_what_is_coming_up(self, run_in):
        for days, what in ((0, "Grillfest"), (1, "Treff am Bahnhof"), (8, "Zahnarzt")):
            run_in("en", "add", "calendar", what, "--due", self._in(days), "--as", "marge")
        today_and_tomorrow = run_in("en", "show", "calendar", "--days", "2")
        assert [i["text"] for i in today_and_tomorrow["items"]] == ["Grillfest", "Treff am Bahnhof"]
        week = run_in("en", "show", "calendar", "--days", "7")
        assert "Zahnarzt" not in [i["text"] for i in week["items"]]

    def test_other_lists_read_as_before(self, run, groceries, capsys):
        run("add", "einkaufsliste", "Milch", "--due", "2026-12-25", "--as", "marge")
        capsys.readouterr()
        run("show", "einkaufsliste")
        assert "- [ ] Milch  (due 2026-12-25)" in capsys.readouterr().out


class TestTickingOff:
    @pytest.fixture
    def stocked(self, run, groceries):
        run("add", "einkaufsliste", "Hafermilch", "Milch", "Haferflocken", "--as", "marge")
        return groceries

    def test_a_tick_records_the_day(self, run, store, stocked):
        result = run("tick", "einkaufsliste", "Milch", "--as", "@homer:example.org")
        assert f"- [x] Milch {chr(0x2705)} {TODAY}" in store.text(stocked)
        assert result["summary"] == "ticked off Milch on Einkaufsliste"
        assert store.commits[-1][1:] == ("homer", "chore(lists): homer ticked off Milch on Einkaufsliste")

    def test_a_reopened_item_loses_its_tick_day(self, run, store, stocked):
        run("tick", "einkaufsliste", "Milch", "--as", "homer")
        run("untick", "einkaufsliste", "Milch", "--as", "homer")
        assert "- [ ] Milch\n" in store.text(stocked)

    def test_ticking_twice_changes_nothing_and_says_so(self, run, store, stocked):
        run("tick", "einkaufsliste", "Milch", "--as", "homer")
        commits = len(store.commits)
        result = run("tick", "einkaufsliste", "Milch", "--as", "homer")
        assert result["summary"] == "'Milch' is already ticked" and len(store.commits) == commits

    def test_a_name_that_fits_several_items_names_them_all(self, run, store, stocked):
        before = store.text(stocked)
        result = run("tick", "einkaufsliste", "hafer", "--as", "homer")
        assert result["error"] == ("'hafer' matches several items: \"Hafermilch\"; \"Haferflocken\". " + ADD_ALL)
        assert store.text(stocked) == before

    def test_a_name_inside_one_item_and_at_the_start_of_another_asks_which(self, run, store, groceries):
        run("add", "einkaufsliste", "Hafermilch", "Mandel Milch", "Milch 1,5%", "--as", "marge")
        before = store.text(groceries)
        result = run("tick", "einkaufsliste", "Milch", "--as", "homer")
        assert result["error"] == ("'Milch' matches several items: \"Hafermilch\"; \"Mandel Milch\"; "
                                   "\"Milch 1,5%\". " + ADD_ALL)
        assert store.text(groceries) == before

    def test_an_exact_name_wins_over_longer_items(self, run, store, groceries):
        run("add", "einkaufsliste", "Brot", "Brötchen", "--as", "marge")
        run("tick", "einkaufsliste", "Brot", "--as", "homer")
        assert "- [x] Brot" in store.text(groceries) and "- [ ] Brötchen" in store.text(groceries)

    def test_the_only_item_that_fits_is_ticked(self, run, store, groceries):
        run("add", "einkaufsliste", "Milch 1,5%", "Eier", "--as", "marge")
        run("tick", "einkaufsliste", "Milch", "--as", "homer")
        assert "- [x] Milch 1,5%" in store.text(groceries)

    def test_a_tick_ignores_items_that_are_already_ticked(self, run, store, groceries):
        run("add", "einkaufsliste", "Milch 1,5%", "Milch fettarm", "Eier", "--as", "marge")
        run("tick", "einkaufsliste", "Milch 1,5%", "--as", "homer")
        result = run("tick", "einkaufsliste", "Milch", "--as", "homer")
        assert "error" not in result
        assert "- [x] Milch fettarm" in store.text(groceries)

    def test_a_refused_tick_names_only_the_open_items(self, run, groceries):
        run("add", "einkaufsliste", "Milch 1,5%", "Milch fettarm", "Milch laktosefrei",
            "--as", "marge")
        run("tick", "einkaufsliste", "Milch 1,5%", "--as", "homer")
        result = run("tick", "einkaufsliste", "Milch", "--as", "homer")
        assert result["error"] == ("'Milch' matches several items: \"Milch fettarm\"; \"Milch laktosefrei\". " + ADD_ALL)

    def test_a_refused_tick_names_an_item_that_is_open_twice_once(self, run, store, groceries, tmp_path):
        """`add` keeps an open item once, but a person who edits the list in
        Forgejo can write it twice."""
        run("add", "einkaufsliste", "Joghurt natur", "Joghurt Erdbeer", "--as", "marge")
        twice = store.text(groceries) + "- [ ] Joghurt natur\n- [ ] Joghurt Erdbeer\n"
        commit_as(clone_of(store.forgejo, tmp_path / "marge"), "marge", "lists: yoghurt again",
                  {groceries: twice})
        before = store.text(groceries)
        result = run("tick", "einkaufsliste", "Joghurt", "--as", "homer")
        assert result["error"] == ("'Joghurt' matches several items: \"Joghurt natur\"; \"Joghurt Erdbeer\". " + ADD_ALL)
        assert store.text(groceries) == before

    def test_an_untick_ignores_items_that_are_still_open(self, run, store, groceries):
        run("add", "einkaufsliste", "Milch 1,5%", "Milch fettarm", "--as", "marge")
        run("tick", "einkaufsliste", "Milch 1,5%", "--as", "homer")
        result = run("untick", "einkaufsliste", "Milch", "--as", "homer")
        assert "error" not in result
        assert "- [ ] Milch 1,5%" in store.text(groceries)

    def test_a_name_that_fits_nothing_lists_what_is_open(self, run, stocked):
        result = run("tick", "einkaufsliste", "Kaffee", "--as", "homer")
        assert result["error"] == ("no item matching 'Kaffee' on Einkaufsliste. "
                                   "Open items: Hafermilch; Milch; Haferflocken")

    def test_an_item_bought_and_needed_again_is_still_named_by_its_name(self, run, store,
                                                                        stocked):
        run("tick", "einkaufsliste", "Milch", "--as", "homer")
        run("add", "einkaufsliste", "Milch", "--as", "marge")
        assert run("tick", "einkaufsliste", "Milch", "--as", "homer")["committed"] is True
        assert store.text(stocked).count("- [x] Milch") == 2
        assert run("untick", "einkaufsliste", "Milch", "--as", "homer")["committed"] is True

    def test_reset_reopens_everything_ticked(self, run, store, stocked):
        run("tick", "einkaufsliste", "Milch", "Hafermilch", "--as", "homer")
        result = run("reset", "einkaufsliste", "--as", "marge")
        assert result["summary"] == "reopened Hafermilch; Milch on Einkaufsliste"
        assert "- [x]" not in store.text(stocked)


class TestTickingEveryItemANameFits:
    """"Pizza gekauft" fits two items, and the answer to "which one?" can be "both".

    The answer to an unclear name says how to tick them all, because the
    person must be asked only once. Marge runs `./stack memory list` as at a terminal
    (`Stack.run_cli_command`)."""

    ASKED = ("'Pizza' matches several items: \"Pizza Käse\"; \"Pizza Teig\". " + ADD_ALL)

    @pytest.fixture
    def marge(self, store, run, groceries):
        run("add", "einkaufsliste", "Milch", "Pizza Käse", "Pizza Teig", "--as", "marge")
        return store.person("marge")

    @staticmethod
    def _list(person, *argv):
        return person.runs("memory", "list", [*argv, "--as", "marge"])

    @staticmethod
    def _ticked(store, page=GROCERIES):
        return re.findall(r"- \[x\] (.+?) \u2705", store.text(page))

    def test_an_unclear_name_changes_nothing_and_the_answer_names_all(self, store, marge):
        before = store.text(GROCERIES)
        result = self._list(marge, "tick", "einkaufsliste", "Pizza")
        assert result["error"] == self.ASKED
        assert store.text(GROCERIES) == before

    def test_all_with_a_name_ticks_every_item_it_fits(self, store, marge):
        commits = len(store.commits)
        result = self._list(marge, "tick", "einkaufsliste", "Pizza", "--all")
        assert result["summary"] == "ticked off Pizza Käse; Pizza Teig on Einkaufsliste"
        assert self._ticked(store) == ["Pizza Käse", "Pizza Teig"]
        assert len(store.commits) == commits + 1

    @pytest.mark.parametrize("names", [("Milch", "Pizza"), ("Pizza", "Milch", "Pizza")])
    def test_a_clear_name_is_ticked_beside_an_unclear_one(self, store, marge, names):
        result = self._list(marge, "tick", "einkaufsliste", *names)
        assert "error" not in result
        assert self._ticked(store) == ["Milch"]
        assert result["summary"] == "ticked off Milch on Einkaufsliste"
        assert result["unclear"] == [self.ASKED]
        assert "ticked off Milch on Einkaufsliste" in marge.told
        assert marge.told.count(self.ASKED) == 1 and marge.told.endswith(self.ASKED + "\n")
        assert store.commits[-1][2] == "chore(lists): marge ticked off Milch on Einkaufsliste"

    @pytest.mark.parametrize("name", ["einkaufsliste", "Einkaufsliste", "Einkaufs-Liste"])
    def test_all_without_a_name_ticks_every_open_item(self, store, marge, name):
        self._list(marge, "set", "einkaufsliste", "--title", "Einkaufs")
        self._list(marge, "tick", "einkaufsliste", "Milch")
        result = self._list(marge, "tick", name, "--all")
        assert result["summary"] == "ticked off Pizza Käse; Pizza Teig on Einkaufs"
        assert "- [ ]" not in store.text(GROCERIES)

    def test_all_with_nothing_open_changes_nothing_and_says_so(self, store, marge):
        self._list(marge, "tick", "einkaufsliste", "--all")
        commits = len(store.commits)
        assert self._list(marge, "tick", "einkaufsliste", "--all")["summary"] == \
            "nothing is open on Einkaufsliste"
        assert self._list(marge, "tick", "einkaufsliste", "Pizza", "--all")["summary"] == \
            "'Pizza Käse' is already ticked; 'Pizza Teig' is already ticked"
        assert len(store.commits) == commits

    def test_an_untick_asks_and_takes_all_as_a_tick_does(self, store, marge):
        self._list(marge, "tick", "einkaufsliste", "--all")
        result = self._list(marge, "untick", "einkaufsliste", "Milch", "Pizza")
        assert result["summary"] == "reopened Milch on Einkaufsliste"
        assert result["unclear"] == [self.ASKED.replace("to tick", "to untick")]
        assert self._ticked(store) == ["Pizza Käse", "Pizza Teig"]
        self._list(marge, "untick", "einkaufsliste", "Pizza", "--all")
        assert self._ticked(store) == []
        self._list(marge, "tick", "einkaufsliste", "--all")
        self._list(marge, "untick", "einkaufsliste", "--all")
        assert self._ticked(store) == []

    def test_a_remove_refuses_an_unclear_name_and_takes_no_all(self, store, marge):
        before = store.text(GROCERIES)
        result = self._list(marge, "remove", "einkaufsliste", "Milch", "Pizza")
        assert result["error"] == ("'Pizza' matches several items: Pizza Käse; Pizza Teig. "
                                   "Name the item more exactly.")
        assert "error" in self._list(marge, "remove", "einkaufsliste", "Pizza", "--all")
        assert store.text(GROCERIES) == before

    def test_a_name_on_no_item_still_refuses_the_whole_tick(self, store, marge):
        before = store.text(GROCERIES)
        result = self._list(marge, "tick", "einkaufsliste", "Milch", "Pizza", "Kaffee")
        assert result["error"].startswith("no item matching 'Kaffee'")
        assert store.text(GROCERIES) == before

    def test_without_a_list_the_clear_item_on_another_list_is_ticked(self, store, marge):
        self._list(marge, "create", "education", "--title", "Education")
        self._list(marge, "add", "education", "Pay the trip fee")
        result = self._list(marge, "tick", "Pizza", "trip fee")
        assert "error" not in result
        assert self._ticked(store, "family/lists/education.md") == ["Pay the trip fee"]
        assert result["unclear"] == [self.ASKED] and self.ASKED in marge.told
        self._list(marge, "tick", "Pizza", "--all")
        assert self._ticked(store) == ["Pizza Käse", "Pizza Teig"]

    def test_all_needs_a_list_or_a_name(self, store, marge):
        before = store.text(GROCERIES)
        assert "error" in self._list(marge, "tick", "--all")
        assert self._list(marge, "tick", "einkaufsliste")["error"] == "name at least one item"
        assert store.text(GROCERIES) == before


class TestANameSentAsSeparateWords:
    """An agent can send `tick groceries Pizza Teig` as the arguments "Pizza" and "Teig".

    Read as two names, "Pizza" fits two items and the person is asked again
    after every answer. Words that together are one item are that item."""

    @pytest.fixture
    def marge(self, store, run, groceries):
        run("add", "einkaufsliste", "Pizza Käse", "Pizza Teig", "Milch", "Brot", "--as", "marge")
        return store.person("marge")

    @staticmethod
    def _list(person, *argv):
        return person.runs("memory", "list", [*argv, "--as", "marge"])

    @pytest.mark.parametrize("words, ticked", [
        (["Pizza", "Teig"], "Pizza Teig"),
        (["pizza", "KAESE"], "Pizza Käse"),
        (["Pizza", "Käse", "Pizza", "Teig"], "Pizza Käse; Pizza Teig"),
        (["Milch", "Pizza", "Teig", "Brot"], "Milch; Pizza Teig; Brot"),
        (["Milch", "Brot"], "Milch; Brot"),
    ])
    def test_the_words_of_one_item_tick_that_item(self, marge, words, ticked):
        result = self._list(marge, "tick", "einkaufsliste", *words)
        assert "error" not in result and "unclear" not in result
        assert result["summary"] == f"ticked off {ticked} on Einkaufsliste"

    def test_the_longest_item_the_words_spell_is_meant(self, marge):
        self._list(marge, "add", "einkaufsliste", "Pizza Teig hell")
        result = self._list(marge, "tick", "einkaufsliste", "Pizza", "Teig", "hell")
        assert result["summary"] == "ticked off Pizza Teig hell on Einkaufsliste"

    def test_words_that_are_only_part_of_an_item_stay_separate_names(self, marge):
        self._list(marge, "add", "einkaufsliste", "Pizza Teig hell")
        self._list(marge, "remove", "einkaufsliste", "Pizza Teig")
        result = self._list(marge, "tick", "einkaufsliste", "Pizza", "Teig")
        assert result["summary"] == "ticked off Pizza Teig hell on Einkaufsliste"
        assert result["unclear"][0].startswith("'Pizza' matches several items: ")

    def test_the_same_split_tick_again_changes_nothing(self, store, marge):
        """Read as two names, "Pizza" would now fit only "Pizza Käse", which nobody bought."""
        self._list(marge, "tick", "einkaufsliste", "Pizza", "Teig")
        before = store.text(GROCERIES)
        result = self._list(marge, "tick", "einkaufsliste", "Pizza", "Teig")
        assert result["summary"] == "'Pizza Teig' is already ticked"
        assert result["committed"] is False and store.text(GROCERIES) == before

    def test_the_same_split_untick_again_changes_nothing(self, store, marge):
        self._list(marge, "tick", "einkaufsliste", "Pizza Käse")
        before = store.text(GROCERIES)
        result = self._list(marge, "untick", "einkaufsliste", "Pizza", "Teig")
        assert result["summary"] == "'Pizza Teig' is already open"
        assert store.text(GROCERIES) == before

    def test_a_split_remove_of_a_ticked_item_leaves_the_open_ones(self, store, marge):
        self._list(marge, "tick", "einkaufsliste", "Pizza Teig")
        result = self._list(marge, "remove", "einkaufsliste", "Pizza", "Teig")
        assert result["summary"] == "removed Pizza Teig from Einkaufsliste"
        assert "- [ ] Pizza Käse" in store.text(GROCERIES)

    def test_open_items_come_before_a_ticked_one_the_same_words_spell(self, marge):
        self._list(marge, "add", "einkaufsliste", "Milch Brot")
        self._list(marge, "tick", "einkaufsliste", "Milch Brot")
        result = self._list(marge, "tick", "einkaufsliste", "Milch", "Brot")
        assert result["summary"] == "ticked off Milch; Brot on Einkaufsliste"

    def test_a_ticked_item_is_not_cut_down_to_a_shorter_open_one(self, store, marge):
        self._list(marge, "add", "einkaufsliste", "Pizza Teig hell")
        self._list(marge, "tick", "einkaufsliste", "Pizza Teig hell")
        before = store.text(GROCERIES)
        result = self._list(marge, "tick", "einkaufsliste", "Pizza", "Teig", "hell")
        assert result["summary"] == "'Pizza Teig hell' is already ticked"
        assert store.text(GROCERIES) == before

    def test_an_untick_reads_the_words_against_the_ticked_items(self, marge):
        self._list(marge, "tick", "einkaufsliste", "--all")
        result = self._list(marge, "untick", "einkaufsliste", "Pizza", "Teig")
        assert result["summary"] == "reopened Pizza Teig on Einkaufsliste"
        assert "unclear" not in result

    def test_a_remove_takes_only_the_item_the_words_spell(self, store, marge):
        result = self._list(marge, "remove", "einkaufsliste", "Pizza", "Teig")
        assert result["summary"] == "removed Pizza Teig from Einkaufsliste"
        assert "- [ ] Pizza Käse" in store.text(GROCERIES)

    def test_the_words_are_one_item_when_no_list_is_named(self, marge):
        result = self._list(marge, "tick", "Pizza", "Teig")
        assert result["summary"] == "ticked off Pizza Teig on Einkaufsliste"
        assert "unclear" not in result

    def test_the_words_are_one_date_on_a_persons_own_calendar(self, marge):
        for date in ("Zahnarzt Kontrolle", "Zahnarzt Reinigung"):
            added = self._list(marge, "add", "calendar", date, "--due", "2099-12-02", "--private")
            assert "error" not in added
        result = self._list(marge, "tick", "calendar", "Zahnarzt", "Kontrolle", "--private")
        assert "error" not in result and "unclear" not in result
        assert result["summary"].startswith("ticked off Zahnarzt Kontrolle on ")


class TestTickingWithoutNamingTheList:
    """"I signed the permission slip" ticks it on whichever list the archivist put it."""

    @pytest.fixture
    def school(self, run, groceries):
        run("create", "education", "--title", "Education", "--as", "marge")
        run("add", "education", "Sign the permission slip", "Pay the trip fee", "--as", "marge")
        run("add", "einkaufsliste", "Milch", "--as", "marge")

    def test_an_item_is_found_on_its_list(self, run, store, school):
        result = run("tick", "permission slip", "--as", "marge")
        assert result["summary"] == "ticked off Sign the permission slip on Education"
        assert "- [x] Sign the permission slip" in store.text("family/lists/education.md")

    def test_items_on_different_lists_are_each_ticked_there(self, run, school):
        result = run("tick", "trip fee", "Milch", "--as", "homer")
        assert [r["summary"] for r in result["lists"]] == [
            "ticked off Pay the trip fee on Education", "ticked off Milch on Einkaufsliste"]

    def test_the_open_one_is_ticked_when_another_list_has_it_ticked(self, run, store, school):
        run("add", "education", "Milch", "--as", "marge")
        run("tick", "education", "Milch", "--as", "marge")
        run("tick", "Milch", "--as", "homer")
        assert "- [x] Milch" in store.text(GROCERIES)

    def test_an_item_open_on_two_lists_is_refused_with_both(self, run, school):
        run("add", "education", "Milch", "--as", "marge")
        result = run("tick", "Milch", "--as", "homer")
        assert result["error"] == ("'Milch' is on several lists (education: Milch; "
                                   "einkaufsliste: Milch). Name the list.")

    def test_an_item_on_no_list_is_refused(self, run, school):
        assert run("tick", "Kaffee", "--as", "homer")["error"] == "no item matching 'Kaffee' on any list"


class TestRemovingAndMoving:
    def test_removing_the_last_item_of_a_section_removes_its_heading(self, run, store, groceries):
        run("add", "einkaufsliste", "Äpfel", "--section", "Gemüse & Obst", "--as", "marge")
        run("add", "einkaufsliste", "Joghurt", "--section", "Milchprodukte & Eier", "--as", "marge")
        run("remove", "einkaufsliste", "Äpfel", "--as", "marge")
        assert store.text(groceries).split("---\n", 2)[2] == \
            "\n## Milchprodukte & Eier\n- [ ] Joghurt\n"

    def test_a_moved_item_keeps_its_people_and_leaves_the_old_list(self, run, store, groceries,
                                                                   capsys):
        run("create", "markt", "--title", "Wochenmarkt", "--as", "marge")
        run("add", "einkaufsliste", "Eier", "--section", "Milchprodukte & Eier", "--for", "homer",
            "--as", "marge")
        capsys.readouterr()
        result = run("move", "einkaufsliste", "Eier", "--to", "markt", "--as", "marge")
        assert "error" not in result
        assert capsys.readouterr().out.splitlines()[0] == \
            "moved Eier from Einkaufsliste to Wochenmarkt (by marge)", "one move, one line"
        assert "- [ ] Eier [Homer](../people/homer.md)" in store.text("family/lists/markt.md")
        assert store.text(groceries).endswith("  - Milchprodukte & Eier\n---\n"), \
            "the old list is empty again, with no heading left behind"

    def test_an_item_whose_name_is_part_of_another_still_arrives(self, run, store, groceries):
        """A move removes the item from the old list, so the new one must hold it."""
        run("create", "markt", "--title", "Wochenmarkt", "--as", "marge")
        run("add", "markt", "Bio-Eier", "--as", "marge")
        run("add", "einkaufsliste", "Eier", "--section", "Milchprodukte & Eier", "--as", "marge")
        run("move", "einkaufsliste", "Eier", "--to", "markt", "--as", "marge")
        assert "- [ ] Eier\n" in store.text("family/lists/markt.md")

    def test_an_item_ticked_on_the_other_list_arrives_open(self, run, store, groceries):
        run("create", "markt", "--title", "Wochenmarkt", "--as", "marge")
        run("add", "markt", "Eier", "--as", "marge")
        run("tick", "markt", "Eier", "--as", "marge")
        run("add", "einkaufsliste", "Eier", "--section", "Milchprodukte & Eier", "--as", "marge")
        run("move", "einkaufsliste", "Eier", "--to", "markt", "--as", "marge")
        assert "- [ ] Eier\n" in store.text("family/lists/markt.md")

    def test_an_item_open_on_both_lists_is_kept_once(self, run, store, groceries):
        run("create", "markt", "--title", "Wochenmarkt", "--as", "marge")
        run("add", "markt", "Eier", "--as", "marge")
        run("add", "einkaufsliste", "Eier", "--section", "Milchprodukte & Eier", "--as", "marge")
        run("move", "einkaufsliste", "Eier", "--to", "markt", "--as", "marge")
        assert store.text("family/lists/markt.md").count("Eier") == 1
        assert "Eier\n" not in store.text(groceries).split("---\n", 2)[2]

    def test_a_list_that_does_not_exist_is_refused_with_the_lists_and_sections(self, run,
                                                                              groceries):
        result = run("move", "einkaufsliste", "Eier", "--to", "baumarkt", "--as", "marge")
        assert result["error"] == (
            "--to 'baumarkt' names no list and no section of Einkaufsliste. "
            "Lists: einkaufsliste. Sections of Einkaufsliste: Gemüse & Obst; Milchprodukte & Eier")


class TestMovingWithinAList:
    """An item moves to another section of its list and is never lost (#393).

    Asked to sort the groceries by aisle, the agent ran `add --section` on
    items already on the list (nothing moved), then `move --to` the same
    list, which deleted the item: the add was skipped as a duplicate and
    the remove that followed took the only line. A move within one list is
    one change of the file, so nothing can fail between taking the item
    out and putting it back.
    """

    DAIRY = "Milchprodukte & Eier"

    @pytest.fixture
    def eggs(self, run, groceries):
        run("add", "einkaufsliste", "Eier", "--for", "homer", "--due", "2026-11-10", "--as", "marge")
        return groceries

    def _body(self, store) -> str:
        return store.text(GROCERIES).split("---\n", 2)[2]

    def test_add_with_a_section_moves_an_item_already_there(self, run, store, eggs):
        commits = len(store.commits)
        result = run("add", "einkaufsliste", "Eier", "--section", self.DAIRY, "--as", "marge")
        assert result["summary"] == "moved Eier to section Milchprodukte & Eier on Einkaufsliste"
        assert self._body(store) == \
            "\n## Milchprodukte & Eier\n- [ ] Eier [Homer](../people/homer.md) 📅 2026-11-10\n"
        assert len(store.commits) == commits + 1

    def test_several_items_move_and_new_ones_are_added_in_one_commit(self, run, store, eggs):
        run("add", "einkaufsliste", "Milch", "--as", "marge")
        commits = len(store.commits)
        result = run("add", "einkaufsliste", "Eier", "Milch", "Butter", "--section", self.DAIRY,
                     "--as", "marge")
        assert result["summary"] == ("added Butter to Einkaufsliste; "
                                     "moved Eier; Milch to section Milchprodukte & Eier on Einkaufsliste")
        body = self._body(store)
        assert body.startswith("\n## Milchprodukte & Eier\n")
        assert [body.count(f"- [ ] {name}") for name in ("Eier", "Milch", "Butter")] == [1, 1, 1]
        assert len(store.commits) == commits + 1

    @pytest.mark.parametrize("to", [["--to", "einkaufsliste"], []], ids=["to-itself", "no-to"])
    def test_move_with_a_section_moves_it_within_the_list(self, run, store, eggs, to):
        commits = len(store.commits)
        result = run("move", "einkaufsliste", "Eier", *to, "--section", self.DAIRY, "--as", "marge")
        assert result["summary"] == "moved Eier to section Milchprodukte & Eier on Einkaufsliste"
        assert self._body(store) == \
            "\n## Milchprodukte & Eier\n- [ ] Eier [Homer](../people/homer.md) 📅 2026-11-10\n"
        assert len(store.commits) == commits + 1

    def test_a_move_to_the_same_list_without_a_section_is_refused(self, run, store, eggs):
        before, commits = store.text(GROCERIES), len(store.commits)
        result = run("move", "einkaufsliste", "Eier", "--to", "einkaufsliste", "--as", "marge")
        assert "\n" not in result["error"]
        assert "add einkaufsliste Eier --section" in result["error"]
        assert store.text(GROCERIES) == before and len(store.commits) == commits

    def test_a_move_within_the_list_matches_the_whole_name(self, run, store, groceries):
        """"Eier" is not "Bio-Eier": a part of a name moves nothing."""
        run("add", "einkaufsliste", "Bio-Eier", "--as", "marge")
        before = store.text(GROCERIES)
        result = run("move", "einkaufsliste", "Eier", "--section", self.DAIRY, "--as", "marge")
        assert "Bio-Eier" in result["error"]
        assert store.text(GROCERIES) == before

    def test_a_section_the_list_does_not_have_is_refused(self, run, store, eggs):
        before = store.text(GROCERIES)
        result = run("move", "einkaufsliste", "Eier", "--section", "Dairy", "--as", "marge")
        assert result["error"] == ("Einkaufsliste has no section 'Dairy'. "
                                   "Sections: Gemüse & Obst; Milchprodukte & Eier")
        assert store.text(GROCERIES) == before

    def test_only_the_open_item_moves_when_a_ticked_one_has_its_name(self, run, store, groceries):
        run("add", "einkaufsliste", "Eier", "--section", "Gemüse & Obst", "--as", "marge")
        run("tick", "einkaufsliste", "Eier", "--as", "homer")
        run("add", "einkaufsliste", "Eier", "--as", "marge")
        run("add", "einkaufsliste", "Eier", "--section", self.DAIRY, "--as", "marge")
        body = self._body(store)
        assert f"## Gemüse & Obst\n- [x] Eier ✅ {TODAY}\n" in body
        assert "## Milchprodukte & Eier\n- [ ] Eier\n" in body
        assert body.count("Eier\n") == 2

    def test_a_list_without_sections_gets_the_heading(self, run, store):
        run("create", "markt", "--title", "Wochenmarkt", "--as", "marge")
        run("add", "markt", "Honig", "--as", "marge")
        run("add", "markt", "Honig", "--section", "Imker", "--as", "marge")
        assert store.text("family/lists/markt.md").endswith("---\n\n## Imker\n- [ ] Honig\n")

    def test_an_item_already_in_the_section_changes_nothing(self, run, store, groceries):
        run("add", "einkaufsliste", "Eier", "--section", self.DAIRY, "--as", "marge")
        commits = len(store.commits)
        result = run("add", "einkaufsliste", "eier", "--section", self.DAIRY, "--as", "marge")
        assert result["committed"] is False
        assert result["summary"] == "'Eier' is already under Milchprodukte & Eier on Einkaufsliste"
        assert len(store.commits) == commits

    def test_add_without_a_section_leaves_an_item_where_it_is(self, run, store, groceries):
        run("add", "einkaufsliste", "Eier", "--section", self.DAIRY, "--as", "marge")
        before, commits = store.text(GROCERIES), len(store.commits)
        result = run("add", "einkaufsliste", "Eier", "--as", "marge")
        assert result["summary"] == "'Eier' is already on Einkaufsliste"
        assert store.text(GROCERIES) == before and len(store.commits) == commits

    def test_people_and_a_date_given_with_a_move_are_said_to_be_for_new_items(self, run, store,
                                                                              eggs):
        result = run("add", "einkaufsliste", "Eier", "--section", self.DAIRY, "--for", "marge",
                     "--due", "2026-12-01", "--as", "marge")
        assert result["summary"].endswith("--for and --due were given to new items only; "
                                          "an item already on the list keeps its own")
        assert "- [ ] Eier [Homer](../people/homer.md) 📅 2026-11-10\n" in store.text(GROCERIES)

    def test_the_subject_of_a_move_with_people_or_a_date_names_only_the_move(self, run, store,
                                                                             eggs):
        """The answer's note on --for and --due is for the agent, not for the history."""
        run("add", "einkaufsliste", "Eier", "--section", self.DAIRY, "--for", "marge",
            "--due", "2026-12-01", "--as", "marge")
        subject, _, body = store.commits[-1][2].partition("\n\n")
        assert subject == \
            "chore(lists): marge moved 1 item to section Milchprodukte & Eier on Einkaufsliste"
        assert body.startswith("moved Eier to section Milchprodukte & Eier on Einkaufsliste; --for")

    @pytest.mark.parametrize("argv, error", [
        (["add", "einkaufsliste", "Eier", "Milch", "--section", "Gemüse & Obst",
          "--section", "Milchprodukte & Eier"],
         "--section names 2 sections, and one add puts its items in one section. "
         "Run one add per section: stack memory list add <list> <items> --section <section>"),
        (["move", "einkaufsliste", "Eier", "--section", "Gemüse & Obst",
          "--section", "Milchprodukte & Eier"],
         "--section names 2 sections, and one move puts its items in one section. "
         "Run one move per section: stack memory list move <list> <items> --section <section>"),
        (["move", "einkaufsliste", "Eier", "--to", "Gemüse & Obst", "--to", "Milchprodukte & Eier"],
         "--to names 2 places, and one move puts its items in one place. "
         "Run one move per place: stack memory list move <list> <items> "
         "--to <other list or section>"),
    ], ids=["add-sections", "move-sections", "move-to"])
    def test_one_command_sorting_into_several_sections_is_refused(self, run, store, eggs, argv,
                                                                    error):
        """Asked to sort the list by aisle, the model wrote one add with every item
        and eight --section flags. The last one won, and every item already on the
        list moved to it."""
        run("add", "einkaufsliste", "Milch", "--as", "marge")
        before, commits = store.text(GROCERIES), len(store.commits)
        assert run(*argv, "--as", "marge")["error"] == error
        assert store.text(GROCERIES) == before and len(store.commits) == commits

    def test_the_same_section_twice_is_one_section(self, run, store, eggs):
        result = run("add", "einkaufsliste", "Eier", "--section", self.DAIRY,
                     "--section", "milchprodukte  & eier", "--as", "marge")
        assert result["summary"].startswith("moved Eier to section Milchprodukte & Eier")

    def test_a_blank_section_is_no_section(self, run, store, eggs):
        before = store.text(GROCERIES)
        assert "a move needs another list" in \
            run("move", "einkaufsliste", "Eier", "--section", " ", "--as", "marge")["error"]
        assert store.text(GROCERIES) == before

    def test_a_long_move_counts_its_items_in_the_subject(self, run, store, groceries):
        names = ["Hafermilch ohne Zucker", "Vollkornbrot vom Bäcker"]
        run("add", "einkaufsliste", *names, "--as", "marge")
        run("add", "einkaufsliste", *names, "--section", self.DAIRY, "--as", "marge")
        subject, _, body = store.commits[-1][2].partition("\n\n")
        assert subject == "chore(lists): marge moved 2 items to section Milchprodukte & Eier on Einkaufsliste"
        assert body == f"moved {'; '.join(names)} to section Milchprodukte & Eier on Einkaufsliste"

    def test_to_naming_a_section_of_the_list_moves_it_there(self, run, store, eggs):
        """The model writes the section where the list goes: "die Eier gehören zu
        den Milchprodukten" became `move einkaufsliste Eier --to <section>`."""
        commits = len(store.commits)
        result = run("move", "einkaufsliste", "Eier", "--to", "milchprodukte  & eier", "--as", "marge")
        assert result["summary"] == "moved Eier to section Milchprodukte & Eier on Einkaufsliste"
        assert self._body(store) == \
            "\n## Milchprodukte & Eier\n- [ ] Eier [Homer](../people/homer.md) 📅 2026-11-10\n"
        assert len(store.commits) == commits + 1

    def test_a_list_named_like_the_section_wins(self, run, store, eggs):
        run("create", "milchprodukte", "--title", "Milchprodukte & Eier", "--as", "marge")
        result = run("move", "einkaufsliste", "Eier", "--to", "Milchprodukte & Eier", "--as", "marge")
        assert result["summary"] == "moved Eier from Einkaufsliste to Milchprodukte & Eier"
        assert "- [ ] Eier" in store.text("family/lists/milchprodukte.md")
        assert "- [ ] Eier" not in store.text(GROCERIES)

    def test_to_and_section_naming_two_sections_are_refused(self, run, store, eggs):
        before = store.text(GROCERIES)
        result = run("move", "einkaufsliste", "Eier", "--to", "Gemüse & Obst",
                     "--section", "Milchprodukte & Eier", "--as", "marge")
        assert result["error"] == ("--to 'Gemüse & Obst' and --section 'Milchprodukte & Eier' "
                                   "name two sections of Einkaufsliste; name one")
        assert store.text(GROCERIES) == before
        same = run("move", "einkaufsliste", "Eier", "--to", "gemüse & obst",
                   "--section", "Gemüse & Obst", "--as", "marge")
        assert same["summary"] == "moved Eier to section Gemüse & Obst on Einkaufsliste"

    def test_to_naming_neither_a_list_nor_a_section_changes_nothing(self, run, store):
        """On a list without sections nothing is a section, so a typo never becomes a heading."""
        run("create", "markt", "--title", "Wochenmarkt", "--as", "marge")
        run("add", "markt", "Honig", "--as", "marge")
        before = store.text("family/lists/markt.md")
        result = run("move", "markt", "Honig", "--to", "Imker", "--as", "marge")
        assert result["error"] == ("--to 'Imker' names no list and no section of Wochenmarkt. "
                                   "Lists: markt. Sections of Wochenmarkt: (none)")
        assert store.text("family/lists/markt.md") == before

    def test_a_move_to_another_list_lands_in_the_section_named(self, run, store, eggs):
        run("create", "markt", "--title", "Wochenmarkt", "--section", "Käse", "--section", "Eier",
            "--as", "marge")
        result = run("move", "einkaufsliste", "Eier", "--to", "markt", "--section", "eier",
                     "--as", "marge")
        assert result["summary"] == "moved Eier from Einkaufsliste to Wochenmarkt"
        assert store.text("family/lists/markt.md").endswith(
            "\n## Eier\n- [ ] Eier [Homer](../people/homer.md) 📅 2026-11-10\n")
        assert "- [ ] Eier" not in store.text(GROCERIES)


class TestMovingWithoutNamingTheList:
    """"Put the apples under fruit" names no list: the move finds the list
    holding the item, as a tick does."""

    FRUIT = "Gemüse & Obst"

    @pytest.fixture
    def apples(self, run, groceries):
        run("add", "einkaufsliste", "Äpfel", "--as", "marge")
        return groceries

    def test_an_item_on_one_list_moves_there(self, run, store, apples):
        result = run("move", "Äpfel", "--to", self.FRUIT, "--as", "marge")
        assert result["summary"] == "moved Äpfel to section Gemüse & Obst on Einkaufsliste"
        assert "\n## Gemüse & Obst\n- [ ] Äpfel\n" in store.text(GROCERIES)

    def test_an_item_on_two_lists_is_refused_with_both(self, run, store, apples):
        run("create", "markt", "--title", "Wochenmarkt", "--as", "marge")
        run("add", "markt", "Äpfel", "--as", "marge")
        before, commits = store.text(GROCERIES), len(store.commits)
        result = run("move", "Äpfel", "--to", self.FRUIT, "--as", "marge")
        assert result["error"] == ("'Äpfel' is on several lists (einkaufsliste: Äpfel; "
                                   "markt: Äpfel). Name the list.")
        assert store.text(GROCERIES) == before and len(store.commits) == commits

    def test_a_move_naming_the_list_still_moves(self, run, store, apples):
        result = run("move", "einkaufsliste", "Äpfel", "--to", self.FRUIT, "--as", "marge")
        assert result["summary"] == "moved Äpfel to section Gemüse & Obst on Einkaufsliste"

    def test_an_item_on_no_list_is_refused(self, run, store, apples):
        before, commits = store.text(GROCERIES), len(store.commits)
        result = run("move", "Birnen", "--to", self.FRUIT, "--as", "marge")
        assert result["error"] == "no item matching 'Birnen' on any list"
        assert store.text(GROCERIES) == before and len(store.commits) == commits

    def test_items_on_different_lists_are_refused(self, run, store, apples):
        run("create", "markt", "--title", "Wochenmarkt", "--as", "marge")
        run("add", "markt", "Eier", "--as", "marge")
        commits = len(store.commits)
        result = run("move", "Äpfel", "Eier", "--to", self.FRUIT, "--as", "marge")
        assert result["error"] == ("the items are on several lists (einkaufsliste, markt). "
                                   "Move them one list at a time.")
        assert len(store.commits) == commits

    def test_an_item_moves_to_another_list_from_the_list_holding_it(self, run, store, apples):
        run("create", "markt", "--title", "Wochenmarkt", "--as", "marge")
        result = run("move", "Äpfel", "--to", "markt", "--as", "marge")
        assert result["summary"] == "moved Äpfel from Einkaufsliste to Wochenmarkt"
        assert "- [ ] Äpfel" in store.text("family/lists/markt.md")
        assert "Äpfel" not in store.text(GROCERIES)

    def test_a_misspelt_list_is_refused_with_the_lists(self, run, store, apples):
        commits = len(store.commits)
        result = run("move", "einkaufsl", "Äpfel", "--to", self.FRUIT, "--as", "marge")
        assert result["error"] == "'einkaufsl' names no list and no item. Lists: einkaufsliste"
        assert len(store.commits) == commits


class TestDeletingAList:
    """A list nobody needs any more is deleted, never emptied and left behind.

    Deleting a list that still has open items needs `--yes`: the refusal
    names them, so whoever asked can be asked whether those go too.
    """

    def test_a_list_with_nothing_open_is_deleted_in_one_commit(self, run, store, groceries):
        result = run("delete", "einkaufsliste", "--as", "marge")
        assert result["committed"] and not store.text(groceries)
        assert store.commits[-1][1:] == ("marge", "chore(lists): marge deleted the list Einkaufsliste")

    def test_the_answer_links_no_page_that_is_gone(self, run, groceries, capsys, monkeypatch):
        monkeypatch.setattr(list_cli, "public", lambda page, base: f"https://home.example/go/{page}")
        run("delete", "einkaufsliste", "--as", "marge")
        assert capsys.readouterr().out.splitlines()[-1] == \
            "deleted the list Einkaufsliste (by marge)"

    def test_open_items_are_named_and_kept_without_yes(self, run, store, groceries):
        run("add", "einkaufsliste", "Milch", "Äpfel", "--as", "marge")
        result = run("delete", "einkaufsliste", "--as", "marge")
        assert result["error"] == ("Einkaufsliste still has 2 open items: Milch; Äpfel. "
                                   "Delete it with them: add --yes")
        assert "Milch" in store.text(groceries)

    def test_yes_deletes_it_with_its_open_items(self, run, store, groceries):
        run("add", "einkaufsliste", "Milch", "--as", "marge")
        assert run("delete", "einkaufsliste", "--yes", "--as", "marge")["committed"]
        assert not store.text(groceries)
        assert run("show")["lists"] == []

    def test_its_archive_stays_as_the_history_of_what_was_bought(self, run, store, groceries):
        archive = "family/lists/archive/einkaufsliste/2026-09.md"
        store.edited_in_forgejo(
            {archive: "---\ntype: list\ntitle: Einkaufsliste\n---\n\n- [x] Milch ✅ 2026-09-02\n"})
        run("delete", "einkaufsliste", "--as", "marge")
        assert store.text(archive)

    def test_a_list_that_does_not_exist_is_refused_with_the_lists(self, run, groceries):
        assert run("delete", "baumarkt", "--as", "marge")["error"] == \
            "no list 'baumarkt'. Lists: einkaufsliste"


class TestTheHistory:
    def test_a_long_change_counts_its_items_in_the_subject(self, run, store, groceries):
        names = ["Hafermilch ohne Zucker", "Vollkornbrot vom Bäcker", "Bio-Joghurt Natur"]
        run("add", "einkaufsliste", *names, "--as", "marge")
        subject, _, body = store.commits[-1][2].partition("\n\n")
        assert subject == "chore(lists): marge added 3 items to Einkaufsliste"
        assert body == f"added {'; '.join(names)} to Einkaufsliste"


class TestChangingAList:
    def test_a_list_joins_a_topic_room_after_the_fact(self, run, store, groceries):
        run("add", "einkaufsliste", "Milch", "--as", "marge")
        result = run("set", "einkaufsliste", "--topic", "einkauf", "--as", "marge")
        assert result["summary"] == "changed the topics of Einkaufsliste"
        assert "topics:\n  - einkauf\n" in store.text(groceries)
        assert "- [ ] Milch" in store.text(groceries)

    def test_an_empty_topic_leaves_it_in_none(self, run, store, groceries):
        run("set", "einkaufsliste", "--topic", "", "--as", "marge")
        assert "topics:" not in store.text(groceries)

    def test_a_new_walking_order_reorders_the_sections(self, run, store, groceries):
        run("add", "einkaufsliste", "Äpfel", "--section", "Gemüse & Obst", "--as", "marge")
        run("add", "einkaufsliste", "Milch", "--section", "Milchprodukte & Eier", "--as", "marge")
        run("set", "einkaufsliste", "--section", "Milchprodukte & Eier", "--section", "Gemüse & Obst",
            "--as", "marge")
        body = store.text(groceries).split("---\n", 2)[2]
        assert body.index("Milchprodukte") < body.index("Gemüse")

    @pytest.fixture
    def stocked(self, run, groceries):
        run("add", "einkaufsliste", "Äpfel", "Birnen", "--section", "Gemüse & Obst", "--as", "marge")
        run("add", "einkaufsliste", "Milch", "--section", "Milchprodukte & Eier", "--as", "marge")
        return groceries

    def test_an_order_leaving_out_sections_with_items_is_refused(self, run, store, stocked):
        """Replacing the sections with item names left every item under a heading
        the list no longer knew (#392)."""
        before, commits = store.text(stocked), len(store.commits)
        result = run("set", "einkaufsliste", "--section", "Brot", "--section", "Käse", "--as", "marge")
        assert result["error"] == (
            "the new order leaves out sections that hold items: Gemüse & Obst (2 items); "
            "Milchprodukte & Eier (1 item). Name them too. To rename a section, set the old "
            "and the new name, move the items with `add einkaufsliste <item> --section <new>`, "
            "then set the order without the old one")
        assert store.text(stocked) == before and len(store.commits) == commits

    def test_an_order_naming_every_section_with_items_takes_new_ones(self, run, store, stocked):
        result = run("set", "einkaufsliste", "--section", "Brot", "--section", "milchprodukte & eier",
                     "--section", "Gemüse & Obst", "--as", "marge")
        assert result["committed"] is True
        assert "sections:\n  - Brot\n  - milchprodukte & eier\n  - Gemüse & Obst\n" in \
            store.text(stocked)

    def test_an_order_may_leave_out_empty_sections(self, run, store, groceries):
        run("add", "einkaufsliste", "Milch", "--section", "Milchprodukte & Eier", "--as", "marge")
        result = run("set", "einkaufsliste", "--section", "Milchprodukte & Eier", "--as", "marge")
        assert result["committed"] is True
        assert "  - Gemüse & Obst\n" not in store.text(groceries)

    def test_nothing_to_change_is_refused(self, run, groceries):
        assert run("set", "einkaufsliste", "--as", "marge")["error"].startswith("name what to change")


class TestShowingAList:
    def test_items_appear_under_their_sections_with_who_and_when(self, run, groceries, capsys):
        run("add", "einkaufsliste", "Joghurt", "--section", "Milchprodukte & Eier",
            "--for", "marge", "--due", "2026-10-14", "--as", "marge")
        capsys.readouterr()
        run("show", "einkaufsliste")
        assert capsys.readouterr().out.splitlines()[1:] == [
            "## Milchprodukte & Eier",
            "- [ ] Joghurt  (Marge, due 2026-10-14)",
        ]

    def test_without_a_verb_it_prints_the_verbs(self, run, capsys):
        assert run()["verbs"][0] == "show"
        assert "stack memory list add" in capsys.readouterr().out
