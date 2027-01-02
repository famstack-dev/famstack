---
title: "Reminders: Stacky rings at the right time"
description: "Tell Stacky in the family chat to remind you or another person at a time. The phone rings, and the Mac says the reminder aloud."
---

# Reminders: Stacky rings at the right time

Let's say it is Monday evening, and the trash goes out on Tuesday afternoon. Or you need to call someone back in ten minutes, or remember sports practice every week. A date on a [calendar list](lists.md#how-do-i-keep-dates) sits quietly until you look at it. That is what **reminders** are for. Tell **Stacky**, the family agent, when to remind you or someone else. At that exact time, the phone rings and the Mac at home says the reminder aloud.

> Needs the `agent` stacklet (Stacky) and the `core` stacklet.

## How to use it

1. Open any chat room that Stacky is in.
2. Start your message with `Stacky,` and name the time or wait, plus who and what:

   > Stacky, remind me tomorrow at 17:00 to take out the trash.

   Stacky confirms the reminder and its time. If you leave out the time, Stacky asks for one and sets nothing until you answer.
3. At the time you named, Stacky posts the reminder in that room and mentions the person so their phone rings:

   > **Stacky**: @you Take out the trash

   At the same time, the Mac says it aloud ("Reminder: Take out the trash", or "Reminder for Alex: Take out the trash" when set for someone else).
4. To check, move or cancel reminders, ask Stacky in the chat:
   - **List:** "Stacky, which reminders do I have?" Stacky lists your reminders with their times. It also names the ones you set for other people. For another person, use the name: "Which reminders does Alex have?"
   - **Move:** "Stacky, remind me about the trash at 18:00 instead." The reminder then comes at the new time only. A repeating reminder goes on repeating. If several reminders fit, Stacky asks which one you mean.
   - **Cancel:** "Stacky, cancel the trash reminder." Stacky cancels both the message and the spoken reminder. "Stacky, delete all my reminders" cancels yours and nobody else's. To cancel a reminder that you set for another person, name it. A one-time reminder is removed after it runs.

## Options and limits

### Ways to set a reminder

| Pattern | Example |
|---|---|
| After a wait | "Stacky, remind me in 3 minutes to call grandpa." |
| For another person | "Stacky, remind Alex tomorrow at 17:00 to take out the trash." |
| Every day | "Stacky, every day at 08:00, remind me to take my pills." |
| Every week | "Stacky, every Tuesday at 17:00, remind Sam about football." |

A repeating reminder runs at each scheduled time until you cancel it.

### Limits

- A reminder says only what you wrote. It reads no notes, because it runs later when nobody is in the room.
- Stacky cancels only reminders that it set. A reminder that the admin set up by hand stays.
- If the Mac is off at the scheduled time, the reminder runs when the Mac is back. After more than 15 minutes, Stacky skips it.

## What you need

A Mac with famstack and the `agent` and `core` stacklets. The admin turns them on, see the [Admin Guide](../admin-guide.md).

## Related

- [Lists](lists.md): the shopping list, to-dos and the family's dates
- [Ask and find](ask.md): what Stacky reads when you ask
- [How famstack works](how-it-works.md): rooms, bots and Stacky
