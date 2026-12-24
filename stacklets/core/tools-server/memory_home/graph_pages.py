"""The memory's graph pages: a page for each thing that the memory's cards name.

Each page is the memory's overview of what its address names. The overview is
for the device's audience, and the page's module draws it:

    /memory/person/<id>          open_person    person_page.sheet
    /memory/topic/<card id>      open_topic     topic_page.sheet
    /memory/sender/<card id>     open_sender    sender_page.sheet
    /memory/documents[/<kind>]   open_documents documents_page.sheet
    /memory/kind/<type>          open_kind      kind_page.sheet
    /memory/kind/<type>/<id>     open_kind      the same, narrowed to one person's cards
    /memory/tag/<tag>            open_tag       kind_page.tag_sheet
    /memory/diary[/<y>/<m>]      open_diary     diary.sheet, one month of the family diary
    ...?part=2                   the part of the page's long list of cards
    /memory/senders              open_senders   senders_page.sheet

    answer = await open_topic("topic-camping", reads, looking, language="en",
                              never_set_up=never_set_up)
    answer.status, answer.html

Every graph page reads its own view and the menu (`menu.menu_of`). The menu
has every kind of card with its count, and the person's topics from their "My
memory". Those topics also tell a topic's page how many of its cards are about
the person looking.

A 404 from the memory is the "not found" page (`notices.not_found`). It is the
same for a page that does not exist and one the device may not read. A part
outside the list gets it too. A topic has pages of its own for this. It refuses a hidden
topic as it refuses a missing one. A part past the end of a topic the device
reads says "no more entries".

`/memory/kind/document` sends the browser on to the documents page, which shows
the documents by kind.

This module is the I/O edge of these pages. The pages themselves are pure.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from memory_home import addresses, diary, documents_page, kind_page, person_page, sender_page, senders_page, topic_page
from memory_home.frame import document
from memory_home.items import Context
from memory_home.looking import Looking, device_person
from memory_home.menu import menu_of
from memory_home.notices import NeverSetUp, no_answer, not_found
from memory_home.topic import entries as topic_entries
from memory_home.topic import states as topic_states
from memory_ui import ai_route
from memory_ui import entry
from memory_ui.ai_route import AiPlan
from memory_ui.pages import Answer
from memory_ui.reads import Reads

# The chat's server name, as the host knows it ("" when it does not answer).
ChatServer = Callable[[], Awaitable[str]]

__all__ = ["open_person", "open_topic", "open_sender", "open_documents", "open_kind", "open_tag", "open_diary", "open_senders"]

# A graph page's drawing: the overview's answer, the context and the
# person's own topics in, (the tab's title, the sheet) out.
Draw = Callable[[dict, Context, list[dict]], tuple[str, str]]


async def open_person(person_id: str, reads: Reads, looking: Looking, *, language: str,
                      never_set_up: NeverSetUp, part: int = 1) -> Answer:
    """`/memory/person/<id>`: what the device may read about one person,
    part `part` of the cards about them."""
    return await _open(f"person/{person_id}", addresses.person(person_id),
                       lambda answer, context, mine: person_page.sheet(answer, context),
                       reads, looking, language=language, never_set_up=never_set_up, part=part)


async def open_topic(topic_id: str, reads: Reads, looking: Looking, *, language: str,
                     never_set_up: NeverSetUp, part: int = 1,
                     ai_plan: AiPlan | None = None) -> Answer:
    """`/memory/topic/<card id>`: one topic's cards (part `part`), people
    and senders, with how many are about the person looking. `ai_plan`
    reads `stack ai recommended show` once for the page, for the AI ✦
    names, beside the memory's reads and for at most
    `ai_route.READ_SECS`; no plan, or no answer in time, names just an AI."""
    kept: dict = {}
    route = {"of": ""}

    async def read_route() -> None:
        route["of"] = await ai_route.read(ai_plan)

    def draw(answer: dict, context: Context, mine: list[dict]) -> tuple[str, str]:
        about = (next((t.get("about", 0) for t in mine if t.get("id") == topic_id), 0)
                 if context.looker else None)
        return topic_page.sheet(answer, context, about=about, media=kept, route=route["of"])

    def refused(language: str, past_end: bool) -> tuple[str, str]:
        return topic_states.no_more(topic_id, language) if past_end else topic_states.not_yours(language)

    return await _open(f"topic/{topic_id}", addresses.topic(topic_id), draw,
                       reads, looking, language=language, never_set_up=never_set_up, part=part,
                       records=(topic_entries.media_paths, kept), refused=refused, assets=topic_page.ASSETS,
                       beside=read_route())


async def open_sender(sender_id: str, reads: Reads, looking: Looking, *, language: str,
                      never_set_up: NeverSetUp, part: int = 1) -> Answer:
    """`/memory/sender/<card id>`: the documents from one sender, part `part`."""
    return await _open(f"sender/{sender_id}", addresses.sender(sender_id),
                       lambda answer, context, mine: sender_page.sheet(answer, context),
                       reads, looking, language=language, never_set_up=never_set_up, part=part)


async def open_documents(kind: str, reads: Reads, looking: Looking, *, language: str,
                         never_set_up: NeverSetUp, part: int = 1) -> Answer:
    """`/memory/documents[/<kind>]`: the documents by kind, of `kind` or
    all (""), part `part` of their list."""
    view = f"documents/{kind}" if kind else "documents"
    return await _open(view, addresses.documents(kind),
                       lambda answer, context, mine: documents_page.sheet(answer, context, kind=kind),
                       reads, looking, language=language, never_set_up=never_set_up, part=part)


async def open_kind(card_type: str, reads: Reads, looking: Looking, *, language: str,
                    never_set_up: NeverSetUp, part: int = 1, person: str = "") -> Answer:
    """`/memory/kind/<type>`: every card of one kind the device may read,
    newest first, part `part` of them; "not found" for a kind it has no
    card of. `/memory/kind/<type>/<person>` (`person`) narrows it to the
    cards of that kind the person's page counts, which its type chip
    opens. The kind "document" goes on to the documents page, the same
    part: one page lists the documents, so the two never disagree. A
    person's documents stay here, as their other kinds do."""
    if card_type == "document" and not person:
        return Answer(302, location=addresses.in_part(addresses.documents(), part))
    view = f"kind/{card_type}/{person}" if person else f"kind/{card_type}"
    return await _open(view, addresses.kind(card_type, person=person),
                       lambda answer, context, mine: kind_page.sheet(answer, context, card_type=card_type,
                                                                     person=person),
                       reads, looking, language=language, never_set_up=never_set_up, part=part)


async def open_tag(tag: str, reads: Reads, looking: Looking, *, language: str,
                   never_set_up: NeverSetUp, part: int = 1) -> Answer:
    """`/memory/tag/<tag>`: every card with one tag that the device may
    read, part `part` of them. A tag it has no card of is "not found"."""
    return await _open(f"tag/{tag}", addresses.tag(tag),
                       lambda answer, context, mine: kind_page.tag_sheet(answer, context),
                       reads, looking, language=language, never_set_up=never_set_up, part=part)


async def open_diary(month: str, reads: Reads, looking: Looking, *, language: str, never_set_up: NeverSetUp,
                     chat_server: ChatServer, ai_plan: AiPlan | None = None) -> Answer:
    """`/memory/diary` (the newest month with an entry) and
    `/memory/diary/<year>/<month>` (`month` as `2026-11`): one month of the
    family diary, each entry in full. A name that is no month is "not found"; a month without an
    entry is its page with no entry. An empty diary is its getting-started
    text, whose button needs the chat's server name. So does an entry's link into the room.
    `ai_plan` is read as a topic's is, for the AI that the month's box and each entry's gist name, once the
    month has a box text or an entry."""
    server: list[str] = []
    route = {"of": ""}

    async def read_more(answer: dict) -> None:
        """What the answer needs besides the memory's reads. The AI route is read only for a month
        whose box holds a text or that has an entry, so an empty month never waits on the host API. The server
        name is read for at most `ai_route.READ_SECS`: a slow host then costs the page its button
        or its links into the room, not seconds; it is skipped for a month with no entry."""
        if (answer.get("box") or {}).get("text") or answer.get("entries"):
            route["of"] = await ai_route.read(ai_plan)
        if answer.get("months") and not answer.get("entries"):
            return
        try:
            server.append(await asyncio.wait_for(chat_server(), ai_route.READ_SECS))
        except Exception:  # a timeout or a failed read: the page has no button
            pass

    kept: dict = {}
    return await _open(f"diary/{month}" if month else "diary", addresses.diary(month),
                       lambda answer, context, mine: diary.sheet(
                           answer, context, chat_server=server[0] if server else "", media=kept, zone=_zone(),
                           route=route["of"]),
                       reads, looking, language=language, never_set_up=never_set_up,
                       records=(_diary_media, kept), assets=("entry.css", "aibox.css", "diary.css", "aibox.js", "diary.js"), after=read_more)


def _diary_media(answer: dict) -> list[str]:
    """The media store paths of the files of the month's entries, for the page to read their records."""
    return [path for item in answer.get("entries") or []
            for path in entry.media_paths({"type": "diary", "sources": item.get("sources") or []})]


def _zone() -> tzinfo | None:
    """The instance's time zone (`TIMEZONE`), which decides the time of day an entry shows; None when unset."""
    try:
        return ZoneInfo(os.environ.get("TIMEZONE", ""))
    except (ZoneInfoNotFoundError, ValueError):
        return None


async def open_senders(reads: Reads, looking: Looking, *, language: str,
                       never_set_up: NeverSetUp) -> Answer:
    """`/memory/senders`: every sender with how many documents it sent."""
    return await _open("senders", addresses.senders(),
                       lambda answer, context, mine: senders_page.sheet(answer, context),
                       reads, looking, language=language, never_set_up=never_set_up)


# ── Parts ────────────────────────────────────────────────────────────────

async def _open(view: str, here: str, draw: Draw, reads: Reads, looking: Looking, *, language: str,
                never_set_up: NeverSetUp, part: int = 1,
                records: tuple[Callable[[dict], list[str]], dict] | None = None,
                refused: Callable[[str, bool], tuple[str, str]] | None = None,
                assets: tuple[str, ...] = (), beside: Awaitable[None] | None = None,
                after: Callable[[dict], Awaitable[None]] | None = None) -> Answer:
    """A graph page: the memory's overview `view` for the device's
    audience, part `part` of its list, drawn by `draw`, at the address
    `here`, the first part's, which the menu marks on every part. A 404
    from the memory is the "not found" page, or the (title, sheet) `refused`
    draws where a kind of page has its own (a topic: the same for a hidden
    one and a missing one), told whether the page is a part past the end of
    one the device reads; no answer is the page that says so. `records` is
    for a page that draws the media store's files: the paths its answer
    names, and the dict their records go into before `draw` runs. `assets`
    are the page's own styles and scripts (`frame.document`). `beside` is a
    page's own read, run with the memory's reads and done before `draw`
    (a topic's AI route). `after` is a read that depends on the answer: it
    runs once the answer is known, before `draw`, so a page asks for
    more only when its answer needs it (an empty diary's chat server)."""
    (status, answer), names, menu, _ = await asyncio.gather(reads.overview(view, part), reads.names(),
                                                            menu_of(reads, looking), beside or _done())
    person = device_person(looking, names)
    if status == 404 and refused:
        # SAFETY: "past the end" only when part 1 answers for this same
        # audience, so a hidden page and a missing one still draw alike.
        past_end = part > 1 and (await reads.overview(view, 1))[0] == 200
        title, sheet = refused(language, past_end)
        return Answer(404, document(sheet, title=title, language=language, here=here, person=person,
                                    menu=menu, assets=assets))
    if status == 404:
        return not_found(language=language, here=here, person=person, menu=menu)
    if answer is None:
        return await no_answer(looking, language=language, never_set_up=never_set_up)
    me = (answer.get("person") or {}).get("id", "")
    context = replace(Context.of(answer, names, language=language, me=me, looker=person[0] if person else "",
                                 tones=looking.tones), zone=_zone())
    if after:
        await after(answer)
    if records:
        paths = records[0](answer)
        records[1].update(zip(paths, await asyncio.gather(*(reads.kept(p) for p in paths))))
    title, sheet = draw(answer, context, menu.topics)
    return Answer(200, document(sheet, title=title, language=language, here=here, person=person,
                                menu=menu, assets=assets))


async def _done() -> None:
    """Nothing to read, as an awaitable, for a page with no read of its own."""
