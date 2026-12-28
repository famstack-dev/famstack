---
title: "Email: bring a mailbox into the family chat"
description: "Connect an email mailbox to a chat room. famstack delivers new mail, filters out newsletters, keeps links safe and files each email and its attachments."
---

# Email: bring a mailbox into the family chat

Let's say bills, school notices and booking confirmations land in one email inbox. One person has to forward them to the rest of the family, or dig through old mail months later. That is what **email in the chat** is for. Connect a mailbox to a room, and famstack delivers each new email there and files it as a card.

> Needs the `core` stacklet, and `docs` and `code` to file the email. The admin connects the mailbox in `stack.toml` (see the [Admin Guide](../admin-guide.md#email-mail)).

## How to use it

1. Pick or create the chat room where the mailbox should deliver. To keep work mail and family mail apart, use separate rooms.
2. Ask the admin to connect the mailbox to that room, and invite both `@mail-bot` and `@archivist-bot` into the room.
3. Read new emails as they appear in the room, together with their attachments.
4. Open the thread under an email to read it and to see the **email** card. Reply in the thread to correct the card.
5. To read the whole of a long email, tap the title of the **email** card. The thread shows only the start of a long email.
6. To file an email and its attachments together as one document in the document archive, react with 📎.

## Where emails are filed

The room that receives the mailbox decides who sees the filed email cards:

| Room | Where the email is filed |
|---|---|
| A `Topic: ...` room | Under that topic. |
| Another room with several people | In the shared family archive. |
| A private room or a direct chat | Under your own name. |

## What famstack filters and protects

| Feature | Default behavior |
|---|---|
| **Links** | Links in an email show as plain text, because a tap on a phishing link must not open it. |
| **Newsletters and automatic mail** | Filtered out by default (mailing lists, bulk mail, auto-replies and `noreply@` senders). Personal mail that mentions "unsubscribe" stays, because famstack reads email headers only. The admin can turn filtering off with `filter_noise = false`. |
| **Your mailbox** | Read-only. famstack never marks emails as read and never deletes them from your mailbox. |
| **Emails famstack cannot read** | Skipped. One message in the room names the mailbox and the date. The email stays in your mailbox. This also applies to emails larger than 50 MB. |
| **Duplicates** | famstack tracks each email it handled. A restart does not file the same email twice. |

## What you need

A Mac with famstack and the `core`, `docs` and `code` stacklets. Most email providers need an app-specific password with IMAP turned on. The admin sets up the mailbox in `stack.toml` and `.stack/secrets.toml`, see [Email (`[mail]`)](../admin-guide.md#email-mail).

## Related

- [Documents](documents.md): file letters, receipts and PDFs from the chat
- [Notes and topics](notes.md): keep everything about one subject in a topic room
- [How famstack works](how-it-works.md): rooms, bots and cards
