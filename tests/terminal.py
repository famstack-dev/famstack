"""The terminal a test types into, for code that reads answers with `input()`.

A hook, the installer and a CLI command ask a question with `input()`, which
reads standard input and writes the question to standard output. A test
gives it the answers there and reads the questions with `capsys`, so the
code under test runs as it does in a terminal:

    def test_an_empty_answer_takes_the_default(terminal, capsys):
        terminal.types("")
        assert ask("Name", default="world") == "world"
        assert "[world]" in capsys.readouterr().out

An answer is one line. When the lines are used up, the next `input()` raises
`EOFError`, as it does on a closed terminal.

    terminal.types("a", "b")    the answers, in order
    terminal.closes()           no answer: the terminal is closed
    terminal.interrupts()       the next question ends with Ctrl+C
    terminal.interrupts("a")    "a" answers the first question, the next ends with Ctrl+C
    terminal.pipes(text)        no terminal: `text` arrives on a pipe, as from a script
    terminal.secrets("pw")      the answers to `getpass`, which reads the keyboard, not stdin

`types` and `interrupts` take `tty=True` for a person at a keyboard: `isatty()`
says so, and a question past the answers fails the test instead of reading
end of input. `unattended()` and `attended()` change that for the stdin a
test already has.
"""

from __future__ import annotations

import io

import pytest

__all__ = ["terminal"]


class _Stdin(io.StringIO):
    """Standard input with `answers`, one line per question. At a keyboard
    (`tty`) a question past them fails the test, because a person would
    have to answer it; `interrupt` ends the question after them with Ctrl+C."""

    def __init__(self, answers=(), *, tty=False, interrupt=False, text=None):
        super().__init__(text if text is not None else "".join(f"{a}\n" for a in answers))
        self.tty = tty
        self.strict = tty
        self.interrupt = interrupt

    def isatty(self) -> bool:
        return self.tty

    def readline(self, *args, **kwargs) -> str:
        line = super().readline(*args, **kwargs)
        if line:
            return line
        if self.interrupt:
            raise KeyboardInterrupt
        if self.strict:
            raise AssertionError("a question nobody answers")
        return ""

    def read(self, *args, **kwargs) -> str:
        return self.readline() if self.strict or self.interrupt else super().read(*args, **kwargs)


class Terminal:
    """The standard input of one test; `types`, `closes`, `interrupts`,
    `pipes` and `secrets` set it."""

    def __init__(self, monkeypatch) -> None:
        self._monkeypatch = monkeypatch

    def types(self, *answers: str, tty: bool = False) -> None:
        self._stdin(_Stdin(answers, tty=tty))

    def closes(self) -> None:
        self.types()

    def interrupts(self, *answers: str, tty: bool = False) -> None:
        self._stdin(_Stdin(answers, tty=tty, interrupt=True))

    def pipes(self, text: str) -> None:
        self._stdin(_Stdin(text=text))

    def attended(self) -> None:
        """The stdin the test has is a keyboard. A question past its answers
        reads end of input, unless `types(tty=True)` made it a failure."""
        self._current().tty = True

    def unattended(self) -> None:
        """The stdin the test has is a pipe or a closed terminal."""
        self._current().tty = False

    def secrets(self, *values: str) -> list[str]:
        """`getpass` answers `values` in order, as typed without echo. The
        list it returns is the one still to answer, so a test may add to it."""
        import getpass
        hidden = list(values)
        self._monkeypatch.setattr(getpass, "getpass", lambda _prompt="": hidden.pop(0))
        return hidden

    def _current(self) -> _Stdin:
        import sys
        return sys.stdin  # type: ignore[return-value]

    def _stdin(self, stream: io.StringIO) -> None:
        self._monkeypatch.setattr("sys.stdin", stream)


@pytest.fixture
def terminal(monkeypatch) -> Terminal:
    """A terminal that has no answer typed yet, so a question reads end of input."""
    handle = Terminal(monkeypatch)
    handle.closes()
    return handle
