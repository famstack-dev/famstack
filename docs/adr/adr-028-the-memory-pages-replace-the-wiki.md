# ADR-028: The Memory Pages Replace the Wiki

## Status
Accepted. It replaces ADR-011. It ends the parts of ADR-016 and ADR-017
that describe views, and D11 of ADR-023.

## Context
ADR-011 split the family memory into two repositories. `family/memory`
holds the cards. `family/brain` held a copy of the cards and the pages that
the curator compiled from them. A wiki container showed these pages.

The memory pages on the home address now show the same content. They read
the cards when a person opens a page. The wiki has these disadvantages:

- The wiki shows only what everybody may read, because it cannot tell who
  reads a page. The memory pages know the paired device's person.
- A compiled page is behind its cards until the next compile.
- Each filing asks the model to write pages again. A question to the agent
  waits for the same AI server.

## Decision
1. **famstack has no wiki.** The curator compiles no page and keeps no copy
   of the cards. The commands `stack memory wiki` and `stack memory sync`
   are gone.
2. **The memory is the one store.** Cards and lists live in
   `family/memory`. Each reader reads them there. A page holds nothing that
   the cards do not hold.
3. **The AI writes short texts only.** The curator keeps them outside the
   memory (`memory/aibox`) and writes them after a quiet period or at night.
4. **The old address redirects.** Port 42070 and `wiki.<domain>` send each
   path to `/memory` on the home address. The redirect is temporary (302),
   because a browser keeps a permanent one.
5. **The old files stay.** No migration changes or deletes them, because
   only the admin can decide that the family does not need them. No code
   reads them, except migration `memory/0015`.

| What stays | Where |
|---|---|
| The wiki's working copy | `~/famstack-data/memory/brain/` |
| The published pages | `~/famstack-data/memory/wiki/` |
| The repository | `family/brain` in Forgejo |

The admin may delete all three. Migration `memory/0015` reads the texts
that people wrote on the wiki's pages and saves them as notes. Delete the
files only after that migration ran.

## Consequences
- A change to a card shows on its pages at once.
- A new install has one container less, and no `family/brain`.
- An old bookmark opens the first memory page, not the page that it named.
- A person who opens the repository in an editor sees the cards and lists
  only. They are plain Markdown and link to each other.

## Considered
- **Keep the wiki beside the memory pages.** Two views of one memory show
  different content for some minutes, and each costs model calls.
- **Delete the old files in a migration.** The stack deletes no family data
  on its own.
- **Send each old address to its new page.** A table of old and new
  addresses would stay in the code for bookmarks that few people have.
