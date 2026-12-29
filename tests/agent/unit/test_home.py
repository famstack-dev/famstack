"""The home tells what a turn did once the turn is over, also a slow one.

The benchmark scores a turn from the home after it. A state read too early
would show a change that is only half done.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

from .home import direct_room, running_home
from .home_seed import list_page, person_page, with_dates

FILES = {"family/people/homer.md": person_page("homer"),
         "family/lists/groceries.md": list_page("groceries", "Groceries", "Milch", "Brot")}


async def test_a_turn_in_the_background_is_seen_with_its_change_and_its_answer(tmp_path, model_server):
    """Given a turn that moves to the background at once, then its end counts."""
    model_server.calls(("change_list", {"action": "tick", "list": "groceries", "items": ["Milch"]}))
    model_server.answers("Milch ist abgehakt.")

    async with running_home(tmp_path, FILES, model_url=model_server.url) as home:
        home.bot.bot.agent.promotion.after = 0
        before, after, record = await home.turn("homer", direct_room("homer"), "Milch gekauft")

    assert not before["lists"]["groceries"]["Milch"]["ticked"]
    assert after["lists"]["groceries"]["Milch"]["ticked"]
    assert record["answer"].startswith("Milch ist abgehakt.")


def test_a_weekday_in_a_message_is_never_today():
    """"On Wednesday", said on a Wednesday, can mean today. Three days ahead has one meaning."""
    said, day = with_dates(["Am {in3_weekday}", "{in3}"])

    due = date.fromisoformat(day)
    assert (due - datetime.now(timezone.utc).date()).days == 3
    names = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag")
    assert said == f"Am {names[due.weekday()]}"
