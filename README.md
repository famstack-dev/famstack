<p align="center">
  <a href="https://famstack.dev/famstack/">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="docs/assets/famstack-wordmark-dark.svg">
      <source media="(prefers-color-scheme: light)" srcset="docs/assets/famstack-wordmark-light.svg">
      <img src="docs/assets/famstack-wordmark-light.svg" alt="famstack" width="320">
    </picture>
  </a>
</p>

<p align="center">
  <strong>Self-hosted family server for Apple Silicon.</strong><br>
  Your family's documents, photos, diary, notes and local AI on a Mac at home.
</p>

<p align="center">
  <a href="https://famstack.dev/famstack/">Website</a> ·
  <a href="docs/start/getting-started.md">Install Guide</a> ·
  <a href="docs/user-guide.md">User Guide</a> ·
  <a href="docs/README.md">Docs</a> ·
  <a href="https://discord.gg/hfutdmmfBe">Discord</a> ·
  <a href="https://bsky.app/profile/famstack.dev">Bluesky</a> ·
  <a href="https://www.youtube.com/@famstacker">YouTube</a>
</p>

<p align="center">
  <a href="https://github.com/famstack-dev/famstack/releases"><img src="https://img.shields.io/github/v/tag/famstack-dev/famstack?style=flat-square&label=release&color=F07D45" alt="Latest Release"></a>
  <img src="https://img.shields.io/badge/platform-macOS_Apple_Silicon-161F24?style=flat-square&logo=apple" alt="macOS Apple Silicon">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-AGPLv3-3D8FA0?style=flat-square" alt="AGPLv3 License"></a>
</p>

---

**Conserve your family's memories, documents and photos on your own Mac.**

Ours is already a treasure of our kids' short stories, voice memos and everyday moments we conserve for our future selves and our kids to read. Send a voice message to the Memories room and famstack turns it into a family diary you can read and listen to for years. Drop a letter in the family chat, ask about it months later, and get the answer with its source, while every phone backs up its photos. Everything is stored as plain Markdown cards you can open in Obsidian. Local by default, no cloud account needed. Open source.

*famstack gets more valuable the more you use it.*

<p align="center">
  <video src="https://github.com/user-attachments/assets/8137328d-7672-4077-93ff-e9fe65867a3c" controls muted width="740"></video>
  <br><em>famstack in one minute. The full overview (2:48) is in the <a href="https://famstack.dev/blog/famstack-0-5/">0.5 announcement</a>.</em>
</p>

<p align="center">
  <img src="docs/start/images/07-ready.png" width="740" alt="The famstack browser setup wizard showing all steps complete for the Simpsons family, with Local AI, Documents, Memory, Chat and Photos running.">
  <br><em>One setup on your Mac: Local AI, Documents, Memory, Chat and Photos running together</em>
</p>

*"I built this because our photos, our voices, our documents: That's our life. It belongs on our hardware, not in someone else's cloud."*

*"I am absolutely crazy excited about the idea of just uploading documents and then being able to ask the AI later questions about it if I need information."* (an early adopter on Discord)

The reference implementation runs on a Mac Studio M1 in our living room at Lake Constance, Germany. Where is yours going to run?

> [!NOTE]
> [**v0.5.0**](https://github.com/famstack-dev/famstack/releases/tag/v0.5.0) is the current release ([all releases](https://github.com/famstack-dev/famstack/releases)).
>
> famstack runs in other homes now, and just landed its first outside pull requests. If it breaks on your Mac, tell me: [open an issue](https://github.com/famstack-dev/famstack/issues), start a [discussion](https://github.com/famstack-dev/famstack/discussions) or join our [Discord](https://discord.gg/hfutdmmfBe). If it works, a star or a post helps keep a side project like this alive.

<details>
<summary><strong>What is new in 0.5</strong> (cards &amp; memory pages, QR pairing, reminders, grouped notes, rollback)</summary>

- **Cards and memory pages:** every document, note, bookmark, list and diary entry has its own card and permanent page. "My memory" on a paired phone shows your open lists, topics, documents and recent changes.
- **Family diary on memory pages:** read voice memos and photos month by month, with an overnight "The month in short" summary. Reply to any card in chat to correct it.
- **QR device pairing &amp; privacy:** pair a phone or browser once from the Mac. Each person sees only what they may read, on the pages and in Stacky's answers.
- **Compound notes in topic rooms:** turn on `!config entries grouped` to file text, photos and links together as one blog-like entry for a trip, renovation or project.
- **Reminders:** ask Stacky to remind you or someone else at a time; your phone rings and the Mac says it aloud.
- **Browser setup &amp; rollback:** `./stack` opens a setup page in your browser, and `./stack update --with-snapshot` / `./stack rollback` makes updates undoable. Nightly backups now include the Immich and Paperless databases too.

</details>

---

## How It Works

Your family never touches a terminal, Docker, or a server panel. **The main interface is a mobile chat app** (Element X, like WhatsApp, backed by your own Mac):

1. **Photograph, record, or type on your phone.** Snap a photo of a paper document in **Documents** to file it cleanly, record a voice message in **Memories** or any **Topic** room, or message `Stacky,` for a list or reminder (with first-class voice interaction arriving in 0.6).
2. **Your Mac files and connects it.** Local AI transcribes voice messages, runs OCR on letters and saves each item as a plain Markdown card linked to people and topics, replying in a thread so you can correct any detail right there.
3. **Ask or browse from your phone.** Ask a question in chat months later for a cited answer, tap into your paired **Memory** pages in the mobile browser, and let the **Immich** app back up every phone's photos in the background.

## What you get today

famstack takes on the everyday pain of managing a home and closes the gaps I ran into myself, like keeping our memories. Works in **English and German** out of the box ([German docs](docs/de/use/documents.md), [famstack.dev/guides/de](https://famstack.dev/guides/de/)).

- **[Conserved family diary &amp; memories](docs/use/memories.md):** record voice messages, kids' short stories, photos and everyday moments in the Memories room. Read and listen back month by month in your own words.
- **[Documents you can ask about](docs/use/documents.md):** photograph a letter, contract or recipe and send it to the chat. Local AI files it in Paperless-ngx with OCR, and answers questions later with source citations.
- **[Automatic photo backup](docs/use/photos.md):** mobile backup and shared family photo library that replaces iCloud Photos for every phone at home (Immich).
- **[Memory pages, cards &amp; topics](docs/use/notes.md):** every note, link, letter and list becomes a plain Markdown card with its own page and permanent link, readable in your browser or in Obsidian. Use `Topic: ...` rooms to collect everything about a trip, a car or a renovation in one place.
- **[Stacky, the family agent](docs/use/lists.md)** *(beta)*: keeps shopping lists, packing lists and dates, sets [reminders](docs/use/reminders.md) (phone + house speaker), and [answers from what the family filed](docs/use/ask.md) by text or voice.
- **[Private family chat](docs/use/devices.md) &amp; [email](docs/use/email.md):** Matrix + Element X on iOS, Android, macOS, Windows and web, with bots for filing and transcription. Point an IMAP mailbox at a chat room to bring in family bills and school notices without newsletters or clickable phishing links.
- **[Local AI](docs/admin-guide.md#hardware) &amp; one CLI:** runs oMLX, Whisper and speech on your Mac's GPU (or points at another Mac or hosted API). Operated from your Server Room in chat or `./stack up <thing>`.

<table align="center">
  <tr>
    <td align="center" width="38%">
      <video src="https://github.com/user-attachments/assets/9242ab58-2c0f-4fc2-bcc9-e7ce618caca8" controls muted></video>
    </td>
    <td align="center" width="62%">
      <img src="docs/assets/documents-answer.png" alt="Homer asks in the family chat whether driving under the influence of Duff is allowed according to their insurance. The archivist answers no, quotes the policy and cites it under Evidence.">
    </td>
  </tr>
  <tr>
    <td align="center"><em>Send a letter from your phone; the archivist files and finds it in chat</em></td>
    <td align="center"><em>Ask a question months later, get an answer with the document as source</em></td>
  </tr>
</table>

<p align="center">
  <img src="docs/assets/memory-card-types.png" width="760" alt="Four famstack memory cards side by side in the Simpsons demo: a note, a Krusty Burger bookmark, an UNO rules PDF, and a Duff Insurance policy document with people and tags.">
  <br><em>Notes, bookmarks, PDFs and documents: every filed item becomes a card with people, tags and sources</em>
</p>

<p align="center">
  <img src="docs/assets/notes-grouped.png" width="660" alt="A grouped memory card in the Simpsons demo titled Lake Springfield Picnic Plan for June 27, holding three chat messages together with people and tag chips.">
  <br><em>Grouped memory cards: several chat messages filed as one card, linked to people and topics, correctable by replying in chat</em>
</p>

---

## Quick Start

> [!IMPORTANT]
> **Home network only.** famstack uses plain HTTP and trusts your home network. Never expose it directly to the public internet. For access away from home, use a VPN such as [Tailscale](https://famstack.dev/guides/tailscale-family-vpn-mac-home-server/).

| What you need | Details |
|---|---|
| **Mac** | Apple Silicon (M1 or later), plugged in and kept awake on your home network |
| **Memory** | 16 GB minimum (smaller model: fine in English, weaker in German, speech off by default, no Stacky). **24 GB** for Stacky, **32 GB+** for the best answers |
| **Disk** | 5 to 8 GB for Docker images, up to 25 GB for local AI models, plus room for your photos |
| **Tools** | [Homebrew](https://brew.sh) and Python 3.11+ (`brew install python`, because macOS Command Line Tools ships 3.9) |
| **Time** | About 1 hour total (20 to 30 minutes of that is the AI model download in the background) |

```bash
git clone https://github.com/famstack-dev/famstack.git && cd famstack
./stack         # Checks dependencies, installs OrbStack if needed, starts the setup wizard
```

The installer offers the newest release, checks dependencies, installs OrbStack if Docker is missing, asks how the AI runs and starts `core`. Then your browser opens the setup page. It asks who is at home and walks you through setting up chat, phone pairing, Photos, Documents, AI and Memory.

- **[Install famstack on your Mac](docs/start/getting-started.md):** full step-by-step walkthrough with screenshots.
- **[User Guide](docs/user-guide.md):** the page you send your family, covering what to type in chat and what comes back.
- **[Admin Guide](docs/admin-guide.md#quick-start):** terminal install, stacklets, operations, backups and troubleshooting.
- **Smaller Mac?** Point the stack at an AI server on another machine or a hosted provider with `./stack ai switch <url>` ([how it works](docs/admin-guide.md#ai-on-another-machine-or-a-hosted-provider)).

---

## Who This Is For

I built famstack as a dad, so many of my examples have kids in them. It works just as well for couples, people living alone, or anyone keeping track of contracts, photos and stories from older parents.

If you know what a Terminal is and want your photos, documents and memories on hardware you control, you can run famstack. No Linux experience required, no Docker knowledge assumed. If you can run a shell command, you can run this.

See [famstack.dev/famstack/](https://famstack.dev/famstack/) for a visual tour of everyday use cases.

## Why I Built This

I was manually copying photos off my phone with a cable. Like a caveman.
Twenty years of automating things for businesses as a veteran software engineer, and my own family was running on drawers full of paper and a 15-year-old Synology NAS that hadn't seen an update in years.

In March 2026 we started recording our kids' voices in a family chat room.
Tiny moments, funny things they said, bedtime stories in their own words.
We wished we'd started with our first son. Those memories would be gone forever. Now they're not.
They live on our own server, transcribed, searchable.

That's what this is. An open source stack that puts photos, documents, family memories and local AI on a Mac in your home.
Private, no subscriptions, and no cloud provider that might shut down next year.
The goal is an assistant for the family: something that remembers, organizes, and eventually runs the boring parts of everyday life for you. Think JARVIS, built one stacklet and bot at a time. Stacky is the first step.

[Read more on the website](https://famstack.dev/why/).

---

## Under the Hood

```
┌─────────────────────────────────────────────────────────────────┐
│  Phones & laptops (home Wi-Fi, or Tailscale away from home)     │
│  Element X (chat) · Immich (photos) · Memory pages (paired QR)  │
└────────────────────────────────┬────────────────────────────────┘
                                 │
                                 ▼
┌─────────────────────────────────────────────────────────────────┐
│  Your Mac (Apple Silicon)                                       │
│                                                                 │
│  ┌──────────────────────┐        ┌───────────────────────────┐  │
│  │  Matrix + Bots       │───────▶│  Local AI (oMLX, Whisper) │  │
│  │  Archivist · Stacky  │        │  or another Mac / API     │  │
│  └──────────┬───────────┘        └───────────────────────────┘  │
│             │                                                   │
│             ▼                                                   │
│  ┌──────────────────────┐  ┌─────────────────┐  ┌────────────┐  │
│  │  Family Memory       │  │  Paperless-ngx  │  │  Immich    │  │
│  │  Plain Markdown /    │  │  OCR archive    │  │  Photos    │  │
│  │  Obsidian cards      │  │                 │  │            │  │
│  └──────────────────────┘  └─────────────────┘  └────────────┘  │
└─────────────────────────────────────────────────────────────────┘
```

famstack is composed of **[stacklets](docs/stack-reference.md)**: self-contained mini-stacks that snap together.
Each stacklet is Docker Compose, shell scripts, and a TOML manifest. No custom runtime.
Convention over configuration and a small CLI gluing existing open source tools together. No lock-in. You don't need an eject button, because there is nothing to eject.

```
famstack/
├── stack                    CLI (single Python file, zero pip deps)
├── stack.toml               User configuration (domain, data dir, timezone)
└── stacklets/
    ├── core/
    │   └── stacklet.toml    Always-on core (dashboard, bot runner, Watchtower)
    └── photos/
        ├── stacklet.toml    Manifest: identity, env config, health check
        ├── docker-compose.yml
        ├── hooks/           Lifecycle hooks: install, start, stop (idempotent)
        ├── caddy.snippet    Reverse proxy config
        └── .env             Auto-generated by 'stack up'
```

### `.env` is a derived artifact

I was quite annoyed with juggling a gazillion `.env` files and with secrets. So I fixed it.
One central configuration, one single source of truth. Everything else is derived.

No manual `.env` editing. `./stack up` generates it every time from three sources:

1. **`stack.toml`** for paths, domain, timezone
2. **`stacklet.toml` `[env.defaults]`** for templates like `{data_dir}/photos/library`
3. **`.stack/secrets.toml`** for auto-generated passwords (created once, reused on re-up)

Change something in `stack.toml`, run `./stack up` again, and the `.env` regenerates to match.

### Data &amp; backups

All persistent data lives in `~/famstack-data/<stacklet>/` (configurable) outside the repo. Your family memory is stored as [plain Markdown cards and files](docs/memory-format.md) you can read without famstack.

- **Backups:** plug in an external APFS disk and run `./stack up backup` for nightly append-only backups of photos, documents, chat, memory and the Immich and Paperless databases ([Backups](docs/admin-guide.md#backups)).
- **Snapshots:** `./stack update --with-snapshot` takes a local snapshot before an update so `./stack rollback` can undo it ([Snapshots and rollback](docs/admin-guide.md#snapshots-and-rollback)).
- **Safe defaults:** `stack destroy` wipes a stacklet's data directory after confirmation; regular starts, updates and switches never delete family data implicitly.

---

## Stacklets

Every stacklet except `core` and `messages` is opt-in. You can mix and match them as you please. Messages is optional in theory (though without it, you miss operating the stack from your phone).

| Stacklet | Status  | Service                       | What it does                                               |
|----------|---------|-------------------------------|------------------------------------------------------------|
| core     | working | Dashboard, Bot Runner, Watchtower | Setup UI, bot runner, host API and nightly image updates |
| messages | working | Matrix + Element X            | Private family chat and command center                     |
| photos   | working | Immich                        | Family photo library and mobile backup                     |
| docs     | working | Paperless-ngx                 | Document archive with OCR and email-to-chat filing         |
| ai       | working | oMLX, Whisper, Piper          | Local LLM, voice transcription and speech on your Mac      |
| memory   | working | Card pages, Forgejo, Quartz   | Family memory cards, diary, lists and wiki as plain files  |
| backup   | working | rsync + APFS immutable flags  | Nightly append-only backups to an external disk            |
| code     | working | Forgejo                       | Private Git server                                         |
| agent    | beta    | nanobot (new runtime in 0.6)  | Stacky, the family agent in your chat                      |
| infra    | beta    | Caddy, AdGuard                | Domain mode: your own names, with HTTPS                    |

Want to add your own? [Creating a stacklet](docs/creating-stacklets.md) takes about 15 minutes.

---

## Roadmap

0.5 ships the card-based family memory, QR device pairing, reminders, browser setup and undoable updates. Here is what comes next:

### 0.6 (Next)

- **New agent runtime for Stacky (leaving beta):** replacing nanobot with an agent engine built for oMLX prompt caching and a first-class voice mode. Already running at our house as a beta test with snappy turn times.
- **Memory pages fully replace the LLM wiki:** deterministic, privacy-aware card pages for every person, topic and document, without model-written wiki hallucinations.
- **Reworked card corrections:** simpler, reliable fixes when you reply to a card in chat.
- **Faster multi-document retrieval:** quicker answers when Stacky combines facts across several letters and emails.

### Later

- **Tell your house:** local smart-home control (Hue lights extension already running at home), spoken announcements, timers and Home Assistant integration.
- **Encrypted offsite backups:** `restic` target alongside the local external-disk backup.
- **Living room display:** memories from this day in past years on a screen at home.
- **Dream cycle:** nightly memory consolidation across cards and topics.

---

## Commands

The ones you'll use day to day:

```bash
./stack up <stacklet>           # start (idempotent)
./stack down <stacklet>         # stop, data stays
./stack status                  # health overview: containers + host + AI
./stack logs <stacklet>         # tail logs
./stack errors                  # recent error logs (past 24h)
./stack update --with-snapshot  # update with an undoable snapshot
./stack rollback                # go back to the snapshot before an update
./stack doctor                  # verify the install and config
```

All commands output JSON when piped; `--json` and `--pretty` force the format. Full CLI reference in the [Admin Guide](docs/admin-guide.md).

## Configuration

`stack.toml` is the single config file. Each stacklet has a `stacklet.toml` in its folder for defaults.

```toml
[core]
domain   = "home.internal"     # wildcard DNS on your router, or empty for port mode
data_dir = "~/famstack-data"   # all persistent data (databases, uploads)
timezone = "Europe/Berlin"

[updates]
schedule = "0 0 3 * * *"       # Watchtower nightly image updates
```

## Docs

Start at [docs/README.md](docs/README.md), or jump straight to:

- [Install famstack on your Mac](docs/start/getting-started.md)
- [User Guide](docs/user-guide.md) (and feature guides in [docs/use/](docs/use/), [Deutsch](docs/de/use/documents.md))
- [Admin Guide](docs/admin-guide.md)
- [Stacklet Reference](docs/stack-reference.md) · [Core Reference](docs/core-reference.md) · [Memory Format](docs/memory-format.md)
- [Creating a Stacklet](docs/creating-stacklets.md) · [Architecture Decision Records](docs/adr/)

## Contributing

famstack is young and shaped by daily family usage. The most useful contributions right now:

- **Run it and report.** A fresh install on hardware I don't have is worth more than code. [Open an issue](https://github.com/famstack-dev/famstack/issues) with what broke.
- **Build a stacklet.** [Creating a stacklet](docs/creating-stacklets.md) takes about 15 minutes. If it's useful for your family, it's probably useful for others.
- **Tell me what's missing.** Start a [discussion](https://github.com/famstack-dev/famstack/discussions) or join the [Discord](https://discord.gg/hfutdmmfBe) and tell me what your family would actually need.

## License

[AGPLv3](LICENSE), Copyright 2026 [arthware.dev](https://arthware.dev)

---

This code was created with the help of frontier AI. There is simply no other way for a family father as a side-project.
I refuse to call it vibe coded though. It took too long for a Vibe-Coded project.
I'd rather call it _AIssisted Engineering_. And I think that is the only right way to use AI for code that matters.
