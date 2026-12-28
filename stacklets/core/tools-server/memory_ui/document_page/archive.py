"""The PDF of a document, read from Paperless.

    archive = Archive("http://stack-docs-paperless:8000", token=paperless_token)
    pdf = await archive.pdf(72)      # b"%PDF-1.7 ...", or None for no such document

It reads the archived PDF, as the command that quotes a document does
(`stack.documents.pages.SOURCE_PATH`). Only then page 4 of an answer is page 4 here.

SAFETY: `Archive` checks no access, because Paperless has one account for the
whole stack. Take the document from `Reads.document_of`, for a card that the device may read.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import httpx

from stack.documents.pages import SOURCE_PATH

__all__ = ["Archive"]

# A person waits for the page, and a long PDF takes a few seconds.
_TIMEOUT_SECS = 30


@dataclass(frozen=True)
class Archive:
    """Paperless at `url`. `token` reads its token when a page needs it, and
    gives None or "" when there is none now."""

    url: str
    token: Callable[[], Awaitable[str | None]]

    async def pdf(self, document: int) -> bytes | None:
        """The archived PDF of `document`, or None when Paperless has no such document.

        Raises `ConnectionError` when Paperless is not set up, down, slow or
        answers with an error, because an error page is no document.
        """
        token = await self.token() if self.url else ""
        if not token:
            raise ConnectionError("no address or no token of Paperless")
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT_SECS) as client:
                got = await client.get(self.url.rstrip("/") + SOURCE_PATH.format(id=document),
                                       headers={"Authorization": f"Token {token}"})
        except httpx.HTTPError as e:
            raise ConnectionError(f"Paperless did not answer: {type(e).__name__}") from e
        if got.status_code == 404:
            return None
        if got.status_code != 200:
            raise ConnectionError(f"Paperless answered {got.status_code}")
        return got.content
