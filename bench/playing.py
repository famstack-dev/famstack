"""Plays the turns of a case in a fresh home, with the shipped tools or a design's.

    seen = await played({"turn": [{"as": "homer", "say": "Milch gekauft"}],
                         "groceries": {"Kühlregal": ["Milch"]}, "design": None}, tmp)
    seen[0]["after"]["lists"]["groceries"]["Milch"]["ticked"]      # True

`bench/case.py` calls it in a process of its own, because the home's settings
live in the environment. The model server is in `OPENAI_URL` and `OPENAI_KEY`.
"""

from __future__ import annotations

import importlib
import os
from pathlib import Path

from loguru import logger

from bench.seed import pages, plain_lists, with_dates
from tests.agent.unit.home import FAMILY, direct_room, running_home
from tests.agent.unit.home_reminders import set_reminder
from tests.agent.unit.home_state import Design

__all__ = ["played"]


async def played(job: dict, root: Path) -> list[dict]:
    """The turns of the job's case, one after the other in one home under `root`.

    `bench/case.py` describes the result. A turn with `after_asked` answers a
    question. When Stacky asked none, the case ends before it.
    """
    case: dict = with_dates(job)
    seen = []
    async with running_home(root, pages(case), model_url=os.environ["OPENAI_URL"],
                            model_key=os.environ["OPENAI_KEY"], design=_design(case)) as home:
        warnings: list[str] = []
        logger.add(lambda line: warnings.append(line.record["message"]), level="WARNING")
        for reminder in case.get("reminders", []):
            person, when, text = reminder
            set_reminder(home.memory, f"{when} {text}", person=person, room=direct_room(person))
        await home.start()
        for turn in case["turn"]:
            if turn.get("after_asked") and seen and "?" not in seen[-1]["record"].get("answer", ""):
                break
            room = FAMILY if "room" in turn else direct_room(turn["as"])
            before, after, record = await home.turn(turn["as"], room, turn["say"])
            seen.append({"asked": turn, "before": before, "after": after, "record": record,
                         "warnings": list(warnings)})
            warnings.clear()
    return seen


def _design(case: dict) -> Design | None:
    """The case's design with the case's lists in it, None for the shipped tools."""
    if not case["design"]:
        return None
    module = importlib.import_module(f"bench.designs.{case['design']}")
    return module.Design(plain_lists(case))
