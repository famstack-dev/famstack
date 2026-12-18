"""Shared TUI primitives for hooks, installer, and CLI.

Provides consistent formatting and input for anything interactive
in stack — configure hooks, the installer wizard, CLI prompts.

Plain ANSI and `input`, no dependencies: a choice is a numbered list
and a number to type.
"""

import itertools
import os
import sys
import threading
import time
from pathlib import Path


# ── Color detection ───────────────────────────────────────────────────────────

def _use_color():
    """Respect NO_COLOR convention (https://no-color.org)."""
    if os.environ.get("NO_COLOR"):
        return False
    if not hasattr(sys.stdout, "isatty"):
        return False
    return sys.stdout.isatty()


# ── Colors ────────────────────────────────────────────────────────────────────

if _use_color():
    ORANGE = "\033[38;5;208m"
    TEAL   = "\033[38;5;37m"
    GREEN  = "\033[38;5;78m"
    RED    = "\033[38;5;203m"
    DIM    = "\033[38;5;245m"
    BOLD   = "\033[1m"
    RESET  = "\033[0m"
else:
    ORANGE = TEAL = GREEN = RED = DIM = BOLD = RESET = ""


# ── Output ────────────────────────────────────────────────────────────────────

def clear():
    print("\033[2J\033[H", end="", flush=True)


def nl():
    print()


def out(msg="", indent=2):
    print(" " * indent + msg)


def orange(msg):
    out(f"{ORANGE}{msg}{RESET}")


def dim(msg):
    out(f"{DIM}{msg}{RESET}")


def bold(msg):
    out(f"{BOLD}{msg}{RESET}")


def done(msg):
    out(f"{GREEN}\u2713{RESET}  {msg}")


def warn(msg):
    out(f"{ORANGE}\u26a0{RESET}  {msg}")


def error(msg):
    out(f"{RED}\u2717{RESET}  {msg}")


def rule(width=44):
    out("\u2500" * width)


def kv(label, value, label_width=12):
    out(f"{DIM}{label:<{label_width}}{RESET}  {TEAL}{value}{RESET}")


def bullet(text):
    out(f"  \u2022 {text}")


def short_path(path: Path | str) -> str:
    """Replace the user's home prefix with `~` for display."""
    home = str(Path.home())
    text = str(path)
    return text.replace(home, "~", 1) if text.startswith(home) else text


# ── Status list ───────────────────────────────────────────────────────────────

def stage_badge(s):
    """Trailing markers for a stacklet line: stage, and stale code.

    A stable, current stacklet carries none, so a normal list reads
    exactly as it did. The two that show are what an operator needs
    before reading anything into the state: a stacklet saying it is
    unfinished, and one running code the checkout has moved past.
    """
    parts = []
    stage = s.get("stage", "stable")
    if stage and stage != "stable":
        parts.append(f"{ORANGE}{stage}{RESET}")
    if s.get("stale"):
        parts.append(f"{ORANGE}restart pending{RESET}")
    return "  " + " ".join(parts) if parts else ""


def _served_by(url: str) -> tuple[str, str]:
    """The state word and detail of a row served from ``url``."""
    from urllib.parse import urlsplit

    from stack.host_address import on_this_mac
    parts = urlsplit(url)
    if on_this_mac(url):
        port = f"port {parts.port}, " if parts.port else ""
        return "localhost", f"{port}not managed by the stack"
    return "remote", parts.netloc or url


def status_list(stacklets):
    """Render a compact stacklet status table.

    Eight states: online, remote, localhost, starting, degraded, failing,
    stopped, available. Remote means another machine serves it, localhost
    that something on this machine the stack does not manage serves it.
    Degraded stacklets show health issue hints.
    """
    if not stacklets:
        return

    ordered = sorted(stacklets, key=lambda s: (
        not (s.get("online") or s.get("remote")), not s.get("starting"), not s.get("degraded"),
        not s.get("failing"), not s.get("enabled"), s.get("id", "")))

    nl()
    for s in ordered:
        name = s.get("name", s.get("id", ""))
        sid = s.get("id", "")
        label = f"{name} {DIM}({sid}){RESET}" if sid and sid != name else name
        # Pad based on visible text length, not the label with ANSI codes
        visible_len = len(name) + len(f" ({sid})") if sid and sid != name else len(name)
        col = 28
        pad = max(1, col - visible_len)
        badges = stage_badge(s)
        if s.get("degraded"):
            out(f"  {ORANGE}\u26a0{RESET} {label}{' ' * pad} {ORANGE}degraded{RESET}{badges}")
            for issue in s.get("health_issues", []):
                out(f"      {ORANGE}{issue}{RESET}")
        elif s.get("remote"):
            state, where = _served_by(s["remote"])
            out(f"  {GREEN}\u2713{RESET} {label}{' ' * pad} {TEAL}{state}{RESET}  {DIM}{where}{RESET}{badges}")
        elif s.get("online"):
            port = s.get("port")
            url = f"  {DIM}localhost:{port}{RESET}" if port else ""
            out(f"  {GREEN}\u2713{RESET} {label}{' ' * pad} {GREEN}online{RESET}{url}{badges}")
        elif s.get("starting"):
            out(f"  {TEAL}\u25cb{RESET} {label}{' ' * pad} {TEAL}starting{RESET}{badges}")
        elif s.get("failing"):
            out(f"  {RED}\u2717{RESET} {label}{' ' * pad} {RED}failing{RESET}{badges}")
        elif s.get("enabled"):
            out(f"  {ORANGE}\u25cb{RESET} {label}{' ' * pad} {ORANGE}stopped{RESET}{badges}")
        else:
            out(f"  {DIM}\u2022{RESET} {label}{' ' * pad} {DIM}available{RESET}{badges}")
    nl()


# ── Headings ──────────────────────────────────────────────────────────────────

def heading(msg):
    nl()
    bold(msg)
    out(f"{ORANGE}\u2500\u2500\u2500{RESET}")
    nl()


def section(name, description=""):
    """Stacklet or wizard step header — colored name, dim description."""
    nl()
    out(f"{ORANGE}\u2500\u2500{RESET} {ORANGE}{BOLD}{name}{RESET}")
    if description:
        out(f"   {TEAL}{description}{RESET}")
    nl()


def banner(product, subtitle=""):
    """Product branding — large name in stack orange."""
    nl()
    out(f"{ORANGE}{BOLD}{product}{RESET}")
    if subtitle:
        dim(subtitle)
    nl()


# ── Spinner ───────────────────────────────────────────────────────────────────

_BRAILLE = "\u280b\u2819\u2839\u2838\u283c\u2834\u2826\u2827\u2807\u280f"


class Spinner:
    """Minimal braille spinner for long operations."""

    thread: threading.Thread  # started by __enter__

    def __init__(self, msg):
        self.msg = msg
        self.running = False
        self.ok = True

    def __enter__(self):
        self.running = True
        self.thread = threading.Thread(target=self._spin, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.running = False
        self.thread.join()
        icon = f"{GREEN}\u2713{RESET}" if self.ok else f"{RED}\u2717{RESET}"
        print(f"\r  {icon}  {self.msg}" + " " * 10)

    def fail(self):
        self.ok = False

    def _spin(self):
        for frame in itertools.cycle(_BRAILLE):
            if not self.running:
                break
            print(f"\r  {ORANGE}{frame}{RESET}  {self.msg}", end="", flush=True)
            time.sleep(0.08)


# ── Input ─────────────────────────────────────────────────────────────────────

def ask(prompt, default="", validate=None):
    """Text input with optional default and validation.

    Returns the entered string, or None on EOF.
    Ctrl+C propagates as KeyboardInterrupt.
    """
    if default:
        display = f"  {ORANGE}\u203a{RESET} {prompt} {DIM}[{default}]{RESET} "
    else:
        display = f"  {ORANGE}\u203a{RESET} {prompt} "

    while True:
        try:
            value = input(display).strip() or default
            if validate:
                err = validate(value)
                if err:
                    dim(f"  {err}")
                    continue
            return value
        except EOFError:
            return None


def confirm(question, default=True):
    """Yes/no with sensible default. Ctrl+C propagates as KeyboardInterrupt."""
    hint = "Y/n" if default else "y/N"
    try:
        answer = input(
            f"  {ORANGE}?{RESET} {question} {DIM}[{hint}]{RESET} "
        ).strip().lower()
        if not answer:
            return default
        return answer in ("y", "yes")
    except EOFError:
        return False


def choose(title, options, default=None):
    """One option of `options`, picked by its number; its index, or None
    on end of input.

    Lists the options numbered from 1, marks `default` (an index), and
    reads a number. Enter takes the default; a number out of range, a
    word, or Enter without a default asks again. Ctrl+C propagates as
    KeyboardInterrupt.

        Which disk
          1) The USB disk
          2) The NAS (default)
        › Number [2]

    A typed number takes the place of an arrow-key menu, because such a
    menu needs about 2,000 lines of terminal code for one prompt.
    """
    nl()
    bold(title)
    for number, option in enumerate(options, start=1):
        mark = f" {DIM}(default){RESET}" if number - 1 == default else ""
        out(f"  {number}) {option}{mark}")
    hint = f" {DIM}[{default + 1}]{RESET}" if default is not None else ""
    while True:
        try:
            typed = input(f"  {ORANGE}\u203a{RESET} Number{hint} ").strip()
        except EOFError:
            return None
        if not typed and default is not None:
            return default
        if typed.isdigit() and 1 <= int(typed) <= len(options):
            return int(typed) - 1
        dim(f"  Type a number from 1 to {len(options)}.")
