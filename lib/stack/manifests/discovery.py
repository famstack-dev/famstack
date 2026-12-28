"""Finding the stacklets: the directories searched, and one entry for each.

No registry lists the stacklets. A folder with a `stacklet.toml` is one, in
the repo or in an extension dir. Each call reads the disk again.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

from .. import env_file

# The stage of a finished stacklet, and of one whose manifest names none.
STABLE = "stable"


# ── Where extensions are ──────────────────────────────────────────────────

def extension_dirs(stack) -> list[Path]:
    """Every directory searched for stacklets the repo does not ship.

    `[core] extension_dirs` is a list, searched in the order given. A bare
    string is read as a list of one. The default is one directory in the
    admin's home, `~/<[core] name>-extensions`. It is outside the repo,
    because an upgrade replaces the repo. It is outside the data dir, because
    that holds what services write and not source.

    Nothing creates it, and discovery skips a directory that does not exist.
    """
    configured = stack.config.get("core", {}).get("extension_dirs")
    if isinstance(configured, str):
        configured = [configured]
    if not configured:
        return [Path.home() / f"{stack.product_name()}-extensions"]
    return [Path(d).expanduser() for d in configured]


def mounted_extension_dir(stack) -> Path:
    """The extension dir that containers see: the first one, because a compose
    file cannot iterate a list. A new extension belongs there too."""
    return extension_dirs(stack)[0]


def extension_mount_source(stack) -> Path:
    """The host path that the bot runner bind-mounts at /extensions.

    A bind mount needs a source that exists, and an instance without
    extensions should not get a directory in someone's home. The mount
    therefore gets an empty stand-in in `.stack/` until the real directory
    exists. Core's on_start creates the path that this returns, and any
    `stack up` renders it again.
    """
    mounted = mounted_extension_dir(stack)
    return mounted if mounted.is_dir() else stack.instance_dir / ".stack" / "no-extensions"


# ── Discovery ─────────────────────────────────────────────────────────────

def discover(stack) -> list[dict]:
    """Every stacklet, from the repo and then from each extension dir.

    The first tree to claim an id keeps it. An extension can therefore add a
    stacklet and never replace one the release ships. The loser is a debug
    line, because discovery runs on every command and a permanent warning
    would be noise.
    """
    roots = [(stack.root / "stacklets", "repo"), *((d, "extension") for d in extension_dirs(stack))]
    found: dict[str, dict] = {}
    for root, source in roots:
        for manifest_path in sorted(root.glob("*/stacklet.toml")):
            entry = _read(stack, manifest_path, source)
            if entry is None:
                continue
            if entry["id"] in found:
                stack.output.debug(f"Ignoring {source} stacklet {manifest_path.parent}: "
                                   f"id '{entry['id']}' is already taken")
                continue
            found[entry["id"]] = entry
    return list(found.values())


def _read(stack, manifest_path: Path, source: str) -> dict | None:
    """One stacklet.toml as the dict the rest of the runtime speaks.

    None for a manifest that cannot be read or parsed: a broken stacklet
    drops out, because it must not break every command that lists stacklets.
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
        # Its name under the domain in domain mode (`render.public_url`).
        "subdomain":   raw.get("subdomain", sid),
        "category":    raw.get("category", ""),
        "always_on":   raw.get("always_on", False),
        "stage":       raw.get("stage", STABLE),
        "source":      source,
        "enabled":     stack.is_installed(sid),
        "path":        str(manifest_path.parent),
        "env_file":    str(env_file.located(stack.instance_dir, manifest_path.parent)),
        "runner_path": _runner_path(stack, manifest_path.parent, source),
        "manifest":    raw,
    }


def _runner_path(stack, stacklet_dir: Path, source: str) -> str | None:
    """The stacklet's directory as the bot runner sees it, or None.

    Core mounts the repo's `stacklets/` at `/stacklets` and the first
    extension dir at `/extensions` (`stacklets/core/docker-compose.yml`). An
    extension in a later dir is not in the runner, so its work cannot run
    there until that dir comes first.
    """
    if source == "repo":
        return f"/stacklets/{stacklet_dir.name}"
    if stacklet_dir.parent.resolve() == mounted_extension_dir(stack).resolve():
        return f"/extensions/{stacklet_dir.name}"
    return None
