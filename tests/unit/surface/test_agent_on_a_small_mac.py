"""The agent's first start on a small Mac asks first.

The agent sends the AI long prompts, and on a 16 GB Mac one of them takes
minutes while other services move to swap. So on a Mac with the small
memory profile (`stack.profile`), the first `stack up agent` asks whether
to start it anyway, default no. A no starts nothing and changes nothing.
On a medium or large Mac, and for an agent already set up, nothing is
asked.

The question is the agent's setup form (ADR-021): a terminal asks it, the
dashboard's Add shows it, and `--answer start_anyway=yes` answers it
without either. Driven through `./stack configure agent` and
`./stack up agent` in this process; the profile comes from
`[core] profile`, so the memory of the Mac running the tests decides
nothing.
"""

from __future__ import annotations

import tomllib

import pytest

from .conftest import StackCLI, write_instance

pytestmark = pytest.mark.usefixtures("docker_with_no_containers")

FORM = "agent.small-mac"


@pytest.fixture
def mac(tmp_path, monkeypatch, as_stack_runs_it):
    """An instance with messages set up and the agent not yet, on a Mac
    with this memory profile."""
    def make(profile: str, ai: str = "") -> StackCLI:
        instance = write_instance(tmp_path, core=f'profile = "{profile}"', extra=ai)
        (instance / ".stack" / "messages.setup-done").touch()
        return StackCLI(instance, monkeypatch)
    return make


def _set_up(cli: StackCLI) -> bool:
    return (cli.instance / ".stack" / "agent.setup-done").exists()


# The secrets a declined start leaves. `stack up` makes them when it renders
# the agent's environment: the agent's token for the host API, the key that
# signs a room's audience, and its token for the lists API. Memory declares
# the last one and uses the same value when it starts.
AGENT_TOKEN_SECRET = "agent__STACK_API_TOKEN"
AGENT_GENERATED_SECRETS = {AGENT_TOKEN_SECRET, "agent__STACK_AUDIENCE_KEY", "memory__LISTS_AGENT_TOKEN"}


def _secrets(cli: StackCLI) -> dict:
    path = cli.instance / ".stack" / "secrets.toml"
    return tomllib.loads(path.read_text()) if path.exists() else {}


def _only_the_agents_token_added(before: dict, after: dict) -> bool:
    """`after` is `before` plus the secrets the agent's environment needs
    (`AGENT_GENERATED_SECRETS`), each with a value, and nothing else."""
    added = set(after) - set(before)
    return (added == AGENT_GENERATED_SECRETS
            and {k: after[k] for k in before} == before and all(after[k] for k in added))


# ── On a small Mac ───────────────────────────────────────────────────────

def test_a_small_mac_is_asked_before_the_agent_starts(mac):
    """Given a small Mac, when the agent is configured for its first start,
    then its form asks whether to start it anyway, and no is the default."""
    form = mac("small")("configure", "agent", "--json").answer["form"]

    assert form["id"] == FORM
    assert form["schema"]["properties"]["start_anyway"]["default"] is False
    assert "16 GB" in form["text"]


def test_no_starts_nothing_and_changes_nothing(mac):
    """Given a small Mac, when `stack up agent` is answered no, then the run
    stops before the install: no setup marker, so nothing installed and no
    container started, and stack.toml as it was.

    The secret store gains exactly the tokens in `AGENT_GENERATED_SECRETS`:
    `stack up` renders a stacklet's environment, which makes the secrets it
    needs, before `on_configure` asks, as it does for messages. Nothing else
    may change there."""
    cli = mac("small")
    toml, secrets = cli.toml(), _secrets(cli)

    ran = cli("up", "agent", "--answer", "start_anyway=no")

    assert ran.code == 1
    assert "Cancelled" in ran.err
    assert not _set_up(cli)
    assert cli.toml() == toml
    assert _only_the_agents_token_added(secrets, _secrets(cli))


def test_up_without_a_terminal_or_an_answer_names_the_form(mac):
    """Nobody to ask: the run stops with the open form, as every setup
    form does, and installs nothing."""
    cli = mac("small")

    ran = cli("up", "agent")

    assert ran.code == 1
    assert FORM in ran.err and "start_anyway" in ran.err
    assert not _set_up(cli)


def test_in_a_terminal_no_is_the_default(mac):
    """Given a terminal, when the question is answered with Enter, then it
    is a no: nothing set up, and the secret store gains only the agent's
    tokens (rendered before the question, as above)."""
    cli = mac("small")
    secrets = _secrets(cli)

    ran = cli("up", "agent", stdin="\n", terminal=True)

    assert ran.code == 1
    assert "Cancelled" in ran.err
    assert not _set_up(cli)
    assert _only_the_agents_token_added(secrets, _secrets(cli))


def test_yes_goes_on_to_start_the_agent(mac):
    ran = mac("small")("configure", "agent", "--json", "--answer", "start_anyway=yes")

    assert ran.answer == {"ready": True}


def test_the_dashboard_offers_the_form_on_add(mac):
    """The dashboard reads `stack list` to choose what Add does: it opens
    the forms for a stacklet whose first start asks in forms."""
    listed = mac("small")("list", "--json").answer

    agent = next(s for s in listed["stacklets"] if s["id"] == "agent")
    assert agent["asks_in_forms"] is True


# ── Where nothing is asked ───────────────────────────────────────────────

@pytest.mark.parametrize("profile", ["medium", "large"])
def test_a_larger_mac_is_not_asked(mac, profile):
    assert mac(profile)("configure", "agent", "--json").answer == {"ready": True}


def test_a_small_mac_with_the_ai_elsewhere_is_not_asked(mac):
    """Given a small Mac whose AI runs on another machine, when the agent is
    configured, then nothing is asked: the long prompts load that machine, not
    this Mac's memory."""
    own_server = '[ai]\nprovider = "external"\nopenai_url = "http://192.0.2.7:8000/v1"\n'

    assert mac("small", own_server)("configure", "agent", "--json").answer == {"ready": True}


def test_a_small_mac_with_the_managed_ai_is_asked(mac):
    """Given a small Mac whose AI the stack runs on it, when the agent is
    configured, then the form asks, as without any route chosen."""
    managed = '[ai]\nprovider = "managed"\n'

    form = mac("small", managed)("configure", "agent", "--json").answer["form"]

    assert form["id"] == FORM


@pytest.mark.parametrize("address", ["http://localhost:8000/v1", "http://127.0.0.1:8000/v1"])
def test_a_small_mac_with_its_own_ai_server_on_this_mac_is_asked(mac, address):
    """Given a small Mac whose own AI server runs on this Mac, when the agent
    is configured, then the form asks: the long prompts load this Mac's
    memory as with the managed route."""
    own_server = f'[ai]\nprovider = "external"\nopenai_url = "{address}"\n'

    form = mac("small", own_server)("configure", "agent", "--json").answer["form"]

    assert form["id"] == FORM


def test_an_agent_set_up_already_is_not_asked(mac):
    cli = mac("small")
    (cli.instance / ".stack" / "agent.setup-done").touch()

    assert cli("configure", "agent", "--json").answer == {"ready": True}
