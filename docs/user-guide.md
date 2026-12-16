# User Guide

famstack is your family's server, on a Mac at home. You use it from the chat app on your phone and from its pages in the browser. famstack files your documents and keeps your notes and memories. It answers questions about them. It runs on your own Mac. You need no cloud account.

This guide is for every person in the family. To set up the server or to keep it running, see the [Admin Guide](admin-guide.md).

> [!TIP]
> **Try the Memories room.** Record a voice message for your children tonight. Tomorrow morning it is in your family diary. See [The Memories room](#the-memories-room).

## How famstack remembers

famstack keeps what your family wants to keep as **cards**: letters, notes, links, memories and lists. A card is like an index card in a family drawer. On top, it has a title and a date. It names the people it is about, and it has a few tags and a short summary. Under them are your own words, photos and files, as you sent them.

You do not fill in a form. You write in the chat as always, and the archivist writes the card.

### Meet the archivist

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

What the archivist keeps is different in each room. See [What does the archivist keep in each room?](#what-does-the-archivist-keep-in-each-room).

### How does a chat message become a card?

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

### Which card do I get?

| You send | Where | You get |
|---|---|---|
| A photo or a PDF of a letter | The Documents Room | A **document** card. See [Documents](use/documents.md). |
| A link | A room with the archivist | A **bookmark**: the link with a summary of the page. |
| A photo, a PDF or a voice memo | A room with the archivist | A **note**. See [Notes and topics](use/notes.md). |
| A text of 100 characters or more | A room with only you and the archivist | A **note** with your text. |
| Several messages, then `--` | A topic room with grouped notes | One note for all of them. |
| Voice messages and photos with a story | The Memories room | A **diary** card, the next morning. See [The Memories room](#the-memories-room). |
| "Stacky, we need milk" | A room with Stacky | An item on a **list**. See [Lists](use/lists.md). |
| An email | A room with a mailbox | An **email** card. See [Email](#email). |

![Four cards on a phone: a note, a bookmark, a note from a PDF and a document](assets/memory-card-types.png)

A text in a room with other people stays a chat message. To keep one, react with 📌.

### Who sees a card?

| You send it in | Who sees the card |
|---|---|
| Your own room, or a room with other people | Only you. The card goes under your name. |
| A topic room that had only you in it at the start | Only you. The memory pages mark the topic with **only you**. |
| A topic room that had two or more people in it at the start | The whole family. |
| The Memories room | The whole family. |
| The Documents Room | Everyone in the Documents Room. |

Stacky follows the same rule. In a room with other people, it answers only from what the whole family sees. See [What does Stacky read in a room?](use/ask.md#what-does-stacky-read-in-a-room).

### How do I correct or add to a card?

Reply in the thread under the archivist's answer. For example, fix a wrong name or add a missing person.

The archivist files the card again with your reply. It answers with one line that says what changed, and the card as it is now. The card keeps your first message and every reply. A later reply does not replace an earlier one. A "thanks" in the thread changes nothing.

In the Memories room, a reply to the card corrects it. A reply to your memory message adds to that memory. See [Put a memory right](#put-a-memory-right).

### Where do I see my cards?

- **In the chat**: in the thread under your message.
- **On your memory page**: the dates ahead, your lists, your topics and what changed. See [What is on my memory page?](use/ask.md#what-is-on-my-memory-page).
- **On a topic page**: everything about one topic. See [Read the topic page](use/notes.md#6-read-the-topic-page).
- **In the family diary**: the memories, month by month. See [The family diary](#the-family-diary).
- **On the family's page**: what the whole family sees. See [What is on the family's page?](use/ask.md#what-is-on-the-familys-page).
- **In the family wiki**: the older view of what the family shares, as pages. The memory pages will replace it. See [Memory pages or family wiki?](use/ask.md#memory-pages-or-family-wiki).
- **In an answer**: the archivist and Stacky read the cards when you ask a question. See [Ask and find](use/ask.md).

Every card names a person the way your family names them, and a topic the way your topic room names it. A search for "Lisa" or for "Camper Van" finds every card with that name: notes, bookmarks, letters and diary cards.

A restart or a retry can send the same message to the archivist twice. It keeps one card. The same words sent as two messages stay two cards.

## How do I start?

Do these three steps once, on your phone:

1. [Pair your phone](#how-do-i-pair-my-phone) with famstack.
2. [Get the family chat](#how-do-i-get-the-chat-on-my-phone) on your phone.
3. [Turn on threads](#why-turn-on-threads) in the chat app.

## The rooms

Your chat has a space called Family with these rooms:

- **Family Room**: the family talks here. Photos, voice memos, plans.
- **Memories**: you record your family's life here. See [The Memories room](#the-memories-room).
- **Documents Room**: the inbox for the household's paper. Every file that you send here goes into the document archive. The room appears when the admin sets up documents.
- **Server Room**: the server reports here. Status, alerts, confirmations. Only admins are in it.

The admins and the parents are in the Documents Room. Other people join only when an admin invites them, because each person in the room sees every family document. To invite a person, open the room in Element as an admin. Select **Invite** and type the name of the person. The person stays in the room after a restart of the server.

You can make more rooms. A room that you [invite the archivist](#meet-the-archivist) into becomes a [capture room](use/notes.md#your-own-notes-a-capture-room). A room named `Topic: ...` becomes a [topic room](use/notes.md). The bot posts a short welcome when it joins. The welcome says what to send in that room. To read it again, type `help` or `?`.

> 🔒 **Encrypted rooms and the bots.** The chat server does not turn on encryption. Your chat app can: Element X encrypts direct chats. When you invite a bot (the archivist, Stacky), you let famstack work with that room. The bot reads the room on your own Mac, encrypted or not.

A bot can answer "I couldn't read that message". See [What do I do when the bot does not answer?](#what-do-i-do-when-the-bot-does-not-answer).

## What does the archivist keep in each room?

The archivist reads each kind of room in its own way. Its welcome in the room says the same.

### The Documents Room

| You send | The archivist |
|---|---|
| A photo, a PDF or a file | Files it in the document archive. It reads the text and adds a title, the sender and tags. |
| `(`, then the pages as photos, then `)` | Makes one PDF of the pages and files it. |
| A link to a PDF or a Google Docs file | Downloads the file and files it. |
| Any text | Searches the documents and answers. |
| `show 42` | Shows the text of document 42. |

See [Documents](use/documents.md).

### Your own room

Your own room is a direct chat with the archivist, or a room with only you and the archivist. Every card from it is only yours.

| You send | The archivist |
|---|---|
| A link | Keeps a bookmark: the link and a summary of the page. |
| A text of 100 characters or more | Keeps a note with your text. |
| A shorter text | Does nothing. To keep it, react with 📌. |
| A photo, a PDF or a file | Reads it and keeps a note with a summary. |
| A voice memo | Writes down your words and keeps a note. |

See [Your own notes](use/notes.md#your-own-notes-a-capture-room).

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

A **topic room** is a room with a name that starts with `Topic:`, for example `Topic: Camping`. The archivist keeps the same things as in the rooms above. Every card goes into the topic, and the topic has its own page.

To keep several messages as one note, type `!config entries grouped`. Then send `--` when you are done, or wait 30 minutes. See [Notes and topics](use/notes.md).

### Memories

The archivist says nothing about what you post in Memories. Each night, famstack writes the diary from your voice messages and photos. The next morning, the archivist posts each new diary card in a thread under the memory. A reply to the card corrects it. See [The Memories room](#the-memories-room).

### A room with a mailbox

The mail bot posts each new email in the room. The archivist files each email as an email card. To file an email and its attachments as one document, react with 📎. See [Email](#email).

### In every room

- To ask a question, start with the archivist's name: "Archivist, when does the car insurance end?"
- To keep a message, react with 📌 or 🔖.
- To try a failed filing again, react with 🔁.
- In a thread that the archivist did not start, it acts only when you write its name.

## What can I do with famstack?

| You want to | Read |
|---|---|
| Record the kids, keep the stories | [The Memories room](#the-memories-room) |
| Read the family diary | [The family diary](#the-family-diary) |
| Fix a name or a date in a memory | [Put a memory right](#put-a-memory-right) |
| File a letter, a receipt or a contract | [Documents](use/documents.md) |
| Find a document again, or ask a question | [Ask and find](use/ask.md) |
| Save a link, a note or a PDF for later | [Your own notes](use/notes.md#your-own-notes-a-capture-room) |
| Plan something with others in one room | [Notes and topics](use/notes.md) |
| Keep the shopping list, or what is still to do | [Lists](use/lists.md) |
| Be reminded of something | [Reminders](use/reminders.md) |
| Capture a thought without typing | [Voice memos](use/notes.md#voice-memos) |
| Get email into the family chat | [Email](#email) |
| Fix a wrong title, name or tag | [How do I correct or add to a card?](#how-do-i-correct-or-add-to-a-card) |
| See your lists, your topics and what changed | [Your memory page](use/ask.md#what-is-on-my-memory-page) |
| Browse what the family knows | [The family's page](use/ask.md#what-is-on-the-familys-page) |
| Get the chat on your phone | [How do I get the chat on my phone?](#how-do-i-get-the-chat-on-my-phone) |
| Use famstack on a laptop | [How do I add a laptop or a tablet?](#how-do-i-add-a-laptop-or-a-tablet) |

## The Memories room

> Needs the `memory` stacklet. Voice messages need the `ai` stacklet. The cards in the room need the archivist (`docs`).

The **Memories room** keeps what photos cannot: your children's voices, the funny things they said, bedtime stories in their own words. If you try one thing in famstack, try this room.

We record a voice diary once or twice a week at the dinner table. We talk about what was funny and special, and what the kids want to tell their future selves. Holiday diaries, the first day at school, a message for a birthday. We wish we had started with our first son.

Every night, famstack writes down the words of what you recorded. It finds the date and the person it was for. Then it writes the memory into a family diary that you read month by month, with each recording one tap away. You do not type, tag or file anything.

### How do I record a memory?

- **Send a memory in one go.** Photos, voice messages and a few lines that you send within minutes are one memory. After a pause of 5 minutes, the next memory starts. To start the next one sooner, send `--` as a message of its own.
- **Write under your photos, not in reply to them.** A line that you send after your photos is part of the memory. A reply to your own photo shows as a reply that you added.
- **Say the date.** Start a recording with "Today is the third of March", or write "on Halloween" under your photos. famstack then files the memory on that day, also when your phone uploads it a week later. Without a date, famstack uses the day of the photo. A photo without its day gets the day you sent it.
- **Say who it is for.** Start with "Hi Bart, ..." and famstack files the memory as a message to Bart. The diary shows it as a letter and marks it **FOR YOU** on Bart's phone.
- **Reply to add to a memory.** The diary keeps your reply, or a caption under a photo, with the memory.

The archivist does not reply to what you post in the room.

### What happens overnight

Every night, famstack reads the new memories. It writes down the words of each recording. Your own AI then reads each memory and finds a title, the people it is about and a short summary. It also finds the facts worth finding again, for example "Maggie: first tooth" or "Swimming badge: 25 metres". famstack files each memory as a card in the family's archive.

In the morning, the archivist puts each new card in a thread. The thread is under the last message of its memory, or under its `--`. The first time, it also posts a short note in the room that says how to correct a card:

> **archivist**: ❤️ 3 new memories are in the family diary. Each has a card in the thread under its message: reply there to fix a name, a date or a fact. [Open the diary]

After two weeks without a new memory, the archivist posts one reminder. It posts no more until the next memory. All these messages are quiet. No phone rings. A memory that you post today gets its card tomorrow morning.

### Put a memory right

The AI can hear a name wrong or get a fact wrong. To correct it, open the thread under the memory and reply to its card. Type the correction or send it as a voice message.

> **archivist**: 📔 **Sandcastle at the lake** · Sunday, 20 September 2026 ...
> **you** (in the thread): It was Lisa who built the tower, not Bart. And it was the 19th.

The archivist puts 👀 on your reply and puts the corrected card in the thread. Then 👀 changes to ✅. You can correct these: the title, the date, the people it is about, the person it was for, the summary and the facts. The recorded words stay as they were.

famstack saves your correction in the family's archive under your name. From then on, the card is yours. The nightly run does not change it back. To correct it again, reply in the same thread.

### The family diary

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

## File documents

> The full flow, from the photo to the answer months later: [Documents](use/documents.md) ([Deutsch](de/use/documents.md)).

> Needs the `docs` stacklet. Tags from the AI need `ai`.

Take a photo of a letter, a receipt, a contract or an insurance policy. Send the photo or the PDF to the **Documents Room**.

The archivist reads the text and files the document. It gives the document a title and a topic tag. It also adds the family member it concerns and the sender. While it works, your upload shows 👀. When the document is filed, 👀 changes to ✅. The archivist answers in the thread under your upload:

<img src="assets/documents-sent.png" width="320" alt="A photo of a letter in the Documents Room and the archivist's answer in the thread">

The title is a link to the document's card. Under it are the sender, the family member and the date. Then come a short summary, the amounts, the to-dos and the tags. Without an AI, the answer has only the title and a note that the document has no tags.

To give the archivist a hint, write a caption with the upload. For example: "this is for the tax file".

To correct the filing, reply in the thread. The archivist answers with one line that says what changed, for example "Updated Car insurance renewal 2026: Marge added". Under it is the card as it is now.

A PDF with a password cannot be filed. The archivist says so. Remove the password and send the PDF again.

### How do I file a document with several pages?

1. Type `(` to start a scan.
2. Send the pages one by one.
3. Type `)` to end the scan. The pages become one document.

In the Documents Room, a line of text during a scan is a search. It is a search at other times too. In a [capture room](use/notes.md#your-own-notes-a-capture-room), a line of text or a voice memo during a scan becomes a note of its own. The archivist then says that the scan is still open.

### What else can I do in the Documents Room?

- **Search.** Type any word. `insurance` finds every insurance document.
- **Show a document.** `show 42` posts document 42 in the chat.
- **Ask a question.** A message with a question mark gets an answer with sources. See [Ask and find](use/ask.md).

## Email

> Needs the `core` stacklet, and `docs` and `code` to file the email. The admin connects the mailbox (see the [Admin Guide](admin-guide.md)).

The admin connects a mailbox to a room. Each new email then shows as a message in that room, with its attachments. The archivist files it like anything else that you capture:

- **A `Topic: ...` room** files it under that subject.
- **Another room with several people** files it in the shared family archive.
- **A private room or a direct chat** files it under your name.

Links in an email show as plain text, because a tap on a phishing link must not open it. famstack filters out newsletters and automatic email by default.

## More things famstack does

Each feature has its own page with an example and the steps. This section gives the short version.

### Save anything: capture rooms

A **capture room** is a room that the archivist is in, other than the Documents Room. What you send there becomes a card under your own name: a link, a note, a PDF, a photo or a voice memo. See [Your own notes: a capture room](use/notes.md#your-own-notes-a-capture-room).

### Topic rooms

A **topic room** is a room named `Topic: ...`, for example `Topic: Summer picnic`. It files everything under one subject, and one page shows the whole plan. See [Notes and topics](use/notes.md).

#### How do I file several messages as one note?

Send `!config entries grouped` in a topic room or in your own capture room. Then send your messages, and `--` as a message of its own at the end. See [Grouped notes in detail](use/notes.md#grouped-notes-in-detail).

### Lists

A **list** is a checklist that Stacky keeps for you, such as the shopping list. Say "Stacky, we need milk", and the milk goes on the list. See [Lists](use/lists.md).

### Reminders

A **reminder** is a message that Stacky sends at the time you name. Your phone rings, and the Mac says the reminder aloud. See [Reminders](use/reminders.md).

### Voice memos

> Needs the `ai` stacklet.

Send a voice message in any capture room. The archivist writes down the words on your Mac and files a note. See [Voice memos](use/notes.md#voice-memos).

In the Memories room, a voice memo waits while speech is off. The archivist answers each memo with one reply that says so. The memo goes into the diary after the admin turns on speech.

### Ask questions

Type your question in the Documents Room, or start with the archivist's name in another room. The archivist answers with numbered sources that you can check. See [Ask and find](use/ask.md).

### The family wiki

The **family wiki** shows what the family shares, as pages in the browser. It is the older view of the memory, and the memory pages will replace it. See [Memory pages or family wiki?](use/ask.md#memory-pages-or-family-wiki).

## Your phone and famstack

### What is a paired device?

A **paired device** is a phone, a laptop or a tablet that famstack knows. Pairing gives you these:

- These open as you: the dashboard, the memory pages, the family wiki and the links in the chat. famstack asks for no password there.
- Your phone shows your username and your password for the chat app and the other apps.
- You can remove a lost phone from your other devices.

Your phone's lock screen protects these pages.

### How do I pair my phone?

Ask the person who looks after famstack. They show a QR code on the Mac's screen. Point your phone's camera at the code and open the link. Your phone must be on the home Wi-Fi, because the code opens an address on the home network.

<table>
<tr>
<td align="center"><img src="assets/pair-2-code.png" width="300" alt="The Mac shows Add Homer's phone with a QR code"></td>
<td align="center"><img src="assets/pair-3-paired.png" width="200" alt="The phone shows This phone is now Homer's, with the app and the sign-in"></td>
</tr>
<tr>
<td align="center">On the Mac: the QR code</td>
<td align="center">On the phone: after the scan</td>
</tr>
</table>

The code works once, for 10 minutes. If it has expired, ask for a new one.

No QR code at hand? Open the family's home address on your phone and wait for an admin to allow it. The steps are the same as for [a laptop](#how-do-i-add-a-laptop-or-a-tablet).

> **For the admin.** On the Mac, click famstack in the menu bar, then **Setup…**. In **Your family**, click **Add a phone** next to the person. The [Admin Guide](admin-guide.md#how-does-a-device-get-paired) has all ways to pair.

### How do I get the chat on my phone?

The family chat runs on your own Mac, not on matrix.org. You read it with Element X, a free app for iPhone and Android.

After the scan, your phone shows **This phone is now Homer's**. The page has a button for Element X and your sign-in: the server, your username and your password. Write down the password. Later, your [profile](#where-are-my-devices-and-my-password) shows it again.

Tap **Next: sign in step by step**. The page shows each step with your own values and **Copy**.

<img src="assets/sign-in-steps.png" width="220" alt="The sign-in guide on the phone, with eight steps">

Two steps go wrong most often:

- **Sign in manually.** Tap **Sign in manually**, not **Sign in with QR code**. You need no new account.
- **Type the server in full.** Change the server from matrix.org to your family's server. Type it with `http://` at the start, for example `http://192.168.1.20:42031`. Without `http://`, the app tries HTTPS and cannot connect.

The app then warns that the connection has no HTTPS. On your home network this is correct. Continue.

Allow notifications. Without them, your phone does not ring for a new message.

### Why turn on threads?

The archivist answers in threads. You correct a filing in its thread. Each diary card is in the thread under its memory. Without threads, all these replies are in one long list.

To turn on threads in Element X, tap **Settings > Labs > Threads**. Then close the app and open it again.

### How do I get the chat on a computer?

1. Install Element for your computer from [element.io/download](https://element.io/download).
2. Open Element and click **Sign in**.
3. Next to the server, click **Edit**. Type the server address in full, with `http://`.
4. Sign in with your username and your password.
5. If Element asks you to confirm that it is you, accept the request in Element X on your phone.

## Your devices

### How do I add a laptop or a tablet?

Your paired phone allows the new device.

1. On the laptop, open the family's home address, for example `http://simpson.local:42000`. The person who looks after famstack knows it.
2. The laptop shows **This browser does not know you yet** and a code such as `K7MP-4XQD`.
3. Point your phone's camera at the QR code on the laptop. Or open famstack on your phone, tap **Add a device** and type the code.
4. Your phone asks **Add this browser as Homer's?** Tap **Allow**.

<img src="assets/laptop-code.png" width="360" alt="The laptop shows This browser does not know you yet, a QR code and the code">

The laptop then opens the dashboard by itself. The code works for 10 minutes.

If you have no paired phone yet, keep the page open. Every admin gets a message in the chat with the code. Tell them the code that your screen shows. When an admin allows it, the browser opens the dashboard.

### Where are my devices and my password?

Your profile shows them. Tap **Your devices** in the top bar, or open **Your profile** on your memory page.

<img src="assets/devices-profile.png" width="220" alt="The profile on the phone: email, password and the list of devices">

The profile shows these:

- Your email.
- Your password, with **Show** and **Copy**. The chat app and the photos app ask for it once.
- Your devices. Each device says when famstack last saw it. A device that famstack did not see for 30 days says since when.

Your password shows only on your own paired devices. A shared device, such as the screen in the living room, shows no password. On the dashboard, each app's card also has **Your sign-in**. It shows your username and your password.

On the dashboard, tap a name in the family row to see a short version of that person's profile. To close it, tap the name again or press Escape. On another person's profile, you see the name and a link to the memory page. Their devices and their password show only on their own phone.

### How do I remove a lost phone?

Remove the phone from another of your devices:

1. Open famstack on your laptop or on another paired device.
2. Tap **Your devices** in the top bar.
3. Tap **Remove** next to the lost phone.

The lost phone then opens no famstack page. A new password does not help, because the phone uses its own key. If you have no other paired device, ask the person who looks after famstack. They remove it on the Mac.

## What do I do when the bot does not answer?

The archivist runs on the family's Mac. A Mac can restart, or its disk can be full.

| Symptom | Cause | Fix |
|---|---|---|
| No answer yet, but the message shows 👀 or "typing" | The archivist works on a big PDF or a hard question. | Wait a minute. |
| "I couldn't read that message" | Your app had not given the bot the key of the room yet. | Send the message again. If that does not help, remove the bot and invite it again. See [The rooms](#the-rooms). |
| No answer at all | The bot or the Mac does not run. | Type `help` in the room. If the bot answers, it runs. If not, tell the admin. The [Admin Guide](admin-guide.md#troubleshooting) has the next steps. |
| The chat app cannot connect | The server address has no `http://`, or the phone is not on the home Wi-Fi. | Type the server in full, with `http://`. See [How do I get the chat on my phone?](#how-do-i-get-the-chat-on-my-phone). |
| "This code has expired" | The pairing code works for 10 minutes. | Ask for a new code. |

## Community

famstack is a small project. Stop by and say hi:

- **[Discord](https://discord.gg/hfutdmmfBe)**: help with the install, "is this normal?" questions, what other families do with their famstack.
- **[GitHub](https://github.com/famstack-dev/famstack)**: bug reports and feature requests. A star tells us that we should keep going.

Did famstack save you from copying photos off your phone with a cable? Then tell one other family about it.
