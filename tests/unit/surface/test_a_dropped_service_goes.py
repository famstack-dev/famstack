"""A stacklet has only the containers that its compose file names.

A release can drop a service from a compose file while its container runs.
`./stack down` stops that container with the others. `./stack up` removes it.
A container that a profile switches off stays, because the file still names it.

These tests run `./stack` as a process on a fabricated checkout. Docker is the
stand-in `docker_with_projects`, which keeps the containers of each project.
"""

from __future__ import annotations

import pytest

from stack.bot_runner import BOT_RUNNER_CONTAINER
from tests.unit.surface.test_down_all_asks_for_dns import Checkout

PAGES, DATABASE, SEARCH = "stack-docs", "stack-docs-db", "stack-docs-search"


def compose_text(*containers: str, name: str = "", profiled: str = "") -> str:
    """A compose file with one service per container.

    `profiled` is a container behind a profile that nobody switches on.
    """
    lines = [f"name: {name}"] if name else []
    lines.append("services:")
    for container in (*containers, *filter(None, [profiled])):
        lines += [f"  {container}:", "    image: busybox", f"    container_name: {container}",
                  "    environment: {TOWN: springfield}"]
        if container == profiled:
            lines.append("    profiles: [extra]")
    return "\n".join(lines) + "\n"


class Rig(Checkout):
    """Core, docs and photos are set up. Docs runs the containers its test names."""

    def names(self, *containers: str, stacklet: str = "docs", project: str | None = None,
              profiled: str = "") -> None:
        """Write the compose file of a stacklet, as a release does."""
        name = f"stack-{stacklet}" if project is None else project
        (self.root / "stacklets" / stacklet / "docker-compose.yml").write_text(
            compose_text(*containers, name=name, profiled=profiled))

    def runs(self, *args: str) -> None:
        """Run `./stack <args>`, which must succeed."""
        ran = self.stack(*args)
        assert ran.code == 0, ran.out + ran.err


@pytest.fixture
def rig(tmp_path, docker_with_projects) -> Rig:
    docker = docker_with_projects(core="running", docs="running", photos="running")
    docker.follows_compose()
    made = Rig(tmp_path, docker, ("core", "docs", "photos"))
    made.names(PAGES, DATABASE, SEARCH)
    made.runs("up", "docs")
    return made


def test_the_same_containers_stop_and_run_again(rig):
    """The compose file names every container.
    `stack down docs` stops them all. `stack up docs` starts them all."""
    rig.runs("down", "docs")
    assert rig.docker.members("stack-docs") == {PAGES: False, DATABASE: False, SEARCH: False}

    rig.runs("up", "docs")
    assert rig.docker.members("stack-docs") == {PAGES: True, DATABASE: True, SEARCH: True}


def test_a_stop_reaches_the_container_of_a_dropped_service(rig):
    """The search container runs, and a release drops its service.
    `stack down docs` stops the search container too. It removes nothing."""
    rig.names(PAGES, DATABASE)

    rig.runs("down", "docs")

    assert rig.docker.members("stack-docs") == {PAGES: False, DATABASE: False, SEARCH: False}


@pytest.mark.parametrize("before", [(), ("down", "docs")], ids=["it runs", "it is stopped"])
def test_a_start_removes_the_container_of_a_dropped_service(rig, before):
    """The search container is there, and a release drops its service.
    `stack up docs` removes the search container. The others run."""
    rig.names(PAGES, DATABASE)
    if before:
        rig.runs(*before)

    rig.runs("up", "docs")

    assert rig.docker.members("stack-docs") == {PAGES: True, DATABASE: True}


def test_a_start_keeps_the_container_of_a_service_that_a_profile_switches_off(rig):
    """The search container runs. Its service is now behind a profile.
    `stack up docs` leaves the search container as it is."""
    rig.names(PAGES, DATABASE, profiled=SEARCH)

    rig.runs("up", "docs")

    assert rig.docker.members("stack-docs") == {PAGES: True, DATABASE: True, SEARCH: True}


def test_a_container_that_cannot_be_removed_fails_the_start_until_it_can(rig):
    """Compose cannot remove the search container.
    `stack up docs` fails and shows the message of Compose.
    The next `stack up docs` removes the container."""
    rig.names(PAGES, DATABASE)
    rig.docker.fail("up", "container is marked for removal", stacklet="docs")

    ran = rig.stack("up", "docs")
    assert ran.code != 0
    assert "container is marked for removal" in ran.out + ran.err

    rig.docker.fail("up", "", stacklet="docs")
    rig.runs("up", "docs")
    assert rig.docker.members("stack-docs") == {PAGES: True, DATABASE: True}


@pytest.mark.parametrize("project", ["", "paperwork"], ids=["no name", "another name"])
def test_a_stop_reaches_a_project_that_is_not_named_after_the_stacklet(rig, project):
    """The compose file of photos does not name the project `stack-photos`.
    `stack down photos` stops the containers of photos."""
    rig.names("stack-photos", "stack-photos-db", stacklet="photos", project=project)
    rig.runs("up", "photos")

    rig.runs("down", "photos")

    assert rig.docker.members(project or "photos") == {"stack-photos": False, "stack-photos-db": False}


def test_a_start_removes_nothing_from_a_project_that_others_can_share(rig):
    """The compose file of photos has the project name of docs.
    `stack up photos` removes no container of docs."""
    rig.names("stack-photos", stacklet="photos", project="stack-docs")

    rig.runs("up", "photos")
    rig.runs("down", "photos")

    assert rig.docker.members("stack-docs") == {
        PAGES: True, DATABASE: True, SEARCH: True, "stack-photos": False}


def test_a_refresh_of_core_removes_the_dropped_container_only(rig):
    """Core runs three containers, and a release drops one service.
    The first start of photos recreates the bot runner of core.
    The dropped container goes. The tools server is not recreated."""
    tools, dropped = "stack-core-tools", "stack-core-old"
    rig.names(BOT_RUNNER_CONTAINER, tools, dropped, stacklet="core")
    rig.runs("up", "core")
    rig.names(BOT_RUNNER_CONTAINER, tools, stacklet="core")
    (rig.instance / ".stack" / "photos.setup-done").unlink()
    rig.docker.forget()

    rig.runs("up", "photos")

    assert rig.docker.recreated("core") == [[BOT_RUNNER_CONTAINER]]
    assert rig.docker.members("stack-core") == {BOT_RUNNER_CONTAINER: True, tools: True}
