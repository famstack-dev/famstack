"""The memory pages' words, in English and German.

Every label the memory's pages show ("My memory", the family's page, a
person, a topic, a sender, the documents) comes from here, so a
page and its German twin never drift, and the page modules hold layout
only. The words the card pages share with these pages (the way back to the
dashboard, the type of a card, the line about the chat on a list, the
memory that does not answer, dates in plain words) stay in
`memory_ui.words`, which this module reads, so both say them the same way.

    w = words("de")
    w["sections"]["up_next"]                 # 'Demnächst'
    counted(3, w["cards"])                   # '3 Karten'

The German follows the card pages' rules: orders and the reader in the du
form, "Gedächtnis" for the memory.

Pure: no I/O. `language` is "de" or anything else for English.
"""

from __future__ import annotations

from memory_ui.words import words as card_words

__all__ = ["words", "counted"]


def words(language: str) -> dict:
    """The labels for `language`: German for "de", else English, with the
    card pages' shared ones under `card` (`w["card"]["dashboard"]`).

        >>> words("de")["sections"]["lists"]
        'Listen'
        >>> words("fr")["hello"].format(name="Marge")
        'Hello, Marge'
    """
    code = "de" if language == "de" else "en"
    return {**WORDS[code], "card": card_words(code)}


def counted(n: int, forms: tuple[str, str]) -> str:
    """`n` with the singular or the plural of `forms` ("1 card", "{n} cards").

        >>> counted(1, ("1 card", "{n} cards")), counted(4, ("1 card", "{n} cards"))
        ('1 card', '4 cards')
    """
    return forms[0] if n == 1 else forms[1].format(n=n)


# ── The words ──────────────────────────────────────────────────────────────

WORDS = {
    "en": {
        "my_memory": "My memory", "your_memory": "Your memory", "hello": "Hello, {name}",
        "mine": ("1 card is yours or names you", "{n} cards are yours or name you"),
        "whole_family": "the whole family's memory",
        "the_family": "The family", "family_of": "The {family}",
        "cards": ("1 card", "{n} cards"),
        "sections": {"up_next": "Up next", "lists": "Lists", "topics": "Your topics",
                     "changed": "What changed", "bookmarks": "Your bookmarks",
                     "documents": "Documents", "links": "Links",
                     "main_bookmarks": "Bookmarks", "main_documents": "Documents", "recent": "Recent",
                     "entries": "Entries",
                     "their_topics": "Topics", "cards": "Cards", "sent": "Documents",
                     "newest": "Newest"},
        "empty": {"up_next": "Nothing dated ahead.", "lists": "No open list.",
                  "topics": "No topic of yours yet.",
                  "changed": "Nothing new in the last two weeks.", "recent": "Nothing new in the last two weeks.",
                  "bookmarks": "No bookmark yet.", "documents": "No document yet.",
                  "their_topics": "No topic yet.", "cards": "No card yet.", "sent": "No document yet.",
                  "newest": "No document yet.", "senders": "No sender yet."},
        "types": {"document": "Documents", "note": "Notes", "bookmark": "Bookmarks", "diary": "Diary",
                  "list": "Lists", "email": "Emails"},
        "show_only": "Your cards by type",
        "open_items": ("1 item open", "{n} items open"),
        "about_you": "{n} about you", "only_you": "only you", "latest": "Latest: {title}",
        "by_you": "by you", "by": "by {name}",
        "all_documents": "All documents",
        "newer": "‹ Newer", "older": "Older ›", "part_of": "{part} of {parts}",
        "parts_label": "Older and newer cards",
        "often_with": "Often with", "people": "People", "topics": "Topics", "senders": "Senders",
        # The frame: the header, the menu, the phone's menu button.
        "brand": "famstack memory, your page", "memory": "memory",
        "search": "Search the memory", "search_hint": "Search letters, notes, bookmarks, people …",
        "clear_search": "Clear the search", "searching": "Searching …",
        "this_device": "this device",
        "menu": "Menu", "menu_label": "The memory", "your_topics": "Your topics",
        "skip": "Skip to the page",
        # The graph pages: a person, a topic, a sender, the documents, a kind, the senders.
        "person": "Person", "topic_family": "The family's topic", "topic_own": "Own topic",
        "topic_of": "{name}'s topic",
        "topic": "Topic", "topic_nothing": "Nothing filed yet. Write in the room what you do and learn, with photos and links, and famstack files it here.",
        "topic_refused": "Not one of your topics",
        "topic_refused_why": "This topic is someone's own. famstack shows an own topic only on its owner's devices.",
        "topic_refused_do": "Ask the person who sent you the link.", "your_topics_link": "Your topics ›",
        # The key names the AI `[ai] provider` routes to (`memory_ui.ai_route`); ✦'s own words are memory_ui's.
        "topic_key": {
            "managed": "✦ beside a date: famstack's AI summarised the entry. Everything else is taken from the cards as they are.",
            "external": "✦ beside a date: your family's AI server summarised the entry. Everything else is taken from the cards as they are.",
            "": "✦ beside a date: an AI summarised the entry. Everything else is taken from the cards as they are."},
        "topic_no_more": "No more entries",
        "topic_no_more_why": "This topic has no more entries. Its first part shows the newest.",
        "topic_back": "Back to the topic ›",
        "entry_show": "show the original messages", "entry_card": "Card",
        "entry_later": ("↩ 1 message added after this text", "↩ {n} messages added after this text"),
        "chip_bookmarks": ("1 bookmark", "{n} bookmarks"), "chip_documents": ("1 document", "{n} documents"),
        "in_topic": "In this topic", "all_n": "All {n} ›",
        "open_n": ("1 open", "{n} open"), "added_to": "Added to {title}",
        "new_card": {"note": "New entry", "bookmark": "New bookmark", "document": "New document",
                     "list": "New list", "": "New card"},
        "changed_how": {"updated": "Updated", "refiled": "Filed again", "corrected": "Corrected",
                        "edited": "Edited", "changed": "Edited"},
        "profile_own": "Your profile", "profile_of": "{name}'s profile",
        "sender": "Sender", "everything": "Everything", "documents": "Documents",
        "document_count": ("1 document", "{n} documents"),
        "sender_count": ("1 sender", "{n} senders"),
        "about_name": "{n} about {name}", "only_name": "only {name}",
        "kinds_label": "Kinds of document", "newest_on": "Newest {day}",
        "not_found": "Not in the memory", "not_found_line": "The memory has no page at this address.",
        # The search page.
        "search_title": "Search", "found": ("1 match", "{n} matches"),
        "found_first": "The first {shown} of {n} matches",
        "no_match": "Nothing in the memory matches \"{q}\".",
        "ask_words": "Type a word to search the memory.",
        "groups": {"person": "People", "topic": "Topics", "correspondent": "Senders"},
        # The family diary's month page (`diary/`). `start_intro` names the room as `{room}`.
        "diary": {
            "kicker": "Family diary", "nav": "Months", "years": "Years",
            "no_earlier": "No earlier month", "no_later": "No later month",
            "entries": ("1 entry", "{n} entries"), "so_far": "so far", "recorded_by": "recorded by",
            "no_entries": "No entries", "and": "and", "month_empty": "Nothing was recorded this month.",
            "empty_title": "Nothing recorded yet",
            "empty_lead": "Your memories, kept to read back month by month. Every entry leads back to the recording.",
            "box": {"label": "✦ The month in short", "show_all": "Show all", "show_less": "Show less",
                    "written": {"managed": "written by famstack's AI on {day}",
                                "external": "written by your family's AI server on {day}", "": "written by AI on {day}"},
                    "newer": ("+1 newer entry", "+{n} newer entries"), "tip": "Written {day} · updates soon"},
            "room": "Memories",
            "start_intro": ("This diary is written from {room}, the room in your family chat. Whatever you send "
                            "there becomes an entry here: a voice message, a photo, a video, or a few lines of writing."),
            "start_hints": ("Record a voice message. It is written out here in full, and the recording stays one tap away.",
                            "Start with the date (\"Today is the third of March\"), and the entry goes on that day. "
                            "Without one, the day a photo was taken counts, else the day you sent it.",
                            "Reply to a message to add to that memory later.",
                            "Each morning a card appears in the thread under your message. Reply to it to fix a name, "
                            "a date or a fact."),
            "start_end": "There is no wrong way to use it. Press record.",
            "open_room": "Open the Memories room",
            # One entry, read in full.
            "for": "for {name}", "for_you": "FOR YOU", "recorded_on": "recorded on {day}",
            "kinds": {"voice": "Voice note", "dialogue": "Conversation", "text": "Written note",
                      "image": "Photo", "video": "Video", "file": "File"},
            "unsure_lead": "We could not tell the day.",
            "unsure_fix": "Reply to its morning card in the Memories room with the day, and it moves.",
            "in_words": "In {name}'s words", "in_their_words": "In their words", "transcript": "Full transcript",
            "unwritten": "This recording could not be written out. Listen to it above.",
            "replied": "{name} replied", "file_itself": "The file itself", "card": "Card",
        },
    },
    "de": {
        "my_memory": "Mein Gedächtnis", "your_memory": "Dein Gedächtnis", "hello": "Hallo, {name}",
        "mine": ("1 Karte gehört dir oder nennt dich", "{n} Karten gehören dir oder nennen dich"),
        "whole_family": "das Gedächtnis der ganzen Familie",
        "the_family": "Die Familie", "family_of": "{family}",
        "cards": ("1 Karte", "{n} Karten"),
        "sections": {"up_next": "Demnächst", "lists": "Listen", "topics": "Deine Themen",
                     "changed": "Was sich geändert hat", "bookmarks": "Deine Lesezeichen",
                     "documents": "Dokumente", "links": "Verweise",
                     "main_bookmarks": "Lesezeichen", "main_documents": "Dokumente", "recent": "Zuletzt",
                     "entries": "Einträge",
                     "their_topics": "Themen", "cards": "Karten", "sent": "Dokumente",
                     "newest": "Neueste"},
        "empty": {"up_next": "Nichts mit Datum in Sicht.", "lists": "Keine offene Liste.",
                  "topics": "Noch kein Thema von dir.",
                  "changed": "Nichts Neues in den letzten zwei Wochen.", "recent": "Nichts Neues in den letzten zwei Wochen.",
                  "bookmarks": "Noch kein Lesezeichen.", "documents": "Noch kein Dokument.",
                  "their_topics": "Noch kein Thema.", "cards": "Noch keine Karte.",
                  "sent": "Noch kein Dokument.", "newest": "Noch kein Dokument.",
                  "senders": "Noch kein Absender."},
        "types": {"document": "Dokumente", "note": "Notizen", "bookmark": "Lesezeichen",
                  "diary": "Tagebuch", "list": "Listen", "email": "E-Mails"},
        "show_only": "Deine Karten nach Art",
        "open_items": ("1 Punkt offen", "{n} Punkte offen"),
        "about_you": "{n} über dich", "only_you": "nur du", "latest": "Zuletzt: {title}",
        "by_you": "von dir", "by": "von {name}",
        "all_documents": "Alle Dokumente",
        "newer": "‹ Neuere", "older": "Ältere ›", "part_of": "{part} von {parts}",
        "parts_label": "Ältere und neuere Karten",
        "often_with": "Oft mit", "people": "Personen", "topics": "Themen", "senders": "Absender",
        "brand": "famstack Gedächtnis, deine Seite", "memory": "Gedächtnis",
        "search": "Das Gedächtnis durchsuchen",
        "search_hint": "Briefe, Notizen, Lesezeichen, Personen suchen …",
        "clear_search": "Suche leeren", "searching": "Suche läuft …",
        "this_device": "dieses Gerät",
        "menu": "Menü", "menu_label": "Das Gedächtnis", "your_topics": "Deine Themen",
        "skip": "Zur Seite springen",
        "person": "Person", "topic_family": "Thema der Familie", "topic_own": "Eigenes Thema",
        "topic_of": "Thema von {name}",
        "topic": "Thema", "topic_nothing": "Noch nichts abgelegt. Schreib im Raum, was du tust und lernst, mit Fotos und Links, und famstack legt es hier ab.",
        "topic_refused": "Keines deiner Themen",
        "topic_refused_why": "Dieses Thema gehört jemandem allein. famstack zeigt ein eigenes Thema nur auf den Geräten seiner Person.",
        "topic_refused_do": "Frag die Person, die dir den Link geschickt hat.", "your_topics_link": "Deine Themen ›",
        "topic_key": {
            "managed": "✦ neben einem Datum: Die KI von famstack hat den Eintrag zusammengefasst. Alles andere steht so da, wie es auf den Karten steht.",
            "external": "✦ neben einem Datum: Der KI-Server deiner Familie hat den Eintrag zusammengefasst. Alles andere steht so da, wie es auf den Karten steht.",
            "": "✦ neben einem Datum: Eine KI hat den Eintrag zusammengefasst. Alles andere steht so da, wie es auf den Karten steht."},
        "topic_no_more": "Keine weiteren Einträge",
        "topic_no_more_why": "Dieses Thema hat keine weiteren Einträge. Sein erster Teil zeigt die neuesten.",
        "topic_back": "Zurück zum Thema ›",
        "entry_show": "Originalnachrichten anzeigen", "entry_card": "Karte",
        "entry_later": ("↩ 1 Nachricht nach diesem Text ergänzt", "↩ {n} Nachrichten nach diesem Text ergänzt"),
        "chip_bookmarks": ("1 Lesezeichen", "{n} Lesezeichen"), "chip_documents": ("1 Dokument", "{n} Dokumente"),
        "in_topic": "In diesem Thema", "all_n": "Alle {n} ›",
        "open_n": ("1 offen", "{n} offen"), "added_to": "Zu {title} ergänzt",
        "new_card": {"note": "Neuer Eintrag", "bookmark": "Neues Lesezeichen", "document": "Neues Dokument",
                     "list": "Neue Liste", "": "Neue Karte"},
        "changed_how": {"updated": "Aktualisiert", "refiled": "Neu abgelegt", "corrected": "Korrigiert",
                        "edited": "Bearbeitet", "changed": "Bearbeitet"},
        "profile_own": "Dein Profil", "profile_of": "Profil von {name}",
        "sender": "Absender", "everything": "Alles", "documents": "Dokumente",
        "document_count": ("1 Dokument", "{n} Dokumente"),
        "sender_count": ("1 Absender", "{n} Absender"),
        "about_name": "{n} über {name}", "only_name": "nur {name}",
        "kinds_label": "Arten von Dokumenten", "newest_on": "Neu {day}",
        "not_found": "Nicht im Gedächtnis",
        "not_found_line": "Das Gedächtnis hat keine Seite unter dieser Adresse.",
        "search_title": "Suche", "found": ("1 Treffer", "{n} Treffer"),
        "found_first": "Die ersten {shown} von {n} Treffern",
        "no_match": "Nichts im Gedächtnis passt zu „{q}“.",
        "ask_words": "Gib ein Wort ein, um das Gedächtnis zu durchsuchen.",
        "groups": {"person": "Personen", "topic": "Themen", "correspondent": "Absender"},
        "diary": {
            "kicker": "Familientagebuch", "nav": "Monate", "years": "Jahre",
            "no_earlier": "Kein früherer Monat", "no_later": "Kein späterer Monat",
            "entries": ("1 Eintrag", "{n} Einträge"), "so_far": "bisher", "recorded_by": "aufgenommen von",
            "no_entries": "Keine Einträge", "and": "und", "month_empty": "In diesem Monat wurde nichts aufgenommen.",
            "empty_title": "Noch nichts aufgenommen",
            "empty_lead": "Eure Erinnerungen, Monat für Monat zum Nachlesen. Jeder Eintrag führt zurück zur Aufnahme.",
            "box": {"label": "✦ Der Monat in Kürze", "show_all": "Alles zeigen", "show_less": "Weniger zeigen",
                    "written": {"managed": "am {day} von der KI von famstack geschrieben",
                                "external": "am {day} vom KI-Server deiner Familie geschrieben",
                                "": "am {day} von einer KI geschrieben"},
                    "newer": ("+1 neuerer Eintrag", "+{n} neuere Einträge"), "tip": "Stand {day} · Update folgt"},
            "room": "Memories",
            "start_intro": ("Dieses Tagebuch entsteht aus {room}, dem Raum in eurem Familienchat. Alles, was ihr dort "
                            "sendet, wird hier zu einem Eintrag: eine Sprachnachricht, ein Foto, ein Video oder ein paar "
                            "Zeilen Text."),
            "start_hints": ("Nehmt eine Sprachnachricht auf. Sie wird hier vollständig ausgeschrieben, und die Aufnahme "
                            "bleibt einen Fingertipp entfernt.",
                            "Beginnt mit dem Datum (\"Heute ist der dritte März\"), dann wird der Eintrag auf diesen Tag "
                            "datiert. Ohne Datum zählt der Aufnahmetag eines Fotos, sonst der Tag, an dem ihr gesendet habt.",
                            "Antwortet auf eine Nachricht, um später etwas zu ergänzen.",
                            "Jeden Morgen erscheint im Thread unter eurer Nachricht eine Karte. Antwortet darauf, um einen "
                            "Namen, ein Datum oder eine Angabe zu korrigieren."),
            "start_end": "Es gibt kein falsches Vorgehen. Drückt auf Aufnahme.",
            "open_room": "Den Memories-Raum öffnen",
            # Ein Eintrag, ganz gelesen.
            "for": "für {name}", "for_you": "FÜR DICH", "recorded_on": "aufgenommen am {day}",
            "kinds": {"voice": "Sprachnachricht", "dialogue": "Gespräch", "text": "Textnotiz",
                      "image": "Foto", "video": "Video", "file": "Datei"},
            "unsure_lead": "Wir konnten den Tag nicht bestimmen.",
            "unsure_fix": "Antwortet auf die Morgenkarte im Memories-Raum mit dem Tag, dann wandert der Eintrag.",
            "in_words": "In Worten von {name}", "in_their_words": "In ihren Worten", "transcript": "Vollständiges Transkript",
            "unwritten": "Diese Aufnahme konnte nicht ausgeschrieben werden. Hört sie oben an.",
            "replied": "{name} hat geantwortet", "file_itself": "Die Datei selbst", "card": "Karte",
        },
    },
}
