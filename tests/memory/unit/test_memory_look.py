"""`stack memory look <id> [<n>]`: the n-th picture of a card, for the agent's model.

The first line of the output carries the picture. The lines after it name the
card and the picture. A picture is a photo that the card embeds, or a page of
the document that the archivist filed the card from.

The tests run the command as `./stack` does, against memory's test instance.
Paperless is a stand-in on localhost. It records each request, because a
refusal must come before the first one.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass

import pytest

from stack.documents.picture import render
from stack.memory import put

from tests.fabricated_pdf import pdf_of
from tests.memory.unit.instance import running_memory

KITCHEN = "note-3f9a0c1b2d"
MARGES = "note-7f3a9c21e4"
LINK = "bookmark-5c1d7e80f2"
LIST = "list-0b6e2d91aa"
OUTSIDE = "note-1a2b3c4d5e"
POLICY = "document-6f7e8d9c0b"
BY_HAND = "document-2b3c4d5e6f"
DOWNLOAD = "/api/documents/72/download/"
FAMILY_ROOM = ("--audience", "homer,marge")
PICTURE_LINE = "look-picture: "


def _card(kind: str, card_id: str, title: str, body: str, more: str = "") -> str:
    return (f"---\ntype: {kind}\ncard_id: {card_id}\ntitle: {title}\ndate: \"2026-10-02\"\n{more}"
            f"timestamp: \"2026-10-02T09:14:00Z\"\n---\n\n# {title}\n\n{body}\n")


POLICY_PATH = "family/documents/2026/10/2026-10-02-duff-insurance-policy-p72.md"
POLICY_CARD = _card("document", POLICY, "Duff policy", "", "paperless_id: 72\nsource: paperless\n")
SEED = {
    "family/notes/2026/10/kitchen.md": _card(
        "note", KITCHEN, "The kitchen",
        "[the plan](/media/2026/10/a-plan.png) and [a letter](/media/2026/10/letter.pdf)\n\n"
        "![[/media/2026/10/sink.jpg]]\n\n![[/media/2026/10/hum.m4a]]\n\n"
        "## Sources\n\n> ![[/media/2026/10/receipt.jpg]]\n> The receipt.\n\n> ![[/media/2026/10/sink.jpg]]"),
    "marge/notes/2026/10/present.md": _card("note", MARGES, "A present", "![[/media/2026/10/present.jpg]]"),
    "family/bookmarks/2026/10/tent.md": _card(
        "bookmark", LINK, "The tent",
        "> **File** [tent.png](/media/2026/10/tent.png)\n\n![[/media/2026/10/tent.jpg]]"),
    "family/lists/groceries.md": _card("list", LIST, "Groceries", "- [ ] Donuts"),
    "family/notes/2026/10/outside.md": _card(
        "note", OUTSIDE, "Outside", "![[/media/2026/10/leads-out.png]]\n\n![[/media/../secret.png]]"),
    "family/documents/2026/10/by-hand-p72.md": _card(
        "document", BY_HAND, "By hand", "", "paperless_id: 72\nsource: paperless\n"),
}
PHOTOS = ("sink.jpg", "receipt.jpg", "a-plan.png", "present.jpg", "tent.jpg", "tent.png")
PDF = pdf_of(["Duff policy"], ["What it covers"], ["The floor plan"])


@dataclass(frozen=True)
class Seen:
    """What one run printed and returned, and its exit code."""

    answer: dict
    exit: int
    told: str

    @property
    def picture(self) -> bytes | None:
        """The bytes of the picture in the first line, or None without one."""
        first = self.told.partition("\n")[0]
        return base64.b64decode(first.split(";base64,")[1]) if first.startswith(PICTURE_LINE) else None

    @property
    def words(self) -> str:
        """The lines after the picture."""
        return self.told.partition("\n")[2]


@pytest.fixture
def memory(tmp_path, httpserver):
    with running_memory(tmp_path, SEED, paperless=httpserver.url_for("").rstrip("/")) as running:
        for name in PHOTOS:
            running.keeps_file(f"2026/10/{name}", f"the bytes of {name}".encode())
        running.api.commit([put(POLICY_PATH, POLICY_CARD, base="")], by="homer", via="archivist-bot",
                           kind="learn", title="Duff policy",
                           trailers={"Paperless-Id": "72", "Processing": "ocr"})
        yield running


@pytest.fixture
def looks(memory, capsys):
    """`stack memory look <args>`."""
    def _looks(*args: str) -> Seen:
        capsys.readouterr()
        try:
            answer = memory.stack.run_cli_command("memory", "look", list(args)) or {}
            exit_code = 1 if "error" in answer else 0
        except SystemExit as stopped:
            answer, exit_code = {}, stopped.code
        return Seen(answer, exit_code, capsys.readouterr().out)
    return _looks


@pytest.fixture
def paperless(httpserver):
    """Paperless holding the policy, three pages long, as document 72."""
    httpserver.expect_request(DOWNLOAD, method="GET", headers={"Authorization": "Token t"}) \
        .respond_with_data(PDF, content_type="application/pdf")
    return httpserver


@pytest.mark.parametrize("audience", [FAMILY_ROOM, ("--audience", "")])
def test_a_card_the_room_may_not_see_is_no_such_card(looks, memory, audience, capsys):
    """Given Marge's own note, and a room with others in it or nobody named.
    Then the answer is the one `memory card` gives, without a picture."""
    seen = looks(*audience, MARGES)
    with pytest.raises(SystemExit):
        memory.stack.run_cli_command("memory", "card", [*audience, MARGES])

    assert (seen.exit, seen.picture) == (1, None)
    assert MARGES in seen.told
    assert seen.told == capsys.readouterr().out


def test_a_private_document_card_is_refused_before_paperless_is_asked(looks, paperless, memory):
    path = "marge/documents/2026/10/salary-p72.md"
    memory.api.commit([put(path, POLICY_CARD.replace(POLICY, "document-9f8e7d6c5b"), base="")],
                      by="marge", via="archivist-bot", kind="learn", title="Salary",
                      trailers={"Paperless-Id": "72"})

    assert looks(*FAMILY_ROOM, "document-9f8e7d6c5b").exit == 1
    assert paperless.log == []
    assert looks("--audience", "marge", "document-9f8e7d6c5b").picture == render(PDF, 1)


def test_the_person_alone_sees_the_picture_of_their_own_card(looks):
    assert looks("--audience", "marge", MARGES).picture == b"the bytes of present.jpg"


@pytest.mark.parametrize("n, name", [((), "sink.jpg"), (("1",), "sink.jpg"), (("2",), "receipt.jpg"),
                                     (("3",), "a-plan.png")])
def test_the_pictures_come_in_the_order_of_the_text(looks, n, name):
    """Given a note that embeds two photos and links a third. It embeds one of them twice.
    Then the embedded ones come first, each once, and no recording or PDF counts."""
    seen = looks(*FAMILY_ROOM, KITCHEN, *n)

    assert (seen.exit, seen.picture) == (0, f"the bytes of {name}".encode())
    assert (seen.answer["picture"], seen.answer["pictures"]) == (int((n or ("1",))[0]), 3)


def test_the_lines_after_the_picture_name_the_card_and_the_picture(looks, memory, capsys):
    """Then the second line is the card's line as `memory card` prints it, because
    the conversation's digest keeps the card's id and version from it."""
    seen = looks(*FAMILY_ROOM, KITCHEN, "2")
    memory.stack.run_cli_command("memory", "card", [*FAMILY_ROOM, KITCHEN])

    card_line, number = seen.words.splitlines()
    assert card_line == capsys.readouterr().out.splitlines()[0]
    assert "2" in number and "3" in number
    assert "base64" not in str(seen.answer)


def test_a_photo_and_its_small_copy_are_one_picture(looks):
    """Given a card that embeds the small copy and links the original. Then the copy is shown."""
    assert looks(LINK).picture == b"the bytes of tent.jpg"
    assert looks(LINK, "2").answer == {"error": "This card has 1 picture."}


@pytest.mark.parametrize("card", [LIST, BY_HAND])
def test_a_card_without_a_picture_says_so(looks, paperless, card):
    """Given a list, or a document card that a person wrote. Then there is no picture.
    Paperless is not asked, because anyone can write a number."""
    seen = looks(*FAMILY_ROOM, card)

    assert seen.answer == {"error": "No picture on this card. Use `memory card`."}
    assert (seen.exit, seen.told, paperless.log) == (1, "", [])


def test_a_file_outside_the_media_store_is_not_read(looks, memory, tmp_path):
    """Given a link in the store that leads out of it, and a path with `..`. Then neither is read."""
    secret = tmp_path / "secret.png"
    secret.write_bytes(b"not for the model")
    (memory.media / "2026/10/leads-out.png").symlink_to(secret)
    (memory.media.parent / "secret.png").write_bytes(b"not for the model")

    first, second = looks(OUTSIDE), looks(OUTSIDE, "2")

    assert first.answer == {"error": "The picture of this card is missing."}
    assert second.answer == {"error": "This card has 1 picture."}
    assert first.told == second.told == ""


def test_a_missing_or_too_large_file_is_named(looks, memory):
    (memory.media / "2026/10/sink.jpg").unlink()
    with (memory.media / "2026/10/receipt.jpg").open("wb") as large:
        large.truncate(15 * 1024 * 1024 + 1)

    assert "missing" in looks(KITCHEN, "1").answer["error"]
    assert "too large" in looks(KITCHEN, "2").answer["error"]


def test_a_page_of_the_document_is_a_picture(looks, paperless):
    seen = looks(*FAMILY_ROOM, POLICY, "3")

    assert (seen.exit, seen.picture) == (0, render(PDF, 3))
    assert (seen.answer["picture"], seen.answer["pictures"]) == (3, 3)


def test_a_page_past_the_end_says_how_many_there_are(looks, paperless):
    seen = looks(*FAMILY_ROOM, POLICY, "90")

    assert (seen.exit, seen.answer) == (1, {"error": "This card has 3 pictures."})


@pytest.mark.parametrize("status, body, said", [
    (500, "<html>", "I cannot reach the document archive."),
    (404, "<html>", "The document archive no longer has this document."),
    (200, "Dear Homer", "This document is not a PDF that I can read.")])
def test_a_document_that_cannot_be_read_says_why(looks, httpserver, status, body, said):
    httpserver.expect_request(DOWNLOAD).respond_with_data(body, status=status)

    seen = looks(POLICY)

    assert (seen.exit, seen.answer, seen.told) == (1, {"error": said}, "")


def test_a_history_that_cannot_be_read_opens_no_document(looks, paperless, memory):
    """Given git cannot say who filed the card. Then Paperless is not asked."""
    (memory.vault / ".git").rename(memory.vault / ".git-away")
    try:
        seen = looks(POLICY)
    finally:
        (memory.vault / ".git-away").rename(memory.vault / ".git")

    assert seen.exit == 1 and "history" in seen.answer["error"]
    assert paperless.log == []


@pytest.mark.parametrize("args", [(), (KITCHEN, "0"), (KITCHEN, "-1"), (KITCHEN, "two"), (KITCHEN, "1", "2"),
                                  (KITCHEN, "--page", "3"), (KITCHEN, "--page=3"), ("3", KITCHEN)])
def test_a_line_it_cannot_read_is_a_usage_error(looks, args):
    """Then an unknown option is refused, because picture 1 would answer for page 3."""
    seen = looks(*FAMILY_ROOM, *args)

    assert (seen.exit, seen.told) == (2, "")
