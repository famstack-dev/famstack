"""stack memory diary: compile the memories room into the family diary.

The memories room is where a family records things for its future self.
Examples are voice notes to a child or a photo with a caption. The command reads the whole room back and files one card
per entry in the memory vault. It publishes the diary pages in the wiki
from those cards, in the words it was recorded in.

    stack memory diary                   compile and publish
    stack memory diary --dry-run         print the pages, write nothing
    stack memory diary letters           read a different room
    stack memory diary --group-window 1  a pause of 1 s starts a new entry
    stack memory diary --force           read it all again from scratch
    stack memory diary --preview 3       the 3 newest entries' cards, as they
                                         are and as the current prompts
                                         make them; writes nothing
    stack memory diary --rebuild         write every card again under the
                                         current prompts
    stack memory diary --since-filed     only the messages after the newest
                                         entry on file; removes no card
    stack memory diary --limit 20        only the newest 20 messages; always
                                         a dry run, it writes and removes
                                         no card and publishes no page

WHEN IT RUNS
    The curator compiles the diary on its nightly sweep. New recordings
    therefore reach the wiki overnight without anyone asking. Running it
    by hand does the same thing sooner. A "--" in the memories room makes
    the archivist run it with `--since-filed`. That run reads only the
    messages after the newest entry on file, and files the entries they
    complete. The nightly pass still reads the whole room.

    Every other run is a full pass over the room, not an append. A reply
    to a memo from March can arrive in September. An edit can land on a
    year-old note. A compiler that walked forward from where it last
    stopped would never attach either. The pass stays cheap because the
    cost of each recording and each reading is kept against its message.
    A nightly pass pays only for what is new.

WHAT MAKES ONE ENTRY
    What a person sends in one go is one entry: photos and a few lines
    sent within minutes of each other. A pause of 5 minutes, or a message
    "--", starts the next one. A reply in an entry's thread adds to it,
    at any time. Two people writing at the same time make one entry each.
    A message that names another day than the entry's starts a new one.
    An entry on a card keeps its messages.

WHEN IT HAPPENED
    Matrix stamps an event with the time the server received it, never
    the time it was recorded. The compiler therefore prefers a day the
    entry's words name ("today is the sixteenth", "on Halloween"). Then
    it takes the day its photos were taken. It falls back to the day the
    entry was sent.

    One case it cannot date: a phone that was offline sends its queue at
    once, and its voice messages arrive faster than they last. Such a
    message that names no day is filed under the day it arrived. The page
    marks it as unrecovered.

    The habit that prevents that case costs nothing: say the date at the
    start of the recording.

CARDS ARE THE RECORD
    Each entry becomes a card under `family/diary/entries/` in the
    memory vault. The card holds the words as they were recorded and the
    files. It also holds a title, summary, facts, people and topics that a
    model read out of the entry. The diary pages are compiled from the
    cards alone. A correction made on a card (in Forgejo or Obsidian)
    therefore shows on the pages. A card someone edited is written again
    with its recorded changes applied (ADR-027).

    The model never rewrites a card on its own. A compile writes a card
    for a new entry. It writes a card again only when its entry changed:
    a message joined it, its words were edited, or a reply came. New
    prompts after an update, a new topic or a new person change no entry,
    so they change no card. Each card records the prompts it was made
    under (`prompt_template`). A compile says how many were made under
    older ones. `--rebuild` writes those again under the current prompts.
    `--preview` shows what that does to the newest first.

    The words themselves are never rewritten. Transcription and reading
    both run on the AI stacklet configured for this household.

PREVIEW BEFORE A REBUILD
    `--preview N` reads the N newest entries under the current prompts.
    It skips the archivist's posts. It shows each entry's card as it is
    in the memory and as `--rebuild` would write it. The card shows its
    title, description, people, topics, summary, facts, quotes and words.
    The preview marks what changed with - and +. It also says whether the
    next compile writes the card.

    The preview asks the model once for each entry not read under the
    current prompts yet. It writes no card, no commit and no page. It
    keeps the readings it paid for. The rebuild that follows therefore
    does not pay for them again. With `--json`, it prints both cards of
    each entry.

Runs inside `stack-core-bot-runner`. That container has the whisper
client, the LLM client and the brain working copy. The command is a thin
docker-exec, the same shape as `stack memory wiki`.
"""

HELP = "Compile the memories room into the family diary"

import sys

from ._common import dispatch, dispatch_report


def run(args, stacklet, config):
    argv = sys.argv[3:]
    if "--preview" not in argv:
        return dispatch("diary", *argv)
    report = dispatch_report("diary", *argv)
    if "error" not in report:
        print(render_preview(report))
    return report


# ── The preview, for people ───────────────────────────────────────────

# The parts of a card a person reads, in the order the card shows them.
_FIELDS = ("date", "title", "description", "people", "topics", "summary",
           "facts", "quotes", "replies", "words")
_STATES = {
    "new": "new, no card on file yet",
    "changed": "changed",
    "unchanged": "unchanged",
}
# What the next compile does with a card that a rebuild changes.
_NEXT_COMPILE = {
    "writes": "the next compile writes it",
    "keeps": "the compile keeps the card on file until --rebuild",
}
# An unchanged recording can run to pages; one line of it names it.
_WORDS_SHOWN = 100


def render_preview(report: dict) -> str:
    """The preview's report as text: per entry, each field of the card on
    file and of the card the compile makes, `-` and `+` where they differ."""
    entries = report.get("entries") or []
    lines = [f"The {len(entries)} newest diary entries, read with the current "
             "prompts. Nothing was written."]
    for entry in entries:
        before, after = entry.get("before"), entry["after"]
        state = _STATES.get(entry["state"]) or str(entry["state"])
        if entry["state"] in ("new", "changed"):
            state += "; " + _NEXT_COMPILE.get(entry.get("next_compile", ""), "")
        lines += ["", f"{after['date']}  {after['title']}  ({state})", f"  {entry['path']}"]
        for field in _FIELDS:
            lines += _field(field, before.get(field) if before else None, after.get(field))
    return "\n".join(lines)


def _field(name: str, old, new) -> list[str]:
    """One field: its value once when it stayed, the old and the new when not."""
    old_lines, new_lines = _as_lines(old), _as_lines(new)
    if old is not None and old_lines == new_lines:
        if name == "words" and old_lines:
            shown = " ".join(old_lines)
            old_lines = [shown if len(shown) <= _WORDS_SHOWN else shown[:_WORDS_SHOWN] + "..."]
        marked = [f"  {ln}" for ln in old_lines]
    else:
        marked = [f"- {ln}" for ln in old_lines] + [f"+ {ln}" for ln in new_lines]
    label = f"  {name:<12}"
    return [(label if i == 0 else " " * len(label)) + ln for i, ln in enumerate(marked)]


def _as_lines(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v) for v in value]
    return [ln for ln in str(value).splitlines() if ln.strip()]
