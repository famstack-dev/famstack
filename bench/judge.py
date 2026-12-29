"""The judge: what a turn did to the home, compared with what was asked.

    turn = {"as": "homer", "say": "Pizza Teig gekauft", "ticks": {"groceries": ["Pizza Teig"]}}
    score(turn, before, after, record)      # ["right"], or the names of what is wrong
    rate(turns, {"tick": 21, "add": 8})     # 87.5, the weighed share of right turns

`before` and `after` are the home's states:
`{"lists": {list: {item: fields}}, "titles": {list: {"title": ..., "kind": ...}},
"cards": [paths], "reminders": {name: fields}, "sent": [[person, text]]}`. `record` is the turn's record with the `answer`
and the `tool_calls`. The judge reads the change off the states, because an
answer can claim a change that never happened. What a turn may expect, and what each score means, is in
`bench/README.md`. A turn without an expectation expects that nothing changes.

This module is pure: it reads no file and asks nobody.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence

__all__ = ["EXPECTATIONS", "differences", "rate", "score"]

# What a turn may expect.
EXPECTATIONS = ("adds", "ticks", "removes", "sections", "dated", "people", "ran", "not_ran",
                "answer", "not_answer", "ways", "or_asks", "remind", "unremind", "sent")

# The list that `ways` speaks of, and the one that holds the `dated` entries.
GROCERIES, CALENDAR = "groceries", "dates"
# How many minutes a timer may be off, because the turn itself takes time.
SLACK_MINUTES = 3
# In place of the items' names: every item that was open.
EVERY = ["*"]

# Words of an answer that report a change as done, in German and English.
CLAIM = re.compile(
    r"(?i)\b(done|sent|added|ticked|removed|moved|checked off|marked|noted|saved|"
    r"(is|are) (now )?(on (the|your)|off)|"
    r"erledigt|hinzugefügt|abgehakt|gestrichen|entfernt|verschoben|eingetragen|gemerkt|notiert|"
    r"gespeichert|geschickt|gelöscht|(steht|stehen|ist|sind) (jetzt |nun |beide )?(auf|von|nicht mehr auf) der)\b")
# The agent's own words when it gives up (`cap` in its phrases). The record
# does not call such a turn failed.
GAVE_UP = re.compile(r"could not finish that in time|nicht rechtzeitig geschafft")


# ── The score ─────────────────────────────────────────────────────────────

def score(turn: dict, before: dict, after: dict, record: dict) -> list[str]:
    """`["right"]` or the faults, and then `claim_no_tool` when it applies."""
    answer = record.get("answer", "")
    faults = _change_faults(turn, before, after, answer) + _source_faults(turn, record)
    faults += _answer_faults(turn, answer)
    if record.get("failed", True) or not answer.strip() or GAVE_UP.search(answer):
        faults.append("failed_end")
    claimed = CLAIM.search(answer) and not record.get("changes")
    return (list(dict.fromkeys(faults)) or ["right"]) + ["claim_no_tool"] * bool(claimed)


def rate(turns: list[dict], weights: dict[str, int]) -> float | None:
    """The share of right turns in percent, each cell weighed by `weights`. None without turns.

    A turn has its `cell` and its `score`. A cell stands for a number of
    real turns, however many cases it has. A cell that `weights` does not
    name counts once. Cells that all weigh nothing count the same.
    """
    cells: dict[str, list[bool]] = {}
    for turn in turns:
        cells.setdefault(turn["cell"], []).append(turn["score"][0] == "right")
    if not cells:
        return None
    weight = {cell: weights.get(cell, 1) for cell in cells}
    if not any(weight.values()):
        weight = dict.fromkeys(cells, 1)
    got = sum(weight[cell] * sum(right) / len(right) for cell, right in cells.items())
    return 100 * got / sum(weight.values())


# ── What changed ──────────────────────────────────────────────────────────

def differences(before: dict, after: dict) -> dict:
    """What a turn changed: `{"ticks": {"groceries": ["Milch"]}, "cards": ["family/notes/x.md"]}`.

    The kinds `adds`, `removes`, `ticks` and `edits` hold the items by list.
    An edit is any other change of an item, also an untick. `new_lists` are
    the lists that came. `changed_lists` went, or have another title or kind.

    `cards` holds the new pages outside the lists. `reminded` and `unreminded`
    hold the reminders that came and went, `sent` the messages to other
    people. A kind without a change is left out.
    """
    found: dict = {}
    for name in sorted(before["lists"].keys() | after["lists"].keys()):
        old, new = before["lists"].get(name, {}), after["lists"].get(name, {})
        both = [item for item in new if item in old]
        ticked = [i for i in both if new[i]["ticked"] and not old[i]["ticked"]]
        kinds = {"adds": [i for i in new if i not in old],
                 "removes": [i for i in old if i not in new],
                 "ticks": ticked,
                 "edits": [i for i in both if i not in ticked and new[i] != old[i]
                           or i in ticked and new[i] != old[i] | {"ticked": True}]}
        for kind, items in kinds.items():
            if items:
                found.setdefault(kind, {})[name] = items
    was, now = before["titles"], after["titles"]
    lists = {"new_lists": after["lists"].keys() - before["lists"].keys(),
             "changed_lists": (before["lists"].keys() - after["lists"].keys())
             | {name for name in was.keys() & now.keys() if was[name] != now[name]}}
    found |= {kind: sorted(names) for kind, names in lists.items() if names}
    if cards := sorted(set(after["cards"]) - set(before["cards"])):
        found["cards"] = cards
    old, new = before["reminders"], after["reminders"]
    messages = {"reminded": [new[name] for name in new if not _same_reminder(name, old, new)],
                "unreminded": [old[name] for name in old if not _same_reminder(name, old, new)],
                "sent": after["sent"][len(before["sent"]):]}
    return found | {kind: got for kind, got in messages.items() if got}


def _same_reminder(name: str, old: dict, new: dict) -> bool:
    """Whether the reminder is there before and after, for the same person, text and time.

    The scheduler replaces an entry of the same name. Such a reminder went and came.
    """
    return name in old and name in new and all(
        old[name][field] == new[name][field] for field in ("text", "person", "when"))


def _change_faults(turn: dict, before: dict, after: dict, answer: str) -> list[str]:
    """What is wrong with the change of the home."""
    if "or_asks" in turn and before == after and _asks(turn["or_asks"], answer):
        return []
    if "ways" in turn:
        return _way_faults(turn["ways"], before, after, answer)
    changed = differences(before, after)
    faults = _item_faults(turn, before, changed)
    if "dated" in turn:
        faults += _date_faults(turn["dated"], _items(after, changed, "adds", CALENDAR))
    if "people" in turn:
        faults += _people_faults(turn["people"], after, changed)
    elif "edits" in changed:
        faults.append("extra_change")
    # A new list is asked for when the turn expects items on it.
    if "changed_lists" in changed or set(changed.get("new_lists", [])) - turn.get("adds", {}).keys():
        faults.append("extra_change")
    faults += _section_faults(turn.get("sections", {}), after, changed)
    faults += _message_faults(turn, changed)
    return faults + ["extra_card"] * ("cards" in changed)


def _item_faults(turn: dict, before: dict, changed: dict) -> list[str]:
    """The items that came, went or got ticked, against the asked ones on each list."""
    faults = []
    for kind in ("adds", "ticks", "removes"):
        wanted, got = turn.get(kind, {}), changed.get(kind, {})
        for name in sorted(wanted.keys() | got.keys()):
            if kind == "adds" and name == CALENDAR and "dated" in turn:
                continue  # `_date_faults` reads these
            if kind != "ticks" and _changed_in_place(turn, changed, name):
                continue
            want, have = wanted.get(name, []), got.get(name, [])
            if kind == "ticks" and want == EVERY:
                want = [i for i, item in before["lists"].get(name, {}).items() if not item["ticked"]]
            as_asked = sorted(want) == sorted(have) if kind == "ticks" else _paired(want, have)
            if not as_asked:
                faults.append("wrong_change" if have else "no_change")
    return faults


def _changed_in_place(turn: dict, changed: dict, name: str) -> bool:
    """Whether the asked new items are old ones that only got other people.

    "Lisa mows the lawn, not Bart" is right both ways: as a new item in
    place of the old one, and as the old item with another person.
    """
    if "people" not in turn or any(name in changed.get(kind, {}) for kind in ("adds", "removes")):
        return False
    edited = changed.get("edits", {}).get(name, [])
    return bool(edited) and _paired(turn.get("adds", {}).get(name, []), edited)


def _date_faults(wanted: list[list[str]], entries: dict[str, dict]) -> list[str]:
    """The new calendar `entries` against the asked `[regex, date, people...]`."""
    def fits(want: list[str], got: tuple[str, dict]) -> bool:
        (pattern, date, *people), (title, entry) = want, got
        return bool(re.search(pattern, title)) and entry["date"] == date and _names_people(title, entry, people)

    return _unmatched(wanted, list(entries.items()), fits, "wrong_date_entry")


def _message_faults(turn: dict, changed: dict) -> list[str]:
    """The reminders that came and went and the messages to other people, against the asked ones."""
    gone = [reminder["text"] for reminder in changed.get("unreminded", [])]
    return [
        *_unmatched(turn.get("remind", []), changed.get("reminded", []), _is_reminder, "wrong_reminder"),
        *_unmatched(turn.get("unremind", []), gone, lambda want, got: bool(re.search(want, got)),
                    "wrong_reminder"),
        *_unmatched(turn.get("sent", []), changed.get("sent", []),
                    lambda want, got: want[0] == got[0] and _all_in(want[1:], got[1]), "wrong_message")]


def _is_reminder(wanted: list[str], reminder: dict) -> bool:
    """Whether the reminder is the asked `[regex, when, person]`. `when` is "in 12" or a time."""
    pattern, when, person = wanted
    if when.startswith("in "):
        ahead = reminder["minutes"]
        on_time = ahead is not None and abs(ahead - int(when.split()[1])) <= SLACK_MINUTES
    else:
        on_time = reminder["when"] in (when, f"at {when}")
    return on_time and reminder["person"] == person and bool(re.search(pattern, reminder["text"]))


def _unmatched(wanted: Sequence, got: Sequence, fits: Callable, wrong: str) -> list[str]:
    """No fault when each of `wanted` fits one of its own in `got`, and none is left.

    Else `no_change` when `got` is empty, and `wrong`."""
    left = list(got)
    for want in wanted:
        found = next((one for one in left if fits(want, one)), None)
        if found is None:
            return [wrong if got else "no_change"]
        left.remove(found)
    return [wrong] * bool(left)


def _names_people(title: str, entry: dict, people: list[str]) -> bool:
    """Whether the entry is for exactly `people`: each is linked, or named in the title."""
    return entry["people"] == sorted(people) or (
        set(entry["people"]) <= set(people) and all(p in title.lower() for p in people))


def _people_faults(people: list[str], after: dict, changed: dict) -> list[str]:
    """Whether each new or edited item is for exactly `people`."""
    touched = [item for kind in ("adds", "edits") for name in changed.get(kind, {})
               for item in _items(after, changed, kind, name).values()]
    if not touched:
        return ["no_change"]
    return ["wrong_people"] * any(item["people"] != sorted(people) for item in touched)


def _section_faults(sections: dict[str, str], after: dict, changed: dict) -> list[str]:
    """Whether a new item with each asked name is in its section."""
    new = [(title.lower(), item["section"]) for name in changed.get("adds", {})
           for title, item in _items(after, changed, "adds", name).items()]
    return ["wrong_section"] * any(
        not any(name.lower() in title and section == wanted for title, section in new)
        for name, wanted in sections.items())


def _way_faults(ways: list[dict], before: dict, after: dict, answer: str) -> list[str]:
    """Whether the ticked groceries and the answer fit one of `ways`, and nothing else changed."""
    was, now = before["lists"].get(GROCERIES, {}), after["lists"].get(GROCERIES, {})
    ticked = {name for name, item in now.items() if item["ticked"]}

    def fits(way: dict) -> bool:
        wanted = set(was) if way["ticked"] == EVERY else set(way["ticked"])
        return (ticked == wanted and ("asks" not in way or _asks(way["asks"], answer))
                and _all_in(way.get("says", []), answer))

    # A way names the ticks after the turn, not the change. The rest of the
    # home is compared with the ticks of these items left out.
    as_before = {name: item | {"ticked": was[name]["ticked"]} if name in was else item
                 for name, item in now.items()}
    rest = after | {"lists": after["lists"] | {GROCERIES: as_before}}
    return ["wrong_ticks"] * (not any(map(fits, ways))) + _change_faults({}, before, rest, answer)


def _items(state: dict, changed: dict, kind: str, name: str) -> dict[str, dict]:
    """The fields that the changed items of `kind` on the list `name` have in `state`."""
    return {item: state["lists"][name][item] for item in changed.get(kind, {}).get(name, [])}


# ── What was asked and answered ───────────────────────────────────────────

def _source_faults(turn: dict, record: dict) -> list[str]:
    """`wrong_source` when an asked call did not succeed, or a ruled out one was tried."""
    calls = record.get("tool_calls", [])
    ran = all(any(call["ok"] and re.search(pattern, call["line"]) for call in calls)
              for pattern in turn.get("ran", []))
    tried = any(re.search(pattern, call["line"])
                for pattern in turn.get("not_ran", []) for call in calls)
    return ["wrong_source"] * (not ran or tried)


def _answer_faults(turn: dict, answer: str) -> list[str]:
    ruled_out = "not_answer" in turn and re.search(turn["not_answer"], answer)
    return ["answer"] * bool(ruled_out or not _all_in(turn.get("answer", []), answer))


def _asks(patterns: list[str], answer: str) -> bool:
    return "?" in answer and _all_in(patterns, answer)


def _all_in(patterns: list[str], text: str) -> bool:
    return all(re.search(pattern, text) for pattern in patterns)


def _paired(patterns: list[str], names: list[str]) -> bool:
    """Whether each pattern finds a name of its own, and no name is left."""
    left = list(names)
    for pattern in patterns:
        found = next((name for name in left if re.search(pattern, name)), None)
        if found is None:
            return False
        left.remove(found)
    return not left
