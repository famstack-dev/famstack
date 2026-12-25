"""Claims: whether an answer says that something was changed, or will be.

Without thinking, a local model often says "Skyr is ticked" and calls no
command. The person then believes it, and the list is wrong. This module
reads the answer's text. `Changes.disprove` compares it with what the
turn's commands did, and the loop sends a false claim back.

    claims_change("Skyr is ticked off.")               # True
    claims_change("I'll add butter to the list.")      # True: a promise that nothing keeps
    claims_change("Skyr is still on the list.")        # False: what a list holds
    claims_change("Shall I put butter on the list?")   # False: a question

The patterns are data, in each language's file (`claim`, `promise`,
`no_claim`, `condition` and `question` in `phrases/<language>.toml`). They
cover the plain forms only. A wrong match costs one model call. A report
such as "The dentist is scheduled for Tuesday" can match, because its words
are those of a claim.

A question, a denial or a condition excludes only its own clause. "Skyr is
ticked off, anything else?" is therefore still a claim. A promise also
falls with a condition anywhere before it, because commas can split the
condition: "If you give me the day, time and place, I'll add it". A
condition after the promise counts only right after it: "I'll add it, once
I know the day".
"""

from __future__ import annotations

import re

from ..kernel import LANGUAGES

__all__ = ["claims_change"]


def _pattern(name: str) -> re.Pattern[str]:
    """Every language's words for `name` as one pattern, case ignored."""
    return re.compile(LANGUAGES.words(name), re.I)


_CLAIM, _PROMISE = _pattern("claim"), _pattern("promise")
_NO_CLAIM, _QUESTION = _pattern("no_claim"), _pattern("question")
_CONDITION = _pattern("condition")
_OPENS_CONDITION = re.compile(rf"^\W*(?:{LANGUAGES.words('condition')})", re.I)

_SENTENCE_END = re.compile(r"(?<=[^\d][.!?])\s+|(?<=\d[!?])\s+|\n+")
# After a digit, a period can end the sentence ("at 10. Anything else?") or belong to
# a date ("am 2. Juni"). It ends a clause only, because clauses are read together again.
_CLAUSE_END = re.compile(r"[,;:]\s+|\s+[-–—]\s+|(?<=\d\.)\s+(?=[^\W\d_a-zäöü])")


def claims_change(text: str) -> bool:
    """Whether a sentence of `text` says that something was changed, or will be.

    Questions, denials and conditions are left out. An earlier change is left
    out only when "already", "bereits" or "schon" marks it. "I added it
    yesterday" counts as a claim.

    >>> claims_change("Joghurt ist abgehakt, noch etwas?")
    True
    >>> claims_change("Once I know the day, I'll add it to the calendar.")
    False
    """
    return any(_sentence_claims(s) for s in _SENTENCE_END.split(text.replace("’", "'")))


def _sentence_claims(sentence: str) -> bool:
    clauses = _CLAUSE_END.split(sentence)
    if re.search(r"\?\W*$", sentence):
        clauses = _before_the_question(clauses)
    said = [not _NO_CLAIM.search(c) and not _CONDITION.search(c) for c in clauses]
    conditional = [bool(_OPENS_CONDITION.search(c)) for c in clauses]
    promised = [ok and not any(conditional[:n + 2]) for n, ok in enumerate(said)]
    return any(_CLAIM.search(part) for part in _joined(clauses, said)) \
        or any(_PROMISE.search(part) for part in _joined(clauses, promised))


def _before_the_question(clauses: list[str]) -> list[str]:
    """The clauses before the question of a sentence that asks: up to the first one
    that starts like a question, and never the last."""
    start = next((n for n, c in enumerate(clauses) if _QUESTION.search(c)), len(clauses))
    return clauses[:min(start, len(clauses) - 1)]


def _joined(clauses: list[str], kept: list[bool]) -> list[str]:
    """The kept clauses, neighbours joined, because a claim can span a list of items.

    >>> _joined(["Ich habe Butter", "Eier und Milch hinzugefügt", "sonst nichts"], [True, True, False])
    ['Ich habe Butter, Eier und Milch hinzugefügt']
    """
    parts: list[list[str]] = [[]]
    for clause, keep in zip(clauses, kept):
        if keep:
            parts[-1].append(clause)
        else:
            parts.append([])
    return [", ".join(part) for part in parts if part]
