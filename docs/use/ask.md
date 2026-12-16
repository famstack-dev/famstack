---
title: "Ask and find: what the family filed, in one question"
description: "Ask the archivist or Stacky in the family chat, and get an answer with its sources. Browse the memory pages and the family wiki in the browser."
---

# Ask and find: what the family filed, in one question

Imagine Homer wants to know if the car insurance pays after a night at Moe's. He does not look for the policy. He asks in the chat, and the archivist answers with the policy that it read.

famstack keeps what your family sends as cards: documents, notes, bookmarks, lists and the diary. You find them again in four ways:

| Way | Where | Best for |
|---|---|---|
| [Ask in the chat](#how-do-i-ask-a-question) | Any room with the archivist or Stacky | A fact: a date, an amount, a phone number |
| [Your memory page](#what-is-on-my-memory-page) | The browser | What is next, what changed, your lists and topics |
| [The family's page](#what-is-on-the-familys-page) | The browser | What the whole family sees, and a search over all of it |
| [The family wiki](#the-family-wiki) | The browser | The older view of what the family shares, as pages you can edit |

> Needs the `ai` stacklet. Answers from the archive need `docs` and `code`. The pages and the wiki need the `memory` stacklet.

## Memory pages or family wiki?

famstack has two views of the memory in the browser. The **memory pages** are the new view: your memory page, the family's page and the pages of each person, topic and sender. The **family wiki** is the older view. It is a separate site, and it will be replaced by the memory pages.

| | Memory pages | Family wiki |
|---|---|---|
| Address | `/memory` on the dashboard's address, or `memory.<your-domain>` | `http://<mac-ip>:42070` or `wiki.<your-domain>` |
| What you see | Your own cards and what the family shares | Only what the family shares |
| A new card | Shows at once | Shows within seconds |
| Change something | Reply in the card's thread in the chat | Edit the page in Forgejo |

## How do I ask a question?

There are two ways to ask:

- In the **Documents Room**, type your question. Search is the default there.
- In **another room**, start with the name: `Archivist, when does the car insurance renew?` You can also pick the archivist from the `@` list.

Inside a thread, a message corrects the filing. To ask a question there, pick the archivist from the `@` list.

Plain words are a search, for example "Duff Insurance" or "vaccination Bart". A question gets an answer. The archivist searches the document archive and the family's notes, and reads what it finds. It answers with numbered sources that you can check:

<img src="../assets/memory-wiki-answer.png" width="360" alt="Homer asks in the Documents Room if the car insurance covers driving after Duff beer. The archivist answers no and names the policy as source [1]">

If the first search is not enough, the archivist says that it looks deeper. It then reads the full documents.

In a [topic room](notes.md), the archivist searches only that topic. For a wider search, ask in another room.

## What does Stacky read in a room?

Stacky, the family agent, also answers from the family's memory. It answers only from what every person in the room may read. Your own notes, your page and your own lists are for you alone.

- In your own chat with Stacky, it reads your own notes and everything the family shares.
- In a room with other people, it reads only what the family shares.
- In a room where Stacky cannot tell who is in it, it answers without the family's memory.
- A [reminder](reminders.md) from Stacky does not read the memory. It runs later, when nobody is in the room.

## What is on my memory page?

Your **memory page** shows the cards that name you, and the cards in your own folder. It is in the browser, on a paired phone or computer. Its heading says hello to you by name.

The page has these parts:

| Part | What it shows |
|---|---|
| **Up next** | Dates in the next 60 days: cards with a date ahead, and to-dos that are due. Only items for you, or for no one. |
| **Lists** | The lists that have open items. |
| **Your topics** | Your topics. A topic that only you see has the mark **only you**. |
| **What changed** | The changes of the last 14 days. Changes by bots are not shown. |
| **Your bookmarks** | The links that you kept. |
| **Documents** | Your documents. |
| **Links** | The people, topics and senders that your cards name. |

A new card shows on the page at once. Some texts on the page come from the AI. The AI writes them about three minutes after the last filing, and again each night.

Under the heading is a chip for each type of card. The chip shows how many cards of that type the page has, for example "Notes 12". Tap a chip to open these cards. The link **the whole family's memory** opens the same page for the family.

## What is on the family's page?

The **family's page** shows the whole family's memory. To open it, select **the whole family's memory** on your memory page.

At the top, the page names the family and its people. Each name opens the page of that person. Then the page shows these parts:

| Part | What it shows |
|---|---|
| **Up next** | Cards with a date ahead, and to-dos that are due. |
| **Lists** | The lists that have open items. |
| **What changed** | The changes of the last 14 days. |
| **Documents** | The household's documents. |
| **Links** | The people, topics and senders that the cards name. |

On your own phone, the family's page also shows your own cards. A device that belongs to the household and to no person shows only what the family shares.

### How do I find a card?

Every memory page has a search and a menu:

- **Search the memory**: type a word, for example a name, a topic or a sender. The results are grouped by type of card.
- **The menu**: your topics, and each type of card with the number of cards. Tap a type to see all of its cards.

## The family wiki

The **family wiki** is the older view of the memory. It shows what the archivist files as pages in the browser. It has a home page, a page for each topic and a page for each sender. A sender is, for example, the insurance company or the school. The memory pages will replace the family wiki. Until then, both show the family's cards.

<img src="../assets/memory-wiki-family.webp" width="480" alt="The family wiki in the browser">

Open it at `http://<mac-ip>:42070`, or at `wiki.<your-domain>` if the admin set up a domain. It opens on a paired phone or computer, the same as the dashboard. A new filing shows on its pages within seconds. Each night, famstack updates the summaries on the home page and on the pages of the family members.

The wiki shows only what the family shares. Every paired device sees the same wiki, because the wiki cannot tell who reads it. Your own notes and your private topics are not in the wiki. They are on your [memory page](#what-is-on-my-memory-page). A link in the chat to a person or to a private topic opens the memory pages.

### How do I find a page in the wiki?

The menu on the left sorts by what you look for:

- **Recent**: the topics with a filing in the last four weeks.
- **Diary**: the family diary, month by month.
- **Topics**: everything filed about a subject, grouped by area of life (money and work, health, home, the car). A topic appears after the first filing, with the number of entries.
- **Documents**: every document by type, by year and by sender.
- **Notes & links**: every note and saved link, newest first.

The menu uses the language of your famstack.

### Can I edit a wiki page?

Yes. Every page has an edit link. You edit in Forgejo, the family's own git server. Forgejo keeps every version. The wiki is plain Markdown. If you use Obsidian, you can clone the wiki and read it there.

## What you need

A Mac with famstack and the `ai`, `docs`, `code` and `memory` stacklets. The admin turns them on, see the [Admin Guide](../admin-guide.md). Stacky needs the `agent` stacklet.

## Related

- [How famstack remembers](../user-guide.md#how-famstack-remembers): what a card is, and who sees it
- [Documents](documents.md): file a letter, ask for it later
- [Notes and topics](notes.md): keep links and notes, plan with others
