"""
Estimated Impact (CVAP) and Match Factor for the real season tables (Ranji, Duleep, VHT, SMAT, ... and Afghanistan's
international careers): they hold a season's totals but no match detail, so the numbers that need the match are
estimated from the totals, the way the matches that have both relate them. Fitted by tools/fit_estimates.py on the
real ball-by-ball records (data/stats/impact_estimates.json).

Limited overs: a season's Impact is linear in his runs, balls faced, dismissals and innings (bowling: balls, runs,
wickets, innings), plus the balls and dismissals priced at his competition-season's own rates: runs a ball and runs a
dismissal pooled over each team's top PER_TEAM batters by runs (bowling: bowlers by wickets). Each team's best few
are in every season table (they list the top 150), and the pool means the same in a 6-team competition as in a
38-team one. Fitted per level on real player-seasons; List A takes the ODI fit (real List A has no CVAP). A pool of
fewer than MIN_POOL players (a career table) takes the level's typical rates.
Multi-day: Match Factor's yardstick (the top-6 average) is a fitted ratio x the geometric mean of the
competition-season's pooled batting and bowling averages (within about 5% on real first-class seasons; either one
alone, with its own ratio, where the other is missing), else the level's typical one. Impact is then runs less dismissals x the yardstick,
and for bowlers wickets x the yardstick less runs conceded, as in the matches.
"""
from __future__ import annotations

from collections import defaultdict

PER_TEAM = 3
MIN_POOL = 12
FIT_LEVEL = {"t20": "t20", "t20i": "t20i", "odi": "odi", "lista": "odi"}
MULTI = ("test", "fc")


def pool(players, kind):
    """(runs a ball, runs a dismissal / wicket, players) of a competition-season's pool: each team's top PER_TEAM.
    players: [team, runs, balls, outs] (bat) or [team, balls, runs, wkts] (bowl) per player and team."""
    teams = defaultdict(list)
    for a in players:
        teams[a[0]].append(a[1:])
    top = [a for L in teams.values() for a in sorted(L, key=lambda a: -a[0 if kind == "bat" else 2])[:PER_TEAM]]
    if kind == "bat":
        R, O = sum(a[0] for a in top), sum(a[2] for a in top)
        Rb, B = sum(a[0] for a in top if a[1]), sum(a[1] for a in top)     # strike rate: where balls are known
    else:
        B, R, O = (sum(a[i] for a in top) for i in range(3))
        Rb = R
    return (Rb / B if B else None, R / O if O else None, len(top))


def bat_x(runs, balls, outs, inns, rpb, rpw):
    return [runs, balls, outs, inns, balls * rpb, outs * rpw]


def bowl_x(balls, runs, wkts, inns, rpb, rpw):
    return [balls, runs, wkts, inns, balls * rpb, wkts * rpw]


def _dot(c, x):
    return sum(a * b for a, b in zip(c, x))


def _ctx(p, default):
    """The pool's rates where it is big enough and has them, else the level's typical ones."""
    if p and p[2] >= MIN_POOL and p[0] and p[1]:
        return p[0], p[1]
    return default


def season_pools(raw, only=None):
    """Pools by (level, competition, year) for batting and bowling, over every real record of the season: the
    matches and the season-table rows (the export adds a table row only where the matches lack his season).
    only: the (level, competition, year) keys wanted."""
    bat, bowl = defaultdict(lambda: [0, 0, 0]), defaultdict(lambda: [0, 0, 0])
    for pid, rows in raw.items():
        for x in rows:
            if only is not None and (x[1], x[2], x[0][:4]) not in only:
                continue
            k = (x[1], x[2], x[0][:4], x[3], pid)
            tot = x[9] if len(x) > 9 else None
            if tot:
                bt, bw = [tot["bat"][2], tot["bat"][3], tot["bat"][0] - tot["bat"][1]] if tot.get("bat") else None, tot.get("bowl")
                bw = bw and bw[1:4]
            else:
                bt = [sum(b[1] for b in x[6]), sum(b[2] for b in x[6]), sum(b[3] for b in x[6])] if x[6] else None
                bw = [sum(w[i] for w in x[7]) for i in range(3)] if x[7] else None
            for d, v in ((bat, bt), (bowl, bw)):
                if v:
                    a = d[k]
                    a[0] += v[0]; a[1] += v[1]; a[2] += v[2]
    out = []
    for d, kind in ((bat, "bat"), (bowl, "bowl")):
        g = defaultdict(list)
        for k, a in d.items():
            g[k[:3]].append([k[3], *a])
        out.append({k: pool(v, kind) for k, v in g.items()})
    return tuple(out)


def annotate(raw, fit):
    """Adds tot["est"] to every season-table row: bat / bowl Impact (limited overs) or the yardstick (multi-day)."""
    if not fit:
        return
    bat_p, bowl_p = season_pools(raw, {(x[1], x[2], x[0][:4]) for rows in raw.values() for x in rows if len(x) > 9 and x[9]})
    for rows in raw.values():
        for x in rows:
            tot = x[9] if len(x) > 9 else None
            if not tot:
                continue
            lv, k = x[1], (x[1], x[2], x[0][:4])
            est = {}
            if lv in MULTI:
                m = fit["multi"][lv]
                bp, wp = bat_p.get(k), bowl_p.get(k)
                bp = bp[1] if bp and bp[2] >= MIN_POOL else None
                wp = wp[1] if wp and wp[2] >= MIN_POOL else None
                y = (m["ratio"] * (bp * wp) ** 0.5 if bp and wp else m["bowl_ratio"] * wp if wp
                     else m["bat_ratio"] * bp if bp else m["yard"])
                est["yard"] = round(y, 2)
            elif lv in FIT_LEVEL:
                f = fit["limited"][FIT_LEVEL[lv]]
                if tot.get("bat"):
                    i_, no_, rn, b = tot["bat"][:4]
                    rpb, rpw = _ctx(bat_p.get(k), fit["typical"][lv]["bat"])
                    if not b and rn:
                        b = rn / rpb                     # balls faced not in the table: at the season's rate
                    est["bat"] = round(_dot(f["bat"], bat_x(rn, b, i_ - no_, i_, rpb, rpw)), 1)
                if tot.get("bowl"):
                    bi, b, rn, w = tot["bowl"][:4]
                    rpb, rpw = _ctx(bowl_p.get(k), fit["typical"][lv]["bowl"])
                    if b:
                        est["bowl"] = round(_dot(f["bowl"], bowl_x(b, rn, w, bi, rpb, rpw)), 1)
            if est:
                tot["est"] = est
