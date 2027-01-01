"""The family's lists: one file each, one checkbox line per item.

The format of a list is a contract
(`stacklets/memory/schemas/cards/list.json`, docs/memory-format.md). People
read a list in Obsidian and edit it in Forgejo. The memory commands and the
agent change it, and the memory pages show it. These tests pin:

- An item's fields are the ones Obsidian's Tasks plugin reads: `📅` due,
  `✅` done, at the end of the line.
- People and source records are relative Markdown links. Obsidian, Forgejo and
  the memory pages all follow them, and they survive a move to another file.
- Nothing the family wrote is reinterpreted. A link inside the sentence or a
  web link stays as it is. An unknown field and a note under a heading stay
  too.
- A store list keeps its sections in walking order, whatever order the
  items arrive in.
"""

from __future__ import annotations

import pytest

from stack.frontmatter import parse
from stack.list_items.blocks import move_item
from stack.lists import (
    Item,
    Link,
    Known,
    archive_path,
    archive_over,
    over,
    known_items,
    stamp_ticks,
    ListError,
    format_item,
    insert_item,
    list_path,
    new_list,
    remove_item,
    parse_item,
    person_link,
    read_list,
    relink,
    set_details,
)

GROCERIES = list_path("einkaufsliste", bucket="family")
STORE = ["Gemüse & Obst", "Brot & Backwaren", "Milchprodukte & Eier", "Drogerie"]


def _groceries() -> str:
    return new_list("Einkaufsliste", path=GROCERIES, description="Was wir im Supermarkt brauchen",
                    topics=["einkaeufe-besorgungen"], sections=STORE)


def _add(text: str, name: str, section: str = "", **fields) -> str:
    return insert_item(text, Item(name, section=section, **fields), path=GROCERIES)


def _body(text: str) -> str:
    return text.split("\n---\n", 1)[1]


class TestAnItemLine:
    def test_due_and_done_dates_are_the_obsidian_tasks_fields(self):
        item = parse_item("- [x] Pack sunscreen 📅 2026-10-12 ✅ 2026-10-10", path=GROCERIES)
        assert (item.text, item.done, item.due, item.done_on) == \
            ("Pack sunscreen", True, "2026-10-12", "2026-10-10")

    def test_people_are_relative_links_to_their_person_files(self):
        item = parse_item("- [ ] Sign the field trip form [Homer](../people/homer.md) "
                          "[Marge](../people/marge.md) 📅 2026-10-20", path=GROCERIES)
        assert item.people == ("homer", "marge")
        assert item.text == "Sign the field trip form"

    def test_a_link_to_a_record_names_where_the_item_came_from(self):
        item = parse_item("- [ ] Pay the hospital invoice "
                          "[Rechnung](../documents/2026/09/2026-09-30-hospital-invoice-p63.md)",
                          path=GROCERIES)
        assert item.sources == ("family/documents/2026/09/2026-09-30-hospital-invoice-p63.md",)
        assert item.people == ()

    def test_written_back_it_reads_the_same(self):
        line = ("- [ ] Book the lodge [Homer](../people/homer.md) "
                "[Buchung](../documents/2026/10/lodge-p70.md) 📅 2026-10-14")
        assert format_item(parse_item(line, path=GROCERIES), path=GROCERIES) == line

    def test_a_new_item_is_written_with_its_fields_at_the_end(self):
        item = Item("Book the lodge", links=(person_link("homer", "Homer", bucket="family"),),
                    due="2026-10-14")
        assert format_item(item, path=GROCERIES) == \
            "- [ ] Book the lodge [Homer](../people/homer.md) 📅 2026-10-14"

    def test_its_links_follow_it_to_another_file(self):
        """An archived item still opens the same person file."""
        item = parse_item("- [x] Milch [Marge](../people/marge.md) ✅ 2026-10-10", path=GROCERIES)
        archive = "family/lists/archive/einkaufsliste/2026-10.md"
        assert format_item(item, path=archive) == \
            "- [x] Milch [Marge](../../../people/marge.md) ✅ 2026-10-10"

    def test_any_other_line_is_not_an_item(self):
        assert parse_item("## Milchprodukte & Eier", path=GROCERIES) is None
        assert parse_item("- Milch, without a checkbox", path=GROCERIES) is None


class TestWhatTheFamilyWroteStays:
    def test_a_link_inside_the_sentence_is_text_not_an_assignment(self):
        line = "- [ ] Call [Homer](../people/homer.md) about the car"
        item = parse_item(line, path=GROCERIES)
        assert item.people == () and item.text == "Call [Homer](../people/homer.md) about the car"
        assert format_item(item, path=GROCERIES) == line

    def test_a_web_link_stays_in_the_text(self):
        """Things to order online often carry the shop's link."""
        line = "- [ ] Druckerpatronen [Shop](https://example.com/ink)"
        item = parse_item(line, path=GROCERIES)
        assert item.links == () and format_item(item, path=GROCERIES) == line

    def test_an_unknown_tasks_field_is_kept(self):
        line = "- [ ] Steuererklärung [Homer](../people/homer.md) ⏫"
        item = parse_item(line, path=GROCERIES)
        assert format_item(item, path=GROCERIES) == line

    def test_another_tasks_status_is_kept(self):
        line = "- [-] Kino-Gutschein"
        item = parse_item(line, path=GROCERIES)
        assert not item.done and format_item(item, path=GROCERIES) == line

    def test_a_note_under_a_heading_survives_an_insert(self):
        text = _add(_groceries(), "Äpfel", "Gemüse & Obst")
        text = text.replace("- [ ] Äpfel\n", "- [ ] Äpfel\nNur die vom Bauern!\n")
        text = _add(text, "Birnen", "Gemüse & Obst")
        assert "- [ ] Äpfel\nNur die vom Bauern!\n- [ ] Birnen\n" in text


class TestAList:
    def test_reads_its_title_description_topics_and_sections(self):
        lst = read_list(_groceries(), path=GROCERIES)
        assert (lst.slug, lst.title, lst.description) == \
            ("einkaufsliste", "Einkaufsliste", "Was wir im Supermarkt brauchen")
        assert lst.topics == ["einkaeufe-besorgungen"] and lst.sections == STORE

    def test_each_item_knows_its_section(self):
        text = _add(_add(_groceries(), "Joghurt", "Milchprodukte & Eier"), "Batterien")
        lst = read_list(text, path=GROCERIES)
        assert [(i.text, i.section) for i in lst.items] == \
            [("Batterien", ""), ("Joghurt", "Milchprodukte & Eier")]

    def test_open_items_leave_out_the_ticked_ones(self):
        text = _add(_add(_groceries(), "Milch", "Milchprodukte & Eier", done=True), "Eier",
                    "Milchprodukte & Eier")
        assert [i.text for i in read_list(text, path=GROCERIES).open_items] == ["Eier"]

    def test_a_list_needs_only_a_title(self):
        text = new_list("Garage aufräumen", path="family/lists/garage.md")
        assert text == "---\ntype: list\ncard_id: list-garage\ntitle: Garage aufräumen\n---\n"
        assert read_list(text, path="family/lists/garage.md").items == []

    def test_a_list_is_a_todo_list_unless_its_kind_says_otherwise(self):
        """`kind` is the family memory's field for the variant of a type."""
        path = "family/lists/packliste.md"
        assert read_list(new_list("Garage aufräumen", path=path), path=path).kind == "todo"
        checklist = new_list("Packliste", path=path, kind="checklist")
        assert "kind: checklist\n" in checklist
        assert read_list(checklist, path=path).kind == "checklist"

    def test_a_kind_it_does_not_know_is_refused_with_the_ones_it_does(self):
        """A family member editing the file by hand learns what to write."""
        with pytest.raises(ListError, match="todo, checklist"):
            read_list("---\ntype: list\ntitle: Packliste\nkind: packing\n---\n",
                      path="family/lists/packliste.md")

    def test_a_file_that_is_not_a_list_is_refused(self):
        with pytest.raises(ListError, match="not a list"):
            read_list("---\ntype: note\ntitle: Einkauf\ntimestamp: x\n---\n",
                      path="family/lists/einkauf.md")


class TestTheWalkingOrder:
    """Sections stay in the order of `sections`, whatever order items arrive in."""

    def test_sections_appear_in_store_order(self):
        text = _groceries()
        for name, section in [("Zahnpasta", "Drogerie"), ("Joghurt", "Milchprodukte & Eier"),
                              ("Äpfel", "Gemüse & Obst"), ("Brezeln", "Brot & Backwaren")]:
            text = _add(text, name, section)
        assert _body(text) == (
            "\n## Gemüse & Obst\n- [ ] Äpfel\n"
            "\n## Brot & Backwaren\n- [ ] Brezeln\n"
            "\n## Milchprodukte & Eier\n- [ ] Joghurt\n"
            "\n## Drogerie\n- [ ] Zahnpasta\n")

    def test_an_item_joins_the_end_of_its_section(self):
        text = _add(_add(_groceries(), "Joghurt", "Milchprodukte & Eier"), "Zahnpasta", "Drogerie")
        text = _add(text, "Eier", "milchprodukte & eier")
        assert "## Milchprodukte & Eier\n- [ ] Joghurt\n- [ ] Eier\n\n## Drogerie" in text

    def test_an_item_without_a_section_goes_above_the_first_heading(self):
        text = _add(_add(_groceries(), "Joghurt", "Milchprodukte & Eier"), "Batterien")
        assert _body(text) == "\n- [ ] Batterien\n\n## Milchprodukte & Eier\n- [ ] Joghurt\n"

    def test_a_section_the_list_does_not_name_goes_last(self):
        text = _add(_add(_groceries(), "Zahnpasta", "Drogerie"), "Kerzen", "Deko")
        assert _body(text).endswith("## Drogerie\n- [ ] Zahnpasta\n\n## Deko\n- [ ] Kerzen\n")

    def test_a_list_without_sections_keeps_items_in_the_order_they_came(self):
        text = new_list("Garage aufräumen", path="family/lists/garage.md")
        for name in ["Werkbank leeren", "Fahrräder aufhängen"]:
            text = insert_item(text, Item(name), path="family/lists/garage.md")
        assert _body(text) == "\n- [ ] Werkbank leeren\n- [ ] Fahrräder aufhängen\n"


def test_link_targets_are_vault_paths():
    """A link outside the vault is not a field: it could never be resolved."""
    item = parse_item("- [ ] Milch [x](../../../etc/passwd.md)", path=GROCERIES)
    assert item.links == ()


def test_a_renamed_record_keeps_its_items_linked():
    old, new = "family/documents/2026/10/a-p1.md", "family/documents/2026/10/b-p1.md"
    text = insert_item(_groceries(), Item("Pay", links=(Link("Bill", old),), due="2026-10-30"),
                       path=GROCERIES)
    moved = relink(text, old, new, path=GROCERIES)
    assert read_list(moved, path=GROCERIES).items[0].sources == (new,)
    assert "📅 2026-10-30" in moved


class TestTheArchive:
    """Ticked items leave the list the night after, into a file per month."""

    TODAY = "2026-10-12"

    def _shopped(self) -> str:
        text = _groceries()
        for name, section, done_on in [("Äpfel", "Gemüse & Obst", "2026-10-11"),
                                       ("Birnen", "Gemüse & Obst", ""),
                                       ("Joghurt", "Milchprodukte & Eier", "2026-09-30"),
                                       ("Eier", "Milchprodukte & Eier", "2026-10-12")]:
            text = _add(text, name, section, done=bool(done_on), done_on=done_on)
        return text

    def test_the_list_keeps_what_is_open_and_what_was_ticked_today(self):
        text, _, moved = archive_over(self._shopped(), {}, path=GROCERIES,
                                        today=self.TODAY, bucket="family")
        assert [i.text for i in moved] == ["Äpfel", "Joghurt"]
        assert [(i.text, i.done) for i in read_list(text, path=GROCERIES).items] == \
            [("Birnen", False), ("Eier", True)]

    def test_each_item_goes_to_the_month_it_was_ticked_in_its_section(self):
        _, archives, _ = archive_over(self._shopped(), {}, path=GROCERIES,
                                        today=self.TODAY, bucket="family")
        october = archive_path("einkaufsliste", "2026-10", bucket="family")
        assert sorted(archives) == [archive_path("einkaufsliste", "2026-09", bucket="family"),
                                    october]
        lst = read_list(archives[october], path=october)
        assert lst.title == "Einkaufsliste, 2026-10" and lst.topics == []
        assert [(i.text, i.section, i.done_on) for i in lst.items] == \
            [("Äpfel", "Gemüse & Obst", "2026-10-11")]

    def test_a_month_s_archive_is_a_card_of_its_own(self):
        """`list-<slug>-<YYYY-MM>` (ADR-016): the list's card stays `list-<slug>`."""
        _, archives, _ = archive_over(self._shopped(), {}, path=GROCERIES,
                                        today=self.TODAY, bucket="family")
        october = archive_path("einkaufsliste", "2026-10", bucket="family")
        assert parse(archives[october])["card_id"] == "list-einkaufsliste-2026-10"
        assert parse(_groceries())["card_id"] == "list-einkaufsliste"

    def test_an_emptied_section_loses_its_heading(self):
        text, _, _ = archive_over(self._shopped(), {}, path=GROCERIES,
                                    today="2026-10-13", bucket="family")
        assert "Milchprodukte" not in text.split("---\n", 2)[2]

    def test_a_month_already_archived_gains_the_new_items(self):
        october = archive_path("einkaufsliste", "2026-10", bucket="family")
        earlier = insert_item(new_list("Einkaufsliste, 2026-10", path=october, sections=STORE),
                              Item("Milch", done=True, done_on="2026-10-02",
                                   section="Milchprodukte & Eier"), path=october)
        _, archives, _ = archive_over(self._shopped(), {october: earlier}, path=GROCERIES,
                                        today=self.TODAY, bucket="family")
        assert [i.text for i in read_list(archives[october], path=october).items] == \
            ["Äpfel", "Milch"]

    def test_a_checklist_keeps_its_ticks_for_the_next_reset(self):
        path = "family/lists/packliste.md"
        packing = new_list("Packliste", path=path, kind="checklist") + "\n- [x] Zelt ✅ 2026-10-01\n"
        assert archive_over(packing, {}, path=path, today=self.TODAY,
                              bucket="family") == (packing, {}, [])

    def test_an_archive_says_it_is_one(self):
        """`kind: archive` (ADR-017 §6): what is in it is over, not to do."""
        _, archives, _ = archive_over(self._shopped(), {}, path=GROCERIES,
                                        today=self.TODAY, bucket="family")
        october = archive_path("einkaufsliste", "2026-10", bucket="family")
        assert parse(archives[october])["kind"] == "archive"
        assert read_list(archives[october], path=october).kind == "archive"

    def test_an_archive_written_before_archives_had_a_kind_gains_it(self):
        """Only the `kind` line is added; what the family wrote stays."""
        october = archive_path("einkaufsliste", "2026-10", bucket="family")
        earlier = ("---\ntype: list\ncard_id: list-einkaufsliste-2026-10\ntitle: Einkaufsliste, 2026-10\n---\n"
                   "\n- [x] Milch ✅ 2026-10-02\nVom Bauern.\n")
        _, archives, _ = archive_over(self._shopped(), {october: earlier}, path=GROCERIES,
                                        today=self.TODAY, bucket="family")
        assert archives[october].startswith(earlier.replace("---\n\n", "kind: archive\n---\n\n"))
        assert "- [x] Milch ✅ 2026-10-02\nVom Bauern.\n" in archives[october]

    def test_a_tick_made_by_hand_gets_a_date_first(self):
        text = _groceries().rstrip("\n") + "\n\n- [x] Batterien\n"
        stamped = stamp_ticks(text, path=GROCERIES, today=self.TODAY)
        assert "- [x] Batterien ✅ 2026-10-12" in stamped
        assert archive_over(stamped, {}, path=GROCERIES, today=self.TODAY,
                              bucket="family")[2] == []


class TestACalendar:
    """The family's dates: next one on top, each gone the day after it."""

    PATH = list_path("termine", bucket="family")

    def _dates(self, *entries: tuple[str, str]) -> str:
        text = new_list("Termine", path=self.PATH, kind="calendar")
        for name, due in entries:
            text = insert_item(text, Item(name, due=due), path=self.PATH)
        return text

    def test_entries_stay_in_date_order_whenever_they_come_in(self):
        text = self._dates(("Elternabend", "2026-11-17"), ("Theater", "2026-11-03"),
                           ("Zahnarzt", "2026-11-05"), ("Laternenumzug", "2026-11-11"))
        assert [i.text for i in read_list(text, path=self.PATH).items] == \
            ["Theater", "Zahnarzt", "Laternenumzug", "Elternabend"]

    def test_an_entry_leaves_the_day_after_its_date_ticked_or_not(self):
        text = self._dates(("Theater", "2026-11-03"), ("Zahnarzt", "2026-11-05"))
        lst = read_list(text, path=self.PATH)
        assert [i.text for i in over(lst, "2026-11-05")] == ["Theater"], \
            "on its own day the appointment is still ahead"

    def test_it_is_archived_under_the_month_of_its_date(self):
        text = self._dates(("Theater", "2026-11-03"), ("Zahnarzt", "2026-11-05"))
        kept, archives, moved = archive_over(text, {}, path=self.PATH,
                                             today="2026-12-01", bucket="family")
        assert [i.text for i in moved] == ["Theater", "Zahnarzt"]
        assert list(archives) == [archive_path("termine", "2026-11", bucket="family")]
        assert read_list(kept, path=self.PATH).items == []

    def test_its_archive_holds_past_appointments_not_open_ones(self):
        """Nobody ticks an appointment that is over; in the archive it is past (review C3)."""
        text = self._dates(("Theater", "2026-11-03"))
        _, archives, _ = archive_over(text, {}, path=self.PATH, today="2026-12-01", bucket="family")
        november = archive_path("termine", "2026-11", bucket="family")
        archived = read_list(archives[november], path=november)
        assert [(i.text, i.done) for i in archived.items] == [("Theater", False)]
        assert archived.open_items == []

    def test_a_todo_past_its_due_date_stays_until_someone_ticks_it(self):
        """A deadline missed is still a thing to do; only an appointment is simply over."""
        text = _add(_groceries(), "Rezept abholen", due="2026-10-01")
        assert over(read_list(text, path=GROCERIES), "2026-10-12") == []


class TestKnownItems:
    def _archive(self, slug, *items) -> tuple[str, object]:
        path = archive_path(slug, "2026-10", bucket="family")
        text = new_list(f"{slug}, 2026-10", path=path)
        for name, section, day in items:
            text = insert_item(text, Item(name, done=True, done_on=day, section=section),
                               path=path)
        return slug, read_list(text, path=path)

    def test_an_item_is_known_by_its_last_list_section_and_spelling(self):
        known = known_items([
            self._archive("markt", ("Eier", "Eier & Käse", "2026-10-03")),
            self._archive("einkaufsliste", ("Eier", "Milchprodukte & Eier", "2026-10-10")),
        ])
        assert known["eier"] == Known("einkaufsliste", "Milchprodukte & Eier", "Eier")

    def test_a_past_appointment_in_an_archive_is_not_where_an_item_lives(self):
        """An archive has nothing open: an entry nobody ticked counts from its date."""
        path = archive_path("termine", "2026-09", bucket="family")
        past = insert_item(new_list("Termine, 2026-09", path=path, kind="archive"),
                           Item("Friseur", due="2026-09-20"), path=path)
        known = known_items([("termine", read_list(past, path=path)),
                             self._archive("erledigungen", ("Friseur", "", "2026-10-05"))])
        assert known["friseur"].slug == "erledigungen"

    def test_an_item_open_on_a_list_lives_there(self):
        current = read_list(_add(_groceries(), "Eier", "Milchprodukte & Eier"), path=GROCERIES)
        known = known_items([("einkaufsliste", current),
                             self._archive("markt", ("Eier", "Eier & Käse", "2026-10-11"))])
        assert known["eier"].slug == "einkaufsliste"


class TestChangingAList:
    """A list's details change after the fact; its items never move or change."""

    def test_a_list_joins_a_topic_room(self):
        text = set_details(_add(_groceries(), "Milch", "Milchprodukte & Eier"), topics=["einkauf"])
        lst = read_list(text, path=GROCERIES)
        assert lst.topics == ["einkauf"] and [i.text for i in lst.items] == ["Milch"]

    def test_title_and_description_change_alone(self):
        lst = read_list(set_details(_groceries(), title="Supermarkt", description="Rewe"),
                        path=GROCERIES)
        assert (lst.title, lst.description, lst.sections) == ("Supermarkt", "Rewe", STORE)

    def test_a_list_becomes_a_checklist_and_back(self):
        """A todo list is the default, so turning back leaves no `kind` behind."""
        checklist = set_details(_groceries(), kind="checklist")
        assert read_list(checklist, path=GROCERIES).kind == "checklist"
        assert "kind:" not in set_details(checklist, kind="todo")

    def test_no_topics_leaves_none(self):
        assert read_list(set_details(_groceries(), topics=[]), path=GROCERIES).topics == []

    def test_a_new_walking_order_moves_the_sections_with_their_items(self):
        text = _groceries()
        for name, section in [("Batterien", ""), ("Äpfel", "Gemüse & Obst"),
                              ("Joghurt", "Milchprodukte & Eier"), ("Kerzen", "Deko")]:
            text = _add(text, name, section)
        text = text.replace("- [ ] Joghurt\n", "- [ ] Joghurt\nDer griechische!\n")
        moved = set_details(text, sections=["Milchprodukte & Eier", "Gemüse & Obst"])
        assert _body(moved) == (
            "\n- [ ] Batterien\n"
            "\n## Milchprodukte & Eier\n- [ ] Joghurt\nDer griechische!\n"
            "\n## Gemüse & Obst\n- [ ] Äpfel\n"
            "\n## Deko\n- [ ] Kerzen\n")
        assert read_list(moved, path=GROCERIES).sections == ["Milchprodukte & Eier", "Gemüse & Obst"]


class TestMovingAnItemToAnotherSection:
    """A move within a list is one change of the file, and nothing the family wrote is lost."""

    PATH = "family/lists/einkaufsliste.md"
    HEAD = "---\ntype: list\ntitle: Einkaufsliste\nsections:\n  - Obst\n  - Milch\n---\n\n"

    def _moved(self, body: str, name: str, section: str) -> str:
        text = self.HEAD + body
        item = next(i for i in read_list(text, path=self.PATH).items if i.text == name)
        return move_item(text, item, section, path=self.PATH)[len(self.HEAD):]

    def test_the_line_moves_as_written_and_its_empty_heading_goes(self):
        body = "## Obst\n- [ ] Eier [Homer](../people/homer.md) 📅 2026-11-10\n"
        assert self._moved(body, "Eier", "Milch") == \
            "## Milch\n- [ ] Eier [Homer](../people/homer.md) 📅 2026-11-10\n"

    def test_its_sub_items_move_with_it(self):
        body = "## Obst\n- [ ] Kuchen\n  - [ ] Mehl\n  - [ ] Zucker\n- [ ] Äpfel\n"
        assert self._moved(body, "Kuchen", "Milch") == \
            "## Obst\n- [ ] Äpfel\n\n## Milch\n- [ ] Kuchen\n  - [ ] Mehl\n  - [ ] Zucker\n"

    def test_a_sub_item_moved_out_is_an_item_of_its_own(self):
        body = "## Obst\n- [ ] Kuchen\n    - [ ] Mehl\n"
        assert self._moved(body, "Mehl", "Milch") == \
            "## Obst\n- [ ] Kuchen\n\n## Milch\n- [ ] Mehl\n"

    def test_a_title_someone_wrote_stays(self):
        body = "# Einkauf\n- [ ] Eier\n\n## Milch\n- [ ] Butter\n"
        assert self._moved(body, "Eier", "Milch") == "# Einkauf\n\n## Milch\n- [ ] Butter\n- [ ] Eier\n"


def test_removing_the_last_item_under_a_title_keeps_the_title():
    path = "family/lists/einkaufsliste.md"
    text = "---\ntype: list\ntitle: Einkaufsliste\n---\n\n# Einkauf\n- [ ] Eier\n"
    item = read_list(text, path=path).items[0]
    assert remove_item(text, item).endswith("---\n\n# Einkauf\n")
