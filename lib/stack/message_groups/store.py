"""store: the collector's state file, read and written as one JSON object.

    state = read_state(Path("session/groups.json"))   # {} when there is no file
    state["!quilt:simpson"]["messages"].append(held)    # a HeldMessage
    save_state(Path("session/groups.json"), state)    # raises OSError on a full disk

What is in the file?
    One object per room id, each with these keys:

    | Key          | What it holds                                              |
    |--------------|------------------------------------------------------------|
    | `messages`   | the held messages of the groups that are still open        |
    | `closed`     | closed groups that wait to be filed: `ids` and `messages`  |
    | `newest_ts`  | the newest event time of the room, in milliseconds         |
    | `back_off`   | per group's first event id, the wait after a failed filing |
    | `filed`      | the event ids filed last, so a replay is not held again    |

In memory a held message is a `HeldMessage` (`held`). In the file it is
the object its `to_record` writes, so the file's keys stay the same.

Why is an unreadable file moved aside, never overwritten?
    The file holds the ids of filed messages. A lost filed id lets a
    deleted card come back when its message is replayed. So a file that
    cannot be read, is not UTF-8 JSON or holds no object is renamed to
    `<name>.broken` (or `.broken.<n>`), and the state starts empty. An
    older broken file is never overwritten, because each may hold messages
    to recover. A missing file starts empty without a word.

Why is the write two steps?
    The state is written to `<name>.tmp` and then renamed over the file.
    A stop during the write then leaves the old file whole.

What does it not do?
    It keeps no state in memory. A save that fails raises, and the
    collector keeps the state until a save works.
"""

from __future__ import annotations

import json
from pathlib import Path

from loguru import logger

from .held import HeldMessage

__all__ = ["empty_room", "read_state", "save_state"]


def empty_room() -> dict:
    """The state of a room with nothing held.

        empty_room()   # {"messages": [], "closed": [], "newest_ts": 0, "back_off": {}, "filed": []}
    """
    return {"messages": [], "closed": [], "newest_ts": 0, "back_off": {}, "filed": []}


def read_state(path: Path) -> dict:
    """The state of every room in the file at `path`, each room with every key.

    Returns {} when there is no file. A file that cannot be read, is not
    UTF-8 JSON or holds no object is moved aside and {} is returned. When
    that move fails, the OSError is raised, so nothing is saved over the
    file. A value that is not an object is left out.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"the top level is a {type(data).__name__}, not an object")
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:  # ValueError covers bad JSON and bad UTF-8
        broken = _move_aside(path)
        logger.warning("message groups: {} is unreadable ({}), moved it to {} "
                       "and starting empty", path, e, broken)
        return {}
    return {room_id: _room_of(room) for room_id, room in data.items() if isinstance(room, dict)}


def save_state(path: Path, state: dict) -> None:
    """Write `state` to `path`, creating its folder. Raises OSError when it fails."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    records = {room_id: _record_of(room) for room_id, room in state.items()}
    tmp.write_text(json.dumps(records, indent=1), encoding="utf-8")
    tmp.replace(path)


# ── Helpers ─────────────────────────────────────────────────────────────


def _room_of(record: dict) -> dict:
    """A room as the file records it, with every key and its messages as `HeldMessage`."""
    room = {**empty_room(), **record}
    room["messages"] = [HeldMessage.from_record(m) for m in room["messages"]]
    room["closed"] = [{**group, "messages": [HeldMessage.from_record(m) for m in group["messages"]]}
                      for group in room["closed"]]
    return room


def _record_of(room: dict) -> dict:
    """A room as the file records it: its messages as `to_record` writes them."""
    return {**room,
            "messages": [m.to_record() for m in room["messages"]],
            "closed": [{**group, "messages": [m.to_record() for m in group["messages"]]}
                       for group in room["closed"]]}


def _move_aside(path: Path) -> Path:
    """Rename an unreadable state file to `<name>.broken`, or `.broken.<n>`
    when an older one is there, and return the new path."""
    broken = path.with_name(path.name + ".broken")
    number = 1
    while broken.exists():
        broken = path.with_name(f"{path.name}.broken.{number}")
        number += 1
    path.rename(broken)
    return broken
