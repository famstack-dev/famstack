"""What the agent may never do through the host API, whatever its line says.

The API runs on the Mac, and a model that reads email and web pages writes
the agent's lines. The agent's command table (`stack.agent.commands`) holds
no command that changes the stack. A line that names a path on the host is
refused before anything runs.

What the admin's `[agent] allow` adds is in `test_agent_allow.py`. What each
room may read is in `test_agent_reads_for_the_room.py`.
"""

from __future__ import annotations

import pytest

from stack.agent.commands import BUILT_IN
from stack.stacklet_code import load
from tests.unit.stacklets.host_api_on_a_memory import REPO_ROOT

# The words of the agent's built-in commands, as the API matches them.
DOMAIN_ALLOW = [list(words) for words, _usage in BUILT_IN]
MEMORY_DIR = REPO_ROOT / "stacklets" / "memory"


def test_the_allowlist_stays_read_only():
    """The agent must never reach a command that changes the stack.

    DOMAIN_ALLOW is a security boundary, not a convenience list. Adding
    a memory read to it is fine. Adding memory sync or a lifecycle verb
    would hand an LLM write access to the instance.
    """
    forbidden = {"up", "down", "restart", "destroy", "setup", "sync",
                 "pull", "wiki", "ontology"}
    for path in DOMAIN_ALLOW:
        assert not forbidden & set(path), f"{path} reaches a mutating command"


def test_the_agent_cannot_add_a_person():
    """Who the family is stays the family's to declare, not the model's to decide."""
    args = ["memory", "person", "add", "Maggie Simpson", "--as", "marge"]
    assert not any(args[:len(p)] == p for p in DOMAIN_ALLOW)


@pytest.mark.parametrize("line", [
    "memory search tent --vault /Users",
    "memory search tent --vault=/Users",
    "memory person show homer --vault /tmp",
    "memory capture --file /etc/hosts --by homer",
    "memory capture --file=~/.ssh/id_ed25519 --by homer",
    # The lines below run for real if the check regresses. Their paths do no
    # harm then, because the checkout may have secrets.
    "memory write family/notes.md --from /etc/hosts --by homer",
    "memory write family/notes.md --fr=/etc/hosts --by homer",
    "memory search tent --vau /no/such/dir",
    "photos import --source /no/such/dir",
    "messages upload family /etc/hosts",
])
def test_the_agent_cannot_point_a_command_at_a_path_on_the_host(api, line):
    """An option that names a path would let the model read any file on the Mac.

    The line is refused before anything runs, with a status the agent can
    tell from an answer. The refusal names the path, because the allowlist
    also says "not allowed" for a command nobody allowed.
    """
    reply = api.handle_plaintext(line)
    assert "a path on the host" in reply
    assert reply.rstrip().endswith(f"{api.EXIT_MARKER} 126")


def test_every_spelling_the_parser_reads_as_the_vault_is_refused(api):
    """argparse accepts any unambiguous prefix of a long option.

    `--vau` is `--vault` to the parser of `memory search`. The real parser
    says which spellings it reads as the vault. The API refuses each one.
    """
    # Afresh, as `./stack memory search` loads it (`stack.stacklet_code`).
    parser = load(MEMORY_DIR, MEMORY_DIR / "cli" / "search.py")._parser()
    read_as_vault = []
    for n in range(3, len("--vault") + 1):
        for arg in (["--vault"[:n], "/no/such/dir"], [f"{'--vault'[:n]}=/no/such/dir"]):
            try:
                if parser.parse_args(["tent", *arg]).vault == "/no/such/dir":
                    read_as_vault.append(arg)
            except SystemExit:
                pass
    assert read_as_vault, "the parser no longer takes --vault at all"
    for arg in read_as_vault:
        reply = api.handle_plaintext(" ".join(["memory", "search", "tent", *arg]))
        assert "a path on the host" in reply, f"{arg} reached the CLI"


def test_an_option_is_refused_only_where_it_names_a_path(api):
    """`--from` is a file on the host to `memory write` and an album to
    `photos album`. Refusing it everywhere would take moving photos between
    albums away from an admin who allowed the agent to do that."""
    reply = api.handle_plaintext("photos album move --from Summer --to Beach")
    assert "a path on the host" not in reply


def test_the_agent_can_speak_aloud_without_being_allowed_it():
    """Saying something aloud is one of the agent's own abilities, like a
    lookup: it works on an instance whose stack.toml allows nothing."""
    args = ["ai", "say", "Dinner is ready"]
    assert any(args[:len(p)] == p for p in DOMAIN_ALLOW)


@pytest.mark.parametrize("command", ["switch", "download", "models"])
def test_speaking_does_not_open_the_rest_of_the_ai_stacklet(command):
    """`ai switch` rewrites the AI setup and `ai download` fills the disk.
    Speaking must not hand the model either."""
    args = ["ai", command]
    assert not any(args[:len(p)] == p for p in DOMAIN_ALLOW)
