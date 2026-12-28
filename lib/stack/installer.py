"""
famstack installer: the dependency checks, core, then the browser.

`./stack` on a new Mac checks Homebrew and Docker, writes stack.toml with
the time zone and language it detects, makes the admin password, asks
how the AI runs (the ai stacklet's route form), starts core and opens the dashboard,
whose first run sets up the family. With famstack's oMLX the AI's long
install starts in the background once core is up. A script
installs with `stack install --family <file> --yes` instead, which asks
nothing at all and writes the family from the file. Both write the family
through `stack family set` (stack.family); everything else is added from
the dashboard or with `stack up`.
"""

import json
import os
import sys
import subprocess
from pathlib import Path

from . import render, runs
from .prompt import (
    ORANGE, TEAL, GREEN, RED, DIM, BOLD, RESET,
    clear, nl, out, dim, bold, done, warn,
    heading, banner, rule, Spinner, confirm, kv, status_list,
)
from .family import LANGUAGES
from .install_release import offer_a_release
from .profile import CHAT_MODELS, Profile, memory_gb, profile_for


# ── Helpers ──────────────────────────────────────────────────────────────────

HELP_LINKS = (
    f"  {TEAL}Discord{RESET}  https://discord.com/invite/hfutdmmfBe",
    f"  {TEAL}GitHub{RESET}   https://github.com/famstack-dev/famstack",
    f"  {TEAL}Email{RESET}    hello@famstack.dev",
)


def get_help_text(detail=""):
    """Format an error footer with optional detail and help links."""
    lines = []
    if detail:
        lines.append("")
        for line in detail.split("\n"):
            lines.append(f"  {DIM}{line}{RESET}")
    lines.append("")
    lines.append("  Sorry for that. If it keeps happening, we'd love to help.")
    lines.append("  Please reach out so we can fix it faster:")
    lines.append("")
    lines.extend(HELP_LINKS)
    lines.append("")
    return "\n".join(lines)


def fail(msg, detail=""):
    """Print an error message with help links and exit."""
    nl()
    out(f"{RED}✗{RESET}  {msg}")
    print(get_help_text(detail))
    sys.exit(1)


def get_repo_root():
    here = Path(__file__).parent
    for candidate in [here.parent.parent, here.parent, Path.cwd()]:
        if (candidate / "stacklets").is_dir():
            return candidate
    return Path.cwd()


REPO_ROOT = get_repo_root()


def detect_timezone():
    try:
        link = os.readlink("/etc/localtime")
        if "zoneinfo/" in link:
            return link.split("zoneinfo/")[1]
    except Exception:
        pass
    return "UTC"


# Map timezone to primary language. Only de and en for now --
# taxonomy.yaml only has these two. Add more as we add translations.
_TZ_LANGUAGE = {
    "Europe/Berlin": "de", "Europe/Vienna": "de", "Europe/Zurich": "de",
}


def detect_language(timezone: str) -> str:
    """Guess the instance language from timezone. Defaults to English."""
    return _TZ_LANGUAGE.get(timezone, "en")


def _create_stack():
    """Create a Stack instance from the repo root."""
    from .cli import create_stack
    return create_stack(REPO_ROOT)


def _install_global_command(stck) -> str:
    """Put `famstack` on PATH and return what to tell the admin to type.

    `famstack` when it now runs this checkout, `./stack` when another
    command of that name is in the way or there is nowhere to put it.
    The final screen prints whichever works on this Mac.
    """
    from . import global_command
    directory = global_command.bin_dir()
    if directory and global_command.install(stck.root, directory):
        return global_command.NAME
    return "./stack"


def _has_brew() -> bool:
    import shutil
    return shutil.which("brew") is not None


def _ensure_brew():
    if _has_brew():
        done("Homebrew installed")
        return

    # PATH is inherited from the parent shell at process start, so a brew
    # install completed in another window won't show up here even after a
    # "check again". Exit and have the user re-launch in a fresh tab.
    warn("Homebrew is not installed.")
    nl()
    out("famstack uses Homebrew to install dependencies.")
    out("Install it with this one-liner:")
    nl()
    dim('  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"')
    nl()
    out(f"Then open a {ORANGE}new terminal tab{RESET} ({BOLD}⌘T{RESET}) and re-run:")
    nl()
    dim("  ./stack")
    nl()
    sys.exit(1)


def _ensure_docker():
    from .docker import check_docker, init_runtime

    _, runtime_warn = init_runtime()
    ok, err = check_docker()

    if ok:
        done("Docker is running")
        if runtime_warn:
            warn(runtime_warn)
        return

    if "not installed" in (err or "").lower():
        warn("Docker is not installed.")
        nl()
        out("famstack needs a container runtime. We recommend OrbStack —")
        out("it's fast, lightweight, and built for macOS.")
        nl()

        if confirm("Install OrbStack via Homebrew?"):
            nl()
            subprocess.run(["brew", "install", "--cask", "orbstack"], timeout=300)
            nl()
            out("OrbStack is installed. Opening it for the first-time setup...")
            subprocess.run(["open", "-a", "OrbStack"], timeout=10)
            nl()
            out("Finish OrbStack's setup (allow Docker integration when it asks).")
            out(f"Then open a {ORANGE}new terminal tab{RESET} ({BOLD}⌘T{RESET}) and re-run:")
            nl()
            dim("  ./stack")
            nl()
            sys.exit(1)

        raise KeyboardInterrupt

    warn("Docker is not running.")
    nl()
    out("Start OrbStack from your Applications folder or menu bar.")
    nl()
    _wait_for_docker()


def _wait_for_docker():
    import time
    from .docker import check_docker, init_runtime

    for _ in range(5):
        time.sleep(2)
        init_runtime()
        ok, _ = check_docker()
        if ok:
            done("Docker is running")
            return

    while True:
        if not confirm("Check again?"):
            raise KeyboardInterrupt
        init_runtime()
        ok, _ = check_docker()
        if ok:
            done("Docker is running")
            return
        warn("Still not running.")
        nl()


# ── Config writers ───────────────────────────────────────────────────────────

def _model_comments(chosen: str) -> str:
    """Render the chat models as TOML comments, the chosen one set."""
    lines = ["# Models by RAM tier: uncomment one to switch, then run:"]
    lines.append("#   ./stack ai prepare")
    for model_id, label in CHAT_MODELS.items():
        if model_id == chosen:
            lines.append(f'default = "{model_id}"  # ← {label} (selected)')
        else:
            lines.append(f'# default = "{model_id}"  # {label}')
    return "\n".join(lines)


# A small Mac starts without speech. The comment is the admin's only place
# to learn what that saves and costs, and how to undo it.
SPEECH_OFF = """\
# Speech is off on this Mac, because it has less than 24 GB of memory.
# This saves about 1.6 GB: the speech-to-text server stays loaded all the
# time. Without it, voice messages are kept but not transcribed, and the
# stack gives no spoken answers. To turn speech on, set `speech = true`
# and run ./stack up ai
speech = false"""


def _speech_block(profile: Profile) -> str:
    """The `[ai] speech` lines for this profile: `speech = false` with what it
    saves and costs on a small Mac, nothing where speech stays on."""
    return "" if profile.speech_at_install else SPEECH_OFF + "\n"


def write_stack_toml(family_name, server_name, timezone, language="en", root=None):
    """Write a minimal stack.toml — just enough for messages.

    Into `root`, the instance directory, or the checkout's when not given.
    Empty names leave them for `stack family set` to fill in.
    """
    profile = profile_for(memory_gb())
    model_block = _model_comments(profile.chat_model)
    speech_block = _speech_block(profile)
    content = f'''# stack.toml — generated by famstack installer
#
# Edit freely — this file is gitignored and won't conflict with updates.
# Run 'stack up <stacklet>' after changes to apply them.

[core]
# Product name. Drives CLI branding and the default paths derived from it
# (~/<name>-extensions). Without it the instance calls itself "stack".
name = "famstack"
stack_owner = "{family_name}"
# Your family's own web address, if it has one (smiths.com). It names the
# chat server and new people's email addresses. `stack family` shows it.
# Not the same as `domain` below, which serves the stack under a domain.
family_domain = ""
domain = ""
# Hostname used in port-mode URLs and the `{{ip}}` template var. Empty
# = auto-detect this machine's LAN IP (the LAN-friendly default).
# Set to "localhost" for single-machine testing, or to a custom
# hostname like "mac-mini.local" when the LAN IP shifts.
host = ""
data_dir = "~/famstack-data"
timezone = "{timezone}"
language = "{language}"
# Slug for the bucket inside the memory vault that holds institutional
# artifacts (documents, correspondents). Personal entities live at
# <vault>/<localpart>/; the shared bucket lives at <vault>/<slug>/.
# Defaults to "family"; rename for a non-family deployment ("office"), surname-based
# households, etc.
shared_bucket = "family"

[updates]
schedule = "0 0 3 * * *"

[ai]
provider = ""
openai_url = ""
openai_key = ""
# The language the stack speaks to you: the voice that reads answers
# aloud. Starts as the family language; it can differ. Transcription and
# document tags follow [core] language.
language = "{language}"
{model_block}
{speech_block}
[messages]
# Permanent: every Matrix user ID ends with it (@you:server_name).
server_name = "{server_name}"
'''
    path = (root or REPO_ROOT) / "stack.toml"
    path.write_text(content)


# ── Existing config ──────────────────────────────────────────────────────────

def run_stack(*args):
    """Run a stack CLI command, return (success, output)."""
    cmd = [sys.executable, "-m", "stack"] + list(args)
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT / "lib")}
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=600,
                            cwd=str(REPO_ROOT), env=env)
    return result.returncode == 0, (result.stdout + result.stderr).strip()



def show_existing_config():
    """When config already exists, show what's there and how to change it."""
    import tomllib

    clear()
    banner("famstack")
    out("You already have a configuration. Here's what's set up:")
    nl()

    # stack.toml
    stack_path = REPO_ROOT / "stack.toml"
    try:
        with open(stack_path, "rb") as f:
            cfg = tomllib.load(f)
    except Exception:
        cfg = {}

    core = cfg.get("core", {})
    ai = cfg.get("ai", {})
    messages = cfg.get("messages", {})

    bold("  stack.toml")
    kv("Timezone", core.get("timezone", "UTC"))
    kv("Data dir", core.get("data_dir", "~/famstack-data"))
    if core.get("domain"):
        kv("Domain", core["domain"])
    if ai.get("openai_url"):
        kv("AI server", ai["openai_url"])
    if core.get("language"):
        kv("Language", core["language"])
    if ai.get("language"):
        kv("Voice", ai["language"])
    if messages.get("server_name"):
        kv("Chat server", messages["server_name"])
    nl()

    # users.toml
    users_path = REPO_ROOT / "users.toml"
    if users_path.exists():
        try:
            with open(users_path, "rb") as f:
                users_cfg = tomllib.load(f)
            users = users_cfg.get("users", [])
            out(f"  {BOLD}users.toml{RESET}")
            for u in users:
                role = f" {DIM}(admin){RESET}" if u.get("role") == "admin" else ""
                out(f"  {u.get('name', '?')}{role}  {DIM}{u.get('email', '')}{RESET}")
            nl()
        except Exception:
            pass

    # All stacklets and their status
    ok, output = run_stack("list", "--json")
    if ok:
        try:
            data = json.loads(output)
            status_list(data.get("stacklets", []))
        except Exception:
            pass

    # How to change things
    heading("To make changes")
    out(f"Edit {TEAL}stack.toml{RESET} to change settings like timezone or AI language.")
    out("Changes take effect on the next 'stack up'.")
    out(f"To use another AI server, run {TEAL}stack ai switch <url>{RESET}.")
    nl()
    out(f"Edit {TEAL}users.toml{RESET} to add or remove family members.")
    out("New accounts are created on the next 'stack up' for each service.")
    nl()
    out(f"To start fresh, run {TEAL}stack uninstall{RESET} and then {TEAL}stack install{RESET}.")
    nl()

    heading("Common commands")
    out(f"  {TEAL}stack up <name>{RESET}      Start a service")
    out(f"  {TEAL}stack down <name>{RESET}    Stop a service")
    out(f"  {TEAL}stack status{RESET}         See what's running")
    out(f"  {TEAL}stack destroy <name>{RESET} Remove a service and its data")
    out(f"  {TEAL}stack logs <name>{RESET}    View logs")
    nl()
    dim("Need help?")
    dim("  https://github.com/famstack-dev/famstack/issues")
    dim("  https://discord.gg/hfutdmmfBe")
    nl()


# ── Install from a file ──────────────────────────────────────────────────────

def install_from_file(stck, path: Path, yes: bool, pair: bool = True) -> int:
    """`stack install --family <file> --yes`: the installer's steps, asking nothing.

    For scripts, provisioning tools and anything else without a terminal.
    The steps are the wizard's without its questions: the dependency
    checks, stack.toml as the installer writes it (time zone and language
    detected, as the wizard proposes them), the admin password, the family
    through `stack family set`, and core, which serves the dashboard.
    Messages is left to the dashboard's setup, where its server name is
    the one permanent choice.

    It ends with a pairing code for the family's first admin, as a QR
    code in the terminal (`stack devices pair`), because a Mac without a
    screen has no other way to pair the first phone. In a terminal it
    waits for the phone; without one (a script) it prints the code and
    ends with the command that shows a new one. `pair` False (`--no-pair`)
    leaves it out. A code that could not be made does not fail the install.

    Nothing is written until the file and the checks pass, and a check
    that fails says what to do instead of offering to do it. Run again,
    it changes nothing. Without `yes` it asks one confirmation, and
    refuses where there is no terminal to ask in. Returns the exit code.
    """
    from . import family
    from .users import family_display_name

    try:
        text = path.read_text()
    except OSError as e:
        return _stop(f"Could not read {path}: {e.strerror}")
    data, found = family.load(text, path.name)
    if data is None or found:
        return _stop("Nothing was written: the family file has problems.", family.describe(found, data))
    name = family_display_name(data["name"])
    if not yes:
        if not sys.stdin.isatty():
            return _stop("There is no terminal to confirm in: add --yes to install without asking.")
        if not confirm(f"Install famstack for {name}?"):
            dim("Cancelled. Nothing was changed.")
            return 1
    if problem := _missing_dependency():
        return _stop(problem)

    stck = _write_config(stck)
    result = family.set_family(stck, data)
    if "error" in result:
        return _stop(result["error"], family.describe(result["problems"], data))
    if problem := _start_core(stck):
        return _stop(*problem)

    nl()
    done(f"{name} are set up, and core is running.")
    out(f"The dashboard on this Mac: {TEAL}{_dashboard_here(stck)}{RESET}")
    dim(f"From another computer: {render.home_url(stck)}/dashboard")
    nl()
    if pair:
        _pair_the_admins_phone(stck)
    return 0


def _pair_the_admins_phone(stck, *, wait: bool | None = None) -> None:
    """The install's last step: the pairing QR code for the family's first
    admin, waiting for the phone only where someone looks at the terminal.
    `wait=False` shows the code and returns at once."""
    from .devices import pairing
    from .users import get_admin_user, user_id

    admin = get_admin_user(stck.instance_dir)
    if admin is None:
        return
    pairing.pair(stck.instance_dir, stck.config, user_id(admin), heading="Pair your phone: scan this code with its camera",
                 wait=sys.stdout.isatty() if wait is None else wait, out=out)
    nl()


def _write_config(stck):
    """stack.toml as the installer writes it, unless there is one, and the
    admin password, unless there is one. Returns the Stack to go on with:
    the data dir is read from stack.toml when a Stack is made, and there
    may have been none when `stck` was."""
    if not (stck.instance_dir / "stack.toml").exists():
        timezone = detect_timezone()
        write_stack_toml("", "", timezone, detect_language(timezone), root=stck.instance_dir)
    from .cli import create_stack
    stck = create_stack(stck.root, stck.instance_dir)
    if not stck.secrets.get("global", "ADMIN_PASSWORD"):
        stck.secrets.set("global", "ADMIN_PASSWORD", new_admin_password())
    return stck


def _start_core(stck) -> tuple[str, list[str]] | None:
    """The Docker network, the data dir and core. None when core runs, else
    what went wrong and what to do, for `_stop`."""
    from .cli import CLI
    from .docker import ensure_network
    _, err = ensure_network()
    if err:
        return "Could not create the Docker network.", [err]
    stck.data.mkdir(parents=True, exist_ok=True)
    started = CLI(stck).up("core")
    if started.get("refused"):
        # Core waits for its snapshot or for a rollback to finish: the
        # refusal names the command that goes on, and `stack up core`
        # would only be refused again.
        return f"Core did not start: {started['error']}", []
    if not started.get("ok"):
        return (f"Core did not start: {started.get('error', 'unknown error')}",
                ["Run 'stack logs core' to see why, then 'stack up core' to try again."])
    # Up but not healthy is a finished run for `stack up`; here the dashboard
    # is the point, and its address is given, or the browser opened, only
    # once it answers (core's health check).
    if started.get("healthy") is False:
        return ("Core started, but its dashboard does not answer.",
                ["Run 'stack logs core' to see why, then 'stack up core' to try again."])
    return None


def new_admin_password() -> str:
    """A new admin password. It starts with a letter, because one starting
    with a dash breaks tools that read it as a flag (register_new_matrix_user)."""
    import secrets
    return "s" + secrets.token_urlsafe(8)


def _missing_dependency() -> str | None:
    """What stops an install that cannot ask: Homebrew or Docker missing, or Docker stopped."""
    if not _has_brew():
        return ("Homebrew is not installed. Install it as https://brew.sh says, "
                "then run this again in a new terminal.")
    from .docker import check_docker, init_runtime
    init_runtime()
    ok, err = check_docker()
    if ok:
        return None
    if "not installed" in (err or "").lower():
        return ("Docker is not installed. Install OrbStack with 'brew install --cask orbstack', "
                "open it once, then run this again.")
    return "Docker is not running. Start OrbStack, then run this again."


def _stop(message: str, lines=()) -> int:
    """Say why the install stopped, on stderr, and return its exit code."""
    print(f"\n  {RED}\u2717{RESET}  {message}", file=sys.stderr)
    for line in lines:
        print(f"      {line}", file=sys.stderr)
    print(file=sys.stderr)
    return 1


# ── In a terminal ───────────────────────────────────────────────────────────

def _dashboard_here(stck) -> str:
    """The dashboard on this Mac: the admin link to the Mac's address, which
    core's tools server publishes on 127.0.0.1 only, in every mode
    (core/docker-compose.yml). Only a browser that brings the admin key
    gets what is for the Mac alone there (the family's passwords, the
    setup's secrets), so the link carries it once (`stack.devices.admin_key`);
    the home address (42000) is for the other devices and never shows them.

        _dashboard_here(stck)   # "http://127.0.0.1:42002/dashboard?key=Zq3..."
    """
    from .devices import admin_key

    return admin_key.link(stck.instance_dir, stck.config, "/dashboard")["link"]


def unfinished(stck) -> bool:
    """Whether the install of `stck`'s instance stopped before it finished.

    The installer writes stack.toml and the admin password before it asks
    how the AI runs, sets up core, and the dashboard's first run sets up
    the family. An install that stopped before core was set up (Ctrl-C, a
    closed terminal, core that did not start) has a stack.toml, no setup
    marker for core and no family, so the next `./stack` goes on with the
    install instead of showing the status. An instance with a family is
    never taken for one, whatever happened to core: an update, a partial
    restore, `stack destroy core`, a core that failed after the family
    was set.

        unfinished(stck)   # True after a stop at the AI's question
    """
    from .users import load_users
    return ((stck.instance_dir / "stack.toml").exists() and not stck._is_set_up("core")
            and not load_users(stck.instance_dir))


def install():
    """`./stack` on a new Mac: the dependency checks, core, then the browser.

    It welcomes, and on a fresh clone of `main` first offers a release
    (`install_release`): a pick runs the installer of that release in place
    of this one. Then it says what it will do and asks to start; after that it asks
    what the checks need (installing OrbStack, starting Docker) and, once,
    how the AI runs (`_ask_the_ai_route`). It writes stack.toml with the time
    zone and the language it detects, makes the admin password, starts
    core and opens the dashboard on this Mac, where the first run sets up
    the family (`stack family set` through the host API). With famstack's
    oMLX it starts the AI's run in the background after core, and the
    dashboard shows how far it is; a later run starts it again while the
    AI was never set up and no run of it goes on. Run again, it starts what is missing,
    asks no route `[ai]` already names, and opens the dashboard again; an
    install that stopped before core and the family were set up goes on
    (`unfinished`).
    Returns None.
    """
    # A users.toml without people is no family yet: the install goes on.
    if ((REPO_ROOT / "stack.toml").exists() and (REPO_ROOT / "users.toml").exists()
            and not unfinished(_create_stack())):
        show_existing_config()
        return None

    clear()
    banner("famstack", "Your family's private server")
    out("Everything stays on your network. Nothing leaves this machine.")
    nl()
    warn(f"{RED}{BOLD}Local network only.{RESET} famstack runs plain HTTP and trusts your LAN.")
    out("   Never install it on a machine reachable from the public internet:")
    out("   no VPS, no forwarded ports. For remote access, use a VPN (e.g. Tailscale).")
    # The first question: a fresh clone of main is offered a release, and a
    # pick runs the installer of that release in place of this one. It
    # comes after the screen is cleared, so its notes stay readable.
    if not offer_a_release(REPO_ROOT, sys.argv[1:]):
        return None
    nl()
    # The question holds the welcome on screen: everything after it prints
    # core's start, clears the screen and opens the browser.
    if not _agreed():
        return None

    _ensure_brew()
    _ensure_docker()
    nl()

    stck = _create_stack()
    with Spinner("Writing stack.toml and the admin password"):
        stck = _write_config(stck)
    language = stck._cfg("core", "language", "en")
    dim(f"Time zone {stck._cfg('core', 'timezone')}, language {LANGUAGES.get(language, language)}. "
        "The browser's language decides on the first run.")
    # Before core, so core's first `.env` already names the AI's address.
    if _ai_route_open(stck):
        _ask_the_ai_route(stck)
    nl()

    out(f"  Bringing up {TEAL}Core{RESET}...\n")
    if problem := _start_core(stck):
        fail(problem[0], "\n".join(problem[1]))
    command = _install_global_command(stck)
    # The long install begins now, as a job the dashboard follows; also
    # on a later run when an earlier one stopped before it began.
    ai_note = _start_the_ai(stck) if _ai_waits_to_start(stck) else ""

    here = _dashboard_here(stck)
    _open(here)
    clear()
    nl()
    out(f"{ORANGE}{BOLD}famstack{RESET}")
    out(f"{GREEN}Core is running.{RESET} The rest happens in your browser.")
    if ai_note:
        out(ai_note)
    nl()
    rule()
    nl()
    bold("Your dashboard, on this Mac")
    out(f"   {BOLD}{TEAL}{here}{RESET}")
    dim(f"   From another computer: {render.home_url(stck)}/dashboard")
    nl()
    out("   It asks your name, then who else is at home.")
    nl()
    rule()
    nl()
    out(f"  {TEAL}{command} status{RESET}   See what's running")
    out(f"  {TEAL}{command} family{RESET}   See the family once it is set up")
    nl()
    return None


# ── The AI's route ───────────────────────────────────────────────────────────

# How long the installer waits for the AI's run to begin. The host API
# waits up to 60 s for the run to take its lock (`BEGIN_SECS`), so this is
# longer than that, never shorter.
AI_BEGIN_SECS = 90

# The installer's own lines about the AI, in its language, English.
AI_WORDS = {
    "retry": "Try again?",
    "later": "The install goes on without an AI. You can set it up in the browser later.",
    "background": "The AI is set up in the background (20 to 30 minutes). "
                  "The browser shows how far it is.",
    "not_started": "The AI did not start in the background: {error}. "
                   "You can start it in the browser.",
}
# The language of every line the installer prints, the AI's form included.
# The stack's own language is for the browser and the bots.
INSTALLER_LANGUAGE = "en"


def _ai_route_open(stck) -> bool:
    """Whether the installer asks the AI's route: `[ai]` names none yet, a
    checkout has the ai stacklet, and someone sits at a terminal. After an
    update the route stays, and without a terminal the setup page asks."""
    return (not stck._cfg("ai", "provider") and sys.stdin.isatty()
            and stck._find_stacklet("ai") is not None)


def _ask_the_ai_route(stck) -> None:
    """Ask the ai stacklet's route form in the terminal and write `[ai]`
    (`stack configure ai`, before core starts, so core's first `.env`
    already names the AI's address). The form prompt asks a model when the
    server lists several. A route that was refused (a refused key,
    nothing at the address, the oMLX app running) or ended says why and
    asks "Try again?", which asks the route again. A no writes nothing,
    and the setup page asks later; the install goes on either way."""
    while True:
        result = stck.configure("ai", language=INSTALLER_LANGUAGE)
        if "error" not in result and "cancelled" not in result:
            return
        # A refusal is printed by the walk; an ended answer only here.
        if "cancelled" in result:
            dim(result["cancelled"])
        # The route is asked again, so the admin can also pick another one.
        if not confirm(AI_WORDS["retry"]):
            dim(AI_WORDS["later"])
            return


def _ai_waits_to_start(stck) -> bool:
    """Whether famstack's oMLX is the route and its run should start now:
    the AI was never set up (no setup marker) and no run of it goes on.
    True right after route 1, and on the next `./stack` when that run
    never started."""
    from .ai.routes import AI_MANAGED
    return (stck._cfg("ai", "provider") == AI_MANAGED and stck._is_first_run("ai")
            and not runs.is_held(stck.instance_dir, "ai"))


def _start_the_ai(stck) -> str:
    """Start the AI's `up ai` run as a job of the host API and return the
    line that says so, or why it did not start.

    The run is the one the AI's tile starts: it prepares oMLX and the
    models holding only the AI's run lock, so the rest of the stack starts
    meanwhile, and it goes on after the installer hung up. Only its first
    event is read, so the terminal returns at once. Needs core up: the
    host API and core's token come with it."""
    from .live import client
    from .live.envelope import RESULT
    from .own_service import OWN_SERVICE_HOST

    token = stck.secrets.get("core", client.TOKEN_VARIABLE)
    request = {"cmd": "up", "stacklet": "ai", "surface": "installer", "token": token}
    first = next(client.stream(request, silence_secs=AI_BEGIN_SECS, host=OWN_SERVICE_HOST))
    if first.type == RESULT and (problem := first.data.get("error")):
        return AI_WORDS["not_started"].format(error=problem)
    return AI_WORDS["background"]


def _agreed() -> bool:
    """Say what the install will do and ask to start it. True on Enter or
    yes; on no, or when the input ends, it says that nothing changed."""
    bold("What happens now")
    out("   1. Check the prerequisites: Homebrew and OrbStack.")
    out("   2. Prepare famstack. This can take a few minutes.")
    out("   3. Your browser opens. There you turn this Mac into your private family server.")
    nl()
    if confirm("Start the installation?"):
        nl()
        return True
    nl()
    out("Nothing was changed. Run ./stack again when you are ready.")
    nl()
    return False


def _open(url: str) -> None:
    """Open `url` in this Mac's browser; the address is printed either way."""
    subprocess.run(["open", url], timeout=10, check=False)
