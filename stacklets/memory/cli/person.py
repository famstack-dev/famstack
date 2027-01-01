"""stack memory person: show a person's card, or add a person the family knows.

Every person the family knows has a file, `<bucket>/people/<id>.md` (`stack.people`).
It holds the full name, the other names they go by and the chat account of a member.
`stack up memory` writes one for each account.
Everyone else is added here, for example a grandparent or the family doctor.

    stack memory person show homer
    stack memory person add "Maggie Simpson" --alias Margaret --as marge
    stack memory person add "Homer Thompson" --id homer-thompson --as marge

`show` prints the person's card and its links, as `stack memory card` does.
It finds the person by any name they go by.
With `--audience <people>` (who will see the answer, as for `find`) it names only cards that they may all read.

    stack memory person show homer --audience homer

`add` names the file after the first name unless `--id` gives another.
It commits the file to Forgejo as the person named by `--as`.
A name that already belongs to someone is refused with whose it is.
Every reader finds a person by name, and a second file would split one person in two.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ..lib import vault_path_for
from ._graph.shared_bucket import shared_bucket
from ._curator import pull_now
from ._graph import graph_for, person_slug, take_audience
from ._curator.update import update_memory
from .card import shown_alone

from stack.people import (
    Person,
    load_people,
    person_id,
    person_path,
    render_person,
    resolve,
)
from stack.vault import slug


HELP = "Show the family's people, or add one"

VERBS = ("show", "add")

USAGE = """\
stack memory person show <name>                     a person's card, by any name
stack memory person add "<full name>" [--alias <name>]... [--id <id>] --as <person>
                                                    a person the family knows, without an account"""


class Refusal(ValueError):
    """An answer that tells the caller what to do instead."""


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="stack memory person", add_help=False)
    verbs = parser.add_subparsers(dest="verb")

    show = verbs.add_parser("show", add_help=False)
    show.add_argument("name", nargs="+", help="person slug, canonical name, or synonym")
    show.add_argument("--no-refresh", action="store_true",
                      help="skip the upstream-HEAD check before reading")

    add = verbs.add_parser("add", add_help=False)
    add.add_argument("name", nargs="+")
    add.add_argument("--alias", action="append", default=[])
    add.add_argument("--id", dest="pid", default="")
    add.add_argument("--as", dest="actor", default="")
    return parser


def run(args, stacklet, config):
    argv, audience = take_audience(args)
    if not argv:
        print(USAGE)
        return {"verbs": list(VERBS)}
    if argv[0] not in VERBS:
        return {"error": f"to read a person: stack memory person show {' '.join(argv)}"}
    try:
        ns = _parser().parse_args(argv)
    except SystemExit:
        return {"error": f"usage:\n{USAGE}"}
    try:
        if ns.verb == "add":
            return add(config, ns)
        return show(config, ns, audience)
    except Refusal as e:
        return {"error": str(e)}


# ── Adding ───────────────────────────────────────────────────────────────

def add(config, ns) -> dict:
    """Write a person's file and commit it as the person who added them."""
    if not ns.actor.strip():
        raise Refusal("say who adds them: add --as <person>, the family member it is for")
    vault = _vault(config)
    if vault is None:
        return {"error": "no vault found; is the memory stacklet installed?"}
    if behind := pull_now(config):
        print(behind, file=sys.stderr)
    bucket = shared_bucket(config)
    known = load_people(vault, bucket) or []
    person = _new_person(" ".join(ns.name), ns.alias, ns.pid, known)
    actor = _actor(ns.actor)
    path = person_path(person.id, bucket)

    def _create(prior: str) -> str:
        if (prior or "").strip():
            raise ValueError(f"{path} already exists")
        return render_person(person)
    result = update_memory(config, path, _create, actor=actor, kind="people",
                           describe=lambda before, after: (f"{actor} added {person.name}", ""))
    if "error" in result:
        return result
    print(f"added {person.name} as {path}")
    return {"ok": True, "committed": result.get("committed", False),
            "person": person.id, "path": path}


def _new_person(name: str, aliases: list[str], pid: str, known: list[Person]) -> Person:
    """The person to add, or a `Refusal` naming the clash."""
    name = name.strip()
    aliases = [a.strip() for a in aliases if a.strip()]
    for candidate in (name, *aliases):
        if (owner := resolve(candidate, known)) is not None:
            raise Refusal(f"{candidate!r} is already a name of {owner.name} ({owner.id})")
    new_id = pid.strip() or slug(name.split()[0])
    if person_id(new_id) != new_id:
        raise Refusal(f"{new_id!r} is not an id: lowercase letters, digits and dashes")
    if (owner := next((p for p in known if p.id == new_id), None)) is not None:
        raise Refusal(f"{new_id!r} is taken by {owner.name}; give this person another with --id")
    return Person(new_id, name, tuple(aliases))


# ── Showing ──────────────────────────────────────────────────────────────

def show(config, ns, audience: frozenset[str] | None = None) -> dict:
    """Print the card of the person `ns.name` names, found by any name they go by.

    With an `audience`, the graph holds only the cards they may all read.
    None is the admin's view.
    """
    name = " ".join(ns.name).strip()
    if not ns.no_refresh and (behind := pull_now(config)):
        print(behind, file=sys.stderr)
    graph = graph_for(config, audience)
    if graph is None:
        return {"error": "no family memory found; is the memory stacklet installed?"}
    card = graph.cards.get(graph.person_id(name))
    if card is None:
        known = sorted(person_slug(c) for c in graph.cards.values() if c.type == "person")
        hint = f"\n  people: {', '.join(known)}" if known else ""
        return {"error": f"no person {name!r}{hint}"}
    print(shown_alone(card, graph, config))
    return {"ok": True, "person": person_slug(card), "path": card.path}


def _vault(config) -> Path | None:
    data_dir = (config or {}).get("data_dir")
    vault = vault_path_for(Path(data_dir)) if data_dir else None
    return vault if vault and vault.exists() else None


def _actor(value: str) -> str:
    """`@homer:example.org` or `homer` as the name a commit is authored by."""
    return (value or "").strip().split(":")[0].lstrip("@") or "someone"
