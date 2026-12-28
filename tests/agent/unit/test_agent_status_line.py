"""The line the room reads while a slow turn works.

Most turns answer in three to six seconds, and a line that lands a second
before the answer is noise. The room gets one only when no answer came
after seven seconds, or when the agent goes into a third round of tools.
What it says comes with the command, in the asker's language. familiar
keeps the lines for famstack's commands in its `status/<stacklet>.toml`.
A stacklet may ship its own in `cli/status.toml`. Thus a contributed
command brings its own line.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

from .paths import BOT, FAMILIAR, FAMSTACK as _REPO, STACKY  # noqa: E402,F401

from stacklets.agent.familiar.presence.status_lines import StatusLine, StatusLines  # noqa: E402

LINES = StatusLines.discover([_REPO / "stacklets"], FAMILIAR / "status", tool="stack")


@dataclass
class Call:
    name: str
    arguments: dict


def _call(command: str) -> Call:
    return Call("stack", {"command": command})


class TestWhatTheLineSays:

    def test_a_command_says_what_it_does_in_the_askers_language(self):
        assert LINES.line("stack", {"command": "stack memory list show groceries"}, "de") == \
            "Schaue auf die Liste groceries…"
        assert LINES.line("stack", {"command": "memory find Bart drawing --since 2026-10-01"},
                          "en") == "Looking for “Bart drawing”…"

    def test_a_question_about_a_document_says_that_it_is_being_read(self):
        """Such a question takes many seconds, and the room reads what is going on."""
        asked = {"command": 'memory source ask document-3f9a0c1b2d "How long is the notice?"'}

        assert LINES.line("stack", asked, "en") == "Reading the document…"
        assert LINES.line("stack", asked, "de") == "Lese das Dokument…"

    def test_the_most_specific_command_wins(self):
        assert LINES.line("stack", {"command": "memory list show calendar --days 1"}, "en") == \
            "Checking the calendar…"

    def test_a_language_without_lines_reads_english(self):
        assert LINES.line("stack", {"command": "docs show 72 --content"}, "fr") == \
            "Opening the document…"

    def test_a_command_without_a_line_gets_the_general_one(self):
        assert LINES.line("stack", {"command": "photos albums"}, "de") == "Einen Moment"

    def test_a_command_named_as_the_argument_reads_the_same(self):
        assert LINES.line("stack", {"aloud": ""}, "en") == "One moment"

    def test_an_add_names_the_list_it_goes_on_never_its_items(self):
        assert LINES.line("stack", {"command": 'memory list add groceries eggs "squishee from '
                                               'kwik-e mart"'}, "en",
                          names={"groceries": "Groceries"}) == "Adding it to the Groceries list"

    def test_a_list_named_by_its_title_reads_as_that_list(self):
        """It read as going through the lists while its outcome named the list."""
        assert LINES.line("stack", {"command": "memory list add Shopping Coffee"}, "en",
                          names={"groceries": "Shopping"}) == \
            "Adding it to the Shopping list"

    def test_an_add_to_no_list_the_family_has_reads_as_going_through_the_lists(self):
        assert LINES.line("stack", {"command": 'memory list add "buy pralines" --for homer'}, "en",
                          names={"groceries": "Groceries"}) == "Going through the lists…"

    def test_a_command_split_between_the_tools_name_and_its_argument_reads_as_one(self):
        """Qwen names the tool `stack memory list add` and repeats the verb."""
        assert LINES.line("stack memory list add", {"command": "add groceries eggs"}, "en",
                          names={"groceries": "Groceries"}) == "Adding it to the Groceries list"

    def test_a_contributed_stacklet_brings_its_own_line(self, tmp_path):
        # An extension, outside the release's stacklets.
        (tmp_path / "garden" / "cli").mkdir(parents=True)
        (tmp_path / "garden" / "cli" / "status.toml").write_text(
            '["water"]\nen = "Watering the {rest}…"\n', encoding="utf-8")
        lines = StatusLines.discover([_REPO / "stacklets", tmp_path], tmp_path / "none",
                                     tool="stack")

        assert lines.line("stack", {"command": "garden water tomatoes"}, "en") == \
            "Watering the tomatoes…"


class TestWhenTheRoomSeesIt:

    @staticmethod
    def _status(shown, *, show_after=0.2):
        async def show(text):
            shown.append(text)
        return StatusLine(show, LINES, "en", started=time.monotonic(), show_after=show_after,
                          names={"groceries": "Groceries"})

    async def test_a_quick_turn_shows_nothing(self):
        shown = []
        status = self._status(shown)

        await status.step([_call("memory list show groceries")])
        status.close()
        await asyncio.sleep(0.3)

        assert shown == []

    async def test_a_slow_turn_shows_what_it_is_doing_then_keeps_it_current(self):
        shown = []
        status = self._status(shown)

        await status.step([_call("memory list show groceries")])
        await asyncio.sleep(0.3)
        await status.step([_call("memory find drawing")])

        assert shown == ["Checking the Groceries list…",
                         "Looking for “drawing”…"]

    async def test_a_third_round_of_tools_shows_at_once(self):
        shown = []
        status = self._status(shown, show_after=60)

        for command in ("memory find drawing", "memory card note/abc", "memory links note/abc"):
            await status.step([_call(command)])

        assert shown == ["Seeing what else belongs to it…"]
