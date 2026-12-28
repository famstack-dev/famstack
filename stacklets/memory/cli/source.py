"""stack memory source ask <id> "<question>": a question about a filed document.

    stack memory source ask document-3f9a0c1b2d "Bis wann kann ich kündigen?"

      Kündigung bis drei Monate vor Ablauf der Vertragslaufzeit.

      VHV Privat-Haftpflichtversicherung, 82 pages
        page 47  "... spätestens drei Monate vor dem Ablauf ..."  checked
        http://192.168.1.10:42020/...
      Other pages that fit: 46, 12, 3, 51

"checked" means that the code found the quote on its page. The answer itself is the model's.

A Mac with less than 32 GB gives no answer, only the pages that fit:

      Answers about documents need a Mac with 32 GB.

      VHV Privat-Haftpflichtversicherung, 82 pages
        page 47  http://192.168.1.10:42020/...
        page 46  http://192.168.1.10:42020/...

The id is a document card's, as `stack memory find` shows it.
`--audience <people>` reads for these people, as in `stack memory card`.
`--json` gives `answer`, `why_none`, `title`, `page_count`, `pages`, `quotes` and `seconds`.
The header of `stacklets/docs/bot/questions/__init__.py` says what each one holds.

The whole command takes at most 90 seconds, because the agent's command ends after 120.
When the time ends first, the pages come with a line that says so.

SAFETY: this command decides who may read a document, before anything asks Paperless.
Paperless has one account for the whole stack and would show any document.
First the card must be one the audience may read.
Then the archivist must have filed the card from that document, because a card
written by hand can name any document. The memory's git history says so.
The document is read in the bot runner (`stacklets/docs/bot/cli/source.py`), which checks nothing.

Exit codes: 0 shown, 1 no such card, no document or no archive, 2 usage.
"""

from __future__ import annotations

import json
import sys
import time

from stack.bot_runner import capture
from stack.profile import LIGHT_MODEL, profile_of

from ._graph import graph_for, take_audience
from .card import asked_card, no_card

HELP = "Ask a question about a filed document: an answer with quotes, or the pages that fit"

_ENTRYPOINT = "/stacklets/docs/bot/cli_entrypoint.py"

# What a person waits at most. The container gets less time and ends by itself,
# because stopping it from here would lose the pages. It also needs time to start.
_COMMAND_SECONDS = 90
_START_SECONDS = 10

NO_DOCUMENT = "This card has no document."
NEEDS_32_GB = "Answers about documents need a Mac with 32 GB."
NEEDS_LARGE_MODEL = "Answers about documents need a larger model than the light one in [ai] default."


def run(args, stacklet, config):
    started = time.monotonic()
    # The audience comes off before the verb is read, because the host API
    # puts `--audience` right after the command's words.
    args, audience = take_audience(args)
    verb, ref, *words = [*args, "", ""][:max(len(args), 2)]
    question = " ".join(words).strip()
    if verb != "ask" or not ref or not question:
        print('usage: stack memory source ask <id> "<question>"', file=sys.stderr)
        sys.exit(2)
    graph = graph_for(config, audience)
    if graph is None:
        return {"error": "no family memory found; is the memory stacklet installed?"}
    card, said = asked_card(ref, graph, config, audience)
    if card is None:
        print(said or no_card([ref]))
        sys.exit(1)
    document = graph.document_of(card)
    if document is None:
        return {"error": NO_DOCUMENT}
    no_answer = why_no_answer(config)
    model = None if no_answer else (config["stack"].get("ai") or {}).get("default") or ""
    found = _asked({"paperless_id": document, "title": " ".join(card.title.split()),
                    "question": question, "model": model}, started)
    if "error" in found:
        return found
    found["why_none"] = found["why_none"] or no_answer
    print(_shown(found))
    if said:
        print(f"\n{said}")
    return found


def why_no_answer(config) -> str | None:
    """Why this Mac gives pages and no answer, or None when it may answer.

    This is the answer gate. It needs the large profile and a model other than
    the light one. The light model got one question in four wrong, often with a
    real quote.
    """
    settings = config["stack"]
    if profile_of(settings).name != "large":
        return NEEDS_32_GB
    if (settings.get("ai") or {}).get("default") == LIGHT_MODEL:
        return NEEDS_LARGE_MODEL
    return None


def _asked(request: dict, started: float) -> dict:
    """What the bot runner found, or `{"error": ...}`.

    `request` names the model that `why_no_answer` allowed, because the bot
    runner's own settings can name another one for a role.
    """
    left = _COMMAND_SECONDS - (time.monotonic() - started)
    _code, answer, reason = capture(
        _ENTRYPOINT, "source", timeout=int(left),
        input_text=json.dumps({**request, "seconds_left": left - _START_SECONDS}))
    if reason:
        print(reason, file=sys.stderr)
    try:
        return json.loads(answer)
    except json.JSONDecodeError:
        return {"error": f"The document cannot be read now: {reason or 'the bot runner gave no answer'}"}


def _shown(found: dict) -> str:
    count, first = found["page_count"], found["answer"] or found["why_none"]
    lines = [first, ""] if first else []
    lines.append(f"{found['title']}, {count} page{'' if count == 1 else 's'}")
    if not found["quotes"]:
        lines += [f"  page {p['page']}  {p['link']}".rstrip() for p in found["pages"]]
        return "\n".join(lines)
    links = {p["page"]: p["link"] for p in found["pages"]}
    for quote in found["quotes"]:
        where = f"page {quote['page']}  " if quote["page"] else ""
        lines.append(f"  {where}\"{quote['text']}\"{'  checked' if quote['checked'] else ''}")
        # Two quotes of one page need its link once. What stays in `links` was not quoted.
        if link := links.pop(quote["page"], ""):
            lines.append(f"  {link}")
    if links:
        lines.append(f"Other pages that fit: {', '.join(map(str, links))}")
    return "\n".join(lines)
