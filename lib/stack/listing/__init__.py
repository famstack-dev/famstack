"""What `stack list` and `stack status` answer, and how the rows print.

    result = listing.list_stacklets(stck)   # every stacklet with its state
    listing.print_rows(result)              # for a person, extensions apart
    listing.system_status(stck)             # the same rows, the Mac and the release

`rows.py` builds the rows. `stale.py` says which of them run old code.
`system.py` has the rest of `stack status`. A listing writes nothing.

Extensions get a section of their own, because where a stacklet came from
decides who supports it. In one column, the reader would have to remember
which names the release does not ship.
"""

from __future__ import annotations

from ..prompt import BOLD, DIM, ORANGE, RESET, short_path, status_list
from .rows import list_stacklets
from .stale import host_api_stale
from .system import host_stats, system_status

__all__ = ["host_api_stale", "host_stats", "list_stacklets", "print_rows", "system_status"]


def print_rows(result: dict) -> None:
    """The stacklets the release ships, then the extensions, if any.

    `result` is the answer of `list_stacklets`."""
    stacklets = result.get("stacklets", [])
    status_list([s for s in stacklets if s.get("source") != "extension"])
    if extensions := [s for s in stacklets if s.get("source") == "extension"]:
        _print_extensions(extensions, result)


def _print_extensions(extensions: list[dict], result: dict) -> None:
    """The extensions' section. A replaced extension gets a line below the
    rows, because its row alone reads as one to start."""
    where = ", ".join(short_path(d) for d in result.get("extension_dirs", []))
    print(f"  {BOLD}Extensions{RESET}  {DIM}{where}{RESET}" if where
          else f"  {BOLD}Extensions{RESET}")
    status_list(extensions)
    for old in result.get("replaced_extensions", []):
        print(f"  {ORANGE}⚠{RESET}  The {old['by']} stacklet replaces {old['id']}. "
              f"You can remove {short_path(old['path'])}\n")
