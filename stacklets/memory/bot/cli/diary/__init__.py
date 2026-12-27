"""stack memory diary: compile the memories room into the family diary.

The memories room of a family holds months of voice memos to their kids.
This command reads them back. It walks the room's whole history, decodes
every recording and works out when each one actually happened. It files one
card per entry in the family's memory.

It is a batch, not a listener. The room is the source of truth and it only
grows. Running the command again compiles the same history into the same
cards rather than appending to something stateful. It is therefore safe to
run again after a bad model day. The expensive half is cached rather than
repeated. Transcripts live in `TRANSCRIPT_DIR`, keyed by event id, shared
with the bots.

    stack memory diary                      compile
    stack memory diary --dry-run            name the cards it would write, write
                                            nothing
    stack memory diary letters              a different room
    stack memory diary --group-window 1     see below
    stack memory diary --force              re-read everything from scratch
    stack memory diary --rebuild            write every card again under the
                                            current prompts (a compile
                                            otherwise writes a card again
                                            only when its entry changed)
    stack memory diary --retranscribe       decode all recordings again
                                            (after a whisper config or
                                            vocabulary change)
    stack memory diary --preview 3          the 3 newest entries' cards, as
                                            they are on file and as
                                            --rebuild makes them now, as
                                            JSON (the host renders it);
                                            writes nothing but the reading
                                            caches
    stack memory diary --since-filed        only the messages after the
                                            newest entry on file: the
                                            archivist's run on a "--";
                                            removes no card
    stack memory diary --limit 20           only the newest 20 messages,
                                            always a dry run: writes no
                                            card, removes none

WHY THE GROUP WINDOW IS A SETTING

What a person sends in one go is one entry, and a pause of 5 minutes (or a
message "--") starts the next (`stack.message_groups`). In a real room
separate moments are hours apart. A *replayed* test corpus compresses those
hours to seconds. It needs a window of about a second, or every run of one
sender becomes one entry. The caller can therefore pick, in seconds.

ENTRIES ALREADY ON FILE

A message on a card keeps that card's grouping, whatever rule made the card.
This holds on every compile and on `--rebuild`. No new message joins it,
except a reply in its threads. Only messages on no card are grouped by the
rule above.

AN OPEN GROUP WAITS

A group that may still take messages when the compile runs gets no card and
no notice. Its last message is less than the window old, and no "--" ended
it. A later run files it whole. `STACK_NOW` sets the moment for a test
(`stack.clock`).

A dry run writes no card but still writes the transcript and reading
caches, and still keeps the originals it reads. None of those are output:
discarding them would make a dry run as expensive as the compile that
follows.

Runs inside `stack-core-bot-runner`: it has the whisper client, the LLM
client, and the Matrix admin credentials. The host-side wrapper is a thin
docker-exec.

One module per step, in the order a compile runs them:

    options          the command line
    room             the room through the admin API, its files kept
                     (with `--since-filed`, back to the newest entry on file)
    transcribe       each recording's words, decoded once
    reading          the model's reading of each message (the day it names)
    household_files  the family's names, topics and language, from its files
    entry_reading    the model's reading of an entry for its card
    cards            each entry's card, read only where it needs it
    store            the cards in the memory, through the curator
    preview          `--preview n`
    report           the JSON report the archivist posts from
    correction       a family member's correction (`diary correct`)
    compile          `run`, the steps above in order
    progress         the progress lines on stderr

The pure half (grouping, dating, the card format) is
the package `bot/diary/`.
"""

from __future__ import annotations

from .compile import run
from .correction import correct

__all__ = ["HELP", "correct", "run"]

HELP = "Compile the memories room into the family diary"
