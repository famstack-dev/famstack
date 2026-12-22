"""`stack memory diary`: the memories room compiled into cards and pages.

    rc = await run(llm, ["--dry-run"])

`run` reads the room, decodes its recordings, groups its messages into
entries, writes one card per entry through the curator and publishes
the pages. Each step is a function of its own module; `run` names them
in order.

    rc = await run(llm, ["--json", "--since-filed"])

With `--since-filed` it reads only the messages after the newest entry
on file (`diary.since_filed`). That is the archivist's run on a "--".
The cards and the pages go through the same steps. Such a run removes
no card, because it did not read the whole room.
"""

from __future__ import annotations

import json
import os
from typing import NamedTuple

# httpx rather than aiohttp: the OpenAI SDK already pulls it into every
# container that can talk to a model, so the compiler runs unchanged in
# the bot-runner and in the curator that schedules it nightly.
import httpx
from stack import clock
from stack.ai import transcripts
from stack.ai.client import LLMUnavailableError, Transcriber
from stack.memory import CuratorDown, MemoryAPI, Refused

from ... import diary_store
from ...diary.card import entry_id_for
from ...diary.entries import compile_entries
from ...diary.grouping import card_threads, filed_groups, group_room
from ...diary.messages import resolve
from ...diary.pages import pages_for
from ...diary.plan import plan as plan_files
from ...diary.since_filed import filed_event_ids, not_filed
from ...diary.texts import configure_language
from .cards import cards_for, made_under_older_prompts
from .correction import correct
from .household_files import household_language_code, household_ontology
from .options import Options, options
from .preview import newest_entries, preview_cards, preview_report
from .progress import err
from .projection import project, publish_pages, pages
from .reading import READ_PROMPT, read_room
from .report import diary_report
from .room import admin_token, history, keep_files, remember_room, resolve_room
from .store import read_diary_tree, records_after, write
from .summary import SUMMARY_PROMPT
from .transcribe import decode_room

# ── The command ───────────────────────────────────────────────────────


def _household_zone():
    """The clock the family keeps, for turning timestamps into days (`stack.clock`).

    Falls back with a warning rather than failing (UTC for a zone the
    system does not know, the system's own zone when none is set): a diary
    with some entries an hour either side of midnight is worth more than
    no diary, and the operator can see why in the output.
    """
    found = clock.household()
    if found.reason == "unset":
        err("TIMEZONE not set, reading timestamps in the system's zone; "
             "late-night entries may land on the wrong day")
    elif found.reason == "unknown":
        err(f"unknown timezone {found.name!r}, reading timestamps as UTC")
    return found.zone


async def run(llm, argv: list[str]) -> int:
    """`stack memory diary [<room>] ...`, and its subcommands `correct` and
    `pages`. Returns the exit code: 0, 1 for a failure, 2 for a bad flag."""
    if argv and argv[0] == "correct":
        return await correct(llm, argv[1:])
    if argv and argv[0] == "pages":
        return await pages(llm, argv[1:])
    opts = options(argv)
    if opts is None:
        return 2

    zone = _household_zone()
    # Pages render in the household language. Selected once per run.
    configure_language(os.environ.get("LANGUAGE", ""))
    caches = _open_caches()
    homeserver = os.environ.get("MATRIX_HOMESERVER", "").rstrip("/")
    if not homeserver:
        err("MATRIX_HOMESERVER not set; is core up?")
        return 1
    bucket = os.environ.get("SHARED_BUCKET", "family")
    filed = None
    if opts.since_filed:
        filed = _filed_ids(bucket)
        if filed is None:
            return 1

    # No transcription address is an ordinary setting (speech off), as
    # for the bots: the text entries compile, the recordings wait.
    try:
        transcriber = Transcriber.from_env(namespace="memory-diary")
    except LLMUnavailableError as e:
        err(f"no transcription: {e}; recordings wait until speech is on")
        transcriber = None
    try:
        room = await _read(llm, opts, caches, zone=zone, homeserver=homeserver,
                           transcriber=transcriber, bucket=bucket, filed=filed)
    finally:
        if transcriber is not None:
            await transcriber.aclose()
    if isinstance(room, int):
        return room
    return await _compile(llm, opts, caches, room, bucket=bucket)


# ── Reading the room ──────────────────────────────────────────────────


class _Caches(NamedTuple):
    """The caches of the model's work: readings, summaries, extractions."""

    readings: object
    summaries: object
    extractions: object


def _open_caches() -> _Caches:
    """The caches, each keyed by the prompt its entries were made under."""
    readings, summaries = diary_store.open_stores(
        reading_fingerprint=transcripts.fingerprint(READ_PROMPT),
        summary_fingerprint=transcripts.fingerprint(SUMMARY_PROMPT))
    return _Caches(readings, summaries, diary_store.open_extractions())


class _Room(NamedTuple):
    """The room as a compile read it: its messages decoded, and the model's
    reading of each."""

    room_id: str
    events: list
    messages: list
    readings: dict
    kept: dict
    # With `--since-filed`: the filed message the read stopped at, "" when
    # it read the whole room.
    read_after: str = ""


async def _read(llm, opts: Options, caches: _Caches, *, zone, homeserver: str,
                transcriber, bucket: str,
                filed: "frozenset[str] | None" = None) -> "_Room | int":
    """The room, its files kept, its recordings decoded and its messages read.

    `filed`, the event ids on the cards on file, reads only the messages
    after the newest entry on file (`--since-filed`). Returns the exit
    code instead when the room cannot be read, or when it holds nothing
    and the pages for that are published.
    """
    # Recordings can be tens of megabytes; the default five seconds is
    # for APIs, not for media.
    async with httpx.AsyncClient(timeout=120.0, follow_redirects=True) as session:
        try:
            token = await admin_token(session, homeserver)
            room_id = await resolve_room(session, homeserver, token, opts.room)
            events = await history(session, homeserver, token, room_id,
                                    limit=opts.limit, filed=filed)
        except (RuntimeError, httpx.HTTPError) as e:
            err(str(e))
            return 1

        messages = resolve(events, zone=zone)
        after = ""
        if filed is not None:
            messages, after = _since_filed(events, messages, filed)
            if not messages:
                return _nothing_new(opts, room_id=room_id, after=after)
        if opts.preview:
            messages = newest_entries(messages, opts.preview, window_s=opts.window)
        if not messages:
            return _nothing_recorded(opts, room_id=room_id, bucket=bucket)
        err(f"{len(messages)} message(s) in {opts.room}")

        # Before anything is read or interpreted: the files, and the day each was taken.
        messages, kept = await keep_files(messages, events, session=session,
                                           homeserver=homeserver, token=token, room_id=room_id)
        decoded = await decode_room(messages, session=session, homeserver=homeserver,
                                     token=token, transcriber=transcriber, llm=llm,
                                     retranscribe=opts.retranscribe)
        readings = await read_room(decoded, llm, None if opts.force else caches.readings)
    return _Room(room_id, events, decoded, readings, kept, after)


def _filed_ids(bucket: str) -> "frozenset[str] | None":
    """The event ids on the cards on file, for `--since-filed`; None, and
    said why, when the memory cannot be read."""
    try:
        tree = read_diary_tree(MemoryAPI.from_container(os.environ), bucket)
    except (Refused, CuratorDown) as e:
        err(f"could not read the diary records from the memory: {e}; nothing read")
        return None
    return filed_event_ids({p: t for p, (_, t) in tree.items()})


def _since_filed(events: list, messages: list, filed: "frozenset[str]") -> tuple[list, str]:
    """The messages not on a card yet, and the filed message the read stopped
    at ("" when it read back to the start of the room)."""
    oldest = events[-1].get("event_id", "") if events else ""
    after = oldest if oldest in filed else ""
    messages = not_filed(messages, filed)
    err(f"read back to {after or 'the start of the room'}: "
        f"{len(messages)} message(s) not on a card yet")
    return messages, after


def _nothing_new(opts: Options, *, room_id: str, after: str) -> int:
    """A read since the newest entry on file that found nothing new: no
    card, no page. An empty read is not an empty diary."""
    err("nothing new since the newest entry on file")
    if opts.as_json:
        print(json.dumps({"room_id": room_id, "cards": [], "new": 0, "kept_as_edited": [],
                          "read": {"after": after, "messages": 0}}))
    return 0


def _nothing_recorded(opts: Options, *, room_id: str, bucket: str) -> int:
    """A room with no message: an empty preview, or the empty diary published."""
    if opts.preview:
        print(json.dumps(preview_report([], {}, set(), room_id=room_id, bucket=bucket,
                                         ontology=household_ontology(), language=household_language_code())))
        return 0
    # Still publish. The page is where the wiki's diary link
    # lands, and with nothing recorded it carries the note that
    # explains how to record something.
    err(f"nothing recorded in {opts.room} yet, publishing an empty diary")
    rc = publish_pages(pages_for([], bucket=bucket),
                        bucket=bucket, dry_run=opts.dry_run)
    if opts.as_json:
        # The archivist posts from this report, and a run with no
        # report reads to it as a failed compile.
        print(json.dumps({"room_id": room_id, "cards": [], "new": 0,
                          "removed": []}))
    return rc


# ── Compiling the cards ───────────────────────────────────────────────


async def _compile(llm, opts: Options, caches: _Caches, room: _Room, *, bucket: str) -> int:
    """The room's entries as cards in the memory, and the pages from them."""
    # The cards on file come first: their messages keep the grouping they
    # were filed with (`filed_groups`), so a compile never
    # moves a message off a card, also one a person corrected.
    memory = MemoryAPI.from_container(os.environ)
    try:
        tree = read_diary_tree(memory, bucket)
    except (Refused, CuratorDown) as e:
        err(f"could not read the diary records from the memory: {e}; "
             "cards not written, diary pages left as they were")
        return 1
    on_file = {p: t for p, (_, t) in tree.items()}
    entries = _entries(room, on_file, window_s=opts.window)
    if opts.preview:
        newest = sorted(entries, key=lambda e: e.at)[-opts.preview:]
        caches.readings.save()
        return await preview_cards(newest, llm, caches.extractions, on_file=on_file, bucket=bucket,
                              room_id=room.room_id, media=room.kept)
    remember_room(room.room_id)

    cards = await cards_for(entries, llm, caches.extractions, bucket=bucket,
                             media=room.kept, on_file=on_file, rebuild=opts.rebuild,
                             force=opts.force)
    # A run that read part of the room removes no card, because it cannot
    # tell a deleted entry from one it did not read.
    plan = plan_files(on_file, cards, bucket=bucket,
                      complete=not (opts.limit or opts.since_filed), rebuild=opts.rebuild)
    _say_plan(plan, entries, on_file, opts, bucket=bucket)
    failed = write(memory, plan, tree, cards, dry_run=opts.dry_run, bucket=bucket)
    caches.readings.save()
    # A dry run publishes nothing. It prints the pages, unless stdout is
    # the JSON report, which they would corrupt.
    rc = 0 if opts.dry_run and opts.as_json else await project(
        records_after(tree, plan, failed), llm, caches.summaries, room_id=room.room_id,
        bucket=bucket, rebuild=opts.force, dry_run=opts.dry_run)
    if opts.as_json:
        ended_by = {entry_id_for(e.event_ids[0]): e.ended_by for e in entries}
        report = diary_report(cards, plan, tree, failed, bucket=bucket,
                              room_id=room.room_id,
                              posted=card_threads(room.events), ended_by=ended_by)
        if opts.since_filed:
            report["read"] = {"after": room.read_after, "messages": len(room.messages)}
        print(json.dumps(report, ensure_ascii=False))
    return rc or (1 if failed else 0)


def _entries(room: _Room, on_file: "dict[str, str]", *, window_s: float) -> list:
    """The room's entries: its messages grouped, each group one entry."""
    groups = group_room(room.messages, room.readings, window_s=window_s,
                        filed=filed_groups(on_file, room.messages),
                        card_roots=card_threads(room.events),
                        now_ms=int(clock.now().timestamp() * 1000))
    entries = compile_entries(groups, room.readings)
    err(f"{len(entries)} diary entr{'y' if len(entries) == 1 else 'ies'}")
    return entries


def _say_plan(plan, entries, on_file: "dict[str, str]", opts: Options, *, bucket: str) -> None:
    """Say what the compile writes and removes, before it does."""
    err(f"  cards: {len(plan.writes)} to write, {len(plan.deletes)} to remove")
    for path in plan.removed:
        err(f"    entry gone from the room, card removed: {path}")
    for path in plan.kept:
        err(f"    entry gone from the room, card kept because a person changed it: {path}")
    if older := made_under_older_prompts(entries, on_file, plan, bucket=bucket):
        err(f"  {older} card{'s were' if older != 1 else ' was'} made under older prompts; "
             "`stack memory diary --preview <n>` shows what the current ones make of the "
             "newest, `stack memory diary --rebuild` writes them all again")
    if opts.limit:
        err(f"  {len(entries)} entr{'y' if len(entries) == 1 else 'ies'} in the newest "
             f"{opts.limit} messages; a limited run writes no card and removes nothing")
