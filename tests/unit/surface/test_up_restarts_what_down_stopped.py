"""`./stack down` remembers what it stopped, and a bare `./stack up` starts it.

`down` (all or named stacklets) writes the ids it found running to
`.stack/stopped.json` before it stops them. A bare `up` starts those ids
and nothing else. A stacklet the admin stopped earlier stays stopped.
`up <id>`, `up all`, `restart` and `destroy` take ids off the list.
`stack doctor` reads an exited container of a listed stacklet as the
admin's doing, not a crash.

Driven as in `test_down_all_asks_for_dns.py`: `./stack` as a process on a
fabricated checkout with `docs`, `photos` and `memory`, and Docker as the
stand-in that follows `compose up` and `compose stop`.
"""

from __future__ import annotations

import json

import pytest

from tests.unit.surface.test_down_all_asks_for_dns import Checkout

STACKLETS = ("docs", "memory", "photos", "chatai")


class Rig(Checkout):
    """Four set-up stacklets. Docs, memory and photos run. Chatai is stopped."""

    def states(self) -> dict[str, str | None]:
        return {sid: self.docker.state_of(sid) for sid in STACKLETS}

    def listed(self) -> list[str]:
        path = self.instance / ".stack" / "stopped.json"
        return json.loads(path.read_text()) if path.exists() else []


@pytest.fixture
def rig(tmp_path, docker_with_projects) -> Rig:
    docker = docker_with_projects(docs="running", memory="running", photos="running",
                                  chatai="stopped")
    docker.follows_compose()
    return Rig(tmp_path, docker, STACKLETS)


def running(rig: Rig) -> set[str]:
    return {sid for sid, state in rig.states().items() if state == "running"}


def test_up_after_down_starts_what_ran_and_leaves_chatai_stopped(rig):
    """Docs, memory and photos run. Chatai is set up but stopped.
    The admin runs `stack down`, then `stack up`.
    The three run again. Chatai stays stopped."""
    assert rig.stack("down", "--yes").code == 0
    assert running(rig) == set()

    ran = rig.stack("up")

    assert ran.code == 0, ran.out + ran.err
    assert running(rig) == {"docs", "memory", "photos"}
    assert rig.states()["chatai"] != "running"
    assert rig.listed() == []


def test_up_of_one_stacklet_takes_it_off_the_list(rig):
    """`stack down` ran. The admin runs `stack up photos`, then `stack up`.
    The rest start. Photos starts once."""
    rig.stack("down", "--yes")
    rig.stack("up", "photos")
    assert rig.listed() == ["docs", "memory"]

    ran = rig.stack("up")

    assert ran.code == 0, ran.out + ran.err
    assert running(rig) == {"docs", "memory", "photos"}
    starts = [a for a in rig.docker.commands()
              if a[:1] == ["compose"] and "up" in a and "photos" in " ".join(a)]
    assert len(starts) == 1


def test_up_with_nothing_stopped_starts_nothing(rig):
    """`stack down` never ran. The admin runs `stack up`.
    Nothing starts. The message names `stack up all`."""
    ran = rig.stack("up")

    assert ran.code == 0, ran.out + ran.err
    assert "stack up all" in ran.out + ran.err
    assert rig.docker.state_of("chatai") != "running"
    assert not any(a[:1] == ["compose"] and "up" in a for a in rig.docker.commands())


def test_a_second_down_with_nothing_running_keeps_the_first_set(rig):
    """`stack down` ran twice. The second time nothing ran.
    `stack up` still starts the first set."""
    rig.stack("down", "--yes")
    assert rig.stack("down", "--yes").code == 0
    assert rig.listed() == ["docs", "memory", "photos"]

    rig.stack("up")

    assert running(rig) == {"docs", "memory", "photos"}


def test_down_of_one_stacklet_lists_it(rig):
    """The admin ran `stack down photos`, then runs `stack up`.
    Photos starts. Docs and memory kept running."""
    rig.stack("down", "photos")
    assert rig.listed() == ["photos"]

    rig.stack("up")

    assert running(rig) == {"docs", "memory", "photos"}


def test_up_drops_a_listed_id_that_names_no_stacklet(rig):
    """The list holds an id that no stacklet carries any more.
    `stack up` starts the others and clears the stale id."""
    rig.stack("down", "--yes")
    (rig.instance / ".stack" / "stopped.json").write_text(
        json.dumps(["gone", "docs", "memory", "photos"]))

    rig.stack("up")

    assert running(rig) == {"docs", "memory", "photos"}
    assert rig.listed() == []


def test_up_all_takes_every_started_id_off_the_list(rig):
    """After `stack down`, `stack up all` starts the set-up stacklets.
    The list is empty afterwards."""
    rig.stack("down", "--yes")

    ran = rig.stack("up", "all")

    assert ran.code == 0, ran.out + ran.err
    assert rig.listed() == []


def test_restart_takes_its_id_off_the_list(rig):
    """`stack restart photos` after `stack down` starts photos.
    Docs and memory stay on the list."""
    rig.stack("down", "--yes")

    ran = rig.stack("restart", "photos")

    assert ran.code == 0, ran.out + ran.err
    assert rig.listed() == ["docs", "memory"]


def test_destroy_takes_its_id_off_the_list(rig):
    """`stack destroy photos` after `stack down` removes photos.
    A bare `stack up` then does not name it."""
    rig.stack("down", "--yes")

    ran = rig.stack("destroy", "photos", "--yes")

    assert ran.code == 0, ran.out + ran.err
    assert "photos" not in rig.listed()


def test_a_failed_start_keeps_the_failed_id_on_the_list(rig):
    """Docs fails to start on a bare `stack up`. Memory and photos start.
    Docs stays on the list. The next bare `stack up` tries it again."""
    rig.stack("down", "--yes")
    rig.docker.fail("up", "boom", stacklet="docs")

    rig.stack("up")

    assert "docs" in rig.listed()
    assert "photos" not in rig.listed()


def test_doctor_after_down_reports_no_error_and_names_what_stopped(rig):
    """`stack down --yes` ran. `stack doctor` exits 0.
    It names the stopped stacklets and `stack up`.
    After `stack up` it no longer mentions them."""
    rig.stack("down", "--yes")

    ran = rig.stack("doctor", "--json")
    assert ran.code == 0, ran.out + ran.err
    titles = [f["title"] for f in json.loads(ran.out)["findings"]]
    assert any(t.startswith("Stopped by stack down") and "photos" in t for t in titles)

    rig.stack("up")
    after = json.loads(rig.stack("doctor", "--json").out)["findings"]
    assert not any("Stopped by stack down" in f["title"] for f in after)
