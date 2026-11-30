"""
Franchise league editions: fixtures, length and window.

An edition of league L in season s starts in week leagues[L].start_week of s (BBL: the edition
named 2027 starts in week 50 of 2027 and runs into 2028). The FTP generator plans each
edition's window (plan_windows): it may shift by up to flex_weeks so that it does not sit on an
ICC event that takes the league's players. Fixtures are deterministic (circle-method round
robin, greedy day assignment), so the planned length and the final fixture list always agree.
"""
from __future__ import annotations

import math

from .dates import DPW, WPY, abs_day, day_of

PLAYOFFS = {
    "page4": [("Qualifier 1", "1st", "2nd", 2), ("Eliminator", "3rd", "4th", 1),
              ("Qualifier 2", "Loser Q1", "Winner Eliminator", 2), ("Final", "Winner Q1", "Winner Q2", 2)],
    "top3": [("Eliminator", "2nd", "3rd", 2), ("Final", "1st", "Winner Eliminator", 2)],
    "semis": [("Semi-final 1", "1st", "4th", 2), ("Semi-final 2", "2nd", "3rd", 1), ("Final", "Winner SF1", "Winner SF2", 2)],
}


def round_robin(teams: list[str]) -> list[list[tuple[str, str]]]:
    """Double round robin by the circle method: rounds of (home, away), home/away swapped in leg 2."""
    t = list(teams) + ([None] if len(teams) % 2 else [])
    n, rounds = len(t), []
    for r in range(n - 1):
        pairs = []
        for i in range(n // 2):
            a, b = t[i], t[n - 1 - i]
            if a is not None and b is not None:
                pairs.append((a, b) if (r + i) % 2 == 0 else (b, a))
        rounds.append(pairs)
        t = [t[0]] + [t[-1]] + t[1:-1]
    return rounds + [[(b, a) for a, b in rnd] for rnd in rounds]


def league_pairings(teams: list[str], matches_per_team: int) -> list[tuple[str, str]]:
    """Rounds of the double round robin, in order, until every team has its matches."""
    count = {x: 0 for x in teams}
    out = []
    for rnd in round_robin(sorted(teams)):
        for h, a in rnd:
            if count[h] < matches_per_team and count[a] < matches_per_team:
                out.append((h, a))
                count[h] += 1
                count[a] += 1
        if min(count.values()) >= matches_per_team:
            break
    return out


def fixtures(cfg: dict, teams: list[str]) -> list[dict]:
    """Day offsets from the edition's first day: [{day, home, away, stage}]."""
    pend = league_pairings(teams, cfg["matches_per_team"])
    last = {x: -99 for x in teams}
    gap = cfg["min_rest_days"] + 1
    out, day = [], 0
    while pend:
        cap = cfg["matches_per_day"] + (1 if cfg.get("weekend_double_headers") and day % DPW in (5, 6) else 0)
        used = 0
        i = 0
        while i < len(pend) and used < cap:
            h, a = pend[i]
            if day - last[h] >= gap and day - last[a] >= gap:
                out.append(dict(day=day, home=h, away=a, stage="League"))
                last[h] = last[a] = day
                pend.pop(i)
                used += 1
            else:
                i += 1
        day += 1
    day = (out[-1]["day"] if out else 0) + 2
    for stage, h, a, step in PLAYOFFS[cfg["playoffs"]]:
        out.append(dict(day=day, home=h, away=a, stage=stage))
        day += step
    return out


def edition_length(world, lg: str) -> tuple[int, int]:
    """(days, weeks) an edition needs, from its fixture list."""
    fx = fixtures(world.ftp_config["leagues"][lg], world.competitions[lg].teams)
    days = fx[-1]["day"] + 1
    return days, math.ceil(days / DPW)


def active_leagues(world) -> list[str]:
    return [lg for lg in world.ftp_config["leagues"] if lg in world.competitions and world.competitions[lg].teams]


def plan_windows(world, cycle_start: int, years: int, events: list[dict]) -> dict:
    """
    Window of every edition touching the cycle. events: phase-0 ICC events with start as a week
    index relative to cycle_start. Cost of a shift = overlap weeks x players of the league whose
    national side is in the event + 0.5 per week of shift; the cheapest shift wins.
    → {league: [{season, start (cycle-relative week), weeks, days, shift, reason}]}
    """
    out = {}
    for lg in active_leagues(world):
        d = world.ftp_config["leagues"][lg]
        days, L = edition_length(world, lg)
        teams = set(world.competitions[lg].teams)
        players = [r.player for r in world.registrations if r.team in teams]
        nat_n: dict[str, int] = {}
        for p in players:
            t = world.national_team_of(p)
            if t:
                nat_n[t] = nat_n.get(t, 0) + 1
        hard = [e for e in events if e["reservation"] == "hard"]
        rows = []
        for season in range(cycle_start - 1, cycle_start + years):
            base = (season - cycle_start) * WPY + d["start_week"] - 1
            best = None
            for sh in range(-d["flex_weeks"], d["flex_weeks"] + 1):
                st = base + sh
                cost, why = 0.5 * abs(sh), []
                for e in hard:
                    ov = max(0, min(st + L, e["start"] + e["weeks"]) - max(st, e["start"]))
                    if ov:
                        n = sum(nat_n.get(b, 0) for b in e["participants"])
                        cost += ov * n
                        why.append(f"{e['name']} ({ov} wk, {n} players)")
                if best is None or cost < best[0] - 1e-9:
                    best = (cost, sh, why)
            cost, sh, why = best
            reason = ("moved %+d wk; still overlaps %s" % (sh, ", ".join(why)) if sh and why else
                      f"moved {sh:+d} wk to avoid ICC events" if sh else
                      ("overlaps " + ", ".join(why) + " (no cheaper slot)" if why else "base window"))
            rows.append(dict(season=season, start=base + sh, weeks=L, days=days, shift=sh, reason=reason))
        out[lg] = rows
    return out


def make_edition(world, lg: str, window: dict) -> dict:
    """Concrete edition from a published window (window['start'] = {season, week})."""
    cfg = world.ftp_config["leagues"][lg]
    first_day = abs_day(window["start"]["season"], window["start"]["week"])
    fx = fixtures(cfg, world.competitions[lg].teams)
    matches = [dict(date=day_of(first_day + m["day"]), home=m["home"], away=m["away"], stage=m["stage"]) for m in fx]
    return dict(id=f"{lg}-{window['season']}", league=lg, name=world.competitions[lg].name, season=window["season"],
                start=matches[0]["date"], end=matches[-1]["date"], weeks=window["weeks"], days=window["days"],
                shift=window["shift"], reason=window["reason"], matches=matches, noc=None)
