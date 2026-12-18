"""The list of stacklets `stack down` stopped, kept in `.stack/stopped.json`.

`stack down` adds the ids it finds running before it stops them. A bare
`stack up` starts exactly those ids again. Every start or removal of an id
(`up <id>`, `up all`, `restart`, `destroy`) takes it off the list.

The list records one action of the admin. It does not say what is set up
or what runs, because both stay derived from the containers and the data
folders. A second `stack down` with nothing running must not lose the
first set, because a bare `stack up` still starts it. `add` therefore
merges with the list and never replaces it.

    stopped.add(instance_dir, ["photos", "docs"])
    stopped.read(instance_dir)      # ["photos", "docs"]
    stopped.remove(instance_dir, ["photos"])
"""

from __future__ import annotations

import json
import os
from pathlib import Path

__all__ = ["add", "read", "remove"]

FILE = "stopped.json"


def _path(instance_dir) -> Path:
    return Path(instance_dir) / ".stack" / FILE


def read(instance_dir) -> list[str]:
    """The listed ids in the order they were added. A missing or unreadable
    file is an empty list, because the list only saves the admin typing."""
    try:
        found = json.loads(_path(instance_dir).read_text())
    except (OSError, ValueError):
        return []
    return [sid for sid in found if isinstance(sid, str)] if isinstance(found, list) else []


def add(instance_dir, ids) -> None:
    """Add `ids` to the list. Adding nothing leaves the list as it is."""
    new = [sid for sid in ids if sid not in read(instance_dir)]
    if new:
        _write(instance_dir, [*read(instance_dir), *new])


def remove(instance_dir, ids) -> None:
    """Take `ids` off the list. Delete the file when none is left."""
    kept = [sid for sid in read(instance_dir) if sid not in set(ids)]
    if len(kept) != len(read(instance_dir)):
        _write(instance_dir, kept)


def _write(instance_dir, ids: list[str]) -> None:
    """Write the list through a temporary file, so a crash leaves the old one."""
    path = _path(instance_dir)
    if not ids:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(ids))
    os.replace(tmp, path)
