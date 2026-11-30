"""The links in a topic room's group, and when a group is only links.

A group is the collector's records in order (`topic_collector.held_message`).
"""

from __future__ import annotations

from stacklets.docs.bot.group_links import Link, link_of, links_of, only_links, without_links

BINDING = "https://quilts.example/binding-corners"
CORNERS = "https://quilts.example/mitred-corners"


def text(event_id: str, body: str) -> dict:
    return {"event_id": event_id, "kind": "text", "body": body}


def test_the_words_around_a_link_are_its_hint():
    """Given "Binding corners video: <url>.", then the hint is the words
    without the colon and the full stop; a bare link has none."""
    assert link_of(f"Binding corners video: {BINDING}.") == Link("", BINDING, "Binding corners video")
    assert link_of(BINDING) == Link("", BINDING, None)
    assert link_of("blue squares") is None


def test_a_group_names_one_link_per_text_message():
    """Given a photo, a line and two lines with links, then the two links
    are named with their messages, in order."""
    group = [{"event_id": "$p1", "kind": "image", "caption": CORNERS}, text("$l1", "blue squares"),
             text("$k1", f"video {BINDING}"), text("$k2", CORNERS)]

    assert links_of(group) == [Link("$k1", BINDING, "video"), Link("$k2", CORNERS, None)]


def test_links_and_a_few_framing_words_are_only_links():
    """Given two links with "and this one" and the close marker, then the
    group is only links; with a line of four words, or a photo, it is not."""
    links = [text("$a", BINDING), text("$b", f"and this one {CORNERS}"), text("$e", "--")]

    assert only_links(links, 4)
    assert not only_links([*links, text("$l", "blue squares in middle")], 4)
    assert not only_links([*links, {"event_id": "$p", "kind": "image"}], 4)
    assert not only_links([text("$l", "ok")], 4)


def test_a_line_without_its_links_keeps_its_words():
    assert without_links(f"see {BINDING} and {CORNERS}.") == "see and"
