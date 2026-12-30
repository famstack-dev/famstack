"""The stacklets there are: found on disk, read from their `stacklet.toml`.

    from stack import manifests

    manifests.discover(stack)               # one dict for each stacklet
    manifests.mounted_extension_dir(stack)  # where a new extension goes

`discovery.py` finds them. (`stack.manifest` is another thing: the record
that a snapshot keeps.) Nothing here imports `stack.render`, because that
package reads the extension dirs from here.

`Stack` keeps the names that hooks use through `ctx.stack`: `discover` and
`extension_mount_source`.
"""

from __future__ import annotations

from .discovery import (
    STABLE, discover, extension_dirs, extension_mount_source, mounted_extension_dir,
)

__all__ = ["STABLE", "discover", "extension_dirs", "extension_mount_source",
           "mounted_extension_dir"]
