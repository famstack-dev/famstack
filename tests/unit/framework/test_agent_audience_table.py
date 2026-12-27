"""One table says how every memory and docs command of the agent reads.

The agent's command table (`stack.agent.commands`) says what the agent may
run. The host API asks it. `stack.agent_audience` says how each memory and
docs command reads: for the room's people (`AUDIENCE_COMMANDS`), or nothing
private (`NO_PRIVATE_READS`). The API refuses a memory or docs command in
neither list, because it would run in the admin's view. That view reads
every person's own notes.

These tests keep the two lists one table. An allowed memory or docs command
that the audience table does not name fails here before it reaches a room.
"""

from __future__ import annotations

from stack.agent_audience import AUDIENCE_COMMANDS, NO_PRIVATE_READS
from stack.agent.commands import BUILT_IN

# The words of the agent's built-in commands, as the API matches them.
DOMAIN_ALLOW = [list(words) for words, _usage in BUILT_IN]


def test_every_allowed_memory_or_docs_command_is_in_the_table():
    """Given the API's allowlist, then its memory and docs commands are
    exactly the commands the table names: a new one that reads around the
    room's people fails here, and so does a table entry nothing allows."""
    allowed = sorted(entry for entry in DOMAIN_ALLOW if entry[0] in ("memory", "docs"))

    assert allowed == sorted(AUDIENCE_COMMANDS + NO_PRIVATE_READS)
