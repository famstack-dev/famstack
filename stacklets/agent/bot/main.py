"""The agent container's program: Stacky's account, logged in and answering.

`stack up agent` starts the container, and the container runs this
module. Compose fills the environment from the agent's rendered `.env`.
The module builds `AgentBot` from that environment and runs it until it
ends. Then the program exits, and Docker starts it again
(`restart: unless-stopped`).

    python -m stacklets.agent.bot.main      # the container's command

| Variable | What it gives |
|---|---|
| `MATRIX_HOMESERVER` | Synapse's address on the stack network |
| `AGENT_BOT_ID`, `MATRIX_SERVER_NAME` | the account: `@stacky-bot:simpson` |
| `AGENT_MATRIX_PASSWORD` | the password core's bot runner created the account with |
| `AGENT_NAME` | the display name, `[agent] name` |
| `AGENT_HOME` | the agent's data folder, `/data/agent` unless set |

The account's login state stays in `<home>/bot/`, the folder core's bot
runner looks in to decide whether the account still has to be created.
A missing password or command list ends the program with one line. The
line says what to do, because a trace in a restart loop says nothing. A stop
request (`stack down agent`) ends it within `STOP_GRACE` seconds, also
while the login is still retried.
"""

from __future__ import annotations

import asyncio
import os
import signal
import sys
from collections.abc import Mapping
from pathlib import Path

__all__ = ["main", "run"]

# nanobot's runtime folder holds the modules the adapter still imports by
# their bare names (`brief`, `join_greeting`, `voice_trigger`). It goes on
# the path here and not through PYTHONPATH, because its `sitecustomize.py`
# would then patch nanobot at every interpreter start.
_RUNTIME = Path(__file__).resolve().parents[1] / "runtime"
# The agent's data folder in the container.
HOME = "/data/agent"
# Seconds a stop request waits for the bot to end before the run is
# cancelled. A login that is still retried does not watch the stop flag,
# and compose kills the container 10 seconds after its stop request.
STOP_GRACE = 5.0


def main() -> None:
    """Run the agent until it ends. Exit 1 with one line when it cannot start."""
    if str(_RUNTIME) not in sys.path:
        sys.path.append(str(_RUNTIME))
    try:
        asyncio.run(run(os.environ))
    except RuntimeError as e:
        print(f"[agent] {e}", file=sys.stderr)
        sys.exit(1)


async def run(environ: Mapping[str, str]) -> None:
    """Log in as the agent's account and answer until the bot stops.

    Raises `RuntimeError` when the password is missing, or when the
    command list `stack up agent` writes is missing or damaged.
    """
    from loguru import logger

    from .agent import AgentBot

    password = environ.get("AGENT_MATRIX_PASSWORD", "")
    if not password:
        raise RuntimeError(
            "no chat password: the secret agent__AGENT_BOT_PASSWORD is missing. "
            "Delete .stack/agent.setup-done, then run './stack up agent': its install writes it.")
    bot = AgentBot(homeserver=environ["MATRIX_HOMESERVER"],
                   user_id=f"@{environ['AGENT_BOT_ID']}:{environ['MATRIX_SERVER_NAME']}",
                   password=password,
                   session_dir=str(Path(environ.get("AGENT_HOME") or HOME) / "bot"))
    bot.display_name = environ.get("AGENT_NAME") or None
    # The container's log names the account and the server it logs in to,
    # because a wrong address otherwise shows only as retried logins.
    logger.info("[agent] {} logs in to {}", bot.user_id, bot.homeserver)
    loop = asyncio.get_running_loop()
    running = asyncio.current_task()
    assert running is not None

    def stop_requested() -> None:
        asyncio.ensure_future(bot.stop())
        loop.call_later(STOP_GRACE, running.cancel)

    loop.add_signal_handler(signal.SIGTERM, stop_requested)
    try:
        await bot.start()
    except asyncio.CancelledError:
        logger.info("[agent] stopped")


if __name__ == "__main__":
    main()
