"""familiar has one front door: the package itself.

An adapter (the Matrix bot, a browser channel, a test) builds an agent from
what `import familiar` gives:

- the composition root and the Agent
- the ports it implements and the types it passes
- the plugin interface
- the parts an adapter reuses: the OpenAI-compatible model client, the
  command table and the status lines
- the typed tool, for a tool of the adapter's own
- more parts an adapter reuses: the lists and the read feedback

These tests pin that surface. A name added to it or dropped from it is
then a decision, not a side effect.
"""

from __future__ import annotations

from .paths import FAMILIAR  # noqa: F401  (puts familiar on the path)

from stacklets.agent import familiar

PUBLIC = {
    "build_agent", "Settings", "Agent",
    "Model", "CommandRunner", "Speaker", "ContextSource", "Channel",
    "FindPeople", "Lists", "Ports",
    "Message", "Turn", "TurnResult", "TurnFailed", "Change", "ThreadRoot",
    "Plugin",
    "OpenAIModel", "as_data_url",
    "CommandTable", "StatusLines", "StatusLine",
    "TypedTool", "Result",
    "Feedback", "LANGUAGES",
}


def test_the_package_names_exactly_its_public_api():
    assert set(familiar.__all__) == PUBLIC


def test_every_public_name_is_the_one_its_module_defines():
    from stacklets.agent.familiar.agent import agent, assembly, settings
    from stacklets.agent.familiar.kernel import language, plugins, ports, types
    from stacklets.agent.familiar.model import images, model
    from stacklets.agent.familiar.presence import status_lines
    from stacklets.agent.familiar.sessions import feedback
    from stacklets.agent.familiar.toolbox import commands, tools

    homes = {"build_agent": assembly, "Settings": settings, "Agent": agent,
             **{n: ports for n in ("Model", "CommandRunner", "Speaker", "ContextSource",
                                   "Channel", "FindPeople", "Lists", "Ports")},
             **{n: types for n in ("Message", "Turn", "TurnResult", "TurnFailed", "Change",
                                   "ThreadRoot")},
             "Plugin": plugins, "Feedback": feedback, "LANGUAGES": language, "CommandTable": commands,
             "TypedTool": tools, "Result": tools,
             **{n: status_lines for n in ("StatusLine", "StatusLines")}}
    for name, module in homes.items():
        assert getattr(familiar, name) is getattr(module, name), name
    assert familiar.OpenAIModel is model.Model
    assert familiar.as_data_url is images.as_data_url
