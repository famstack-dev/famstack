"""The agent knows what the commands of a granted extension do.

An extension says it in its `cli/status.toml`. The agent's container mounts
no extension. Because of this, `stack up agent` copies the data next to the
command list.
The test runs that start hook on an instance with the extension `kettle`,
and then the bot as its program builds it.
"""

from __future__ import annotations

from .command_list import start_agent
from .matrix_bot import Bot
from .paths import load_bot
from .test_agent_own_runtime import StackServer

STATUS = """\
["status"]
kind = "live"
en = "Checking the kettle…"

["boil"]
kind = "action"
takes = "rest"
actor = "--by"
en = "Boiling the water"
done = {en = "The water is hot."}
"""


def _with_a_kettle(root):
    """An extensions folder with the stacklet `kettle`."""
    cli = root / "extensions" / "kettle" / "cli"
    cli.mkdir(parents=True)
    (cli.parent / "stacklet.toml").write_text('id = "kettle"\nname = "Kettle"\ntype = "host"\n')
    for name in ("status", "boil"):
        (cli / f"{name}.py").write_text('HELP = "The kettle"\n')
    (cli / "status.toml").write_text(STATUS)
    return root / "extensions"


async def test_a_granted_extensions_commands_are_known_everywhere(
        bot, homeserver, model_server, tmp_path, monkeypatch):
    """A turn that uses a granted kettle shows the kettle's own data.

    The status notice has its line. The API hears who asked. The receipt has
    its sentence.

    The fixture `bot` stands for the environment. This bot is a second one,
    on an instance that has the extension."""
    monkeypatch.setenv("LANGUAGE", "en")
    session = start_agent(tmp_path / "house", extensions=_with_a_kettle(tmp_path), allow="kettle")
    kettle_bot = Bot(load_bot(), homeserver, tmp_path, session_dir=session,
                     plugins=["status-line"])
    stack_api = StackServer()
    kettle_bot.bot.api.host, kettle_bot.bot.api.port = "127.0.0.1", stack_api.port
    # The status notice shows from the third round of tools.
    for command in ("kettle status", "memory history", "kettle status", "kettle boil 3"):
        model_server.calls(("stack", {"command": command}))
    model_server.answers("Tea time.")
    try:
        await kettle_bot.types("Boil the water, please")
    finally:
        await kettle_bot.close()
        stack_api.close()

    notices = [m["body"] for m in homeserver.sent if m.get("msgtype") == "m.notice"]
    assert notices[0].startswith("Checking the kettle")
    assert stack_api.lines[-1] == ["kettle", "boil", "3", "--by", "homer"]
    assert homeserver.sent[-1]["body"].splitlines() == ["Tea time.", "", "✓ The water is hot."]
