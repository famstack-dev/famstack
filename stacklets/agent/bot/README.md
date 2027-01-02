# The family agent on familiar

A MicroBot with a small tool loop, built for a local model: the adapter
between the stack and the agent's engine. It answers as the agent
stacklet's account, with Stacky's profile (`profiles/stacky/`). The engine
it builds on is the `familiar` package next to this folder, whose front
door (`familiar/__init__.py`) maps its packages. The bot imports the engine
only through that front door (ADR-025).

## A message, end to end

```
Matrix room ─▶ MicroBot drain (timeline is the queue, one room after another)
   │  addressed? (direct chat, or by name / mention in a group room)
   ▼
matrix_events.py  MatrixEvents._on_message
   │  person   = the Matrix sender (vault slug)
   │  key      = room, or room/thread
   │  ready?   Warmer.ready: compact when due (over the limit, or the budget and
   │           quiet); what the engine has cached, a warm-up in flight counted
   │  context  = when sent, the days ahead, the answer language, the brief;
   │             spoken: the answer is heard, write it for the ear
   │  answerers, in order (the first that takes the message answers):
   │    voice mode and a thank-you alone? ─▶ familiar.presence.courtesy, no model
   │    "!<command>"? ─▶ familiar.answering.direct_commands, no model
   │    the model ─▶ familiar.loop
   ▼
familiar.loop.run_turn ── plugins: status-line, personality, aloud
   │  ┌───────────────────────────────────────────────────────────┐
   │  │ Prompt.request: tools │ rules+skills+plugins │ history │ msg │
   │  │ Model.reply (profile: sampling, thinking, max_tokens)      │
   │  │ no tool calls ─▶ answer                                    │
   │  │ tool calls ─▶ Tools.run (read-only ones in parallel)       │
   │  │   stack: CLI lines ─▶ core API ─▶ `stack memory …`          │
   │  │          `--as`/`--by` added from the turn, never the model │
   │  │          `skill <name>`: a skill's body                     │
   │  │ results appended (+ told note, or language) ─▶ next call   │
   │  └──────────────────────────── at most 8 calls ──────────────┘
   ▼
answer posted (thread kept); everything recorded in the room's pi session file
   │  a voice message? what was heard is quoted above the answer
```

## Files

| File | What it is |
|---|---|
| `main.py` | The container's program: builds the bot from the environment and runs it. |
| `agent.py` | The Matrix edge: who is speaking, which conversation, the context of a message. |
| `matrix_events.py` | A Matrix message, photo, reaction or redaction, as the engine gets it. |
| `wiring.py` | Builds the familiar `Agent` and its ports from the bot's settings and environment. |
| `layout.py` | Where the profile and the records are. |
| `bot_settings.py` | The engine's settings from the bot's config and the environment. |
| `engine_ports.py` | The engine's ports, filled with the adapters below. |
| `model_clients.py` | The model and the photo reader, clients of the AI server. |
| `log_bridge.py` | The engine's log lines in the container's log. |
| `matrix_channel.py` | The `Channel` port: posts a turn's result, fetches a photo or a thread's root. |
| `memory_context.py` | The `ContextSource` port: the shared facts, a message's brief, the list titles, a room's greeting. Also who a name means, for the `send` tool. |
| `room_brief.py` | The brief: who speaks, the room's topic, the topic's lists with open items. |
| `join_greeting.py` | What the agent is asked to write when it joins a room, in the household's language. |
| `memory_clients/cards_api.py` | The reads of memory's cards API: the shared context, what the people of one room may read, and who a name means. |
| `memory_clients/lists_client.py` | The `Lists` port: ticks of list items through the memory's lists API. |
| `stack_api.py` | The `CommandRunner` port: `stack` command lines through famstack's host API. It adds the option that names who asked (`--as`, `--by`). |
| `command_list.py` | The `stack` commands offered to the agent, read from the list `stack up agent` writes. |
| `mac_speaker.py` | The `Speaker` port on the Mac's speaker. |
| `speech_server.py` | The speech server, which synthesizes a voice message. |
| `voice_messages.py` | The `voice` command: a text sent as a Matrix voice message. |
| `voice_message.py` | What a Matrix voice message carries besides its file. |
| `room_plugins.py` | The typing indicator and the editable status notice. |
| `read_feedback.py` | How people reacted to a turn, read off the Matrix event. |
| `../profiles/stacky/settings.toml` | Stacky's `plugins` and switches. A setting in the agent's `bot.toml` wins. |
| `../profiles/stacky/AGENTS.md` | The rules every turn needs (lookups, lists, calendar, how to answer). |
| `../profiles/stacky/personality.md` | The persona the personality plugin adds. |
| `../profiles/stacky/skills/*/SKILL.md` | Skills in the Agent Skills format. Stacklets add theirs in `stacklets/<id>/skills/`. |
| `../phrases/<language>.toml` | The phrases voice mode says before an answer, with their tags. |

## Invariants, each with a test

- Every request in a room starts with the bytes of the one before. Every
  room starts with the same tools and rules (`TestTheEngineServesEachRequestFromItsCache`).
- A change is the asker's. The runtime adds `--as`/`--by`, and it refuses a
  command that names someone. The agent never deletes a list with open
  items (`TestAChangeIsThePersonsCommit`).
- Only the family memory is read, in bounded amounts (`TestItReadsOnlyTheFamilysMemory`).
- A turn always ends with an answer (`TestATurnEndsWithAnAnswer`).
- A voice message is answered in text, with what was heard quoted above
  the answer (`TestASpokenMessageIsAnsweredInText`). A voice message goes
  only when someone asks for one (`TestARequestForAVoiceMessage`).
- A failing plugin never fails a turn.
- Compaction keeps every card it drops as `id@sha` and archives the whole
  conversation (`TestALongConversationIsKeptShort`).

## Running it on an instance

`stack up agent` starts the agent's container, `stack-agent`, and the
container runs `main.py`. Core's bot runner only creates the account and
the room. The account's login state is in `<data>/agent/bot/`, the records
in `<data>/agent/stacky/`.

The adapter reads the commands it offers from `allowed-commands.json` in the
account's login folder (`<data>/agent/bot/`). `stack up agent` writes that
file from the stack's table of agent commands (`stack.agent.commands`). A
missing or damaged file stops the bot with an error that names the file.
When the file has no `stack ai say`, the bot has no speaker and speaks
nothing.

`stack up agent` writes `command-table.json` next to it. The file says what
the commands of the granted stacklets do, because the container mounts none
of their folders. Without the file, the bot runs these commands as commands
it does not know.

At start the bot calibrates the shared prompt (`calibration.json` in its
records). The log line `[agent] calibration:` says what it found.

The agent answers with the model of the role `agent-bot/agent`
(`[ai.models] "agent-bot.agent"` in `stack.toml`), which falls back to
`[ai] default`.

## Known gaps

- `memory history` and `memory list show` are not yet read by the room's
  people. `find`, `card` and `links` are.
- Rooms are handled one after another (MicroBot's drain). A turn holds the
  other rooms for at most 15 seconds. Then it goes on in the background
  (`familiar/agent/promotion.py`).
- Encrypted rooms are not read (MicroBot's rule). Direct chats from
  Element X are encrypted.
- No spoken input other than Matrix voice messages.
- The status line still writes its line only once per step. The answer itself
  is not yet streamed into the room (a `message_update` plugin will).
