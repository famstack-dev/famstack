# AGENT - Operator role

Goal: run famstack on a Mac safely. Install, lifecycle, troubleshoot,
back up. **No code changes from this role** - that is the engineer role
(see [dev.md](dev.md)).

For full prose, see [../admin-guide.md](../admin-guide.md). This file is
the compact decision layer; the admin guide is the manual.

## Mental model in 3 lines

1. `stack.toml` (per-host config) + each stacklet's `stacklet.toml` → render `.env` on every `stack up`. `.env` is **derived**, never edit it.
2. Every stacklet lives under `stacklets/<id>/`, or under `~/famstack-extensions/<id>/` if it does not ship with famstack. All persistent data lives under `~/famstack-data/<id>/`. No exceptions, except `~/famstack-data/.snapshots/`: the snapshots of the stacklets' state and the state a rollback replaced.
3. State is **derived**, not stored. Container existence == "running"; container absence + data dir absence == "available". There is no enabled-list. A stacklet without containers is running while `.stack/<id>.up` exists, which `stack up` writes and `stack down` deletes.

## Hardware preconditions

- macOS on Apple Silicon (M1+).
- 16 GB RAM minimum; 32 GB recommended (AI quality, especially non-English).
- Homebrew installed. It is the only manual dep - it pulls everything else.
- OrbStack running. Not Docker Desktop: it can cause high CPU usage and a sluggish system, and the installer warns when it finds only Docker Desktop.

If a precondition is missing, `./stack` prints exactly what to do. Don't improvise.

## Command map: idempotency & blast radius

| Command | Idempotent | Destructive | Touches |
|---|---|---|---|
| `./stack` | yes | no | installer: on a fresh clone of `main` with no `stack.toml`, first offers the newest release and switches to the picked tag; dependency checks, `stack.toml`, admin password, the AI's route when `[ai]` names none (famstack's oMLX, your own server, no AI for now), core; with famstack's oMLX starts the AI's install as a background job; opens the dashboard, whose first run sets up the family |
| `./stack install --family <file> --yes` | yes | no | installs without asking: dependency checks that fail plainly, `stack.toml`, admin password, the family (`stack family set`), core; prints the dashboard's address and the QR code that pairs the first admin's phone (`--no-pair` leaves it out). Stops with exit 1 when core waits for its snapshot, and names `stack restart core` |
| `./stack up <id>...` | yes | no | starts containers, renders `.env`, runs hooks; a first run asks setup questions, or takes `--answer key=value` / `--answers <file>`. A running stacklet on another release starts on the checkout's code, without a snapshot. Refuses a stacklet after a failed snapshot (`stack restart <id> --with-snapshot`, or `stack restart <id>` without one) or in a stopped rollback (`stack rollback`). A refusal changes nothing |
| `./stack configure <id>` | yes | no | asks or answers a stacklet's setup questions, installs nothing; `--json` prints the next form or `{"ready": true}` |
| `./stack down <id>...` | yes | no | stops containers; data preserved. Several ids: spaces or commas |
| `./stack down all` | yes | no | stops every running stacklet in reverse dep order. When infra runs it asks first, because infra serves DNS. `--yes` skips the question. Without a terminal and without `--yes` it stops nothing and exits 1 |
| `./stack restart [<id>...]` | yes | no | `down` + `up`; several ids as for `down`; with no argument, only the stacklets running stale code. A running infra is not stopped: the restart recreates it in place after the other stacklets are up, because it serves DNS for the house. `--with-snapshot` stops it with the others. No snapshot unless `--with-snapshot`: then a stacklet that starts on a new release gets a snapshot in `~/famstack-data/.snapshots/` first, while it is stopped; the newest 3 stay. A snapshot that fails starts nothing on the new release: the stacklet waits, and `stack up` refuses it, until `stack restart <id> --with-snapshot` takes the snapshot or `stack restart <id>` starts it without one |
| `./stack destroy <id>...` | yes | **YES** | removes containers + `~/famstack-data/<id>/` + secrets; a not set up stacklet's data folder with files only after its own question or `--yes` |
| `./stack uninstall` | yes | **YES, EVERYTHING** | tears down every stacklet, removes the config; deletes all data and its secrets only when the admin types `delete` |
| `./stack snapshot create <id>...` | no | no | Stops the stacklets and takes a snapshot of their data in `~/famstack-data/.snapshots/<time>/`. Then it starts them again. It refuses a stacklet whose last snapshot failed or whose rollback stopped halfway, with the text of `stack up`. |
| `./stack snapshot list` | yes | no | Lists the snapshots, newest first. It also lists the states a rollback replaced and the folders that are not whole. |
| `./stack snapshot remove <name>` | refuses a second time | **YES** | Deletes one entry of the list after a confirmation, or with `--yes`. It refuses any other name and what an open rollback needs. |
| `./stack rollback [<snapshot>]` | yes | no | Goes back to the newest snapshot, or the named one, after a confirmation. The current state moves to `.snapshots/replaced/<time>/`. It refuses local edits in the checkout. It also refuses when the Mac no longer holds an image of the snapshot. After a rollback that stopped halfway, `stack up` refuses its stacklets until `stack rollback` finished it, also after the checkout. Run the rollback again to finish it. A stop inside the checkout: the admin guide, "What if a rollback stopped halfway?". |
| `./stack update [<tag>]` | yes | no | moves the checkout to a release, then restarts the running stacklets that the release changes (`stack restart --yes <the plan's ids>` as its own process); refuses `--with-snapshot` together with `--no-restart`; `--with-snapshot` takes a snapshot before each restart; `--no-restart` only moves and prints what to restart |
| `./stack extensions list` | yes | no | the catalog's extensions and what is installed; creates no extension dir |
| `./stack extensions add <id\|git-url> [<id>]` | refuses a second time | no | copies one extension into the first extension dir and starts nothing; warns first for any repo but the catalog (`--yes` skips only the question) |
| `./stack list` | yes | no | reports state |
| `./stack status` | yes | no | runs health checks |
| `./stack logs <id>` | yes | no | tail container logs |
| `./stack errors` | yes | no | recent error logs (24h) |
| `./stack host` | yes | no | disk / memory / uptime |
| `./stack app install` | yes | no | builds the menu bar app from the checkout, puts it in `/Applications` and opens it; again after an update |
| `./stack config [--secrets]` | yes | no | prints resolved config |
| `./stack family` | yes | no | shows the family: name, web address, people with relation, words, role, email |
| `./stack family set --from <file>` | yes | no | writes `users.toml` and `stack.toml` from a TOML or JSON file (`-` for stdin); refuses with every problem named and writes nothing; refuses new, renamed or removed people once messages is set up |
| `./stack devices [list]` | yes | no | the phones and browsers paired with the home address: person, name, when added and last seen |
| `./stack devices pair <person>` | no | no | prints a one-time QR code and its address in the terminal (ssh too) and waits until the person's phone opened it; exit 1 when it expired or Ctrl-C ended it. `--json`: the address and its end, no wait |
| `./stack devices allow <code> [--as <person>\|--shared <name>]` | refuses a second time | no | lets in the browser that waits with that code (`K7MP-4XQD`, any case, dash or not), as the family's first admin's device, `--as` that person's or a shared one; asks core's tools server on the Mac's address, as the allow page does; ten wrong codes in a minute make it wait a minute. The Server room runs it for an admin, also as a reply `allow` to the waiting notice |
| `./stack devices dismiss <code>` | refuses a second time | no | ends the request of the browser that waits with that code, as Dismiss on the Devices page; the browser is not let in, says that nobody let it in, and shows a new code when it asks again. The Server room runs it for an admin, also as a reply `dismiss` to the waiting notice |
| `./stack devices admin-link [--page setup\|dashboard]` | yes | no | prints the link that opens the Mac's address (`http://127.0.0.1:42002`) with the admin key, the key under it, and the ssh tunnel; makes the key on its first run (`.stack/admin-key`, 0600). `--json`: the same as one object |
| `./stack devices remove <id>` | yes | no | removes one paired device; its next page on the home address is "This browser does not know you yet" |
| `./stack ai models` | yes | no | lists installed AI models |
| `./stack ai switch <url>` | yes | no | points `[ai]` at an AI server the stack does not manage; checks it, asks it one tiny question and keeps the answer, installs nothing, restarts nothing. Warns when the address is outside the home network. `--key -` reads the key from stdin. The setup page's "Use your own AI server" runs it |
| `./stack ai switch managed` | yes | no | moves `[ai]` to the engine the stack runs here: runs `stack up ai`, installing oMLX when missing; keeps the previous server if that fails |
| `./stack ai switch managed --no-start` | yes | no | writes `[ai]` for the engine the stack runs here and starts nothing; `stack up ai` then installs and starts it. The setup page's "Install oMLX" runs it, then starts the AI as a job |
| `./stack setup <id>` | yes | no | runs the stacklet's `on_install_success` hook again (tokens, seed data) on a running stacklet. It downloads no model: a model change is `./stack ai prepare` |
| `./stack ai recommended show` | yes | no | the settings the memory profile recommends for this Mac (profile, speech, models) and the server `[ai]` names; asks no server |
| `./stack ai prepare` | yes | no | installs oMLX from Homebrew and downloads the language model, the house voice and, with speech on, Whisper and its model for the oMLX the stack runs; skips what is done, goes on with a download that stopped. Holds only the AI's run lock, so other stacklets start meanwhile; `stack up ai` runs it first. Refuses while the oMLX app runs, and before a download the disk has no room for. For your own AI server it builds only Whisper, with speech on and no server of yours that transcribes; with no route or no AI it does nothing |
| `./stack ai check` | yes | no | asks the AI server `[ai]` names one tiny question with `[ai] default`: ok with the model, or the server's own error and exit 1. `--when-ready` waits until the server lists its models first. Keeps the answer in `.stack/ai.answer.json`, as `stack up ai`, `stack ai switch` and `stack ai key new` do; a failed answer for the current address, model and key keeps the setup's AI step open. `--last` prints the kept answer and asks nothing |
| `./stack ai key show` / `./stack ai key new` | yes / no | no | the key of the oMLX the stack manages: `show` says whether it is still `local` and whether `[ai]` holds the same key, `stack doctor` names both; `new` writes a new key into oMLX and `[ai]`, restarts oMLX and starts again what uses it. It changes nothing while `stack up` refuses a running stacklet that uses the key, and names `stack restart <ids>`. The oMLX app and other servers keep their own key |
| `./stack core schedule add <name> "<when>" -- <cmd>` | yes | no | runs a stacklet command at a time; `list`, `run`, `remove`, `log` |
| `./stack core web fetch <url>` | yes | no | reads one web page as the stack reads a link, in core's bot runner; a page it cannot read is a verdict, not an error |
| `./stack core firewall` | yes | no | reads macOS's firewall without admin rights and says whether it keeps phones away from the chat, with the fix; changes nothing |
| `./stack infra dns-token` | yes | no | stores or replaces the DNS provider API token (HTTPS in domain mode); `./stack up infra` applies it |

**Output contract:** every command returns JSON when piped or when `--json` is passed. Force human output with `--pretty`. Exit code 0 == success. Exit code 75 from `up`, `down`, `restart` or `destroy` == another run of that stacklet is still going on (one run per stacklet at a time); nothing was changed, wait and try again. A run of another stacklet, and `stack update`, does not fail: it waits until the current run ended (one run of the stack at a time) and says so.

**Applying config/compose changes to a running stacklet:** `stack up <id>` is the apply command for a change of your own on the release it runs, and `stack restart <id>` applies a new release. `stack up` re-renders `.env` and recreates that stacklet's containers. It force-recreates unconditionally (`docker.py compose_up`), because compose's config hash does not cover `env_file` *contents*, so a plain `up -d` would leave a container on stale env. That makes `up` and `restart` (= `down` + `up`) similar in cost; `restart` stops everything first (except a running infra, which it recreates last) and runs the stop hooks. Plain `docker compose restart` does neither: it won't re-render env or create new services.

## Invariants

- `stack up` is **always safe to re-run.** Failures leave the system in a valid intermediate state; re-running picks up where it failed.
- `.env` is a **derived artifact.** Never edit by hand. Overwritten on every `stack up`.
- `.stack/secrets.toml` is **gitignored** and contains generated passwords + tokens. Treat as a password export.
- **The memory curator is the family memory's one writer.** Every change (a filing, `stack memory write`, a card edit, a migration) goes through it, into its clone at `~/famstack-data/memory/vault`, and on to Forgejo. A change made while Forgejo is down waits in the clone and is pushed when Forgejo is back. Never commit, pull or reset in that clone by hand; people edit in Forgejo or their own clone.
- Data lives **outside the repo** at `~/famstack-data/<id>/`. That's the only mandatory backup.
- **Snapshots are not a backup.** `~/famstack-data/.snapshots/` stays on the same disk, and Time Machine skips it. Only `stack snapshot remove` deletes one by name, and the restart that applies a release keeps the newest 3.
- `~/.omlx/models/` holds LLM model files. Re-downloadable; not in `data_dir`.
- **Extension stacklets are source code, and nothing backs them up.** `~/famstack-extensions/<id>/` holds stacklets famstack does not ship. Only `stack extensions add` creates it, nothing deletes it, and it is outside the data dir the backup rule covers. Push it to a remote. `[core] extension_dirs` (a list, first entry wins a clash and is the one mounted into the bot runner) adds or moves search paths.
- **A stage is a claim, not a fault.** `stack list` and `stack status` group extensions in their own section and show a stage that is not stable. The warning on `stack up` means the stacklet can change or disappear between releases. Do not put anything irreplaceable in it.
- **Two famstack instances cannot run on the same Mac at the same time** - container names collide (`stack-<id>`). `stack down` the active one first.

## Danger zones

Refuse without explicit, scoped human approval:

| Action | Why |
|---|---|
| `./stack destroy <id>` | Deletes `~/famstack-data/<id>/` permanently. No undo. |
| `./stack uninstall` | Wipes every stacklet's data, secrets, runtime state, and config. |
| `./stack snapshot remove <name>` | Deletes the way back to a release, or the only copy of the state a rollback replaced. |
| `rm -rf ~/famstack-data/...` | Bypasses the CLI's safety prompts. |
| Editing `.env` directly | Will be silently overwritten next `stack up`. |
| Editing `.stack/secrets.toml` | Breaks every stacklet that depends on the changed secret. |
| Moving `data_dir` while stacklets are running | Bind mounts break. `stack down all --yes` first, then move, then `stack up`. |
| Changing `stack.toml [core] language` | Re-seeds Paperless taxonomy. Orphan tags require manual cleanup. |
| Switching `[core] domain` empty ↔ non-empty | Switches port mode ↔ domain mode. Needs `*.<domain>` and `<domain>` DNS records to the Mac, and the infra stacklet up. |
| Pointing the router's DNS at the Mac (infra) | Every device on the LAN then resolves through AdGuard; the Mac or AdGuard going down takes name resolution for the whole house with it. The admin changes the router, never an agent; note the previous DNS setting first. |
| `./stack down infra` / `./stack down all` / `./stack destroy infra` | `down all` asks first when infra runs. `--yes` skips the question. With the router pointing at the Mac, the house loses DNS until infra is back or the router is switched back. |

## Ports (42xxx range)

| Port | Stacklet | Service |
|---|---|---|
| 42000 | core | The home address, for paired devices only (`stack devices`): `/go/*` links, the dashboard, the card pages (`/card/<card id>`) and the memory's pages (`/memory`: the person's own page, `/memory/family`, `/memory/diary` (and `/memory/diary/<year>/<month>`), `/memory/person/<id>`, `/memory/topic/<card id>`, `/memory/sender/<card id>`, `/memory/documents`, `/memory/kind/<type>[/<id>]`, `/memory/senders`, `/memory/search?q=`, a card link's preview at `/memory/preview/<card id>`), to read; a person's own password on their own device; the only writes are allowing a browser by its code, "Not me" and removing one's own device; the setup answers "This happens on the Mac" (tool endpoints are internal to the `stack` network) |
| 42002 | core | The Mac's address, on this Mac only (bound to 127.0.0.1), for a browser with the admin key (`stack devices admin-link`): every page, with the family's passwords, the card browser's old address and the host's path for changes to the memory |
| 42010 | photos | Immich web + API |
| 42020 | docs | Paperless-ngx |
| 42030 | messages | Element web |
| 42031 | messages | Synapse (Matrix homeserver - phones connect here) |
| 42040 | code | Forgejo web |
| 222 | code | Forgejo SSH (macOS uses 22 itself) |
| 42050 | chatai | Open WebUI |
| 42060 | ai | oMLX |
| 42062 | ai | Whisper |
| 42070 | core | The family wiki (memory's Quartz), for paired devices only (`stack devices`); core forwards to the wiki container, which publishes no port |
| 42080 | infra | AdGuard admin (domain mode, Mac only) |
| 42081 | infra | AdGuard setup wizard, first run (domain mode, Mac only) |
| 53, 80, 443 | infra | DNS and the Caddy proxy (domain mode, whole LAN) |
| 42100-42199 | extensions | each extension's own ports (42100: web search); ADR-007 |

Port collisions: do not silently rebind. Surface them. The user's fix is "stop the offender" or switch to domain mode.

## Troubleshooting decision table

| Symptom | First check | Likely cause |
|---|---|---|
| "Docker is not running" | OrbStack icon present? | App not started. |
| "Port 42xxx already in use" | `lsof -nP -iTCP:<port> -sTCP:LISTEN` | Another service grabbed it. |
| Phone can't reach server | Same Wi-Fi? Guest network isolating clients? `./stack core firewall` | Network isolation, or the Mac's firewall (the command names the fix). |
| "Server not Matrix" on phone | `./stack status` → messages | Synapse down. `./stack restart messages`. |
| Mac IP keeps changing | Router DHCP behaviour | Set DHCP reservation on the router. |
| AI install fails at whisper.cpp build | `xcode-select -p` | Xcode CLT missing. `xcode-select --install`. |
| `brew: command not found` after install | PATH on Apple Silicon | Add `eval "$(/opt/homebrew/bin/brew shellenv)"` to `~/.zshrc`. |
| Letters filed without tags, the setup says the AI does not answer, or `stack status` shows the AI degraded with a server error | `./stack ai check` | The server lists its models but fails every answer, for example an oMLX app built for another macOS. Install the build for this Mac's macOS. |
| LLM OOM / very slow | RAM tier | Edit `[ai] default` to smaller model, then `./stack ai prepare`. |
| `stack list` shows ai as `remote` or `localhost` | `[ai] provider` in `stack.toml` | The stack uses an AI server it does not manage (`stack ai switch`): another machine, or an app on this Mac (`localhost`). `stack up ai` keeps it; `stack ai switch managed` switches back to this Mac. |
| Voice messages fail on a remote AI setup | `./stack ai switch <url>` output, "Voice messages" line | The AI server lists no speech-to-text model. Pass `--whisper <url>` for a speech server. |
| Disk full | `./stack host` | Likely the photo library. Move `data_dir` to external SSD. |
| Element warns "browser not supported", then never loads | Which address is open? | Port mode over the LAN IP: plain HTTP is not a secure context. On the server Mac open `http://localhost:42030`; other computers use the Element desktop app with `http://<ip>:42031`. |
| Wiki pages stale after filings | `docker logs stack-memory-curator` | The curator waits for about 3 minutes of quiet before it rebuilds topic pages. The text of the home and person pages waits for the nightly sweep. `./stack memory wiki update` writes what the filings since the last night touched, home and person pages included. `--home` or `--member <id>` writes the text of that page now. `--all` rebuilds everything, as at night. |
| Wiki shows old content entirely | `docker logs stack-memory-curator` | The curator owns the vault `git pull` (the wiki container is a read-only view). Curator down/stuck → vault and wiki go stale together. |
| Curator logs "vault: the memory's repository is not in Forgejo yet" | `./stack status` → memory, code | The curator clones the memory itself, from the repository memory's install creates in Forgejo. Code down or memory never installed: `./stack up code`, then `./stack up memory`. |
| `./stack memory pull` says changes wait | `./stack status` → code | Forgejo was down when they were written. They are safe in the curator's clone and go out by themselves once Forgejo answers. "Diverged" waits for a person: say so, do not reset or force anything. |

For symptoms not on this table: `./stack logs <id>` + `./stack errors`, paste output to the user. **Do not invent fixes.**

## Updating

A release is a git tag. `./stack update` moves the checkout to one and restarts what that staled, after the one confirmation. `--no-restart` only moves; `./stack restart` with no argument then restarts exactly those. `--dry-run` shows the plan, `--yes` skips the confirmation, a tag argument picks a release other than the one offered.

- **A pre-release is offered only to an instance already on one.** On a final release (`v0.4.1`), `update` and `doctor` know only finals: with `v0.5.0-beta.1` tagged the instance is up to date, and `v0.4.2` would be offered. On a pre-release they offer the newest release of all, so a beta tester moves from beta to beta and on to the final. Past a tag counts as on it (`v0.4.1-161-g…` is a final). Naming the tag (`./stack update v0.5.0-beta.1`) moves anyone onto a pre-release.
- **It restarts what the release staled.** New code on disk is not new code running. The plan names what restarts before the confirmation: stacklets the release changed *and* that are running, or every running stacklet when anything under `lib/` changed. A failed restart makes the update exit 1, with the checkout already moved.
- **A snapshot only on request.** `./stack update --with-snapshot` or `./stack restart --with-snapshot` takes one; nothing takes one on its own. A stacklet that is stopped at the restart gets no snapshot, and `./stack up <id>` then starts it on the new release with no way back. To update a stopped stacklet, run `./stack snapshot create <id>` before `./stack update`. The stacklet stays stopped. The update by hand (`git checkout <tag>`, then `./stack down all --yes && ./stack up all`) takes no snapshot either: take one first.
- **`./stack restart` with no argument applies it.** Every container is stamped at `stack up` with the commit it started from (`stack.commit`), a stacklet without containers in `.stack/<id>.up`, so `stack list` and `stack doctor` report a stacklet running code the checkout has moved past, and a bare `restart` restarts those. A container with no stamp is reported as unknown, never guessed about.
- **The restart pairs the admin's phone when no device is paired.** When `./stack restart` brings core up on an install with a family and an empty device list, it ends with the first admin's pairing QR code (only in a terminal; elsewhere the `stack devices pair <id>` command), names `stack devices admin-link` for the Mac's own pages, and tells the Server room once where to pair. It prints no key and posts no code.
- **Bots wait for the release's migrations.** The restart starts everything, then runs the migrations; until they have run the bots, the memory curator and the agent's commands hold, and the restart prints `Bots wait until these migrations have run: ...`. Messages sent meanwhile are answered afterwards. A migration that fails keeps them held: fix the cause, then `./stack up <id>`.
- **Local edits are set aside and put back.** If they collide with the release the whole update winds back: same release as before, edits in place, stash empty. Never leave a tree carrying conflict markers, a compose file with them in it does not parse.
- **Before v0.4.0-rc.1 there is no `update`.** By hand: `git fetch --tags && git checkout <tag> && ./stack doctor`, then restart what `git diff --name-only <old> <new> -- stacklets/` names.
- **Works from a branch or a fork.** On `main` it moves to the tag and says the branch is left behind (`git switch main` returns). Tags are fetched from every remote, so a fork needs the project added as a remote or there is nothing to update to.
- **A tag checkout is a detached HEAD.** `git pull` fails there. Never suggest `git pull origin main` as the fix: it succeeds and silently moves the instance onto unreleased code while `./stack version` still reports the last release.
- **`./stack version` now says what is running,** not what the source constant claims: `0.3.0-beta.3-104-g9a5bdc9-dirty` is the tag, the distance past it, the commit, and an unclean tree. `version`, `status`, `list`, `doctor` and `update` all print the same string. `./stack doctor` adds a warning when a newer release exists, without fetching, so that half is as fresh as the last `git fetch`.
- **The menu bar app is not updated with the checkout.** If the admin uses it (`/Applications/famstack.app`), run `./stack app install` again after an update; `update` reminds the admin when the app is installed. See the admin guide, "The menu bar app".
- **The instance survives a tag switch.** Config, secrets, data and `~/<product>-extensions/` are all outside git.
- **The diary keeps its cards across an update.** New diary prompts rewrite no card: the compile writes a card again only when its entry changed (a new reply, an edited message), so holding the nightly compile is not needed. It reports how many cards were made under older prompts. `./stack memory diary --preview 5` shows the five newest entries' cards as they are and as the current prompts make them, and writes nothing; `./stack memory diary --rebuild` then writes them all again, one model call per card.

Full prose: [../admin-guide.md](../admin-guide.md) § Updating.

## Backups

- **`~/famstack-data/`** - mandatory. Time Machine, restic, or rsync. Pick one.
- **`stack.toml`, `users.toml`, `.stack/secrets.toml`** - small, irreplaceable, gitignored. One-liner:
  ```bash
  tar czf famstack-config-$(date +%F).tgz stack.toml users.toml .stack/
  ```
- **`~/famstack-extensions/`** - only if the instance has one. Source code for stacklets famstack does not ship; a git remote counts.
- **`~/.omlx/models/`** - re-downloadable; skip.

## Boundaries

This role describes operating an existing famstack install. Do NOT, from the operator role:

- Edit code in `stacklets/`, `lib/`, or `tests/`. That's the engineer role; see [dev.md](dev.md).
- Create or merge PRs.
- Run `./stack uninstall` to "start fresh" without explicit user approval.
- Suggest exact config strings (URLs, ports, IPs, field names) from memory. Verify against `stack.toml`, the user guide, or `./stack config`.

When in doubt: `./stack status` and ask.
