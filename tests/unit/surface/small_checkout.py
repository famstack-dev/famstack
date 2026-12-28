"""A small checkout for the tests of `./stack`'s own commands.

Two stacklets, `kettle` and `toaster`, are set up and run. The toaster
needs the kettle, because a test then sees the order of a stop and a start.
The commands run in this process through `stack.cli.main`. They run from
this checkout and against its own instance. A command that writes into "the
checkout" or "the instance" therefore never reaches the repo. The fixture
`house` (conftest) makes it:

    ran = house.stack("down", "kettle")
    assert ran.code == 0
    assert house.room.heard == ["kettle was stopped."]

Docker is the stand-in that follows `compose up` and `stop`. The home
folder and the Server room are the test's too. A snapshot runs
`tmutil` to keep its folder out of Time Machine. Here `tmutil` does nothing,
because the Mac's own takes seconds and changes the Mac's settings.
"""

from __future__ import annotations

import os
from pathlib import Path

from tests.docker_projects_answer import stacklet_of

from .conftest import Ran, StackCLI
from .test_down_all_asks_for_dns import Checkout

STACKLETS = ("kettle", "toaster")


class House(Checkout):
    """The checkout with the two stacklets, and its Server room (`room`)."""

    def __init__(self, root: Path, docker, monkeypatch, notify):
        super().__init__(root, docker, STACKLETS)
        (self.root / "stacklets" / "toaster" / "stacklet.toml").write_text(
            'id = "toaster"\nname = "toaster"\nrequires = ["kettle"]\n'
            '[env]\ngenerate = ["CRUMBS"]\n[env.defaults]\nCRUMBS = "{toaster__CRUMBS}"\n')
        self.room = notify(self.root)
        monkeypatch.setenv("HOME", str(root / "home"))
        tmutil = root / "bin" / "tmutil"
        tmutil.parent.mkdir()
        tmutil.write_text("#!/bin/sh\n")
        tmutil.chmod(0o755)
        monkeypatch.setenv("PATH", str(tmutil.parent), prepend=os.pathsep)
        self._run = StackCLI(self.instance, monkeypatch)
        monkeypatch.chdir(self.root)

    def stack(self, *args: str, answer: str | None = None) -> Ran:
        """Run `./stack <args>`. `answer` is what a person types in a terminal."""
        return self._run(*args, stdin=answer or "", terminal=answer is not None)

    def steps(self) -> list[tuple[str, str]]:
        """The compose starts and stops, in order: `("stop", "kettle")`."""
        return [(step, stacklet_of(argv)) for argv in self.docker.commands()
                for step in ("up", "stop", "down") if argv[:1] == ["compose"] and step in argv]
