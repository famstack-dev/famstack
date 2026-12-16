---
title: "Notes and topics: keep it from the chat, plan it together"
description: "Send links, notes, photos and voice memos to the family chat. famstack keeps them as cards, and a topic room collects everything about one plan on one page."
---

# Notes and topics: keep it from the chat, plan it together

Imagine your family plans a picnic at the lake. Homer has the grill plan and Lisa has a recipe. Marge knows the place and the time. Each of them writes in one chat room, as in any family chat. famstack keeps every message as a card, and one page shows the whole plan.

A **note** is a card that keeps your words, your photos and your files. A **bookmark** is a card that keeps a link with a summary of the page. A **topic room** is a chat room that files everything under one subject, such as "Summer picnic". To learn what a card is, read [How famstack remembers](../user-guide.md#how-famstack-remembers).

> Needs the `docs` and `code` stacklets. Titles, summaries and tags need `ai`.

## 1. Make a topic room

In Element, create a room and name it `Topic: Summer picnic`. In German, `Thema: ...` works too. Invite the archivist and the people who plan with you.

The people in the room at that moment decide who sees the topic:

| People in the room | Who sees the topic |
|---|---|
| Only you | Only you. The memory pages mark the topic with **only you**. |
| You and one or more people | The whole family. |

The archivist posts a short welcome. The welcome says what to send. To read it again, send `help` or `?`.

## 2. Turn on grouped notes

Send this in the room:

```
!config entries grouped
```

Now the messages that one person sends in a row become one note. Each person gets their own note, also when two people write at the same time. Without this setting, each message becomes a note of its own.

## 3. Write as in any chat

Marge sends three messages:

> Picnic at Lake Springfield on Saturday 27 June, from 12:00 at the north meadow by the boat house.
>
> I bring the potato salad and the lemonade. Homer does the grill, Lisa the fruit skewers.
>
> Ask Ned if we can borrow his big parasol.

Then she sends `--` as a message of its own. `--` tells the archivist that the note is complete. Without `--`, the archivist files the note 30 minutes after the last message.

While Marge writes, her first message shows 📥. On `--`, the archivist shows 👀, then ✅. It answers in the thread with the new card: the title, the people, a short summary and the tags. The title is a link to the card:

![The note "Lake Springfield Picnic Plan for June 27" with the three messages of Marge, the people and the tags](../assets/notes-grouped.png)

The archivist wrote the title and found the people and the tags. The topic is the first tag. Marge's three messages stay as she wrote them.

## 4. Add a link

Lisa sends her recipe with a link to a page about fruit salad, then `--`. The archivist keeps the link as a bookmark of the topic. The note lists the link under **To read**. The topic page shows the link inside the note of Lisa. The link is not an entry of its own.

A link with only a few words around it becomes a bookmark without a note.

## 5. Add something later: reply in the thread

Homer filed the grill plan. Later he remembers the dessert. He opens the thread under the archivist's answer and replies:

> Also: Marge bakes her apple pie for dessert.

The archivist files the note again with his reply. It answers with one line that says what changed, and the card as it is now. The card keeps both texts, and it shows who added what:

![The note "Summer picnic grill plan and assignments" names the apple pie. Below it is the reply, "Added by Homer, 15 December"](../assets/notes-added.png)

Use the thread for each change: a wrong name, a missing person, a new fact. A reply with words of its own corrects or adds. A "thanks" in the thread changes nothing.

## 6. Read the topic page

The **topic page** shows the whole plan. To open it, tap the topic's tag on one of its cards. You also find it on your memory page, under **Your topics**.

![The topic page "Summer picnic": three entries by Homer, Lisa and Marge, the list and the recent changes on the right](../assets/notes-topic.png)

The page shows these parts, from top to bottom:

1. The name of the topic, and how many cards it has.
2. **Lists** and **Recent**: the topic's lists and what changed.
3. **Up next**, when the topic has a date ahead.
4. **Entries**: the 10 newest notes and bookmarks. Each entry has the sender, the day and the text.
5. **Cards**: every card of the topic, 40 at a time.
6. **Links**: the people that the cards name.

A ✦ marks a text that the AI wrote from your messages. Tap **show the original messages** to read them as they were sent. Tap **Card** to open the full card.

## 7. Ask the topic

Ask a question in the topic room, and start with the archivist's name:

> Archivist, who brings the lemonade?

In a topic room, the archivist searches only that topic. For a wider search, ask in another room. More in [Ask and find](ask.md).

## Your own notes: a capture room

A **capture room** is a room that the archivist is in, other than the Documents Room. To make one, create a room such as "My notes" and invite the archivist. A direct chat with the archivist works the same way.

What you send there becomes a card under your own name. Homer's notes go to Homer, and Marge's notes go to Marge.

### What can I send?

| You send | You get |
|---|---|
| A link | A bookmark with a summary. Your words around the link shape the summary, for example "gift idea for Lisa: https://...". |
| Pasted text of a paragraph or more, in a room with only you and the archivist | A note. |
| Any message with a 📌 reaction | A note or a bookmark, under the name of the person who wrote it. |
| A PDF | A note with the full text. Later, you can search for any phrase in it. |
| A photo | A note with the picture, your caption and a description of the picture. |
| A `.md` or `.txt` file | A note with the same text. |
| A voice memo | A note with the words. See [Voice memos](#voice-memos). |

Short messages never become a note on their own. You can still talk in the room. In a room with other people, react 📌 to a message to keep it. A message that is kept already is not kept twice. 📌 then shows its note as it is now.

The archivist reads pages on the internet only. A link to a device at home becomes a bookmark without the page, for example a link to the router.

### In which language does the archivist write?

The archivist writes titles, summaries and facts in your family's language. For example, a German family gets a German summary of a Spanish hotel bill. Names, amounts and technical terms stay as they are. The original stays as it was. To choose another language for one room, use `!config language`:

| Command | The archivist writes in |
|---|---|
| `!config language default` | your family's language (also when nothing is set) |
| `!config language en` | English (also `de`, `es`, `fr`, `it`, `nl`, `pt`) |
| `!config language source` | the language of the link or the text |

To see the settings of the room, send `!config`.

## Voice memos

> Needs the `ai` stacklet.

Send a voice message in any capture room. The archivist writes down the words on your Mac and shows you the text. Then it files the memo as a note of its own. In a room with grouped notes, a voice memo goes into the note like any other message.

When speech is off, the archivist answers a voice memo once. It says that it cannot read voice messages now, and it files nothing. Ask the admin to turn on speech.

## Grouped notes in detail

### Which rooms can group messages?

| Room | Grouped notes |
|---|---|
| A topic room | Yes. The messages of each person make their own note. |
| Your own capture room (only you and the archivist) | Yes. |
| A room with several people and no topic | No. The archivist refuses the setting. |

To go back to one note for each message, send `!config entries single`. The welcome message of the room and `help` say which mode the room has now. The admin can change the 30 minutes with `topic_window_minutes`.

### What do the signs on my messages mean?

| Sign | Where | Meaning |
|---|---|---|
| 📥 | your first message | The archivist collects your messages. It says nothing else yet. |
| 👀 | the message that closed the group | The archivist files the note. |
| ✅ | the message that closed the group | The note is filed. The 📥 goes away. |

The message that closed the group is your `--`, or your last message when the 30 minutes closed it. Without grouped notes, the archivist puts 👀 on each message while it files it, then ✅.

### What goes into the note?

- A clean version of the words that you wrote. When your words are longer than 2000 characters, the note keeps a summary of them.
- Your photos and files.
- Your links, listed under **To read**. The archivist also keeps each link as a bookmark of the topic.

### What stays out of the note?

The archivist answers these messages at once:

- A question that ends with "?".
- A message that names the archivist.
- A message in a thread.

A group with only one message becomes the same note as without grouped notes. A group of links with fewer than four other words becomes bookmarks only, without a note.

### How do I change a message before the note is filed?

Edit the message. The note gets the new words.

## What you need

A Mac with famstack and the `docs`, `code` and `ai` stacklets. The admin turns them on, see the [Admin Guide](../admin-guide.md). Without an AI, the archivist still keeps your messages. Each card then gets the title **Capture**.

## Related

- [How famstack remembers](../user-guide.md#how-famstack-remembers): what a card is, and who sees it
- [Lists](lists.md): the to-dos of a topic
- [Ask and find](ask.md): questions, the memory pages and the family wiki
- [Documents](documents.md): letters, receipts and contracts
