"""
Extra bilateral series pushed into the gaps of the published FTP.

A board proposes {opponent, host, tests, odis, t20is, start?}. The series needs a window, at least 4 weeks ahead
and inside a published cycle, where both boards are free (FTP tours, ICC events, and the league windows they do
not play through), preferably in the host's home season. The other board accepts with a probability from what
the series is worth to it (commercial weight of the visitor or host), its workload room this season, affinity
between the boards and any influence sweetener. A manager's board answers with the tour_reply decision within
two weeks. The proposer pays influence (cost): a modest base, more the more reluctant the other board is, and
more again in a politically sensitive window (over a franchise league either board's players play in, over an
ICC event, or when either board is near its yearly limit). Accepted series join the published cycle as an ordinary tour (fixtures, NOCs, availability follow).
Boards past most of their yearly limit wear their national players down (relation).

A manager arranges a series from the calendar instead (plan / arrange): he picks the weeks, sees which boards are
free then, what each series would earn or cost him (the economy's own gate, match fee and travel figures) and the
chance each board agrees, and pays the influence. The other board answers at once with that chance.
"""
from __future__ import annotations

import random

from ..dates import abs_day, abs_week, d_abs, day_of, w_abs
from ..ftp import cycle_of
from ..ftp.config import week_set
from ..ftp.generator import layout_parts
from ..noc import national_days
from . import influence as INF

MAX_PER_FORMAT = {"test": 5, "odi": 5, "t20": 5}
REST_DAYS = 3                 # clear days a series needs either side of another commitment


def no_bilateral(world, a: str, b: str) -> bool:
    """The pair only meets at ICC events: a standing political flag or a row (engine/ftp/amend.py)."""
    pair = "|".join(sorted((a, b)))
    return pair in world.ftp.get("rows", {}) or any("|".join(sorted(p["teams"])) == pair and p["flag"] == "no_bilateral"
               for p in world.ftp_config["series"].get("political", []))


def blocked_days(world, b: str) -> set[int]:
    """Days a board will not play bilaterals: FTP commitments plus league windows it keeps clear."""
    out = set(national_days(world, b))
    B = world.ftp_config["boards"].get(b, {})
    for cyc in world.ftp.get("cycles", {}).values():
        for lg, rows in cyc.get("league_windows", {}).items():
            home = world.ftp_config["leagues"].get(lg, {}).get("home_board")
            if (home == b and not B.get("plays_during_home_league", True)) or (lg == "ipl" and not B.get("plays_during_ipl", True)):
                for r in rows:
                    a = abs_day(r["start"]["season"], r["start"]["week"])
                    out.update(range(a, a + 7 * r["weeks"]))
    return out


def season_weeks(world, b: str, season: int) -> int:
    lo, hi = abs_day(season, 1), abs_day(season, 52, 7)
    return len({d // 7 for d in national_days(world, b) if lo <= d <= hi})


def find_window(world, host: str, away: str, days: int, start: int | None = None) -> int | None:
    """First absolute start day (a Monday) that fits both boards, preferring the host's home season."""
    now = abs_week(world.date.season, world.date.week)
    cycles = world.ftp.get("cycles", {})
    if not cycles:
        return None
    last = max(int(c) for c in cycles) + world.ftp_config["settings"]["cycle_years"]
    end = abs_day(last, 1)
    busy = blocked_days(world, host) | blocked_days(world, away)
    home = week_set(world.ftp_config["boards"][host]["home_seasons"])

    def free(d):
        return not any(x in busy for x in range(d - REST_DAYS, d + days + REST_DAYS))

    if start is not None:
        return start if start >= (now + 4) * 7 and start + days < end and free(start) else None
    fallback = None
    for w in range(now + 4, end // 7):
        d = w * 7
        if d + days >= end:
            break
        if not free(d):
            continue
        weeks = {((d + i) // 7) % 52 for i in range(days)}
        if sum(home[x] for x in weeks) >= len(weeks) / 2:
            return d
        fallback = fallback if fallback is not None else d
    return fallback


def tour_dict(world, host: str, away: str, counts: dict, start: int, n: int) -> dict:
    S = world.ftp_config["settings"]
    parts, days = layout_parts(S, {f: counts.get(f, 0) for f in ("test", "odi", "t20")})
    series = [dict(format=f, matches=m, start=day_of(start + first), end=day_of(start + offs[-1] + S["match_days"][f] - 1),
                   match_dates=[dict(date=day_of(start + o), days=S["match_days"][f]) for o in offs])
              for f, m, first, offs in parts]
    c = cycle_of(world, day_of(start)["season"])
    name = lambda b: world.teams[b].name  # noqa: E731
    return dict(id=f"{c}-X{n:02d}", kind="bilateral", name=f"{name(away)} tour of {name(host)} (extra series)", host=host,
                teams=[host, away], venue=world.ftp_config["boards"][host]["venue"],
                start={"season": day_of(start)["season"], "week": day_of(start)["week"]},
                weeks=-(-days // 7), days=days, series=series, iconic=False, score=0.0, summer=None, parts={}, extra=True)


def acceptance(world, prop: dict, raw: bool = False) -> float:
    """Chance the other board agrees (raw: before the 5-95% bounds)."""
    B = world.ftp_config["boards"]
    other = prop["opponent"]
    me = prop["proposer"]
    season = day_of(prop["start"])["season"]
    value = B[me]["commercial_power"] / 100 * (0.6 if prop["host"] == other else 0.35)
    room = (B[other]["target_weeks"] - season_weeks(world, other, season)) / max(1, B[other]["target_weeks"])
    aff = world.ftp.get("affinity", {}).get("|".join(sorted((me, other))), 1.0)
    p = 0.2 + value + 0.3 * max(-1.0, min(1.0, room)) + (aff - 1.0) + prop.get("sweetener", 0) / 20
    return p if raw else round(min(0.95, max(0.05, p)), 3)


def sensitive(world, a: str, b: str, start: int, days: int) -> list[str]:
    """Why a window is politically sensitive for a series between a and b (empty: it is not)."""
    lo, hi = start, start + days
    out = []
    for cyc in world.ftp.get("cycles", {}).values():
        for lg, rows in cyc.get("league_windows", {}).items():
            L = world.ftp_config["leagues"].get(lg, {})
            if lg != "ipl" and L.get("home_board") not in (a, b):
                continue
            for r in rows:
                s = abs_day(r["start"]["season"], r["start"]["week"])
                if s < hi and s + 7 * r["weeks"] > lo:
                    out.append(f"{lg.upper()} window")
        for e in cyc["events"]:
            s = d_abs(e["start"])
            if s < hi and s + 7 * e["weeks"] > lo:
                out.append(e["name"])
    season = day_of(start)["season"]
    B = world.ftp_config["boards"]
    for x in (a, b):
        if season_weeks(world, x, season) > 0.85 * B[x]["max_weeks_per_year"]:
            out.append(f"{world.teams[x].name} near its yearly limit")
    return list(dict.fromkeys(out))


def cost(world, board: str, opp: str, host: str, start: int, days: int) -> float:
    """Influence a series proposal costs: base x weight x (1 + reluctance x (1 - chance)) x (1 + sensitive)."""
    T = world.org_config["influence"]["tours"]
    chance = acceptance(world, dict(proposer=board, opponent=opp, host=host, start=start))
    c = INF.cost(world, board, "propose_tour") * (1 + T["reluctance"] * (1 - chance))
    if sensitive(world, board, opp, start, days):
        c *= 1 + T["sensitive"]
    return round(c, 1)


def new_id(world) -> str:
    world.politics["seq"] = world.politics.get("seq", 0) + 1
    return f"t{world.politics['seq']:05d}"


def propose(world, board: str, item: dict) -> tuple[dict | None, str]:
    opp, host = item.get("opponent"), item.get("host", board)
    B = world.ftp_config["boards"]
    if opp not in B or opp == board or opp not in world.teams or host not in (board, opp):
        return None, "choose another national board and a host (one of the two)"
    if no_bilateral(world, board, opp):
        return None, "these boards do not play bilateral cricket"
    counts = {"test": int(item.get("tests", 0) or 0), "odi": int(item.get("odis", 0) or 0), "t20": int(item.get("t20is", 0) or 0)}
    if any(not 0 <= counts[f] <= MAX_PER_FORMAT[f] for f in counts) or sum(counts.values()) == 0:
        return None, "1-5 matches per format, at least one match"
    days = layout_parts(world.ftp_config["settings"], counts)[1]
    away = opp if host == board else board
    start = item.get("start")
    start = abs_day(start["season"], start["week"]) if isinstance(start, dict) else None
    d = find_window(world, host, away, days, start)
    if d is None:
        return None, "no window where both boards are free in the published programme"
    sweet = max(0.0, float(item.get("sweetener", 0) or 0))
    price = cost(world, board, opp, host, d, days)
    if not INF.can_afford(world, board, price + sweet):
        return None, f"needs {price + sweet:.0f} influence"
    INF.spend(world, board, price, f"proposed a series with {world.teams[opp].name}")
    now = abs_week(world.date.season, world.date.week)
    prop = dict(id=new_id(world), proposer=board, opponent=opp, host=host, away=away, counts=counts, start=d, days=days,
                sweetener=sweet, status="open", created=[world.date.season, world.date.week], deadline=now + 2)
    prop["chance"] = acceptance(world, prop)
    world.politics.setdefault("tours", {})[prop["id"]] = prop
    return prop, ""


def accept(world, prop: dict) -> dict | None:
    """Puts the agreed series in the published cycle (if the window is still free). -> the tour."""
    if find_window(world, prop["host"], prop["away"], prop["days"], prop["start"]) is None:
        prop["status"] = "lapsed"
        return None
    if prop.get("sweetener"):
        if not INF.spend(world, prop["proposer"], prop["sweetener"], "series sweetener"):
            prop["sweetener"] = 0
        else:
            INF.earn(world, prop["opponent"], prop["sweetener"] / 2, "series sweetener received")
    c = str(cycle_of(world, day_of(prop["start"])["season"]))
    cyc = world.ftp["cycles"].get(c)
    if cyc is None:
        prop["status"] = "lapsed"
        return None
    n = 1 + sum(1 for t in cyc["tours"] if t.get("extra"))
    tour = tour_dict(world, prop["host"], prop["away"], prop["counts"], prop["start"], n)
    cyc["tours"].append(tour)
    prop["status"] = "accepted"
    prop["tour"] = tour["id"]
    workload(world, prop)
    return tour


def workload(world, prop: dict) -> None:
    """Boards near their yearly limit wear their national players down."""
    from ..people.relations import remember
    season = day_of(prop["start"])["season"]
    for b in (prop["host"], prop["away"]):
        if season_weeks(world, b, season) > 0.85 * world.ftp_config["boards"][b]["max_weeks_per_year"]:
            for pid in sorted({x for ids in world.squads.get(b, {}).values() for x in ids}):
                remember(world, world.players[pid], b, "workload")


def resolve_due(world, rng, events: list, ev) -> None:
    now = abs_week(world.date.season, world.date.week)
    for tid in sorted(world.politics.get("tours", {})):
        prop = world.politics["tours"][tid]
        if prop["status"] != "open":
            continue
        other = prop["opponent"]
        if world.teams[other].manager == "ai":
            ok = rng.random() < prop["chance"]
        elif prop.get("reply") is not None:
            ok = prop["reply"] == "yes"
        elif now >= prop["deadline"]:
            ok = False
        else:
            continue
        tour = accept(world, prop) if ok else None
        if not ok:
            prop["status"] = "declined"
        events.append(ev("tour_proposal_result", result_data(prop, tour), [prop["proposer"], other]))
    tours = world.politics.get("tours", {})
    for k in [k for k, v in tours.items() if v["status"] != "open" and v["created"][0] < world.date.season - 1]:
        del tours[k]


def result_data(prop: dict, tour: dict | None) -> dict:
    return dict(id=prop["id"], status=prop["status"], host=prop["host"], away=prop["away"],
                tour=tour["name"] if tour else None, start=day_of(prop["start"]))


def commitments(world, b: str, lo: int, hi: int) -> list[str]:
    """What keeps a board busy on days [lo, hi): its tours, hard ICC events, and league windows it keeps clear."""
    out = []
    B = world.ftp_config["boards"].get(b, {})
    for cyc in world.ftp.get("cycles", {}).values():
        for t in cyc["tours"]:
            if b in t["teams"] and any(d_abs(x["start"]) < hi and d_abs(x["end"]) >= lo for x in t["series"]):
                out.append(t["name"])
        for e in cyc["events"]:
            a = d_abs(e["start"])
            if b in e["participants"] and e["reservation"] == "hard" and a < hi and a + 7 * e["weeks"] > lo:
                out.append(e["name"])
        for lg, rows in cyc.get("league_windows", {}).items():
            L = world.ftp_config["leagues"].get(lg, {})
            if (L.get("home_board") == b and not B.get("plays_during_home_league", True)) or (lg == "ipl" and not B.get("plays_during_ipl", True)):
                for r in rows:
                    a = abs_day(r["start"]["season"], r["start"]["week"])
                    if a < hi and a + 7 * r["weeks"] > lo:
                        out.append(f"{lg.upper()} window")
    return list(dict.fromkeys(out))


def series_money(world, me: str, other: str, host: str) -> dict:
    """Per match and format, what a series earns or costs `me`: gate (host only), match fees (an XI), travel (visitor)."""
    from ..market.contracts import match_fee
    from . import economy as ECO
    E, S = world.org_config["economy"], world.ftp_config["settings"]
    out = {}
    for f in ("test", "odi", "t20"):
        days = S["match_days"][f]
        fx = dict(source={"kind": "tour"}, rules=f, home=host, away=other if host == me else me, stage="", days=days)
        gate = ECO.gate(world, fx)[1] if host == me else 0.0
        travel = 0.0 if host == me else -E["travel"]["tour_week"] * (days + 2) / 7
        out[f] = dict(gate=round(gate), fees=-round(match_fee(world, me, f) * 11), travel=round(travel))
        out[f]["net"] = sum(out[f].values())
    return out


def plan(world, board: str, start: int, weeks: int) -> dict:
    """The arrange-a-series menu for weeks [start, start + 7 x weeks): who is free, money, chances, cost."""
    lo, hi = start, start + 7 * weeks
    now = abs_week(world.date.season, world.date.week)
    cycles = world.ftp.get("cycles", {})
    end = abs_day(max(int(c) for c in cycles) + world.ftp_config["settings"]["cycle_years"], 1) if cycles else 0
    problems = []
    if lo < (now + 4) * 7:
        problems.append("A series has to start at least 4 weeks from now.")
    if hi > end:
        problems.append("Only weeks inside a published programme can be booked.")
    mine = commitments(world, board, lo - REST_DAYS, hi + REST_DAYS)
    if mine:
        problems.append("Your side is busy then: " + ", ".join(mine) + ".")
    B = world.ftp_config["boards"]
    season = day_of(lo)["season"]
    partners = []
    for o in sorted(b for b in B if b in world.teams and b != board):
        busy = commitments(world, o, lo - REST_DAYS, hi + REST_DAYS)
        why = ("does not play bilateral cricket with you" if no_bilateral(world, board, o)
               else "run by another manager" if world.teams[o].manager != "ai"
               else "busy: " + ", ".join(busy) if busy else None)
        chance = {h: acceptance(world, dict(proposer=board, opponent=o, host=h, start=lo), raw=True) for h in (board, o)}
        partners.append(dict(id=o, name=world.teams[o].name, free=why is None, why=why, chance=chance,
                             cost={h: cost(world, board, o, h, lo, hi - lo) for h in (board, o)},
                             sensitive=sensitive(world, board, o, lo, hi - lo),
                             strength=B[o]["commercial_power"], room=B[o]["target_weeks"] - season_weeks(world, o, season),
                             affinity=world.ftp.get("affinity", {}).get("|".join(sorted((board, o))), 1.0),
                             money={h: series_money(world, board, o, h) for h in (board, o)},
                             their_money={h: series_money(world, o, board, h) for h in (board, o)}))
    partners.sort(key=lambda p: (not p["free"], -max(p["chance"].values()), p["name"]))
    S = world.ftp_config["settings"]
    return dict(start=day_of(lo), end=day_of(hi - 1), weeks=weeks, days=hi - lo, ok=not problems, problems=problems,
                partners=partners, cost=INF.cost(world, board, "propose_tour"), influence=round(INF.balance(world, board), 1),
                my_weeks=season_weeks(world, board, season), my_target=B[board]["target_weeks"],
                layout=dict(match_days=S["match_days"], days_between_matches=S["days_between_matches"],
                            series_gap_days=S["series_gap_days"], order=S["combined_order"]),
                max_per_format=MAX_PER_FORMAT, sweetener_per_point=0.05)


def arrange(world, board: str, item: dict, rng) -> tuple[dict | None, dict | None, str]:
    """A manager's series in the weeks he picked, settled at once. -> (proposal, tour or None, error)."""
    weeks = int(item.get("weeks") or 0)
    counts = {"test": int(item.get("tests", 0) or 0), "odi": int(item.get("odis", 0) or 0), "t20": int(item.get("t20is", 0) or 0)}
    days = layout_parts(world.ftp_config["settings"], counts)[1]
    if weeks < 1 or days > 7 * weeks:
        return None, None, f"the series needs {-(-days // 7)} weeks; select more weeks"
    opp = item.get("opponent")
    if opp in world.teams and world.teams[opp].manager != "ai":
        return None, None, "that board is run by another manager"
    start = item.get("start") or {}
    lo = abs_day(start.get("season", 0), start.get("week", 1))
    busy = commitments(world, board, lo - REST_DAYS, lo + 7 * weeks + REST_DAYS) + \
        (commitments(world, opp, lo - REST_DAYS, lo + 7 * weeks + REST_DAYS) if opp in world.teams else [])
    if busy:
        return None, None, "the weeks are no longer free: " + ", ".join(busy)
    prop, why = propose(world, board, dict(item, start=day_of(w_abs(start) * 7)))
    if prop is None:
        return None, None, why
    prop["arranged"] = True
    tour = accept(world, prop) if rng.random() < prop["chance"] else None
    if tour is None and prop["status"] == "open":
        prop["status"] = "declined"
    return prop, tour, ""


def ai_propose(world, b: str, rng) -> dict | None:
    """An AI board fills a gap: a short white-ball series with a partner that has room."""
    I = world.org_config["influence"]
    if INF.balance(world, b) < I["ai"]["min_reserve"] + INF.cost(world, b, "propose_tour"):
        return None
    B = world.ftp_config["boards"]
    partners = sorted((o for o in B if o != b and o in world.teams), key=lambda o: (-B[o]["commercial_power"], o))
    random.Random(f"{world.seed}|tourpartner|{b}|{world.date.season}").shuffle(partners)
    for o in partners[:4]:
        prop, _ = propose(world, b, dict(opponent=o, host=b, odis=3, t20is=3))
        if prop:
            return prop
    return None


def reply(world, board: str, tid: str, answer: str) -> str:
    prop = world.politics.get("tours", {}).get(tid)
    if prop is None or prop["status"] != "open" or prop["opponent"] != board:
        return "no such proposal to your board"
    prop["reply"] = "yes" if answer == "yes" else "no"
    return ""


def upcoming(world, b: str) -> list:
    return [p for p in world.politics.get("tours", {}).values() if b in (p["proposer"], p["opponent"])]


def first_day(prop) -> int:
    return d_abs(day_of(prop["start"]))
