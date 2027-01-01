---
title: "Ask and find: what the family filed, in one question"
description: "Ask the archivist or Stacky in the family chat, and get an answer with its sources. Browse the memory pages in the browser."
---

# Ask and find: what the family filed, in one question

Let's say you need the school's phone number on a sick morning, or want to check what your car insurance covers. Or you want to see what dates and tasks are coming up this month. You do not dig through folders or old chats. That is what **asking in the chat** and the **memory pages** are for. Ask a question and get an answer with numbered sources, or browse everything your family filed in the browser.

famstack gives you three ways to find what was filed:

| Way | Where | Best for |
|---|---|---|
| [Ask in the chat](#how-to-ask-a-question) | Any room with the archivist or Stacky | A specific fact: a date, an amount, a phone number |
| [Your memory page](#what-is-on-my-memory-page) | The browser | What is next, what changed, your lists and your topics |
| [The family's page](#what-is-on-the-familys-page) | The browser | What the whole family sees, and a search over all of it |

> Needs the `ai` stacklet. Answers from the archive need `docs` and `code`. The memory pages need the `memory` stacklet.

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

Stacky can also look at the pictures of a card: a photo in a note, or a page of a filed document. Ask for example `Stacky, what does the receipt in the kitchen photo say?` or `Stacky, what is on page 3 of the lease?`. Stacky looks at up to three pictures for one question. If the AI model on your Mac cannot see pictures, Stacky says so.

## How to send something to another person

Ask Stacky to tell someone something, or to send them a link: `Stacky, send Alex the link to the dental insurance`. In your own chat with Stacky you leave out the name.

- Stacky posts the message in that person's own chat with Stacky. It starts with your name: "From Sam: ...".
- Under the answer you see "✓ Sent to Alex."
- When a name fits two people, Stacky asks who you mean and sends nothing. Capitals make no difference: "mama" is the same as "Mama".
- Stacky writes only to people of the family who have their own chat with it. It sends at most three messages at once.
- Stacky sends only links that it looked up for this message, such as the link of a card. It does not send a link with an address after its host that no lookup gave, such as one that you type yourself. A bare host name, such as `www.example.org`, goes out as text.
- A link opens only for people who may see the card.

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

## Where are the memory pages?

The memory pages are on the dashboard's address, under `/memory`. If the admin set up a domain, open `memory.<your-domain>`. A new card shows at once.

An older famstack had a separate family wiki. A bookmark of the wiki now opens your memory page.

## Can I read the memory without famstack?

Yes. Each card is a plain Markdown file in Forgejo, the family's own git server. Forgejo keeps every version. You can clone the files and read or edit them in Obsidian.

## What you need

A Mac with famstack and the `ai`, `docs`, `code` and `memory` stacklets. Stacky needs the `agent` stacklet. The admin turns them on, see the [Admin Guide](../admin-guide.md).

## Related

- [How famstack works](how-it-works.md): what a card is, the rooms and who sees what
- [Documents](documents.md): file a letter, ask for it later
- [Notes and topics](notes.md): keep links and notes, plan with others
- [Memories](memories.md): the family diary
