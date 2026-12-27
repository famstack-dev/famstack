"""The overview of the family memory for one person: the sections of its pages.

The memory's pages show what the cards hold: "My memory", the family, a
person, a topic, a sender, the documents. They are built on each request with
no model call, because the memory is read as cards (ADR-016). This package
computes every section of those pages from one `Graph`. Core's pages only
render what it answers. The cards API serves it:

    GET /overview/me?audience=marge
    GET /overview/family?audience=marge
    GET /overview/person/<person>?audience=marge     person-bart or bart
    GET /overview/topic/<topic>?audience=marge       topic-camping
    GET /overview/sender/<sender>?audience=marge     correspondent-kwik-e-mart
    GET /overview/documents?audience=marge
    GET /overview/documents/<kind>?audience=marge    Receipt
    GET /overview/kind/<type>?audience=marge         note, diary, email, ...
    GET /overview/kind/<type>/<person>?audience=marge  that kind among the person's cards
    GET /overview/tag/<tag>?audience=marge           jazz, medical
    GET /overview/senders?audience=marge
    GET /overview/everything?audience=marge          the menu's counts
    GET /overview/diary[/<year>-<month>]?audience=marge   one month of the family diary

In code:

    from stacklets.memory.overview import NoSuchPage, overview

    graph = load_graph(vault, audience=frozenset({"marge"}))
    answer = overview(graph, "me", audience=frozenset({"marge"}), today=date(2026, 10, 1))
    answer["lists"]       # [{"id": "list-groceries", ..., "open": 2}]

**Who may see what is decided before this package.** The graph it is given
holds only the cards the audience may read. `graph.load_graph(audience=...)`
is the one place that applies `readable()`. A card in another person's own
folder is not in the graph. No item, link or count here can come from one.

This package adds no rule of its own about privacy, and the pages hold none
either. It decides what is *relevant* to a person: the cards about them and
the lists that are theirs.

**What changed reads the graph, not git.** Each card carries its changes
from the one `git log` the graph was built with. An overview runs no git. It
costs only a pass over the cards of a cached graph.

## The answer

Every answer is one JSON object with these fields:

- `view`: the view asked for, `"me"` or `"topic/topic-camping"`.
- `today`: the household's day.
- `total`: how many cards the view is about, its `counts` together.
- The sections the view's page shows.

| View | Sections |
|---|---|
| `me` | person, up_next, lists, topics, changed, bookmarks, documents, senders, links, counts |
| `family` | people, up_next, lists, changed, documents, links, counts |
| `person/<id>` | person, up_next, lists, topics, changed, documents, cards, links, counts |
| `topic/<id>` | topic, up_next, cards, links, counts, bookmarks, documents, lists, changed, entries |
| `sender/<id>` | sender, cards, links, counts |
| `documents` | attention, documents, senders, links, counts |
| `documents/<kind>` | documents, senders, links, counts |
| `kind/<type>`, `kind/<type>/<person>` | cards, links, counts |
| `tag/<tag>` | tag, cards, links, counts |
| `senders` | senders, counts |
| `everything` | kinds, senders, counts |
| `diary`, `diary/<month>` | month, entries, months, recorded_by, box, counts |

`me` is the one person of the audience. `family` is everything the audience
may read.

These views raise `NoSuchPage`, and the API answers 404:

- a person, topic or sender that does not exist, or that the audience may
  not read;
- a document kind the audience has no document of;
- a kind of card (`kind/email`) or a tag the audience has no card of;
- a `Person:` tag;
- `me` without exactly one person in the audience;
- a view this package does not know.

The answer is the same for a hidden thing and a missing one, because a 404
must not tell that a hidden one exists.

**An item** is one card as a line on a page:

    {"id": "document-0000000002", "type": "document", "title": "Car insurance",
     "day": "2026-09-02", "persons": ["Mom", "grampa"],
     "person_pages": {"Mom": "marge", "grampa": ""},
     "kind": "Policy", "sender": "Springfield Insurance",
     "sender_page": "correspondent-springfield-insurance"}   # a document
     "resource": "https://example.org/pie"                   # a bookmark

`id`, `type`, `title` and `day` are always there. `day` is the card's date,
else the day it last changed, else "".

`persons` are the names as the card writes them. `person_pages` gives each
name the id of the person's page. It is "" when the graph has no person card
for the name that the audience may read. A page thus links a name only where
the memory links it. `sender_page` is the sender card's id, left out when the
sender has no card.

**A part that lists items** is `{"count": <all of them>, "items": [...]}`,
newest first and cut at a page's length. `count` says how many there are.

A page's long list comes in parts of 40, and its other sections are whole on
every part. These views have one:

- `cards` of `person/<id>`, `topic/<id>`, `sender/<id>`, `kind/<type>` and
  `tag/<tag>`;
- `documents` of `documents[/<kind>]`.

`?part=2` asks for the second part, and the list adds `"part": 2, "parts": 3`.
A part outside 1..parts is 404. Any other view answers 404 for a `part` other
than 1.

The sections:

- `person`: `{"id": "marge", "card": "person-marge", "title": "Marge Simpson"}`.
  `card` and `title` are "" for a person without a person card.
- `people`: the person cards, each with `cards`, how many cards are about them.
- `topic`: `{"id", "title", "owner"}`. `owner` is the id of the person
  whose own folder holds the topic, "" for the family's.
- `sender`: `{"id", "title", "kinds": ["Policy"]}`.
- `tag`: `{"id": "medical", "title": "Gesundheit"}`. `id` is the tag as a
  writer writes it. `title` is its label in the household's language.
- On `topic/<id>` only (`topic_view.py`), three sections hold more:
  - `bookmarks` has `count` and `items`, newest first. Each item has its
    `resource` and `words`, what was sent with it.
  - `lists` has each list with its open count. A list tagged with the topic
    also has `items`, its first 5 open ones.
  - `entries` are the newest 10 notes in full. Their fields are `text`,
    `title`, `day`, `sender`, `sources` and `made` (whether a model wrote
    the text). Older notes stay in the paged `cards`.
  - `documents` and `changed` read as on the person page.
- `up_next`: what comes up in the next 60 days, soonest first. It holds
  cards whose own `date` is after today, and open list items due from today
  on. A card without a date of its own is never here, also when it changed
  today.
  - `me` and a person's page show only the items assigned to that person or
    to no one. An item that names no one is its list's. On a list that names
    no one, it is everyone's.
  - A list item comes as its list (`id`, `type: list`). Its `title` is the
    item's text, `list` the list's title and `day` the due day.
- `attention`: the documents of the last 56 days that ask the family to act
  (`attention.py`). These are the payment reminders and the letters that an
  open list item came from. The soonest due day comes first, then those without one, newest
  first.
  - `count` says how many there are, `items` holds the first 20.
  - With an open list item, `title` is the item's text and `source` the
    document's title. `due` is the due day, left out when there is none.
- `lists`: `[{"id", "type", "title", "day", "open": 2}]`, the lists with open
  items. The items are not here, because a long list breaks a page.
  - A list is everyone's when it names no one.
  - It is a person's when it sits in their own folder or names them. It is
    theirs too when it holds an item of theirs, as `up_next` takes items.
  - A family calendar where one date names Homer and another no one is
    everyone's.
- `topics`: the topics the person has cards in, and their own, most `about`
  first: `[{"id", "title", "own", "cards": 12, "about": 3, "latest": item or null}]`.
  - `own` says that the topic is in the person's own folder. A person's page
    has only those the audience may read.
  - `cards` counts all of the topic's cards the audience may read, as the
    topic's page does. `about` counts those about the person.
  - `latest` is the topic's newest card as an item, or null for a topic with
    no card yet.
- `changed`: items changed by a person in the last 14 days, newest first by
  day, then time. Each has `by` (who) and `on` (the day). A bot's change is
  not shown, because a migration over every card is no news. That includes
  one a bot committed in a person's name (a rebuild), by the rule `/history`
  reads.
- `bookmarks`: bookmark items, each with `resource`.
- `documents`: `{"count", "kinds": [{"kind": "Receipt", "count": 31,
  "newest": item}], "items": [...]}`, kinds with most documents first.
  `documents/<kind>` narrows `count` and `items` to that kind. `kinds` and
  `total` stay the documents of every kind, because the page keeps its tiles.
- `senders`: the senders of the view's documents that have a sender card,
  most documents first: `[{"id", "title", "count", "kinds"}]`.
  - `senders` has every sender of a document the audience may read.
  - `everything` has only how many there are: `{"count": 7}`.
- `kinds`: `[{"type": "note", "count": 12}]`, each kind of card the
  audience has cards of. The order is fixed: documents, notes, diary, emails,
  bookmarks, lists. `count` is what `kind/<type>` answers.
- `cards`: the view's cards as items.
- `month`, `entries`, `months`, `recorded_by`: the diary's month
  (`diary_view.py`). `entries` are in full, oldest day first. `months` counts
  the entries of every month by year (`timeline.py`). `recorded_by` says who
  recorded in the month.
- `box`: the month's AI text: `{"text": "...", "written": "2026-11-26", "newer": 2}`.
  It is `null` when no text is kept, or with fewer than 3 entries that the
  whole family may read.
  - `newer` counts those entries that came after the text.
  - The box is read from the store the writer keeps. Asking makes no AI call
    and writes nothing.
- `links`: `{"people": [...], "topics": [...], "senders": [...]}`, each
  `{"id", "title", "count"}`, tallied over the view's cards, most first.
  A person's `id` is their id (`bart`), the others' their card id. The
  person a page is about is not among its people.
- `counts`: `{"note": 12, "document": 5}`, the view's cards by type. On
  `me` and a person's page, only a list with an open item counts. The tile
  and the `lists` section thus agree. The menu's `everything` counts
  every list, a fully ticked one too.

**The view's cards** are the cards a page is about:

| View | Its cards |
|---|---|
| `me`, `person/<id>` | the cards that name the person or sit in their own folder |
| `topic/<id>` | the topic's cards |
| `sender/<id>` | the sender's documents |
| `kind/<type>` | the cards of that type |
| `kind/<type>/<person>` | the cards the person's page counts as that type |
| `tag/<tag>` | the cards with that tag |
| `senders` | the documents that have a sender card |
| `family`, `everything` | every card |

Who filed a card does not count, because a parent files the children's
papers. Person, topic and sender cards and a list's archive months are not
among a view's cards. They are what a page links to, not lines on it.

A person's kind page takes their lists as the page's `counts` does. A type
chip and the page it opens thus agree.

An empty memory, or a view with nothing in it, answers every section empty.
"""

from __future__ import annotations

from .views import NoSuchPage, overview

__all__ = ["NoSuchPage", "overview"]
