"""clean_words: a note's clean version, the writer's words tidied and checked in code.

A **clean version** is a note's own words, tidied: paragraphs, list items
where the text is a list, and correct spelling and punctuation. It is in
the note's own language. It adds nothing and drops nothing. The card
shows the words below it, as a quote.

People write a note as they type in a chat: one long line, shorthand, no
capitals. A summary of such a note says the same in other words. A note
in its writer's own words therefore gets a clean version instead of a
summary.

The model writes the clean version. This module checks it before the
card is written, because a tidy text without the "200" of "budget max
200" looks complete. The rule is in `problems`:

- Every number and every capitalised name of the note is in the clean
  version.
- The clean version holds no number that the note does not hold.
- A correction can change both. A value that a correction mentions or
  gives counts as the writer's.

A clean version that fails the check is not written. The card then
shows the words alone, and the log names what was lost.

A note with corrections is corrected in three steps
(`stack.filing.correction.split`). A rewritten text gets a shorter form
of the same rule (`kept_rebuilt`). Every number and
name of the words is in it, unless a correction or an edit replaced it.

Every rewrite of a card's text is checked against the text it started
from (`rewrite_problems`). A summary is a text too. The new values must
be in the rewrite. It must lose and add no value that the corrections do
not name.
A rebuild is not refused for its wording (ADR-018 §7).

    >>> kept("ok budget max 200, ask Homer", "Budget: at most 200. Ask Homer.")
    ('Budget: at most 200. Ask Homer.', '')
    >>> kept("ok budget max 200, ask Homer", "Budget: at most 250. Ask Homer.")
    ('', 'lost 200; added 250')
    >>> kept("ok budget max 200, ask Homer", "Budget: at most 250. Ask Homer.",
    ...      corrections="Marge: budget is 250 now")
    ('Budget: at most 250. Ask Homer.', '')

A pasted text keeps the headings it had. `below_the_card` moves them to
level 3 and lower, where no reader takes them for the card's own. A
heading the text did not have is refused.

The module holds pure functions and has no I/O.
"""

from __future__ import annotations

import re

# How a note's words are tidied, as the prompts say it. The capture prompt
# writes a note's first clean version, and a correction's rewrite keeps it.
TIDY = (
    "Fix spelling, punctuation and capitalisation, write chat shorthand and "
    "abbreviations out, split run-on text into short paragraphs, and write a "
    "list as a Markdown list (one item per line, starting with '- ') under a "
    "short intro line when the note has one."
)

# The longest note that gets a clean version, in characters. A typed or
# spoken note is rarely longer. A longer text is usually pasted, and a
# summary serves its reader better than the whole text again.
CLEAN_MAX_CHARS = 2000

# A number on its own, or at the start of a word ("4pm", "2nd"). A number
# after a letter is part of a word ("b4", "mp3"), and the model can write
# that word out.
_NUMBER = re.compile(r"(?<![^\W\d_])\d+")
_WORD = re.compile(r"[^\W\d_]+")
# What may stand between a sentence's end and its first word: spaces,
# list markers, opening quotes and brackets.
_LEAD = " \t-*•\"'(["
_SENTENCE_END = ".!?:\n"
# The card file ends with the words as a quote and the replies under a
# heading. Both are read back from those lines. A clean version with a
# quote line is refused, because it would be read as one.
_QUOTE = re.compile(r"^\s*>", re.MULTILINE)
# The card's readers take a heading of level 1 for the title and one of level
# 2 for a section (`## Sources`). A heading of level 3 or lower is never read
# as the card's own, so a text's own headings sit there.
# CommonMark allows up to three spaces before the marks.
_HEADING = re.compile(r"^[ ]{0,3}(#{1,6})[ \t]+(.*?)[ \t#]*$")
# A line inside a fenced code block is code, whatever it starts with.
_FENCE = re.compile(r"^[ ]{0,3}(```|~~~)")
_HIGHEST_LEVEL = 3


def is_cleanable(words: str) -> bool:
    """Whether a note's words get a clean version: they are not empty and not too long.

        >>> is_cleanable("buy milk b4 sat")
        True
        >>> is_cleanable("x" * 5000)
        False
    """
    return bool(words.strip()) and len(words.strip()) <= CLEAN_MAX_CHARS


def kept(words: str, clean: str, *, corrections: str = "") -> tuple[str, str]:
    """The clean version to file for `words`, and why there is none.

    ``("", "")`` when the model answered none, or when the words need no
    tidying. The card then shows the words once. ``("", reason)`` when
    the clean version fails the check (`problems`). It also fails when it
    holds a heading or a quote line. ``corrections`` is the text of the
    corrections of the note.
    """
    clean = (clean or "").strip()
    if not clean or same_words(words, clean):
        return "", ""
    if why := _structure_problem(words, clean, corrections):
        return "", why
    found = problems(words, clean, corrections=corrections)
    return ("", "; ".join(found)) if found else (below_the_card(clean), "")


def starting_point(words: str, answered: str) -> str:
    """The clean version a rebuild starts from, for a card that shows none.

    ``answered`` is what the capture prompt wrote for the words. A card
    shows no clean version when it only repeats the words with other
    capitals and punctuation (`kept`). A rebuild still starts from that
    tidy text, because the model keeps the shape of the text it gets. A
    text that fails the check is not used. The rebuild then starts from
    the words.

        >>> starting_point("packing:\\ntowels", "Packing:\\n- Towels")
        'Packing:\\n- Towels'
        >>> starting_point("budget max 200", "Budget: at most 250.")
        'budget max 200'
    """
    clean, why = kept(words, answered)
    if clean:
        return clean
    return answered.strip() if answered.strip() and not why else words.strip()


def kept_rebuilt(words: str, clean: str, *, events: str, shown: str = "") -> tuple[str, str]:
    """The rebuilt clean version to file for `words`, and why there is none.

    ``clean`` is the text that the rebuild answered. ``events`` is the
    text of the corrections and edits, one per line
    (`stack.cards.events.text_of`). ``shown`` is the text that the
    rewrite started from. An empty text is refused, because a rewrite
    always answers the whole text. A text that fails
    `rebuild_problems` is refused too. Otherwise the result is as for
    `kept`.

        >>> kept_rebuilt("budget max 200", "Budget: at most 300.",
        ...              events="budget is 250\\nno, 300")
        ('Budget: at most 300.', '')
        >>> kept_rebuilt("budget max 200, ask Homer", "Budget: at most 250.",
        ...              events="budget is 250")
        ('', 'lost Homer')
    """
    clean = (clean or "").strip()
    if not clean:
        return "", "is empty"
    if why := _structure_problem(words, clean, events):
        return "", why
    found = rebuild_problems(words, clean, events=events, shown=shown)
    if found:
        return "", "; ".join(found)
    return ("", "") if same_words(words, clean) else (below_the_card(clean), "")


def rebuild_problems(words: str, clean: str, *, events: str, shown: str = "") -> list[str]:
    """What a rebuilt clean version lost of `words`, or added to them.

    The rule is the rule of the first filing (`problems`), without the
    values that the events replaced. A number or name of the words that
    is not in the clean version is lost, with two exceptions:

    - an event mentions it, for example "5, not 4";
    - the events give a new value of the same kind, and the clean version
      holds it ("the budget is 250 now").

    Several events can change one value in turn. A value that an event
    gives is therefore not required, and one new value excuses every lost
    value of its kind. A number of the clean version that neither the
    words, the events nor the ``shown`` text hold is added. The shown
    text is the text that a rewrite started from. Its values ("9 to 1"
    for "nine to one") are no additions, because the card was filed or
    accepted with them. It excuses no lost value.
    """
    gives_number = any(_has(clean, n) and not _has(words, n) for n in _numbers(events))
    gives_name = bool(_given_names(words, clean, events))
    lost = [*(n for n in dict.fromkeys(_numbers(words))
              if not gives_number and not _has(clean, n) and not _has(events, n)),
            *(n for n in dict.fromkeys(_names(words))
              if not gives_name and not _has(clean, n) and not _has(events, n))]
    added = [n for n in dict.fromkeys(_numbers(clean))
             if not _has(words, n) and not _has(events, n) and not _has(shown, n)]
    return [*(f"lost {t}" for t in lost), *(f"added {n}" for n in added)]


def rewrite_problems(before: str, after: str, *, facts, said: str) -> list[str]:
    """What a correction's rewrite of the text `before` did wrong, as `after`.

    ``facts`` are the fact changes the rewrite was asked for (old and new
    value, `stack.filing.correction.extract.FactChange`). ``said`` is the
    text of the corrections. Three things are wrong:

    - **missed**: a number or name of a fact's new value is not in
      `after`, or no number that the corrections give and `before` lacks
      is. "lamps are 10 dollars, not 5" must give the 10, not the 9 of
      "9 to 1" elsewhere in the text. One of the corrections' numbers is
      enough, because several corrections can change one value in turn
      ("250", then "300").
    - **lost**: a number or name of `before` is not in `after`, and no
      fact's old value and no correction holds it. A summary rewritten
      to "48 euros." for "48, not 84" loses its date and account. A new
      value that the corrections give and `after` holds excuses every
      lost value of its kind, as in `rebuild_problems`. The reason is
      that the model does not always name the facts it changes ("it was
      actually on sunday" replaces the "Saturday").
    - **added**: a number of `after` is in neither `before`, a
      correction nor a fact's new value.

    `before` is the text the rewrite started from. It holds the edits
    that people made, because a value added by hand is the card's own.

        >>> from types import SimpleNamespace as Fact
        >>> rewrite_problems("Lamps are 5 dollars, 9 to 1.", "Lamps are 9 dollars, 9 to 1.",
        ...                  facts=[Fact(old="5", new="10")], said="10 not 5")
        ['missed 10']
        >>> rewrite_problems("Swim on Monday at 4, lane 12.", "Swim on Tuesday.",
        ...                  facts=[Fact(old="Monday", new="Tuesday")], said="it is tuesday")
        ['lost 4', 'lost 12']
    """
    olds = " ".join(f.old or "" for f in facts)
    news = " ".join(f.new or "" for f in facts)
    given = [n for n in dict.fromkeys(_numbers(said)) if not _has(before, n)]
    gives_number = any(_has(after, n) for n in given)
    missed = [t for t in dict.fromkeys([*_numbers(news), *_capitalised(news),
                                        *([] if gives_number else given)])
              if not _has(after, t)]
    gives_name = bool(_given_names(before, after, said))
    lost = [*(n for n in dict.fromkeys(_numbers(before)) if not gives_number
              and not _has(after, n) and not _has(olds, n) and not _has(said, n)),
            *(n for n in dict.fromkeys(_names(before)) if not gives_name
              and not _has(after, n) and not _has(olds, n) and not _has(said, n))]
    added = [n for n in dict.fromkeys(_numbers(after))
             if not _has(before, n) and not _has(said, n) and not _has(news, n)]
    return [*(f"missed {t}" for t in missed), *(f"lost {t}" for t in lost),
            *(f"added {n}" for n in added)]


def below_the_card(clean: str) -> str:
    r"""`clean` with its headings moved so the highest is at level 3.

    Moving is idempotent: a text whose highest heading is at level 3 or
    lower stays as it is, so a rebuild of a filed text does not move it
    again. Levels stay in order, to at most level 6: past it, deeper
    levels merge into level 6. A line in a fenced code block is not a
    heading and stays as it is.

        >>> below_the_card("# Plan\n\n## Packing\n\n- Towels")
        '### Plan\n\n#### Packing\n\n- Towels'
        >>> below_the_card("### Plan")
        '### Plan'
    """
    lines = clean.split("\n")
    found = list(_headings(lines))
    shift = max(0, _HIGHEST_LEVEL - min((m.group(1).__len__() for _, m in found), default=_HIGHEST_LEVEL))
    if not shift:
        return clean
    for at, m in found:
        marks = len(m.group(1))
        lines[at] = lines[at].replace("#" * marks, "#" * min(6, marks + shift), 1)
    return "\n".join(lines)


def _headings(lines: list[str]):
    """Each heading line outside a fenced code block, as (line index, match)."""
    fence = ""
    for at, line in enumerate(lines):
        if opening := _FENCE.match(line):
            fence = "" if fence == opening.group(1) else (fence or opening.group(1))
        elif not fence and (m := _HEADING.match(line)):
            yield at, m


def _structure_problem(words: str, clean: str, extra: str) -> str:
    """Why `clean` has a line that the card would read as its own, or "".

    A quote line is refused. A heading is kept only when the words (or
    their corrections and edits, `extra`) had it.
    """
    if _QUOTE.search(clean):
        return "has a quote line, which the card's own would take it for"
    allowed = {_heading_text(m) for text in (words, extra) for _, m in _headings(text.split("\n"))}
    new = [m.group(2) for _, m in _headings(clean.split("\n")) if _heading_text(m) not in allowed]
    return f"has a heading the note did not have: {new[0]}" if new else ""


def _heading_text(m: re.Match) -> str:
    return " ".join(m.group(2).casefold().split())


def same_words(words: str, clean: str) -> bool:
    """Whether two texts differ only in spacing, case and punctuation.

    A clean version that changed a comma and a capital is not worth a
    second copy of the same words on the card.

        >>> same_words("Bart's dentist moved to Thursday", "bart's dentist moved to thursday.")
        True
    """
    return _letters(words) == _letters(clean)


def problems(words: str, clean: str, *, corrections: str = "") -> list[str]:
    """What the clean version lost of `words`, or added to them.

    The rule uses the sources alone: the note's words and its
    corrections, from replies and refile notes.

    - Every number of the words is in the clean version.
    - Every capitalised word that does not start a sentence is in the
      clean version. In most languages that word is a name.
    - A correction can excuse a lost value. It excuses the value when it
      mentions the old value ("250, not 200").
    - A correction also excuses a lost value with a new value of that
      kind ("the budget is 250 now"). The clean version must hold it. Each new value excuses one lost value, because one new
      amount cannot replace two.
    - Every number of the clean version is in the words or in a
      correction, because the model must not add a number.

    Anything else is a problem, named as `lost <value>` or `added <value>`.
    """
    lost_numbers = [n for n in dict.fromkeys(_numbers(words))
                    if not _has(clean, n) and not _has(corrections, n)]
    lost_names = [n for n in dict.fromkeys(_names(words))
                  if not _has(clean, n) and not _has(corrections, n)]
    # What the corrections bring in, and the clean version carries.
    new_numbers = [n for n in dict.fromkeys(_numbers(corrections))
                   if _has(clean, n) and not _has(words, n)]
    new_names = _given_names(words, clean, corrections)
    lost = lost_numbers[len(new_numbers):] + lost_names[len(new_names):]
    added = [n for n in dict.fromkeys(_numbers(clean))
             if not _has(words, n) and not _has(corrections, n)]
    return [*(f"lost {t}" for t in lost), *(f"added {n}" for n in added)]


# ── Reading the words ─────────────────────────────────────────────────


def _numbers(text: str) -> list[str]:
    return _NUMBER.findall(text)


def _names(text: str) -> list[str]:
    """The capitalised words of `text` that do not open a sentence or a line."""
    names = []
    for m in _WORD.finditer(text):
        word = m.group()
        if len(word) > 1 and word[0].isupper() and not _opens_sentence(text, m.start()):
            names.append(word)
    return names


def _capitalised(text: str) -> list[str]:
    """Every capitalised word of `text`, also one that opens it ("Lisa")."""
    return [m.group() for m in _WORD.finditer(text) if len(m.group()) > 1 and m.group()[0].isupper()]


def _given_names(words: str, clean: str, corrections: str) -> list[str]:
    """The names a correction brings in, whatever case the person typed.

    People write corrections in lower case on a phone ("it was actually
    on sunday"). A word is a new name when the clean version writes it
    with a capital inside a sentence, the corrections hold it in any case,
    and the words do not hold it. A word that only opens a sentence or a
    line is no name.
    """
    return [n for n in dict.fromkeys(_names(clean))
            if _has(corrections, n) and not _has(words, n)]


def _opens_sentence(text: str, at: int) -> bool:
    before = text[:at].rstrip(_LEAD)
    return not before or before[-1] in _SENTENCE_END


def _has(text: str, token: str) -> bool:
    """Whether `token` stands in `text` as a word of its own, in any case."""
    if not text or not token:
        return False
    edge = r"(?<!\d)" if token.isdigit() else r"(?<!\w)"
    tail = r"(?!\d)" if token.isdigit() else r"(?!\w)"
    return re.search(edge + re.escape(token) + tail, text, re.IGNORECASE) is not None


def _letters(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold()))
