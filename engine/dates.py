"""
Absolute week / day numbering. A date's `season` is the calendar year: 52 weeks of 7 days, week 1 from 1 January,
day 1 = Monday. abs_week(season, week) and abs_day(...) are comparable across years.

The cricket season runs from SEASON_START (early March, a fortnight before the IPL) to the end of February: the
IPL, the English summer, the subcontinent and the Australian summer. It is named for the year it starts in, so
January and February close the season before. Fixtures, league editions and FTP windows keep calendar weeks; the
yearly cycle (season end and start, contracts, budgets, the board's verdict, aging) runs on season_of. The first
season starts with the game, whenever that is in the year.
"""
from __future__ import annotations

WPY, DPW = 52, 7
SEASON_START = 10       # 5 March; the IPL starts in week 12 (data/ftp/leagues.json)


def season_of(season: int, week: int) -> int:
    """The cricket season a calendar week belongs to."""
    return season if week >= SEASON_START else season - 1


def season_week(week: int) -> int:
    """The week of the cricket season, 1 .. 52."""
    return (week - SEASON_START) % WPY + 1


def season_weeks_left(week: int) -> int:
    """Weeks left in the cricket season, this one included (52 in its first week, 1 in its last)."""
    return WPY - season_week(week) + 1


def abs_week(season: int, week: int) -> int:
    return season * WPY + week - 1


def abs_day(season: int, week: int, day: int = 1) -> int:
    return abs_week(season, week) * DPW + day - 1


def week_of(abs_w: int) -> dict:
    s, w = divmod(abs_w, WPY)
    return {"season": s, "week": w + 1}


def day_of(abs_d: int) -> dict:
    w, d = divmod(abs_d, DPW)
    return dict(week_of(w), day=d + 1)


def d_abs(d: dict) -> int:
    """Absolute day of a {season, week[, day]} dict."""
    return abs_day(d["season"], d["week"], d.get("day", 1))


def w_abs(d: dict) -> int:
    return abs_week(d["season"], d["week"])
