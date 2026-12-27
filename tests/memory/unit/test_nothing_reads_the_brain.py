"""No code of famstack uses the wiki's old files.

An older release kept the wiki's pages in `memory/brain` and a published
copy in `memory/wiki`. The files stay on the family's disk, and famstack
neither reads nor writes them. One module may name the folder: the migration
that saved the texts people wrote on those pages.

This reads the source, because no run of a new install shows such a reader.
It would work on an old install and find nothing on a new one.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
# The folders' paths, the settings that held them, and the helper that built one.
WIKI_FILES = re.compile(
    r"memory/(?:brain|wiki)\b|(?:/ *|join\(.*)[\"'](?:brain|wiki)[\"']"
    r"|BRAIN_REPO_DIR|WIKI_INPUT_DIR|brain_path|family/brain")
CODE = {".py", ".toml", ".yml", ".yaml", ".sh", ".js", ".ts", ".tsx", ".snippet", ".Dockerfile", ""}
MIGRATION = "stacklets/memory/migrations/0015_save_the_familys_wiki_texts.py"


def shipped_code() -> list[str]:
    """Every code and settings file of the release, by its path in the repository."""
    listed = subprocess.run(["git", "ls-files", "stack", "lib", "stacklets", "tools"], cwd=REPO,
                            capture_output=True, text=True, check=True).stdout.splitlines()
    return [path for path in listed if Path(path).suffix in CODE and (REPO / path).is_file()]


def test_only_the_migration_names_the_wikis_files():
    """Given the release's code. When it is searched for the wiki's folders,
    then one file names them. It is the migration that saves the family's
    texts."""
    naming = {path for path in shipped_code()
              if any(WIKI_FILES.search(line)
                     for line in (REPO / path).read_text(encoding="utf-8", errors="ignore").splitlines())}
    assert naming == {MIGRATION}
