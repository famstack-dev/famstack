"""The links in a group of held messages, and when a group is only links.

A group is the collector's held messages in order (`stack.message_groups.held`).
"""

from __future__ import annotations

from stack.message_groups.held import HeldMessage
from stack.message_groups.links import Link, first_url, link_of, links_of, only_links, without_links

BINDING = "https://quilts.example/binding-corners"
CORNERS = "https://quilts.example/mitred-corners"
MARGE = "@marge:simpson"
T0 = 1_700_000_000_000


def text(event_id: str, body: str) -> HeldMessage:
    return HeldMessage(event_id, MARGE, T0, "text", body)


def test_the_words_around_a_link_are_its_hint():
    """Given "Binding corners video: <url>.", then the hint is the words
    without the colon and the full stop; a bare link has none."""
    assert link_of(f"Binding corners video: {BINDING}.") == Link("", BINDING, "Binding corners video")
    assert link_of(BINDING) == Link("", BINDING, None)
    assert link_of("blue squares") is None


def test_a_group_names_one_link_per_text_message():
    """Given a photo, a line and two lines with links, then the two links
    are named with their messages, in order."""
    group = [HeldMessage("$p1", MARGE, T0, "image", caption=CORNERS), text("$l1", "blue squares"),
             text("$k1", f"video {BINDING}"), text("$k2", CORNERS)]

    assert links_of(group) == [Link("$k1", BINDING, "video"), Link("$k2", CORNERS, None)]


def test_links_and_a_few_framing_words_are_only_links():
    """Given two links with "and this one" and the close marker, then the
    group is only links; with a line of four words, or a photo, it is not."""
    links = [text("$a", BINDING), text("$b", f"and this one {CORNERS}"), text("$e", "--")]

    assert only_links(links, 4)
    assert not only_links([*links, text("$l", "blue squares in middle")], 4)
    assert not only_links([*links, HeldMessage("$p", MARGE, T0, "image")], 4)
    assert not only_links([text("$l", "ok")], 4)


def test_a_line_without_its_links_keeps_its_words():
    assert without_links(f"see {BINDING} and {CORNERS}.") == "see and"


def test_a_text_keeps_its_line_breaks_without_its_links():
    assert without_links(f"Fabric list:\n- blue squares {BINDING}\n- yellow border") == (
        "Fabric list:\n- blue squares\n- yellow border")


SHIP = "https://en.wikipedia.org/wiki/Chilean_cruiser_Esmeralda_(1883)"


def test_a_link_keeps_the_bracket_that_belongs_to_it():
    assert first_url(f"see {SHIP}") == SHIP
    assert first_url(f"({SHIP})") == SHIP
    assert without_links(f"test {SHIP} interesting ship") == "test interesting ship"


def test_a_link_in_brackets_loses_the_bracket_that_closes_the_text():
    assert first_url("(see https://x.example/a)") == "https://x.example/a"
    assert first_url("https://x.example/a).") == "https://x.example/a"
