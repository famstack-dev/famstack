"""The people and tags of a card's page, and the pencil that makes them editable.

Every card page shows its people and its tags as chips. A person's chip opens
their page, and a tag's chip opens its topic or a search for it. A reader
sees these rows only.

When the card door lets the device change the card (`door.editor_for`), the page
draws more. The script `static/edit.js` then works with it:

    <article class="sheet card cardedit" data-card="note-5a1b2c3d4e" data-etag="..." ...>
      <button class="pencil">✎</button>                       the pencil, top right
      <div class="field editrow" data-field="tags" data-values='["paint"]'>
        <span class="editchip" data-value="paint">#paint <button class="x">×</button></span>
        <button class="plus">+</button>
      </div>

The "×" and "+" stay hidden until the pencil is tapped. The script sends each
change as the field's whole new list (`PATCH /card/<id>`). `data-values` holds
the field as the card stores it. The page draws no chip for an older `Person:`
tag, and the memory refuses a list that still holds one.

    rows(card, names=names, tones=tones, w=w)                  # a reader's rows
    rows(card, names=names, tones=tones, w=w, editing=True)    # the editable rows
    pencil(w) + script()                                       # only where editing is allowed

Pure: no I/O.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from html import escape

import person_tone
from memory_ui.addresses import asset_address, memory_page, memory_search
from memory_ui.chips import avatar, chip, chip_row, person_name, type_icon

__all__ = ["rows", "pencil", "data", "script"]

# The words that `edit.js` shows, by their key in `words`. The card carries them as `data-` attributes.
_SCRIPT_WORDS = ("saved", "undo", "conflict", "reload", "item_failed", "remove", "edit_card", "done")


def rows(card: Mapping, *, names: Mapping[str, str], tones: dict[str, str], w: dict,
         editing: bool = False) -> str:
    """The card's "People" and "Tags" rows.

    A reader gets each row only when it has a chip. An editor gets both rows
    always, because an empty row is where the first person or tag is added.
    """
    pages = card.get("person_pages") or {}
    people = [(p, name := person_name(p, names), chip(name, lead=avatar(name, person_tone.tone(tones, p)),
                       href=memory_page("person", page) if (page := pages.get(p)) else ""))
              for p in _strings(card.get("persons"))]
    tags = [(tag, f"#{label}", chip(f"#{label}", lead=type_icon("topic", size=11), href=href))
            for tag, label, href in _tags(card)]
    if not editing:
        return (chip_row(w["people"], [c for *_, c in people])
                + chip_row(w["tags"], [c for *_, c in tags]))
    choices = {name: p for p, name in names.items()}
    return (_editable_row(w["people"], "persons", people, _strings(card.get("persons")), w, choices)
            + _editable_row(w["tags"], "tags", tags, _strings((card.get("meta") or {}).get("tags")), w))


def pencil(w: dict) -> str:
    """The pencil that turns the editing on and off, top right on the card."""
    return (f'<button type="button" class="pencil" aria-pressed="false" '
            f'aria-label="{escape(w["edit_card"])}" title="{escape(w["edit_card"])}">✎</button>')


def data(card: Mapping, w: dict) -> str:
    """The card's attributes the script reads: its id, its version and the
    words it shows. They start with a space, to follow the article's class."""
    found = {"data-card": str(card.get("id") or ""), "data-etag": str(card.get("etag") or ""),
             **{f"data-{key.replace('_', '-')}": w[key] for key in _SCRIPT_WORDS}}
    return "".join(f' {k}="{escape(v)}"' for k, v in found.items())


def script() -> str:
    return f'<script type="module" src="{escape(asset_address("edit.js"))}"></script>'


# ── The rows ───────────────────────────────────────────────────────────────

def _editable_row(label: str, field: str, chips: list[tuple[str, str, str]], values: list[str], w: dict,
                  choices: Mapping[str, str] | None = None) -> str:
    """One row an editor changes: each chip with its "×", and the "+" after
    the last. Each chip is (its stored value, its label, its HTML).
    `choices` maps a person's name to their id, for the "+" of people."""
    items = "".join(
        f'<span class="editchip" data-value="{escape(value)}">{html}'
        f'<button type="button" class="x" aria-label="{escape(w["remove"].format(name=shown))}">×</button></span>'
        for value, shown, html in chips)
    picks = f' data-choices="{escape(json.dumps(choices))}"' if choices is not None else ""
    plus = f'<button type="button" class="plus" aria-label="{escape(w["add"])}">+</button>'
    return (f'<div class="field editrow" data-field="{field}" data-values="{escape(json.dumps(values))}"{picks}>'
            f'<p class="label">{escape(label)}</p><div class="chiprow">{items}{plus}</div></div>')


def _tags(card: Mapping) -> list[tuple[str, str, str]]:
    """Each tag the page shows: (the stored tag, its label, the page it opens).

    A topic's id shows as the topic's name. A tag the memory names a topic
    for (`tag_topics`) opens the topic's page. Any other tag opens the
    memory's search for its label, which is what the reader sees on the chip.
    `Person:` tags repeat `persons` and are left out (ADR-017 §4).
    """
    labels = card.get("tag_labels") or {}
    topics = card.get("tag_topics") or {}
    shown = [t for t in _strings((card.get("meta") or {}).get("tags")) if not t.lower().startswith("person:")]
    return [(t, label, memory_page("topic", topic) if (topic := topics.get(t)) else memory_search(label))
            for t in shown for label in [str(labels.get(t, t))]]


def _strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value] if value.strip() else []
    return [str(v) for v in value or [] if str(v).strip()] if isinstance(value, list) else []
