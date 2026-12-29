"""A question about a filed document, from the chat to the marked page.

Homer uploads an insurance letter to the documents room, and the archivist
files it. The agent's scripted model then asks the letter a question. The bot
runner reads the letter in Paperless, and the answer names its page with a
link. Homer's phone opens that link through core. What a real model finds in a
document is not tested here.
"""

from __future__ import annotations

import io
import re
from html import unescape
from urllib.parse import parse_qs, urlsplit

import pytest
from PIL import Image

from tests.e2e.conftest import FORGEJO_DOCS_OWNER, FORGEJO_DOCS_REPO, INSTANCE_DIR
from tests.e2e.matrix import ensure_joined, room_alias, upload_and_send_file, wait_for_room
from tests.e2e.openai_stub import stub_classify, stub_reformat
from tests.e2e.test_git_mirror_e2e import _wait_for_mirror_file, _wait_for_paperless_doc
from tests.fabricated_pdf import pdf_of

QUESTION = "When can I cancel the policy?"
ANSWER = "Three months before its end."
QUOTE = "cancel the policy three months before its end"


@pytest.fixture
def large_profile():
    """The test instance as a Mac with 32 GB. With less memory the command
    gives pages and no answer. It reads the profile at each run."""
    settings = INSTANCE_DIR / "stack.toml"
    original = settings.read_text(encoding="utf-8")
    settings.write_text(original.replace("[core]\n", '[core]\nprofile = "large"\n', 1), encoding="utf-8")
    try:
        yield
    finally:
        settings.write_text(original, encoding="utf-8")


@pytest.fixture
async def letter(homer, openai, paperless, paperless_scope, mirror_scope, code) -> str:
    """The card id of an insurance letter that Homer sent to the documents room.

    The quote stands on the second of its three pages and runs over two lines."""
    title = mirror_scope.tag("Duff Insurance policy")
    stub_classify(openai, {
        "title": title, "topics": [mirror_scope.tag("Insurance")], "persons": ["Homer"],
        "correspondent": mirror_scope.tag("Duff Insurance"), "document_type": "Letter",
        "date": "2026-10-02", "summary": "The household insurance.", "facts": [], "action_items": []})
    stub_reformat(openai, f"# {title}\n\nYou can cancel the policy three months before its end.")
    room_id = await wait_for_room(homer, room_alias("documents"), timeout=90)
    await ensure_joined(homer, room_id)
    await upload_and_send_file(homer, room_id, pdf_of(
        ["Duff Insurance policy for the household of Homer Simpson", f"Reference {mirror_scope.uid}"],
        ["You can cancel the policy", "three months before its end."],
        ["Signed in Springfield by Duff Insurance"]), filename="policy.pdf")

    filed = await _wait_for_paperless_doc(paperless, title, timeout=120)
    assert filed, f"Paperless has no document {title!r}"
    path = await _wait_for_mirror_file(code, filed["id"])
    assert path, f"the memory has no card of document {filed['id']}"
    return code.load_frontmatter(FORGEJO_DOCS_OWNER, FORGEJO_DOCS_REPO, path)[0]["card_id"]


def _picture(phone, address: str) -> Image.Image:
    got = phone.opens(address)
    assert (got.status, got.headers["Content-Type"]) == (200, "image/png")
    return Image.open(io.BytesIO(got.body)).convert("RGB")


def _has_yellow(picture: Image.Image) -> bool:
    """Whether a part is marked. The letter itself is black on white."""
    colors = picture.getcolors(maxcolors=picture.width * picture.height)
    return any(blue < 150 < min(red, green) for _, (red, green, blue) in colors)


async def test_an_answer_links_the_page_that_shows_its_quote_marked(
        letter, large_profile, agent_room, openai, phone):
    """Given a filed insurance letter.
    When the model asks it a question with `stack memory source ask`.
    Then the call's result holds the answer, the quote, its page and a link.
    When Homer's phone opens that link.
    Then it shows the picture of that page, with the quote in yellow."""
    openai.agent_calls(("stack", {"command": f'stack memory source ask {letter} "{QUESTION}"'}))
    openai.reads(ANSWER, page=2, quote=QUOTE)
    openai.agent_says("Three months before it ends, page 2.")

    await agent_room.homer_writes("Stacky, when can we cancel the household insurance?")
    await agent_room.agent_answers("Three months before it ends, page 2.")

    result = openai.agent_requests[-1]["messages"][-1]
    assert result["role"] == "tool" and ANSWER in result["content"]
    assert re.search(rf'page 2 .*{QUOTE}.*checked', result["content"]), result["content"]
    link = re.search(r"https?://\S+", result["content"])[0]
    assert urlsplit(link).path == f"/go/card/{letter}/page/2"
    assert parse_qs(urlsplit(link).query) == {"q": [QUOTE]}

    page = phone.opens(phone.opens(link).headers["Location"])
    assert page.status == 200
    picture = unescape(re.search(r'<img src="([^"]+/page/2/picture[^"]*)"', page.body.decode())[1])
    assert _has_yellow(_picture(phone, picture))
    assert not _has_yellow(_picture(phone, picture.partition("?")[0]))
