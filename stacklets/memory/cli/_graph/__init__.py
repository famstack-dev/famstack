"""Shared by `find`, `card`, `look`, `links`, `topic`, `person show` and `check-format`: the graph of the family memory.

It is also the one home of the audience for every memory command that takes `--audience`.
It parses the option the same way for all of them.
The memory's one rule decides which cards the people who listen may read (`stack.cards.audience.readable`).

    take_audience(["gift", "--audience", "bart"])   (["gift"], frozenset({"bart"}))
    may_read("marge/notes/gift.md", {"bart"}, config)   False
    scopes_for({"marge"}, config)                   ["family/", "marge/"]

SAFETY: None is the admin's view and reads every page.
A command gets it only when no `--audience` was given at all.
An empty `--audience` is an empty audience, which reads only the shared pages.
"""

from __future__ import annotations

from pathlib import Path

from ...graph import PICTURE_TYPES, Graph, load_graph, media_file, person_slug, readable
from ...lib import topic_cards, vault_path_for
from .shared_bucket import shared_bucket

# `person_slug`, `media_file` and `PICTURE_TYPES` are the graph's, passed on to the commands that read them.
__all__ = ["PICTURE_TYPES", "graph_for", "may_read", "media_file", "person_slug", "scopes_for",
           "take_audience", "topics_for"]


# Who will see the answer: `--audience marge` or `--audience bart,homer`. Only
# what they may all read is in the graph (`stack.cards.audience.readable`).
def take_audience(args: list[str]) -> tuple[list[str], frozenset[str] | None]:
    """`args` without `--audience <people>`, and the audience it named (None: not given)."""
    args = list(args or [])
    if "--audience" not in args:
        return args, None
    i = args.index("--audience")
    value = args[i + 1] if i + 1 < len(args) else ""
    del args[i:i + 2]
    return args, frozenset(p.strip().lower() for p in value.split(",") if p.strip())


def graph_for(config, audience: frozenset[str] | None = None) -> Graph | None:
    data_dir = (config or {}).get("data_dir")
    if not data_dir:
        return None
    vault = vault_path_for(Path(data_dir))
    if not vault.exists():
        return None
    return load_graph(vault, audience=audience, shared_bucket=shared_bucket(config))


def may_read(rel: str, audience: frozenset[str] | None, config) -> bool:
    """Whether everyone in `audience` may read the vault path `rel`. None reads all."""
    return audience is None or readable(rel, audience, shared_bucket=shared_bucket(config))


def topics_for(audience: frozenset[str] | None, config) -> list[str]:
    """The path of each topic card that `audience` may read (`family/camping/topic.md`).

    The paths are sorted. An older memory can keep a topic's card as `about.md` (`stack.topics.topic_cards`).
    It opens the topic cards alone, because the agent asks for the topics before each answer.
    """
    data_dir = (config or {}).get("data_dir")
    if not data_dir:
        return []
    cards = topic_cards(vault_path_for(Path(data_dir)), shared_bucket=shared_bucket(config))
    # SAFETY: a topic that the audience may not read is not named either.
    return sorted(card.path for card in cards if may_read(card.path, audience, config))


def scopes_for(audience: frozenset[str] | None, config) -> list[str] | None:
    """The vault folders `audience` may read, as `search_memory`'s scopes. None: all.

    The candidates are the shared folder and each listener's own. The rule
    keeps a listener's folder only when that listener is the whole audience.
    """
    if audience is None:
        return None
    candidates = sorted({shared_bucket(config), *audience})
    return [f"{bucket}/" for bucket in candidates if may_read(f"{bucket}/page.md", audience, config)]
