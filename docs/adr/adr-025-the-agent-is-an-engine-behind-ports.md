# ADR-025: The Agent Is an Engine Behind Ports

## Status
Accepted. Replaces [ADR-012](adr-012-nanobot-fork.md) (the nanobot fork).

## Context

The agent answers the family in the chat. It runs a loop of model calls and stack commands, and it keeps the prompt
stable for the AI server's cache. That loop does not depend on Matrix, on the memory or on the stack's command line.
The code that connects it to them changes for other reasons than the loop.

The agent stacklet holds both parts:

| Folder | What it holds |
|---|---|
| `familiar/` | The engine: the loop, the prompt, the conversations, the voice. |
| `bot/` | The adapter: Matrix, the host API, the cards API, the speaker. |
| `profiles/stacky/` | The profile: the rules, the persona and the settings of Stacky. |
| `phrases/`, `status/` | What the agent says while it works. The engine reads them next to `familiar/`. |

## Decision

1. **The engine imports no famstack code.** The adapter fills five ports: `CommandRunner`, `Speaker`, `ContextSource`,
   `Channel` and `FindPeople`, which tells who a name means. It gives the engine one OpenAI-compatible address and a model name. The engine imports only its own
   modules, the standard library, `openai`, `yaml`, `PIL` and `typing_extensions`. The test
   `tests/agent/unit/test_engine_imports_no_famstack.py` checks this direction and names each file that breaks it.
2. **The agent runs in its own container.** It reaches the stack through two HTTP contracts: the host API for
   commands, and the memory's cards API for cards. No file of the memory is mounted.
3. **One table says which commands the agent may run.** The table is `stack.agent.commands`. The host API checks each
   line of the agent against it. `stack up agent` writes the offered rows from the same table into the agent's list
   file, with usage, help and documentation. The adapter offers what the list holds and keeps no table of its own. A
   missing or damaged list stops the agent with an error, because a guessed list would offer commands that the API
   refuses.
4. **Speech is one switch.** The list has no `ai say` when speech is off or no AI is set. Then the adapter gives the
   engine no speaker, and the engine speaks nothing.

## Considered

- **A repository of its own for the engine.** One change of a port would then touch two repositories and two
  releases.
- **Core's bot runner.** It starts every bot that was set up once, also when its stacklet is stopped. The agent would
  then answer after `stack down agent`.
- **The Agent Client Protocol.** It has one user for each session and no rooms. The family talks to the agent in rooms
  with several people.

## Consequences

- The engine's tests run without a stack. The adapter's tests run the adapter against local stand-ins of Synapse,
  the AI server and the stack's APIs.
- A byte-for-byte snapshot shows each change of the engine's requests to the model
  (`tests/agent/unit/fixtures/prompt_characterization.json`). A changed byte costs a full prefill on the AI server.
- A command that the admin grants with `[agent] allow` runs at once. The agent is offered it after the next
  `stack up agent`.
