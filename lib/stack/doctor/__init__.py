"""Diagnose an instance: say what is wrong, and what to type to fix it.

`stack status` answers "is it up?". When the answer is "no", it stops there.
Finding out *why* meant reading container logs, running `docker inspect`,
querying a service's database, and diffing that against stack.toml by eye.

WHY THE CHECKS ARE GENERIC
    Nothing here knows what Matrix is. The drift above is caught by
    comparing a container's actual environment against what stack.toml
    renders *now* - which finds the same class of bug for Paperless,
    Forgejo, or any stacklet added later, including ones that do not exist
    yet. A check that hardcodes one service's schema only ever finds that
    service's bugs, and belongs to that stacklet, not here.

This module is pure: it takes gathered facts and returns findings. All I/O
(docker inspect, reading config) lives in the caller, so every rule below
is unit-testable without a running instance.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

ERROR = "error"
WARN = "warn"
INFO = "info"

# Environment keys every container gets from the image or the runtime, not
# from stack.toml. Comparing them produces noise, never a real finding.
_RUNTIME_KEYS = frozenset({
    "PATH", "HOSTNAME", "HOME", "TERM", "LANG", "LC_ALL",
    "PYTHON_VERSION", "PYTHONUNBUFFERED", "GPG_KEY",
    # Stamped per container so staleness can be detected. It differs by
    # design after any commit, and check_stale_code reports that.
    "STACK_COMMIT",
})


@dataclass(frozen=True)
class Finding:
    """One diagnosis. `fix` is a command the reader can run verbatim."""

    level: str
    title: str
    detail: str
    fix: str

    @property
    def is_error(self) -> bool:
        return self.level == ERROR


def env_drift(expected: dict, actual: dict, ignore: frozenset = _RUNTIME_KEYS) -> list[str]:
    """Config keys whose live value is not what compose would set today.

    `expected` is what `docker compose config` resolves for that service:
    its `env_file` and its `environment:` block, interpolated. That is the
    only honest expectation, because it is literally what a fresh
    container would receive.

    Comparing against the stacklet's rendered env instead produced false
    positives that no `stack up` could ever clear, in three flavours. The
    rendered env is the whole set for the project, so every variable a
    service was never given looked missing, and watchtower appeared to
    have 36 problems. An image's own defaults are not ours to change, so
    gotenberg reported a TZ error whose suggested fix provably did
    nothing. And a compose file that deliberately overrides a value, a
    container path where the host has a host path, a service name where
    the host has a LAN URL, reported that override as drift forever.

    Returns key names only, never values - this environment carries admin
    passwords, API tokens and database credentials, and a diagnostic that
    prints them turns a config warning into a credential leak in whatever
    log or issue tracker the output gets pasted into.
    """
    drifted = []
    for key, value in expected.items():
        if key in ignore or key not in actual:
            continue
        if actual[key] != str(value):
            drifted.append(key)
    return sorted(drifted)


def check_env_drift(stacklet: str, container: str, drifted: list[str]) -> Finding | None:
    """A running container carrying superseded config."""
    if not drifted:
        return None
    return Finding(
        level=ERROR,
        title=f"{container} is running superseded config",
        detail=(
            f"{len(drifted)} setting(s) differ from what stack.toml renders now: "
            + ", ".join(drifted)
            + ". The container keeps its environment from creation time, so "
            "editing stack.toml alone changes nothing until it is recreated."
        ),
        fix=f"stack up {stacklet}",
    )


def check_exited(stacklet: str, container: str, exit_code: int, since: str) -> Finding | None:
    """A container that stopped and stayed stopped.

    `stack status` reports the stacklet as failing without naming which
    container died or when, which is the difference between a one-line fix
    and a log-reading session.
    """
    if exit_code == 0:
        return None
    return Finding(
        level=ERROR,
        title=f"{container} exited ({exit_code})",
        detail=f"Stopped {since} and has not come back.",
        fix=f"stack logs {stacklet}",
    )


def check_env_in_trees(paths: list[Path]) -> list[Finding]:
    """Settings that an older release rendered into a stacklet's folder.

    Containers mount these folders, and the files hold passwords. The next
    render of any stacklet moves them (`stack.env_file.save`)."""
    if not paths:
        return []
    return [Finding(
        level=WARN,
        title="rendered settings lie in folders that containers can read",
        detail=(f"{', '.join(map(str, paths))}. An older release wrote them. "
                "The next start of any stacklet moves them to .stack/env/."),
        fix="stack restart core",
    )]


def check_stopped(stacklets: list[str]) -> Finding:
    """Stacklets the admin stopped with `stack down`. Not an error: the
    containers are exited on purpose, and `stack up` starts them again."""
    return Finding(
        level=WARN,
        title=f"Stopped by stack down: {', '.join(stacklets)}",
        detail="These stacklets stay stopped until the admin starts them.",
        fix="stack up",
    )


def check_missing_secrets(stacklet: str, missing: list[str]) -> Finding | None:
    """A stacklet whose declared credentials were never provisioned.

    Secrets are minted by `on_install_success`, which runs once, on the
    first install. A stacklet that grows a new credential later leaves
    every existing instance without it: the hook has already run and
    will not run again, so the gap is permanent and silent. `memory`
    did exactly that, and the symptom reached the operator as a vault
    write failing with "Forgejo credentials missing" on a stack whose
    containers were all green.

    Generic on purpose, in the spirit of the rest of this module: the
    stacklet says which keys it cannot work without (`required_secrets`
    in its manifest) and the caller says which are absent. Nothing here
    knows what a Forgejo token is, so the same rule covers whatever
    credential the next stacklet adds.

    Names only, never values - see `env_drift`.
    """
    if not missing:
        return None
    return Finding(
        level=ERROR,
        title=f"{stacklet} is missing credentials it needs",
        detail=(
            ", ".join(missing)
            + " declared as required but absent from the secret store. "
            "These are provisioned once, during install, so a stacklet "
            "installed before it started needing one never gets it."
        ),
        fix=f"stack setup {stacklet}",
    )


def check_stale_code(stacklet: str) -> Finding:
    """A stacklet started from code older than the code on disk.

    Not a fault, a gap: someone updated the sources and the stacklet
    still runs what it was started with. Nothing else reports it,
    because from Docker's side nothing is wrong.
    """
    return Finding(
        title=f"{stacklet} is running code from before the last update",
        detail=(
            "It was started from an earlier commit than the one checked out. "
            "New code on disk is not new code running until it is restarted."
        ),
        fix=f"stack restart {stacklet}",
        level=WARN,
    )


def check_stale_host_api() -> Finding:
    """Core's host API started from code older than the code on disk.

    launchd keeps the process running across an update, so the new
    containers talk to the old host API until core restarts it. Reported
    in place of core's stale-code finding: the fix is the same.
    """
    return Finding(
        title="the famstack API is running code from before the last update",
        detail=(
            "Core's process on the Mac started from an earlier commit than "
            "the one checked out. Restarting core restarts it."
        ),
        fix="stack restart core",
        level=WARN,
    )


def check_migrations(stacklet: str, pending: list[tuple[str, str]],
                     failed: dict[str, str], newer: list[str],
                     stale: bool = False) -> list[Finding]:
    """Migrations the stacklet's data has not had, or had from a newer release.

    `pending` pairs each waiting migration's key with its summary, which
    is the preview of what the next `stack up` changes. `failed` maps the
    key of one that raised to its recorded error; it is pending as well
    and reported once, as the error. `newer` names migrations applied
    here that this checkout does not ship: older code is reading data a
    newer release changed. `stale` says the stacklet runs code from before
    the last update: its migrations then run at `stack restart`, which
    applies the release (with `--with-snapshot`, after a snapshot).
    """
    start = f"stack restart {stacklet}" if stale else f"stack up {stacklet}"
    findings = [Finding(
        level=ERROR,
        title=f"migration {key} failed",
        detail=failed[key] or "No error was recorded.",
        fix=start,
    ) for key in failed]
    waiting = [(key, summary) for key, summary in pending if key not in failed]
    if waiting:
        findings.append(Finding(
            level=WARN,
            title=f"{stacklet} has data migrations waiting",
            detail="; ".join(f"{key}: {summary}" for key, summary in waiting)
                   + ". They run on the next start.",
            fix=start,
        ))
    if newer:
        findings.append(Finding(
            level=WARN,
            title=f"{stacklet} data was migrated by a newer release",
            detail=(f"{', '.join(newer)} ran here, and this checkout does not ship "
                    "them. This code reads the migrated data as it finds it."),
            fix="stack update",
        ))
    return findings


def check_release(position: str, latest: str, up_to_date: bool) -> Finding | None:
    """Whether a newer release exists than the one this checkout is on.

    Read from the tags this clone already has, because doctor does not
    reach the network: it is run often, and often on an instance whose
    problem is that something is unreachable. So the answer is only as
    fresh as the last fetch, and the detail says so rather than implying
    authority it does not have.

    A warning, not an error. Being a release behind breaks nothing, and
    doctor's exit code gates scripts.
    """
    if not latest or up_to_date:
        return None
    return Finding(
        level=WARN,
        title=f"a newer release is available: {latest}",
        detail=(
            f"This checkout is at {position}. Tags are read from this clone, "
            f"so the newest release may be newer still."
        ),
        fix="stack update",
    )


def check_language(core_language: str, ai_language: str) -> Finding | None:
    """Whether the family's language, `[core] language`, is set.

    Installs from before the installer wrote it have none. Everything that
    reads the family language then falls back to `[ai] language`, the
    language the stack speaks to you, which may be a different one: the
    bots, the document categories and transcription follow the voice.
    A `[core] language` different from `[ai] language` is a valid setup
    and not reported.
    """
    if core_language:
        return None
    fallback = ai_language or "en"
    return Finding(
        level=WARN,
        title="no family language set",
        detail=(f"stack.toml has no `language` under [core]. The bots, document "
                f"tags and transcription fall back to \"{fallback}\""
                + (", the language of the voice under [ai]." if ai_language else ".")),
        fix=(f'add language = "{fallback}" under [core] in stack.toml (or the '
             f"language your family reads), then restart what is running: "
             f"stack restart <id>..."),
    )


def check_admins(users: list[dict]) -> Finding | None:
    """Whether one of `users`, the people in users.toml, is an admin.

    Without one the chat's server room runs no command that changes
    something. No people at all is an instance before its setup, and no
    finding.
    """
    if not users or any(user.get("role") == "admin" for user in users):
        return None
    return Finding(
        level=WARN,
        title="no admin is configured",
        detail=("Nobody in users.toml has the role admin, so nobody can start or stop "
                "a stacklet from the chat."),
        fix='set role = "admin" for a person in users.toml, then run: stack up core',
    )


# What the Whisper server keeps loaded, measured on a 16 GB Mac.
WHISPER_RESIDENT = "1.6 GB"


def check_speech(speech_at_install: bool, ai_set_up: bool, speech) -> Finding | None:
    """Whether a small Mac keeps speech on without a stored choice.

    `speech_at_install` is the memory profile's (`stack.profile`): a fresh
    install on a Mac where it is false stores `[ai] speech = false`. An
    instance installed before that has no `speech` key, and an update
    changes nothing the family uses, so its speech stays on; this says what
    that costs and how to turn it off. `speech` is the stored value, None
    when there is none. A stored value, true or false, is the admin's
    choice and is not reported.
    """
    if speech_at_install or not ai_set_up or speech is not None:
        return None
    return Finding(
        level=WARN,
        title="speech is on, on a Mac with less than 24 GB of memory",
        detail=(f"The speech-to-text server keeps about {WHISPER_RESIDENT} loaded. On a "
                f"16 GB Mac, documents then take longer to read, and other services "
                f"move to swap. With speech off, voice messages are kept but not "
                f"transcribed, and the stack gives no spoken answers."),
        fix=("add speech = false under [ai] in stack.toml to turn speech off, or "
             "speech = true to keep it and silence this warning"),
    )



def check_ai_key(shown: dict) -> list[Finding]:
    """What the key of famstack's oMLX says, from `stack ai key show`'s
    answer `shown`: `{"managed": True, "placeholder": True, "matches": True}`.

    The AI stacklet reads famstack's oMLX's settings file, the key's owner,
    and answers without the key; doctor imports no stacklet. Two findings:

    - `placeholder`: the file holds the shared key `local`. An update
      keeps it, because apps on other computers send it, so this names it
      on every run, with the command that gives oMLX a key of its own.
    - not `matches`: `[ai] openai_key`, the stack's copy, is another key,
      so every stacklet that uses the AI gets 401. An error.

    An answer for a server the stack does not manage, or an error (a
    settings file that is not JSON, which `stack up ai` names), gives none.
    """
    if not shown.get("managed") or "error" in shown:
        return []
    found = []
    if shown.get("placeholder"):
        found.append(Finding(
            level=WARN,
            title="famstack's AI uses the shared key 'local'",
            detail=("Every device at home can use the AI and its admin pages with this "
                    "key: on port 42060 of this Mac in port mode, and at "
                    "openai.<domain> in domain mode. A new key stops that. Apps on other "
                    "computers that use the AI then need the new key too."),
            fix="stack ai key new",
        ))
    if shown.get("matches") is False:
        found.append(Finding(
            level=ERROR,
            title="the stack sends the AI another key than famstack's oMLX holds",
            detail=("[ai] openai_key in stack.toml is not the key in famstack's oMLX "
                    "settings, so every stacklet that uses the AI gets 401 (Invalid API "
                    "key). `stack up ai` gives [ai] the key oMLX holds; `stack ai key "
                    "new` makes a new key for both."),
            fix="stack up ai",
        ))
    return found

# Seconds without a check before the scheduler counts as stopped: four ticks.
SCHEDULER_SILENT = 120
_SLEEP = re.compile(r"^\s*sleep\s+(\d+)(.*)$", re.MULTILINE)


def check_scheduler(heartbeat: datetime | None, now: datetime, *, core_running: bool,
                    missed: list[str]) -> list[Finding]:
    """Whether scheduled commands run: the scheduler checks, and none were missed.

    The scheduler runs inside core's API service and notes every check.
    `missed` names the entries with a due time in the last day whose grace
    passed without a run that worked. That has one of three
    causes: the Mac was asleep, the scheduler was down, or every try of a
    one-off failed. The run log tells which, because each failed try has its
    own line. A scheduler that stopped is otherwise noticed only when a
    reminder does not come.
    """
    findings = []
    if core_running and (heartbeat is None or (now - heartbeat).total_seconds() > SCHEDULER_SILENT):
        last = f"It last checked at {heartbeat:%Y-%m-%d %H:%M}." if heartbeat else "It never checked."
        findings.append(Finding(
            level=ERROR, title="the scheduler is not running",
            detail=f"Scheduled commands do not run. {last} It runs inside core's API service.",
            fix="stack restart core"))
    if missed:
        findings.append(Finding(
            level=WARN, title=f"{len(missed)} scheduled run(s) missed in the last day",
            detail=(f"No run worked within the grace: {', '.join(sorted(set(missed)))}. "
                    "The Mac was asleep, the scheduler was down, or every try failed. "
                    "`stack core schedule log` shows the failed tries."),
            fix="stack core schedule log"))
    return findings


def check_sleep(pmset: str) -> Finding | None:
    """Whether the Mac goes to sleep on its own (`pmset -g`).

    Nothing runs while it sleeps: no scheduled command, no bot, no chat.
    `caffeinate` holding it awake shows as "sleep prevented by"; that ends
    with the process, so the setting still counts.
    """
    m = _SLEEP.search(pmset or "")
    if not m or int(m[1]) == 0:
        return None
    held = " Something keeps it awake right now, but only while that runs." \
        if "prevented by" in m[2] else ""
    return Finding(
        level=WARN, title=f"this Mac sleeps after {m[1]} minute(s) without use",
        detail=("While it sleeps nothing runs: scheduled commands, the bots, the chat server."
                + held),
        fix="sudo pmset -a sleep 0")


# How long a run from a screen may go on before doctor names it: a first
# start with its image downloads takes a few minutes; past this it holds
# up every other run for longer than anyone expects.
RUN_LONG_SECS = 5 * 60


def check_run(holder: dict | None, described: str, now: datetime) -> Finding | None:
    """The run that holds the stack now, when every other run may wait for
    it for long: one from a terminal, which may wait for an answer there,
    or one that has gone on for more than `RUN_LONG_SECS`.

    `holder` is what that run wrote into the stack's lock (`stack.runs`),
    None when no run goes on; `described` says it in a few words
    (`runs.describe`); `now` is aware. A short run from a screen is no
    finding: runs go one at a time, and the others wait for it as they
    should.
    """
    if holder is None:
        return None
    try:
        started = datetime.fromisoformat(holder.get("started", ""))
    except ValueError:
        started = now
    long = (now - started).total_seconds() > RUN_LONG_SECS
    if holder.get("surface") != "terminal" and not long:
        return None
    pid = holder.get("pid")
    why = ("It has gone on for more than five minutes. " if long else
           "It was started in a terminal and may wait for an answer there. ")
    return Finding(
        level=WARN, title=f"a run goes on: {described}",
        detail=why + "Every other start, stop, restart and update waits until it has ended.",
        fix=f"ps -p {pid} -o command=" if pid else "")


def check_endpoint(name: str, url: str, reachable: bool) -> Finding | None:
    """A configured endpoint that does not answer.

    Covers the AI backend in particular: pointing at a self-hosted model
    that is switched off fails deep inside a bot, as a timeout with no
    mention of the endpoint.
    """
    if reachable or not url:
        return None
    return Finding(
        level=WARN,
        title=f"{name} endpoint is not answering",
        detail=f"Configured as {url}, but it did not respond.",
        fix="tests/e2e/stacktests ai   # check or switch the backend",
    )


def check_oidc(providers: list[str], clients: dict[str, bool],
               running: set[str]) -> list[Finding]:
    """Single sign-on that is set up on one side only.

    A client's `{oidc_*}` variables render empty both when there is no
    provider and when the provider has not registered it yet, and either
    way the service shows only its own login. The first is a choice, the
    second a gap. `providers` are the stacklets declaring
    `[oidc_provider]` in discovery order, `clients` maps each stacklet
    declaring `[oidc]` to whether its credentials are stored, `running`
    names the stacklets with containers.

    A provider that is not running raises nothing: an extension in the
    directory is not yet a decision to use it.
    """
    findings: list[Finding] = []
    if len(providers) > 1:
        used, ignored = providers[0], ", ".join(providers[1:])
        findings.append(Finding(
            level=WARN,
            title="more than one stacklet provides single sign-on",
            detail=f"{used} is used, {ignored} is ignored. Only the first "
                   "stacklet that declares [oidc_provider] is used.",
            fix=f"remove [oidc_provider] from {ignored}",
        ))
    if not providers or providers[0] not in running:
        return findings
    provider = providers[0]
    for stacklet, registered in sorted(clients.items()):
        if registered or stacklet not in running:
            continue
        findings.append(Finding(
            level=WARN,
            title=f"{stacklet} has no single sign-on yet",
            detail=f"It declares [oidc] and {provider} provides OpenID "
                   f"Connect, but {provider} has not registered it, so "
                   f"{stacklet} shows only its own login. Registration "
                   f"runs on `stack up {provider}`; then run "
                   f"`stack up {stacklet}` to apply the credentials.",
            fix=f"stack up {provider}",
        ))
    return findings


def diagnose(stacklets, expected_env, containers_for, container_env,
             *, missing_secrets=None, stale=(), stale_host_api=False,
             migrations=None, stopped=frozenset()) -> list[Finding]:
    """Run every check across the given stacklets.

    The collaborators are injected, not imported. The whole walk is then
    testable with plain dicts: no Docker, no instance. Each collaborator
    is a callable that takes a stacklet id or a container name and
    returns facts.

    `expected_env` takes a *container* name and returns what compose
    would give that service now. An empty answer means the question could
    not be asked. Doctor then reports no drift, not a guess.

    `missing_secrets` is optional. A caller with no secret store still
    gets the container checks.

    `stale` names the running stacklets started from code older than the
    code on disk. Only a caller with a git checkout can work that out.
    `stale_host_api` says core is stale because of its host API, which is
    then the one named.

    `stopped` names the stacklets `stack down` stopped. Their exited
    containers are no finding.

    `migrations`, when given, takes a stacklet id. It returns the
    `check_migrations` arguments after the id.
    """
    findings: list[Finding] = []
    for stacklet in stacklets:
        # Before the containers: a stacklet without any is stale too.
        if stacklet in stale and stacklet == "core" and stale_host_api:
            findings.append(check_stale_host_api())
        elif stacklet in stale:
            findings.append(check_stale_code(stacklet))

        containers = containers_for(stacklet)
        if not containers:
            # Nothing running means the stacklet is not part of this
            # instance, so its missing credentials are not yet a problem.
            continue

        if missing_secrets:
            found = check_missing_secrets(stacklet, missing_secrets(stacklet))
            if found:
                findings.append(found)

        if migrations:
            findings += check_migrations(stacklet, *migrations(stacklet),
                                         stale=stacklet in stale)

        for container in containers:
            name = container["name"]
            if container["state"] != "running":
                found = (None if stacklet in stopped else
                         check_exited(stacklet, name, container["exit_code"], container["since"]))
                if found:
                    findings.append(found)
                # A stopped container's environment says nothing useful.
                continue

            expected = expected_env(name)
            if expected:
                drifted = env_drift(expected, container_env(name))
                found = check_env_drift(stacklet, name, drifted)
                if found:
                    findings.append(found)
    return findings


def summarise(findings: list[Finding]) -> str:
    """One line for the reader who only wants the verdict."""
    if not findings:
        return "No problems found."
    errors = sum(1 for f in findings if f.is_error)
    warns = len(findings) - errors
    parts = []
    if errors:
        parts.append(f"{errors} error{'s' if errors != 1 else ''}")
    if warns:
        parts.append(f"{warns} warning{'s' if warns != 1 else ''}")
    return ", ".join(parts) + "."
