---
title: "Notes and topics: keep it from the chat, plan it together"
description: "Send links, notes, photos and voice memos to the family chat. famstack keeps them as cards, and a topic room collects everything about one plan on one page."
---

# Notes and topics: keep it from the chat, plan it together

Let's say you have a hobby, or you are planning a trip or a summer picnic with others. You want to keep ideas, record your progress and collect links in one place. Or you just want a place to drop a quick link or voice memo for yourself. That is what **capture rooms** and **topic rooms** are for. Send everything about a subject to its room, and famstack keeps each item as a card and makes an overview page for the whole topic.

## What are rooms and topics?

A **room** is a chat room in your family's chat app. Give each room one subject, because then the things you send stay together. The archivist files what you send in a room only after you invite it into that room.

- A **capture room** keeps your notes, links and voice memos as cards. Use it as your own notebook, or share it with others.
- A **topic room** is a room named `Topic: ...`, such as `Topic: Summer picnic`. It files everything under that one subject. famstack also makes an overview page for the topic, with every note, link and photo in it.

A **note** is a card that keeps your words, your photos and your files. A **bookmark** is a card that keeps a link with a summary of the page. To learn how cards work, see [How famstack works](how-it-works.md).

> Needs the `docs` and `code` stacklets. Titles, summaries, tags and voice memos need `ai`.

## How to use a topic room

1. In Element, create a room and name it `Topic: Summer picnic` (in German, `Thema: ...` works too). Invite **Archivist** and the people who plan with you. The archivist posts a short welcome. Send `help` or `?` to read it again.
2. Turn on grouped notes if you want several messages in a row to become one note:

   ```
   !config entries grouped
   ```

   Without this setting, each link, photo, file and voice memo becomes a note of its own.
   A short text stays a chat message until somebody reacts to it with 📌, because the room is a conversation.
   With grouped notes on, each person gets their own note even when two people write at the same time.
3. Write as in any chat. Send your messages, photos and links, then send `--` as a message of its own when you are done. Without `--`, the archivist files the note 30 minutes after your last message.
4. Check the card in the thread under your message. While you write, your first message shows 📥. On `--`, the archivist shows 👀, then ✅, and replies with the new card.
5. Reply in the thread under the archivist's answer to add or correct anything later. For example, write "Also: bring the folding chairs." The archivist updates the card and keeps every reply with who added it. A "thanks" in the thread changes nothing.
6. Open the **topic page** by tapping the topic's tag on any card, or from **Your topics** on your memory page. A tag that is no topic opens a page with every card that has this tag.

![The note "Lake Springfield Picnic Plan for June 27" with the three messages of Marge, the people and the tags](../assets/notes-grouped.png)

A link with a few sentences around it is listed under **To read** inside your note and also kept as a bookmark of the topic. A link with only a few words around it becomes a bookmark without a note.

![The note "Summer picnic grill plan and assignments" names the apple pie. Below it is the reply, "Added by Homer, 15 December"](../assets/notes-added.png)

### Read the topic page

The **topic page** shows everything collected in the topic room on one page:

![The topic page "Summer picnic": three entries by Homer, Lisa and Marge, the list and the recent changes on the right](../assets/notes-topic.png)

From top to bottom, the page shows:

1. The name of the topic, and how many cards it has.
2. **Lists** and **Recent**: the topic's lists and what changed.
3. **Up next**, when the topic has a date ahead.
4. **Entries**: the 10 newest notes and bookmarks, each with the sender, the day and the text.
5. **Cards**: every card of the topic, 40 at a time.
6. **Links**: the people that the cards name.

A ✦ marks a text that the AI wrote from your messages. Tap **show the original messages** to read them as they were sent. Tap **Card** to open the full card.

### Ask the topic

Ask a question in the topic room and start with the archivist's name:

> Archivist, who brings the lemonade?

In a topic room, the archivist searches only that topic. For a wider search, ask in another room. More in [Ask and find](ask.md).

## Your own notes: a capture room

A **capture room** is any room that the archivist is in, other than the Documents Room. To make one, create a room such as "My notes" and invite **Archivist**. A direct chat with the archivist works the same way. Every card from that room goes under your own name.

| You send | You get |
|---|---|
| A link | A bookmark with a summary. Your words around the link shape the summary, for example "gift idea: https://...". |
| Pasted text of a paragraph or more (100+ characters) in a room with only you and the archivist | A note. |
| Any message with a 📌 reaction | A note or a bookmark, under the name of the person who wrote it. |
| A PDF | A note with the full text. Later, you can search for any phrase in it. |
| A photo | A note with the picture, your caption and a description of the picture. |
| A `.md` or `.txt` file | A note with the same text. |
| A voice memo | A note with your words. See [Voice memos](#voice-memos). |

Short messages never become a note on their own, because you can still chat in the room. In a room with other people, react with 📌 to a message to keep it. A message that is kept already is not kept twice. Reacting with 📌 again shows its note as it is now.

The archivist reads pages on the internet only. A link to a device at home becomes a bookmark without the page text, for example a link to the router.

## Voice memos

> Needs the `ai` stacklet.

Send a voice message in any capture room or topic room. The archivist writes down the words on your Mac, shows you the text and files the memo as a note. In a room with grouped notes, a voice memo goes into the note like any other message.

When speech is off on a smaller Mac, the archivist answers a voice memo once. It says that it cannot read voice messages now, and files nothing. Ask the admin to turn on speech.

## Options and settings

### Who sees a topic

The people in a topic room when you invite the archivist decide who sees the topic:

| People in the room at the start | Who sees the topic |
|---|---|
| Only you | Only you. The memory pages mark the topic with **only you**. |
| You and one or more people | The whole family. |

### Room commands (`!config`)

Send `!config` in a room to see its current settings.

| Command | What it does |
|---|---|
| `!config entries grouped` | Groups consecutive messages from one person into one note (in a topic room or your own capture room). |
| `!config entries single` | Files each link, photo, file and voice memo as its own note (the default). A short text needs 📌. |
| `!config process react` | In a shared room, files a message only when somebody reacts with 📌. |
| `!config process auto` | Goes back to filing links, files and voice memos automatically. |
| `!config language default` | Writes titles, summaries and facts in your family's language (the default). |
| `!config language en` | Sets the room's filing language (`en`, `de`, `es`, `fr`, `it`, `nl`, `pt`). |
| `!config language source` | Writes titles and summaries in the language of each link or text. |

A room with several people and no topic refuses `!config entries grouped`. The admin can change the 30-minute grouping window with `topic_window_minutes`.

### Grouped notes in detail

| Sign | Where | Meaning |
|---|---|---|
| 📥 | Your first message | The archivist collects your messages and says nothing else yet. |
| 👀 | The message that closed the group (`--` or your last message after 30 minutes) | The archivist is filing the note. |
| ✅ | The message that closed the group | The note is filed, and 📥 goes away. |

- **What goes into the note:** a clean version of your words, your photos and files, and your links listed under **To read**. If your words are longer than 2000 characters, the note keeps a summary. Each link is also kept as a bookmark.
- **What stays out of the note:** these are answered at once: a question ending with `?`, a message that names the archivist and a message in a thread.
- **Short groups:** a group with one message files like a single message. A group of links with fewer than four other words becomes bookmarks only, without a note.
- **Edit before filing:** edit a message while 📥 is still shown, and the filed note gets the new words.

## What you need

A Mac with famstack and the `docs`, `code` and `ai` stacklets. The admin turns them on, see the [Admin Guide](../admin-guide.md). Without an AI, the archivist still keeps your messages. Each card then gets the title **Capture**.

## Related

- [How famstack works](how-it-works.md): what a card is, the rooms and who sees what
- [Lists](lists.md): the to-dos of a topic
- [Ask and find](ask.md): questions, the memory pages and the family wiki
- [Documents](documents.md): letters, receipts and contracts
