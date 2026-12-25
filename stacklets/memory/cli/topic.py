"""stack memory topic <name>: a topic's card, with the cards that link to it.

    stack memory topic                 the topics: family/camping/topic.md
    stack memory topic camping         the card, also by the id it had before a rename
    stack memory topic homer/camping   the one in Homer's folder
    stack memory topic rename nahprojekte naehprojekte "Nähprojekte" [--bucket homer] [--dry-run]
                                       the topic under a new id, and a new title when given

The command reads the vault on disk (`graph.py`), as `stack memory card` does.
It therefore works while the curator or the model is down.
A name that two folders share opens the shared folder's topic.
A topic's lists are read and changed with `stack memory list`.

`--audience bart` (or `bart,homer`) names who will see the answer.
Only a topic in a folder that they may all read is shown or named (`stack.cards.audience.readable`).
Every other topic answers as one that does not exist.
Without `--audience` the command reads every topic, as the admin does on the Mac.
A rename with `--audience` is refused.
Renaming is the admin's, and its plan names files in folders that the audience may not read.

A rename runs on memory's side of the bot runner (`bot/cli/topic.py` has the whole plan).
That side plans it and commits it through the curator.
This command sends it there and shows the report.
"""

from __future__ import annotations

import sys

from ._common import dispatch_report
from ._curator import pull_now
from ._graph import graph_for, take_audience, topics_for
from ._update import still_to_follow
from .card import shown_alone

HELP = "Show a topic's card, or rename a topic"

RENAME_IS_THE_ADMINS = ("a topic is renamed by the admin on the Mac "
                        "(`stack memory topic rename`), not for a room")


def run(args, stacklet, config):
    args, audience = take_audience(args)
    if args[:1] == ["rename"]:
        # SAFETY: an audience means the agent runs this for a room. A rename
        # is the admin's decision, and its plan names every file it moves,
        # also in a folder the room may not read, so it is refused here.
        if audience is not None:
            return {"error": RENAME_IS_THE_ADMINS}
        return rename(list(args[1:]), config)
    words = [a for a in args if not a.startswith("-")]
    if len(words) > 1 and words[1] in ("todo", "todos"):
        return {"error": f"a topic's todos are a list now: "
                         f"stack memory list show {words[0]}"}
    name = " ".join(words).strip()
    if name:
        return show_topic(name, config=config, audience=audience)
    topics = topics_for(audience, config)
    print("\n".join(topics) if topics else "No topics yet.")
    return {"topics": topics}


def show_topic(name: str, *, config, audience: frozenset[str] | None = None) -> dict:
    """Print the topic card that `name` names, with its links.

    A name that no topic has is answered with the topics there are.
    A topic that the audience may not read gets the same answer, because the graph does not hold its card.
    """
    graph = graph_for(config, audience)
    if graph is None:
        return {"error": "no family memory found; is the memory stacklet installed?"}
    card = graph.topic(name)
    if card is None:
        known = sorted({rel.split("/")[1] for rel in topics_for(audience, config)})
        hint = f"\n  topics: {', '.join(known)}" if known else ""
        return {"error": f"no topic {name!r}{hint}"}
    print(shown_alone(card, graph, config))
    return {"ok": True, "topic": card.id, "path": card.path}


# ── Renaming a topic ─────────────────────────────────────────────────────

def rename(argv: list[str], config) -> dict:
    """`stack memory topic rename <old> <new> [<title>] [--bucket b] [--dry-run]`."""
    if behind := pull_now(config):
        print(behind, file=sys.stderr)
    report = dispatch_report("topic", "rename", *argv)
    if "error" in report:
        return report
    _told(report)
    if report.get("committed"):
        print(still_to_follow(pending=bool(report.get("pending")),
                              mirrored=bool(report.get("mirrored"))).lstrip("\n"))
    return report


def _told(report: dict) -> None:
    """Print what the rename moved and changed, or would."""
    done, where = report["committed"], f"{report['bucket']}/"
    moved, changed = report.get("moved") or [], report.get("changed") or []
    print(f"{'Renamed' if done else 'Would rename'} {where}{report['old']} to "
          f"{where}{report['new']}: {len(moved)} file(s) moved, {len(changed)} card(s) changed"
          + ("" if done else "; nothing written"))
    for before, after in moved:
        print(f"  {before} -> {after}")
    for path in changed:
        print(f"  {path}: carries {report['new']!r}")
    if left := report.get("links_left"):
        print("Links into the old folder that stay as they are (change them by hand):")
        for found in left:
            print(f"  {found['path']}: {found['link']}")
