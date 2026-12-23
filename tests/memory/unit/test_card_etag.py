"""The card JSON carries `etag`, the full git blob id of the file.

A page sends it as If-Match."""

from __future__ import annotations

import hashlib
import json

from stacklets.memory.cards_api import CardsAPI

from .test_memory_graph_cli import Memory

CARD = ("---\ntype: note\ncard_id: note-1a2b3c4d5e\ntitle: Milk\n---\n"
        "\n# Milk\n\nBuy milk.\n\n## Sources\n\n> buy milk\n")


def test_a_card_comes_with_the_blob_id_of_its_file(tmp_path):
    m = Memory(tmp_path)
    m.write("marge/notes/milk.md", CARD, by="marge", message="capture: Milk")
    blob = hashlib.sha1(b"blob %d\0" % len(CARD.encode()) + CARD.encode()).hexdigest()  # noqa: S324

    status, _, body = CardsAPI(vault=m.vault, brain=m.brain).answer("/card/note-1a2b3c4d5e", {})

    assert status == 200
    assert json.loads(body)["etag"] == blob
