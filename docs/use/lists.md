---
title: "Lists: tell Stacky what you need"
description: "Keep the shopping list, the packing list and the family's dates by talking to Stacky in the family chat. famstack keeps each list as a card on your Mac."
---

# Lists: tell Stacky what you need

Let's say you stand at the fridge and see that the milk is low. Or you are packing for a weekend away and keep thinking of things to bring. You say "Stacky, we need milk" into your phone. On Saturday, the person at the supermarket opens the list. The milk is under Dairy, next to the eggs someone else added.

That is what **lists** are for. A **list** is a checklist that **Stacky** keeps for you: the shopping list, a packing list or the to-dos for a school trip. Stacky is the family agent. Talk to Stacky in any room that it is in, and start with its name. German works as well as English.

> Needs Stacky (the `agent` stacklet) and the `memory` stacklet. Without Stacky, only [letters and pinned notes](#do-letters-put-to-dos-on-lists) put to-dos on lists.

## How to use it

1. Start a list once, with its sections in the order you walk through the store:

   > Stacky, start a list "Supermarket" with the sections Fruit & Veg, Bread, Dairy, Frozen, Drugstore.

   Say what goes on a list when you start it, for example "the farmers' market on Saturday: vegetables, cheese, eggs". Stacky then knows where new items belong.
2. Add items by typing, speaking or sending a photo:
   - **Text:** "Stacky, we need milk, eggs and toothpaste." An item you bought before goes back to its old list and section. An item that is still ticked on the list is open again. "Yogurt" also opens "Yogurt plain" again, when no other ticked item has that word.
   - **Voice:** hold the mic button and say "Stacky, we need milk and eggs." Stacky's answer starts with what it heard. You spot a wrong word at once.
   - **A photo of a handwritten list:** send it with a caption starting with "Stacky,", for example "Stacky, put this on the shopping list". You can also send the photo first and write the caption within five minutes. Stacky takes only your own last photo in that room.
3. Tick off items when you have them: "Stacky, I got the milk and the bread." You do not have to name the list. A ticked item stays on the list for the rest of the day, because "did we get eggs?" then still has an answer. Overnight, it moves to the list's archive.

   When a word fits several items, Stacky ticks the clear ones and asks about that word: "Which one do you mean by Yogurt: Yogurt plain or Yogurt strawberry?" Answer with one of them: "the plain one".

   Stacky can also tick all the items that the word fits. Then say which one you meant in your next message: "the plain one". That item stays ticked, and the others are open again.

   "Stacky, everything is bought" ticks one whole list. Name the lists when you mean more than one: "Everything from the supermarket and the drugstore." If it is not clear which list you mean, Stacky asks.

   You can also type the command yourself: `!memory list tick supermarket "oat milk" eggs`. Put a name of several words in quotes, because each word without quotes is an item of its own.

   Under its answer, Stacky shows what it really changed: "✓ Milk and Bread are ticked off." If this line is missing, check the list. Stacky's text alone can be wrong. When Stacky notices that it changed nothing, it says "I have not changed anything just now." Then ask again. The line also stands under other changes, such as a new reminder. A command from an extension has no such line.
4. Tick items on the list's page. Tap the box to tick an item or to open it again. The page shows "ticked by" and your name. Tap the words of an item to change them.

   Type in the field under a section and press Enter to add an item. An item that is on the list already is not added again. When someone else changed the list meanwhile, the page loads the list again.
5. Open the list from **Lists** on your memory page, or from the page of its topic. Each list is also a plain Markdown checklist that you can tick in Obsidian or Forgejo.

In a room with other people, a voice message or a photo is for Stacky only when it starts with Stacky's name.

![The list "Summer picnic" with three open to-dos. Under each to-do is a link to the note that it came from](../assets/lists-card.png)

A to-do that came from a note links back to that note.

## How do I keep dates?

A **calendar list** keeps upcoming dates. Say "Stacky, dentist appointment on 5 November", and the date goes on the family's calendar list. Without a calendar list yet, Stacky starts one called Dates.

- Include the time in the same sentence ("at 10:30") to put the time at the start of the entry.
- The next date is always on top. Each entry leaves the list on the day after its date.
- Every entry needs a date. If you leave it out, Stacky asks for it.
- To keep a date private, say "just for me", "only mine" or "private". For example: "Stacky, put my dentist on 2 December at 9, just for me." Only you see it, on your memory page under **Up next** and in your own chat with Stacky. Stacky never shows it in a shared room. A date already on the family's calendar stays there.

## Do letters put to-dos on lists?

Yes. A letter in the **Documents Room** can ask you to do something, for example "sign the permission slip by 23 October". The archivist puts it on the list of the letter's topic, with the day and a link back to the letter. A letter's dates (such as a parents' evening) go on the family's calendar list, with the person named.

A short note in your own words does the same when you pin it with 📌 in a [topic room](notes.md). In a private topic room, the to-do goes on that topic's own list and only you see it. Long pasted text and links never become to-dos, because other people's tips are not your chores.

The archivist does not start a list with the name of a list that the family or another person already has. The to-do then stays in the note.

## Options and phrases

| You want to | Example to say to Stacky |
|---|---|
| Reorder sections | "Stacky, the drugstore comes first now." |
| Move an item to another list | "Stacky, I'll get the eggs at the market instead." |
| Assign a person and a day | "Stacky, Alex should book the tickets by Friday." |
| See open items | "Stacky, what's on the supermarket list?" |
| Tie a list to a room | "Stacky, the supermarket list belongs to this room." (In a topic room, Stacky uses that topic's lists.) |
| Reset a reusable list | "Stacky, we're back from camping, reset the packing list." (Ticks stay until you reset.) |
| Delete a list | "Stacky, we don't need the hardware store list any more." Stacky asks first if open items remain. The archive keeps past items. A new list with the same name still knows where things go. |

## What you need

A Mac with famstack and the `memory` and `agent` stacklets. The admin turns them on, see the [Admin Guide](../admin-guide.md).

## Related

- [Reminders](reminders.md): a message at the exact time you name
- [Notes and topics](notes.md): plan with others in one room
- [Documents](documents.md): letters that put to-dos and dates on lists
- [How famstack works](how-it-works.md): cards, rooms and Stacky
