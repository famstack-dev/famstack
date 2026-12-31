# AGENT - Operator role

Goal: run famstack on a Mac safely. Install, start, stop, troubleshoot and back up. The manual is the [admin guide](../admin-guide.md).

## Mental model

1. `stack.toml` (per-host config) and each stacklet's `stacklet.toml` render `.stack/env/<id>.env` on every `stack up`. That file is derived.
2. A stacklet lives in `stacklets/<id>/`, or in `~/famstack-extensions/<id>/` when it does not ship with famstack. Its persistent data lives in `~/famstack-data/<id>/`. The one exception is `~/famstack-data/.snapshots/`, which holds the snapshots and the state a rollback replaced.
3. State is derived, not stored. There is no list of enabled stacklets. A stacklet with containers is running when its containers exist. It is available when neither containers nor a data directory exist. A stacklet without containers is running while `.stack/<id>.up` exists (`stack up` writes it, `stack down` deletes it).
4. One stored fact is an admin's action: `.stack/stopped.json` lists the ids `stack down` stopped. A bare `stack up` starts them again. It does not say what is set up or running.

## Hardware preconditions

- macOS on Apple Silicon (M1 or later), with 16 GB RAM minimum. 32 GB is recommended for AI quality, especially in languages other than English.
- Homebrew. It is the only manual dependency, and it pulls everything else.
- Python 3.11 or newer (`brew install python`). The `python3` of Apple's Command Line Tools is 3.9, and `./stack` refuses it.
- OrbStack, running. Do not use Docker Desktop: it can cause high CPU usage and a slow system. The installer warns when it finds only Docker Desktop.
- If a precondition is missing, `./stack` prints what to do. Do not improvise.

## Command map

| Command | Idempotent | Destructive | What it does |
|---|---|---|---|
| `./stack` / `install --family <file> --yes` | yes | no | The installer, and the installer without questions. |
| `./stack up <id>...` / `up` | yes | no | Starts containers, renders the settings, runs hooks. Removes the container of a service that the release dropped. A bare `up` starts the stacklets `stack down` stopped, and nothing else. With none stopped it says `Nothing to start` and exits 0. |
| `./stack configure <id>` | yes | no | Asks or answers a stacklet's setup questions. Installs nothing. `--json` prints the next form or `{"ready": true}`. |
| `./stack down <id>...` / `down all` / `down` | yes | no | Stops containers. Data stays. Give several ids with spaces or commas. `down all` stops every running stacklet in reverse dependency order. A bare `down` is `down all`. It adds each stacklet it stops to `.stack/stopped.json`. |
| `./stack restart [<id>...]` | yes | no | `down` and `up`. Takes several ids as `down` does. |
| `./stack destroy <id>...` | yes | **YES** | Removes containers, `~/famstack-data/<id>/` and secrets. |
| `./stack uninstall` | yes | **YES, EVERYTHING** | Tears down every stacklet and removes the config. |
| `./stack snapshot create <id>...` | no | no | Stops the stacklets, snapshots their data, starts them again. |
| `./stack snapshot list` | yes | no | Lists snapshots, newest first. |
| `./stack snapshot remove <name>` | refuses a second time | **YES** | Deletes one entry of the list. |
| `./stack rollback [<snapshot>]` | yes | no | Goes back to a snapshot. |
| `./stack update [<tag>]` | yes | no | Moves the checkout to a release and restarts what it changes. |
| `./stack extensions list` | yes | no | Lists the catalog's extensions and what is installed. Creates no extension dir. |
| `./stack extensions add <id\|git-url> [<id>]` | refuses a second time | no | Copies one extension into the first extension dir. Starts nothing. Warns first for any repo but the catalog. `--yes` skips only the question. |
| `./stack extensions update [<id>...]` | yes | no | Updates installed extensions from their repo's default branch. Keeps admin files and starts or stops nothing. |
| `./stack list` / `./stack status` | yes | no | Reports state / runs health checks. |
| `./stack logs <id>` / `errors` / `host` | yes | no | Tails container logs / shows recent error logs (24 hours) / shows disk, memory and uptime. |
| `./stack app install` | yes | no | Builds the menu bar app, puts it in `/Applications` and opens it. Run it again after an update. |
| `./stack config [--secrets]` / `ai models` | yes | no | Prints the resolved config / lists installed AI models. |
| `./stack env <id> [--show]` | yes | no | Prints the settings the stack renders for a stacklet. Secrets are `(hidden)`, and `--show` prints them. |
| `./stack family` / `family set --from <file>` | yes | no | Shows the family: name, web address, people with relation, words, role and email. `set` writes `users.toml` and `stack.toml` from a TOML or JSON file. |
| `./stack devices pair <person>` | no | no | Prints a one-time QR code and waits for the phone. |
| `./stack devices allow <code> [--as <person>\|--shared <name>]` / `devices dismiss <code>` | refuses a second time | no | Lets in the browser that waits with that code / ends its request. |
| `./stack devices admin-link [--page setup\|dashboard]` | yes | no | Prints the link for the Mac's own address. |
| `./stack devices [list]` / `devices remove <id>` | yes | no | Lists the phones and browsers paired with the home address: person, name, when added and last seen. `remove` removes one, and its next page on the home address is "This browser does not know you yet". |
| `./stack ai switch <url>` / `ai switch managed [--no-start]` | yes | no | Points `[ai]` at an AI server the stack does not manage / moves it to the engine the stack runs here. |
| `./stack setup <id>` | yes | no | Runs the stacklet's `on_install_success` hook again (tokens, seed data) on a running stacklet. It downloads no model. A model change is `./stack ai prepare`. |
| `./stack ai recommended show` | yes | no | Shows the settings the memory profile recommends for this Mac (profile, speech, models) and the server `[ai]` names. Asks no server. |
| `./stack ai prepare` / `ai check` | yes | no | Installs and downloads what the AI needs / asks the AI server one tiny question. |
| `./stack ai key show` / `./stack ai key new` | yes / no | no | Shows or replaces the key of the oMLX the stack manages. |
| `./stack core schedule add <name> "<when>" -- <cmd>` | yes | no | Runs a stacklet command at a time. Also `list`, `run`, `remove` and `log`. |
| `./stack core web fetch <url>` | yes | no | Reads one web page as core's bot runner reads a link. A page it cannot read is a verdict, not an error. |
| `./stack core firewall` | yes | no | Reads macOS's firewall without admin rights. Says whether it keeps phones away from the chat, and gives the fix. Changes nothing. |
| `./stack infra dns-token` | yes | no | Stores or replaces the DNS provider API token (HTTPS in domain mode). `./stack up infra` applies it. |

**Output contract.** Every command returns JSON when piped or with `--json`. `--pretty` forces human output, and exit code 0 means success. Exit code 75 from `up`, `down`, `restart` or `destroy` means another run of that stacklet is going on and nothing changed. A stacklet has one run at a time. Wait and try again.

The stack runs one run at a time. A run of another stacklet, or `stack update`, waits in a queue and says so.

**Applying a config or compose change to a running stacklet.** Run `stack up <id>` to apply a change of your own on the release the stacklet runs. Run `stack restart <id>` to apply a new release. `stack up` renders the settings again and recreates that stacklet's containers. It always recreates them, because compose's config hash does not cover the contents of `env_file`.

A plain `up -d` would leave a container on a stale environment. Therefore `up` and `restart` cost about the same. `restart` is `down` plus `up`: it stops everything first and runs the stop hooks. A running infra is the exception: `restart` recreates it last. A plain `docker compose restart` renders no environment again and creates no new services.

## Command details

- `./stack` on a fresh clone of `main` with no `stack.toml` first offers the newest release and switches to the one you pick. It then checks dependencies, writes `stack.toml`, sets the admin password and installs core. When `[ai]` names no route, it asks for one: famstack's oMLX (installed as a background job), your own server, or no AI for now. It opens the dashboard, whose first run sets up the family.
- `install --family <file> --yes` asks nothing and stops plainly on a failed dependency check. It runs `stack family set` and installs core. It prints the dashboard's address and the QR code that pairs the first admin's phone (`--no-pair` leaves it out). It exits 1 when core waits for its snapshot, and names `stack restart core`.
- A first `stack up` asks the setup questions, or takes `--answer key=value` or `--answers <file>`. A running stacklet on another release starts on the checkout's code, with no snapshot. `stack up` refuses a stacklet after a failed snapshot (run `stack restart <id> --with-snapshot`, or `stack restart <id>` to start without one) and a stacklet in a stopped rollback (run `stack rollback`). A refusal changes nothing.
- `down all` asks first when infra runs, because infra serves DNS. Without a terminal and without `--yes`, it stops nothing and exits 1. `destroy` asks before it removes the data folder of a stacklet that is not set up and has files. `--yes` skips both questions. `uninstall` deletes all data and its secrets only when the admin types `delete`.
- With no argument, `restart` restarts only the stacklets that run stale code. A running infra is not stopped: the restart recreates it in place after the other stacklets are up, because infra serves DNS for the house. `restart` takes no snapshot unless you pass `--with-snapshot`, which also stops infra with the others. Then a stacklet that starts on a new release gets a snapshot first, while it is stopped. It lands in `~/famstack-data/.snapshots/`. A failed snapshot starts nothing on the new release: the stacklet waits, and `stack up` refuses it as above.
- `restart` pulls and builds every image before it stops anything. A failed build stops nothing and exits 1.
- `snapshot create` stops the stacklets, takes a snapshot of their data in `~/famstack-data/.snapshots/<time>/` and starts them again. It refuses a stacklet whose last snapshot failed or whose rollback stopped halfway. The refusal is the same as the refusal of `stack up`.
- `snapshot list` lists the snapshots, newest first. It also lists the states a rollback replaced and the folders that are not whole. `snapshot remove` deletes one entry after a confirmation, or with `--yes`. It refuses any other name and what an open rollback needs.
- `rollback` asks for a confirmation. Then it goes back to the newest snapshot, or to the one you name. It moves the current state to `.snapshots/replaced/<time>/`. It refuses local edits in the checkout, and a snapshot whose image the Mac no longer holds. A rollback that stopped halfway makes `stack up` refuse its stacklets until `stack rollback` finishes it, also after the checkout. See [Snapshots and rollback](../admin-guide.md#snapshots-and-rollback) and [what to do](../admin-guide.md#what-if-a-rollback-stopped-halfway).
- `family set --from <file>` takes `-` for stdin. It refuses with every problem named and writes nothing. It refuses new, renamed or removed people once messages is set up.
- `devices pair <person>` prints the QR code and its address in the terminal, also over ssh. It waits until the person's phone opened it. It exits 1 when the code expired or Ctrl-C ended it. `--json` prints the address and its end, and does not wait.
- `devices allow <code>` lets in the browser that waits with that code, in any case, dash or not. It asks core's tools server on the Mac's address, as the allow page does. Without `--as` or `--shared`, the device is the first admin's. Ten wrong codes in a minute make the command wait a minute.
- `devices dismiss <code>` ends that request. The browser is not let in. It says nobody let it in, and shows a new code when it asks again. The Server room runs both for an admin, also as a reply `allow` or `dismiss` to the waiting notice.
- `devices admin-link` prints the link that opens the Mac's address (`http://127.0.0.1:42002`) with the admin key, the key and the ssh tunnel. It makes the key on its first run (`.stack/admin-key`, mode 0600). `--json` prints the same as one object. See [How does a device get paired?](../admin-guide.md#how-does-a-device-get-paired) and [What is the admin key?](../admin-guide.md#what-is-the-admin-key).
- `ai switch <url>` checks the server, asks it one tiny question and keeps the answer. It installs and restarts nothing, and warns when the address is outside the home network. `--key -` reads the key from stdin.
- `ai switch managed` runs `stack up ai`, which installs oMLX when it is missing. It keeps the previous server if that fails. With `--no-start` it writes `[ai]` only, and `stack up ai` then installs and starts the engine. The setup page's "Install oMLX" runs it, then starts the AI as a job. Its "Use your own AI server" runs `ai switch <url>`.
- `ai prepare` installs oMLX from Homebrew and downloads the language model and the house voice. With speech on, it also gets Whisper and its model for the oMLX the stack runs. It skips what is done and resumes a stopped download. `stack up ai` runs it first. It holds only the AI's run lock, which lets other stacklets start meanwhile.
- `ai prepare` refuses while the oMLX app runs, and a download the disk has no room for. For your own AI server it builds only Whisper, with speech on and no server of yours that transcribes. With no route or no AI, it does nothing.
- `ai check` asks the server `[ai]` names one tiny question with `[ai] default`. The answer is ok with the model, or the server's own error and exit 1. `--when-ready` first waits until the server lists its models. `--last` prints the kept answer and asks nothing. `ai check` keeps its answer in `.stack/ai.answer.json`, as `stack up ai`, `stack ai switch` and `stack ai key new` do. A failed answer for the current address, model and key keeps the setup's AI step open.
- `ai key show` says whether the key is still `local` and whether `[ai]` holds the same key, as `stack doctor` does. `ai key new` writes a new key into oMLX and `[ai]`, restarts oMLX and starts again what uses it. It changes nothing while `stack up` refuses a running stacklet that uses the key, and names `stack restart <ids>`. The oMLX app and other servers keep their own key.
- `extensions update [<id>...]` replaces each installed extension with the newest version on its repo's default branch. It refuses a running extension and tells you to run `stack down <id>` first. It also refuses a changed recorded file. For a `.source.toml` without `[files]`, it rebuilds the list from the recorded commit first. It keeps every file it did not write (`.env`, local config, `.venv`). Apply the new code with `stack up <id>`, and run `stack restart core` when the extension ships a bot. Non-catalog repos warn first, and `--yes` skips only the question.

## Invariants

- `stack up` is **always safe to re-run.** A failure leaves a valid intermediate state, and a re-run picks up where it failed.
- `.stack/secrets.toml` is **gitignored**. It holds generated passwords and tokens. Treat it as a password export.
- **The memory curator is the family memory's one writer.** Every write goes through it: filings, `stack memory write`, card edits and migrations. It writes into its clone at `~/famstack-data/memory/vault` and pushes to Forgejo. A change made while Forgejo is down waits in the clone until Forgejo is back. Never commit, pull or reset in that clone by hand. People edit in Forgejo or in their own clone.
- Data lives **outside the repo** at `~/famstack-data/<id>/`. That is the only mandatory backup. **Snapshots are not a backup.** `~/famstack-data/.snapshots/` stays on the same disk, and Time Machine skips it. Only `stack snapshot remove` deletes one by name. The restart that applies a release keeps the newest 3.
- **Extension stacklets are source code, and nothing backs them up.** `~/famstack-extensions/<id>/` holds stacklets famstack does not ship. Only `stack extensions add` creates it, and nothing deletes it. It is outside the data dir the backup rule covers. Push it to a remote. `[core] extension_dirs` adds or moves search paths: the first entry wins a clash and is mounted into the bot runner.
- **A stage is a claim, not a fault.** `stack list` and `stack status` group extensions apart and show a stage that is not stable. The warning on `stack up` means the stacklet can change or disappear between releases. Put nothing irreplaceable in it.
- **Two famstack instances cannot run on the same Mac at the same time.** Container names (`stack-<id>`) collide. Run `stack down` on the active one first.

## Danger zones

Refuse these without explicit, scoped human approval.

| Action | Why |
|---|---|
| `./stack destroy <id>` | Deletes `~/famstack-data/<id>/` permanently. No undo. |
| `./stack uninstall` | Wipes every stacklet's data, secrets, runtime state and config. |
| `./stack snapshot remove <name>` | Deletes the way back to a release, or the only copy of the state a rollback replaced. |
| `rm -rf ~/famstack-data/...` | Bypasses the CLI's safety prompts. |
| Editing `.stack/env/<id>.env` directly | The next `stack up` overwrites it silently. |
| Editing `.stack/secrets.toml` | Breaks every stacklet that depends on the changed secret. |
| Moving `data_dir` while stacklets are running | Bind mounts break. Run `./stack down all --yes`, move, then `./stack up`. |
| Changing `stack.toml [core] language` | Re-seeds the Paperless taxonomy. Orphan tags need manual cleanup. |
| Switching `[core] domain` between empty and non-empty | Switches port mode and domain mode. It needs `*.<domain>` and `<domain>` DNS records to the Mac, and the infra stacklet up. |
| Pointing the router's DNS at the Mac (infra) | Every device on the LAN then resolves through AdGuard. If the Mac or AdGuard goes down, the whole house loses name resolution. The admin changes the router, never an agent. Note the previous DNS setting first. |
| `./stack down infra` / `./stack down all` / `./stack destroy infra` | With the router pointing at the Mac, the house loses DNS until infra is back or the router is switched back. |

## Ports (42xxx range)

| Port | Stacklet | Service |
|---|---|---|
| 42000 | core | The home address, for paired devices only (`stack devices`). `stack status` shows it as **Home address**. |
| 42002 | core | The Mac's address, on this Mac only (bound to 127.0.0.1). A browser with the admin key opens it (`stack devices admin-link`). It shows every page. It also shows the family's passwords, the card browser's old address and the host's path for changes to the memory. |
| 42010, 42020 | photos, docs | Immich web and API, Paperless-ngx |
| 42030, 42031 | messages | Element web, and Synapse (Matrix homeserver). Phones connect to Synapse. |
| 42040, 222 | code | Forgejo web, and Forgejo SSH (macOS uses 22 itself). |
| 42050 | chatai | Open WebUI |
| 42060, 42062 | ai | oMLX, Whisper |
| 42070 | core | The old address of the family wiki. Each path redirects to `/memory` on the home address. |
| 42080, 42081 | infra | AdGuard admin, and its setup wizard on the first run (domain mode, Mac only) |
| 53, 80, 443 | infra | DNS and the Caddy proxy (domain mode, whole LAN) |
| 42100-42199 | extensions | Each extension's own ports (42100: web search). See ADR-007. |

Do not rebind a port silently on a collision. Surface it. The fix is to stop the offender or switch to domain mode.

**The home address (port 42000)** serves the `/go/*` links, the dashboard and the card pages (`/card/<card id>`). It serves these memory pages: `/memory` (the person's own page), `/memory/family`, `/memory/diary`, `/memory/diary/<year>/<month>`, `/memory/person/<id>`, `/memory/topic/<card id>`, `/memory/sender/<card id>`, `/memory/documents`, `/memory/kind/<type>[/<id>]`, `/memory/tag/<tag>`, `/memory/senders`, `/memory/search?q=` and `/memory/preview/<card id>`. A person sets their own password on their device. It writes only to allow a browser by its code, to say "Not me" and to remove one's own device. Tool endpoints stay internal to the `stack` network, and the setup says "This happens on the Mac".

## Troubleshooting decision table

| Symptom | First check | Likely cause |
|---|---|---|
| "Docker is not running" | Is the OrbStack icon present? | The app is not started. |
| "Port 42xxx already in use" | `lsof -nP -iTCP:<port> -sTCP:LISTEN` | Another service took the port. |
| Phone can't reach server | Same Wi-Fi? Does a guest network isolate clients? `./stack core firewall` | Network isolation, or the Mac's firewall. The command names the fix. |
| "Server not Matrix" on phone | `./stack status` → messages | Synapse is down. Run `./stack restart messages`. |
| Mac IP keeps changing | Router DHCP behaviour | Set a DHCP reservation on the router. |
| AI install fails at whisper.cpp build | `xcode-select -p` | Xcode CLT is missing. Run `xcode-select --install`. |
| `brew: command not found` after install | PATH on Apple Silicon | Add `eval "$(/opt/homebrew/bin/brew shellenv)"` to `~/.zshrc`. |
| Letters filed without tags / the setup says the AI does not answer / `stack status` shows the AI degraded with a server error | `./stack ai check` | The server lists its models but fails every answer. An example is an oMLX app built for another macOS. Install the build for this Mac's macOS. |
| LLM OOM or very slow | RAM tier | Edit `[ai] default` to a smaller model, then run `./stack ai prepare`. |
| `stack list` shows ai as `remote` or `localhost` | `[ai] provider` in `stack.toml` | The stack uses an AI server it does not manage (`stack ai switch`): another machine, or an app on this Mac (`localhost`). `stack up ai` keeps it. `stack ai switch managed` switches back to this Mac. |
| Voice messages fail on a remote AI setup | The "Voice messages" line of the `./stack ai switch <url>` output | The AI server lists no speech-to-text model. Pass `--whisper <url>` for a speech server. |
| Disk full | `./stack host` | Likely the photo library. Move `data_dir` to an external SSD. |
| Element warns "browser not supported", then never loads | Which address is open? | Port mode over the LAN IP: plain HTTP is not a secure context. On the server Mac, open `http://localhost:42030`. Other computers use the Element desktop app with `http://<ip>:42031`. |
| Every memory page says that the memory does not answer, and `./stack status` shows memory healthy | `docker logs stack-core-tools` | Core has no current token, because the memory was set up after core started. Run `./stack up core`. |
| A text of the AI on a memory page is old or missing | `docker logs stack-memory-curator` | The curator writes these texts after about 3 minutes without a change, and at night. The cards on the page are never behind. The old text stays while the curator is down or the AI does not answer. |
| Curator logs "vault: the memory's repository is not in Forgejo yet" | `./stack status` → memory, code | The curator clones the memory from the repository memory's install creates in Forgejo. Code is down or memory was never installed. Run `./stack up code`, then `./stack up memory`. |
| `./stack memory pull` says changes wait | `./stack status` → code | Forgejo was down when the changes were written. They are safe in the curator's clone. They go out by themselves once Forgejo answers. "Diverged" waits for a person: say so. Do not reset or force anything. |

For symptoms not in this table, run `./stack logs <id>` and `./stack errors`. Paste the output to the user. **Do not invent fixes.** More cases: [Troubleshooting](../admin-guide.md#troubleshooting).

## Updating

A release is a git tag. `./stack update` moves the checkout to a release and restarts what that staled. It asks for one confirmation. `--no-restart` only moves and prints what to restart, and a bare `./stack restart` then restarts exactly those. `--dry-run` shows the plan and `--yes` skips the confirmation. A tag argument picks another release than the one offered.

The update restarts through `stack restart --yes <the plan's ids>`, run as its own process. Full text: [Updating](../admin-guide.md#updating).

- **A pre-release is offered only to an instance already on one.** On a final release, `update` and `doctor` know only finals: with `v0.5.0-beta.1` tagged, the instance is up to date and `v0.4.2` would be offered. On a pre-release they offer the newest release of all: a beta tester moves from beta to beta to the final. Naming the tag (`./stack update v0.5.0-beta.1`) moves anyone onto a pre-release. Past a tag counts as on it: `v0.4.1-161-g…` is a final.
- **It restarts what the release staled.** New code on disk is not new code running. The plan names what restarts before the confirmation. That is every running stacklet the release changed, or every running stacklet when anything under `lib/` changed. A failed restart makes the update exit 1, with the checkout already moved.
- **A snapshot only on request.** `./stack update --with-snapshot` or `./stack restart --with-snapshot` takes one before each restart. Nothing takes one on its own, and `--no-restart` refuses it. A stacklet stopped at the restart gets none, and `./stack up <id>` then starts it on the new release with no way back. To update a stopped stacklet, run `./stack snapshot create <id>` before `./stack update`, which leaves the stacklet stopped. Take one first for an update by hand (`git checkout <tag>`, then `./stack down all --yes && ./stack up all`) too.
- **A bare `./stack restart` applies it.** `stack up` stamps every container with the commit it started from (`stack.commit`). A stacklet without containers has its stamp in `.stack/<id>.up`. `stack list` and `stack doctor` report a stacklet that runs code the checkout has moved past. A container with no stamp is reported as unknown, never guessed about.
- **The restart pairs the admin's phone when no device is paired.** This applies when it brings core up on an install with a family and an empty device list. It ends with the first admin's pairing QR code, only in a terminal. Elsewhere it prints the `stack devices pair <id>` command. It names `stack devices admin-link` for the Mac's own pages, and tells the Server room once where to pair. It prints no key and posts no code.
- **Bots wait for the release's migrations.** The restart starts everything, then runs the migrations. Until then, the bots, the memory curator and the agent's commands hold. The restart prints `Bots wait until these migrations have run: ...`. Messages sent meanwhile are answered afterwards. A failed migration keeps them held: fix the cause, then run `./stack up <id>`.
- **Local edits are set aside and put back.** If they collide with the release, the whole update winds back. The release is the same as before, the edits are in place and the stash is empty. Never leave conflict markers in the tree, because a compose file with them does not parse.
- **Before v0.4.0-rc.1 there is no `update`.** Run `git fetch --tags && git checkout <tag> && ./stack doctor`. Then restart what `git diff --name-only <old> <new> -- stacklets/` names.
- **It works from a branch or a fork.** On `main`, `update` moves to the tag and says the branch is left behind. Tags come from every remote. A fork needs the project added as a remote, or there is nothing to update to.
- **A tag checkout is a detached HEAD.** `git pull` fails there. Never suggest `git pull origin main`. It succeeds, and it silently moves the instance onto unreleased code while `./stack version` still reports the last release. `git switch main` returns to the branch.
- **`./stack version` says what is running,** not what the source constant claims. `0.3.0-beta.3-104-g9a5bdc9-dirty` is the tag, the distance past it, the commit and an unclean tree. `version`, `status`, `list`, `doctor` and `update` print the same string. `doctor` also warns when a newer release exists. It does not fetch, so that half is as fresh as the last `git fetch`.
- **The menu bar app is not updated with the checkout.** If the admin uses it (`/Applications/famstack.app`), run `./stack app install` again. `update` reminds the admin when the app is installed. See "The menu bar app" in the admin guide.
- **The instance survives a tag switch,** because config, secrets, data and `~/<product>-extensions/` are all outside git.
- **The diary keeps its cards across an update.** New diary prompts rewrite no card. Holding the nightly compile is not needed: it writes a card again only when its entry changed (a new reply, an edited message). It reports how many cards came from older prompts. `./stack memory diary --preview 5` shows the five newest cards as they are and as the current prompts make them, and writes nothing. `./stack memory diary --rebuild` writes them all again, one model call each.

## Backups

- **`~/famstack-data/`** is mandatory. Pick one of Time Machine, restic or rsync. See [Backups](../admin-guide.md#backups).
- **`stack.toml`, `users.toml`, `.stack/secrets.toml`** are small, irreplaceable and gitignored. Save them with `tar czf famstack-config-$(date +%F).tgz stack.toml users.toml .stack/`.
- **`~/famstack-extensions/`**: only if the instance has one. It holds source for stacklets famstack does not ship. A git remote counts as a backup.
- **`~/.omlx/models/`** holds LLM model files outside `data_dir`. Skip them, because they can be downloaded again.

## Boundaries

This role operates an existing install. Do NOT:

- Edit code in `stacklets/`, `lib/` or `tests/`. That is the engineer role (see [dev.md](dev.md)).
- Create or merge PRs.
- Run `./stack uninstall` to "start fresh" without explicit user approval.
- Suggest exact config strings (URLs, ports, IPs, field names) from memory. Check them against `stack.toml`, the user guide or `./stack config`.

When in doubt, run `./stack status` and ask.
