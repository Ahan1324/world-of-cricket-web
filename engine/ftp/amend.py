"""
Mid-cycle amendments to the published FTP (settings amend and politics, data/ftp/settings.json; run weekly by
engine/systems/ftp.py). Nothing within lead_weeks of now, nor anything with fixtures already made, is touched.

Political rows: each week a pair of boards falls out with a small chance (politics.row_chance x the pair's tension,
data/ftp/series.json tensions: weight, and the side that pulls out when it is known; otherwise the visitor of their next
tour). The row lasts 1-3 seasons (politics.length_seasons): their bilateral tours in it are cancelled, the board that
pulls out pays the other compensation (politics.compensation_share of the gate the host loses, at most
compensation_cap of its own normal revenue; a host that bars its
visitor pays the same share) and influence, and their affinity drops (politics.affinity_hit). They meet only at ICC
events and multi-nation series until it ends; the next FTP leaves the pair out while it lasts (generator).
Scrapped ICC editions: an edition the ICC has scrapped (events.<ev>.active false) or that no longer falls on the event's
rhythm (events.<ev>.every) is taken out.
Replacement series: weeks freed by either are filled where an AI board can: the partner that is free then, worth most
(commercial weight x affinity), a series sized to the weeks in the host's home season (engine/org/tours.py tour_dict).
A manager's board is told the weeks are free and arranges a series itself (Calendar).
League windows: an edition not scheduled yet that sits on a hard ICC event (any published cycle, so events across a
cycle boundary count) moves within its flex_weeks when that costs clearly less (engine/leagues.py plan_windows' cost:
overlap weeks x the league's players whose side plays the event + 0.5 a week moved).
World Cup League 2 / Challenge League: when the review changes who plays (engine/ftp/pathway.py), the new cycle's
unplayed rounds are drawn again for the new members, and a side that lost ODI status loses its unplayed ODI series
(drop_format; a tour left empty is cancelled).
"""
from __future__ import annotations

import itertools
import math
import random

from ..dates import DPW, WPY, abs_day, abs_week, d_abs, day_of, w_abs, week_of
from ..ftp.config import week_set
from . import cycle_of
from . import pathway as PW


def S(world) -> dict:
    return world.ftp_config["settings"]


def _now(world) -> int:
    return abs_week(world.date.season, world.date.week)


def _lead(world) -> int:
    return S(world).get("amend", {}).get("lead_weeks", 4)


def pair_key(a: str, b: str) -> str:
    return "|".join(sorted((a, b)))


def has_fixtures(world, sid: str) -> bool:
    return any(f.startswith(sid + "-") for f in world.fixtures)


def _open(world, start: dict, sid: str) -> bool:
    """Far enough ahead to change: past the lead weeks and no fixtures made."""
    return w_abs(start) >= _now(world) + _lead(world) and not has_fixtures(world, sid)


def _ev(kind, world, data, actors):
    from ..events import Event
    return Event(kind, world.date.season, world.date.week, data=data, actors=actors)


# ── political rows ───────────────────────────────────────────────────────────
def rows(world) -> dict:
    return world.ftp.setdefault("rows", {})


def in_row(world, a: str, b: str) -> bool:
    return pair_key(a, b) in world.ftp.get("rows", {})


def tension(world, a: str, b: str) -> tuple[float, str | None]:
    """(weight, the side that pulls out or None) for a pair."""
    k = pair_key(a, b)
    for t in world.ftp_config["series"].get("tensions", []):
        if pair_key(*t["teams"]) == k:
            return t.get("weight", 1.0), t.get("withdraws")
    return 1.0, None


def _pair_tours(world, a: str, b: str) -> list[tuple[dict, dict]]:
    """(cycle, tour) for every bilateral tour between a and b that can still be changed, by start."""
    out = []
    for c in world.ftp.get("cycles", {}).values():
        for t in c["tours"]:
            if t["kind"] == "bilateral" and set(t["teams"]) == {a, b} and _open(world, t["start"], t["id"]):
                out.append((c, t))
    return sorted(out, key=lambda x: (w_abs(x[1]["start"]), x[1]["id"]))


def gate_of(world, t: dict) -> float:
    """What the host would take at the gate from a tour (engine/org/tours.py series_money)."""
    if not world.orgs:
        return 0.0
    from ..org import tours as TR
    host, away = t["host"], t["teams"][1]
    money = TR.series_money(world, host, away, host)
    return sum(money[s["format"]]["gate"] * s["matches"] for s in t["series"])


def cancel(world, cyc: dict, t: dict, reason: str) -> dict:
    cyc["tours"].remove(t)
    row = dict(id=t["id"], name=t["name"], host=t["host"], teams=list(t["teams"]), start=t["start"], weeks=t["weeks"],
               reason=reason, when=[world.date.season, world.date.week])
    cyc.setdefault("cancelled", []).append(row)
    return row


def politics_week(world, events: list) -> list[tuple[str, int, int]]:
    """Rows that start or end this week. -> freed (board, first day, last day + 1) windows."""
    P = S(world).get("politics")
    if not P:
        return []
    now = _now(world)
    R = rows(world)
    for k in sorted(R):
        if R[k]["until"] <= now:
            row = R.pop(k)
            events.append(_ev("political_row_ends", world, dict(text=f"{_names(world, row['teams'])} have settled their "
                                                                       f"differences: bilateral cricket can resume."), row["teams"]))
    B = world.ftp_config["boards"]
    boards = sorted(b for b in B if b in world.teams)
    rng = random.Random(f"{world.seed}|politics|{now}")
    fixed = {pair_key(*p["teams"]) for p in world.ftp_config["series"].get("political", []) if p["flag"] == "no_bilateral"}
    freed = []
    for a, b in itertools.combinations(boards, 2):
        k = pair_key(a, b)
        if k in R or k in fixed:
            rng.random()
            continue
        w, who = tension(world, a, b)
        aff = world.ftp.get("affinity", {}).get(k, 1.0)
        if rng.random() >= P["row_chance"] * w / max(0.3, aff):
            continue
        tours = _pair_tours(world, a, b)
        lo, hi = P["length_seasons"]
        seasons = lo + rng.random() * (hi - lo)
        if who is None:
            who = tours[0][1]["teams"][1] if tours else (a if rng.random() < 0.5 else b)
        other = b if who == a else a
        R[k] = dict(teams=[a, b], since=now, until=now + round(seasons * WPY), withdraws=who)
        aff_map = world.ftp.setdefault("affinity", {})
        aff_map[k] = round(aff_map.get(k, 1.0) * P["affinity_hit"], 4)
        names = _names(world, [a, b])
        events.append(_ev("political_row", world, dict(text=f"A political row between {names}: no bilateral cricket "
                                                             f"between them for about {seasons:.1f} seasons.",
                                                        withdraws=who, until=week_of(R[k]["until"])), [a, b]))
        for cyc, t in tours:
            row = cancel(world, cyc, t, f"{world.teams[who].name} pulled out (political row)")
            paid = round(P["compensation_share"] * gate_of(world, t))
            if world.orgs and who in world.orgs:                        # never more than a share of what it earns
                paid = min(paid, round(P.get("compensation_cap", 0.1) * world.orgs[who]["normal"]))
            if world.orgs:
                from ..org import economy as ECO
                from ..org import influence as INF
                if paid > 0:
                    ECO.transfer(world, who, other, "compensation", paid)
                if INF.balance(world, who) > 0:
                    INF.spend(world, who, min(INF.balance(world, who), P["influence"]), f"pulled out of {t['name']}")
            row.update(withdraws=who, compensation=paid)
            events.append(_ev("tour_cancelled", world, dict(id=t["id"], text=f"{t['name']} is cancelled: {row['reason']}"
                                                            + (f"; {world.teams[other].name} receive {paid:,} in compensation."
                                                               if paid else "."), compensation=paid), list(t["teams"])))
            a0 = d_abs(t["series"][0]["start"]) if t["series"] else abs_day(t["start"]["season"], t["start"]["week"])
            z0 = max(d_abs(s["end"]) for s in t["series"]) + 1 if t["series"] else a0 + 7 * t["weeks"]
            freed += [(x, a0, z0) for x in t["teams"]]
    return freed


def _names(world, teams) -> str:
    return " and ".join(world.teams[t].name for t in teams)


# ── scrapped ICC editions ────────────────────────────────────────────────────
def drop_scrapped(world, events: list) -> list[tuple[str, int, int]]:
    cfg = world.ftp_config["events"]
    freed = []
    for c in world.ftp.get("cycles", {}).values():
        for e in list(c["events"]):
            ev = cfg.get(e["event"])
            if ev is None or not _open(world, e["start"], e["id"]):
                continue
            year = int(e["id"].rsplit("-", 1)[1])
            off = not ev.get("active", True) or (year - ev["first"]) % ev["every"] != 0
            if not off:
                continue
            c["events"].remove(e)
            c.setdefault("dropped_events", []).append(dict(id=e["id"], name=e["name"], when=[world.date.season, world.date.week]))
            a = d_abs(e["start"])
            if e["reservation"] == "hard":
                freed += [(b, a, a + 7 * e["weeks"]) for b in e["participants"]]
            events.append(_ev("icc_edition_dropped", world, dict(id=e["id"], text=f"The {e['name']} {year} will not be held: "
                                                                 f"the ICC has changed the event."), list(e["participants"])))
    return freed


# ── replacement series ───────────────────────────────────────────────────────
def _counts_for(world, host: str, away: str, days: int) -> dict | None:
    """The most valuable series template both sides play that fits in `days`."""
    from .generator import layout_parts
    St = S(world)
    B = world.ftp_config["boards"]
    fm = set(B[host].get("formats", ("test", "odi", "t20"))) & set(B[away].get("formats", ("test", "odi", "t20")))
    max_t = min(B[host].get("max_test_series", 5), B[away].get("max_test_series", 5))
    best = None
    T = St["templates"]
    for tpl in itertools.product(T["tests"], T["odis"], T["t20is"]):
        counts = dict(zip(("test", "odi", "t20"), tpl))
        if not any(tpl) or tpl[0] > max_t or any(n and f not in fm for f, n in counts.items()):
            continue
        d = layout_parts(St, counts)[1]
        if d > days:
            continue
        v = sum(n * St["match_value"][f] for f, n in counts.items())
        if best is None or v > best[0] + 1e-9:
            best = (v, counts)
    return best[1] if best else None


def fill(world, freed: list[tuple[str, int, int]], events: list) -> list[dict]:
    """Replacement series in freed windows for AI boards. -> the new tours."""
    from ..org import tours as TR
    if not freed or not world.ftp.get("cycles"):
        return []
    A = S(world).get("amend", {})
    B = world.ftp_config["boards"]
    lo_min = (_now(world) + _lead(world)) * DPW
    merged: dict = {}
    for b, a, z in sorted(freed):
        merged.setdefault(b, []).append((max(a, lo_min), z))
    out = []
    for b in sorted(merged):
        t = world.teams.get(b)
        if t is None:
            continue
        for a, z in merged[b]:
            a, z = a + TR.REST_DAYS, z - TR.REST_DAYS
            if z - a < A.get("min_days", 8) or TR.commitments(world, b, a - TR.REST_DAYS, z + TR.REST_DAYS):
                continue                                         # too short, or filled already (the other side's series)
            if t.manager != "ai":
                events.append(_ev("ftp_weeks_free", world, dict(text=f"Weeks {week_of(a // DPW)['week']}-{week_of((z - 1) // DPW)['week']} "
                                                                     f"of {day_of(a)['season']} are free: arrange a series in Calendar."), [b]))
                continue
            tour = _replace(world, b, a, z)
            if tour:
                out.append(tour)
                events.append(_ev("tour_added", world, dict(id=tour["id"], text=f"New series in the freed weeks: {tour['name']}."),
                                  list(tour["teams"])))
    return out


def _replace(world, b: str, a: int, z: int) -> dict | None:
    from ..org import tours as TR
    B = world.ftp_config["boards"]
    aff = world.ftp.get("affinity", {})
    season = day_of(a)["season"]
    cands = []
    for o in sorted(x for x in B if x in world.teams and x != b and world.teams[x].manager == "ai"):
        if TR.no_bilateral(world, b, o) or in_row(world, b, o) or TR.commitments(world, o, a - TR.REST_DAYS, z + TR.REST_DAYS):
            continue
        if TR.season_weeks(world, o, season) >= B[o]["max_weeks_per_year"]:
            continue
        v = B[o]["commercial_power"] * aff.get(pair_key(b, o), 1.0)
        cands.append((-v, o))
    d = -(-a // DPW) * DPW                                     # tours start on a Monday
    weeks = {((d + i) // DPW) % WPY for i in range(z - d)}
    for _, o in sorted(cands):
        hosts = sorted((b, o), key=lambda h: (-sum(week_set(B[h]["home_seasons"])[w] for w in weeks), h != b))
        host = hosts[0]
        if sum(week_set(B[host]["home_seasons"])[w] for w in weeks) < len(weeks) / 2:
            continue
        counts = _counts_for(world, host, o if host == b else b, z - d)
        if not counts:
            continue
        cyc = world.ftp["cycles"].get(str(cycle_of(world, season)))
        if cyc is None:
            return None
        n = 1 + sum(1 for t in cyc["tours"] if t.get("extra"))
        tour = TR.tour_dict(world, host, o if host == b else b, counts, d, n)
        tour["name"] = tour["name"].replace("(extra series)", "(replacement series)")
        tour["amended"] = True
        cyc["tours"].append(tour)
        return tour
    return None


# ── league windows ───────────────────────────────────────────────────────────
def _hard_events(world) -> list[tuple[int, int, list]]:
    seen, out = set(), []
    for c in world.ftp.get("cycles", {}).values():
        for e in c["events"]:
            if e["reservation"] == "hard" and e["id"] not in seen:
                seen.add(e["id"])
                out.append((w_abs(e["start"]), e["weeks"], list(e.get("field") or e["participants"]), e["name"]))
    return out


def replan_leagues(world, events: list) -> list[tuple[str, int, int]]:
    """Moves unscheduled editions off hard ICC events within their flex weeks. -> [(league, season, shift)]"""
    from ..systems.leagues import SCHEDULE_LEAD
    now = _now(world)
    hard = _hard_events(world)
    rows_by: dict = {}
    for c in world.ftp.get("cycles", {}).values():
        for lg, rs in c.get("league_windows", {}).items():
            for r in rs:
                rows_by.setdefault((lg, r["season"]), []).append(r)
    nat_cache: dict = {}
    out = []
    for (lg, season), rs in sorted(rows_by.items()):
        r = min(rs, key=lambda x: w_abs(x["start"]))
        if f"{lg}-{season}" in world.leagues or lg not in world.competitions or lg not in world.ftp_config["leagues"]:
            continue
        start, L = w_abs(r["start"]), r["weeks"]
        flex = world.ftp_config["leagues"][lg]["flex_weeks"]
        base = start - r["shift"]
        if base - flex <= now + SCHEDULE_LEAD + 1:
            continue
        if not any(max(0, min(start + L, s + n) - max(start, s)) for s, n, _, _ in hard):
            continue
        if lg not in nat_cache:
            teams = set(world.competitions[lg].teams)
            nat: dict = {}
            for reg in world.registrations:
                if reg.team in teams:
                    t = world.national_team_of(reg.player)
                    if t:
                        nat[t] = nat.get(t, 0) + 1
            nat_cache[lg] = nat
        nat = nat_cache[lg]

        def cost(sh):
            st, c, why = base + sh, 0.5 * abs(sh), []
            for s, n, parts, name in hard:
                ov = max(0, min(st + L, s + n) - max(st, s))
                if ov:
                    k = sum(nat.get(b, 0) for b in parts)
                    c += ov * k
                    why.append(f"{name} ({ov} wk, {k} players)")
            return c, why

        cur = cost(r["shift"])[0]
        best = min(range(-flex, flex + 1), key=lambda sh: (cost(sh)[0], abs(sh), sh))
        new, why = cost(best)
        if best == r["shift"] or new >= cur - S(world).get("amend", {}).get("league_gain", 1.0):
            continue
        reason = ("moved %+d wk; still overlaps %s" % (best, ", ".join(why)) if why else f"moved {best:+d} wk off ICC events (amended)")
        for x in rs:
            x.update(start=week_of(base + best), shift=best, reason=reason)
        out.append((lg, season, best))
        events.append(_ev("league_moved", world, dict(league=lg, text=f"The {world.competitions[lg].name} {season} moves "
                                                      f"{best - (start - base):+d} weeks to stay off ICC events."),
                              list(world.competitions[lg].teams)))
    return out


# ── the pathway after a review ───────────────────────────────────────────────
def redraw_pathway(world, cycle: int) -> list[dict]:
    """The cycle's unplayed League 2 / Challenge League rounds drawn again for the current members. -> new tours."""
    from ..org import tours as TR
    T = PW.P(world)
    cyc = world.ftp.get("cycles", {}).get(str(cycle))
    if not T or cyc is None:
        return []
    out = []
    for lid in PW.LEAGUES:
        if lid not in T:
            continue
        old = [t for t in cyc["tours"] if t.get("pathway") == lid and _open(world, t["start"], t["id"])]
        teams = PW.members(world, lid)
        if not old or sorted({x for t in old for x in t["teams"]}) == teams:
            continue
        total = sum(1 for t in cyc["tours"] if t.get("pathway") == lid)
        lo = min(abs_day(t["start"]["season"], t["start"]["week"]) for t in old)
        hi = abs_day(cycle + S(world)["cycle_years"], 1)
        for t in old:
            cyc["tours"].remove(t)
        n = max(1, round(PW.rounds_wanted(world, lid, teams) * len(old) / max(1, total)))
        rounds = PW.draw_rounds(teams, n)
        hosted = {b: 0 for b in teams}
        first = 1 + max((int(t["name"].split("round ")[1].split()[0]) for t in cyc["tours"]
                         if t.get("pathway") == lid and "round " in t["name"]), default=0)
        for i, trio in enumerate(rounds):
            days = PW.round_days(world, trio)
            target = lo + (i + 0.5) * (hi - lo) / len(rounds)
            slot = _slot(world, trio, days, lo, hi, target, hosted)
            if slot is None:
                cyc.setdefault("unplaced", []).append(dict(phase="amend", what=f"{T[lid]['name']} round {first + i}",
                                                          reason="no free weeks after the review"))
                continue
            host, d = slot
            hosted[host] += 1
            tour = round_tour(world, lid, cycle, first + i, (host,) + tuple(x for x in trio if x != host), d)
            cyc["tours"].append(tour)
            out.append(tour)
    return out


def _slot(world, trio, days: int, lo: int, hi: int, target: float, hosted: dict):
    from ..org import tours as TR
    B = world.ftp_config["boards"]
    busy = set()
    for b in trio:
        busy |= TR.blocked_days(world, b)
    best = None
    for w in range(lo // DPW, (hi - days) // DPW + 1):
        d = w * DPW
        if any(x in busy for x in range(d - TR.REST_DAYS, d + days + TR.REST_DAYS)):
            continue
        weeks = {((d + i) // DPW) % WPY for i in range(days)}
        for h in trio:
            if sum(week_set(B[h]["home_seasons"])[x] for x in weeks) < len(weeks):
                continue
            key = (abs(d - target) / DPW - 2 * (hosted[h] == min(hosted.values())), d, h)
            if best is None or key < best[0]:
                best = (key, h, d)
    return None if best is None else (best[1], best[2])


def round_tour(world, lid: str, cycle: int, k: int, teams: tuple, d: int) -> dict:
    T = PW.P(world)
    pairs = PW.round_matches(teams)
    gap = 1 + T.get("days_between_matches", 1)
    host = teams[0]
    md = [dict(date=day_of(d + i * gap), home=host, teams=list(p)) for i, p in enumerate(pairs)]
    days = (len(pairs) - 1) * gap + 1
    venue = world.ftp_config["boards"][host]["venue"]
    n = 1 + sum(1 for t in world.ftp["cycles"][str(cycle)]["tours"] if t.get("amended"))
    return dict(id=f"{cycle}-P{lid}{k:02d}", kind="tri_series", name=f"{T[lid]['name']}, round {k} in {venue}", host=host,
                teams=list(teams), venue=venue, start={"season": day_of(d)["season"], "week": day_of(d)["week"]},
                weeks=math.ceil(days / DPW), days=days,
                series=[dict(format=T[lid]["format"], matches=len(pairs), start=day_of(d), end=md[-1]["date"], match_dates=md)],
                iconic=None, score=0.0, summer=None, parts={}, pathway=lid, edition=cycle, list_a=lid == "cl", amended=True)


def drop_format(world, b: str, fmt: str, events: list) -> None:
    """A side that has lost status in a format: its unplayed series in it go (a tour left empty is cancelled)."""
    for c in world.ftp.get("cycles", {}).values():
        for t in list(c["tours"]):
            if b not in t["teams"] or t.get("pathway") or not _open(world, t["start"], t["id"]):
                continue
            keep = [s for s in t["series"] if s["format"] != fmt]
            if len(keep) == len(t["series"]):
                continue
            if keep and t["kind"] == "bilateral":
                t["series"] = keep
            else:
                cancel(world, c, t, f"{world.teams[b].name} no longer have {fmt.upper()} status")
                events.append(_ev("tour_cancelled", world, dict(id=t["id"], text=f"{t['name']} is cancelled: "
                                                                f"{world.teams[b].name} no longer have {fmt.upper()} status."),
                                  list(t["teams"])))


# ── the week ─────────────────────────────────────────────────────────────────
def week(world, events: list) -> None:
    """Every amendment due this week, in a fixed order."""
    if not world.ftp.get("cycles"):
        return
    freed = politics_week(world, events)
    freed += drop_scrapped(world, events)
    if world.orgs:
        fill(world, freed, events)
    replan_leagues(world, events)
