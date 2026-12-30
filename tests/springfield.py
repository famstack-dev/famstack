"""The Simpsons' instance, fabricated, and the Stack `./stack` builds over it.

A stack.toml, users.toml and secrets file for the Simpsons, with the
stacklets the repo ships. Nothing in it points at a real service: no
Docker, no model, no network beyond localhost. Any test that runs a
`./stack` command through `Stack.run_cli_command` builds its instance here,
whichever module it tests:

    stack = make_stack(write_instance(tmp_path))
    stack.run_cli_command("memory", "history", [])

A module's test instance (`tests/<module>/unit/instance.py`) builds on it
with what that module's `stack up` leaves in the instance.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

USERS = """
[[users]]
id       = "homer"
name     = "Homer Simpson"
email    = "homer@springfield.example"
password = "donuts"
role     = "admin"

[[users]]
id       = "marge"
name     = "Marge Simpson"
email    = "marge@springfield.example"
password = "pretzels"
role     = "member"
"""


def write_instance(root: Path, *, extra: str = "",
                   server_name: str | None = "springfield.example",
                   data_dir: Path | None = None, core: str = "",
                   secrets: dict[str, str] | None = None,
                   extension_dirs: list[Path] | None = None,
                   language: str = "en", timezone: str = "America/Chicago") -> Path:
    """Write a Simpsons instance under `root` and return its directory.

    `extension_dirs` are the folders with the test's own extensions. The bot
    runner mounts the first one. The default is an empty folder, because
    discovery must not see the extensions of the Mac that runs the suite.
    `host` is set, because no command should have to work out a LAN address.

    `server_name` is the Matrix server's name. None leaves `[messages]` out.
    `data_dir` is where the stacklets keep their data, or `<root>/data`.
    `core` is more lines of `[core]`, and `secrets` are more secrets. Both
    are written as a stacklet's `stack up` leaves them.

    `extra` is appended to stack.toml for a test that needs one more section.
    `language` is `[core] language`, and `timezone` is `[core] timezone`.
    """
    messages = f'[messages]\nserver_name = "{server_name}"\n' if server_name else ""
    data_dir = data_dir or root / "data"
    instance = root / "instance"
    (instance / ".stack").mkdir(parents=True, exist_ok=True)
    extension_dirs = extension_dirs or [root / "extensions"]
    for d in extension_dirs:
        d.mkdir(parents=True, exist_ok=True)
    searched = ", ".join(f'"{d}"' for d in extension_dirs)
    data_dir.mkdir(parents=True, exist_ok=True)
    (instance / "stack.toml").write_text(
        f'[core]\nname = "stack"\ndomain = ""\nhost = "127.0.0.1"\n'
        f'data_dir = "{data_dir}"\nextension_dirs = [{searched}]\n'
        f'timezone = "{timezone}"\nlanguage = "{language}"\n{core}\n{messages}{extra}',
        encoding="utf-8")
    (instance / "users.toml").write_text(USERS, encoding="utf-8")
    held = {"global__ADMIN_PASSWORD": "donuts", **(secrets or {})}
    (instance / ".stack" / "secrets.toml").write_text(
        "".join(f'{key} = "{value}"\n' for key, value in held.items()), encoding="utf-8")
    return instance


def make_stack(instance: Path, root: Path = REPO):
    """The Stack `./stack` builds for `instance`. Its stacklets are those of
    the checkout `root`, which is the repo by default."""
    from stack import Stack
    from stack.output import CollectorOutput

    data = tomllib.loads((instance / "stack.toml").read_text())["core"]["data_dir"]
    return Stack(root=root, data=Path(data), instance_dir=instance, output=CollectorOutput())


def rendered_env(instance: Path, stacklet_id: str) -> dict:
    """The environment that `stack up <stacklet_id>` gives the containers."""
    from stack import render

    return render.env(make_stack(instance), stacklet_id)
