"""A conversation that holds a photo is still compacted.

A person's message with a photo has list content (an `image_url` block, then
the words). Compaction reads such a message like any other: the digest covers
its words, and the last turns stay word for word.
"""

from __future__ import annotations

from .paths import FAMILIAR  # noqa: E402,F401

from stacklets.agent.familiar.sessions.compaction import DIGEST_HEAD  # noqa: E402
from stacklets.agent.familiar.sessions import Conversation  # noqa: E402

PHOTO = "data:image/jpeg;base64,/9j/4AAQ"


def _turn(talk: Conversation, n: int, *, photo: bool = False) -> None:
    talk.say("Marge", "What do you think of this?" if photo else f"Query {n}",
             images=(PHOTO,) if photo else ())
    talk.append({"role": "assistant", "content": f"Answer {n}. " + "word " * 40})


def _room(tmp_path, *, photo_turn: int | None) -> Conversation:
    talk = Conversation.open(tmp_path, "!kitchen:simpson", "famstack")
    for n in range(8):
        _turn(talk, n, photo=n == photo_turn)
    return talk


class TestCompactingAPhoto:
    def test_a_photo_turn_is_folded_into_the_digest(self, tmp_path):
        talk = _room(tmp_path, photo_turn=1)

        assert talk.compact(tool="stack", budget_tokens=100, keep_turns=4) is True

        digest_text = talk.messages[0]["content"]
        assert digest_text.startswith(DIGEST_HEAD)
        assert "Marge asked: What do you think of this? [photo]" in digest_text

    def test_the_last_turns_stay_word_for_word(self, tmp_path):
        talk = _room(tmp_path, photo_turn=1)

        talk.compact(tool="stack", budget_tokens=100, keep_turns=4)

        kept = [m["content"] for m in talk.messages[1:] if m["role"] == "user"]
        assert kept == [f"Marge: Query {n}" for n in range(4, 8)]

    def test_a_photo_in_the_kept_turns_does_not_stop_the_next_compaction(self, tmp_path):
        talk = _room(tmp_path, photo_turn=6)
        assert talk.compact(tool="stack", budget_tokens=100, keep_turns=4) is True
        for n in range(8, 12):
            _turn(talk, n)

        assert talk.compact(tool="stack", budget_tokens=100, keep_turns=4) is True
        assert talk.messages[0]["content"].startswith(DIGEST_HEAD)

    def test_a_conversation_without_a_photo_is_compacted_as_before(self, tmp_path):
        talk = _room(tmp_path, photo_turn=None)

        assert talk.compact(tool="stack", budget_tokens=100, keep_turns=4) is True
        assert "[photo]" not in talk.messages[0]["content"]

    def test_a_conversation_under_budget_is_not_touched(self, tmp_path):
        talk = _room(tmp_path, photo_turn=1)
        before = list(talk.messages)

        assert talk.compact(tool="stack", budget_tokens=10**6, keep_turns=4) is False
        assert talk.messages == before
