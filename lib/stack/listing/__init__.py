"""The rows of `stack list` and `stack status`, extensions apart.

    facts = listing.extension_facts(stck.extension_dirs)   # for `Stack.list()`
    listing.print_rows(stck.list())                        # for a person

Extensions get a section of their own, because where a stacklet came from
decides who supports it. In one column, the reader would have to remember
which names the release does not ship.
"""

from __future__ import annotations

from pathlib import Path

from .. import retired
from ..prompt import BOLD, DIM, ORANGE, RESET, status_list


def extension_facts(extension_dirs: list[Path]) -> dict:
    """What `Stack.list()` says about extensions besides their rows: the
    dirs they load from, and those that a stacklet replaced (`retired`)."""
    return {"extension_dirs": [str(d) for d in extension_dirs],
            "replaced_extensions": retired.replaced_extensions(extension_dirs)}


def print_rows(result: dict) -> None:
    """The stacklets the release ships, then the extensions, if any.

    `result` is the answer of `Stack.list()`."""
    stacklets = result.get("stacklets", [])
    status_list([s for s in stacklets if s.get("source") != "extension"])
    if extensions := [s for s in stacklets if s.get("source") == "extension"]:
        _print_extensions(extensions, result)


def _print_extensions(extensions: list[dict], result: dict) -> None:
    """The extensions' section. A replaced extension gets a line below the
    rows, because its row alone reads as one to start."""
    from ..cli import _short_path

    where = ", ".join(_short_path(d) for d in result.get("extension_dirs", []))
    print(f"  {BOLD}Extensions{RESET}  {DIM}{where}{RESET}" if where
          else f"  {BOLD}Extensions{RESET}")
    status_list(extensions)
    for old in result.get("replaced_extensions", []):
        print(f"  {ORANGE}⚠{RESET}  The {old['by']} stacklet replaces {old['id']}. "
              f"You can remove {_short_path(old['path'])}\n")
