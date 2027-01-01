"""stack memory card <id> [<id> ...]: cards of the family memory, with their links and history.

    stack memory card topic/camping
    stack memory card diary/b8211de8cb capture/B5o6SGEFyc person/lisa
    stack memory card note-7f3a9c21e4

Several ids open several cards in one call. Together they share the text length of
one card. A card cut short that way shows more when opened alone.

Each card shows its line, where it lives and its last changes (who, when, what).
The cards it links to and the cards that link to it follow.
Then comes the card as its type's renderer writes it (ADR-016 §4).
The chat and the card browser show the same markdown.
With `--json` that markdown is in `rendered`, one per card.

Ids come from `stack memory find`, `stack memory links` or another card.
A card's own `card_id` is one too (ADR-016), and `topic/<id>` opens a topic by the id it has or had.
An id that a card had before (`former_card_ids`) opens the card that has it now and says so.
An id of a card that was removed says when, and by whom.
A version (`@a1b2c3d`) that moved since you last read a card means that the card changed.

    stack memory card edit person-bart --set "description=Rides a skateboard." --as marge

`edit` changes a card's fields through the card write endpoint (`_card_edit.py`).
It takes `--set f=v`, `--add f=v` and `--remove f[=v]`, as the person named by `--as`.

Exit codes: 0 shown, 1 no such card.
"""

from __future__ import annotations

import sys
from pathlib import Path


from ._graph import graph_for, take_audience
from ._graph.shared_bucket import shared_bucket
from .search import card_link
from stack.cards.audience import readable

from ..lib import vault_path_for
from stack.cards import is_card_id, lookup

HELP = "Show cards of the family memory by id, with their links and history; `edit` changes one"

# A result is read again by every later call of a turn: several cards together
# get what one gets, and one alone gets the most the agent's tool passes on.
_TEXT_CHARS_TOGETHER = 3000
_TEXT_CHARS_ALONE = 6000
_LINKS_SHOWN = 10


def run(args, stacklet, config):
    if args[:1] == ["edit"]:
        from . import _card_edit
        return _card_edit.run(args[1:], config)
    args, audience = take_audience(args)
    refs = [a for a in args if not a.startswith("-")]
    if not refs:
        print("usage: stack memory card <id> [<id> ...], as `stack memory find` shows them",
              file=sys.stderr)
        sys.exit(2)
    graph = graph_for(config, audience)
    if graph is None:
        return {"error": "no family memory found; is the memory stacklet installed?"}
    asked: dict[str, str] = {}
    gone: dict[str, str] = {}
    found = []
    for ref in refs:
        card, said = asked_card(ref, graph, config, audience)
        found.append((ref, card))
        if card is not None and said:
            asked[ref] = said
        elif said:
            gone[ref] = said
    missing = [ref for ref, card in found if card is None and ref not in gone]
    cards = [card for _, card in found if card is not None]
    for said in gone.values():
        print(said)
    if not cards:
        if missing:
            print(no_card(missing))
        sys.exit(1)
    alone = len(cards) == 1
    budget = _TEXT_CHARS_ALONE if alone else _TEXT_CHARS_TOGETHER // len(cards)
    rendered = [_rendered(card, graph, config) for card in cards]
    print("\n\n".join(_shown(card, text, graph, config, budget, alone=alone)
                      for card, text in zip(cards, rendered)))
    for said in asked.values():
        print(f"\n{said}")
    if missing:
        print(f"\nNo card {', '.join(map(repr, missing))}.")
    result: dict[str, object] = {"cards": [c.id for c in cards],
                                 "versions": [c.version for c in cards],
                                 "rendered": rendered}
    if asked:
        result["asked"] = asked
    if gone:
        result["gone"] = gone
    return result


def no_card(refs: list[str]) -> str:
    """What a command says when no card has these ids, or none that the audience may read."""
    return f"No card {', '.join(map(repr, refs))}. Find one with `stack memory find <words>`."


def asked_card(ref: str, graph, config, audience):
    """The card `ref` names, and a line to say about how it was found.

    `stack memory source` finds its card this way too.

    A card id is looked up in the memory repo, by the card's id or a former
    one. The card itself comes from the graph, because the graph holds only
    what the audience may read. An id that no card carries any more is
    answered from the history, for an audience that could have read the card.
    """
    if not is_card_id(ref):
        return graph.card(ref), ""
    vault = vault_path_for(Path(config["data_dir"]))
    hit = lookup.find_by_card_id(ref, root=vault)
    if hit is not None:
        card = graph.card(hit.path)
        said = f"Asked for {ref}: an id this card had before; it is {hit.card_id} now." \
            if card is not None and hit.former else ""
        return card, said
    removal = lookup.removal_of(ref, repo=vault)
    if removal is None or (audience is not None
                           and not readable(removal.path, audience, shared_bucket=shared_bucket(config))):
        return None, ""
    return None, (f"Card {ref} is gone: {removal.who} removed it on {removal.day} "
                  f"(@{removal.sha}: {removal.subject}).")


def shown_alone(card, graph, config) -> str:
    """What `stack memory card <id>` prints for one card.

    `stack memory topic <name>` and `stack memory person show <name>` print their card this way too.
    """
    return _shown(card, _rendered(card, graph, config), graph, config, _TEXT_CHARS_ALONE, alone=True)


def _rendered(card, graph, config) -> str:
    """The card's markdown as its type's renderer writes it, in the household's language."""
    language = ((config or {}).get("stack", {}).get("core", {}) or {}).get("language") or "en"
    return graph.rendered(card, language=language).markdown


def _shown(card, text: str, graph, config, budget: int, *, alone: bool) -> str:
    lines = [card.line(), f"file: {card.path}"]
    if link := card_link(card.meta, config):
        lines.append(f"open: {link}")
    for change in card.changes[:3]:
        lines.append(f"changed {change.day} by {change.who} @{change.sha}: {change.subject}")
    lines += _links("links to", card.links_out, graph)
    lines += _links("linked from", card.links_in, graph)
    text = text.strip()
    if len(text) > budget:
        rest = (f"`stack memory card {card.id}` alone shows more" if not alone
                else "not shown")
        text = text[:budget] + f"\n… {len(text) - budget} more characters, {rest}"
    return "\n".join(lines) + "\n\n" + text


def _links(label: str, ids: set[str], graph) -> list[str]:
    if not ids:
        return []
    cards = sorted((graph.cards[i] for i in ids if i in graph.cards),
                   key=lambda c: c.day or "", reverse=True)
    shown = "; ".join(f"{c.id} ({c.title})" for c in cards[:_LINKS_SHOWN])
    more = f"; and {len(cards) - _LINKS_SHOWN} more" if len(cards) > _LINKS_SHOWN else ""
    return [f"{label}: {shown}{more}"]
