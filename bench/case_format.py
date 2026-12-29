"""The case files of the bench: read, checked, and sorted into what the home can see.

    for suite in read_suites(Path("bench/suites"), "lists"):
        suite.cases       # the cases to run, each with its suite, cell and groceries filled in
        suite.skipped     # [{"suite": "lists", "case": "light-on", "needs": ["lamps", "lit"]}]

A suite is one TOML file with `[[case]]` tables. The fields are described in
`bench/README.md`. The format has more fields than the headless home can
play: lamps, grants, voice and answers that come later need an installed
stack. A case can also name a person who does not live in the home. Such a
case is skipped by name and not refused, because the same file also serves a
run against an installed stack.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import judge

__all__ = ["PEOPLE", "Suite", "read_suites"]

# Who lives in the home. Each has a direct chat with Stacky, and all are in the family room.
PEOPLE = ("homer", "marge", "bart", "lisa")
# The only `room` a turn can name. Without it, the turn is in the person's direct chat.
FAMILY_ROOM = "family"

CASE_FIELDS = {"id", "cell", "lang", "groceries", "ticked", "items", "dates", "reminders",
               "aliases", "turn"}
TURN_FIELDS = {"as", "say", "room", "after_asked", "hand", *judge.EXPECTATIONS}
WAY_FIELDS = {"ticked", "asks", "says"}
# What the format can say and the home cannot see.
UNSEEN_IN_A_CASE = {"lamps", "grants"}
UNSEEN_IN_A_TURN = {"lit", "tv", "aloud", "voice", "later", "within", "wait"}
# When an asked reminder comes: "in 12", "{tomorrow} 07:30", "daily 07:30" or "weekly fri 17:00".
DUE = re.compile(r"in \d+|(daily|weekly [a-z]{3}|\{\w+\}|\d{4}-\d\d-\d\d) \d\d:\d\d")
# What a design cannot hold, because it starts with the names of items and sections.
BEYOND_A_DESIGN = {"ticked", "dates", "dated", "people"}


@dataclass
class Suite:
    """One case file: the weights of its cells, the cases to run and the skipped ones."""

    name: str
    cells: dict[str, int]
    cases: list[dict] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)


def read_suites(folder: Path, name: str | None = None, *, design: str | None = None) -> list[Suite]:
    """The suite `name` in `folder`, or all of them without a name.

    For a run against a `design`, the cases that it cannot hold are skipped too.

    Raises `ValueError` for an unknown suite and for a field that the format
    does not have. A misspelt expectation would otherwise mean "nothing changes".
    A file without a `[[case]]` is no suite.
    """
    files = {path.stem: path for path in sorted(folder.glob("*.toml"))}
    if name is not None and name not in files:
        raise ValueError(f"no suite {name!r} in {folder}; there are: {', '.join(files)}")
    tables = {stem: tomllib.loads(path.read_text(encoding="utf-8"))
              for stem, path in files.items() if name in (None, stem)}
    suites = [_suite(stem, table, design) for stem, table in tables.items() if "case" in table]
    if not suites:
        raise ValueError(f"no [[case]] in {folder if name is None else files[name]}")
    return suites


def _suite(name: str, table: dict, design: str | None) -> Suite:
    suite = Suite(name, table.get("cells", {}))
    seen = set()
    for case in table["case"]:
        where = f"{name}: case {case.get('id')!r}"
        if case.get("id") in seen:
            raise ValueError(f"{where} is there twice")
        seen.add(case.get("id"))
        _check_case(where, case, table)
        if needs := _unseen(case) + _strangers(case) + (_beyond_a_design(case) if design else []):
            suite.skipped.append({"suite": name, "case": case["id"], "needs": needs})
        else:
            # A case without a cell is a cell of its own.
            suite.cases.append({"cell": case["id"], **case, "suite": name,
                                "groceries": _groceries(case, table)})
    return suite


def _unseen(case: dict) -> list[str]:
    """The fields of the case that the home cannot play or see."""
    in_turns = {key for turn in case["turn"] for key in turn}
    return sorted(UNSEEN_IN_A_CASE & case.keys() | UNSEEN_IN_A_TURN & in_turns)


def _strangers(case: dict) -> list[str]:
    """`person selma` for each one the case gives a name, a reminder or a message, and the home lacks."""
    named = {*case.get("aliases", {}), *(person for person, *_ in case.get("reminders", []))}
    for turn in case["turn"]:
        named |= {person for _, _, person in turn.get("remind", [])}
        named |= {person for person, *_ in turn.get("sent", [])}
    return [f"person {name}" for name in sorted(named - set(PEOPLE))]


def _beyond_a_design(case: dict) -> list[str]:
    in_turns = {key for turn in case["turn"] for key in turn}
    assigned = any(" --for " in item for items in case.get("items", {}).values() for item in items)
    return sorted(BEYOND_A_DESIGN & (case.keys() | in_turns)) + ["--for"] * assigned


def _groceries(case: dict, table: dict) -> dict[str, list[str]]:
    return table["fixture"][case["groceries"]] if "groceries" in case else {}


# ── The checks ────────────────────────────────────────────────────────────

def _check_case(where: str, case: dict, table: dict) -> None:
    if not case.get("id") or not case.get("turn"):
        raise ValueError(f"{where} needs an `id` and a `turn`")
    if unknown := case.keys() - CASE_FIELDS - UNSEEN_IN_A_CASE:
        raise ValueError(f"{where} has unknown fields: {', '.join(sorted(unknown))}")
    if "groceries" in case and case["groceries"] not in table.get("fixture", {}):
        raise ValueError(f"{where} names no [fixture]: {case['groceries']!r}")
    if ("cells" in table or "cell" in case) and case.get("cell") not in table.get("cells", {}):
        raise ValueError(f"{where} needs a `cell` that [cells] weighs, not {case.get('cell')!r}")
    on_the_list = [item for items in _groceries(case, table).values() for item in items]
    if missing := set(case.get("ticked", [])) - set(on_the_list):
        raise ValueError(f"{where} ticks what is not on its groceries: {', '.join(sorted(missing))}")
    for turn in case["turn"]:
        _check_turn(where, turn)


def _check_turn(where: str, turn: dict) -> None:
    if unknown := turn.keys() - TURN_FIELDS - UNSEEN_IN_A_TURN:
        raise ValueError(f"{where} has unknown fields: {', '.join(sorted(unknown))}")
    if turn.get("as") not in PEOPLE or not turn.get("say"):
        raise ValueError(f"{where} needs `say`, and `as` with one of: {', '.join(PEOPLE)}")
    if turn.get("room", FAMILY_ROOM) != FAMILY_ROOM:
        raise ValueError(f"{where} has a `room` that is not {FAMILY_ROOM!r}: {turn['room']!r}")
    for way in turn.get("ways", []):
        if unknown := way.keys() - WAY_FIELDS:
            raise ValueError(f"{where} has unknown fields in `ways`: {', '.join(sorted(unknown))}")
        if "ticked" not in way:
            raise ValueError(f"{where} has a way without `ticked`")
    for _, due, _ in turn.get("remind", []):
        if not DUE.fullmatch(due):
            raise ValueError(f"{where} has a reminder at an unknown time: {due!r}")
    for pattern in _patterns(turn):
        try:
            re.compile(pattern)
        except re.error as wrong:
            raise ValueError(f"{where} has a wrong regular expression {pattern!r}: {wrong}") from wrong


def _patterns(turn: dict) -> Iterator[str]:
    """The regular expressions of a turn. The judge would stop the whole run at a wrong one."""
    for key in ("ran", "not_ran", "answer", "or_asks", "unremind"):
        yield from turn.get(key, [])
    for key in ("adds", "removes"):
        for patterns in turn.get(key, {}).values():
            yield from patterns
    for way in turn.get("ways", []):
        yield from [*way.get("asks", []), *way.get("says", [])]
    yield from (entry[0] for key in ("dated", "remind") for entry in turn.get(key, []))
    yield from (pattern for _, *patterns in turn.get("sent", []) for pattern in patterns)
    if "not_answer" in turn:
        yield turn["not_answer"]
