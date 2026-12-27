"""aibox: an AI-written text for a part of a memory page, kept outside the memory.

    from stacklets.memory import aibox

    written = await aibox.write_due([aibox.DIARY_MONTH], graph, model, store, still_quiet)
    shown = aibox.kept(aibox.DIARY_MONTH, "2026-11", graph, store)
    shown = aibox.kept_of(aibox.DIARY_MONTH, month_entries, store)   # from entries already read
    # Shown(text="Bart turned eleven, ...", written="2026-11-26", newer=2), or None

A box is a short text famstack's AI writes about what a page shows, for now
the diary month's opening paragraph. `write_due` runs in the curator's quiet
periods and never when a page opens. It goes through the kinds' boxes. For
each one whose entries moved it asks the AI, as one conversation (`turns`).

New entries are one more turn, and new instructions start the conversation
again. A changed or removed entry drops the box (text and conversation),
because the words of what was deleted must not stay. The next writing makes
it again. The text and the day it was written are kept in the `BoxStore`,
outside the family's memory.

The entries are the ones the whole family may read (`kinds.diary_entries`).
A text therefore never quotes what one person keeps to themselves, and
`kept` counts no such entry as newer. A month with fewer entries than the
kind's `least` has no box, and a kept one is dropped. A release up to 0.5
may have written a paragraph for the month from the same entries. The month
takes that paragraph over without a call.

The AI failing is no error. The kept text stays as it was and the next quiet
period tries again. The package knows no page, no HTTP and no kind. A new
`BoxKind` with its own instructions file is the whole change for a new sort
of box.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from loguru import logger
from stack import clock
from stack.ai.language import LANGUAGES, language_code
from stack.people.names import known_names

from ..bot import call_costs
from ..bot.diary.entries import Entry
from ..bot.diary.pages import month_digest
from ..graph import Graph
from .kinds import DIARY_MONTH, BoxKind
from .store import BoxStore, wiki_paragraph
from .turns import (Append, Fresh, Kept, appended_messages, fingerprint, fresh_messages,
                    plan, prose)

__all__ = ["BoxKind", "BoxStore", "DIARY_MONTH", "Shown", "forget_stale", "kept", "kept_of",
           "write_due"]

# A text of a few sentences; the cap stops a model that loops.
_MAX_TOKENS = 600
_TIMEOUT_S = 180.0
# The AI role that writes texts for people.
_ROLE = "writer"


@dataclass(frozen=True)
class Shown:
    """A box as a page shows it: the text, the day it was written and `newer`, how many
    entries the whole family may read are not in the conversation the text came from."""

    text: str
    written: str
    newer: int


def kept(kind: BoxKind, key: str, graph: Graph, store: BoxStore) -> Shown | None:
    """The box `key` of `kind` as `kept_of` answers it, reading the entries from `graph`."""
    return kept_of(kind, key, kind.group(graph).get(key, []), store)


def kept_of(kind: BoxKind, key: str, entries: list[Entry], store: BoxStore) -> Shown | None:
    """The box `key` of `kind`, or None when there is none to show.

    `entries` are the ones of the box the whole family may read, which the
    caller has read already. None: no text kept, or fewer entries than the
    kind's `least` now.
    """
    box = store.get(kind.name, key)
    if box is None or not box.text or len(entries) < kind.least:
        return None
    seen = set(box.entries)
    return Shown(box.text, box.written, sum(1 for e in entries if fingerprint(e) not in seen))


async def write_due(kinds: list[BoxKind], graph: Graph, model, store: BoxStore,
                    still_quiet: Callable[[], Awaitable[bool]]) -> int:
    """Write every box of `kinds` whose entries moved, one at a time, and return how many it wrote.

    First it forgets every kept box whose entries changed or went away
    (`forget_stale`), with or without an AI. `model` is the AI client
    (`converse`), or None without an AI. It stops after the current box when
    `await still_quiet()` says the memory is not quiet any more. The store is saved
    after the forgetting and after each written box, and only when a box changed.
    """
    forget_stale(kinds, graph, store)
    store.save()
    if model is None:
        return 0
    written = 0
    for kind in kinds:
        instructions = kind.instructions.read_text(encoding="utf-8")
        for key, entries in sorted(kind.group(graph).items()):
            if len(entries) < kind.least:
                continue
            if not await still_quiet():
                return written
            if await _write(kind, key, entries, instructions, model, store):
                store.save()
                written += 1
    return written


def forget_stale(kinds: list[BoxKind], graph: Graph, store: BoxStore) -> int:
    """Remove each kept box that no longer matches its entries, and return how many.

    A box goes when its month has fewer entries than the kind's `least`, or
    when an entry in its conversation was edited or deleted: its words are
    in the text and in the conversation, and the writer would only start
    the conversation again at the next writing, which a month below `least`
    never gets. Entries recorded since do not drop a box: `kept` counts them
    as newer. The store is not saved.
    """
    forgotten = 0
    for kind in kinds:
        groups = kind.group(graph)
        for key in store.keys(kind.name):
            box = store.get(kind.name, key)
            entries = groups.get(key, [])
            now = {fingerprint(e) for e in entries}
            if box is None or len(entries) < kind.least or not set(box.entries) <= now:
                store.remove(kind.name, key)
                forgotten += 1
    return forgotten


async def _write(kind: BoxKind, key: str, entries: list, instructions: str, model,
                 store: BoxStore) -> bool:
    """One box: nothing when it is current, else the conversation's next step. True when it wrote."""
    box = store.get(kind.name, key)
    digest = _digest(instructions)
    step = plan(box, entries, digest)
    if not isinstance(step, (Fresh, Append)):
        return False
    system = _system(instructions, key)
    if not isinstance(step, Append) or box is None:
        taken = _taken_over(kind, key, entries, system, digest, store)
        if taken is not None:
            store.put(kind.name, key, taken)
            return True
        messages = fresh_messages(system, entries)
    else:
        messages = appended_messages(box.messages, box.text, step.new)
    try:
        answer = await model.converse(_ROLE, messages, temperature=0, max_tokens=_MAX_TOKENS,
                                      timeout=_TIMEOUT_S,
                                      on_cost=call_costs.recorder(f"aibox-{kind.name}", key))
    except Exception as e:
        logger.warning("[aibox] could not write {} {}: {}", kind.name, key, e)
        return False
    text = prose(answer)
    if not text:
        logger.warning("[aibox] discarded a reply that is not prose for {} {}", kind.name, key)
        return False
    store.put(kind.name, key, Kept(text, clock.today().isoformat(), [fingerprint(e) for e in entries],
                                   digest, messages))
    return True


def _taken_over(kind: BoxKind, key: str, entries: list, system: str, digest: str,
                store: BoxStore) -> Kept | None:
    """The box made from an older release's paragraph for `key`, when the month is the one it was
    written from."""
    if store.summaries is None or store.get(kind.name, key) is not None:
        return None
    text, written = wiki_paragraph(store.summaries, key, month_digest(entries))
    if not text:
        return None
    return Kept(text, written, [fingerprint(e) for e in entries], digest,
                fresh_messages(system, entries))


def _digest(instructions: str) -> str:
    return hashlib.sha256(instructions.encode("utf-8")).hexdigest()


def _system(instructions: str, key: str) -> str:
    """The instructions with the box's key, the family's names and its language filled in."""
    language = LANGUAGES.get(language_code(os.environ.get("LANGUAGE") or ""),
                             "the language the entries are written in")
    return instructions.format(key=key, language=language, people=", ".join(known_names()) or "unknown")
