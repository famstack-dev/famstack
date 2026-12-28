"""What a release retired and an instance can still hold.

    replaced = retired.replaced_extensions(manifests.extension_dirs(stck))
    warnings = retired.findings(stck.config, replaced)

An update changes neither `stack.toml` nor the extension folders, because
both belong to the admin. A setting that nothing reads and an extension that
a stacklet replaced therefore stay, and they look as if they still work.
`stack doctor` names both, and `stack list` and `stack status` name the
extension. Nothing here deletes anything: an extension is source code that
can exist nowhere else.

A release that retires something adds a row to `RETIRED`.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..doctor import WARN, Finding

SETTING = "setting"
EXTENSION = "extension"


@dataclass(frozen=True)
class Retired:
    """One retired thing.

    `name` is `<section>.<key>` of `stack.toml` for a setting and the
    folder's name for an extension. `by` is the stacklet that does its job
    now, and `since` is the first release that ignores it.
    """

    kind: str
    name: str
    by: str
    since: str


RETIRED = (
    Retired(SETTING, "agent.runtime", by="agent", since="0.6"),
    Retired(SETTING, "memory.wiki_auto_rebuild", by="memory", since="0.6"),
    Retired(EXTENSION, "familiar", by="agent", since="0.6"),
)


def findings(config: dict, replaced: list[dict]) -> list[Finding]:
    """What `stack doctor` warns about: the retired settings in `config`
    (`stack.toml`) and the `replaced` extensions (`replaced_extensions`)."""
    return _setting_findings(config) + _extension_findings(replaced)


def _setting_findings(config: dict) -> list[Finding]:
    """A warning for each retired setting in `config`, whatever its value."""
    found = []
    for row in RETIRED:
        section, _, key = row.name.partition(".")
        if row.kind == SETTING and key in config.get(section, {}):
            found.append(Finding(
                level=WARN,
                title=f"[{section}] {key} has no effect",
                detail=f"Since {row.since}, nothing reads this setting. "
                       f"The {row.by} stacklet works without it.",
                fix=f"remove the line {key} = ... under [{section}] in stack.toml"))
    return found


def replaced_extensions(extension_dirs: list[Path]) -> list[dict]:
    """Each copy of a replaced extension, as `{"id", "path", "by", "since"}`.

    Reads the folders instead of the discovered stacklets, because
    discovery drops a second copy in a later extension dir.
    """
    return [{"id": row.name, "path": str(folder / row.name), "by": row.by, "since": row.since}
            for row in RETIRED if row.kind == EXTENSION
            for folder in extension_dirs if (folder / row.name / "stacklet.toml").is_file()]


def _extension_findings(replaced: list[dict]) -> list[Finding]:
    return [Finding(
        level=WARN,
        title=f"the {old['by']} stacklet replaces the extension {old['id']}",
        detail=f"Since {old['since']}, nothing uses this extension. "
               "The stack does not delete the folder, because it is source code.",
        fix=f"remove the folder {old['path']}") for old in replaced]
