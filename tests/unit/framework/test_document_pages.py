"""`stack.documents`: a filed PDF as pages that can be searched, quoted and shown."""

from __future__ import annotations

import io

import pytest
from PIL import Image, ImageChops

from stack.documents.page_search import PageIndex
from stack.documents.pages import UnreadablePdf, pages_of
from stack.documents.picture import render
from stack.documents.quotes import locate
from tests.fabricated_pdf import PAGE_HEIGHT, PAGE_WIDTH, pdf_of

NOTICE = ["§ 11 Kündigung", "Die Kündigung muss spätestens drei Monate",
          "vor dem Ablauf des Vertrags zugegangen sein."]
CONTRACT = pdf_of(["Haftpflicht für Homer"], NOTICE, ["Schlüsselverlust ist versichert"], [])


@pytest.fixture(scope="module")
def pages():
    return pages_of(CONTRACT)


def _page(*lines: str):
    [page] = pages_of(pdf_of(list(lines)))
    return page


def _best(pages, words: str) -> list[int]:
    return [number for number, _lines in PageIndex(pages).search(words)]


def _picture(png: bytes) -> Image.Image:
    return Image.open(io.BytesIO(png)).convert("RGB")


# ── Pages ─────────────────────────────────────────────────────────────

def test_pages_count_from_one_and_hold_their_text(pages):
    assert [p.number for p in pages] == [1, 2, 3, 4]
    assert pages[1].text.splitlines() == NOTICE
    assert pages[3].text == ""


@pytest.mark.parametrize("dots, missing", [(19, ()), (20, ("drawn symbols",))])
def test_a_page_says_when_its_text_misses_drawn_symbols(dots, missing):
    """Given a table whose ticks are drawn, then the page says that its text misses them."""
    assert pages_of(pdf_of(["Benefits"], dots=dots))[0].missing == missing


@pytest.mark.parametrize("data", [b"", b"Dear Homer", CONTRACT[:40]])
def test_bytes_that_are_no_pdf_are_refused(data):
    with pytest.raises(UnreadablePdf):
        pages_of(data)


def test_a_word_split_at_a_line_end_is_one_word():
    """Given a contract that hyphenates. Then the whole word finds its page."""
    pages = pages_of(pdf_of(["Bei Schlüssel-", "verlust zahlen wir."]))

    assert "Schlüsselverlust zahlen" in pages[0].text
    assert _best(pages, "Schlüsselverlust") == [1]


@pytest.mark.parametrize("lines", [("Die Haftpflicht-", "Versicherung"), ("Die Kranken-", "und Unfallversicherung")])
def test_a_hyphen_that_belongs_to_the_word_stays(lines):
    assert "-" in _page(*lines).text


# ── Search ────────────────────────────────────────────────────────────

def test_a_part_of_a_joined_word_finds_its_page(pages):
    """Given German joins words, then "Schlüssel" finds "Schlüsselverlust"."""
    assert _best(pages, "Wer zahlt bei einem Schlüssel?") == [3]


def test_a_hit_shows_the_lines_that_match(pages):
    [(number, lines)] = PageIndex(pages).search("Ablauf des Vertrags")
    assert number == 2 and "vor dem Ablauf" in lines


def test_the_limit_holds():
    index = PageIndex(pages_of(pdf_of(*[["policy"]] * 8)))
    assert len(index.search("policy", limit=5)) == 5


@pytest.mark.parametrize("words", ["", "was ist das", "§", '" OR * NEAR( ^', "--", "Bowling"])
def test_words_that_name_nothing_find_nothing(pages, words):
    """Given filler, search syntax or a word of no page. Then no page comes and nothing raises."""
    assert _best(pages, words) == []


# ── Quotes ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("quote", [
    "spätestens drei Monate vor dem Ablauf",            # over a line break
    "SPÄTESTENS  drei Monate, vor dem Ablauf",          # case, spaces, punctuation
    "spa\u0308testens drei Monate",                     # an umlaut written as two characters
    "Die Kündigung muss spätestens drei Monate vor dem Ablauf des Vertrags zugegangen seln",  # OCR
])
def test_a_quote_on_the_page_is_located(pages, quote):
    assert locate(pages[1], quote) is not None


@pytest.mark.parametrize("quote", ["", "...", "Die Kündigung ist jederzeit möglich",
                                   "Haftpflicht für Homer"])
def test_a_quote_that_is_not_on_the_page_is_not_located(pages, quote):
    assert locate(pages[1], quote) is None


PURPOSE = "Damage caused on purpose is not insured under this policy."


@pytest.mark.parametrize("lines, quote", [
    ((PURPOSE,), PURPOSE.replace("not ", "")),                      # a word left out
    ((PURPOSE.replace("not ", ""),), PURPOSE),                      # a word put in
    ((PURPOSE,), PURPOSE.replace("not", "now, as agreed,")),        # words exchanged
    (("Schäden durch Vorsatz sind nicht versichert",), "Schäden durch Vorsatz sind immer versichert"),
    (("Für diese Schäden besteht keine Versicherung",), "Für diese Schäden besteht eine Versicherung"),
    (("Für diese Schäden besteht eine Versicherung",), "Für diese Schäden besteht keine Versicherung"),
    (("We pay for a lost key.", "This holds at home.", "It never covers", "damage to a bowling ball."),
     "We pay for a lost key damage to a bowling ball."),            # two sentences stitched together
    ((PURPOSE,), "No " + PURPOSE.replace("not ", "")),
])
def test_a_quote_that_changes_the_words_is_not_located(lines, quote):
    """Given a quote whose letters nearly all stand on the page, but whose words differ.
    Then it is not located, because a clause without its "not" says the opposite."""
    assert locate(_page(*lines), quote) is None


@pytest.mark.parametrize("quote", ["30 days", "30 days before the end of the insurence year", "S", "at"])
def test_a_piece_of_a_word_or_a_number_is_not_a_quote(quote):
    """Given "130 days" on the page. Then "30 days" is not located, and neither is a bare letter."""
    page = _page("S: You have 130 days before the end of the insurance year")

    assert locate(page, quote) is None


@pytest.mark.parametrize("line, quote", [
    ("The fee is 12,50 EUR per month.", "50 EUR per month"),
    ("The fee is 12,50 EUR per month.", "The fee is 12"),
    ("Bis 1.500.000 Euro", "500.000 Euro"),
    ("A notice of 3.5 months applies", "5 months applies"),
    ("Bis 1'500 Franken im Jahr", "500 Franken im Jahr"),
])
def test_a_part_of_a_number_is_not_a_quote(line, quote):
    """Given an amount with a separator. Then the digits after it are no amount of their own."""
    assert locate(_page(line), quote) is None
    assert locate(_page(line), line) is not None


def test_a_number_after_a_sentence_or_a_list_is_its_own():
    page = _page("We paid in 2025. 30 days later, 14, 50 EUR came.")

    assert locate(page, "30 days later") is not None
    assert locate(page, "50 EUR came") is not None


def test_a_quote_is_found_where_it_stands_as_whole_words():
    page = _page("After 130 days we ask again.", "You have 30 days to answer.")

    span = locate(page, "30 days")

    assert span is not None and span.parts[0][0] == page.as_drawn.index("30 days to")


def test_a_misread_letter_is_forgiven_beside_a_similar_sentence():
    """Given a page that repeats its wording. Then the quote is found at the sentence it quotes."""
    page = _page("The policy covers damage to the car at home", "The policy covers damage to the bike at home")

    span = locate(page, "The policy covers darnage to the bike at home")

    assert span is not None
    assert min(start for start, _end in span.parts) > page.as_drawn.index("car")


def test_a_quote_with_another_number_is_not_located():
    """Given a long quote that differs in one digit only. Then it is not on the page,
    because a wrong number is a wrong answer and not a scan's misread letter."""
    line = "The notice period is 30 days before the end of the insurance year"
    page = _page(line)

    assert locate(page, line) is not None
    assert locate(page, line.replace("30", "90")) is None


# ── The picture ───────────────────────────────────────────────────────

def test_the_asked_page_comes_as_a_png():
    first, second = render(CONTRACT, 1), render(CONTRACT, 2)

    assert first.startswith(b"\x89PNG") and first != second
    picture = _picture(first)
    assert picture.width / picture.height == pytest.approx(PAGE_WIDTH / PAGE_HEIGHT, abs=0.01)


def test_only_the_located_quote_is_marked(pages):
    """Given a quote on the third line of page 2, then the picture changes there and nowhere else."""
    span = locate(pages[1], "vor dem Ablauf des Vertrags")
    plain, marked = _picture(render(CONTRACT, 2)), _picture(render(CONTRACT, 2, span))

    left, top, right, bottom = ImageChops.difference(plain, marked).getbbox()
    per_point = plain.height / PAGE_HEIGHT
    baseline = (PAGE_HEIGHT - 730) * per_point      # the third line, 40 points under the first
    assert baseline - 14 * per_point < top < bottom < baseline + 5 * per_point
    assert left == pytest.approx(72 * per_point, abs=3)
    assert right < 260 * per_point


@pytest.mark.parametrize("number", [0, 5])
def test_a_page_the_document_does_not_have_is_refused(number):
    with pytest.raises(ValueError):
        render(CONTRACT, number)


def test_a_quote_of_another_page_marks_nothing(pages):
    with pytest.raises(ValueError):
        render(CONTRACT, 1, locate(pages[1], "drei Monate"))


def test_a_turned_page_is_marked_where_the_quote_shows():
    """Given a page stored sideways. Then the mark is around the quote in the turned picture."""
    turned = CONTRACT.replace(b"/MediaBox", b"/Rotate 90 /MediaBox")
    span = locate(pages_of(turned)[1], "vor dem Ablauf")

    plain, marked = _picture(render(turned, 2)), _picture(render(turned, 2, span))

    left, top, right, bottom = ImageChops.difference(plain, marked).getbbox()
    assert plain.width > plain.height
    assert bottom - top > right - left
