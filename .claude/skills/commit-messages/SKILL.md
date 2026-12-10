---
name: commit-messages
description: Write and check commit and PR titles and commit bodies in one standard - `type(scope): <verb> <what>`, imperative, no project name, about 50 characters - with a checker for a title or a whole message (also usable as a commit-msg hook). Use whenever you write a commit or open a PR.
allowed-tools: [Bash, Read]
metadata:
  domain: writing
  tool: commit_messages.py (uv run, Python 3.11+)
---

# Commit messages

One title form for commits and PRs: the PR title becomes the squash commit.

## Title

`type(scope): <verb> <what> [<where/when>]`

- **Imperative.** It completes "If applied, this commit will …". Verbs: add, read, resolve, detect, reject, retry,
  link, open, rewrite, list, show, stop, remove, rename.
- **Never the project's name**: it is implied.
- **Scope** = the module, named as in the code (`results`, `bench`). Don't start the summary with it.
- **Lowercase, no period, aim for 50 characters, 72 at most.** The " (#N)" a forge appends on squash does not count.
- **type:** `feat`/`fix` (and `security`) for what a user notices; `refactor`, `perf`, `test`, `docs`, `build`, `ci`,
  `chore` otherwise. A breaking change adds `!`.
- **fix** names the behaviour that is now right; the wrong one goes in the body.

| Not | But |
|---|---|
| feat(results): Added M4 Max results for Llama 3.1 8B. | feat(results): add M4 Max results for Llama 3.1 8B |
| results: my hardware | feat(results): add m4-max-128gb-40gpu results |
| fix(bench): the token count is wrong for streamed replies | fix(bench): count streamed output tokens |

## Body

Blank line after the title. Then why (the problem, evidence), then what changes for the user. Wrap at 72.
Trailers last. A project's own rules (its types, scopes, no AI credit) win over this skill.

## Check

    uv run .claude/skills/commit-messages/commit_messages.py title "<title>"
    uv run .claude/skills/commit-messages/commit_messages.py message .git/COMMIT_EDITMSG

ERROR breaks the standard (exit 1), NOTE is a hint. The project name comes from the checkout (folder and origin
repository); `--project a,b` sets it. As a hook: `.git/hooks/commit-msg` runs `message "$1"`. The checker needs only
Python 3.11 (`python3` works as well as `uv run`).

Sources: Chris Beams' seven rules, Conventional Commits 1.0, the Linux kernel's "Describe your changes".
