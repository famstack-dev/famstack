"""The family's people: one declared file each.

Every person the family knows has a file in the shared bucket,
`people/<id>.md`. It is in the vault's frontmatter format:

    ---
    type: person
    title: Maggie Simpson
    aliases:
      - Margaret
    ---

The file name is the id. `title` is the full name and `aliases` the other
names the family uses. `account` is the chat user name of a person who has
one. The schema is the memory stacklet's (`schemas/cards/person.json`). A
file this reader cannot read is reported by path and left out. Nothing here
guesses at what a broken file meant.

A member of the household is a person with an account. Membership is derived, never a field
the family sets. A person without an account (a baby) is still known by every name. The
classifier, the transcription vocabulary and the diary read all people. A list of the
members reads the members.

The readers return `None` while no person file exists. A caller can then
keep its previous behaviour until `stack up memory` has written them.

Pure functions and file reads. No Forgejo, no git: the memory stacklet
writes the files (`ensure_people` in its library). Lives in the
framework because the readers span stacklets: the diary, the
archivist, transcription.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ..cards import CARD_ID, is_view, new_card_id
from ..frontmatter import FrontmatterError, dump, parse
from ..vault import DEFAULT_SHARED_BUCKET, PEOPLE_DIR, slug

# An id as the vault uses it for buckets and Matrix for localparts. A
# file name that is not one is slugged ("Grampa Simpson.md" is
# `grampa-simpson`), so a file made in Obsidian still names a person.
_ID = re.compile(r"^[a-z0-9][a-z0-9._-]*$")

Report = Callable[[str], None]


@dataclass(frozen=True)
class Person:
    """One person the family declared.

        >>> p = Person("maggie", "Maggie Simpson", ("Margaret",))
        >>> p.all_names()
        ['Maggie Simpson', 'Maggie', 'Margaret']
        >>> p.member
        False
    """

    id: str
    name: str
    aliases: tuple[str, ...] = field(default_factory=tuple)
    account: str = ""

    @property
    def member(self) -> bool:
        """Whether the person belongs to the household: they have an account."""
        return bool(self.account)

    @property
    def first_name(self) -> str:
        return self.name.split()[0] if self.name.split() else self.id

    def all_names(self) -> list[str]:
        """Full name, first name, then the aliases; each once, in that order."""
        out: list[str] = []
        for name in (self.name, self.first_name, *self.aliases):
            if name and name.lower() not in {n.lower() for n in out}:
                out.append(name)
        return out


class PersonError(ValueError):
    """A person file that does not follow the format; the message says how."""


# ── Reading ──────────────────────────────────────────────────────────────

def people_dir(root: Path, shared_bucket: str = DEFAULT_SHARED_BUCKET) -> Path:
    """Where the person files live under a copy of the memory."""
    return Path(root) / shared_bucket / PEOPLE_DIR


def person_path(person_id: str, shared_bucket: str = DEFAULT_SHARED_BUCKET) -> str:
    """The repo-relative path of one person's file."""
    return f"{shared_bucket}/{PEOPLE_DIR}/{person_id}.md"


def person_id(file_stem: str) -> str:
    """The id a person file's name gives."""
    return file_stem if _ID.match(file_stem) else slug(file_stem)


def _unreadable(fm: dict) -> str:
    """What keeps a person file from being read; "" when nothing does.

    The person schema is the whole rule, and the format check holds every
    card to it. A reader needs a name, and a list where it iterates.
    """
    if not str(fm.get("title") or "").strip():
        return "missing required field for `person`: `title`"
    if "aliases" in fm and not isinstance(fm["aliases"], list):
        return f"field `aliases` must be a list, got {type(fm['aliases']).__name__}"
    return ""


def read_person(file_stem: str, text: str) -> Person:
    """The person one file declares, or `PersonError` saying what is wrong."""
    try:
        fm = parse(text)
    except FrontmatterError as e:
        raise PersonError(f"frontmatter does not parse: {e}") from e
    if fm.get("type") != "person":
        raise PersonError("not a person file: it needs `type: person`")
    if is_view(fm):
        raise PersonError("a page that declares a view does not belong in people/")
    if problem := _unreadable(fm):
        raise PersonError(problem)
    return Person(
        id=person_id(file_stem),
        name=str(fm["title"]).strip(),
        aliases=tuple(str(a).strip() for a in fm.get("aliases") or [] if str(a).strip()),
        account=str(fm.get("account") or "").strip(),
    )


def load_people(
    root: Path | None,
    shared_bucket: str = DEFAULT_SHARED_BUCKET,
    *,
    report: Report | None = None,
) -> list[Person] | None:
    """Every person declared under `root`, members first, or `None` if none is.

    A file that cannot be read as a person is passed to `report` with
    its path and the reason, and left out. `None` covers no folder, an
    empty folder and a folder of broken files alike: the caller keeps
    its previous behaviour rather than act on nobody.
    """
    if root is None:
        return None
    folder = people_dir(root, shared_bucket)
    people: dict[str, Person] = {}
    for path in sorted(folder.glob("*.md")):
        rel = f"{shared_bucket}/{PEOPLE_DIR}/{path.name}"
        try:
            person = read_person(path.stem, path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as e:
            _report(report, f"{rel}: cannot be read ({e})")
            continue
        except PersonError as e:
            _report(report, f"{rel}: {e}")
            continue
        if person.id in people:
            _report(report, f"{rel}: {person.id!r} is declared twice; the first file counts")
            continue
        people[person.id] = person
    if not people:
        return None
    return sorted(people.values(), key=lambda p: (not p.member, p.name.lower()))


def members(people: list[Person]) -> list[Person]:
    """The people who belong to the household."""
    return [p for p in people if p.member]


def matching(name: str, people: list[Person]) -> list[Person]:
    """Everyone who goes by `name`: the one rule for which names mean a person.

    A person goes by their id, their card id (`person-<id>`) and `all_names`.
    Case and spaces around a name make no difference. More than one person
    means that the name is ambiguous.

        >>> mama = [Person("marge", "Marge Simpson", ("Mama",)),
        ...         Person("jacqueline", "Jacqueline Bouvier", ("Mama",))]
        >>> [p.id for p in matching("mama", mama)]
        ['marge', 'jacqueline']
    """
    wanted = _folded(name)
    return [p for p in people
            if wanted and wanted in map(_folded, (p.id, f"person-{p.id}", *p.all_names()))]


def named_people(text: str, people: list[Person]) -> dict[str, list[Person]]:
    """Each name that `text` uses for a person, with everyone who goes by it (`matching`).

    The names are as `text` writes them, in its order. A name with more than one
    person is ambiguous. The caller decides what that means.

    A name of one person counts only with a capital (`name_mentions`). A name of
    several people counts in any case, because a caller that misses the doubt
    would act on one of them.

        >>> mama = [Person("marge", "Marge Simpson", ("Mama",)),
        ...         Person("jacqueline", "Jacqueline Bouvier", ("Mama",))]
        >>> {name: [p.id for p in who] for name, who in named_people("tell mama", mama).items()}
        {'mama': ['marge', 'jacqueline']}
    """
    names = {name.strip() for p in people for name in (p.id, *p.all_names())} - {""}
    found = sorted({(m.start(), m.group(0)) for name in names for m in _whole_words(text, name)})
    named = {name: matching(name, people) for _, name in found}
    return {name: who for name, who in named.items() if len(who) > 1 or name[0].isupper()}


def name_mentions(text: str, name: str) -> list[re.Match[str]]:
    """Where `text` uses `name` as a name: a whole word that starts with a capital.

    "Will" in "Will and Sam" is a person. "will" in "Sam will bake" is not.
    """
    return [m for m in _whole_words(text, name) if m.group(0)[0].isupper()]


def _whole_words(text: str, name: str) -> list[re.Match[str]]:
    """Where `name` stands in `text` as a whole word, in any case."""
    return list(re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.IGNORECASE))


def resolve(name: str, people: list[Person]) -> Person | None:
    """The first person who goes by `name` (`matching`), or None.

        >>> resolve("Margaret", [Person("maggie", "Maggie Simpson", ("Margaret",))]).id
        'maggie'
    """
    return next(iter(matching(name, people)), None)


def _folded(name: str) -> str:
    return name.strip().casefold()


def _report(report: Report | None, message: str) -> None:
    if report is not None:
        report(message)


# ── Writing ──────────────────────────────────────────────────────────────

def people_from_accounts(users: list[dict]) -> list[Person]:
    """A person for everyone with an account, as `users.toml` lists them.

    The id follows `users.user_id` (an explicit `id`, else the first name
    lowercased), so it is the person's Matrix localpart and their bucket.
    Entries without a name are skipped. Bots never appear in `users.toml`.
    """
    people: list[Person] = []
    seen: set[str] = set()
    for user in users:
        name = str(user.get("name") or "").strip()
        if not name:
            continue
        account = str(user.get("id") or name.split()[0].lower())
        if account in seen:
            continue
        seen.add(account)
        people.append(Person(account, name, account=account))
    return people


def render_person(person: Person) -> str:
    """A person's file as famstack first writes it, with its card id, `person-<id>`."""
    fm = dump({
        "type": "person",
        CARD_ID: new_card_id("person", person_path(person.id)),
        "title": person.name,
        "aliases": list(person.aliases),
        "account": person.account,
    })
    return f"---\n{fm}\n---\n\n# {person.name}\n"
