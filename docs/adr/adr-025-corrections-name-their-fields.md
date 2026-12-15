# ADR-025: Corrections Name Their Fields

## Status
Proposed. Replaces the card conversation of ADR-018 §7. The field
operations for a person's edits, the check after the model and the rest
of §7 stand.

## Context
A family member corrects a card with a reply in its thread: "nicht Bart,
Lisa", "das war am Dienstag", "Titel: Zeltausflug". ADR-018 §7 asked the
model one question for every card kind, the card conversation. The model
got the card and every correction, and answered the card's fields and
its whole text again.

A small local model drifts when it answers a whole card. It writes a new
title that nobody asked for, drops a tag, or rewrites a sentence that the
correction did not name. The correction matrix
(`tests/e2e/eval/correction_matrix.py`) measures this. It counts a case
as right only when every field of the card is right. The card
conversation got the whole card right in 32 % of the runs on Qwen3.5-9B
and in 46 % on Qwen3.6-35B.

## Decision
A correction runs in three steps, for every card kind
(`stack.filing.correction.split`):

```
replies ──► 1 extract ──► field changes ──► 2 apply ──► fields
              (model)           │              (code)
                                └─ a fact wrong? ──► 3 rewrite ──► text
                                                       (model)
```

1. **Extract.** The model gets the card as filed and the replies with
   their writer. It answers only what the replies change: people to add
   and remove, a new title, a new date, tags to add and remove, and
   whether a fact in the card's text is wrong, with its old and new value.
2. **Apply.** Plain code applies the changes. A field that the answer
   does not name keeps its value. The title follows a changed value that
   it holds ("Barts Zeichnung" becomes "Lisas Zeichnung"). The guard of
   `stack.filing.correction.changes` stays.
3. **Rewrite.** Only when a fact in the text is wrong, the model gets the
   text, the replies and the changed values. It answers the text with
   the fact fixed. A correction of people, a title, a date or a tag makes
   one model call, not two.

These rules apply to every card kind:

- **A question changes nothing.** A question or a reply that confirms the
  card names no change. The fields and the text stay.
- **A failed answer writes nothing.** An answer that is not a JSON
  object, an empty object, or an empty text from a needed rewrite leaves
  the card as it is. The reply says that the card was not changed.
- **No correction, no call.** A rebuild without replies asks the model
  nothing.
- **Empty lists replace nothing.** A person or a tag goes only by an
  explicit remove. A plain list in the answer only adds.
- **Photos and bookmarks are corrected in place.** The photo or the page
  is not read again. Their summary is the text of step 3.
- **A person's edit of the text** is in the text that the card shows. The
  model gets that text in step 1, so the edit stays unless a reply names
  it. A person's field edit is applied as an operation, as in ADR-018 §7.
- **To-dos.** In a topic with a list, step 1 also answers the new to-dos.
  An item is kept only when a correction names one of its words.

## Consequences
- The correction matrix measures the product code. Every case runs
  through the same entry point as the archivist. With three runs of its
  60 cases, the whole card is right in 165 of 180 runs (91.7 %) on
  Qwen3.5-9B and on Qwen3.6-35B. The card conversation got 57 and 83.

  | Path | 9B before | 9B after | 35B before | 35B after |
  |---|---|---|---|---|
  | Document | 24/36 | 30/36 | 30/36 | 36/36 |
  | Note | 33/78 | 78/78 | 53/78 | 78/78 |
  | Photo and bookmark | 0/66 | 57/66 | 0/66 | 51/66 |
- Some cases still fail:
  - Qwen3.5-9B reads "nicht für mich" on a document the wrong way.
  - A correction of the date or of a person can also rewrite a summary
    that names no date or person wrongly.
  - Qwen3.6-35B keeps the person that "Lisa painted it, not Bart"
    removes, when the photo shows that person.
  - Three photo cases expect a word in a form that their filed summary
    does not hold. These fail on every approach.
- A correction of one field cannot change another field, because no
  step answers the other fields.
- A correction about the text costs two model calls instead of one.

## Considered
- **The card conversation** (ADR-018 §7): one question with the whole
  card as the answer. The model drifted on fields that nobody named.
- **A whole new filing for each correction.** It replaced values that
  nobody named.
