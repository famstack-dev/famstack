"""Each memory reads in full on the diary's month, as in the mock.

    /memory/diary/2026/11    the entries: head, the recording first, the gist, quotes, files, replies, links

Driven through the tools server's FastAPI app (the Browser DSL), read the way a
browser without JavaScript reads the page. The memory is memory's test instance
(a real curator over a bare repository, its media store holding the files)
with diary cards written the way the compile writes them. The topic page draws
its entries with the same module (`memory_ui.entry`); its own test
(`test_topic_page_entries.py`) pins that they look as before.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

import pytest

from stacklets.memory.bot.diary.card import Card, files
from stacklets.memory.bot.diary.entries import Entry
from stacklets.memory.bot.diary.sources import files_by_event, sources_of_parts
from tests.dashboard_host import DashboardHost
from tests.memory.unit.diary_cards import with_parts
from tests.memory.unit.instance import running_memory
from tests.memory.unit.simpsons_cards import PEOPLE

from .conftest import tools_server
from .dsl import Browser, Page

PUBLIC_PORT = tools_server("access").PUBLIC_PORT
MONTH = "/memory/diary/2026/11"
QUOTE = "Then I counted to four and played the whole piece without a mistake."
LONG_WORDS = ("I walked on stage with my saxophone. My hands were shaking and the first note came out wrong. "
              + QUOTE + " Dad cried in the front row and Mom filmed all of it. "
              + "Afterwards Ms. Krabappel told me I had come a long way since September. "
              + "We drove home and ate pancakes while everybody asked me to play it again. " * 6)


def _entry(entry_id: str, *, sender: str, on: str, kind: str = "text", body: str = "Words.", at: str,
           events: list[str] | None = None, media: list[str] = (), duration_ms: int | None = None,
           replies: tuple[tuple[str, str], ...] = (), reply_at: str = "", reply_photo: str = "",
           **card) -> dict[str, str]:
    """The two files of the diary card `entry_id`: `sender`'s `kind` message(s) `events` sent at the
    ISO time `at`, about the day `on`, with the archived files `media` and `replies` after it. A reply is sent at `reply_at` (an hour
    after the entry when unset) and carries the photo `reply_photo` when given."""
    ids = (events or [f"${entry_id}"]) + [f"$r{n}" for n, _ in enumerate(replies)]
    sent_ms = round(datetime.fromisoformat(at).timestamp() * 1000)
    made = with_parts(Entry(on=date.fromisoformat(on), confidence=card.get("confidence", "sent"), basis="",
                            kind=kind, sender=sender, body=body, at=round(datetime.fromisoformat(at).timestamp() * 1000),
                            event_ids=ids, duration_ms=duration_ms, comments=list(replies)))
    # The compile records each reply's own time; the helper leaves it unknown.
    reply_ms = round(datetime.fromisoformat(reply_at).timestamp() * 1000) if reply_at else sent_ms + 3_600_000
    made = replace(made, parts=[replace(p, message=replace(p.message, ts=reply_ms)) if p.reply else p
                                for p in made.parts])
    kept = {event: f"/media/{path}" for event, path in files_by_event(ids, [f"2026/11/{m}" for m in media])}
    if reply_photo:
        made = replace(made, parts=[replace(p, message=replace(p.message, kind="image", url="mxc://simpson/r0"))
                                    if p.reply else p for p in made.parts])
        kept["$r0"] = f"/media/2026/11/{reply_photo}"
    stored = Card(entry_id=entry_id, on=made.on, kind=kind, card_id=f"diary-{entry_id}",
                  sources=sources_of_parts(made.parts, media=kept), **{"confidence": "sent", **card})
    return files(stored, bucket="family")


def _november() -> dict[str, str]:
    return (_entry("v1", sender="marge", on="2026-11-12", kind="voice", at="2026-11-12T08:30:00+00:00",
                   body="Bart, I am so proud of you. Do not forget your lunch.", duration_ms=70000,
                   media=["v1.m4a"], addressee="Bart", title="For Bart", summary="Marge is proud of Bart.",
                   replies=(("bart", "Thanks Mom!"),))
            | _entry("v2", sender="lisa", on="2026-11-28", kind="voice", at="2026-11-28T07:30:00+00:00",
                     body=LONG_WORDS, duration_ms=72000, media=["v2.m4a"], title="First recital",
                     summary="Lisa tells how her first saxophone recital went.", quotes=[QUOTE])
            | _entry("v3", sender="homer", on="2026-11-14", kind="voice", at="2026-11-14T09:00:00+00:00",
                     body="", duration_ms=20000, media=["v3.m4a"], title="Mumbling")
            | _entry("v4", sender="homer", on="2026-11-03", at="2026-11-03T11:00:00+00:00",
                     body="Donuts for dinner.", title="Donuts", confidence="uncertain")
            | _entry("v5", sender="marge", on="2026-11-15", kind="image", at="2026-11-15T10:00:00+00:00",
                     events=["$p1", "$p2"], media=["p1.jpg", "p2.jpg"], body="", title="At the lake")
            | _entry("v6", sender="bart", on="2026-11-16", kind="video", at="2026-11-16T10:00:00+00:00",
                     body="", media=["v6.mp4"], duration_ms=12000, title="Skate trick")
            | _entry("v7", sender="homer", on="2026-11-17", kind="file", at="2026-11-17T10:00:00+00:00",
                     body="", media=["v7.pdf"], title="The warranty")
            | _entry("v14", sender="homer", on="2026-11-18", kind="file", at="2026-11-18T10:00:00+00:00",
                     body="", media=["v14.pdf"], title="The lost receipt")
            | _entry("v9", sender="homer", on="2026-11-21", kind="voice", at="2026-11-21T07:30:00+00:00",
                     body=LONG_WORDS, duration_ms=90000, media=["v9.m4a"], title="Supper talk",
                     summary="Homer and Marge talk about supper.", quotes=[QUOTE], mode="dialogue")
            | _entry("v10", sender="marge", on="2026-11-22", kind="voice", at="2026-11-22T07:30:00+00:00",
                     body=LONG_WORDS, duration_ms=60000, media=["v10.m4a"], title="Note to self",
                     summary="Marge keeps a note for herself.", quotes=[QUOTE], addressee="Marge")
            | _entry("v11", sender="bart", on="2026-11-23", at="2026-11-23T10:00:00+00:00",
                     body="Practice went fine today.", title="Practice", summary="Bart practised.")
            | _entry("v12", sender="marge", on="2026-11-24", at="2026-11-24T10:00:00+00:00",
                     body="The lake was cold.", title="The lake", replies=(("bart", "Look"),),
                     reply_photo="rp.jpg")
            | _entry("v13", sender="marge", on="2026-11-19", at="2026-11-19T10:00:00+00:00",
                     body="Late supper.", title="Late supper", replies=(("bart", "Still hungry"),),
                     reply_at="2026-11-19T23:30:00+00:00")
            | _entry("v8", sender="bart", on="2026-11-20", at="2026-11-20T10:00:00+00:00",
                     body="Got an A in maths.", title="An A"))


@pytest.fixture(scope="module")
def filled(tmp_path_factory):
    with pytest.MonkeyPatch.context() as clock, \
            running_memory(tmp_path_factory.mktemp("diary-entries"), dict(PEOPLE) | _november(),
                           seeded_at="2026-11-29T10:00:00") as run:
        clock.setenv("STACK_TODAY", "2026-11-29")
        for name in ("v1.m4a", "v2.m4a", "v3.m4a", "p1.jpg", "p2.jpg", "v6.mp4", "v7.pdf", "v9.m4a", "v10.m4a", "rp.jpg"):
            run.keeps_file(f"2026/11/{name}", b"x", filename=name, mime="application/octet-stream", size=1)
        yield run


@pytest.fixture
def host(tmp_path, monkeypatch):
    stand_in = DashboardHost.in_state("services", root=tmp_path / "instance")
    monkeypatch.setenv("STACK_API_HOST", "127.0.0.1")
    monkeypatch.setenv("STACK_API_PORT", str(stand_in.serve()))
    yield stand_in
    stand_in.close()


def _family() -> str:
    """The family file with the children: the shared test family has only the parents."""
    from tests.springfield import USERS
    child = '\n[[users]]\nid = "{id}"\nname = "{name}"\nemail = "{id}@springfield.example"\npassword = "pw-{id}"\nrole = "member"\n'
    return USERS + "".join(child.format(id=who, name=who.title() + " Simpson") for who in ("bart", "lisa"))


def _open(filled, monkeypatch, person: str, *, zone: str = "UTC", language: str = "en") -> Page:
    users = Path(os.environ["DEVICES_FILE"]).parents[2] / "users.toml"
    users.parent.mkdir(parents=True, exist_ok=True)
    users.write_text(_family(), encoding="utf-8")
    monkeypatch.setenv("MEMORY_CARDS_URL", filled.curator)
    monkeypatch.setenv("TIMEZONE", zone)
    browser = Browser(tools_server("server").app, listener=PUBLIC_PORT, host="192.168.1.20:42000", person=person,
                      language=language)
    page = browser.opens(MONTH)
    assert page.status == 200, page
    return page


@pytest.fixture
def bart(filled, host, monkeypatch) -> Iterator[Page]:
    yield _open(filled, monkeypatch, "bart")


@pytest.fixture
def lisa(filled, host, monkeypatch) -> Iterator[Page]:
    yield _open(filled, monkeypatch, "lisa")


def entry(page: Page, card_id: str) -> Page:
    """The part of the page that is the entry of the card `card_id`, found by its anchor."""
    found = page.within("id", card_id)
    assert found.text, f"no entry {card_id} on the page"
    return found


def says(part: Page, *words: str) -> None:
    for word in words:
        assert word in part.text, (word, part.text)


# ── 1. The head ───────────────────────────────────────────────────────────

def test_a_message_for_bart_reads_for_you_on_his_phone(bart):
    """Given Marge's voice note for Bart, when Bart's phone opens the month, then the head reads who, for whom,
    FOR YOU, and the kind with its length and time."""
    head = entry(bart, "diary-v1").within("class", "entry-head")

    assert "Marge for Bart FOR YOU · Voice note, 1:10 · 08:30" in " ".join(head.text.split())


def test_there_is_no_for_you_on_another_phone(lisa):
    """Given the same note, when Lisa's phone opens the month, then the head names Bart and has no FOR YOU."""
    head = entry(lisa, "diary-v1").within("class", "entry-head")

    says(head, "Marge", "for Bart")
    assert "FOR YOU" not in head.text


def test_an_entry_addressed_to_its_own_sender_has_no_addressee(bart):
    """Given a note whose addressee is its own sender (a misreading), then the head names nobody and the gist shows,
    as on the wiki's page."""
    part = entry(bart, "diary-v10")

    assert "for Marge" not in part.text and "FOR YOU" not in part.text
    says(part, "Marge keeps a note for herself.")


# ── 2. The recording first, the gist, the quotes and the fold ─────────────

def test_the_player_stands_above_the_words_and_a_long_recording_is_quoted_with_its_transcript_folded(lisa):
    """Given Lisa's long recording, then the player comes first, then the gist with ✦, then "IN LISA'S WORDS"
    with the verified quote, then the full transcript folded."""
    part = entry(lisa, "diary-v2")

    assert part.texts("player"), part.text
    order = [part.text.find(mark) for mark in ("▶", "✦", "In Lisa's words", QUOTE, "Full transcript")]
    assert -1 not in order and order == sorted(order), (order, part.text)
    says(part, "Lisa tells how her first saxophone recital went.", "Ms. Krabappel told me")
    assert part.texts("transcript"), "the transcript is not folded in a details element"


def test_the_star_before_a_gist_says_what_the_ai_wrote_as_on_a_topic_page(lisa):
    """Given Lisa's long recording with its gist, then its ✦ carries the words a topic page's ✦ carries,
    as hover text and as spoken label."""
    mark = entry(lisa, "diary-v2").within("class", "gist").attributes("ai-mark", "title")
    spoken = entry(lisa, "diary-v2").within("class", "gist").attributes("ai-mark", "aria-label")

    assert mark == ["Written up by AI"] and spoken == ["Written up by AI"], (mark, spoken)


def test_the_header_of_the_made_module_says_the_diary_gist_carries_the_mark():
    """Given the module that owns the ✦ words, then its header tells that the diary's gist is marked too
    and no longer says that a diary page gets no mark."""
    header = " ".join(tools_server("memory_ui.entry.made").__doc__.split())

    assert "diary's month page marks the gist" in header, header
    assert "only a note gets the mark" not in header, header


def test_the_star_before_a_gist_speaks_german_in_a_german_household(filled, host, monkeypatch):
    """Given the same entry in a German household, then its ✦ says so in German."""
    page = _open(filled, monkeypatch, "lisa", language="de")

    marks = entry(page, "diary-v2").within("class", "gist").attributes("ai-mark", "title")
    assert marks == ["Aufgeschrieben von einer KI"], marks


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("route", ["managed", "external"])
def test_the_star_before_a_gist_names_the_ai_the_stack_uses(filled, host, monkeypatch, route, language):
    """Given `[ai] provider` managed or external and a month with no box, then a gist's ✦ carries
    the words a topic page's ✦ carries for that route, as hover text and as spoken label."""
    extra = {"managed": '[ai]\nprovider = "managed"\n',
             "external": '[ai]\nprovider = "external"\nopenai_url = "http://192.168.1.30:11434/v1"\ndefault = "qwen3:8b"\n'}
    with (host.root / "stack.toml").open("a") as toml:
        toml.write("\n" + extra[route])
    page = _open(filled, monkeypatch, "lisa", language=language)
    hint = tools_server("memory_ui.entry.made").ai_hint(route, language=language)

    gist = entry(page, "diary-v2").within("class", "gist")
    assert hint != tools_server("memory_ui.entry.made").ai_hint("", language=language)
    assert gist.attributes("ai-mark", "title") == [hint] and gist.attributes("ai-mark", "aria-label") == [hint]


def test_a_recording_for_one_person_has_its_words_whole_and_no_gist(bart):
    """Given a note to Bart, then his words are whole and the page puts no gist before them."""
    part = entry(bart, "diary-v1")

    says(part, "Bart, I am so proud of you. Do not forget your lunch.")
    assert "✦" not in part.text and "Full transcript" not in part.text


def test_a_conversation_is_quoted_in_their_words(lisa):
    """Given a recording of two people talking, then its quotes are headed "In their words"."""
    part = entry(lisa, "diary-v9")

    says(part, "In their words", QUOTE)
    assert "In Homer's words" not in part.text


# ── 3. A recording that could not be written out ──────────────────────────

def test_a_recording_with_no_words_says_so_and_still_has_its_player(lisa):
    """Given a recording that could not be written out, then the page says to listen above and the player stays."""
    part = entry(lisa, "diary-v3")

    says(part, "This recording could not be written out. Listen to it above.")
    assert part.texts("player")


# ── 4. An entry whose day nobody could tell ───────────────────────────────

def test_an_entry_with_no_known_day_says_why_and_what_to_do(lisa):
    """Given an entry whose day the AI could not tell, then the box says so, why, and what to do."""
    box = entry(lisa, "diary-v4").within("class", "unsure")

    says(box, "We could not tell the day.",
         "Reply to its morning card in the Memories room with the day, and it moves.")
    assert len(box.text) > len("We could not tell the day. Reply to its morning card in the Memories room "
                               "with the day, and it moves.")


# ── 5. Photos, a video, a file ────────────────────────────────────────────

def test_photos_show_as_a_grid_a_video_as_a_player_and_a_file_as_the_file_row(lisa):
    """Given two photos, a video and a pdf, then they show as the mosaic, the video player and the document panel of the card page: name, kind and size."""
    photos, video, document = entry(lisa, "diary-v5"), entry(lisa, "diary-v6"), entry(lisa, "diary-v7")

    assert len(photos.attributes("tile", "href")) == 2
    assert video.texts("playover") == ["▶ 0:12"]
    assert document.texts("bt-label") == ["Open the document"] and document.texts("bt-site") == ["v7"]
    assert [h for _, h in document.links("doc-target")] == ["/card/api/media/2026/11/v7.pdf"]


def test_a_file_the_store_does_not_keep_shows_the_not_kept_row_and_no_open_link(lisa):
    """Given an entry whose pdf the media store lacks, then its row names the file and says it is not kept."""
    lost = entry(lisa, "diary-v14")

    assert lost.texts("bt-site") == ["v14"]
    assert lost.links("doc-target") == []
    assert lost.texts("missing") == ["Not in the memory's files"]


# ── 6. Replies ────────────────────────────────────────────────────────────

def test_a_reply_follows_the_entry_with_who_replied(lisa):
    """Given Bart's reply to Marge's note, then "Added by Bart, 12 November" (the line the card page and
    the topic page draw) and his words follow it."""
    part = entry(lisa, "diary-v1")

    assert part.texts("added-by") == ["Added by Bart, 12 November"]
    says(part, "Thanks Mom!")
    assert part.text.index("Added by Bart") > part.text.index("Do not forget your lunch.")


def test_a_reply_with_a_photo_shows_the_photo_and_not_a_missing_file(lisa):
    """Given Bart's reply with a photo and the words "Look", then the diary draws the photo from the
    memory's files, as the card page does, and the words follow it."""
    part = entry(lisa, "diary-v12")

    assert part.texts("added-by") == ["Added by Bart, 24 November"]
    assert part.texts("missing-row") == []
    says(part, "Look")


def test_a_reply_line_is_in_german_for_a_german_browser(filled, host, monkeypatch):
    """Given a German browser, then the reply's line names the person and the day in German."""
    page = _open(filled, monkeypatch, "lisa", language="de")

    assert entry(page, "diary-v1").texts("added-by") == ["Ergänzt von Bart, 12. November"]


def test_a_reply_after_midnight_in_the_instances_zone_shows_the_zones_day(filled, host, monkeypatch):
    """Given a reply sent at 23:30 UTC on the 19th and an instance in Berlin, then the line says the 20th."""
    page = _open(filled, monkeypatch, "lisa", zone="Europe/Berlin")

    assert entry(page, "diary-v13").texts("added-by") == ["Added by Bart, 20 November"]


# ── 7. Links and anchors ──────────────────────────────────────────────────

def test_the_foot_links_only_the_card_and_never_the_room(lisa):
    """Given a voice note, a photo, a video and a file, then each foot links the card and nothing into the room;
    the entry's anchor is its card id."""
    for card_id in ("diary-v1", "diary-v5", "diary-v6", "diary-v7"):
        links = entry(lisa, card_id).links()
        assert ("Card", f"/card/{card_id}") in links
        assert not any("matrix.to" in href or "in the room" in text.lower() for text, href in links), (card_id, links)


def test_a_written_note_with_a_gist_shows_its_words_alone(lisa):
    """Given a written note that carries a gist, then its words show and the gist (✦) does not."""
    part = entry(lisa, "diary-v11")

    says(part, "Practice went fine today.")
    assert "✦" not in part.text and "Bart practised." not in part.text and not part.texts("gist")


def test_the_month_loads_the_entry_styles_the_topic_page_loads(lisa):
    """Given the month page, then it links the stylesheet that holds the entry's frame, and that sheet is the
    one rule set: diary.css holds no copy."""
    from memory_home import asset
    sheets = re.findall(r'href="([^"]+\.css)"', lisa.body)

    assert any(h.endswith("/entry.css") for h in sheets), sheets
    assert ".entry-head {" in asset("entry.css")[1].decode()
    diary = asset("diary.css")[1].decode()
    assert ".entry-head {" not in diary and ".entry-foot" not in diary


def test_the_card_link_sits_small_and_grey_at_the_right_of_the_foot():
    """Given an entry on the month page or a topic page, then the link to its card is the card icon and one
    short word at the right end of the foot, small and grey like the head, also when the foot has nothing else."""
    from memory_home import asset
    rule = re.search(r"\.entry-foot a\.entry-card \{([^}]*)\}", asset("entry.css")[1].decode())
    assert rule and "margin-left: auto" in rule.group(1) and "color: var(--gray)" in rule.group(1)


def test_the_name_in_an_entry_head_never_shrinks():
    """Given a phone-wide month page, where the kind, time and recording date fill the head, then the name keeps its
    width and the text beside it wraps, so "Lisa" is never broken into "Lis" and "a"."""
    from memory_home import asset
    rule = re.search(r"\.entry-who \{([^}]*)\}", asset("entry.css")[1].decode())

    assert rule and "flex-shrink: 0" in rule.group(1)


# ── 7b. The card page links to the entry ─────────────────────────────────

def test_the_card_pages_diary_link_lands_on_an_entry_of_the_month(lisa, filled, host, monkeypatch):
    """Given a diary card's page, then its "In the diary" link is the month with the card id as fragment,
    and that id is an entry on the month page."""
    browser = Browser(tools_server("server").app, listener=PUBLIC_PORT, host="192.168.1.20:42000", person="lisa")
    link = browser.opens("/card/diary-v2").links("diary-line")[0][1]
    path, _, fragment = link.partition("#")

    month = browser.opens(path)

    assert path == MONTH and fragment == "diary-v2"
    assert month.attributes("entry", "id").count(fragment) == 1


# ── 8. The resting state ──────────────────────────────────────────────────

def test_a_short_text_entry_shows_its_words_whole_with_no_gist_and_no_fold(lisa):
    """Given a short text entry, then its words show whole, without ✦, quotes or a transcript fold."""
    part = entry(lisa, "diary-v8")

    says(part, "Got an A in maths.")
    assert "✦" not in part.text and not part.texts("transcript") and not part.texts("quote-label")
