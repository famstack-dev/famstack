"""The commands of the host API's JSON surface: their list, and who may send which.

    json_commands.ALLOWED                 # {"status", "list", ..., "discover"}
    json_commands.DISCOVERY               # what `{"cmd": "discover"}` answers
    json_commands.runner_refusal({"cmd": "passwords"})
    # "the bot runner's token does not open 'passwords'"
    json_commands.runner_answer({"cmd": "up"}, {"ok": True, "output": "Login ..."})
    # {"ok": True}
    json_commands.search_tokens(stack)
    # {"PAPERLESS_TOKEN": "...", "IMMICH_API_KEY": "..."}

`famstack-api.py` takes a JSON request only when its command is in
`ALLOWED`, and runs it. The set comes from `DISCOVERY`, because a caller
must find every command there that the API takes.

Core's token opens all of them. The bot runner's token opens only
`RUNNER_COMMANDS`, because the runner also runs the bots of extensions. For
the same reason it does not get the text that a start prints for the terminal.
"""

from __future__ import annotations

import re

DISCOVERY = {
    "version": "0.2.1",
    "commands": {
        "status":   {"needs_stacklet": False, "description": "Server status overview"},
        "list":     {"needs_stacklet": False, "description": "List all stacklets and their state"},
        "config":   {"needs_stacklet": False, "description": "Show stack.toml configuration"},
        "up":       {"needs_stacklet": True,  "description": "Start a stacklet",
                     "options": ["stream", "surface"]},
        "down":     {"needs_stacklet": True,  "description": "Stop a stacklet"},
        "restart":  {"needs_stacklet": True,  "description": "Restart a stacklet"},
        "env":      {"needs_stacklet": True,  "description": "Render environment variables"},
        "logs":     {"needs_stacklet": True,  "description": "Get container logs", "options": ["tail", "grep"]},
        "family":   {"needs_stacklet": False, "description": "Show the family, or set it",
                     "options": ["action", "family"]},
        "chat_users": {"needs_stacklet": False,
                       "description": "Who has a chat account, and who has signed in"},
        "firewall": {"needs_stacklet": False,
                     "description": "Whether the Mac's firewall keeps phones away "
                                    "from the chat"},
        "configure": {"needs_stacklet": True, "options": ["answers"],
                      "description": "A stacklet's next setup form, or ready once the "
                                     "answers are applied"},
        "ai_recommended": {"needs_stacklet": False,
                           "description": "The settings recommended for this Mac, "
                                          "and the AI server the stack uses"},
        "ai_answer": {"needs_stacklet": False,
                      "description": "What the AI last answered the stack's one "
                                     "short question"},
        "ai_check": {"needs_stacklet": False,
                     "description": "Ask the AI one short question again, as "
                                    "'stack ai check' does, and keep the answer"},
        "ai_switch": {"needs_stacklet": False, "options": ["address", "key", "model"],
                      "description": "Use an AI server the stack does not manage, as "
                                     "'stack ai switch' does"},
        "ai_managed": {"needs_stacklet": False,
                       "description": "Use the engine the stack manages: write [ai] "
                                      "for it and start nothing, as 'stack ai switch "
                                      "managed --no-start' does"},
        "ai_welcome": {"needs_stacklet": False,
                       "description": "The AI's welcome, as text and MP3 audio"},
        "ai_intro": {"needs_stacklet": False,
                     "description": "The AI's introduction in its own words, as text "
                                    "and MP3 audio"},
        "ai_key": {"needs_stacklet": False,
                   "description": "Whether the key of the AI the stack manages is "
                                  "still the placeholder"},
        "devices": {"needs_stacklet": False,
                    "description": "The devices paired with the home address"},
        "devices_set": {"needs_stacklet": False,
                        "options": ["action", "person", "name", "key_hash", "id"],
                        "description": "Add, remove or mark as seen one paired device"},
        "devices_allow": {"needs_stacklet": False, "options": ["code", "as", "shared"],
                          "description": "Allow a browser that waits to join, as "
                                         "'stack devices allow' does"},
        "devices_dismiss": {"needs_stacklet": False, "options": ["code"],
                            "description": "End the request of a browser that waits "
                                           "to join, as 'stack devices dismiss' does"},
        "join_notice": {"needs_stacklet": False,
                        "options": ["kind", "browser", "system", "code", "since",
                                    "device", "by"],
                        "description": "Tell the Server room of a new device: a "
                                       "browser that waits, or one that was added"},
        "ai_new_key": {"needs_stacklet": False,
                       "description": "A new key for the AI the stack manages; the "
                                      "stacklets that use it restart on their own"},
        "search_tokens": {"needs_stacklet": False,
                                  "description": "The tokens core's tools server searches "
                                                 "documents and photos with"},
                "passwords": {"needs_stacklet": False, "options": ["people"],
                      "description": "The stored password of each family member "
                                     "named, for the pages that may show it"},
    },
}

ALLOWED = {*DISCOVERY["commands"], "discover"}

# A stacklet id as the field `stacklet` must hold it. Anything else is
# refused, also a list such as `photos,core`: one stacklet per request.
STACKLET_ID = re.compile(r"[a-z0-9_]+")

# What the stacker bot sends for the Server room (`bot/stacker.py`), and
# nothing else. It asks for the `list` before an `up`, because some first
# starts need a person at the Mac.
RUNNER_COMMANDS = ("status", "config", "list", "up", "down", "restart",
                   "devices_allow", "devices_dismiss")

# The commands whose text is for the terminal: a start ends with the admin's
# login and password. The bot runner gets only these fields of their answer.
RUNS = ("up", "down", "restart")
RUN_FIELDS = ("ok", "error", "running", "hints")


# ── Refusals, and the bot runner's answer ────────────────────────────────

def runner_refusal(request: dict) -> str | None:
    """Why the bot runner's token does not open `request`, or None.

    Covers a request for one answer and one for a stream, because both name
    their command in `cmd`."""
    cmd = request.get("cmd", "")
    return None if cmd in RUNNER_COMMANDS else f"the bot runner's token does not open '{cmd}'"


def runner_answer(request: dict, answer: dict) -> dict:
    """What the bot runner gets of the `answer` to its `request`.

    SAFETY: `RUN_FIELDS` names what passes. A new field of a run's answer
    stays on the Mac until it is added there."""
    if request.get("cmd") not in RUNS:
        return answer
    return {field: answer[field] for field in RUN_FIELDS if field in answer}


def stacklet_refusal(cmd: str, stacklet: object) -> str | None:
    """Why `cmd` does not run with this `stacklet` field, or None.

    The field becomes a word of the command line. A command without a
    stacklet refuses one, because the word can name a subcommand: `stack
    config admin` prints the admin's password. A command that takes one
    takes only a stacklet id (`STACKLET_ID`), because an option there
    changes the command: `stack down --yes` stops every stacklet. A streamed
    command outside `DISCOVERY` (`follow`) takes one too. One-line requests
    and streams use this one rule.

        stacklet_refusal("up", "photos")       # None
        stacklet_refusal("up", "--yes")        # "'up' requires a 'stacklet' field ..."
        stacklet_refusal("config", "admin")    # "'config' takes no 'stacklet' field"
    """
    if not DISCOVERY["commands"].get(cmd, {"needs_stacklet": True})["needs_stacklet"]:
        return f"'{cmd}' takes no 'stacklet' field" if stacklet else None
    if isinstance(stacklet, str) and STACKLET_ID.fullmatch(stacklet):
        return None
    return f"'{cmd}' requires a 'stacklet' field with one stacklet id: lowercase letters, digits and '_'"


def plain_argument(value: object) -> bool:
    """Whether `value` is text that goes on a command line as an argument,
    never as an option: not empty, no leading "-", no line break.

        plain_argument("192.168.1.20:11434")    # True
        plain_argument("--whisper=evil")        # False
    """
    return (isinstance(value, str) and bool(value.strip()) and not value.startswith("-")
            and "\n" not in value)


# ── The search tokens ────────────────────────────────────────────────────

# The settings of core's env that hold the tokens of the two searches.
SEARCH_TOKENS = ("PAPERLESS_TOKEN", "IMMICH_API_KEY")


def search_tokens(stack) -> dict[str, str]:
    """The tokens of the document and the photo search, from core's env as
    it renders now. Empty for a service that is not set up.

    SAFETY: these are real secrets, while the `env` command hides them. The
    caller names none, and the host API answers this only to core's token.
    Never log the answer.
    """
    from stack import render
    env = render.env(stack, "core")
    return {name: env.get(name, "") for name in SEARCH_TOKENS}
