---
title: "How famstack works: rooms, bots and cards"
description: "How famstack turns chat messages into cards: the rooms, the archivist, Stacky, who sees what, how to correct a card and how encrypted rooms work."
---

# How famstack works: rooms, bots and cards

famstack runs on a Mac at home. You use it from the family chat on your phone and from its pages in the browser. You do not fill in forms. You write in the chat as always, and famstack keeps what matters as **cards**.

## What is a card?

A **card** is like an index card in a family drawer. famstack keeps letters, notes, links, memories, emails and lists as cards. On top, a card has a title and a date. It names the people it is about, and it has a few tags and a short summary. Under them are your own words, photos and files, as you sent them.

```
your message  ──▶  the archivist files it  ──▶  the card, in the thread
                    👀 while it works
                    ✅ when it is done
```

1. Send a message: a photo of a letter, a link, a few lines or a voice memo.
2. The archivist puts 👀 on your message while it works. When the card is ready, 👀 changes to ✅.
3. The archivist answers in the thread under your message. The answer shows the card: the title, the people, the day, a short summary and the tags.
4. Tap the title to open the card's page, on any paired phone or computer. The page shows the facts, the full text and the history. The history says who filed the card, who changed it and when.

The link to a card stays the same. It opens the card months later too.

Every card names a person the way your family names them, and a topic the way your topic room names it. A search for a person or a topic finds every card with that name: notes, bookmarks, letters and diary cards.

A restart or a retry can send the same message to the archivist twice. It keeps one card. The same words sent as two messages stay two cards.

## The rooms

Your chat has a space called **Family** with these rooms:

- **Family Room**: the family talks here. Photos, voice memos and plans.
- **Memories**: you record your family's stories here. See [Memories](memories.md).
- **Documents Room**: the inbox for the household's paper. Every file that you send here goes into the document archive. The room appears when the admin sets up documents.
- **Server Room**: the server reports here. Status, alerts and confirmations. Only admins are in it.

The admins and the parents are in the Documents Room. Other people join only when an admin invites them, because each person in the room sees every family document. To invite a person, open the room in Element as an admin. Select **Invite** and type the name of the person. The person stays in the room after a restart of the server.

You can make more rooms and invite the archivist into them. Use such a room for these things:

- collect links and notes;
- keep everything about a hobby in one place;
- drop your thoughts and ideas when you are on the go;
- plan a trip with others.

A room that you invite the archivist into becomes a [capture room](notes.md#your-own-notes-a-capture-room). A room named `Topic: ...` becomes a [topic room](notes.md). The bot posts a short welcome when it joins. The welcome says what to send in that room. To read it again, type `help` or `?`.

## Meet the archivist

The **archivist** is famstack's filing bot. In the chat, its name is **Archivist**. It reads what you send in its rooms and files it as a card. It also answers your questions about the cards.

The archivist is in two rooms from the start:

- **Documents Room**: its own room. It files the household's paper here.
- **Memories**: it posts the cards of the family diary here.

The archivist is not in the Family Room or in your direct chats. It reads a room only after somebody invites it, because you decide where famstack keeps things.

To invite the archivist into a room:

1. Open the room in Element.
2. Select **Invite**.
3. Type `archivist` and select **Archivist**.

The archivist joins at once. It posts a welcome that says what it keeps in this room. To read the welcome again, type `help` or `?`.

To have a room only for yourself, start a direct chat with the archivist. The cards from that room are only yours.

## What does the archivist keep in each room?

The archivist reads each kind of room in its own way. Its welcome in the room says the same.

### The Documents Room

| You send | The archivist |
|---|---|
| A photo, a PDF or a file | Files it in the document archive. It reads the text and adds a title, the sender and tags. |
| A link to a PDF or a Google Docs file | Downloads the file and files it. |
| Any text | Searches the documents and answers. |
| `show 42` | Shows the text of document 42. |

See [Documents](documents.md).

### Your own room

Your own room is a direct chat with the archivist, or a room with only you and the archivist. Every card from it is only yours.

| You send | The archivist |
|---|---|
| A link | Keeps a bookmark: the link and a summary of the page. |
| A text of 100 characters or more | Keeps a note with your text. |
| A shorter text | Does nothing. To keep it, react with 📌. |
| A photo, a PDF or a file | Reads it and keeps a note with a summary. |
| A voice memo | Writes down your words and keeps a note. |

See [Your own notes](notes.md#your-own-notes-a-capture-room).

### A room with other people

For example, the Family Room after you invite the archivist. Each card goes under the name of the person who sent the message.

| You send | The archivist |
|---|---|
| A link | Keeps a bookmark. |
| A text | Does nothing, because it is chat. To keep it, react with 📌. |
| A photo, a PDF or a file | Reads it and keeps a note with a summary. |
| A voice memo | Writes down the words and keeps a note. |

To have the archivist act only when you ask, type `!config process react` in the room. Then it keeps a message only when somebody reacts with 📌. To go back, type `!config process auto`.

### A topic room

A **topic room** is a room with a name that starts with `Topic:`, for example `Topic: Camping`. In German, `Thema: ...` works too. The archivist keeps the same things as in the rooms above. Every card goes into the topic, and the topic has its own page.

To keep several messages as one note, type `!config entries grouped`. Then send `--` when you are done, or wait 30 minutes. See [Notes and topics](notes.md).

### Memories

The archivist says nothing about what you post in Memories. Each night, famstack writes the diary from your voice messages and photos. The next morning, the archivist posts each new diary card in a thread under the memory. Send `--` after a memory to get its card within a few minutes. A reply to the card corrects it. See [Memories](memories.md).

### A room with a mailbox

The mail bot posts each new email in the room. The archivist files each email as an email card. To file an email and its attachments as one document, react with 📎. See [Email](email.md).

### In every room

- To ask a question, start with the archivist's name: "Archivist, when does the car insurance end?"
- To keep a message, react with 📌 or 🔖.
- To try a failed filing again, react with 🔁.
- In a thread that the archivist did not start, it acts only when you write its name.

## Which card do I get?

| You send | Where | You get |
|---|---|---|
| A photo or a PDF of a letter | The Documents Room | A **document** card. See [Documents](documents.md). |
| A link | A room with the archivist | A **bookmark**: the link with a summary of the page. |
| A photo, a PDF or a voice memo | A room with the archivist | A **note**. See [Notes and topics](notes.md). |
| A text of 100 characters or more | A room with only you and the archivist | A **note** with your text. |
| Several messages, then `--` | A topic room with grouped notes | One note for all of them. |
| Voice messages and photos with a story | The Memories room | A **diary** card, the next morning, or a few minutes after a `--`. See [Memories](memories.md). |
| "Stacky, we need milk" | A room with Stacky | An item on a **list**. See [Lists](lists.md). |
| An email | A room with a mailbox | An **email** card. See [Email](email.md). |

![Four cards on a phone: a note, a bookmark, a note from a PDF and a document](../assets/memory-card-types.png)

A text in a room with other people stays a chat message. To keep one, react with 📌.

## Who sees a card?

| You send it in | Who sees the card |
|---|---|
| Your own room, or a room with other people | Only you. The card goes under your name. |
| A topic room that had only you in it at the start | Only you. The memory pages mark the topic with **only you**. |
| A topic room that had two or more people in it at the start | The whole family. |
| The Memories room | The whole family. |
| The Documents Room | Everyone in the Documents Room. |

Stacky follows the same rule. In a room with other people, it answers only from what the whole family sees. See [What does Stacky read in a room?](ask.md#what-does-stacky-read-in-a-room).

## How do I correct or add to a card?

Reply in the thread under the archivist's answer. For example, fix a wrong name or add a missing person.

The archivist files the card again with your reply. It answers with one line that says what changed, and the card as it is now. The card keeps your first message and every reply. A later reply does not replace an earlier one. A "thanks" in the thread changes nothing.

You can also change a note's title, people and tags on its page. Tap the pencil ✎ next to the date. Then type a new title, or tap "×" or "+" on a person or a tag. Each change is saved at once. See [How to correct a memory on its page](memories.md#how-to-correct-a-memory-on-its-page).

In the Memories room, a reply to the card corrects it. A reply to your memory message adds to that memory. See [How to correct a memory](memories.md#how-to-correct-a-memory).

## Where do I see my cards?

- **In the chat**: in the thread under your message.
- **On your memory page**: the dates ahead, your lists, your topics and what changed. See [What is on my memory page?](ask.md#what-is-on-my-memory-page).
- **On a topic page**: everything about one topic. See [Read the topic page](notes.md#read-the-topic-page).
- **In the family diary**: the memories, month by month. See [The family diary](memories.md#the-family-diary).
- **On the family's page**: what the whole family sees. See [What is on the family's page?](ask.md#what-is-on-the-familys-page).
- **In the family wiki**: the older view of what the family shares, as pages. The memory pages will replace it. See [Memory pages or family wiki?](ask.md#memory-pages-or-family-wiki).
- **In an answer**: the archivist and Stacky read the cards when you ask a question. See [Ask and find](ask.md).

## Meet Stacky, the family agent

**Stacky** is the family agent. You talk to Stacky in any room that it is in, and start your message with `Stacky,`. Stacky keeps your [lists and dates](lists.md), sends [reminders](reminders.md) and answers questions from the family memory.

In your own chat with Stacky, it reads your own notes and everything the family shares. In a room with other people, it reads only what the whole family shares. See [What does Stacky read in a room?](ask.md#what-does-stacky-read-in-a-room).

## Encrypted rooms and the bots

> 🔒 **Encrypted rooms and the bots.** The chat server does not turn on encryption. Your chat app can: Element X encrypts direct chats. When you invite a bot (the archivist or Stacky), you let famstack work with that room. The bot reads the room on your own Mac, encrypted or not.

A bot can answer "I couldn't read that message" when your chat app had not shared the room key with it yet. Send the message again. If that does not help, remove the bot and invite it again. See [Help](../user-guide.md#help).

## Related

- [User Guide](../user-guide.md): overview of what famstack can do
- [Your phone and devices](devices.md): pair a phone, set up the chat and manage your devices
- [Ask and find](ask.md): questions, the memory pages and the family wiki
