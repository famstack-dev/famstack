"""Plugins: what the agent can do besides answering, switched on in the settings.

The loop answers. A plugin adds something around it, and the loop works
the same without any. Stacky has four plugins: the status line in the
chat, the persona, `aloud` and voice mode. `aloud` speaks the answer when
asked. Voice mode speaks every turn of a voice room
(`familiar.presence.voice_mode`).

A plugin hears every turn and decides itself which turns it acts on.
Voice mode acts only on a voice room's turn, `aloud` only outside one. A
plugin overrides the hooks it needs. The points it can hook into follow pi's extension events
(`packages/coding-agent/docs/extensions.md`) where pi has one:

    plugins = Plugins([StatusLinePlugin(bot, lines), Personality(persona), VoiceMode(say, lines)])
    result = await run_turn(model, tools, prompt, conversation, turn, plugins=plugins)

One turn, "Put donuts on the shopping list.", as the plugins hear it:

    agent_start(turn)                                     voice mode asks for "Will do."
    tool_execution_start(reply, turn)                     memory list add groceries Donuts
    tool_result("stack", "added Donuts ...", turn)        what the model will read
    message_end("Donuts are on it now.", turn) -> answer  a rewrite (the persona)
    answer_ready(answer, turn) -> spoken                  voice mode says it
    agent_end(result, turn)

- `system_section()`: text added to the system prompt (pi:
  `before_agent_start`). It must be the same for every room and every turn,
  because the system prompt is served from the engine's cache.
- `agent_start(turn)`: the turn begins, before the model is asked (pi:
  `agent_start`). Must return quickly.
- `tool_execution_start(reply, turn)`: the model asked for tools. They are
  about to run. Must return quickly.
- `tool_result(name, text, turn)`: change what a tool returned before the
  model reads it.
- `told(sentence, turn)`: the runtime tells a sentence before the answer.
  It is a courtesy, or at the end a failure the model did not repair. The
  failure comes with the changes that worked when no model text confirms
  them (`familiar.toolbox.changes`). It is part of the answer. A plugin that speaks
  says it.
- `message_end(answer, turn)`: change the model's answer before it goes
  out (pi: `message_end`). The answer is "" when a failure is the answer. Plugins rewrite
  in the order they are listed.
- `answer_ready(answer, turn)`: the answer as it goes out, after every
  rewrite. A plugin that speaks says it now and returns True. Nothing is
  spoken earlier, for two reasons. Text written next to a command could
  claim what the command then failed to do. A rewrite after speaking made
  the house hear the answer twice.
- `agent_end(result, turn)`: the turn is over.

A failing plugin never fails a turn: its error is logged and skipped.
"""

from __future__ import annotations

import logging

from typing_extensions import override

__all__ = ["Plugin", "Plugins"]

_log = logging.getLogger("agent.plugins")


class Plugin:
    """A plugin's hooks. Each hook does nothing, and a plugin overrides the ones it needs.

        class Shouting(Plugin):
            name = "shouting"

            @override
            async def message_end(self, answer, turn):
                return answer.upper()
    """

    name = "plugin"

    def system_section(self) -> str:
        """Text for the system prompt. It is the same for every turn."""
        return ""

    async def agent_start(self, turn) -> None:
        """The turn begins."""
        return None

    async def tool_execution_start(self, reply, turn) -> None:
        """The model asked for tools, and they are about to run."""
        return None

    def tool_result(self, name: str, text: str, turn) -> str:
        """What a tool returned, as the model will read it."""
        return text

    async def moved_to_background(self, line: str, turn) -> bool:
        """The turn is slow and goes on in the background: `line` says so in the
        room. True when this plugin wrote it there. From here on, a plugin
        says nothing more about the turn's progress."""
        return False

    async def told(self, sentence: str, turn) -> None:
        """The runtime told what a change did."""
        return None

    async def message_end(self, answer: str, turn) -> str:
        """The model's answer, rewritten or as it is."""
        return answer

    async def answer_ready(self, answer: str, turn) -> bool:
        """The answer goes out. True when this plugin spoke it."""
        return False

    async def agent_end(self, result, turn) -> None:
        """The turn is over."""
        return None


class Plugins(Plugin):
    """The plugins switched on, as one plugin: each hook calls theirs in the
    order they were listed.

        plugins = Plugins([Personality(persona), VoiceMode(say, lines)])
        plugins.system_sections()     # "\\n## How I sound\\n...\\n## Your answers are heard\\n..."
    """

    name = "plugins"

    def __init__(self, plugins: list[Plugin] | None = None):
        self.plugins = list(plugins or [])

    def system_sections(self) -> str:
        """Every plugin's prompt section, each on its own lines."""
        return "".join(f"\n{s.strip()}\n" for s in (_safe(m, "system_section", m.system_section)
                                                    for m in self.plugins) if s)

    @override
    async def agent_start(self, turn) -> None:
        for m in self.plugins:
            await _safe_async(m, m.agent_start(turn))

    @override
    async def tool_execution_start(self, reply, turn) -> None:
        for m in self.plugins:
            await _safe_async(m, m.tool_execution_start(reply, turn))

    @override
    def tool_result(self, name: str, text: str, turn) -> str:
        for m in self.plugins:
            text = _safe(m, "tool_result", lambda: m.tool_result(name, text, turn)) or text
        return text

    @override
    async def moved_to_background(self, line: str, turn) -> bool:
        written = False
        for m in self.plugins:
            written = bool(await _safe_async(m, m.moved_to_background(line, turn))) or written
        return written

    @override
    async def told(self, sentence: str, turn) -> None:
        for m in self.plugins:
            await _safe_async(m, m.told(sentence, turn))

    @override
    async def message_end(self, answer: str, turn) -> str:
        for m in self.plugins:
            answer = await _safe_async(m, m.message_end(answer, turn)) or answer
        return answer

    @override
    async def answer_ready(self, answer: str, turn) -> bool:
        spoken = False
        for m in self.plugins:
            spoken = bool(await _safe_async(m, m.answer_ready(answer, turn))) or spoken
        return spoken

    @override
    async def agent_end(self, result, turn) -> None:
        for m in self.plugins:
            await _safe_async(m, m.agent_end(result, turn))


# ── Keeping a failing plugin from failing the turn ────────────────────────

def _safe(plugin, hook, call):
    try:
        return call()
    except Exception:
        _log.exception("plugin %s failed in %s; skipped", plugin.name, hook)
        return None


async def _safe_async(plugin, awaitable):
    try:
        return await awaitable
    except Exception:
        _log.exception("plugin %s failed; skipped", plugin.name)
        return None
