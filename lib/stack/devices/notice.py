"""The Server room's notice of a new device: its text, its link and whom
it mentions, written on the host from fields only.

    stack devices notice --kind waits --browser Chrome --system Mac --code K7MP4XQD --since 21:14
    stack devices notice --kind added d-3f9a2c1b --by d-77aa01c2

    waits(root, {"browser": "Chrome", "system": "Mac", "code": "K7MP4XQD", "since": "21:14"},
          home="http://simpson.local:42000")
    # {"text": "**A browser wants to join famstack**\nChrome on a Mac, since 21:14, code **K7MP-4XQD**\n\n
    #           Allow or dismiss it (http://simpson.local:42000/dashboard/me#waiting)\n\n
    #           Or reply to this message with one of these lines:\n- `allow`: your own device. ...\n
    #           - `allow as marge`: Marge's device\n- `dismiss`: not a family device",
    #  "html": "<strong>A browser wants ...</strong><br />... <a href=\"http://...\">Allow or dismiss it</a>
    #           ... <ul><li><code>allow</code>: ...</li></ul>", "mentions": ["homer"],
    #  "event": {"source": "core", "type": "device.waits", "data": {"code": "K7MP4XQD"}, ...}}

Every admin hears of every new device: a browser that waits to join, and
a device that a person's own paired device, an admin or the Mac added. A
Mac in a cupboard has no screen to show who waits, so the Server room is
where the admins see it, and the notice is a chat message that mentions
each admin, because a mention makes their phones ring and a silent
notice does not. Only admins are in the Server room.

    tools server (container)        host API          this module, on the Mac
    a browser waits ──▶ join_notice {browser, system, code, since}
                                    ──▶ stack devices notice ──▶ waits(): text, link
                                                             ──▶ stack messages send famstack
                                                                 --mention <each admin>

Why fields, and why here. A browser chooses its User-Agent, so no text
of a browser may reach the chat. The tools server sends names from the
fixed lists below and a code; this module refuses anything else, and a
device that was added is named from the Mac's own list of devices. The
link goes to the waiting browsers of the reading admin's own profile on
the home address (`/dashboard/me#waiting`, on `LINK_BASE_URL`'s host, so a
paired phone's key counts there): one link that opens each admin's own
page. It names no request and no secret. Only an admin's device or the
Mac sees waiting browsers on a profile, so a forwarded message shows
nobody else a code. The tap on the link allows nothing: the page does.

An admin without a paired device allows from the room instead: the notice
says to reply `allow` to it, or `allow as <person>` for another person's
device, and the stacker bot then runs `stack devices allow` with the
notice's code. The notice lists every person, the admins too, because
one notice goes to every admin and each reads it as their own. The code
reaches the bot in the notice's famstack envelope (`event`, type
`device.waits`, sent with `stack messages send --event`), not in its
text: the bot trusts the envelope only on a message the stack's own
account sent, so a message someone else wrote, or a copy of the notice,
allows nothing.

What it does not do: send the message (the command does, with `stack
messages send`), or count notices: at most one "waits" in 10 minutes is
counted where the browsers arrive, in the tools server's
`devices/notice.py`. The messages are in the stack's language (`[core]
language`, the `language` argument): German for "de", English for any
other language, as the Server room's
other messages. The design: ADR-023 D3, D10 and D20.
"""

from __future__ import annotations

import html
import re
from datetime import datetime, timezone
from pathlib import Path

from .. import devices
from ..users import load_users, user_id

__all__ = ["BROWSERS", "SYSTEMS", "WAITING_PATH", "WAITS_EVENT", "waits", "added", "admins"]

# The browsers a notice may name, as the tools server reads them from a
# User-Agent. "" is a browser it does not know.
BROWSERS = ("Chrome", "Edge", "Firefox", "Opera", "Safari")
# The systems a notice may name, and how a sentence says them.
SYSTEMS = {"Mac": "on a Mac", "Windows": "on Windows", "Linux": "on Linux",
           "Chromebook": "on a Chromebook", "iPhone": "on an iPhone", "iPad": "on an iPad",
           "Android phone": "on an Android phone", "Android tablet": "on an Android tablet"}
# How a German sentence says the systems.
_SYSTEMS_DE = {"Mac": "auf einem Mac", "Windows": "unter Windows", "Linux": "unter Linux",
               "Chromebook": "auf einem Chromebook", "iPhone": "auf einem iPhone",
               "iPad": "auf einem iPad", "Android phone": "auf einem Android-Handy",
               "Android tablet": "auf einem Android-Tablet"}
# The notices' words, by language. A device's name is the one the Mac's
# list holds, as it was written when the device was added.
_WORDS = {
    "en": {
        "a_browser": "A browser", "systems": SYSTEMS,
        "headline": "A browser wants to join famstack",
        "detail": "{device}, since {since}, code {code}",
        "summary": "A browser wants to join famstack: {device}, since {since}, code {code}.",
        "allow": "Allow or dismiss it",
        "others": "Or reply to this message with one of these lines:",
        "reply_own": ("your own device. Only if you have it in front of you and it shows "
                      "{code}."),
        "reply_person": "{name}'s device",
        "reply_dismiss": "not a family device",
        "allowed_from": "allowed from {by}'s {device}",
        "shared_by": "{by} added a shared device, {source}.",
        "own_by": "{by} added a device: {device}, {source}.",
        "for_by": "{by} added a device for {owner}: {device}, {source}.",
        "on_the_mac": " on the Mac",
        "shared": "A shared device was added{where}.",
        "for": "A device was added for {owner}{where}: {device}.",
    },
    "de": {
        "a_browser": "Ein Browser", "systems": _SYSTEMS_DE,
        "headline": "Ein Browser möchte sich bei famstack anmelden",
        "detail": "{device}, seit {since}, Code {code}",
        "summary": "Ein Browser möchte sich bei famstack anmelden: {device}, seit {since}, Code {code}.",
        "allow": "Zulassen oder ablehnen",
        "others": "Oder antworte auf diese Nachricht mit einer dieser Zeilen:",
        "reply_own": "dein eigenes Gerät. Nur wenn du es vor dir hast und es {code} zeigt.",
        "reply_person": "das Gerät von {name}",
        "reply_dismiss": "kein Gerät der Familie",
        "allowed_from": "zugelassen über das Gerät „{device}“ von {by}",
        "shared_by": "{by} hat ein gemeinsames Gerät hinzugefügt, {source}.",
        "own_by": "{by} hat ein Gerät hinzugefügt: {device}, {source}.",
        "for_by": "{by} hat ein Gerät für {owner} hinzugefügt: {device}, {source}.",
        "on_the_mac": " am Mac",
        "shared": "Ein gemeinsames Gerät wurde{where} hinzugefügt.",
        "for": "Für {owner} wurde{where} ein Gerät hinzugefügt: {device}.",
    },
}

# The waiting browsers on the reading admin's own profile, on the home address.
WAITING_PATH = "/dashboard/me#waiting"
# The type of the envelope a waiting notice carries; the stacker bot
# allows a reply `allow` only to a notice of its own with this type.
WAITS_EVENT = "device.waits"
# A join code as the tools server makes it: 8 letters and digits without
# look-alikes (`devices/codes.py`).
_CODE = re.compile(r"[23456789ABCDEFGHJKMNPQRSTUVWXYZ]{8}")
# The time a browser started to wait, as the Mac's clock shows it.
_SINCE = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]")


def waits(instance_dir: Path, fields: dict, *, home: str, language: str = "en") -> dict:
    """The notice that a browser waits to join: `text` (the body, the
    link written out), `html` (the link as "Allow or dismiss it"), `mentions`
    (each admin's user id) and `event`, the famstack envelope that
    carries the code for a reply `allow` (type `WAITS_EVENT`). `fields` are `browser` and `system` (from
    `BROWSERS` and `SYSTEMS`, or ""), `code` and `since`; `home` is the
    home address (`http://simpson.local:42000`); `language` is the stack's
    (`[core] language`). Refuses, as
    `{"error": ...}`, any field outside those, and a missing home address.

        waits(root, {"browser": "Firefox", "system": "Linux", "code": "K7MP4XQD",
                     "since": "09:05"}, home="http://simpson.local:42000")["text"]
        # "**A browser wants to join famstack**\nFirefox on Linux, since 09:05, code **K7MP-4XQD**\n..."
        waits(root, {"browser": "<b>Hi</b>", ...}, home=...)
        # {"error": "The browser is one of: Chrome, Edge, Firefox, Opera, Safari."}
    """
    refused = _refusal(fields)
    if refused:
        return {"error": refused}
    if not home:
        return {"error": "Core has no home address yet: run `./stack up core`."}
    code = fields["code"]
    link = f"{home.rstrip('/')}{WAITING_PATH}"
    words = _words(language)
    shown = f"{code[:4]}-{code[4:]}"
    device = _device(fields["browser"], fields["system"], words)
    said = words["summary"].format(device=device, since=fields["since"], code=shown)
    since = fields["since"]
    # The reply lines: the command as the stacker bot takes it (the id), what it does, and for
    # a person the name from the family file. `allow` and `dismiss` are the same in each language.
    replies = [("allow", words["reply_own"].format(code=shown))]
    replies += [(f"allow as {user_id(u)}",
                 words["reply_person"].format(name=u.get("name") or user_id(u)))
                for u in load_users(instance_dir)]
    replies.append(("dismiss", words["reply_dismiss"]))
    text = "\n".join([
        f"**{words['headline']}**", words["detail"].format(device=device, since=since, code=f"**{shown}**"), "",
        f"{words['allow']} ({link})", "", words["others"],
        *(f"- `{command}`: {what}" for command, what in replies)])
    page = "<br />".join([
        f"<strong>{html.escape(words['headline'])}</strong>",
        words["detail"].format(device=html.escape(device), since=html.escape(since),
                               code=f"<strong>{shown}</strong>"), "",
        f'<a href="{html.escape(link)}">{words["allow"]}</a>', ""]
    ) + (f'<br />{html.escape(words["others"])}<ul>'
         + "".join(f"<li><code>{html.escape(command)}</code>: {html.escape(what)}</li>"
                   for command, what in replies) + "</ul>")
    return {"text": text, "html": page, "mentions": admins(instance_dir),
            "event": {"source": "core", "type": WAITS_EVENT, "summary": said,
                      "data": {"code": code}, "actor": "", "ts": _now()}}


def added(instance_dir: Path, device_id: str, by: str, *, language: str = "en") -> dict:
    """The notice that a device was added: `text`, `html` and `mentions`.
    `device_id` is the new device in the Mac's list; `by` is the device
    that allowed it (an id of that list), "mac" for the Mac, or "" for a
    pairing code. Everything the text says comes from the list and the
    family: a shared device's name, which an admin typed, is left out.
    `language` is the stack's (`[core] language`).

        added(root, "d-3f9a2c1b", "d-77aa01c2")["text"]
        # "Homer added a device: Chrome on a Mac, allowed from Homer's iPhone."
        added(root, "d-3f9a2c1b", "mac")["text"]
        # "A device was added for Bart on the Mac: Chrome on a Mac."
        added(root, "d-nothere", "")   # {"error": "No device has that id."}
    """
    listed = {d["id"]: d for d in devices.listed(instance_dir)}
    device = listed.get(device_id)
    approver = listed.get(by)
    if device is None or (by not in ("", "mac") and approver is None):
        return {"error": "No device has that id."}
    names = {user_id(u): u.get("name") or user_id(u) for u in load_users(instance_dir)}
    text = _added_text(device, approver, names, on_the_mac=by == "mac", words=_words(language))
    return {"text": text, "html": html.escape(text), "mentions": admins(instance_dir)}


def admins(instance_dir: Path) -> list[str]:
    """The user ids of the family's admins, in the order of users.toml:
    the people a notice mentions.

        admins(root)   # ["homer"]
    """
    return [user_id(u) for u in load_users(instance_dir) if u.get("role") == "admin"]


# ── Checking the fields ──────────────────────────────────────────────────

def _refusal(fields: dict) -> str:
    """Why `fields` cannot make a notice, "" when they can. Each field
    is checked against its fixed list or form, so nothing a browser wrote
    reaches the chat."""
    if fields.get("browser", "") not in ("", *BROWSERS):
        return f"The browser is one of: {', '.join(BROWSERS)}."
    if fields.get("system", "") not in ("", *SYSTEMS):
        return f"The system is one of: {', '.join(SYSTEMS)}."
    if not _CODE.fullmatch(str(fields.get("code", ""))):
        return "The code is 8 letters and digits, as the waiting browser shows it."
    if not _SINCE.fullmatch(str(fields.get("since", ""))):
        return "The time is hours and minutes, 21:14."
    return ""


def _now() -> str:
    """The time of an envelope: ISO 8601 in UTC."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ── Writing the text ─────────────────────────────────────────────────────

def _words(language: str) -> dict:
    """The notices' words in `language`, English for any other (`_WORDS`)."""
    return _WORDS.get(language, _WORDS["en"])


def _device(browser: str, system: str, words: dict) -> str:
    """The waiting device in words: "Chrome on a Mac", "Safari on an
    iPhone", "Firefox", "A browser on Linux" or "A browser"."""
    where = words["systems"].get(system, "")
    return " ".join(part for part in (browser or words["a_browser"], where) if part)


def _added_text(device: dict, approver: dict | None, names: dict, *, on_the_mac: bool,
                words: dict) -> str:
    """The sentence of an added device. A person's own device that
    allowed it names that person; otherwise the sentence is passive."""
    shared = device["person"] == devices.HOUSEHOLD
    owner = names.get(device["person"], device["person"])
    if approver is not None:
        by = names.get(approver["person"], approver["person"])
        source = words["allowed_from"].format(by=by, device=approver["name"])
        if shared:
            return words["shared_by"].format(by=by, source=source)
        if device["person"] == approver["person"]:
            return words["own_by"].format(by=by, device=device["name"], source=source)
        return words["for_by"].format(by=by, owner=owner, device=device["name"], source=source)
    where = words["on_the_mac"] if on_the_mac else ""
    if shared:
        return words["shared"].format(where=where)
    return words["for"].format(owner=owner, where=where, device=device["name"])
