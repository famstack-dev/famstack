"""What core's env gives the bot runner from the instance, as template variables.

    template_vars(instance_dir, roots, "Stacky", "stacky-bot", secrets)
    # {"agent_name": "Stacky", "agent_handle": "stacky-bot", "agent_room": "stacky",
    #  "enabled_stacklets": "core,docs",
    #  "bot_passwords_json": '{"docs__ARCHIVIST_BOT_PASSWORD": "..."}'}

Core's manifest renders them into its env file (`stack.render.template_vars`).
The bot runner gets these values because it must not mount `.stack/`. That
folder holds the password of every service and the Mac's admin key.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

from .declarations import bot_dir, declaration_files, password_name, read


def template_vars(instance_dir: Path, roots: Sequence[Path], agent_name: str,
                  agent_handle: str, secrets: Mapping[str, str]) -> dict[str, str]:
    """The agent's identity, the set up stacklets and their bots' passwords.

    `roots` are the folders of stacklets that the runner mounts, in its
    order. The agent's name, handle and room all follow from `[agent] name`
    in `stack.toml`: "Merlin" is @merlin-bot in the room #merlin.

    The lists are in a fixed order, because a changed value recreates the
    runner.
    """
    enabled = enabled_stacklets(instance_dir)
    # The agent's id is the one variable of core's env that a declared id uses.
    found = passwords(enabled, roots, {"AGENT_BOT_ID": agent_handle}, secrets)
    return {
        "agent_name": agent_name,
        "agent_handle": agent_handle,
        "agent_room": agent_handle.removesuffix("-bot"),
        "enabled_stacklets": ",".join(enabled),
        # Compose expands `$` in an env file. JSON can spell it without one.
        "bot_passwords_json": json.dumps(found).replace("$", "\\u0024"),
    }


def enabled_stacklets(instance_dir: Path) -> list[str]:
    """The ids of the set up stacklets, sorted, from their setup markers. A
    stopped one stays in the list. Core is always in it, because core has
    no marker on its first start."""
    markers = (instance_dir / ".stack").glob("*.setup-done")
    return sorted({marker.stem for marker in markers} | {"core"})


def passwords(stacklet_ids: Iterable[str], roots: Sequence[Path], env: Mapping[str, str],
              secrets: Mapping[str, str]) -> dict[str, str]:
    """The passwords of the bots these stacklets declare, by `password_name`.

    Only an exact name in `secrets` counts. The store's own lookup falls
    back to `global__`, which would hand out the admin password. A bot
    without a stored password is left out, and the runner names it in its
    log. A declaration that does not read is left out too, because the
    env of every stacklet is rendered with this map.
    """
    found = {}
    for stacklet_id in stacklet_ids:
        for path in declaration_files(bot_dir(stacklet_id, roots)):
            try:
                name = password_name(stacklet_id, read(path, env))
            except (OSError, ValueError):
                continue
            if name in secrets:
                found[name] = secrets[name]
    return found
