"""Secrets in a stacklet's rendered env: the file's mode, and what is shown.

`stack up` writes the env to a stacklet's `.env`, which holds passwords and
tokens in plain text. Only its owner may read the file. `stack env` and the
host API's `env` show the same settings, with each secret hidden. Core's
tools server needs two of the secrets for its searches, and gets only those
two from the host API's `search_tokens`.

The instance is fabricated. Commands run as `./stack` in a process of their
own. The host API is driven through its connection handler, and runs the
real `./stack`.
"""

from __future__ import annotations

import importlib.util
import json
import socket
import stat
import subprocess
import threading
from pathlib import Path

import pytest

from stack import env_file
from stack.secrets import TomlSecretStore
from stack.stack import Stack
from tests.host_api_tokens import AGENT_TOKEN, CORE_TOKEN, give_tokens

REPO = Path(__file__).resolve().parents[3]
HIDDEN = "(hidden)"
SECRETS = {("global", "ADMIN_PASSWORD"): "the-admin", ("docs", "DB_PASSWORD"): "the-database",
           ("docs", "API_TOKEN"): "the-paperless-token", ("photos", "API_KEY"): "the-immich-key",
           ("mail", "HOME_IMAP_PASSWORD"): "the-mailbox", ("docs", "EMPTY"): ""}


@pytest.fixture
def instance(tmp_path, monkeypatch) -> Path:
    """An instance with documents, photos and one mail account set up."""
    root = tmp_path / "instance"
    (root / ".stack").mkdir(parents=True)
    (root / "stack.toml").write_text(
        f'[core]\ndata_dir = "{tmp_path / "data"}"\nextension_dirs = ["{tmp_path / "extensions"}"]\n'
        '[[mail.accounts]]\nname = "home"\nimap_host = "imap.example"\n')
    store = TomlSecretStore(root / ".stack" / "secrets.toml")
    for (stacklet, name), value in SECRETS.items():
        store.set(stacklet, name, value)
    give_tokens(root)
    monkeypatch.setenv("STACK_DIR", str(root))
    return root


def shown(*args: str) -> str:
    """What `./stack env <args>` prints."""
    run = subprocess.run([str(REPO / "stack"), "env", *args],
                         capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    return run.stdout


def lines(text: str) -> dict[str, str]:
    """The settings `stack env` prints for people, by name."""
    return dict(line.strip().split("=", 1) for line in text.splitlines() if "=" in line)


def extension(instance: Path, defaults: str) -> None:
    """The extension `kettle` with these `[env.defaults]`."""
    folder = instance.parent / "extensions" / "kettle"
    folder.mkdir(parents=True)
    (folder / "stacklet.toml").write_text(f'id = "kettle"\n[env.defaults]\n{defaults}')


# ── The file ─────────────────────────────────────────────────────────────

def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


@pytest.mark.parametrize("installed", [False, True])
def test_the_rendered_env_file_is_readable_only_by_its_owner(instance, installed):
    """Given no rendered file, or one that others can read. When the stack
    renders it, then only its owner can read it."""
    extension(instance, 'KETTLE_PASSWORD = "{admin_password}"\n')
    path = instance / ".stack" / "env" / "kettle.env"
    if installed:
        path.parent.mkdir(parents=True)
        path.write_text("OLD=1\n")
        path.chmod(0o644)

    Stack(REPO, instance.parent / "data", instance_dir=instance).refresh_env("kettle")

    assert mode(path) == 0o600
    assert env_file.read(path)["KETTLE_PASSWORD"] == "the-admin"


def test_a_write_that_fails_leaves_no_file_behind(tmp_path):
    """A leftover would hold every secret of the file, in a checkout."""
    (tmp_path / ".env" / "in-the-way").mkdir(parents=True)

    with pytest.raises(OSError):
        env_file.write(tmp_path / ".env", 'DB_PASSWORD="the-database"\n')

    assert [path.name for path in tmp_path.iterdir()] == [".env"]


# ── `stack env` ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("stacklet", ["docs", "core", "code"])
def test_stack_env_shows_no_stored_secret(instance, stacklet):
    """Given secrets in the store. When `stack env` prints an env for people
    or as JSON, then no stored secret is in it. Core's has them inside JSON
    values too, and code has the admin password under a lowercase name."""
    text, as_json = shown(stacklet), shown(stacklet, "--json")
    stored = TomlSecretStore(instance / ".stack" / "secrets.toml").all().values()

    for secret in filter(None, stored):
        assert secret not in text and secret not in as_json
    assert HIDDEN in lines(text).values()
    assert HIDDEN in json.loads(as_json)["env"].values()


def test_stack_env_shows_the_secrets_on_request(instance):
    assert lines(shown("docs", "--show"))["DB_PASSWORD"] == "the-database"
    assert json.loads(shown("docs", "--show", "--json"))["env"]["DB_PASSWORD"] == "the-database"


def test_a_secret_is_hidden_by_its_value_and_other_settings_stay(instance):
    """Given a setting whose name does not tell that it holds a secret, then
    its value is hidden. An empty secret stays visibly empty, and an empty
    secret in the store hides no setting."""
    extension(instance, 'LOGIN = "{docs__DB_PASSWORD}"\nZONE = "Springfield"\n'
                        'BLANK = ""\nUNSET_TOKEN = ""\n')

    env = lines(shown("kettle"))

    assert env["LOGIN"] == HIDDEN
    assert (env["ZONE"], env["BLANK"], env["UNSET_TOKEN"]) == ("Springfield", "", "")


# ── The host API ─────────────────────────────────────────────────────────

@pytest.fixture
def ask(instance):
    """Sends the host API one request, as a container does, and returns its answer."""
    spec = importlib.util.spec_from_file_location(
        "famstack_api", REPO / "stacklets" / "core" / "famstack-api.py")
    api = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(api)

    def send(request: dict, token: str = CORE_TOKEN) -> dict:
        ours, theirs = socket.socketpair()
        handler = threading.Thread(target=api.handle_client, args=(theirs,))
        handler.start()
        with ours, ours.makefile("r", encoding="utf-8") as reply:
            ours.sendall((json.dumps({**request, "token": token}) + "\n").encode())
            answer = reply.read()
        handler.join()
        return json.loads(answer)
    return send


@pytest.mark.parametrize("extra", [{}, {"show": True}, {"options": ["--show"]}])
def test_the_host_api_shows_no_secret_whatever_the_request_adds(ask, extra):
    env = ask({"cmd": "env", "stacklet": "docs", **extra})["env"]

    assert env["DB_PASSWORD"] == HIDDEN


def test_the_host_api_takes_no_option_as_a_stacklet(ask):
    assert "env" not in ask({"cmd": "env", "stacklet": "--show"})


def test_search_tokens_answers_with_the_two_tokens_of_the_searches(ask):
    """The request names nothing: whatever it adds, the answer is the same."""
    answer = ask({"cmd": "search_tokens", "stacklet": "code", "key": "ADMIN_PASSWORD"})

    assert answer == {"tokens": {"PAPERLESS_TOKEN": "the-paperless-token",
                                 "IMMICH_API_KEY": "the-immich-key"}}


def test_search_tokens_are_empty_before_the_services_are_set_up(ask, instance):
    store = TomlSecretStore(instance / ".stack" / "secrets.toml")
    store.clear("docs")
    store.clear("photos")

    assert ask({"cmd": "search_tokens"}) == {
        "tokens": {"PAPERLESS_TOKEN": "", "IMMICH_API_KEY": ""}}


def test_search_tokens_are_refused_to_the_agent(ask):
    assert "tokens" not in ask({"cmd": "search_tokens"}, token=AGENT_TOKEN)


def test_discover_names_every_command_the_api_takes(ask):
    """Both directions: a command it lists is known, and an unknown command's
    answer names the same commands."""
    listed = set(ask({"cmd": "discover"})["commands"])

    assert "search_tokens" in listed
    assert set(ask({"cmd": "no-such-command"})["allowed"]) == listed | {"discover"}
