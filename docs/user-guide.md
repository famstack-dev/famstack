# User Guide

famstack is your family's server, on a Mac at home. You use it from the chat app on your phone and from its pages in the browser. famstack files your documents and keeps your notes and memories. It answers questions about them. It runs on your own Mac. You need no cloud account.

This guide is for every person in the family. To set up the server or to keep it running, see the [Admin Guide](admin-guide.md).

> [!TIP]
> **Try the Memories room.** Record a voice message for your children tonight. Tomorrow morning it is in your family diary. See [The Memories room](#the-memories-room).

## How do I start?

Do these three steps once, on your phone:

1. [Pair your phone](#how-do-i-pair-my-phone) with famstack.
2. [Get the family chat](#how-do-i-get-the-chat-on-my-phone) on your phone.
3. [Turn on threads](#why-turn-on-threads) in the chat app.

## How do I...?

| You want to | Go to |
|---|---|
| Get the chat on your phone | [How do I get the chat on my phone?](#how-do-i-get-the-chat-on-my-phone) |
| Use famstack on a laptop | [How do I add a laptop or a tablet?](#how-do-i-add-a-laptop-or-a-tablet) |
| Record the kids, keep the stories | [The Memories room](#the-memories-room) |
| Read the family diary | [The family diary](#the-family-diary) |
| Fix a name or a date in a memory | [Put a memory right](#put-a-memory-right) |
| File a letter, receipt or contract | [File documents](#file-documents) |
| Find a document again | [Ask questions](#ask-questions) |
| Save a link, note or PDF for later | [Capture rooms](#save-anything-capture-rooms) |
| Collect everything about one project | [Topic rooms](#topic-rooms) |
| Keep the shopping list, or what is still to do | [Lists](#lists) |
| Be reminded of something | [Reminders](#reminders) |
| Get email into the family chat | [Email](#email) |
| Capture a thought without typing | [Voice memos](#voice-memos) |
| Fix a wrong tag or title | [File documents](#file-documents) |
| Browse what the family knows | [The family wiki](#the-family-wiki) |

## Your phone and famstack

### What is a paired device?

A **paired device** is a phone, a laptop or a tablet that famstack knows. Pairing gives you these:

- The dashboard, the family wiki and the links in the chat open as you. famstack asks for no password there.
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

## The rooms

Your chat has a space called Family with these rooms:

- **Family Room**: the family talks here. Photos, voice memos, plans.
- **Memories**: you record your family's life here. See [The Memories room](#the-memories-room).
- **Documents Room**: the inbox for the household's paper. Every file that you send here goes into the document archive. The room appears when the admin sets up documents.
- **Server Room**: the server reports here. Status, alerts, confirmations. Only admins are in it.

The admins and the parents are in the Documents Room. Other people join only when an admin invites them, because each person in the room sees every family document. To invite a person, open the room in Element as an admin. Select **Invite** and type the name of the person. The person stays in the room after a restart of the server.

You can make more rooms. A room that you invite the archivist into becomes a [capture room](#save-anything-capture-rooms). A room named `Topic: ...` becomes a [topic room](#topic-rooms). The bot posts a short welcome when it joins. The welcome says what to send in that room. To read it again, type `help` or `?`.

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

In the Documents Room, a line of text during a scan is a search. It is a search at other times too. In a [capture room](#save-anything-capture-rooms), a line of text or a voice memo during a scan becomes a note of its own. The archivist then says that the scan is still open.

### What else can I do in the Documents Room?

- **Search.** Type any word. `insurance` finds every insurance document.
- **Show a document.** `show 42` posts document 42 in the chat.
- **Ask a question.** A message with a question mark gets an answer with sources. See [Ask questions](#ask-questions).

## Save anything: capture rooms

> Needs the `docs` and `code` stacklets.

A **capture room** is a room that the archivist is in, other than the Documents Room. The archivist keeps your notes, thoughts and links there. It writes a summary and tags for each one. With them, you find it again. To make one, create a room such as "My notes" and invite the archivist. A direct chat with the bot works the same way.

> 🔒 **Encrypted rooms and the bots.** The chat server does not turn on encryption. Your chat app can: Element X encrypts direct chats. When you invite a bot (the archivist, Stacky), you let famstack work with that room. The bot reads the room on your own Mac, encrypted or not.

A bot can answer "I couldn't read that message". See [What do I do when the bot does not answer?](#what-do-i-do-when-the-bot-does-not-answer).

### What can I send there?

- **A link** becomes a bookmark with a summary. Your words around the link shape the summary, for example "gift idea for Lisa: https://...". The archivist reads pages on the internet only. A link to a device at home (the router, for example) becomes a bookmark without the page.
- **Pasted text** of a paragraph or more becomes a note, in a room with only you and the archivist. In a room with other people, react 📌 to a message to keep it. Short messages never become a note on their own. You can still talk in the room.
- **Any message with 📌** becomes a note or a bookmark, filed under the name of the person who wrote it. A message that is kept already is not kept twice. 📌 then shows its note as it is now.
- **A PDF** becomes a note with the full text. Later, you can search for any phrase in it. For example, the rules of a card game or the school newsletter.
- **A photo** becomes a note with the picture, your caption and a description of the picture.
- **A `.md` or `.txt` file** becomes a note with the same text.
- **A voice memo.** See [Voice memos](#voice-memos).

### Where does it go?

The archivist files what you send under your own name in the family archive. Homer's notes go to Homer, Marge's notes go to Marge. The bot replies with what it filed and where.

The title in the reply is a link. Tap it to open the page of the filing, on any phone or computer at home. The page shows the facts, the full text and the history. The history says who filed it, who changed it and when. The link stays the same. It opens the page months later too.

To correct a note or a bookmark, reply in the thread of the archivist's reply. The archivist files it again with your correction.

### In which language does the archivist write?

The archivist writes titles, summaries and facts in your family's language. For example, a German family gets a German summary of a Spanish hotel bill. Names, amounts and technical terms stay as they are. The original stays as it was. To choose another language for one room, use `!config language`:

| Command | The archivist writes in |
|---|---|
| `!config language default` | your family's language (also when nothing is set) |
| `!config language en` | English (also `de`, `es`, `fr`, `it`, `nl`, `pt`) |
| `!config language source` | the language of the link or the text |

To see the settings of the room, send `!config`.

## Topic rooms

> Needs the `docs` and `code` stacklets.

A **topic room** files everything under one subject. To make one, name a room `Topic: Powerplant Picnic` (German: `Thema: ...`) and invite the archivist. Links, pasted text, PDFs and voice memos in that room go to that topic. They do not go to your own notes.

For example, plan the picnic in the room. Send the list of things to bring, the ideas for the place and the photo of the flyer. After the picnic, you have a full record that you can search.

A question in a topic room searches only that topic. Ask "Archivist, what did Lenny suggest?" in the picnic room, and the answer comes from the picnic's material.

### How do I file several messages as one note?

A **grouped note** is one note made from several messages that one person sends in a row. For example, Marge sends two photos of fabric scraps. Then Marge sends "Lisa wants the blue squares in the middle" and "and a yellow border". The archivist files one note with the two photos and the two lines.

A room starts in single mode: the archivist files each message as a note of its own. Grouped mode works in a topic room and in your own capture room.

To make a grouped note:

1. Send `!config entries grouped` in the room. The room keeps this setting until you change it.
2. Send your messages: text, photos, links and files.
3. Send `--` as a message of its own. The archivist files the note now.

If you do not send `--`, the archivist files the note 30 minutes after your last message. The admin can change the 30 minutes with `topic_window_minutes`.

To go back to one note for each message, send `!config entries single`. The welcome message of the room and `help` say which mode the room has now.

#### Which rooms can group messages?

| Room | Grouped mode |
|---|---|
| A topic room | Yes. The messages of each person make their own note, also when two people write at the same time. |
| Your own capture room (only you and the archivist) | Yes. |
| A room with several people and no topic | No. The archivist refuses the setting. |

#### What do the signs on my messages mean?

| Sign | Where | Meaning |
|---|---|---|
| 📥 | your first message | The archivist collects your messages. It says nothing else yet. |
| 👀 | the message that closed the group | The archivist files the note. |
| ✅ | the message that closed the group | The note is filed. The 📥 goes away. |

The message that closed the group is your `--`, or your last message when the 30 minutes closed it. The archivist replies to that message as it does to a single message: the card with its title, its tags and a link. To correct or add something, reply in the thread of that reply.

In single mode, the archivist puts 👀 on each message while it files it, then ✅.

#### What goes into the note?

- A clean version of the words you wrote, also when the group has photos, links or a file. When your words are longer than 2000 characters, the note keeps a summary of them. A single note does the same.
- Your photos and files.
- Your links, listed under "To read". The archivist also keeps each link as a bookmark of the topic, with the words you sent with it. The topic page shows the link inside the note, not as an entry of its own.

A group of one message becomes the same note as in single mode.

#### What stays out of the note?

The archivist answers these messages at once, as in single mode:

- A question that ends with "?".
- A message that names the archivist.
- A message in a thread.

The archivist also keeps these messages out of the note:

- A few words alone, such as "ok" or "thanks". The archivist does not file them. To keep them as a note, send `--` after them.
- A link with only a few words, such as "and this one". The archivist keeps it as a bookmark only, without a note.

#### How do I change a message before the note is filed?

Edit the message. The note gets the new words.

## Lists

> Needs the `memory` stacklet. Lists by chat need the `agent` stacklet (Stacky).

A **list** is a checklist that Stacky, the family agent, keeps for you. Examples are the shopping list, the packing list for camping and the to-dos for the school trip. Talk to Stacky in any room it is in, and start with its name. German works as well as English.

### How do I start a list?

Start a list once, with the sections in the order of the store. Then the list reads from top to bottom as you walk through the store:

> Stacky, start a list "Supermarket" with the sections Fruit & Veg, Bread, Dairy, Frozen, Drugstore.

Say what goes on a list when you start it, for example "the farmers' market on Saturday: vegetables, cheese, eggs". Stacky then knows where a new item belongs. To change the order, say "Stacky, the drugstore comes first now."

### How do I add items?

Say what you need: "Stacky, we need milk, eggs and toothpaste." Each item goes into its section. An item that you bought before goes back to its old list and section. After the first week, you do not have to say where.

You can also speak or send a photo:

- **Voice.** Hold the mic button and say "Stacky, we need milk and eggs." Stacky's answer starts with what it heard. You see a wrong word at once.
- **A photo of a handwritten list.** Send it with a caption that starts with "Stacky,", for example "Stacky, put this on the shopping list". You can also send the photo first and write the caption after it. Stacky then takes your last photo in that room from the last five minutes. It never takes a photo that another person sent.

In a room with other people, a voice message or a photo is for Stacky only when it starts with Stacky's name.

### How do I tick off items?

Say "Stacky, I got the milk and the bread." You do not have to say which list. A ticked item stays on the list for the rest of the day. Then "did we get eggs?" still has an answer. Overnight, it moves to the list's archive.

### What else can I say?

- "Stacky, I'll get the eggs at the market instead" moves them to the market list.
- "Stacky, Homer should book the tickets by Friday" puts a name and a day on an item.
- "Stacky, what's on the supermarket list?" shows the open items.
- "Stacky, we're back from camping, reset the packing list." A list that you use again and again keeps its ticks until you reset it.
- "Stacky, we don't need the hardware store list any more" deletes the list. If it still has open items, Stacky names them and asks first. The archive keeps what you bought. A new list with the same name still knows where things go.

### How do I keep dates?

A **calendar list** keeps dates. Say "Stacky, Bart has the dentist on 5 November", and the date goes on the family's calendar list. If you have no calendar list yet, Stacky starts one called Dates.

- Say the time in the same sentence ("at 10:30"). The time goes at the start of the entry.
- The next date is on top. Each entry leaves the list on the day after its date.
- The list's page in the wiki also shows the last seven days, in grey.
- An entry needs its date. If you leave it out, Stacky asks for it.

To keep a date for yourself only, say "just for me", "only mine" or "private". For example: "Stacky, put my dentist on 2 December at 9, just for me." Only you see that date. It shows on your page, in Up next and in your own chat with Stacky. Stacky does not show it in a room that you share with other people. A date that is on the family's calendar already stays there.

### Do letters put to-dos on lists?

Yes. A letter in the **Documents Room** can ask you to do something, for example "sign the permission slip by 23 October". The archivist puts it on the list of the letter's topic, with the day and a link to the letter. A letter's dates (the parents' evening, the dentist) go on the family's calendar list, with the child that the letter names.

A short note in your own words does the same, when you pin it with 📌 in a [topic room](#topic-rooms). In a topic room of your own, the to-do goes on that topic's own list. Only you see it. Long pasted text and links never become to-dos, because the tips of other people are not your chores.

The archivist does not start a list with the name of a list that the family or another person has. The to-do then stays in the note.

### Where do I see a list?

In a topic room, Stacky uses the lists of that topic. To tie a list to a room, say "Stacky, the supermarket list belongs to this room."

Each list is a page in the [family wiki](#the-family-wiki). It is also a Markdown checklist. You can tick items in Obsidian or in Forgejo's editor.

## Reminders

> Needs the `agent` stacklet (Stacky) and the `core` stacklet.

A **reminder** is a message that Stacky sends at the time you name. A calendar entry is a date to read. A reminder interrupts you.

### How do I set a reminder?

Say it in any room that Stacky is in, and start with its name. Name a time or a wait:

- "Stacky, remind me in 3 minutes to call grandpa."
- "Stacky, remind Homer tomorrow at 17:00 to take out the trash."
- "Stacky, every day at 08:00, remind me to take my pills."
- "Stacky, every Tuesday at 17:00, remind Bart about football."

Stacky answers with the reminder and its time. If you give no time, Stacky asks for one: "When should I remind you to buy milk?" It sets nothing until you answer.

### What happens at the time?

Stacky writes the text of the reminder in the room where you asked. It mentions the person, and their phone rings:

> **Stacky**: @you Call grandpa

At the same time, the Mac says it aloud:

- For the person who asked: "Reminder: Call grandpa".
- For another person: "Reminder for Homer: Take out the trash".

A reminder that repeats comes back at each time until you cancel it.

### How do I see or cancel reminders?

To see your reminders, ask "Stacky, which reminders are set?" Stacky names each reminder once. It adds the person and the next time. For example: "One reminder is set: Take out the trash, for Homer, tomorrow at 17:00".

To cancel a reminder, say "Stacky, cancel the trash reminder". Stacky answers "Trash reminder cancelled." The spoken reminder stops too. A reminder that ran once is gone after it ran.

### What are the limits?

- A reminder says only what you wrote. It reads no notes, because it runs later when nobody is in the room.
- Stacky cancels only the reminders that it set. A reminder that the admin set up by hand stays.
- If the Mac is off at the time, the reminder runs when the Mac is back. After more than 15 minutes, Stacky skips it.

## Voice memos

> Needs the `ai` stacklet.

Send a voice message in any capture room. The archivist writes down the words on your Mac and shows you the text. Then it files the memo as a note of its own.

In a topic room with grouped mode, a voice memo goes into the note like any other message. See [How do I file several messages as one note?](#how-do-i-file-several-messages-as-one-note).

When speech is off, the archivist answers a voice memo once: it cannot read voice messages now, and it files nothing. Ask the admin to turn on speech.

In the Memories room, a voice memo waits while speech is off. The archivist answers each memo with one reply that says so. The memo goes into the diary after the admin turns on speech.

## Email

> Needs the `core` stacklet, and `docs` and `code` to file the email. The admin connects the mailbox (see the [Admin Guide](admin-guide.md)).

The admin connects a mailbox to a room. Each new email then shows as a message in that room, with its attachments. The archivist files it like anything else that you capture:

- **A `Topic: ...` room** files it under that subject.
- **Another room with several people** files it in the shared family archive.
- **A private room or a direct chat** files it under your name.

Links in an email show as plain text, because a tap on a phishing link must not open it. famstack filters out newsletters and automatic email by default.

## One card for each capture

> Needs the `docs` and `code` stacklets.

Every card names a person the way your family names them, and a topic the way your topic room names it. A note, a bookmark, a letter and a diary card use the same words. A search for "Lisa" or for "Camper Van" finds all of them.

A topic that one person keeps stays private. A room with other people never shows it.

A restart or a retry can send the same message to the archivist twice. It keeps one card. The same words sent as two messages stay two cards.

A correction keeps every message you wrote. A later correction does not replace an earlier one.

## Ask questions

> Needs the `ai` stacklet. Sources from the archive need `docs` and `code`.

There are two ways to ask:

- In the **Documents Room**, type your question. Search is the default there.
- In **another room**, start with the name: `Archivist, when does the car insurance renew?` You can also pick the archivist from the `@` list.

Inside a thread, a message corrects the filing. To ask a question there, pick the archivist from the `@` list.

Plain words are a search, for example "Duff Insurance" or "vaccination Bart". A question gets an answer. The archivist searches the document archive and the family's notes, and reads what it finds. It answers with numbered sources that you can check:

> The car insurance renews on March 1, 2026 [1]. The premium is EUR 340/year [1][2].

If the first search is not enough, the archivist says that it looks deeper. It then reads the full documents.

### What does Stacky read in a room?

Stacky answers only from what every person in the room may read. Your own notes, your page and your own lists are for you alone.

- In your own chat with Stacky, it reads your own notes and everything the family shares.
- In a room with other people, it reads only what the family shares.
- In a room where Stacky cannot tell who is in it, it answers without the family's memory.
- A reminder from Stacky does not read the memory. It runs later, when nobody is in the room.

## The family wiki

> Needs the `memory` stacklet.

The **family wiki** shows everything that the archivist files, as pages in the browser. It has a home page, a page for each topic and a page for each sender. A sender is, for example, the insurance company or the school.

<img src="assets/memory-wiki-family.webp" width="480" alt="The family wiki in the browser">

Open it at `http://<mac-ip>:42070`, or at `memory.<your-domain>` if the admin set up a domain. It opens on a paired phone or computer, the same as the dashboard. A new filing shows on its pages within seconds. Each night, famstack updates the summaries on the home page and on the pages of the family members.

The wiki shows what the family shares. Every paired device sees the same wiki, because the wiki cannot tell who reads it. Your own notes and your private topics are not in the wiki. They are on the memory pages. A memory page shows each person only what is theirs and what the family shares. A link in the chat to a person or to a private topic opens the memory pages too.

A memory page has a chip under its heading for each type of card. The chip shows how many cards of that type the page has, for example "Notes 12". Tap a chip to open these cards.

### How do I find a page?

The menu on the left sorts by what you look for:

- **Recent**: the topics with a filing in the last four weeks.
- **Diary**: the family diary, month by month.
- **Topics**: everything filed about a subject, grouped by area of life (money and work, health, home, the car). A topic appears after the first filing, with the number of entries.
- **Documents**: every document by type, by year and by sender.
- **Notes & links**: every note and saved link, newest first.

The menu uses the language of your famstack.

### Can I edit a page?

Yes. Every page has an edit link. You edit in Forgejo, the family's own git server. Forgejo keeps every version. The wiki is plain Markdown. If you use Obsidian, you can clone the wiki and read it there.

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

## What do I do when the bot does not answer?

The archivist runs on the family's Mac. A Mac can restart, or its disk can be full.

| Symptom | Cause | Fix |
|---|---|---|
| No answer yet, but the message shows 👀 or "typing" | The archivist works on a big PDF or a hard question. | Wait a minute. |
| "I couldn't read that message" | Your app had not given the bot the key of the room yet. | Send the message again. If that does not help, remove the bot and invite it again. See [capture rooms](#save-anything-capture-rooms). |
| No answer at all | The bot or the Mac does not run. | Type `help` in the room. If the bot answers, it runs. If not, tell the admin. The [Admin Guide](admin-guide.md#troubleshooting) has the next steps. |
| The chat app cannot connect | The server address has no `http://`, or the phone is not on the home Wi-Fi. | Type the server in full, with `http://`. See [How do I get the chat on my phone?](#how-do-i-get-the-chat-on-my-phone). |
| "This code has expired" | The pairing code works for 10 minutes. | Ask for a new code. |

## Community

famstack is a small project. Stop by and say hi:

- **[Discord](https://discord.gg/hfutdmmfBe)**: help with the install, "is this normal?" questions, what other families do with their famstack.
- **[GitHub](https://github.com/famstack-dev/famstack)**: bug reports and feature requests. A star tells us that we should keep going.

Did famstack save you from copying photos off your phone with a cable? Then tell one other family about it.
