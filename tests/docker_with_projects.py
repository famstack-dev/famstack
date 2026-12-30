"""`docker` as a Mac has it when the stack's stacklets run, for tests that start and stop them.

`docker_with_no_containers` answers for a Mac where nothing runs. A test for
`stack up`, `stack down` or `stack list` needs `docker` to say which
stacklets run, and to take `compose up`, `pull` and `down`. This stand-in
answers from what the test sets. It writes down every command it gets. A
test asserts on what reached Docker and does not replace the code that
sends it:

    def test_a_second_up_pulls_before_it_starts(docker_with_projects):
        docker = docker_with_projects()
        ...
        assert docker.compose_steps() == ["pull", "up"]

    def test_stack_list_shows_a_running_stacklet(docker_with_projects):
        docker_with_projects(core="running", docs="failing")

The states are the ones `stack list` shows: `running`, `starting`,
`failing`, `stopped`. They reach the code as the `Status` text of
`docker compose ls`, the way a real daemon words it.

    docker compose ls ...             one row per stacklet set
    docker compose up|pull|down ...   exit 0, or the failure set with `fail`;
                                      `up` creates the services it names, or all;
                                      after `follows_compose`, `up` starts the
                                      stacklet and `stop` or `down` stops it
    docker compose config             each service's resolved environment
    docker inspect --format {{range .Config.Env}}...
                                      the environment `up` created it with
    docker exec <container> ...       exit 0 in a container of a stacklet that
                                      runs, or the failure set with `exec_fails`;
                                      "No such container" otherwise
    docker info                       exit 0, or 1 after `daemon_down`
    docker context ls --format json   one context, orbstack
    docker network inspect|create     exit 0
    docker ps ...                     the commits set with `commits`, of a
                                      stopped stacklet only with -a
    docker ps -a --filter label=com.docker.compose.project=...
                                      the containers set with `runs_image`
    docker container inspect | image inspect
                                      what `runs_image` set; an image by its
                                      id or by a tag `tags` or `image tag` set
    docker image tag <id> <name>      `name` names that image from now on;
                                      exit 1 after `fail("tag", ...)`
    docker logs <container>           the lines set with `logged`
    docker compose logs --tail <n>    the same, without their times
    docker stats --no-stream ...      what `uses` set
    docker inspect | exec | logs ...  "No such container", exit 1

Anything else exits non-zero and says so, as `docker_with_no_containers`
does. `docker` runs `tests/docker_projects_answer.py`. That script reads its
states on every call. A test can therefore change them between two commands.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from tests.docker_projects_answer import COMPOSE_STEPS, STATUS

ANSWER = Path(__file__).with_name("docker_projects_answer.py")

__all__ = ["docker_on_path", "docker_with_projects"]



# ── The test's side ──────────────────────────────────────────────────────

@dataclass
class Docker:
    """The stand-in of one test, in `folder`, with its states and its record.

        docker.running(core="running")
        docker.fail("up", "port is already allocated")
        docker.compose_steps()          # ["pull", "up"]
    """

    folder: Path

    @property
    def _state(self) -> Path:
        return self.folder / "state.json"

    def running(self, **states: str) -> None:
        """Set the state of each named stacklet; the others do not exist."""
        unknown = set(states.values()) - set(STATUS)
        if unknown:
            raise ValueError(f"no such state: {sorted(unknown)}")
        self._write(projects=states)

    def commits(self, **by_stacklet: str) -> None:
        """Say which commit each stacklet's containers were started from."""
        self._write(commits=by_stacklet)

    def runs_image(self, stacklet: str, service: str, image: str, image_id: str,
                   digest: str) -> None:
        """Give `stacklet` a container of `service`, created from `image`
        (`image_id`, with the registry `digest`), which `ps -a`,
        `container inspect` and `image inspect` then answer."""
        state = self._read()
        containers = state.get("containers_of", {})
        containers[stacklet] = [*containers.get(stacklet, []),
                                {"service": service, "name": f"stack-{stacklet}-{service}",
                                 "image": image, "id": image_id}]
        images = {**state.get("images", {}), image_id: {"Id": image_id, "RepoDigests": [digest]}}
        self._write(containers_of=containers, images=images)

    def tags(self, **by_name: str) -> None:
        """Say which image id each tag names, as a pull or a build leaves
        it: `tags(**{"ghcr.io/paperless-ngx/paperless-ngx:2.20.1": "sha256:…"})`.
        The image is added to the images the Mac holds."""
        state = self._read()
        images = {**state.get("images", {}),
                  **{image_id: {"Id": image_id, "RepoDigests": []} for image_id in by_name.values()
                     if image_id not in state.get("images", {})}}
        self._write(tags={**state.get("tags", {}), **by_name}, images=images)

    def tagged(self, name: str) -> str | None:
        """The image id that the tag `name` names now, or None."""
        return self._read().get("tags", {}).get(name)

    def drops_image(self, image_id: str) -> None:
        """Remove the image `image_id` from the Mac, as `docker image rm` does."""
        state = self._read()
        images = {key: value for key, value in state.get("images", {}).items() if key != image_id}
        self._write(images=images)

    def follows_compose(self, follows: bool = True) -> None:
        """Make `compose up` start the stacklet of its compose file, with
        the commit it started from (`STACK_COMMIT`), and `compose stop` or
        `down` stop it, as a real daemon does. Without
        it, or with `follows=False`, the states stay as the test set them:
        a stop that exits 0 and leaves a container up."""
        self._write(follows_compose=follows)

    def state_of(self, stacklet: str) -> str | None:
        """The state of `stacklet` now: one of `running`'s states, or None."""
        return self._read()["projects"].get(stacklet)

    def members(self, project: str) -> dict[str, bool]:
        """Each container of a Compose project, and whether it runs.

        For example `{"stack-docs": True, "stack-docs-db": False}`.
        """
        return self._read().get("members", {}).get(project, {})

    def logged(self, container: str, *lines: str) -> None:
        """Set the log of `container`. Each line starts with its time, as
        `docker logs --timestamps` prints it:
        `logged("stack-docs-db", "2026-11-02T09:00:00.000000000Z FATAL: no space")`."""
        self._write(logs={**self._read().get("logs", {}), container: list(lines)})

    def uses(self, container: str, memory: str, cpu: str) -> None:
        """Set what `docker stats` shows for `container`: `uses("stack-docs-db", "512MiB", "1.50%")`."""
        self._write(stats={**self._read().get("stats", {}), container: [memory, cpu]})

    def daemon_down(self) -> None:
        """Make `docker info` fail, as with the runtime installed and not started."""
        self._write(daemon="down")

    def exec_fails(self, message: str) -> None:
        """Make every `docker exec` in a running container exit 1 with `message`."""
        self._write(exec_fail=message)

    def execs(self) -> list[list[str]]:
        """The commands run in containers, as `[container, *command]`, oldest first."""
        return [argv[1:] for argv in self.commands() if argv[:1] == ["exec"]]

    def fail(self, step: str, message: str, stacklet: str | None = None) -> None:
        """Make every `docker compose <step>` exit 1 with `message` on
        stderr, or only those of `stacklet`. `fail("tag", …)` makes every
        `docker image tag` fail. An empty `message` ends the failure."""
        if stacklet is None:
            self._write(fail={**self._read()["fail"], step: message})
            return
        fails = self._read().get("fail_of", {})
        self._write(fail_of={**fails, stacklet: {**fails.get(stacklet, {}), step: message}})

    def commands(self) -> list[list[str]]:
        """Every command Docker got, oldest first, without the word `docker`."""
        log = self.folder / "commands.log"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def forget(self) -> None:
        """Start the record again, for what a test does after its setup."""
        (self.folder / "commands.log").unlink(missing_ok=True)
        (self.folder / "recreated.log").unlink(missing_ok=True)

    def compose_steps(self) -> list[str]:
        """The `docker compose` steps that changed something, oldest first."""
        steps = [next((a for a in argv if a in COMPOSE_STEPS), "") for argv in self.commands()
                 if argv[:1] == ["compose"]]
        return [step for step in steps if step]

    def recreated(self, stacklet: str) -> list[list[str]]:
        """The containers each `compose up` of `stacklet` created, oldest
        first: `[["stack-core-bot-runner"]]` for one up of one service."""
        log = self.folder / "recreated.log"
        ups = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
        return [containers for sid, containers in ups if sid == stacklet]

    def container_env(self, container: str) -> dict[str, str]:
        """The environment `container` was created with; empty when no
        `compose up` created it."""
        return self._read().get("containers", {}).get(container, {})

    def _read(self) -> dict:
        return json.loads(self._state.read_text())

    def _write(self, **changes: dict) -> None:
        self._state.write_text(json.dumps({**self._read(), **changes}))


def docker_on_path(monkeypatch, folder: Path):
    """Put the stand-in first on `PATH` for as long as `monkeypatch` lasts.

    The fixture below is this for a test. A helper that is not a fixture
    calls it with its own `monkeypatch.context()`, and `folder` is where the
    stand-in keeps its script and record. The result sets the states:

        start = docker_on_path(scope, tmp_path / "docker")
        docker = start(core="running")
    """
    folder.mkdir(parents=True, exist_ok=True)
    docker = Docker(folder)
    docker._state.write_text(json.dumps({"projects": {}, "fail": {}, "commits": {}, "exec_fail": None}))
    script = folder / "docker"
    script.write_text(f'#!/bin/sh\nexec "{sys.executable}" -I "{ANSWER}" "{folder}" "$@"\n')
    script.chmod(0o755)
    monkeypatch.setenv("PATH", str(folder), prepend=os.pathsep)

    def start(**states: str) -> Docker:
        docker.running(**states)
        return docker

    return start


@pytest.fixture
def docker_with_projects(tmp_path_factory, monkeypatch):
    """The stand-in first on `PATH`; the fixture's value sets the states.

        docker = docker_with_projects(core="running")
    """
    return docker_on_path(monkeypatch, tmp_path_factory.mktemp("docker-with-projects"))
