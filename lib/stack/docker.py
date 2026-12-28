"""Docker operations for the stacklet framework.

Encapsulates all Docker Compose interactions: starting, stopping,
health checking, and network management. The Stack class and CLI
commands use this instead of calling subprocess directly.

All Docker commands are routed through a configured runtime context
(default: orbstack on macOS). This ensures famstack never accidentally
creates containers in Docker Desktop while listing from OrbStack or
vice versa. Set [core] runtime in stack.toml to override.

Keeping Docker operations in one place means:
  - Testing can mock this module instead of subprocess
  - A future podman backend swaps this file, nothing else changes
  - Error handling for Docker issues is consistent
"""
from __future__ import annotations

import json
import platform
import subprocess
import time
from functools import cache
from pathlib import Path


@cache
def _ssl():
    """The health probes' TLS context, made on first use: building it and
    importing the HTTP modules cost ~30 ms of every `stack` command, and
    most commands never probe."""
    import ssl
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context

# Set by init_runtime(), used by _docker() for every command.
_context: str | None = None
# The runtime prefer_runtime() asked for, picked on the first docker command.
_preferred: str | None = None


def prefer_runtime(preferred: str = "orbstack") -> None:
    """Pin docker commands to `preferred`, asking Docker only when one runs.

    `init_runtime` asks Docker for its contexts, ~55 ms; most `stack`
    commands never run a docker command, so they should not pay for it.
    """
    global _preferred
    _preferred = preferred


def active_context() -> str | None:
    """The context docker commands are pinned to, picking it if still open."""
    global _preferred
    if _preferred is not None and _context is None:
        preferred, _preferred = _preferred, None
        init_runtime(preferred)
    return _context


def _docker(*args, **kwargs) -> subprocess.CompletedProcess:
    """Run a docker command, pinned to the configured context."""
    cmd = ["docker"]
    context = active_context()
    if context:
        cmd += ["--context", context]
    cmd += list(args)
    return subprocess.run(cmd, **kwargs)


def _compose(compose_file: str | Path, env_file: Path, *args: str,
             env: dict | None = None, **kwargs) -> subprocess.CompletedProcess:
    """Run `docker compose <args>` for one stacklet, with its rendered settings.

    `env_file` is `stack.env_file.located(...)`. `--env-file` gives its
    values to the `${VAR}` of the compose file. `STACK_ENV_FILE` is its path,
    for a service that takes all of them (`env_file: ${STACK_ENV_FILE}`).

    A stacklet that was never rendered has no file. Compose refuses a named
    file that is missing, so the option is left out for a stop or a log.
    `up` always names it, because containers must not start with empty
    settings.
    """
    named = ["--env-file", str(env_file)] if args[0] == "up" or Path(env_file).is_file() else []
    return _docker("compose", *named, "-f", str(compose_file), *args,
                   env={**__import__("os").environ, **(env or {}), "STACK_ENV_FILE": str(env_file)}, **kwargs)


def compose(compose_file: str | Path, env_file: Path, *args: str) -> tuple[int, str, str]:
    """Run a docker compose command. Returns (exit_code, stdout, stderr)."""
    result = _compose(compose_file, env_file, *args, capture_output=True, text=True, timeout=300)
    return result.returncode, result.stdout, result.stderr


def _own_project(compose_file: str | Path) -> str | None:
    """The Compose project `stack-<id>`, when the compose file names it.

    Only that project holds the containers of this stacklet and no others. A
    file without a name runs in a project named after its folder, and any
    other compose file in a folder of that name shares it. None for such a
    file, and for a file that cannot be read, which Compose then reports.
    """
    path = Path(compose_file)
    own = f"{_PROJECT_PREFIX}{path.parent.name}"
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return None
    names = [line.removeprefix("name:").split("#")[0].strip().strip("\"'")
             for line in lines if line.startswith("name:")]
    return own if names == [own] else None


# What to change in the compose file of an extension written for 0.5.
OLD_ENV_ENTRY = ("The stack no longer writes .env beside the compose file. "
                 "Write env_file: ${{STACK_ENV_FILE}} in {}")


def compose_up(compose_file: str | Path, env_file: Path, env: dict | None = None,
               services: list[str] | None = None) -> tuple[int, str]:
    """Start containers, always force-recreating. Returns (exit_code, error_output).

    `services` names the services to recreate. Without it, every service of
    the file is recreated. Core's refresh (`stack.core_refresh`) names only
    the containers whose values changed, because the others keep running.

    `--remove-orphans` removes the container of a service that left the
    file, also when `services` names others. A service that a profile
    switches off is still in the file, and its container stays. The flag is
    left out when the stacklet does not have the project to itself
    (`_own_project`), because it would remove containers of others.

    `--force-recreate` is unconditional, because compose's service-config
    hash does not cover env_file *contents*. A plain `up -d` does not see
    tokens or settings rendered for a stacklet between runs, and
    leaves running containers on the old env. `stack up` is a deliberate
    user action. Bouncing healthy containers is an acceptable cost for a
    reliable config-propagation contract.

    Selecting no services at all is success, not failure. Compose exits 1
    with "no service selected" when COMPOSE_PROFILES excludes every service
    in the file. That is an empty selection, not a service that refused to
    start. As an error, it would keep a stacklet with only optional
    containers from finishing setup. What depends on it would stay blocked.

    A compose file that still names `.env` beside it fails. The error output
    then says what to write in its place.
    """
    orphans = ["--remove-orphans"] if _own_project(compose_file) else []
    result = _compose(
        compose_file, env_file, "up", "-d", *orphans, "--force-recreate", *(services or ()),
        env=env, capture_output=True, text=True, timeout=300)
    if result.returncode != 0 and (result.stderr or "").strip() == "no service selected":
        return 0, ""
    if f"{Path(compose_file).parent.name}/.env not found" in (result.stderr or ""):
        return result.returncode, f"{result.stderr.rstrip()}\n{OLD_ENV_ENTRY.format(compose_file)}"
    return result.returncode, result.stderr


def compose_stop(compose_file: str | Path, env_file: Path) -> tuple[int, str]:
    """Stop containers without removing them. Returns (exit_code, output).

    Stops the project by its name, because a release can drop a service
    whose container runs. With a file, Compose stops only the services in it.
    With `-p` and no file, Compose reads neither the working directory nor
    `COMPOSE_FILE`.

    A stop by name exits 0 when the project does not exist. Therefore a
    stacklet without a project of its own (`_own_project`) stops by its file.
    """
    project = _own_project(compose_file)
    if project is None:
        code, stdout, stderr = compose(compose_file, env_file, "stop")
        return code, (stdout + stderr).strip()
    result = _docker("compose", "-p", project, "stop", capture_output=True, text=True, timeout=300)
    return result.returncode, (result.stdout + result.stderr).strip()


def compose_down(compose_file: str | Path, env_file: Path) -> tuple[int, str]:
    """Stop and remove containers + volumes. Returns (exit_code, output)."""
    code, stdout, stderr = compose(compose_file, env_file, "down", "-v", "--remove-orphans")
    return code, (stdout + stderr).strip()


def compose_pull(compose_file: str | Path, env_file: Path, env: dict | None = None) -> None:
    """Pull the images a compose file names that are not here yet. Streams output.

    Only missing images: when every image is present this asks no
    registry, so it costs nothing on a restart and works offline. Newer
    versions of present images are Watchtower's job. Services built from
    a Dockerfile are left to `compose_build`.
    """
    _compose(compose_file, env_file, "pull", "--policy", "missing", "--ignore-buildable",
             env=env, timeout=600)


def compose_build(compose_file: str | Path, env_file: Path, env: dict | None = None) -> int:
    """Build images on current base images. Stream output and return the exit code.

    Without `--pull` the build cache keeps the base image it first pulled
    for good, and Watchtower does not update built images, so the base
    would never be patched. With it, a new base means a rebuild and an
    unchanged one costs a registry lookup. Offline the pull fails, and
    the build runs again from what is cached. Both builds failing must
    stop startup, not reuse an old image under a new source stamp.
    """
    pulled = _compose(compose_file, env_file, "build", "--pull", env=env, timeout=600)
    if pulled.returncode != 0:
        pulled = _compose(compose_file, env_file, "build", env=env, timeout=600)
    return pulled.returncode


def exec_in(container: str, *cmd: str) -> tuple[int, str]:
    """Run a command in a running container. Returns (exit_code, error_output)."""
    result = _docker(
        "exec", container, *cmd,
        capture_output=True, text=True, timeout=60,
    )
    return result.returncode, result.stderr


def remove_container(name: str) -> str | None:
    """Remove the container `name`, running or not. The id of the image it
    ran, or None when there is no such container."""
    found = _docker("inspect", "-f", "{{.Image}}", name, capture_output=True, text=True, timeout=10)
    if found.returncode != 0:
        return None
    _docker("rm", "-f", name, capture_output=True, text=True, timeout=60)
    return found.stdout.strip() or None


def remove_image(image: str) -> bool:
    """Remove `image`. False when Docker refuses, as it does for an image
    another container still uses."""
    removed = _docker("image", "rm", image, capture_output=True, text=True, timeout=120)
    return removed.returncode == 0


def tag_image(image_id: str, name: str) -> tuple[bool, str]:
    """Make the tag `name` name the image `image_id` on this Mac, as
    `docker image tag` does. Returns (ok, error output). The image the tag
    named before stays on the Mac, without that tag."""
    result = _docker("image", "tag", image_id, name, capture_output=True, text=True, timeout=60)
    return result.returncode == 0, result.stderr.strip()


def inspect_image(image: str) -> dict | None:
    """What Docker knows of the image `image` on this Mac: its `Id`, its
    `RepoDigests` and the rest of `docker image inspect`. None when the
    Mac does not hold the image."""
    result = _docker("image", "inspect", image, capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        return None
    found = json.loads(result.stdout)
    return found[0] if found else None


def inspect_containers(names: list[str]) -> list[dict]:
    """What Docker knows of each named container: its `Image` id, its
    `Config` with the image reference and the compose labels, and the
    rest of `docker container inspect`. A name that Docker does not know
    is left out."""
    if not names:
        return []
    result = _docker("container", "inspect", *names, capture_output=True, text=True, timeout=60)
    return json.loads(result.stdout) if result.stdout.strip() else []


def find_compose_file(stacklet_dir: Path) -> Path | None:
    """Find docker-compose.yml for a stacklet. Returns path or None."""
    compose = stacklet_dir / "docker-compose.yml"
    return compose if compose.exists() else None


def ensure_network(name: str = "stack") -> tuple[str | None, str | None]:
    """Create the Docker network if it doesn't exist.
    Returns (success_message, error_message).
    """
    try:
        r = _docker(
            "network", "inspect", name,
            capture_output=True, timeout=10,
        )
        if r.returncode == 0:
            return f"network '{name}' exists", None
    except Exception:
        pass

    try:
        r = _docker(
            "network", "create", name,
            capture_output=True, text=True, timeout=10,
        )
        if r.returncode == 0:
            return f"network '{name}' created", None
        return None, f"failed to create network: {r.stderr.strip()}"
    except Exception as e:
        return None, f"Docker error: {e}"


def init_runtime(preferred: str = "orbstack") -> tuple[str | None, str | None]:
    """Detect the Docker runtime and pin all commands to the preferred context.

    On macOS, Docker Desktop and OrbStack both provide the docker CLI
    but use different runtimes. Mixing them creates orphaned containers.
    This function picks the right context once at startup so every
    subsequent docker command goes to the same runtime.

    Behavior:
    - preferred context available: pin to it, no warning
    - preferred not available, other runtime found: pin to it, warn
    - Linux: no context pinning needed
    - Docker not installed: error

    Returns (status_message, warning_or_none).
    """
    global _context

    if platform.system() != "Darwin":
        return "Runtime check skipped (not macOS)", None

    try:
        r = subprocess.run(
            ["docker", "context", "ls", "--format", "json"],
            capture_output=True, text=True, timeout=10,
        )
        if r.returncode != 0:
            return None, "Could not detect Docker runtime"
        available = set()
        for line in r.stdout.strip().splitlines():
            available.add(json.loads(line)["Name"])
    except FileNotFoundError:
        return None, "Docker is not installed"

    if preferred in available:
        _context = preferred
        return f"{preferred.capitalize()} runtime", None

    # Preferred not available, fall back to whatever is there
    fallback = next(
        (c for c in available if c not in ("default",)),
        next(iter(available), None),
    )
    if fallback:
        _context = fallback
    warning = (
        "famstack is tested with OrbStack only.\n"
        "      Docker Desktop is not recommended and can cause high CPU usage.\n"
        "      Install OrbStack: https://orbstack.dev"
    )
    return f"Using {_context or 'default'} runtime", warning


def check_docker() -> tuple[str | None, str | None]:
    """Verify Docker is installed and running.
    Returns (success_message, error_message).
    """
    try:
        r = _docker("info", capture_output=True, timeout=10)
        if r.returncode != 0:
            return None, "Docker is not running. Start it and try again."
        return "Docker is running", None
    except FileNotFoundError:
        return None, "Docker is not installed"


def check_health(url: str, headers: dict | None = None) -> bool:
    """Quick probe — returns True if URL responds with 2xx."""
    import urllib.request
    try:
        req = urllib.request.Request(url, headers=headers or {})
        with urllib.request.urlopen(req, timeout=3, context=_ssl()):
            return True
    except Exception:
        return False


def probe_health(url: str, headers: dict | None = None, timeout: float = 3) -> str:
    """Single-shot health probe. Returns 'ready', 'auth', or 'down'.

    No retries — the caller loops if they want a wait. Used by both
    wait_for_health (bootstrap-time polling) and Stack.is_healthy
    (runtime reachability checks).
    """
    import urllib.error
    import urllib.request
    try:
        req = urllib.request.Request(url, headers=headers or {})
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl()):
            return "ready"
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return "auth"
        return "down"
    except Exception:
        return "down"


def wait_for_health(url: str, timeout: int = 120, interval: int = 3,
                    headers: dict | None = None) -> str:
    """Poll a URL until it responds. Returns 'ready', 'auth', or 'timeout'.

    Used after compose up to wait for a service to actually be ready,
    not just container-started.
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        status = probe_health(url, headers=headers, timeout=5)
        if status in ("ready", "auth"):
            return status
        time.sleep(interval)
    return "timeout"


def project_states() -> dict[str, str]:
    """Single Docker query to get the state of every compose project.

    Returns {stacklet_id: state} where state is one of:
      "running"   — all containers up
      "starting"  — containers are coming up
      "failing"   — crash loop or partial crash (restarting, or mixed exited+running)
      "stopped"   — all containers exited cleanly
      "unknown"   — unrecognized status

    docker compose ls -a reports status strings like:
      "running(3)", "exited(2)", "restarting(1), running(2)",
      "starting(1), running(2)", "exited(1), running(2)"
    """
    try:
        r = _docker(
            "compose", "ls", "-a", "--format", "json",
            capture_output=True, text=True, timeout=10,
        )
        if r.returncode != 0:
            return {}

        prefix = "stack-"
        result = {}
        for p in json.loads(r.stdout):
            name = p.get("Name", "")
            if not name.startswith(prefix):
                continue
            sid = name[len(prefix):]
            status = p.get("Status", "").lower()

            if "restarting" in status:
                result[sid] = "failing"
            elif "exited" in status and "running" in status:
                # Some containers crashed while others keep running
                result[sid] = "failing"
            elif "starting" in status:
                result[sid] = "starting"
            elif "running" in status:
                result[sid] = "running"
            elif "exited" in status or "dead" in status:
                result[sid] = "stopped"
            else:
                result[sid] = "unknown"

        return result
    except Exception:
        return {}


_PROJECT_LABEL = "com.docker.compose.project"
_PROJECT_PREFIX = "stack-"


def _parse_ps_line(line: str) -> dict | None:
    """One `docker ps` row (name, project, state, status) as a container dict.

    The stacklet id comes from the compose project, `stack-<id>`. A
    container that belongs to another project yields None.
    """
    parts = line.split("\t")
    if len(parts) != 4:
        return None
    name, project, state, status = parts
    if not project.startswith(_PROJECT_PREFIX):
        return None
    # "Exited (128) 3 weeks ago" -> code 128, "3 weeks ago"
    code, since = 0, status
    if status.startswith("Exited ("):
        head, _, tail = status.partition(")")
        try:
            code = int(head[len("Exited ("):])
        except ValueError:
            code = 1
        since = tail.strip()
    return {"name": name, "stacklet": project[len(_PROJECT_PREFIX):],
            "state": state, "exit_code": code, "since": since}


def _ps(label_filter: str) -> list[dict]:
    try:
        r = _docker(
            "ps", "-a", "--filter", f"label={label_filter}",
            "--format", f'{{{{.Names}}}}\t{{{{.Label "{_PROJECT_LABEL}"}}}}'
                        "\t{{.State}}\t{{.Status}}",
            capture_output=True, text=True, timeout=10,
        )
        if r.returncode != 0:
            return []
        rows = (_parse_ps_line(line) for line in r.stdout.strip().splitlines())
        return [row for row in rows if row]
    except Exception:
        return []


def containers_for(stacklet_id: str) -> list[dict]:
    """Every container of a stacklet, running or not.

    Returns dicts with name, stacklet, state, exit_code and a human "since"
    string. `stack status` only reports the stacklet as a whole, so a single
    dead sidecar shows up as "failing" with no clue which one died.

    Matched by compose project rather than by name: a stacklet with one
    service is named `stack-<id>`, without the `-<service>` suffix a name
    pattern would need.
    """
    return _ps(f"{_PROJECT_LABEL}={_PROJECT_PREFIX}{stacklet_id}")


def stack_containers() -> list[dict]:
    """Every container of every stacklet, in one query. Same dicts as
    `containers_for`. Projects of other tools on the same Docker are left
    out; a `stack-` project whose stacklet no longer exists is not, so
    callers filter by the stacklets they know."""
    return _ps(_PROJECT_LABEL)


def container_logs(name: str, since: str) -> str:
    """A container's log since `since` (a docker duration such as `24h`),
    stdout and stderr together, each line prefixed with its timestamp so
    the two streams can be put back in order."""
    try:
        r = _docker("logs", "--since", since, "--timestamps", name,
                    capture_output=True, text=True, timeout=60)
        return r.stdout + r.stderr
    except Exception:
        return ""


_SIZE_UNITS = {"b": 1, "kb": 1000, "mb": 1000 ** 2, "gb": 1000 ** 3, "tb": 1000 ** 4,
               "kib": 1024, "mib": 1024 ** 2, "gib": 1024 ** 3, "tib": 1024 ** 4}


def parse_size(text: str) -> int:
    """`docker stats` sizes (`512MiB`, `1.2GiB`, `0B`) as bytes; 0 if unreadable."""
    text = text.strip()
    digits = text.rstrip("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")
    unit = text[len(digits):].lower()
    try:
        return int(float(digits) * _SIZE_UNITS[unit])
    except (ValueError, KeyError):
        return 0


def container_stats() -> dict[str, dict]:
    """Memory and CPU of every running container, keyed by name.

    `docker stats --no-stream` samples for about two seconds, so this is
    for a command someone asked for, not for anything run on every poll.
    """
    try:
        r = _docker("stats", "--no-stream", "--format",
                    "{{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}",
                    capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            return {}
    except Exception:
        return {}
    stats = {}
    for line in r.stdout.strip().splitlines():
        parts = line.split("\t")
        if len(parts) != 3:
            continue
        name, mem, cpu = parts
        try:
            cpu_pct = float(cpu.strip().rstrip("%"))
        except ValueError:
            cpu_pct = 0.0
        stats[name] = {"memory_bytes": parse_size(mem.split("/")[0]), "cpu_pct": cpu_pct}
    return stats


def _parse_env(text: str) -> dict:
    """Turn `docker inspect`'s KEY=VALUE lines into a dict."""
    env = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep:
            env[key] = value
    return env


def container_env(name: str) -> dict:
    """The environment a container is actually running with.

    Read from the container rather than the compose file: a container keeps
    the environment it was created with, so this is the only way to see that
    it has drifted from current config.
    """
    try:
        r = _docker(
            "inspect", name, "--format", "{{range .Config.Env}}{{println .}}{{end}}",
            capture_output=True, text=True, timeout=10,
        )
        if r.returncode != 0:
            return {}
        return _parse_env(r.stdout)
    except Exception:
        return {}


def compose_service_env(compose_file: str | Path, env_file: Path) -> dict[str, dict[str, str]]:
    """What compose would give each service, resolved the way it resolves it.

    `docker compose config` fills the variables from the rendered `env_file`.
    It then resolves the `env_file:` and `environment:` of each service. A
    running container is compared with this, because it is what a fresh
    container would receive.

    An unreadable compose file returns nothing, and the caller reports no
    drift rather than guessing at one.
    """
    try:
        r = _compose(compose_file, env_file, "config", "--format", "json",
                     capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            return {}
        parsed = json.loads(r.stdout)
    except Exception:
        return {}

    services = parsed.get("services") or {}
    return {
        name: {k: "" if v is None else str(v)
               for k, v in (service.get("environment") or {}).items()}
        for name, service in services.items()
    }


def running_project_ids() -> set[str]:
    """Convenience wrapper — stacklet IDs with running containers."""
    states = project_states()
    return {sid for sid, state in states.items() if state in ("running", "starting")}


def ids_with_a_container_up() -> set[str]:
    """The stacklet ids whose project may have a container that runs: every
    project state except "stopped".

    Wider than `running_project_ids`, because a "failing" project can have
    one crashed container and a database server that still writes, and an
    "unknown" one (paused, created) may run too. A caller that copies a
    stacklet's files asks this, not whether the stacklet serves.

        ids_with_a_container_up()    # {"docs"} while Paperless restarts and Postgres runs
    """
    return {sid for sid, state in project_states().items() if state != "stopped"}


def container_commits() -> dict[str, str]:
    """The commit each stacklet's running containers were started from.

    Read from the `stack.commit` label the framework stamps at `stack up`.
    The key names the framework rather than any product built on it, the
    same way `STACK_*` env vars and the "stacklet" vocabulary do.

    A container without the label is left out rather than guessed about:
    it predates the label, or belongs to a service with no labels block,
    and an unknown answer is not a finding.

    One label per stacklet. Containers of the same stacklet are created
    together, so they agree in every state except a restart in progress.
    """
    try:
        r = _docker(
            "ps", "--filter", "label=stack.commit",
            "--format", '{{.Names}}\t{{.Label "stack.commit"}}',
            capture_output=True, text=True, timeout=10,
        )
        if r.returncode != 0:
            return {}
    except Exception:
        return {}

    commits: dict[str, str] = {}
    for line in r.stdout.strip().splitlines():
        name, _, commit = line.partition("\t")
        commit = commit.strip()
        parts = name.split("-")
        if not commit or commit == "unknown" or len(parts) < 2 or parts[0] != "stack":
            continue
        commits.setdefault(parts[1], commit)
    return commits


def all_project_ids() -> set[str]:
    """Convenience wrapper — all stacklet IDs with any container state."""
    return set(project_states().keys())
