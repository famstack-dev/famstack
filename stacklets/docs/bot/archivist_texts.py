"""archivist_texts: the archivist's words in the chat, in the household language.

    from .archivist_texts import t, HELP_COMMANDS

    t("de", "scan_started", sender="Marge")   # the German "scan started" line
    "hilfe" in HELP_COMMANDS                   # True

Every sentence the archivist posts is a key in `messages/archivist.yml`,
one table per language. A missing German key falls back to the English one,
so a reply never fails on a missing translation. The words people type
(`help`, `(`, `fertig`) live here beside the replies.
"""

from pathlib import Path

import yaml

from stack.ai.language import LANGUAGES, language_name

from .pipeline import DEFAULT_LANGUAGE, SOURCE_LANGUAGE

__all__ = ["HELP_COMMANDS", "MESSAGES", "SCAN_BEGIN", "SCAN_END", "entries_option", "language_option", "t"]


# ── Commands people type ────────────────────────────────────────────────────

# Open and close a multi-page scan; the closer also takes a caption.
SCAN_BEGIN = {"scan", "("}
SCAN_END = {"done", "fertig", ")"}

HELP_COMMANDS = {"help", "hilfe", "?"}


# ── Translations ─────────────────────────────────────────────────────────────

MESSAGES = yaml.safe_load(
    (Path(__file__).parent / "messages" / "archivist.yml").read_text(encoding="utf-8"),
)


def t(lang: str, key: str, **kwargs) -> str:
    """The message `key` in `lang`, filled with `kwargs`.

    Falls back to English when the language or the key is missing, and to
    the key itself when English lacks it too.

        t("en", "no_active_scan")   # the English "no scan is open" line
    """
    lang_msgs = MESSAGES.get(lang, MESSAGES["en"])
    text = lang_msgs.get(key, MESSAGES["en"].get(key, key))
    if kwargs:
        text = text.format(**kwargs)
    return text.rstrip("\n")


def entries_option() -> dict:
    """The `!config entries` entry: `single` files each message of a topic
    room at once, `grouped` files what a person sends in a row as one entry.

        entries_option()["default"]   # "single"
    """
    return {"default": "single",
            "describe": {value: {lang: t(lang, f"entries_{value}") for lang in MESSAGES}
                         for value in ("single", "grouped")}}


def language_option(household: str) -> dict:
    """The `!config language` entry: the household language by default,
    any listed language, or the language of the source. Each description is
    a table by language (`stack.bot.microbot.in_language`).

        language_option("de")["default"]   # DEFAULT_LANGUAGE
    """
    def name(code: str, lang: str) -> str:
        # A language's table may name languages in `language_names`; else English.
        return MESSAGES[lang].get("language_names", {}).get(code, language_name(code))

    describe = {
        DEFAULT_LANGUAGE: {lang: t(lang, "language_household", name=name(household, lang))
                           for lang in MESSAGES},
        SOURCE_LANGUAGE: {lang: t(lang, "language_source") for lang in MESSAGES},
    }
    describe.update({code: {lang: name(code, lang) for lang in MESSAGES} for code in LANGUAGES})
    return {"default": DEFAULT_LANGUAGE, "describe": describe}
