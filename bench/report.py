"""The table of a run: how many turns were right, for each suite and each case.

    day(result)                 # "every case ran on Wednesday, 2035-01-03"
    table(result)               # one column
    table(result, earlier)      # two columns, the earlier run first

    lists                              50 % (1 of 2)      100 % (2 of 2)
      tick-pizza-dough                  0 % (0 of 1)      100 % (1 of 1)
      add-coffee                      100 % (1 of 1)      100 % (1 of 1)

`result` is what `bench/run` writes. The rate of a suite is weighed by its
cells (`judge.rate`). Two runs are weighed with the cells of the later one.
A suite's rate then covers only the cases that both have. Other cases would
move the rate without any change of the agent.
"""

from __future__ import annotations

from datetime import date

import judge

__all__ = ["day", "skipped", "table"]


def table(now: dict, before: dict | None = None) -> str:
    """The suites of the run `now` with their cases, next to the run `before` when given."""
    runs = [now] if before is None else [before, now]
    lines = [] if before is None else [_line("", ["before", "now"])]
    for suite in dict.fromkeys(turn["suite"] for turn in now["turns"]):
        played = [_by_case(run, suite) for run in runs]
        shared = set.intersection(*(set(cases) for cases in played))
        weights = now["cells"].get(suite, {})
        lines.append(_line(suite, [_rate([turn for case in cases if case in shared
                                          for turn in cases[case]], weights) for cases in played]))
        lines += [_line(f"  {case}", [_rate(cases.get(case, []), {}) for cases in played])
                  for case in dict.fromkeys(case for cases in reversed(played) for case in cases)]
    return "\n".join(lines)


def day(result: dict) -> str:
    """The line with the fixed day of the run."""
    return f"every case ran on {date.fromisoformat(result['today']):%A, %Y-%m-%d}"


def skipped(result: dict) -> str:
    """A line for each case the run left out, with the fields the home cannot see. "" for none."""
    return "\n".join(f"skipped {left['suite']}/{left['case']}: needs "
                     f"{', '.join(left['needs'])}" for left in result["skipped"])


def _by_case(run: dict, suite: str) -> dict[str, list[dict]]:
    cases: dict[str, list[dict]] = {}
    for turn in run["turns"]:
        if turn["suite"] == suite:
            cases.setdefault(turn["case"], []).append(turn)
    return cases


def _rate(turns: list[dict], weights: dict[str, int]) -> str:
    """`67 % (2 of 3)`, or `-` when there is no such turn."""
    rate = judge.rate(turns, weights)
    if rate is None:
        return "-"
    return f"{rate:.0f} % ({sum(turn['score'][0] == 'right' for turn in turns)} of {len(turns)})"


def _line(name: str, columns: list[str]) -> str:
    return f"{name:32}" + "".join(f"{column:>20}" for column in columns)
