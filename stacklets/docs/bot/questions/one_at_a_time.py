"""One question at a time, over all processes of the bot runner.

    with one_question_at_a_time() as free:
        if not free:
            return "I am reading another document."

The lock is a file's, because each question is a process of its own.
A long document keeps the model busy, and a second one would make both miss their deadline.
The system frees the lock when its process ends, also when it is killed.
"""

from __future__ import annotations

import contextlib
import fcntl
import tempfile
from collections.abc import Iterator
from pathlib import Path

_LOCK = "document-question.lock"


@contextlib.contextmanager
def one_question_at_a_time() -> Iterator[bool]:
    """True while this process holds the turn, False when another one has it. It never waits."""
    with (Path(tempfile.gettempdir()) / _LOCK).open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True
