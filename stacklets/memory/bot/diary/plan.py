"""Which files a compile writes to the diary tree, and which it leaves alone.

    plan(existing, cards, bucket="family", complete=True)   # Plan(writes, deletes, removed, kept)
    same_sources(before, card)   # was the card made from the entry as it is?
    cards_on_file(existing)      # entry id -> (path, Card)

A compile writes a card again only when its entry changed or `--rebuild`
asks for it. It removes a card whose entry is gone only after a complete
read of the room. A card with a change in its record stays, because
that change holds the family's words.
The cards it writes carry the changes people recorded
(`stack.cards.record.apply`). A card whose header does not parse is not on file.
The compile never writes over its path, because a person broke it and it
stays as they left it.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field, replace

from stack.cards import new_card_id
from stack.cards.sources import NOTE, sidecar_path

from .card import DIARY_TYPE, Card, card_path, files, header_on_file, parse

# ── Which files a compile writes ──────────────────────────────────────


@dataclass
class Plan:
    """What a compile does to the vault's diary tree.

    `writes` maps a path to its new content. A card and its sidecar are
    always together. `deletes` lists the files to remove. `removed` lists
    the cards among them whose entry is gone from the room. `kept` lists
    the cards whose entry is gone but which a person changed: they stay.
    """

    writes: dict[str, str] = field(default_factory=dict)
    deletes: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)


def _plain(text: str) -> str:
    return " ".join(text.split())


def same_sources(before: Card, card: Card) -> bool:
    """Whether `before` was made from the entry `card` is made from now:
    the same messages, the same words and the same replies.

    Only what the room says counts: the ids of the messages and replies,
    the entry's words and the replies' words. Whitespace does not count
    (an editor or an older release may have wrapped them), and neither
    does what a migrated card could not record: a reply's time, or which
    of a recording's two halves held which words.
    """
    def ids(c: Card) -> list[str]:
        return [s.id for s in c.sources if s.role != NOTE]
    return (list(dict.fromkeys(ids(before))) == list(dict.fromkeys(ids(card)))
            and _plain(before.body) == _plain(card.body)
            and [(w, _plain(t)) for w, t in before.replies]
            == [(w, _plain(t)) for w, t in card.replies])


def cards_on_file(existing: "dict[str, str]") -> "dict[str, tuple[str, Card]]":
    """The diary cards among `existing` (path to text, cards and their
    sidecars), by entry id: (path, card as read). A card whose header does
    not parse is left out and named on stderr (`header_on_file`)."""
    on_disk: dict[str, tuple[str, Card]] = {}
    for path, text in existing.items():
        if not path.endswith(".md"):
            continue
        header = header_on_file(path, text)
        if header is None or header.get("type") != DIARY_TYPE:
            continue
        card = parse(text, existing.get(sidecar_path(path), ""))
        if card.entry_id:
            on_disk[card.entry_id] = (path, card)
    return on_disk


def plan(existing: "dict[str, str]", cards, *, bucket: str,
         complete: bool, rebuild: bool = False) -> Plan:
    """Compare the vault's diary files with a compile's cards.

    `existing` maps each diary file in the vault, card or sidecar, to its
    content. Cards are matched by `entry_id`, not by path. A card whose
    day changed is moved and keeps its card id. A card new to the vault
    gets its id here. `complete` says the compile read the whole room.
    Only then does a card with no entry mean its messages are gone.

    A card on file is rewritten only when its entry changed, or with
    `rebuild`. An entry changes when a message joined it, its words were
    edited or a reply came (`same_sources`). Everything else on a card is
    the model's reading. New prompts or a new vocabulary are no reason to
    rewrite what a family has been reading. The changes people recorded on
    a card go on the card that is written (`stack.cards.record.apply`).
    """
    cards = list(cards)  # read twice below: once to plan, once to find what is gone
    on_disk = cards_on_file(existing)
    out = Plan()
    for card in cards:
        _plan_card(out, card, on_disk.get(card.entry_id, ("", None)), existing,
                   bucket=bucket, rebuild=rebuild)
    if complete:
        seen = {card.entry_id for card in cards}
        _plan_gone(out, {e: pair for e, pair in on_disk.items() if e not in seen}, existing)
    return out


def _plan_card(out: Plan, card: Card, on_file: "tuple[str, Card | None]",
               existing: "dict[str, str]", *, bucket: str, rebuild: bool) -> None:
    """Add to `out` what one compiled card does to the files: written when
    it is new, its entry moved on or `rebuild` asks; moved when its day
    changed."""
    path = card_path(card, bucket=bucket)
    old_path, before = on_file
    card = replace(card, card_id=(before.card_id if before else "") or card.card_id
                   or new_card_id(DIARY_TYPE, path))
    written = files(card, bucket=bucket)
    if before is None:
        # Any file at the new card's path that was not read as a diary card
        # (a header a person broke, a type changed by hand) is a person's.
        # Writing would replace it, so the card is not written and the path
        # is named, as `header_on_file` names a header that does not parse.
        if path in existing:
            print(f"[diary] {path}: not read as a diary card, left as it is",
                  file=sys.stderr)
        else:
            out.writes.update(written)
        return
    if not rebuild and same_sources(before, card):
        return
    if old_path != path:
        out.deletes += _pair_on_file(old_path, existing)
        out.writes.update(written)
    else:
        out.writes.update({p: t for p, t in written.items() if existing.get(p) != t})


def _plan_gone(out: Plan, gone: "dict[str, tuple[str, Card]]",
               existing: "dict[str, str]") -> None:
    """Add to `out` the cards on file whose entry is gone: removed with
    their records, or kept when their record holds a person's change."""
    for path, card in gone.values():
        if card.changes:
            out.kept.append(path)
            continue
        out.removed.append(path)
        out.deletes += _pair_on_file(path, existing)


def _pair_on_file(path: str, existing: "dict[str, str]") -> list[str]:
    """The card at `path` and its sidecar, as far as they are on file."""
    return [p for p in (path, sidecar_path(path)) if p in existing]
