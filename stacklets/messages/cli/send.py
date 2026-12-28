"""
stack messages send <room> "message" [--as <user>] [--mention <user>] [--thread <event-id>] [--reply-to <event-id>] [--html <html>] [--mention-nobody] [--event <json>]
stack messages send --to <person> "message" [--as <user>] ...

Sends a text message to a room, or with `--to <person>` to that person's
private chat with the sender: the room whose only members are the two of
them. When there is none, nothing is sent and the command fails, so a
scheduled run shows up as failed. The stack does not create rooms here.

By default it posts as stacker-bot (the system account). `--as agent`
posts as the agent, `--as <id>-bot` as that bot, and `--as <user>` as a
family member, the text counterpart to `stack messages upload --as`. The
room can be a bare alias (e.g. 'chat') or a full Matrix room ID.

An unencrypted room gets the message over plain HTTP, from the host. An
encrypted room gets it encrypted, from a device of the sending account's
own, `<account> (command line)`, which runs in the bot runner (core must
be up) and keeps its keys there next to the bot's. It signs itself with
the account's cross-signing keys when the stack holds them (the bots), so
apps show it as verified; a person's command-line device stays unverified.
Two sends as one account take turns on its key store. When the server
cannot say whether the room is encrypted, nothing is sent.

Pass `--mention <user>` (repeatable) to notify a user via the Matrix
`m.mentions` payload. A bot in a group room answers when it is mentioned this
way, so `--mention agent` is how you get the agent to reply — putting "@Stacky"
in the text alone does not, because the bot keys on the mention payload, not
the display name.

Pass `--thread <event-id>` to post inside a thread, the way a client's "Reply
in thread" does. The event id comes back from the send that started the thread,
so a whole threaded conversation can be driven from the terminal. The agent
treats a thread it is part of as addressed to it, so this is also how you check
that a follow-up needs no mention at all.

Pass `--reply-to <event-id>` to answer one message without starting a
thread, the way a client's "Reply" does. For the archivist, a reply to its
filing is a correction.

Pass `--html <html>` to send that HTML as the formatted message instead
of the one the command makes from the markdown. The host's converter
covers only the markdown a notification uses (no tables, no
`<details>`); a caller that converted the text as the bots do
(`stack.matrix.html.matrix_html`) passes the result here, so the message
reads exactly as a bot's. The driver's `post` does that.

Pass `--mention-nobody` to say in the message that it mentions nobody
(an empty `m.mentions`), as the archivist's card replies do. Without it
Element highlights, and may notify, every member whose name is in the
text.

Pass `--event <json>` to carry a famstack envelope in the message, under
the content key `dev.famstack.event`, as a bot's own messages carry one
(`{"source", "type", "summary", "data", "actor", "ts"}`). A bot that
reads replies to its messages (`MicroBot._reply_parent_envelope`) reads
that envelope, and trusts it only on a message its own account sent. The
Server room's notice of a waiting browser carries its code this way, so
the stacker bot reads the code from the envelope and never from the text.

The id of the message sent is printed, and returned with `--json`: it is what
`--thread`, `--reply-to` and `stack messages read --after` take.

This is the building block other stacklets use for notifications:
  - photos could notify #notifications when a backup completes
  - docs could notify when a new document is archived
  - core could notify on update events

The plain HTTP session is persisted in .stack/messages/session-<user>.toml so
repeated sends don't create new devices or require re-authentication.
"""

HELP = "Send a message to a chat room or a person's private chat"

import json
import re
import sys
from dataclasses import dataclass, field

from ._matrix import MatrixClient, encryption, resolve_login, send_encrypted
from ._server import synapse_url

_USAGE = ('Usage: stack messages send <room> "message" | --to <person> "message" '
          '[--as <user>] [--mention <user>] [--thread <event-id>] [--reply-to <event-id>] '
          '[--html <html>] [--mention-nobody] [--event <json>]')

# The flags that take a value, and what the value is, for the error when it is missing.
_VALUE_FLAGS = {
    "--as": "a username",
    "--to": "a username",
    "--mention": "a username",
    "--thread": "an event id",
    "--reply-to": "an event id",
    "--html": "the HTML to send",
    "--event": "a JSON object",
}
# The content key of a famstack envelope, as the bots read it (`MicroBot.FAMSTACK_EVENT_KEY`).
_EVENT_KEY = "dev.famstack.event"

def _simple_markdown_to_html(text):
    """`text` as the HTML a bot would send for it, for the markdown it uses most.

    The bots convert with `stack.matrix.html.matrix_html`, which needs the
    `markdown` package; the host has the standard library only. This is the
    part of it a message from the command line uses: paragraphs whose
    newlines stay breaks, `- ` lists, **bold** and `code`. For those it
    gives what `matrix_html(text, line_breaks=True)` gives, and a test
    holds it to that. Returns None for text with no formatting, which is
    sent as plain text.
    """
    if not any(c in text for c in ("**", "- ", "`", "\n")):
        return None
    blocks = [b for b in _BLANK_LINES.split(text.strip()) if b.strip()]
    return "\n".join(_html_block(b.strip().split("\n")) for b in blocks)


_BLANK_LINES = re.compile(r"\n\s*\n")
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_CODE = re.compile(r"`(.+?)`")


def _html_block(lines):
    """One block of lines: a list when every line is an item, else a paragraph."""
    if all(ln.strip().startswith("- ") for ln in lines):
        items = "".join(f"<li>{_inline(ln.strip()[2:])}</li>\n" for ln in lines)
        return f"<ul>\n{items}</ul>"
    return "<p>" + "<br />\n".join(_inline(ln.strip()) for ln in lines) + "</p>"


def _inline(text):
    return _CODE.sub(r"<code>\1</code>", _BOLD.sub(r"<strong>\1</strong>", text))


# ── The request ──────────────────────────────────────────────────────────


@dataclass
class Request:
    """One send, as the command line asked for it."""
    message: str
    room: str | None = None
    to: str | None = None
    sender: str | None = None
    mentions: list[str] = field(default_factory=list)
    thread_root: str | None = None
    reply_to: str | None = None
    html: str | None = None
    mention_nobody: bool = False
    event: dict | None = None


def parse_request(argv):
    """`(request, error)` from the words after `stack messages send`, one of them None.

    With `--to` every other word is the message; without it the first is the room.
    """
    values = {flag: [] for flag in _VALUE_FLAGS}
    rest = []
    mention_nobody = False
    i = 0
    while i < len(argv):
        flag = argv[i]
        if flag == "--mention-nobody":
            mention_nobody = True
            i += 1
            continue
        if flag not in _VALUE_FLAGS:
            rest.append(flag)
            i += 1
            continue
        if i + 1 >= len(argv):
            return None, f"{flag} needs {_VALUE_FLAGS[flag]}"
        values[flag].append(argv[i + 1])
        i += 2

    def last(flag):
        return values[flag][-1] if values[flag] else None

    to = last("--to")
    # SAFETY: the agent may send only with `--to` (`stack.agent.commands`). An
    # empty name must not turn the next word into a room.
    if to is not None and not to.strip():
        return None, f"--to needs {_VALUE_FLAGS['--to']}"
    room = None if to else (rest.pop(0) if rest else None)
    if not rest:
        return None, _USAGE
    event = None
    if last("--event") is not None:
        event, err = _envelope(last("--event"))
        if err:
            return None, err
    return Request(message=" ".join(rest), room=room, to=to, sender=last("--as"),
                   mentions=values["--mention"], thread_root=last("--thread"),
                   reply_to=last("--reply-to"), html=last("--html"),
                   mention_nobody=mention_nobody, event=event), None


def _envelope(text):
    """`(envelope, error)` from the JSON of `--event`, one of them None:
    a JSON object, else nothing is sent."""
    try:
        event = json.loads(text)
    except ValueError:
        event = None
    if not isinstance(event, dict):
        return None, "--event needs a JSON object, the famstack envelope to carry"
    return event, None


# ── The room ─────────────────────────────────────────────────────────────


def _target_room(client, request, account):
    """`(room id, error)` for the request's room or person, one of them None."""
    if request.to:
        room_id = client.private_chat(request.to)
        if not room_id:
            return None, f"{request.to.capitalize()} has no private chat with {account.label} yet."
        return room_id, None
    room = request.room or ""
    # Best-effort join so a family member not yet in the room can still post.
    client.join(room)
    room_id = room if room.startswith("!") else client.resolve_room(room)
    if not room_id:
        return None, f"Room '{room}' not found"
    return room_id, None


# ── The command ──────────────────────────────────────────────────────────


def run(args, stacklet, config):
    """Called by the main stack CLI: 'stack messages send <room> "message"'.

    The room and message come from positional args that argparse doesn't
    know about — we pull them from sys.argv directly since the stacklet
    CLI plugin system passes the full args namespace.
    """
    if not config["is_healthy"]():
        return {"error": "Messages is not running — start it with 'stack up messages'"}

    # sys.argv: ['stack', 'messages', 'send', ...]
    request, err = parse_request(sys.argv[3:])
    if request is None:
        return {"error": err}

    stack_cfg = config.get("stack", {})
    account, err = resolve_login(request.sender, config.get("secrets", {}), stack_cfg)
    if account is None:
        return {"error": err}

    client = _client(config)
    if not client.login(account.login, account.password):
        return {"error": f"{account.login} can't log in: check the password in secrets."}

    room_id, err = _target_room(client, request, account)
    if room_id is None:
        return {"error": err}

    where = f"room '{request.room}'" if request.room else f"the private chat with {request.to}"
    encrypted, err = encryption(client, room_id, where)
    if err:
        return {"error": err}

    content = client.text_content(
        request.message, html=request.html or _simple_markdown_to_html(request.message),
        mentions=request.mentions, thread_root=request.thread_root, reply_to=request.reply_to)
    if request.mention_nobody and not request.mentions:
        content["m.mentions"] = {}
    if request.event is not None:
        content[_EVENT_KEY] = request.event
    if encrypted:
        ok, detail = send_encrypted(account, client.user_id, room_id, content)
    else:
        ok, detail = client.send_content(room_id, content)
    if not ok:
        return {"error": f"Failed to send: {detail}"}

    # The id is what `--thread`, `--reply-to` and `read --after` take.
    target = request.room or request.to
    print(f"  Sent to {target}: {detail}")
    return {"ok": True, "room": target, "room_id": room_id, "event_id": detail}


def _client(config):
    """A client for the stack's Synapse, as the host reaches it."""
    server_name = config.get("stack", {}).get("messages", {}).get("server_name", "home")
    instance_dir = config.get("instance_dir", config.get("repo_root", "."))
    return MatrixClient(synapse_url(config), server_name, instance_dir)
