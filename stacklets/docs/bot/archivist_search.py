"""archivist_search: a question to the archive, and showing one document.

    search = ArchivistSearch(bot, rooms=rooms, documents=documents,
                             captures=captures, services=lambda: services)
    await search.search(room_id, "Duff Versicherung", reply_to, sender="@homer:simpson")
    await search.show(room_id, 42, reply_to)          # "show 42": the document's text

Free text in the documents room, or any message that @-mentions the
archivist, is a search. `search_service.py` asks Paperless and the memory
and writes the answer. This module narrows it to the room's topic folder
when the room has one, and posts it.

`show <n>` posts the text Paperless read from document n.
"""

from __future__ import annotations

from typing import Callable

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .archivist_services import ArchivistServices

__all__ = ["ArchivistSearch"]

# Matrix limits the size of one message; `show` cuts a longer text here.
SHOW_MAX_CHARS = 4000


class ArchivistSearch:
    """Answers a search or a `show <n>` in the room it was asked in."""

    def __init__(self, bot, *, rooms, documents, captures, services: Callable[[], "ArchivistServices"]):
        self._bot = bot
        self._rooms = rooms
        self._documents = documents
        self._captures = captures
        self._services = services

    # ── Search ───────────────────────────────────────────────────────────

    async def search(
        self, room_id: str, query: str, reply_to: str | None = None,
        *, sender: str | None = None,
    ):
        """Search Paperless and the memory, and reply in the room.

        Sets the typing indicator first. A search asked in a topic room covers
        only that topic's bucket; ask outside the topic room for a wider one.
        """
        await self._bot._set_typing(room_id, on=True)

        topic_bucket: str | None = None
        if sender:
            binding = await self._rooms.topic_binding(
                self._rooms.room_by_id(room_id), sender,
            )
            if binding is not None:
                topic_bucket = binding.bucket

        reply = await self._services().search.run(
            query=query, sender=sender,
            notifier=self._captures.notifier(room_id, reply_to),
            topic_bucket=topic_bucket,
        )
        await self._bot._send(room_id, reply, reply_to)


    # ── Show document content ─────────────────────────────────────────

    async def show(self, room_id: str, doc_id: int, reply_to: str | None = None):
        """Post the text Paperless read from a document, cut at `SHOW_MAX_CHARS`."""
        doc = await self._services().paperless.get_doc(doc_id)
        if not doc:
            await self._bot._send(room_id, self._bot.t("show_not_found", doc_id=doc_id), reply_to)
            return

        title = doc.get("title", self._bot.t("show_untitled"))
        content = doc.get("content", "").strip()
        link = await self._documents.document_link(doc_id)

        if not content:
            await self._bot._send(room_id, self._bot.t("show_no_text", title=title, link=link), reply_to)
            return

        if len(content) > SHOW_MAX_CHARS:
            content = content[:SHOW_MAX_CHARS] + "\n\n" + self._bot.t("show_truncated")

        lines = [f"**{title}**", "", content]
        if link:
            lines.extend(["", link])

        await self._bot._send(room_id, "\n".join(lines), reply_to)
