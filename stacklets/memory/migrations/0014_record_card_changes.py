"""Move the changes people made to notes and diary cards into their records.

ADR-026. A note's hand edits lived only in its git history, and a diary
card a person changed was frozen by its `digest:` line. A card's record now
holds its changes, and a rebuild applies them after the model.

This migration appends to each note's sidecar one change for each past
hand edit, with its commit's sha, and one change with no operations that
names the replies that corrected the note before the update. A later
correction then does not read them for fields again. It gives each diary
card a person changed one change with its current fields, and takes the
`digest:` line off every diary card. Every change has `via: migration`.
A second run changes nothing.

It makes one commit by the memory bot, through the curator. Each file is
written on the version the migration read. An edit made meanwhile makes
the curator refuse the commit and write nothing. The next `stack up
memory` reads again. Undo: revert the commit in family/memory.

Debt (arch-check R1): runs on the host and imports the memory's domain, as
every memory migration does. Trigger: the migrations run in the curator's
container. Then the imports are local ones.
"""

from __future__ import annotations

from ..lib import memory_for_migration
from ..record_changes import record_changes


def run(ctx):
    memory, vault = memory_for_migration(ctx)
    found, commit = record_changes(memory, vault, trailer=ctx.trailer)
    for line in found.left:
        ctx.step(f"Memory: {line}; left as it is")
    for line in found.report:
        ctx.step(f"Memory: {line}")
    if found.report:
        ctx.step(f"Memory: recorded the changes of {len(found.report)} card(s)")
    return commit
