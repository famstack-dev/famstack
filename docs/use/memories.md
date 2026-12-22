---
title: "Memories: keep the voices and stories in a family diary"
description: "Record voice messages and share photos in the Memories room. Overnight, famstack writes down the words and turns them into a monthly family diary."
---

# Memories: keep the voices and stories in a family diary

Let's say a child says something funny at the dinner table. Or you want to keep a holiday story, a birthday message or the first day at school. Photos hold what the day looked like, not the voices or the words. That is what the **Memories room** is for. Send voice messages, photos and short lines there. Overnight, famstack turns them into a **family diary**, without typing, tagging or filing.

The Memories room is the main reason that famstack exists. It becomes more valuable every year. Keep your most important memories forever. Keep the voices of your kids, the funny and the sad moments, and everything that time takes from us.

> Needs the `memory` stacklet. Voice messages and summaries need the `ai` stacklet. The diary cards in the room need the archivist (`docs`).

## How to use it

1. Open the **Memories** room in Element X.
2. Record a voice message, send photos or write a few lines in one go. Everything you send within 5 minutes becomes one memory.
3. Say the date when it matters, for example "Today is the third of March" or "on Halloween". famstack then files the memory on that day, even if you send it a week later.
4. Say who the message is for when you record a letter to one person, for example "Hi Alex, ...". The diary shows it as a letter and marks it **FOR YOU** on that person's phone.
5. Send `--` when your memory is complete. The archivist then posts a diary card in the thread under your memory within a few minutes. Without `--`, the card comes the next morning.

The archivist says nothing when you post in the Memories room.

## What happens overnight

Every night, famstack reads the new memories. It writes down the words of each recording on your Mac. Your local AI then reads each memory and finds a title, the people it is about and a short summary. It also finds facts worth finding again, for example "first tooth" or "swimming badge: 25 metres". famstack files each memory as a card in the family's archive.

In the morning, the archivist posts each new card in a thread. The thread is under the last message of its memory, or under its `--`. The first time, it also posts a short note in the room that explains how to correct a card:

> **archivist**: ❤️ 3 new memories are in the family diary. Each has a card in the thread under its message: reply there to fix a name, a date or a fact. [Open the diary]

After two weeks without a new memory, the archivist posts one reminder. It posts no more until the next memory. All these messages are quiet. No phone rings. A memory that you post today gets its card tomorrow morning.

### How do I get the card sooner?

Send `--` as a message of its own after your memory. The archivist then files the memory and posts its card within a few minutes. It files only the memories that are complete since the last card. Two `--` within 2 minutes give one run now and one run 2 minutes later. The morning run files what the `--` did not, for example a late reply.

When speech is off on a smaller Mac, a voice memo waits in the room. The archivist answers each memo once to say so. The memo goes into the diary after the admin turns on speech.

## How to correct a memory

The AI can hear a name wrong or get a fact wrong. To correct a memory:

1. Open the thread under the memory in the **Memories** room.
2. Reply to the archivist's diary card, by typing or with a voice message.

> **archivist**: 📔 **Sandcastle at the lake** · Sunday, 20 September 2026 ...
> **you** (in the thread): It was Lisa who built the tower, not Bart. And it was the 19th.

The archivist puts 👀 on your reply and posts the corrected card in the thread. Then 👀 changes to ✅. You can correct these fields: the title, the date, the people it is about, the person it was for, the summary and the facts. The recorded words stay as they were.

famstack saves your correction in the family's archive under your name. From then on, the card is yours. The nightly run does not change it back. It also keeps the card when someone deletes the memory's messages from the room. To correct it again, reply in the same thread.

### How to correct a memory on its page

You can also change the title, the people and the tags of a memory on its page. You need a phone that is paired as you, or the Mac's own browser.

1. Open the memory's page.
2. Tap the pencil ✎ next to the date in the top right corner.
3. Tap the title and type. Press Enter, or tap somewhere else, to keep it. Press Escape to put the old title back.
4. Tap the "×" on a person or a tag to remove it. Tap "+" to add one, type the name, and press Enter.
5. Tap **Done** when you are finished.

Each change is saved at once, and "Saved · Undo" shows under it. Tap **Undo** to put back your last change. The memory's history then says "Marge changed it".

If someone else changed the memory after you opened its page, "Someone changed this card meanwhile." shows and nothing is saved. Tap **Reload** to see the memory as it is now, then make your change again.

The pencil shows only on a card that you may change: a card of the whole family, or one of your own. The kitchen tablet and other shared devices show no pencil.

## The family diary

To open the diary, tap the link in the archivist's note. Or select **Diary** in the menu of the memory pages. **Diary** comes after **The family** in the menu. The page of a diary entry has a line such as "In the diary: November 2026". Select it to go back to that month.

Each month starts with a short opening. Then every memory follows under its day, with these parts:

- the title and the person who recorded it;
- a short summary;
- the words as they were said, the photos and the recordings to play.

A voice note has its player first. A long recording shows a short summary marked ✦ and a few quotes in the speaker's words. The full transcript is one click away. A message to one person shows in full.

**The month in short.** A month with 3 or more entries has a box at the top, "The month in short". The AI on your own server writes a short text about the month. The box says that an AI wrote it and on which day.

On a phone, a long text shows 6 lines. Tap **Show all** to read the rest. Tap **Show less** to close it again.

The text uses only entries that the whole family can read. An entry that only one person can read is not in it and is not counted. A month with fewer than 3 such entries has no box.

When entries come in or change after the text, the box says "+N newer entries". The AI updates the text a few minutes after the last new entry, and each night.

Your own AI writes down and reads the memories. Nothing leaves your home.

## Options and habits

| Situation | What to do | What happens |
|---|---|---|
| One memory with several messages | Send photos, voice messages and lines within 5 minutes | famstack groups them into one diary entry. |
| Two separate memories right away | Send `--` as a message of its own between them | The next message starts a new memory at once. |
| Caption for your photos | Write a line right after your photos, not as a reply | The line becomes part of the memory. |
| Add to an earlier memory | Reply directly to your memory message | The diary keeps your reply with that memory. |
| Fix a name, date or fact | Reply to the archivist's card in the thread | The archivist updates the card and keeps your correction. |
| Fix the title, people or tags | Tap the pencil on the memory's page | Each change is saved at once, with "Saved · Undo". |
| No date in the message | Send without saying a date | famstack uses the day of the photo, or the day you sent it. |

## What you need

A Mac with famstack and the `memory`, `ai` and `docs` stacklets. The admin turns them on, see the [Admin Guide](../admin-guide.md#memory-memory-optional).

## Related

- [How famstack works](how-it-works.md): rooms, bots and cards
- [Notes and topics](notes.md#voice-memos): voice memos for everyday notes
- [Photos](photos.md): automatic photo backup from every phone
- [Ask and find](ask.md): search the family's memory and browse the memory pages
