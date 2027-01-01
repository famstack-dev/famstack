"""A fabricated instance, and an interpreter shaped like the one `./stack` runs.

The tests in this directory drive the stack through the surfaces a person,
a bot or the agent actually uses: `./stack <id> <cmd>`, the bot runner, a
command's answer and the commits it leaves behind. Two things make that
honest in-process.

The instance. `instance` is a stack.toml, users.toml and secrets file for
the Simpsons (`tests/springfield.py`), built once per session, with the
stacklets the repo ships. Nothing in it points at a real service: no
Docker, no model, no network beyond localhost.

The interpreter. A pytest session is not the process `./stack` starts. By
the time a test here runs, other tests have put stacklet directories on
`sys.path` and imported stacklet modules by their bare names (`lib`,
`memory`, `bot`), and a plugin that forgot to put its own imports on the
path finds them anyway. That is how a command passed hundreds of tests and
failed on its first real call. `as_stack_runs_it` takes the session back to
what `PYTHONPATH=lib python -m stack` has: the framework, the standard
library and the installed packages, and no stacklet module imported yet.

A test that needs a running memory takes it from memory's test instance
(`tests/memory/unit/instance.py`), not from here.
"""

from __future__ import annotations

import contextlib
import importlib
import io
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

import pytest

from datetime import date, datetime

from stacklets.memory.bot.diary.card import Card, files
from stacklets.memory.bot.diary.entries import Entry
from stacklets.memory.bot.diary.sources import sources_of_parts
from tests.dashboard_host import DashboardHost
from tests.memory.unit.diary_cards import with_parts
from tests.memory.unit.instance import TOKEN, running_memory
from tests.memory.unit.simpsons_cards import PEOPLE

from .dsl import Browser, Page

REPO = Path(__file__).resolve().parents[3]
LIB = REPO / "lib"
STACKLETS = REPO / "stacklets"

if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))


# ── The fabricated instance ──────────────────────────────────────────────

# Where every test that runs `./stack` gets its instance (`tests.springfield`).
from tests.springfield import make_stack, write_instance  # noqa: E402, F401


@pytest.fixture(scope="session")
def instance(tmp_path_factory) -> Path:
    """The Simpsons instance, built once for the session."""
    return write_instance(tmp_path_factory.mktemp("springfield"))


# ── The interpreter `./stack` runs in ────────────────────────────────────

# Compared as a string: resolving the path of every module in the session
# costs more than all the commands together.
_OURS = f"{STACKLETS}{os.sep}"


def _ours(module) -> bool:
    """A module loaded from a stacklet, not from the framework.

    In the package `stacklets` (`stack.stacklet_code`), told by its name:
    everything below a stacklet's package, the directories without
    `__init__.py` (`cli/`) too. `stacklets` and `stacklets.<id>` are not:
    they are registrations, a name and a directory, which the framework
    keeps between loads and which run no code of the stacklet.
    A stacklet directory has no `__init__.py`, so `import memory` with
    `stacklets/` on the path makes a namespace package: no `__file__`, only
    a `__path__`. It is the one that matters most, since it is what lets
    `from memory.lib import ...` succeed without the path set up.
    """
    name = getattr(module, "__name__", "")
    if name == "stacklets" or name.startswith("stacklets."):
        return name.count(".") >= 2
    origin = getattr(module, "__file__", None)
    if isinstance(origin, str):
        return origin.startswith(_OURS)
    return any(str(p).startswith(_OURS) for p in getattr(module, "__path__", None) or [])


def _production_path() -> list[str]:
    """`sys.path` as `PYTHONPATH=lib python -m stack` has it, cwd left out.

    The standard library and the installed packages live under the
    interpreter's prefixes; everything else on the session's path was put
    there by a test. The working directory is dropped too: the scheduler
    and the agent run `./stack` from elsewhere, so a command that only
    works from the repo root is broken.
    """
    prefixes = {Path(p).resolve() for p in (sys.prefix, sys.base_prefix, sys.exec_prefix)}
    kept = [p for p in sys.path
            if p and any(Path(p).resolve().is_relative_to(pre) for pre in prefixes)]
    return [str(LIB), *kept]


@pytest.fixture
def as_stack_runs_it(monkeypatch):
    """Run the test body in an interpreter shaped like `./stack`'s."""
    with production_interpreter(monkeypatch):
        yield


@contextlib.contextmanager
def production_interpreter(monkeypatch):
    """The block runs in an interpreter shaped like `./stack`'s.

    Restores the session once `monkeypatch` is undone: the stacklet
    modules other tests had imported come back, and the ones imported
    meanwhile are forgotten. A package's attribute for its submodule is
    restored with the submodule, because `from .. import homebrew_omlx`
    reads the attribute before `sys.modules`: a package that kept the copy
    imported in the block would give a later hook that copy, while a test
    patches the one in `sys.modules`.
    """
    before = set(sys.modules)
    monkeypatch.setattr(sys, "path", _production_path())
    for name, module in list(sys.modules.items()):
        if _ours(module):
            monkeypatch.delitem(sys.modules, name)
            _restore_attribute_on_undo(monkeypatch, name, module)
    yield
    for name in set(sys.modules) - before:
        module = sys.modules[name]
        if _ours(module):
            del sys.modules[name]
            _forget_attribute(name, module)


def _parent(name: str):
    """The package `name` is a submodule of, and its attribute name for it."""
    package, _, leaf = name.rpartition(".")
    return sys.modules.get(package), leaf


def _restore_attribute_on_undo(monkeypatch, name: str, module) -> None:
    """When `monkeypatch` is undone, the parent package's attribute for
    `name` is what it is now."""
    parent, leaf = _parent(name)
    if parent is not None:
        monkeypatch.setattr(parent, leaf, getattr(parent, leaf, module), raising=False)


def _forget_attribute(name: str, module) -> None:
    """The parent package no longer names `module`, imported in the block."""
    parent, leaf = _parent(name)
    if parent is not None and getattr(parent, leaf, None) is module:
        delattr(parent, leaf)


# ── Core's tools server ──────────────────────────────────────────────────

TOOLS_SERVER = STACKLETS / "core" / "tools-server"


def tools_server(name: str) -> ModuleType:
    """The module `name` of core's tools server (`server`, `access`,
    `memory_ui`), imported as its container imports it.

        server = tools_server("server")
        PUBLIC_PORT = tools_server("access").PUBLIC_PORT

    The tools server is no package of a stacklet (its directory has a
    hyphen): its modules import each other by bare name from `/app`, the
    container's working directory. So its directory goes on `sys.path`
    here, in this one place, as `/app` is in the container. A test never
    puts it there itself (testing skill, section 2), so every test gets
    the same module under the same name.
    """
    if str(TOOLS_SERVER) not in sys.path:
        sys.path.insert(0, str(TOOLS_SERVER))
    return importlib.import_module(name)


# ── `./stack` in this process ────────────────────────────────────────────

@dataclass
class Ran:
    """What one `./stack` command left: its exit code and its two streams."""

    code: int
    out: str
    err: str

    @property
    def answer(self) -> dict:
        """stdout read as the JSON a `--json` command prints."""
        return json.loads(self.out)


class StackCLI:
    """`./stack <args>` run in this process through `stack.cli.main`, the
    function `./stack` calls, against one instance (`STACK_DIR`).

    `stdin` is what the command reads. With `terminal=True` stdin says it
    is a terminal; the test then feeds `input` and `getpass` itself.
    """

    def __init__(self, instance: Path, monkeypatch):
        self.instance = instance
        self._monkeypatch = monkeypatch
        monkeypatch.setenv("STACK_DIR", str(instance))
        monkeypatch.chdir(REPO)

    def __call__(self, *args: str, stdin: str = "", terminal: bool = False) -> Ran:
        from stack import cli
        fed = io.StringIO(stdin)
        fed.isatty = lambda: terminal  # type: ignore[method-assign]
        self._monkeypatch.setattr(sys, "stdin", fed)
        self._monkeypatch.setattr(sys, "argv", ["stack", *args])
        out, err = io.StringIO(), io.StringIO()
        code = 0
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                cli.main()
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else 1
        return Ran(code, out.getvalue(), err.getvalue())

    def toml(self) -> str:
        """The instance's stack.toml as it is now."""
        return (self.instance / "stack.toml").read_text()


@pytest.fixture
def server_name() -> str | None:
    """The instance's Matrix server name; a test overrides it with
    `@pytest.mark.parametrize("server_name", [None])`."""
    return "springfield.example"


@pytest.fixture
def stack_cli(tmp_path, monkeypatch, as_stack_runs_it, server_name) -> StackCLI:
    """`./stack` against a fresh Simpsons instance in `tmp_path`."""
    return StackCLI(write_instance(tmp_path, server_name=server_name), monkeypatch)


# ── The tools server's backends ──────────────────────────────────────────
# Core's tools server reads the host API (the stack's state, jobs) and the
# memory's cards API (the activity). Neither runs in the unit lane, and
# their addresses in a container are names the lane may not look up. So by
# default both point at a port on this machine where nothing listens: the
# page renders each widget's "does not answer" state. A test that needs one
# stands it in and sets the address itself.
# The closed port is `tests.loopback.a_closed_port`: one no server of a
# test can get. The tests here import it from this module too.

from tests.loopback import a_closed_port  # noqa: E402, F401


# The pages write a date without its year when it is in this year. A test whose
# cards are dated in 2026 fixes the page's today in that year, through the clock
# the tools server reads (`app.state.clock`). It never waits for the real year.
A_DAY_IN_2026 = date(2026, 12, 31)


@contextlib.contextmanager
def _the_pages_today_in_2026():
    """The tools server's clock at noon of `A_DAY_IN_2026`, and the curator's
    day. The moment takes
    the zone the server reads at each call, because a test can set `TIMEZONE`
    itself and a card's time of day is shown in that zone."""
    server = tools_server("server")

    def clock() -> datetime:
        zone = server._zone() or datetime.now().astimezone().tzinfo
        return datetime.combine(A_DAY_IN_2026, datetime.min.time().replace(hour=12), tzinfo=zone)

    server.app.state.clock = clock
    # The curator's pages answer with their own today (`stack.clock.today`).
    before = os.environ.get("STACK_TODAY")
    os.environ["STACK_TODAY"] = A_DAY_IN_2026.isoformat()
    try:
        yield A_DAY_IN_2026
    finally:
        del server.app.state.clock
        if before is None:
            os.environ.pop("STACK_TODAY", None)
        else:
            os.environ["STACK_TODAY"] = before


@pytest.fixture
def a_day_in_2026():
    """The tools server's today is `A_DAY_IN_2026` for this test."""
    with _the_pages_today_in_2026() as day:
        yield day


@pytest.fixture(scope="module")
def a_module_in_2026():
    """The same for a whole test module, for the modules that open their
    pages once for all their tests."""
    with _the_pages_today_in_2026() as day:
        yield day


@pytest.fixture(autouse=True)
def a_list_of_devices(tmp_path, monkeypatch):
    """The tools server's list of paired devices for this test, in its
    own folder, so a browser one test paired is unknown in the next. A
    test whose instance holds the list points `DEVICES_FILE` there
    (`setup_stand_in.stack_in_state`)."""
    monkeypatch.setenv("DEVICES_FILE",
                       str(tmp_path / "devices-instance" / ".stack" / "devices" / "devices.toml"))


@pytest.fixture(autouse=True)
def no_backends_behind_the_tools_server(monkeypatch):
    closed = a_closed_port()
    monkeypatch.setenv("STACK_API_HOST", "127.0.0.1")
    monkeypatch.setenv("STACK_API_PORT", str(closed))
    monkeypatch.setenv("MEMORY_CARDS_URL", f"http://127.0.0.1:{closed}")


@pytest.fixture(autouse=True)
def core_holds_the_memorys_write_token(monkeypatch):
    """Core's environment as `stack up core` renders it. The pages read the memory with this token."""
    monkeypatch.setenv("CARDS_WRITE_TOKEN", TOKEN)


# ── The diary month's shared world: a filled memory, an empty one, the host, a phone ──

PUBLIC_PORT = tools_server("access").PUBLIC_PORT
TODAY = "2026-11-29"

def _diary(entry_id: str, *, sender: str, sent: str, on: str, title: str, body: str = "Words.") -> dict[str, str]:
    """The two files of the diary card `entry_id`, sent by `sender` at the ISO
    time `sent`, about the day `on`."""
    at = round(datetime.fromisoformat(sent).timestamp() * 1000)
    entry = with_parts(Entry(on=date.fromisoformat(on), confidence="sent", basis="", kind="text",
                             sender=sender, body=body, at=at, event_ids=[f"${entry_id}"]))
    card = Card(entry_id=entry_id, on=entry.on, kind="text", title=title, card_id=f"diary-{entry_id}",
                sources=sources_of_parts(entry.parts, media={}), confidence="sent")
    return files(card, bucket="family")


def _month(month: str, rows: list[tuple[str, str, str, str]]) -> dict[str, str]:
    """Diary cards in `month` (`2026-11`): (entry id, sender, day of the month, title)."""
    out: dict[str, str] = {}
    for entry_id, sender, day, title in rows:
        on = f"{month}-{day}"
        out |= _diary(entry_id, sender=sender, sent=f"{on}T09:00:00+01:00", on=on, title=title)
    return out


NOVEMBER = [("n1", "homer", "03", "Lunch"), ("n2", "homer", "03", "Hat"), ("n3", "bart", "09", "Skate"),
            ("n4", "marge", "12", "Pie night"), ("n5", "homer", "15", "Donuts"),
            ("n6", "marge", "20", "Tooth"), ("n7", "bart", "22", "Detention"),
            ("n8", "lisa", "25", "Chess"), ("n9", "lisa", "28", "First recital")]


def _people() -> dict[str, str]:
    return dict(PEOPLE)


def _filled() -> dict[str, str]:
    return (_people() | _month("2026-11", NOVEMBER) | _month("2026-09", [("s1", "marge", "20", "Picnic")])
            | _month("2019-06", [("y1", "marge", "04", "Old memory")]))


@pytest.fixture(scope="module")
def filled(tmp_path_factory):
    with pytest.MonkeyPatch.context() as clock, \
            running_memory(tmp_path_factory.mktemp("diary-page"), _filled(), seeded_at="2026-11-29T10:00:00") as run:
        clock.setenv("STACK_TODAY", TODAY)
        yield run


@pytest.fixture(scope="module")
def empty(tmp_path_factory):
    with running_memory(tmp_path_factory.mktemp("diary-page-empty"), _people(),
                        seeded_at="2026-11-29T10:00:00") as run:
        yield run


@pytest.fixture
def host(tmp_path, monkeypatch):
    stand_in = DashboardHost.in_state("services", root=tmp_path / "instance")
    monkeypatch.setenv("STACK_API_HOST", "127.0.0.1")
    monkeypatch.setenv("STACK_API_PORT", str(stand_in.serve()))
    yield stand_in
    stand_in.close()


def app_over(memory, monkeypatch, *, paperless: str = ""):
    """Core's tools server over `memory`: its curator and its repository, with
    Paperless's public address, in UTC."""
    server = tools_server("server")
    monkeypatch.setenv("MEMORY_CARDS_URL", memory.curator)
    monkeypatch.setenv("TIMEZONE", "UTC")
    monkeypatch.setattr(server, "DOCS_PUBLIC_URL", paperless)
    monkeypatch.setattr(server, "VAULT_DIR", memory.vault)
    return server.app


def month_app(memory, monkeypatch):
    monkeypatch.setenv("MEMORY_CARDS_URL", memory.curator)
    monkeypatch.setenv("TIMEZONE", "UTC")
    return tools_server("server").app


def phone(app, *, language: str = "en") -> Browser:
    return Browser(app, listener=PUBLIC_PORT, host="192.168.1.20:42000", language=language, person="marge")


def opens(browser: Browser, path: str) -> Page:
    page = browser.opens(path)
    assert page.status == 200, page
    return page


def text_of(page: Page, part: str) -> str:
    return " ".join(page.texts(part))
