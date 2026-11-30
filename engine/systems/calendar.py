"""Calendar: moves the date on one day and announces the cricket season's boundaries (engine/dates.py)."""
from __future__ import annotations

from ..events import Event
from ..model import DAYS_PER_WEEK


class CalendarSystem:
    name = "calendar"

    def on_day_end(self, world, ctx) -> None:
        old = world.date
        if old.season_last_week and old.day == DAYS_PER_WEEK:
            ctx.events.append(Event("season_end", old.season, old.week, data=dict(season=old.cricket_season)))
        world.date = old.next()
        if world.date.season_first_week and world.date.day == 1:
            ctx.events.append(Event("season_start", world.date.season, world.date.week,
                                    data=dict(season=world.date.cricket_season)))
