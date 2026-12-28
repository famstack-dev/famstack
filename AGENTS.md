# AGENTS.md

Load this file first. Then load the file that matches your role.
Skip the rest until you need it.

## Repo

**famstack** - self-hosted family server stack for macOS on Apple Silicon.
A single-file Python CLI (`./stack`) orchestrates Docker-based services
("stacklets") on the host.

- Source: https://github.com/famstack-dev/famstack
- License: AGPLv3
- Status: pre-1.0, beta. **Coherence over process.**

## Two roles

| You are a... | Load this | Use it to... |
|---|---|---|
| **Operator** (running famstack on a Mac) | [docs/agent/ops.md](docs/agent/ops.md) | install, start/stop, troubleshoot, back up |
| **Engineer** (changing famstack code) | [docs/agent/dev.md](docs/agent/dev.md) | write stacklets, hooks, CLI plugins, tests, commits, static checks |

If you might do both, load both. They are short on purpose.

The type checker is worth one look before you start, whatever your harness: the tree carries a standing error count, so a bare run tells you nothing about your own change. The "Static checks" section of the engineer file has the two commands that separate the two, and works from any agent that can run a shell.

If your harness gives you a language server, questions about a symbol (where it is defined, who calls it, what type it is) go to it rather than to grep. Warm it with one throwaway query first: a cold server answers from a partial index instead of waiting, and a first find-references on `compose_up` returned only its definition where the warm answer was five. Before a rename, grep for the name as well. String references such as `monkeypatch.setattr("stack.docker.compose_up", ...)` are text, and the server does not count them. The engineer file covers reading its answers.

## Approach (universal)

Six principles. The first four are distilled from [Andrej Karpathy's observations on LLM coding pitfalls](https://github.com/multica-ai/andrej-karpathy-skills); the fifth is classic separation of concerns; the sixth is what we test and why. Apply to every change, every role. **Tradeoff:** these bias toward caution over speed. For trivial tasks (typos, obvious one-liners), use judgment.

### 1. Think before acting
Don't assume. Don't hide confusion. Surface tradeoffs.
- State assumptions explicitly. If uncertain, ask.
- If multiple interpretations exist, present them. Don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop. Name what's confusing. Ask.

### 2. Simplicity first
Minimum code/change that solves the problem. Nothing speculative.
- No features, abstractions, or flexibility beyond what was asked.
- No error handling for impossible scenarios.
- If 200 lines could be 50, rewrite.
- Test: would a senior engineer call this overcomplicated?

### 3. Surgical changes
Touch only what you must. Clean up only your own mess.
- Don't "improve" adjacent code, comments, or formatting.
- Match existing style even if you'd do it differently.
- Notice unrelated dead code? Mention it. Don't delete it.
- Remove orphans your changes created. Don't sweep pre-existing dead code.
- Test: every changed line traces directly to the user's request.

### 4. Goal-driven execution
Define success criteria. Loop until verified.
- "Add validation" → "Write tests for invalid inputs, then make them pass."
- "Fix the bug" → "Write a test that reproduces it, then make it pass."
- "Refactor X" → "Ensure tests pass before and after."
- For multi-step tasks, state a brief plan with a verify check per step.

### 5. Separate concerns where they belong
Put each responsibility with the component that owns the resource or contract, and keep one producer's domain knowledge out of a generic consumer.
- **Own the resource, own the concern.** Only the thing wired to a resource should act on it (only the archivist talks to Paperless, so filing lives there; don't duplicate it or route around it).
- **Consume framework contracts generically.** A generic seam (`dev.famstack.source`, `dev.famstack.attachment`, hooks, the manifest) is handled by reading the contract, not by hardcoding one producer's schema. The archivist files *any* source card; it does not know email's fields. Email's shape stays in the mail bot.
- **Split by kind of work.** Pure transformation → its own module, no I/O (unit-testable). I/O and orchestration → the bot/CLI. Domain schema → the producer of that domain.
- **Before adding a handler, ask "is this this component's concern, or just convenient here?"** If the logic is specific to another producer, keep the generic seam and push the specifics back to where they belong. Convenience is not a reason to couple.

### 6. Surface and module tests over unit tests
A test drives the surface where there is one (a `./stack` command, a bot as the bot runner loads it), red before the code exists, and otherwise exercises one coherent piece of functionality from the outside, as a client of it would. It states the *intent* and pins the behaviour a caller observes, so both survive every later refactor: implementations get rewritten, intent does not.

How we test is in [.claude/skills/testing/SKILL.md](.claude/skills/testing/SKILL.md): what a test asserts, how it gets the module under test and a running stacklet, where stand-ins belong, which lane to run, and the rules the parallel lane taught. Read it before writing, changing or reviewing a test, whatever your harness.

## Universal non-negotiables

Apply to every role, every session.

1. **Apple Silicon only.** Intel macOS, Linux, Windows are not targets.
2. **Lowercase "famstack".** Never "FamStack" or "Famstack". Product name is always lowercase.
3. **Never `git push` without explicit human approval.** Every push, every branch, every time.
4. **Never commit to `main`.** Feature branches only.
5. **No AI co-author or AI credit line.** A person who co-wrote the commit may be named.
6. **Commit subjects are the changelog.** `<type>(<scope>): <imperative summary>`: start with a verb, never the project's name, aim for 50 characters, 72 at most (the title standard is the `commit-messages` skill in `.claude/skills/commit-messages/`). Then a body that says what and why, in plain technical English. Types, scopes and the `Upgrade:` footer are in [docs/agent/dev.md](docs/agent/dev.md#commits-the-subject-is-the-changelog).
7. **Never read or copy a user's production family vault.** Reference paths only; fabricate test data.
8. **Destructive ops need confirmation.** `stack destroy`, `stack uninstall`, `rm -rf`, `git reset --hard`, force-push.
9. **Announce actions before running them.** No silent long running or integration test runs, scripts, or background commands.
10. **No em dashes in user-facing prose.** Use a comma, colon, period or parentheses instead.
11. **Put data in through the front door.** Seed and exercise a stacklet the way a family does, never by writing to the service behind it. Documents go through `tools/family-docs/ingest.py` (Matrix room -> archivist -> OCR -> classify -> mirror), never a direct `POST /api/documents/post_document/`. The back door skips the pipeline, so what lands is not what users get: no tags, no correspondent, no document type, no rewritten title, no summary note, no vault entry. Any conclusion drawn from that data is about a system famstack does not ship.
12. **Comments explain the code, not sell it.** Literate but neutral: state the constraint and the reason, without rhetoric or drama. Write `# Tags are mutable, so only the digest identifies the image this dump came from.` rather than `# Tags lie over time -- the digest is the load-bearing field that still names this exact image in five years.` State the reason as a fact about the system, never as a citation of the discussion behind it: no dated markers such as `(2026-11-05: ...)`, no quotes from a chat, no names, and no references to a review, a work item or a test run; a link to a public issue or an ADR may stay.
13. **The stack deletes nothing of the family's implicitly.** A start, a setup run, a sync or a switch in `stack.toml` never deletes family data (accounts, photos, albums, documents, messages, notes) and never takes over an account the stack did not make. A delete is its own command: it shows what it will delete and waits for a confirmation. On its own, the stack removes only what it made and only it uses, such as its own API key.
14. **Ask the owner before you delete or overwrite.** Code that deletes or overwrites something asks the service or file that owns it, at that moment, whether the thing is the stack's. A stored copy (a fingerprint, a state file, a saved password) can be missing or out of date. It may say where to look, never what to delete.
15. **The core uses neutral nouns.** Code in `lib/stack/` says person, member, topic and the shared bucket. Family words belong to stacklets and to the user docs.
16. **Run only the tests you touch while you work.** Run pytest on the test files you add or change, with `-n 2` at most. Never run the full suite in a working session. CI runs the full suite, and several sessions on one Mac share its cores.

## Deeper docs (load on demand)

| Doc | Purpose |
|---|---|
| [README.md](README.md) | Intro + quickstart |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Dev toolchain: setup, lint, type checking, language server |
| [docs/admin-guide.md](docs/admin-guide.md) | Full operator manual (prose) |
| [docs/user-guide.md](docs/user-guide.md) | Family-facing chat usage guide |
| [docs/stack-reference.md](docs/stack-reference.md) | The stacklet contract: manifest, hooks, env, lifecycle, commands |
| [docs/core-reference.md](docs/core-reference.md) | Core: pages, devices, scheduler, users, `stack.toml`, runtime state |
| [docs/memory-reference.md](docs/memory-reference.md) | The memory's internals: card ids, views, card edits, the curator's API |
| [docs/creating-stacklets.md](docs/creating-stacklets.md) | How to author a stacklet |
| [docs/adr/](docs/adr/) | Architecture decision records - the "why" |

## How to use this file

- **Weaker models:** load only `AGENTS.md` + your role file. Stop there until a task requires more.
- **Stronger agents:** load both role files and pull deeper docs as the task demands.
- **Humans skimming:** the role file is faster than the user guide for "what am I allowed to do here".
