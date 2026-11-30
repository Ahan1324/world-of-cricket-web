"""
The board's (owners') priorities. Every organisation of a kind cares about the same things all the time
(results in each format or competition, ICC events, young players, finances, fans, the dressing room); each is
measured continuously through the season as a score from -1 to +1 against what was expected. What changes is
how much each is valued:
  - neglect: a priority that fell short in past seasons weighs more, one that was delivered weighs less;
  - needs: an old side that is losing wants young players blooded, a side in debt wants the books fixed;
  - ratchet: expected results follow what the side has been achieving (up faster than down), blended with its
    strength, so reaching the play-offs raises the bar for next season.
Scores and weights are refreshed weekly (evaluate). At season end (settle) the weighted satisfaction moves the
board's confidence and pays or costs a little influence, and the memories (neglect, achievement) update. Very
low confidence forces a change of direction (systems/board.py), which wipes the memories.

org["priorities"] = {season, start: {cash, fans}, strength: {dim: expected from strength}, neglect: {dim},
                     achieved: {dim: achievement memory}, eased: dim | None, dims: {dim: view}, satisfaction}
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict

from ..dates import season_of
from .common import FORMATS

U23 = 23
LABELS = {"test": "Test results", "odi": "ODI results", "t20": "T20I results", "events": "ICC events",
          "league": "League campaign", "fc": "First-class competition", "la": "List A competition",
          "youth": "Young players", "finances": "Finances", "fans": "Fan base", "dressing_room": "Dressing room"}
CLUB_LABELS = {"t20": "T20 competition"}
WIN_DIMS = ("test", "odi", "t20")             # national: international win share
LADDER_DIMS = ("events", "league", "fc", "la", "t20")


def label(world, tid: str, dim: str) -> str:
    if world.teams[tid].kind == "domestic" and dim in CLUB_LABELS:
        return CLUB_LABELS[dim]
    return LABELS.get(dim, dim)


def is_results(world, tid: str, dim: str) -> bool:
    return dim in WIN_DIMS or dim in LADDER_DIMS


def season_summary(world, season: int) -> dict:
    """team -> {"p", "w", "apps": Counter(player), "f": {format: [played, won]}} for this season (match log)."""
    out = defaultdict(lambda: {"p": 0, "w": 0, "apps": Counter(), "f": defaultdict(lambda: [0, 0])})
    for m in world.match_log.values():
        if season_of(m["d"][0], m["d"][1]) != season:
            continue
        fmt = world.rules.get(m["r"], {}).get("skill_format", m["r"])
        for t, xi in m["x"].items():
            s = out[t]
            s["p"] += 1
            s["w"] += m["w"] == t
            s["f"][fmt][0] += 1
            s["f"][fmt][1] += m["w"] == t
            s["apps"].update(xi)
    return out


def competitions_of(world, tid: str, season: int) -> list[tuple[str, str, str]]:
    """(source id, name, kind) of the competitions a team plays this season: league edition, domestic
    competitions (kind fc / la / t20), ICC events."""
    t = world.teams[tid]
    out = []
    if t.kind == "franchise":
        for eid, ed in world.leagues.items():
            if season_of(ed["start"]["season"], ed["start"]["week"]) == season and tid in world.competitions[ed["league"]].teams:
                out.append((eid, ed["name"], "league"))
        if not out:
            for c in t.competitions:
                if c in world.competitions:
                    out.append((f"{c}-{season}", world.competitions[c].name, "league"))
    elif t.kind == "domestic":
        for c in t.competitions:
            if c in world.competitions:
                out.append((f"{c}-{season}", world.competitions[c].name, c.rsplit("-", 1)[1]))
    else:
        for cyc in world.ftp.get("cycles", {}).values():
            for e in cyc["events"]:
                if season_of(e["start"]["season"], e["start"]["week"]) == season and tid in (e.get("field") or e["participants"]):
                    out.append((e["id"], e["name"], "icc"))
    return out


def week_cache(world) -> dict:
    """Fixtures by source, and tables / strength orders computed on demand, for one evaluation pass."""
    by = defaultdict(list)
    for f in world.fixtures.values():
        by[f["source"]["id"]].append(f)
    return {"fx": by, "tab": {}, "order": {}, "pct": {}}


def _strength_order(world, src: str, cache: dict) -> list[str]:
    """Teams of a league / domestic competition, strongest first (mean z of the top 11)."""
    from .common import player_z
    comp = src.rsplit("-", 1)[0]
    if comp not in cache["order"]:
        c = world.competitions.get(comp)
        teams = c.teams if c else []
        fmt = world.rules[c.format]["skill_format"] if c else "t20"
        by = defaultdict(list)
        for r in world.registrations:
            if r.team in teams and r.player in world.players and not world.players[r.player].retired:
                by[r.team].append(player_z(world.players[r.player], (fmt,)))
        sc = {t: (sum(sorted(by[t], reverse=True)[:11]) / min(11, len(by[t])) if by[t] else -3.0) for t in teams}
        cache["order"][comp] = sorted(sc, key=lambda t: (-sc[t], t))
    return cache["order"][comp]


def _pct_in(order: list[str], tid: str) -> float:
    if tid not in order or len(order) < 2:
        return 0.5
    return 1 - order.index(tid) / (len(order) - 1)


def dims_of(world, tid: str) -> dict[str, float]:
    return world.org_config["objectives"]["dims"][world.teams[tid].kind]


# ── a new season ─────────────────────────────────────────────────────────────
def start_season(world, tid: str, cache: dict | None = None) -> dict:
    """The season's starting point: cash and fans, and what the side's strength says it should achieve."""
    from .influence import strength_pct
    R = world.org_config["objectives"]["results"]
    cache = cache if cache is not None else week_cache(world)
    org = world.orgs[tid]
    season = world.date.cricket_season
    old = org.get("priorities") or {}
    strength = {}
    span = lambda pct: R["expect_lo"] + (R["expect_hi"] - R["expect_lo"]) * pct  # noqa: E731
    kind = world.teams[tid].kind
    if kind == "national":
        lo, hi = R["win_expect"]
        for f in world.ftp_config["boards"].get(tid, {}).get("formats", FORMATS):    # associates: their formats only
            strength[f] = lo + (hi - lo) * strength_pct(world, tid, f, cache["pct"])
        evs = [e for c in world.ftp.get("cycles", {}).values() for e in c["events"]
               if season_of(e["start"]["season"], e["start"]["week"]) == season and tid in (e.get("field") or e["participants"])]
        fmts = sorted({e["format"] for e in evs}) or list(world.ftp_config["boards"].get(tid, {}).get("formats", FORMATS))
        strength["events"] = span(sum(strength_pct(world, tid, f, cache["pct"]) for f in fmts) / len(fmts))
    else:
        for src, _, ck in competitions_of(world, tid, season):
            dim = "league" if ck == "league" else ck
            if dim in dims_of(world, tid):
                strength[dim] = span(_pct_in(_strength_order(world, src, cache), tid))
    pr = dict(season=season, start=dict(cash=org["cash"], fans=org["fans"]), strength=strength,
              neglect=old.get("neglect", {}), achieved=old.get("achieved", {}), eased=None, dims={}, satisfaction=0.0)
    org["priorities"] = pr
    return pr


def ensure(world, tid: str, cache: dict | None = None) -> dict:
    pr = world.orgs[tid].get("priorities")
    if not pr or pr.get("season") != world.date.cricket_season:
        pr = start_season(world, tid, cache)
    return pr


# ── measuring ────────────────────────────────────────────────────────────────
def _ladder(world, tid: str, src: str, kind: str, cache: dict) -> tuple[float | None, str]:
    """(achievement on the ladder, progress text); None when the competition has not started."""
    from ..fixtures import standings
    L = world.org_config["objectives"]["results"]["ladder"]
    fx = cache["fx"].get(src, [])
    if not any(f["status"] == "played" for f in fx):
        return None, "not started"
    if kind == "icc":                               # an ICC event: the side's own first-stage group
        from .. import icc as ICC
        if src not in cache["tab"]:
            cache["tab"][src] = [rows for lab, rows in ICC.tables(world, src).items() if not lab.startswith("Super")]
        tab = next((rows for rows in cache["tab"][src] if any(r["team"] == tid for r in rows)), [])
        e = ICC.find(world, src)
        if e and tid in ((e.get("result") or {}).get("qualified") or []):
            return L["knockouts"], "qualified"
        fx = [f for f in fx if not f["stage"].endswith("Qualifier")]
    else:
        if src not in cache["tab"]:
            cache["tab"][src] = standings(world, src)
        tab = cache["tab"][src]
    pos = next((i + 1 for i, r in enumerate(tab) if r["team"] == tid), None)
    n = len(tab)
    table = (1 - (pos - 1) / max(1, n - 1)) if pos else 0.0
    where = f"{pos} of {n} in the table" if pos else "group stage"
    if kind == "fc":
        return table, where
    fin = next((f for f in fx if f["stage"] == "Final"), None)
    ko = [f for f in fx if f["stage"] not in ("League",) and not f["stage"].startswith(("Group", "Match"))]   # Super Six / 8 count
    if fin and fin.get("result"):
        r = fin["result"]
        if (r.get("winner") or r.get("tiebreak") or fin["home"]) == tid:
            return L["title"], "won the title"
        if tid in (fin["home"], fin["away"]):
            return L["final"], "lost the final"
    if any(tid in (f["home"], f["away"]) for f in ko):
        return L["knockouts"], "in the knockouts" if not (fin and fin.get("result")) else "knocked out"
    return L["table"] * table, where


def measure(world, tid: str, dim: str, pr: dict, summary: dict, cache: dict, over: bool = False) -> dict:
    """{score, achieved, expect, progress, active} of one priority as things stand (over: the season's last week)."""
    C = world.org_config["objectives"]
    R = C["results"]
    org = world.orgs[tid]
    t = world.teams[tid]
    s = summary.get(tid, {"p": 0, "w": 0, "apps": Counter(), "f": {}})
    clip = lambda x: max(-1.0, min(1.0, x))  # noqa: E731
    out = dict(score=0.0, achieved=None, expect=None, progress="", active=False)
    if is_results(world, tid, dim):
        base = pr["strength"].get(dim)
        if base is None:
            return out
        mem = pr["achieved"].get(dim)
        exp = (base if mem is None else R["memory_blend"] * mem + (1 - R["memory_blend"]) * base) + R["ambition"]
        exp = max(0.05, min(0.95, exp))
        out["expect"] = round(exp, 3)
        if t.kind == "national" and dim in WIN_DIMS:
            p, w = s["f"].get(dim, [0, 0])
            if p < R["min_matches"]:
                out["progress"] = f"{w} of {p} won" if p else "no matches yet"
                return out
            a = w / p
            out.update(achieved=round(a, 3), score=round(clip((a - exp) / R["win_spread"]), 3), active=True,
                       progress=f"{w} of {p} won ({a:.0%}; expected {exp:.0%})")
            return out
        kinds = {"events": "icc", "league": "league"}.get(dim, dim)
        vals, notes = [], []
        for src, name, ck in competitions_of(world, tid, world.date.cricket_season):
            if ck != kinds:
                continue
            a, note = _ladder(world, tid, src, "fc" if ck == "fc" else ck, cache)
            if a is not None:
                vals.append(a)
                notes.append(f"{name}: {note}")
        if not vals:
            out["progress"] = "not started"
            return out
        a = sum(vals) / len(vals)
        out.update(achieved=round(a, 3), score=round(clip((a - exp) / R["ladder_spread"]), 3), active=True,
                   progress="; ".join(notes))
        return out
    if dim == "youth":
        Y = C["youth"]
        tot = sum(s["apps"].values())
        if not tot:
            out["progress"] = "no matches yet"
            return out
        young = sum(n for x, n in s["apps"].items() if x in world.players and (world.players[x].age_in(world.date.season) or 99) <= U23)
        tgt = Y["target"][t.kind]
        sh = young / tot
        out.update(achieved=round(sh, 3), expect=tgt, score=round(clip((sh - tgt) / (Y["spread"] * tgt)), 3), active=True,
                   progress=f"{sh:.0%} of appearances by players {U23} or under (target {tgt:.0%})")
        return out
    if dim == "finances":
        F = C["finances"]
        norm = max(1.0, org["normal"])
        delta = (org["cash"] - pr["start"]["cash"]) / norm
        debt = max(0.0, -org["cash"]) / norm
        out.update(achieved=round(delta, 3), expect=-F["slack"], score=round(clip((delta + F["slack"]) / F["spread"] - debt), 3),
                   active=True, progress=f"cash {delta:+.0%} of a normal year's revenue" + (f", debt {debt:.0%}" if debt else ""))
        return out
    if dim == "fans":
        F = C["fans"]
        if not over:
            out["progress"] = f"fan index {org['fans']:.1f}; it moves with the season's results at season end"
            return out
        delta = org["fans"] - pr["start"]["fans"]
        out.update(achieved=round(delta, 2), expect=F["target"], score=round(clip((delta - F["target"]) / F["spread"]), 3),
                   active=True, progress=f"fan index {org['fans']:.1f} ({delta:+.1f} this season)")
        return out
    if dim == "dressing_room":
        D = C["dressing_room"]
        kr = org.get("key_relation", 0.0)
        out.update(achieved=round(kr, 1), expect=D["target"], score=round(clip((kr - D["target"]) / D["spread"]), 3),
                   active=True, progress=f"key players' relationship {kr:+.0f}")
        return out
    return out


def _ages(world, s: dict) -> float | None:
    tot = n = 0
    for x, k in s["apps"].items():
        a = world.players[x].age_in(world.date.season) if x in world.players else None
        if a is not None:
            tot += a * k
            n += k
    return tot / n if n else None


def evaluate(world, tid: str, summary: dict, cache: dict, over: bool = False) -> dict:
    """Refreshes every priority's score and weight, and the weighted satisfaction."""
    C = world.org_config["objectives"]
    N = C["neglect"]
    pr = ensure(world, tid, cache)
    org = world.orgs[tid]
    base = dims_of(world, tid)
    views = {d: measure(world, tid, d, pr, summary, cache, over) for d in base}
    res = [v["score"] for d, v in views.items() if v["active"] and is_results(world, tid, d)]
    short = max(0.0, -sum(res) / len(res)) if res else 0.0
    raw = {}
    for d, b in base.items():
        n = pr["neglect"].get(d, 0.0)
        w = b * max(N["lo"], min(N["hi"], math.exp(N["sensitivity"] * n)))
        need = 1.0
        if d == "youth":
            Y = C["youth"]
            age = _ages(world, summary.get(tid, {"apps": Counter()}))
            if age is not None and age > Y["age_ref"]:
                need = 1 + Y["age_need"] * min(1.5, (age - Y["age_ref"]) / Y["age_span"]) * (Y["age_base"] + short)
        elif d == "finances" and org["cash"] < 0:
            need = 1 + C["finances"]["debt_need"] * (-org["cash"] / max(1.0, org["normal"]))
        if pr.get("eased") == d:
            need *= C["ease"]
        raw[d] = w * need
        views[d].update(label=label(world, tid, d), neglect=round(n, 3), need=round(need, 2))
    tot = sum(raw[d] for d, v in views.items() if v["active"])
    sat = 0.0
    for d, v in views.items():
        v["weight"] = round(raw[d] / tot, 3) if v["active"] and tot else 0.0
        v["pull"] = round(raw[d] / max(1e-9, sum(raw.values())), 3)     # its share were everything in play
        sat += v["weight"] * v["score"]
    pr["dims"] = views
    pr["satisfaction"] = round(sat, 3)
    return pr


def settle(world, tid: str) -> tuple[float, float, float]:
    """Season end: confidence and influence from satisfaction, then the memories move. -> (satisfaction,
    influence, confidence)."""
    from .influence import earn, weight
    C = world.org_config["objectives"]
    N, R, P = C["neglect"], C["results"], C["payout"]
    org = world.orgs[tid]
    pr = org.get("priorities")
    if not pr or pr.get("settled") == pr.get("season"):
        return 0.0, 0.0, 0.0
    pr["settled"] = pr["season"]
    sat = pr["satisfaction"]
    dc = round(P["confidence"] * sat, 1)
    org["confidence"] = round(min(100.0, max(0.0, org["confidence"] + dc)), 1)
    di = earn(world, tid, P["influence"] * weight(world, tid) * sat, "the board's priorities", income=True)
    for d, v in pr["dims"].items():
        if not v["active"]:
            continue
        pr["neglect"][d] = round(N["decay"] * pr["neglect"].get(d, 0.0) - (1 - N["decay"]) * v["score"], 3)
        if is_results(world, tid, d) and v["achieved"] is not None:
            m = pr["achieved"].get(d, pr["strength"].get(d, v["achieved"]))
            rate = R["memory_up"] if v["achieved"] > m else R["memory_down"]
            pr["achieved"][d] = round(m + rate * (v["achieved"] - m), 3)
    org["priorities_past"] = dict(season=pr["season"], satisfaction=sat, influence=round(di, 1), confidence=dc,
                                  dims={d: dict(label=v["label"], score=v["score"], weight=v["weight"], progress=v["progress"])
                                        for d, v in pr["dims"].items() if v["active"]})
    return sat, di, dc


def reset_memory(world, tid: str) -> None:
    """A change of direction: the new regime starts without the old one's grudges or expectations."""
    pr = world.orgs[tid].get("priorities")
    if pr:
        pr["neglect"], pr["achieved"] = {}, {}


def renegotiate(world, tid: str, dim: str) -> str | None:
    """The board eases off one priority for the rest of the season. -> its label."""
    pr = world.orgs[tid].get("priorities")
    if not pr or dim not in dims_of(world, tid) or pr.get("eased"):
        return None
    pr["eased"] = dim
    world.orgs[tid]["renegotiated"] = world.date.cricket_season
    return label(world, tid, dim)
