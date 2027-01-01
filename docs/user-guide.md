---
title: "User Guide"
description: "What famstack can do for your family, how rooms, cards and bots work, and how to connect your phone."
group: "Use it"
order: 1
---

# User Guide

## What is famstack?

famstack is your family's private server on a Mac at home. You use it through the chat app on your phone and its pages in the browser. It files your documents, backs up your photos, keeps your notes and memories, and answers questions about them with no cloud account.

This guide is for every person in the family. To set up the server or keep it running, see the [Admin Guide](admin-guide.md).

famstack is a small project. Stop by and say hi:

- **[Discord](https://discord.gg/hfutdmmfBe):** help with the install, questions and ideas from other families.
- **[GitHub](https://github.com/famstack-dev/famstack):** bug reports and feature requests.

## What can famstack do for me?

| Use case | What it does for you | When you need it |
|---|---|---|
| [Documents](use/documents.md) | Organize all your paperwork with famstack. | A letter, an invoice, a contract or grandma's recipe arrives, and you want to find it months later. |
| [Notes and topics](use/notes.md) | Organize your thoughts, ideas and notes for a topic. | You collect ideas, links and progress for a hobby, a trip or a project. |
| [Memories](use/memories.md) | Keep your most important memories forever. | You want to keep the kids' voices, bedtime stories and family milestones. |
| [Lists](use/lists.md) | Keep the family's lists in one place. | You need the shopping list, a packing list or the upcoming dates. |
| [Reminders](use/reminders.md) | Get reminded at the right time. | You want your phone to ring and the Mac to speak at a set time. |
| [Ask and find](use/ask.md) | Find anything that the family filed. | You need a fact from something you filed, or you want to see what is coming up. |
| [Photos](use/photos.md) | Back up the photos of every phone at home. | You want the photos and videos of every phone backed up on your Mac. |
| [Email](use/email.md) | Get the family's mail in the chat. | Bills or school notices land in one mailbox, and the whole family needs them. |

## How does famstack work?

**Chat rooms.** Everything starts in your family's chat app. You get rooms for talking (**Family Room**), filing paper (**Documents Room**) and recording stories (**Memories**). You can also add capture rooms or `Topic: ...` rooms for any subject.

**The archivist.** The archivist is famstack's filing bot. It starts in Documents and Memories and reads other rooms only when you invite it. It files what you send as cards and answers questions about them.

**Cards.** Cards are how famstack organizes and connects information. A card is like an index card in a family drawer. It has a title, a date, the people, a summary, tags and your original words or files underneath. You write in the chat as always, and the archivist replies with the card in a thread.

**Stacky, the family agent.** Talk to Stacky in any room it is in by starting with `Stacky,`. Stacky keeps your lists and dates, sets reminders and answers questions from what everyone in that room may see.

Stacky also answers questions about a filed document, such as "Until when can I cancel our liability insurance?". Stacky reads the document, which can take a minute. The answer names the page and links to it. The link opens a picture of that page, with the quoted words marked in yellow. Tap the picture to open it alone and zoom in.

If two documents fit, Stacky asks which one you mean. On a Mac with less than 32 GB of memory, you get the pages that fit instead of an answer. Check the page before you act on an answer.

Some questions take Stacky longer. After 15 seconds, Stacky writes that the answer comes later and works on it in the background. Everyone else is answered meanwhile. When you write again in the same room, Stacky answers that message after the first one. When a restart cuts the work, Stacky asks you to send the question again.

Stacky answers in the language of your household (`[core] language`). When a message is long and clearly in another language, Stacky answers in that language.

> **Stacky is in beta.** In this version, Stacky can still make mistakes and answer slowly. Stacky gets a major update in the 0.6.0 releases and leaves beta then.

**The memory pages.** Open your **memory page** in the browser on any paired device. It shows everything that matters to your family: upcoming dates, open lists, topics and recent changes.

Read the full walkthrough of rooms, visibility rules and bots in [How famstack works](use/how-it-works.md).

## What else can famstack do?

- **Overnight family diary:** record a voice message in Memories tonight, and find it in your monthly diary tomorrow morning ([Memories](use/memories.md#what-happens-overnight)).
- **Email in the chat:** deliver an IMAP mailbox into a room without newsletters and without clickable phishing links ([Email](use/email.md)).
- **Voice memos:** send a voice message in any capture or topic room and famstack writes down the words on your Mac ([Voice memos](use/notes.md#voice-memos)).
- **Ask a single topic room:** ask `Archivist, ...` inside a `Topic: ...` room to search only that topic ([Ask the topic](use/notes.md#ask-the-topic)).
- **Correct or add to a card:** reply in the thread under the archivist's answer to fix a name, date or tag ([Correct a card](use/how-it-works.md#how-do-i-correct-or-add-to-a-card)).
- **Edit a card on its page:** tap the pencil to fix a title or a tag ([Edit on the page](use/memories.md#how-to-correct-a-memory-on-its-page)).
- **Automatic phone photo backup:** connect the Immich app once so every phone backs up new photos to your Mac ([Photos](use/photos.md)).
- **To-dos and dates from letters:** deadlines and appointments in letters land on your lists and calendar automatically ([Lists from letters](use/lists.md#do-letters-put-to-dos-on-lists)).
- **Nightly backups:** with the backup stacklet, famstack copies the photos, the documents, the chat and the family memory to an external drive every night. Ask the admin to turn it on ([Backups](admin-guide.md#backups)).

## How do I start?

Do these three steps once on your phone:

1. [Pair your phone](use/devices.md#how-do-i-pair-my-phone) with a QR code from the Mac.
2. [Get the family chat](use/devices.md#how-do-i-get-the-chat-on-my-phone) with **Element X**.
3. [Turn on threads](use/devices.md#why-turn-on-threads) in Element X.

See [Your phone and devices](use/devices.md) for laptops, tablets, passwords and removing a lost phone.

## Help

The bots run on the family's Mac. A Mac can restart, or its disk can be full.

| Symptom | Cause | Fix |
|---|---|---|
| No answer yet, but the message shows 👀 or "typing" | The archivist is working on a large PDF or a hard question. | Wait a minute. |
| "I couldn't read that message" | Your app had not shared the room key with the bot yet. | Send the message again. If that fails, remove the bot and invite it again. |
| No answer at all | The bot or the Mac is not running. | Send `help` in the room. If nothing comes back, tell the admin ([Troubleshooting](admin-guide.md#troubleshooting)). |
| The chat app cannot connect | The server address lacks `http://`, or the phone is not on home Wi-Fi. | Enter the server with `http://` at the front ([Get the chat](use/devices.md#how-do-i-get-the-chat-on-my-phone)). |
| "This code has expired" | A pairing code works for 10 minutes. | Ask for a new code. |
