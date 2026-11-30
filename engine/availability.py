"""
Who wants a player when: national duty (from the published FTP) against franchise leagues (from
the league windows and the player's registrations). This is the conflict the market and selection
systems will settle; for now it is measured, so the FTP generator can be judged on how well it
protects the leagues.
"""
from __future__ import annotations

from .dates import d_abs, day_of, w_abs, week_of

def national_weeks(ftp: dict, team: str) -> set[tuple[int, int]]:
    """(season, week) pairs in which the national side has a series or a hard ICC event."""
    out = set()
    for t in ftp["tours"]:
        if team in t["teams"]:
            for s in t["series"]:
                for d in range(d_abs(s["start"]), d_abs(s["end"]) + 1):
                    x = day_of(d)
                    out.add((x["season"], x["week"]))
    for e in ftp["events"]:
        if team in (e.get("field") or e["participants"]) and e["reservation"] == "hard":
            for k in range(e["weeks"]):
                x = week_of(w_abs(e["start"]) + k)
                out.add((x["season"], x["week"]))
    return out


def league_weeks(ftp: dict, league: str) -> set[tuple[int, int]]:
    """(season, week) pairs of the league's planned editions in this FTP cycle."""
    out = set()
    for r in ftp.get("league_windows", {}).get(league, []):
        for k in range(r["weeks"]):
            i = r["start"]["week"] - 1 + k
            out.add((r["start"]["season"] + i // 52, i % 52 + 1))
    return out


def franchise_clashes(world, ftp: dict) -> list[dict]:
    """Every player whose national side plays during a league he is registered in."""
    nat = {t: national_weeks(ftp, t) for t in world.teams if world.teams[t].kind == "national"}
    lw = {lg: league_weeks(ftp, lg) for lg in ftp.get("league_windows", {})}
    out = []
    for p in sorted(world.players):
        team = world.national_team_of(p)
        if team is None:
            continue
        for r in world.registrations_of(p):
            if r.competition in lw:
                n = len(nat[team] & lw[r.competition])
                if n:
                    out.append(dict(player=p, national=team, league=r.competition, franchise=r.team, weeks=n))
    return out
