# ADR-016: The Family Memory Is Read as Cards, Through One Interface

## Status
Accepted, 2026-10-19. Amended by ADR-018 (2026-10-22): §5.
Amended by ADR-028: the wiki and its compiled views (§3, §5) are gone.

## Context
Everything the family keeps ends up as a file in the memory vault: captures,
diary entries, lists, people, topics, emails, and a card for every document
(the document itself stays in Paperless). Each file stands for one thing and
has a lasting id (`stack.cards`); together with the links between them they
are a graph of cards.

The wiki shows pages compiled from those cards: a person's page from the
person and every record about them, a topic page from the topic's records,
a diary month from its entries (ADR-011: the memory repo is the source, the
brain a projection). Today both carry the same `type` and are read as the
same thing, so a person is two nodes of the graph and a page compiled from
twenty cards answers a search next to them.

How that memory is read grew one command at a time. Today eight commands
read it, each in its own way:

| Command | Reads |
|---|---|
| `memory search` | full text over the brain, ranked by rare words |
| `memory ask` | `search`, then one model call over the hits |
| `memory find` / `card` / `links` | the cards as a graph: words, recency, links, git history |
| `memory topic` | a topic's compiled page |
| `memory person show` | a person's declared file |
| `memory history` | the vault's git log, by person and topic |
| `memory lookup` | a term against the ontology |

And three readers outside the CLI: core's tools server (`/go` links, through
`stack.cards.find_card`), the wiki (Quartz over the brain) and each agent
(the nanobot agent through its memory tool, file reads and these commands).

Four things follow from that:

- **Ids are defined twice, and some kinds have none.** `stack.cards` holds the
  id fields for captures and diary entries; the graph derived them again and
  added documents, people, topics and lists. Notes written by hand and
  correspondents have no lasting id: they are named by their file, which
  changes when the file is renamed.
- **The ontology is not used for reading.** `ontology.toml` names every topic
  and document type in German and English, with synonyms and keywords
  ("Versicherung", "insurance", "policy", "coverage"). `find` and `search`
  match words only, so a German question misses an English card: of 13
  German questions, `find` answered 5; with the same words in both languages,
  12 (`tools/agent-lab/retrieval_bench.py`). An agent can search in both
  languages; nothing makes it.
- **Facts are not readable.** `facts.toml` holds the household's rules,
  facts, habits and preferences. No read command shows them.
- **Who may read what is decided by one reader only.** A note filed in a room
  with one person goes into that person's bucket, one filed with two or more
  into the family's. `find`, `card` and `links` read that rule back with
  `--audience`; `search`, `history`, `list show` and the curator, which
  compiles the wiki's pages, do not.

## Decision

### 1. One read interface, over cards
The memory stacklet offers one read core, the card graph, with four
operations, and every reader goes through it:

| Operation | Answers |
|---|---|
| `find(words, type, since, audience)` | the cards that match, ranked by match × recency + links |
| `card(id, audience)` | one card: its text, its last changes, its links both ways |
| `links(id, depth, audience)` | the cards around one |
| `history(scope, by, since, audience)` | what changed, from the vault's log |

The CLI commands are thin surfaces over it. `search` becomes `find` (full text
is part of `find`'s match); `topic` and `person show` become `card` on a
`topic/` or `person/` id; `ask` stays and is `find` plus one model call;
`lookup` stays, as the ontology's own tool. Removed commands keep working for
one release and say which command replaced them.

### 2. Every card carries its own id: `card_id`
Every card has a `card_id` in its frontmatter: our own id for the card,
`<type>-<value>`, made once when the card is first written and never
derived again. The prefix is the card's `type`; a card that becomes another
type is a new card with a new id (below).

| Type | Example | Value at creation |
|---|---|---|
| note, bookmark, email, document, diary | `note-7f3a9c21e4`, `diary-0b6e2d91aa` | ten random hex digits |
| person, topic, list, correspondent | `person-homer`, `list-markt`, `correspondent-springfield-elementary` | its slug |
| list archive | `list-markt-2026-10` | its list and month |

It stands next to the ids of where a card came from, which stay as they are:
`capture_id`, `entry_id`, `paperless_id`. Those name the source; `card_id`
names the card. A card's identity does not depend on a system famstack does
not control: Paperless numbers documents anew on a re-import, a Matrix event
id belongs to Matrix, a slug changes with a rename. Stored, the card id
outlives all three. Every reader reads one field instead of a rule per kind.

Every writer of a card sets it (the archivist, capture, the diary, the list,
person and topic commands). A writer that rebuilds a
card from its source (ADR-010) finds the existing card by its source id
(`stack.cards.find_card`) and keeps its `card_id`. A migration gives every
existing card its id, in one commit; the curator gives one to a card written
by hand, as the stack's commit. The name is `card_id`, not `id`: it is the
concept the stack reference already calls the card id, it sits with the other
`*_id` fields, and a plain `id` is read by other tools that open the same
files (Obsidian plugins, Quartz).

**A card whose id changes keeps the old one.** A note refiled as a document is
a new card with a new `card_id`; it lists the ids it had before in
`former_card_ids`, in the same commit as the change, so who changed it and when
stay in the history. Every reader resolves a former id to the current card:
`/go/note-7f3a9c21e4` redirects, `card` and the cards API answer with the
current card and say which id they were asked for. A card that was removed
answers as gone, with the commit that removed it, rather than not found: a
link in a chat's history keeps saying what became of it.

**Two files with one `card_id` are one error, not two cards.** A note copied
by hand keeps the id it was copied with. The format check reports it, and the
curator gives the newer file (by its first commit) a new id, as the stack's
commit.

`/go/<card_id>` is the link to any card; the links in use today
(`/go/capture/…`, `/go/diary/…`, `/go/docs/…`, `/go/topic/…`) keep working.
Until every card has its id, readers name a card by the rule in `stack.cards`
(`card_ref`), as the card graph does now.

### 3. Cards and views
**A card is a file in the memory repo and stands for one thing.** Each thing
the memory knows about is exactly one card.

**A view is derived from one or more cards and is not a card.** The curator
projects cards into views (ADR-011); the brain is the set of views, and they
are compiled again at will. A view names the cards it was derived from
(`derived_from`, card ids) and, when it is about one thing, that thing's card
(`about`). It carries no `type` and no `card_id` (ADR-017).

| View | About | Derived from |
|---|---|---|
| a person (`homer/about.md`) | `person-homer` | the person card and every record about Homer |
| a correspondent | `correspondent-moe-s-tavern` | the correspondent card and its documents |
| a topic | `topic-itchy-scratchy-land` | the topic card and its records and lists |
| a diary month | | the month's diary entries |
| the home page, a folder listing | | the cards it lists |

So:

- **A person** is the declared file, `<shared>/people/<id>.md`, card
  `person-homer`. Records link to it, and their `persons` field holds person
  ids (`homer`), not display names (ADR-017). The same holds for a
  correspondent.
- **A topic** gets a card of its own in the memory repo, written when the
  topic is first filed into and never rewritten, like a person or a
  correspondent. Today a topic is only a folder and a compiled page.
- **A list archive** is a card of its own, `list-markt-2026-10`, with
  `kind: archive` and a `list` field naming the card of the list it belongs
  to.
- **The audience rule reaches views through `derived_from`:** a view may be
  shown to the readers of every card it was derived from, and no one else
  (§8).

**Search finds cards; reading uses views.** `find` searches the cards in the
vault and never returns a view: a hit is a card, which a reader can link and
a person can correct. `card` returns the card together with the views
derived from it. The agent reads those views as its summary: a person's or a
topic's view puts what many cards say into one text compiled for reading,
and views can be compiled for the agent as well as for the wiki. A view's
link opens it in the wiki.

A view's facts follow its cards within seconds; its written summary can be
a few minutes behind (§5). When a card in a view's `derived_from` changed
after the view was compiled, `card` says so, and the card's word counts over
the view's.

**Since 0.6, nothing reads views.** `card`, `search`, `ask`, `topic` and
`person show` read the vault. A card comes with its links and names no view.

The file format of every card type and of views, their fields and their
links, is ADR-017.

### 4. Each card type has a schema and renderers
A card type is backed by a schema: the fields every card shares, the ones
the type adds, which are required, and the values allowed (ADR-017). Every
writer checks against it, and so does the format check.

A card type has one renderer, and it writes markdown. A renderer presents a
card's information and never changes it. Each surface converts that
markdown itself:

| Surface | Shows the markdown as |
|---|---|
| the chat | the HTML Matrix allows (`formatted_body`), with the markdown as the plain `body` for clients that show no HTML; one converter in `lib/stack` for every bot |
| the card browser | HTML, as it shows card text |
| the wiki | HTML, through Quartz |
| the agent | the markdown itself |

A type without a renderer of its own falls back to a generic one: the
title, the fields as a list, then the body. Renderers belong to the type,
not to a single card, so every card of a type looks the same everywhere.
One layout per type instead of one per surface keeps a new card type to one
renderer. The chat shows no images from outside the room, so a card's media
is a link there, not an embed.

This removes three findings of the card review at the source: headers that
repeat the fields, due dates written in two languages, and a title shown
twice. The links Obsidian needs stay in the file.

### 5. Corrections belong to cards; views follow
A correction is made to a card, never to a view or a source. Wherever a
person makes it (a reply to a filing in the chat, a reply in a diary thread,
the agent through `stack memory write`, a hand edit in Forgejo or Obsidian),
it lands on the card, found by its `card_id`, as that person's change: a
reply or a message is appended to the card as a source, an edit is the
person's commit (ADR-018 §4, §7; amended 2026-10-22). It is attached
through git; the card holds no list of its changes.

- **A rebuild keeps it.** A card rebuilt from its sources reads the
  corrections among them and the person's edits from its history, and
  applies both again (ADR-018 §7).
- **Views follow, at once.** When a card changes, the curator compiles again
  exactly the views whose `derived_from` names it, topic views included. It
  learns of a change when it is pushed: Forgejo notifies it of every push,
  which covers every writer, a push from a clone included, and polling stays
  only as the fallback. A view is compiled at two speeds: what needs no
  model (the items of a list, dates, links, which cards belong to it)
  within seconds of the push; the text a model writes after a quiet
  window, so a burst of filings costs one model call. The nightly sweep
  stays as the catch-all.
- **Nobody corrects a view.** A correction aimed at a view (a reply to a
  topic summary) goes to the card the wrong statement came from, found among
  the view's `derived_from`. When the agent cannot tell which card that is,
  it asks.
- **The source stays as it was.** The chat message, the PDF in Paperless and
  the email are never rewritten; the card says what they mean.

### 6. The ontology widens a search
`find` matches a word and every name, synonym and keyword the ontology gives
for the same topic or document type, in every language. "Versicherung" finds
the English insurance letter.

### 7. Facts are cards
Each row of `facts.toml` is a card, `fact-<kind>-<n>`, found by `find` and
opened by `card`. Facts are still written with `stack facts`.

### 8. One rule for who may read a card
A card in a person's own bucket is read only when that person is the whole
audience; the family's bucket is read by everyone. The rule lives in one
function, every read operation takes the audience, and the curator applies it
when it compiles a view: a view is made only from the cards its readers may
read, and its `derived_from` says which those were. The CLI without an
audience is the admin's and reads everything.

**Who a person is, is not private.** `GET /people` names every person card
and its short profile (other names, account, description) to each audience,
wherever the card lies. A room has to know who a name means. The card's text
and every other card in a person's own bucket keep the rule above.

**The agent never chooses its audience.** The agent's runtime sets it from
the room the turn belongs to: the room's members, bots excluded. The model
cannot leave it out or change it, and a read the agent makes never goes out
without one. A prompt that asks the model to keep something private is not
the rule; the code is.

**Two buckets, stated as a limit.** Where a card is filed follows the same
membership: one person in the room files into that person's bucket, two or
more into the family's. A room with two of five people (the parents' room)
therefore files for everyone, and the children's agent can read it. The user
guide says so. Narrower audiences (a card readable only by the people of its
room) can come later without losing anything: the room each card was filed
from is in the Matrix timeline, so a reprocess can rebuild them.

### 9. Writes stay as they are
Capture, the list verbs, `write`, `person add` and the diary compile keep
their commands. Every change is the person's commit (ADR-015).

### 10. Sources plug in as cards
A source (a chat room, the diary room, email, Paperless) delivers cards to
the vault through the front door. A document is the one source whose content
lives elsewhere: its card holds the summary, the correspondent, the link
and the document's text, and `docs show` reads the document from Paperless
for the admin. Reading never needs to
know which source a card came from.

## Order
1. `card_id` on every card, one card per thing (§3): the writers, the
   migration, `former_card_ids` and its redirects, `/go/<card_id>`. The
   migration is the one ADR-017 needs for links and person ids; both run as
   one. Until then the graph names cards by the rule in `stack.cards`.
2. The audience rule in one function; `history` and `list show` take it, and
   the agent's runtime sets it.
3. The curator compiles views from readable cards only, with
   `derived_from`, and compiles a view again when one of its cards is
   pushed, in two speeds (§5).
4. Ontology terms in `find`.
5. Facts as cards.
6. `search`, `topic` and `person show` onto the interface; the old commands
   point at the new ones for one release.

Steps 1 to 3 are the base of 0.5, step 4 follows when there is time, steps 5
and 6 come after 0.5. Steps 1 to 3 change no command's output for the admin.
Step 3 changes views: a person's view loses what it quoted from someone
else's bucket.

**The card browser comes first and checks each step.** Core's tools server
shows the card graph on the server Mac (#257), and the same graph answers as
JSON through the cards API and `memory card`. It reports what the steps are
meant to remove: cards without a `card_id`, two files with one id, a thing
that is two cards, links to nothing. The admin reads it in the browser, an
agent reads it as JSON, and a step is done when its report is empty on the
test instance. It is also the first surface built on renderers (§4): its
HTML layout per card type is where they start.

## Consequences
- One place to make reading faster. The graph is built from the files and the
  whole git log on each call (1.4 s at 10,000 cards); an index can be added
  behind the interface later, for every reader at once.
- Agents learn four read commands instead of eight, and the same commands the
  admin uses.
- Privacy holds for every reader, not only the one that passes `--audience`.
  It holds for the agent only where the runtime can name the room of a turn.
- Removing `search`, `topic` and `person show` is a breaking change for
  scripts that call them; they keep working for one release.

## Considered
- **A search index (SQLite FTS) next to the files.** Faster, and a second copy
  of the truth that can go stale (the reason `stack.cards` scans). Deferred
  until the scan is too slow for a real family.
- **Embeddings in `find`.** With the graph, the best in the retrieval
  benchmark (12 of 13 German questions, 13 of 13 English), at 125 ms and a
  model per call. An option of `find` once step 4 is in;
  measured first against ontology terms, which cost nothing.

## Open
- Whether `ask` stays a memory command or becomes a skill of the agent.
- How a person's view is compiled for that person alone, from their own
  bucket, once step 3 leaves it with the family's cards only.
- How the wiki uses the renderers. It is rendered by Quartz, in TypeScript;
  most likely the curator writes the rendered cards into the views.
- Whether a correction to a document card (its date, its correspondent) also
  goes to Paperless through the archivist, so the two agree.

## Update 2026-11-23: the agent reads for the people in its room

### Which commands read for an audience?

More `memory` commands take `--audience` now: `search`, `person show`,
`history`, every `list` verb and `topic`. They use the same rule as `find`,
`card` and `links`.

- A person's page (`<id>/about.md`) is read for that person alone. The same
  applies to the lists and the topic pages in a person's folder.
- `history` shows a change only when the audience may read every file that
  the change touched. The reason is that the subject of a commit names the
  card.
- `history` answers a scope that the audience may not read as a scope that
  does not exist.
- A list change replies with what it changed. Because of this, it refuses a
  list that the audience may not read. The refusal names none of its items.
- Nobody may read a path with a `.`, `..` or empty segment, for example
  `family/../marge/x.md`. The reason is that the rule takes the first folder
  of the path as the folder that the path means.
- The name of a new list is unique over all folders. A taken name gets the
  same refusal for a shared list and for a private list.

`lookup` (the ontology), `correspondents` (the shared folder) and `capture`
read no person's own card. For this reason, they take no audience.

### Which commands may the agent run?

One table in `stack.agent_audience` names each `memory` command and each
`docs` command that the agent may run:

| List | What its commands read |
|---|---|
| `AUDIENCE_COMMANDS` | Only what the audience may read |
| `NO_PRIVATE_READS` | No person's own card |

The host API refuses a `memory` or `docs` command that is in neither list.
It also refuses such a command when the admin's `[agent] allow` names it,
because the command would read every card. A test compares the allowlist of
the API with the table.

Three limits follow from the table:

- The agent does not run `docs show`, because Paperless has one account for
  the stack. That account gives the document of any person in any room. The
  card of a document holds its text, and `memory card` reads the card for
  the audience. `memory source` reads a document's pages, and `memory look`
  shows them. Both do so only through a card that the audience may read.
- The API refuses `memory topic rename` with an audience, because its plan
  names every file that it moves.
- A reminder runs no command of `AUDIENCE_COMMANDS`. The reason is that the
  scheduler runs the reminder later as the admin, without the people in the
  room.

### How does a read get the people in the room?

The model must not choose the audience of a read. For this reason, the
runtime signs the audience with a key that the model's shell cannot read:

1. The runtime gets the people in the room of a message from the Matrix
   client.
2. For each command of the turn, the runtime signs these people. This
   applies to the commands of a tool and of the exec tool.
3. The signature is HMAC-SHA256 over the people and an expiry two minutes
   ahead. Its key is the agent's audience key, a secret of the agent
   stacklet.
4. The host API checks the signature with the same key. Then it adds the
   signed people as `--audience` to each memory read
   (`stack.agent_audience`).

The host API refuses a memory read in these cases:

- No people are known.
- The model's shell set the people itself.
- The people changed after the signature.
- The signature expired.
- The agent's command line names an audience itself.

The exec tool builds the environment of a command from an allowlist. The key
is not on that allowlist. Because of this, the model's shell cannot sign
people of its choice.

The commands that the admin runs on the Mac do not go through the API. They
keep the view that reads every card.

### What may the exec shell run?

The exec shell runs only plain `stack` lines. A **plain `stack` line** is
`stack`, then words and quoted text. Outside quotes, it has none of these:
`$`, a backquote, a redirection, a pipe, `;`, `&` or a wildcard. The exec
guard of nanobot refuses every other line.

Because of this, the shell cannot read the key in the runtime's environment
(`/proc/1/environ`). It cannot read the signature of a command, and it
cannot run Python code that signs. The file tools of nanobot stay in the
agent's workspace, which holds neither the key nor a signature.

### How does the agent delete a list with open items?

The agent deletes a list with open items only after the person said yes:

1. The agent's `list_edit` tool asks first.
2. After a yes in a later message, the tool signs a confirmation for that
   one list (`stack.agent_confirm`). It uses the same key. The confirmation
   is valid for one minute.
3. The host API runs `memory list delete` with `--yes` only with that
   confirmation. This applies to each spelling of `--yes` that the list
   command accepts.

The shell cannot make a confirmation, because the key is not in its
environment. A reminder never runs such a delete, because the scheduler runs
it later without a person's yes.

The API reads each line of the agent as the command reads it
(`stack.plugins.plugin_words`). Because of this, a `--json` between the
words of the command does not hide anything from these rules.

### How does a chat stay in its room?

What a person says in one chat stays in that chat. nanobot keeps each chat
in its own session, outside the workspace. The runtime writes nothing into
the workspace that holds more than one chat:

- no shared history of summaries;
- no file from `write_file`, `edit_file` or `apply_patch`, except a memory
  page through the memory store.

The file tools and the message tools of a chat reach only the attachments of
that chat. Earlier releases left a shared history in the workspace. Each
start moves that history to `chat-archive/` in the agent's data. The move
deletes nothing.

### Why is the memory not mounted into the agent?

No part of the memory is mounted into the agent's container. The file tools
of nanobot (`read_file`, `grep`, `find_files`, `list_dir`) and its exec
shell read every file in the container. They do not apply the audience rule.
A mounted memory would give each room the own notes of every person.

For this reason, the agent reads the memory only through the commands above.
Its brief for each turn reads the same way, for the people in the room. A
person's own page is in the brief only in that person's own chat.
