"""The engine's log lines in the bot runner's log.

The engine logs through the standard library, under `agent.*` names. It
does this because it imports no famstack code (ADR-025). The bot runner
logs through loguru. `log_to_loguru` forwards the engine's lines. Then
`stack logs` shows both in one place.

    log_to_loguru()
    logging.getLogger("agent.loop").info("turn done")   # "[agent.loop] turn done" in the runner's log
"""

from __future__ import annotations

import logging

from loguru import logger

__all__ = ["log_to_loguru"]


def log_to_loguru() -> None:
    """Route stdlib `agent` loggers to loguru once at INFO and above.

    A second call adds no second handler.
    """
    agent = logging.getLogger("agent")
    if not any(isinstance(h, _ToLoguru) for h in agent.handlers):
        agent.addHandler(_ToLoguru())
    agent.setLevel(logging.INFO)


class _ToLoguru(logging.Handler):
    """Forward stdlib `agent.*` logs into the bot runner's loguru sink."""

    def emit(self, record: logging.LogRecord) -> None:
        level = record.levelname if record.levelname in ("DEBUG", "INFO", "WARNING", "ERROR",
                                                         "CRITICAL") else record.levelno
        logger.opt(exception=record.exc_info).log(level, "[{}] {}", record.name,
                                                  record.getMessage())
