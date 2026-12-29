"""The shared prompt and the prompt cache that keeps it warm.

Every room sees the same system prompt and the same tools. Because of
this, the AI server can serve that prefix from its cache
(`familiar.cache.prompt_cache`). `prompt_cache_for` writes that prompt
once, as the table shows. Then it makes the prompt cache around it.

| Part of the prompt | From |
|---|---|
| the rules | the profile's `AGENTS.md`, with the bot's name and language |
| the skills | the catalog of the profile's and the stacklets' skills |
| the use of the commands | `Settings.command_docs` |
| the typed tools' own lines | `Tools.prompt` |
| the plugins' sections | `Plugins.system_sections` |
| the tools | the offer's schemas (`familiar.agent.capabilities`) |

    cache = prompt_cache_for(settings, ports, offer, plugins, conversations)
    await cache.start()      # calibrates with the shared context, then warms the rooms

The command docs are part of the rules. They are not part of the shared
context, because they must stay when the context source is down.
"""

from __future__ import annotations

from ..cache import PromptCache
from ..kernel import LANGUAGE_NAMES, LANGUAGES, Plugins, Ports
from ..sessions import Conversations, Prompt
from ..toolbox import Skills
from .capabilities import Capabilities
from .settings import Settings

__all__ = ["prompt_cache_for", "rules_of"]


def prompt_cache_for(settings: Settings, ports: Ports, offer: Capabilities, plugins: Plugins,
                     conversations: Conversations) -> PromptCache:
    """The prompt cache for the shared prompt, with the settings' history budgets.

    Reads the profile's `AGENTS.md`. Makes no request: the cache calibrates
    on `start`.

        prompt_cache_for(settings, ports, offer, Plugins([]), conversations).prompt.tools
        # the offer's tool schemas
    """
    prompt = Prompt(tools=offer.tools.schemas,
                    system=rules_of(settings, offer.skills) + offer.tools.prompt
                    + plugins.system_sections())
    return PromptCache(
        ports.model, prompt, settings.records, context=ports.context, busy=conversations.busy,
        namespace=conversations.namespace, tool=settings.tool,
        budget=settings.history_budget_tokens, limit=settings.history_limit_tokens,
        quiet=settings.quiet_seconds, wait_seconds=settings.context_wait_seconds,
        commit=settings.commit)


def rules_of(settings: Settings, skills: Skills) -> str:
    """The bot's rules from its profile, then its skills and the use of its commands.

    `__AGENT_NAME__`, `__LANGUAGE__` and `__REMINDER__` in `AGENTS.md` become
    the bot's name, the household's language and its word for a reminder.

        rules_of(Settings(records=tmp, profile=Path("profiles/stacky"), name="Max",
                          language="de"), skills)
        # the profile's AGENTS.md with "Max" and "German", then "## Skills" and the catalog
    """
    rules = (settings.profile / "AGENTS.md").read_text(encoding="utf-8")
    rules = rules.replace("__AGENT_NAME__", settings.name)
    # The household's language tells the model what to expect, because the
    # prompts carry no example phrasings of their own.
    rules = rules.replace("__LANGUAGE__", LANGUAGE_NAMES.get(settings.language, settings.language)
                          or "more than one language")
    # In some languages this word also means a memory (German "Erinnerung").
    # Without the word in the rules, the model searches the family's memory for a reminder.
    rules = rules.replace("__REMINDER__", LANGUAGES.text("reminder_word", settings.language))
    catalog = skills.catalog()
    rules += (f"\n## Skills\n\nOpen one with `{settings.tool} skill <name>` when the task needs it.\n\n"
              + catalog + "\n" if catalog else "")
    return rules + ("\n## How the commands are used\n" + "\n".join(settings.command_docs) + "\n"
                    if settings.command_docs else "")
