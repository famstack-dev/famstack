"""The bytes of a document's archived PDF, read from Paperless.

    pdf = await source_pdf(paperless, 72)      # b"%PDF-1.7 ...", or None for no such document

It stands apart from `PaperlessAPI._req`, which decodes every answer as JSON or text.
"""

from __future__ import annotations

import aiohttp

from stack.documents.pages import SOURCE_PATH

from ..pipeline import PaperlessAPI

# A person waits for the answer, and the agent's command ends after 125 seconds.
_TIMEOUT = aiohttp.ClientTimeout(total=30)


async def source_pdf(paperless: PaperlessAPI, doc_id: int) -> bytes | None:
    """The document's archived PDF, or None when Paperless has no such document.

    Raises `ConnectionError` when Paperless is down, slow or answers with an
    error, because an error page must not be read as the document.
    """
    try:
        async with paperless.http.get(f"{paperless.url}{SOURCE_PATH.format(id=doc_id)}",
                                      headers={"Authorization": f"Token {paperless.token}"},
                                      timeout=_TIMEOUT) as resp:
            if resp.status == 404:
                return None
            if resp.status != 200:
                raise ConnectionError(f"Paperless answered {resp.status}")
            return await resp.read()
    except (aiohttp.ClientError, TimeoutError) as e:
        raise ConnectionError(f"Paperless did not answer: {type(e).__name__}") from e
