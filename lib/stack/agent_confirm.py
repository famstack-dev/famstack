"""agent_confirm: the agent deletes a list with open items only after the person said yes.

The list store deletes a list that still has open items only with `--yes`
(`stack memory list delete <list> --yes`). The model writes the agent's
`stack` lines. A `--yes` on the line alone says nothing about who said
yes. The host API therefore runs a `--yes` only with a confirmation that
the agent's runtime signed for the one list.

    the runtime, after the yes      confirm_delete("partyliste", key, now=t)
                                    "1763900060:4be1..."
    the agent's line to the API     confirmed 1763900060:4be1... memory list delete partyliste --yes
    take_confirmation(args)         ("1763900060:4be1...", ["memory", "list", "delete", ...])
    delete_refusal(args, c, key, now)   None, or why the line may not run

Where it fits: a confirmation goes on the line after the audience, as
`confirmed <value>`. The host API (`famstack-api.py`, `agent_command`)
takes it off the line and asks `delete_refusal`. The agent's runtime signs
none today. The agent therefore deletes no list with open items. The key is
the agent's audience key (`stack.agent_audience.AUDIENCE_KEY`). A signed
audience is never a confirmation, because the same HMAC-SHA256 signs other
words.

SAFETY: the refusal reads the line as argparse reads it, after
`shlex.split`: `'--yes'`, `--ye` and `--y` are `--yes`, and a quoted
`'list'` is `list`. A pattern over the line's text could not see that. The
model cannot sign a confirmation, because only the runtime holds the key. A
confirmation holds for one list and one minute.
"""

from __future__ import annotations

import hashlib
import hmac

__all__ = ["CONFIRM_WORD", "CONFIRMED_FOR_SECONDS", "confirm_delete",
           "take_confirmation", "delete_refusal"]

# The word in front of the confirmation on the agent's line.
CONFIRM_WORD = "confirmed"

# The runtime signs right before the command starts. A minute only bounds
# what a kept confirmation is worth.
CONFIRMED_FOR_SECONDS = 60

DELETE = ["memory", "list", "delete"]
YES_OPTION = "--yes"
AS_OPTION = "--as"

ASK_FIRST = ("a list with open items is deleted only by its family; "
             "tell them what is still open")


# ── Signing a confirmation ────────────────────────────────────────────

def confirm_delete(list_: str, key: str, *, now: float) -> str:
    """A confirmation to delete `list_`, signed with `key` until
    `CONFIRMED_FOR_SECONDS` after `now`.

        confirm_delete("partyliste", key, now=1763900000)   # "1763900060:4be1..."
    """
    expires = int(now) + CONFIRMED_FOR_SECONDS
    return f"{expires}:{_mac(key, list_, expires)}"


# ── The line the API runs ─────────────────────────────────────────────

def take_confirmation(args: list[str]) -> tuple[str, list[str]]:
    """What the line names after `confirmed` (unchecked), and the command
    without it; "" and the line unchanged when there is none.

        take_confirmation(["confirmed", "1763900060:4be1", "memory", "list", "delete", "x"])
        # ("1763900060:4be1", ["memory", "list", "delete", "x"])
    """
    if len(args) > 1 and args[0] == CONFIRM_WORD:
        return args[1], args[2:]
    return "", args


def delete_refusal(args: list[str], confirmation: str, key: str, *, now: float) -> str | None:
    """Why the agent may not run `args`, or None when it may.

    Refuses a list delete with `--yes`, in any spelling that argparse reads
    as `--yes`. It passes when `confirmation` is valid now for the one list
    that the line names. Every other line passes.

        delete_refusal(["memory", "list", "delete", "partyliste", "--ye"], "", key, now=t)
        # "a list with open items is deleted only by its family; ..."
        delete_refusal(["memory", "list", "delete", "partyliste", "--yes"],
                       confirm_delete("partyliste", key, now=t), key, now=t)
        # None
    """
    if args[:len(DELETE)] != DELETE or not any(_is_yes(word) for word in args):
        return None
    lists = _positionals(args[len(DELETE):])
    if len(lists) == 1 and _confirms(confirmation, lists[0], key, now):
        return None
    return ASK_FIRST


# ── Reading the line as argparse does ─────────────────────────────────

def _is_yes(word: str) -> bool:
    """Whether argparse reads `word` as `--yes`: `--y`, `--ye`, `--yes`,
    with or without `=...`."""
    option = word.split("=", 1)[0]
    return len(option) > len("--") and YES_OPTION.startswith(option)


def _positionals(words: list[str]) -> list[str]:
    """The words of a delete that are not options or the value of `--as`
    (also abbreviated, `--a homer`)."""
    found, skip = [], False
    for word in words:
        if skip:
            skip = False
        elif word.startswith("-"):
            skip = len(word) > len("--") and "=" not in word and AS_OPTION.startswith(word)
        else:
            found.append(word)
    return found


def _confirms(confirmation: str, list_: str, key: str, now: float) -> bool:
    expires, _, mac = confirmation.partition(":")
    # `isdigit` alone is true for "²", which `int` refuses.
    if not key or not (expires.isascii() and expires.isdigit()) or int(expires) < now:
        return False
    # SAFETY: a constant-time compare, so the answer's timing says nothing of the mac.
    return hmac.compare_digest(mac.encode(), _mac(key, list_, int(expires)).encode())


def _mac(key: str, list_: str, expires: int) -> str:
    return hmac.new(key.encode(), f"list delete {list_}:{expires}".encode(),
                    hashlib.sha256).hexdigest()
