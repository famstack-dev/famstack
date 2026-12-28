"""famstack API: the host's single CLI bridge for containers.

Runs on the host as a launchd service (core owns it). It is the one bridge
between Docker containers and the host CLI. Its output has the format of the
request:

  * JSON object in  → runs `./stack <cmd> --json`  → JSON out.
    A lifecycle surface (status/list/up/down/logs, and the family) for
    core's own tools: the tools server, and the stacker bot with a few of them.
  * plaintext line in → runs `./stack <args>` in text mode → plaintext out.
    A curated read/domain surface for the agent: memory, docs and what
    `[agent] allow` in stack.toml adds. The agent wants a token-lean answer,
    not JSON. It must never reach lifecycle ops.

Format is auto-detected: a request that begins with `{` is JSON, anything else
is a plaintext command line. One service, two allowlists scoped by trust.

The format alone says nothing about who sent a request, because every
container that reaches the Mac reaches this port. Each calling stacklet
therefore has a token of its own, generated like its other secrets (`[env]
generate`) and given to its containers as `STACK_API_TOKEN`:

| Caller | Secret | Opens |
|---|---|---|
| core's tools server, and the installer | core's `STACK_API_TOKEN` | the JSON surface |
| core's bot runner | core's `BOT_RUNNER_API_TOKEN` | `json_commands.RUNNER_COMMANDS` of it |
| the agent | the agent's `STACK_API_TOKEN` | the plaintext surface |

`admit` checks the token where a request is read, before any command is
chosen. Nothing else here knows about tokens. A request without a token of
its surface is refused and runs nothing, `discover` included.

    {"cmd": "list", "token": "<core's token>"}          core's tools server
    {"cmd": "list", "token": "<the bot runner's>"}      the stacker bot
    token <the agent's token> audience <marge, signed> memory find tent   the agent

The agent's line names the people in its room after the token. Its runtime
signs them with the agent's audience key. A memory read runs for those people
alone, and only with a valid signature (`stack.agent_audience`).

Protocol (JSON):  client sends a JSON object + newline.
                  Server replies JSON + newline.

                  With `"stream": true` (`up`, `follow`, `runs`) the server
                  sends each event line of a run when the run logs it. It
                  closes after the final `result` (ADR-020). `runs` goes on
                  until the client hangs up.

Protocol (text):  client sends a command line.
                  Server replies plaintext, then closes.

The tokens are read from the instance's secret store on every request. A
token that `stack up agent` makes after the API started works at once.
"""

import hmac
import json
import os
import re
import shlex
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from stack.agent.commands import commands_for_agent
from stack.agent_audience import (AUDIENCE_KEY, audience_refusal,
                                  signed_audience, take_signed_audience, with_audience)
from stack.agent_confirm import delete_refusal, take_confirmation
from stack.plugins import plugin_words
from stack import host_api, passwords, runs
from stack.live import follow
from stack.live.envelope import RESULT, Event
from stack.schedule import split_command
from stack.secrets import TomlSecretStore
from stack.config_file import StackTomlUnreadable, configured_data_dir
from stack.stack import Stack
from stack.stacklet_code import import_stacklets

# The API runs the stack's own stacklets, from the checkout it is in.
import_stacklets([Path(__file__).resolve().parent.parent])
from stacklets.core import json_commands, scheduler  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
STACK_BIN = REPO_ROOT / "stack"
API_HOST = os.environ.get("STACK_API_HOST", "127.0.0.1")
API_PORT = int(os.environ.get("STACK_API_PORT", "42001"))

# Read-only stacklet commands the dashboard shows, by the name it asks for.
# The firewall is read here, on the Mac: a container cannot see it.
STACKLET_READS = {"chat_users": ["messages", "users"], "firewall": ["core", "firewall"],
                  "ai_recommended": ["ai", "recommended", "show"],
                  # What the AI last answered the stack's one short question
                  # for the current `[ai]`, from the instance; asks nothing.
                  "ai_answer": ["ai", "check", "--last"],
                  # The AI's first words for the setup page: the text and its
                  # audio in the house voice, played in the browser, never here.
                  "ai_welcome": ["ai", "hello", "--audio"],
                  "ai_intro": ["ai", "intro", "--audio"],
                  # Whether the AI's key is still the placeholder; never the key.
                  "ai_key": ["ai", "key", "show"]}

# The plaintext surface (the agent) runs only the lines a row of the agent's
# command table names by its leading words (`stack.agent.commands`). The
# lifecycle commands above stay on the JSON path of the trusted core tools,
# because the agent is an LLM.


# The account the agent may send as on a `messages` command. Without `--as`
# a message comes from the system account; with it, only from the agent
# itself. Writing as a person stays a tool for the terminal.
AGENT_SENDER = "agent"


def sender_refusal(args):
    """Why the agent may not run this command line, or None.

    Refuses a `messages` command whose `--as` names anyone but the agent,
    so an admin who lets the agent send messages has not let it write as
    a person. `--as` on other commands is who did something, not who
    speaks, and is left alone.

    Refuses `--event` on a `messages` command too. SAFETY: a famstack
    envelope on a message the stack's own account sent is trusted by the
    bots (a waiting notice's code is allowed on an admin's reply
    `allow`), so only the stack writes one, never the agent or a reminder.
    """
    if args[:1] != ["messages"]:
        return None
    if any(word.startswith("--event") for word in args):
        return "the agent sends no famstack envelope (--event); only the stack writes one"
    for i, word in enumerate(args):
        if word == "--as" and args[i + 1:i + 2] != [AGENT_SENDER]:
            return f"the agent sends only as itself (--as {AGENT_SENDER}), never as a person"
    return None


# The agent lists every scheduled entry, but adds and removes only its
# reminders, so it can neither replace nor delete an entry the family made.
SCHEDULE_VERBS = {"list", "add", "remove"}
REMINDER_PREFIX = "remind-"
# `core schedule add <name> <when>` come first, then the options and the command.
ADD_OPTIONS_START = 5
REMINDER_READS = ("a reminder cannot read or change the memory: it runs later, "
                  "without the people in the room")


def schedule_refusal(args, domain_allow):
    """Why the agent may not run this `core schedule` line, or None.

    The scheduler runs a stacklet command later, as the admin, on the host.
    Through the agent it runs only what the agent may run now: a command it
    is allowed and that names no path on the host, or a message it sends as
    itself, never a memory command (it would run without the room's people),
    and never a delete that waits for a person's yes. The command is read as `core schedule add` reads it, because a
    second reading would check one command and store another.
    """
    if args[:2] != ["core", "schedule"]:
        return None
    verb = args[2] if len(args) > 2 else ""
    if verb not in SCHEDULE_VERBS:
        return f"'core schedule {verb}' is not allowed; the agent lists, adds and removes reminders"
    if verb == "list":
        return None
    name = args[3] if len(args) > 3 else ""
    if not name.startswith(REMINDER_PREFIX):
        return f"the agent adds and removes only its reminders, named {REMINDER_PREFIX}<...>"
    if verb == "remove":
        return None
    _options, command = split_command(args[ADD_OPTIONS_START:])
    if _hides_its_command(command):
        return OPTION_REFUSAL
    if _names_a_host_path(command):
        return HOST_PATH_REFUSAL
    if command[:2] == ["messages", "send"]:
        return sender_refusal(command)
    if command[:2] == ["core", "schedule"] or not any(command[:len(p)] == p for p in domain_allow):
        return f"'{' '.join(command[:2])}' is not allowed in a reminder"
    # SAFETY: the scheduler runs the command later, as the admin, without the
    # room's people: a read for the audience would be the admin's view of every
    # person's own notes, and a reminder is never a person's yes to a delete.
    # Every memory and docs command outside `NO_PRIVATE_READS` is refused, with one reason.
    return REMINDER_READS if audience_refusal(command, "") else None


def _instance_stack():
    """The instance as the CLI sees it, read fresh for every request.

    STACK_DIR names the instance dir, as it does for the CLI, and the
    subprocess below inherits it. The data dir is the one stack.toml
    names, where the migrations an agent's command waits for are recorded.
    """
    instance = Path(os.environ.get("STACK_DIR") or REPO_ROOT).expanduser()
    config = Stack(REPO_ROOT, instance, instance_dir=instance).config
    return Stack(REPO_ROOT, configured_data_dir(config), instance_dir=instance)


# `stack up` starts the stacklets before it runs their migrations, and the
# agent's commands act on their data with the new code. So a command waits
# until no installed stacklet has a migration left to run, up to a minute,
# which leaves the command room inside the client's 125 seconds.
MIGRATIONS_WAIT_SECS = 60
MIGRATIONS_POLL_SECS = 2


def _unmigrated_after_waiting():
    """What is still left to run once the wait is over; [] at once when nothing is."""
    stack = _instance_stack()
    deadline = time.monotonic() + MIGRATIONS_WAIT_SECS
    while (keys := stack.unmigrated()) and time.monotonic() < deadline:
        time.sleep(MIGRATIONS_POLL_SECS)
    return keys


def _domain_allow():
    """The leading words of every row of the agent's command table, the
    admin's `[agent] allow` included, read fresh for every request. Only
    stacklet commands can be granted, so no entry can add a lifecycle
    command (`stack.agent.commands.judge_allow`)."""
    return [list(row.words) for row in commands_for_agent(_instance_stack())]


def handle_request(req):
    """The answer to one JSON request, as `admit` parsed it: the stack CLI's."""
    cmd = req.get("cmd", "")
    if cmd not in json_commands.ALLOWED:
        return {"error": f"Unknown command: {cmd}", "allowed": sorted(json_commands.ALLOWED)}

    # Discover — return the API surface (no auth, no stacklet needed)
    if cmd == "discover":
        return json_commands.DISCOVERY

    # `passwords` reads the stored password of each family member named
    # (`stack.passwords.of_people`). The tools server has no access to the
    # secrets on the Mac. The read runs in this process, because a password
    # must never be on a command line or in a CLI's output.
    # SAFETY: only the token of core's tools server opens this command, and
    # the tools server asks only for the people a page may show. Never log
    # the request's answer.
    if cmd == "passwords":
        return {"passwords": passwords.of_people(_instance_stack(), req.get("people"))}

    # `search_tokens` runs in this process for the same reason. The request
    # cannot ask for another secret, because it names none.
    if cmd == "search_tokens":
        return {"tokens": json_commands.search_tokens(_instance_stack())}

    sid = req.get("stacklet", "")
    if refusal := json_commands.stacklet_refusal(cmd, sid):
        return {"error": refusal}

    # Build the CLI command
    args = [str(STACK_BIN), cmd, "--json"]
    if sid:
        args.insert(2, sid)

    # `family` reads, and with `"action": "set"` writes the `"family"` object
    # (`stack family set`). The object goes to the CLI on stdin: a command
    # line is visible to every process on the Mac, and limited in length.
    if cmd in STACKLET_READS:
        args = [str(STACK_BIN), *STACKLET_READS[cmd], "--json"]

    stdin = None
    if cmd == "family" and req.get("action"):
        if req["action"] != "set":
            return {"error": f"Unknown family action: {req['action']}. Use: set"}
        args = [str(STACK_BIN), "family", "set", "--from", "-", "--json"]
        stdin = json.dumps(req.get("family", {}))

    # `configure` answers a stacklet's setup forms (`stack configure --json`):
    # the next form, or ready once applied. The answers go on stdin, as the
    # family does, because one of them may be a secret.
    if cmd == "configure":
        args += ["--answers", "-"]
        stdin = json.dumps(req.get("answers", {}))

    # `ai_switch` is `stack ai switch <address>` for the setup page's "Use
    # another AI server". The key goes on stdin (`--key -`), as the setup
    # forms' answers do, because a command line is visible to every
    # process on the Mac. An address or a model that starts with "-"
    # would read as an option, so it is refused. `managed` is refused too:
    # it starts `stack up ai`, whose preparation takes up to half an hour,
    # in a run that may not wait its turn here; `ai_managed` writes `[ai]`
    # for it, and the caller starts the AI's run as a stream.
    if cmd == "ai_switch":
        address, model = req.get("address"), req.get("model", "")
        if not json_commands.plain_argument(address) or (model and not json_commands.plain_argument(model)):
            return {"error": "'ai_switch' requires an 'address', and a 'model' if any, "
                             "as text that does not start with '-'"}
        if address.strip() == "managed":
            return {"error": "'ai_switch' takes the address of a server the stack does not "
                             "manage; 'ai_managed' sets up the one it manages"}
        args = [str(STACK_BIN), "ai", "switch", address, "--key", "-", "--json"]
        if model:
            args += ["--model", model]
        stdin = str(req.get("key") or "") + "\n"

    # `ai_managed` is the setup page's "famstack installs oMLX": `[ai]` for
    # the engine the stack manages, written at once. It starts nothing: the
    # page then starts the AI's run as a stream (`up`), which prepares oMLX
    # and the models holding only the AI's run lock.
    if cmd == "ai_managed":
        args = [str(STACK_BIN), "ai", "switch", "managed", "--no-start", "--json"]

    # `ai_new_key` gives the AI a new key and returns it. The stacklets
    # that use it restart on their own (`--no-wait`): core is one, and it
    # runs the caller, which must get the answer first.
    if cmd == "ai_new_key":
        args = [str(STACK_BIN), "ai", "key", "new", "--no-wait", "--json"]

    # `ai_check` asks the AI server `[ai]` names one short question and keeps
    # the answer for the setup page: its "Check again" for a server the
    # stack does not run. A failed answer exits 1 and still prints it.
    if cmd == "ai_check":
        args = [str(STACK_BIN), "ai", "check", "--json"]

    # The list of paired devices has one writer, `stack devices` (ADR-023
    # D9): the tools server reads the list through a
    # read-only mount and changes it only here. A field that starts with
    # "-" would read as an option, so it is refused. The key's hash is no
    # secret: the device's key itself never leaves the tools server.
    if cmd == "devices":
        args = [str(STACK_BIN), "devices", "list", "--json"]
    if cmd == "devices_set":
        args = _devices_set_args(req)
        if isinstance(args, dict):
            return args

    # The Server room's `stack devices allow <code>` and `dismiss <code>`: the
    # command asks core's tools server, the one owner of waiting browsers.
    if cmd in ("devices_allow", "devices_dismiss"):
        args = _devices_answer_args(cmd, req)
        if isinstance(args, dict):
            return args

    # The Server room's notice of a new device (ADR-023 D10):
    # the tools server sends fields only, and `stack devices notice` writes
    # the text, so no text of a browser reaches the chat.
    if cmd == "join_notice":
        args = _join_notice_args(req)
        if isinstance(args, dict):
            return args

    # Logs-specific options
    if cmd == "logs":
        tail = req.get("tail", 200)
        if tail:
            args += ["--tail", str(tail)]
        grep = req.get("grep")
        if grep:
            args += ["--grep", grep]

    try:
        result = subprocess.run(
            args, input=stdin, capture_output=True, text=True, timeout=300,
            cwd=str(REPO_ROOT), env=_one_answer_env(cmd, req),
        )
        # Try to parse as JSON, fall back to raw output
        try:
            return json.loads(result.stdout)
        except json.JSONDecodeError:
            return {
                "ok": result.returncode == 0,
                "output": result.stdout.strip(),
                "error": result.stderr.strip() if result.returncode != 0 else "",
            }
    except subprocess.TimeoutExpired:
        return {"error": f"Command timed out: stack {cmd} {sid}"}
    except Exception as e:
        return {"error": str(e)}


# The commands that are or start a run of a stacklet, answered in one line
# within the limit above: the Server room's `up`, `down` and `restart`, and
# `ai_switch`, which holds the AI's run lock while it writes `[ai]`.
RUNS_ANSWERED_AT_ONCE = {"up", "down", "restart", "ai_switch"}


def _one_answer_env(cmd, req):
    """The environment of a command run for a one-line answer: a run in it
    does not wait its turn behind another run of the stack (`stack.runs`,
    one at a time), because that can take longer than the caller waits.
    While another run goes on it is refused at once, and its answer names
    that run. The caller's surface names this run in the other's refusals."""
    if cmd not in RUNS_ANSWERED_AT_ONCE:
        return None
    return {**os.environ, runs.QUEUE_VARIABLE: "no", runs.SURFACE_VARIABLE: _surface(req)}


def _devices_set_args(req):
    """The command line of one `devices_set` request, or its refusal.

        {"cmd": "devices_set", "action": "remove", "id": "d-3f9a2c1b"}
        # [stack, "devices", "remove", "d-3f9a2c1b", "--json"]
    """
    action = req.get("action")
    if action == "add":
        person, name, key_hash = req.get("person", ""), req.get("name"), req.get("key_hash")
        if not (person == "" or json_commands.plain_argument(person)) or not json_commands.plain_argument(name) \
                or not json_commands.plain_argument(key_hash):
            return {"error": "'devices_set' add requires 'person' ('' for the household), "
                             "'name' and 'key_hash' as text that does not start with '-'"}
        return [str(STACK_BIN), "devices", "add", "--person", person, "--name", name,
                "--key-hash", key_hash, "--json"]
    if action in ("remove", "seen"):
        if not json_commands.plain_argument(req.get("id")):
            return {"error": f"'devices_set' {action} requires the device's 'id'"}
        return [str(STACK_BIN), "devices", action, req["id"], "--json"]
    return {"error": f"Unknown devices_set action: {action}. Use: add, remove, seen"}


def _devices_answer_args(cmd, req):
    """The command line of one `devices_allow` or `devices_dismiss`
    request, or its refusal: the `code`, and for an allow `as` (a person)
    or `shared` (a device's name), each text that does not start with "-".

        {"cmd": "devices_allow", "code": "K7MP-4XQD", "as": "homer"}
        # [stack, "devices", "allow", "K7MP-4XQD", "--json", "--as", "homer"]
    """
    options = {"--as": req.get("as"), "--shared": req.get("shared")} if cmd == "devices_allow" else {}
    given = {flag: value for flag, value in options.items() if value}
    if not all(json_commands.plain_argument(v) for v in (req.get("code"), *given.values())):
        return {"error": f"'{cmd}' takes 'code', 'as' and 'shared' as text that does not start with '-'"}
    return [str(STACK_BIN), "devices", cmd.removeprefix("devices_"), req["code"], "--json",
            *[word for flag, value in given.items() for word in (flag, value)]]


def _join_notice_args(req):
    """The command line of one `join_notice` request, or its refusal. A
    field the tools server leaves empty is left out; the command checks
    each one against its fixed list.

        {"cmd": "join_notice", "kind": "waits", "browser": "Chrome", "system": "Mac",
         "code": "K7MP4XQD", "since": "21:14"}
        # [stack, "devices", "notice", "--kind", "waits", "--browser", "Chrome", ...]
        {"cmd": "join_notice", "kind": "added", "device": "d-3f9a2c1b", "by": "mac"}
        # [stack, "devices", "notice", "d-3f9a2c1b", "--kind", "added", "--by", "mac", "--json"]
    """
    kind = req.get("kind")
    if kind not in ("waits", "added"):
        return {"error": "'join_notice' requires 'kind': waits or added"}
    args = [str(STACK_BIN), "devices", "notice"]
    if kind == "added":
        if not json_commands.plain_argument(req.get("device")):
            return {"error": "'join_notice' added requires the device's 'id'"}
        args.append(req["device"])
    args += ["--kind", kind]
    names = ("by",) if kind == "added" else ("browser", "system", "code", "since")
    for name in names:
        value = req.get(name) or ""
        if value and not json_commands.plain_argument(value):
            return {"error": f"'join_notice' takes '{name}' as text that does not start with '-'"}
        if value:
            args += [f"--{name}", value]
    return args + ["--json"]


# ── Runs, started here and followed from their logs ─────────────────────
# Every run of a stacklet writes its events to the stacklet's run log on
# this Mac and holds its run lock until it ends (`stack.run_log`,
# `stack.runs`), whoever started it. A caller follows a run from there
# (`stack.live.follow`), so a start from the terminal shows as one from the
# dashboard does, and a caller that went away goes on where it was:
#
#   {"cmd": "up", "stacklet": "photos", "surface": "dashboard", "stream": true}
#       starts `stack up photos` on its own and follows its run. A run of
#       photos that goes on already is followed instead; no second run
#       starts.
#   {"cmd": "follow", "stacklet": "photos", "after": 0, "stream": true}
#       the current or last run's events above `after`, a `result` last
#   {"cmd": "runs", "stream": true}
#       a `run` event for each run going on, then for each that starts;
#       an empty line while there is none, so the caller knows this is alive
#
# Without "stream" the reply stays one line, which is all the tools server
# and the stacker bot read for every other command.

# The commands a caller may follow as a stream.
STREAMED_COMMANDS = {"up", "follow", "runs"}

# How long a run the API started may say nothing before the API ends it. Not
# a limit on the run: one that keeps reporting goes on as long as it needs,
# image pulls and model downloads included. The longest `stack up` stays
# quiet is a hook's command, which the CLI stops itself after 1200 s
# (`ctx.shell` and its siblings in stack/hooks.py; image pulls stop at 600 s,
# health checks at their manifest's timeout). A minute more lets those fire
# first, so the CLI reports its own error, and this only ends a run that
# hangs past all of them. A run started elsewhere is followed, never ended.
STREAM_SILENCE_SECS = 1200 + 60

# How often the `runs` feed says it is alive while no run starts. The
# caller gives up on the API after a few of these are missing.
RUNS_HEARTBEAT_SECS = 30

# How long a started `stack up` may take to begin its run (to take its
# lock). Before that it only reads its configuration.
BEGIN_SECS = 60

# How much of the command's stderr a result written here carries.
STDERR_TAIL_LINES = 5

# Where a run was started, as a refused second run names it ("photos is
# already starting (from the dashboard, ...)"). A caller names itself; a
# word or two, nothing else, because the text lands in that message.
SURFACE = re.compile(r"[a-z][a-z ]{0,29}")
DEFAULT_SURFACE = "host API"

# What a stacklet id looks like, for the requests that name one here.
STACKLET_ID = re.compile(r"[a-z0-9_]+")


def _instance_dir():
    """The instance whose runs are read: STACK_DIR, as the CLI has it."""
    return Path(os.environ.get("STACK_DIR") or REPO_ROOT).expanduser()


class _Start:
    """`stack up <stacklet>`, started on its own, in its own session.

    The command goes on when the caller hangs up: the run's state is in its
    log, not in a connection (ADR-020). Its stdout and stderr go to files,
    read only when it ended before its run began.

        started = _Start("photos", "dashboard")
        started.run()        # the run going on now, or None
        started.outcome()    # the command's result, when there is no run
    """

    def __init__(self, stacklet, surface):
        self.stacklet = stacklet
        self.instance = _instance_dir()
        self._before = follow.current(self.instance, stacklet)
        self._out = tempfile.TemporaryFile()
        self._err = tempfile.TemporaryFile()
        self.proc = subprocess.Popen(
            [str(STACK_BIN), "up", stacklet, "--events"],
            stdin=subprocess.DEVNULL, stdout=self._out, stderr=self._err,
            cwd=str(REPO_ROOT), start_new_session=True,
            env={**os.environ, runs.SURFACE_VARIABLE: surface},
        )
        # Reaped as it ends, whether or not anyone still follows it.
        threading.Thread(target=self.proc.wait, daemon=True).start()

    def run(self):
        """The `run` event's data of the run going on once the command took
        its lock, or of the run that refused it; None when the command
        ended, or did not begin within BEGIN_SECS, without one."""
        deadline = time.monotonic() + BEGIN_SECS
        while self.proc.poll() is None and time.monotonic() < deadline:
            if (run := self._new_run()) is not None:
                return run
            time.sleep(follow.POLL_SECS)
        if (run := self._new_run()) is not None:
            return run
        if self.proc.returncode == runs.EXIT_ALREADY_RUNNING:
            return follow.current(self.instance, self.stacklet)
        return None

    def ours(self):
        """Whether the run going on is this command's: it was not refused."""
        return self.proc.poll() != runs.EXIT_ALREADY_RUNNING

    def outcome(self):
        """The result of a command that began no run: its own, or one that
        says how it ended."""
        self._out.seek(0)
        for line in reversed(self._out.read().decode(errors="replace").splitlines()):
            if (event := Event.from_line(line)) and event.type == RESULT:
                return event
        if self.proc.poll() is None:
            error = f"stack up {self.stacklet} did not begin its run within {BEGIN_SECS} s"
        else:
            error = f"stack up {self.stacklet} ended without a result (exit {self.proc.returncode})"
        return Event.now(1, RESULT, {"error": error, "output": self._tail()})

    def explained(self, result):
        """A result `follow` wrote for this command's run, with what only
        the starter knows: a silent run is ended here, and an ended one
        has an exit code and the end of its stderr."""
        how = result.data.get(follow.STOPPED)
        if not how or not self.ours():
            return result
        what = f"stack up {self.stacklet}"
        if how == follow.SILENT:
            _end(self.proc)
            error = f"{what}: stopped hearing from it for {STREAM_SILENCE_SECS} s, so ended it"
        else:
            try:
                code = self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                return result
            error = f"{what} ended without a result (exit {code})"
        return Event(result.id, RESULT, result.time,
                     {**result.data, "error": error, "output": self._tail()})

    def _new_run(self):
        run = follow.current(self.instance, self.stacklet)
        return run if run is not None and run != self._before else None

    def _tail(self):
        """The last lines the command wrote on stderr: the end of a
        traceback says why it fell over, the rest is progress."""
        self._err.seek(0)
        text = self._err.read().decode(errors="replace").strip()
        return "\n".join(text.splitlines()[-STDERR_TAIL_LINES:])


def _end(proc):
    """Stop a run and everything in its session: politely, then for good."""
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def _surface(req):
    surface = req.get("surface")
    return surface if isinstance(surface, str) and SURFACE.fullmatch(surface) else DEFAULT_SURFACE


def stream_request(req):
    """The reply to a request with "stream": true, each line as it exists.

    A command that does not stream is refused with one line, as any other
    refusal is. `up` and `follow` end with one `result`, the run's own or
    one written for a run that stopped or fell silent. `runs` never ends.
    """
    cmd = req.get("cmd", "")
    if cmd not in STREAMED_COMMANDS:
        allowed = ", ".join(sorted(STREAMED_COMMANDS))
        yield json.dumps({"error": f"'{cmd}' does not stream; only {allowed} do"}) + "\n"
        return
    if cmd == "runs":
        for run in follow.starts(_instance_dir(), heartbeat_secs=RUNS_HEARTBEAT_SECS):
            yield "\n" if run is None else run.to_line()
        return
    sid = req.get("stacklet", "")
    if not isinstance(sid, str) or not STACKLET_ID.fullmatch(sid):
        yield json.dumps({"error": f"'{cmd}' requires a 'stacklet' field with a stacklet id"}) + "\n"
        return
    if cmd == "follow":
        after = req.get("after", 0)
        after = after if isinstance(after, int) else 0
        for event in follow.follow(_instance_dir(), sid, after=after):
            yield event.to_line()
        return
    yield from _up_stream(sid, _surface(req))


def _up_stream(sid, surface):
    """`stack up <sid>` started, then the run's events from its log, a
    `result` last; the command's own result when it began no run."""
    started = _Start(sid, surface)
    if started.run() is None:
        yield started.outcome().to_line()
        return
    silence = STREAM_SILENCE_SECS if started.ours() else None
    for event in follow.follow(started.instance, sid, silence_secs=silence):
        yield (started.explained(event) if event.type == RESULT else event).to_line()


def _send_each(conn, lines, *, to_the_end):
    """Send each line as it comes.

    With `to_the_end`, a caller that hangs up does not stop the reading:
    a run this API started is still followed to its end, so it is still
    ended if it falls silent. Otherwise reading stops with the caller.
    """
    for line in lines:
        try:
            conn.sendall(line.encode())
        except OSError:
            if not to_the_end:
                return
            for _ in lines:
                pass
            return


# How a failed command reports itself over the plaintext protocol, which
# otherwise carries only the CLI's text. Silence here is not neutral: the agent
# reads a usage message as a result and retries the same call forever, which is
# how one mis-parsed search argument became an unbounded tool loop. Appended
# only on failure, so successful output stays byte-identical.
EXIT_MARKER = "stack-exit:"


def _with_exit(text, code):
    """The reply body, plus a status line when the command failed."""
    if not code:
        return text
    if not text.endswith("\n"):
        text += "\n"
    return f"{text}{EXIT_MARKER} {code}\n"


# Options that name a path on the host, with the leading words of the
# commands they do that in (none: every command). This API runs on the host,
# and the agent's lines are written by a model that reads email and web
# pages, so a path would let it read, or file into the memory, any file on
# the Mac. `--from` is a path only to `memory write`: to `photos album` it
# is an album.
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
# option it does not know, so in `photos --x import` the command is `import`,
# in a place the checks do not look. Help runs nothing.
OPTION_REFUSAL = "an option between a stacklet and its command is not allowed"
HELP_OPTIONS = {"-h", "--help"}


def _hides_its_command(args):
    """Whether an option stands where the stacklet's command belongs."""
    return len(args) > 1 and args[1].startswith("-") and args[1] not in HELP_OPTIONS


def _names_a_host_path(args):
    options = set().union(*(names for words, names in HOST_PATH_OPTIONS
                            if args[:len(words)] == words))
    return (any(_sets_option(a, options) for a in args)
            or any(args[:len(c)] == c for c in HOST_PATH_COMMANDS))


def handle_plaintext(line):
    """Run one allowlisted `stack` command in the CLI's text mode.

    The token-lean counterpart to `handle_request`. The agent sends a plaintext
    command line and gets the CLI's normal text output back (no `--json`),
    because its context must stay small. Confined to the agent's command table, the stacklet
    commands the admin allowed in stack.toml included -- never lifecycle ops.

    Every path that is not a command that ran and succeeded reports a non-zero
    status, refusals included. A refusal the caller cannot distinguish from an
    answer is a retry loop waiting to happen.
    """
    args, refusal = agent_command(line, _domain_allow(), _agents_secret(AUDIENCE_KEY))
    if refusal:
        return refusal
    if unmigrated := _unmigrated_after_waiting():
        # 75, EX_TEMPFAIL: the same command succeeds once `stack up` has run them.
        return _with_exit(f"error: the stack is migrating its data ({', '.join(unmigrated)}); "
                          "ask again in a few minutes\n", 75)
    try:
        r = subprocess.run(
            [str(STACK_BIN), *args], capture_output=True, text=True,
            timeout=120, cwd=str(REPO_ROOT),
        )
        return _with_exit(r.stdout or r.stderr or "(no output)\n", r.returncode)
    except subprocess.TimeoutExpired:
        return _with_exit("error: command timed out\n", 124)
    except Exception as e:
        return _with_exit(f"error: {e}\n", 1)


def agent_command(line, domain_allow, audience_key, now=None):
    """The argv the agent's `line` runs, or the refusal it gets: `(args, None)`
    or `(None, reply)`. It decides and runs nothing.

    The line may start with the people in the agent's room, signed by its
    runtime with `audience_key` (`stack.agent_audience`). An example is
    `audience bart,marge:<expiry>:<mac> memory find gift`. A memory read
    then runs with `--audience bart,marge`, and without a valid signature
    it is refused. `now`
    is the time the signature is checked at, the clock's when None.

        agent_command(f"audience {sign(['marge'], key, now=t)} memory find gift",
                      [["memory", "find"]], key)
        # (["memory", "find", "--audience", "marge", "gift"], None)
    """
    try:
        args = shlex.split(line)
    except ValueError as e:
        return None, _with_exit(f"error: could not parse command ({e})\n", 2)
    now = time.time() if now is None else now
    signed, args = take_signed_audience(args)
    confirmation, args = take_confirmation(args)
    # SAFETY: every rule below reads, and the API runs, the words the
    # command gets. The CLI takes `--json` out wherever it stands, so a
    # `--json` between a command's words would hide them from the rules.
    args = plugin_words(args)
    # SAFETY: the audience comes from the runtime's signature alone. A value
    # that the agent's line made up, changed or kept too long names nobody.
    audience = signed_audience(signed, audience_key, now=now)
    if not args:
        return None, _with_exit("error: empty command\n", 2)
    if _hides_its_command(args):
        return None, _with_exit(f"error: {OPTION_REFUSAL}\n", 126)
    if _names_a_host_path(args):
        return None, _with_exit(f"error: {HOST_PATH_REFUSAL}\n", 126)
    if not any(args[:len(p)] == p for p in domain_allow):
        allowed = ", ".join(" ".join(p) for p in domain_allow)
        return None, _with_exit(
            f"error: '{' '.join(args[:2])}' is not allowed. Allowed: {allowed}\n", 126,
        )
    # SAFETY: a memory read without the room's people would be the admin's
    # view, which reads every person's own notes.
    # SAFETY: a list with open items goes only after the person said yes,
    # which only the agent's runtime can sign.
    refusal = (audience_refusal(args, audience) or sender_refusal(args)
               or schedule_refusal(args, domain_allow)
               or delete_refusal(args, confirmation, audience_key, now=now))
    if refusal:
        return None, _with_exit(f"error: {refusal}\n", 126)
    return with_audience(args, audience), None


# ── Callers and their tokens ───────────────────────────────────────────────
#
# The one place that knows about tokens. Each surface opens to the tokens of
# its callers, read from the secret store as `stack up` wrote them.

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


def admit(data):
    """The caller and the request without its token.

    None when the token opens nothing on the request's surface. The log then
    has a line. The caller follows only from the token that matched.

    The format decides the surface once, here. A JSON object carries the
    token in its field `token`. A plaintext line starts with `token <value> `
    before the command. No reply and no log line can repeat the token,
    because what comes back no longer holds it. The comparison takes constant
    time, and a token the secret store does not have matches nothing.

        admit('{"cmd": "list", "token": "<core\'s>"}')    (TOOLS, {"cmd": "list"})
        admit("token <the agent's> memory find tent")     (AGENT, "memory find tent")
        admit('{"cmd": "list"}')                           None
        admit("token <core's> memory find tent")          None
    """
    if data.startswith("{"):
        surface, request = JSON, _json_object(data)
        token = request.pop("token", None) if request is not None else None
    else:
        word, token, request = (data.split(None, 2) + ["", ""])[:3]
        surface, token = PLAINTEXT, token if word == TOKEN_WORD else None
    caller = next((c for c, secret in SURFACE_CALLERS[surface].items() if _matches(token, *secret)), None)
    if request is not None and caller:
        return caller, request
    # The log is a file on the Mac: it names the refusal, never a token.
    print(f"host API: refused a {surface} request without its caller's token",
          file=sys.stderr, flush=True)
    return None


def _json_object(data):
    """`data` parsed, when it is a JSON object; None when it is not."""
    try:
        request = json.loads(data)
    except json.JSONDecodeError:
        return None
    return request if isinstance(request, dict) else None


def _matches(token, stacklet, name):
    """Whether `token` is `stacklet`'s secret `name`, compared in constant
    time. A secret that is missing or empty matches nothing."""
    expected = _secret(stacklet, name)
    return (isinstance(token, str) and isinstance(expected, str) and bool(expected)
            and hmac.compare_digest(token.encode(), expected.encode()))


def _agents_secret(name):
    """The agent stacklet's secret `name`, "" before `stack up agent` made it."""
    value = _secret("agent", name)
    return value if isinstance(value, str) else ""


def _secret(stacklet, name):
    """`stacklet`'s secret `name` as the secret store holds it now, or None."""
    return TomlSecretStore(_instance_dir() / ".stack" / "secrets.toml").all().get(f"{stacklet}__{name}")


def _token_refusal(data):
    """The refusal in the request's own format; plaintext exits 126 as the
    allowlist's refusals do."""
    if data.startswith("{"):
        return json.dumps({"error": TOKEN_REFUSAL}) + "\n"
    return _with_exit(f"error: {TOKEN_REFUSAL}\n", 126)


# ── Connections ────────────────────────────────────────────────────────────

def handle_client(conn):
    """Handle a single client connection; the reply mirrors the request format.

    Nothing runs before `admit` has seen the caller's token."""
    try:
        chunks = []
        while True:
            chunk = conn.recv(4096)
            if not chunk:
                break
            chunks.append(chunk)
            if b"\n" in chunk:
                break

        data = b"".join(chunks).decode().strip()
        if not data:
            return

        admitted = admit(data)
        if admitted is None:
            conn.sendall(_token_refusal(data).encode())
            return

        # Consumer-driven output: a JSON envelope gets a JSON reply (the ops
        # tools); a plaintext command line gets plaintext (the agent).
        caller, request = admitted
        if caller == AGENT:
            conn.sendall(handle_plaintext(request).encode())
        elif caller == RUNNER and (refusal := json_commands.runner_refusal(request)):
            conn.sendall((json.dumps({"error": refusal}) + "\n").encode())
        elif request.get("stream"):
            _send_each(conn, stream_request(request), to_the_end=request.get("cmd") == "up")
        else:
            answer = handle_request(request)
            answer = json_commands.runner_answer(request, answer) if caller == RUNNER else answer
            conn.sendall((json.dumps(answer) + "\n").encode())
    except Exception as e:
        try:
            conn.sendall(json.dumps({"error": str(e)}).encode() + b"\n")
        except Exception:
            pass
    finally:
        conn.close()


def _running_commit() -> str:
    """The checkout's commit as this process starts, as `stack up` stamps a
    container (`git rev-parse --short HEAD`); "unknown" outside a git tree."""
    try:
        r = subprocess.run(["git", "-C", str(REPO_ROOT), "rev-parse", "--short", "HEAD"],
                           capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return r.stdout.strip() if r.returncode == 0 else "unknown"


def main():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((API_HOST, API_PORT))
    sock.listen(5)

    running = True

    def shutdown(*_):
        nonlocal running
        running = False
        sock.close()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    print(f"famstack API listening on {API_HOST}:{API_PORT}", file=sys.stderr)
    # The commit this process runs, for core's start to compare with the
    # checkout: launchd starts it again on its own, from whatever is on disk.
    host_api.record_start(_instance_dir(), _running_commit())
    # The scheduler runs in this process: the one host service that runs the
    # stack CLI, on request and on time.
    # A stack.toml that does not parse stops the API with its one line, not a
    # traceback that launchd's restarts repeat: the stack would otherwise run
    # the schedule against the default data folder.
    try:
        stop_scheduler = scheduler.start(Path(os.environ.get("STACK_DIR") or REPO_ROOT).expanduser())
    except StackTomlUnreadable as unreadable:
        sock.close()
        print(f"famstack API not started: {unreadable}", file=sys.stderr)
        sys.exit(1)

    while running:
        try:
            conn, _ = sock.accept()
            t = threading.Thread(target=handle_client, args=(conn,), daemon=True)
            t.start()
        except OSError:
            break

    stop_scheduler.set()
    print("famstack API stopped", file=sys.stderr)


if __name__ == "__main__":
    main()
