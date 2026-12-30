"""Installing: from a family file without a terminal, or typed in one.

`stack install --family <file> --yes`, an install that asks nothing:

A script, a provisioning tool or the e2e lane installs from a family file:
the dependency checks fail with a plain message instead of asking, the
admin password is made, the family is written through `stack family set`,
core starts, and the command says where the dashboard is. Nothing waits
for input, so it runs without a terminal.

Driven through the real entry point, `stack.cli.main`, from a checkout in
`tmp_path` with no stack.toml and a stand-in core: a stacklet with that id
and a compose file, so the real `stack up core` runs. Homebrew and Docker
are stood in for (Docker by `docker_with_projects`), and stdin is empty
and no terminal. HOME is the test's, so nothing lands in the real one.

`./stack` typed in a terminal (the last section) says what it will do and
asks to start; after that it asks nothing but the dependency checks: it
starts core and opens the dashboard, whose first run sets the family up.
There stdin is a terminal where the admin types the lines a test gives
(Enter, by default) and that fails the test on any further read, the
browser is a stand-in that notes what it was asked to open, and
Homebrew's bin directory, where the `famstack` command goes, is a folder
of the test's.

The install from a file ends with the pairing QR code for the admin's
phone, which it asks core's tools server for on the Mac's address. The
stand-in core has no tools server, so that address is a port where
nothing listens, unless a test puts the tools server's app there
(`MacAddress`).
"""

from __future__ import annotations

import atexit
import functools
import io
import os
import re
import shutil
import sys
import tempfile
import tomllib
from pathlib import Path

import pytest

from stack import cli

from .conftest import a_closed_port
from .mac_address import MacAddress
from .setup_stand_in import stack_in_state

SIMPSONS = """\
name = "Simpson"

[[people]]
name = "Homer Simpson"
words = "he"

[[people]]
name = "Marge Simpson"
words = "she"

[[people]]
name = "Bart Simpson"
"""


class Docker:
    """Docker as the install sees it. `state` is running, stopped (the
    runtime is installed, its daemon is not) or missing (no `docker` on
    `PATH`). `started` lists the stacklets that `docker compose up` ran
    against."""

    def __init__(self, on_path):
        self.on_path = on_path
        self._state = "running"
        self.repath = lambda: None

    @property
    def state(self) -> str:
        return self._state

    @state.setter
    def state(self, state: str) -> None:
        self._state = state
        if state == "stopped":
            self.on_path.daemon_down()
        elif state == "missing":
            self.repath()

    @property
    def started(self) -> list[str]:
        return [Path(argv[argv.index("-f") + 1]).parent.name
                for argv in self.on_path.commands() if argv[:1] == ["compose"] and "up" in argv]


@pytest.fixture
def docker(docker_with_projects):
    return Docker(docker_with_projects())


HOST_COMMANDS = {"docker", "brew", "launchctl"}


@functools.cache
def system_path() -> str:
    """The system's commands without the ones a test stands in for. A
    Linux runner has a real `docker` in `/usr/bin`, so a Mac "without
    Docker" needs a folder of the system's other commands, not `/usr/bin`."""
    folder = Path(tempfile.mkdtemp(prefix="system-commands-"))
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    for system in ("/usr/bin", "/bin"):
        for entry in os.scandir(system):
            link = folder / entry.name
            if entry.name not in HOST_COMMANDS and not link.exists(follow_symlinks=False):
                link.symlink_to(entry.path)
    return str(folder)


def _executable(folder: Path, name: str, script: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(f"#!/bin/sh\n{script}\n")
    path.chmod(0o755)
    return path


class Brew:
    """Homebrew as the install finds it: a `brew` on `PATH`, or none. The
    PATH is the stand-ins' folders and the system's, so the Homebrew of the
    Mac that runs the suite is never found."""

    def __init__(self, folder: Path, docker: Docker, monkeypatch):
        self.folder = folder
        self.installed = True
        self.docker = docker
        self.monkeypatch = monkeypatch
        docker.repath = self.repath

    def repath(self) -> None:
        """A command that is not installed is not on `PATH`: the unit lane
        puts its refusing `brew` and `docker` back behind a test's folders
        before the test runs, so only a `PATH` set in the test says "not
        installed"."""
        folders = [str(self.folder)] if self.installed else []
        if self.docker.state != "missing":
            folders.append(str(self.docker.on_path.folder))
        self.monkeypatch.setenv("PATH", ":".join([*folders, system_path()]))

    def __getitem__(self, key: str) -> bool:
        return self.installed

    def __setitem__(self, key: str, installed: bool) -> None:
        self.installed = installed
        if installed:
            _executable(self.folder, "brew", "exit 0")
        self.repath()


@pytest.fixture
def brew(tmp_path_factory, monkeypatch, docker):
    """Homebrew is installed unless a test says otherwise."""
    brew = Brew(tmp_path_factory.mktemp("brew-on-path"), docker, monkeypatch)
    brew["installed"] = True
    return brew


@pytest.fixture
def checkout(tmp_path, monkeypatch, docker, brew, notify):
    """A checkout nobody has installed yet, with a stand-in core."""
    core = tmp_path / "stacklets" / "core"
    core.mkdir(parents=True)
    (core / "stacklet.toml").write_text('id = "core"\nname = "Core"\n')
    (core / "docker-compose.yml").write_text("services:\n  tools:\n    image: busybox\n")
    (tmp_path / "simpsons.toml").write_text(SIMPSONS)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("STACK_DIR", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    notify(tmp_path)
    # The Mac's address: the stand-in core serves nothing there.
    monkeypatch.setattr("stack.devices.pairing.MAC_PORT", a_closed_port())
    return tmp_path


def install(capfd, monkeypatch, *argv: str) -> tuple[int, str]:
    """Run `stack install <argv>` without a terminal: (exit code, everything printed)."""
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    return typed(capfd, monkeypatch, "install", *argv)


def read_toml(path):
    with open(path, "rb") as f:
        return tomllib.load(f)


def written(root) -> list[str]:
    """The files under `root` that an install wrote: not the stacklets, the
    checkout's `./stack` and the family file, which were there before."""
    return sorted(str(p.relative_to(root)) for p in root.rglob("*")
                  if p.is_file() and not p.is_relative_to(root / "stacklets") and p.name not in ("simpsons.toml", "stack"))


# ── The install ──────────────────────────────────────────────────────────

def test_an_install_from_a_family_file_needs_no_terminal(checkout, docker, capfd, monkeypatch):
    code, printed = install(capfd, monkeypatch, "--family", "simpsons.toml", "--yes")

    assert code == 0, printed
    cfg = read_toml(checkout / "stack.toml")
    assert cfg["core"]["stack_owner"] == "Simpson"
    assert cfg["core"]["timezone"]
    assert cfg["core"]["language"] in ("en", "de")
    assert cfg["messages"]["server_name"] == "simpson"
    people = read_toml(checkout / "users.toml")["users"]
    assert [p["id"] for p in people] == ["homer", "marge", "bart"]
    secrets = read_toml(checkout / ".stack" / "secrets.toml")
    assert secrets["global__ADMIN_PASSWORD"].startswith("s")
    assert re.fullmatch(r"[a-z]+(-[a-z]+){3}", secrets["global__USER_HOMER_PASSWORD"])
    assert docker.started == ["core"]
    assert (checkout / ".stack" / "core.setup-done").exists()
    assert "http://127.0.0.1:42002/dashboard" in printed
    assert ":42000/dashboard" in printed


def test_running_it_again_changes_nothing(checkout, capfd, monkeypatch):
    """A script that failed halfway is run again, as the installer always allowed."""
    install(capfd, monkeypatch, "--family", "simpsons.toml", "--yes")
    stack_toml = (checkout / "stack.toml").read_bytes()
    secrets = (checkout / ".stack" / "secrets.toml").read_bytes()

    code, printed = install(capfd, monkeypatch, "--family", "simpsons.toml", "--yes")

    assert code == 0, printed
    assert (checkout / "stack.toml").read_bytes() == stack_toml
    assert (checkout / ".stack" / "secrets.toml").read_bytes() == secrets


# ── The Mac's memory ─────────────────────────────────────────────────────

GB = 1024 ** 3


@pytest.fixture
def mac_with(tmp_path, monkeypatch, docker, brew):
    """A Mac that reports this much memory: a `sysctl` first on PATH that
    answers `hw.memsize` as macOS does, in bytes. The PATH is narrowed to
    the system's, and the stand-in `docker`."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    monkeypatch.setenv("PATH", f"{bin_dir}:{brew.folder}:{docker.on_path.folder}:{system_path()}")

    def mac(memory_gb: int):
        (bin_dir / "sysctl").write_text(f"#!/bin/sh\necho {memory_gb * GB}\n")
        (bin_dir / "sysctl").chmod(0o755)
    return mac


def test_a_16_gb_mac_is_installed_without_speech(checkout, mac_with, capfd, monkeypatch):
    """Given a fresh install on a 16 GB Mac, speech is stored off and the
    chat model is the light one. Whisper alone keeps 1.6 GB loaded, which
    a 16 GB Mac running Docker's VM and the chat model does not have."""
    mac_with(16)

    code, printed = install(capfd, monkeypatch, "--family", "simpsons.toml", "--yes")

    assert code == 0, printed
    ai = read_toml(checkout / "stack.toml")["ai"]
    assert ai["speech"] is False
    assert ai["default"] == "mlx-community/Qwen3.5-9B-MLX-4bit"


def test_a_small_macs_install_writes_the_speech_switch_not_a_speaker(checkout, mac_with, capfd,
                                                                    monkeypatch):
    """Given a fresh install on a 16 GB Mac, `[ai] speech = false` is the
    switch it stores, and `[ai] voice` stays unwritten: in `stack.toml`
    `voice` is a speaker's name (`[ai.voices.<lang>] voice`), so the switch
    for all speech carries the name the setup page and `--speech` use."""
    mac_with(16)

    install(capfd, monkeypatch, "--family", "simpsons.toml", "--yes")

    ai = read_toml(checkout / "stack.toml")["ai"]
    assert ai["speech"] is False
    assert "voice" not in ai


def test_the_stored_choice_says_how_to_turn_speech_on(checkout, mac_with, capfd, monkeypatch):
    mac_with(16)

    install(capfd, monkeypatch, "--family", "simpsons.toml", "--yes")

    text = (checkout / "stack.toml").read_text()
    assert "speech = true" in text
    assert "stack up ai" in text


@pytest.mark.parametrize("memory_gb, model", [
    (24, "mlx-community/Qwen3.5-9B-MLX-4bit"),
    (32, "unsloth/Qwen3.6-35B-A3B-UD-MLX-4bit"),
])
def test_a_mac_with_24_gb_or_more_stores_no_speech_choice(checkout, mac_with, capfd, monkeypatch,
                                                          memory_gb, model):
    """Nothing is written for speech: a missing choice means speech on."""
    mac_with(memory_gb)

    install(capfd, monkeypatch, "--family", "simpsons.toml", "--yes")

    ai = read_toml(checkout / "stack.toml")["ai"]
    assert "speech" not in ai
    assert ai["default"] == model


# ── Stops with a plain message, before writing anything ──────────────────

def test_without_homebrew_it_says_so_and_stops(checkout, brew, docker, capfd, monkeypatch):
    brew["installed"] = False

    code, printed = install(capfd, monkeypatch, "--family", "simpsons.toml", "--yes")

    assert code == 1
    assert "Homebrew" in printed
    assert written(checkout) == []
    assert docker.started == []


def test_without_docker_it_names_orbstack_and_stops(checkout, docker, capfd, monkeypatch):
    docker.state = "missing"

    code, printed = install(capfd, monkeypatch, "--family", "simpsons.toml", "--yes")

    assert code == 1
    assert "brew install --cask orbstack" in printed
    assert written(checkout) == []


def test_with_docker_stopped_it_says_to_start_it(checkout, docker, capfd, monkeypatch):
    docker.state = "stopped"

    code, printed = install(capfd, monkeypatch, "--family", "simpsons.toml", "--yes")

    assert code == 1
    assert "Start OrbStack" in printed
    assert written(checkout) == []


def test_a_family_file_with_problems_stops_it_before_anything_is_written(checkout, docker, capfd, monkeypatch):
    (checkout / "simpsons.toml").write_text(SIMPSONS + 'relation = "nephew"\n')

    code, printed = install(capfd, monkeypatch, "--family", "simpsons.toml", "--yes")

    assert code == 1
    assert "Bart Simpson: The relation is" in printed
    assert written(checkout) == []
    assert docker.started == []


def test_without_a_terminal_it_needs_yes(checkout, capfd, monkeypatch):
    code, printed = install(capfd, monkeypatch, "--family", "simpsons.toml")

    assert code == 1
    assert "--yes" in printed
    assert written(checkout) == []


def test_yes_alone_is_not_an_install(checkout, capfd, monkeypatch):
    """The wizard asks its questions; there is nothing to say yes to without a file."""
    code, printed = install(capfd, monkeypatch, "--yes")

    assert code == 1
    assert "--family" in printed
    assert written(checkout) == []


# ── Pairing the admin's phone ────────────────────────────────────────────

@pytest.fixture
def tools_server_on_the_mac(checkout, tmp_path, monkeypatch, httpserver):
    """Core's tools server on the Mac's address, with the Simpsons as the
    host API's stand-in answers them (Homer looks after the server)."""
    monkeypatch.setenv("LINK_BASE_URL", "http://simpson.local:42000/go")
    stack_in_state(tmp_path, monkeypatch, httpserver)("chat")
    # The devices folder of the instance the install makes, as core mounts
    # it: the admin key's hash the install writes there opens the Mac's address.
    monkeypatch.setenv("DEVICES_FILE", str(checkout / ".stack" / "devices" / "devices.toml"))
    mac = MacAddress()
    monkeypatch.setattr("stack.devices.pairing.MAC_PORT", mac.port)
    yield mac
    mac.close()


def test_the_install_ends_with_the_qr_code_for_the_admins_phone(tools_server_on_the_mac, capfd,
                                                                  monkeypatch):
    """Given `--family <file> --yes` and no terminal, when the install has
    finished, then it ends with "Pair your phone: scan this code with its
    camera", the QR code and its address for Homer, the family's first
    admin, and does not wait for the phone."""
    code, printed = install(capfd, monkeypatch, "--family", "simpsons.toml", "--yes")

    assert code == 0, printed
    assert tools_server_on_the_mac.answer["person"] == "homer"
    end = printed[printed.index("Pair your phone: scan this code with its camera"):]
    assert tools_server_on_the_mac.answer["link"] in end
    assert sum(1 for line in end.splitlines() if set(line.strip()) <= set("█▀▄ ") and line.strip()) >= 15
    assert "Waiting for the phone" not in printed


def test_no_pair_ends_the_install_without_a_code(tools_server_on_the_mac, capfd, monkeypatch):
    code, printed = install(capfd, monkeypatch, "--family", "simpsons.toml", "--yes", "--no-pair")

    assert code == 0, printed
    assert "Pair your phone" not in printed
    assert not tools_server_on_the_mac.made.is_set()


def test_an_install_whose_tools_server_does_not_answer_still_succeeds(checkout, capfd, monkeypatch):
    code, printed = install(capfd, monkeypatch, "--family", "simpsons.toml", "--yes")

    assert code == 0, printed
    assert "stack up core" in printed


# ── Typed in a terminal ──────────────────────────────────────────────────

class Terminal(io.StringIO):
    """A terminal where the admin types `lines`, one per question. A
    question past them fails the test, or gets Ctrl-C with `interrupts`."""

    def __init__(self, lines=("",)):
        super().__init__()
        self.types(*lines)

    def types(self, *lines: str, interrupts: bool = False) -> None:
        self.lines, self.interrupts = list(lines), interrupts

    def isatty(self) -> bool:
        return True

    def readline(self, *args):
        if not self.lines and self.interrupts:
            raise KeyboardInterrupt
        if not self.lines:
            raise AssertionError("the install asked a question nobody answers")
        return self.lines.pop(0) + "\n"

    read = readline


class Opened:
    """What the browser was asked to open: the arguments of each `open`
    the stand-in on `PATH` got, as a list that compares with one."""

    def __init__(self, log: Path):
        self.log = log

    def _urls(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []

    def __eq__(self, other) -> bool:
        return self._urls() == other

    def __len__(self) -> int:
        return len(self._urls())


@pytest.fixture
def terminal(checkout, monkeypatch, brew):
    """`./stack` in a terminal: what the browser was asked to open, and the
    Homebrew folder the `famstack` command goes to."""
    prefix = checkout / "homebrew"
    (prefix / "bin").mkdir(parents=True)
    _executable(brew.folder, "brew", f'[ "$1" = --prefix ] && echo "{prefix}"')
    log = brew.folder / "opened.log"
    _executable(brew.folder, "open", f'echo "$1" >> "{log}"')
    monkeypatch.setattr("stack.installer.REPO_ROOT", checkout)
    # Enter to start, then "No AI for now" and yes: these tests are about
    # core and the browser; the AI's routes are in test_installer_ai_route.py.
    monkeypatch.setattr(sys, "stdin", Terminal(["", "3", "y"]))
    return Opened(log)


def typed(capfd, monkeypatch, *argv: str) -> tuple[int, str]:
    monkeypatch.setattr(sys, "argv", ["stack", *argv])
    try:
        cli.main()
        code = 0
    except SystemExit as exit_:
        code = exit_.code or 0
    out, err = capfd.readouterr()
    return code, out + err


def dashboard_here(checkout) -> str:
    """The dashboard on the Mac's address with the instance's admin key,
    as the Mac's browser must open it once (`stack.devices.admin_key`)."""
    key = (checkout / ".stack" / "admin-key").read_text().strip()
    return f"http://127.0.0.1:42002/dashboard?key={key}"


def test_in_a_terminal_it_starts_core_and_opens_the_dashboard(checkout, terminal, docker, capfd, monkeypatch):
    code, printed = typed(capfd, monkeypatch)

    assert code == 0, printed
    assert docker.started == ["core"]
    assert terminal == [dashboard_here(checkout)]
    assert dashboard_here(checkout) in printed
    cfg = read_toml(checkout / "stack.toml")
    assert cfg["core"]["timezone"]
    assert cfg["core"]["language"] in ("en", "de")
    assert read_toml(checkout / ".stack" / "secrets.toml")["global__ADMIN_PASSWORD"]


def test_in_a_terminal_it_says_what_it_does_and_asks_before_it_starts(checkout, terminal, docker, capfd,
                                                                     monkeypatch):
    """The question holds the welcome on screen. No starts nothing and
    writes nothing."""
    sys.stdin.types("n")

    code, printed = typed(capfd, monkeypatch)

    assert code == 0, printed
    assert "What happens now" in printed
    assert "Start the installation?" in printed
    assert "Nothing was changed" in printed
    assert docker.started == []
    assert terminal == []
    assert written(checkout) == []


def test_the_family_is_left_to_the_browser(checkout, terminal, capfd, monkeypatch):
    """Nobody is named in the terminal, and the chat's permanent name waits
    for the family: the first run writes both."""
    typed(capfd, monkeypatch, "install")

    cfg = read_toml(checkout / "stack.toml")
    assert cfg["core"]["stack_owner"] == ""
    assert cfg["messages"]["server_name"] == ""
    assert not (checkout / "users.toml").exists()


def test_run_again_before_the_first_run_it_opens_the_dashboard_again(checkout, terminal, capfd, monkeypatch):
    typed(capfd, monkeypatch, "install")
    secrets = (checkout / ".stack" / "secrets.toml").read_bytes()

    sys.stdin.types("")
    code, _ = typed(capfd, monkeypatch, "install")

    assert code == 0
    assert terminal == [dashboard_here(checkout)] * 2
    assert (checkout / ".stack" / "secrets.toml").read_bytes() == secrets



# ── The dashboard answers before its address is given ────────────────────
# Core counts as up only when its dashboard answers (its health check). The
# install gives the address, and opens the browser, only then: on a fresh
# Mac the address came while the tools server was still starting, and the
# first request to it was reset. Here core's stand-in checks a port where
# nothing listens, with a one second limit; each test waits out one probe
# and its three second pause, which is why they take about three seconds.

def dashboard_silent(checkout):
    from .conftest import a_closed_port

    (checkout / "stacklets" / "core" / "stacklet.toml").write_text(
        'id = "core"\nname = "Core"\n\n[health]\n'
        f'url = "http://127.0.0.1:{a_closed_port()}/dashboard/api/health"\ntimeout = 1\n')


def test_without_its_dashboard_answering_the_install_gives_no_address(checkout, capfd, monkeypatch):
    dashboard_silent(checkout)

    code, printed = install(capfd, monkeypatch, "--family", "simpsons.toml", "--yes")

    assert code == 1
    assert "dashboard does not answer" in printed
    assert "/dashboard\n" not in printed and ":42000/dashboard" not in printed


def test_in_a_terminal_the_browser_waits_for_the_dashboard(checkout, terminal, capfd, monkeypatch):
    dashboard_silent(checkout)

    code, printed = typed(capfd, monkeypatch)

    assert code == 1
    assert terminal == []
    assert "dashboard does not answer" in printed
