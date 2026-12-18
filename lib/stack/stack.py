"""The Stack class — core framework orchestrator.

Stack coordinates config, discovery, secrets, hooks, and lifecycle.
It holds no global state — everything is explicit via constructor params.

Usage:
    s = Stack(root=Path("/path/to/yourstack"), data=Path("~/yourstack-data"))
    s.up("photos")     # render env, run hooks, write .env
    s.down("photos")   # run on_stop hook
    s.destroy("photos") # full teardown: hooks, secrets, data, markers
"""
from __future__ import annotations

import collections
import functools
import json
import os
import platform
import shutil
import subprocess
import tomllib
import urllib.parse
from pathlib import Path

from . import caddy
from .ai.voice import speech_server, transcription_server, voice_table
from .ai.server import openai_key
from .config_file import read_stack_toml
from .configure import FORMS, NOTHING, NOTHING_TO_ASK, asking, run_on_configure
from .docker import find_compose_file
from .extensions import catalog_url, read_source, same_repo
from .hooks import HookResolver, build_hook_ctx
from .host_address import for_containers
from .live import follow
from .migrations import ForgejoHistory, MigrationContext, MigrationError, Migrations, unmigrated
from .output import SilentOutput
from .profile import speech_is_off
from .said import Said, fields
from .secrets import TomlSecretStore


def _oidc_secret_names(stacklet_id: str) -> tuple[str, str]:
    """Secret names, in the provider's namespace, for one client stacklet."""
    sid = stacklet_id.upper()
    return f"CLIENT_{sid}_ID", f"CLIENT_{sid}_SECRET"


def _mail_accounts_env(mail_cfg: dict, secret_lookup) -> str:
    """Build MAIL_ACCOUNTS_JSON from stack.toml [mail] + a secret lookup.

    `mail_cfg` is the parsed `[mail]` table; `[[mail.accounts]]` is its
    `accounts` list. `secret_lookup(name)` returns an account's IMAP password
    from the secret store, so passwords stay out of stack.toml and ride in the
    rendered env JSON the same way other container secrets reach .env.
    Accounts without a `name` are skipped; an empty result ("") means the mail
    bot has nothing to poll and idles.
    """
    accounts = []
    for acc in mail_cfg.get("accounts", []) or []:
        name = str(acc.get("name", "")).strip()
        if not name:
            continue
        entry = {
            "name": name,
            "imap_host": acc.get("imap_host", ""),
            "imap_port": int(acc.get("imap_port", 993)),
            "imap_user": acc.get("imap_user", ""),
            "imap_password": secret_lookup(name) or "",
            "folder": acc.get("folder", "INBOX"),
            "room": acc.get("room", ""),
            "ssl": bool(acc.get("ssl", True)),
        }
        # Optional backfill floor: ingest existing mail from this date on
        # (ISO YYYY-MM-DD). Omitted -> the first poll backfills the whole folder.
        since = str(acc.get("since", "")).strip()
        if since:
            entry["since"] = since
        accounts.append(entry)
    return json.dumps(accounts) if accounts else ""


# ── Stages ────────────────────────────────────────────────────────────────

STABLE = "stable"

_STAGE_WARNINGS = {
    "incubating": (
        "{name} is incubating: experimental, it can change or disappear in "
        "any release, and its data may not survive an upgrade. "
        "Not for production."
    ),
    "beta": (
        "{name} is beta: it works, but config and data layout can still "
        "change between releases. Back up before you upgrade. "
        "Not for production."
    ),
    # A deprecated stacklet is finished, just on its way out, so the
    # generic "not finished" wording would be wrong for it.
    "deprecated": (
        "{name} is deprecated: it still works, but it will be removed in "
        "a future release. Do not build on it."
    ),
}

_UNKNOWN_STAGE_WARNING = (
    "{name} is marked '{stage}': it is not a finished stacklet and can "
    "change or disappear in any release. Not for production."
)


def stage_warning(stage: str, name: str) -> str:
    """What to tell someone starting a stacklet at this stage.

    Empty for a stable stacklet, which is the default and the silent
    case. Every other value warns, an unrecognised one included: the
    runtime repeats what the manifest says instead of policing a list
    of allowed words.
    """
    if not stage or stage == STABLE:
        return ""
    template = _STAGE_WARNINGS.get(stage, _UNKNOWN_STAGE_WARNING)
    return template.format(name=name, stage=stage)


# ── The AI's routes ───────────────────────────────────────────────────────

# `[ai] provider` names how the AI runs, one of three routes. The ai
# stacklet's setup form asks it (`stacklets/ai/hooks/on_configure.py`);
# the installer, the setup page and `stack ai switch` write it.
#
#   AI_MANAGED    famstack's oMLX: the stack installs and runs it on this Mac
#   AI_EXTERNAL   your own AI server: an address the stack does not manage
#   AI_OFF        no AI for now: a choice, not a gap. An empty `[ai]` means
#                 no route was chosen yet and keeps the address it always had.
AI_MANAGED, AI_EXTERNAL, AI_OFF = "managed", "external", "none"

# The address your own AI server's form proposes: the oMLX app's own, the
# most common AI server of one's own on a Mac.
OWN_SERVER_ADDRESS = "http://localhost:8000/v1"


def ai_off(config: dict) -> bool:
    """Whether `[ai]` says the stack runs without an AI (`AI_OFF`).

        ai_off({"ai": {"provider": "none"}})    # True
        ai_off({})                              # False: no route chosen yet
    """
    return config.get("ai", {}).get("provider") == AI_OFF


AGENT_DEFAULT_NAME = "Stacky"


def agent_name(config: dict) -> str:
    """The agent's display name, `[agent] name` in stack.toml."""
    name = config.get("agent", {}).get("name")
    return AGENT_DEFAULT_NAME if name is None else str(name)


def agent_handle(config: dict) -> str:
    """The agent's Matrix login, derived from its name: "Stacky" is `stacky-bot`.

    The bot runner provisions the account under this handle and the agent
    logs in with it, so everything that addresses the account derives it here.
    """
    return agent_name(config).strip().lower().replace(" ", "-") + "-bot"


# nanobot answers as the agent from the agent stacklet's own container.
AGENT_RUNTIME_DEFAULT = "nanobot"


def agent_runtime(config: dict) -> str:
    """Who answers as the agent's account, `[agent] runtime` in stack.toml:
    "nanobot", or the id of a stacklet that ships a `bot/agent.py`."""
    runtime = config.get("agent", {}).get("runtime")
    return AGENT_RUNTIME_DEFAULT if runtime is None else str(runtime).strip()


class StackletNotHealthyError(RuntimeError):
    """wait_for_healthy timed out waiting for the declared [health] probe."""

    def __init__(self, stacklet_id: str, timeout: float):
        self.stacklet_id = stacklet_id
        self.timeout = timeout
        super().__init__(
            f"Stacklet '{stacklet_id}' did not become healthy within {timeout:.1f}s"
        )


class Stack:
    """The stack framework.

    Created with explicit paths — no global state, no filesystem walking
    on import. All operations are methods, all state is instance attributes.

    Accepts an optional output object for progress reporting. If not
    provided, output is silently discarded. Pass a CollectorOutput for
    tests or a TerminalOutput for the CLI.
    """

    def __init__(self, root: Path, data: Path, instance_dir: Path | None = None, output=None):
        self.root = Path(root)
        # Instance dir holds config (stack.toml, users.toml) and runtime state
        # (.stack/secrets.toml, setup markers). Defaults to root so one repo
        # can power one instance. Splitting them lets tests and sandboxes
        # share stacklet definitions without cloning the repo.
        self.instance_dir = Path(instance_dir) if instance_dir is not None else self.root
        self.data = Path(data)
        self.secrets = TomlSecretStore(self.instance_dir / ".stack" / "secrets.toml")
        self.output = output or SilentOutput()
        # The stacklets whose setup questions this command has asked already
        # (`configure`), so the first run that follows does not ask them again.
        self._configured: set[str] = set()

    def product_name(self) -> str:
        """Product name from stack.toml [core] name, defaults to 'stack'."""
        return self._cfg("core", "name", "stack")

    def adopt_product_name(self) -> str | None:
        """Record `[core] name` for an instance installed without one.

        The installer wrote `data_dir = "~/<name>-data"` long before it
        wrote `name`, so an installed instance's data dir carries its
        name. Nothing is written without that evidence: no data dir yet,
        a dir not named `<name>-data`, or a name already set. Returns the
        name written, or None.
        """
        if self._cfg("core", "name") or not self.data.is_dir():
            return None
        name = self.data.name.removesuffix("-data")
        if not name or name == self.data.name:
            return None
        self._set_cfg("core", "name", name)
        return name

    # ── Config ────────────────────────────────────────────────────────

    @property
    def config(self) -> dict:
        """Always read stack.toml fresh from disk. No stale cache."""
        return read_stack_toml(self.instance_dir / "stack.toml")

    def _cfg(self, section: str, key: str, default: str = "") -> str:
        """Read a config value from stack.toml."""
        val = self.config.get(section, {}).get(key)
        if val is not None:
            return str(val)
        return default

    def _set_cfg(self, section: str, key: str, value: str | bool):
        """Write a config value to stack.toml: a bool as a TOML boolean,
        anything else as a string.

        Updates the key inside `[section]` or adds it there, creating the
        section if it doesn't exist. Only the one assignment line changes:
        the file is the admin's, so comments, commented-out alternatives
        and same-named keys in other sections stay as they are.

        Writes through `config_file.rewrite`, under the lock every writer
        of stack.toml takes: another process may write at the same time.
        """
        self._set_cfgs(section, {key: value})

    def _set_cfgs(self, section: str, values: dict[str, str | bool]):
        """Write several values of `[section]` in one rewrite of stack.toml,
        each as `_set_cfg` writes one.

            stack._set_cfgs("ai", {"provider": "managed", "openai_key": "7fk2-pq9w-m3xd-h8ra"})

        Values that belong together (a route: its provider, address and
        key) go in one call, because a write stopped between two of them
        (Ctrl-C, a crash) would leave a section that names one server with
        another server's key. Nothing is written when stack.toml is missing.
        """
        from .config_file import rewrite
        toml_path = self.instance_dir / "stack.toml"
        if not toml_path.exists():
            return

        def with_values(text: str) -> str:
            lines = text.splitlines()
            for key, value in values.items():
                lines = _with_value(lines, section, key, value)
            return "\n".join(lines) + "\n"

        rewrite(toml_path, with_values)

    # ── Discovery ─────────────────────────────────────────────────────

    @property
    def extension_dirs(self) -> list[Path]:
        """Every directory searched for stacklets the repo does not ship.

        The repo carries the stacklets a release supports. Anything else
        lives here: a stacklet written for one household, a community
        one, one still being designed. Keeping them out of the repo means
        no ignore rules and no long-lived branch to rebase.

        `[core] extension_dirs` takes a list, searched in the order given
        (a bare string is read as a one-entry list). The default is a
        single directory in the admin's home named after the product,
        `~/<[core] name>-extensions`. It is deliberately outside both the
        repo and the data dir. The repo is replaced on upgrade and would
        take the admin's code with it; the data dir is what running
        services write, not where source belongs.

        Nothing creates it. An instance with no extensions simply has no
        such directory, and discovery skips what is not there.
        """
        configured = self.config.get("core", {}).get("extension_dirs")
        if isinstance(configured, str):
            configured = [configured]
        if not configured:
            return [Path.home() / f"{self.product_name()}-extensions"]
        return [Path(d).expanduser() for d in configured]

    @property
    def mounted_extension_dir(self) -> Path:
        """The extension dir containers see, which is the first one.

        A compose file cannot iterate a list, so exactly one directory is
        bind-mounted into the bot runner. It is also where a new
        extension belongs unless the admin says otherwise.
        """
        return self.extension_dirs[0]

    @property
    def extension_mount_source(self) -> Path:
        """The host path the bot runner bind-mounts at /extensions.

        The mounted extension dir, once it exists. A bind mount needs its
        source to exist, and an instance with no extensions should not
        grow a directory in someone's home it never asked for, so until
        then the mount gets an empty stand-in in the runtime state dir.

        Rendering is pure; core's on_start creates whichever path this
        returns. The switch costs nothing to miss: any `stack up` re-
        renders core's env, so the real directory takes over as soon as
        there is one.
        """
        mounted = self.mounted_extension_dir
        if mounted.is_dir():
            return mounted
        return self.instance_dir / ".stack" / "no-extensions"

    def discover(self) -> list[dict]:
        """Find every stacklet, in the repo and in the extensions dir.

        Walks the filesystem — no registry needed. A directory with a
        stacklet.toml is a stacklet, wherever it sits.

        The repo is searched first, then each extension dir in the order
        configured. The first tree to claim an id keeps it: an extension
        can add a stacklet, never replace one the release ships, and two
        extension dirs resolve the way a PATH does. The loser is reported
        at debug level, because discovery runs on every command and a
        permanent warning would be noise.
        """
        roots = [(self.root / "stacklets", "repo")]
        roots += [(d, "extension") for d in self.extension_dirs]

        result = []
        seen = set()
        for root, source in roots:
            if not root.is_dir():
                continue
            for manifest_path in sorted(root.glob("*/stacklet.toml")):
                entry = self._read_manifest(manifest_path, source)
                if entry is None:
                    continue
                if entry["id"] in seen:
                    self.output.debug(
                        f"Ignoring {source} stacklet {manifest_path.parent}: "
                        f"id '{entry['id']}' is already taken")
                    continue
                seen.add(entry["id"])
                result.append(entry)
        return result

    def _read_manifest(self, manifest_path: Path, source: str) -> dict | None:
        """One stacklet.toml as the dict the rest of the runtime speaks.

        Returns None for a manifest that cannot be read or parsed: a
        broken stacklet drops out of the list instead of breaking every
        command that lists stacklets.
        """
        try:
            with open(manifest_path, "rb") as f:
                raw = tomllib.load(f)
        except (tomllib.TOMLDecodeError, OSError):
            return None

        sid = raw.get("id", manifest_path.parent.name)
        return {
            "id":          sid,
            "name":        raw.get("name", sid),
            "description": raw.get("description", ""),
            "version":     raw.get("version", ""),
            "port":        raw.get("port"),
            # Its name under the domain in domain mode (`_public_url`).
            "subdomain":   raw.get("subdomain", sid),
            "category":    raw.get("category", ""),
            "always_on":   raw.get("always_on", False),
            "stage":       raw.get("stage", STABLE),
            "source":      source,
            "enabled":     self._is_set_up(sid),
            "path":        str(manifest_path.parent),
            "runner_path": self._runner_path(manifest_path.parent, source),
            "manifest":    raw,
        }

    def _runner_path(self, stacklet_dir: Path, source: str) -> str | None:
        """The stacklet's directory as the bot runner sees it, or None.

        Core mounts the repo's `stacklets/` at `/stacklets` and the first
        extension dir at `/extensions` (`stacklets/core/docker-compose.yml`).
        An extension in any later dir is not in the runner at all, so its
        work cannot run there until that dir comes first.
        """
        if source == "repo":
            return f"/stacklets/{stacklet_dir.name}"
        if stacklet_dir.parent.resolve() == self.mounted_extension_dir.expanduser().resolve():
            return f"/extensions/{stacklet_dir.name}"
        return None

    def _find_stacklet(self, stacklet_id: str) -> dict | None:
        """Find a stacklet by ID. Returns the stacklet dict or None."""
        for s in self.discover():
            if s["id"] == stacklet_id:
                return s
        return None

    # ── Env rendering ─────────────────────────────────────────────────

    def _build_template_vars(self) -> dict:
        """Build the full set of template variables from all sources.

        This is the central registry of what's available in {curly braces}
        inside stacklet.toml [env.defaults]. Sources:
          - stack.toml config values
          - AI service URLs (host + docker variants)
          - All secrets (cross-stacklet references like {docs__API_TOKEN})
          - Public URLs for all stacklets (e.g. {photos_url})
          - Admin user from users.toml
        """
        # Without an AI (`AI_OFF`) nothing the stack starts gets an AI,
        # speech or transcription address, so nothing asks a server where
        # nothing answers. What the bots do about it they read from the
        # one flag `{ai_off}`, never from an empty address.
        off = ai_off(self.config)
        ai_openai_url = "" if off else self._cfg("ai", "openai_url", "http://localhost:8000/v1")
        # One rule for the AI's key, which the ai stacklet's own questions
        # to the AI follow too (`stack.ai.server`).
        ai_openai_key = openai_key(self.config.get("ai", {}), self.secrets.get("", "AI_API_KEY"))
        # Where voice messages go, and where not: one rule (stack.ai.voice).
        heard = transcription_server(self.config.get("ai", {}), ai_openai_url, ai_openai_key,
                                     ai_off=off, speech_off=speech_is_off(self.config))

        # What the stack speaks with: the AI server, which on oMLX speaks
        # too, unless [ai] speech_url names a server of its own. The key
        # follows the server, as for transcription (stack.ai.voice).
        ai_speech_url, ai_speech_key = (("", "") if off else speech_server(
            self.config.get("ai", {}), self._cfg("ai", "openai_url"), ai_openai_key))

        template_vars = {
            # Core config
            "data_dir":              str(self.data),
            "extension_mount":       str(self.extension_mount_source),
            "domain":                self._cfg("core", "domain"),
            "language":              self._cfg("core", "language", self._cfg("ai", "language", "en")),
            "timezone":              self._cfg("core", "timezone", "UTC"),
            # Name of the shared bucket inside the memory vault. Personal
            # entities live at <vault>/<slug>/, the shared bucket at
            # <vault>/<shared_bucket>/. Defaults to "family"; deployments
            # override to "office", "household", a surname, etc.
            "shared_bucket":         self._cfg("core", "shared_bucket", "family"),
            # "true" while the stack runs without an AI (`AI_OFF`), else "".
            "ai_off":                "true" if off else "",
            # "true" while nothing speaks: `[ai] speech = false` or no AI
            # (`stack.profile.speech_is_off`), else "". The agent drops the
            # spoken twin of a reminder with it.
            "ai_speech_off":         "true" if off or speech_is_off(self.config) else "",
            # AI service URLs — host-side for CLI, docker-side for containers.
            # An unusable URL reaches containers unchanged, never empty
            # (stack.host_address), so a hand-edited [ai] stops no command
            # and no client falls back to another server. Without an AI
            # every one of them is empty, and so are the upstreams.
            "ai_openai_url":         ai_openai_url,
            "ai_openai_url_docker":  for_containers(ai_openai_url),
            "ai_openai_key":         ai_openai_key,
            "ai_whisper_url":        heard.url,
            "ai_whisper_url_docker": for_containers(heard.url),
            "ai_whisper_key":        heard.key,
            "ai_speech_url":         ai_speech_url,
            "ai_speech_url_docker":  for_containers(ai_speech_url),
            "ai_speech_key":         ai_speech_key,
            # Where the proxy sends `openai.<domain>` and `stt.<domain>`
            # (the ai stacklet's caddy.snippet): the servers above.
            "ai_openai_upstream":    caddy.upstream(ai_openai_url),
            "ai_whisper_upstream":   caddy.upstream(heard.upstream),
            # The voices in force, `[ai.voices]` over the stack's own, as
            # `stack.ai.voice.voices` reads them back in a container.
            "ai_speech_voices_json": json.dumps(voice_table(self.config.get("ai", {}).get("voices"))),
            # The AI address when it is served elsewhere, empty when the
            # local engine serves it. Drives the ai stacklet's `remote`.
            "ai_remote_url":         (ai_openai_url if self._cfg("ai", "provider") == AI_EXTERNAL
                                      else ""),
            # OpenAI's name. Other servers name their speech models and
            # refuse any other; whisper.cpp ignores it.
            "ai_whisper_model":      self._cfg("ai", "whisper_model") or "whisper-1",
            "ai_language":           self._cfg("ai", "language", "en"),
            "ai_default_model":      self._cfg("ai", "default"),
            "ai_default_model_short": self._cfg("ai", "default").rsplit("/", 1)[-1],
            # `[ai.models]`: a model per bot or task, as `stack.ai.models` reads it.
            "ai_models_json":        (json.dumps(self.config["ai"]["models"])
                                      if self.config.get("ai", {}).get("models") else ""),
            "messages_server_name":  self._cfg("messages", "server_name"),
        }

        # All secrets available as template vars — stacklets can reference
        # each other's secrets (e.g. bots needs {docs__API_TOKEN})
        for k, v in self.secrets.all().items():
            template_vars[k] = v

        # Public URLs for all stacklets and their named ports
        for s in self.discover():
            port = s.get("port")
            if port:
                template_vars[f"{s['id']}_url"] = self._public_url(s["id"], port, s["subdomain"])
            for port_name, port_num in s.get("manifest", {}).get("ports", {}).items():
                template_vars[f"{s['id']}_{port_name}_url"] = self._public_url(
                    s["id"], port_num, s["subdomain"])

        # Tech admin — internal service account for all stacklets
        from .users import (
            TECH_ADMIN_USERNAME, TECH_ADMIN_EMAIL,
            family_display_name, get_admin_password, load_users, parent_user_ids, user_ids_with_role,
        )

        # What the household calls itself ("The Simpsons"), for surfaces
        # the family actually reads. Empty on instances installed before
        # stack_owner existed, so anything using it needs a fallback.
        template_vars["family_display_name"] = family_display_name(
            self._cfg("core", "stack_owner", "")
        )

        template_vars["admin_username"] = TECH_ADMIN_USERNAME
        template_vars["admin_email"] = TECH_ADMIN_EMAIL
        template_vars["admin_password"] = get_admin_password(self.secrets) or ""

        # Core's home base for persistent-link emitters (e.g. the archivist's
        # "added to the todo list" reply). See _home_url.
        template_vars["home_url"] = self._home_url()

        # Comma-separated user IDs from users.toml: the admins, and the
        # parents with a chat account (the bot runner joins them to a room
        # for the parents).
        all_users = load_users(self.instance_dir)
        template_vars["admin_user_ids"] = user_ids_with_role(all_users, "admin")
        template_vars["parent_user_ids"] = parent_user_ids(all_users)

        # Every family member's first name, account or not, for the bots
        # that have to recognise people before any filing has named them.
        template_vars["family_names"] = ",".join(
            u["name"] for u in all_users if u.get("name")
        )

        # Mail accounts — stack.toml [mail] rendered into one JSON env var
        # for the mail bot. IMAP passwords come from the secret store
        # (mail__<NAME>_IMAP_PASSWORD), embedded in the JSON the same way
        # other container secrets reach .env; never written to stack.toml.
        mail_cfg = self.config.get("mail", {})
        template_vars["mail_accounts_json"] = _mail_accounts_env(
            mail_cfg,
            lambda name: self.secrets.get("mail", f"{name.upper()}_IMAP_PASSWORD"),
        )
        template_vars["mail_poll_interval"] = str(mail_cfg.get("poll_interval", 120))

        # The agent's identity, one knob: `[agent] name` (default
        # "Stacky") drives its persona, Matrix display name, handle, and home
        # room. An instance renames it (e.g. "Merlin" -> @merlin-bot, #merlin)
        # with one stack.toml line and no code edits.
        handle = agent_handle(self.config)
        template_vars["agent_name"] = agent_name(self.config)
        template_vars["agent_handle"] = handle
        template_vars["agent_room"] = handle.removesuffix("-bot")
        # Who answers as the agent's account: nanobot, in the agent
        # stacklet's own container, or a stacklet whose `bot/agent.py` the
        # bot runner runs instead (`[agent] runtime = "<stacklet id>"`).
        runtime = agent_runtime(self.config)
        template_vars["agent_runtime"] = runtime
        template_vars["agent_module"] = "" if runtime == AGENT_RUNTIME_DEFAULT else f"{runtime}/agent"
        # Drop automated/marketing mail before it reaches the brain (default on).
        template_vars["mail_filter_noise"] = str(
            mail_cfg.get("filter_noise", True)
        ).lower()

        return template_vars

    def _lan_ip(self) -> str:
        """Resolve the host used for port-mode URLs and the `{ip}` template.

        Lookup order:
          1. `[core].host` from stack.toml — explicit override. Useful
             when the auto-detected LAN IP isn't reachable (mobile network,
             VPN, "localhost-only" test setup) or when a custom hostname
             like `my-laptop.local` is preferred.
          2. Socket-based LAN IP auto-detection — opens a UDP socket to
             a public IP to discover which local interface the kernel
             would route through. No packets are sent.
          3. `"localhost"` fallback when the socket call fails (offline).

        Domain mode (`[core].domain` set) doesn't reach here — see
        `_public_url`.
        """
        configured = self._cfg("core", "host")
        if configured:
            return configured

        import socket
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except OSError:
            return "localhost"

    def _public_url(self, stacklet_id: str, port: int, subdomain: str | None = None) -> str:
        """Build the URL a user would click to reach a service.

        In domain mode: http(s)://{subdomain}.{domain}, see `_domain_scheme`
        In port mode: http://{ip}:{port} (LAN-reachable)

        `subdomain` is the manifest's `subdomain`, the stacklet's id unless it names
        another: the memory stacklet serves the family wiki at `wiki`,
        because `memory.<domain>` opens the memory pages on core's home.
        A caller that has the stacklet's entry passes it; without it, the
        manifest is looked up.
        """
        domain = self._cfg("core", "domain")
        if domain:
            if subdomain is None:
                found = self._find_stacklet(stacklet_id)
                subdomain = found["subdomain"] if found else stacklet_id
            return f"{self._domain_scheme()}://{subdomain}.{domain}"
        return f"http://{self._lan_ip()}:{port}"

    def _own_template_vars(self, stacklet_id: str, port: int) -> dict:
        """The template variables whose value depends on the stacklet.

        `{url_host}` is the host of `{url}`: `<subdomain>.<domain>` in domain
        mode, the address `{ip}` names in port mode. It is for a stacklet
        that serves another protocol under the same name, such as SSH.

        `{browser_url}` is the address to open in a browser on this Mac.
        A browser runs a web app that needs WebCrypto, such as Element,
        only in a secure context: HTTPS, or localhost. The LAN address in
        port mode is neither, so it is localhost there; other devices use
        an app and `{url}`.
        """
        from urllib.parse import urlsplit
        url = self._public_url(stacklet_id, port)
        return {"url": url, "url_host": urlsplit(url).hostname or "", "ip": self._lan_ip(),
                "browser_url": self._browser_url(stacklet_id, port)}

    def _remote_pages(self, remote: str, page: str) -> tuple[str, str]:
        """`browser_url` and `url` of a stacklet served at `remote`: that
        server's root with `page`, for a browser on this Mac and for
        another device. A server on this Mac's loopback is reached from
        another device at the Mac's address on the home network.

            self._remote_pages("http://localhost:8000/v1", "/admin")
            # ("http://localhost:8000/admin", "http://192.168.1.20:8000/admin")
        """
        parts = urllib.parse.urlsplit(remote)
        here = f"{parts.scheme}://{parts.netloc}{page}"
        host = parts.hostname or ""
        if host != "localhost" and not host.startswith("127."):
            return here, here
        port = f":{parts.port}" if parts.port else ""
        return here, f"{parts.scheme}://{self._lan_ip()}{port}{page}"

    def _browser_url(self, stacklet_id: str, port: int, subdomain: str | None = None) -> str:
        """`{browser_url}`: the public URL in domain mode, localhost in port mode."""
        if self._cfg("core", "domain"):
            return self._public_url(stacklet_id, port, subdomain)
        return f"http://localhost:{port}"

    def _domain_scheme(self) -> str:
        """https once the proxy serves certificates, http until then.

        The proxy has certificates when `[core] dns_provider` is set. Set
        `[core] https = true` instead when some other reverse proxy in
        front of the stack terminates TLS. `_cfg` returns the TOML boolean
        as the string "True" or "False", and "False" is truthy, so the
        value is compared rather than tested.
        """
        if self._cfg("core", "dns_provider") or self._cfg("core", "https").lower() == "true":
            return "https"
        return "http"

    def _home_url(self) -> str:
        """Browser-facing base of core's home — where `/go` links live.

        Unlike `_public_url`, home has no per-stacklet subdomain: the `/go/*`
        links (and the future dashboard) sit at the bare domain, and Caddy
        routes `{domain}/go/*` to the tools server (see core/caddy.snippet).
        In port mode there's no Caddy, so home is the tools server's own
        published port — the `42000:8000` mapping in core/docker-compose.yml,
        hit directly on the LAN. Emitters join `{home_url}/go/...` to build a
        link that survives renames and a hosting-mode switch, since it
        re-resolves at click time.
        """
        domain = self._cfg("core", "domain")
        if domain:
            return f"{self._domain_scheme()}://{domain}"
        return f"http://{self._lan_ip()}:42000"

    def env(self, stacklet_id: str) -> dict:
        """Render the complete environment for a stacklet.

        This is the core config pipeline — values from stack.toml, secrets,
        users.toml, and other stacklets flow through template rendering into
        a flat dict that becomes the .env file for docker compose.

        Also generates any declared secrets ([env].generate) if they don't
        exist yet. This is intentional: env rendering is the natural trigger
        for secret generation because it's called on every 'stack up' and
        the secrets need to exist before the container starts.
        """
        stacklets = {s["id"]: s for s in self.discover()}
        if stacklet_id not in stacklets:
            raise ValueError(f"Stacklet '{stacklet_id}' not found")

        s = stacklets[stacklet_id]
        manifest = s.get("manifest", {})
        env_defaults = manifest.get("env", {}).get("defaults", {})

        # Generate declared secrets before rendering — templates may
        # reference them (e.g. DB_PASSWORD = "{with_secrets__DB_PASSWORD}")
        for key in manifest.get("env", {}).get("generate", []):
            self.secrets.ensure(stacklet_id, key)

        template_vars = self._build_template_vars()
        template_vars["stacklet_id"] = stacklet_id
        template_vars.update(self._own_template_vars(stacklet_id, s.get("port", 0)))
        template_vars.update(self._oidc_template_vars(s))

        # Render templates — warn on missing vars (typos cause silent failures)
        import re
        rendered = {}
        for k, v in env_defaults.items():
            if not isinstance(v, str):
                continue
            # Find all {var} references in the template
            refs = re.findall(r'\{(\w+)\}', v)
            missing = [r for r in refs if r not in template_vars]
            if missing:
                self.output.debug(f"{stacklet_id}: unresolved template var(s) in {k}: {{{', '.join(missing)}}}")
            safe_vars = collections.defaultdict(str, template_vars)
            rendered[k] = v.format_map(safe_vars)

        # Generated secrets also go into the env — docker compose needs them
        # as env vars (e.g. ${DB_PASSWORD} in volume paths, healthchecks)
        for key in manifest.get("env", {}).get("generate", []):
            val = self.secrets.get(stacklet_id, key)
            if val:
                rendered[key] = val

        # Watchtower auto-update label — derived from upstream.channel
        channel = manifest.get("upstream", {}).get("channel", "patch")
        rendered["WATCHTOWER_ENABLE"] = "true" if channel == "patch" else "false"

        # Stamped onto every container as the `stack.commit` label, so what a
        # container was started from can be compared with the code on
        # disk. Containers keep their labels from creation time, which is
        # what makes the comparison mean anything.
        rendered["STACK_COMMIT"] = self._git_commit()

        # Port bind IP — 0.0.0.0 in port mode (LAN-reachable),
        # 127.0.0.1 in domain mode (only Caddy reaches containers)
        rendered["PORT_BIND_IP"] = "127.0.0.1" if self._cfg("core", "domain") else "0.0.0.0"

        # A stacklet's env.py derives variables that a template cannot,
        # such as several service settings from one stack.toml list.
        env_module = Path(s["path"]) / "env.py"
        if env_module.exists():
            from .stacklet_code import render_env
            rendered = render_env(Path(s["path"]), env_module, self.config, rendered)

        return rendered

    # ── Single sign-on (OpenID Connect) ───────────────────────────────
    #
    # A client stacklet declares `[oidc]`; a provider stacklet declares
    # `[oidc_provider]`. Neither names the other. The provider's hooks
    # read `oidc_clients()`, register each client with the identity
    # service and hand the credentials to `store_oidc_client()`. The
    # client reads them as `{oidc_issuer}`, `{oidc_client_id}` and
    # `{oidc_client_secret}`.
    #
    # Credentials are stored in the provider's secret namespace, so
    # `stack destroy <provider>` deletes them and every client falls back
    # to its own login on its next `stack up`.

    def oidc_provider(self) -> dict | None:
        """The stacklet that declares `[oidc_provider]`, first found wins."""
        for s in self.discover():
            if "oidc_provider" in s.get("manifest", {}):
                return s
        return None

    def oidc_clients(self) -> list[dict]:
        """Every stacklet with an `[oidc]` table, as a provider needs it.

        `callbacks` are rendered against the client's own template vars,
        so `{url}` is the client's public URL. `client_id` and
        `client_secret` are what is stored now, None before the first
        registration.
        """
        provider = self.oidc_provider()
        template_vars = self._build_template_vars()
        clients = []
        for s in self.discover():
            oidc = s.get("manifest", {}).get("oidc")
            if oidc is None:
                continue
            own = collections.defaultdict(str, template_vars)
            own.update(self._own_template_vars(s["id"], s.get("port", 0)))
            client_id, client_secret = self._oidc_credentials(provider, s["id"])
            clients.append({
                "stacklet":      s["id"],
                "name":          oidc.get("name") or s["name"],
                "callbacks":     [c.format_map(own) for c in oidc.get("callbacks", [])],
                "client_id":     client_id,
                "client_secret": client_secret,
            })
        return clients

    def store_oidc_client(self, stacklet_id: str, client_id: str,
                          client_secret: str) -> None:
        """Store the credentials the provider issued for a client stacklet."""
        provider = self.oidc_provider()
        if provider is None:
            raise ValueError("No stacklet declares [oidc_provider]")
        id_key, secret_key = _oidc_secret_names(stacklet_id)
        self.secrets.set(provider["id"], id_key, client_id)
        self.secrets.set(provider["id"], secret_key, client_secret)

    def _oidc_credentials(self, provider: dict | None,
                          stacklet_id: str) -> tuple[str | None, str | None]:
        if provider is None:
            return None, None
        id_key, secret_key = _oidc_secret_names(stacklet_id)
        return (self.secrets.get(provider["id"], id_key),
                self.secrets.get(provider["id"], secret_key))

    def _oidc_template_vars(self, stacklet: dict) -> dict:
        """`{oidc_*}` for one stacklet: all three set, or all three empty.

        A client without both credentials gets nothing, so a compose file
        can switch the login on by testing one variable.
        """
        empty = {"oidc_issuer": "", "oidc_client_id": "", "oidc_client_secret": ""}
        if "oidc" not in stacklet.get("manifest", {}):
            return empty
        provider = self.oidc_provider()
        client_id, client_secret = self._oidc_credentials(provider, stacklet["id"])
        if provider is None or not (client_id and client_secret):
            return empty
        return {
            "oidc_issuer":        self._public_url(provider["id"], provider.get("port", 0)),
            "oidc_client_id":     client_id,
            "oidc_client_secret": client_secret,
        }

    # ── List ──────────────────────────────────────────────────────────

    def list(self) -> dict:
        """Return all stacklets with their current state.

        Six states:
          online    — set up and all health checks pass
          starting  — containers coming up, not yet healthy
          degraded  — set up but some health checks fail (with hints)
          stopped   — set up, no containers running (without containers: down)
          failing   — containers in a crash/restart loop
          available — never set up
        """
        from .docker import check_health

        stacklets = self.discover()
        # Single Docker query, plus the stacklets without containers that
        # are up: maps stacklet ID to state string
        states = self.states()
        template_vars = self._build_template_vars()

        for s in stacklets:
            sid = s["id"]
            state = states.get(sid, "")
            is_set_up = self._is_set_up(sid)
            s["enabled"] = is_set_up
            s["failing"] = state == "failing"
            s["starting"] = state == "starting"
            s["online"] = state == "running"
            s["degraded"] = False
            s["health_issues"] = []
            # Its first `up` asks the admin questions, so it needs a
            # terminal: a screen offers the command for it instead of a
            # button, since it cannot read the hooks itself. Its forms say
            # whether anything is left (`stack.configure.asks`); messages
            # has nothing left once `stack family set` named the chat
            # server. Only for what is not set up: `on_configure` runs on
            # a first `up` only. The hook's context has no env, because
            # rendering it generates the stacklet's secrets and listing
            # writes nothing; its questions read `ctx.cfg`.
            how = NOTHING if is_set_up else asking(Path(s["path"]), build_hook_ctx(sid, stack=self))
            s["asks_on_first_up"] = how != NOTHING
            # Whether those questions are forms a screen can show and answer
            # (`stack configure --json`), rather than the terminal's alone.
            s["asks_in_forms"] = how == FORMS
            # What it needs set up first. `stack up` starts what asks
            # nothing first (`starts_first`) and refuses it until the rest
            # is set up (`waits_for`), which a screen names instead of Add.
            s["requires"] = list(s.get("manifest", {}).get("requires", []))
            s["waits_for"] = [] if is_set_up else self.waits_for(sid)
            # Whether screens show it at all (`dashboard = false` in the
            # manifest): a stacklet another one sets up by itself, such as
            # Code for the memory, is listed here and nowhere on a page.
            s["dashboard"] = s.get("manifest", {}).get("dashboard", True) is not False
            # The address a person opens from another device; a browser on
            # this Mac opens it at `browser_url`. One whose web app needs a
            # secure context opens nowhere else over plain HTTP.
            # `open_path` names the page to open below that address, for a
            # service with nothing at its root (oMLX's admin page).
            if s.get("port"):
                page = s.get("manifest", {}).get("open_path", "")
                s["url"] = self._public_url(sid, s["port"], s["subdomain"]) + page
                s["browser_url"] = self._browser_url(sid, s["port"], s["subdomain"]) + page
            s["secure_context"] = bool(s.get("manifest", {}).get("secure_context"))
            # Its setup needs a person at this Mac (macOS asks for permission
            # along the way): screens offer its terminal command, never Add.
            s["attended_setup"] = bool(s.get("manifest", {}).get("attended_setup"))
            # It prepares before its start (`on_prepare`: a Homebrew install,
            # a model download), which on a first start can take half an
            # hour: a screen follows it as a run, a one-line answer cannot.
            s["prepares"] = HookResolver(Path(s["path"])).resolve("on_prepare") is not None
            # Without an AI for now (`AI_OFF`) the AI's row says so, and a
            # stacklet whose manifest says `needs_ai` waits for it: screens
            # name the AI instead of offering a start with nothing to ask.
            if ai_off(self.config):
                s["ai_off"] = bool(s.get("manifest", {}).get("is_the_ai"))
                s["waits_for_ai"] = bool(s.get("manifest", {}).get("needs_ai")) and not is_set_up
                # Runs, but parts of it wait for the AI (`ai_waits`).
                s["ai_waits"] = bool(s.get("manifest", {}).get("ai_waits"))
            # And one for each named port: the chat's server, which a
            # phone's app connects to, is not the chat's web page.
            if ports := s.get("manifest", {}).get("ports"):
                s["urls"] = {name: self._public_url(sid, num, s["subdomain"]) for name, num in ports.items()}

            # A stacklet whose manifest renders a `remote` address is
            # served by another machine. Its row reports that server,
            # whether or not anything of it runs here. Only the checks
            # marked `remote` apply, unless its containers run here as
            # well: then the rest probe what they serve on this Mac.
            remote = self._render_template(
                s.get("manifest", {}).get("remote", ""), template_vars)
            served_elsewhere = bool(remote) and not remote.startswith("{")
            # A first start that failed (a preparation that found too little
            # disk) leaves the stacklet not set up: its last run says why,
            # for a screen that keeps no job of it (`follow.failed`). Only
            # while the stacklet is to run on this Mac: after a switch to
            # another machine or to none, its row shows that route.
            if not s["enabled"] and not served_elsewhere and not s.get("ai_off"):
                s["failed_run"] = follow.failed(self.instance_dir, s["id"])
            if served_elsewhere:
                s["remote"] = remote
                if s.get("port"):
                    # Its page is that server's, at the same `open_path`: the
                    # stack's own port serves nothing of it then.
                    s["browser_url"], s["url"] = self._remote_pages(
                        remote, s.get("manifest", {}).get("open_path", ""))
                runs_here = is_set_up and s["online"]
                checks = [c for c in self._resolve_health_checks(
                    s.get("manifest", {}), template_vars)
                    if runs_here or c.get("remote")]
            elif not is_set_up or not s["online"]:
                # Only check health for fully running stacklets — stopped or
                # starting services will obviously fail their health checks
                continue
            else:
                checks = self._resolve_health_checks(
                    s.get("manifest", {}), template_vars)

            for check in checks:
                if not check.get("url"):
                    continue
                if not check_health(check["url"], headers=check.get("headers", {})):
                    s["degraded"] = True
                    s["health_issues"].append(check.get("hint") or f"{check['url']} not reachable")
            # A server that lists its models can still refuse every
            # answer, which the model list does not show: the AI's kept
            # answer to its one question (`stack ai check`, the AI's run)
            # says so, while it holds for the current `[ai]`.
            if (s.get("manifest", {}).get("is_the_ai") and not s["degraded"]
                    and not s.get("ai_off")):
                from .ai.kept_answer import refused
                if why := refused(self.instance_dir, self.config.get("ai", {})):
                    s["degraded"] = True
                    s["health_issues"].append(why)

        self._mark_stale(stacklets)

        online = [s for s in stacklets if s["online"] and not s["degraded"]]
        set_up = [s for s in stacklets if s["enabled"]]

        return {
            "stacklets": stacklets,
            "total": len(stacklets),
            "enabled": len(set_up),
            "online": len(online),
            "stale": sorted(s["id"] for s in stacklets if s.get("stale")),
            # Core is stale too when only its host API runs older code;
            # this says which of the two a report should name.
            "host_api_stale": any(s.get("host_api_stale") for s in stacklets),
            # Every entry carries its own `source` and `path`; these are
            # the directories the extension ones were loaded from, for a
            # caller that wants to name them without deriving them.
            "extension_dirs": [str(d) for d in self.extension_dirs],
        }

    def _mark_stale(self, stacklets: list[dict]) -> None:
        """Flag the running stacklets whose code the checkout has moved past.

        The comparison is between the commit a stacklet was started from
        (its containers' label, or the stamp of one without containers) and
        the commits since, using the same rule a release uses to decide
        what it staled. A container with no stamp, or a checkout that is
        not a git tree, simply answers nothing.
        """
        from .updater import Checkout, stale_stacklets

        for s in stacklets:
            s["stale"] = False

        running = {s["id"] for s in stacklets if s["online"] or s["starting"]}
        if not running:
            return

        checkout = Checkout(self.root)
        if not checkout.is_git():
            return

        seen: dict[str, list[str]] = {}

        def changes_since(commit: str) -> list[str]:
            """One git call per distinct commit, not per stacklet."""
            if commit not in seen:
                seen[commit] = checkout.changed_paths(commit, "HEAD")
            return seen[commit]

        stale = set(stale_stacklets(self.started_commits(), running, changes_since))
        host_api_stale = "core" in running and self.host_api_stale(changes_since)
        for s in stacklets:
            s["host_api_stale"] = s["id"] == "core" and host_api_stale
            s["stale"] = s["id"] in stale or s["host_api_stale"]

    def host_api_stale(self, changes_since=None) -> bool:
        """Whether the running host API started from code the checkout has
        moved past.

        Core's process on the Mac (`stacklets/core/famstack-api.py`) notes
        the commit it started from (`stack.host_api`). It is old by the
        rule for core's containers: commits since then changed core or
        `lib/`. False when the host API left no stamp, or the checkout is
        not a git tree: an unknown answer is not a finding. Says nothing
        about whether the host API runs; the caller knows that.

        `changes_since` maps a commit to the paths changed since, for a
        caller that already asks git; by default this asks git itself.

            stck.host_api_stale()   # True after an update changed lib/
        """
        from . import host_api
        from .updater import Checkout, stale_stacklets

        commit = host_api.started_commit(self.instance_dir)
        if not commit:
            return False
        if changes_since is None:
            checkout = Checkout(self.root)
            if not checkout.is_git():
                return False
            def changes_since(since: str) -> list[str]:
                return checkout.changed_paths(since, "HEAD")
        return bool(stale_stacklets({"core": commit}, {"core"}, changes_since))

    def status(self) -> dict:
        """Full system status: version, runtime, host, stacklets."""
        from .cli import VERSION
        from .updater import Checkout, running_version

        checkout = Checkout(self.root)
        info = {
            "name": self.product_name(),
            # What is running, not the constant in the source: the tag,
            # plus how far past it this checkout sits.
            "version": running_version(
                checkout.describe() if checkout.is_git() else "", VERSION),
            "release": VERSION,
            "commit": self._git_commit(),
            "python": platform.python_version(),
            "os": platform.system(),
            "arch": platform.machine(),
            "runtime": self._docker_runtime(),
            "docker_version": self._docker_version(),
            "host": self._host_stats(),
            "data_dir": str(self.data),
            # Where the other devices of the house open the stack: the
            # domain, or this Mac's LAN address with the home port.
            "home_url": self._home_url(),
            "config": {
                "domain": self._cfg("core", "domain", ""),
                "timezone": self._cfg("core", "timezone", ""),
            },
        }
        info.update(self.list())
        return info

    def _git_commit(self) -> str:
        try:
            r = subprocess.run(
                ["git", "-C", str(self.root), "rev-parse", "--short", "HEAD"],
                capture_output=True, text=True, timeout=5,
            )
            return r.stdout.strip() if r.returncode == 0 else "unknown"
        except Exception:
            return "unknown"

    def _docker_runtime(self) -> str:
        from . import docker
        return docker.active_context() or "default"

    def _docker_version(self) -> str:
        from . import docker
        try:
            r = docker._docker(
                "version", "--format", "{{.Server.Version}}",
                capture_output=True, text=True, timeout=5,
            )
            return r.stdout.strip() if r.returncode == 0 else "unknown"
        except Exception:
            return "unknown"

    def _host_stats(self) -> dict:
        stats = {}
        try:
            # Total memory (macOS)
            r = subprocess.run(
                ["sysctl", "-n", "hw.memsize"],
                capture_output=True, text=True, timeout=5,
            )
            if r.returncode == 0:
                total = int(r.stdout.strip())
                stats["memory_total_gb"] = round(total / (1024 ** 3))
            # Used memory (macOS vm_stat)
            r = subprocess.run(
                ["vm_stat"], capture_output=True, text=True, timeout=5,
            )
            if r.returncode == 0:
                pages = {}
                for line in r.stdout.splitlines():
                    if ":" in line:
                        key, val = line.split(":", 1)
                        val = val.strip().rstrip(".")
                        if val.isdigit():
                            pages[key.strip()] = int(val)
                page_size = 16384  # Apple Silicon
                active = pages.get("Pages active", 0)
                wired = pages.get("Pages wired down", 0)
                compressed = pages.get("Pages occupied by compressor", 0)
                used_bytes = (active + wired + compressed) * page_size
                stats["memory_used_gb"] = round(used_bytes / (1024 ** 3), 1)
        except Exception:
            pass
        try:
            # Disk usage for data dir
            usage = shutil.disk_usage(self.data if self.data.exists() else self.root)
            stats["disk_total_gb"] = round(usage.total / (1024 ** 3))
            stats["disk_free_gb"] = round(usage.free / (1024 ** 3))
            stats["disk_used_pct"] = round((usage.used / usage.total) * 100)
        except Exception:
            pass
        return stats

    def _resolve_health_checks(self, manifest, template_vars):
        """Parse health config into list of check dicts.

        Each dict has: url, name, hint, headers.

        Supports three formats:
          [health]
          url = "..."                          # single, no hint

          [health]
          urls = ["...", "..."]                # multiple, no hints

          [[health.checks]]                   # multiple with hints + headers
          url = "..."
          name = "..."
          hint = "..."
          skip_when_env = "STACK_AI_NO_VOICE"  # drop when that var is "1"
          skip_when_off = "speech"             # drop when [<id>] speech = false
          skip_when_set = "whisper_model"      # drop when [<id>] whisper_model is set
          remote = true                        # also runs when served remotely
          [health.checks.headers]
          Authorization = "Bearer {api_key}"

        `skip_when_env` exists because a stacklet can be told to start only
        part of itself, and a check for the part that was deliberately left
        out is not a failure, it is a question nobody asked. Waiting on it
        costs the full per-check timeout and then reports a container that
        was never meant to be running as broken. The manifest names the
        condition; the framework only reads it. `skip_when_off` is the
        same for a part turned off in `stack.toml`: it names a key of the
        stacklet's own section, and only the boolean `false` drops the
        check, so a missing key keeps it. `skip_when_set` drops the check
        while such a key holds a value: the part is served elsewhere.
        """
        health = manifest.get("health", {})
        checks_list = health.get("checks", [])

        if checks_list:
            result = []
            for c in checks_list:
                skip_env = c.get("skip_when_env", "")
                if skip_env and os.environ.get(skip_env) == "1":
                    continue
                if self._turned_off(manifest.get("id", ""), c.get("skip_when_off", "")):
                    continue
                if self._set(manifest.get("id", ""), c.get("skip_when_set", "")):
                    continue
                url_tpl = c.get("url", "")
                name = c.get("name", "")
                hint = self._render_template(c.get("hint", ""), template_vars)
                raw_headers = c.get("headers", {})
                url = self._render_template(url_tpl, template_vars)
                headers = {
                    k: self._render_template(v, template_vars)
                    for k, v in raw_headers.items()
                }
                # Drop headers with unresolved templates
                headers = {k: v for k, v in headers.items()
                           if v and not v.startswith("Bearer {")}
                remote = bool(c.get("remote"))
                if url and not url.startswith("{"):
                    result.append({"url": url, "name": name, "hint": hint,
                                   "headers": headers, "remote": remote})
                elif hint:
                    result.append({"url": "", "name": name, "hint": hint,
                                   "headers": {}, "remote": remote})
            return result

        # Fallback: urls[] or url
        urls = health.get("urls", [])
        if not urls and health.get("url"):
            urls = [health["url"]]

        timeout = health.get("timeout")
        return [
            {"url": self._render_template(u, template_vars), "name": "", "hint": "", "headers": {},
             **({"timeout": timeout} if timeout else {})}
            for u in urls
            if self._render_template(u, template_vars)
            and not self._render_template(u, template_vars).startswith("{")
        ]

    def _turned_off(self, stacklet_id: str, key: str) -> bool:
        """Whether `[<stacklet_id>] <key>` is the boolean `false` in
        stack.toml. No key named, or a missing one, is not off."""
        if not key or not stacklet_id:
            return False
        return self.config.get(stacklet_id, {}).get(key, True) is False

    def _set(self, stacklet_id: str, key: str) -> bool:
        """Whether `[<stacklet_id>] <key>` holds a value in stack.toml.
        No key named, a missing key or an empty value is not set."""
        if not key or not stacklet_id:
            return False
        return bool(self.config.get(stacklet_id, {}).get(key))

    def _render_template(self, template: str, template_vars: dict) -> str:
        try:
            return template.format_map(
                collections.defaultdict(str, template_vars))
        except Exception:
            return template

    # ── Reverse proxy (domain mode) ───────────────────────────────────

    def serving_ids(self) -> set[str]:
        """Stacklets that are up, crash-looping ones included.

        This is what the proxy routes to. A stacklet with one container
        restarting usually has others still serving, so it keeps its routes.
        """
        return {sid for sid, state in self.states().items()
                if state in ("running", "starting", "failing")}

    def write_caddyfile(self, starting: str = "", stopping: str = "") -> Path | None:
        """Write the proxy's Caddyfile from the snippets of the stacklets up.

        `starting` and `stopping` name a stacklet that is changing state as
        this runs, so its routes follow where it is going rather than where
        its containers are right now. The file is written before a starting
        stacklet's containers exist: the proxy's own container reads it the
        moment it starts.

        Returns the path written, or None when there is nothing to write:
        port mode has no proxy, and with the proxy not up there is nobody to
        read it. An unsupported `[core] dns_provider` also writes nothing:
        the proxy keeps the config it has, which still works, and the
        warning names the value. Infra's on_start refuses it outright.
        """
        if not self._cfg("core", "domain"):
            return None
        up = (self.serving_ids() | {starting}) - {stopping, ""}
        if caddy.STACKLET not in up:
            return None

        # A snippet may name template variables (the ai routes follow
        # `[ai]`). One that cannot be filled is left out, because Caddy
        # refuses the whole file for one bad site. One whose setting is
        # not made (no `[ai] openai_url`) has nothing to route to, which
        # is no fault and gets no warning.
        variables = self._build_template_vars()
        snippets = []
        for s in self.discover():
            snippet = Path(s["path"]) / "caddy.snippet"
            if s["id"] in up and snippet.is_file():
                try:
                    snippets.append((s["id"], caddy.fill(snippet.read_text(), variables)))
                except caddy.NotSet:
                    continue
                except caddy.UnfillableSnippet as e:
                    self.output.warn(f"{s['id']} is not served by name: {e}")

        # Sites for services that are not stacklets. Only one proxy can own
        # ports 80 and 443, so they go in this Caddyfile too. The file is
        # the admin's, read and never written.
        path = self.data / caddy.STACKLET / "Caddyfile"
        local = path.with_name(caddy.LOCAL_FILE)
        if local.is_file():
            try:
                snippets.append((caddy.LOCAL_FILE, local.read_text()))
            except (OSError, UnicodeDecodeError) as e:
                # The admin's file, perhaps saved in another encoding. The
                # proxy keeps the config it has rather than lose these sites.
                self.output.warn(f"Caddyfile not updated: {local} cannot be read ({e})")
                return None

        try:
            caddyfile = caddy.assemble(snippets, self._cfg("core", "dns_provider"))
        except ValueError as e:
            self.output.warn(f"Caddyfile not updated: {e}")
            return None

        path.parent.mkdir(parents=True, exist_ok=True)
        # Written in place. The file is bind-mounted into the proxy
        # container, and a single-file bind mount follows the inode, so a
        # file replaced by rename would leave Caddy reading the old one.
        path.write_text(caddyfile)
        return path

    def reload_proxy(self) -> None:
        """Write the Caddyfile from the settings as they are now, and have
        the running proxy load it.

        For a command that changed a setting a snippet reads (`stack ai
        switch`). Port mode has no proxy, and a proxy that is not up reads
        the file when it starts: nothing is written then. Never raises: a
        file that cannot be read or written, or a docker that does not
        answer, is a warning, because the caller has written its setting
        already and still has work to finish.
        """
        try:
            if self.write_caddyfile():
                self.load_caddyfile()
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            # Called after the setting is written: the setting stays, the
            # proxy keeps its routes, and the command goes on.
            self.output.warn(f"Caddy kept its previous routes: {e}")

    def load_caddyfile(self) -> None:
        """Have the running proxy load the Caddyfile written last.

        Nothing in port mode or with the proxy down. A rejected reload
        leaves Caddy serving its previous config, so the step that asked
        for it still succeeded; the admin is told the routes did not
        change. A `docker exec` that times out or cannot run is told the
        same way, never raised.
        """
        if not self._cfg("core", "domain"):
            return
        if caddy.STACKLET not in self.serving_ids():
            return
        from . import docker
        try:
            code, err = docker.exec_in(caddy.CONTAINER, *caddy.RELOAD_COMMAND)
        except (subprocess.SubprocessError, OSError) as e:
            # A `docker exec` that timed out, or no docker command at all.
            code, err = 1, str(e) or type(e).__name__
        if code != 0:
            reason = err.strip().splitlines()[-1] if err.strip() else f"exit {code}"
            self.output.warn(f"Caddy kept its previous routes: {reason}")

    # ── Secrets (delegated to SecretStore) ────────────────────────────

    def secret(self, stacklet_id: str, name: str) -> str | None:
        return self.secrets.get(stacklet_id, name)

    def set_secret(self, stacklet_id: str, name: str, value: str) -> None:
        self.secrets.set(stacklet_id, name, value)

    def ensure_secret(self, stacklet_id: str, name: str) -> str:
        return self.secrets.ensure(stacklet_id, name)

    def clear_secrets(self, stacklet_id: str) -> None:
        self.secrets.clear(stacklet_id)

    # ── Lifecycle ─────────────────────────────────────────────────────

    def _setup_done_marker(self, stacklet_id: str) -> Path:
        """Path to the marker that gates once-only hooks."""
        return self.instance_dir / ".stack" / f"{stacklet_id}.setup-done"

    def _is_first_run(self, stacklet_id: str) -> bool:
        return not self._setup_done_marker(stacklet_id).exists()

    def _is_set_up(self, stacklet_id: str) -> bool:
        """A stacklet is 'set up' if its setup-done marker exists.
        Used for dependency checking."""
        return self._setup_done_marker(stacklet_id).exists()

    # ── Requirements: started first, or waited for ────────────────────
    # A stacklet's `requires` names what must be set up before it. One
    # that is not set up yet is started first by the `stack up` that needs
    # it (`stack.cli.CLI`), in the same run, when nobody has to answer:
    # its first start asks no questions (`stack.configure.asking`) and
    # needs no person at the Mac (`attended_setup`). The memory sets up
    # Code that way. Any other is refused until someone sets it up, because
    # a run started from a screen could not answer it.

    def starts_first(self, stacklet_id: str) -> list[str]:
        """The requirements of `stacklet_id` that are not set up and that
        its `stack up` starts first, in `requires` order. Empty when every
        requirement is set up.

            stck.starts_first("memory")   # ["code"] before Code is set up
        """
        return [dep for dep in self._unset_requirements(stacklet_id)
                if self._starts_unattended(dep)]

    def waits_for(self, stacklet_id: str) -> list[str]:
        """The requirements of `stacklet_id` that `stack up` refuses it
        for: not set up, and asking questions or needing the Mac. A screen
        names them instead of offering the stacklet.

            stck.waits_for("agent")       # ["messages"] before the chat runs
        """
        return [dep for dep in self._unset_requirements(stacklet_id)
                if not self._starts_unattended(dep)]

    def _unset_requirements(self, stacklet_id: str) -> list[str]:
        s = self._find_stacklet(stacklet_id) or {}
        return [dep for dep in s.get("manifest", {}).get("requires", [])
                if not self._is_set_up(dep)]

    def _starts_unattended(self, stacklet_id: str) -> bool:
        """Whether a first `stack up` of `stacklet_id` runs through with
        nobody to answer. Reads its hooks only, writes nothing."""
        s = self._find_stacklet(stacklet_id)
        if not s or s.get("manifest", {}).get("attended_setup"):
            return False
        return asking(Path(s["path"]), build_hook_ctx(stacklet_id, stack=self)) == NOTHING

    def _up_stamp(self, stacklet_id: str) -> Path:
        """The stamp of a stacklet without containers while it is up.

        It holds what Docker knows of a container: that it runs, and the
        commit it was started from (the `stack.commit` label). Only a
        stacklet without a compose file gets one. `stack up` writes it once
        `on_start` has started the stacklet's services; `stack down` and
        `stack destroy` remove it.
        """
        return self.instance_dir / ".stack" / f"{stacklet_id}.up"

    def _up_stamps(self) -> dict[str, str]:
        """The stacklets without containers that are up, by id, each with
        the commit it was started from, or "" where that is not known."""
        stamps = {}
        for stamp in (self.instance_dir / ".stack").glob("*.up"):
            commit = stamp.read_text().strip()
            stamps[stamp.stem] = "" if commit == "unknown" else commit
        return stamps

    # ── State queries: installed / running / healthy ─────────────────
    #
    # Three distinct states, one word each. They used to be conflated
    # behind `stacklet["enabled"]`, which broke any caller that meant
    # "reachable" (the proxy held by coincidence). Now:
    #
    #   is_installed  — first-run setup completed (setup-done marker)
    #   is_running    — any container under stack-{id}-* is running; for a
    #                   stacklet without containers, it is up (its stamp)
    #   is_healthy    — the declared [health] probe currently responds
    #
    # CLI plugins almost always want is_healthy.

    def states(self) -> dict[str, str]:
        """The state of every stacklet that has one, by id, in the words of
        `docker.project_states`.

        Docker answers for a stacklet with containers. One without is
        "running" from `stack up` to `stack down`; whether it serves is
        for its health checks to say, as it is for containers.
        """
        from . import docker
        states = docker.project_states()
        states.update(dict.fromkeys(self._up_stamps(), "running"))
        return states

    def running_ids(self) -> set[str]:
        """The stacklets that run: containers running or starting, or up
        without containers."""
        from . import docker
        return docker.running_project_ids() | set(self._up_stamps())

    def started_commits(self) -> dict[str, str]:
        """The commit each running stacklet was started from, by id.

        A stacklet whose start left no commit (a container without the
        label, a checkout that is not a git tree) is left out: an unknown
        answer is not a finding.
        """
        from . import docker
        commits = docker.container_commits()
        commits.update({sid: c for sid, c in self._up_stamps().items() if c})
        return commits

    def is_installed(self, stacklet_id: str) -> bool:
        """True once on_install + on_install_success have both succeeded."""
        return self._is_set_up(stacklet_id)

    def is_running(self, stacklet_id: str) -> bool:
        """True if any container belonging to the stacklet is running, or
        a stacklet without containers is up. Does not imply the service is
        serving requests; see is_healthy."""
        return stacklet_id in self.running_ids()

    def is_healthy(self, stacklet_id: str) -> bool:
        """True if the stacklet's declared [health] probe responds.

        For stacklets with no [health] block, trivially healthy when
        running. Uses the same probe config the framework runs at
        `stack up` time — no duplicate health knobs per plugin.
        """
        s = self._find_stacklet(stacklet_id)
        if not s:
            return False
        manifest = s.get("manifest", {})
        template_vars = self._build_template_vars()
        checks = self._resolve_health_checks(manifest, template_vars)
        if not checks:
            return self.is_running(stacklet_id)

        # An "auth" response (401/403) counts as healthy: the HTTP layer
        # is up, just gating credentials. Matches wait_for_health's
        # bootstrap semantics — is_healthy is liveness, not authorization.
        from .docker import probe_health
        for check in checks:
            url = check.get("url")
            if not url:
                continue
            if probe_health(url, headers=check.get("headers", {})) not in ("ready", "auth"):
                return False
        return True

    def wait_for_healthy(self, stacklet_id: str,
                         timeout: float = 60.0,
                         interval: float = 0.5) -> None:
        """Poll is_healthy until the stacklet responds or timeout expires.

        Raises StackletNotHealthyError on timeout, naming the stacklet
        and elapsed time — callers get an actionable message instead
        of a bare False/None.
        """
        import time as _time
        deadline = _time.monotonic() + timeout
        while _time.monotonic() < deadline:
            if self.is_healthy(stacklet_id):
                return
            _time.sleep(interval)
        raise StackletNotHealthyError(stacklet_id, timeout)

    def _write_env_file(self, stacklet_dir: Path, env_dict: dict) -> None:
        """Write rendered env vars to .env for docker compose (`stack.env_file`)."""
        from . import env_file
        (stacklet_dir / ".env").write_text(env_file.render(env_dict))

    def refresh_env(self, stacklet_id: str) -> dict:
        """Re-render env from current config and write .env file.

        Called on restart and up — ensures config changes in stack.toml
        take effect without a full destroy/up cycle.
        Returns the rendered env dict.
        """
        s = self._find_stacklet(stacklet_id)
        if not s:
            raise ValueError(f"Stacklet '{stacklet_id}' not found")
        env_dict = self.env(stacklet_id)
        self._write_env_file(Path(s["path"]), env_dict)
        return env_dict

    def up(self, stacklet_id: str, answers: dict | None = None, ask=None) -> dict:
        """Bring a stacklet up, or `{"cancelled": message}` when one of
        its hooks asked the admin and got a no. See `_up`."""
        from .hooks import Cancelled, StackletConfigError
        try:
            return self._up(stacklet_id, answers, ask)
        except (Cancelled, StackletConfigError) as e:
            return {"cancelled" if isinstance(e, Cancelled) else "error": str(e)}

    def configure(self, stacklet_id: str, answers: dict | None = None, ask=None,
                  forms_only: bool = False, language: str | None = None) -> dict:
        """Ask or answer a stacklet's setup questions on their own, as
        `stack configure` does: the walk a first `stack up` makes
        (`stack.configure.run_on_configure`), and nothing installed or
        started. `{"cancelled": message}` on an answer of no. `language`
        names the language the forms are asked in when it is not the
        stack's own (`StackContext.language`)."""
        from .hooks import Cancelled
        s = self._find_stacklet(stacklet_id)
        if not s:
            return {"error": f"Stacklet '{stacklet_id}' not found"}
        ctx = build_hook_ctx(stacklet_id, env=self.env(stacklet_id),
                             step_fn=self.output.step, stack=self, language=language)
        try:
            result = run_on_configure(Path(s["path"]), ctx, answers, ask, forms_only)
        except Cancelled as e:
            return {"cancelled": str(e)}
        if result.get("ready"):
            self._configured.add(stacklet_id)
        return result

    def prepares(self, stacklet_id: str) -> bool:
        """Whether the stacklet has a preparation: an `on_prepare` hook.

            stack.prepares("ai")       # True
            stack.prepares("photos")   # False
        """
        s = self._find_stacklet(stacklet_id)
        return bool(s) and HookResolver(Path(s["path"])).resolve("on_prepare") is not None

    def prepare(self, stacklet_id: str) -> dict:
        """Run the stacklet's preparation, its `on_prepare` hook: the long
        part of its setup that needs neither Docker nor core, such as a
        Homebrew install or a model download.

        Returns `{"ok": True, ...}` when it is done (also when the
        stacklet has no such hook), `{"cancelled": message}` when the hook
        refused, or `{"error": ...}` when it failed; the hook's own reason
        is reported through the output, as every hook failure is. Takes no
        lock: the caller holds the stacklet's run lock and not the stack's
        (`runs.claim`), so other stacklets start meanwhile. The hook is
        idempotent and resumes: what is done is skipped.

            stack.prepare("ai")    # {"ok": True, "stacklet": "ai", "name": "AI"}
        """
        from .hooks import Cancelled
        s = self._find_stacklet(stacklet_id)
        if not s:
            return {"error": f"Stacklet '{stacklet_id}' not found"}
        done = {"stacklet": stacklet_id, "name": s.get("name", stacklet_id)}
        ctx = build_hook_ctx(stacklet_id, env=self.env(stacklet_id),
                             step_fn=self.output.step, stack=self)
        try:
            hooks = HookResolver(Path(s["path"]))
            prepared = hooks.run("on_prepare", ctx)
        except Cancelled as e:
            return {"cancelled": str(e), **done}
        if not prepared:
            # A failure a screen can say (`stack.said`) is the result's
            # error, with its key; any other keeps the general line.
            if said := fields(failure := hooks.failure):
                return {"error": str(failure), **said, **done}
            return {"error": f"{done['name']} could not be prepared", **done}
        return {"ok": True, **done}

    def _up(self, stacklet_id: str, answers: dict | None = None, ask=None) -> dict:
        """Bring a stacklet up: render env, run hooks, write .env.

        First run:  check deps → render env → generate secrets →
                    on_configure → on_install → write .env → mark done
        Subsequent: render env → write .env

        `answers` and `ask` are for on_configure's forms
        (`stack.configure`): the answers given up front, and who is asked
        the rest, by default the terminal when there is one. A form left
        open ends the run with `error` naming it and `form` carrying it.

        Docker operations (pull, compose up, health) are NOT here —
        they belong in the CLI layer.
        """
        s = self._find_stacklet(stacklet_id)
        if not s:
            return {"error": f"Stacklet '{stacklet_id}' not found"}

        manifest = s.get("manifest", {})
        first_run = self._is_first_run(stacklet_id)
        stacklet_dir = Path(s["path"])

        # ── What to say before anything starts ────────────────────
        # Whoever runs this should know what they are getting before the
        # containers are up, not after.
        name = s.get("name", stacklet_id)
        stage = s.get("stage", STABLE)
        warnings = []
        warning = stage_warning(stage, name)
        if warning:
            self.output.warn(warning)
            warnings.append(warning)

        # Only one extension dir is mounted into the bot runner, because a
        # compose file cannot iterate a list. A bot in any other one is
        # never discovered, and nothing else would ever say so.
        if (s.get("source") == "extension"
                and (stacklet_dir / "bot").is_dir()
                and stacklet_dir.parent != self.mounted_extension_dir):
            unmounted = (
                f"{name} ships a bot, but the bot runner only mounts "
                f"{self.mounted_extension_dir}. Move the stacklet there, or "
                f"put that directory first in [core] extension_dirs."
            )
            self.output.warn(unmounted)
            warnings.append(unmounted)

        # Code copied from a repo other than the catalog was reviewed by
        # nobody here. `stack extensions add` warned once in full; every
        # start says where it came from, in one line.
        origin = read_source(stacklet_dir) if s.get("source") == "extension" else None
        if origin and not same_repo(origin.url, catalog_url(self.config)):
            foreign = f"{stacklet_id} comes from {origin.url}, not the {self.product_name()} catalog"
            self.output.warn(foreign)
            warnings.append(foreign)

        # ── Check dependencies ────────────────────────────────────
        # Without an AI for now (`AI_OFF`) a stacklet that needs it
        # (`needs_ai`) would only ask an empty address: it waits for the AI.
        if manifest.get("needs_ai") and ai_off(self.config):
            return {
                "error": f"{manifest.get('name', stacklet_id)} waits for the AI: the stack "
                         "runs without one ([ai] provider = \"none\")",
                "hint": "Run first: ./stack ai switch managed, or ./stack ai switch <url>",
            }

        for dep in manifest.get("requires", []):
            if not self._is_set_up(dep):
                dep_stacklet = self._find_stacklet(dep)
                dep_name = dep_stacklet.get("name", dep) if dep_stacklet else dep
                return {
                    "error": f"{dep_name} must be set up first",
                    "missing": [dep],
                    "hint": f"Run first: stack up {dep}",
                }

        # ── Render env + generate secrets ─────────────────────────
        self.output.step(Said("Rendering environment", "up.render"))
        env_dict = self.env(stacklet_id)

        generate_keys = manifest.get("env", {}).get("generate", [])
        if generate_keys:
            self.output.step(Said("Generating secrets", "up.secrets"))
            for key in generate_keys:
                self.secrets.ensure(stacklet_id, key)

        # ── Hooks + lifecycle steps ───────────────────────────────
        steps = []
        resolver = HookResolver(stacklet_dir)

        def _step(msg):
            """Report progress through both the output adapter and the
            steps list (for the result dict and backward compat)."""
            steps.append(msg)
            self.output.step(msg)

        if first_run:
            ctx = build_hook_ctx(stacklet_id, env=env_dict, step_fn=_step, stack=self)

            self.output.step(Said("Configuring", "up.configure"))
            # Asked already in this command, before the run took its turn
            # in the queue of runs (`stack.cli._ask_first`).
            configured = (dict(NOTHING_TO_ASK) if stacklet_id in self._configured
                          else run_on_configure(stacklet_dir, ctx, answers, ask))
            if "error" in configured:
                if "form" not in configured:
                    self.output.error(configured["error"])
                return {**configured, "stacklet": stacklet_id, "name": name, "steps": steps}

            # Re-render env — on_configure may have written to stack.toml
            env_dict = self.env(stacklet_id)
            ctx = build_hook_ctx(stacklet_id, env=env_dict, step_fn=_step, stack=self)

            self.output.step(Said("Installing", "up.install"))
            if not resolver.run("on_install", ctx):
                self.output.error("on_install hook failed")
                return {"error": "on_install hook failed", "steps": steps}
            # Re-render env: on_install may have written a secret the env
            # reads, such as the agent's chat password.
            env_dict = self.env(stacklet_id)
            # The setup-done marker is promoted by run_on_install_success,
            # not here. If health or post-install work fails, a retry must
            # re-enter the full first-run chain. on_install is idempotent
            # per convention, so re-running it is safe.

        self.output.step(Said("Writing .env", "up.env"))
        self._write_env_file(stacklet_dir, env_dict)

        # on_start: runs every up — validates config, starts native services
        if resolver.resolve("on_start"):
            self.output.step(Said("Starting services", "up.services"))
        ctx = build_hook_ctx(stacklet_id, env=env_dict, step_fn=_step, stack=self)
        if not resolver.run("on_start", ctx):
            self.output.error("on_start hook failed")
            return {"error": "on_start hook failed", "steps": steps}

        if not find_compose_file(stacklet_dir):
            # No container will say that this stacklet runs, or from which
            # commit, so the stamp does.
            stamp = self._up_stamp(stacklet_id)
            stamp.parent.mkdir(parents=True, exist_ok=True)
            stamp.write_text(env_dict["STACK_COMMIT"] + "\n")

        if self.write_caddyfile(starting=stacklet_id):
            self.output.step(Said("Writing Caddyfile", "up.caddy"))

        # Render manifest hints with template vars so credentials are visible
        template_vars = self._build_template_vars()
        template_vars.update(self._own_template_vars(stacklet_id, s.get("port", 0)))
        raw_hints = manifest.get("hints", [])
        hints = []
        for h in raw_hints:
            try:
                hints.append(h.format_map(collections.defaultdict(str, template_vars)))
            except Exception:
                hints.append(h)

        return {
            "ok": True,
            "stacklet": stacklet_id,
            "first_run": first_run,
            "env": env_dict,
            "steps": steps,
            "name": s.get("name", stacklet_id),
            "description": s.get("description", ""),
            "port": s.get("port"),
            "hints": hints,
            "stage": stage,
            "source": s.get("source", "repo"),
            "path": s["path"],
            "warnings": warnings,
        }

    def run_on_install_success(self, stacklet_id: str, step_fn=None) -> bool:
        """Run the on_install_success hook with the full ctx.

        Called by the CLI after the health check passes on first run.
        Provides secret/http helpers that on_install doesn't need but
        post-setup hooks do (obtaining API tokens, creating accounts).

        On success, promotes the setup-done marker so subsequent
        `stack up` calls skip the first-run chain. If the hook fails
        (or errors), the marker is NOT touched — a retry re-enters
        bootstrap so transient failures (network, timing) don't leave
        the stacklet half-initialised.
        """
        s = self._find_stacklet(stacklet_id)
        if not s:
            return False

        stacklet_dir = Path(s["path"])
        resolver = HookResolver(stacklet_dir)

        if not resolver.resolve("on_install_success"):
            # No hook = trivially successful post-install work.
            self._mark_setup_done(stacklet_id)
            return True

        env_dict = self.env(stacklet_id)
        step_fn = step_fn or (lambda msg: None)
        ctx = build_hook_ctx(stacklet_id, env=env_dict, step_fn=step_fn, stack=self)
        success = resolver.run("on_install_success", ctx)
        if success:
            self._mark_setup_done(stacklet_id)
        return success

    def _mark_setup_done(self, stacklet_id: str) -> None:
        """Touch the setup-done marker. Gates first_run detection."""
        marker = self._setup_done_marker(stacklet_id)
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.touch()

    # ── Migrations ────────────────────────────────────────────────────

    def migrations(self, stacklet_id: str) -> Migrations | None:
        """The migrations of a stacklet, recorded in its data dir."""
        s = self._find_stacklet(stacklet_id)
        if not s:
            return None
        return Migrations(stacklet_id, Path(s["path"]), self.data / stacklet_id,
                          self._repo_history())

    def unmigrated(self) -> list[str]:
        """What installed stacklets ship and their data has not had, by key.

        Read as the bot runner reads it, from the files and the records
        without the code host, so it names what the bots wait for.
        """
        return unmigrated(
            Migrations(s["id"], Path(s["path"]), self.data / s["id"])
            for s in self.discover() if self.is_installed(s["id"]))

    def _repo_history(self) -> ForgejoHistory | None:
        """The code host, asked whether a migration's commit is still there.

        Reached over loopback on the published port, which answers in
        port mode and domain mode alike, as the stack admin, who can
        read every repository. None on an instance without one.
        """
        code = self._find_stacklet("code")
        if not code or not code.get("port"):
            return None
        from .forgejo import ForgejoClient
        from .own_service import own_service_url
        from .users import TECH_ADMIN_USERNAME, get_admin_password
        return ForgejoHistory(ForgejoClient(
            url=own_service_url(code['port']),
            admin_user=TECH_ADMIN_USERNAME,
            admin_password=get_admin_password(self.secrets) or "",
        ))

    def migrate(self, stacklet_id: str) -> dict:
        """Run the stacklet's pending migrations; see `Migrations.run`.

        Each gets the hook context with the env rendered now, as
        `on_start_ready` does. A failure is printed here and returned;
        `{"error": ...}` means the shipped files themselves are wrong
        and nothing ran.
        """
        migrations = self.migrations(stacklet_id)
        if migrations is None:
            return {}

        def context_for(migration):
            return MigrationContext(migration, stack=self, stacklet_id=stacklet_id,
                                    env=self.env(stacklet_id), step_fn=self.output.step)

        try:
            outcome = migrations.run(context_for, self.output.step)
        except MigrationError as e:
            self.output.error(str(e))
            return {"error": str(e)}
        for key, error in outcome.get("failed", {}).items():
            self.output.error(f"Migration {key} failed: {error}")
        return outcome

    def run_cli_command(self, stacklet_id: str, command: str, args: list | None = None) -> dict | None:
        """Run a stacklet's CLI plugin command.

        CLI plugins live in stacklets/{id}/cli/{command}.py and define
        a run(args, stacklet, config) function. This method loads and
        executes them through the same path as 'stack {id} {command}'.
        The command is the module `stacklets.<id>.cli.<command>`
        (`stack.stacklet_code`), so it imports its stacklet's helpers and its
        own relatively. Until every stacklet does, the stacklet's directory
        and the command's own `cli/` are on `sys.path` while it runs, as a
        hook's directory is (`run_python_file`).
        """
        stacklet = self._find_stacklet(stacklet_id)
        if not stacklet:
            return {"error": f"Stacklet '{stacklet_id}' not found"}

        cli_dir = Path(stacklet["path"]) / "cli"
        module_path = cli_dir / f"{command}.py"
        if not module_path.exists():
            return {"error": f"Command '{command}' not found for {stacklet_id}"}

        try:
            from .hooks import stacklet_imports
            from .stacklet_code import load
            with stacklet_imports(Path(stacklet["path"]), cli_dir):
                mod = load(Path(stacklet["path"]), module_path)
                if hasattr(mod, "run"):
                    # TODO: secrets.all() exposes every secret to every plugin.
                    # Fine for trusted stacklets, but if we ever support community
                    # plugins, scope this to the stacklet's own secrets only.
                    from .users import load_users
                    config = {
                        "domain": self._cfg("core", "domain"),
                        # Same base the containers get as LINK_BASE_URL, for
                        # plugins that print a `/go` link. Derived here rather
                        # than from `domain` above, because port mode has no
                        # domain and the LAN fallback lives in _home_url.
                        "home_url": self._home_url(),
                        "data_dir": str(self.data),
                        "repo_root": str(self.root),
                        "instance_dir": str(self.instance_dir),
                        "manifest": stacklet.get("manifest", {}),
                        "stack": self.config,
                        "secrets": self.secrets.all(),
                        "users": load_users(self.instance_dir),
                        # Lazy health probe — plugins call config["is_healthy"]()
                        # when they need to gate work on the stacklet actually
                        # responding. Zero-arg closure so we don't pay the HTTP
                        # round-trip on every plugin invocation.
                        "is_healthy": lambda: self.is_healthy(stacklet_id),
                        # Save a setting to stack.toml, the plugin-side twin of
                        # a hook's ctx.cfg(key, value), for any section.
                        "set_cfg": self._set_cfg,
                        "set_cfgs": self._set_cfgs,
                        # Save one of this stacklet's own secrets, the
                        # plugin-side twin of a hook's ctx.secret(name, value).
                        "set_secret": functools.partial(self.set_secret, stacklet_id),
                        # Write the proxy's routes from the settings as they
                        # are now and have it load them, for a command that
                        # changed a setting a snippet reads. Nothing in
                        # port mode or with the proxy down.
                        "reload_proxy": self.reload_proxy,
                    }
                    return mod.run(args or [], stacklet, config)
        except Exception as e:
            return {"error": str(e)}

    def down(self, stacklet_id: str) -> dict:
        """Stop a stacklet. Data and setup state preserved.

        Runs on_stop hook for native services. Docker compose stop
        is handled by the CLI layer — it needs the stacklet path
        returned here to find the compose file.

        A failed on_stop is the stacklet's error, and its up stamp stays:
        a host service that did not stop still runs, so the stacklet is
        still up.
        """
        s = self._find_stacklet(stacklet_id)
        if not s:
            return {"error": f"Stacklet '{stacklet_id}' not found"}

        resolver = HookResolver(Path(s["path"]))
        ctx = build_hook_ctx(stacklet_id, env={}, step_fn=lambda msg: None, stack=self)
        if not resolver.run("on_stop", ctx):
            return {"error": f"{stacklet_id} did not stop: {_hook_failure(resolver)}"}
        self._up_stamp(stacklet_id).unlink(missing_ok=True)

        self.write_caddyfile(stopping=stacklet_id)

        return {"ok": True, "stacklet": stacklet_id, "path": s["path"]}

    def destroy(self, stacklet_id: str) -> dict:
        """Remove a stacklet completely, back to available state.

        `tear_down`, then its secrets and its data folder. A teardown that
        fails (a service that still runs) deletes neither.
        """
        result = self.tear_down(stacklet_id)
        if result.get("ok"):
            self.secrets.clear(stacklet_id)
            self.output.step("Secrets cleared")
            if (data_dir := self.data / stacklet_id).exists():
                shutil.rmtree(data_dir)
                self.output.step("Data deleted")
        return result

    def tear_down(self, stacklet_id: str) -> dict:
        """Everything `destroy` removes except the secrets and the data folder.

        on_stop → on_destroy → remove markers → delete .env

        `stack uninstall` tears every stacklet down this way, and deletes
        the data and the secrets only when the admin confirms it
        afterwards. The data folder holds the family's photos, messages and
        documents, and the secrets hold the passwords of its databases: a
        declined delete keeps both, so a new install opens the kept data.

        A failed on_stop ends it before anything is removed.
        """
        s = self._find_stacklet(stacklet_id)
        if not s:
            return {"error": f"Stacklet '{stacklet_id}' not found"}

        stacklet_dir = Path(s["path"])
        resolver = HookResolver(stacklet_dir)
        ctx = build_hook_ctx(stacklet_id, env={}, step_fn=self.output.step, stack=self)

        if not resolver.run("on_stop", ctx):
            return {"error": f"{stacklet_id} still runs, so its data and secrets stay: "
                             f"{_hook_failure(resolver)}"}
        resolver.run("on_destroy", ctx)

        self._setup_done_marker(stacklet_id).unlink(missing_ok=True)
        self._up_stamp(stacklet_id).unlink(missing_ok=True)
        (stacklet_dir / ".env").unlink(missing_ok=True)

        self.write_caddyfile(stopping=stacklet_id)

        return {"ok": True, "stacklet": stacklet_id}


def _hook_failure(resolver: HookResolver) -> str:
    """The reason the hook `resolver` ran last failed: a Python hook's
    exception, or a shell hook's exit, which printed its own reason."""
    return str(resolver.failure) if resolver.failure else "its stop hook failed"


# ── Writing one value ──────────────────────────────────────────────────

def _with_value(lines: list[str], section: str, key: str, value: str | bool) -> list[str]:
    """The lines of a stack.toml with `key` set in `[section]` (`Stack._set_cfg`).

        _with_value(['[ai]', 'default = "a"  # 32 GB'], "ai", "default", "b")
        # ['[ai]', 'default = "b"  # 32 GB']
    """
    import re

    # A JSON string is a valid TOML basic string, escapes included, and
    # JSON's true and false are TOML's booleans: `[ai] speech = false`
    # is read as the boolean it is (`speech_setting.speech_is_off`).
    quoted = json.dumps(value if isinstance(value, bool) else str(value))
    assignment = re.compile(rf'^(\s*){re.escape(key)}\s*=\s*("(?:[^"\\]|\\.)*"|[^#\s]*)(.*)$')
    header = re.compile(r"^\s*\[")

    start = next((i for i, line in enumerate(lines)
                  if line.strip() == f"[{section}]"), None)
    if start is None:
        lines += ["", f"[{section}]", f"{key} = {quoted}"]
    else:
        end = next((i for i in range(start + 1, len(lines))
                    if header.match(lines[i])), len(lines))
        for i in range(start + 1, end):
            if m := assignment.match(lines[i]):
                lines[i] = f"{m.group(1)}{key} = {quoted}{m.group(3)}"
                break
        else:
            lines.insert(start + 1, f"{key} = {quoted}")
    return lines
