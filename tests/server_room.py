"""The Server room a test's checkout talks to: it records what it hears.

`./stack` posts its chat notices by running its own checkout's `./stack
messages send famstack <text>`, a process of its own. The fixture `notify`
puts a recording `./stack` into a test's checkout. No notice leaves the
test then, and the test reads what the room would have shown:

    room = notify(checkout)          # checkout/stack now records
    ...                              # `stack down kite` runs there
    assert room.heard == ["Kite was stopped."]

It stands in for a program at its path and replaces no code. It therefore
works for a command that runs as a process, and wherever the function that
posts a notice lives. It needs a checkout of the test's own. A test over the
repo's stacklets makes one with `checkout_of_the_repo`.

The recorder takes only `messages send famstack`. It refuses every other
command with exit code 125 and names it on stderr.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.springfield import REPO

__all__ = ["ServerRoom", "checkout_of_the_repo", "notify"]

# Each text ends with a NUL, because a notice can have several lines. The
# answer is the one `stack messages send --json` gives.
_RECORDER = """#!/bin/sh
if [ "$1 $2 $3" != "messages send famstack" ]; then
  echo "the recording ./stack answers no: stack $*" >&2; exit 125
fi
printf '%s\\0' "$4" >> "{heard}"
echo '{{"ok": true}}'
"""


class ServerRoom:
    """The Server room of `checkout`, which keeps its texts in `log`."""

    def __init__(self, checkout: Path, log: Path):
        self._log = log
        program = checkout / "stack"
        program.write_text(_RECORDER.format(heard=log), encoding="utf-8")
        program.chmod(0o755)

    @property
    def heard(self) -> list[str]:
        """Every text posted so far, oldest first."""
        return self._log.read_text(encoding="utf-8").split("\0")[:-1] if self._log.exists() else []


def checkout_of_the_repo(root: Path) -> Path:
    """Make `root/checkout`, a checkout with the repo's stacklets, and
    return it. Its stacklets are a link to the repo's. Its other files, such
    as its `./stack`, are the test's."""
    checkout = root / "checkout"
    checkout.mkdir(parents=True)
    (checkout / "stacklets").symlink_to(REPO / "stacklets")
    return checkout


@pytest.fixture
def notify(tmp_path_factory):
    """`notify(checkout)` silences and records the checkout's chat notices.
    The record is outside the checkout, because a test may compare or
    uninstall what the checkout holds."""
    def in_checkout(checkout: Path) -> ServerRoom:
        return ServerRoom(checkout, tmp_path_factory.mktemp("server-room") / "heard")
    return in_checkout
