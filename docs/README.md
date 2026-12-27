# Documentation

## For users

- **[Install famstack on your Mac](start/getting-started.md)**: the install, step by step, with screenshots. Start here.
- **[User Guide](user-guide.md)**: the overview you send your family. What famstack does, the core concepts and how to start.
- [Documents](use/documents.md) ([Deutsch](de/use/documents.md)): photograph a document, send it to the chat, ask about it months later.
- [Notes and topics](use/notes.md): keep links, notes and voice memos, and plan with others in a topic room.
- [Memories](use/memories.md): record voices and stories in the Memories room and read the family diary.
- [Lists](use/lists.md): the shopping list, to-dos and the family's dates, kept by Stacky.
- [Reminders](use/reminders.md): Stacky rings at the time you name.
- [Ask and find](use/ask.md): questions in the chat, and the memory pages in the browser.
- [Photos](use/photos.md): automatic photo backup from every phone to your Mac with Immich.
- [Email](use/email.md): bring a mailbox into the family chat and file emails as cards.
- [How famstack works](use/how-it-works.md): rooms, the archivist, cards, visibility, Stacky and encrypted rooms.
- [Your phone and devices](use/devices.md): pair a phone, set up Element X, add a laptop, find your password and remove a lost phone.
- **[Admin Guide](admin-guide.md)**: install, stacklets, day-to-day operations, troubleshooting. One page on purpose.
- [Creating Stacklets](creating-stacklets.md): build your own stacklet.

## Technical reference

- [Stack Reference](stack-reference.md): the stacklet contract: folder, manifest, hooks, lifecycle, commands, compose, secrets.
- [Core Reference](core-reference.md): core's pages, devices, scheduler, HTTPS, users, `stack.toml` and runtime state.
- [Memory Reference](memory-reference.md): card ids, views, card edits and the curator's API.
- [The memory format](memory-format.md): the cards, sidecars and media of a memory, for reading it without famstack.

## Architecture decisions

- [ADR-001](adr/adr-001-user-seeding.md) User seeding
- [ADR-002](adr/adr-002-port-mode-first.md) Port mode first
- [ADR-003](adr/adr-003-managed-dns.md) Managed DNS
- [ADR-004](adr/adr-004-messaging-backend-and-abstraction.md) Messaging backend and abstraction
- [ADR-005](adr/adr-005-bonjour-discovery.md) Bonjour discovery
- [ADR-006](adr/adr-006-env-as-derived-artifact.md) .env as a derived artifact
- [ADR-007](adr/adr-007-port-convention.md) 42xxx port convention
- [ADR-008](adr/adr-008-convention-based-bot-runner.md) Convention-based bot runner
- [ADR-009](adr/adr-009-managed-ai-provider.md) Managed AI with oMLX as default
- [ADR-010](adr/adr-010-event-pipeline.md) Event pipeline
- [ADR-011](adr/adr-011-vault-brain-projection.md) Vault to brain projection (superseded by ADR-028)
- [ADR-012](adr/adr-012-nanobot-fork.md) nanobot fork (superseded by ADR-025)
- [ADR-013](adr/adr-013-stacklet-locations-and-stages.md) Stacklet locations and stages
- [ADR-023](adr/adr-023-paired-devices-and-the-admin-key.md) Paired devices and the admin key
- [ADR-025](adr/adr-025-the-agent-is-an-engine-behind-ports.md) The agent is an engine behind ports
- [ADR-026](adr/adr-026-corrections-name-their-fields.md) Corrections name their fields
- [ADR-027](adr/adr-027-a-card-keeps-its-changes.md) A card keeps its changes
- [ADR-028](adr/adr-028-the-memory-pages-replace-the-wiki.md) The memory pages replace the wiki
- [RFC-001](adr/rfc-001-dashboard-and-companion-apps.md) Dashboard and companion apps
- [RFC-002](adr/rfc-002-installation-instances-and-updates.md) Installation, instances and updates
- [RFC-003](adr/rfc-003-agentic-development-harness.md) An agentic development harness on macOS
