"""store: the kept boxes, one JSON file outside the family's memory.

    store = BoxStore.open()                  # the one place that names the file
    store.get("diary-month", "2026-11")      # Kept | None
    store.put("diary-month", "2026-11", kept)
    store.remove("diary-month", "2026-11")  # text and conversation are gone
    store.save()                             # writes only when something changed

For each box the file holds the text and the day it was written. It also
holds the fingerprints of its entries, the instructions' digest and the
conversation. It lives under the curator's state folder (`AIBOX_STATE_DIR`),
not in the memory. A text the AI wrote is not the family's record, and
losing the file costs one writing.

`wiki_paragraph` reads the paragraph that the wiki of releases up to 0.5 wrote for
a month (`summaries.json`). A box takes it over once when the month is unchanged,
because an update must not write every old month again. The file's modification
time is the only date there is for that paragraph. It stands as the box's written
date until the next fresh write replaces it.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict
from datetime import date
from pathlib import Path

from loguru import logger

from .turns import Kept

__all__ = ["BoxStore", "state_dir", "wiki_paragraph"]

DEFAULT_STATE_DIR = "/data/memory/aibox"
STORE_FILE = "boxes.json"


def state_dir() -> Path:
    return Path(os.environ.get("AIBOX_STATE_DIR", DEFAULT_STATE_DIR))


class BoxStore:
    """The kept boxes by kind and key. A missing or unreadable file is an empty store."""

    def __init__(self, path: Path, summaries: Path | None = None):
        self.path = Path(path)
        # The old wiki's paragraphs, which a box takes over once (`wiki_paragraph`).
        self.summaries = Path(summaries) if summaries else None
        self._boxes: dict[str, dict] = {}
        self._saved = ""

    @classmethod
    def open(cls, summaries: Path | None = None) -> "BoxStore":
        """The store in the state folder, loaded. The only code that names the file."""
        return cls(state_dir() / STORE_FILE, summaries).load()

    def load(self) -> "BoxStore":
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8")).get("boxes")
        except FileNotFoundError:
            raw = None
        except (OSError, ValueError, AttributeError) as e:
            logger.warning("[aibox] unreadable store at {} ({}), starting empty", self.path, e)
            raw = None
        self._boxes = raw if isinstance(raw, dict) else {}
        self._saved = self._dump()
        return self

    def get(self, kind: str, key: str) -> Kept | None:
        found = self._boxes.get(f"{kind}/{key}")
        if not isinstance(found, dict) or not isinstance(found.get("text"), str):
            return None
        return Kept(**{k: found[k] for k in ("text", "written", "entries", "instructions", "messages")
                       if k in found})

    def put(self, kind: str, key: str, kept: Kept) -> None:
        self._boxes[f"{kind}/{key}"] = asdict(kept)

    def keys(self, kind: str) -> list[str]:
        """The keys of the boxes kept for `kind`."""
        prefix = f"{kind}/"
        return [name[len(prefix):] for name in self._boxes if name.startswith(prefix)]

    def remove(self, kind: str, key: str) -> None:
        """Forget a box: its text and its conversation."""
        self._boxes.pop(f"{kind}/{key}", None)

    def save(self) -> None:
        """Write the file when a box changed. A file that cannot be written costs a writing, not the memory."""
        dumped = self._dump()
        if dumped == self._saved:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(dumped, encoding="utf-8")
            os.replace(tmp, self.path)
            self._saved = dumped
        except OSError as e:
            logger.warning("[aibox] could not save {}: {}", self.path, e)

    def _dump(self) -> str:
        return json.dumps({"boxes": self._boxes}, ensure_ascii=False, indent=2, sort_keys=True)


def wiki_paragraph(summaries: Path, month: str, digest: str) -> tuple[str, str]:
    """The old wiki's paragraph for `month` and the day it was written. It is ("", "")
    unless it was written from entries with this `digest`."""
    try:
        found = json.loads(summaries.read_text(encoding="utf-8")).get("summaries", {}).get(month)
        written = date.fromtimestamp(summaries.stat().st_mtime).isoformat()
    except (OSError, ValueError, AttributeError):
        return "", ""
    if isinstance(found, dict) and found.get("digest") == digest and isinstance(found.get("text"), str):
        return found["text"], written
    return "", ""
