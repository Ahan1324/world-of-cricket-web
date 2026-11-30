"""
Fixtures for every match in the world, standings and playoff resolution.

world.fixtures = {id: fixture}. A fixture:
  id, comp (competition id), rules (format rules id), stage, group, home, away, date {season, week, day},
  days (match length), source {kind: tour | icc | league | domestic, id}, status scheduled | played,
  country (host country), venue (ground id, engine/venues.py; set once the home side is known),
  result (summary) -- full scorecards live in world.cards[id]

Sources:
  tours     every match date of the published FTP (bilateral series, tri-series with a final)
  icc       ICC events as they are played: fields, groups, second stages, knockouts (engine/icc.py)
  league    franchise league editions (world.leagues) incl. their playoffs
  domestic  each board's first-class / List A / T20 competitions, round robin in each competition's
            window (domestic.json windows), List A and T20 finish with semi-finals and a final;
            first-class is decided on the table
Placeholder teams ("1st", "A1", "Winner Q1", "Finalist 1") are resolved from standings and results
just before the match is played.
"""
from __future__ import annotations

import re
from collections import defaultdict

from . import icc as ICC
from . import leagues as LG
from . import match_rules as MR
from . import venues as V
from .dates import d_abs, day_of

STAGE_SHORT = {"Qualifier 1": "Q1", "Qualifier 2": "Q2", "Semi-final 1": "SF1", "Semi-final 2": "SF2",
               "Eliminator": "Eliminator", "Final": "Final", "Quarter-final 1": "QF1", "Quarter-final 2": "QF2",
               "Quarter-final 3": "QF3", "Quarter-final 4": "QF4"}
POINTS = {"t20": (2, 1, 0), "hundred": (2, 1, 0), "odi": (2, 1, 0), "test": (12, 4, 0), "first_class": (16, 8, 0)}


def match_days(world, rules_id: str) -> int:
    return world.rules[rules_id]["days"]


def _fx(fid, comp, rules, stage, home, away, date, source_kind, source_id, days, group=None, country=None):
    return dict(id=fid, comp=comp, rules=rules, stage=stage, group=group, home=home, away=away, date=date, days=days,
                source={"kind": source_kind, "id": source_id}, status="scheduled", result=None, country=country)


def tour_fixtures(world, horizon_lo: int, horizon_hi: int) -> list[dict]:
    out = []
    for ftp in world.ftp.get("cycles", {}).values():
        for t in ftp["tours"]:
            for s in t["series"]:
                fmt = s["format"]
                for i, m in enumerate(s["match_dates"]):
                    d = d_abs(m["date"])
                    if not horizon_lo <= d < horizon_hi:
                        continue
                    if t["kind"] == "tri_series":
                        a, b = m["teams"]
                        stage = "Final" if a.startswith("Finalist") else f"Match {i + 1}"
                    else:
                        a, b = t["host"], t["teams"][1]
                        stage = f"{ {'test': 'Test', 'odi': 'ODI', 't20': 'T20I'}[fmt]} {i + 1}"
                    rules = MR.t20_format(world, "intl-t20") if fmt == "t20" else fmt     # the ICC may play T20Is as 100 balls
                    fx = _fx(f"{t['id']}-{fmt}{i + 1}", f"intl-{fmt}", rules, stage, a, b, m["date"], "tour", t["id"],
                             match_days(world, fmt), country=t.get("venue"))
                    if t.get("pathway"):                     # World Cup League 2 / Challenge League (engine/ftp/pathway.py)
                        fx["pathway"] = f"{t['pathway']}-{t['edition']}"
                        if t.get("list_a"):
                            fx["list_a"] = True             # Challenge League: List A, not an ODI for the ranking
                    out.append(fx)
    return out


def league_country(world, lg: str) -> str:
    """Where a franchise league is played: its configured country, else its home board's."""
    d = world.ftp_config["leagues"][lg]
    return d.get("country") or world.teams[d["home_board"]].name


def league_fixtures(world, ed: dict) -> list[dict]:
    lg = ed["league"]
    rules = world.competitions[lg].format
    country = league_country(world, lg)
    return [_fx(f"{ed['id']}-{i + 1:03d}", lg, rules, m["stage"], m["home"], m["away"], m["date"], "league", ed["id"], 1,
                country=country) for i, m in enumerate(ed["matches"])]


DOM_DAYS = {"fc": (1,), "la": (5, 6, 7), "t20": (5, 6, 7)}      # first-class Mon-Thu, one-day cricket Fri-Sun


def window_weeks(window, season: int) -> list[tuple[int, int]]:
    """(season, week) of a competition window [first, last] in calendar weeks, for the edition starting in season;
    first > last wraps into the next calendar year."""
    a, z = window
    if a <= z:
        return [(season, w) for w in range(a, z + 1)]
    return [(season, w) for w in range(a, 53)] + [(season + 1, w) for w in range(1, z + 1)]


def default_window(world, b: str, k: str) -> list[int]:
    """A competition without set dates: the board's home season (the first block)."""
    hs = world.ftp_config["boards"].get(b, {}).get("home_seasons") or [[14, 38]]
    return list(hs[0])


def home_league_weeks(world, b: str) -> set[tuple[int, int]]:
    """(season, week) of the board's own franchise league in every published cycle: domestic cricket pauses for it."""
    out = set()
    for ftp in world.ftp.get("cycles", {}).values():
        for lg, rows in ftp.get("league_windows", {}).items():
            if world.ftp_config["leagues"][lg]["home_board"] != b:
                continue
            for r in rows:
                for k in range(r["weeks"] + 1):
                    i = r["start"]["week"] - 1 + k
                    out.add((r["start"]["season"] + i // 52, i % 52 + 1))
    return out


def domestic_rounds(clubs: list[str], per_team: int) -> list[list[tuple[str, str]]]:
    """The league's matches in rounds (greedy: nobody twice in a round)."""
    rounds = []
    for h, a in LG.league_pairings(clubs, per_team):
        for r in rounds:
            if h not in r["t"] and a not in r["t"]:
                r["m"].append((h, a)); r["t"].update((h, a))
                break
        else:
            rounds.append({"m": [(h, a)], "t": {h, a}})
    return [r["m"] for r in rounds]


def weeks_needed(k: str, n_rounds: int, knockout: bool) -> int:
    return n_rounds if k == "fc" else -(-n_rounds // len(DOM_DAYS[k])) + (1 if knockout else 0)


def domestic_fixtures(world, season: int) -> list[dict]:
    """Each board's competitions for their editions starting in this calendar year, in their windows
    (domestic.json windows): league rounds spread evenly over the weeks, no club twice on a day, knockouts in the
    last week. A window that loses too many weeks to the home franchise league plays through it."""
    dom = world.lifecycle_config.get("domestic", {})
    out = []
    for b, d in dom.items():
        if b not in world.teams or b not in world.ftp_config["boards"] or b.startswith("_"):
            continue
        from .market.free_agency import clubs_of
        clubs = clubs_of(world, b)
        if len(clubs) < 2:
            continue
        busy = defaultdict(set)                                  # (season, week) -> {(club, day)}
        league = home_league_weeks(world, b)
        plans = []
        for k in ("fc", "la", "t20"):
            per_team = d["matches"].get(k, 0)
            if per_team <= 0 or f"dom-{b}-{k}" not in world.competitions:
                continue
            rounds = domestic_rounds(clubs, min(per_team, 2 * (len(clubs) - 1)))
            finals = d.get("finals", {}).get(k, "semis") if k != "fc" else "none"
            ko = finals != "none" and len(clubs) >= (4 if finals == "semis" else 2)
            weeks = window_weeks(d.get("windows", {}).get(k) or default_window(world, b, k), season)
            free = [w for w in weeks if w not in league]
            if len(free) < weeks_needed(k, len(rounds), ko):
                free = weeks
            span, ko_week = (free[:-1], free[-1]) if ko and len(free) > 1 else (free, None)
            if ko_week:                                          # the finals week is kept clear of other one-day rounds
                busy[ko_week] |= {(t, dy) for t in clubs for dy in DOM_DAYS[k]}
            plans.append((k, rounds, finals, span, ko_week))
        for k, rounds, finals, span, ko_week in plans:
            comp = f"dom-{b}-{k}"
            rules = {"fc": "first_class", "la": "odi", "t20": MR.t20_format(world, f"dom-{b}-t20")}[k]
            sid = f"{comp}-{season}"
            days = match_days(world, rules)
            slots = [(w, dy) for w in span for dy in DOM_DAYS[k]]
            for ri, r in enumerate(rounds):
                teams = {x for m in r for x in m}
                start = ri * len(slots) // max(1, len(rounds))
                cand = slots[start:] + slots[:start]
                w, dy = next(((w, dy) for w, dy in cand
                              if not any((t, dy + j) in busy[w] for t in teams for j in range(days if k == "fc" else 1))), cand[0])
                for t in teams:
                    for j in range(days if k == "fc" else 1):
                        busy[w].add((t, dy + j))
                for mi, (h, a) in enumerate(r):
                    out.append(_fx(f"{sid}-r{ri + 1:02d}-{mi + 1}", comp, rules, "League", h, a,
                                   {"season": w[0], "week": w[1], "day": dy}, "domestic", sid, days, country=world.teams[b].name))
            if ko_week:
                wk = {"season": ko_week[0], "week": ko_week[1]}
                if finals == "semis":
                    for j, (st, h, a) in enumerate([("Semi-final 1", "1st", "4th"), ("Semi-final 2", "2nd", "3rd")]):
                        out.append(_fx(f"{sid}-sf{j + 1}", comp, rules, st, h, a, dict(wk, day=5 + j),
                                       "domestic", sid, 1, country=world.teams[b].name))
                fa, fb = ("Winner SF1", "Winner SF2") if finals == "semis" else ("1st", "2nd")
                out.append(_fx(f"{sid}-final", comp, rules, "Final", fa, fb, dict(wk, day=7), "domestic", sid, 1,
                               country=world.teams[b].name))
    for f in out:
        V.place(world, f)
    return out


def sync(world, now_week: int, ahead_weeks: int = 2) -> int:
    """Adds fixtures from all sources dated in [now, now + ahead). Returns how many were added."""
    lo, hi = now_week * 7, (now_week + ahead_weeks) * 7
    new = tour_fixtures(world, lo, hi)
    for ftp in world.ftp.get("cycles", {}).values():
        for e in ftp["events"]:
            if e["reservation"] == "hard" or e["event"] == "wtc_final":
                if lo <= d_abs(e["start"]) < hi and not any(f.startswith(e["id"] + "-") for f in world.fixtures):
                    new += ICC.fixtures(world, e)
    for ed in world.leagues.values():
        if d_abs(ed["start"]) < hi and d_abs(ed["end"]) >= lo:
            new += [f for f in league_fixtures(world, ed) if d_abs(f["date"]) >= lo]
    n = 0
    for f in new:
        if f["id"] not in world.fixtures:
            V.place(world, f)
            world.fixtures[f["id"]] = f
            n += 1
    return n


# ── standings and placeholders ───────────────────────────────────────────────
def standings(world, source_id: str, group: str | None = None, stage: str = "League") -> list[dict]:
    return table_of([f for f in world.fixtures.values() if f["source"]["id"] == source_id
                     and not (group and f.get("group") != group)
                     and (f["stage"] == stage or f["stage"].startswith("Group") or f["stage"].startswith("Match")
                          or f["stage"].startswith(("Test", "ODI", "T20I")))])


def table_of(fixtures) -> list[dict]:
    """A points table from these fixtures: points, then net run rate."""
    rows = defaultdict(lambda: dict(team=None, p=0, w=0, l=0, t=0, d=0, pts=0, rf=0, bf=0, ra=0, ba=0))
    for f in fixtures:
        for t in (f["home"], f["away"]):
            rows[t]["team"] = t
        r = f.get("result")
        if not r:
            continue
        win = POINTS.get(f["rules"], (2, 1, 0))
        h, a = rows[f["home"]], rows[f["away"]]
        for x in (h, a):
            x["p"] += 1
        if r["winner"] is None:
            for x in (h, a):
                if r["type"] == "draw":
                    x["d"] += 1
                else:
                    x["t"] += 1
                x["pts"] += win[1]
        else:
            wv, lv = (h, a) if r["winner"] == f["home"] else (a, h)
            wv["w"] += 1; lv["l"] += 1; wv["pts"] += win[0]
        for inn in r.get("innings_summary", []) if r["type"] != "abandoned" else ():     # no result: not in the run rate
            side = rows[inn["team"]]
            opp = a if inn["team"] == f["home"] else h
            balls = inn["balls"] if inn["wkts"] < 10 else r.get("max_balls", inn["balls"])
            side["rf"] += inn["runs"]; side["bf"] += balls
            opp["ra"] += inn["runs"]; opp["ba"] += balls
    out = [r for r in rows.values() if r["team"]]
    for r in out:
        r["nrr"] = round((r["rf"] / max(1, r["bf"]) - r["ra"] / max(1, r["ba"])) * 6, 3)
    out.sort(key=lambda r: (-r["pts"], -r["nrr"], r["team"]))
    return out


def _winner(world, source_id, short, loser=False):
    stage = next((k for k, v in STAGE_SHORT.items() if v == short), short)
    f = next((x for x in world.fixtures.values() if x["source"]["id"] == source_id and x["stage"] == stage), None)
    if not f or not f.get("result"):
        return None
    w = f["result"]["winner"] or f["result"].get("tiebreak") or f["home"]
    return (f["away"] if w == f["home"] else f["home"]) if loser else w


def resolve(world, f: dict) -> bool:
    """Fills placeholder teams. False if they can't be resolved yet."""
    if f["source"]["kind"] == "icc":
        return ICC.resolve(world, f)
    sid = f["source"]["id"]
    for side in ("home", "away"):
        t = f[side]
        if t in world.teams:
            continue
        m = re.match(r"^(1st|2nd|3rd|4th)$", t)
        g = re.match(r"^([AB])([1-4])$", t)
        wl = re.match(r"^(Winner|Loser) (.+)$", t)
        fin = re.match(r"^Finalist ([12])$", t)
        team = None
        if m:
            tab = standings(world, sid)
            i = ["1st", "2nd", "3rd", "4th"].index(t)
            team = tab[i]["team"] if len(tab) > i else None
        elif g:
            tab = standings(world, sid, group=g.group(1))
            i = int(g.group(2)) - 1
            team = tab[i]["team"] if len(tab) > i else None
        elif wl:
            team = _winner(world, sid, wl.group(2), loser=wl.group(1) == "Loser")
        elif fin:
            tab = standings(world, sid)
            i = int(fin.group(1)) - 1
            team = tab[i]["team"] if len(tab) > i else None
        if team is None:
            return False
        f[side] = team
    return f["home"] != f["away"]

