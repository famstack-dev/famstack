---
title: "Documents: file it from the chat, ask for it later"
description: "Photograph a document and send it to the family chat. famstack files it on your Mac with local AI and answers questions about it months later."
---

# Documents: file it from the chat, ask for it later

Imagine you take a photo of a document and send it to your private messenger,
like WhatsApp, but local. Your Mac does the rest: it reads the text, works out
what the document is about and who it is for, and files it. When you need it
again half a year later, you just ask.

Every week brings paper: a letter from the school, the car insurance renewal, a letter from the tax office, a doctor's invoice. You read it once and need it again months later, often in a hurry. That is what the **Documents Room** is for. Send a photo or a PDF there, and the **archivist** (famstack's filing bot) reads it and files it in Paperless-ngx on your Mac. It pulls out the key facts, amounts, dates and to-dos. Everything runs on your Mac at home by default, with no cloud account.

> Needs the `docs` stacklet. Reading and filing with AI needs `ai`. Lists and dates need `memory`. Answers with sources need `code` too, because it holds the family memory.

## How to use it

1. Take a photo of the letter with your phone, or pick a PDF.
2. Send it to the **Documents Room** in the family chat. To give the archivist a hint, add a short caption such as "this is for the tax file".
3. Wait while the archivist reads it. Your upload shows 👀 while it works and ✅ when it is filed.
4. Read the archivist's reply in the thread under your upload. It shows the title (linked to the card), the sender, the person it concerns and the date. Below that are a short summary, the amounts, the to-dos and the tags.
5. Reply in the thread if anything is wrong, for example "this is Lisa's, not Bart's". The archivist files it again and answers with one line that says what changed, followed by the updated card.
6. Forget about sorting folders. Months later, type a search word or ask a question in the Documents Room.

![Homer's photo of the school letter in the Documents Room. The archivist marks it with 👀 while it reads and ✅ when it is filed, and answers in a thread.](../assets/documents-sent.png)

Here is what the archivist's reply looks like in the thread:

> 📄 [Welcome to the 2026/27 School Year](http://192.168.188.50:42000/go/card/document-1a2b3c4d5e)
>
> 🏢 Springfield Elementary School · 👤 Bart · 📅 Tue 1 Sep
>
> > A welcome letter from Springfield Elementary School to the parents of Bart
> > Simpson for the 2026/27 school year. It outlines important dates and
> > procedures for the first weeks.
>
> - ☐ Return the signed photo consent form 📅 Sat 12 Sep
>
> 🏷️ education · child · letter

Without an AI, the answer has only the title and a note that the document has no tags.

## Ask months later

In the Documents Room, type a word to search, or ask a question:

> **Homer**: Is driving under the influence of Duff allowed according to our insurance?
>
> **archivist**: No, driving under the influence of Duff is not allowed because
> the policy explicitly excludes loss or damage arising from "Driving under the
> influence of alcohol or drugs, including after visiting Moe's Tavern". [1]

The policy was filed months earlier. The archivist found it and read it in full. It quoted the clause and linked the document as the source.

![Homer's question in the Documents Room and the archivist's answer, quoting the exclusion from the Auto Insurance Policy 2026 as its source.](../assets/documents-answer.png)

In any other room, start with the archivist's name: "Archivist, when does the car insurance renew?" More in [Ask and find](ask.md).

## What else the archivist does with a letter

- **To-dos go on a list.** A task such as returning a signed form lands on the topic's list with its due date and a link to the letter. Tick it off with [Stacky](lists.md) like anything else.
- **What needs you comes first.** The documents page of the memory starts with **Needs attention**. It shows the payment reminders and the letters with an open to-do from the last eight weeks. When you tick the to-do, the letter leaves the section. A payment reminder stays for eight weeks, also after you tick its to-do.
- **Dates go on the calendar.** Events such as a parents' evening go on the family's calendar list, with the person named. Without a calendar list yet, the archivist starts one called Dates.
- **In your family's language.** The title, summary and facts are written in your family's language, whatever language the letter is in. A Spanish hotel bill gets a German summary in a German family. Names, amounts and technical terms stay as they are, and the original stays untouched.
- **The more you file, the more valuable it gets.** Its facts go into the family memory. The memory pages and the family wiki show each document on the page of every person and topic it names. The archivist recognizes returning senders such as the school or the insurer. It does so even when the name is spelled differently.

## Options and commands in the Documents Room

| You send | What happens |
|---|---|
| A photo, a PDF or a file | Files it in Paperless-ngx. Photos and scans are read with OCR on your Mac. Text PDFs are used directly. |
| `(`, then pages as photos, then `)` | Combines the pages into one PDF and files it. A line of text during a scan stays a search. |
| A link to a PDF or a Google Docs file | Downloads the file and files it. |
| A word or two (`insurance`, `vaccination`) | Lists the matching documents. |
| A message with a question mark | Searches the archive and family memory and answers with numbered sources. |
| `show 57` | Posts document 57 itself into the chat. |
| A password-protected PDF | Cannot be filed. The archivist says so. Remove the password and send it again. |

## Where your documents are

| What | Where |
|---|---|
| The originals and their text | Paperless-ngx, in the stack on your Mac (it also has its own web interface, though you do not have to open it) |
| What the archivist learned: facts, to-dos, dates | The family memory, plain Markdown files on the Mac |
| The AI that reads them | A local model on the Mac's GPU (oMLX), by default |

You can point the AI at another machine in your home or at an external provider. Then the document text goes there to be read. The archive stays on the Mac.

## What you need

A Mac with Apple Silicon. 16 GB runs it with Qwen3.5-9B: English is fine, German is noticeably weaker on long, formal letters. With 32 GB or more it runs the larger Qwen3.6-35B-A3B, which files better in every language and is the one to pick for German. The [Admin Guide](../admin-guide.md#install) has the setup.

## Related

- [How famstack works](how-it-works.md#how-do-i-correct-or-add-to-a-card): how cards and corrections work
- [Notes and topics](notes.md): links, notes and photos that are not documents
- [Email](email.md): file what arrives by mail
- [Lists](lists.md): what happens to the to-dos and dates from letters
- [Ask and find](ask.md): search and browse everything you filed
