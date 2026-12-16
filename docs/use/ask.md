---
title: "Ask and find: what the family filed, in one question"
description: "Ask the archivist or Stacky in the family chat, and get an answer with its sources. Browse the memory pages and the family wiki in the browser."
---

# Ask and find: what the family filed, in one question

Let's say you need the school's phone number on a sick morning, or want to check what your car insurance covers. Or you want to see what dates and tasks are coming up this month. You do not dig through folders or old chats. That is what **asking in the chat** and the **memory pages** are for. Ask a question and get an answer with numbered sources, or browse everything your family filed in the browser.

famstack gives you four ways to find what was filed:

| Way | Where | Best for |
|---|---|---|
| [Ask in the chat](#how-to-ask-a-question) | Any room with the archivist or Stacky | A specific fact: a date, an amount, a phone number |
| [Your memory page](#what-is-on-my-memory-page) | The browser | What is next, what changed, your lists and your topics |
| [The family's page](#what-is-on-the-familys-page) | The browser | What the whole family sees, and a search over all of it |
| [The family wiki](#the-family-wiki) | The browser | The older view of what the family shares, as pages you can edit |

> Needs the `ai` stacklet. Answers from the archive need `docs` and `code`. The memory pages and the wiki need the `memory` stacklet.

## How to ask a question

1. Open the **Documents Room** (where search is the default), or any other room with the archivist or Stacky.
2. Type your question. In the Documents Room, type it directly. In any other room, start with the bot's name: `Archivist, when does the car insurance renew?` or pick it from the `@` list.
3. Read the answer and tap the numbered source links to check the original card or document.

<img src="../assets/memory-wiki-answer.png" width="360" alt="Homer asks in the Documents Room if the car insurance covers driving after Duff beer. The archivist answers no and names the policy as source [1]">

- **Search vs. question:** plain words such as `insurance` or `vaccination` list matching documents. A message with a question mark gets a written answer with numbered sources.
- **Deeper search:** if the first search is not enough, the archivist says it is looking deeper and reads the full documents.
- **Topic rooms:** in a [topic room](notes.md), the archivist searches only that topic. For a wider search, ask in another room.
- **Inside a thread:** a plain reply corrects the card. To ask a question inside a thread instead, pick the archivist from the `@` list.

## What does Stacky read in a room?

Stacky, the family agent, also answers from the family's memory. It answers only from what every person in the room may read. Your own notes, your page and your own lists stay private.

| Room | What Stacky reads |
|---|---|
| Your own chat with Stacky | Your own notes and everything the family shares. |
| A room with other people | Only what the family shares. |
| A room where Stacky cannot tell who is in it | Nothing from the family's memory. |
| A [reminder](reminders.md) | Nothing from the memory, because it runs later when nobody is in the room. |

## What is on my memory page?

Your **memory page** shows the cards that name you and the cards in your own folder. Open it in the browser on any paired phone or computer. Its heading greets you by name.

| Part | What it shows |
|---|---|
| **Up next** | Dates in the next 60 days: cards with a date ahead, and to-dos that are due. Only items for you, or for no one. |
| **Lists** | The lists that have open items. |
| **Your topics** | Your topics. A topic that only you see has the mark **only you**. |
| **What changed** | The changes of the last 14 days. Changes by bots are not shown. |
| **Your bookmarks** | The links that you kept. |
| **Documents** | Your documents. |
| **Links** | The people, topics and senders that your cards name. |

A new card shows on the page at once. Texts written by the AI update about three minutes after the last filing, and again each night.

Under the heading is a chip for each type of card with its count, for example "Notes 12". Tap a chip to open those cards. Select **the whole family's memory** to open the family's page.

## What is on the family's page?

The **family's page** shows the whole family's memory. Open it by selecting **the whole family's memory** on your memory page.

At the top, the page names the family and its people. Each name opens that person's page. Then it shows:

| Part | What it shows |
|---|---|
| **Up next** | Cards with a date ahead, and to-dos that are due. |
| **Lists** | The lists that have open items. |
| **What changed** | The changes of the last 14 days. |
| **Documents** | The household's documents. |
| **Links** | The people, topics and senders that the cards name. |

On your own phone, the family's page also shows your own cards. A shared device that belongs to the household shows only what the family shares.

Every memory page has a search bar and a menu:

- **Search the memory:** type a name, topic or sender. Results are grouped by type of card.
- **The menu:** your topics and each type of card with its count. Tap a type to see all of its cards.

## Memory pages or family wiki?

famstack has two views of the memory in the browser. The **memory pages** are the new view: your memory page, the family's page and the pages of each person, topic and sender. The **family wiki** is the older view. It is a separate site, and the memory pages will replace it.

| | Memory pages | Family wiki |
|---|---|---|
| Address | `/memory` on the dashboard's address, or `memory.<your-domain>` | `http://<mac-ip>:42070` or `wiki.<your-domain>` |
| What you see | Your own cards and what the family shares | Only what the family shares |
| A new card | Shows at once | Shows within seconds |
| Change something | Reply in the card's thread in the chat | Edit the page in Forgejo |

## The family wiki

The **family wiki** shows what the family shares as pages in the browser. It has a home page, a page for each topic and a page for each sender, such as the school or the insurer. Until the memory pages replace it, both show the family's cards.

<img src="../assets/memory-wiki-family.webp" width="480" alt="The family wiki in the browser">

Open it at `http://<mac-ip>:42070` on any paired phone or computer. If the admin set up a domain, open `wiki.<your-domain>` instead. A new filing shows within seconds, and each night famstack updates the summaries on the home page and on the people pages.

Because the wiki cannot tell who reads it, every paired device sees only what the family shares. Your own notes and private topics stay on your [memory page](#what-is-on-my-memory-page). A chat link to a person or a private topic opens the memory pages.

The left menu sorts by what you look for (in your famstack's language):

- **Recent:** topics with a filing in the last four weeks.
- **Diary:** the family diary, month by month.
- **Topics:** everything filed about a subject, grouped by area of life (money and work, health, home, the car).
- **Documents:** every document by type, year and sender.
- **Notes & links:** every note and saved link, newest first.

Every wiki page has an edit link that opens Forgejo, the family's own git server. Forgejo keeps every version. Because the wiki is plain Markdown, you can also clone it and read or edit it in Obsidian.

## What you need

A Mac with famstack and the `ai`, `docs`, `code` and `memory` stacklets. Stacky needs the `agent` stacklet. The admin turns them on, see the [Admin Guide](../admin-guide.md).

## Related

- [How famstack works](how-it-works.md): what a card is, the rooms and who sees what
- [Documents](documents.md): file a letter, ask for it later
- [Notes and topics](notes.md): keep links and notes, plan with others
- [Memories](memories.md): the family diary
