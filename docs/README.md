# Documentation

## For users

- **[Install famstack on your Mac](start/getting-started.md)**: the install, step by step, with screenshots. Start here.
- **[User Guide](user-guide.md)**: using famstack from chat. Filing documents, saving links, voice memos, asking questions. The page you send your family.
- [Documents](use/documents.md) ([Deutsch](de/use/documents.md)): photograph a document, send it to the chat, ask about it months later.
- [Notes and topics](use/notes.md): keep links, notes and voice memos, and plan with others in a topic room.
- [Lists](use/lists.md): the shopping list, to-dos and the family's dates, kept by Stacky.
- [Reminders](use/reminders.md): Stacky rings at the time you name.
- [Ask and find](use/ask.md): questions in the chat, the memory pages and the family wiki.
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
- [ADR-011](adr/adr-011-vault-brain-projection.md) Vault to brain projection
- [ADR-012](adr/adr-012-nanobot-fork.md) nanobot fork
- [ADR-013](adr/adr-013-stacklet-locations-and-stages.md) Stacklet locations and stages
- [ADR-023](adr/adr-023-paired-devices-and-the-admin-key.md) Paired devices and the admin key
- [RFC-001](adr/rfc-001-dashboard-and-companion-apps.md) Dashboard and companion apps
- [RFC-002](adr/rfc-002-installation-instances-and-updates.md) Installation, instances and updates
- [RFC-003](adr/rfc-003-agentic-development-harness.md) An agentic development harness on macOS
