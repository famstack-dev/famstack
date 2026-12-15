"""split: a correction in three steps, the one runner every card kind calls.

    corrected = await correct(classifier, card, ["Marge: nicht Bart, Lisa"],
                              said="nicht Bart, Lisa", people=people, kind="note")
    corrected.fields     # the card's title, tags, persons and date after the correction
    corrected.text       # the new text, or None when no fact in it was wrong

```
replies ──► 1 extract ──► FieldChanges ──► 2 apply ──► fields
                (model)          │            (code)
                                 └─ a fact wrong? ──► 3 rewrite ──► text
                                                       (model)
```

1. `extract`: the model names what the replies change, nothing more.
2. `apply`: plain code applies it. A field the replies do not name keeps
   its value.
3. `rewrite`: only when a fact in the card's text is wrong, the model
   writes the text again with that fact fixed.

A question or a reply that confirms the card names no change. The
fields and the text stay. The code holds that whatever the model
answers. When every reply is a question, nothing changes. Step 2
applies only what the replies name (`apply`).

A failed answer writes nothing. When step 1 is unreadable, `correct`
gives None. It also gives None when step 3 is needed and gives no text.
The caller then reports that the correction was not applied.

The code refuses a text of step 3 that misses a new value
(`clean_words.rewrite_problems`). It also refuses a text that loses or
adds a value that the replies do not name. For example, a summary
rewritten to "48 euros." for "48, not 84" loses the rest of the summary.

The card then keeps its text. The fields change as the replies name
them. `CardCorrection.refused` gives the reason. A failed transport
raises to the caller, as for every other model call.

The classifier makes the calls (`correction_changes`, `corrected_text`):
each returns the model's JSON object, or `{}` when the model wrote none.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Protocol

from stack.ai.transcripts import fingerprint
from stack.filing.clean_words import rewrite_problems
from stack.filing.correction.apply import apply_changes, named_facts
from stack.filing.correction.changes import Corrected
from stack.filing.correction.extract import FieldChanges, extract_messages, read_changes
from stack.filing.correction.rewrite import read_text, rewrite_messages
from stack.people import Person

__all__ = ["CardCorrection", "Corrector", "correct"]


class Corrector(Protocol):
    """The two model calls of a correction. The archivist's classifier is one."""

    async def correction_changes(self, messages: list[dict[str, str]]) -> dict: ...

    async def corrected_text(self, messages: list[dict[str, str]]) -> dict: ...


@dataclass(frozen=True)
class CardCorrection:
    """A card after its corrections.

    ``fields``, ``changed`` and ``unknown`` are as in `Corrected`. ``text``
    is the card's new text when a fact in it was wrong, else None: the
    text stays. ``changes`` is what step 1 answered, for the to-dos and
    the fact values. ``template`` names the prompts that made it, for the
    card's sidecar. ``refused`` says why the rewrite was not taken
    (`clean_words.rewrite_problems`), else it is "": the text then stays,
    and the fields change as the replies name them.

        CardCorrection({"title": "BBQ", "persons": ["Lisa"]}, ("persons",), (), None,
                       FieldChanges(persons_add=("Lisa",)), "3f9a01c2")
    """

    fields: dict
    changed: tuple[str, ...]
    unknown: tuple[str, ...]
    text: str | None
    changes: FieldChanges
    template: str
    refused: str = ""


async def correct(corrector: Corrector, card: Mapping, corrections: Sequence[str], *,
                  said: str, people: Sequence[Person] = (),
                  tag_names: Mapping[str, Sequence[str]] | None = None,
                  kind: str = "note", language: str = "",
                  current_list: str | None = None,
                  shown: Mapping | None = None) -> CardCorrection | None:
    """`card` after `corrections`, or None when the model's answer is unreadable.

    ``card`` holds ``title``, ``tags``, ``persons``, ``date`` and
    ``text``, as the room of the correction may see them. ``corrections``
    are the replies with their writer (`Correction.message`), and
    ``said`` their words alone (`stack.cards.events.text_of`). ``people``
    are the person files. The model may pick only their first names.

    ``tag_names``, ``kind``, ``language`` and ``current_list`` are as in
    `extract` and `rewrite`. ``shown`` is the card as the model sees it,
    when its tags have names other than their ids. The changes apply to
    ``card``.
    """
    asked = extract_messages(shown or card, corrections, household=[p.first_name for p in people],
                             kind=kind, current_list=current_list)
    changes = read_changes(await corrector.correction_changes(asked))
    if changes is None:
        return None
    replies = [c.split(": ", 1) for c in corrections]
    if all(reply[-1].rstrip().endswith("?") for reply in replies):
        changes = FieldChanges()
    facts = named_facts(changes.fact_changes, said)
    if changes.fact_changes and not facts:
        changes = replace(changes, content_fact_wrong=False)  # Each wrong fact it gave is unnamed.
    changes = replace(changes, fact_changes=facts)
    fields = {k: v for k, v in card.items() if k != "text"}
    corrected: Corrected = apply_changes(fields, changes, said=said, people=people,
                                         tag_names=tag_names,
                                         writers=[r[0] for r in replies if len(r) == 2])
    text, refused = None, ""
    prompts = [asked[0]["content"]]
    shown = str(card.get("text") or "")
    if changes.content_fact_wrong and shown.strip():
        rewrite = rewrite_messages(shown, corrections, changes.fact_changes, language=language)
        text = read_text(await corrector.corrected_text(rewrite))
        if not text:
            return None
        prompts.append(rewrite[0]["content"])
        if problems := rewrite_problems(shown, text, facts=changes.fact_changes, said=said):
            text, refused = None, "; ".join(problems)
    return CardCorrection(corrected.fields, corrected.changed, corrected.unknown, text,
                          changes, fingerprint(*prompts), refused)
