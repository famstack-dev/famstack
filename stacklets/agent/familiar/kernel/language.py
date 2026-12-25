"""Language as data: what familiar reads in a message and says itself, per language.

Stacky answers families in German and English, and both are first class
(familiar's `AGENTS.md`, principle 6). No sentence a person hears is
written in Python, and no word list the rules read is either. Each
language has one file, `phrases/<language>.toml`. Its `[[phrase]]`
entries are the fillers (`familiar.presence.fillers`). This module reads the rest:

    [words]     # what the rules read in a message: regular expressions, case ignored
    thanks = ['thanks?(?: a lot| so much)?', 'thx', 'cheers']
    calendar = ['\\b(?:calendar|schedule|appointments?)\\b']

    [format]    # how the runtime puts a name or a list into a sentence
    list = "{name} list"           # a list the family named: "Groceries list"
    and = "and"                    # "milk and eggs"

    [text]      # what the runtime says itself
    cap = "I could not finish that in time. ..."

    LANGUAGES.words("thanks")          # every language's patterns, as one regex part
    LANGUAGES.format("and", "de")      # "und"
    LANGUAGES.text("cap", "fr")        # English: the language has no text of its own

The rules match a message against every language's words at once: a
German household writes "thanks" too. A format or text falls back to
English when the language has none. Because of this, a new language starts
working before it is complete.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

__all__ = ["FALLBACK", "LANGUAGE_NAMES", "LANGUAGES", "PHRASES", "Languages"]

# Where the language files are: one `<language>.toml` each.
PHRASES = Path(__file__).resolve().parents[2] / "phrases"
# The language a format or text falls back to.
FALLBACK = "en"
# A language's name, for prompts that need a name instead of the two-letter code.
LANGUAGE_NAMES = {"de": "German", "en": "English", "fr": "French", "es": "Spanish",
                  "it": "Italian", "nl": "Dutch", "pt": "Portuguese", "pl": "Polish"}


class Languages:
    """The words, formats and texts of every language file in a folder.

        languages = Languages.load(Path("phrases"))
        languages.format("list", "en").format(name="groceries")   # "groceries list"
    """

    def __init__(self, tables: dict[str, dict]):
        self.tables = tables

    @classmethod
    def load(cls, folder: Path = PHRASES) -> Languages:
        """Every `<language>.toml` in `folder`, by its language code."""
        return cls({path.stem: tomllib.loads(path.read_text(encoding="utf-8"))
                    for path in sorted(Path(folder).glob("*.toml"))})

    @property
    def codes(self) -> list[str]:
        """The languages there are files for: ["de", "en"]."""
        return list(self.tables)

    def words(self, name: str) -> str:
        """Every language's patterns for `name` as one alternation, for a regex.

            LANGUAGES.words("calendar")   # "(?:kalender)|(?:termin\\w*)|(?:calendar)|..."
        """
        patterns = [p for table in self.tables.values() for p in table.get("words", {}).get(name, [])]
        return "|".join(f"(?:{p})" for p in patterns) or "(?!)"

    def words_of(self, name: str, language: str) -> list[str]:
        """One language's patterns for `name`."""
        return list(self.tables.get(language, {}).get("words", {}).get(name, []))

    def format(self, name: str, language: str) -> str:
        """A format in `language`, else in English. "" when neither has it."""
        return self._value("format", name, language)

    def text(self, name: str, language: str) -> str:
        """A text the runtime says, in `language`, else in English. "" when neither has it."""
        return self._value("text", name, language)

    def joined(self, items: tuple[str, ...], word: str, language: str) -> str:
        """`items` as a sentence names them, with the format `word` before the last.

            LANGUAGES.joined(("Milk", "Bread", "eggs"), "and", "en")   # "Milk, Bread and eggs"
        """
        if len(items) <= 1:
            return "".join(items)
        return f"{', '.join(items[:-1])} {self.format(word, language)} {items[-1]}"

    def _value(self, table: str, name: str, language: str) -> str:
        for code in (language, FALLBACK):
            value = self.tables.get(code, {}).get(table, {}).get(name)
            if isinstance(value, str):
                return value
        return ""


# The files that ship with familiar, read once.
LANGUAGES = Languages.load()
