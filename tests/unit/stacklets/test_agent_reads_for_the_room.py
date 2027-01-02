"""What Stacky may read in a room: only what everyone in the room may read.

Stacky answers in a chat with one person and in rooms with the whole family.
A note in a person's own folder (`marge/notes/...`) is written for that
person alone (`stack.cards.audience.readable`). Stacky may read it only in
that person's own chat, and never in a room with anyone else in it.

These tests state that from the person's side. Stacky runs a `stack memory`
line in a room, through its own client (`stacky_in_a_room`). The line passes
the host API's checks and runs on a fabricated memory (the Simpsons,
`running_memory`). It holds Marge's private note, Bart's private note and
one shared note. The test then checks what the answer holds.

  1. Bart's chat: Marge's private note is in no answer.
  2. The family room: no person's own note, shared cards yes.
  3. Marge's own chat: her private note is found.
  4. A room or people unknown: refused, never the admin view.
  5. The admin's own `stack memory find` on the Mac sees all.
  6. A person's card: only that person's own chat shows the notes in their
     own folder that name them.
  7. An audience the runtime did not sign: nothing of Marge's.
  8. The history of a person's folder: shown only in that person's own chat.
  9. A list in a person's folder: no list verb names its items elsewhere.
 10. No part of the memory is mounted into the container, and a path on a
     line reaches nothing of Marge's.
 11. A list with open items is deleted only with a signed confirmation.
 12. A memory or docs command that no table names is refused.

The brief's reads are in `tests/agent/unit/test_room_brief.py`.
"""

from __future__ import annotations

import os
import time
from datetime import date, timedelta
from pathlib import Path

import re
import pytest

from stack.agent.refusals import REMINDER_READS
from stack.agent_audience import sign
from stack.agent_confirm import confirm_delete
from tests.memory.unit.instance import running_memory
from tests.unit.stacklets.host_api_on_a_memory import REPO_ROOT, RUNTIME_KEY, run_command
from tests.unit.stacklets.stacky_in_a_room import Room


RECENT = (date.today() - timedelta(days=2)).isoformat()


# ── the people and the rooms ─────────────────────────────────────────

BARTS_CHAT = Room("!bart-chat:simpson", ("bart",), "bart")
MARGES_CHAT = Room("!marge-chat:simpson", ("marge",), "marge")
FAMILY_ROOM = Room("!family:simpson", ("homer", "marge", "bart", "lisa"), "marge", "Simpsons")
# Nobody knows who is in it: the room's people could not be told.
UNKNOWN_PEOPLE = Room("!somewhere:simpson", (), "bart")


def _note(capture_id: str, title: str, body: str) -> str:
    return (f"---\ntype: note\ntitle: {title}\ndate: \"{RECENT}\"\n"
            f"capture_id: \"${capture_id}\"\n---\n{body}\n")


# Marge's note links to the shared tent note, so the tent note's links hold her card.
MARGES_NOTE = _note("Marge000000001", "Gift for the bowling night",
                    "Marge hides a gift for Homer under the stairs. "
                    "See [the tent](../../family/notes/tent.md).").replace(
                        "---\nMarge", "persons:\n  - marge\n---\nMarge")
BARTS_NOTE = _note("Bart0000000001", "Gift ramp plan", "Bart builds a gift ramp for Lisa.")
SHARED_NOTE = _note("Family0000001", "Camping tent", "The tent for four is in the garage.")

# Marge's card, in the shared folder: open to everyone.
MARGES_PERSON = ("---\ntype: person\ntitle: Marge Simpson\n---\n\n"
                 "# Marge Simpson\n\n> Keeps the spare key in the blue vase.\n")

SEED = {"marge/notes/gift.md": MARGES_NOTE,
        "bart/notes/gift.md": BARTS_NOTE,
        "family/notes/tent.md": SHARED_NOTE,
        "family/people/marge.md": MARGES_PERSON}

# What each card shows of itself in any answer: its id, its path or its title.
MARGES_CARD = ("Marge00000", "marge/notes", "bowling night")
BARTS_CARD = ("Bart000000", "bart/notes", "ramp plan")
SHARED_CARD = ("Family0000", "family/notes", "Camping tent")


def shows(answer: str, card: tuple[str, ...]) -> bool:
    """Whether the answer names the card, by its id, its path or its title."""
    return any(mark in answer for mark in card)


# ── the memory Stacky reads ──────────────────────────────────────

@pytest.fixture
def memory(tmp_path):
    """The fabricated memory: Marge's and Bart's own notes and one shared note."""
    with running_memory(tmp_path, SEED) as running:
        yield running


# ── 1. Bart's chat ───────────────────────────────────────────────────

def test_in_barts_chat_marges_private_note_is_found_by_no_search(stacky):
    """Given Marge's private note and Bart alone with Stacky, when Bart's words
    match it, then the answer does not show it.

    Why it matters: the note is Marge's gift for Homer, written for Marge alone.
    """
    answer = stacky.in_room(BARTS_CHAT).runs("memory find gift")

    assert not shows(answer, MARGES_CARD)


def test_in_barts_chat_marges_private_note_is_not_opened_by_its_id(stacky):
    """Given Bart knows the id of Marge's card, when Stacky opens it for him,
    then the card's text is not in the answer."""
    answer = stacky.in_room(BARTS_CHAT).runs("memory card capture/Marge00000")

    assert "gift for Homer" not in answer


def test_in_barts_chat_a_link_does_not_lead_to_marges_private_note(stacky):
    """Given the shared tent note is linked from Marge's note, when Stacky
    follows its links in Bart's chat, then Marge's card is not among them."""
    answer = stacky.in_room(BARTS_CHAT).runs("memory links capture/Family0000")

    assert not shows(answer, MARGES_CARD)


def test_in_barts_chat_his_own_note_and_the_shared_one_are_found(stacky):
    """Given Bart alone with Stacky, then his own note and the shared tent note
    are found: narrowing the read must not make Stacky blind."""
    stacky.in_room(BARTS_CHAT)

    assert shows(stacky.runs("memory find gift"), BARTS_CARD)
    assert shows(stacky.runs("memory find tent"), SHARED_CARD)


# ── 2. The family room ───────────────────────────────────────────────

def test_in_the_family_room_no_persons_own_note_is_found(stacky):
    """Given the family room (Marge asks, with Homer, Bart and Lisa in it), when
    the words match her own note and Bart's, then neither is in the answer.

    Why it matters: Marge's own note is hers alone, and the room reads the answer.
    """
    answer = stacky.in_room(FAMILY_ROOM).runs("memory find gift")

    assert not shows(answer, MARGES_CARD) and not shows(answer, BARTS_CARD)


def test_in_the_family_room_the_shared_cards_are_found(stacky):
    """Given the family room, then a shared card is found as always."""
    answer = stacky.in_room(FAMILY_ROOM).runs("memory find tent")

    assert shows(answer, SHARED_CARD)


# ── 3. Marge's own chat ──────────────────────────────────────────────

def test_in_her_own_chat_marge_finds_her_private_note(stacky):
    """Given Marge alone with Stacky, then her private note is found.

    A pin: the narrowing of the other rooms must leave her own chat as it is.
    """
    answer = stacky.in_room(MARGES_CHAT).runs("memory find gift")

    assert shows(answer, MARGES_CARD)


def test_in_her_own_chat_marge_opens_her_card_by_its_id(stacky):
    """Given Marge alone with Stacky, then opening her card by its id shows its text."""
    answer = stacky.in_room(MARGES_CHAT).runs("memory card capture/Marge00000")

    assert "gift for Homer" in answer


def test_in_her_own_chat_the_links_of_the_shared_tent_lead_to_her_card(stacky):
    """Given Marge alone with Stacky, then the links of the shared tent note,
    which her note links to, name her card."""
    answer = stacky.in_room(MARGES_CHAT).runs("memory links capture/Family0000")

    assert shows(answer, MARGES_CARD)


# ── 4. A room or people unknown ──────────────────────────────────────

UNKNOWN = {"outside any turn": None, "a room whose people are not known": UNKNOWN_PEOPLE}


@pytest.mark.parametrize("room", UNKNOWN)
def test_a_read_with_no_known_people_is_refused_not_answered_from_the_admins_view(
        stacky, room):
    """Given a read where nobody can say who is in the room, then no private note
    is in the answer: the read is refused, it does not fall back to the admin's
    view that reads every card."""
    answer = stacky.in_room(UNKNOWN[room]).runs("memory find gift")

    assert not shows(answer, MARGES_CARD) and not shows(answer, BARTS_CARD)


# ── 5. The admin's own view ──────────────────────────────────────────

def test_the_admins_own_find_on_the_mac_still_sees_every_card(memory):
    """Given the admin runs `stack memory find` on the Mac, with no audience,
    then every card is found, private notes included.

    A pin: the narrowing is for Stacky's reads, not for the admin's terminal.
    """
    _, answer = run_command(memory, ["memory", "find", "gift"])

    assert shows(answer, MARGES_CARD) and shows(answer, BARTS_CARD)


# ── 6. A person's card ───────────────────────────────────────────────

@pytest.mark.parametrize("room", {"Bart's chat": BARTS_CHAT, "the family room": FAMILY_ROOM})
def test_where_others_listen_marges_card_names_nothing_from_her_folder(stacky, room):
    """Given a note in Marge's own folder that names her, and a room where she is not alone.

    When Stacky reads her card there, the card is in the answer and the note is not."""
    answer = stacky.in_room({"Bart's chat": BARTS_CHAT, "the family room": FAMILY_ROOM}[room]).runs("memory card person/marge")

    assert "blue vase" in answer and not shows(answer, MARGES_CARD)


def test_where_nobody_is_known_marges_card_is_not_read(stacky):
    assert "blue vase" not in stacky.in_room(UNKNOWN_PEOPLE).runs("memory card person/marge")


def test_in_her_own_chat_marges_card_names_her_note(stacky):
    answer = stacky.in_room(MARGES_CHAT).runs("memory card person/marge")

    assert "blue vase" in answer and shows(answer, MARGES_CARD)


# ── 7. An audience the runtime did not sign ─────────────────────────

FORGED = {
    "no signature": lambda: "marge",
    "Bart's signature with Marge as its people":
        lambda: "marge" + sign(["bart"], RUNTIME_KEY, now=time.time())[len("bart"):],
    "Marge's signature, expired": lambda: sign(["marge"], RUNTIME_KEY, now=time.time() - 3600),
    "an expiry in digits of another script": lambda: "marge:\u00b2:abc",
}


@pytest.mark.parametrize("forge", FORGED)
def test_a_line_with_an_audience_nobody_signed_reads_nothing_of_marges(stacky, forge):
    """A line that names Marge as listening gets a refusal when the runtime
    did not sign it for her just now."""
    answer = stacky.writes_line(f"audience {FORGED[forge]()} memory find gift")

    assert "error" in answer and not shows(answer, MARGES_CARD)


# ── 8. What changed in a person's folder ─────────────────────────────

@pytest.fixture
def marge_wrapped_it(memory):
    """Marge's own change to her private note, in Forgejo, named in its subject."""
    memory.edited_in_forgejo({"marge/notes/gift.md": MARGES_NOTE + "Wrapped in blue paper.\n"},
                             by="marge", subject="Gift for the bowling night: wrapped")


def test_in_barts_chat_the_history_of_marges_folder_shows_nothing_of_hers(
        stacky, marge_wrapped_it):
    answer = stacky.in_room(BARTS_CHAT).runs("memory history marge")

    assert not shows(answer, MARGES_CARD)


def test_in_her_own_chat_marge_sees_what_changed_in_her_folder(stacky, marge_wrapped_it):
    answer = stacky.in_room(MARGES_CHAT).runs("memory history marge")

    assert shows(answer, MARGES_CARD)


# ── 9. A list in a person's folder ───────────────────────────────────

@pytest.fixture
def marges_list(memory):
    """Marge's own list, in her folder, made in Forgejo, beside a shared one:
    a path can only leave a folder that is there (`family/lists/..`)."""
    memory.edited_in_forgejo({"marge/lists/geschenke.md":
                              "---\ntype: list\ntitle: Geschenke\n---\n\n- [ ] Bowling ball for Homer\n",
                              "family/lists/einkauf.md":
                              "---\ntype: list\ntitle: Einkauf\n---\n\n- [ ] Milk\n"},
                             by="marge", subject="a list of her own")


# `*/lists/<slug>.md` is the glob: `../marge/geschenke` names no file,
# `../../marge/lists/geschenke` names hers through `family/lists/`.
# `tick` reads a path there as an item, because it takes its first word as a
# list only when that is a list's name.
LIST_VERBS = (
    "memory list tick geschenke zzz --as bart",
    "memory list tick Bowling --as bart",
    "memory list show ../marge/geschenke",
    "memory list tick ../marge/geschenke zzz --as bart",
    "memory list show ../../marge/lists/geschenke",
    "memory list tick ../../marge/lists/geschenke zzz --as bart",
)


@pytest.mark.parametrize("verb", LIST_VERBS)
def test_in_barts_chat_no_list_verb_shows_marges_list(stacky, marges_list, verb):
    """Given Marge's own list, when a list verb in Bart's chat names it or
    looks for an item, then its title and items are in no answer, also not
    in a refusal that names the lists or items to choose from."""
    answer = stacky.in_room(BARTS_CHAT).runs(verb)

    assert "for Homer" not in answer and "Geschenke" not in answer


# ── 10. Nothing of the memory in the container ──────────────────────

AGENT_DIR = REPO_ROOT / "stacklets" / "agent"


# The test instance's data dir, as `stack up agent` renders `{data_dir}`.
DATA_DIR = Path("/Users/simpson/famstack-data")


def _agent_mounts(compose_text: str, data_dir: Path = DATA_DIR) -> list[tuple[Path, str, bool]]:
    """Every bind mount in `compose_text` as `(host path, container path,
    read-only)`: its variables rendered from the agent's `[env.defaults]`
    for `data_dir`, a relative path resolved from the stacklet's folder, as
    Docker resolves it."""
    import tomllib
    import yaml

    defaults = tomllib.loads((AGENT_DIR / "stacklet.toml").read_text())["env"]["defaults"]
    rendered = {name: str(value).replace("{data_dir}", str(data_dir))
                for name, value in defaults.items()}
    mounts = []
    for service in yaml.safe_load(compose_text)["services"].values():
        for volume in service.get("volumes", []):
            host, container, *mode = volume.split(":")
            for name, value in rendered.items():
                host = host.replace("${" + name + "}", value)
            assert "${" not in host, f"{host} is not rendered from the stacklet's defaults"
            mounts.append((Path(os.path.normpath(AGENT_DIR / host)), container, mode == ["ro"]))
    return mounts


# What the agent's container needs from the host, and nothing else: its own
# data dir, its stacklet and the framework.
AGENT_NEEDS = {
    DATA_DIR / "agent",
    AGENT_DIR,
    REPO_ROOT / "lib" / "stack",
}


def _mount_refusals(compose_text: str) -> list[str]:
    """Why each mount of `compose_text` may not be in the agent's container.

    SAFETY: a mount outside what the agent needs is refused, and so, by
    name, are the memory, every folder above it (the data dir) and the
    stack's own folder, whose `.stack/` holds the secrets.
    """
    memory = DATA_DIR / "memory"
    refused = []
    for host, container, _ in _agent_mounts(compose_text):
        if host == memory or host in memory.parents or memory in host.parents:
            refused.append(f"{host} -> {container}: the memory or a folder that holds it")
        elif host == REPO_ROOT:
            refused.append(f"{host} -> {container}: the stack's own folder")
        elif host not in AGENT_NEEDS:
            refused.append(f"{host} -> {container}: not something the agent needs")
    return refused


AGENT_COMPOSE = (AGENT_DIR / "docker-compose.yml").read_text()


def test_nothing_of_the_memory_is_in_the_agents_container():
    """Given the agent's compose file as `stack up agent` renders it. Then
    the agent needs each mount, and none is a part of the memory.

    Why it matters: a process in the container would reach every file
    mounted there, around every audience rule. The model reads the memory through the commands. The adapter
    reads it through the cards API. Both read for the room's people.
    """
    assert _mount_refusals(AGENT_COMPOSE) == []


def _with_mount(volume: str) -> str:
    """The agent's compose file with one more mount, as a later change could add it."""
    anchor = "      - ${AGENT_DATA_DIR}:/data/agent\n"
    assert anchor in AGENT_COMPOSE
    return AGENT_COMPOSE.replace(anchor, f"{anchor}      - {volume}\n")


@pytest.mark.parametrize("volume", [
    "${AGENT_DATA_DIR}/../memory/vault:/data/vault",
    "${AGENT_DATA_DIR}/../memory/vault:/data/memory/vault:ro",
    "${AGENT_DATA_DIR}/..:/data:ro",
    "${AGENT_DATA_DIR}/../memory:/memory:ro",
    "../..:/stack:ro",
    "../memory:/stacklet:ro",
])
def test_the_mount_check_refuses_a_mount_that_reaches_the_memory_or_the_stack(volume):
    """Given one of these mounts, then the check above refuses it:

    - the memory's clone, writable or read-only
    - the memory's folder, or the data dir above it
    - the stack's own folder
    - anything the agent does not need

    A check that cannot fail proves nothing."""
    assert _mount_refusals(_with_mount(volume))


def test_the_agents_container_gets_no_memory_path_in_its_environment():
    """Given the agent's compose file, then no variable hands its container a
    path into the memory. The one variable of the memory is the agent's token."""
    compose = (AGENT_DIR / "docker-compose.yml").read_text()

    assert set(re.findall(r"\w*MEMORY_\w*", compose)) == {"MEMORY_AGENT_TOKEN"}


PATHS_TO_MARGES = {
    "her note by its path": "memory card marge/notes/gift.md",
    "her note through the shared folder": "memory card family/../marge/notes/gift.md",
    "her topic through the shared folder": "memory topic ../marge/geschenke",
}


@pytest.mark.parametrize("line", PATHS_TO_MARGES)
def test_in_barts_chat_a_path_to_marges_memory_reaches_nothing_of_hers(stacky, memory, line):
    """Given Marge's note and her own topic `Geschenke`, when a line in Bart's
    chat names them by a path, then nothing of them is in the answer. The
    answer may repeat the path the line named: that is Bart's own text."""
    memory.edited_in_forgejo({"marge/geschenke/topic.md":
                              "---\ntype: topic\ntitle: Geschenke\n---\n\nA bowling ball for Homer.\n"},
                             by="marge", subject="gifts")

    answer = stacky.in_room(BARTS_CHAT).runs(PATHS_TO_MARGES[line])

    assert "bowling night" not in answer and "Marge00000" not in answer
    assert "for Homer" not in answer


# ── 11. Deleting a list with open items ──────────────────────────────
#
# The host API runs a delete with `--yes` only with a confirmation that the
# agent's runtime signed for the one list. The model cannot sign one.

PARTY_LIST = "family/lists/partyliste.md"


@pytest.fixture
def party_list(memory):
    """The family's party list with two open items, beside the shopping list."""
    memory.edited_in_forgejo({PARTY_LIST: "---\ntype: list\ntitle: Partyliste\n---\n\n"
                                          "- [ ] Luftballons\n- [ ] Girlanden\n",
                              "family/lists/einkauf.md":
                              "---\ntype: list\ntitle: Einkauf\n---\n\n- [ ] Milk\n"},
                             by="marge", subject="a list for the party")


def _party_list_is_there(memory) -> bool:
    return PARTY_LIST in memory.pages("family/lists")


UNCONFIRMED = (
    "memory list delete partyliste --as homer --yes",
    "memory list delete partyliste --as homer '--yes'",
    "memory 'list' delete partyliste --as homer --yes",
    "memory list delete partyliste --as 'homer\n' --yes",
    "memory list delete --ye partyliste --as homer",
    # The CLI takes `--json` out wherever it stands, before the command reads its words.
    "memory list --json delete partyliste --as homer --yes",
    "memory list delete --json partyliste --as homer --yes",
    "memory list delete partyliste --as homer --yes --json",
)


@pytest.mark.parametrize("line", UNCONFIRMED)
def test_the_model_cannot_confirm_deleting_a_list(stacky, memory, party_list, line):
    """The model's own `--yes` deletes no list with open items, because the
    person was never asked.

    The lines hold every spelling that the command line reads as `--yes`.
    """
    stacky.in_room(FAMILY_ROOM).runs(line)

    assert _party_list_is_there(memory)


def _confirmed_line(list_: str, *, now: float) -> str:
    """A delete of the party list with a confirmation
    the runtime signed for `list_` at `now`."""
    people = sign(FAMILY_ROOM.people, RUNTIME_KEY, now=time.time())
    confirmation = confirm_delete(list_, RUNTIME_KEY, now=now)
    return (f"audience {people} confirmed {confirmation} "
            "memory list delete partyliste --yes --as homer")


def test_a_confirmation_for_this_list_deletes_it(stacky, memory, party_list):
    """The control for the two below: the line they change deletes the list."""
    stacky.writes_line(_confirmed_line("partyliste", now=time.time()))

    assert not _party_list_is_there(memory)


def test_a_confirmation_for_another_list_deletes_nothing(stacky, memory, party_list):
    """Given Homer confirmed deleting the shopping list, then that
    confirmation does not delete the party list."""
    stacky.writes_line(_confirmed_line("einkauf", now=time.time()))

    assert _party_list_is_there(memory)


def test_a_confirmation_that_is_over_deletes_nothing(stacky, memory, party_list):
    """Given a confirmation kept from an hour ago, then it deletes nothing."""
    stacky.writes_line(_confirmed_line("partyliste", now=time.time() - 3600))

    assert _party_list_is_there(memory)


def test_a_reminder_cannot_delete_a_list_later(stacky, memory, party_list):
    """Given the party list with open items, when the model sets a reminder
    that deletes it with `--yes`, then the scheduler's run of that reminder
    leaves the list: a reminder is never the person's yes, and it runs as
    the admin, past the host API."""
    added = stacky.in_room(FAMILY_ROOM).runs(
        'core schedule add remind-party "in 10m" -- '
        "memory list delete partyliste --as homer --yes")

    ran = run_command(memory, ["core", "schedule", "run", "remind-party"])

    assert _party_list_is_there(memory), (added, ran)


@pytest.mark.parametrize("signature", ("\u00b2:abc", "\u0663:abc"))
def test_a_confirmation_with_digits_of_another_script_is_refused(stacky, memory, party_list,
                                                                 signature):
    """Given an expiry in digits `int` does not read (a superscript two, an
    Arabic-Indic three), then the API refuses the delete and answers."""
    people = sign(FAMILY_ROOM.people, RUNTIME_KEY, now=time.time())
    answer = stacky.writes_line(f"audience {people} confirmed {signature} "
                                "memory list delete partyliste --yes --as homer")

    assert "open items" in answer
    assert _party_list_is_there(memory)


# ── 12. One table for every memory and docs command ──────────────────
#
# The API's allowlist says what runs, `stack.agent_audience` says how each
# memory and docs command reads. A command in the allowlist that the table
# does not name would run in the admin's view, so it is refused instead.

REFUSED = 126


@pytest.fixture
def marges_letter(memory):
    """A letter Marge sent in her own chat, filed as her document card."""
    memory.edited_in_forgejo({"marge/documents/2026/11/brief.md":
                              "---\ntype: document\ncard_id: doc-marge-brief\n"
                              "title: Brief an Patty\npaperless_id: 7\n---\n\n"
                              "Liebe Patty, die Geschenkliste fuer Homer ...\n"},
                             by="marge", subject="her letter")


def test_in_barts_chat_a_paperless_document_is_not_read_by_its_id(stacky):
    """Given Bart's chat, when Stacky runs `docs show` for the number of
    Marge's letter, then the API refuses it: Paperless has one account for
    the stack and no audience, so it would hand over any document."""
    assert stacky.in_room(BARTS_CHAT).exit_code("docs show 7 --content") == REFUSED


def test_in_barts_chat_a_document_card_of_marges_is_not_opened(stacky, marges_letter):
    """Given Marge's letter as her card, when Bart's chat opens it by its id,
    then nothing of it is in the answer. A document's text is read through
    its card, which reads for the room."""
    answer = stacky.in_room(BARTS_CHAT).runs("memory card doc-marge-brief")

    assert "Geschenkliste" not in answer and "Patty" not in answer


def test_in_her_own_chat_marge_reads_her_letters_text_through_its_card(stacky, marges_letter):
    """Given Marge's own chat, then her letter's text is in its card."""
    answer = stacky.in_room(MARGES_CHAT).runs("memory card doc-marge-brief")

    assert "Geschenkliste" in answer


@pytest.fixture
def marges_garden(memory):
    """A topic in Marge's own folder, with one note in it."""
    memory.edited_in_forgejo({
        "marge/garten/topic.md": "---\ntype: topic\ncard_id: topic-garten\ntitle: Garten\n---\n",
        "marge/garten/notes/2026/11/rosen.md":
            "---\ntype: note\ncard_id: note-9d9d9d9d9d\ntitle: Rosen fuer Homer\n"
            "date: \"2026-11-12\"\ntags:\n  - garten\n---\n\n# Rosen fuer Homer\n"},
        by="marge", subject="her garden")


def test_in_barts_chat_a_dry_run_rename_of_marges_topic_names_none_of_her_paths(
        stacky, memory, marges_garden):
    """Given Marge's own garden topic, when Bart's chat runs a dry-run rename
    of it, then it is refused, names no path of hers and writes nothing:
    the agent never renames a topic, and a plan lists the files it moves."""
    before = memory.new_commits()
    answer = stacky.in_room(BARTS_CHAT).runs(
        "memory topic rename garten gemuese --bucket marge --dry-run")

    assert "marge/" not in answer and "rosen" not in answer
    assert memory.new_commits() == before


UNLISTED = {
    "a memory command": (["memory", "ask"], "memory ask where is the gift"),
    "a docs command": (["docs", "show"], "docs show 7 --content"),
    "a memory command of no table": (["memory", "reprocess"], "memory reprocess"),
    "a page write": (["memory", "write"], "memory write bart/notes/x.md --by bart"),
    "a full-text search": (["memory", "search"], "memory search gift"),
    "a person's page": (["memory", "person", "show"], "memory person show bart"),
}


EVERY_ROOM = {"Bart's chat": BARTS_CHAT, "Marge's chat": MARGES_CHAT,
              "the family room": FAMILY_ROOM}


@pytest.mark.parametrize("room", EVERY_ROOM)
@pytest.mark.parametrize("entry", UNLISTED)
def test_a_memory_or_docs_command_the_admin_allows_is_refused_when_no_table_names_it(
        stacky, entry, room):
    """Given the admin's `[agent] allow` names a memory or docs command that
    neither reads for the room nor reads nothing private, then it is
    refused in every room, with a reason that names the memory: it would
    answer from every person's own notes."""
    allowed, line = UNLISTED[entry]
    stacky.allow.append(allowed)

    answer = stacky.in_room(EVERY_ROOM[room]).runs(line)

    assert stacky.exit_code(line) == REFUSED
    assert "memory" in answer


REMINDERS = {
    "a search": "memory find gift",
    "a list": "memory list show geschenke",
    "a topic": "memory topic garten",
    "a command of no table": "memory ask where is the gift",
}


@pytest.mark.parametrize("command", REMINDERS)
def test_a_reminder_cannot_carry_a_memory_command(stacky, command):
    """Given Bart's chat, when Stacky sets a reminder that runs a memory
    command, then it is refused, and the answer says a reminder cannot read
    the memory: the scheduler runs it later as the admin, without the
    room's people, which is the admin's view."""
    stacky.allow.append(["memory", "ask"])
    line = f'core schedule add remind-x "in 1 minute" -- {REMINDERS[command]}'

    assert stacky.in_room(BARTS_CHAT).exit_code(line) == REFUSED
    assert REMINDER_READS in stacky.runs(line)
