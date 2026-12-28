"""What the commands of `./stack` share.

    stck = common.create_stack(repo_root)
    ids = common._stacklet_ids(["photos,docs"])        # ["photos", "docs"]
    common._notify(stck, "Photos is back online.")     # to the Server room

It makes the `Stack` of a checkout and puts the ids of a command line in
order. It reads a command's input and prints its answer, its JSON and its
refusal. It has the waits and the Server room's notices.

This module is a leaf. It imports no other module of `stack.cli`, because
those and `stack.removal`, `stack.installer` and `stack.stopped.down` import
it at their top. Nothing that `stack.stack` loads may
import it, because it loads `Stack` itself.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import NoReturn

from .. import config_file, docker, output, profile, render, run_log, runs, users
from ..prompt import DIM, ORANGE, RED, RESET
from ..snapshot import restart_cli
from ..stack import Stack

# ── The checkout and its Stack ──────────────────────────────────────────────

def find_repo_root() -> Path | None:
    """Walk up from CWD to find the repo root (has stacklets/ dir).

    Outside any checkout, the checkout this code runs from, so a global
    command started from another directory still finds its stacklets.
    """
    here = Path.cwd()
    for candidate in [here, *here.parents]:
        if (candidate / "stacklets").is_dir():
            return candidate
    own = Path(__file__).resolve().parents[3]
    return own if (own / "stacklets").is_dir() else None


def find_instance_dir() -> Path | None:
    """Return the directory holding stack.toml / users.toml / .stack/.

    STACK_DIR overrides the default (repo root). Used for dedicated test
    instances or sandboxes that share the same stacklet definitions but
    keep their config, secrets, and state isolated.

    Returns None if STACK_DIR is set but points at a non-existent path —
    forces the caller to fail loudly rather than silently fall back.
    """
    if env := os.environ.get("STACK_DIR"):
        path = Path(env).expanduser().resolve()
        return path if path.is_dir() else None
    return find_repo_root()


def create_stack(repo_root: Path, instance_dir: Path | None = None) -> Stack:
    """Create a Stack instance.

    repo_root: where stacklets/ are discovered (and git lives).
    instance_dir: where stack.toml and runtime state live. Defaults to
    repo_root, which is the single-instance case.
    """
    instance = instance_dir or repo_root
    config_path = instance / "stack.toml"
    cfg = config_file.read_stack_toml(config_path)

    stck = Stack(
        root=repo_root,
        data=config_file.configured_data_dir(cfg),
        instance_dir=instance,
        # What the terminal shows also goes to the run log of a run that
        # is going on (`stack.run_log`), whichever surface started it.
        output=run_log.RunLogOutput(output.TerminalOutput()),
    )
    if adopted := stck.adopt_product_name():
        stck.output.step(f"stack.toml: set [core] name = \"{adopted}\", "
                         f"the name of the data dir {stck.data}")
    return stck


# ── Stacklet ids and their order ────────────────────────────────────────────

def _stacklet_ids(values: list[str]) -> list[str]:
    """Flatten `a b`, `a,b` and any mix of the two into one id list.

    Order is kept and repeats are dropped, so `down a,b a` stops a once.
    """
    ids: list[str] = []
    for value in values:
        for sid in value.split(","):
            sid = sid.strip()
            if sid and sid not in ids:
                ids.append(sid)
    return ids


def _many_ids(args):
    """The ids named on the command line, or None for one id or `all`.

    One id keeps the single-stacklet path and its output. `all` cannot
    be combined with other ids, since it already names every one.
    """
    ids = _stacklet_ids(args.stacklet)
    if len(ids) == 1:
        args.stacklet = ids[0]
        return None
    if "all" in ids:
        print_error({"error": "'all' already names every stacklet; pass it alone"})
        sys.exit(1)
    return ids


def _dependency_order(stacklets: list[dict], include: set[str]) -> list[str]:
    """Return the subset of stacklet IDs in `include`, ordered so that
    dependencies come before their dependents.

    Mirror of `_reverse_dependency_order` for `up all` — Kahn's algorithm
    on the forward graph. Stacklets with `requires` on entries NOT in
    `include` have those edges dropped; we only order among the ones
    we're actually bringing up.

    An OIDC client also waits for the provider when both are in
    `include`, as if it listed it in `requires`. A client reads its
    credentials when its env is rendered, at the start of its own `up`,
    and the provider stores them during its own. Brought up first, the
    client would start without single sign-on until its next `up`. It
    is not a real dependency: a client brought up alone does not pull
    the provider in, and keeps its own login.
    """
    by_id = {s["id"]: s for s in stacklets if s["id"] in include}
    if not by_id:
        return []

    # The same provider Stack.oidc_provider() picks: the first declared.
    provider = next((s["id"] for s in stacklets
                     if "oidc_provider" in s.get("manifest", {})), None)

    remaining_deps = {
        sid: {d for d in s.get("manifest", {}).get("requires", []) if d in by_id}
             | ({provider} if provider in by_id and provider != sid
                and "oidc" in s.get("manifest", {}) else set())
        for sid, s in by_id.items()
    }

    ready = sorted([sid for sid, d in remaining_deps.items() if not d], key=restart_cli.start_rank)
    order: list[str] = []
    while ready:
        sid = ready.pop(0)
        order.append(sid)
        for other, deps in remaining_deps.items():
            if sid in deps:
                deps.discard(sid)
                if not deps and other not in order and other not in ready:
                    ready.append(other)
        ready.sort(key=restart_cli.start_rank)

    # Cycle fallback: any leftovers are appended so we still try to bring
    # them up. A cycle is a manifest bug; we surface it by not silently
    # dropping work.
    for sid in by_id:
        if sid not in order:
            order.append(sid)
    return order


def _reverse_dependency_order(stacklets: list[dict], include: set[str]) -> list[str]:
    """Return the subset of stacklet IDs in `include`, ordered so that
    dependents come before their dependencies.

    Kahn's algorithm on the reversed dependency graph: build a map of
    dep → set(dependents), then repeatedly emit stacklets whose remaining
    dependents have already been emitted. Stacklets with requires on
    stacklets NOT in `include` have those edges dropped — we only care
    about ordering among the ones we're actually stopping.
    """
    by_id = {s["id"]: s for s in stacklets if s["id"] in include}
    if not by_id:
        return []

    # Edges: for each stacklet, the deps it relies on that we're also stopping.
    remaining_deps = {
        sid: {d for d in s.get("manifest", {}).get("requires", []) if d in by_id}
        for sid, s in by_id.items()
    }
    # Who depends on me? sid → set of dependents.
    dependents: dict[str, set[str]] = {sid: set() for sid in by_id}
    for sid, deps in remaining_deps.items():
        for d in deps:
            dependents[d].add(sid)

    # Start with leaf stacklets — the ones nobody depends on.
    ready = sorted([sid for sid, d in dependents.items() if not d])
    order: list[str] = []
    while ready:
        sid = ready.pop(0)
        order.append(sid)
        # This sid shut down — its deps lose one dependent.
        for dep in remaining_deps[sid]:
            dependents[dep].discard(sid)
            if not dependents[dep]:
                ready.append(dep)
        ready.sort()  # deterministic order among siblings

    # Any cycle leaves nodes stuck — append them so we still try to stop
    # them. Warn so the underlying manifest bug gets noticed; append order
    # is dict-insertion, not meaningful.
    stuck = [sid for sid in by_id if sid not in order]
    if stuck:
        print(
            f"  {ORANGE}⚠{RESET}  Dependency cycle detected among: {', '.join(stuck)}",
            file=sys.stderr,
        )
        order.extend(stuck)

    return order


# ── Waiting: for another run, for health ────────────────────────────────────

def _waiting(stck):
    """What a run that queues behind another says (`runs.hold`): one step
    for as long as one run is ahead of it, naming that run.

        Waiting for another run to finish: up photos (from the dashboard, since 23:58, pid 4711)

    The step goes to the terminal, to `--events` and to the run log, where
    the dashboard's tile shows it. The output is read when the run queues,
    because `--events` replaces it after the CLI is made.
    """
    def waiting(holder: dict):
        return stck.output.spinner(f"Waiting for another run to finish: {runs.describe(holder)}")
    return waiting


def _wait_for_health(stck, manifest: dict) -> list[dict]:
    """Wait until a stacklet's health checks pass; the checks that did
    not, each as `{"name": ..., "hint": ...}`. Empty: healthy.

    Each is polled until it answers or its `timeout` (120 seconds unless
    the manifest names another) runs out, behind a spinner that names it;
    a failed one shows its `hint`. "auth" (up, but asking for an API key)
    counts as answering, as in `Stack.is_healthy`. No checks: empty.
    """
    failed = []
    for check in render.health_checks(stck, manifest, render.template_vars(stck)):
        url = check["url"]
        if not url:
            continue
        hint = check.get("hint", "")
        with stck.output.spinner(f"Health check: {check.get('name') or url}") as sp:
            status = docker.wait_for_health(url, headers=check.get("headers", {}),
                                            timeout=check.get("timeout", 120))
            # "auth" is up but gating credentials, which is what
            # `Stack.is_healthy` counts as healthy too.
            if status not in ("ready", "auth"):
                failed.append({"name": check.get("name") or url, "hint": hint})
            if status == "auth":
                sp.fail("Reachable but requires API key")
            elif status != "ready":
                sp.fail(hint if hint else None)
    return failed


# ── What a command reads and answers ────────────────────────────────────────

def read_input(source: str) -> str:
    """The text of the file a command names, or of stdin for `-`."""
    return sys.stdin.read() if source == "-" else Path(source).read_text()


def print_json(result, **options) -> None:
    """The answer of a command on stdout, as JSON. `options` go to `json.dump`."""
    json.dump(result, sys.stdout, indent=2, **options)
    print()


def print_error(result: dict) -> None:
    """Print an error with stack colors."""
    error = result.get("error", "unknown error")
    print(f"\n  {RED}✗{RESET}  {error}\n", file=sys.stderr)
    # The tool's own output says why (compose names the port, the mount,
    # the image). Its last lines carry the error; the rest is progress.
    output = (result.get("output") or "").strip()
    if output and output != str(error).strip():
        for line in [ln for ln in output.splitlines() if ln.strip()][-5:]:
            print(f"      {DIM}{line.strip()}{RESET}", file=sys.stderr)
        print(file=sys.stderr)
    for p in result.get("problems", result.get("dependents", [])):
        print(f"      {p}", file=sys.stderr)
    if result.get("hint"):
        print(f"\n  {result['hint']}\n", file=sys.stderr)


def refuse(error: str | None, **more) -> NoReturn:
    """Say why the command does nothing, and exit 1.

    `more` has the `problems` and the `hint` of `print_error`. Stdout is
    flushed first, because a refusal after a warning must not arrive before
    it when both streams go to a pipe.
    """
    sys.stdout.flush()
    print_error({"error": error, **more})
    sys.exit(1)


# ── The Server room's notices ───────────────────────────────────────────────

def _notify(stck, message):
    """Post a notification to Server Room. No-op if messages isn't running."""
    try:
        stack_bin = stck.root / "stack"
        subprocess.run(
            [str(stack_bin), "messages", "send", "famstack", message],
            capture_output=True, timeout=10, cwd=str(stck.root),
        )
    except Exception:
        pass


# The welcome each stacklet's first start posts to the Server room, by the
# stack's language (`[core] language`); English for any other language.
_WELCOME_MESSAGES = {
    "en": {
        "photos": """\
📷 **Photos is live!** Your private family photo library.

Every phone in the house can now back up photos and videos automatically. No cloud, no subscriptions, no storage limits — just your own server.

**Get started:**

- Open {url}
- Sign in as `{login}` with your famstack password, the same as in the chat. Your paired phone shows it at {sign_in}.
- Install the **Immich** app on your phone (iOS / Android)
- Enter `{url}` as the server address
- Your photos start backing up immediately

💡 Everyone in the family gets their own account. Shared albums work too.""",

        "docs": """\
📄 **Documents is live!** Your family document archive.

From now on, contracts, letters, grandma's receipts: Everything gets digitized, indexed, and searchable. No more digging through drawers.

**Get started:**

- You should see a new 'Documents' room here. 
- Head over and check it out.
- Drop a document into the room.

**Paperless-ng** 
- This is where your documents are stored. 
- Sign in as `{login}` with your famstack password, the same as in the chat. Your paired phone shows it at {sign_in}.

💡 It gets better: Once the AI stacklet is running, documents get classified and tagged automatically. Extracted text formatted nicely in Markdown. All local on your machine.""",

        "ai": """\
🧠 **AI is live!** Local intelligence running on your Mac's GPU.

Your server can now read and answer questions: all on your Mac.

**What's running:**

- **oMLX**: the language model, on the Mac's GPU through Metal

💡 Other services use it automatically: documents get classified. The speech functions are off, so voice messages are not transcribed and answers are not read aloud.""",

        "ai_speech": """\
🧠 **AI is live!** Local intelligence running on your Mac's GPU.

Your server can now read, transcribe voice messages and speak: all on your Mac.

**What's running, all in oMLX on the Mac's GPU:**

- **The language model**: reads and answers
- **Speech to text**: turns voice messages into text
- **Text to speech**: reads answers aloud

💡 Other services use it automatically: documents get classified, voice messages get transcribed.""",

        "chatai": """\
💬 **ChatAI is live!** Your private ChatGPT.

Talk to your local AI. Ask questions, get summaries, brainstorm ideas. Everything stays on your server.

**Get started:**

- Open {url}
- Sign in as `{login}` with your famstack password, the same as in the chat. Your paired phone shows it at {sign_in}.
- Start chatting

🎙️ **Voice mode** is wired up too. Open `http://localhost:{port}` on the server to try it.

💡 Voice needs HTTPS or localhost. From other devices, open `chrome://flags/#unsafely-treat-insecure-origin-as-secure` and add `{url}`.""",
    },
    "de": {
        "photos": """\
📷 **Fotos läuft!** Eure private Fotobibliothek.

Jedes Handy im Haus kann jetzt Fotos und Videos von selbst sichern. Das läuft über euren eigenen Server, ohne Cloud, ohne Abo und ohne Speichergrenze.

**So fängst du an:**

- Öffne {url}
- Melde dich als `{login}` mit deinem famstack-Passwort an, demselben wie im Chat. Dein hinzugefügtes Handy zeigt es unter {sign_in}.
- Installiere die App **Immich** auf deinem Handy (iOS oder Android)
- Gib `{url}` als Serveradresse ein
- Danach werden deine Fotos sofort gesichert

💡 Alle in der Familie bekommen ein eigenes Konto. Geteilte Alben gehen auch.""",

        "docs": """\
📄 **Dokumente läuft!** Euer Archiv für Papierkram.

Verträge, Briefe, Omas Quittungen: Ab jetzt wird alles digitalisiert und lässt sich durchsuchen. Kein Wühlen mehr in Schubladen.

**So fängst du an:**

- Hier im Chat gibt es jetzt den Raum „Documents“.
- Schau ihn dir an.
- Leg ein Dokument in den Raum.

**Paperless-ngx**
- Hier liegen eure Dokumente.
- Melde dich als `{login}` mit deinem famstack-Passwort an, demselben wie im Chat. Dein hinzugefügtes Handy zeigt es unter {sign_in}.

💡 Sobald die KI läuft, ordnet famstack eure Dokumente von selbst ein und vergibt Schlagwörter. Den erkannten Text gibt es dann sauber als Markdown. Alles bleibt auf eurem Mac.""",

        "ai": """\
🧠 **Die KI läuft!** Lokal, auf dem Grafikchip eures Macs.

Euer Server versteht jetzt Text und beantwortet Fragen. Alles auf eurem Mac.

**Was läuft:**

- **oMLX**: das Sprachmodell, über Metal auf dem Grafikchip

💡 Die anderen Dienste nutzen die KI von selbst: Dokumente werden eingeordnet. Die Sprachfunktionen sind aus. Sprachnachrichten werden also nicht automatisch zu Text transkribiert, und Antworten werden nicht vorgelesen.""",

        "ai_speech": """\
🧠 **Die KI läuft!** Lokal, auf dem Grafikchip eures Macs.

Euer Server versteht jetzt Text, schreibt Sprachnachrichten mit und spricht. Alles auf eurem Mac.

**Was läuft, alles in oMLX auf dem Grafikchip:**

- **Das Sprachmodell**: liest und antwortet
- **Sprache zu Text**: macht aus Sprachnachrichten Text
- **Text zu Sprache**: liest Antworten vor

💡 Die anderen Dienste nutzen die KI von selbst. Dokumente werden eingeordnet, Sprachnachrichten automatisch zu Text transkribiert.""",

        "chatai": """\
💬 **ChatAI läuft!** Euer privates ChatGPT.

Sprich mit eurer lokalen KI. Stell Fragen, lass dir etwas zusammenfassen oder sammle Ideen. Alles bleibt auf eurem Server.

**So fängst du an:**

- Öffne {url}
- Melde dich als `{login}` mit deinem famstack-Passwort an, demselben wie im Chat. Dein hinzugefügtes Handy zeigt es unter {sign_in}.
- Dann kannst du loslegen

🎙️ Auch der **Sprachmodus** ist eingerichtet. Öffne zum Ausprobieren `http://localhost:{port}` auf dem Server.

💡 Für Sprache braucht der Browser HTTPS oder localhost. Auf anderen Geräten öffnest du `chrome://flags/#unsafely-treat-insecure-origin-as-secure` und trägst dort `{url}` ein.""",
        # The shipped stacklets below have no English welcome: English
        # posts their manifest's hints (`_notify_up`), which are English.
        "backup": """\
💾 **{name}** ist bereit.

- `stack backup sync` startet sofort ein Backup, zum Ausprobieren.
- `stack backup status` zeigt den letzten Lauf und wie groß das Archiv ist.""",
        "code": """\
🧑‍💻 **{name}** ist bereit.

**Öffnen:** {url}

- Klonen per SSH: `ssh://git@{url_host}:222/user/repo.git`""",
        "infra": """\
🌐 **{name}** ist bereit.

- Stell im Router den DNS-Server auf `{ip}` um.
- Danach erreichst du die Dienste unter `*.{domain}`.""",
        "memory": """\
🧠 **{name}** ist bereit.

- Das Gedächtnis eurer Familie liest du unter {url}.
- Karten bearbeitest du auf ihrer Seite oder in Forgejo (Repository `family/memory`). Jedes Speichern ist ein Commit.""",
    },
}


# The Server room's other lines about a stacklet: around the welcomes
# (`_notify_up`), and when it fails to start, stops or is uninstalled. By
# the same language.
_UP_LINES = {
    "en": {"back": "{name} is back online.", "ready": "**{name}** is ready.", "open": "**Open:** {url}",
           "failed": "{name} failed to start.", "stopped": "{name} was stopped.",
           "uninstalled": "{name} was uninstalled."},
    "de": {"back": "{name} läuft wieder.", "ready": "**{name}** ist bereit.", "open": "**Öffnen:** {url}",
           "failed": "{name} ließ sich nicht starten.", "stopped": "{name} wurde gestoppt.",
           "uninstalled": "{name} wurde deinstalliert."},
}


def _server_room_lines(stck) -> dict[str, str]:
    """`_UP_LINES` in the stack's language (`[core] language`)."""
    language = (stck.config.get("core") or {}).get("language")
    return _UP_LINES["de" if language == "de" else "en"]


def _notify_up(stck, result):
    """Post a notification after a successful stack up.

    First run: rich welcome message with getting-started guide.
    Subsequent runs: simple "is back online" one-liner.
    """
    name = result.get("name", result.get("stacklet", ""))
    sid = result.get("stacklet", "")
    if sid == "messages":
        return
    language = "de" if (stck.config.get("core") or {}).get("language") == "de" else "en"
    said = _server_room_lines(stck)

    if not result.get("first_run"):
        _notify(stck, said["back"].format(name=name))
        return

    port = result.get("port")
    url = render.public_url(stck, sid, port) if port else ""

    # The real admin user's login (not the tech admin's). login_field in
    # the manifest tells whether the service signs in by email or by
    # username.
    # SAFETY: no password goes into the Server room. The chat keeps every
    # message on every admin's devices; the welcome says where a paired
    # phone shows the password (`sign_in`), and `fmt` has no password to
    # put in.
    admin = users.get_admin_user(stck.instance_dir)
    stacklet = stck._find_stacklet(sid)
    login_field = stacklet.get("manifest", {}).get("login_field", "username") if stacklet else "username"
    login = (admin.get("email", "") if login_field == "email" else users.user_id(admin)) if admin else ""
    fmt = {
        # `{ip}`, `{url_host}` and `{domain}`, as a manifest's hints have them.
        **render.own_template_vars(stck, sid, port or 0),
        "domain": stck._cfg("core", "domain") or "",
        "url": url,
        "port": port or "",
        "name": name,
        "login": login,
        # The sign-in page a paired phone opens on the home address, which
        # shows the person's own password; the setup page opens on the Mac only.
        "sign_in": f"{render.home_url(stck)}/go/app/sign-in",
    }

    # Use a dedicated welcome message if we have one. The AI's says what
    # its first start set up: with the speech functions or without
    # (`stack.profile.speech_is_off`).
    key = "ai_speech" if sid == "ai" and not profile.speech_is_off(stck.config) else sid
    template = _WELCOME_MESSAGES[language].get(key)
    if template:
        _notify(stck, template.format(**fmt))
    else:
        # Fallback for stacklets without a welcome template
        lines = [said["ready"].format(name=name)]
        if url:
            lines.append("\n" + said["open"].format(url=url))
        hints = result.get("hints", [])
        for hint in hints:
            if url and url in hint:
                continue
            lines.append(f"- {hint}")
        _notify(stck, "\n".join(lines))
