"""The host API runs `./stack` only for a plain stacklet id.

A caller names a stacklet in the field `stacklet`, and the API puts it on
the command line. An option there changes the command: `stack down --yes`
stops every stacklet. For any value that is not a stacklet id, the API
answers an error and starts no `./stack`. This holds for every command.

Driven through the API's own connection handler with core's token, as
core's containers call it. `./stack` is the wrapper of
`test_join_notice.py`: it notes what it was called with, then runs the
real CLI on a fabricated instance.
"""

from __future__ import annotations

import pytest

from .conftest import write_instance
from .test_host_api_family import ask
from .test_join_notice import api_on

pytestmark = pytest.mark.usefixtures("docker_with_no_containers")

NAMING_A_STACKLET = ["up", "down", "restart", "env", "logs", "configure"]


@pytest.fixture
def api(tmp_path, monkeypatch):
    return api_on(tmp_path, write_instance(tmp_path), monkeypatch)


def ran_stack(tmp_path) -> bool:
    return (tmp_path / "called").exists()


@pytest.mark.parametrize("cmd", [*NAMING_A_STACKLET, "list", "status", "config", "family"])
@pytest.mark.parametrize("sid", ["--yes", "../x"])
def test_a_value_that_is_no_stacklet_id_runs_nothing(api, tmp_path, cmd, sid):
    """Given a request with `--yes` or a path as its stacklet, the API
    answers an error and runs no `./stack`. This holds for the commands
    that need no stacklet too."""
    reply = ask(api, {"cmd": cmd, "stacklet": sid})

    assert reply.get("error"), reply
    assert not ran_stack(tmp_path)


@pytest.mark.parametrize("sid", ["photos,core", "photos --yes", "photos\n", "Photos", " ",
                                 7, ["photos"], {"id": "photos"}, True, 0, []])
@pytest.mark.parametrize("stream", [False, True])
def test_only_text_in_the_form_of_an_id_is_an_id(api, tmp_path, sid, stream):
    """Any other value gets the error that names the field. This holds for
    a one-line request and for a stream."""
    reply = ask(api, {"cmd": "up", "stacklet": sid, "stream": stream})

    assert "'stacklet'" in reply["error"]
    assert not ran_stack(tmp_path)


@pytest.mark.parametrize("cmd", NAMING_A_STACKLET)
@pytest.mark.parametrize("request_field", [{}, {"stacklet": ""}, {"stacklet": None}])
def test_a_command_that_needs_a_stacklet_names_the_missing_field(api, tmp_path, cmd, request_field):
    reply = ask(api, {"cmd": cmd, **request_field})

    assert "'stacklet'" in reply["error"]
    assert not ran_stack(tmp_path)


def test_a_stacklet_id_still_reaches_the_command(api, tmp_path):
    """Resting state: core's environment, which the tools server reads."""
    reply = ask(api, {"cmd": "env", "stacklet": "core"})

    assert "error" not in reply or not reply["error"], reply
    assert ran_stack(tmp_path)
