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
import shutil
from pathlib import Path

from . import caddy, env_file, listing, manifests, render
from .ai.routes import ai_off
from .config_file import read_stack_toml
from .configure import NOTHING, NOTHING_TO_ASK, asking, run_on_configure
from .docker import find_compose_file
from .hooks import HookResolver, build_hook_ctx
from .migrations import ForgejoHistory, MigrationContext, MigrationError, Migrations, unmigrated
from .output import SilentOutput
from .said import Said, fields
from .secrets import TomlSecretStore


# ── Stages ────────────────────────────────────────────────────────────────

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
    if not stage or stage == manifests.STABLE:
        return ""
    template = _STAGE_WARNINGS.get(stage, _UNKNOWN_STAGE_WARNING)
    return template.format(name=name, stage=stage)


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

    # ── What the hooks ask ────────────────────────────────────────────
    #
    # Hooks get this object as `ctx.stack`. These names stay here because
    # sign-in providers and other extensions live outside this repo. The code
    # is in `stack.manifests`, `stack.render` and `stack.listing`.

    def discover(self) -> list[dict]:
        """Every stacklet, in the repo and in the extension dirs."""
        return manifests.discover(self)

    def _find_stacklet(self, stacklet_id: str) -> dict | None:
        """The stacklet with this id, or None."""
        return next((s for s in self.discover() if s["id"] == stacklet_id), None)

    @property
    def extension_mount_source(self) -> Path:
        """The host path that the bot runner mounts at /extensions."""
        return manifests.extension_mount_source(self)

    def oidc_clients(self) -> list[dict]:
        """Every stacklet that a sign-in provider registers."""
        return render.oidc_clients(self)

    def store_oidc_client(self, stacklet_id: str, client_id: str, client_secret: str) -> None:
        """Store the credentials the provider issued for a client stacklet."""
        render.store_oidc_client(self, stacklet_id, client_id, client_secret)

    def host_api_stale(self) -> bool:
        """Whether core's process on the Mac runs older code than the checkout."""
        return listing.host_api_stale(self)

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
        template_vars = render.template_vars(self)
        checks = render.health_checks(self, manifest, template_vars)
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
        """Write the rendered settings for docker compose (`stack.env_file`)."""
        trees = [self.root / "stacklets", *manifests.extension_dirs(self)]
        env_file.save(self.instance_dir, stacklet_dir, env_dict, trees)

    def refresh_env(self, stacklet_id: str) -> dict:
        """Render the env from the current config again and write its file.

        Called on restart and up. A change in stack.toml then takes effect
        without a destroy.
        Returns the rendered env dict.
        """
        s = self._find_stacklet(stacklet_id)
        if not s:
            raise ValueError(f"Stacklet '{stacklet_id}' not found")
        env_dict = render.env(self, stacklet_id)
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
        ctx = build_hook_ctx(stacklet_id, env=render.env(self, stacklet_id),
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
        ctx = build_hook_ctx(stacklet_id, env=render.env(self, stacklet_id),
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

    def _start_warnings(self, s: dict) -> list[str]:
        """What to say about a stacklet before anything of it starts."""
        name, folder = s["name"], Path(s["path"])
        warnings = []
        if warning := stage_warning(s["stage"], name):
            warnings.append(warning)
        if s["source"] != "extension":
            return warnings

        # Only one extension dir is mounted into the bot runner, because a
        # compose file cannot iterate a list. A bot in any other one is
        # never discovered, and nothing else would ever say so.
        mounted = manifests.mounted_extension_dir(self)
        if (folder / "bot").is_dir() and folder.parent != mounted:
            warnings.append(
                f"{name} ships a bot, but the bot runner only mounts "
                f"{mounted}. Move the stacklet there, or "
                f"put that directory first in [core] extension_dirs.")

        # Code copied from a repo other than the catalog was reviewed by
        # nobody here. `stack extensions add` warned once in full. Every
        # start says where it came from, in one line.
        from .extensions.repo import catalog_url, same_repo
        from .extensions.source import read_source
        origin = read_source(folder)
        if origin and not same_repo(origin.url, catalog_url(self.config)):
            warnings.append(f"{s['id']} comes from {origin.url}, not the {self.product_name()} catalog")
        return warnings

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

        name = s.get("name", stacklet_id)
        stage = s.get("stage", manifests.STABLE)
        # Whoever runs this should know what they are getting before the
        # containers are up, not after.
        warnings = self._start_warnings(s)
        for warning in warnings:
            self.output.warn(warning)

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
        env_dict = render.env(self, stacklet_id)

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
            # in the queue of runs (`stack.cli.turns`).
            configured = (dict(NOTHING_TO_ASK) if stacklet_id in self._configured
                          else run_on_configure(stacklet_dir, ctx, answers, ask))
            if "error" in configured:
                if "form" not in configured:
                    self.output.error(configured["error"])
                return {**configured, "stacklet": stacklet_id, "name": name, "steps": steps}

            # Re-render env — on_configure may have written to stack.toml
            env_dict = render.env(self, stacklet_id)
            ctx = build_hook_ctx(stacklet_id, env=env_dict, step_fn=_step, stack=self)

            self.output.step(Said("Installing", "up.install"))
            if not resolver.run("on_install", ctx):
                self.output.error("on_install hook failed")
                return {"error": "on_install hook failed", "steps": steps}
            # Re-render env: on_install may have written a secret the env
            # reads, such as the agent's chat password.
            env_dict = render.env(self, stacklet_id)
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

        if caddy.write_caddyfile(self, starting=stacklet_id):
            self.output.step(Said("Writing Caddyfile", "up.caddy"))

        # Render manifest hints with template vars so credentials are visible
        template_vars = render.template_vars(self)
        template_vars.update(render.own_template_vars(self, stacklet_id, s.get("port", 0)))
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

        env_dict = render.env(self, stacklet_id)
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
                                    env=render.env(self, stacklet_id), step_fn=self.output.step)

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
                        # domain and the LAN fallback lives in render.home_url.
                        "home_url": render.home_url(self),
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
                        "reload_proxy": functools.partial(caddy.reload_proxy, self),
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

        caddy.write_caddyfile(self, stopping=stacklet_id)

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

        on_stop → on_destroy → remove markers → delete the rendered env

        `stack uninstall` tears every stacklet down this way, and deletes
        the data and the secrets only when the admin confirms it
        afterwards. The secrets hold the passwords of the databases in the
        data folder. A declined delete keeps both, because a new install
        needs the secrets to open the kept data.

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
        env_file.remove(self.instance_dir, stacklet_dir)

        caddy.write_caddyfile(self, stopping=stacklet_id)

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
