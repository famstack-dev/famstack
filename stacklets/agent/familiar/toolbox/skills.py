"""Skills in the Agent Skills format (agentskills.io/specification).

A skill is a folder with a `SKILL.md`: YAML frontmatter with `name` and
`description`, then the instructions. Only the name and description of
each skill are in the prompt. The model opens one with `stack skill
<name>` when the task calls for it, and gets the body. The client guide
calls this "progressive disclosure". Goose's `load()` and Claude Code's
`Skill` tool work the same way.

    skills = Skills.discover([profile / "skills", *stacklet_skill_dirs])
    system += "\\n## Skills\\n\\n" + skills.catalog()
    result = skills.activate("speaking")   # the model ran `stack skill speaking`

The agent's own skills and those a stacklet ships in
`stacklets/<id>/skills/` are found the same way. The spec has no "always
on" skill: rules every turn needs are in `AGENTS.md`.

A skill can name what it needs in its frontmatter's `metadata`, for
example `needs: speaker` for one that tells how to speak aloud.
`Skills.discover` leaves it out when the bot lacks it, because the
catalog would offer commands the bot does not have.

Bundled scripts never run. The spec leaves running them to the client. A
skill that needs to do something does it through its stacklet's `stack`
commands, which record who did it.

Worked example: Stacky's profile has `skills/speaking/SKILL.md`. The
prompt every room shares carries one line for it:

    - speaking: How to answer aloud on the Mac, announce something in the
      house, or send a voice message, and what may be said aloud.

Homer asks "Tell the living room that dinner is ready." The model runs
`stack skill speaking` and gets the body, wrapped in
`<skill_content name="speaking">`. Only that turn pays for its tokens: the
shared prompt stays the same, and the engine serves it from its cache.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

__all__ = ["Skill", "Skills", "read_skill"]

# The spec: 1-64 characters, lowercase letters, digits and single hyphens.
_NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


@dataclass(frozen=True)
class Skill:
    """One skill as `read_skill` found it: its name, its one-line
    description for the catalog, its body for the model, and its folder.

        Skill(name="speaking", description="How to answer aloud on the Mac, ...",
              body="# Speaking\\n\\nA typed message gets my answer in text. ...",
              folder=Path("profiles/stacky/skills/speaking"), needs=("speaker",))
    """

    name: str
    description: str
    body: str
    folder: Path
    needs: tuple[str, ...] = ()


class Skills:
    """Every skill found under the given folders, first one wins a name.

        skills = Skills.discover([agent_skills, *stacklet_skill_dirs])
        skills.catalog()            # "- speaking: How I say something aloud ..."
        skills.activate("speaking") # the body, wrapped for the model
    """

    def __init__(self, skills: list[Skill]):
        self._by_name = {s.name: s for s in skills}

    @classmethod
    def discover(cls, folders: list[Path], *, have: tuple[str, ...] = ()) -> Skills:
        """Every `<folder>/<skill>/SKILL.md` that reads as a skill, in folder
        order. A name found again in a later folder is left out. A skill
        that needs something not in `have` is left out too."""
        found: dict[str, Skill] = {}
        for folder in folders:
            for path in sorted(Path(folder).glob("*/SKILL.md")):
                skill = read_skill(path)
                if skill and skill.name not in found and set(skill.needs) <= set(have):
                    found[skill.name] = skill
        return cls(list(found.values()))

    def names(self) -> list[str]:
        """The skill names in order, such as `["family-memory", "speaking"]`."""
        return sorted(self._by_name)

    def catalog(self) -> str:
        """The list for the system prompt, in name order so it never moves."""
        return "\n".join(f"- {s.name}: {s.description}"
                         for s in sorted(self._by_name.values(), key=lambda s: s.name))

    def activate(self, name: str) -> str:
        """The body of skill `name`, wrapped in `<skill_content>` for the model.

        An unknown name gives an error text that names the skills there are,
        because the model can then call again:
        `Error: no skill 'cooking'. Skills: speaking.`
        """
        skill = self._by_name.get(name)
        if skill is None:
            return f"Error: no skill {name!r}. Skills: {', '.join(self.names()) or 'none'}."
        return f'<skill_content name="{skill.name}">\n{skill.body.strip()}\n</skill_content>'


def read_skill(path: Path) -> Skill | None:
    """One SKILL.md, or None when it has no usable name or description.

    Lenient where the client guide asks for it: a name that differs from
    its folder is still loaded under the name it declares. A name must be
    1 to 64 lowercase letters, digits and single hyphens. A description is
    joined into one line and cut at 1024 characters. `metadata.needs` is
    a space-separated list, as the spec's metadata values are strings.

        read_skill(Path("profiles/stacky/skills/speaking/SKILL.md"))
        # Skill(name="speaking", description="How to answer aloud on the Mac, ...", ...)
    """
    text = path.read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.DOTALL)
    if not match:
        return None
    try:
        meta = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError:
        return None
    name = str(meta.get("name", "")).strip()
    description = " ".join(str(meta.get("description", "")).split())
    if not _NAME.match(name) or len(name) > 64 or not description:
        return None
    metadata = meta.get("metadata")
    needs = tuple(str(metadata.get("needs", "")).split()) if isinstance(metadata, dict) else ()
    return Skill(name=name, description=description[:1024], body=match.group(2),
                 folder=path.parent, needs=needs)
