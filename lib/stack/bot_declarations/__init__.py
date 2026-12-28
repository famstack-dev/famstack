"""The bots that stacklets declare, and what core's env gives the bot runner.

    from stack.bot_declarations import bot_dir, declaration_files, password_name, read

    from stack import bot_declarations
    bot_declarations.runner_env.template_vars(...)

`declarations` finds and reads the `bot.toml` files, for the host and for
the bot runner. `runner_env` is the host's side only: the values of core's
env that the bot runner needs from the instance.

Standard library only, because the host's command line imports it.
"""

from . import runner_env
from .declarations import bot_dir, declaration_files, password_name, read

__all__ = ["bot_dir", "declaration_files", "password_name", "read", "runner_env"]
