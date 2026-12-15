# User Guide

famstack turns the Mac in the corner into the household brain, and you use it from a messaging app on your phone. You talk, paste, photograph and ask; famstack files, transcribes, tags, categorizes and answers.

What that gets you:

- **A wikipedia of your family.** Documents, notes, links and voice memos become a curated wiki of your family life. Searchable, browsable, owned by you.
- **Paperwork that files itself.** Photograph a letter, send it to chat, done. OCR'd, tagged, findable forever.
- **Your family's memories, kept.** Your kids' voices, the funny things they said, bedtime stories in their own words. Record them in the chat and famstack turns them into a family diary you read back month by month. Your personal family story at your fingertips.
- **Answers instead of folder hunting.** Ask "when does the car insurance renew?" and get the answer, with sources.
- **Never miss a thought.** Voice memos become clean, filed, searchable notes.
- **Nothing leaves the house.** No cloud, no subscription, nobody else reading your family's life. It all runs on your own Mac.

This guide is for everyone in the family: what to type, what comes back, and what the archivist (the bot doing most of the work) can do for you.

Setting the server up, or keeping it running? That is the [Admin Guide](admin-guide.md).

> [!TIP]
> **Try the Memories room.** Record a voice message for your kids tonight, and tomorrow morning it is in your family diary. After four months of recording memos and our kids' voices, it has already become one of our most valuable artifacts. [How it works](#the-memories-room)

> [!TIP]
> **On your phone, turn on threads.** In Element X: **Settings > Labs > Threads**, then close and reopen the app. The archivist answers in threads, you correct it there, and each diary card sits in the thread under its memory. Without threads those replies land in one flat list.

## Your devices

famstack opens only on the devices it knows. A **paired device** is a phone, a laptop or a screen that famstack knows. On a paired device, these open as you without a password: the dashboard, the family wiki and every link in the chat. famstack never asks for a password or a PIN there. Your phone's lock screen protects it.

### How do I pair my phone?

The person who looks after famstack pairs your phone at the Mac. It takes one minute.

1. Ask them to click **Add a phone** next to your name on the Mac.
2. Open the camera on your phone and point it at the QR code on the Mac's screen.
3. Open the link that the camera shows.

Your phone opens **This phone is now Homer's**, with your name. The page also shows the chat app for your phone and your sign-in. The code works once, for 10 minutes. If it has expired, ask for a new one.

### How do I add a laptop or a tablet?

Your paired phone allows the new device.

1. On the laptop, open the family's home address, for example `http://simpson.local:42000`. Ask the person who looks after famstack for it.
2. The laptop shows **This browser does not know you yet** and a code such as `K7MP-4XQD`.
3. Point your phone's camera at the QR code on the laptop. Or open famstack on your phone, tap **Add a device** and type the code.
4. Your phone asks **Add this browser as Homer's?** Tap **Allow**.

The laptop then opens the dashboard by itself. If you have no paired phone yet, wait on the laptop's page. The people who look after famstack get a message in the chat. Tell them the code that the laptop shows.

### Where are my devices and my password?

Your profile shows them. Tap **Your devices** in the top bar, or open **Your profile** on your memory page. The profile shows your email, your password and your devices. Each device says when it was last seen. A device that was not seen for 30 days says since when. Your password shows only on your own devices.

On the dashboard, tap a name in the family row to see a short version of that person's profile. Tap the name again, or press Escape, to close it. Tap your own name at the top right to see your own.

On another person's profile you see their name and a link to their memory. Their devices and password show only on their own phone.

### How do I remove a lost phone?

Remove the phone from another of your devices:

1. Open famstack on your laptop or another paired device.
2. Tap **Your devices** in the top bar.
3. Tap **Remove** next to the lost phone.

The lost phone opens nothing of famstack any more. A new password does not help, because the phone used its own key. If you have no other paired device, ask the person who looks after famstack to remove it on the Mac.

### Where is my password for the apps?

The chat app and the photos app still ask for a password once. Your password is on your own paired phone:

- On the dashboard, tap **Your sign-in** on the app's card.
- The page shows your username and your password, with **Copy**.

Only your own paired devices show your password. A shared device, such as the screen in the living room, shows no password.

## Sign in to your family's chat

The family chat runs on your own Mac, not on matrix.org. Change the server once when you sign in, because the chat app signs in to matrix.org by default.

First pair your phone (see [How do I pair my phone?](#how-do-i-pair-my-phone)). Then tap "Next: sign in step by step" on your phone. That page shows these steps with your server, your username and your password, ready to copy.

You need two values:

- **Server**: the Mac's address on your home network with port 42031, for example `http://192.168.1.20:42031`. Enter it in full, with `http://` at the front. Without it, the app tries HTTPS and cannot connect.
- **Username**: your first name, in lowercase. Your password is on your paired phone (see [Where is my password for the apps?](#where-is-my-password-for-the-apps)).

### On a phone: Element X

1. Install Element X from the App Store or from Google Play.
2. Open Element X and choose to sign in. You do not need a new account.
3. Change the server from matrix.org to your family's server. Enter the server address in full.
4. The app warns that the connection is not encrypted (no HTTPS). On your home network this is correct. Continue.
5. Sign in with your username and your password.
6. If the app asks you to confirm that it is you, confirm with another device. Accept the request in Element on the Mac.
7. Allow notifications. Without them, you get no message when a new message comes in.
8. Turn on threads: **Settings > Labs > Threads**. Then close the app and open it again. famstack answers in threads.

### On a computer: Element

1. Install Element for your computer from [element.io/download](https://element.io/download).
2. Open Element and click **Sign in**.
3. Next to the server, click **Edit**. Enter the server address in full.
4. Sign in with your username and your password.
5. If Element asks you to confirm that it is you, confirm with another device. Accept the request in Element on the Mac.

## How do I...?

| You want to | Go to |
|---|---|
| Get the chat on your phone | [Sign in to your family's chat](#sign-in-to-your-familys-chat) |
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

---

## The rooms

Your chat has a space called Family with these rooms:

- **Family Room**: where the family talks. Photos, voice memos, plans, life.
- **Memories**: a place to record your family's life. More on this [below](#the-memories-room).
- **Documents Room**: the household paper inbox. Everything you drop here lands in the document archive. It appears once the admin sets up documents. The admins and the parents are in it. Children, grandparents and other people join only when an admin invites them, because anyone in the room can see every family document.
- **Server Room**: where the server talks back. Status, alerts, install confirmations. Only admins are in it.

To invite a person into the Documents Room, open the room in Element as an admin. Select **Invite** and type the person's name. The person stays in the room after a restart of the server.

You can create as many rooms as you like. Any room you invite the archivist into becomes a [capture room](#save-anything-capture-rooms), and a room named `Topic: ...` becomes a [topic room](#topic-rooms). Encrypted rooms work too: inviting a bot is your choice to let famstack read that room (see [the note below](#save-anything-capture-rooms)). The bot posts a short welcome when it joins, explaining what fits in that room. Type `help` (or just `?`) any time to read it again.

---

## File documents

> The whole flow, from the photo to the answer months later: [Documents](use/documents.md) ([Deutsch](de/use/documents.md)).

> Needs the `docs` stacklet. Auto-tagging needs `ai`.

Photograph a letter, a receipt, a contract, an insurance policy. Send the photo (or PDF) to the **Documents Room**. That's it.

The archivist OCRs it, reads it, and files it: a title, a topic tag, the family member it concerns, who sent it. It puts 👀 on your upload while it works and replaces it with ✅ when the document is filed. It answers in the thread under your upload:

> 📄 [Car insurance renewal 2026](http://192.168.1.42:42000/go/card/document-1a2b3c4d5e)
>
> 🏢 Springfield Insurance · 👤 Homer · 📅 Sun 1 Mar
>
> > Annual renewal of the family car's insurance with Springfield Insurance.
>
> - EUR 340.00/year
>
> 🏷️ insurance · car

The title is a link to the document's card. Below it are the sender, the family member and the date. Then come a short summary, the amounts, the to-dos and the tags. A document filed without an AI has only the title and a note that it has no tags.

A PDF that opens only with a password cannot be filed, in the Documents Room or in a capture room. The archivist says so. Remove the password and send the PDF again.

You can correct the filing in the thread. The archivist answers with one line that says what changed, for example "Updated Car insurance renewal 2026: Marge added". Under it is the card as it is now.

Write a caption with the upload ("this is for the tax file") and the archivist takes it into account when filing.

For multi-page documents, type `(` to open a scan session, send the pages one by one, then `)` to close it. The pages become one document. A text line that you send during the scan in the Documents Room is a search, as outside a scan. In a [capture room](#save-anything-capture-rooms), a text line or a voice memo that you send during the scan becomes a note of its own. The archivist then replies that the scan is still open.

Useful in the Documents Room:

- **Type any word to search.** `insurance` finds every insurance document. Short queries are fine.
- **`show 42`** posts document 42 into the chat.
- **Ask a question.** Anything with a question mark gets an answer with sources, not just a list. See [Ask questions](#ask-questions).

---

## Save anything: capture rooms

> Needs the `docs` and `code` stacklets.

A capture room is any room the archivist is in, except the Documents Room. Create a room ("My notes"), invite the archivist, done. DMs with the bot work the same way.
Archivist captures your notes, thoughts and links for you. The bot 
creates summaries, tags them so you can find them again and starts to build your 
personal knowledge base.

> 🔒 **Encrypted rooms and the bots.** The chat server does not turn encryption on. Your chat app may: Element X encrypts direct chats on its own. Inviting a bot (the archivist, Stacky) is your choice to let famstack work with that room. The bot reads the room on your own Mac, encrypted or not.
>
> A bot may answer "I couldn't read that message". Then your app had not given it the room's key yet. Send the message again. If it keeps happening, remove the bot and invite it again.

What you can drop there:

- **A link.** Becomes a bookmark with a summary. Write something around it ("gift idea for Lisa: https://...") and your words shape the summary. The archivist reads pages on the internet only. A link to a device at home, such as the router's page, becomes a bookmark without the page.
- **Pasted text.** In a room with only you and the archivist, a paragraph or more becomes a note on its own: summarized, tagged, kept. With other people in the room, people write long messages to each other, so the archivist keeps nothing on its own: react 📌 to a message to keep it. Short messages are never kept on their own, so you can still talk in the room.
- **Any message, with 📌.** React 📌 to a message, yours or someone else's, and the archivist keeps it as a note or a bookmark, filed under the name of whoever wrote it. A message that is kept already is not kept twice: 📌 shows its note as it is, with your changes.
- **A PDF.** Becomes a note with the full text preserved, so you can search for any phrase in it later. The UNO rules sheet, the toy manual, the school newsletter.
- **A photo or image.** Becomes a note with the picture, your caption and a description of the picture. famstack writes the description.
- **A `.md` or `.txt` file.** Becomes a note with the content kept word for word.
- **A voice memo.** See [Voice memos](#voice-memos).

To correct a note or a bookmark, reply in the thread of the archivist's filing message. The archivist files it again with your correction.

Everything you capture is filed under your own name in the family archive: Homer's pastes land in Homer's notes and bookmarks, Marge's in hers. The bot replies with what it filed and where.

**The title in the reply is a link.** Tap it to open the page of what was filed, on any phone or computer at home. The page shows the facts, the full text and the history: who filed it, who changed it and when. Under a filing, the history says what was sent and where, for example "a photo, in Marge's chat". Under a correction, it shows the words of the correction. The link stays the same, so it still opens the page months later.

**In your family's language.** The archivist writes titles, summaries and facts in your family's language, whatever language the link, photo or document is in: a Spanish hotel bill from the holiday gets a German summary in a German family. Names, amounts and technical terms stay as they are. The original stays untouched. A room can choose differently with `!config language`:

| Command | What the archivist writes in |
|---|---|
| `!config language default` | your family's language (also when nothing is set) |
| `!config language en` | always English (also `de`, `es`, `fr`, `it`, `nl`, `pt`) |
| `!config language source` | the language the link or text is written in |

`!config` on its own shows the room's settings.

---

## Topic rooms

> Needs the `docs` and `code` stacklets.

Name a room `Topic: Powerplant Picnic` (German: `Thema: ...`) and invite the archivist. Everything captured in that room files under that subject instead of your personal notes: links, pastes, PDFs, voice memos.

The room becomes the filing system. Plan the picnic in chat, drop the gear list, the location ideas, the photo of the flyer. When it's over you have a complete, searchable record of the project without ever having organized anything.

Questions asked inside a topic room automatically search just that topic. Ask "Archivist, what did Lenny suggest?" in the picnic room and the answer comes from the picnic material, not from your tax documents.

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

---

## Lists

> Needs the `memory` stacklet. Keeping lists by chat needs the `agent` stacklet (Stacky).

The shopping list, the market, the camping packing list, what still has to happen for the school trip: every list the family keeps is a checklist that Stacky, the family agent, keeps for you. Talk to it in any room it is in, starting with its name. German works as well as English.

**Start a list once, with the store in walking order.** The sections are the order you go through the shop, so the list reads top to bottom in the aisles:

> Stacky, start a list "Supermarket" with the sections Fruit & Veg, Bread, Dairy, Frozen, Drugstore.

Say what goes on a list when you start it ("the farmers' market on Saturday: vegetables, cheese, eggs"). That is how Stacky later knows where something new belongs. Changed your mind about the order? "Stacky, the drugstore comes first now."

**Then just say what you need.** "Stacky, we need milk, eggs and toothpaste." Each item lands in its section. Something you have bought before goes back to the list and the section it had, so after the first week nobody has to say where.

**Or say it, or show it.** Hold the mic button and say "Stacky, we need milk and eggs." Stacky's answer starts with what it heard, so a misheard word shows. A photo of a handwritten list works too: send it with a caption that starts with "Stacky," ("Stacky, put this on the shopping list"). In a room with others, a voice message or a photo that does not start with Stacky's name is not for Stacky, the same as typed text. You can also send the photo first and write "Stacky, put this on the shopping list" after it. Stacky then takes your most recent photo in that room from the last five minutes. It never takes a photo that another person sent.

**Tick off as you shop.** "Stacky, I got the milk and the bread." You don't have to say which list. A ticked item stays visible for the rest of the day, so "did we get eggs?" still has an answer, and moves to the list's archive overnight. The list then shows only what is still open.

More you can say:

- "Stacky, I'll get the eggs at the market instead" moves them to the market list.
- "Stacky, Homer should book the tickets by Friday" puts a name and a day on an item.
- "Stacky, what's on the supermarket list?" shows what is still open.
- "Stacky, we're back from camping, reset the packing list." Start a list you use again and again (packing, the weekly chores) as a checklist: its ticks stay until you reset it.
- "Stacky, Bart has the dentist on 5 November" puts it on the family's calendar list. If you have none yet, Stacky starts one called Dates. Say the time in the same sentence ("at 10:30") and it goes at the start of the entry. It keeps its entries in date order, the next one on top, and each one leaves the day after its date, ticked or not. Its page in the wiki still shows the last seven days, greyed out, below what is ahead. An entry needs its date, so Stacky asks for one if you leave it out.
- "Stacky, put my dentist on 2 December at 9, just for me" puts it on your own calendar, not the family's. Say "just for me", "only mine" or "private". Without those words, a date goes on the family's calendar. A date that is already on the family's calendar stays there.

  Only you see a date on your own calendar. It shows on your page and in Up next, together with the family's dates. Stacky also names it when you ask in your own chat what is on. Nobody else sees it, and Stacky does not show it in a room that you share with other people.
- "Stacky, we don't need the hardware store list any more" deletes it. If it still has open items, Stacky names them and asks first. What was bought stays in the archive, so a list started again under the same name still knows where things go.

**Letters and notes put their to-dos on lists too.** When a letter in the **Documents Room** asks you to do something ("sign the permission slip by 23 October"), the archivist puts it on the list of the letter's topic, with the day and a link back to the letter. A short note in your own words, pinned with 📌 in a [topic room](#topic-rooms) ("we should take out the trash by Friday"), does the same. In a topic room of your own, the to-do goes on that topic's own list, and only you see it. The archivist starts no list under a name that a list of the family's or of another person has: the to-do then stays in the note. Long pasted text and links never turn into to-dos: someone else's tips are not your chores. Tick these off with Stacky like anything else. A letter's dates (the parents' evening, the dentist, the school play) go on the family's calendar list the same way, with the child it names and a link back to the letter. If you have no calendar list yet, the archivist starts one called Dates.

**A list belongs to a topic.** In a topic room, Stacky uses that topic's lists. To tie an existing list to a room: "Stacky, the supermarket list belongs to this room."

Every list is a page in the [family wiki](#the-family-wiki) and a plain Markdown checklist, so you can also tick items in Obsidian or in Forgejo's editor.

---

## Reminders

> Needs the `agent` stacklet (Stacky) and the `core` stacklet.

A reminder is a message that Stacky sends at the time you name. A reminder is not a calendar entry: the calendar holds dates to read, and a reminder interrupts.

**Ask for a reminder.** Say it in any room Stacky is in, starting with its name. Name a time or a wait:

- "Stacky, remind me in 3 minutes to call grandpa."
- "Stacky, remind Homer tomorrow at 17:00 to take out the trash."
- "Stacky, every day at 08:00, remind me to take my pills."
- "Stacky, every Tuesday at 17:00, remind Bart about football."

Stacky answers with what it set and the time. If you give no time, Stacky asks for one: "When should I remind you to buy milk?" It sets nothing until you answer.

**What comes back.** At the time, Stacky writes the reminder text in the room where you asked. It mentions the person, and their phone rings:

> **Stacky**: @you Call grandpa

At the same time, the server Mac says it aloud:

- For the person who asked: "Reminder: Call grandpa".
- For someone else: "Reminder for Homer: Take out the trash".

A repeating reminder comes back at each time until you cancel it.

**List your reminders.** Ask "Stacky, which reminders are set?" Stacky names each reminder once, with the person and the next time. For example: "One reminder is set: Take out the trash, for Homer, tomorrow at 17:00".

**Cancel a reminder.** Say "Stacky, cancel the trash reminder". Stacky answers "Trash reminder cancelled." The spoken reminder goes with it. A reminder that ran once is gone after it ran.

**Limits.**

- A reminder says only what you wrote. It reads no notes, because it runs later when nobody is in the room.
- Stacky cancels only reminders that it set. A reminder that the admin set up by hand stays.
- A reminder that is due while the Mac is off runs when the Mac is back, if the time passed less than 15 minutes ago. A later one is skipped.

---

## Voice memos

> Needs the `ai` stacklet.

Send a voice message in any capture room. The archivist transcribes it on your Mac. It shows you the transcript. Then it files the memo as a note of its own.

A topic room can keep several messages as one note. A voice memo there joins the note like any other message. See [How do I file several messages as one note?](#how-do-i-file-several-messages-as-one-note).

With speech off, the archivist answers a voice memo once: it cannot read voice messages now, and nothing is filed. Ask the admin to turn speech on.

In the Memories room, a voice memo with speech off waits. The archivist answers each memo with one reply that says so. The memo goes into the diary after the admin turns speech on.

---

## Email

> Needs the `core` stacklet, plus `docs` and `code` to file what arrives. Connected by the admin (see the admin guide).

The admin points a mailbox at a room. Each new email then appears as a message in that room, with its attachments. The archivist files it like anything else you capture.

- **A `Topic: ...` room** files under that subject.
- **Any other room with several people** files under the shared family archive.
- **A private room or a direct message** files under your name.

Links in an email show as plain text. This stops anyone from tapping a phishing link. Newsletters and automated mail are filtered out by default.

---

## One card for each capture

> Needs the `docs` and `code` stacklets.

Every card names a person the way your family names them, and a topic the way your topic room names it. A note, a bookmark, a letter and a diary card use the same words. A search for "Lisa" or for "Camper Van" finds all of them.

A topic that one person keeps stays private. A room with other people never shows it.

A restart or a retry can make the same message reach the archivist twice. It keeps one card. The same words sent as two messages stay two cards.

A correction keeps every message you wrote. A later correction does not replace an earlier one.

---

## Ask questions

> Needs the `ai` stacklet. Sources from the archive need `docs` and `code`.

Two ways to ask:

- In the **Documents Room**, just type. Search is the default there.
- In **any other room**, start with its name: `Archivist, when does the car insurance renew?` Picking it from the `@` list works too. Inside a thread the name alone is not enough, because a message there corrects the filing: pick the archivist from the `@` list to ask something instead.

Plain words work as search ("Duff Insurance", "vaccination Bart"). Questions get real answers: the archivist searches the document archive and the family knowledge vault, reads what it finds, and answers with numbered sources you can check:

> The car insurance renews on March 1, 2026 [1]. The premium is EUR 340/year [1][2].

If the first pass isn't enough, it tells you it's looking deeper and reads the actual documents. Search is young (this is version 0.1 of it) but it's already the fastest way to settle "when did we..." questions at the dinner table.

### What does Stacky read in a room?

Stacky answers only from what every person in the room may read. Your own notes, your page and your own lists are for you alone.

- In your own chat with Stacky, it reads your own notes and everything the family shares.
- In a room with other people, it reads only what the family shares.
- In a room where Stacky cannot tell who is in it, it answers without the family's memory.
- A reminder from Stacky does not read the memory. It runs later, when nobody is in the room.

---

## The family wiki

> Needs the `memory` stacklet.

Everything the archivist files becomes more than a pile of documents: the memory stacklet renders it as a wiki of your family life. A home page, topic pages, a page per correspondent (the insurance company, the school, the doctor's office).

The wiki shows what the family shares. Every paired device sees the same wiki, because it cannot tell who reads it. Your own notes and your private topics are not in the wiki. Find them on the memory pages, which show each person only what is theirs and what the family shares. A link in the chat to a person or to a person's own topic opens the memory pages too. Under the heading of a memory page, a chip for each type of card shows how many cards of that type the page has, for example "Notes 12". Tap a chip to open these cards.

Open it at `http://<mac-ip>:42070` (or `memory.<your-domain>` if the admin set up a domain). It opens on a phone or computer that is paired with famstack, the same as the dashboard. A filed item shows on its pages within seconds. The written summaries of the home page and the family members' pages are updated once a night.

The menu on the left is sorted by what you look for, not by how the files are stored:

- **Recent**: the topics where something was filed in the last four weeks.
- **Diary**: the family diary, month by month.
- **Topics**: everything filed about a subject, grouped by area of life (money and work, health, home, the car, …). A topic appears once something is filed under it, with the number of entries next to it.
- **Documents**: every document by type, by year and by sender.
- **Notes & links**: every note and saved link, newest first.

The menu follows the language set for your famstack.

Every page has an edit link: edits happen in Forgejo (the family's private git server), so every change is tracked and nothing is ever lost. If you use Obsidian, you can clone the vault and browse it there; it's all plain Markdown.

---

## The Memories room

> Needs the `memory` stacklet. Voice messages need the `ai` stacklet; the cards in the room need the archivist (`docs`).

One of the most valuable things you can do with famstack has nothing to do with documents. If you try one thing, make it this room.

The Memories room keeps what photos can't: your kids' voices, the funny things they said, bedtime stories in their own words. We record a voice diary once or twice a week at the dinner table: what was funny, what was special, what the kids want to tell their future selves. Holiday diaries, first days at school, a birthday message. We wish we had started with our first son.

famstack does more than keep them. Every night it transcribes what you recorded, works out the date and who it was for, and writes it into a family diary you can read back month by month, with every recording one tap away. You don't type, tag or file anything. This is the feature that keeps gaining value.

A few habits help:

- **Send a memory in one go.** Photos, voice messages and a few lines that you send within minutes of each other are one memory. A pause of 5 minutes starts the next one. To start the next one sooner, send a message with only "--".
- **Write under your photos, not in reply to them.** A line you send after your photos is part of the memory. A reply to your own photo shows as a reply that you added.
- **Say the date.** Start a recording with "Today is the third of March", or write "on Halloween" under your photos, and famstack files the memory on that day, even if your phone uploads it a week later. Without a date, the day a photo was taken counts, if the photo still carries it. Otherwise the day you sent it counts.
- **Say who it is for.** Start with "Hi Bart, ..." and famstack files the memory as a message to Bart. The diary shows it whole, as a letter, and marks it **FOR YOU** on that person's phone.
- **Read it all on one page.** Each month shows every memory in full. A voice note has its player first. A long one shows a short summary marked ✦, the quotes in the speaker's words and the full transcript, folded. Each memory links to the Memories room and to its card.
- **Reply to add to a memory.** The diary keeps your reply, or a caption under a photo, with the memory.

The archivist does not reply to anything you post there.

### What happens overnight

Every night, famstack reads the new memories: it transcribes the recordings, and your own AI reads each one for a title, who it is about, a short summary and the facts worth finding again ("Maggie: first tooth", "Swimming badge: 25 metres"). famstack files each memory as a card in the family's archive.

In the morning, the archivist puts each new card in the thread under the last message of its memory, or under its "--". The first time, it also posts one short note in the room that says how to correct a card:

> **archivist**: ❤️ 3 new memories are in the family diary. Each has a card in the thread under its message: reply there to fix a name, a date or a fact. [Open the diary]

After two weeks without a new memory, the archivist posts one reminder, and no more until the next memory. All of these are quiet messages, so no phone buzzes. A memory you post today gets its card tomorrow morning.

### Put a memory right

The AI mishears names and gets things wrong. Correct it in the memory's thread, the way you correct a document: open the thread under the memory, and reply to its card, typed or as a voice message.

> **archivist**: 📔 **Sandcastle at the lake** · Sunday, 20 September 2026 ...
> **you** (in the thread): It was Lisa who built the tower, not Bart. And it was the 19th.

The archivist puts 👀 on your reply, puts the corrected card in the thread, and replaces the 👀 with ✅. You can correct the title, the date, who it is about, who it was for, the summary and the facts. The recorded words themselves stay as they were.

famstack saves your correction in the family's archive under your name, and the card is yours from then on: the nightly run never changes it back. To correct it again, reply in the same thread.

### The family diary

Open it from the note's link, or from **Diary** in the menu of the memory pages. The menu lists **Diary** after **The family**. A diary entry's page has a line "In the diary: November 2026". Select it to go back to that month. You read it month by month: a short opening for each month, then every memory under its day, with its title, who recorded it, a short summary, the words as they were said, the photos, and the recordings to play. For a long recording you see a few lines worth keeping, and the full transcript is one click away. A message spoken to one person appears whole.

**The month in short.** A month with 3 or more entries has a box at its top, "The month in short". The box holds a short text about the month. The AI on your own server writes it. The box says that an AI wrote it and on which day.

On a phone, a long text shows 6 lines. Tap "Show all" to read the rest. Tap "Show less" to close it again.

The text uses only entries that the whole family can read. An entry that only one person can read is not in it and is not counted. A month with fewer than 3 such entries has no box.

When entries come in or change after the text, the box says "+N newer entries". The AI updates the text a few minutes after the last new entry, and each night.

Transcription and reading run on your household's own AI, so nothing leaves your home. Your memories are just yours.

Start now. You will wish you had started earlier.

---

## When the bot doesn't answer

The archivist is software running on the family Mac, and Macs get rebooted, disks fill up, things happen.

- Give it a minute. Filing a big PDF or answering a deep question takes a moment; the read receipt and typing indicator show it's working.
- "I couldn't read that message"? Your app had not given the bot the room's key yet. Send it again, or remove the bot and invite it again (see [capture rooms](#save-anything-capture-rooms)).
- Type `help` in the room. If the bot answers, it's alive and the problem is elsewhere.
- Still nothing? Tell your admin. They'll want to run `./stack status` ([Admin Guide](admin-guide.md#troubleshooting)).

---

## Community

famstack is a small project run by a small group of people who care about it. Stop by, say hi:

- **[Discord](https://discord.gg/hfutdmmfBe)**: install help, "is this normal?" questions, what other families are doing with their stacks.
- **[GitHub](https://github.com/famstack-dev/famstack)**: bug reports, feature requests. A star is the single biggest signal we have to know whether to keep going.

If famstack saved you from another year of manually copying photos off your phone with a cable, the kindest thing you can do is tell one other family about it.
