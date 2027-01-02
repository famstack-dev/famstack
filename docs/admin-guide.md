# Admin Guide

famstack is an opinionated, batteries-included stack built on established open source projects (Immich, Paperless, Matrix, MLX). The glue is the part that matters. Everything is wired together and reachable through chat. Because of this, your family uses it, not only you.

This guide is for the person who runs the server: hardware, install, the stacklets, day-to-day operations, troubleshooting. One page on purpose. Search it with `Cmd+F`.

Living with famstack rather than running it? The [User Guide](user-guide.md) covers everything your family does in chat: filing documents, saving links, voice memos, asking questions.

If you get stuck, jump into [Discord](https://discord.gg/hfutdmmfBe) or open an issue on [GitHub](https://github.com/famstack-dev/famstack/issues).

[![famstack install walkthrough on YouTube](https://img.youtube.com/vi/2trwwigKyEY/maxresdefault.jpg)](https://www.youtube.com/watch?v=2trwwigKyEY)

Prefer to watch? [Full install walkthrough on YouTube](https://www.youtube.com/watch?v=2trwwigKyEY): 19 minutes, clone to a working document archive with mobile access. The whole [famstack channel](https://www.youtube.com/@famstacker) has the short clips too.

> ⚠️ **Local network only.** famstack runs plain HTTP and opens only for the devices you pair with it (see [Security](#security)). Never install it on a machine reachable from the public internet: no VPS, no forwarded ports, no DMZ. For access from outside the house, use a VPN (Tailscale works well and is free for families).

---

## Quick Start

To install famstack step by step, with screenshots, follow [Install famstack on your Mac](start/getting-started.md).

In short: install [Homebrew](https://brew.sh) and Python 3.11 or newer (`brew install python`). Then run:

```bash
git clone https://github.com/famstack-dev/famstack.git
cd famstack
./stack
```

The installer offers the newest release and checks the dependencies. It asks how the AI runs and starts core. Then your browser opens the setup page. It asks who is at home and starts each stacklet with you.

To use the terminal instead, write the family from a file first (see [Install from a family file](#without-a-terminal-install-from-a-family-file)). Then start the stacklets one at a time. Start with Messages, because the bots need it:

```bash
./stack up messages   # Matrix and Element X (family chat)
./stack up photos     # Immich (photo library, mobile backup)
./stack up docs       # Paperless-ngx (document archive with OCR)
./stack up ai         # Local AI (oMLX and Whisper)
./stack up code       # Forgejo (private git server)
./stack up memory     # The family memory. It needs code, and starts it.
./stack up agent      # Stacky, the family agent (beta). It needs messages and the AI.
```

To check the install, run:

```bash
./stack status
```

---

## Before you start: stable IP/LAN address

> Do this before you sign anyone in on a phone.

famstack is a server. Every phone, every Immich app and every Element X session points at the Mac's IP address on your home network. If your router gives the Mac a different DHCP lease next week, every device stops connecting. You then reconfigure the household.

Pick one, in order of preference:

1. **DHCP reservation on the router (best).** Reserve the Mac's current IP to its MAC address. Five minutes, never breaks again.
2. **Manual static IP on the Mac.** System Settings > Network > Details > TCP/IP > Configure IPv4: Manually. Choose an address inside your subnet but outside the router's DHCP range.
3. **Bonjour name as a fallback.** Use `<mac-name>.local` (System Settings > General > Sharing > Local hostname) if your router lets mDNS through. Less reliable than option 1 or 2.

If the IP changes later, every phone has to be repointed. Save yourself the family meeting.

---

## Hardware

famstack runs on Apple Silicon. Whisper and oMLX use Metal GPU acceleration. Intel Macs technically run Docker, but the AI parts will be unusably slow.

| Resource | Minimum | Recommended | Why |
|----------|---------|-------------|-----|
| CPU | Apple Silicon (M1) | M2 or newer | Metal GPU is mandatory for the AI stacklet. |
| RAM | 16 GB | 32 GB or more | See the RAM note below. |
| Disk | 60 GB free | 256 GB+ free | Software is small. Photo library and AI models are not. |
| Network | Local LAN | Wired ethernet for the host | Stable host link helps phone uploads. |

### What does the memory of the Mac change?

A **memory profile** says what a Mac of one memory size gets. The installer reads the memory of the Mac and writes the chat model of its profile as `[ai] default` in `stack.toml`:

| Memory | Profile | Chat model | Speech at install | oMLX memory |
|--------|---------|------------|-------------------|-------------|
| Less than 24 GB | `small` | Qwen3.5-9B 4-bit (5.8 GB) | off | 9 GB ceiling, model unloaded after 10 idle minutes |
| 24 to 31 GB | `medium` | Qwen3.5-9B 4-bit | on | oMLX's own settings |
| 32 GB or more | `large` | Qwen3.6-35B-A3B 4-bit | on | oMLX's own settings |

Qwen3.6-35B-A3B gives the best quality, also for German. Qwen3.5-9B is fine for English. Its German is weaker, especially when it classifies long, formal documents. The smaller profiles stay on Qwen3.5, because Qwen3.6 has no small variant.

#### What does a 16 GB Mac get?

A Mac with less than 24 GB gets the `small` profile. The profile changes four things:

1. **Speech is off.** The installer writes `speech = false` under `[ai]` in `stack.toml`. Then `./stack up ai` installs and starts no speech-to-text server, because that server keeps about 1.6 GB loaded.
2. **oMLX has a memory ceiling of 9 GB and reads long prompts in chunks.** Each `./stack up ai` gives these settings to the oMLX that the stack installs. The ceiling keeps the chat model under the GPU limit of a 16 GB Mac. A memory guard that you set in oMLX's settings stays.
3. **oMLX unloads the chat model after 10 idle minutes.** The memory then goes back to Docker and macOS. The next request loads the model again. An idle timeout that you set in oMLX's settings stays.

The oMLX app and an AI server on another computer keep their own settings, because famstack changes nothing that it did not install. When your own AI server is an oMLX, the setup page shows these settings as a recommendation.
4. **The agent (beta) asks before its first start.** The agent sends the AI long prompts. On a 16 GB test Mac, a prompt of 6,000 tokens took 4 minutes. Other services moved to swap meanwhile. The default answer is no, and a no starts nothing.

   **Stacky does not work with the smaller model.** It says that it saved a date, a reminder or a list item when it did not. It can answer in another language, and an answer can take minutes. Use Stacky on a Mac with 24 GB or more, or [with an AI server on another computer](#how-do-i-use-my-own-ai-server).

#### What does speech off cost?

With speech off, the stack keeps voice messages but does not transcribe them. The stack also gives no spoken answers.

A voice message in a room of the archivist gets one answer: the archivist cannot read voice messages now, and names the setting below. In the Memories room, the answer says that the memo waits. The diary transcribes it on its first run with speech on. The Memories room's welcome also says that voice messages wait.

To turn speech on, set `speech` under `[ai]` in `stack.toml`:

```toml
[ai]
speech = true
```

Then run:

```bash
./stack up ai
```

An instance that was installed before the memory profiles has no `speech` key and keeps speech on. On a small Mac, `./stack doctor` then warns that speech keeps about 1.6 GB loaded. The warning names the line that turns speech off.

#### How do I treat the Mac as a different size?

Set the profile under `[core]` in `stack.toml`:

```toml
[core]
profile = "small"
```

The values are `small`, `medium` and `large`. A value that you set in `stack.toml`, such as `[ai] default`, wins over the profile. The details are in the [stack reference](stack-reference.md#memory-profiles).

For a household that uses German or another non-English language, 32 GB is the sweet spot. Documents then get better tags, transcripts and summaries. 16 GB works, but you will feel the difference. To switch models later, edit `[ai] default` in `stack.toml` and run `./stack ai prepare`. It downloads the new model.

The `chatai` stacklet (Open WebUI) is also memory-hungry, and it is deprecated. On 16 GB Macs, skip it. Local AI still works for document classification and voice transcription without a chat UI.

### A note on disk

What actually fills the disk:

- Docker images: roughly 5 to 8 GB across all stacklets.
- Whisper model: 1.5 GB (large-v3-turbo).
- LLM model: 2.5 GB (9B 4-bit) up to 25 GB (35B 8-bit).
- Photo library: depends on you. Plan for what you would back up to iCloud, plus about 20 percent overhead for Immich thumbnails.
- Documents: small. Even 10 years of household paperwork rarely exceeds a few GB after OCR.

`data_dir` defaults to `~/famstack-data` but accepts any path. If your internal SSD is small, set `data_dir` to an external drive in `stack.toml`. Do this before you run `./stack up photos` for the first time.

### Keep the Mac awake

A sleeping Mac runs nothing: no bot answers, no photo uploads, no scheduled command. Set it never to sleep on its own, and keep it on power:

```bash
sudo pmset -a sleep 0
```

The screen may still turn off. `./stack doctor` warns while the Mac is set to sleep, also when something like `caffeinate` holds it awake for now. The stack runs as your user. Because of this, the Mac must be logged in after a restart. Switch on automatic login in System Settings > Users & Groups. macOS offers this setting only while FileVault is off.

---

## Install

This section is the reference for the install. To install famstack step by step, follow [Install famstack on your Mac](start/getting-started.md).

### 1. Install Homebrew

You install one tool by hand: **[Homebrew](https://brew.sh)**. Homebrew also installs the Xcode Command Line Tools, which contain `git`. The installer uses `brew` to install OrbStack, and oMLX when famstack runs the AI.

To install Homebrew, run:

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
```

Run the commands that Homebrew shows under **Next steps**. They add `brew` to your shell's `$PATH`.

famstack needs Python 3.11 or newer. The `python3` of the Command Line Tools is 3.9, which is too old. To install a newer Python, run:

```bash
brew install python
```

Open a new terminal afterwards, because the new Python is then first on your PATH. If `./stack` finds no Python 3.11 or newer, it stops and shows this command.

You do not install OrbStack, Docker, oMLX or cmake by hand. The installer does that.

### Free ports

famstack uses the 420xx range to avoid conflicts with anything you might already run:

| Port | Service |
|------|---------|
| 42000 | core (the home address: links, the dashboard and the memory's pages, to read) |
| 42002 | core (the Mac's address, on this Mac only) |
| 42010 | photos (Immich) |
| 42020 | docs (Paperless-ngx) |
| 42030 | messages (Element web) |
| 42031 | messages (Synapse, Matrix homeserver) |
| 42040 | code (Forgejo) |
| 42050 | chatai (Open WebUI) |
| 42060 | ai (oMLX) |
| 42062 | ai (Whisper) |
| 42070 | core (the old address of the family wiki, redirects to the memory pages) |

If a port is taken, stop the offender or switch to `domain` mode (see [stack-reference.md](stack-reference.md)).

### 2. Clone the repo

Pick a directory, for example `~/server/famstack`. Do not put it in iCloud Drive or Dropbox, because their file watchers conflict with Docker.

```bash
mkdir -p ~/server && cd ~/server
git clone https://github.com/famstack-dev/famstack.git
cd famstack
```

You do not check out a release yourself. On a fresh clone of `main`, the installer offers the newest release. The [releases page](https://github.com/famstack-dev/famstack/releases) lists all releases.

`./stack` is a short bash wrapper that starts the Python CLI in `lib/`. It uses the first Python 3.11 or newer on your PATH. It needs no virtualenv and no `pip install`, because the CLI uses only the Python standard library.

### 3. Run the installer

```bash
./stack
```

**On a fresh clone of `main`, the installer first offers a release.** `main` is the work in progress. A release is a tested git tag. The installer offers the newest pre-release and the newest final release, and Enter picks the first one. When a final release is newer than every pre-release, the installer offers only that final release. To install the work in progress, pick **main**.

The installer then checks out the tag you picked and runs the installer of that release. After that, `./stack update` moves the install from release to release.

The installer does not offer a release in these cases:

- The checkout is on a tag or on a branch other than `main`.
- The clone has local edits. The installer names the changed files.
- `stack.toml` exists, because then only `./stack update` changes the release.
- The install is a script install with `--yes`, because it installs the checkout as it is.

What it does, in order:

1. **Asks to start.** It says what it will do and waits for Enter. If you answer `n`, it stops before it writes or starts anything.
2. **Checks Homebrew.** If Homebrew is missing, it prints the install command and stops.
3. **Checks Docker.** If Docker is missing, it offers to install OrbStack with Homebrew. If OrbStack is installed but not running, it asks you to start it and waits.
4. **Writes the config.** It writes `stack.toml`, the central config. Git ignores it, and you can edit it. It holds the time zone of this Mac and a language, `en` or `de`, from that time zone. It also writes `.stack/secrets.toml` with the generated admin password. Treat that file like a password manager export.
5. **Asks how the AI runs.** Enter picks the first route. The answer goes into `[ai]` in `stack.toml`, as the setup page writes it:

   | Route | What `[ai]` gets |
   |---|---|
   | **famstack installs oMLX** (recommended) | `provider = "managed"` with famstack's oMLX key. The long install (20 to 30 minutes) starts after core. |
   | **Your own AI server** | `provider = "external"` with the address and the key. `./stack ai switch` checks them first. When the check fails, the installer asks again or goes on without a server. |
   | **No AI for now** | `provider = "none"`. The question says what waits for the AI. |

   The installer does not ask when `[ai]` already names a route. When it goes on without a route, the setup page asks for one.
6. **Starts `core`.** Core is the tools server with the dashboard, the bot runner and the auto-updates. With famstack's oMLX, the installer then starts the AI's install in the background. The setup page shows its progress in percent. The installer does not wait for it.
7. **Installs the `famstack` command.** It is a small script in Homebrew's `bin` directory that runs this checkout's `./stack`. With it, `famstack status` works in any directory. If another command called `famstack` is already on your PATH, the installer leaves it alone. The final screen then says `./stack` instead.
8. **Opens the dashboard** on this Mac at `http://127.0.0.1:42002/dashboard`. The link carries the [admin key](#what-is-the-admin-key), and the installer prints it. Port 42002 is the Mac's address, and core publishes it on this Mac only. Other devices use the home address, port 42000.

The rest happens in the browser: your name, the family, and one step for each stacklet. [Install famstack on your Mac](start/getting-started.md#how-do-i-set-up-the-family) shows each page.

The family's facts that last:

- **The chat server's name never changes.** With a web address it is `@homer:simpsons.com`. Without one it is `@homer:simpson`.
- **The username is the first name in lowercase.** The first password is four random words (see [Security](#how-are-first-passwords-made-and-changed)).
- **The first two people are parents.** Tap a name on the page to change that.
- **The browser's language becomes the family's language,** if famstack speaks it.

The browser writes the family the way `./stack family set` does: `users.toml` and `stack.toml`. Only the Mac's address takes changes: the family, starting a service, the setup questions and the AI's downloads. Other devices see the dashboard and each service's state. Their setup page tells them to use the Mac.

On a fresh Mac with a fast connection, the install takes 5 to 10 minutes. With famstack's oMLX, the AI's install takes 20 to 30 minutes more in the background.

If something fails partway through, fix the cause (usually Docker not running) and run `./stack` again. The installer is idempotent and opens the dashboard again.

#### Without a terminal: install from a family file

A script, a provisioning tool or a test can install without questions. It reads a file that describes the family, in TOML or JSON. The format is in [core-reference.md](core-reference.md#how-to-write-the-family-from-one-file-stack-family). Run:

```toml
name   = "Simpson"
domain = "simpsons.com"   # optional: the family's own web address

[[people]]
name  = "Homer Simpson"
words = "he"

[[people]]
name  = "Marge Simpson"
words = "she"
```

```bash
./stack install --family simpsons.toml --yes
```

It checks Homebrew and Docker. It stops with a plain message when one is missing. It writes `stack.toml` with the detected time zone and language, the admin password and the family. Then it starts core and prints where the dashboard is. At the end, it shows a QR code that pairs the first admin's phone. To leave the QR code out, add `--no-pair`.

The installer refuses a family file with problems before it writes anything, and it names every problem. Without `--yes` it asks for one confirmation, and refuses to run without a terminal. Running it again changes nothing. Messages is not started: set it up from the dashboard, or with `./stack up messages`.

Writing `stack.toml` and `users.toml` yourself before the first `./stack up` keeps working as before.

### 4. Sign in (browser)

Element web runs in a browser only over HTTPS or on `localhost`. In port mode, use it only on the Mac that runs famstack: `http://localhost:42030`. The browser of another computer shows "does not support this browser", and Element never finishes loading. Use the Element apps on other computers and phones (see below), or set up domain mode with HTTPS.

- **Username**: your first name, lowercase.
- **Password**: your first password. The setup page on the Mac shows it, in the step **Your family**.

You see the Family space with three rooms:

- **Family Room**: where the family talks. Photos, voice memos, life.
- **Memories**: memories, voice diaries, stories. With the `memory` stacklet it becomes the family diary (see [Memory](#memory-memory-optional)).
- **Server Room**: where the server talks back: status, alerts, install confirmations. Only admins are in it.

`./stack up docs` adds a fourth, **Documents Room** (see [Documents](#documents-docs)).

### 5. Connect your phones

Each person connects their own phone. On the Mac, the setup step **Your family** has **Add a phone** next to each person. It shows a QR code that works once, for 10 minutes. `./stack devices pair <username>` shows the same code in the terminal. The phone then shows that person's sign-in steps with their username and password.

#### Element X (chat)

Element X is the Matrix chat app for iPhone and Android. Install it from the App Store or Google Play. Do not install the older app "Element".

1. Open Element X. Tap **Sign in manually**, not "Sign in with QR code". You do not need a new account.
2. Change the server from `matrix.org` to the family's own:

   ```
   http://<mac-lan-ip>:42031
   ```

   Type it in full, with `http://` at the front. Without it, the app tries HTTPS. Port 42031 is the chat server, not Element web on port 42030.

3. The app warns that the connection is not encrypted. Continue. famstack uses plain HTTP in the home network, because Let's Encrypt gives no certificate for `192.168.x.x`. For HTTPS, see [How to turn on HTTPS](core-reference.md#how-to-turn-on-https).
4. Sign in with the username (the first name, lowercase) and the password.
5. Keep the app open until the first sign-in is done. It can take a few minutes.
6. Allow notifications, because without them no new message reaches you.
7. Turn on threads: **Settings › Labs › Threads**. Then close the app and open it again. The archivist answers in threads and takes corrections there. Without threads, Element X shows those answers as a flat list.

To check the phone, send a message from it. It appears on the other devices within a second.

#### Element (other computers)

The browser on another computer cannot run Element in port mode (see [Sign in](#4-sign-in-browser)). Download the Element desktop app from [element.io/download](https://element.io/download) instead, in the "Desktop" section. There is no Element X for computers.

1. Open Element and click **Sign in**.
2. Next to the homeserver, click **Edit**. Enter the full server address, with `http://` at the start:

   ```
   http://<mac-lan-ip>:42031
   ```

3. Sign in with your first name, lowercase, and your password.

#### Immich (photos)

After you start the photos stacklet, install **Immich** on every phone:

1. Open the Immich app.
2. Server URL: `http://<mac-lan-ip>:42010`.
3. Sign in with the person's first name and password.
4. Turn on **Background backup**. The phone then backs up new photos by itself.

#### Phone troubleshooting

- **The phone does not reach the server**: the phone is in another Wi-Fi than the Mac, or a guest Wi-Fi isolates it. A VPN on the phone, the iPhone's **Local Network** permission and the Mac's firewall can block it too. `./stack core firewall` checks the firewall and names the fix.
- **"Server not Matrix"**: the `messages` stacklet is not healthy. Check `./stack status`, then run `./stack restart messages`.
- **Notifications stop after a day**: the phone stopped Element X in the background. On iOS, turn on Background App Refresh for Element X. On Android, exempt it from battery optimization.
- **The Mac's address changed**: see [Before you start](#before-you-start-stable-iplan-address). A DHCP reservation on the router fixes it.

### 6. Open famstack

To open famstack, type its address into a browser. The address opens the dashboard. To see the address for the other devices, run `./stack status`. It shows the address as **Home address**.

| Where | Address |
|---|---|
| On the Mac that runs famstack | `localhost:42000` |
| On a phone or another computer at home (port mode) | The Mac's address with port 42000, for example `192.168.1.20:42000` |
| In domain mode | The family's own web address (`[core] domain`), for example `family.home.example.com` |

On the Mac, `localhost:42000` goes on to the [Mac's address](#what-happens-only-on-the-mac), `127.0.0.1:42002/dashboard`. It asks for the [admin key](#what-is-the-admin-key) once in each browser. Other devices must be [paired](#how-does-a-device-get-paired) first. An unknown browser shows "This browser does not know you yet".

On the Mac's address, the gear at the top right of the dashboard opens the setup page. A dot on the gear shows that something is left to set up. Its tooltip says what, for example "Continue setup: Your AI" or "Set up 2 more".

---

## Security

This part tells you which devices famstack trusts and how a device gets in. It also tells you what only the Mac can do, how first passwords work and what famstack does not protect.

### What does famstack trust?

famstack trusts three things:

| Who | Trusted | What it can do |
|---|---|---|
| The Mac that runs famstack | Yes | Everything: the setup, every change, every person's password |
| The stack's containers, extensions included | Yes | What their stacklet does. An [extension](#extensions) can read the stack's secrets. |
| A [paired device](#how-does-a-device-get-paired) | As much as its person | Open the family's pages and its own person's sign-in |
| Every other device on the home network | No | Nothing but the page **This browser does not know you yet** |

A **paired device** is a phone, a laptop or a screen that famstack knows. It belongs to a person, or to the household as a shared device. A paired device opens these pages without a password: the dashboard, the memory pages and every `/go` link. Its lock screen protects it. It never asks for a password or a PIN.

A guest's phone on your Wi-Fi is not paired. A web page in a family member's browser is not paired either. famstack is not reachable from outside the home network. Keep it that way (see the warning at the top of this guide).

### How does a device get paired?

There are two ways. A phone is usually paired by a QR code from the Mac. Any other browser joins by its code, and someone who is already paired allows it.

To pair a phone from the Mac:

1. On the Mac, click famstack in the menu bar, then **Setup…**. Or run `./stack devices admin-link` and open its link.
2. In **Your family**, click **Add a phone** next to the person.
3. Open the camera on the person's phone and point it at the QR code.

The phone opens **This phone is now Homer's**, with the chat app for the phone and the person's own sign-in. The code works once, for 10 minutes. The setup's phone step does the same for your own phone.

To pair a phone on a Mac without a screen, connect to the Mac with ssh. Then run:

```bash
./stack devices pair homer
```

The command prints the QR code and its address in the terminal. It waits until the phone opened the code. `./stack install --family` ends with this code for the first admin.

Every other browser (a laptop, a tablet, a phone with no camera at hand) joins by its code:

1. Open the home address in the new browser. It shows **This browser does not know you yet**, a code such as `K7MP-4XQD` and the same code as a QR code.
2. Allow it from a paired phone. Point the phone's camera at the QR code. Or tap **Add a device** in the top bar and type the code.
3. On the page **Add this browser?**, compare the code with the new screen. Then tap **Allow**.
   On an admin's device, first tap the person under **Allow as**, then tap **Allow**.

The new browser goes on by itself. The request ends after 10 minutes, and the code works once.

On an admin's device and on the Mac's **Devices** page, allowing takes two steps. The tap on a person allows nothing. The page first says whom the browser will be signed in as, and which code it must show. **Allow** then lets the browser in. **Cancel** goes back to the choice.

To refuse a browser, tap **Dismiss** next to **Allow as**. The request ends, and the browser shows **Nobody let this browser in. To try again, show a new code.** Only an admin's device and the Mac can dismiss a request.

Who can allow a new browser:

| Who | For whom |
|---|---|
| A person's paired device | That person only |
| An admin's paired device | Anyone in the family, or **Shared** with a name |
| The Mac's **Devices** page | Anyone in the family, or **Shared** with a name |
| An admin in the Server room, or the Mac's terminal (`stack devices allow`) | Anyone in the family, or **Shared** with a name |
| A shared device, or a browser that is not paired | Nobody |

A **shared device** belongs to the household, for example the screen in the living room. Only an admin adds it: choose **Shared** under **Allow as**, then **Name this device**. Its top bar shows that name. It shows no person's password.

Every admin's phone rings when a device asks to join. famstack sends a message to the Server room that mentions each admin:

```
**A browser wants to join famstack**
Chrome on a Mac, since 21:14, code **K7MP-4XQD**

If it is you: Allow or dismiss it

If it is someone from your family, reply to this message with the Reply function:
- `allow as homer`
- `allow as marge`
- `allow as bart`
- `allow as lisa`
```

Tap **Allow or dismiss it** on your own paired phone. The link opens **Devices waiting to join** on your own profile. The page shows the browser, the time and the code. The tap alone allows nothing.

Compare the code with the screen in front of you, or with what the family member tells you. Then tap the person, or **Shared**, under **Allow as**. This tap only chooses. The page says whom the browser will be signed in as.

Tap **Allow** to let the browser in. Tap **Dismiss** to end the request. Only an admin's paired device and the Mac show the waiting browsers.

If you have no paired device yet, allow the browser from the Server room. The message lists a line `allow as <person>` for each person. Reply to it with one of these lines. A reply `allow` and a reply `dismiss` work too, although the message does not list them:

| Reply | The browser becomes |
|---|---|
| `allow` | Your own device |
| `allow as marge` | Marge's device |
| `allow shared Living room` | A shared device with the name "Living room" |
| `dismiss` | Nobody's. The request ends, as with **Dismiss** on the Devices page. |

The bot answers which browser is now whose, or that the request has ended. Only an admin's reply counts, and only a reply to famstack's own message. A reaction allows nothing, because a tap without words is too easy to give by mistake.

You can also type the code. In the Server room, write the command below. In the Mac's terminal, run it with `./stack`:

```bash
stack devices allow K7MP-4XQD
```

Add `--as marge` or `--shared "Living room"` to choose whose device it becomes. To end the request instead, use `stack devices dismiss K7MP-4XQD`. In the terminal, the default is the family's first admin. The code works with or without its dash, in upper or lower case. A code that does not wait gets the answer that it is not waiting any more, and nothing changes. After ten wrong codes in a minute, wait a minute.

famstack sends at most one such message in 10 minutes. The Server room also hears of each device that is added: "Homer added a device: Chrome on a Mac, allowed from Homer's iPhone."

To use the Mac's own browser for the family's pages, open **Devices** on the setup page. Then click **Use this browser for the family's pages**.

### How is a device removed?

Remove a device on the Mac, on another device of the same person or on an admin's phone. The device's key stops working at once.

- **On the Mac:** open **Devices** on the setup page and click **Remove** next to the device.
- **On a paired device:** open **Your devices** in the top bar and tap **Remove** next to the device. An admin can also open another person's profile (`/dashboard/person/<id>`) and tap **Remove** there.
- **From the terminal:** run `./stack devices list` to get the device's id. Then run `./stack devices remove <id>`.

An admin's paired phone can remove the devices of every person, another admin's devices too. The Mac's **Devices** page shows the devices of every person. Remove a lost admin phone at once, because it can remove the phones of the other admins.

Remove a lost phone. A new password does not help, because the phone opens famstack with its key. When you remove a person from the family, famstack removes the person's devices too.

### What happens only on the Mac?

The setup, starting and stopping services, the family and every person's password are only on the Mac's address. The Mac's address is `http://127.0.0.1:42002`. No other device on the network can reach it, because core publishes it on the Mac only. The Mac's address also asks for the admin key, because the stack's containers can reach it too.

famstack decides "on the Mac" from two things: the address that a request arrives on, and the admin key. It never decides from what the request says about itself. On the home address, a change answers with the page **This happens on the Mac that runs famstack**.

### What is the admin key?

The **admin key** is a random key that opens the Mac's address in a browser. famstack makes it on the first start of core and keeps it in `.stack/admin-key`. Only the Mac's user can read this file. No container gets the key. Core's tools server gets only its hash.

A browser gets the key once, in a link. The link sets a cookie and then removes the key from the address bar. The browser keeps the cookie for 400 days. These open the link for you:

- the menu bar app's **Setup…**;
- the last line of `./stack`, the installer;
- `./stack devices admin-link`, which prints the link and the key under it.

To open the Mac's address in another browser, run:

```bash
./stack devices admin-link
```

Then open the link. Or open `http://127.0.0.1:42002` and paste the key into the field on the page. The page counts wrong keys. After 10 wrong keys in a minute, it refuses every key until the minute is over.

The cookie is for `127.0.0.1` only. The other services never get the cookie, because famstack opens them at `localhost`. Do not open a service at `127.0.0.1:<port>` by hand, because that service then gets the cookie too.

To make a new key, delete `.stack/admin-key` and run `./stack devices admin-link`. Every browser then needs the new link.

### How do I reach the Mac's address without a screen?

Use one of these two ways:

- **An ssh tunnel.** On your laptop, run the command below. Then run `./stack devices admin-link` on the Mac over ssh, and open its link in the laptop's browser.

  ```bash
  ssh -L 42002:127.0.0.1:42002 <mac>
  ```

  The tunnel reaches the Mac's `127.0.0.1`, and the link gives the laptop's browser the admin key. Close the ssh connection when you are done.
- **Screen sharing.** Connect with macOS screen sharing and use the Mac's browser.

To pair the first phone without a screen, use `./stack devices pair <person>` over ssh (see [How does a device get paired?](#how-does-a-device-get-paired)).

### How are first passwords made and changed?

The chat, photos, documents and code apps have their own sign-in. famstack makes an account for each person. The account's **first password** is four random words, for example `otter-maple-cloud-lamp`. `./stack family set`, `./stack install --family` and the setup page make it for each new person. famstack never changes a password that is already stored.

The first password shows in these places:

| Where | Whose |
|---|---|
| The setup page on the Mac | Every person's, in the family step. The service cards show the admin's. |
| A person's own paired device | Only that person's. **Your sign-in** on a service card opens it, with **Copy**. |
| A shared device | Nobody's |
| The terminal | The output of `./stack up` and `./stack messages setup` |
| The Server room | Nobody's. The room says that the password is on the setup page on the Mac. |

To change a password, change it in the app itself:

| App | Where |
|---|---|
| Chat (Element) | Element on the Mac (`localhost:42030`): Settings > Account |
| Photos (Immich) | Immich in the browser: your picture (top right) > Account Settings > Password |
| Documents (Paperless) | Paperless in the browser: your name (top right) > My Profile |
| Code (Forgejo) | Forgejo in the browser: your picture (top right) > Settings > Account |

famstack does not learn of a password that you change in an app. The setup page and the sign-in guide still show the first password. Under it they say **Changed a password in an app? Then that one counts there.**

> ⚠️ **On an install from beta.1 or earlier, change each person's first password in each app.** On those installs each person's first password is their first name, and every device at home can read the usernames. famstack does not name the people who still have it. The update to beta.2 changes no password.

### What are the known limits?

- **The home address is plain HTTP in port mode.** The chat's own sign-in on port 42031 is plain HTTP too. A device that records the Wi-Fi's traffic could copy a device key or a chat password.
- **Your Wi-Fi keeps strangers out.** Use WPA2 or WPA3 with a strong Wi-Fi password, because only a device on the Wi-Fi can read its traffic. Give guests a guest network.
- **Domain mode gives HTTPS.** With your own domain and a DNS provider, Caddy gets certificates and every page uses HTTPS (see [ADR-003](adr/adr-003-managed-dns.md)).
- **A paired device is as trusted as its person.** A lost phone with no lock screen opens the family's pages. Remove it (see [How is a device removed?](#how-is-a-device-removed)).
- **A key belongs to one host name.** A phone paired on `simpson.local` is not paired on the Mac's IP address. famstack writes every link with one host name. A link that you type with another name of the Mac opens **This browser does not know you yet**.

---

## Stacklets

A **stacklet** is one service of famstack. Examples are the chat, the photo library and the AI. Each stacklet except `core` and `messages` is opt-in. Start the ones you want.

`messages` is technically optional. Without it, you cannot operate famstack from your phone. That is the main point of famstack.

famstack also ships a lightweight bot runtime. Bots are small helpers in your family chat. They file documents, transcribe voice memos and manage the stack itself. Stacky, the family agent, answers from the `agent` stacklet's own container.

### Messages (`messages`)

#### What is messages?

`messages` is a Matrix homeserver (Synapse) with the Element web client. It is your family's private chat and the messaging backbone of famstack.

**Why Matrix?** Element X has native apps for iOS, Android, macOS, Windows and the browser. You install it once per device. Matrix was built for public servers that federate and use full end-to-end encryption. A local setup needs none of that, and the options are complex. famstack hides the complexity.

We found no better free messenger for all platforms. See [ADR-004](adr/adr-004-messaging-backend-and-abstraction.md).

#### How do I start messages?

The installer does not start `messages`. To start it, run:

```bash
./stack up messages
```

The command creates the Family space with Family Room, Memories and Server Room. It also seeds an account for every family member. Each person signs in with their first name in lowercase and their first password (see [Security](#how-are-first-passwords-made-and-changed)).

| | |
|---|---|
| Element web port | `42030` |
| Synapse port (mobile clients) | `42031` |
| Data | `~/famstack-data/messages/synapse/`, `~/famstack-data/messages/postgres/` |

#### Which commands does messages have?

```bash
./stack messages users
./stack messages send <room> "<message>"
./stack messages send --to <member> "<message>"
./stack messages room list
./stack messages setup
```

`messages users` lists each account and the app of each of its sign-ins, for example "Element X Android" or "Element Web". With `--json`, every sign-in also has a kind. The kind is `phone`, `computer` or `browser`. It is empty when the chat server does not say which app it is.

Commands that take a room name it by its alias:

| Alias | Room |
|---|---|
| `famchat` | Family Room |
| `memories` | Memories |
| `famstack` | Server Room |
| `documents` | Documents Room |

For example, `./stack messages send famstack "Back up tonight"` posts to Server Room.

#### Who does a sent message come from?

By default, `messages send` posts as the system account. Use `--as agent` to post as the agent. Use `--as <member>` to post as that family member.

`--to <member>` sends to the member's private chat with the sender. That chat is the room with only the two of them. When there is none, the command sends nothing and fails. The stack does not create rooms for a message.

#### How does a message reach an encrypted room?

A private chat that you start in Element X is an encrypted room. famstack encrypts the message for such a room. The message comes from a device of the sending account's own. Element lists this device as `<account> (command line)`. The device runs in the core bot runner. Core has to be up (`./stack up core`).

For the agent and the bots, the account's own keys sign this device. Element shows it as verified. The command-line device of a family member shows as unverified, because their keys stay on their phone.

### Photos (`photos`)

#### What is photos?

`photos` is an Immich photo library with native mobile apps and automatic background upload.

**Why Immich?** It is the most complete self-hosted photo solution. It has face recognition, maps, memories, albums and shared libraries. The native iOS and Android apps sync in the background. Your family does not need to change its habits. They take photos, and the photos sync.

#### How do I start photos?

```bash
./stack up photos
```

Then install the Immich app on every phone. Point it at `http://<mac-lan-ip>:42010` and log in. Every family member gets their own account and library.

| | |
|---|---|
| Port | `42010` |
| Data | `~/famstack-data/photos/library/`, `~/famstack-data/photos/postgres/` |

#### How do I import many photos at once?

You can import media from a mounted drive, a NAS share or a local folder. The importer tracks progress for each source path. You can pause an import, resume it and interleave several sources.

```bash
./stack photos import --source /Volumes/files/Bilder/2020   # scan a folder
./stack photos import --status                               # show all sources + progress
./stack photos import --proceed 100                          # upload next 100 files
./stack photos import --proceed 10 --dry-run                 # preview, no upload
./stack photos import --proceed 10 --verify                  # spot-check EXIF first
./stack photos import --proceed 500 --force                  # skip hash dedup (faster)
./stack photos import --album "Vacation 2023"                # upload into a specific album
./stack photos import --proceed 500 --album-per-year         # auto-bucket by EXIF year
```

Deduplication has two layers. A local SHA-256 hash ledger skips files that earlier runs imported. Immich's server-side check catches files that came in through the mobile app or the web UI.

The hash step can slow a large import. Add `--force` to skip it when you know there are no duplicates. Immich still deduplicates on the server.

Switching `--source` starts a new cursor. When you go back to a previous source, the import continues where you left off.

**Auto-sort by year.** For an unsorted photo dump, add `--album-per-year`. The importer reads the EXIF date of each file and groups the files by year. It creates one album for each year. When the EXIF date is missing, it falls back to filename patterns (`20180415_...`). Files without a detectable year go into "Unknown Year".

**WhatsApp images.** Phone backups often contain hundreds of forwarded WhatsApp images (`IMG-*-WA*`). They pollute the timeline. After the import, archive them in one pass:

```bash
./stack photos album archive --pattern whatsapp
```

This hides the images from the timeline and detaches them from albums. The files stay in the library. Use `unarchive` to put them back on the timeline. It does not restore the albums, because Immich keeps no record of them.

#### How do I manage albums?

You can run bulk operations on albums and assets from the command line. You can archive junk, move assets between albums and clear an album.

```bash
./stack photos album archive --pattern whatsapp             # archive WhatsApp images
./stack photos album archive --pattern '*.gif'              # archive all GIFs
./stack photos album archive --from "Imported"              # archive an entire album
./stack photos album archive --from "Imported" --pattern whatsapp  # combine both
./stack photos album unarchive --pattern whatsapp           # back on the timeline, albums are not restored
```

By default, archive detaches assets from albums. With `--pattern`, an asset leaves every album. With `--from`, an asset leaves only the named album. Use `--keep-albums` to keep the album memberships.

```bash
./stack photos album copy  --from "Imported" --to "Family"  # copy all assets
./stack photos album clear --from "Imported"                 # remove all from album
./stack photos album move  --from "Imported" --to "2024"     # copy + clear in one pass
```

The commands `copy`, `clear` and `move` accept `--pattern` to filter by filename glob, for example `--pattern '*.jpg'`. The alias `whatsapp` expands to `IMG-*-WA*`.

Album names are matched without regard to case. `--from` accepts a part of an album's name. `--to` means the album with exactly that name. It creates the album when the album does not exist.

A command refuses a name that two albums have, because it cannot show which album it changed. A `move` refuses a target that is its source.

All commands support `--dry-run` to preview the change. They also support `--api-key` to use the key of a specific user. The default is the import key from `secrets.toml`.

### Documents (`docs`)

#### What is docs?

`docs` is a Paperless-ngx archive with OCR and structured classification. It holds receipts, letters, contracts and tax documents. You can search all of them by content.

**Why Paperless?** It is the gold standard for self-hosted document management. The project is mature and has a large community. famstack makes the document inbox available on every phone through the chat. You photograph a receipt and send it to the Documents Room. famstack files it.

#### How do I start docs?

```bash
./stack up docs
```

The archivist bot creates a room called Documents Room in your chat. On every start of core, the bot joins the admins and each person whose `relation` is `parent` in `users.toml`. Invite anyone else in Element. Anyone in the room can see every family document.

When the `ai` stacklet runs, the AI classifies and tags incoming documents. Without `ai`, famstack still stores documents and you can search them by their OCR text. They get no automatic tags.

In the Documents Room, type `show 42` to read a document. Type any other term to search.

On first setup, famstack seeds Paperless with common document categories and types in your configured language. The LLM picks from these when it classifies a document. This keeps the tags consistent. See [`stacklets/docs/taxonomy.toml`](../stacklets/docs/taxonomy.toml).

#### Who sees which documents?

When family members sign in to Paperless through single sign-on, every account that is not a superuser joins the `all_documents` group. This group sees the whole archive. It may add, change and delete documents.

The vocabulary (tags, correspondents, document types and storage paths) is shared with every member. Its entries have no owner. Everyone sees them by name. Members may add and rename tags, correspondents and document types. They may not delete them.

An entry that a member creates in the Paperless UI belongs to that member. It stays private until they share it.

#### What is the memory vault?

With the `code` stacklet up, every filed document also lands as a Markdown file in your Forgejo repo `family/memory`. The same is true for every captured URL and pasted note.

- Documents and correspondents live under the shared bucket. The default is `family/`. You can change it with `stack.toml [core] shared_bucket`.
- Personal captures go to the sender's own bucket. Homer's pastes end up under `homer/notes/` or `homer/bookmarks/`. Marge's end up under hers.

Paperless stays the canonical store. The memory vault is the human view that you can browse and that git versions. To seed the ontology and read the vault on the memory pages, install the [`memory` stacklet](#memory-memory-optional).

#### Which address opens Paperless?

In port mode, open the address that `./stack up docs` prints. Paperless answers 400 to other names of the Mac.

#### How do I add OCR languages?

When `[docs].ocr_languages` is unset, Paperless uses German and English OCR (`deu+eng`). To recognize more languages, add their Tesseract codes to `stack.toml`:

```toml
[docs]
ocr_languages = ["deu", "eng", "nld", "srp", "srp_latn", "urd"]
```

Then restart docs:

```bash
./stack restart docs
```

See the [official Tesseract language-code list](https://tesseract-ocr.github.io/tessdoc/Data-Files-in-different-versions.html). famstack configures the active OCR language list of Paperless. It also configures the extra Tesseract packages that the Paperless image does not bundle.

Each extra active language increases the CPU time for each page. Include only the languages that your archive needs.

`stack up docs` refuses a code that is not in that list. It names the code and starts nothing.

| | |
|---|---|
| Port | `42020` |
| Data | `~/famstack-data/docs/paperless/`, `~/famstack-data/docs/postgres/`, `~/famstack-data/docs/consume/` |

#### Which commands does docs have?

```bash
./stack docs show <id>                     # current state
./stack docs classify <id>                 # re-run AI tagging
./stack docs reformat <id>                 # re-run OCR to clean markdown
./stack docs reprocess <id>                # full pipeline, respects bot.toml
./stack docs mirror <id>                   # publish to Forgejo mirror
./stack docs tags                          # list tags with document counts
./stack docs tags merge <from> <to>        # merge duplicate tags
./stack docs tags prune --lang <de|en>     # drop unused seeded tags
```

Every write command accepts `--dry` (or `--dry-run`) to preview the change. `reprocess` starts from a clean slate. When you run it twice, old tags do not accumulate.

### AI (`ai`)

#### What is ai?

`ai` is the local AI engine. It powers document classification, voice transcription and text-to-speech. It is the heaviest stacklet.

**Why oMLX?** It runs MLX-native models directly on the Metal GPU of the Mac. A smart SSD caching layer spills to disk. It can therefore serve models that are larger than your RAM. It is faster than Ollama on Apple Silicon. See [ADR-009](adr/adr-009-managed-ai-provider.md) and the [benchmarks](https://famstack.dev/guides/mlx-vs-gguf-part-2-isolating-variables/).

```bash
./stack up ai
```

#### How does famstack get its AI?

famstack gets its AI in one of two ways. It can also run without an AI for now. The installer asks one question with three answers. The setup page and the first `./stack up ai` ask the same question.

| Way | What it is | How to start it |
|-----|------------|-----------------|
| **famstack installs oMLX** (recommended) | famstack installs oMLX from Homebrew and runs it on port 42060. It looks after the models of oMLX. | Select **Install oMLX** on the setup page. Or, in the terminal of the Mac, run `./stack ai switch managed`. The install takes 20 to 30 minutes. |
| **Your own AI server** | Any server with the OpenAI API: the oMLX app, an oMLX on another Mac, Ollama, LM Studio or a hosted service. famstack changes nothing on that server. | Enter the address and the key on the setup page. Or run `./stack ai switch <address> --key <key>`. |
| **No AI for now** | Documents and photos work. Tags and the diary wait for the AI. See [Can famstack run without an AI?](#can-famstack-run-without-an-ai) | Select **Go on without an AI** on the setup page. |

famstack is tested and tuned for local models with oMLX. We recommend it.

A Mac with less than 24 GB starts with speech off. The first start then downloads and builds nothing for speech. See [What does a 16 GB Mac get?](#what-does-a-16-gb-mac-get)

#### Can famstack run without an AI?

Yes. To run without an AI, set the provider to `none` in `stack.toml`:

```toml
[ai]
provider = "none"
```

Without an AI, famstack files documents and you can search them. It backs up photos. A letter gets no tags, and the archivist's reply says why.

The diary and its month texts wait for the AI. The memory shows the cards without the model's texts. The agent waits for the AI too, and `./stack up agent` refuses to start it.

The setup page shows the AI step as done, with **Set up the AI now**. That link opens the two ways in the table above. To turn on the AI in the terminal, use one of these commands:

```bash
./stack ai switch managed
./stack ai switch <address> --key <key>
```

Each command replaces `provider = "none"`. While the provider is `none`, `./stack up ai` and `./stack ai check` do nothing. They say which commands turn on the AI.

An empty `[ai]` is not the same as `none`. An empty `[ai]` means that nobody chose a way yet. The setup page then asks for one.

#### How do I let famstack install oMLX?

Use the setup page on the Mac that runs famstack:

1. Open the AI step and select **famstack installs oMLX**.
2. Select **Install oMLX**.

The setup page writes `[ai]` for famstack's oMLX and starts the AI stacklet. The AI tile shows each step and the download in percent. macOS asks for permissions along the way.

You can go on with the next steps while the AI installs, because the other stacklets start meanwhile. The letter step waits for the AI and says so.

The run installs oMLX with Homebrew when oMLX is missing, and starts it. It downloads the models of your memory profile. At the end, it asks the AI one short question. When the AI answers, the page shows **Your AI is ready**.

The AI tile keeps its state when you reload the page, close the tab or restart core. When a step fails, the tile shows the reason and **Try again**. **Try again** starts the run again, and the run continues where it stopped.

To do the same in the terminal, go to the famstack folder and run this command:

```bash
./stack ai switch managed
```

`./stack ai switch managed --no-start` only writes `[ai]`. Then `./stack up ai` installs and starts the AI.

#### Where does famstack's oMLX keep its files?

famstack runs oMLX in a folder of its own, `~/famstack-data/ai/omlx`. Its launchd service is `dev.famstack.omlx`. The folder holds the settings, the port and the API key of this oMLX.

The oMLX app keeps its own folder, `~/.omlx`. famstack does not change that folder. Both use the models folder `~/.omlx/models`, because then each model downloads only once.

`./stack ai switch managed` never prints the API key. The key is `[ai] openai_key` in `stack.toml`.

`./stack down ai` stops the oMLX and famstack's Whisper and removes their launchd services. Both then stay down when the Mac restarts. `./stack up ai` starts both again.

An update from 0.4.x moves famstack's oMLX from `~/.omlx` to its own folder at the first `./stack up ai`. The move copies the model settings, for example thinking off.

If `~/.omlx/settings.json` still names port 42060, the run says so. Set the port of the oMLX app back to 8000 in its settings, because famstack's oMLX uses 42060.

If the run cannot read the settings file of famstack's oMLX, `./stack up ai` names the file and stops. It changes nothing. Correct the file or move it away, then run the command again.

#### What if the oMLX app runs on the same Mac?

Quit the oMLX app before you run `./stack ai switch managed`, because two AI servers on the graphics chip of one Mac can crash the Mac. When the oMLX app runs, the command stops before it installs or starts anything. It changes nothing. The AI tile on the setup page shows the same message. `./stack up ai` and `./stack ai key new` do the same check.

famstack's oMLX does not start beside the oMLX app. This is also true when macOS starts both at login. It also stops when the oMLX app starts later. The setup page then shows **Your AI does not answer** and the reason.

To use famstack's oMLX again, quit the oMLX app. Then click **Check again** or run `./stack up ai`.

#### Which oMLX release does Homebrew install?

Homebrew installs the oMLX release that its tap offers. This can be a release candidate. The run prints the release that it installed. If that release cannot answer, the last step of the run says so. The setup page then shows **Your AI does not answer**.

If the Mac has no Homebrew, `./stack ai switch managed` stops and says how to install it. If the run fails halfway, the stack keeps the AI server that it used before. The output says why.

#### How do I hear the AI?

With speech on, the page shows **Your Mac learned to speak**. To hear the welcome of the AI in this browser, click **▶ Play**. This works on the Mac and on a phone. Click **Yes** when you heard it. The AI then introduces itself, and the page shows its words while it speaks.

To hear the AI in the terminal, run `./stack ai hello` (the welcome) or `./stack ai intro` (the introduction). They play on the speakers of this Mac.

#### How do I use my own AI server?

Your own AI server can be the oMLX app on this Mac. It can also be a server elsewhere.

Another machine or a hosted service needs more steps: see [AI on another machine, or a hosted provider](#ai-on-another-machine-or-a-hosted-provider).

To connect a server on the setup page:

1. Open `/setup` on the Mac and go to the step **Your AI**.
2. Under **Use your own AI server**, click **Enter a server**.
3. Enter the address of the server. The field starts with `http://localhost:8000/v1`, the oMLX app's address.
4. Enter the API key of the server, if it needs one. The oMLX app shows its key under **Settings**, **Security**, **API Key**.
5. Click **Connect**.
6. If the server has more than one model, choose the model for reading and answering. Then click **Connect** again.

The fields show only on the Mac that runs famstack, because the page uses plain HTTP on the home network.

**Connect** does the same as `./stack ai switch <address> --key <key>`. It checks that the server answers and picks its chat model. Then it asks the server one short question. It downloads nothing and changes nothing on the server. If the server does not answer or refuses the key, the page says so. Then `stack.toml` does not change.

If the server has no speech-to-text model, voice messages need a speech server (`--whisper`).

The installer, the first `./stack up ai` and the setup page ask the same question: **How should famstack's AI run?** In the terminal, choose **Your own AI server (address and key)**. Then enter the address and the API key of your server.

#### Which settings does famstack recommend for an oMLX?

When your own server is an oMLX, the setup page shows the settings that famstack recommends for this Mac. They show under **Your AI is ready**. famstack asks the server whether it is an oMLX when it asks its first question.

famstack does not change these settings on your server. Set them yourself in the oMLX app, because the server is yours.

| Setting | Small Mac (less than 24 GB) | Larger Mac |
|---------|-----------------------------|------------|
| Chat model | `mlx-community/Qwen3.5-9B-MLX-4bit` | the chat model of the memory profile |
| Speech models | none, speech is off | the speech-to-text model and the house voice |
| Memory guard | custom, 9 GB | oMLX's own setting |
| Chunked prefill | on | oMLX's own setting |
| Idle unload | after 10 minutes without a request | oMLX's own setting |

See [What does a 16 GB Mac get?](#what-does-a-16-gb-mac-get) for the reasons.

#### What if the AI does not answer?

A server can list its models and still fail every answer. For example, an oMLX app that was built for another macOS fails like this. The setup page then shows **Your AI does not answer**, with the server's error. It offers these ways on:

| Button or link | What it does |
|----------------|--------------|
| **Check again** | Asks the AI one short question again. For the oMLX that famstack runs, it starts the run of the AI. |
| **Enter another server** | Opens the form of your own AI server. |
| **Let famstack install oMLX instead** | Shows **Install oMLX**. It appears only for a server that famstack does not run. |

To ask the AI in the terminal, run `./stack ai check`.

#### What happens without an AI server?

When no AI server runs on the Mac, the first `./stack up ai` installs oMLX. The first start takes 20 to 30 minutes. It does these steps:

1. It asks you to confirm the local engine. If you run another AI server (for example Ollama), answer no. A yes installs a second server next to it. Then see [AI on another machine](#ai-on-another-machine-or-a-hosted-provider).
2. It taps and trusts the `jundot/omlx` Homebrew tap, then installs oMLX (see below).
3. It installs `cmake` and `ffmpeg` if they are missing.
4. It clones and builds whisper.cpp with Metal support (1 to 2 minutes of compilation).
5. It downloads the Whisper large-v3-turbo model (1.5 GB).
6. It downloads the chat model of your memory profile (2.5 to 25 GB).
7. It starts oMLX and Whisper as launchd services, `dev.famstack.omlx` and `dev.famstack.whisper`.
8. It downloads the speech model of the house voice, `[ai] language`, into oMLX. The model is Kokoro for English and Qwen3-TTS for German.

The AI runs no container. Up to 0.4, it ran a speech container, `stack-ai-speech`. On an updated Mac, the next `./stack up ai` or `./stack down ai` removes that container and its image.

#### What is the Homebrew tap?

oMLX is not in Homebrew's own repositories. It is published through the `jundot/omlx` tap. Homebrew 6 refuses to run formulas from outside taps until you trust them. `stack up ai` trusts this tap for you and says so while it does it.

This widens what Homebrew will execute on your Mac. For that reason, famstack names the step and does not bury it in the install log. To take the trust back, run:

```bash
brew untrust jundot/omlx
```

Homebrew records trusted taps in `~/.homebrew/trust.json`. When you set `$XDG_CONFIG_HOME`, it records them under `$XDG_CONFIG_HOME/homebrew/`. On Homebrew 5 and older, there is no trust gate and the step is skipped.

#### How do I maintain oMLX by hand?

famstack installs oMLX with `--with-grammar`, which brings in xgrammar. xgrammar makes the model return structured JSON, and document classification depends on it. Without xgrammar, filing still happens. But every document arrives with no tags, no correspondent and no summary.

Upgrading is safe. Homebrew records the options that it built a formula with and reuses them. For that reason, `brew upgrade omlx` keeps grammar. To check what your build used, run:

```bash
grep -o '"--with-grammar"' /opt/homebrew/Cellar/omlx/*/INSTALL_RECEIPT.json
```

Uninstalling loses the option, because the receipt goes with it. If you remove and reinstall oMLX yourself, pass the flag again:

```bash
brew install omlx --with-grammar
```

Two failures are worth recognising:

- `brew` refuses to load the formula at all. The tap is no longer trusted. Trust it again as described above.
- The `omlx` command prints `bad interpreter: .../bin/python3.11: no such file or directory`. Its virtualenv broke, usually after a Python upgrade. Run `brew reinstall omlx` to rebuild it.

`stack up ai` reports a missing oMLX. It does not start and then fail a health check with no stated cause.

#### Why does the AI run natively and not in Docker?

Metal GPU acceleration does not pass through Docker on macOS cleanly. The performance differs by roughly 10 times. famstack uses Docker for orchestrated services and runs the GPU work natively.

Once `ai` is up, famstack transcribes voice messages in the chat automatically. The document classifier starts to use the LLM.

| | |
|---|---|
| oMLX port | `42060` |
| Whisper port | `42062` |
| Data | `~/famstack-data/ai/` (Whisper, TTS), `~/.omlx/models/` (LLMs) |

#### Which commands does ai have?

```bash
./stack ai models
./stack ai download <model-id>
./stack ai switch <url>
./stack ai say "<text>" [--voice <name>]
./stack ai prepare
```

To switch the language model, edit `[ai] default` in `stack.toml`. The alternatives are listed as commented lines. Then run `./stack ai prepare`, because it downloads the model.

#### How do I make the stack speak slower, faster or quieter?

Set the pace and the volume under `[ai]` in `stack.toml`:

```toml
[ai]
speech_speed = 0.6    # 1.0 is the voice's own pace; the default is 0.8
speech_volume = 50    # percent of the Mac's own output volume; the default is 100
```

The stack reads both settings each time it speaks. You do not need a restart. The pace applies to `./stack ai say` and to the welcome on the setup page, both on this Mac. The agent's voice messages keep the default pace for now.

`./stack ai say --volume <0-100>` sets the volume for one text. No flag sets the pace, because the pace is your setting and not the agent's choice.

The German voice does not change its pace. The stack sends the pace with each German request, but Qwen3-TTS ignores it. The English voice (Kokoro) uses it.

#### What if a voice model is missing?

Every later `./stack up ai` downloads the speech model of the house voice when it is still missing. When the download fails, it warns with the model's name. Until the model is there, `./stack ai say` reads a text in another language in the house voice.

To add the German voice, run:

```bash
./stack ai download mlx-community/Qwen3-TTS-12Hz-0.6B-Base-8bit
```

To add the English voice, run:

```bash
./stack ai download mlx-community/Kokoro-82M-bf16
```

The stack downloads these models only into an oMLX. For another speech server, such as one in `[ai] speech_url`, download the models there.

#### AI on another machine, or a hosted provider

Everything that uses AI talks to one OpenAI-compatible address, `[ai] openai_url`. The engine that `./stack up ai` installs is one option.

You can also point the stack at another server. This can be another computer in the house that speaks the OpenAI API and listens on the network, such as oMLX, Ollama or LM Studio. It can also be a hosted provider. In that case, skip `./stack up ai` and run:

```bash
./stack ai switch 192.168.1.20:11434                      # Ollama on another machine
./stack ai switch https://api.example.com --key sk-...    # a hosted provider
./stack ai switch localhost:8888                          # an AI app you run on this Mac
./stack ai switch managed                                 # the engine the stack runs on this Mac
```

A second Mac that runs the AI stacklet that famstack ships in port mode serves both chat and voice to the network. oMLX answers on port 42060 and Whisper on port 42062. The API key is `[ai] openai_key` in the `stack.toml` of that Mac. famstack makes the key when it installs oMLX there:

```bash
./stack ai switch 192.168.1.20:42060 --key 7fk2-pq9w-m3xd-h8ra --whisper 192.168.1.20:42062
```

The command does these steps:

1. It checks that the server answers.
2. It picks a model that the server has. Use `--model <id>` when the server lists several. When the server has the model of `[ai] default`, the command keeps it. `--ask-model` lists the models all the same. The setup does this, because before the setup `[ai] default` is the installer's model for this Mac's memory.
3. It writes `[ai]` in `stack.toml`.
4. It names the running stacklets to restart.

The command installs nothing and restarts nothing. `./stack list` then shows the AI stacklet as `remote`, with the server's name. It shows the stacklet as degraded when that server stops answering.

`./stack up ai` downloads nothing onto a server that famstack does not run. This is also true for an oMLX on another machine. To put a model onto such an oMLX, run `./stack ai download <model-id>`. The stack does not change the settings of a server that it does not manage.

**Voice messages.** Voice messages have their own address, because not every AI server can transcribe:

- `--whisper <url>` names a speech server. It gets every voice message, whatever the AI server offers. A second Mac that runs the AI stacklet serves one on port 42062.
- Without `--whisper`, the AI server transcribes if it has a speech-to-text model loaded. The command looks for one and warns when there is none.
- `--whisper ai` removes the speech server again.

**Speaking aloud.** `./stack ai say` and the agent's voice messages go to the AI server too, with its key. They use the stack's own voices: Kokoro's `af_heart` for English and the stack's German voice. The German voice is cloned with Qwen3-TTS from a clip that the stack ships.

Each voice needs its model in oMLX. When the model of a language is missing, `./stack ai say` reads the text in the house voice.

`[ai] speech_url` (with `[ai] speech_key`) names another speech server. Any server that answers the speech API of OpenAI will do. For each language, `[ai.voices]` names the model and the voice:

```toml
[ai]
speech_url = "http://192.168.1.20:8000"
speech_key = "..."

[ai.voices.en]
model = "tts-1"
voice = "alloy"

[ai.voices.de]
model = "tts-1"
voice = "onyx"
```

An entry replaces the voice of that language as a whole. A language without an entry keeps the stack's own voice. `clip = "stacky-de"` clones the stack's German voice on a server that can do this (oMLX). The stack sends `clip` only when you set it. `./stack ai say --voice <name>` knows the voices in force.

`./stack up ai` downloads the models of these voices into the engine that the stack runs. This applies when a model is one of the stack's models, or is written as a Hugging Face repo (`mlx-community/...`). The command leaves a server that the stack does not run alone.

Use a speech server in your home. A hosted speech server hears everything that the stack says to your family.

**Short phrases that repeat.** The stack can skip the speech server for a frequent phrase. An example is "Moment.". To do this, add `--keep`. The first time, the stack synthesizes the phrase, plays it and keeps the audio. Later, the phrase plays from the kept audio.

This also works when the speech server is busy or stopped.

`--prepare` makes and keeps the audio and plays nothing. Without `--keep` or `--prepare`, the stack keeps nothing.

Kept audio belongs to one voice, its model and its pace. The stack synthesizes the phrase again for another voice. It does the same for a changed model or a changed `speech_speed`.

The stack keeps the audio in `~/famstack-data/ai/voice-snippets/<language>/`, one file for each phrase. The file name is the words of the phrase and a short hash, for example `de/gern-geschehen-91b0e4aa.mp3`. This way, you can find and play a phrase. You can delete the folder, because the stack makes the audio again when it needs it.

**What leaves the house.** With a hosted provider, your texts go to that provider. These are your documents, notes, chat questions and voice messages. Whoever runs the provider processes them. The command warns whenever an address is outside your home network. Machines on your LAN or your Tailscale network count as home.

**The engine that the stack manages.** `./stack ai switch managed` moves the stack to the engine that the `ai` stacklet runs on this Mac. It runs `./stack up ai`, which installs oMLX when oMLX is missing. When that fails, the stack keeps the previous server.

Once `[ai]` names a server, `./stack up ai` asks no question and keeps the server that you chose. After a switch to your own server, `./stack up ai` installs only speech-to-text on this Mac.

The same holds for an AI app that you run on this Mac. Run `./stack ai switch localhost:<port>`, then `./stack up ai`. `./stack list` then shows the `ai` row as `localhost`.

After a switch to a remote server, `./stack down ai` stops a local engine that still runs. This frees its memory.

famstack downloads no model onto your own server, because the server is yours.

### ChatAI (`chatai`) deprecated

#### What is chatai?

`chatai` is Open WebUI, a ChatGPT-style interface for your local LLM.

**Deprecated in 0.4.0, removed in 0.5.0.** It still works, and `./stack up chatai` says so on every start. Ask the AI in the family chat instead. Stacky, the `agent` stacklet (beta), answers there.

**Why Open WebUI?** It is the most polished open source chat UI. It offers several models, conversation history and file uploads. It feels like ChatGPT but runs locally.

**The tradeoff:** it is another container that uses RAM. Skip it on 16 GB Macs. The AI still classifies documents and transcribes voice without a chat UI.

```bash
./stack up chatai
```

| | |
|---|---|
| Port | `42050` |
| Data | `~/famstack-data/chatai/` |

#### How does a person get a ChatAI account?

The install makes an account for each person in `users.toml` who has an email address. Nobody can sign up on the web page. To add an account for a person who joins later:

1. Sign in to ChatAI as an admin.
2. Open **Admin Panel** > **Users**.
3. Select **Add User**.

Each `./stack up chatai` closes signup again if an admin opened it. Accounts that exist stay.

If the start warns that signup may be open, turn off **Admin Panel** > **Settings** > **Authentication** > **New Sign Ups** yourself. This happens when the password of `stackadmin` was changed in ChatAI.

### Code (`code`) optional

#### What is code?

`code` is Forgejo, a community fork of Gitea. It is a lightweight private git server.

**Why Forgejo?** It is simple, fast and uses few resources. Use it for the "mirror to git" feature of the `docs` stacklet. You can also use it to version-track household text files.

```bash
./stack up code
```

| | |
|---|---|
| HTTP port | `42040` |
| SSH clone port | `222` (macOS uses 22 for itself) |
| Data | `~/famstack-data/code/` |

#### How does a person get an account?

The install makes the account `stackadmin` and one account for each person with the role `admin`. Nobody can sign up on the web page. To add an account for another person:

1. Sign in to Forgejo as an admin.
2. Open **Site administration** from your picture (top right).
3. Open **Identity & access** > **User accounts**, and select **Create user account**.

If you use a single sign-on provider, a person's first login through it makes the account.

#### Where can a webhook go?

Forgejo sends webhooks only to the memory curator (`stack-memory-curator`). It does not deliver a webhook to any other address.

### Memory (`memory`) optional

#### What is memory?

`memory` keeps what the family files. It is a store of plain Markdown cards. famstack shows them on the memory pages. It needs the `code` stacklet.

**What are the memory pages?** They are on the dashboard's address, under `/memory`. Each person has a page of their own. The family, each topic and each sender have one too. A new card shows at once, because the pages read the cards when you open them.

The pages know whose device asks. Each person sees their own notes and private topics, and what the family shares.

Everything lives as Markdown in the `family/memory` Forgejo repo. Every change is a git commit that you can review or revert. If you prefer Obsidian, clone the repo and open it as a vault.

#### How do I start memory?

```bash
./stack up memory
```

Setup seeds the vault with three things:

- the classification ontology, which holds the topics and document types that the archivist files against
- household facts
- a hand-curated correspondents layer with aliases

The aliases make "Springfield Insurance" and "Springfield Ins. Co." resolve to the same page. They do not become duplicates.

#### What does the curator do?

The curator (`stack-memory-curator`) keeps the memory and Forgejo in step. It is the only program that writes the memory. It also does this work on its own:

| When | What |
|---|---|
| About 3 minutes after the last change | It writes the short texts of the AI on the memory pages, such as the top of a diary month. |
| Once a night | It moves ticked items to the archive of their list. It compiles the diary and writes the texts that are due. |

The AI works at night because the GPU is free then. `[memory]` in `stack.toml` holds the times (see [Configuration](#configuration)).

You can edit a card in Forgejo. The commit log is therefore also the household's learning history.

#### What happened to the family wiki?

Releases up to 0.5 also showed the memory as a wiki on port 42070. The memory pages replace it. An old bookmark of the wiki opens the memory pages.

famstack does not delete the files of the wiki. You can delete them yourself when you do not need them:

| What | Where |
|---|---|
| The pages and their working copy | `~/famstack-data/memory/brain/` and `~/famstack-data/memory/wiki/` |
| The repository | `family/brain` in Forgejo |

- **Start the new release once before you delete them.** The first start saves the texts that people wrote on the wiki's pages as notes. Keep the files if it [names a page that it cannot read](#can-i-delete-the-files-of-the-wiki).
- **Do not delete `~/famstack-data/memory/vault/` or `~/famstack-data/memory/media/`.** These folders hold the memory and its files.

#### Who is in the family?

Every person that the family knows has a file of their own in the vault, `family/people/<id>.md`. The file holds the full name and the other names that the family uses. It also holds the chat account, if the person has one.

```markdown
---
type: person
title: Bart Simpson
aliases:
  - Bartholomew
account: bart
---
```

Each `./stack up memory` adds a file for every account in `users.toml` that has none. An update therefore reaches an existing install with a restart of the `memory` stacklet. The command never rewrites an existing file, because the file belongs to the family.

To add someone without an account, such as a baby, run:

```bash
./stack memory person add "Maggie Simpson" --alias Margaret --as marge
```

- The file is named after the first name. Use `--id` to give another name when two people share one.
- The command refuses a name that already belongs to someone.
- Add further names that a person goes by to their file.

A person with an account is a member of the household. The memory pages give every person a page under the names that their file gives.

The archivist files a document under a person by any of their names. For example, "Margaret" on a birth certificate is Maggie. The first time a document names a person without an account, the archivist creates a `Person:` tag for them. Transcription and the diary listen for every name in the files.

A file that famstack cannot read is left out until it reads again. `./stack memory check-format` names it. A change to a file shows on the pages at once.

You can edit the files in Forgejo or in Obsidian. You can also run `./stack memory write family/people/<id>.md --by <you> --from <file>`.

#### How does the family diary work?

Everything that people post in the Memories room becomes a diary entry. What one person sends in one go is one entry. A pause of 5 minutes, or a message "--", starts the next entry. A reply in the thread of an entry adds to it.

An entry that is already on a card keeps its messages. A later run never regroups it. A go that has not ended when the curator runs is filed on the next run. A go has not ended when there is no pause of 5 minutes yet and no "--".

Each night, the curator does these steps. The diary pages show the new cards at once:

1. It transcribes the new recordings.
2. It has the AI read each entry. The AI writes a title and a summary. It also names the people, the topics from the ontology and the facts.
3. It writes one card for each entry to the vault under `family/diary/entries/`.

At 07:30 local time, the archivist posts each new card as a quiet notice in the thread under its memory. `diary_job_at` in the archivist's `bot.toml` sets the time. The job catches up after a night that the Mac slept through.

A family member can get the card sooner with a message `--` in the Memories room. The `--` starts a short run of `stack memory diary --since-filed` in the bot runner. This run reads only the messages after the newest entry on file. It files the complete entries among them, and the archivist posts their cards. The run removes no card.

A run on `--` does not start at once in these cases:

- Another diary run goes on. One catch-up run starts when it ends.
- The last run on `--` started less than 2 minutes ago. One catch-up run starts when the 2 minutes are over.
- A diary run failed less than 30 minutes ago. No run starts, because the AI server is likely not available.

The 07:30 job still runs every day. The archivist's log shows each run on `--` in lines that start with `[archivist] diary on '--':`.

The first time, one notice in the room says how to correct a card. After two weeks without a new memory, one notice invites the next one. It does this once for each quiet stretch.

A family member corrects a card by replying in its thread, typed or spoken. The curator commits the correction to the vault under their name. It also keeps the correction in the card's record. A later run rebuilds the card from its messages and then applies every recorded correction again, in the order they were made. A correction from a reply, from the card page or from a `stack memory` command stays. An edit of the file by hand in Forgejo is not recorded, and a rebuild can write over it.

The archivist says nothing else in the Memories room. The user guide describes what the family sees: [Memories](use/memories.md).

#### Where are the texts of the AI on the memory pages kept?

The curator writes a short text for some pages, such as the top of a diary month. It keeps these texts in `~/famstack-data/memory/aibox/boxes.json`. Forgejo holds no copy, because the folder is outside the memory of the family.

When you delete the data folder of the memory, you delete the texts. The curator then writes them again. No diary entry is lost.

#### How do I file several messages as one note?

The archivist can file what one person sends in one go in a topic room as one note. The same works in a person's own room.

Every room starts with `!config entries single`. A member turns on notes of several messages with `!config entries grouped`. A room with `!config entries grouped` keeps the setting. A member turns it off again with `!config entries single`.

A room with several people and no topic refuses the setting. A group that is still open when a room goes back to `single` is filed once.

One setting in the archivist's `bot.toml` sets the pause for every room:

| Setting | Default | Meaning |
|---|---|---|
| `topic_window_minutes` | `30` | The pause after the last message of a person that closes the group. A message "--" closes it earlier. With `0`, each message is its own note. |

Run `./stack restart core` after you change a setting. The user guide describes what the family sees.

#### How do I rename a topic?

The archivist names a topic after its room. For example, the room "Thema: Nähprojekte" makes the folder `nahprojekte`. To give the topic another id and title, run:

```bash
./stack memory topic rename nahprojekte naehprojekte "Nähprojekte"
```

- The title is optional. Without it, the topic keeps its title.
- The command moves the folder of the topic, its list and the archive of the list in one commit. Every card of the bucket that had the old id gets the new id.
- The topic room continues to work. The archivist files into the new folder, and the agent knows the topic of the room.
- `--bucket homer` renames a topic of Homer's own. Its list and the archive of the list are in Homer's own lists (`homer/lists/`), and they move with it. A list of the family with the same id stays with the family. `--dry-run` shows the change and writes nothing.
- The command lists the links into the old folder that people wrote by hand. Correct these links yourself, because the command does not change text that people wrote.

| | |
|---|---|
| Address | `/memory` on the dashboard's address (domain mode: `memory.<your-domain>`) |
| Data | `~/famstack-data/memory/vault/` (a checkout of Forgejo `family/memory`) |

#### Which commands does memory have?

```bash
./stack memory search <term>      # full-text query over the vault
./stack memory topic              # list the topics; with a name, show the topic's card
./stack memory person show <name> # a person's card and what links to it
./stack memory ontology           # sync the vault ontology with the shipped seed
./stack memory lookup <text>      # which topic or doctype does a term resolve to?
./stack memory topic rename <old> <new> [<title>]   # give a topic another id
./stack memory correspondents     # inspect the correspondent layer
./stack memory pull               # have the curator take Forgejo edits now; says what waits for Forgejo
./stack memory diary              # take in the Memories room now instead of tonight
./stack memory diary --dry-run    # show what would be written, write nothing
./stack memory prompt             # the vocabulary the models are given, per prompt
```

---

## Extensions

### What are extensions?

An **extension** is a [stacklet](creating-stacklets.md) that is not part of famstack. You install it in addition to the [stacklets that famstack ships](#stacklets).

For example, the [**Hue lights**](https://github.com/famstack-dev/famstack-extensions/tree/main/hue) extension controls Philips Hue lamps. famstack does not include it, because only families with a Hue Bridge need it.

The [**Web search**](https://github.com/famstack-dev/famstack-extensions/tree/main/web) extension searches the internet through your own [SearXNG](https://docs.searxng.org/). It also answers a question from the search results, with the sources.

Each installed extension has its own folder in `~/famstack-extensions/`. After the install, an extension operates like all other stacklets:

- `./stack list` shows it.
- `./stack up <id>` starts it (see [Lifecycle](#lifecycle)).

### Where to get extensions

| Source | Review | Install with |
|---|---|---|
| The [famstack-extensions catalog](https://github.com/famstack-dev/famstack-extensions) | The famstack project reviews each extension before it goes into the catalog. | `./stack extensions add <id>` |
| Any other git repository | Nobody at famstack reviews the code. Anyone can publish an extension. | `./stack extensions add <git-url>` |

To see the extensions in the catalog and the extensions that you installed, run:

```bash
./stack extensions list
```

When the catalog has a newer version of an installed extension, the list shows **update available**. To install the newer version, see [How to update an extension](#how-to-update-an-extension).

### How to install an extension

**From the catalog**, give the id of the extension:

```bash
./stack extensions add hue
```

**From a different git repository**, give the URL of the repository:

```bash
./stack extensions add https://git.example.org/ann/kettle
```

Some repositories contain more than one extension. For these, give the id of the extension after the URL:

```bash
./stack extensions add https://git.example.org/ann/tools kettle
```

If you do not give an id, `add` asks which extension to install. `add` never installs all extensions of a repository.

**What `add` does:**

1. It copies the extension into `~/famstack-extensions/<id>/`. If `~/famstack-extensions/` does not exist, `add` creates it.
2. It writes the file `.source.toml` into the folder. This file records the repository, the commit and the path of the extension. It also records each file that `add` wrote. `./stack extensions list` and `./stack extensions update` use it.

`add` does not start the extension.

> **Next step:** read the README of the extension. `add` shows its path. Most extensions start with `./stack up <id>`. The Hue lights extension has no service to start. To use it, connect it to your Hue Bridge with `./stack hue setup`.

### How to update an extension

> ⚠️ **Do not change the files that `add` installed.** If you change one of them, `update` stops for this extension. Files that you add to the folder are kept. To change the code of an extension, see [Extensions that you develop](#extensions-that-you-develop).

> ⚠️ **Stop a running extension before you update it.** `update` refuses an extension that has running containers or a host `.up` stamp. It tells you to stop it first.

To stop the extension, run:

```bash
./stack down hue
```

To update all extensions that you installed with `add`, run:

```bash
./stack extensions update
```

To update one extension, give its id:

```bash
./stack extensions update hue
```

`update` gets the newest version of each extension from the default branch of its repository. This is the version that `./stack extensions list` compares with. Extensions from the same repository share one download. Each extension then gets one line:

```
     toaster      installed by hand, not updated
  Fetching https://github.com/famstack-dev/famstack-extensions...
  ✓  hue          updated to 3c9d2f1
     Apply the new code with: stack up hue
     web          up to date
```

`updated to` shows the newest commit of the repository. This commit can be a change to a different extension.

**What `update` does:**

1. It compares the installed version with the newest version in the repository. If they are the same, the extension is **up to date**. If `.source.toml` had no `[files]` table yet, `update` writes the rebuilt table into `.source.toml` and changes nothing else. A change to a different extension of the same repository is not an update.
2. It takes the run lock of the extension and checks that it is not running. If it is running, `update` stops for this extension.
3. It checks the files that `add` or the last `update` wrote. `.source.toml` records each of these files. If the extension was added by an older version without `[files]`, `update` fetches the recorded commit once to rebuild that list. If one of the installed files is changed or missing, `update` stops for this extension.
4. It extracts the new version into `~/famstack-extensions/.incoming/`. It skips a `.env` file that the repository contains, because `./stack up` writes this file. It replaces a shipped `.source.toml` with its own.
5. It checks that the extension is still stopped. It also checks `.source.toml` and the recorded files again, in case they changed while `update` asked a question.
6. It moves all other files of the old folder into the new version. For example, it keeps the `.env` file that `./stack up` writes. It also keeps a local configuration file or a `.venv`. If the new version has a folder with the same name as your folder, `update` moves your files into it.
7. It swaps the new folder into the place of the old folder, then deletes the old folder.

If a step fails, `update` puts the old folder and your files back. If it cannot put a file back, the message shows where the file is. If you press Ctrl-C or close the terminal during the swap, `update` finishes the swap first and then stops.

`update` does not start the extension. To start it with the new code, run:

```bash
./stack up hue
```

If the extension ships a bot (`bot/bot.toml`), also restart core to reload the bot runner:

```bash
./stack restart core
```

An extension from a repository other than the catalog shows [the warning](#extensions-from-other-repositories) again, for the new version. Then `update` asks `Update <id>? [y/N]`. To update without the question, add `--yes`. The warning still shows.

**When `update` does not update an extension**, it shows the reason and does not change the folder. The other extensions continue.

| `update` refuses when | What to do |
|---|---|
| The extension is running, or another stack command is running for it. | Stop it with `./stack down <id>`, then run `update` again. |
| A previous update left files in `.incoming/<id>-*`. | Move any files you want to keep back, then remove that folder. |
| A file that `add` installed is changed or missing. `update` shows the first five. | Undo your change. Or move the folder away and install the extension again with `add`. |
| The new version has a file with the same path as a file that you added. | Move your file away, then run `update` again. |
| The extension is not installed. | Install it with `./stack extensions add <id>`. |
| You put the folder there yourself (no `.source.toml`). | Update it with your own tools, for example `git pull`. |
| The `.source.toml` of the extension has an empty or invalid `[files]` table, or its recorded commit can no longer be fetched to rebuild `[files]`. | Move the folder away and install the extension again with `add`. |
| `update` cannot read a file or a folder in the extension. | Read the path in the message. Correct the permissions of that file. |
| The new version is not usable. Its manifest is unreadable, its `id` changed or it is gone. This also includes an escaping symlink. | Ask the author of the extension. |
| `update` cannot get the repository, or its default branch is missing. | Read the reason from git. Check the network and the address of the repository. |

If one extension is refused, the exit code is 1. If no extension has a `.source.toml`, `update` shows **No extensions installed with stack extensions add**.

### Extensions from other repositories

> ⚠️ **Install only extensions that you trust.** The [hooks](stack-reference.md#hook-reference) and [commands](stack-reference.md#cli-commands) of an extension run on your Mac with your user account. They can read the [secrets of the stack](#stacksecretstoml), for example the admin password.

Before `add` installs an extension from a repository other than the catalog, it shows a warning:

```
  ! kettle is not from the famstack catalog. Nobody at famstack
    has reviewed this code.

    Source   https://git.example.org/ann/kettle
    Commit   a81b0e4  2026-10-20  "feat: brew on a schedule"
    Brings   containers   kettle-api
             host hooks   on_install, on_start
             CLI plugin   stack kettle brew

    Its hooks and CLI plugin run on this Mac as you, with access to
    the stack's secrets. Install only code you trust.

  ? Install kettle? [y/N]
```

The warning shows:

- the repository and the commit of the extension;
- the parts of the extension that run code: containers, hooks, migrations, commands and bots.

The default answer is **no**. To install without the question, for example in a script, add `--yes`. The warning still shows.

Each `./stack up` of such an extension shows the repository that the extension came from.

### When `add` does not install an extension

`add` checks the extension before it writes files. If a check fails, `add` writes nothing and shows the reason.

| `add` refuses when | Reason |
|---|---|
| famstack ships a stacklet with the same id. | The stacklet of famstack has priority. The extension would never load. |
| An extension with the same id is already installed. | `add` shows the folder of the installed extension. |
| The `stacklet.toml` of the extension cannot be read, or it has no `id`, `name` or `description`. | famstack needs these fields to list and start the extension. |

### Extensions that you develop

You can also put a folder into `~/famstack-extensions/` yourself, for example a clone of an extension that you develop. For such a folder:

- There is no `.source.toml`.
- `./stack extensions list` shows it as **installed by hand**.
- `./stack extensions` never changes it.

### Extensions that famstack replaces

A new release can include the function of an extension in a stacklet. For example, since 0.6 the agent stacklet replaces the `familiar` extension.

`./stack list` and `./stack doctor` then name the extension and the stacklet that replaces it. They also name the folder. You can remove the folder. famstack does not delete it, because it is source code. If you changed the code, keep a copy first.

The `familiar` extension kept the agent's chats in `~/famstack-data/familiar/stacky/`. The first start of the agent stacklet copies them to `~/famstack-data/agent/stacky/`, and says how many files it copied. The old folder stays as it is. If the new folder already has files, the start copies nothing and says so.

To use the earlier chats instead of the new ones:

1. Run `./stack down agent`.
2. Move `~/famstack-data/agent/stacky/` to a different place.
3. Run `./stack up agent`.

`./stack destroy agent` does not remove the old folder. If the old folder is still there, the next `./stack up agent` copies the chats again.

`./stack doctor` also names a setting in [`stack.toml`](#stacktoml) that a release no longer reads. You can remove that line.

Keep the folder and the line until you are sure that you do not roll back. The earlier release needs both, and a [rollback](#snapshots-and-rollback) restores neither.

### Backups of extensions

> **Note:** the backup does not include `~/famstack-extensions/`. See [Backups](#everything-else).

You can install an extension from a repository again at any time. Keep the extensions that you develop in a git repository.

### Use a different catalog

The address of the catalog is `extension_catalog` in the `[core]` section of [`stack.toml`](#stacktoml):

```toml
[core]
extension_catalog = "https://github.com/famstack-dev/famstack-extensions"
```

`add` installs extensions from this catalog without a warning. Change the address only to a catalog whose reviews you trust.

---

## Configuration

### stack.toml

The single config file. Generated by the installer. Yours to edit.

```toml
[core]
domain   = ""                    # empty = port mode (recommended to start)
host     = ""                    # empty = auto-detect LAN IP; "localhost" for one machine
data_dir = "~/famstack-data"     # where databases, uploads, media live
timezone = "Europe/Berlin"
language = "de"                  # "de" or "en", used for document tags and UI

[updates]
schedule = "0 0 3 * * *"         # Watchtower nightly image updates

[ai]
default = "mlx-community/Qwen3.5-9B-MLX-4bit"   # change to match your RAM
language = "en"                                   # the voice that reads answers aloud; can differ from [core]

[memory]
wiki_rebuild_quiet_secs = 180    # how long the memory must stay quiet before the AI writes its texts
wiki_nightly = "03:30"           # lists' archive, diary and AI texts, local time ("" disables)
```

Key things to know:

- **domain**: leave it empty to start. Services are then reachable at `<host>:<port>`. Set a domain later for pretty URLs like `photos.home.example.family`. The infra stacklet's proxy serves them.

  A domain needs two DNS records that point at the Mac's LAN IP: `*.<domain>` and `<domain>` itself. Both are needed because the wildcard covers neither the bare name's DNS nor its certificate. Add both as DNS rewrites in AdGuard. Add them also at your DNS provider, for devices that bypass AdGuard.

  Domain mode makes the Mac the DNS server of your whole network. It takes some networking knowledge to set up. Read [stacklets/infra/README.md](../stacklets/infra/README.md) first.
- **dns_provider**: with a domain, `"hetzner"` or `"cloudflare"` serves everything over HTTPS, with certificates Caddy obtains through the provider's API. Empty serves plain HTTP. The API token is stored with `./stack infra dns-token`, never in `stack.toml`.
- **host**: the hostname used in port-mode URLs and hints. Empty = auto-detect the LAN IP (right for households: phones need it). Set to `localhost` for a single-machine setup, or to a fixed name like `mac-mini.local` if the LAN IP keeps shifting.
- **data_dir**: where all persistent data lives. Back this up. Outside the git repo.
- **language**: asked during install, and proposed from your timezone. `[core] language` is the family's language. It has these effects:
  - The bots answer in it.
  - Document categories are seeded in it.
  - Voice messages are transcribed in it.
  - The archivist writes every filing's title, summary and facts in it, whatever the language of the document or capture. The original stays untouched.

  A room can choose another language, or keep the source's, with `!config language <code>|source|default`. To change `[core] language` later, edit it and run `./stack restart docs`. This seeds the other set of tags next to the first. The first set stays.

  `[ai] language` is the language the stack speaks to you, the voice that reads answers aloud. The installer sets it to the family language. To get an English voice in a German household, set it to `en`. `stack doctor` warns when `[core] language` is missing. This happens only on installs from before the installer wrote it.
- **AI model**: installer picks one for your RAM tier. Alternatives are listed as comments in `stack.toml`. To switch, uncomment a different line and run `./stack ai prepare`.

### users.toml

The accounts: who can sign in, to what. Generated by the installer. User accounts are seeded on the first `./stack up` of each stacklet. The people the family knows are a separate list, the memory stacklet's `family/people/` (see [Memory](#memory-memory-optional)): a baby has no account but is family.

```toml
[[users]]
name = "Homer"
email = "homer@home.local"
role = "admin"

[[users]]
name = "Sarah"
email = "sarah@home.local"
role = "member"
```

Admins get accounts on every stacklet. Members get accounts on the stacklets listed in their `stacklets` field.

Two optional keys describe the family. `relation` is `parent`, `child`, `grandparent` or `other`. `words` is `she` or `he`. Leave `words` out to use the name only.

`./stack family` shows the family as famstack reads it. `./stack family set --from family.toml` writes the whole family from one file. The file holds the family's name and the people. It also holds the family's own web address, if it has one.

The file's format is in [core-reference.md](core-reference.md#how-to-write-the-family-from-one-file-stack-family). The command keeps what each person already has. It refuses to add, rename or remove people once the chat is set up.

### .stack/secrets.toml

Auto-generated passwords for service accounts. Created once, reused on every `./stack up`. Treat like a password manager export.

```bash
./stack config              # show resolved configuration
./stack config --secrets    # include generated passwords
```

### Email (`[mail]`)

> Needs the `core` stacklet running. It also needs `docs` and `code` to file what arrives.

famstack can watch IMAP mailboxes and deliver new mail into chat rooms. The mail bot (part of `core`) fetches the mail. The archivist files the message and its attachments. Configure mailboxes in `stack.toml`:

```toml
[mail]
poll_interval = 120                # seconds between checks
filter_noise  = true               # drop newsletters/automated mail (default true)

[[mail.accounts]]
name      = "family"               # used for the secret key and provenance tags
imap_host = "imap.example.org"
imap_port = 993                    # 993 = IMAP over SSL (the default)
imap_user = "family@example.org"
ssl       = true                   # default; set false only for a local/test server
folder    = "INBOX"
room      = "!roomid:yourserver"   # where this mailbox delivers
since     = "2026-01-01"           # optional backfill floor (omit = whole folder)
```

The password never goes in `stack.toml` or chat. Put it in `.stack/secrets.toml`, keyed by the account name uppercased:

```toml
mail__FAMILY_IMAP_PASSWORD = "<app-password>"
```

Then `./stack restart core` to apply.

**Check the connection and find folder names:**
```bash
./stack core mail                 # all accounts: log in, count INBOX, list folders
./stack core mail --account work  # just one
```
This logs in read-only and prints the server's **real folder names**. Examples are Gmail's `[Gmail]/All Mail`, a localized `Gesendet` and nested paths. These names often differ from the webmail labels. Use it to confirm that the `folder` value points where you expect. Use it also to debug a wrong host or password before you point the bot at the mailbox.

Key things to know:

- **Invite both bots into the room.** `@mail-bot` delivers and `@archivist-bot` files. Type the handle into Element's invite box. Fresh bot accounts do not show up in directory search.
- **Where mail files = who is in the room.** A room with two or more people files under the shared bucket. A private room or DM (one person) files under that person. A `Topic: ...` room files under the topic. To keep work mail and family mail apart, route them to different rooms.
- **App passwords.** Gmail, iCloud and most providers need an app-specific password with IMAP enabled, not your login password.
- **Backfill with `since`.** It is a floor by the date the server received a message. Start narrow, for example the last week, to check that it works. Then widen it, for example to the whole year. Widening re-scans, and the bot skips mail that is already filed. Omit `since` to pull the entire folder on the first run.
- **Noise filtering.** `filter_noise` is on by default. It drops automated and marketing mail before the mail reaches the room:
  - newsletters and mailing lists (a `List-Unsubscribe` or `List-Id` header)
  - `Precedence: bulk`
  - auto-replies (`Auto-Submitted`)
  - machine senders (`noreply@`, `mailer-daemon@`, `bounce@`)

  Detection reads headers only, never body text. Personal mail that only mentions "unsubscribe" is not dropped. To ingest everything, set `filter_noise = false`.
- **Read-only.** The fetcher never marks mail read and never deletes it. It remembers what it has handled by Message-ID and IMAP UID. Because of this, a restart does not file mail twice.
- **Skipped mail.** The bot skips a mail that it cannot read, or that is larger than 50 MB. It also skips a mail that does not fit into a chat message, which is rare. It says so once in the room, with the mailbox and the date. The mail stays in the mailbox.
- **Long mail.** A chat message holds a limited amount of text. The bot files about 30,000 characters of a mail. Special characters and emoji count more. The last line of a cut card says so.
- **Preview of a long mail.** The thread shows about the first 1,500 characters. The archivist's reply in the thread links the card with the rest.
- **Links are defanged.** The archivist files URLs in mail as non-clickable plain text. Nobody can tap a phishing link by reflex.

---

## Day-to-day operations

### Lifecycle

```bash
./stack up <stacklet>         # start (idempotent, renders the settings again)
./stack down <stacklet>       # stop (data stays); no name stops everything
./stack up                    # start again what stack down stopped
./stack restart <stacklet>    # down + up
./stack destroy <stacklet>    # stop + delete data (asks for confirmation)
./stack uninstall             # destroy everything (use with care)
```

#### What happens when a stacklet is already starting?

Only one run of a stacklet goes on at a time. A **run** is one `up`, `down`, `restart` or `destroy` of a stacklet. A run can start from these places: the terminal, the dashboard, the Server Room and the menu bar app. For example, a second `./stack up photos` does not start while the first is still installing:

```
  ✗  photos is already starting (from the terminal, since 18:40, pid 4711)

      Wait until that run ends, then try again.
      Follow its containers meanwhile: stack logs photos
```

The refused command changes nothing and exits with code 75. A script can wait and try again on that code.

A run of another stacklet waits until the current run ended, and then runs. Its first step says which run it waits for, in the terminal and on the stacklet's tile on the dashboard:

```
  •  Waiting for another run to finish: up photos (from the dashboard, since 18:40, pid 4711)...
```

A first start asks its setup questions before it waits. A run started in a terminal can still wait for an answer there, and every other run waits for it. `./stack doctor` names such a run, and any run that has gone on for more than five minutes.

A start, stop or restart from the Server Room does not wait. While another run goes on, it changes nothing and the room says which run goes on:

```
⏳ another run goes on: up docs (from the dashboard, since 18:40, pid 4711). Try again when it is done.
```

`./stack update` does not move the checkout while a start waits at its setup questions. It names that start and changes nothing.

Thus "Start all three" on the setup page starts the three stacklets one after the other. One run at a time is necessary because the first start of a stacklet ends with a restart of core. During that restart, core's card door and the bot runner do not answer. A run of another stacklet that used them failed. `./stack update` also waits until the current run ended.

Each run writes its steps to the run log of the stacklet, `.stack/runs/<id>.jsonl`. The log holds the current run or the last run, because a new run replaces it. The dashboard reads the log and shows each run on the tile of the stacklet, wherever the run started.

#### Which commands does the Server Room run?

Write a command in the Server Room to run it on the server, for example `stack restart photos`. `stack help` lists the commands. Name one stacklet in each command.

| Command | Who can run it |
|---|---|
| `stack status`, `stack config`, `stack help` | Everyone in the room |
| `stack up <id>`, `stack down <id>`, `stack restart <id>` | An admin |
| `stack devices allow <code>`, `stack devices dismiss <code>` | An admin |
| `down` and `restart` of `all` or `core` | Nobody. Run them in the terminal of the Mac, because they also stop the bot that answers in the room. |

An **admin** is a person with `role = "admin"` in [`users.toml`](#userstoml). While no person has this role, the room only reads. `./stack doctor` names this state. To end it:

1. Set `role = "admin"` for a person in `users.toml`.
2. Run `./stack up core`, because core reads the admins when it starts.

#### Which setups need the terminal of the Mac?

The `backup` stacklet needs a person at the Mac for its first start, because the setup asks questions and macOS asks for permissions. Run its first `./stack up` in the terminal of the Mac. The `ai` stacklet does not: the setup page answers its question.

When you send such a first start in the Server Room, the server starts nothing. It answers with the command to run in the terminal:

```
backup needs its first setup at the Mac: it asks questions, and macOS asks for permissions along the way.
Run `stack up backup` in the terminal.
```

After the first setup, the Server Room starts and stops it as usual.

### Observability

```bash
./stack status                # what's running, what's healthy
./stack list                  # all stacklets with enabled/disabled state
./stack logs <stacklet>       # tail logs
./stack errors                # recent error logs across all stacklets
./stack host                  # disk, memory, uptime
```

### Scheduled commands

`./stack core schedule` runs a stacklet command at a time, in your timezone. The schedule survives restarts. Suppose a time passed while the Mac was off or asleep. The command then runs once if the grace period (15 minutes by default) has not ended. If the grace period has also passed, the command does not run and the schedule logs it as missed.

A one-time entry (`at` or `in`) that fails runs again on the next check. The scheduler checks every 30 seconds, until the run works or the grace period ends. A reminder that is due while the chat server restarts still arrives.

```bash
./stack core schedule add dates "daily 07:00" -- memory list show dates
./stack core schedule add tea "in 10m" -- ai say "The tea is ready"
./stack core schedule add dentist "at 2026-11-04 18:00" --title "Lisa's dentist tomorrow" --by homer --for lisa -- memory list show dates
./stack core schedule list              # what is due next, and the last result
./stack core schedule list --for lisa   # what is for Lisa; --by for what someone created
./stack core schedule log               # what ran, missed or failed
./stack core schedule move dates "18:30"   # another time; the rest stays
./stack core schedule remove tea
```

It runs inside core's API service. Because of this, it runs while core runs. `./stack doctor` says when it has stopped checking, or when runs were missed in the last day. A missed run has one of three causes: the Mac was asleep, the scheduler was down, or every try of a one-time entry failed. `./stack core schedule log` shows the failed tries.

### Reading a web page

`./stack core web fetch <url>` reads one web page and shows it as Markdown. It uses the same code that the archivist uses for each link that a family member sends. Use it when a link was filed badly, to see what the stack got from the page.

To read a page, run:

```bash
./stack core web fetch https://example.com/recipes/greek-salad
```

To get the result as JSON, add `--json`. The JSON has the verdict, the tier, the title and the text.

The command reads only `http` and `https` addresses on the internet, as the archivist does. It refuses a `file:` address, because the bot runner can see the data of the family. It also refuses a page in the home network, because the bot runner is on the network of the stack. An example is the page of your router.

The command reads only HTML pages. It does not download a PDF or a video. It reads at most 10 MiB of a page and ignores the rest.

When the stack cannot read a page, the command shows the reason. Examples are bot protection and a login wall. This result is not an error, and the command exits with 0.

The command needs core, because it runs in the bot runner of core.

### Checking the Mac's firewall

`./stack core firewall` tells you if the firewall of the Mac keeps phones away from the chat. The setup page shows the same warning in the step "Chat on your phone".

To check the firewall, run:

```bash
./stack core firewall
```

Example output when the firewall blocks OrbStack:

```
The firewall of this Mac keeps phones out.
Fix: System Settings › Network › Firewall › Options: allow OrbStack
```

The firewall keeps phones out in three cases:

| Setting in the firewall options | Fix |
|---|---|
| "Block all incoming connections" is on | Turn off "Block all incoming connections". |
| OrbStack is set to block incoming connections | Allow OrbStack. |
| Downloaded signed software is not allowed automatically | Allow OrbStack. |

The command only reads the settings. It does not need an admin password, and it does not change the firewall. To get the result as JSON, add `--json`.

### AI & Config

```bash
./stack ai models             # available AI models in the backend
./stack ai switch <url>       # use another AI server; `managed` for the engine the stack runs
./stack ai say "<text>"       # speak a text aloud on this Mac; `--voice <name>` picks the voice
./stack config                # show resolved configuration
./stack config --secrets      # include generated passwords
./stack version               # print version
```

All commands output JSON when piped. Use `--json` to force it, `--pretty` to force human output.

### The menu bar app (beta)

A macOS menu bar app shows the stack at a glance. It shows:

- what needs you, with the command that fixes it
- each stacklet, with start, stop, restart, open and logs
- errors from the last 24 hours
- the Mac's disk and memory

A **Setup** tab shows the family, address mode, language, AI and data dir.
It opens `stack.toml` and `users.toml` for editing. The app runs the `stack`
CLI and nothing else. Because of this, it starts no services and keeps no
state of its own.

**Setup…** at the bottom of the panel opens the dashboard's setup page
(`http://127.0.0.1:42002/setup`, the Mac's address) in the browser, with the
[admin key](#what-is-the-admin-key). The item is available only
for the stack on this Mac and only while core runs, because core serves the
page.

Install it from the checkout. It needs macOS 14 and the Command Line Tools,
which Homebrew already installed:

```bash
./stack app install
```

That builds the app (about a minute the first time), puts it in
`/Applications` (or `~/Applications` when that is not writable) and opens it.
The app is signed for the Mac it was built on. Because of this, install it
on the Mac that runs it. After `./stack update`, run `./stack app install`
again to update the app. `update` reminds you when the app is installed.

**Which machine.** **Setup → Connection** switches between this Mac and
another one:

- **This Mac**: the checkout you run `./stack` from (`~/famstack` unless you
  choose another with **Change…**).
- **Remote**: the server Mac over SSH, from a laptop for example. Give its
  SSH host (an alias from `~/.ssh/config` or `user@host`) and its checkout
  path. The server needs **Remote Login** on (System Settings → General →
  Sharing), and your SSH key must work without a password prompt. Logs and
  editing open Terminal with an SSH session to the server.

Against a checkout older than 0.4.0 the app leaves out the sections that need
newer commands (doctor, errors, memory, setup) and says so.

---

## Backups

This is the part everyone skips and regrets. famstack ships an opt-in backup stacklet that covers the irreplaceable data:

- the photo originals
- the scanned documents
- everything in your family chat, including the voice messages
- the family memory with its diary and lists

The stacklet also dumps the photo and document databases. It does not cover Forgejo as a whole (its database, its users and any other repositories). For full coverage today, add Time Machine or a periodic tar.

### The backup stacklet

Run `stack up backup`. You need an APFS-formatted external drive plugged in. The setup wizard asks for the disk name, encryption (default: plain APFS) and a nightly time (default 02:00). It then installs a cron entry that runs `stack backup sync` at that hour.

The wizard also walks you through granting Full Disk Access (FDA) to `/usr/sbin/cron` in System Settings. The FDA grant lets the scheduled sync reach the archive disk. Without it, macOS Catalina and later block cron jobs from `/Volumes/*` in the sandbox. You grant it once by drag and drop. Then every cron job on this Mac inherits the access.

**What gets backed up**

| Source | Path on the archive disk |
|---|---|
| Immich photo originals | `/Volumes/<disk>/data/photos/library/` |
| Paperless archived PDFs | `/Volumes/<disk>/data/docs/media/` |
| Matrix uploads: voice messages, photos, files | `/Volumes/<disk>/data/messages/media/` |
| Matrix timeline, as dated database dumps | `/Volumes/<disk>/data/messages/synapse/` |
| Immich database: albums, faces, shares, as dated dumps | `/Volumes/<disk>/data/photos/immich/` |
| Paperless database: tags, correspondents, saved views, as dated dumps | `/Volumes/<disk>/data/docs/paperless/` |
| Family memory: cards, diary, lists, as dated git bundles | `/Volumes/<disk>/data/memory/vault/` |
| Files behind memory pages | `/Volumes/<disk>/data/memory/media/` |

The Immich and Paperless databases use the same database dumps as the chat server. Restore an Immich dump into the same database image, because the dump needs that image's vector extensions. The manifest of each dump records the image digest.

**Disks from an earlier release**

Backups written by 0.3.0-beta.3 and earlier used one flat directory per source. For example, they used `data/photos-library/` where this release writes `data/photos/library/`. famstack reads both layouts. A sync keeps using the directory it finds. You can leave the old layout as it is.

To move to the current layout, connect the disk and run `stack backup migrate`. It renames the directories in place. Nothing is copied, however much data is on the disk. The files keep the immutable flag that makes the archive append-only. To see what the command would do first, add `--dry-run`.

**How the protection works**

Every file written to the archive gets the kernel `uchg` flag. macOS refuses to modify or delete `uchg` files, even with `sudo`. `rsync --ignore-existing` skips files that are already in the archive on every run. Because of this, the backup is append-only by design. An accidental `rm -rf` on your main system cannot propagate.

A second check watches the sources themselves. Before each run, the engine compares every source with **the number of files it held on the previous run**. The engine records this number in its own history. The engine aborts the whole run when a source is suddenly empty or has lost more than half its files. You then look before anything else happens.

You configure nothing. The baseline is the source's own past. Because of this, the check means the same for fifty files and for five hundred thousand.

The engine skips a source that has never had any data. An example is the chat media store before anyone sends a photo. The engine reports the skipped source.

A **canary file** is a tripwire. It is named after the canary that miners took underground to detect bad air.

famstack plants a small file with known contents inside `~/famstack-data`. Before every sync, the engine reads it. If the contents have changed, the engine refuses to proceed. If something has been encrypting or modifying files under the data directory, the canary does not match what famstack planted. The sync then aborts before it opens the archive. The corrupted state cannot propagate.

**Database dumps**

Files that never change are easy: rsync copies them and the kernel locks them. A database is the opposite. Its files change continuously, and a copy taken mid-write does not restore. For this reason, the backup dumps databases instead.

Before each sync, the backup stacklet runs `pg_dump` against every database that declares itself. It packs the dump into one dated `.tar.gz`. `pg_dump` takes its own consistent view. Nothing stops and nobody gets logged out while it runs. The tarballs then go to the archive disk as an ordinary append-only source. Each run adds one tarball, and no run touches an older one.

The chat server is the first database that the backup covers, and it matters most. The media store holds your family's actual voice recordings. The database is what makes them messages. Without it, you restore a folder of anonymous audio files. They have no sender, no room and no date.

A Synapse dump is around 200 KB and contains:

| File | Why |
|---|---|
| `synapse.sql` | The whole timeline: rooms, messages, who said what when |
| `homeserver.yaml` | Config, and the secret that keeps existing logins valid |
| `*.signing.key` | The server's identity |
| `MANIFEST.json` | What this file is, what produced it, and how to put it back |

The manifest also records the exact image versions and digests that were running when the dump was taken. A dump restores only into something compatible with what wrote it. The failure is not subtle: a Paperless 3.x database does not boot under 2.x, and there is no downgrade. The digest matters more than the tag. The tag `latest` names a different image every month. Because of this, it identifies nothing in five years.

Nothing reads the manifest yet. It is recorded now because it is the one part of a dump that you cannot add afterwards.

Those config files carry live secrets, including the database password. This is deliberate. A dump without them restores a server that nobody can log into. It is also one more reason to keep the archive disk as a physical object in a safe place.

The last seven tarballs stay on the internal disk. The archive disk keeps every tarball ever made. Pruning locally is safe because the archive never deletes.

**The family memory**

The family memory is a git repository. The memory curator keeps a clone of it on this Mac and pushes to Forgejo. The backup writes a dump of the clone each night, because both copies are on the internal disk. The dump holds a git bundle of the whole history, including changes that wait for Forgejo because Forgejo was down.

A night with no new change writes no new dump, and the sync output says the memory is unchanged. Restore is manual. Unpack the newest tarball and run `git clone vault.bundle vault`. `MANIFEST.json` holds the same command, and its `refs` show what each remote had when the dump was taken. Point the clone's `origin` at Forgejo before you push, because after the clone it is the bundle file.

**Restoring the chat server**

Recover the dump and the media together. Do the database first. Media that the database does not know about is harmless. A message whose recording is missing is broken.

```bash
# 1. Take the dump off the archive disk and unpack it
sudo chflags nouchg /Volumes/<disk>/data/messages/synapse/synapse-<date>.tar.gz
cp /Volumes/<disk>/data/messages/synapse/synapse-<date>.tar.gz ~/
tar xzf ~/synapse-<date>.tar.gz -C ~/restore/

# 2. Stop the homeserver so nothing writes while you work
./stack down messages

# 3. Put the database back
docker start stack-messages-db
docker exec stack-messages-db dropdb -U synapse --if-exists synapse
docker exec stack-messages-db createdb -U synapse synapse
docker exec -i stack-messages-db psql -U synapse -d synapse < ~/restore/synapse.sql

# 4. Put the config and identity back
cp ~/restore/homeserver.yaml ~/restore/*.signing.key \
   ~/famstack-data/messages/synapse/

# 5. Put the recordings back
sudo chflags -R nouchg /Volumes/<disk>/data/messages/media/
cp -R /Volumes/<disk>/data/messages/media/* \
   ~/famstack-data/messages/synapse/media_store/local_content/

./stack up messages
```

`MANIFEST.json` inside every tarball repeats the essentials. Because of this, the restore works even years from now. You need no famstack and no documentation.

**Daily operation**

```bash
stack backup sync         # run a sync now (from any context)
stack backup status       # last run, source counts, current mount state
stack down backup         # remove the cron entry; canary, logs and archive contents stay
stack destroy backup      # also remove BACKUP_DATA_DIR; archive disk and Keychain are preserved
```

The scheduled nightly run leaves the disk mounted between runs, because cron cannot trigger an eject under the macOS sandbox. The kernel locks the files regardless. A manual `stack backup sync` from Terminal ejects the disk when it finishes. Results post to the `#famstack` Matrix room through stacker-bot.

**Recovery (no special tooling needed)**

Plug the archive disk into any Mac and browse the files in Finder. To copy locked files out:

```bash
sudo chflags -R nouchg /Volumes/<disk>/data/photos/library/<folder>/
cp -R /Volumes/<disk>/data/photos/library/<folder>/ ~/recovered/
```

A `stack backup restore` command and `on_restore` hooks for database recovery are planned but not yet shipped.

**What it protects you from**

| Threat | Covered |
|---|---|
| Ransomware encrypts your Mac | Yes (uchg + canary) |
| Accidental `rm -rf` on `~/famstack-data` | Yes (rsync never deletes from the archive) |
| You delete a photo on your phone | Yes. Immich propagates the delete to disk. The archive keeps the original. |
| Vault drive stolen from your house | Only if you opted in to APFS encryption |
| Vault drive hardware failure | No. There is a single physical copy. An offsite engine is planned. |
| Fire or flood | No. The archive is in the same building. An offsite engine is planned. |

**Limitations to know about**

Only APFS or HFS+ disks attached through USB or Thunderbolt work. The probe refuses network shares (SMB, NFS, Synology) because the kernel cannot enforce `uchg` over a network filesystem. The backup writes to one target only. Encrypted offsite backup with restic is planned, not shipped.

### Everything else

`~/famstack-data` holds every byte of user data. Even with the backup stacklet running you may want Time Machine or `restic` against this directory for full coverage (databases, AI model caches).

The agent keeps its chats in `~/famstack-data/agent/stacky/`, and its chat login in `~/famstack-data/agent/bot/`. `./stack destroy agent` removes both. Earlier releases wrote other files there, for example the folder `chat-archive/`. The agent does not read them. Back them up with the rest of the folder, or delete them.

What is **not** in `~/famstack-data` and needs separate handling:

- `stack.toml`, `users.toml`, `.stack/secrets.toml` in the repo. Small but irreplaceable. Git ignores them on purpose. Because of this, they do not survive a fresh `git clone`.
- oMLX models (in `~/.omlx/models`). Re-downloadable.

A 30-second one-liner for the config:

```bash
tar czf famstack-config-$(date +%F).tgz stack.toml users.toml .stack/
```

Stash the tarball on a USB stick or in 1Password.

---

## Updating

Container images update themselves nightly at 3am via Watchtower. You do nothing for that. Each famstack release pins every service to a version line. Watchtower brings in the bug-fix releases of that line. A new minor or major version of Immich, Paperless or Synapse arrives with a famstack update, not overnight.

The famstack code is a git checkout, and a release is a tag. Updating means moving your checkout to a newer tag.

```bash
./stack update
```

That is the whole thing from v0.4.0-rc.1 onward. It fetches the releases and shows what the jump changes. Then it moves the checkout. It sets your local edits aside for the move and puts them back.

Then it restarts the stacklets that the release changes, because a stacklet runs a release only after its containers are recreated. The plan names them before you confirm, because your family loses those services for the restart:

```
  Update  v0.4.0-rc.1 → v0.4.0-rc.2

  Restarts after the move: docs
  No snapshot first. To take one: stack update --with-snapshot
```

After the move, the update restarts exactly the stacklets that the plan names. The restart reports each one:

```
  ✓  Updated to v0.4.0-rc.2
  ────────────────────────────────────────────────────────────
  ✓  Documents is running
```

```bash
./stack update --dry-run         # show the plan, change nothing
./stack update v0.4.0-rc.2       # a specific release instead of the one offered
./stack update --yes             # skip the confirmation
./stack update --with-snapshot   # take a snapshot before each restart
./stack update --no-restart      # only move the checkout
```

Pre-releases (`v0.5.0-beta.1`) are for testing the next release. On a final release you are never offered one, because `./stack update` and `./stack doctor` look at final releases only. For example, with `v0.5.0-beta.1` tagged, an instance on `v0.4.1` is up to date. A `v0.4.2` would be offered.

To test a pre-release, name it: `./stack update v0.5.0-beta.1`. From then on you are offered the newest release of all: each beta, then the final. The final puts you back on final releases only.

Every form fetches tags first, including `--dry-run`: without it the answer
would only be as fresh as your last fetch. It opens with the version and,
once it knows, the move it is proposing:

```
  famstack 0.4.0-rc.1
  Fetching releases...

  Update  v0.4.0-rc.1 → v0.4.0-rc.2
```

A stacklet is named only if it is running and the release changed files inside it. Thus a documentation release restarts nothing. A change under `lib/` names every running stacklet, because that is the code they all share.

The restart keeps infra running, because in domain mode infra is the DNS server of your home network. The restart stops and starts the other stacklets first. Then it recreates infra's containers in place. The house has no DNS only for that recreate. A restart with `--with-snapshot` stops infra with the other stacklets. Its snapshot needs infra stopped.

The restart downloads and builds the images of all its stacklets before it stops any of them. A build fails when a registry is down, for example. Then the restart stops nothing. It shows the build error and exits with 1. The old containers keep running. When infra starts together with other stacklets, it starts first.

The stack takes a [snapshot](#snapshots-and-rollback) only when you ask for one. With `--with-snapshot`, the restart takes
a snapshot of each stacklet before it starts on the new release. If the release then breaks a page, `./stack rollback`
goes back to it.

To apply the release later, add `--no-restart`. The update then only moves the checkout and names the restart.
To apply it, run one of these commands:

```bash
./stack restart
./stack restart --with-snapshot
```

`./stack up <id>` also starts a running stacklet on the checkout's release, without a snapshot.

> ⚠️ **To take a snapshot, keep the stacklets running until the restart.** A stacklet that is stopped at the restart
> gets no snapshot. `./stack up <id>` starts it on the new release, and a rollback cannot take it back. To update a
> stopped stacklet, take a snapshot first, before `./stack update`:
>
> ```bash
> ./stack snapshot create docs
> ```
>
> The stacklet stays stopped after the snapshot.

After `--no-restart`, run `./stack restart` before you start other stacklets. Until then, `./stack up <id>` does not recreate core. The reason is that core's new containers can need a port that an old container still holds. It prints this line instead:

```
  ⚠  The update is not applied yet. Run: ./stack restart
```

### Updating by hand

`stack update` ships in v0.4.0-rc.1. To move *to* that release or between older ones, type the same steps by hand:

Take a snapshot of each stacklet first, because the steps below take none. A stacklet that you stop before the update
gets none either:

```bash
./stack snapshot create docs photos
```

Then move the checkout:

```bash
cd ~/famstack
git fetch --tags
git tag | tail -5              # what is available
git checkout v0.4.0-rc.1       # the one you want
./stack doctor
```

Then restart what the release touched. This prints the list:

```bash
git diff --name-only v0.3.0-beta.3 v0.4.0-rc.1 -- stacklets/ | cut -d/ -f2 | sort -u
```

Restart any of those you run. If the same command against `lib/` prints anything, the framework itself changed and everything wants a restart:

```bash
./stack down all --yes && ./stack up
```

Nothing in the update touches your instance. `stack.toml`, `users.toml`, `.stack/`, `~/famstack-data/` and `~/famstack-extensions/` are all outside git's reach. Your config, secrets, data and your own stacklets come through a tag switch untouched.

### If you have edited files in the checkout

`stack update` handles this for you. It lists the files that it sets aside. It warns in advance when the release also changes one of them. After the move it puts them back.

If they collide, it winds the whole update back. You are on the release that you started from, with your edits where they were. Nothing is left in the stash. Then it tells you how to go ahead deliberately:

```
  ⚠  Your edits collide with v0.4.0-rc.2. Nothing changed.
      Back on v0.4.0-rc.1 with your edits where they were.
      The collision is in:
      • stacklets/docs/docker-compose.yml
      To take the release anyway, deal with that file first:
      git checkout -- <file>   drop your version for the release's
      git stash                keep it, then pop and merge by hand
      then run ./stack update again.
```

A half-applied update is worse than no update. A compose file with conflict markers in it does not parse. The services that you restart next then fail for a reason that has nothing to do with the release. What follows is the same work done by hand, for an older release.

git refuses to move while one of your edits is in the way:

```
error: Your local changes to the following files would be overwritten by checkout:
	stacklets/docs/docker-compose.yml
Please commit your changes or stash them before you switch branches.
Aborting
```

Set them aside, switch, put them back:

```bash
git stash
git checkout v0.3.0-beta.3
git stash pop
```

If the release did not touch the same file, `git stash pop` re-applies your edit and you are done.

If the release changed the same lines, git reports a conflict and **keeps your stash**. Nothing is lost:

```
CONFLICT (content): Merge conflict in stacklets/docs/docker-compose.yml
The stash entry is kept in case you need it again.
```

From there, look at what your edit was, then keep it or drop it:

```bash
git stash show -p                    # your change

# keep it: edit the file to merge both sides, then
git add stacklets/docs/docker-compose.yml && git stash drop

# or take the release's version and give up your edit
git checkout HEAD -- stacklets/docs/docker-compose.yml && git stash drop
```

Editing a shipped stacklet means doing this on every update. There is no override mechanism: a stacklet in `~/famstack-extensions/` can add to what famstack ships, not replace it. If your change is one other families would want, an issue or a pull request costs you less in the long run.

### Knowing where you are

```bash
git describe --tags        # v0.3.0-beta.3, or a tag plus commits past it
```

Checking out a tag leaves you in "detached HEAD". That is normal and nothing to repair, but it does mean `git pull` no longer works:

```
$ git pull
You are not currently on a branch.
Please specify which branch you want to merge with.
```

Do not take git's suggestion to run `git pull origin main`. It succeeds, and it quietly moves you off releases onto unreleased development code while `./stack version` carries on reporting the last release number. Use `git fetch --tags` and `git checkout <tag>`.

If you cloned and never checked out a tag, you are on `main`. That branch is development. `git pull` there gives you unreleased work rather than the next release.

`./stack update` moves you onto the newest release and says so before it does. Your branch stays where it is, and `git switch main` goes back to it. A `main` that you pulled recently already contains the newest release. Then the update tells you that and does not move you backwards.

**On a fork**, `origin` is your copy and has none of the project's releases in it. `./stack update` fetches tags from every remote. Add the project as one:

```bash
git remote add upstream https://github.com/famstack-dev/famstack.git
./stack update
```

Without it there is nothing to update to, and the command says which remotes it looked at.

Pre-1.0 caveat: occasionally a release changes a config schema or env var. Release notes say so. Read them before updating.

### Upgrading from 0.5 to 0.6

Release 0.6 changes how Stacky answers, and it replaces the family wiki with the memory pages. The update deletes no documents, notes, lists or chats. Stacky remembers its earlier chats only if it ran on the `familiar` extension.

#### What changes in 0.6?

| Part | In 0.5 | In 0.6 |
|---|---|---|
| Stacky's engine | nanobot, or the `familiar` extension | familiar, which is part of the `agent` stacklet. You install nothing. |
| Stacky's chats from nanobot | In `~/famstack-data/agent/` | The files stay there, but Stacky does not read them. |
| Stacky's chats from the `familiar` extension | In `~/famstack-data/familiar/stacky/` | The first start of the agent copies them, and Stacky knows them. |
| Reminders that Stacky set | In the scheduler | They stay and run at their times. |
| Family wiki | On port 42070 | Gone. The old address opens the [memory pages](#what-is-memory). |
| Commands in the Server Room | Without an admin, everyone in the room could start and stop stacklets | They need an [admin](#which-commands-does-the-server-room-run). `down` and `restart` of `all` or `core` run only on the Mac. |
| Texts that people wrote on wiki pages | In the wiki's files | The first start of `memory` saves them as notes. |
| New accounts in Forgejo (`code`) | Any device at home could sign up | Only [an admin adds an account](#how-does-a-person-get-an-account). Existing accounts stay. |
| New accounts in ChatAI (`chatai`) | An admin could open signup to every device at home | Each start closes signup, and [an admin adds an account](#how-does-a-person-get-a-chatai-account). Existing accounts stay. |
| Webhooks in Forgejo | To each container of the stack (`stack-*`) | Only to the memory curator. Forgejo keeps your other webhooks but does not deliver them. |

These settings and commands have no function in 0.6. Do not remove the settings before the update, because a rollback does not restore `stack.toml`.

| Setting or command | What to do |
|---|---|
| `[agent] runtime` in `stack.toml` | Remove the line when you are sure that you stay on 0.6. `./stack doctor` names it. |
| `[memory] wiki_auto_rebuild` in `stack.toml` | Remove the line when you are sure that you stay on 0.6. `./stack doctor` names it. |
| `./stack memory wiki` and `./stack memory sync` | Remove them from your scripts and [scheduled commands](#scheduled-commands). The memory pages always show the current cards. |

#### How do I upgrade?

1. Start the stacklets that you use. A stopped stacklet gets no snapshot.
2. Run the update with a [snapshot](#snapshots-and-rollback):

   ```bash
   ./stack update --with-snapshot
   ```

   The update restarts every running stacklet, because 0.6 changes the code that they share.
3. Look for old settings and extensions:

   ```bash
   ./stack doctor
   ```

4. Send Stacky a message in the chat, and open the memory pages.
5. Keep the old settings and folders until you are sure that you stay on 0.6. Then remove what `./stack doctor` names.

#### What if I wrote an extension?

Look in the extension's `docker-compose.yml` for `env_file: .env`. Replace it with `env_file: ${STACK_ENV_FILE}`. Do this before the update restarts the extension, because 0.6 writes the settings outside of the extension's folder. Otherwise the extension does not start, and the error names this line. For a rollback, write the old line again, because 0.5 does not know `STACK_ENV_FILE`.

#### What if 0.6 does not work for me?

Run `./stack rollback`. See [How to go back to the snapshot before an update](#how-to-go-back-to-the-snapshot-before-an-update).

#### What if Stacky ran on nanobot?

nanobot is the default in 0.5. This section is for you if `stack.toml` has no `[agent] runtime` line. It is also for you if the line says `"nanobot"`.

Stacky starts with no memory of its earlier chats, because nanobot kept them in a different format. The messages stay in the chat rooms. Stacky still finds the notes, documents and lists of the family, because they are in the memory.

Stacky no longer reads `~/famstack-data/agent/workspace/`. If you changed Stacky's personality in `SOUL.md` there, the change has no effect in 0.6.

The update deletes none of nanobot's files. In `~/famstack-data/agent/`, 0.6 uses `stacky/`, `bot/` and `transcripts/`. Do not delete these three folders.

#### What if Stacky ran on the `familiar` extension?

This section is for you if `stack.toml` has the line `runtime = "familiar"` under `[agent]`.

- **The chats:** the first start of the agent copies them to `~/famstack-data/agent/stacky/`. It says how many files it copied. The old folder stays as it is. If the new folder already has files, the start copies nothing and says so. [Extensions that famstack replaces](#extensions-that-famstack-replaces) says how to use the earlier chats then.
- **The extension:** 0.6 does not use it. `./stack list` and `./stack doctor` name its folder. famstack does not delete the folder, because it is source code. If you changed the code, keep a copy.

> ⚠️ **Keep the extension's folder and the `runtime` line until you are sure that you stay on 0.6.** After a rollback, 0.5 needs both to run Stacky on `familiar`. A rollback does not restore `stack.toml` or the extension's folder.

#### Can I delete the files of the wiki?

Yes, if the first start of `memory` on 0.6 could read every page. [What happened to the family wiki?](#what-happened-to-the-family-wiki) names the folders and the repository. It also names the folders that you must keep.

Keep the files if that start shows this line. The text of the page is then only in the wiki's files:

```
Memory: cannot read the wiki page <page>; its text is not saved
```

### Paperless-ngx 3.x (docs stacklet)

This release moves the `docs` stacklet from Paperless-ngx 2.20.15 to 3.0.4.

**Back up `~/famstack-data/docs/` before you restart the stacklet.** Paperless migrates its database the first time 3.x starts, and 2.x refuses to boot on a migrated database. There is no downgrade. If the upgrade goes wrong, restoring that backup is the only way back.

```bash
./stack down docs
tar -czf ~/docs-pre-3x-backup.tar.gz -C ~/famstack-data docs
git fetch --tags && git checkout v0.3.0-beta.3
./stack up docs
```

A `stack backup sync` also dumps the Paperless database. Run it before you restart the stacklet, because a dump taken under 3.x does not load into 2.x.

**If Watchtower already moved you to 3.x.** Older famstack releases tracked the `:latest` Paperless tag, and Watchtower's nightly pull rolled some instances from 2.x straight to 3.0 without asking. If that happened to you, your database is already migrated and pinning the image back to 2.20.15 will not start. You need a backup taken before the 3.x boot.

Without one, staying on 3.x is the only option, and this release supports it. Paperless is now pinned to an exact tag. Watchtower can still deliver 3.0.x patches. It can no longer jump a major version on its own.

**One behaviour change worth knowing.** 3.0 stopped rejecting a re-uploaded identical file by default and would have filed a second copy instead. famstack sets `PAPERLESS_CONSUMER_DELETE_DUPLICATES` to keep the old behaviour. When you send the same receipt twice, the archivist replies "already filed". The reply links to the document that you sent the first time.

---

## Snapshots and rollback

### What is a snapshot?

A **snapshot** is a copy of the state of one or more stacklets on the Mac, taken before a change. It holds each
stacklet's data folder, the stack's configuration (`stack.toml`, `users.toml`, `.stack/`) and a record of the release
and the images that ran. It is the way back after an update that broke a page.

A snapshot is not a backup. It does not survive the loss of the Mac, because it stays on the same disk as the data.
For backups, see [Backups](#backups).

### Where are snapshots kept?

The snapshots are in `~/famstack-data/.snapshots/`. Each snapshot is one folder, named for its time in UTC:

```
~/famstack-data/.snapshots/
├── 2026-11-24T2114Z/        a snapshot
│   ├── MANIFEST.json        the release, the commit and the images that ran
│   ├── stack/               stack.toml, users.toml, .stack/
│   └── docs/                the data folder of docs, without its large files
└── replaced/
    └── 2026-11-25T2203Z/    the state that a rollback replaced
```

The stack takes a snapshot while the stacklets are stopped, because a database that writes during the copy gives a
broken copy. On APFS each file is a clone. A clone takes no space until the live file changes. On other file systems
the stack copies the files, and refuses when the disk has too little free space.

The take adds seconds to minutes to the time that the stacklet is down. The time grows with the number of files. On a
disk without APFS the take is a copy of each file, and the stacklet stays down while the copy runs.

A snapshot does not hold the large files that a stacklet declares for the backup: the photo library and the document
originals. A rollback does not replace them.

Time Machine skips `.snapshots/`, because the folder holds clones of data that Time Machine already backs up.

### When does the stack take a snapshot?

The stack takes a snapshot only when you ask for one. Nothing takes one on its own. You ask in two ways:

- **At the restart that applies a release.** `./stack update --with-snapshot` and `./stack restart --with-snapshot`
  take a snapshot of each stacklet that starts on the new release. The restart stops the stacklets anyway, and the
  take adds its time to that stop. The newest 3 snapshots stay. The restart removes older ones.
- **Before a change of your own.** To take a snapshot now, run:

```bash
./stack snapshot create docs
```

The stack stops `docs`, takes the snapshot and starts `docs` again. A stacklet that was stopped stays stopped.

The stack takes no snapshot in these cases:

- **An update or a restart without `--with-snapshot`.**
- **A stacklet that is stopped at the restart.** See [Updating](#updating).
- **The nightly image updates of Watchtower.** Watchtower changes the images of the services, not the release of the
  stack. A rollback goes back to the images of the snapshot, but no snapshot holds the state from before a nightly
  image update.

When the snapshot of a restart fails, the stacklet does not start on the new release. `./stack up` refuses it. To take
the snapshot again, run `./stack restart <id> --with-snapshot`. To start without a snapshot, run `./stack restart <id>`.

### When does `./stack up` refuse a stacklet?

`./stack up <id>` refuses a start that loses the way back to a snapshot. It changes nothing and names the command to
run:

| The stacklet | What to run |
|---|---|
| Its snapshot failed at the last restart | `./stack restart <id> --with-snapshot`, or `./stack restart <id>` without a snapshot |
| A rollback of it stopped halfway | `./stack rollback` |

For a stacklet whose snapshot failed, the answer looks like this:

```
  ✗  docs waits for its snapshot, which failed at the last restart. Take it with: stack restart docs --with-snapshot. Or start without one: stack restart docs
```

A running stacklet on another release than the checkout is not refused. `./stack up <id>` starts it on the checkout's
release, without a snapshot.

`./stack snapshot create <id>` refuses both cases with the same text. Their state is not whole, and the next
rollback would go to the newest snapshot.

### How to see the snapshots

To list the snapshots, run:

```bash
./stack snapshot list
```

The list shows the snapshots, newest first, with their time, stacklets and release. Then it shows the states that a
rollback replaced, and the folders that a stop halfway left:

```
  2026-11-25T2114Z  2026-11-25 22:14  docs, photos  0.4.0-rc.1

  Replaced by a rollback:
  replaced/2026-11-25T2203Z  docs, photos  from 2026-11-25T2114Z

  Not whole (a stop halfway left them):
  .taking-2026-11-25T0100Z
  stack snapshot remove <name> deletes one.
```

A folder that is **not whole** is a snapshot or a remove that a power loss or a crash stopped halfway. Its name starts
with `.taking-` for a snapshot and with `.removing-` for a remove. A rollback never goes to it.

### How to go back to the snapshot before an update

To go back to the newest snapshot, run:

```bash
./stack rollback
```

The stack shows what it replaces and waits for your confirmation:

```
  Roll back to 0.4.0-rc.1, the snapshot 2026-11-25T2114Z (2026-11-25 22:14)
  Replaces docs, photos. Their changes since then move to .snapshots/replaced/,
  and the stacklets lose them.
  ? Roll back? [y/N]
```

While the stack waits for your answer, it holds the stacklets of the snapshot. Another command for them refuses
until you answer. A remove of a snapshot refuses too, because the rollback can restore it.

The rollback does these steps:

1. It stops the stacklets of the snapshot.
2. It moves the current state of each stacklet to `.snapshots/replaced/<time>/`.
3. It clones the snapshot's state back into the data folders.
4. It checks out the commit of the snapshot's release.
5. It starts the stacklets on the images that they ran before the update.

The checkout comes after the restore. Until each state is back, the code of the current release stays on disk. Thus
`./stack rollback` is there to finish a rollback that stopped.

To go back to an older snapshot, name it: `./stack rollback 2026-11-01T0900Z`. To skip the question in a script, add
`--yes`.

The rollback does not restore the configuration. A password, a paired phone or a person added since the snapshot
stays.
The snapshot keeps a copy of the configuration in `~/famstack-data/.snapshots/<snapshot>/stack/`. To use an old
setting again, copy it from there by hand.

A host stacklet, such as `ai`, gets its data folder back. Its Homebrew packages and its LaunchAgents stay as they are,
because they are outside the data folder.

After a rollback, the checkout is on the old release. Thus `./stack update` offers the release that you left again.
Do not take it until a newer release fixes the fault.

Files that came in after the snapshot, such as a new scan, stay too. The restored database does not know them. The
plan and the end of the rollback name the data folder and each file by its path under it, newest first. They name the
first 20 and then how many more. `--json` gives every path in `newer_files`, and the folder in `data_folder`.

A rollback does not restore a file in an archive folder that was renamed or deleted after the snapshot. An archive
folder is a folder of large files that the snapshot leaves out, for example `paperless/media` of `docs`. Paperless
renames the file of a document when you change its title or its correspondent. After the rollback, the restored
database names the old file name. The download of that document then fails. The plan does not name such a file,
because the rename does not change its time.

To find the documents with a missing file, run:

```bash
docker exec stack-docs-paperless document_sanity_checker
```

It lists each document whose original file is missing. The renamed file is in
`~/famstack-data/docs/paperless/media/`, under its new name. A deleted document comes back without its file.

The rollback refuses before it stops anything in these cases:

| Case | What to do |
|---|---|
| The checkout has local edits | Commit or stash them, then run `./stack rollback` again. |
| The Mac no longer holds an image of the snapshot | The message names the image. Pull it, or go back to another snapshot. |
| The snapshot's manifest cannot be read | Name another snapshot: `./stack rollback <name>`. |
| The snapshot was removed after the plan | Run `./stack snapshot list`, then roll back to another snapshot. |

### What if a rollback stopped halfway?

**Run `./stack rollback` again.** The rollback writes each step that it did into `ROLLBACK.json` in its replaced
folder. The next run finishes from there, and never moves a state aside twice.

What you find depends on where the rollback stopped:

| Where it stopped | What is on disk | What to do |
|---|---|---|
| Before the checkout | The current release's code. A state may be half restored. | Run `./stack rollback`. |
| At the checkout, because git refused it | The current release's code. Each state is back. | Fix the cause that the message names, for example a git lock. Then run `./stack rollback`. |
| Inside the checkout, for example at a power loss | Git names the current release, but it wrote the files of the snapshot's release. It left the lock `.git/HEAD.lock`. Each state is back. | See [After a stop inside the checkout](#after-a-stop-inside-the-checkout). |
| After the checkout | The code of the snapshot's release. Each state is back. | Run `./stack rollback`, if that release has it. If it does not have it, run `./stack up <id>` for each stacklet. |
| After the start began (the record says "starting"), and then the checkout moved to another release (for example with `./stack update`) | The code of the other release. Each state is back. | Go back to the snapshot's release with the command that the message names, for example `./stack update v0.4.0-rc.1`. Then run `./stack rollback`. |

Until `./stack rollback` ends the run, `./stack up` refuses its stacklets. This is true for each release that has
`./stack rollback`. The message tells what is true of the state. Before its restore ends, the state may be half
restored. After it, the state is whole, and only the checkout and the start wait. The new release's code must not
start on the old state.

After the start began (the record says "starting"), `./stack rollback` and `./stack up` also refuse the stacklets
while the checkout is on another commit than the snapshot's. They name the snapshot's release and the command that
goes back to it. Another release can migrate the restored state, and that migration cannot be undone. No snapshot
holds the restored state. When the snapshot is gone, the message names the way out: on the snapshot's release,
rename the record and start the stacklets.

A release without `./stack rollback` does not know the record, and its `./stack up` starts the stacklets. The start is
safe, because each state is whole before the checkout moves. The record stays open until a release with `./stack
rollback` runs it once. Until then, the stack keeps its snapshot and its replaced state.

When the snapshot's release has no `./stack rollback`, no release can end the record. On such a release,
`./stack help` lists no `rollback`. On that release, rename `ROLLBACK.json` to `ROLLBACK.json.ended` in
`~/famstack-data/.snapshots/replaced/<time>/`. Then run `./stack up` for each stacklet.

#### After a stop inside the checkout

Some or all files on disk are of the snapshot's release. Thus `./stack` runs a mix of two releases, or the code of
the snapshot's release:

- When that code has `./stack rollback`, the command refuses with "local edits". The edits are the files that git
  wrote before it stopped. The rollback refused your own edits before it began.
- When that code does not have `./stack rollback`, the command is unknown or fails.

In both cases, do these steps:

1. Run `rm -f .git/HEAD.lock .git/index.lock`. It removes the locks that git left, and does nothing for a lock that
   is not there.
2. Run `git checkout --force HEAD`. It puts back the files of the release that `HEAD` names.
3. Run `./stack rollback`. It finishes the rollback.

`git checkout --force` deletes no edit of yours, because the rollback refused local edits before it began.

Git can stop before it records the files of the snapshot's release. Then these files stay on disk after step 2, and
git does not track them. Step 3 removes each of these files, because the checkout writes the same file again. It
keeps each other file that git does not track, for example a note of yours. It never removes an ignored file, such as
`.env`.

Step 3 keeps a file that is not exactly the same as the file of the snapshot's release. An example is a file that a
power loss cut in the middle. Git then refuses the checkout and names the file. Remove that file and run step 3
again.

### How to remove a snapshot or a replaced state

A clone takes space as soon as the live data changes. Only you know when a snapshot or a replaced state is no longer
needed. To remove one, run `./stack snapshot remove` with its name from the list:

```bash
./stack snapshot remove 2026-11-24T2114Z
./stack snapshot remove replaced/2026-11-25T2203Z
./stack snapshot remove .taking-2026-11-25T0100Z
```

The stack shows what it deletes and waits for your confirmation:

```
  Remove the snapshot 2026-11-24T2114Z: 0.4.0-rc.1, docs, photos, 1.2 MB
  ? Remove it? [y/N]
```

For a replaced state, the stack also says that it is the only copy of the state from before the rollback.

While the stack waits for your answer, it holds the stacklets of the snapshot. Another command for them refuses
until you answer. A rollback refuses too, because it can need the snapshot that you remove.

The size is the sum of the file sizes. On APFS the space that comes free can be less, because a clone shares its
blocks with the live file until one of them changes. To skip the question in a script, add `--yes`.

The remove refuses in these cases, and deletes nothing:

| Case | Why |
|---|---|
| The name is not in the list (`..`, a path, a stacklet's folder) | The remove deletes only in `.snapshots/`. |
| A rollback that has not ended needs the snapshot or the replaced state | Finish the rollback first: `./stack rollback`. |
| A snapshot or a replaced state, while a rollback runs or waits at its question | The rollback can restore it. Try again when the rollback ended. |
| A folder that is not whole, while a command of the stack runs | A snapshot can be writing it. Try again when the command ended. |

A snapshot whose manifest cannot be read can be removed, because you named it.

---

## Uninstall

```bash
./stack uninstall
```

Stops every stacklet and removes its containers, then removes `stack.toml`, `users.toml` and the runtime state in `.stack/`. Asks for confirmation first. There is no undo. It also removes the `famstack` command the installer put on your PATH, and nothing else of that name.

Then it asks about the data folder (`~/famstack-data`). Type `delete` to delete the data and its secrets in `.stack/secrets.toml`. Any other answer, or Ctrl+C, keeps every file and the secrets. The secrets hold the passwords of the databases in the data folder, so that a new install can open the kept data. `--not <stacklet>` keeps that stacklet's state, secrets and data in both cases.

The uninstall asks about the data only when `stack.toml` names the data folder (`[core] data_dir`) and the folder exists. In these cases it does not ask, deletes no data and keeps `.stack/secrets.toml`:

- There is no `stack.toml`, for example in a second `./stack uninstall` after a kept data folder.
- `stack.toml` does not parse, or it names no `data_dir`.
- The data folder does not exist, for example because its disk is not mounted or the folder was moved.

The uninstall then shows where the secrets are, and the missing data folder. The secrets go without the question only when nothing was set up. To delete the data and its secrets later, do these steps:

1. Mount the disk or move the folder back, if necessary.
2. Run `./stack install` with the same data folder.
3. Run `./stack uninstall` and type `delete`.

`./stack destroy <stacklet>` of a stacklet that is not set up deletes its data folder too. When the folder holds files, it shows the folder and asks first. The files can be data that an uninstall kept. `--yes` skips the question.

For a single stacklet:

```bash
./stack destroy photos
```

`./stack destroy ai` removes famstack's oMLX service and its folder, `~/famstack-data/ai/omlx`. The Homebrew program stays, because something other than famstack can use it. To remove it, run:

```bash
brew uninstall omlx
```

Whisper.cpp is built inside `~/famstack-data/ai/`. Because of this, `./stack destroy ai` removes it. The launchd plist is unloaded too.

---

## Troubleshooting

### "Docker is not running"

Open OrbStack from Applications or the menu bar. Wait for the icon to turn green. Re-run `./stack`.

If both Docker Desktop and OrbStack are installed, the installer prefers OrbStack and warns if it had to fall back. To switch fully, quit Docker Desktop and uncheck "start at login" in its preferences.

### "Port 42030 already in use"

Find the offender:

```bash
lsof -nP -iTCP:42030 -sTCP:LISTEN
```

Stop it, or change the port mapping in `stacklets/<name>/docker-compose.yml`.

### Element shows "this browser is not supported"

The browser is fine. The address is the problem. Element needs HTTPS or `localhost`. In port mode the Mac's LAN address is plain HTTP. "Continue anyway" then leads to a page that never finishes loading.

- On the Mac that runs famstack: open `http://localhost:42030`.
- On any other computer: use the Element desktop app, see [Element (other computers)](#element-other-computers).
- For Element in the browser everywhere: domain mode with HTTPS (`dns_provider`).

### Phones cannot reach the server

In port mode, make sure the Mac and phone are on the same network. Find the LAN IP:

```bash
ipconfig getifaddr en0     # Wi-Fi
ipconfig getifaddr en1     # Ethernet
```

Use `http://<that-ip>:42031` for Element X, `http://<that-ip>:42010` for Immich.

If the IP keeps moving, set a DHCP reservation on the router (see [Before you start](#before-you-start-stable-iplan-address)).

### AI install fails on whisper.cpp build

Almost always missing Xcode Command Line Tools. Run:

```bash
xcode-select --install
```

Then `./stack up ai` again. The installer is idempotent.

### "Homebrew not found" but I have it installed

Your shell `$PATH` does not include Homebrew. On Apple Silicon, Homebrew lives at `/opt/homebrew/bin/brew`. Add to `~/.zshrc`:

```bash
eval "$(/opt/homebrew/bin/brew shellenv)"
```

Open a new terminal.

### LLM is slow or runs out of memory

Edit `[ai] default` in `stack.toml` to a smaller model (alternatives are listed as commented lines), then:

```bash
./stack ai prepare
```

If 32 GB still swaps, close Slack, Chrome and anything else with 50 tabs. Local AI is a rude housemate.

### Out of disk space

```bash
./stack host
```

Shows free space. If the photo library filled the disk, move `data_dir` to an external SSD. Edit `stack.toml`, stop photos, move the directory and restart.

### Want to start fresh

```bash
./stack uninstall
```

Removes everything. Only use this if you really mean it.

### Email: can't connect, or mail isn't filed

Run the diagnostic first. It logs in and lists the real folders:

```bash
./stack core mail
```

- **"connection failed" / "authentication failed".** Use an **app password**, not your login password, with IMAP enabled at the provider. Check `imap_host` and `imap_port` (993 for SSL). The `credential:` line reads `(EMPTY …)` when the secret-store key does not match the account name. The key must be `mail__<NAME>_IMAP_PASSWORD` in `.stack/secrets.toml`, with the account name in uppercase.
- **Mail shows in the room but never gets filed.** The **archivist must be a member of that room**. Invite `@archivist-bot` by typing the handle into Element's invite box (bot accounts don't show in directory search).
- **Edited `stack.toml` but nothing changed.** `stack core mail` and the bot read the *rendered* config, which only refreshes on `./stack restart core`. Restart after any `[mail]` change.
- **Wrong or empty folder.** IMAP folder names differ from the webmail labels (Gmail's `[Gmail]/All Mail`, a localized `Gesendet`). `stack core mail` lists the exact names to copy into `folder`.
- **A whole inbox of old mail flooded in.** Set a `since` date floor and start narrow (last week), then widen it. With `since` unset, the first poll takes the whole folder.
- **New mail stops arriving.** Run `./stack logs core`. A line with `trying again at the next poll` means that the bot waits at one mail.
  - `[mail]` at the start of the text: the mail server does not hand over the mail. Move the mail to another folder to let the bot go on.
  - `[mail-bot] the room did not take a mail`: the chat refuses the message. Check that `./stack status` shows messages as healthy, and that `@mail-bot` is still in the room.
- **Wanted mail is missing.** `filter_noise` is on by default and drops newsletters and automated mail. To keep everything, set `filter_noise = false`.
- **Threads render oddly on mobile.** Element X needs **beta features** enabled (Settings, then Labs) for threads.

### TCP connections stuck in TIME_WAIT (macOS)

After ~50 days of uptime, new TCP connections start failing or the server feels sluggish despite low CPU. `netstat` shows thousands of TIME_WAIT connections that never expire:

```bash
netstat -an | grep TIME_WAIT | wc -l
```

If this returns thousands (10k or more), you have hit a [known XNU kernel bug](https://photon.codes/blog/we-found-a-ticking-time-bomb-in-macos-tcp-networking). A 32-bit unsigned integer overflow in `tcp_now` freezes the internal TCP timestamp clock. This happens after 49 days 17 hours 2 minutes 47 seconds of continuous uptime. Once the clock is frozen, TIME_WAIT connections never expire.

**Diagnose:**

```bash
# Check uptime — the bug triggers after ~49.7 days
uptime

# Confirm TIME_WAIT pile-up
netstat -an | grep TIME_WAIT | wc -l

# Check boot time precisely
sysctl kern.boottime
```

**Fix:** Reboot the Mac. No sysctl, no network restart and no OrbStack restart clears the problem. Only a full system reboot resets the kernel counter.

**Prevent:** Reboot the server once a month. A simple cron job as a reminder:

```bash
# Weekly uptime check — warns at 40 days so you can plan a reboot
(crontab -l 2>/dev/null; echo '0 9 * * 1 uptime_days=$(($(( $(date +\%s) - $(sysctl -n kern.boottime | grep -o "sec = [0-9]*" | grep -o "[0-9]*") )) / 86400)); [ $uptime_days -ge 40 ] && osascript -e "display notification \"Uptime: ${uptime_days} days — reboot soon (XNU TCP bug at 49d)\" with title \"famstack\""') | crontab -
```

After reboot, all containers come back automatically (OrbStack starts at login and restarts containers with `restart: unless-stopped`).

### Something else

```bash
./stack logs <stacklet>
./stack errors
```

Open an issue with that output, or paste it into [Discord](https://discord.gg/hfutdmmfBe). Better with `./stack status` attached.

---

## Community

famstack is a small project run by a small group of people who care about it. The faster the community grows, the faster the project gets better. Stop by, say hi, bring your weird homelab questions:

- **[Discord](https://discord.gg/hfutdmmfBe)**: where the day-to-day conversation happens. Install help, "is this normal?" questions, what other families are doing with their stacks.
- **[GitHub](https://github.com/famstack-dev/famstack)**: bug reports, feature requests, pull requests. A star is the single biggest signal we have to know whether to keep going.
- **[Bluesky](https://bsky.app/profile/famstack.dev)** and **[X](https://x.com/arthwaredev)**: release notes, benchmarks, occasional opinion.

If famstack saved you from another year of copying photos off your phone with a cable, tell one other family about it. That is how this kind of project survives.

---

## More docs

- [User Guide](user-guide.md): what your family does in chat. Send them this one.
- [Stack Reference](stack-reference.md): how stacklets are wired together, lifecycle, hooks, secrets.
- [Creating Stacklets](creating-stacklets.md): build your own stacklet.
- [Documentation index](README.md)
