"""Extensions from a git repo: fetching, copying, recording and updating (ADR-022).

Public facade for `stack.extensions`, exporting only the symbols imported
outside this package while splitting the internals into focused modules:

- `source.py`      `.source.toml` schema, path validation, file hashing and diffing
- `repo.py`        catalog URLs, git fetch, offer inspection and safe tar extraction
- `swap.py`        staging, signal deferral, leftover checks, `install` and `replace`
- `consent.py`     foreign-repository warning and confirmation prompt
- `update_cli.py`  `stack extensions update` orchestration
"""

from __future__ import annotations

from .consent import NEEDS_YES, foreign_consent
from .repo import (
    CATALOG_CACHE,
    Fetched,
    FetchFailed,
    catalog_url,
    fetch,
    is_url,
    load_catalog,
    recordable_source,
    same_repo,
    save_catalog,
    short_url,
)
from .source import CopyFailed, read_source
from .swap import install, leftover_incoming

__all__ = [
    "CATALOG_CACHE",
    "CopyFailed",
    "FetchFailed",
    "Fetched",
    "NEEDS_YES",
    "catalog_url",
    "fetch",
    "foreign_consent",
    "install",
    "is_url",
    "leftover_incoming",
    "load_catalog",
    "read_source",
    "recordable_source",
    "same_repo",
    "save_catalog",
    "short_url",
]
