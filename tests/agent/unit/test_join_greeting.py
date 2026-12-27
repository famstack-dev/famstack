"""What the agent is asked to say when it joins a room.

The cases are the room with a topic and the room without one. The greeting is
the first thing a family sees the agent do.

The room without a topic needs its own words. The model cannot describe a topic
that does not exist. It answered "let me check what this room is about" and
never spoke again. That reads as a broken bot.
"""

from __future__ import annotations

import pytest

from stacklets.agent.bot.join_greeting import greeting_for, greeting_prompt


class TestARoomWithATopic:

    def test_the_greeting_names_that_topic(self):
        prompt = greeting_prompt("camping")
        assert "camping" in prompt

    def test_it_is_asked_for_what_is_open_on_its_lists(self):
        """The count and an item or two are the useful part of a topic
        greeting. Without them it is just an introduction."""
        prompt = greeting_prompt("camping").lower()
        assert "lists have open items" in prompt


class TestARoomWithoutATopic:
    """A DM, or any room whose name maps to no topic page."""

    def test_it_is_told_not_to_describe_a_topic(self):
        prompt = greeting_prompt("").lower()
        assert "no topic page" in prompt

    def test_it_is_told_what_to_say_instead(self):
        prompt = greeting_prompt("").lower()
        assert "introduce yourself" in prompt

    def test_no_topic_slug_leaks_into_the_prompt(self):
        """Guards the branch: the topic wording must be gone entirely,
        not merely have an empty slug interpolated into it."""
        assert "this room's topic" not in greeting_prompt("").lower()


class TestTheFamilysLanguage:
    """The prompt names the language, because the greeting answers no one's message."""

    @pytest.mark.parametrize("topic", ["camping", ""])
    def test_a_german_family_is_greeted_in_german(self, monkeypatch, topic):
        monkeypatch.setenv("LANGUAGE", "de")
        assert greeting_for(topic) == greeting_prompt(topic) + " Write it in German."


class TestBothGreetingsShareTheHouseStyle:

    def test_the_model_is_told_to_look_first_and_write_once(self):
        """The double-post fix.

        The model narrated "let me check how many there are" as its own
        message and answered in a second one. The family saw the agent
        introduce itself twice.
        """
        for prompt in (greeting_prompt("camping"), greeting_prompt("")):
            low = prompt.lower()
            assert "before you write" in low
            assert "exactly one message" in low

    def test_no_customer_service_sign_off(self):
        """"Let me know if you'd like help with anything else!" is the
        register the project's voice rules exist to prevent."""
        for prompt in (greeting_prompt("camping"), greeting_prompt("")):
            assert "sign-off" in prompt.lower()
