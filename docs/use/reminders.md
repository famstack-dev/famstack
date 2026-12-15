---
title: "Reminders: Stacky rings at the right time"
description: "Tell Stacky in the family chat to remind you or another person at a time. The phone rings, and the Mac says the reminder aloud."
---

# Reminders: Stacky rings at the right time

Imagine it is Monday evening, and the trash goes out on Tuesday. You say "Stacky, remind Homer tomorrow at 17:00 to take out the trash."

On Tuesday at 17:00, Homer's phone rings, and the Mac at home says the reminder aloud.

A **reminder** is a message that Stacky sends at the time you name. Stacky is the family agent. A date on a [calendar list](lists.md#how-do-i-keep-dates) is for you to read. A reminder interrupts you.

> Needs the `agent` stacklet (Stacky) and the `core` stacklet.

## 1. Set a reminder

Say it in any room that Stacky is in, and start with its name. Name a time or a wait:

- "Stacky, remind me in 3 minutes to call grandpa."
- "Stacky, remind Homer tomorrow at 17:00 to take out the trash."
- "Stacky, every day at 08:00, remind me to take my pills."
- "Stacky, every Tuesday at 17:00, remind Bart about football."

Stacky answers with the reminder and its time. If you give no time, Stacky asks for one: "When should I remind you to buy milk?" It sets nothing until you answer.

## 2. At the time

Stacky writes the text of the reminder in the room where you asked. It mentions the person, and their phone rings:

> **Stacky**: @you Call grandpa

At the same time, the Mac says it aloud:

- For the person who asked: "Reminder: Call grandpa".
- For another person: "Reminder for Homer: Take out the trash".

A reminder that repeats comes back at each time until you cancel it.

## 3. See or cancel reminders

To see your reminders, ask "Stacky, which reminders are set?" Stacky names each reminder once. It adds the person and the next time. For example: "One reminder is set: Take out the trash, for Homer, tomorrow at 17:00".

To cancel a reminder, say "Stacky, cancel the trash reminder". Stacky answers "Trash reminder cancelled." The spoken reminder stops too. A reminder that ran once is gone after it ran.

## What are the limits?

- A reminder says only what you wrote. It reads no notes, because it runs later when nobody is in the room.
- Stacky cancels only the reminders that it set. A reminder that the admin set up by hand stays.
- If the Mac is off at the time, the reminder runs when the Mac is back. After more than 15 minutes, Stacky skips it.

## What you need

A Mac with famstack and the `agent` and `core` stacklets. The admin turns them on, see the [Admin Guide](../admin-guide.md).

## Related

- [Lists](lists.md): the shopping list, to-dos and the family's dates
- [Ask and find](ask.md): what Stacky reads when you ask
