"""The bot runner's token opens only the commands of the Server room.

The bot runner runs the bots of extensions too. It has a token of its own
for the host API, and the API runs only what the stacker bot sends.

The API is driven through its connection handler, with a stand-in `./stack`
that notes each call. The containers' environment comes from the real
manifest and compose file of core.
"""

from __future__ import annotations

import json

import pytest

from stack import docker as docker_client
from stack import env_file, render
from stack.secrets import TomlSecretStore
from stack.stack import Stack
from tests.host_api_tokens import AGENT_TOKEN, CORE_TOKEN, RUNNER_TOKEN, TOKEN_NAME
from tests.springfield import REPO
from tests.unit.surface import test_host_api_callers as callers

# The API over a fabricated instance that has every token.
instance = callers.instance
api = callers.api

RUNNER = "stack-core-bot-runner"
TOOLS = "stack-core-tools"

# Each request of the stacker, and the command that the API runs for it.
SENT_BY_THE_STACKER = {
    "status": ({"cmd": "status"}, ["status", "--json"]),
    "config": ({"cmd": "config"}, ["config", "--json"]),
    "list": ({"cmd": "list"}, ["list", "--json"]),
    "up": ({"cmd": "up", "stacklet": "photos", "surface": "server room"}, ["up", "photos", "--json"]),
    "down": ({"cmd": "down", "stacklet": "all", "surface": "server room"}, ["down", "all", "--json"]),
    "restart": ({"cmd": "restart", "stacklet": "docs", "surface": "server room"},
                ["restart", "docs", "--json"]),
    "allow": ({"cmd": "devices_allow", "code": "K7MP-4XQD", "as": "marge", "shared": ""},
              ["devices", "allow", "K7MP-4XQD", "--json", "--as", "marge"]),
    "allow shared": ({"cmd": "devices_allow", "code": "K7MP-4XQD", "as": "", "shared": "Living room"},
                     ["devices", "allow", "K7MP-4XQD", "--json", "--shared", "Living room"]),
    "dismiss": ({"cmd": "devices_dismiss", "code": "K7MP-4XQD"},
                ["devices", "dismiss", "K7MP-4XQD", "--json"]),
}
OPENED = {request["cmd"] for request, _ in SENT_BY_THE_STACKER.values()}


def ask(api, request: dict, token: str = RUNNER_TOKEN) -> dict:
    return callers.ask(api, {**request, "token": token})


def ran(tmp_path) -> list[str] | None:
    """The arguments of the `./stack` that ran, or None."""
    called = tmp_path / "called"
    return json.loads(called.read_text()) if called.exists() else None


# ── What the runner's token opens ────────────────────────────────────────

@pytest.mark.parametrize("sent", SENT_BY_THE_STACKER)
def test_each_command_of_the_server_room_runs(api, tmp_path, sent):
    request, command = SENT_BY_THE_STACKER[sent]

    reply = ask(api, request)

    assert "error" not in reply
    assert ran(tmp_path) == command


def test_every_other_command_is_refused(api, tmp_path):
    """Given the runner's token. When it asks for any other command that the
    API knows, for one answer or for a stream. Then nothing runs."""
    others = {*api.json_commands.ALLOWED, *api.STREAMED_COMMANDS, "no-such-command"} - OPENED
    assert {"passwords", "env", "search_tokens", "discover", "follow", "runs"} <= others

    for cmd in sorted(others):
        for stream in (False, True):
            reply = ask(api, {"cmd": cmd, "stacklet": "photos", "people": ["marge"], "stream": stream})
            assert set(reply) == {"error"}, (cmd, stream, reply)
    assert ran(tmp_path) is None


def test_a_request_cannot_name_its_caller(api, tmp_path):
    """The limit follows from the token alone, and not from the `surface`."""
    reply = ask(api, {"cmd": "passwords", "people": ["marge"], "surface": "core's tools"})

    assert set(reply) == {"error"}


@pytest.mark.parametrize("cmd", [None, 7, ["passwords"], {"cmd": "list"}])
def test_a_command_that_is_no_text_is_refused(api, tmp_path, cmd):
    assert set(ask(api, {"cmd": cmd})) == {"error"}
    assert ran(tmp_path) is None


# ── The stacklet field ───────────────────────────────────────────────────

@pytest.mark.parametrize("token", [RUNNER_TOKEN, CORE_TOKEN])
@pytest.mark.parametrize("cmd", ["status", "config", "list"])
def test_a_command_without_a_stacklet_refuses_one(api, tmp_path, cmd, token):
    """Given a `stacklet` that names a subcommand. When it is sent with a
    command that takes none. Then nothing runs. `stack config admin` prints
    the admin's password."""
    assert set(ask(api, {"cmd": cmd, "stacklet": "admin"}, token)) == {"error"}
    assert ran(tmp_path) is None


@pytest.mark.parametrize("token", [RUNNER_TOKEN, CORE_TOKEN])
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("stacklet", ["--yes", "-h", "", ["photos"], 7])
def test_a_stacklet_that_is_an_option_or_no_text_is_refused(api, tmp_path, stacklet, stream, token):
    reply = ask(api, {"cmd": "up", "stacklet": stacklet, "stream": stream}, token)

    assert "requires a 'stacklet' field" in reply["error"]
    assert ran(tmp_path) is None


# ── The tokens ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("stored", ["", None])
def test_a_missing_token_of_the_runner_matches_nothing(api, instance, tmp_path, stored):
    """Given an instance without a token for the runner. When a caller sends
    an empty one. Then it is refused, and core's own token still works."""
    store = instance / ".stack" / "secrets.toml"
    store.write_text(f'core__{TOKEN_NAME} = "{CORE_TOKEN}"\n'
                     + ("" if stored is None else 'core__BOT_RUNNER_API_TOKEN = ""\n'))

    for token in ("", None, RUNNER_TOKEN):
        assert set(callers.ask(api, {"cmd": "list", "token": token})) == {"error"}
    assert ran(tmp_path) is None
    assert "error" not in ask(api, {"cmd": "list"}, CORE_TOKEN)


def test_the_runners_token_does_not_open_the_agents_surface(api, tmp_path):
    reply = callers.send(api, f"token {RUNNER_TOKEN} memory find tent\n")

    assert callers.exit_code(reply) == callers.REFUSED_PLAINTEXT
    assert ran(tmp_path) is None


def test_the_agents_token_does_not_open_the_server_rooms_commands(api, tmp_path):
    for request, _ in SENT_BY_THE_STACKER.values():
        assert set(ask(api, request, AGENT_TOKEN)) == {"error"}
    assert ran(tmp_path) is None


def test_no_token_is_in_a_reply_or_in_the_log(api, capsys):
    replies = [ask(api, {"cmd": "list"}), ask(api, {"cmd": "passwords"}),
               ask(api, {"cmd": "runs", "stream": True}), ask(api, {"cmd": "list"}, AGENT_TOKEN),
               callers.send(api, f"token {RUNNER_TOKEN} memory find tent\n")]

    said = json.dumps(replies) + "".join(capsys.readouterr())
    assert not [token for token in (RUNNER_TOKEN, CORE_TOKEN, AGENT_TOKEN) if token in said]


# ── What each container holds ────────────────────────────────────────────

@pytest.fixture
def containers(instance, tmp_path, docker_with_projects):
    """`containers(settings)`: the environment Compose gives each service of
    core with these rendered settings."""
    docker_with_projects()

    def resolved(settings: dict) -> dict[str, dict[str, str]]:
        path = tmp_path / "core.env"
        env_file.write(path, env_file.render(settings))
        return docker_client.compose_service_env(
            REPO / "stacklets" / "core" / "docker-compose.yml", path)

    return resolved


def rendered(instance, tmp_path) -> dict:
    return render.env(Stack(REPO, tmp_path / "data", instance_dir=instance), "core")


def test_each_container_holds_only_its_own_token(instance, tmp_path, containers):
    """Given core's settings as the stack renders them. When Compose fills the
    containers. Then the bot runner has its token under the name that its
    client reads, and the full token under no name."""
    found = containers(rendered(instance, tmp_path))

    assert found[RUNNER][TOKEN_NAME] == RUNNER_TOKEN
    assert CORE_TOKEN not in "".join(found[RUNNER].values())
    assert found[TOOLS][TOKEN_NAME] == CORE_TOKEN
    assert RUNNER_TOKEN not in "".join(found[TOOLS].values())


def test_settings_without_the_runners_token_leave_it_empty(instance, tmp_path, containers):
    """Given settings of a release without the runner's token. Then the runner
    gets no token at all, because the full one never stands in for it."""
    old = rendered(instance, tmp_path)
    del old["BOT_RUNNER_API_TOKEN"]

    assert containers(old)[RUNNER][TOKEN_NAME] == ""


def test_an_installed_instance_gets_a_token_for_the_runner(instance, tmp_path):
    """Given an instance with core's token only. When the stack renders core.
    Then the runner's token is new, and core's is the same."""
    (instance / ".stack" / "secrets.toml").write_text(f'core__{TOKEN_NAME} = "{CORE_TOKEN}"\n')

    env = rendered(instance, tmp_path)

    made = TomlSecretStore(instance / ".stack" / "secrets.toml").all()["core__BOT_RUNNER_API_TOKEN"]
    assert env["BOT_RUNNER_API_TOKEN"] == made and made not in ("", CORE_TOKEN)
    assert env[TOKEN_NAME] == CORE_TOKEN
