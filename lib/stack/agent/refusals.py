"""stack.agent.refusals: what the agent's command line may never do, whoever allowed the command.

A model that reads email and web pages writes the agent's `stack` lines, and
the host API runs them on the Mac as the admin. The command table
(`stack.agent.commands`) says which commands run. This module says what such
a command may not carry. Each rule gives its reason, or None.

    sender_refusal(args)                             a message only as the agent itself
    capture_refusal(args, audience, shared_bucket)   a note only for the room or the shared folder
    schedule_refusal(args, allow)                    a reminder only within the same rules, and no note

`famstack-api.py` (`agent_command`) asks them before it runs a line. The rules
read words and do no I/O. The admin's own `./stack` never passes them.
"""

from __future__ import annotations

from ..agent_audience import audience_refusal
from ..bucket import DEFAULT_SHARED_BUCKET, is_topic_id
from ..schedule import split_command

__all__ = ["DEFAULT_SHARED_BUCKET", "HOST_PATH_REFUSAL", "OPTION_REFUSAL", "REMINDER_NOTES", "REMINDER_READS",
           "capture_refusal", "hides_its_command", "names_a_host_path", "schedule_refusal",
           "sender_refusal"]


# ── Messages ──────────────────────────────────────────────────────────

# The account the agent may send as on a `messages` command. Without `--as`
# a message comes from the system account. With it, the agent sends only as
# itself. Writing as a person stays a tool for the terminal.
AGENT_SENDER = "agent"


def sender_refusal(args):
    """Why the agent may not run this command line, or None.

    Refuses a `messages` command whose `--as` names anyone but the agent.
    An admin who lets the agent send messages has not let it write as a
    person. Other commands are left alone, because their `--as` is who did
    something.

    Refuses a message to a person (`--to`) that does not name the agent,
    because it would come from the system account.

    Refuses `--event` on a `messages` command too. SAFETY: the bots trust a
    famstack envelope on a message of the stack's own account. An example is
    a waiting notice's code, which an admin's reply `allow` lets in. Only the
    stack writes one, never the agent or a reminder.
    """
    if args[:1] != ["messages"]:
        return None
    if any(word.startswith("--event") for word in args):
        return "the agent sends no famstack envelope (--event); only the stack writes one"
    for i, word in enumerate(args):
        if word == "--as" and args[i + 1:i + 2] != [AGENT_SENDER]:
            return f"the agent sends only as itself (--as {AGENT_SENDER}), never as a person"
    if "--to" in args and not _names_its_sender(args):
        return f"the agent sends to a person only as itself (--as {AGENT_SENDER})"
    return None


def _names_its_sender(args: list[str]) -> bool:
    """Whether the command reads an `--as` of `args` as its sender.

    SAFETY: an option of `messages send` takes the next word as its value,
    whatever it is. In `--mention --as agent hi` the `--as` is who to
    mention, and the message has no sender. So an `--as` right after another
    option does not count.
    """
    return any(word == "--as" and not before.startswith("--")
               for before, word in zip(args, args[1:]))


# ── Notes ─────────────────────────────────────────────────────────────

# The options of `memory capture` that decide whose folder a note goes to.
# Without `--bucket`, it is the folder of the person `--by` names.
CAPTURE_PLACES = {"--by", "--bucket"}
CAPTURE_AUTHOR = "the agent files a note only for a person in the room (--by <person>)"
CAPTURE_NOBODY_KNOWN = ("the agent files a note only for a person in the room (--by <person>), "
                        "and nobody could say who is in it")
CAPTURE_FOLDER = ("the agent files a note only into the shared folder (--bucket {shared} or "
                  "--bucket {shared}/<topic>), or without --bucket for the person who asked")


def capture_refusal(args, audience, shared_bucket):
    """Why the agent may not file this `memory capture`, or None.

    `--by` may name a person in the room, because the runtime adds the one
    who asked. `--bucket` may name the shared folder or one topic in it. The
    line can pick no other folder.

        capture_refusal(["memory", "capture", "tent", "--by", "marge"], "marge", "family")       # None
        capture_refusal(["memory", "capture", "tent", "--bucket", "family/camping"], "", "family")   # None
        capture_refusal(["memory", "capture", "tent", "--bucket", "homer"], "homer", "family")   # "the agent ..."

    SAFETY: every occurrence is checked, because the command keeps the last
    one. The exact option with its value in the next word is the only
    spelling that passes. A shortened option or one with `=` is refused.
    """
    if args[:2] != ["memory", "capture"]:
        return None
    for option, value in zip(args, [*args[1:], ""]):
        if not _sets_option(option, CAPTURE_PLACES):
            continue
        if option.split("=", 1)[0] == "--by":
            if option == "--by" and _is_in_the_room(value, audience):
                continue
            return CAPTURE_AUTHOR if audience else CAPTURE_NOBODY_KNOWN
        if option == "--bucket" and _is_shared_folder(value, shared_bucket):
            continue
        return CAPTURE_FOLDER.format(shared=shared_bucket)
    return None


def _is_in_the_room(author, audience):
    """Whether `author` is one of the signed people, read as the command
    reads it: `@marge:simpson` is `marge`."""
    person = author.split(":")[0].lstrip("@")
    return bool(person) and person in audience.split(",")


def _is_shared_folder(path, shared_bucket):
    """Whether `path` is the shared folder or one topic in it. A topic is its
    id, so `family/../homer`, `family/` and `family/lists` are not."""
    folder, slash, topic = path.partition("/")
    return folder == shared_bucket and (not slash or is_topic_id(topic))


# ── Reminders ─────────────────────────────────────────────────────────

# The agent lists every scheduled entry. It adds, moves and removes only its
# reminders, because the other entries are the family's.
SCHEDULE_VERBS = {"list", "add", "move", "remove"}
REMINDER_PREFIX = "remind-"
# `core schedule add <name> <when>` come first, then the options and the command.
ADD_OPTIONS_START = 5
REMINDER_READS = ("a reminder cannot read or change the memory: it runs later, "
                  "without the people in the room")
REMINDER_NOTES = ("a reminder cannot file a note: it runs later, without the person the note "
                  "is from; file the note now")


def schedule_refusal(args, domain_allow):
    """Why the agent may not run this `core schedule` line, or None.

    The scheduler runs a stacklet command later, as the admin, on the host.
    Through the agent it runs only what the agent may run now. That is a
    command it is allowed and that names no path on the host, or a message
    it sends as itself. It never runs a memory read, because the room's
    people are gone by then.

    It files no note, because a note needs an author from the room. It never
    runs a delete that waits for a person's yes. The command is read as
    `core schedule add` reads it, because a second reading would check one
    command and store another.
    """
    if args[:2] != ["core", "schedule"]:
        return None
    verb = args[2] if len(args) > 2 else ""
    if verb not in SCHEDULE_VERBS:
        return f"'core schedule {verb}' is not allowed; the agent lists, adds, moves and removes reminders"
    if verb == "list":
        return None
    name = args[3] if len(args) > 3 else ""
    if not name.startswith(REMINDER_PREFIX):
        return f"the agent adds, moves and removes only its reminders, named {REMINDER_PREFIX}<...>"
    # A move changes only the time. The command was checked when the reminder was added.
    if verb in ("move", "remove"):
        return None
    _options, command = split_command(args[ADD_OPTIONS_START:])
    if hides_its_command(command):
        return OPTION_REFUSAL
    if names_a_host_path(command):
        return HOST_PATH_REFUSAL
    if command[:2] == ["messages", "send"]:
        return sender_refusal(command)
    if command[:2] == ["core", "schedule"] or not any(command[:len(p)] == p for p in domain_allow):
        return f"'{' '.join(command[:2])}' is not allowed in a reminder"
    # SAFETY: the scheduler runs the command later, as the admin, without the
    # room's people. A read for the audience would then be the admin's view of
    # every person's own notes. A reminder is never a person's yes to a delete.
    # Every memory and docs command outside `NO_PRIVATE_READS` is refused, with one reason.
    if audience_refusal(command, ""):
        return REMINDER_READS
    if command[:2] == ["memory", "capture"]:
        return REMINDER_NOTES
    return None


# ── Host paths and options ────────────────────────────────────────────

# Options that name a path on the host, with the leading words of the
# commands they do that in (none: every command). The API runs on the host.
# A path would let the model that writes the lines read any file on the Mac,
# or file it into the memory. `--from` is a path only to `memory write`: to
# `photos album` it is an album.
HOST_PATH_OPTIONS = [
    ([], {"--vault", "--file"}),
    (["memory", "write"], {"--from"}),
    (["photos", "import"], {"--source"}),
]
# Commands whose arguments are a path on the host, whoever allowed them.
HOST_PATH_COMMANDS = [["messages", "upload"]]
HOST_PATH_REFUSAL = ("a path on the host is not allowed from the agent (--vault, --file, "
                     "memory write --from, photos import --source, messages upload)")


def _sets_option(arg, names):
    """Whether `arg` sets one of `names`, written out or shortened.

    argparse accepts any unambiguous prefix of a long option, so `--vau` is
    `--vault` to `memory search`. Matching the name exactly let it through.
    """
    given = arg.split("=", 1)[0]
    return given.startswith("--") and len(given) > 2 and any(n.startswith(given) for n in names)


# The checks read a command by the position of its words. The CLI ignores an
# option it does not know. In `photos --x import` the command is `import`,
# in a place the checks do not look. Help runs nothing.
OPTION_REFUSAL = "an option between a stacklet and its command is not allowed"
HELP_OPTIONS = {"-h", "--help"}


def hides_its_command(args):
    """Whether an option stands where the stacklet's command belongs."""
    return len(args) > 1 and args[1].startswith("-") and args[1] not in HELP_OPTIONS


def names_a_host_path(args):
    """Whether the command names a path on the host, by an option or its own words."""
    options = set().union(*(names for words, names in HOST_PATH_OPTIONS
                            if args[:len(words)] == words))
    return (any(_sets_option(a, options) for a in args)
            or any(args[:len(c)] == c for c in HOST_PATH_COMMANDS))
