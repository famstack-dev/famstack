"""One reading of a command line, for every part of the runtime that needs one.

Four parts read a line through the command table
(`familiar.toolbox.commands`):

- the status line
- the change sentence
- the order calls run in
- the options the runtime adds

Before, two parsers disagreed: `memory list add Shopping Coffee`
showed the status line of a read and told the outcome of a change.
"""

from __future__ import annotations

import doctest
import json
import logging

import pytest

from .paths import FAMILIAR, FAMSTACK as _REPO  # noqa: E402,F401

from stack.agent_audience import reads_of  # noqa: E402
import stacklets.agent.familiar.toolbox.commands as commands  # noqa: E402
from stacklets.agent.familiar.toolbox import Tools, command_argv  # noqa: E402
from stacklets.agent.familiar.toolbox.commands import CommandTable  # noqa: E402
from stacklets.agent.familiar.toolbox.skills import Skills  # noqa: E402

TABLE = CommandTable.discover([], FAMILIAR / "status", tool="stack")
NAMES = {"groceries": "Shopping"}


class TestALineIsReadOnce:
    def test_a_list_named_by_its_title_is_the_same_list_for_the_status_line_and_the_sentence(self):
        command = TABLE.parse("memory list add Shopping Coffee", NAMES)

        assert command.status_line("en") == "Adding it to the Shopping list"
        assert command.sentence(True, "en") == "Coffee is on the Shopping list."
        assert not command.read

    def test_a_slug_gives_the_familys_title(self):
        command = TABLE.parse("memory list add groceries Milk Eggs", NAMES)

        assert (command.list, command.items) == ("Shopping", ("Milk", "Eggs"))
        assert command.sentence(True, "en") == "Milk and Eggs are on the Shopping list."

    def test_one_word_is_an_item_and_names_no_list(self):
        command = TABLE.parse("memory list add Coffee", NAMES)

        assert (command.list, command.items) == ("", ("Coffee",))
        assert command.status_line("en") == "Going through the lists…"
        assert command.sentence(True, "en") == "Done."

    def test_the_option_that_leaves_the_list_out(self):
        command = TABLE.parse("memory list add Milk Eggs --topic groceries", NAMES)

        assert (command.list, command.items) == ("", ("Milk", "Eggs"))

    def test_an_unknown_verb_of_a_known_group_is_a_change(self):
        command = TABLE.parse("memory list sort groceries --by-name", NAMES)

        assert not command.read and command.key == ""
        assert command.actor == "--as"
        assert command.sentence(False, "en") == "That did not work."

    def test_reads(self):
        for line in ("memory list show groceries", "memory list", "memory list --help",
                     "memory find Bart drawing",
                     'memory source ask document-3f9a0c1b2d "How long is the notice?"',
                     "docs show 72 --content", "skill speaking",
                     "core schedule list --for bart"):
            assert TABLE.parse(line).read, line
        for line in ("memory list add groceries Coffee", "kettle boil", 'remind in 10m "Pasta"'):
            assert not TABLE.parse(line).read, line

    def test_a_topic_is_read_by_its_name_and_a_rename_is_a_change(self):
        for line in ("memory topic", "memory topic camping", "memory topic homer/camping"):
            command = TABLE.parse(line)
            assert (command.key, command.read) == ("memory topic", True), line

        assert not TABLE.parse("memory topic rename camping tents").read


# The commands that only read. Every other entry changes something.
READS = {
    "aloud", "skill", "ai voices", "core schedule", "core schedule list",
    "docs find", "docs search", "docs show",
    "memory card", "memory find", "memory history", "memory links", "memory list", "memory look",
    "memory list show", "memory list show calendar", "memory source ask", "memory topic",
}


class TestTheKindSaysWhetherACommandReads:
    def test_the_same_commands_read_as_ever(self):
        """The runtime runs reads alongside each other and tells changes. A
        command on the wrong side is told as a change, or runs unseen."""
        assert {key for key in TABLE.entries if TABLE.parse(key).read} == READS

    def test_every_command_that_reads_declares_a_kind(self):
        assert all("kind" in TABLE.entries[key] for key in READS)
        assert not any("read" in entry for entry in TABLE.entries.values())

    @pytest.mark.parametrize("entry, reads", [
        ({"kind": "memory"}, True), ({"kind": "facts"}, True), ({"kind": "live"}, True),
        ({"kind": "action"}, False), ({}, False), ({"kind": "action", "runtime": True}, True),
        ({"kind": "lookup"}, False), ({"kind": ["live"]}, False), ({"read": True}, False),
    ])
    def test_the_rule(self, entry, reads):
        command = CommandTable({"tv status": entry}, tool="stack").parse("tv status")

        assert command.read is reads
        assert command.known_change is not reads

    @pytest.mark.parametrize("key, entry", [
        ("web typo", {"kind": "lookup"}), ("web old", {"read": True})])
    def test_a_kind_nobody_knows_is_logged_once(self, tmp_path, caplog, key, entry):
        """The table is read several times in one process."""
        granted = tmp_path / "command-table.json"
        granted.write_text(json.dumps({key: entry}))

        with caplog.at_level(logging.WARNING, logger="agent.commands"):
            for _ in range(4):
                table = CommandTable.discover([], FAMILIAR / "status", tool="stack", granted=granted)

        assert [key in r.getMessage() for r in caplog.records] == [True]
        assert table.parse(key).known_change

    def test_a_granted_table_that_is_not_there_changes_nothing(self, tmp_path, caplog):
        table = CommandTable.discover([], FAMILIAR / "status", tool="stack",
                                      granted=tmp_path / "command-table.json")

        assert table.entries == TABLE.entries
        assert not caplog.records

    def test_a_granted_table_that_cannot_be_read_is_logged(self, tmp_path, caplog):
        granted = tmp_path / "command-table.json"
        granted.write_text("{")

        table = CommandTable.discover([], FAMILIAR / "status", tool="stack", granted=granted)

        assert table.entries == TABLE.entries
        assert [str(granted) in r.getMessage() for r in caplog.records] == [True]


def test_every_memory_row_is_for_a_command_a_grant_can_reach():
    """The host refuses a memory command that `reads_of` does not name, also
    when `[agent] allow` names it. A sentence about one is never said."""
    rows = [key for key in TABLE.entries if key.startswith("memory ")]

    assert rows
    assert [key for key in rows if reads_of(key.split()) is None] == []


ACTORS = TABLE.actor_options()


class TestTheLineLeavesWhoAskedToTheRunner:
    """Who asked goes to the `CommandRunner` as `person`. The line never names them."""

    def test_the_line_is_the_command_as_written(self):
        assert command_argv(TABLE.parse("memory list tick groceries Milk"), person="homer",
                            actors=ACTORS) == ["memory", "list", "tick", "groceries", "Milk"]
        assert command_argv(TABLE.parse('memory capture "Bart does not like peanuts"'),
                            person="marge", actors=ACTORS) == \
            ["memory", "capture", "Bart does not like peanuts"]
        assert command_argv(TABLE.parse("memory find report card"), person="lisa",
                            actors=ACTORS) == ["memory", "find", "report", "card"]

    def test_naming_the_person_asking_is_dropped(self):
        assert command_argv(TABLE.parse("memory list tick groceries Milk --as homer"),
                            person="homer", actors=ACTORS) == \
            ["memory", "list", "tick", "groceries", "Milk"]
        assert command_argv(TABLE.parse("memory list tick groceries Milk --as=Homer"),
                            person="homer", actors=ACTORS) == \
            ["memory", "list", "tick", "groceries", "Milk"]

    def test_naming_someone_else_is_refused(self):
        for line in ("memory list tick groceries Milk --as marge",
                     "memory list tick groceries Milk --as=marge",
                     "memory list tick groceries Milk --as"):
            try:
                command_argv(TABLE.parse(line), person="homer", actors=ACTORS)
            except ValueError as e:
                assert "--as" in str(e), line
            else:
                raise AssertionError(f"ran: {line}")

    def test_an_option_the_table_refuses(self):
        try:
            command_argv(TABLE.parse("memory list delete hardware --y"), person="homer",
                         actors=ACTORS)
        except ValueError as e:
            assert "deleted only by its family" in str(e)
        else:
            raise AssertionError("a delete with --yes ran")

    def test_changes_run_one_after_another(self):
        tools = Tools(None, commands=[], skills=Skills([]), table=TABLE)

        assert tools.changes("stack", {"command": "memory find a\nmemory list add groceries b"})
        assert not tools.changes("stack", {"command": "memory find a\nmemory card note-1"})


def test_a_stacklet_that_ships_its_status_line_keeps_familiars_sentences(tmp_path):
    (tmp_path / "memory" / "cli").mkdir(parents=True)
    (tmp_path / "memory" / "cli" / "status.toml").write_text(
        '["list add"]\nen = "Writing it into {list}"\n', encoding="utf-8")

    command = CommandTable.discover([tmp_path], FAMILIAR / "status", tool="stack").parse(
        "memory list add groceries Coffee", NAMES)

    assert command.status_line("en") == "Writing it into Shopping"
    assert command.sentence(True, "en") == "Coffee is on the Shopping list."


def test_the_examples_in_the_module_run():
    assert doctest.testmod(commands).failed == 0
