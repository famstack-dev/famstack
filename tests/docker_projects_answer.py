"""The `docker` that `tests/docker_with_projects.py` puts on `PATH`.

Run as `python -I docker_projects_answer.py <folder> <docker args>`. It reads
`<folder>/state.json` on every call, writes the command to
`<folder>/commands.log` and answers as a real daemon would. Standard library
only, because `-I` keeps the test session out and every `docker` call starts
a new interpreter. PyYAML is the one exception: it comes with the test
interpreter, and a compose file is YAML.

Compose is answered for the environment of each service, as far as the
stack reads it back. `compose config --format json` resolves each service's
`env_file` and `environment:`. It fills `${VAR}` and `${VAR:-default}` from
the file `--env-file` names, or from the project's `.env`. As in Compose, a
named file that is missing fails the command.

`compose up` creates the services it names, or all of them, with that
environment. `inspect <container>` with the `.Config.Env`
format then answers the environment the container was created with. A test
sees which containers a `compose up` replaced and what they run with.

A container belongs to a Compose project: the `name:` of the compose file, or
the folder of a file without one. `members` in the state keeps each project's
containers and whether they run. A `stop` with `-f` stops the services of that
file. A `stop` with only `-p` stops every container of the project, and exits
0 when there is none. An `up` with `--remove-orphans` removes the containers
whose service left the file, but not those that a profile switches off.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

# How a real `docker compose ls` words each state of `stack list`.
STATUS = {
    "running": "running(1)",
    "starting": "starting(1), running(1)",
    "failing": "restarting(1)",
    "stopped": "exited(1)",
}

COMPOSE_STEPS = ("up", "pull", "down", "stop", "build")


# ── The stand-in's side ────────────────────────────────────────────────── ──────────────────────────────────────────────────

def _compose_ls(projects: dict[str, str]) -> str:
    return json.dumps([{"Name": f"stack-{sid}", "Status": STATUS[state]}
                       for sid, state in projects.items()])


def _runs(state: dict, container: str) -> bool:
    """Whether `container` (`stack-<id>` or `stack-<id>-<service>`) belongs to a stacklet set."""
    parts = container.split("-")
    return len(parts) > 1 and parts[0] == "stack" and parts[1] in state["projects"]


# ── Compose files: what each service is created with ────────────────────

_DOTENV_LINE = re.compile(r'^([A-Za-z_][A-Za-z0-9_]*)="((?:[^"\\]|\\.)*)"$')
_VARIABLE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::?-([^}]*))?\}")


def _dotenv(path: Path) -> dict[str, str]:
    """An env file as `stack.env_file` writes it: `KEY="value"` lines."""
    if not path.exists():
        return {}
    found = (_DOTENV_LINE.match(line) for line in path.read_text().splitlines())
    return {m.group(1): re.sub(r"\\(.)", r"\1", m.group(2)) for m in found if m}


def _parsed(compose_file: Path) -> dict:
    """The compose file as YAML. Empty when it is not there or not YAML."""
    try:
        import yaml
        return yaml.safe_load(compose_file.read_text()) or {}
    except Exception:
        return {}


def _env_file(argv: list[str]) -> Path:
    """The file that fills the variables of a `docker compose` command."""
    if "--env-file" in argv:
        return Path(argv[argv.index("--env-file") + 1])
    return _compose_file(argv).parent / ".env"


def _missing_env_file(argv: list[str]) -> Path | None:
    """The env file that Compose would refuse this command for, if any.

    A named file must exist for every command. The `env_file` of a service
    must exist for `up`, and for a `config` that fills the variables."""
    if "--env-file" in argv and not _env_file(argv).is_file():
        return _env_file(argv)
    if "up" not in argv and ("config" not in argv or "--no-interpolate" in argv):
        return None
    needed = (path for s in _services(argv).values() for path in s["env_files"])
    return next((path for path in needed if not path.is_file()), None)


def _services(argv: list[str]) -> dict[str, dict]:
    """Each service of the compose file that `argv` names, by name.

    It has the `container`, the `environment` that compose resolves, and
    whether a profile switches the service `off`.
    """
    compose_file = _compose_file(argv)
    parsed = _parsed(compose_file)
    folder = compose_file.parent
    variables = {**_dotenv(_env_file(argv)), **os.environ}

    def fill(value) -> str:
        return _VARIABLE.sub(lambda m: variables.get(m.group(1)) or (m.group(2) or ""), str(value))

    active = set(variables.get("COMPOSE_PROFILES", "").split(","))
    services = {}
    for name, service in (parsed.get("services") or {}).items():
        env: dict[str, str] = {}
        entries = service.get("env_file") or []
        env_files = [folder / fill(entry if isinstance(entry, str) else entry["path"])
                     for entry in ([entries] if isinstance(entries, str) else entries)]
        for path in env_files:
            env.update(_dotenv(path))
        block = service.get("environment") or {}
        pairs = block.items() if isinstance(block, dict) else (
            item.partition("=")[::2] for item in block)
        env.update({key: fill(value) for key, value in pairs})
        profiles = service.get("profiles") or []
        services[name] = {"container": service.get("container_name", name), "environment": env,
                          "env_files": env_files,
                          "off": bool(profiles) and not active & set(profiles)}
    return services


def _compose_file(argv: list[str]) -> Path:
    return Path(argv[argv.index("-f") + 1]) if "-f" in argv else Path("docker-compose.yml")


def _project(argv: list[str]) -> str:
    """The Compose project of a command, as Compose picks it."""
    if "-p" in argv:
        return argv[argv.index("-p") + 1]
    compose_file = _compose_file(argv)
    return _parsed(compose_file).get("name") or compose_file.parent.name


def stacklet_of(argv: list[str]) -> str:
    """The stacklet that a `docker compose` command is for.

    `-p stack-docs` and `-f …/docs/docker-compose.yml` both give `docs`.
    """
    if "-f" not in argv and "-p" in argv:
        return _project(argv).removeprefix("stack-")
    return _compose_file(argv).parent.name


def _compose_config(argv: list[str]) -> str:
    """`docker compose config --format json`: each service's environment."""
    return json.dumps({"services": {name: {"container_name": s["container"],
                                           "environment": s["environment"]}
                                    for name, s in _services(argv).items()}})


def _create(folder: Path, state: dict, argv: list[str]) -> None:
    """Record the containers a `compose up` creates: the services after
    `--force-recreate`, or every service of the file."""
    services = _services(argv)
    named = argv[argv.index("--force-recreate") + 1:] if "--force-recreate" in argv else []
    created = {services[n]["container"]: services[n]["environment"]
               for n in (named or services) if n in services and (named or not services[n]["off"])}
    _join(state, argv, services, created)
    state["containers"] = {**state.get("containers", {}), **created}
    (folder / "state.json").write_text(json.dumps(state))
    with (folder / "recreated.log").open("a") as log:
        log.write(json.dumps([_compose_file(argv).parent.name, sorted(created)]) + "\n")


def _join(state: dict, argv: list[str], services: dict, created: dict) -> None:
    """Record that the `created` containers run in the project of this `up`.

    With `--remove-orphans`, a container whose service left the file goes.
    """
    everyone = state.setdefault("members", {})
    members = {**everyone.get(_project(argv), {}), **dict.fromkeys(created, True)}
    if "--remove-orphans" in argv:
        named_by_file = {service["container"] for service in services.values()}
        members = {name: runs for name, runs in members.items() if name in named_by_file}
    everyone[_project(argv)] = members


def _halt(state: dict, step: str, argv: list[str]) -> None:
    """Record what a `stop` or a `down` does to the containers of its project."""
    everyone = state.setdefault("members", {})
    members = everyone.get(_project(argv), {})
    if step == "down":
        everyone.pop(_project(argv), None)
        return
    reached = set(members)
    if "-f" in argv:
        reached = {s["container"] for s in _services(argv).values() if not s["off"]}
    everyone[_project(argv)] = {name: runs and name not in reached for name, runs in members.items()}


def _follow(folder: Path, state: dict, step: str, argv: list[str]) -> None:
    """With `follows_compose` set, a `compose up` makes the stacklet of the
    compose file run, and a `compose stop` or `down` stops it. A `compose
    up` with `STACK_COMMIT` in its environment stamps that commit, as the
    `stack.commit` label of a stacklet's compose file does on a real daemon."""
    stacklet = stacklet_of(argv)
    if step in ("stop", "down"):
        _halt(state, step, argv)
    if step in ("up", "stop", "down"):
        state["projects"] = {**state["projects"], stacklet: "running" if step == "up" else "stopped"}
        if step == "up" and os.environ.get("STACK_COMMIT"):
            state["commits"] = {**state.get("commits", {}), stacklet: os.environ["STACK_COMMIT"]}
        (folder / "state.json").write_text(json.dumps(state))


def _compose_step(folder: Path, state: dict, step: str, argv: list[str]) -> int:
    """`docker compose <step>`: exit 1 with the message `fail` set for it, or
    exit 0 after the state took what the step does."""
    stacklet = stacklet_of(argv)
    message = state.get("fail_of", {}).get(stacklet, {}).get(step) or state["fail"].get(step)
    print(message or "", file=sys.stderr, end="")
    if step == "up" and not message:
        _create(folder, state, argv)
    if state.get("follows_compose") and not message:
        _follow(folder, state, step, argv)
    return 1 if message else 0


# ── Containers and images: what `runs_image` set ────────────────────────

_PROJECT = "com.docker.compose.project"


def _ps_rows(state: dict, argv: list[str]) -> str:
    """`docker ps -a` rows (name, project, state, status) of the containers
    `runs_image` set, of one stacklet when the filter names its project."""
    named = next((a.split("=", 2)[2] for a in argv if a.startswith(f"label={_PROJECT}=")), None)
    rows = []
    for sid, containers in state.get("containers_of", {}).items():
        if named not in (None, f"stack-{sid}"):
            continue
        up = state["projects"].get(sid, "stopped") != "stopped"
        for c in containers:
            rows.append(f"{c['name']}\tstack-{sid}\t{'running' if up else 'exited'}\t"
                        f"{'Up 1 hour' if up else 'Exited (0) 1 minute ago'}")
    return "\n".join(rows)


def _inspected(state: dict, names: list[str]) -> list[dict]:
    """`docker container inspect` of the named containers `runs_image` set."""
    return [{"Name": "/" + c["name"], "Image": c["id"],
             "Config": {"Image": c["image"], "Labels": {"com.docker.compose.service": c["service"]}}}
            for containers in state.get("containers_of", {}).values()
            for c in containers if c["name"] in names]


def _compose_logs(state: dict, argv: list[str]) -> str:
    """`docker compose logs --tail <n>`: the last lines of each container of
    the stacklet, without their times, behind the container's name."""
    tail = int(argv[argv.index("--tail") + 1])
    return "\n".join(f"{name}  | {line.partition(' ')[2]}"
                     for name, lines in state.get("logs", {}).items()
                     if name.startswith(f"stack-{stacklet_of(argv)}-") for line in lines[-tail:])


def _logs_or_stats(state: dict, argv: list[str]) -> str | None:
    """What `docker compose logs`, `docker logs` and `docker stats` print
    from what `logged` and `uses` set. None for any other command, and for
    the log of a container that has none."""
    if argv[:1] == ["compose"] and "logs" in argv:
        return _compose_logs(state, argv)
    if argv[:1] == ["logs"] and argv[-1] in state.get("logs", {}):
        return "\n".join(state["logs"][argv[-1]])
    if argv[:1] == ["stats"]:
        return "\n".join(f"{name}\t{memory} / 32GiB\t{cpu}"
                         for name, (memory, cpu) in state.get("stats", {}).items())
    return None


def _tag(folder: Path, state: dict, source: str, name: str) -> int:
    """`docker image tag <source> <name>`: `name` names the image `source`
    (an id or a tag) from now on. A source the Mac does not hold fails, as
    a real daemon's does, and so does every tag after `fail("tag", …)`."""
    if state["fail"].get("tag"):
        print(state["fail"]["tag"], file=sys.stderr)
        return 1
    images, tags = state.get("images", {}), state.get("tags", {})
    image_id = source if source in images else tags.get(source)
    if image_id not in images:
        print(f"Error response from daemon: No such image: {source}", file=sys.stderr)
        return 1
    state["tags"] = {**tags, name: image_id}
    (folder / "state.json").write_text(json.dumps(state))
    return 0


def _answer(folder: Path, argv: list[str]) -> int:
    """What `docker <argv>` prints and exits with, as a real daemon answers."""
    state = json.loads((folder / "state.json").read_text())
    # The stack pins every command to a context once one was chosen, and the
    # pin outlives the test that chose it in the same process.
    if argv[:1] == ["--context"]:
        argv = argv[2:]
    with (folder / "commands.log").open("a") as log:
        log.write(json.dumps(argv) + "\n")
    if argv[:2] == ["compose", "ls"]:
        print(_compose_ls(state["projects"]))
        return 0
    if argv[:1] == ["ps"] and any(a.startswith(f"label={_PROJECT}") for a in argv):
        print(_ps_rows(state, argv))
        return 0
    if argv[:2] == ["container", "inspect"]:
        print(json.dumps(_inspected(state, argv[2:])))
        return 0
    if argv[:2] == ["image", "inspect"]:
        images = state.get("images", {})
        found = images.get(argv[2]) or images.get(state.get("tags", {}).get(argv[2], ""))
        print(json.dumps([found] if found else []))
        return 0 if found else 1
    if argv[:2] == ["image", "tag"]:
        return _tag(folder, state, argv[2], argv[3])
    if argv[:1] == ["ps"]:
        # `container_commits`: one `stack-<id>-<service>` row per stamped
        # stacklet. A real `docker ps` lists a stopped container only with -a.
        for sid, commit in state.get("commits", {}).items():
            if "-a" in argv or state["projects"].get(sid) != "stopped":
                print(f"stack-{sid}-main\t{commit}")
        return 0
    if argv[:1] == ["info"] and state.get("daemon") == "down":
        print("Cannot connect to the Docker daemon", file=sys.stderr)
        return 1
    if argv[:3] == ["context", "ls", "--format"]:
        print(json.dumps({"Name": "orbstack"}))
        return 0
    if argv[:1] == ["info"] or argv[:2] in (["network", "inspect"], ["network", "create"]):
        return 0
    if argv[:1] == ["compose"] and (missing := _missing_env_file(argv)):
        print(f"env file {missing} not found", file=sys.stderr)
        return 1
    if argv[:1] == ["compose"] and "config" in argv:
        print(_compose_config(argv))
        return 0
    if (said := _logs_or_stats(state, argv)) is not None:
        print(said)
        return 0
    step = next((a for a in argv if a in COMPOSE_STEPS), None) if argv[:1] == ["compose"] else None
    if step:
        return _compose_step(folder, state, step, argv)
    if (argv[:1] == ["inspect"] and any("{{range .Config.Env}}" in a for a in argv)
            and argv[1] in state.get("containers", {})):
        for key, value in state["containers"][argv[1]].items():
            print(f"{key}={value}")
        return 0
    if argv[:1] == ["exec"] and _runs(state, argv[1]):
        message = state.get("exec_fail")
        print(message or "", file=sys.stderr, end="")
        return 1 if message else 0
    if argv[:1] in (["inspect"], ["exec"], ["logs"]):
        print("Error response from daemon: No such container", file=sys.stderr)
        return 1
    print(f"docker_with_projects answers no: docker {' '.join(argv)}", file=sys.stderr)
    return 125


if __name__ == "__main__":
    sys.exit(_answer(Path(sys.argv[1]), sys.argv[2:]))
