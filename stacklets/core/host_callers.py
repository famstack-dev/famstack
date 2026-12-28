"""Who may ask the host API what, by the caller's token.

The one place that knows about tokens. The host API (`famstack-api.py`) has
two surfaces, and each opens to the tokens of its callers. The tokens are
read from the instance's secret store on every request, because `stack up`
can make one while the API runs.

| Caller | Secret | Opens |
|---|---|---|
| core's tools server, and the installer | core's `STACK_API_TOKEN` | the JSON surface |
| core's bot runner | core's `BOT_RUNNER_API_TOKEN` | `json_commands.RUNNER_COMMANDS` of it |
| the agent | the agent's `STACK_API_TOKEN` | the plaintext surface |

    admit("token <the agent's> memory find tent", instance)
    # (AGENT, "memory find tent"), or None for a wrong token
"""

from __future__ import annotations

import hmac
import json
import sys
from pathlib import Path
from typing import Any

from stack.secrets import TomlSecretStore

__all__ = ["AGENT", "JSON", "PLAINTEXT", "RUNNER", "TOKEN_REFUSAL", "TOOLS", "admit", "agents_secret"]

TOKEN_WORD = "token"
JSON, PLAINTEXT = "JSON", "plaintext"
TOOLS, RUNNER, AGENT = "core's tools", "the bot runner", "the agent"
# The JSON surface starts, stops and configures stacklets and gives out
# passwords. Therefore only core's tools open all of it. The bot runner runs
# the bots of extensions too. Its token opens a few commands
# (`json_commands.runner_refusal`). The login that a start prints is not in
# its answer (`json_commands.runner_answer`). The agent is an LLM: its token
# opens only the plaintext surface, whose allowlist still applies.
SURFACE_CALLERS = {JSON: {TOOLS: ("core", "STACK_API_TOKEN"), RUNNER: ("core", "BOT_RUNNER_API_TOKEN")},
                   PLAINTEXT: {AGENT: ("agent", "STACK_API_TOKEN")}}
TOKEN_REFUSAL = "the host API answers only a caller that sends its own token"


def admit(data: str, instance: Path) -> tuple[str, Any] | None:
    """The caller and the request without its token.

    None when the token opens nothing on the request's surface. The log then
    has a line. The caller follows only from the token that matched.

    The format decides the surface once, here. A JSON object carries the
    token in its field `token`. A plaintext line starts with `token <value> `
    before the command. No reply and no log line can repeat the token,
    because what comes back no longer holds it. The comparison takes constant
    time, and a token the secret store does not have matches nothing.
    `instance` is the folder whose secret store has the tokens.

        admit('{"cmd": "list", "token": "<core\'s>"}', instance)    (TOOLS, {"cmd": "list"})
        admit("token <the agent's> memory find tent", instance)     (AGENT, "memory find tent")
        admit('{"cmd": "list"}', instance)                           None
        admit("token <core's> memory find tent", instance)          None
    """
    if data.startswith("{"):
        surface, request = JSON, _json_object(data)
        token = request.pop("token", None) if request is not None else None
    else:
        word, token, request = (data.split(None, 2) + ["", ""])[:3]
        surface, token = PLAINTEXT, token if word == TOKEN_WORD else None
    caller = next((c for c, secret in SURFACE_CALLERS[surface].items()
                   if _matches(token, *secret, instance)), None)
    if request is not None and caller:
        return caller, request
    # The log is a file on the Mac: it names the refusal, never a token.
    print(f"host API: refused a {surface} request without its caller's token",
          file=sys.stderr, flush=True)
    return None


def agents_secret(name: str, instance: Path) -> str:
    """The agent stacklet's secret `name`, "" before `stack up agent` made it."""
    value = _secret("agent", name, instance)
    return value if isinstance(value, str) else ""


def _json_object(data: str) -> dict | None:
    """`data` parsed, when it is a JSON object; None when it is not."""
    try:
        request = json.loads(data)
    except json.JSONDecodeError:
        return None
    return request if isinstance(request, dict) else None


def _matches(token: object, stacklet: str, name: str, instance: Path) -> bool:
    """Whether `token` is `stacklet`'s secret `name`, compared in constant
    time. A secret that is missing or empty matches nothing."""
    expected = _secret(stacklet, name, instance)
    return (isinstance(token, str) and isinstance(expected, str) and bool(expected)
            and hmac.compare_digest(token.encode(), expected.encode()))


def _secret(stacklet: str, name: str, instance: Path) -> object:
    """`stacklet`'s secret `name` as the secret store holds it now, or None."""
    return TomlSecretStore(instance / ".stack" / "secrets.toml").all().get(f"{stacklet}__{name}")
