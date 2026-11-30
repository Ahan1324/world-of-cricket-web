"""
The associates' one-day pathway (settings pathway, data/ftp/settings.json): World Cup League 2 and the Challenge League.

League 2 (wcl2): the associates with ODI status. Each cycle after its World Cup Qualifier they play rounds of ODI
tri-series (each pair twice in a round), the trio that has met least each time, hosts in turn, spread evenly over what
is left of the cycle (the FTP generator places them before the other bilaterals, engine/ftp/generator.py phase 1b).
The table (points, then net run rate) of a cycle's rounds sends its top `to_qualifier` sides to the next World Cup
Qualifier ahead of the ranking (engine/icc.py decide_field).
Challenge League (cl): the associates without ODI status play 50-over tri-series rounds (List A: not in the ODI
ranking), or two-match rounds when only two are left.
Review (engine/systems/ftp.py, the first week of a new cycle): the Challenge League's top `promote` gain ODI status
and join League 2; while League 2 has more than max_teams its bottom sides lose ODI status and drop down. So cricket
grows: League 2 takes the Challenge League's winners until it reaches max_teams. The new cycle's unplayed rounds are
drawn again for the new members (engine/ftp/amend.py).

world.ftp["pathway"] = {"results": {"<league>-<cycle>": {fixture id: result}}, "reviews": [...]}: the results are kept
as they are played (old fixtures are pruned from the world after a season; a league runs for most of a cycle).
"""
from __future__ import annotations

import itertools

LEAGUES = ("wcl2", "cl")


def P(world) -> dict:
    return world.ftp_config["settings"].get("pathway") or {}


def state(world) -> dict:
    return world.ftp.setdefault("pathway", {})


def members(world, lid: str) -> list[str]:
    """League 2: the associates with ODI status; the Challenge League: those without."""
    B = world.ftp_config["boards"]
    odi = lid == "wcl2"
    return sorted(b for b, d in B.items() if b in world.teams and d.get("associate")
                  and ("odi" in d.get("formats", ("test", "odi", "t20"))) == odi)


def draw_rounds(teams: list[str], n: int) -> list[tuple]:
    """n rounds: the trio (or pair, with two sides) that has played least and met least, in a fixed order."""
    teams = sorted(teams)
    size = 3 if len(teams) >= 3 else 2
    if len(teams) < 2 or n <= 0:
        return []
    apps = {t: 0 for t in teams}
    met: dict = {}
    out = []
    for _ in range(n):
        best = min(itertools.combinations(teams, size),
                   key=lambda c: (sum(apps[t] for t in c), sum(met.get(p, 0) ** 2 for p in itertools.combinations(c, 2)), c))
        for t in best:
            apps[t] += 1
        for p in itertools.combinations(best, 2):
            met[p] = met.get(p, 0) + 1
        out.append(best)
    return out


def round_matches(teams) -> list[tuple[str, str]]:
    """A round's matches: every pair twice, the second leg reversed."""
    pairs = list(itertools.combinations(teams, 2))
    return pairs + [(b, a) for a, b in pairs]


def round_days(world, teams) -> int:
    T = P(world)
    n = len(round_matches(teams))
    return n + (n - 1) * T.get("days_between_matches", 1)


def rounds_wanted(world, lid: str, teams: list[str]) -> int:
    cfg = P(world).get(lid, {})
    if len(teams) < 2:
        return 0
    size = min(3, len(teams))
    return max(1, round(cfg.get("rounds_per_team", 6) * len(teams) / size))


def edition_of(tour: dict) -> str | None:
    return f"{tour['pathway']}-{tour['edition']}" if tour.get("pathway") else None


# ── results and tables ───────────────────────────────────────────────────────
def note_results(world) -> None:
    """Keeps every played pathway match (called weekly, before old fixtures are pruned)."""
    res = state(world).setdefault("results", {})
    for f in world.fixtures.values():
        ed = f.get("pathway")
        if not ed or f["status"] != "played" or not f.get("result"):
            continue
        book = res.setdefault(ed, {})
        if f["id"] in book:
            continue
        r = f["result"]
        book[f["id"]] = dict(home=f["home"], away=f["away"], rules=f["rules"], result=dict(
            winner=r.get("winner"), type=r.get("type"), max_balls=r.get("max_balls"),
            innings_summary=[{k: i[k] for k in ("team", "runs", "balls", "wkts")} for i in r.get("innings_summary", [])]))


def table(world, lid: str, cycle: int) -> list[dict]:
    """The league's table for one cycle's edition (every member listed, played or not)."""
    from ..fixtures import table_of
    note_results(world)
    rows = table_of(list(state(world).get("results", {}).get(f"{lid}-{cycle}", {}).values()))
    teams = {x for c in world.ftp.get("cycles", {}).values() for t in c["tours"] if t.get("pathway") == lid
             and t.get("edition") == cycle for x in t["teams"]}
    have = {r["team"] for r in rows}
    rows += [dict(team=t, p=0, w=0, l=0, t=0, d=0, pts=0, nrr=0.0) for t in sorted(teams - have)]
    return rows


def qualifiers(world, event: str, season: int) -> list[str]:
    """League 2's sides sure of a place in this edition of the Qualifier: the top of the edition the cycle before."""
    from . import cycle_of
    for lid in LEAGUES:
        cfg = P(world).get(lid, {})
        if cfg.get("feeds") != event or "origin" not in world.ftp:
            continue
        prev = cycle_of(world, season) - world.ftp_config["settings"]["cycle_years"]
        rows = [r for r in table(world, lid, prev) if r["p"] > 0]
        return [r["team"] for r in rows][:cfg.get("to_qualifier", 0)]
    return []


# ── the review ───────────────────────────────────────────────────────────────
def set_odi_status(world, b: str, on: bool) -> None:
    B = world.ftp_config["boards"][b]
    fm = [f for f in ("test", "odi", "t20") if f in B.get("formats", ("test", "odi", "t20")) or (on and f == "odi")]
    B["formats"] = fm if on else [f for f in fm if f != "odi"]
    t = world.teams[b]
    comp = world.competitions.get("intl-odi")
    if on:
        if comp is not None and b not in comp.teams:
            comp.teams.append(b)
        if "intl-odi" not in t.competitions:
            t.competitions.append("intl-odi")
    else:
        if comp is not None and b in comp.teams:
            comp.teams.remove(b)
        if "intl-odi" in t.competitions:
            t.competitions.remove("intl-odi")


def review(world, cycle: int) -> list[dict]:
    """At the end of the cycle's editions: promotion to League 2 and, past its size, relegation. -> the changes."""
    T = P(world)
    if not T:
        return []
    done = state(world).setdefault("reviewed", [])
    if cycle in done:
        return []
    done.append(cycle)
    out = []
    cl = [r for r in table(world, "cl", cycle) if r["p"] > 0 and r["team"] in members(world, "cl")]
    for r in cl[:T.get("cl", {}).get("promote", 1)]:
        set_odi_status(world, r["team"], True)
        out.append(dict(team=r["team"], change="promoted", league="wcl2", cycle=cycle))
    cap = T.get("wcl2", {}).get("max_teams", 99)
    now = members(world, "wcl2")
    if len(now) > cap:
        promoted = {x["team"] for x in out}
        played = {r["team"]: i for i, r in enumerate(table(world, "wcl2", cycle)) if r["p"] > 0}
        order = sorted((b for b in now if b not in promoted), key=lambda b: (-played.get(b, 10 ** 6), b))
        for b in order[:len(now) - cap]:                           # the bottom of the table (no record: first down)
            set_odi_status(world, b, False)
            out.append(dict(team=b, change="relegated", league="cl", cycle=cycle))
    state(world).setdefault("reviews", []).append(dict(cycle=cycle, changes=out))
    return out
