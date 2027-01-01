"""The home before a case: the pages its memory holds.

    case = with_dates(job)      # {tomorrow} and the other dates, counted from the run's fixed day
    files = pages(case)         # {"family/lists/groceries.md": "---\\ntype: list...", ...}

`playing.py` starts the home with them. A design gets the lists as names
(`plain_lists`). How a case names its items and dates is
in `bench/README.md`.
"""

from __future__ import annotations

from stack.lists import CALENDAR, Item, list_path, person_link

from bench.case_format import PEOPLE
from tests.agent.unit.home_seed import list_page, person_page, with_dates

__all__ = ["pages", "plain_lists", "with_dates"]


def pages(case: dict) -> dict[str, str]:
    """The family's cards and lists as the case wants them.

    The groceries, the todos and the calendar are always there. A case that
    starts without items still asks for one of them.
    """
    ticked = case.get("ticked", [])
    groceries = {section: [Item(name, done=name in ticked) for name in names]
                 for section, names in case["groceries"].items()}
    dates = [Item(name, due=day, links=_links(people)) for name, day, *people in case.get("dates", [])]
    aliases = case.get("aliases", {})
    files = {f"family/people/{slug}.md": person_page(slug, *([aliases[slug]] if slug in aliases else []))
             for slug in PEOPLE}
    files[_path("groceries")] = list_page("groceries", "Groceries", sections=groceries)
    files[_path("dates")] = list_page("dates", "Dates", *dates, kind=CALENDAR)
    for slug, items in _other_lists(case).items():
        files[_path(slug)] = list_page(slug, slug.title(), *map(_item, items))
    return files


def plain_lists(case: dict) -> dict[str, dict[str, list[str]]]:
    """The lists of the case for a design: `{list: {section: [items]}}`, without the calendar.

    The section "" holds the items without a section. `case_format` lets no
    case through to a design that needs more than names.
    """
    others = {slug: {"": items} if items else {} for slug, items in _other_lists(case).items()}
    return {"groceries": case["groceries"]} | others


def _other_lists(case: dict) -> dict[str, list[str]]:
    return {"todos": []} | case.get("items", {})


def _path(slug: str) -> str:
    return list_path(slug, bucket="family")


def _item(written: str) -> Item:
    """The item of a case's `items`: "Rasen mähen --for bart" is Bart's."""
    name, *people = written.split(" --for ")
    return Item(name, links=_links(people))


def _links(people: list[str]) -> tuple:
    return tuple(person_link(slug, slug.title(), bucket="family") for slug in people)
