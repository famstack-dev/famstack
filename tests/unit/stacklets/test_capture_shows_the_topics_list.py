"""Which list a topic room's note shows the model before it names to-dos.

The model sees the topic's current list, so a re-posted list keeps its
items instead of growing in new wordings. The list it sees is the one the
to-dos go on: a shared topic's in the shared bucket, a personal topic's
in its owner's folder. Driven through `CapturePipeline.capture_text` with
the pipeline's stand-ins from `test_capture_pipeline.py`.
"""

from __future__ import annotations

import pytest

from tests.capture_mirror import FakeMirror
from tests.unit.stacklets.test_capture_pipeline import FakeClassifier, _pipeline


@pytest.mark.asyncio
async def test_a_topic_rooms_note_is_shown_the_topics_list():
    """Seeing the list keeps a re-posted list from growing in new wordings."""
    mirror = FakeMirror()
    mirror._stored = {"family/lists/camping.md": "- [ ] Kühlbox\n"}
    classifier = FakeClassifier()
    await _pipeline(mirror=mirror, classifier=classifier).capture_text(
        text="Kühlbox mitnehmen", sender_mxid="@marge:s", bucket="family/camping")
    assert classifier.saw_current_list == "- [ ] Kühlbox\n"



@pytest.mark.asyncio
async def test_a_personal_topic_rooms_note_is_shown_the_list_in_its_owners_folder():
    """The list the model sees is the one the to-dos go on: a personal
    topic's, in its owner's folder. Another would let it repeat to-dos."""
    mirror = FakeMirror()
    mirror._stored = {"marge/lists/quilt-for-lisa.md": "- [ ] Sew on the label\n",
                      "family/lists/quilt-for-lisa.md": "- [ ] Not this one\n"}
    classifier = FakeClassifier()
    await _pipeline(mirror=mirror, classifier=classifier).capture_text(
        text="Sew on the label", sender_mxid="@marge:s", bucket="marge/quilt-for-lisa")
    assert classifier.saw_current_list == "- [ ] Sew on the label\n"
