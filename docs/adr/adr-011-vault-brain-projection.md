# ADR-011: Vault as database, brain as projection

## Status
Superseded by [ADR-028](adr-028-the-memory-pages-replace-the-wiki.md)

## Context
ADR-010 named the event pipeline: sources flow through capture and
classification into the vault, an audit ledger rides the Matrix
timeline, and derived projections (wiki pages, topic pages, rosters)
are rebuilt from the vault. Since then two pressures emerged:

1. `family/memory` accumulates two very different kinds of commits:
   human-meaningful ones (a member files a document, ticks a todo)
   and machine churn (page regenerations, splice updates). The git
   history is a product asset, a member-attributed chronicle of the
   family, and machine churn erodes it.
2. The family agent must answer from grounded, current truth. Derived
   pages are debounced and nightly-swept, so they are eventually
   consistent by design. "Add milk to the list" followed by "what's
   on the list?" must not depend on a curator cycle.

The `feat/brain-projection` branch prototyped a split into two repos:
`family/memory` (source) and `family/brain` (a mirror of source plus
every generated page, rendered by Quartz). The open question was where
mutable-but-derived content such as `todos.md` belongs.

## Decision
Adopt the split, with a placement rule based on write semantics.
Content falls into three classes:

- **Records**: things that happened. Captures, document mirrors,
  emails. Append-mostly, attributed to the filer. Live in the vault.
- **State documents**: mutable current truth that humans and machines
  both curate: `todos.md`, `facts.toml`. Live in the vault.
- **Projections**: pure views with no information of their own:
  `about.md`, folder indexes, wiki pages. Live in brain.

The litmus test: **does deleting it lose information?** If yes, it is
vault content. If it can be regenerated losslessly, it is brain
content. A todo tick is information that exists nowhere else, so
`todos.md` is a vault state document; the harvest step that folds new
action items into it is a source-writing curation act (done where
filings happen), not a wiki-generation step.

Consequences of the rule:

- **The vault is the database.** Records plus state, attributed
  history, one host working copy, and read-your-writes through the
  CLI: a write the CLI acknowledges is visible to the next CLI read.
  This is a stated, tested invariant, not an implementation accident.
- **Brain is a materialized view.** Disposable, machine-owned, one
  curator commit per cycle, rebuilt from memory at any time.
  Generation never writes memory.
- **The agent is only ever a client of the database.** It answers
  record and state questions from the vault. Projections may serve as
  maps (the brief points at `stack memory topic <slug>` rather than
  reciting), never as the answering substrate. Brain's staleness
  therefore never matters to conversational truth.
- **Freshness is a per-tier promise:** state documents are
  read-your-writes; records are fresh within seconds of filing;
  projections are eventual (debounce plus nightly sweep) by design.
- **Generated-ness is declared in the data.** Projection files carry
  `generated: true` frontmatter; the mirror keys on the marker rather
  than on filename conventions.
- **One honest impurity, accepted and documented:** the LLM briefing
  callouts inside record files are machine-derived content in the
  source repo. ADR-010 defines those files as the fold of source plus
  classification, reproducible by replay. The vault format spec names
  this explicitly so it is not "cleaned up" in either direction.

## Consequences
- `family/memory`'s git log becomes a clean, member-attributed family
  chronicle: the asset that compounds and can later carry features
  (per-person history, anniversary replays, yearbook generation).
- ADR-010's reproducibility guarantee becomes structural: brain can be
  wiped and rebuilt, and a rebuild-equality test enforces it.
- Memory's writers are exactly three: the archivist, the CLI, and
  humans. The curator writes only brain.
- Quartz renders brain; wiki edits round-trip through memory and flow
  back via the mirror. Readers must be routed explicitly: search and
  todos read memory, derived pages read brain, and the CLI hides the
  split.
- Cost accepted: a second repo and working copy, mirror lag between
  memory and the rendered wiki (observable via a projected-HEAD
  trailer on brain commits), and a rebase of the prototype branch onto
  the todo work. Implementation is tracked in
  `docs/todos/brain-projection-plan.md`.

## Update 2026-09-19: search reads the brain

`stack memory search` reads the brain, not the vault. The rule above
("search and todos read memory") left search blind to generated pages.
The diary is compiled from the diary room, so its text exists only in
the brain, and a diary question could not be answered by search. The
agent fell back to grep on its `vault/` mount, which is the brain.

| Reader | Tree | Reason |
|---|---|---|
| `stack memory search` | brain (vault before the first curator run) | brain holds every vault page plus the compiled pages |
| todos, writes | vault | read-your-writes stays a vault promise |

Cost: a page filed seconds ago is findable after the next mirror tick,
not at once. Read-your-writes is tested for todos only
(`tests/e2e/test_demo_rig_e2e.py`), so no stated invariant changes.

## Update 2026-09-24: diary entries are records

A diary entry is a thing that happened, so it is now a record in the
vault: one card per entry of `type: diary` under
`<bucket>/diary/entries/`, written by the diary compile through the
Forgejo API. The month, year and index pages stay projections in the
brain and are rebuilt from the cards alone. The wiki does not publish
`diary/entries/`, while search and the agent read the cards through the
brain like any other record.

A card the family corrected (by replying in its thread in the memories
room) or edited by hand is theirs: the compile never overwrites it, and
the vault commit that changed it names who did. The diary is therefore
the one chat filing not rebuilt by replaying its thread (see
`docs/agent/dev.md`, "Reprocessing replays the source").

*Replaced by ADR-027:* a corrected diary card is rebuilt from its
messages, and the changes in its record are replayed over it.

## Update 2026-10-09: compiled projections are the agent's fast path

The rule above keeps the agent off projections so that a stale page
never becomes a wrong answer. It assumed the agent could afford to
read the records for every question. With a local model it cannot:
reading dozens of records per question is slow, and the compiled pages
exist precisely to have read them once.

The vault stays the truth. The agent may answer from a compiled
projection when two things hold:

- every statement it uses cites the records it came from, as the home
  page's numbered references and the person pages' `sources` do, so
  the answer can name its source and a person can check it;
- it also reads the records filed since that projection was last
  compiled, so nothing newer is missed.

What this does not remove is a projection that is wrong rather than
stale. The citations make that checkable, family corrections fix it,
and a nightly pass that checks each projection for plausibility is meant to find it.

The agent already reads the brain. This update describes what the agent
does and puts conditions on it. The agent reads the brain through
`stack memory` commands, for the people in its room. No part of the memory
is mounted into its container (ADR-016).
