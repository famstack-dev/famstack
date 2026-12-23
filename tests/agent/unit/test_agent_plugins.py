"""Which optional modules the family agent switches on.

The status line used to ask a model for its line. It ran only with a
small model of its own (`[ai.models] "agent-bot.voice"`), because on the
agent's model it slowed every call. Its lines now come with the commands
(`cli/status.toml`). Thus it needs no model at all.
"""

from __future__ import annotations


from .command_list import start_agent
from .paths import BOT, FAMILIAR, FAMSTACK as _REPO, STACKY, load_bot  # noqa: E402,F401



def _agent():
    return load_bot()


def _plugins_of(bot) -> list[str]:
    """The plugins the bot's model turn tells about each turn, by name."""
    return [p.name for p in bot.agent.answerers.answerers[-1].plugins.plugins]


def test_the_status_line_needs_no_model_of_its_own(tmp_path):
    bot = _as_famstack_runs_it(tmp_path, plugins=["status-line", "personality"])

    assert {"status-line", "personality"} <= set(_plugins_of(bot))


def _as_famstack_runs_it(tmp_path, handle="stacky-bot", **settings):
    """The bot as famstack's runner starts it for the agent's account: the
    login state in the agent stacklet's data dir, and the declaring
    bot.toml's `[settings]`, none by default."""
    return _agent().AgentBot(homeserver="http://127.0.0.1:1", user_id=f"@{handle}:home.test",
                             password="test", session_dir=str(start_agent(tmp_path)),
                             **settings)


def test_the_login_is_named_after_the_account_whatever_the_agent_is_called(tmp_path):
    """A family that renames the agent gets another handle. The login
    follows the handle, not the bot's name. Its key store and its session
    file do the same."""
    assert _as_famstack_runs_it(tmp_path, "merlin-bot").name == "merlin-bot"


def test_the_agent_keeps_its_records_in_its_own_data_folder(tmp_path):
    """The records sit next to the account's login, inside the agent's
    data folder. A snapshot of the agent holds them. `stack destroy agent`
    removes them. A new name for the agent keeps them."""
    bot = _as_famstack_runs_it(tmp_path)

    assert bot.records == tmp_path / "data" / "agent" / "stacky"
    assert bot.agent.conversations.folder.parent == bot.records


def test_the_profiles_settings_apply_when_famstack_names_none(tmp_path):
    """famstack's agent declaration carries no settings for this runtime.
    Stacky's profile says which plugins run."""
    bot = _as_famstack_runs_it(tmp_path)

    assert {"status-line", "personality", "aloud"} <= set(_plugins_of(bot))
    assert [a.name for a in bot.agent.answerers.answerers] == ["courtesy", "direct", ""]


def test_familiars_own_log_reaches_the_bot_runners_log():
    """The bot runner shows loguru only: a warm-up's line was invisible on the test machine."""
    import logging

    from loguru import logger
    _agent()
    lines = []
    sink = logger.add(lambda message: lines.append(str(message)), level="INFO")
    try:
        logging.getLogger("agent.warmup").info("warmed a conversation: %s of %s tokens", 17, 18)
    finally:
        logger.remove(sink)

    assert any("[agent.warmup] warmed a conversation: 17 of 18 tokens" in line for line in lines)
