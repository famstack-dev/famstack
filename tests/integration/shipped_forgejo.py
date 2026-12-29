"""What the code stacklet ships for Forgejo: its image and its environment.

`forgejo_container.py` starts a test's own Forgejo with both. They are read
from the stacklet's compose file and manifest, because a copy would get out
of date.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import yaml

from tests.springfield import REPO, make_stack, write_instance


def code_image() -> str:
    """The Forgejo image the code stacklet runs."""
    compose = yaml.safe_load((REPO / "stacklets" / "code" / "docker-compose.yml").read_text())
    return compose["services"]["stack-code"]["image"]


def code_env() -> dict[str, str]:
    """The environment `stack up code` gives Forgejo on the Simpsons' instance.

    ROOT_URL is left out, because Forgejo writes it into every link it gives.
    The rendered one names port 42040 of this Mac, where the rig's Forgejo
    listens."""
    with tempfile.TemporaryDirectory() as root:
        env = make_stack(write_instance(Path(root))).env("code")
    del env["FORGEJO__server__ROOT_URL"]
    return env
