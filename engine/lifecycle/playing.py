"""
Playing time for a season: who played how much cricket, in which format, at what level.

Until the match engine plays every fixture, this estimates it from the published schedule:
  international  the board's matches that season in the FTP (bilaterals + hard ICC events);
                 its XI per format = top bowlers + top batters of the eligible national players
                 by current public rating, then fringe and squad players get a few games
  franchise      the team's matches in that season's league edition; the same XI rule inside the
                 franchise squad; availability from the edition's NOC outcome
  domestic       the club's first-class / List A / T20 programme (domestic.json); the same XI
                 rule inside the club; regular internationals miss most of it
The record per player feeds the season update: matches and balls per skill format (first-class
-> test, List A -> odi, Hundred -> t20 at 100/120 balls) and development exposure.
Replace with real match records once matches are simulated.
"""
from __future__ import annotations

import re
from collections import defaultdict

from ..dates import d_abs

FMT_OF = {"fc": "test", "la": "odi", "t20": "t20"}


def _rate(p, f, side):
    s = p.skills.get(f, {})
    if side == "bat":
        return s.get("ability", [0, 0])[1]
    v = [s[a][1] for a in ("attack", "control") if a in s]
    return sum(v) / len(v) if v else 0.0


def selection_shares(players, f, cfg) -> dict:
    """Share of the team's matches each player plays in format f."""
    S = cfg["selection"]
    bowlers = sorted((p for p in players if p.bowl_type in ("pace", "spin")), key=lambda p: (-_rate(p, f, "bowl"), p.id))
    xi = bowlers[:S["bowlers"]]
    rest = sorted((p for p in players if p not in xi), key=lambda p: (-_rate(p, f, "bat"), p.id))
    xi += rest[:S["batters"]]
    out = {p.id: S["regular_share"] for p in xi}
    fringe = bowlers[S["bowlers"]:S["bowlers"] + S["fringe_each"]] + \
        [p for p in rest[S["batters"]:] if p not in bowlers][:S["fringe_each"]]
    for p in fringe:
        out.setdefault(p.id, S["fringe_share"])
    others = sorted((p for p in players if p.id not in out), key=lambda p: (-max(_rate(p, f, "bat"), _rate(p, f, "bowl")), p.id))
    for p in others[:S["squad_extra"]]:
        out[p.id] = S["squad_share"]
    return out


def national_matches(world, board: str, season: int) -> dict:
    """{fmt: matches} for the board in the season, from the published FTP."""
    out = defaultdict(float)
    for ftp in world.ftp.get("cycles", {}).values():
        for t in ftp["tours"]:
            if board in t["teams"]:
                for s in t["series"]:
                    for m in s["match_dates"]:
                        if m["date"]["season"] == season:
                            out[s["format"]] += 1 if t["kind"] == "bilateral" else 2 / 3
        for e in ftp["events"]:
            if board in (e.get("field") or e["participants"]) and e["reservation"] == "hard" and e["start"]["season"] == season:
                out["t20" if e["format"] == "t20" else e["format"]] += 2 * e["weeks"]
    return dict(out)


def season_playing(world, L, cfg, dom_cfg, season: int) -> dict:
    bpm = cfg["balls_per_match"]
    lv = cfg["levels"]
    rec: dict = {}

    def add2(pid, f, matches):
        if matches > 0:
            r = rec.setdefault(pid, {"m": defaultdict(float), "bat": defaultdict(float), "bowl": defaultdict(float), "lvl": 0.0,
                                     "m2": defaultdict(float)})
            r["m2"][f] += matches
            r["lvl"] += matches * lv["second_xi"]

    def add(pid, f, matches, level, scale=1.0):
        if matches <= 0:
            return
        p = world.players[pid]
        r = rec.setdefault(pid, {"m": defaultdict(float), "bat": defaultdict(float), "bowl": defaultdict(float), "lvl": 0.0,
                                 "m2": defaultdict(float)})
        r["m"][f] += matches
        pos = str({"top": 0, "middle": 1, "lower": 2}.get(p.position, 3))
        r["bat"][f] += matches * bpm["bat"][pos][f] * scale
        if p.bowl_type in ("pace", "spin"):
            r["bowl"][f] += matches * bpm["bowl"][f] * scale
        r["lvl"] += matches * level

    active = {k: p for k, p in world.players.items() if not p.retired}
    by_team = defaultdict(list)
    for r in world.registrations:
        if r.player in active:
            by_team[r.team].append(active[r.player])
    intl_share = defaultdict(float)
    # international
    for b, team in world.teams.items():
        if team.kind != "national":
            continue
        squad = [p for p in by_team[b] if not p.franchise_only]
        for f, n in national_matches(world, b, season).items():
            for pid, sh in selection_shares([p for p in squad if p.plays(f, intl=True)], f, cfg).items():
                add(pid, f, n * sh, lv["international"])
                intl_share[pid] = max(intl_share[pid], sh)
    # franchise leagues
    for eid, ed in world.leagues.items():
        if ed["season"] != season:
            continue
        scale = 100 / 120 if world.competitions[ed["league"]].format == "hundred" else 1.0
        level = lv["ipl"] if ed["league"] == "ipl" else lv["franchise"]
        noc = {r["player"]: r for r in (ed.get("noc") or [])}
        days = max(1, d_abs(ed["end"]) - d_abs(ed["start"]) + 1)
        for tid in world.competitions[ed["league"]].teams:
            games = sum(1 for m in ed["matches"] if tid in (m["home"], m["away"])) + 1
            squad = by_team[tid]
            for pid, sh in selection_shares(squad, "t20", cfg).items():
                r = noc.get(pid, {"status": "free", "clash_days": 0})
                avail = {"refused": 0.0, "quit_international": 0.0}.get(r["status"], 1.0)
                if r["status"] in ("partial", "home_national_duty"):
                    avail = max(0.0, 1 - r["clash_days"] / days)
                add(pid, "t20", games * sh * avail, level, scale)
    # domestic
    absent = cfg["selection"]["domestic_absence_if_international"]
    for b, d in dom_cfg.items():
        if b.startswith("_"):
            continue
        for club in d["clubs"]:
            tid = club_id(b, club)
            squad = by_team.get(tid, [])
            for k, nm in d["matches"].items():
                if nm <= 0:
                    continue
                f = FMT_OF[k]
                shares = selection_shares(squad, f, cfg)
                for p in squad:
                    sh = shares.get(p.id, 0.0)
                    add(p.id, f, nm * sh * (1 - absent * intl_share[p.id]), d["level"])
                    if intl_share[p.id] < 0.5:
                        add2(p.id, f, nm * (1 - sh) * cfg["second_xi_share"])
    out = {}
    for pid, r in rec.items():
        out[pid] = finish(r, cfg)
    return out


def finish(r, cfg) -> dict:
    """Record for the season update: matches played (m) and active matches incl. second XI (active)."""
    tot = sum(r["m"].values())
    m2 = r.get("m2", {})
    act = tot + sum(m2.values())
    vol = min(1.0, act / cfg["full_season_total"])
    return {"m": dict(r["m"]), "active": {f: r["m"].get(f, 0) + m2.get(f, 0) for f in set(r["m"]) | set(m2)},
            "bat": dict(r["bat"]), "bowl": dict(r["bowl"]), "E": vol * (r["lvl"] / act if act else 0.0)}


def club_id(board: str, club: str) -> str:
    return f"dom-{board}-" + re.sub(r"[^a-z0-9]+", "-", club.lower()).strip("-")



def from_matches(world, cfg, records: dict) -> dict:
    """
    Season records from the matches actually simulated (world.meta["season_play"]: matches, balls
    faced / bowled per skill format and summed level), plus second-XI cricket for club players who
    missed their club's games and were not regular internationals.
    """
    dom = cfg["domestic"]
    out = {}
    club_of = {r.player: r.team for r in world.registrations if r.kind == "domestic"}
    prog = {}
    for b, d in dom.items():
        for club in d.get("clubs", []):
            prog[club_id(b, club)] = {FMT_OF[k]: n for k, n in d["matches"].items() if n > 0}
    for pid, p in world.players.items():
        if p.retired:
            continue
        r = records.get(pid, {"m": {}, "bat": {}, "bowl": {}, "lvl": 0.0})
        rr = {"m": defaultdict(float, r["m"]), "bat": dict(r["bat"]), "bowl": dict(r["bowl"]), "lvl": r["lvl"],
              "m2": defaultdict(float)}
        club = club_of.get(pid)
        intl = sum(r["m"].values())
        if club and club in prog and intl < cfg["full_season_total"] * 0.6:
            for f, n in prog[club].items():
                miss = max(0.0, n - rr["m"].get(f, 0))
                rr["m2"][f] += miss * cfg["second_xi_share"]
                rr["lvl"] += miss * cfg["second_xi_share"] * cfg["levels"]["second_xi"]
        if sum(rr["m"].values()) + sum(rr["m2"].values()) > 0:
            out[pid] = finish(rr, cfg)
    return out
