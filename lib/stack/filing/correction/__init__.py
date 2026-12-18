"""stack.filing.correction: how a filed card is corrected.

A person corrects a card with a reply in the chat. The correction runs
in three steps (`split`): the model names what the replies change, plain
code applies it, and the model writes the text again only when a fact in
it is wrong. This package holds that logic without chat or I/O, because
the archivist bot and the commands share it.

| Module | What it holds |
|---|---|
| `split` | the one runner of the three steps, which every card kind calls |
| `extract` | step 1: the messages for the model and its answer as field changes |
| `apply` | step 2: the field changes applied in plain code |
| `rewrite` | step 3: the text with a wrong fact fixed |
| `changes` | the card's fields after a correction, with one guard for tags and people |
| `note` | a corrected note's or summary card's reading, from the result |
| `document` | a document's correction and the classification after it |
| `chain` | what a correction thread holds |
"""
