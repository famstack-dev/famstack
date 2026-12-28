"""The one document a question is about: its title, its pages and the search over them."""

from __future__ import annotations

from stack.documents.page_search import PageIndex
from stack.documents.pages import Page, pages_of


class Document:
    """A filed document, read once for each question.

        document = Document("Duff Insurance policy", pdf)
        document.page(17).text          # the text of page 17
        document.page(99)               # None

    Raises `stack.documents.pages.UnreadablePdf` for bytes that are no PDF.
    """

    def __init__(self, title: str, pdf: bytes):
        self.title, self.pdf = title, pdf
        self.pages = pages_of(pdf)
        self.index = PageIndex(self.pages)

    @property
    def has_text(self) -> bool:
        return any(page.text for page in self.pages)

    def page(self, number: object) -> Page | None:
        """The page with this number, or None. The number comes from the model and can be anything."""
        if type(number) is not int or not 1 <= number <= len(self.pages):
            return None
        return self.pages[number - 1]
