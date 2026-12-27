"""Prepare the agent's start: its command list and its AI server.

First the command list. It names every command the agent is offered
(`stack.agent.commands`), with usage, help and documentation. It goes
next to the account's login state, where the agent's program reads it
(`bot/main.py`). The command table goes next to it: what the granted
stacklets' own `cli/status.toml` says about their commands. A broken table
gets a warning, and an `[agent] allow` entry that names no stacklet command
gets one too. The list goes first because the AI checks below may
return early, and it must not depend on whether the AI server answers.

The agent talks to whatever `[ai] openai_url` points at: the local AI
stacklet, another machine on the network, or a hosted provider. The local
stacklet is not a requirement, but an address is. Without one the
container would start and fail every message.

An address that does not answer is only a warning. The server may still
be booting, or be a machine that sleeps. Neither should keep the agent
down once it comes back.
"""

from pathlib import Path

from stack.agent.commands import judge_allow, write_command_list
from stack.ai.probe import probe
from stack.prompt import warn


def _host_url(docker_url: str) -> str:
    """The env holds the address as containers see it. This hook runs on
    the host, where the framework's localhost rewrite has to be undone."""
    return docker_url.replace("://host.docker.internal", "://localhost")


def _has_model(model: str, available: list[str]) -> bool:
    """Servers list ids with or without the org prefix, so compare the
    short name either way, as `stack ai models` does."""
    short = model.rsplit("/", 1)[-1]
    return any(short in m or m in short for m in available)


def _write_command_list(ctx):
    data = Path(ctx.env["AGENT_DATA_DIR"])
    # The agent reads it in the account's login folder.
    for warning in write_command_list(ctx.stack, data / "bot" / "allowed-commands.json"):
        warn(warning)
    for entry in judge_allow(ctx.stack)[1]:
        warn(f"[agent] allow: '{entry}' names no stacklet command, so the "
             "agent cannot run it. Entries are '<stacklet>' or "
             "'<stacklet> <command>', as listed by './stack <stacklet>'.")


def run(ctx):
    _write_command_list(ctx)

    url = ctx.env.get("AGENT_OPENAI_URL", "")
    if not url:
        raise RuntimeError(
            "No AI server configured in stack.toml [ai] openai_url. "
            "Install the local engine with './stack up ai', or use one "
            "elsewhere with './stack ai switch <url>'."
        )

    url = _host_url(url)
    result = probe(url, ctx.env.get("AGENT_OPENAI_KEY", ""))
    if not result.reachable:
        warn(f"AI server at {url} is not answering. "
             "The agent starts anyway and replies once it is back.")
        return

    model = ctx.env.get("AGENT_MODEL", "")
    if model and result.models and not _has_model(model, result.models):
        warn(f"The AI server at {url} does not list the model {model}. "
             f"Pick one it has with './stack ai switch {url} --model <id>'.")
