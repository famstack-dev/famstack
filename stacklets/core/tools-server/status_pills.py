"""The dashboard's status pills: what runs, one pill per set-up service.

The family's dashboard shows the stack as a row of status pills under
"Your stack", and one link to what is left. The setup itself (its steps,
tiles, forms and terminal commands) is on `/setup` (`setup_page.py`); the
dashboard only says how the stack is and where to go on:

    Your stack
    (Chat ● Running) (Photos ◐ Starting) (Documents ● Running)
    Continue setup: Your AI ›

A pill is a service's name and its status: the four status words the
setup page shares (Running, Starting, Not answering, Stopped), each with
its mark (`service_card.status_html`). A pill opens the service's service
card (`service_card.py`) in a pane at the side, the same service card
`/setup` shows; without a script it is a link to "Your stack" on
`/setup`.

**Which services have a pill.** Every stacklet a page shows
(`stack_widget.on_screens`, so not Code) that is set up, besides the
always-on core; and a stacklet whose start is going on, so a first start
shows as Starting while it runs, wherever it was started (the terminal,
the Server room, `/setup`): every start is a job the tools server
follows. The services come in the order of `service_card.SERVICES`, the
rest after them in the listing's order.

**What is left** is one link to `/setup`, on the Mac's address only:
the home address takes no change (`access.mac_only`), so there the pills
show the state, a stopped service reads "Stopped · start it on the Mac",
and nothing links into the setup.

    the setup's current step is open    "Continue setup: Your AI ›"
    every step is done, n can be added  "Set up 2 more ›"
    every step done, nothing to add     no link

The current step is `setup_page.current_step`; what can be added is what
the setup offered as tiles (`stack_widget.offered`).

**Whose service card.** The pills follow who looks (`devices.Who`,
`person_of`). On the Mac that runs famstack the service cards name the
admin's accounts and carry the admin's stored password, which the caller
reads through the host API (`passwords`), as `/setup` does; the admin
sets the stack up there. On a device paired as a person they name that
person's accounts and link the sign-in guide. On a shared device a
service card offers Open and the app, without a sign-in.

    v = view(listing, jobs=[], now=now, language="en", base="/dashboard",
             who=Who("household"), family=simpsons, current="ai")
    [(p["id"], p["status"]) for p in v["pills"]]   # [("messages", "running")]
    v["left"]["text"]                              # "Continue setup: Your AI ›"
    html(v)                                        # '<fs-status ...><nav class="statuses" ...'

`view()` builds what the pills show as JSON, with the markup already
rendered (`nav_html`, `cards_html`), so the page's script
(`dashboard/widgets/fs-status.js`) puts a refreshed answer of
`/dashboard/api/stack` in place without a second renderer.

Pure: no web framework, no I/O.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime
from html import escape
from typing import TYPE_CHECKING

import run_words
import service_card
import setup_page
import stack_widget

if TYPE_CHECKING:
    from devices import Who

__all__ = ["view", "html", "words"]

WORDS = {
    "en": {"title": "Your stack", "empty": "Nothing is set up yet.",
           "error": "The stack does not answer right now.", "retry": "Try again",
           "close": "Close", "continue": "Continue setup: {step} ›",
           "more": ("Set up 1 more ›", "Set up {n} more ›"), "set_up_ai": "Set up the AI ›"},
    "de": {"title": "Euer Stack", "empty": "Noch ist nichts eingerichtet.",
           "error": "famstack antwortet gerade nicht.", "retry": "Erneut versuchen",
           "close": "Schließen", "continue": "Weiter einrichten: {step} ›",
           "more": ("Noch 1 Dienst einrichten ›", "Noch {n} Dienste einrichten ›"),
           "set_up_ai": "KI einrichten ›"},
}


def words(language: str) -> dict:
    """The pills' words in `language`: German for "de", English otherwise.

        words("de")["close"]    # "Schließen"
    """
    return WORDS["de" if language == "de" else "en"]


# ── The view ──────────────────────────────────────────────────────────────

def view(listing: dict | None, *, jobs: Sequence[dict], now: datetime, language: str, base: str,
         who: Who, family: dict | None, current: str, device: str = "",
         placeholder_key: bool = False, passwords: dict[str, str] | None = None,
         guide: str = "") -> dict:
    """What the pills show to `who` (`devices.Who`), at `now` (aware).

    `listing` is the answer of `stack list --json`, None when the host API
    did not answer. `jobs` are the snapshots of the running jobs.

    `family` is what `stack family` shows, for the sign-in of
    `who.person_of(family)`.

    `current` is the setup's current step (`setup_page.current_step`).
    It is a step, "ready", or "" when unknown. `device` is the device that looks,
    for the apps.

    `placeholder_key` says the AI's key is still `local`,
    which its service card names on the Mac. `passwords` holds the admin's
    stored password by id, given on the Mac only. The service cards show it
    there. `guide` is the sign-in guide's address. A device paired as a
    person gets that person's username and a "Your sign-in" link to the
    guide in its service cards, never a password.

    Returns the shell's fields (`state`, `title`, `src`, ...) and `pills`
    (each `id`, `name`, `status`, `status_word`). `doors` maps a service id
    to the link its Open button follows, for running services only. `left`
    holds `text`, `href` and a `step` of `ai` or `more`. It is None when
    nothing is left. The markup is `nav_html` (the pills and the link) and
    `cards_html` (a service card per pill).

        view(None, jobs=[], now=now, language="en", base="/dashboard",
             who=MAC, family=None, current="")["state"]    # "error"
    """
    w = words(language)
    stacklets = stack_widget.on_screens((listing or {}).get("stacklets", []))
    going = {sid: j for sid, j in stack_widget.shown_jobs(jobs, now).items()
             if j.get("state") == "running"}
    here = who.here
    person = who.person_of(family)
    cards = [service_card.view(stack_widget.tile(s, stacklets, going.get(s["id"]), language,
                                                 here=here),
                               s, person, language=language, who=who, device=device,
                               placeholder_key=placeholder_key,
                               password=(passwords or {}).get(person["id"]) if person else None,
                               guide=guide)
             for s in _shown(stacklets, going)]
    pills = [{"id": c["id"], "name": c["name"], "status": c["status"],
              "status_word": c["status_word"]} for c in cards if c["status"]]
    more = sum(stack_widget.offered(s) and s["id"] not in going for s in stacklets)
    # The setup is on the Mac's address only (`access.mac_only`): the home
    # address shows the stack, and links nowhere it would be refused.
    ai_off = any(s.get("ai_off") for s in stacklets)
    left = _left(current, more, w, language, ai_off=ai_off) if here else None
    state = "error" if listing is None else "content" if pills or left else "empty"
    return {
        "state": state, "language": language, "title": w["title"], "empty": w["empty"],
        "error": w["error"], "retry": w["retry"], "src": f"{base}/api/stack", "retry_href": base,
        "pills": pills, "left": left,
        # Where each running service opens, for the welcome's doors.
        "doors": {c["id"]: c["open"] for c in cards if c["open"]},
        "nav_html": _nav_html(pills, left, w, here=here),
        "cards_html": "".join(service_card.html(c) for c in cards if c["status"]),
        "starting": service_card.words(language)["status"]["starting"],
        "adding": stack_widget.words(language)["adding"], "close": w["close"],
    }


def html(v: dict) -> str:
    """The pills as the page serves them: the pills and the link, then the
    pane their service cards open in, closed.

        html(view(...))    # '<fs-status data-starting="Starting" ...><nav class="statuses" ...'
    """
    steps = json.dumps(run_words.table(v["language"]), ensure_ascii=False)
    return (f'<fs-status data-starting="{_e(v["starting"])}" data-adding="{_e(v["adding"])}" '
            f'data-step-words="{_e(steps)}">'
            f'{v["nav_html"]}'
            f'<dialog class="service-card-pane" aria-label="{_e(v["title"])}">'
            f'<div class="service-card-pane-top"><button class="setup-mini service-card-close" '
            f'type="button">{_e(v["close"])}</button></div>'
            f'<div class="service-card-pane-body">{v["cards_html"]}</div></dialog></fs-status>')


# ── Which services have a pill ────────────────────────────────────────────

def _shown(stacklets: list[dict], going: dict) -> list[dict]:
    """The stacklets with a pill, services first in their order: set up or
    starting, never the always-on core."""
    with_pill = [s for s in stacklets
                 if (s.get("enabled") or s["id"] in going) and not s.get("always_on")]
    order = list(service_card.SERVICES)
    return sorted(with_pill, key=lambda s: order.index(s["id"]) if s["id"] in order else len(order))


# ── What is left ──────────────────────────────────────────────────────────

def _left(current: str, more: int, w: dict, language: str, *, ai_off: bool = False) -> dict | None:
    """The link to what is left: the open step, else setting up the AI
    while the stack runs without one (`ai_off`), else how many can be added."""
    if current and current != "ready":
        title = setup_page.words(language)["steps"][current][0]
        return {"step": current, "text": w["continue"].format(step=title), "href": setup_page.PATH}
    if current == "ready" and ai_off:
        return {"ai": True, "text": w["set_up_ai"], "href": stack_widget.AI_ROUTES}
    if current == "ready" and more:
        return {"more": more, "text": w["more"][min(more, 2) - 1].format(n=more),
                "href": setup_page.href(setup_page.STACK)}
    return None


# ── The markup ────────────────────────────────────────────────────────────

def _nav_html(pills: list[dict], left: dict | None, w: dict, *, here: bool) -> str:
    """The pills, each a link the script turns into the opener of its
    service card, then the link to what is left. Without the script a pill
    opens "Your stack" on /setup on the Mac's address, and nothing on the
    home address, where /setup is refused."""
    stack = setup_page.href(setup_page.STACK)
    items = "".join(
        f'<a class="fs-status" href="{_e(stack if here else "#" + p["id"])}" '
        f'data-service="{_e(p["id"])}" '
        f'aria-haspopup="dialog"><span class="fs-status-name">{_e(p["name"])}</span>'
        f'{service_card.status_html(p["status"], p["status_word"])}</a>' for p in pills)
    if left:
        said = left.get("step") or ("ai" if left.get("ai") else f'more:{left["more"]}')
        items += (f'<a class="fs-link status-left" href="{_e(left["href"])}" '
                  f'data-left="{_e(said)}">{_e(left["text"])}</a>')
    return f'<nav class="statuses" aria-label="{_e(w["title"])}">{items}</nav>'


def _e(text: str) -> str:
    return escape(str(text), quote=True)
