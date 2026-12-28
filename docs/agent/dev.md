# AGENT - Engineer role

Goal: change famstack code safely. Stacklets, framework, CLI, tests, commits.

For full prose: [../stack-reference.md](../stack-reference.md) (the stacklet contract), [../core-reference.md](../core-reference.md) (core), [../memory-reference.md](../memory-reference.md) (the memory's internals) and [../creating-stacklets.md](../creating-stacklets.md) (stacklet authoring). This file is the compact decision layer.

For ops/lifecycle commands, see [ops.md](ops.md).

## Framing

This repository is **the stack reference implementation**. The stack runtime is a generic "stacklet" runtime; famstack is *one instance* of the stack. Inside the codebase, call things "stack" or "stacklet" - never "famstack". Reserve "famstack" for product-facing surfaces (README, user guide, marketing).

The framework is documented in three references. Keep each one current in the same commit as the code change, not in a follow-up:

| A change to | Goes to |
|---|---|
| The stacklet contract: folder, manifest, environment, health, hooks, setup questions, migrations, commands, bots, compose file, ports, proxy snippet, declared secrets | [../stack-reference.md](../stack-reference.md) |
| Core: the pages of the home address, devices, the scheduler, HTTPS, users and the family file, `stack.toml`, `.stack/`, `STACK_DIR` | [../core-reference.md](../core-reference.md) |
| The memory: card ids, views, card edits, refiling, the curator's API | [../memory-reference.md](../memory-reference.md) |
| Detail that only the reader of one module needs | that module's header |
| What a family member sees or does, in the chat or on the pages | [../user-guide.md](../user-guide.md) |
| What the admin does: install, setup, operations, troubleshooting | [../admin-guide.md](../admin-guide.md) |

A change that people see updates its guide and its reference in the same commit.

Pre-1.0 stance: we keep backwards compatibility only for critical parts. Everywhere else, free to extend or change patterns when it leads to cleaner, more maintainable code. **Conceptual problems get fixed right away** - deferring them only makes them more expensive.

## Before you change code

1. **Find the ROOT cause, not the symptom.** A surface-level fix that papers over a deeper issue is technical debt with a friendly face.
2. **Reuse framework patterns. Always check first.** Before adding code, look in `lib/stack/` and existing stacklets for a concept or helper that already does the job. Duplicating framework logic in a script is a smell.
3. **No duct tape.** Think the change through conceptually first; apply it second.
4. **Discuss the approach with the user before non-trivial changes** - especially when it touches a framework invariant or introduces a new pattern.
5. **Missing a primitive? Propose adding it.** Don't work around the framework, extend it. Think like a pragmatic veteran: is this extension load-bearing or speculative?
6. **Keep the references current.** A change to the stacklet contract (manifest fields, hook contract, lifecycle, env templates) updates `stack-reference.md` in the same commit. Core goes to `core-reference.md`, the memory to `memory-reference.md`, and detail for one module's reader to that module's header (see Framing).

## Repo layout

```
famstack/
├── stack                  4-line bash wrapper → lib/stack
├── lib/stack/             CLI core (Python; top level stdlib only)
├── stacklets/             one directory per stacklet (id == dirname)
│   ├── core/              always-on (Caddy, Watchtower, bot-runner)
│   ├── messages/          Matrix + Element
│   ├── photos/            Immich
│   ├── docs/              Paperless-ngx + archivist bot
│   ├── memory/            git-versioned vault for filed content
│   ├── ai/                oMLX + Whisper + Piper (host stacklet)
│   ├── chatai/            Open WebUI
│   ├── code/              Forgejo
│   └── infra/             support services
├── tests/
│   ├── framework/         fast (~3s), no Docker
│   ├── stacklets/         per-stacklet unit tests
│   └── integration/       real stacklets + Docker, opt-in
├── docs/                  user docs + ADRs + this file
└── stack.example.toml     template; users copy to stack.toml
```

`docs/design/` is **gitignored** (work-in-progress design notes). Never commit content there.

## Five framework invariants

1. **The rendered env (`.stack/env/<id>.env`) is a derived artifact.** Generated on every `stack up` from `stack.toml` + `[env.defaults]` + secrets. Never edit, never commit, never read as source of truth. (See [adr-006](../adr/adr-006-env-as-derived-artifact.md).)
2. **The host CLI is stdlib-only.** `lib/stack/*.py` imports nothing from pip, because `./stack` runs on the host's system Python with no venv. A subpackage that only ever loads inside a container may use pip deps declared by the images that mount it: `lib/stack/ai/` imports `openai` and `loguru`. Container code carries its own deps; host-side tooling (tests, hooks) gets deps via `pyproject.toml [project.optional-dependencies] test`.
3. **State is derived.** No "enabled stacklets" registry. `docker ps -a` + `~/famstack-data/<id>/` decide state. A stacklet without a compose file has no container to ask, so `stack up` writes `.stack/<id>.up` in its place once `on_start` has started its host services, holding the commit it started from, and `stack down` deletes it. Its health checks then say healthy or degraded, as they do for containers. A stacklet with a compose file never gets one.

    The one stored fact is `.stack/stopped.json` (`lib/stack/stopped/`): the ids `stack down` stopped, for a bare `stack up`. It records an action of the admin, never what is set up or running. `up <id>`, `up all`, `restart` and `destroy` take ids off it.
4. **Convention over configuration.** If a file exists with the documented name (`hooks/on_install.py`, `cli/foo.py`, `caddy.snippet`, `bot/bot.toml`), it is picked up. No registration step.
5. **The `stack` CLI is the sanctioned agent interface.** Bots, hooks, and external automations call `./stack <id> <cmd>` - they do not import from `lib/`. Commands have stable exit codes, JSON output, and idempotent semantics. A command is a client of the stacklet that owns the logic: it sends one request to that stacklet's service and prints the answer, and never does half the work on the host. See [adr-019](../adr/adr-019-where-code-runs.md).

## Rebuilding a card reads its sources

A record is rebuilt from its sources: the quotes under `## Sources` and the JSON sidecar beside the card, which hold what was sent, its text form, and every correction since, from any channel. A card nobody corrected or edited is interpreted from them alone, never from its own text. Matrix is a channel: a filing reads a message once, while it can be decrypted. See [adr-018](../adr/adr-018-a-cards-sources.md).

- **A card is never rewritten on its own.** Only a change to its sources or a request (`stack memory reprocess`, `stack memory diary --rebuild`) rebuilds it. A new prompt, model, topic or person rewrites nothing.
- **A card's corrections are kept in its record** (ADR-027): a change from the page, the command or a reply is in the sidecar. A rebuild applies them in order after the model. A text a person edited by hand is the text that the correction starts from (ADR-018 §7, ADR-026). A field edited by hand in an editor is not kept, except for the notes and diary entries the migrations recorded.
- **The author says whose change it is.** A bot commits with the person as author and its own account as committer (ADR-015), with a subject built by `stack.cards.commits.commit_subject` from the closed table in ADR-018 §6; whether a commit is a person's change is decided in one place (`stack.cards.commits.is_machine`).

The diary follows the same rule. A rebuild writes a diary entry from its messages and then replays its record (ADR-027). The format itself is described in [memory-format.md](../memory-format.md).

## The memory has one writer

Every change to the family memory goes through the memory curator's API (ADR-019): memory's own code and the archivist alike through the framework's client `stack.memory.MemoryAPI`, since docs imports none of memory's code. Nothing else writes the curator's clone, and nothing writes the memory through Forgejo's API. The curator's card store checks each card against its schema, keeps each card's identity and refuses a write over a file that changed since it was read, so a writer never re-implements those checks. Tests write through a real curator over a bare repository (memory's test instance, `running_memory` in `tests/memory/unit/instance.py`), never through a stand-in for Forgejo. `tools/arch-check` keeps code where it runs; a new violation is fixed, never added to its baseline. The API is in [../memory-reference.md](../memory-reference.md) (search "one writer").

## Stacklet anatomy

Required:
```
stacklets/<id>/
  stacklet.toml         # manifest
  docker-compose.yml    # services (for docker stacklets)
```

Optional, all convention-named:
```
  hooks/
    on_configure.py     # once, first up - setup questions as forms (gate, ADR-021)
    on_prepare.py       # every up, before its turn in the queue; `stack <id> prepare` - long installs, downloads
    on_install.py       # once, first up - dirs, native deps, builds
    on_install_success.py # once, after first health pass - tokens, seeds
    on_start.py         # every up, BEFORE containers - validate config, start native svc
    on_start_ready.py   # every up, AFTER health - seed data, sync accounts
    on_stop.py          # every down - stop native services
    on_destroy.py       # destroy - unload plists, uninstall native
  migrations/NNNN_<name>.py # data change, run once per instance on `stack up`, in order
  cli/<cmd>.py          # `./stack <id> <cmd>` - leading `_` = private helper
  bot/bot.toml          # bot manifest if shipping a chat bot
  bot/<name>.py         # MicroBot subclass
  caddy.snippet         # reverse-proxy route (domain mode only)
  taxonomy.toml         # stacklet-specific seed data
```

### Stacklet rules

- **Location.** `stacklets/<id>/` is for what the release ships. A private, incubating or third-party stacklet goes in `~/<product>-extensions/` (`[core] extension_dirs` adds more search paths) and is discovered the same way, bot included. Searched in order, first claim on an id wins, and only the first dir is mounted into the bot runner.
- **`stage`.** Anything not finished declares `stage = "beta"` or `"incubating"`. `stack list` marks it, `stack up` warns.
- **`id` == directory name.** Lowercase, no hyphens, no spaces. Used in container names, env namespacing, secret keys.
- **Container name:** `stack-<id>` (single-service) or `stack-<id>-<service>` (multi). Set both `services.<key>` and `container_name`.
- **Network:** every container joins the `stack` network, declared `external: true`. Cross-stacklet refs go by container name (`http://stack-docs-paperless:8000`).
- **Ports:** declared in `stacklet.toml` (`port = 420xx`), bound in compose as `${PORT_BIND_IP:-0.0.0.0}:<host>:<container>`. Framework sets `PORT_BIND_IP` (0.0.0.0 in port mode, 127.0.0.1 in domain mode).
- **Volumes:** bind mounts only, paths from env vars rendered by `[env.defaults]`. No named Docker volumes.
- **Restart:** `unless-stopped` everywhere.
- **Init:** a service whose image the stacklet builds and whose PID 1 is its own program sets `init: true`, because a git process that detaches is handed to PID 1 and stays a zombie until PID 1 reaps it.
- **Watchtower label:** every container gets `com.centurylinklabs.watchtower.enable=${WATCHTOWER_ENABLE:-true}`.
- **No `build:` in compose** unless `stacklet.toml` sets `build = true`.

A worked example lives in [../creating-stacklets.md](../creating-stacklets.md).

## Hook contract

Python hooks (preferred) define `def run(ctx):`. `ctx` is the framework hook context:

| Key / method | What it does |
|---|---|
| `ctx.env` | rendered env vars (templates resolved) |
| `ctx.secret(name)` | read a secret; `ctx.secret(name, value)` writes one |
| `ctx.step(msg)` | progress line to the user |
| `ctx.shell(cmd)` | streaming shell with error handling |
| `ctx.run_in_container(argv, service=, user=)` | a command in the stacklet's container, as a list, no shell; failures never repeat the arguments, so use it for anything that carries a credential |
| `ctx.http_get(url, headers=...)` | parsed-JSON GET |
| `ctx.http_post(url, body, content_type=..., headers=...)` | parsed-JSON POST |
| `ctx.stack` | full Stack instance for `run_cli_command(<id>, <cmd>, ...)` |

Hook rules:

- **All hooks must be idempotent.** They run on retry after partial failure.
- **`on_install` is gated by `.stack/<id>.setup-done`.** Don't create that marker by hand.
- **One file per hook - `.py` or `.sh`, never both.** Python wins if both exist.
- **`on_prepare` runs outside the queue of runs,** holding only the stacklet's lock: no Docker, no core, no other stacklet in it. It runs on every `stack up`, so it skips what is done and goes on with what stopped. A slow step reports its percent with `ctx.stack.output.spinner(text)` and `.progress(percent)`.
- **`on_start` runs BEFORE containers.** Validation and host services only. Raise to abort.
- **`on_start_ready` runs AFTER health.** Needs a live service. Must be idempotent - runs every up.
- **`on_destroy` failures must not block destroy.** Log and continue.

Shell hooks (`.sh`) receive env vars: all rendered vars plus `FAMSTACK_DATA_DIR` and `FAMSTACK_DOMAIN`.

## CLI plugin contract

Files under `stacklets/<id>/cli/<cmd>.py` (excluding `_*.py` and `post_setup.py`) become `./stack <id> <cmd>`. Naming, verbs and flags follow the command rules in [../stack-reference.md § CLI Commands](../stack-reference.md#command-rules); check a new or changed command against them.

```python
HELP = "One-line description for --help"

def run(args, stacklet, config):
    if not config["is_healthy"]():
        return {"error": "Stacklet not running - start it with 'stack up <id>'"}
    # ... do work; use sys.argv[3:] for extra args
    return {"result": "..."}     # dict → JSON when piped, pretty otherwise
```

Rules:
- Return a dict. With `--json` the framework prints it as JSON on stdout and sends whatever the command printed to stderr; without it, the command's own output is what people see, or the dict as `key: value` lines when it printed nothing. `--json` never reaches the command's arguments.
- On error, return `{"error": "..."}` - framework translates to non-zero exit.
- **Never bypass the CLI from another stacklet.** Use `ctx.stack.run_cli_command(<id>, <cmd>, ...)`.

## Bot contract

Bots live at `stacklets/<id>/bot/`. `bot.toml` declares; `id` ends with `-bot`. Module convention: strip suffix → `archivist-bot` → `archivist.py` → class `ArchivistBot`, a subclass of `MicroBot` from the bot runtime (`from stack.bot import MicroBot`, `lib/stack/bot/`).

Bot rules:

- **Matrix carries events between bots; the memory keeps what was filed.** Emit `dev.famstack.event` envelopes for anything cross-bot. A card is rebuilt from its sources in the memory, never by replaying the timeline ([adr-018](../adr/adr-018-a-cards-sources.md) §8).
- Envelope schema: `{source, type, summary, data, actor, ts}`.
- Visible event: `m.room.message` with `dev.famstack.event` content key (humans see it, bots read structured).
- Silent event: `dev.famstack.event`-typed message (Element ignores it).
- **Transport failures are logged, never raised.** A downstream bot offline must not break the emitter.
- Bot passwords go in `[env].generate` (e.g. `ARCHIVIST_BOT_PASSWORD`). The stack renders them into core's settings for the bot runner (`lib/stack/bot_declarations/`), which does not mount `.stack/`.

## Env templates

Use only the documented template variables in `[env.defaults]`. Adding a new one requires a `lib/stack/` change. The canonical list lives in [../stack-reference.md § Environment](../stack-reference.md#environment) - do not duplicate here, it drifts.

Most-used: `{data_dir}`, `{domain}`, `{ip}`, `{language}`, `{timezone}`, `{shared_bucket}`, `{stacklet_id}`, `{admin_username}`, `{admin_email}`, `{admin_password}`, `{ai_openai_url}`, `{ai_openai_url_docker}`, `{ai_default_model}`, `{messages_server_name}`.

## Static checks

```bash
uvx ruff check .                 # undefined names, unused imports
tools/arch-check                 # where code runs: host, service, framework
make typecheck                   # types across lib, stacklets, tools, hooks
uvx basedpyright <paths>         # types in just what you touched
```

A language server (basedpyright) is wired up for this repo. **Check your own tool list before relying on it:** the plugin is read by the Claude Code CLI, and harnesses built on the Agent SDK do not start it. With no LSP tools in hand, use `uvx basedpyright <paths>` for diagnostics (same config, so it says what the server would) and grep for navigation. There is no MCP fallback and none is planned: basedpyright ships a CLI and a language server, nothing else, so the CLI is the whole story for an agent without LSP. With them, prefer asking for a definition or the references to a symbol over grepping for the name. Setup and the reasoning behind the type config live in [../../CONTRIBUTING.md](../../CONTRIBUTING.md) - do not duplicate here, it drifts.

Two rules when reading its output:

- **It is not a gate.** The tree is not clean and getting it to zero is not the job. Read what it says about the files you changed.
- **If you add a stacklet, add its execution environment** to `[tool.basedpyright]`. Otherwise its imports go dark and nothing in it is checked. Container-only deps (`uvicorn`) stay unresolved on purpose.

And three ways the server answers wrongly rather than saying it cannot answer. All three were hit in one session:

- **A cold server under-reports.** It answers while still indexing instead of waiting, so the first find-references of a session can come back with just the definition. One symbol went 1, then 3, then 9, then 12 for the same query as more of the tree got parsed. An empty result is not evidence of no callers.
- **Ask from both ends when the answer decides an edit.** For an attribute reached through `self`, asking at the definition missed every same-file use (5 results where the truth was 40); asking at a call site returned a superset that swept in unrelated symbols of the same name (106). Neither number was right. Two queries that agree are worth more than one that looks tidy.
- **It reads `pyproject.toml` once, at startup.** Change the type config and the server keeps answering from the old view while the CLI already has the new one, which is the one way those two can disagree. `/reload-plugins` resyncs it.

`tests/` is indexed but silent by design: navigation reaches test callers, and the CLI never reports test diagnostics. To type check a test file, comment out `ignore` in `[tool.basedpyright]` - naming the file on the command line does not override it.

### Agents without LSP tools

Navigation stays with grep, and none of the caveats above apply to you. But the CLI has one thing the language server does not, and it is the one that matters most here: a baseline, so you read the error you just wrote instead of the couple of hundred that were already there.

```bash
# once, before you touch anything
uvx basedpyright --writebaseline --baselinefile /tmp/famstack-baseline.json

# after each change: only what you introduced
uvx basedpyright --baselinefile /tmp/famstack-baseline.json
```

Exit codes are the contract, so this works as a check and not just as reading material: **0** when you added nothing new, **1** when you did. A bare run without the baseline is always 1 while the tree is unclean, which is why it cannot tell you anything on its own. Add `--outputjson` to parse rather than read.

Keep that file outside the repo. A committed baseline would quietly turn the type checker into the merge gate this repo says it is not, and that is a decision to take deliberately, not a side effect of where a file landed.

### Architecture check

`tools/arch-check` keeps each kind of code where it runs: the host holds the command line, each stacklet's containers hold its domain, and `lib/stack` is the framework both import. It reads every import and fails on one that crosses those lines, such as a host command importing its stacklet's service code or one stacklet importing another's. The rules (R1 to R6) are in its header; `tools/arch-check.toml` says which code runs where.

Unlike the type checker it is a gate: `make lint` and CI run it. The violations that predate it are listed in `tools/arch-baseline.toml`, committed on purpose, and the list only shrinks:

```bash
tools/arch-check                   # the tree against the baseline
tools/arch-check --prune           # after fixing a listed violation
tools/arch-check --write-baseline  # accept a new one, and say why in the PR
```

- **A new violation fails.** The output names the rule, the file and line, and what to do instead.
- **A fixed one fails too** until `--prune` takes it off the list, so the same import cannot come back unnoticed.
- **A new module in `lib/stack` has to be placed** in `tools/arch-check.toml`, as framework or as famstack domain. That is a decision for review, not a default.
- **It reads imports, not behaviour.** A module loaded by path at run time, or a `docker exec` into another container, is not seen.

### Mock check

`tools/test-audit` counts the stand-ins for code in the tests: mock objects, `patch`, and `setattr` on code (`monkeypatch.setenv` and `chdir` are not counted). It is a gate, like `tools/arch-check`: `make lint` and CI run it, and the modules that predate it are listed with their count in `tools/test-audit-baseline.toml`.

```bash
tools/test-audit                   # the tree against the baseline
tools/test-audit --rank            # the files with the most uses
tools/test-audit --prune           # after removing uses
```

- **A new use fails.** Drive the surface against a real service or a stand-in process on localhost instead.
- **A removed use fails too** until `--prune` lowers the entry, so the count only goes down.

## Testing

Test runner: **`uv run --extra test pytest`**. The `test` extra in `pyproject.toml` declares every dep. Do NOT re-spell with `uvx --with`.

How we test, and the rules a test follows, are in [the testing skill](../../.claude/skills/testing/SKILL.md): what a test drives and asserts, how it gets the module under test and a running stacklet (its test instance, `tests/<module>/unit/instance.py`), where stand-ins belong, and what the parallel unit lane needs. The lanes, what each costs and when to run which, are in [../../tests/README.md](../../tests/README.md); `make` prints the short table. Copy `tests/memory/unit/test_memory_write.py` for a command's surface test.

The unit lane stays off the network and refuses Docker. A test that connects anywhere but localhost, or to a port a running instance listens on, fails. A test that runs a `docker` command fails and names the command, because a real `docker compose` replaces the containers of the instance on the same Mac. Stand the service in on localhost, and put a stand-in `docker` first on `PATH` (`tests/bot_runner.py`).

## Code style

- **Functional decomposition.** Decompose complex methods into pure, testable functions and compose them into higher-level behaviour. The top-level method should read as a sequence of named steps.
- **Divide and conquer; one core, many surfaces.** Avoid duplicating large fractions of code across modules. Pragmatic duplication (a few similar lines) is fine; large duplication is a smell. Decompose the problem into small pieces, place each piece where it belongs in the core, and let multiple surfaces (CLI, Matrix bot, hooks, tests) call into the same core. Example: `stack docs reprocess` and the archivist bot share the same pipeline - one classifier, two entry points.
- **Literate code.** Narrative docstrings, section dividers (`# ── Section ──`), prose flow over terse chains. The code IS the specification AND the implementation - keep both legible.
- **Python 3.11 floor.** `tomllib` is stdlib; no compat shims. Use modern Python (`match`, structural pattern matching, walrus when it earns its keep).
- **Comments explain WHY, not WHAT.** If a comment paraphrases the code, delete it. Keep comments that document constraints, invariants, or surprises.
- **No em dashes in user-facing text** (commit messages, rendered docstrings, blog drafts). Use a comma, colon, period or parentheses instead.
- **No `--no-verify` or `--no-gpg-sign`** on commits unless the user explicitly asks. If a hook fails, fix the underlying issue.
- **Unchecked return values are a smell.** On the third site in a session, propose an audit instead of patching a third instance.
- **Re-read the full error line before calling a failure a duplicate.** Check sender, target, specific IDs. Two errors that look similar at a glance often differ in the load-bearing field.
- **No backwards-compatibility shims** in pre-1.0 code. Change the code, update callers, ship.

### Clean code: what a reviewer checks

Structure a reader can follow without running the code, so a review reads the
change instead of reverse-engineering it. After Robert C. Martin's *Clean
Code*, trimmed to what this codebase needs.

1. **A function does one thing, at one level of abstraction.** The top level
   reads like a table of contents. A description that needs "and then" is two
   functions.
2. **Small.** A function fits on a screen (about 30 lines), a file holds one
   topic (about 300 lines). Past that, splitting is the rule.
3. **Names say what, not how.** `answer_to(message)`, not
   `select(messages, after=...)`. No abbreviations beyond the domain's own.
4. **No flag arguments that switch behaviour.** `as_json=True` deep in the
   logic is two functions, or rendering that belongs at the edge.
5. **Return early instead of nesting.** At most two levels of indentation in
   the logic.
6. **I/O at the edge, decisions in the middle.** Parsing, deciding and
   formatting are pure functions; only the outer layer talks to ssh, Matrix,
   a database or the terminal (principle 5 in AGENTS.md, made concrete).
7. **Name the magic.** A regex, a port, a timeout becomes a named constant
   with a one-line reason.
8. **No dead code.** Delete instead of commenting out; a comment says why,
   never what the code already says.

9. **A class says what it is for.** Its docstring gives its purpose within
   the module and one short example of using it.
10. **Leave it cleaner than you found it.** Code you visit or change leaves
   more readable and more testable than it came, until it follows these
   rules. Much of the existing code predates them; this is how it gets there,
   one touched function at a time, with its behaviour pinned by a test before
   it moves.

## Commits: the subject is the changelog

The release log is the changelog. `stack update` prints it, the GitHub release
quotes it, famstack.dev renders it. A subject that does not parse is missing
from the release notes.

Messages follow Conventional Commits and the Git and Linux kernel
guidelines, in plain technical English.

```
<type>(<scope>)!: <subject>

<body>

<footer>
```

`!` marks a change that needs the admin to do something.

| Type | Section | Shown |
|---|---|---|
| `feat` | Added | yes |
| `fix` | Fixed | yes |
| `security` | Security | yes, near the top |
| `perf` | Performance | yes |
| `docs` | Documentation | yes, last |
| `refactor` `test` `chore` `ci` `style` `build` | | no |

Nothing outside that list. A change that fits none of them is usually two changes.

The scope is what a reader recognises, never a file or a module:

| Scope | Renders as |
|---|---|
| `agent` | Agent Stacklet |
| `ai` | AI Stacklet |
| `backup` | Backup Stacklet |
| `chatai` | ChatAI Stacklet |
| `code` | Code Stacklet |
| `core` | Core Stacklet |
| `docs` | Docs Stacklet |
| `infra` | Infra Stacklet |
| `memory` | Memory Stacklet |
| `messages` | Messages Stacklet |
| `photos` | Photos Stacklet |
| `archivist` | Archivist Bot |
| `mail` | Mail Bot |
| `scribe` | Scribe Bot |
| `stacker` | Stacker Bot |
| `curator`, `wiki`, `diary` | Memory Stacklet |
| `capture` | Archivist Bot |
| `voice` | AI Stacklet |
| `stack`, `cli`, `doctor`, `update`, `install` | stack CLI |
| `web` | web fetch |
| *(none)* | General |

The scope is a stacklet id or a bot name, written the way the code writes
it, so a reader can go from a changelog line to the directory it came from.
A stacklet renders as "<id> Stacklet" and a bot as "<name> Bot": one release
line saying "Archivist Bot" and the next saying "Docs Stacklet" tells you
which one changed without opening anything.

Any other component renders as the stacklet that owns it. Examples are the
curator and capture.

`docs` is both a type and a scope and they mean different things. Type `docs`
is documentation; scope `docs` is the Documents stacklet. `fix(docs):` changes
Paperless behaviour; a README fix is `docs(readme):`. A scope outside the
table still commits and lands under General, so drift surfaces at release time
rather than on the website.

**Subject.** The title standard is the `commit-messages` skill
(`.claude/skills/commit-messages/`): start with a verb, never the
project's name, aim for 50 characters, 72 at most including the prefix.
Imperative mood: it completes "If applied, this commit will ...".
Lowercase after the colon, no full stop. Describe the change as an admin
sees it: no class, file or function names unless an admin types them. A
subject that needs "and" is two commits. The skill's checker reports a
title over 50 characters as a NOTE ("aim for 50"), never as an error.

Name the concrete change, what is added, fixed or removed, not a
paraphrase of its effect:

```
fix(agent): say how to finish the agent's first start                # the effect: says nothing
fix(agent): add an install hint to restart core on the first start   # the change
```

Title examples, long and short:

| Long | Short |
|---|---|
| fix(memory): show a file sent with an entry as the file row in the diary | fix(memory): show an entry's file as a diary row |
| fix(archivist): start a new topic room with one entry per message | fix(archivist): start topic rooms in single mode |
| fix(memory): name a card's sources by person and day on its card page | fix(memory): name card sources by person and day |

famstack keeps its own parts on top of the skill: the types (including
`security`), the scope table above, the `Upgrade:` footer, no em dash and
no AI credit line. The skill folder holds the contributor copy of the
title standard.

**Body.** Blank line after the subject, wrapped at 72. Why the change is
needed and what it changes; the diff shows how. It must make sense without
the PR. Bullets for sets of changes. No debugging history, test narrative
or rhetoric; those go in the PR.

**No em dashes**, in the subject, the body, or the PR title and
description. All of them are published as release notes. Use a comma,
colon, period or parentheses. An en dash in a range (`1–2`) and a hyphen
are fine. `tools/commit-lint` rejects the em dash in all four places.

| Type | Body states |
|---|---|
| `feat` | what is now possible, how to use it, limits |
| `fix` | symptom and trigger, cause, fix; `Fixes: <sha> ("<subject>")` if a commit caused it |
| `perf` | cause, change, before/after numbers and how measured (the only type with measurements) |
| `refactor` | why, and "No behaviour change." |
| `docs` `test` `ci` `build` `chore` `style` | what changes and why |

```
fix(doctor): compare container env with the compose config

`stack doctor` compared a container's environment with the stacklet's
rendered `.env`, so services that set a different value in compose were
reported as drifted after every recreate.

Compare with the environment `docker compose config` resolves for the
service.
```

he 54 commits in `v0.3.0-beta.2..v0.3.0-beta.3`
already parse. Both that do not are instructive.

```
Move the docs stacklet to Paperless-ngx 3.0.4
```

No type, so it cannot be classified, and it was the most important entry in
the release: it needed a backup before restarting, and 2.x cannot read the
database once 3.x has migrated it. Written properly it cannot be lost:

```
feat(docs)!: move Paperless to 3.0.4

Upgrade: back up `~/famstack-data/docs` before restarting the stacklet
with `./stack restart docs`. Paperless migrates the database on first
start and 2.x will not read it afterwards. There is no downgrade.
```

**The body is markdown.** It is quoted verbatim into the GitHub release
and rendered on famstack.dev, so commands and paths in it are written as
code: `` `./stack restart docs` ``, `` `~/famstack-data/docs` ``. The
subject is not: it appears in plain-text contexts too, including
`./stack update` output, where backticks would be literal clutter.

| Footer | What it does |
|---|---|
| `Upgrade: <what the admin must do>` | Renders as **Action required** at the top of the release. Any update needing a human step: a backup, a config edit, a one-way migration. |
| `BREAKING CHANGE: <what breaks>` | Same section, for something that breaks an existing setup rather than asking for a step. |
| `Refs: #127` | Links the GitHub issue. `Closes: #127` closes it when the commit lands on `main`; `Fixes:` is kept for the commit that caused a bug. |
| `Co-authored-by:` | No AI co-author or AI credit line. A person who co-wrote the commit may be named. `tools/commit-lint` enforces this in commit messages and in PR descriptions. It also refuses the credit footer that some tools add, and its link. The header of `tools/commit-lint` says which names and addresses it refuses. |

Breaking is measured against the last release. Changing something that only lived on `main`, such as a command added since the last tag, breaks no existing setup: it takes no `!` and no footer.

`tools/commit-lint` enforces the header and the shared checker enforces
the title standard. The `commit-msg` hook runs both before the commit
exists and fails only on an ERROR of either. CI runs `tools/check-pr` on
the PR: it fails on a bad title or body, and only reports the subjects of
the PR's commits, because a squash merge lands the title. The release gate
runs commit-lint over the range being tagged. `script/setup`
turns the hooks on, as do `make test-unit` and `make typecheck`; git
cannot do it on clone, by design.

`script/release-notes` generates the release notes from these messages
with git-cliff, through `uvx`, so there is nothing to install. It reads the
header as `^(type)(\((scope)\))?(!)?: (subject)( \(#(pr)\))?$` and groups
into **Action required** (any `!`, `Upgrade:` or `BREAKING CHANGE:`, with the
footer quoted), Security, Added, Fixed, Performance, Documentation, by
rendered scope within each. With no argument it prints what the next tag
will ship; `--latest` prints what the newest tag shipped, and a range such
as `v0.3.0-beta.3..main` works too. It runs from any directory and needs the
full history: in a shallow clone it stops and says to `git fetch
--unshallow`. `cliff.toml` repeats commit-lint's types and scopes, and a
unit test fails when the two disagree.

## Branch rules

- **Check branch state before major work.** `git fetch origin` and see how the working branch relates to `origin/main` (`git log --oneline origin/main..HEAD` and `HEAD..origin/main`) before starting anything substantial, new branch or existing one alike. The branch may be older than you think: `main` advances, and a local `main` can itself be stale. Branch off (or rebase/merge onto) the latest `origin/main`; a branch left behind silently diverges and lands the PR in merge conflicts.
- **Feature branches only.** Never commit to `main`.
- **Commit after every non-trivial fix.** Don't batch at session end. Each commit stands alone for review/revert.
- **Cascade rule:** if fix N triggers fix N+1 triggers N+2, stop. Name the cascade and propose continue / revert / defer.
- **Scope drift:** declare it out loud. Silent expansion is forbidden.

## Pull requests

- **Squash or rebase, never a merge commit.** Pick per PR:
  - **Squash** when the branch is one change, or its commits are work in progress. The PR title becomes the commit subject and the changelog line, in the format above, under 70 chars.
  - **Rebase** when the branch is a series of coherent commits that each stand alone, for example a fix, then a framework feature, then a stacklet that uses it. Every commit lands on `main` as it is and becomes its own changelog line, so each must pass `tools/commit-lint` and carry its own `Upgrade:` / `BREAKING CHANGE:` footer. The title still has to parse, because CI checks it, but it is not a changelog line.
- PR body: `## Summary` with 1-3 bullets. On a squash merge, an `Upgrade:` / `BREAKING CHANGE:` footer in the body lands in the squashed commit where a reviewer can argue with it; on a rebase merge it must be in the commit. **No "Test plan" section** - project preference.
- **Never `git push` without explicit human approval.** Every push, every branch, every time.

## Releases

Pre-tag gate, in order. A published tag is never moved; anything missed here ships in the next one.

1. Working tree clean - `git status` shows nothing modified, no stale `uv.lock` (the version bump touches `pyproject.toml` AND the lock; commit them together).
2. Version bumped in `lib/stack/version.py` (`VERSION`) and `pyproject.toml`.
3. Full test round green: framework, stacklets, integration.
3b. Every commit since the previous tag parses as a changelog entry. An unclassified subject blocks the tag: it would be missing from the release notes and from the website. Reword it if it has not shipped, add the entry by hand if it has. `script/release-notes` shows such a subject under Unclassified.
4. Fresh-instance install verified.
5. Stale references updated: docs links, blog "Try it" instructions. The README names no version: it links to the newest release.
6. Write the notes with the `release-notes` skill (`.claude/skills/release-notes/`): it generates the change list with `script/release-notes`, merges and drops entries, names the issue each fix closes (`(#364, fixes #334)`), and writes Highlights and an "Upgrading from" section, with an audit that accounts for every generated entry. The generated list is its input, never the published text.
7. Tag (`vX.Y.Z` / `vX.Y.Z-beta.N`, annotated), push main + tag, publish the GitHub release with those notes.
8. Close the release's milestone. Every issue the release fixes carries the milestone of the first release that contains the fix, so the issue says which release fixed it. The milestone is named after the tag (`vX.Y.Z`), and its due date is the day the release was published. Every release closes the issues it fixes, a prerelease too, so the open issues are only the work still to do. The `release-notes` skill has the commands.

**The tag format is load-bearing.** `stack update` parses `v?MAJOR.MINOR.PATCH[-label.N]` and ignores anything else, so a tag spelled `v0.3.0.beta1` is invisible: `stack update` would keep offering the previous release and never mention it. Hyphen before the label, dot before its number, as SemVer has it. The prerelease sorts below the release it leads to, and label numbers compare as numbers, so `beta.10` is newer than `beta.9`.

Two spellings of the same version exist by necessity: the tag and `lib/stack/version.py VERSION` are SemVer (`0.3.0-beta.3`), while `pyproject.toml` is PEP 440 (`0.3.0b3`), because Python packaging requires it. Step 2 bumps both.

## Pre-1.0 conventions

- Invariant changes (marker semantics, field renames, contract shifts) get coherent commits - each stands alone for revert.
- Actionable work lives in GitHub issues, one issue each, every issue carrying a verification gate: a "Definition of done" with the checks that prove it. The pr skill has the issue templates. Design notes - decisions, rejected dead ends, known-but-unresolved tensions - live at `docs/design-notes.md`; surface them when adjacent code is touched. If a note grows a "do this next", move it to an issue and leave the reasoning behind.
- Don't add backwards-compatibility shims, feature flags for one-shot migrations, or renamed `_unused` vars.

## What NOT to do

- Don't add fallbacks or validation for scenarios that can't happen.
- Don't introduce a second pattern for an existing concern. If the framework already has one surface (the CLI for agent interaction, hooks for lifecycle, Matrix for events) and you need to add another, **flag it first**.
- Don't cache `stack.toml`. Always read fresh from disk.
- Don't write business strategy, paid-tier details, or personal identifiers into files in this public repo.
- Don't paraphrase a user's content through cloud LLMs - local only. The product exists to prevent that.
- Don't mock libraries in tests beyond loggers.
- Don't read or copy a user's production family vault. Reference paths only; fabricate test data.

## ADR index

Read the relevant ADR before touching the pillar it describes.

| ADR | Topic |
|---|---|
| [adr-001](../adr/adr-001-user-seeding.md) | User seeding strategy |
| [adr-002](../adr/adr-002-port-mode-first.md) | Port mode as the default |
| [adr-003](../adr/adr-003-managed-dns.md) | Managed DNS approach |
| [adr-004](../adr/adr-004-messaging-backend-and-abstraction.md) | Matrix as the messaging backend |
| [adr-005](../adr/adr-005-bonjour-discovery.md) | Bonjour discovery |
| [adr-006](../adr/adr-006-env-as-derived-artifact.md) | `.env` as a derived artifact |
| [adr-007](../adr/adr-007-port-convention.md) | 42xxx port convention |
| [adr-008](../adr/adr-008-convention-based-bot-runner.md) | Convention-based bot runner |
| [adr-009](../adr/adr-009-managed-ai-provider.md) | Managed AI provider |
| [adr-013](../adr/adr-013-stacklet-locations-and-stages.md) | Stacklet locations and stages |
| [adr-014](../adr/adr-014-archivist-steps-back-for-the-agent.md) | The archivist steps back when the agent is in the room |
| [adr-015](../adr/adr-015-a-change-to-a-record-is-a-persons-commit.md) | A change to a record is a person's commit |
| [adr-016](../adr/adr-016-the-family-memory-is-read-as-cards.md) | The family memory is read as cards, through one interface |
| [adr-017](../adr/adr-017-the-memory-format.md) | The memory format: card types, fields and links |
| [adr-018](../adr/adr-018-a-cards-sources.md) | A card's sources: the sidecar, rebuilding, a person's edits |
| [adr-018](../adr/adr-018-a-cards-sources.md) | A card's sources: originals, text forms, corrections and the interpretation (proposed) |
| [adr-019](../adr/adr-019-where-code-runs.md) | Where code runs: CLI, service, framework, and the check that keeps it there |
| [adr-020](../adr/adr-020-live-events-for-screens.md) | Live events for screens: SSE plus POST, one envelope, state in the job |
| [adr-021](../adr/adr-021-setup-questions-are-forms.md) | Setup questions are forms: asked in a terminal, answered by flags or a screen |
| [adr-022](../adr/adr-022-extensions-are-copied-from-a-repo.md) | Extensions are copied from a repo: the catalog, `.source.toml`, the warning for code from elsewhere |
| [adr-024](../adr/adr-024-snapshots-and-their-manifest.md) | Snapshots and their manifest: the `.snapshots/` layout and `MANIFEST.json` as a contract between releases |
| [adr-025](../adr/adr-025-the-agent-is-an-engine-behind-ports.md) | The agent is an engine behind ports: the engine imports no famstack code, the adapter fills its ports |
| [adr-026](../adr/adr-026-corrections-name-their-fields.md) | Corrections name their fields: extract, apply, rewrite |
| [adr-027](../adr/adr-027-a-card-keeps-its-changes.md) | A card keeps its changes: the record's `changes`, replayed at every rebuild |
| [adr-028](../adr/adr-028-the-memory-pages-replace-the-wiki.md) | The memory pages replace the wiki: one store, no compiled pages, the old files stay |
