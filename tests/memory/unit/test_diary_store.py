"""The prompt's fingerprint on the diary's readings: a stored reading is
valid only under the prompt that produced it."""

from __future__ import annotations



from stacklets.memory.bot import diary_store  # noqa: E402


class TestReadingStorePromptFingerprint:
    def test_a_reading_from_another_prompt_misses(self, tmp_path):
        store = diary_store.ReadingStore(tmp_path / "r.json", "prompt-v1")
        store.put("$ev", {"mode": "monologue"}, "hello")
        store.save()

        same = diary_store.ReadingStore(tmp_path / "r.json", "prompt-v1").load()
        assert same.get("$ev", "hello") is not None

        changed = diary_store.ReadingStore(tmp_path / "r.json", "prompt-v2").load()
        assert changed.get("$ev", "hello") is None
