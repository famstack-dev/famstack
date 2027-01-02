# Memory Reference

This file describes the memory stacklet's internals:

- card ids and the card graph;
- the texts that the AI writes for the memory pages;
- card edits and refiling a note;
- the curator's API.

The memory format (card types, fields and links) is in
[memory-format.md](memory-format.md). The stacklet contract is in [stack-reference.md](stack-reference.md). Core's
pages and configuration are in [core-reference.md](core-reference.md).

## What does the stack add to the memory format?

The memory format has a document of its own: [memory-format.md](memory-format.md). It describes these things for
anyone who reads a memory without the stack:

- what a card is, the card types and their fields;
- a note's sources and sidecar;
- media, views and the folder layout.

The JSON Schemas in `stacklets/memory/schemas/` define the format. This file describes what the stack provides around
that format:

- ids, links and lookups;
- the migrations that brought older files to the format;
- the interfaces that read and change cards.

---

## How does the stack find a card?

A card's path is not a stable name. Thus anything that refers to a card from outside it finds the card by an id: a
`/go/` link, a correction, the agent. A stored path is only a hint.

### Which ids name a card?

Every card carries a [`card_id`](#every-card-carries-a-card_id). Before every card carried one, each type was found by
an id of its own. Those links still resolve:

| Type | Card id | Link |
|---|---|---|
| document | `paperless_id` | `/go/docs/<paperless_id>`. It opens the document's card, or Paperless when no card has the number. |
| note, bookmark | `capture_id`: the event id of the message it was filed from | `/go/capture/<capture_id>`, opens the card's page |
| email thread | `resource`: the `mid:` URI of the thread's first message | none yet |
| diary card | `entry_id` | `/go/diary/<entry_id>`, opens the card's page |
| person | the file name, `<bucket>/people/<id>.md` | `/go/person/<slug>` |
| topic | its folder, `<bucket>/<slug>/`, whose card is `topic.md` | `/go/topic/<slug>` |
| list | none yet: its file name is its name | `/go/list/<slug>`, opens the list's card page: the family's list of that name, else a person's own |
| list archive | `<list>/<YYYY-MM>`, from `<bucket>/lists/archive/<list>/<YYYY-MM>.md`. It is part of its list. | none |
| correspondent | `slug`, else its file name, `<shared>/correspondents/<slug>.md` | none yet |
| note, bookmark written by hand | its file name (no message to name it by) | none |
| a navigation page (`README.md`, `index.md`) | none: it is no card | none |

Any card opens at `/go/card/<card_id>`.

### Every card carries a `card_id`

Every card carries a `card_id` (ADR-016). Its form is in [memory-format.md](memory-format.md#the-card-id).

- `stack.cards.new_card_id` makes the id for every writer.
- A writer that rebuilds a card from its source keeps the id that the file has.
- `stack.cards.with_card_id` gives an id to a file that has none. Migration `memory/0002` did so for the cards that
  were already there.
- The curator gives an id to each file that is pushed without one, or with an id that another file carries. The file
  that was first committed later gets the new id.
- Readers take the id from `stack.cards.card_id_from`.

### How does the card graph name a card?

The **card graph** is behind `stack memory find`, `card` and `links`, and the cards API. It reads its cards from the
vault only (ADR-016). It never finds or opens a navigation page as a card.

- A card is named by its `card_id` when it has one (`stack.cards.card_ref`).
- A card without one is named by the rule in the [table above](#which-ids-name-a-card) (`card_name`). That name still
  opens a card that got an id since.
- Every link that the graph draws names the card it reaches by its id.
- `card_kind` tells a list archive and a navigation page from the rest.

**Topics and buckets.** A topic is a folder of one bucket. A card belongs to the topic of the folder that it is filed
in, in its own bucket. A list's archive belongs to the list beside it. A slug in a card's `topics` is looked for in its
own bucket first.

Some buckets share a name from before card ids. For example, the family's camping folder and Homer's were both
`topic/camping`. Such a name opens the card whose id it spells, `topic-camping`.

### What do the commands read?

Every reading command of the memory takes its answer from the vault (`<data>/memory/vault`), where the cards are. The
agent's container mounts no file of the memory. It reads the [cards API](#what-does-the-cards-api-say-of-a-list).

| Command | Prints |
|---|---|
| `stack memory search`, `ask` | The cards that hold the words, or an answer from them |
| `stack memory topic` | The path of each topic card, `<bucket>/<id>/topic.md`. An older memory can have `<bucket>/<id>/about.md`. |
| `stack memory topic <name>` | The topic's card and its links. The name is an id, `<bucket>/<id>`, or an id from before a rename. |
| `stack memory person show <name>` | The person's card and its links. The name is any name that the person goes by. |
| `stack memory source ask <id> "<question>"` | An answer from the card's document with quotes and pages, or only the pages that fit the question |
| `stack memory look <id> [<n>]` | The n-th picture of the card, for the agent's model |

`stack memory source ask` reads the document's PDF from Paperless and stores nothing. It opens a document only for a card
that the archivist filed from it. The memory's git history decides this: the archivist's account committed the card, and
the commit's `Paperless-Id` trailer is the card's `paperless_id`. A card that a person or the agent wrote opens no
document, whatever its number, folder and file name are. For such a card the command says "This card has no document."

The model answers only with the large memory profile (32 GB) and a model other than the light one. On every other Mac the
command shows the pages that fit. The model reads the document in the bot runner, through tools that only read.

The code checks each quote: "checked" means that the quote stands on its page. The answer's own words are not checked.
The bot runner answers one question at a time, and a question ends after 90 seconds at most. The JSON fields are in the header of
`stacklets/docs/bot/questions/__init__.py`.

`stack memory look` shows a photo of the card, or a page of its document. `n` counts from 1.

- A card that the archivist filed from a document has the pages of that document. The rule is the one of
  `stack memory source ask`. Such a card's own photos are not counted.
- Every other card has the photos in its text. The embedded ones come first, in the order of the text. The ones that the
  text only links follow, by path. A photo and its small copy are one picture.
- The command reads a photo only inside the media store, and only up to 15 MB.

The first line of the output is `look-picture: <type>;base64,<bytes>`. The card's line and "Picture n of m." follow. The
agent takes the first line off and shows the model the picture after the command's result
(`stacklets/agent/familiar/toolbox/pictures.py`). It makes the picture smaller first. One turn has at most three looks.
A model that cannot see pictures gets a note in place of the picture.

With `--audience`, a command names only the cards that all these people may read. A topic that they may not read
answers as an unknown topic, also by an id that it had before.

**Which cards are about a person?** A card is about a person when its `persons` names them or when it links their person
card. Every card in the person's own folder is about them too. `memory/graph.py` holds this rule (`is_about`).

### What does `/go/card/<card_id>` open?

`/go/card/<card_id>` opens any card on its page, `/card/<card_id>`. `stack memory card <id>` prints this link on its
`open:` line when the stack has a home address. The page is read only, on every device of the home
network (see [core-reference.md](core-reference.md#what-does-a-card-page-show)).

**Where bots post it.** Bots post the link wherever they link a card: a filing reply, a search hit, the reply to an
edit (`go_card`). For a card that has no id yet, they fall back to the link of the kind.

**One answer at both addresses.** `/go/card/<card_id>` goes straight to `/card/<card_id>`. The page decides which card
the id names. Thus a card id has one answer at both addresses.

**The older links.** The links in the [table above](#which-ids-name-a-card) keep resolving. A link that names one card
by another id opens the card's page at its id, in one redirect. These links are of that kind:

- `/go/capture/...`;
- `/go/diary/...`;
- `/go/docs/<paperless_id>`, when a document card has that number;
- `/go/list/<slug>`.

**A page of a document.** `/go/card/<card_id>/page/<n>?q=<quote>` opens [that page](core-reference.md#how-does-a-page-of-a-document-open)
with the quote marked.

A link to a topic opens the topic's memory page, and its `todo` link opens the list named after it. The link is
`/go/topic/<slug>` for a shared topic and `/go/topic/<member>/<slug>` for a person's own. An id that the topic had
before a rename opens the topic. A shared folder without a topic card, or without that list, opens `/memory`. A person's
own topic that the device may not read is a 404, as an unknown topic is.

A person's link (`/go/person/<slug>`) opens their memory page. The link `/go/topic/diary` is the exception, because it
opens the diary's page, `/memory/diary`.

**Lists.** A list's name with `*`, `?` or `[` in it names no list. A list's page shows these things:

- its sections with their items;
- an item ticked today, with who ticked it;
- its months in the archive.

**Errors.** These requests do not open a card:

| Case | Answer |
|---|---|
| The memory is not set up | A card link and a card's page answer 404, with a page that says so and links `/setup`. `/go/docs/<paperless_id>` then opens Paperless. |
| `/go/<card_id>` without `card/` | 404, because every link names its kind |

### What happens when a card's id changes?

A card whose id changes keeps the old one. A card that becomes another type is a new card with a new id. It lists the
ids that it had in `former_card_ids`, in the same commit. Every writer uses `stack.cards.card_identity` for this. Thus
a rebuild keeps both fields.

A former id still opens the card:

- `/go/card/<former id>` opens the card.
- `stack memory card <former id>` shows the card and says which id it was asked for.
- The card graph opens the card by a former id too (`stack memory links`, the cards API's `/card/` and `/links/`).
  The exception: another card carries that id as its own now.

The case today is a photo filed as a bookmark and refiled as a note (migration `docs/0001`).

### What does a removed card answer?

A card that was removed answers as gone. When no card carries an id, `stack.cards.lookup.removal_of` reads the memory
repo's history. It looks for the newest commit that deleted a file with that `card_id`.

| Case | Answer |
|---|---|
| A removed card, at `/card/<card_id>` and so at its link `/go/card/<card_id>` | 410, with a page that says who removed it and on which day |
| A removed card, in `stack memory card`, for an audience that could have read it | The same: who removed it and on which day |
| An id that no card ever carried | 404 |

The page does not show the commit's subject, because the subject can carry the title.

Core's tools server reads the memory repo read-only for this, with git in its image. It finds the cards themselves
through the memory's cards API. Opening a link writes nothing.

### Where are the lookups?

`stack.cards` lists the kinds found by id in the vault (`CARD_ID_FIELDS`). The lookups are in `stack.cards.lookup`:

| Function | Finds a card by |
|---|---|
| `find_card` | the id of a kind |
| `find_document` | a document's `paperless_id` |
| `find_by_card_id` | a `card_id`, or a former one |

The lookups scan the frontmatter of a copy of the vault, with no index that can go stale. For an id that no card
carries, they answer None and do not guess. Each reader runs them over the copy that it reads from:

- Core's tools server uses its read-only mount of the vault. Thus a `/go/` link opens a card that is there, and answers 404 otherwise.
- The archivist uses its own mount, before it applies a correction to a capture. While that copy has not caught up, it
  falls back to the path that the filing message recorded.

---

## What does the stack write into a card?

### How does a record link the cards it names?

A record links the cards it names (ADR-017 §3, §4, §10). `stack.cards.links` holds the rules:

- `persons` holds declared person ids.
- The meta block's links are derived from `persons`.
- The correspondent's card and the topic's card are written the first time a record names them, and never rewritten.

The archivist writes a correspondent's card with the classifier's `correspondent_aliases`. Paperless keeps its own
person tags.

**Links in the graph.** The graph links a record to the people that its `persons` names, by id or by any name that they
go by.

**The diary.** The diary compile resolves the names that the model read to declared people
(`stack.cards.links.About`). It leaves a name that nobody goes by off the card, and logs it.

**Migrations.** The same rules brought the files written before to the same shape:

| Migration | What it did |
|---|---|
| `memory/0003` | People by id. `Person:` tags dropped. Links to a document that moved since, found by its Paperless id. |
| `memory/0004` | The cards of correspondents and topics |
| `memory/0007` | The diary cards that the compile still owned, signed again (`stack.cards.links.persons_by_id`). A diary card that a person changed kept its names. |
| `memory/0009` | A correspondent written by hand that named itself in `canonical` gets that name as its `title`. |
| `memory/0011` | The cards of an instance older than 0.3.0-beta.2 into the format, because the earlier migrations read them wrongly or skip them |
| `memory/0015` | The texts that people wrote on the pages of the former wiki, saved as notes for the same readers |

### How does a card tag a topic?

A card tags a topic by its id (ADR-017 §4). `stack.tags` holds the rule:

- A topic's id is written as the id. A topic's label in any of the ontology's languages is written as the id too.
- Case and spacing do not matter.
- Anything else is lowercased, with hyphens between its words.

The archivist writes every record's tags through this rule. It slugs a tag that it cannot read: `Moe's` becomes
`moe-s`. The diary compile does the same.

| Migration | What it did |
|---|---|
| `memory/0005` | Brought the files written before to the same shape. It left a tag that it cannot read as it is, and named it. |
| `memory/0010` | Brought the diary cards, which had held the topic's label. It signed them again where the compile still owned them, and left a person's card unsigned. |
| `memory/0013` | Took a person's private topic id off every card outside that person's bucket. Earlier runs of 0005, 0010 and 0011 read the topics of every bucket, and these migrations now read the topics of the card's place. A tag that a person added by hand stays, and the migration names the card. |

The label that a reader sees comes from the ontology in the instance's language. The card browser shows it.
`stack memory find`, memory search and the memory pages find a topic by its id and by its label in every language.

### What sets a card's `kind`?

A card's `kind` is one of its type's kinds (ADR-017 §6, `stack.cards.CARD_KINDS`).

- The nightly move writes `kind: archive` on every list archive that it adds to (`stack.lists.as_archive`).
- The diary compile writes a diary card's `kind`.
- `memory/0006` gave the files written before their `kind`.

The renderer shows an archive's lines without a checkbox.

A diary card holds no digest line. The compile rebuilds it from its messages and applies the changes of its record
(ADR-027). `memory/0014` gave each card that a person changed one change with its fields, and took the `digest` line
off every diary card. The older migrations still read the digest, because they run before 0014.

### What is a note's sidecar?

A note is its card and its sidecar (ADR-018, `stack.cards.sources`). The format is in
[memory-format.md](memory-format.md#a-notes-sources).

**What the sidecar records.** The sidecar's `made.code_commit` is `STACK_COMMIT`. Its template hashes are
`prompt_template` and `conversation_template`, the hash of the correction's prompts (`correction_template` on older cards).
A note of a group with a photo or a file also has `summary_template`, the prompt that summed up the whole group.
Each hashes a prompt's skeleton, with a fixed
placeholder for every value that varies per call. Thus a hash changes with a template's wording, never with the day or
the note.

**How a card is corrected.** A card with corrections is corrected in three steps (`stack.filing.correction.split`).
Corrections are replies or `--msg`. Every kind of card uses the same steps: a note, a photo, a bookmark and a document.

1. **Extract.** The model gets the card's title, tags, persons, date and text, and the replies in time order. It
   answers only what the replies change: people to add and remove, a new title, a new date, tags to add and remove,
   and each wrong fact in the text as an old and a new value.
2. **Apply.** Plain code applies the answer to the card's fields. A field that the answer does not name keeps its
   value.
3. **Rewrite.** The model writes the text again only when a reply says that a fact in it is wrong. It gets the text,
   the replies and the changed values.

The text is a note's clean version, or the summary of a photo, a bookmark or a document. A photo and a bookmark are
corrected in place: the photo or the page is not read again. A question or a reply that confirms the card changes
nothing. A person's edits of a note's clean version are part of the text that the card shows, and they ask no model.

The code applies the answer with one guard for tags and people (`stack.filing.correction.changes`):

| Field | After the correction |
|---|---|
| title | The new title that a reply asks for. Otherwise the card's title, with each changed value replaced ("Barts Zelt" becomes "Lisas Zelt"). |
| date | The new date that a reply gives. Otherwise unchanged. |
| tags | The model's additions. A tag goes only when the correction names it by one of its names. |
| persons | The model's additions and explicit removals, when the correction names a person or its writer ("only me", "Bart too"). Otherwise unchanged. |

`me`, `mine` and their German forms name the writer. A person that the person files do not hold is not added, and
the reply names that person. An answer that is not a JSON object changes nothing, and neither does an empty new
text. The reply then says that the answer could not be read.

A rewritten note text is checked by the first filing's rule, without the values that a correction replaced
(`stack.filing.clean_words.kept_rebuilt`). A text that the check refuses keeps the text that the card shows, with
the edits of people.

A note in a topic with a list also gets the list in the request. The model then answers `action_items`: the to-dos
that the events add. An item is kept only when a correction holds one of its words with four letters or more. The
reason is that a wrong item on a list is worse than a missing item.

The list's merge adds the items of a record once. It adds an item only when the list does not hold it, open or done.
On a refile it adds none when the list already holds items from that record. A correction never removes an item
from the list. `stack memory reprocess` asks for no to-dos, because `--apply` writes only the card.

**How a note is written.** These surfaces write the card and the sidecar in one commit. They write through
[the curator](#the-memory-has-one-writer-the-curator), the memory's one writer:

- filing;
- a correction in the chat;
- `stack memory reprocess --apply`.

A refile reads the sources, never the interpretation, and appends to them.

**How a note is found.** A note is found by a source's id (`stack.cards.lookup.find_by_source_id`, through
`find_card("capture", …)`). Thus a correction to a chat message finds its note.

**Older notes.** Migration `memory/0008` converts every note filed before, photo notes included. It does so in one
commit and without a model call:

- The old sections become quotes.
- The fields move into the sidecar.
- Three things are kept, marked `reconstructed` and named:
  - a reply's missing time and id;
  - a photo that the media store has no record of;
  - words that carry prompt text.

### How is a card shown?

A card type has one renderer, and it writes markdown (ADR-016 §4, `stack.card_render`). `render(fields, body)` gives
three things:

- the card's title;
- one line of the facts that matter for its type;
- its body: the type's own sections, then the person's own words, quoted, then the replies.

Each field appears once:

- The heading, the meta block under it (`> **About** …`) and `Person:` tags are not shown.
- People are shown by name. `names` maps an id to a name.
- Due dates keep the form that the files write (`📅 2026-10-15`).
- The briefing callout becomes the card's summary, its facts and its to-dos. The to-dos are under one label in the
  household's language.

| Type | Line of facts | Body |
|---|---|---|
| `document` | date · people · correspondent · `document_type` · a link `#<paperless_id>` to the `resource` | summary, facts, to-dos, the document's text |
| `note`, `bookmark` | date · people (· the site, for a bookmark) | summary, facts, to-dos, media, then the paste and the caption, then the replies. A note filed from a person's words has the clean version of them instead of a summary, facts and to-dos. |
| `diary` | date · people · 🎤, 📷, 🎬 or 📎 for its `kind` | summary, facts, media, quotes, then the transcript or text, then the replies |
| `email` | date · people | each message under its heading (day and sender): summary, to-dos, its words |
| `list` | `kind` | the description, then the items as the file writes them. An archive's items have no checkbox. |
| `person`, `correspondent`, `topic` | other names · `@account` | what the family wrote |
| any other | none | the fields as a list, then the body |

Every surface shows that markdown:

| Surface | How it shows the card |
|---|---|
| `stack memory card` | Prints it. With `--json`, it returns it in `rendered`. |
| The cards API | Returns it in `rendered`. |
| The card browser | Shows it as the card's body. |
| The archivist | Its filing, capture and diary replies and its search hits show the card through it. |
| The chat | `stack.card_render.for_chat` turns media into a link. It turns a link into the memory repo into its label. The reason: the chat shows neither. |

The renderer reads the file and never changes it.

### What does the cards API say of a list?

The line of a list in `/find` has two more fields than the line of another card:

| Field | What it holds |
|---|---|
| `topics` | The ids of the topics that the list serves, as its frontmatter names them |
| `open_items` | How many of its items are open |

The agent reads them for its brief. The brief names the topic of a room and the topic's lists with open items. Each of
these requests carries the people in the room as its audience. The API leaves out what they may not all read.

### How does the cards API serve media?

The cards API serves the media archive (`<data>/memory/media`) at `/media/<path>`. The archive holds the photos and
recordings that cards embed (`![[/media/2026/10/<event id>.png]]`).

- A request needs a token ([the tokens](#which-token-does-a-request-need)). Without one it gets 401, also for a file
  that does not exist.
- A file goes only to an audience that may read a card that embeds or links it.
- With the write token and no audience, the admin reads every file.
- A browser has no token. Core reads the file for the paired device
  ([how the pages read the memory](core-reference.md#how-do-the-pages-read-the-memory)).
- Paths with `..` and anything outside the archive are refused.
- Images, audio, video and PDFs are sent as what they are. Any other file is sent as a download.

Each card in a list (`/find`) names in `media` the archive's files that it embeds or links. Thus a page can mark a note
made from a file without a read of the whole card. A card's page reads the `.json` that the archive keeps beside a file,
for the file's name, type and size.

---

## When does the curator write the AI boxes?

An **AI box** is a short text that the AI writes on a memory page, such as the top of a diary month
(`stacklets/memory/aibox/`). Everything else on a memory page is read from the cards when the page opens. famstack
compiles no pages (ADR-028).

A question to the agent uses the same AI server. Therefore the curator writes the due boxes in two quiet moments only:

- **The quiet period.** The memory has stood still for `wiki_rebuild_quiet_secs` (180 seconds). A burst of filings
  costs one writing.
- **The night.** The curator writes the boxes at `wiki_nightly`, after the lists' archive and the diary. With
  `wiki_nightly` empty, only the quiet period writes boxes.

The curator writes one box at a time. In the quiet period, a new filing stops the writer after the current box. The
other boxes wait for the next quiet period. The night does not start while the quiet period writes.

A box with no new entry since its last writing makes no call.

A box is dropped with its conversation in two cases:

- One of its entries is changed, deleted or replied to.
- Its month has fewer entries than the minimum.

The page then shows no box until the writer writes it again. An instance without an AI drops boxes in the same way. A
writing that fails keeps the text that is kept at that time. It starts again with the next filing or the night.

### Where are the texts kept?

The curator keeps the box texts and their conversations in `boxes.json`. The file is in `~/famstack-data/memory/aibox/`,
which the curator's container reads as `AIBOX_STATE_DIR`. Forgejo holds no copy, because the folder is outside the
vault. Deleting the memory's data folder deletes the texts, and the curator then writes the boxes again.
`BoxStore.open()` in `aibox/store.py` is the only code that names the file.

### How does the curator learn of a push?

Forgejo tells the curator of each push to `family/memory` through a webhook. The webhook goes to
`http://stack-memory-curator:8090/push` (the cards API). `stack up memory` adds the webhook once. The code stacklet
allows webhooks to this one host (`FORGEJO__webhook__ALLOWED_HOST_LIST`). The poll stays as the fallback.

---

## How does a card change?

A card changes through one endpoint (`stacklets/memory/card_edit.py`). Every surface that changes an existing card is
a client of it: `stack memory card edit`, the card browser later, and the agent through the command. None of them
validates or commits on its own.

The memory stacklet serves the endpoint on the cards API. Core passes it on at `/cards/api/cards/<card_id>` on
`127.0.0.1:42002`. Core forwards the request's `Authorization`, `Content-Type`, `If-Match`, `Famstack-Actor`,
`Famstack-Audience` and `Accept` headers. Core adds no token to these requests.

| Request | What it does |
|---|---|
| `GET /cards/<card_id>` | The card as `{"card_id", "path", "fields", "body", "rendered"}`, with its version as the `ETag`. With `Accept: text/markdown`, the file itself. |
| `PATCH /cards/<card_id>` | `application/merge-patch+json` (RFC 7396) on `{"fields": ...}`. A `null` removes a field. A list is sent whole. |
| `POST /cards/<card_id>/items` | One change to one item of a list: `{"op": "tick" or "untick" or "rename", "index", "text", "to"}` or `{"op": "add", "text", "section"}`. `index` is the item's place in the list, counted from 0. |

The items route needs the same three headers. `If-Match` is the version the page read. On that version, `index` names the item. On a newer version, the item at `index` is changed only when its words are still `text`. Otherwise the answer is 412, and nothing is written.

The commit's subject comes from `stack.cards.list_edit.change_subject`, the same as for `stack memory list`. It names the person, the change and the list:

| `op` | Subject |
|---|---|
| `tick` | `chore(lists): lisa ticked off Milk on Groceries` |
| `untick` | `chore(lists): lisa reopened Milk on Groceries` |
| `rename` | `chore(lists): lisa changed Apples to Apples, green on Groceries` |
| `add` | `chore(lists): lisa added Butter to Groceries` |

A change that changes nothing makes no commit. An `index` outside the list answers 422. A card that is not a list answers 409. An `add` of an item that is open already answers 409, and nothing is written.

`stack memory list` names an item by its words instead. The [lists API](#how-does-a-list-change-through-the-lists-api) changes the items: `add`, `move`, `tick`, `untick` and `remove`. The command chooses the items itself (`stack.cards.list_pick`) for a `reset` and for `--private`. It also does so for an `untick`, a `remove` and a whole-list `tick` on a calendar. It makes an `add` itself with `--due`, `--for` or `--private`, and every `add` to a calendar.

A `tick` or an `untick` changes the items that are named clearly. The answer names the choices for a name that fits several items. With `--json`, the message is in `unclear`. When every name is unclear, the command fails and nothing changes.

A `remove` takes only the exact name of an item, in any case. With an unclear or an unknown name, it removes nothing.

A calendar entry needs no exact name. When the command names the calendar, any part of the entry's name is enough: `stack memory list remove calendar Dent`. Without the calendar, the name needs at least a whole word of the entry or the end of one: `stack memory list remove Dentist`.

With `--all`, a name means every item it fits: `stack memory list tick groceries yogurt --all`. A list without items means every open item: `stack memory list tick groceries --all`. For `untick`, it means every ticked item.

Without a list, `stack memory list tick --all` works only when one list has open items. Calendars do not count. Otherwise the command names the lists and changes nothing.

The endpoint turns the patch into one change of the card's record (ADR-027). It writes the card and the sidecar in one commit.

### What does a change need?

A change needs three headers. A `PATCH` body may also hold `"via": "page"`. The record then names the page as the surface of the change. Without it, the record names `command`.

| Header | Value |
|---|---|
| `Authorization` | `Bearer <memory__CARDS_WRITE_TOKEN>`. Memory generates this secret. The curator checks it. The host CLI, the bot runner and core's tools server send it. In the tools server, only `memory_ui/editing/memory_write.py` reads it. |
| `If-Match` | The `ETag` that the change was made on. The `ETag` is the file's git blob id, which Forgejo calls its `sha`. |
| `Famstack-Actor` | A declared person with an account |

### What does the endpoint do?

1. It reads the file as the curator's clone holds it.
2. It reads the card's record, the sidecar beside the card.
3. It turns the patch into one change: the operations that take the card's fields to the patched fields.
4. It checks the fields that the change names against the type's JSON Schema (`stacklets/memory/schemas/cards/`). A problem in another field does not refuse the change.
5. It applies the change with `stack.cards.record.apply` and writes it into the card with `stack.cards.fields.with_fields`. That derives the meta block's `**About**` links from `persons`, and the title heading from `title`.
6. It commits the card and the record in one commit through the card store, with the person as author (see
   [the curator](#the-memory-has-one-writer-the-curator)).

The commit's subject is `edit: <title>`. The body names each changed field with its new value. A rebuild replays the
change from the record. A change that changes nothing makes no commit and no record entry.

A person changes fields, with `PATCH`, and nothing else. Only `stack memory reprocess --apply` writes a whole card. It
writes the card and the sidecar in one commit. It writes through the curator's API, not through this endpoint.

### What does the endpoint answer?

| Status | Meaning |
|---|---|
| `200` | The card and its new `ETag` |
| `401` | No write token. A read needs it too, and a card that does not exist gets the same answer. |
| `404` | No such card |
| `409` | The card is a bookmark, a document or an email. Its record keeps no changes yet: "This card cannot be edited yet." Nothing is written. |
| `412` | The card changed since `If-Match`. Nothing is written. |
| `415` | Another media type |
| `422` | `application/problem+json` (RFC 9457) with `errors`, one `{"pointer", "field", "message", "allowed"}` per field. The causes: a field outside its schema, a field that no schema names, a changed `readOnly` field, or an actor who is no member. |
| `428` | No `If-Match` |
| `503` | The curator has no clone of the memory yet, or there is no Matrix server name to make a person's commit address |

### Where are the schemas checked?

The schemas are checked in two places:

| Where | How |
|---|---|
| The curator's card store, in the curator's container only | It validates every card that it writes with `jsonschema`. For each check it builds the `urn:famstack:vault` resource from the memory repo (`card_schema.py`). |
| The format check, on the host | The host is stdlib-only. Thus it reads the same files with the standard library. `card_fields.py` reads the field names of each card type. `sidecar_schema.py` reads `schemas/sidecar.json` with every keyword that this schema uses, and raises on a keyword that it does not know. |

The `urn:famstack:vault` resource holds three formats:

- `person_id`: the declared people;
- `topic_id`: the ontology and the folders of the topic cards that the readers of the card may read. A card in the shared folder gets the shared topic cards. A card in a person's folder also gets that person's topic cards (`stack.filing.vocabulary`);
- `tag`: a topic id, or a keyword checked as `format: keyword` by `stack.tags.is_tag`.

A test holds the host's reader to the verdict of `jsonschema`.

### How to change a card from the terminal

To change a card, run:

```
stack memory card edit <card_id> --set f=v --add f=v --remove f[=v] --as <person>
```

The command reads the card and its `ETag` through core's door. It builds the merge patch and sends it. `--add` and
`--remove` change a list, which is sent whole. `--remove f` removes the field. The command prints the change, or each
refused field with what it may hold.

---

## How does a list change through the lists API?

The lists API (`stacklets/memory/lists/`) is a part of the curator. It decides which list and which items a name means,
and it commits the change. Its clients are `stack memory list` and the agent's `change_list` tool. They send
one request for each `add`, `move`, `tick`, `untick` or `remove` and show the answer. `stack memory list show` reads the lists from it too.

| Request | What it does |
|---|---|
| `GET /lists` | Every list, with the names of its open items |
| `GET /lists/<name>` | One list: its sections with the open and the ticked items |
| `GET /lists/<name>?history=14` | The same, with what was ticked in the last 14 days |
| `POST /lists/changes` | Changes the named items: `{"action": "tick", "list": "groceries", "items": ["Milk"]}`. `action` is `add`, `move`, `tick`, `untick` or `remove`. |

`<name>` and `list` take a list's slug, its title or `calendar`. Without `list`, the API looks for the items on every
list. The command sends `words` in place of `list` and `items`: `["groceries", "Milk"]`. The API then decides whether the
first word names a list. A field that the API does not know answers 422.

With `"all": true`, a name means every item that it fits on one list. Without names, `all` means the whole list. `except`
then names the items that stay as they are: `{"action": "tick", "list": "groceries", "all": true, "except": ["Bread"]}`.

Each name in `except` must fit exactly one item. Otherwise nothing changes, and the answer has the name in `ambiguous` or
`not_found`. Only a `tick` and an `untick` take `all` and `except`.

`ids` names the items by their handles: `{"action": "tick", "list": "groceries", "ids": ["3fa2c1d0"]}`. A handle is the `id`
of a choice in `ambiguous`. [A handle means one item](#which-item-does-a-handle-mean). Only a `tick` and an `untick` take
`ids`, and they need `list`.

The API answers 422 `bad_request` when a request has both `ids` and another way to choose
items (`items`, `words`, `all`, `except`). An empty handle gets the same answer.

Without a list and without names, `all` means the one list that has items to change. Calendars do not count. With several
such lists, the API answers `needs_list`.

On a calendar, the API makes a move. It also ticks entries by name or by handle. It answers `on_calendar` to the other
changes and writes nothing. The client then runs the command, which changes the calendar itself. When the request names no list, `items` in the
refusal names the dates. The command changes only these, and sends the other names to the API again.

### Where does an added item go?

`{"action": "add", "items": ["Batteries"]}` names no list. The item then goes on the list where it was last bought. The API
looks at the lists that the audience may read, and at their archives. `topic` narrows them to the lists of one topic. An
item that none of these lists has had answers 422 `bad_request`, and nothing is added.

An item keeps the section and the spelling that it had on that list. `section` names another section. A section
that the list does not have answers 422 `bad_request`. A list without sections gets the new heading.

| The name fits | What happens |
|---|---|
| an open item, exactly | The item stays as it is. With `section`, it moves there. |
| a ticked item, exactly or by whole words | The item is open again. "Yogurt" opens "Yogurt plain". |
| several ticked items with different names | None of them opens. The name gets a line of its own. |
| no item | The name gets a line of its own. "Milk" never opens "Buttermilk". |

An item with a day or a person is added by the command, and it always gets a line of its own.

### What does a move do?

`{"action": "move", "list": "groceries", "items": ["Batteries"], "to_list": "hardware"}` moves the item in one commit of both
lists. The item keeps its tick, people, day and links, and the lines indented under it. `section` is its section on the other
list. Without it, the item keeps its own section when the other list has it.

When the other list has an item of that name, the two become one line there. It is open when one of the two was
open. It has the people, links and sub-items of both.

Without `to_list`, the item moves to `section` on its own list. `to_list` can also name a section of that list. A name that is
neither a list nor a section answers 404 `no_list`.

### What does a read of a list answer?

Each list has these fields: `list` (its slug), `title`, `kind`, `path`, `description` and `topics`. In `GET /lists`, a list
also has the names of its open items (`open`) and of its sections (`sections`).

In `GET /lists/<name>`, each of the `sections` has its `open` and its `ticked` items:

| Field of an item | What it holds |
|---|---|
| `name` | The text of the item. It is empty for a checkbox without words. |
| `people`, `called` | The ids of the people it is for, and their names as the list writes them |
| `sources` | The paths of the records that it came from |
| `due`, `on` | The day it is due, and the day it was ticked |
| `line` | Its line in the file. Sort by it to get the order of the file. |

An empty field of an item is left out, except `name`.

`history` takes a number of days from 1 to 9999. Today is the last of these days. The answer then has the ticked items in
`history`. The newest comes first. Each has its `section`. They come from the list and from its archive, because a ticked
item moves to the archive at night.

An item that was ticked by hand can have no day. It is in the history while it is on the list. A calendar has no history.

`sync` says how the curator's clone stands against Forgejo, as `POST /sync` does. A read writes nothing.

To see the history in a terminal, run `stack memory list show groceries --history`, or `--history 30` for 30 days. Without
the option, `show` prints no archived item. The command reads a calendar from the vault itself, and for any other list it
needs core and the curator.

### Which item does a name mean?

For a `remove` and a `move`, a name means only the item with exactly that text. A removed item is gone. Case does not count.
"Milk" never removes "Buttermilk". [An `add` has its own rule](#where-does-an-added-item-go).

For a `tick` and an `untick`, a name means the items at the first level that fits:

1. The exact words. "Milk" is "Milk", also when "Milk 1.5 %" is on the list.
2. Whole words of the item, side by side. "Ice" fits "Ice cream" and never "Rice".
3. The end of a word of the item, for a name of one word with 4 letters or more. "Melon" fits "Watermelon".
4. A near spelling. The words stand side by side as at level 2, but a word of 4 letters or more can be misspelled.
   "Bananna" fits "Bananas". The two words must be alike at a ratio of 0.85 or more, and the item's word also needs
   4 letters. Only the nearest items count.

Case, umlaut spelling and punctuation do not count at these levels.

An `untick` means the ticked items among those that fit. A `tick` and a `remove` mean the open ones. A `remove` takes a
ticked item when no open one has the name.

| The name fits | What happens |
|---|---|
| one item | The item changes. An item that is in the new state already stays as it is, and there is no commit. |
| several items | None of them changes. The answer names them in `ambiguous`. A `tick` or an `untick` still changes the other names. A `remove` or a `move` changes nothing. |
| several items of one list, with `all` | Each of them changes. |
| no item | Nothing changes, also for the other names. The answer has the name in `not_found`. |

### Which item does a handle mean?

A handle means the item with the same text, section, people and due day as when the API gave the handle. Case counts in
the section only. The API looks for it on the named list alone, and never looks at similar names.

| The handle fits | What happens |
|---|---|
| an item | The item changes. A tick and an untick keep the handle. Therefore the same request sent again writes nothing. |
| an item that is written twice | A `tick` ticks each open line of it, and an `untick` opens each ticked one. |
| no item, because someone edited, moved or removed it | Nothing changes, also for the other handles. The answer has the handle in `not_found`. |

### What does a change of a list answer?

| Field | What it holds |
|---|---|
| `changes` | Each item with its `list` and `section`, and what it `was` and is `now`: `open`, `ticked` or `none`. `reason` is `already` for an item that was in the new state. `named` is the spoken name when the item reads otherwise. `from_section` is the section that an item left for another one of the same list. |
| `ambiguous` | Each unclear name with its choices: `name`, `list`, `section` and `id`. `label` tells two choices of the same name apart. |
| `not_found` | The names or the handles that fit no item |
| `without_section` | For an `add`: the new items that are under no heading, when the list has sections. One entry for each list, with `list`, `items` and its `sections`. |
| `said` | The result in one sentence for each list. A move has one sentence for both lists. |
| `after` | Each list that a name reached, as it is now: `list`, `title`, `kind` and `sections`. A calendar shows the days that the change touched. `said` is the list's sentence, and it is empty for the list that a move puts the items on. `path` is its file and `page` its page below `/go`. `changed` says whether it was written, and `pending` whether Forgejo still lacks the commit. |
| `pending` | `true` while Forgejo does not have the commit yet |

An empty field is left out. Each list gets its own commit, and a move is one commit of both lists. The commit is by the person, with the subject from
`stack.cards.list_edit.change_subject`. When the list changed in between, the API reads it again and makes the same
change once more. An `add` and a `move` run again from the start, for the names of that commit.

The API never takes another item for one that is gone. Such a name or handle is in `not_found`.

### Who may use the lists API?

Every request needs a token. The headers say who asks, because a model can write the body.

| Caller | Token | `Famstack-Actor` | `Famstack-Audience` |
|---|---|---|---|
| `stack memory list` | `memory__CARDS_WRITE_TOKEN` | `--as` | `--audience`. Without the option there is no header, and the admin sees every list. |
| the agent | `memory__MEMORY_AGENT_TOKEN` | the person who wrote the message | the people in the room, always |

The agent's token also reads cards ([the tokens](#which-token-does-a-request-need)). The agent gets it only while its
command table has `memory list` (`stacklets/agent/env.py`). A list that the audience may not read does not exist for the caller, and no answer names it.

A refusal is a problem document (RFC 9457) with a `code`:

| Status | `code` | When |
|---|---|---|
| 401 | `unauthorised` | No token, or a change without a person. Also an audience that names nobody, and the agent's token without one. |
| 403 | `not_in_room` | The person is not in the audience |
| 404 | `no_list` | No list has that name, or `to_list` is neither a list nor a section. `lists` names the lists to choose from. |
| 412 | `changed` | The list changed twice while the change was made |
| 422 | `bad_request`, `refused` | A field does not fit, or the card store refused the write |
| 422 | `broken_list` | The file with this name is no list. `detail` says what is wrong. |
| 422 | `needs_list` | `all` names no list, and several lists have items to change. `lists` names them. |
| 422 | `on_calendar` | The command makes this change of a calendar. Without `list`, `items` names the dates. |
| 500 | `failed` | Git failed in the memory's clone. Nothing is written. |
| 503 | `no_clone`, `migrating` | There is no clone yet, or the agent has to wait for a migration |

## What do `/history` and `/overview` answer?

### `/history`

`/history` is the memory's activity, newest first, read from the repo's log (`stack.cards.activity`). Each change has
these fields:

- its time;
- who made it;
- whether it is the machine's own work (`machine`);
- its kind in a word: `filed`, `replied`, `corrected`, `edited`, `refiled`, `migrated`, and so on;
- the cards that it touched, each with its `/go` link path.

The kind comes from the subject prefix and the `Migration:` trailer, by the closed commit grammar of ADR-018 §6 in
`stack.cards.commits`.

- A card and its sidecar count once.
- A change over many cards lists the first few cards and a `count`. It also lists how many of each type it touched.
- A change that touches no card that the audience may read is left out.

### `/overview/<view>`

`/overview/<view>` gives the sections of one page of the memory. It builds them from the cards, with
no model call (`stacklets/memory/overview/`). These are the views:

- `me`, `family`, `person/<id>`;
- `topic/<card_id>`, `sender/<card_id>`;
- `documents`, `documents/<kind>`, `kind/<type>`, `kind/<type>/<person>` (the cards of that type that the person's
  page counts), `senders`;
- `tag/<tag>` (the cards with that tag, for example `tag/medical`);
- `everything` (the menu's counts);
- `diary`, `diary/<year>-<month>` (one month of the family diary, for example `diary/2026-11`).

The topic view's `entries` are the newest notes and the bookmarks sent alone. A bookmark made from a link in a group of messages has a `capture_id` that is the id of one of a note's messages. It is no entry of its own: the note's entry carries it under `links`, with its address and title.

Each view gives only the sections that its page shows. These are the sections:

- up next, lists, topics, what changed in 14 days, bookmarks;
- documents by kind, senders, the page's cards;
- on `documents` only, the documents that need attention;
- the links tallied, and the counts by type.

 The package's
docstring describes each field.

The answer is built from the graph of the audience. Thus no item, link or count comes from a card that the audience may
not read. A list gives its title and how many items are open, not its items.

| Case | Answer |
|---|---|
| `me` | Needs exactly one person in the audience |
| `person/<id>` | Also the person's topics and the cards about the person |
| A person, topic or sender that the audience may not read, or that does not exist | `404` |
| A document kind with no document that the audience may read | `404` |
| `tag/<tag>` | The cards with the tag, and `tag`: its id and its label in the household's language. A label (`Gesundheit`) and its topic id (`medical`) are one tag. |
| A tag with no card that the audience may read, or a `Person:` tag | `404` |
| `diary` | The newest month with an entry. An empty diary answers no entries and no months. |
| `diary/<month>` | The month's `entries` in full, oldest day first, a day's entries in the order sent. A month with no entry answers its name and no entries. A name that is no month is `404`. |

The diary's answer also holds `months`, the entries of every month by year (newest year first), and `recorded_by`,
the senders of the month in the order they first appear. It holds `box` too: the month's AI text with the day it was
written and `newer`, the count of entries the whole family may read that came in or changed since, or `null`. A diary card in another person's own folder is in no entry
and no count.

---

## How to check the format: `stack memory check-format`

`stack memory check-format` lists where the vault does not meet the format yet. The cards API's `/report` gives the
same list, and the card browser shows it. The list names these problems:

- cards without a `card_id`, per type;
- a `card_id` that two files carry;
- links to a file that the vault does not have;
- files with no frontmatter, or with a `type` that is no card type;
- tags that are neither a topic id nor a keyword;
- a topic card whose folder is a topic id of the ontology, which wins;
- a `kind` outside its type's set;
- a list archive without `kind: archive`;
- a diary card that still says `medium`;
- a note whose sources and sidecar do not pair up;
- a sidecar whose card is gone;
- a sidecar value that its schema does not allow;
- fields that a card's type's schema does not name.

A change to a card with such fields is refused until the fields are removed. To remove one, run
`stack memory card edit <id> --remove <field>`.

The check is the admin's. It reads every card and writes nothing. A vault that meets the format gives an empty report.

---

## How to refile a note: `stack memory reprocess`

`stack memory reprocess <card_id>` refiles one note under today's rules. It reads the note's sources, never its summary
(ADR-018).

### What does the model read?

A correction in the chat and `stack memory reprocess` build the sources in one place,
`stack.filing.refile.refile_sources`, in this order:

1. The sources that the card and its sidecar keep. An older note's sources are read the way migration `memory/0008`
   converts them.
2. Each reply in the thread of each of the note's messages that the card does not hold yet. The bot runner reads them
   as the archivist. The room is the one of its rooms that has the message's event. The thread is its `m.thread`
   relations. Bot accounts are left out.
3. The reply in the chat, or `--msg` as a `note` source.

A source is added unless the note holds a source with its id. The words are not compared, because two replies with
the same words are two messages. Sources are only appended: the chat replaces no quote. The model is given exactly
this list. The preview returns it in `sources`, each record with its `quote`. Thus a surface that shows a card's
sources shows what the model read.

**Every original.** The model reads the words of every original, in order, and sees every photo. Thus a note of a
photo, a voice message and a line is rebuilt from all three.

**The form comes from the card.** A card whose text is a `> [!summary]` callout stays a summary. Any other card is a
clean version, also an empty one, and is rebuilt as a clean version of any length.
A note whose sidecar has `made.summary_template` is a group with a photo or a file. It is a clean version, also when
its text starts with the callout. Its summary and facts follow the clean version, and a correction keeps them.

**The people.** A correction whose answer names nobody keeps the people that the card is about.

### How does a correction in the chat refile a note?

The archivist reads the card, its sidecar and the card's history once, with their versions, before it asks the model.
It writes the rebuilt card and sidecar in one commit on those versions. When either file changed since (a person's
edit while the model answers, a second correction at the same time), the curator refuses the commit. The reply then
gets the failed mark, and nothing of the change is lost.

When the history cannot be read (any failure but "no such card"), nothing is written, because the refile would drop a
person's edits. The reply gets the failed mark with the reason.

### What does the preview do?

The preview writes nothing to the memory. It prints these things:

- the card as it is and as it would be, both through the card renderer;
- the diff of the card and its sidecar;
- a proposal id.

It keeps the proposal in `<data>/memory/proposals/`, outside the memory's git tree.

The preview reads the card and its sidecar through the curator, and keeps their versions with the proposal.

### What does `--apply` do?

`--apply <proposal_id>` commits exactly the previewed card and sidecar, with no second model call. It sends exactly
those files to the curator as one commit, each on the version that the preview read. When either file changed since,
the curator refuses the whole commit and nothing is written (`changed`).

The commit is `reprocess: <title>`, with `Replaces: <sha>`. Thus one `git revert` undoes it.

**Who commits.** A refile is a machine rebuild. The memory bot commits it, with `Requested-By: <person>` naming who
asked. The sidecar's `made.requested_by` names the same person: `--by <person>`, or `admin` (the admin at the terminal)
when none is given.

**A correction.** `--msg "<text>" --by <person>` is a correction:

- The refile reads it with the replies.
- The sidecar keeps it as a `note` source by that person.
- The commit is that person's, with their words in its body (ADR-018 §6).

### How does a refile keep what people did?

A refile keeps what people did to the note (ADR-018 §7).

**The card's history.** The card's history has one reader, the curator's card store (`CardStore.history`, through
`stack.cards.history.card_versions`). The host asks for it with `GET /cards/<card_id>/versions`. The archivist in the
bot runner asks with `GitMirror.card_history`, which answers None for a card that the curator does not know (404) and
raises for any other failure.

The history follows the card across moves by its `card_id`. A move is a person's rename or move in Forgejo or a clone.
The archivist keeps a note at the path that it filed it under.

- A move is one commit that removes the card at its old path and adds it at the new one.
- The old file is followed only when it held the same `card_id`.
- The commit that put the card at its path is read on its own, for the files that it removed. The exception is the
  card's filing. Thus a note that never moved costs no extra read.
- Another card that lived at a path that the card had is never read as its past.

`history_of` reads what it answers.

**Whose commit counts.** `stack.cards.commits.is_machine` decides whose commit counts.

- A person's commit that carries a source is a correction, read from the sources. Such commits are a filing, a reply,
  or a refile with `--msg`.
- Every other person's commit gives the change to the clean version. The refile reads it as a message of the card
  conversation.
- A change to the fields is not read from the history. The card's record holds it (`stack.cards.record`). The migration that
  recorded the hand edits of older cards reads them once (`stack.cards.history.hand_field_ops`).

| Operation | Field | How it is found |
|---|---|---|
| `add`, `remove` | A list | By set difference. Thus the model's other suggestions still come in. |
| `set`, `unset` | A value | The change itself |

**Recording a correction in chat.** A reply in the note's thread that changes fields is recorded as one change of the
record. The change holds only the fields that the reply named. It also holds the reply's words (`said`) and its id
(`source`). A later correction does not send a recorded reply to the model again for its fields, because a person may
have changed those fields since. The update that recorded older cards' hand edits also recorded their earlier replies, as
one change with no operations that names them.

**Applying the operations.** The host sends the history to the bot runner with the request: `prior` (the clean version
before the first correction or edit) and `edits`.

The bot runner replays the changes of the note's record when it composes the
card (`GitMirror.capture_entry`). It applies them after the model, in order. It checks each operation against the card
schemas (`schemas/cards/`), which it reads with the standard library. The check covers these things:

- the field, `readOnly`, `required`, type, `minLength` and `pattern`;
- the instance's people, topics and tags.

An operation that no longer fits is left out and named. It is printed, and is in `left_out` in the JSON.

**Notes without corrections.** A note without corrections or edits is refiled from its words alone, in one call.

**A card edited by hand.** A card edited by hand may show no clean version, because it would only repeat the words. The
capture prompt first gives it one, and the conversation starts from that (`clean_words.starting_point`).

### When does a refile refuse?

A refusal gives the reason and a `refusal` code:

| Code | Case |
|---|---|
| `not-a-note` | The card is not a note. |
| `no-sources` | The note has no sources. It was written in the memory, not filed. |
| `words` | The note has no words. Or its quotes and sidecar sources do not pair up. Or its words carry prompt text from an older reprocess. |
| `no-card` | No card has the id. |
| `no-proposal` | The model half made no proposal. |
| `unreachable` | The curator cannot be asked. The preview and the apply both refuse. |
| `changed` | The card or its sidecar changed after the preview. Only the apply refuses. |

### What does `--json` return?

| Command | Fields |
|---|---|
| A preview | `card_id`, `path`, `proposal_id`, `current` and `proposed` (each with `file`, `rendered` and `sidecar`), the `diff`, `clean_rejected`, `sources` and `left_out` |
| An apply | `commit` and `replaces` |

`clean_rejected` says why the model's clean version was not used. It is `""` when the clean version was used or none
was needed.

### Where does the model half run?

The model half runs in the bot runner (`reprocess-note` in the archivist's CLI entrypoint). It runs through a mirror
that composes the files and writes nothing (`GitMirror.capture_entry`). The bot runner never writes to the memory for
this command.

---

## The memory has one writer: the curator

The **curator** is the memory's one writer (ADR-019). It holds the memory's clone (`<data>/memory/vault`) and the card
store over it (`stacklets/memory/cards/`). Every change to the memory goes through it:

- the archivist's filings, declarations and list folds;
- the diary and the list archive;
- the card editor;
- `stack memory write`, `list`, `person`, `ontology` and `reprocess --apply`;
- the migrations;
- the seed of a new memory, and the person files.

No other process writes the clone. Nothing writes the memory through Forgejo's API.

### Where is the curator's API?

The API is on the curator, and through core's door at `http://127.0.0.1:42002/cards/api` on this Mac:

| Request | What it does |
|---|---|
| `POST /commits` | one commit of the changes |
| `POST /sync` | Pulls Forgejo's latest and pushes what waits, now. It answers the commit that the clone stands at afterwards (`head`). |
| `GET /files/<path>` | a file and the version to write it on |
| `GET /tree/<dir>` | every file under a directory, likewise |
| `GET /paths[/<dir>]` | the paths alone, of a directory or of the whole memory |
| `GET /filed-from/<id>/<dir>` | the note filed from the message `<id>`, under the directory `<dir>` at any depth; 404 when none was |
| `GET /pending` | the commits Forgejo does not have yet, and how the last cycle went |
| `GET /cards/<card_id>/versions` | the card's history, followed across its moves |
| `GET /lists[/<name>]` | every list, or one with its items and its history ([the lists API](#what-does-a-read-of-a-list-answer)) |
| `POST /lists/changes` | one change of items on the family's lists ([the lists API](#how-does-a-list-change-through-the-lists-api)) |

### Which token does a request need?

The memory makes two tokens (`stacklets/memory/stacklet.toml`). A request sends one as `Authorization: Bearer <token>`.

| Token | Who sends it | What it opens |
|---|---|---|
| `memory__CARDS_WRITE_TOKEN` | the host's commands, core's pages, the bot runner | Every route. Without an audience, a read is the admin's view. |
| `memory__MEMORY_AGENT_TOKEN` | the agent | The lists API, and `/find`, `/card`, `/links`, `/history`, `/overview`, `/people` and `/media`. Each request has to name an audience. |
| none | anyone on the stack network | `POST /push` and `/fonts/<file>` |

- A request without its token gets 401 before the curator reads the memory. A card that does not exist gets 401 too.
- The `Famstack-Audience` header names the people who will see the answer: `Famstack-Audience: homer,marge`. It is the
  same for the cards, their media and the lists.
- The shared folder's name asks for what the whole family shares: `Famstack-Audience: family`. A card in someone's own
  folder is not in that answer.
- `GET /people` gives each audience the same answer, because no person is private. It names every person once, also one
  whose card is in someone's own folder. The family's card counts before a personal card of the same person. A line
  has the title and the profile (`meta`: `aliases`, `account`, `description`). The text of the card and every other
  card in that folder keep the audience rule (`stacklets/memory/people/`).
- The agent's token gets 401 without an audience. An audience that names nobody (empty or only commas) gets 401 with
  each token. An `audience` in the address gets 401 too.
- One table says what each route needs (`_ACCESS` in `stacklets/memory/http_server.py`). A route that is not in the
  table needs the write token.
- An extension that reads the curator itself has to send a token. Use `MemoryAPI` in the bot runner, because it sends
  the write token.

### How is a capture found again?

A capture is found by the messages it was filed from, never by its words or its link. The filing asks the curator
(`GET /filed-from/<id>/<dir>`, `MemoryAPI.filed_from`), because the curator's clone has every write as soon as it
is made. The archivist's own copy can lag a write by minutes.

- A note answers when one of its sources of role `original` has the id. A reply's id finds nothing, because a reply
  corrects a card. It is not what the card was filed from.
- A note without a sidecar answers when its frontmatter is `type: note` with this `capture_id`.
- Only notes under `<dir>` count. The filing asks under `<entity>/notes`, the folder the capture files into: `marge`
  for a capture in her own room, `homer/camping` for a personal topic.

A note's first filing asks this before the model:

- When a card holds the message already, nothing is written. A restart, a replay or a pin right after a filing does
  this. The room is told about the card as it is: its path, `card_id`, people and tags. A hand edit of the card stays.
- Else the note is written at the first free name of its path: `<name>.md`, `<name>-2.md`, `<name>-3.md`. A name is
  free only when its sidecar is free too. The write has an empty base, so a file that appeared meanwhile makes the
  curator refuse it. The filing then asks again before it tries the next name.

A correction reaches its card by its path. A bookmark keeps the hash of its link as its identity, so a link pasted
again updates its entry. An email keeps its thread.

### What does a write hold?

A write names these things for each file:

- `base`: the version that the file was read at, its git blob id. It is `""` for a file that must not exist yet.
- `by`: the person or bot that the write is by.
- `via`: the bot that writes it.

The store makes the message from `kind`, `title`, `body` and `trailers`, by the commit grammar (`commit_subject`). The
person is the author (ADR-015). The bot is the committer (`<bot>@local`). An example write:

```json
{"kind": "chore(lists)", "title": "marge changed Camping", "by": "marge",
 "via": "memory-bot", "changes": [{"path": "family/lists/camping.md",
 "text": "...", "base": "<version>"}]}
```

### What does the curator check?

Every write is checked before it is committed (`card_check.CardCheck`):

- A markdown file with a `type` meets its type's schema, with the instance's people and topics.
- A card keeps its `card_id`, or lists the one that it had in `former_card_ids`. The exception: another file still
  carries that id. Such a file is a copy, which may get an id of its own.
- A note's sidecar carries the note's `card_id`.

A page written by hand, without a `type`, goes in as it is.

A migration's commit (its `Migration:` trailer) is checked for identity only. The reason: migrations bring cards into
the format in steps, and the migration chain's test checks the end.

Writing the same text again commits nothing.

### How does the curator push?

The curator pushes before it answers.

- With Forgejo down, the commit stays in the clone, pending. The next cycle or `POST /sync` pushes it.
- When Forgejo and the clone both moved, the clone's own commits are replayed on top of Forgejo's. Each commit keeps
  its author and committer.
- A replay that conflicts is put back. The clone is then reported diverged until a person decides.
- Nothing is ever pushed by force.

### What does the curator answer?

| Status | Body |
|---|---|
| `201` | `{"commit", "pending"}` |
| `200` | An empty commit: nothing changed |
| Other | A problem document (RFC 7807), with a `reason` |

| `reason` | Status | Meaning |
|---|---|---|
| `malformed` | 400 | The request is malformed. |
| `unauthorised` | 401 | No valid write token. The reads of files and commits need it too. |
| `changed` | 409 | A file changed since it was read. The answer names the `paths`. |
| `refused` | 422 | The write is refused. |
| `invalid` | 422 | A check failed. `errors` holds one `{"path", "field", "message"}` per field. |
| `missing` | 503 | No clone yet |
| `failed` | 500 | The write failed. |

### How does a caller reach the API?

Every caller reaches the API through the framework's client, `stack.memory.MemoryAPI`:

| Caller | Constructor |
|---|---|
| A command | `from_host(config)` |
| One of memory's hooks or migrations | `from_hook(ctx)` |
| The curator's and the bot runner's containers | `from_container()` |

The archivist uses the client too, with its own account as `via`. The reason: the docs stacklet imports none of
memory's code.

**The first start.** The curator clones the memory itself. It gives a memory with no commit its seed as the first
commit. Its API answers from its first moment, before there is a clone. `stack up memory` waits for a font
(`GET /fonts/<file>`) through core's door, because a font needs no token. The install asks the curator to sync once Forgejo has the repository.
