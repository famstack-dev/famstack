"""The family diary: the memories room turned into dated entries and cards.

In the memories room a family records its days: voice memos to a child, a
photo with a caption, a recorded dinner-table conversation. The room has no
order a program could rely on. Recordings arrive days after they were made,
and one memo gets split across two files. A caption shows up ninety seconds
behind its picture. Often only a sentence spoken inside the audio says when
something happened.

This package is the part of the compiler that does no I/O. Given the room's
events and a reading of each message, it works out what happened and when.
It makes a card of that. Every I/O concern (paginating Synapse, downloading
audio, calling whisper, calling the model, writing the memory) lives in the
command, `bot/cli/diary/`. That split lets the hard parts (which messages
form one entry, which date wins) be tested without a rig.

    events --resolve--> messages --group_room--> message groups
           --compile_entries--> entries --to_card--> cards (the source)
           --to_entry--> entries, as the diary page shows them

One module per step, imported by its name (`from .diary.card import Card`):

    texts       the words a family reads, in the household language
    household   the names this family uses, for whisper and for a card
    messages    `resolve`: the room's events as messages
    grouping    `group_room`: the message groups, one entry each
    dating      `date_for`: the day of an entry and how it was found
    entries     `compile_entries`: one entry per group; `verify_moments`
    extraction  what a model read out of an entry
    card        an entry as a card and its sidecar, and back
    plan        which files a compile writes
    pages       what a page shows of an entry, and the months' names

The diary quotes, it does not invent. Words shown as someone's own (a
quote, a transcript) come from the recording unchanged. Narrative text
(summaries, chronicle paragraphs) is permitted and renders as narrative,
never as quotation. Every entry links to its source events, and the
audio stays the archival original. The classification step returns a
small record of facts rather than prose for the same reason: generated
text must never blend into quoted text.

The package holds no code. Each module is imported by its own name, because
there must be one way to reach every name.
"""
