# ADR-026: A Card Keeps Its Changes

## Status
Accepted. It replaces three rules. ADR-018 §7 read a person's field edits
from the card's history. ADR-018 §6 and ADR-017 §9 froze an edited diary
card. ADR-015 §6 took a person's commit as the record of their change.

## Context
A card's fields change in four ways. A person edits the file by hand. A
person edits the card through the card editor. A person replies in the
chat. A person corrects a diary entry. Each way has its own rule.

- A rebuild reads a hand edit from git history and applies it again
  after the model. This edit always wins over a later chat correction.
  Marge adds the tag `tent` by hand. Lisa replies "remove the tent tag".
  The rebuild removes the tag, then applies Marge's edit, and the tag
  comes back.
- A chat correction names its field changes, but no file stores them.
  The next rebuild must read the reply again.
- The diary signs every card it writes with a digest. A card with another
  digest counts as edited and is never written again. An edited entry
  takes no later reply, no late transcript and no changed message.

Four places keep the corrections and no two share a rule.

## Decision
The record of a card holds its changes. The record is the sidecar
`<stem>.json` beside the card (ADR-018 §3). It gets an optional list
`changes`. A change is one person's correction of one card:

```
{"by": "lisa", "at": "2026-12-20T11:02:00+01:00", "via": "page",
 "ops": [{"op": "remove", "field": "tags", "value": "paint"},
         {"op": "add", "field": "tags", "value": "watercolour"}]}
```

- `by` is the person, `at` the time, `via` the surface: `page`, `chat`,
  `command` or `migration`.
- `said` holds the words of a chat correction.
- `source` holds the ids of the replies that carried the words. Several
  ids are separated by spaces.
- `commit` holds the commit a migration took the change from.
- `ops` are field operations by value, never by position: `add` or
  `remove` one value of a list field, `set` or `unset` another field.

A record without `changes` has no changes.

**Every reply that a correction read is a change.** A reply that changed
no field is recorded with empty `ops`. The next correction does not send it
to the model again, because its id in `source` marks the reply as read. A
change with empty `ops` replays as nothing.

**A rebuild applies the changes after the model.** It writes the card
from its sources and then replays the changes in the order they were
made. The latest change wins. `stack.cards.record` is the only code that
applies changes. A writer calls it once, after its model.

**A change that no longer fits is left out and named.** Two examples:
a person who is no longer in the family, and a tag that is now private to
another place. Both leave the card. The change stays in the record, and the rebuild's
report names it.

**A change is written in the same commit as the card.** Only the card
editor, a correction's write and a migration add a change. A file that a
person changed by hand in Forgejo is not a change. A rebuild can write
over it. A change to the text of a card keeps its path through the text
edits and the quotes of ADR-018 §7.

**The diary stops signing its cards.** A diary card is written again when
its sources change, and its changes are applied after that. The digest
is no longer written or read.

**A list item change is no change of a record.** A list has no rebuild.
The wording of its commit subject has one home, `stack.cards.list_edit`. The
command, the route and the page share it.

**A page names a list item by its place and its text.** On the version
the page read, the place decides. On a newer version, the item at that
place must still have that text. Otherwise the route refuses with `412`,
and the page reads the list again.

**The tools server holds the write token for the card door.** A page
changes a card through `PATCH /card/<card id>` on core's tools server,
which writes to the memory with the token. This is safe because the door
decides the editor from the paired device and never from a header. It reads
the card for that device before it writes. It passes only the title, the
people and the tags of a note or a diary entry. A request must come from a
page of this server: `Sec-Fetch-Site: same-origin`, or an `Origin` that names
this server when the browser sends no `Sec-Fetch-Site`. A browser on plain
HTTP on the home network sends no `Sec-Fetch-*` header, because the page is
not a secure context.

**One rule decides who may change a card.** The editor is the person of
a person's device, or the admin on the Mac. The card's folder must be the
shared one or the editor's own.

**The card JSON carries `etag`.** It is the full git blob id of the card
file. A page sends it as `If-Match` to change the card.

## Consequences
- A hand edit of a field in a file stops winning over a later chat
  correction. The user guide says so.
- An edited diary entry takes a later reply. A diary entry whose messages
  were all deleted goes, unless a person changed it. A changed entry stays
  with its record, because the stack deletes no family words on its own,
  and the compile's report names it as kept.
- One migration moves the stored corrections into the records: the hand
  edits and the replies of notes, and the diary's edited cards. It runs
  before the code stops reading history for fields.
