"""The pages a home starts with: its people, its lists and the dates around the household's day.

    files = {"family/people/homer.md": person_page("homer"),
             "family/lists/groceries.md": list_page("groceries", "Groceries", "Milch", "Brot")}
    with_dates({"due": "{tomorrow}"})       # {"due": "2027-01-05"}, on the day before

`running_home` (`home`) puts the files into the memory of a home.
"""

from collections.abc import Mapping, Sequence
from datetime import timedelta, timezone
from typing import Any

from stack import clock
from stack.lists import Item, format_item, list_path

__all__ = ["list_page", "person_page", "with_dates"]

WEEKDAYS = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag")


def person_page(slug: str, *aliases: str) -> str:
    """The card of one of the Simpsons, whose account is `slug`. `aliases` are other names for them."""
    return (f"---\ntype: person\ncard_id: person-{slug}\ntitle: {slug.title()} Simpson\n"
            f"account: {slug}\n" + (f"aliases: [{', '.join(aliases)}]\n" if aliases else "")
            + f"---\n\n# {slug.title()} Simpson\n")


def list_page(slug: str, title: str, *items: str | Item, kind: str = "",
              sections: Mapping[str, Sequence[str | Item]] | None = None) -> str:
    """A list of the family with `items`, then the items of each of `sections`.

    A text is an open item. An `Item` can be ticked, and have people and a date.
    """
    def lines(entries: Sequence[str | Item]) -> str:
        return "".join(format_item(entry if isinstance(entry, Item) else Item(entry),
                                   path=list_path(slug, bucket="family")) + "\n"
                       for entry in entries)

    return (f"---\ntype: list\ncard_id: list-{slug}\ntitle: {title}\n"
            + (f"kind: {kind}\n" if kind else "") + "---\n\n" + lines(items)
            + "".join(f"\n## {heading}\n\n{lines(names)}"
                      for heading, names in (sections or {}).items()))


def with_dates(value: Any) -> Any:
    """`value` with the dates for {tomorrow}, {in3}, {in7}, {monday} and {wednesday}.

    `{in3_weekday}` is the German name of the day {in3}. A message can use it,
    because it never names today. It fills every text in a dict or a list. A weekday is the next one after
    today. Today is the household's day (`stack.clock`) in UTC,
    the home's zone.
    """
    if isinstance(value, dict):
        return {key: with_dates(part) for key, part in value.items()}
    if isinstance(value, list):
        return [with_dates(part) for part in value]
    if not isinstance(value, str):
        return value
    today = clock.now().astimezone(timezone.utc).date()
    ahead = {"tomorrow": 1, "in3": 3, "in7": 7, "monday": 7 - today.weekday(),
             "wednesday": (2 - today.weekday()) % 7 or 7}
    value = value.replace("{in3_weekday}", WEEKDAYS[(today.weekday() + 3) % 7])
    for name, days in ahead.items():
        value = value.replace(f"{{{name}}}", (today + timedelta(days=days)).isoformat())
    return value
