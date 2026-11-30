"""
Retiring from international cricket in a format, for a reason, and the board's answer.

At season end (lifecycle/population.retirements) a capped player may retire from a format for his country. His
chance is the career's age hazard (lifecycle settings.json retirement: his age and level) times a factor per reason
(retirement.reasons):
  age          the hazard itself: the career winding down
  opportunity  out of that format's squad
  workload     past workload_age, in two or more international squads and over workload_days of cricket: he sheds
               his least valued international format to prolong the others
  money        what he would gain as a freelancer in the leagues against what his board pays him and lets him
               play (money_gap): a central contract and generous NOCs keep him
  relation     his relationship with the board below zero
  high         his side won that format's ICC event this season: he goes out on a high
From season week consider_week, a player whose chance reaches consider_at lets his board know (politics
["retirements"], event player_mulls_retirement) and the board may answer once before season end (decision
retire_talk {"id", "answer"}):
  pay_rise  his central contract's retainer up by pay_rise: takes away money (centrally contracted players only)
  rest      a workload deal: next season he skips bilateral matches in that format and plays its ICC events
  place     a promised place in that format's squad (a broken promise is remembered): takes away opportunity
  talk      influence (retire_talk): takes away relation and cuts the rest by talk_cut; he feels backed
  let_go    nothing
AI boards answer at once for players who matter to the side (standing ai_keep or more), by his main reason.
"""
from __future__ import annotations

import math

from ..dates import abs_week
from ..events import Event
from ..lifecycle.population import FORMATS, format_z, hazard

ANSWERS = ("pay_rise", "rest", "place", "talk", "let_go")
FIXES = {"pay_rise": "money", "rest": "workload", "place": "opportunity"}


def settings(cfg) -> dict:
    R = cfg["retirement"]
    if "reasons" not in R:                     # a save from before the reasons
        from ..lifecycle import load_default_config
        R["reasons"] = load_default_config()["retirement"]["reasons"]
    return R["reasons"]


def board_of(world, p) -> str | None:
    return next((t.id for t in world.teams.values() if t.kind == "national" and t.name == p.nationality), None)


def in_squads(world) -> set:
    """(player, format) in a national squad: the squad picked, else (at the start) the real recent internationals."""
    out = set()
    for tid, t in world.teams.items():
        if t.kind != "national":
            continue
        sq = world.squads.get(tid) or {}
        since = ((world.orgs or {}).get(tid) or {}).get("squad_since") or {}
        for f in FORMATS:
            out |= {(x, f) for x in (sq.get(f) or since.get(f) or ())}
    return out


def money_gap(world, p, b: str, Q: dict) -> float:
    """What he would gain a season as a freelancer, against what he keeps as an international: (free - kept) /
    (kept + his board's pay + money_floor). free: his worth in his home leagues plus his money_leagues best foreign
    ones (none if his board never releases players: retiring does not free him); kept: home leagues plus his board's
    max_foreign_leagues best foreign ones, each x the share of it international duty leaves (money_share by the
    board's NOC policy for that league); board's pay: his central retainer and a season's match fees."""
    from ..fixtures import league_country
    from ..market.value import league_value
    noc = world.ftp_config["boards"].get(b, {}).get("noc", {})
    lgs = sorted(lg for lg in world.org_config["market"]["leagues"] if lg in world.competitions)
    if not lgs:
        return 0.0
    from ..org.common import player_z
    z = player_z(p, ("t20",), world.org_config["market"]["value"]["allrounder"])
    vals = {lg: league_value(world, p, lg, z) for lg in lgs}
    home = sum(v for lg, v in vals.items() if league_country(world, lg) == p.nationality)
    foreign = [(v, lg) for lg, v in vals.items() if league_country(world, lg) != p.nationality]
    if noc.get("default") == "never":
        return 0.0
    free = home + sum(sorted((v for v, _ in foreign), reverse=True)[:Q["money_leagues"]])
    share = [v * Q["money_share"].get(noc.get(lg, noc.get("default", "always")), 1.0) for v, lg in foreign]
    kept = home + sum(sorted(share, reverse=True)[:noc.get("max_foreign_leagues", 99)])
    reg = next((r for r in world.registrations if r.player == p.id and r.team == b and r.kind == "national"), None)
    from ..market.contracts import match_fee
    pay = ((reg.terms or {}).get("wage", 0.0) if reg and (reg.terms or {}).get("grade") else 0.0) +         sum(match_fee(world, b, f) * n for f, n in Q["fee_matches"].items() if p.plays(f, intl=True))
    return max(0.0, free - kept) / (kept + pay + Q["money_floor"])


def match_days(m: dict, Q: dict) -> float:
    return sum(n * (Q["test_days"] if f == "test" else 1.0) for f, n in (m or {}).items())


def load_of(world, pid: str, Q: dict, now: dict | None = None) -> float:
    """His season's cricket in match days: last season's or this one's so far (now: this season's matches by
    format, else the running record), whichever is more."""
    if now is None:
        now = ((world.meta.get("season_play") or {}).get(pid) or {}).get("m", {})
    return max(world.meta.get("workload", {}).get(pid, 0.0), match_days(now, Q))


def icc_winners(world, season: int) -> set:
    """(board, format) of the ICC events (not qualifiers) won this cricket season."""
    from ..dates import season_of
    from ..icc import editions
    out = set()
    for e in editions(world):
        res, st = e.get("result") or {}, e.get("start") or {}
        if res.get("champion") and "qualifier" not in e["event"] and st and \
                season_of(st["season"], st["week"]) == season:
            out.add((res["champion"], e.get("format")))
    return out


def talks(world) -> dict:
    return world.politics.setdefault("retirements", {})


def talk_of(world, pid: str, f: str, season: int) -> dict | None:
    return next((r for r in talks(world).values() if r["player"] == pid and r["format"] == f and r["season"] == season), None)


def reasons(world, cfg, p, f: str, season: int, squads: set, load: float, won: set) -> tuple[float, dict]:
    """(his chance of retiring from format f for his country this season, {reason: factor}). The age hazard is
    the base; each other reason is a factor on it, and the board's answer (if any) takes its reason away."""
    R, Q = cfg["retirement"], settings(cfg)
    age = season - p.birth_year
    h = hazard(cfg, age + R["intl_offset"][f], format_z(p, f), False, False, R["format_max_age"][f])
    fac = {}
    if (p.id, f) not in squads:
        fac["opportunity"] = R["unselected_multiplier"]
    mine = [g for g in FORMATS if (p.id, g) in squads and p.plays(g, intl=True)]
    if len(mine) >= 2 and age >= Q["workload_age"] and load > Q["workload_days"]:
        if f == min(mine, key=lambda g: (format_z(p, g), FORMATS.index(g))):
            fac["workload"] = math.exp(Q["workload_weight"] * (load / Q["workload_days"] - 1))
    b = board_of(world, p)
    gap = money_gap(world, p, b, Q) if b and world.org_config else 0.0
    if gap > Q["money_from"]:
        fac["money"] = math.exp(Q["money_weight"] * (gap - Q["money_from"]))
    if p.board_relation < 0:
        fac["relation"] = math.exp(Q["relation_weight"] * -p.board_relation / 100)
    if age >= Q["high_age"] and (b, f) in won:
        fac["high"] = Q["high_multiplier"]
    t = talk_of(world, p.id, f, season)
    cut = 1.0
    if t and t.get("answer") in FIXES:
        fac.pop(FIXES[t["answer"]], None)
    elif t and t.get("answer") == "talk":
        fac.pop("relation", None)
        cut = Q["talk_cut"]
    c = h * Q["base_share"] * cut
    for v in fac.values():
        c *= v
    return min(1.0, c), fac


def main_reason(fac: dict) -> str:
    big = max(fac.items(), key=lambda kv: (kv[1], kv[0]), default=None)
    return big[0] if big and big[1] > 1.2 else "age"


def candidates(world):
    """Capped players still playing a format for their country: (player, board, formats)."""
    capped = world.meta.get("capped", {})
    for k in sorted(capped):
        p = world.players.get(k)
        if p is None or p.retired or p.birth_year is None or p.franchise_only:
            continue
        fs = [f for f in FORMATS if p.plays(f, intl=True)]
        b = board_of(world, p)
        if fs and b and b in world.orgs:
            yield p, b, fs


def consider(world, events: list, ev) -> None:
    """Weekly from consider_week: players whose chance of retiring from a format this season reaches consider_at
    tell their board (once a format a season). AI boards answer at once."""
    if not world.lifecycle_config or "retirement" not in world.lifecycle_config:
        return
    cfg, d = world.lifecycle_config, world.date
    Q = settings(cfg)
    if d.season_week < Q["consider_week"] or d.season_last_week:
        return
    season = d.cricket_season
    squads, won = in_squads(world), icc_winners(world, season)
    from .intentions import new_id
    for p, b, fs in list(candidates(world)):
        load = load_of(world, p.id, Q)
        for f in fs:
            if talk_of(world, p.id, f, season):
                continue
            c, fac = reasons(world, cfg, p, f, season, squads, load, won)
            if c < Q["consider_at"]:
                continue
            tid = new_id(world)
            row = dict(id=tid, player=p.id, name=p.name, board=b, format=f, season=season, status="open",
                       reason=main_reason(fac), chance=round(c, 2), factors={k: round(v, 2) for k, v in fac.items()},
                       created=[d.season, d.week], answer=None)
            talks(world)[tid] = row
            events.append(ev("player_mulls_retirement", dict(id=tid, name=p.name, format=f, reason=row["reason"],
                                                             chance=row["chance"]), [b, p.id]))
            if world.teams[b].manager == "ai":
                events += answer(world, row, ai_answer(world, row), d)


def ai_answer(world, row: dict) -> str:
    """By his worth to the side and his main reason: a contracted player wanting money gets a rise, a tired one a
    workload deal, a star with no fix on offer is talked to; the rest go (a board that dropped him lets him go)."""
    from ..market.contracts import is_contracted
    from ..org import influence as INF
    from .actions import status_of
    Q = settings(world.lifecycle_config)
    b, pid = row["board"], row["player"]
    s = status_of(world, b, pid)
    if s < Q["ai_keep"] or row["reason"] == "opportunity":
        return "let_go"
    if row["reason"] == "money" and is_contracted(world, pid, b):
        return "pay_rise"
    if row["reason"] == "workload":
        return "rest"
    if s >= Q["ai_talk"] and INF.can_afford(world, b, INF.cost(world, b, "retire_talk", world.players[pid], s)):
        return "talk"
    return "let_go"


def reply(world, manager: str, item: dict, rng, date) -> list:
    """A manager's answer (decision retire_talk {"id", "answer"})."""
    row = talks(world).get(item.get("id"))
    if row is None or row["status"] != "open":
        return [Event("retire_talk_rejected", date.season, date.week, data=dict(manager=manager, reason="no such open talk"))]
    t = world.teams.get(row["board"])
    if t is None or t.manager != manager:
        return [Event("retire_talk_rejected", date.season, date.week, data=dict(manager=manager, reason="not your player"),
                      actors=[row["board"]])]
    return answer(world, row, item.get("answer", "let_go"), date)


def answer(world, row: dict, a: str, date) -> list:
    from ..market.contracts import is_contracted
    from ..org import influence as INF
    from .actions import status_of
    from .relations import remember
    Q = settings(world.lifecycle_config)
    b, p, f = row["board"], world.players[row["player"]], row["format"]
    note = ""
    if a not in ANSWERS:
        a = "let_go"
    if a == "pay_rise":
        reg = next((r for r in world.registrations if r.player == p.id and r.team == b and r.kind == "national"), None)
        if reg is None or not is_contracted(world, p.id, b):
            a, note = "let_go", "he has no central contract to improve"
        else:
            reg.terms = dict(reg.terms, wage=round(reg.terms.get("wage", 0.0) * (1 + Q["pay_rise"]), -2))
            remember(world, p, b, "demand_accepted")
            note = f"his retainer rises to {reg.terms['wage']:,.0f}"
    elif a == "rest":
        note = f"he will skip bilateral {LABEL[f]}s next season and play the ICC events"
    elif a == "place":
        now = abs_week(date.season, date.week)
        world.orgs[b].setdefault("promises", {})[p.id] = now + Q["promise_weeks"]
        sq = world.squads.setdefault(b, {}).setdefault(f, [])
        if p.id not in sq:
            sq.append(p.id)
        remember(world, p, b, "backed")
        note = f"promised a place in the {LABEL[f]} squad"
    elif a == "talk":
        cost = INF.cost(world, b, "retire_talk", p, status_of(world, b, p.id))
        if not INF.spend(world, b, cost, f"talked {p.name} out of retiring"):
            a, note = "let_go", "not enough influence to talk him round"
        else:
            remember(world, p, b, "backed")
            note = f"{cost:g} influence"
    row.update(status="answered", answer=a, answered=[date.season, date.week])
    return [Event("retire_talk", date.season, date.week, data=dict(id=row["id"], name=p.name, format=f, answer=a,
                                                                    note=note), actors=[b, p.id])]


LABEL = {"test": "Test", "odi": "ODI", "t20": "T20I"}


def rested(world, pid: str, fixture: dict, fmt: str) -> bool:
    """Whether a workload deal keeps him out of this international fixture (bilateral matches in the format, the
    season after the deal and the rest of the one it was made in)."""
    if fixture["source"]["kind"] == "icc":
        return False
    S = world.date.cricket_season
    return any(r["player"] == pid and r["format"] == fmt and r.get("answer") == "rest" and r["status"] != "retired"
               and r["season"] <= S <= r["season"] + 1 for r in world.politics.get("retirements", {}).values())


def settle(world, season: int, play: dict, steps: list) -> None:
    """Season end, after retirements: talks are closed (retired or stayed), workloads kept for next season's
    reasons, old talks dropped."""
    gone = {(k, f) for k, f, *_ in steps}
    for k, r in list(talks(world).items()):
        if r["season"] == season and r["status"] != "retired":
            p = world.players.get(r["player"])
            out = p is None or not p.plays(r["format"], intl=True) or (r["player"], r["format"]) in gone
            r["status"] = "retired" if out else "stayed"
        if r["season"] < season - 1:
            del talks(world)[k]
    if world.lifecycle_config and "retirement" in world.lifecycle_config:
        Q = settings(world.lifecycle_config)
        world.meta["workload"] = {k: round(match_days(v.get("m", {}), Q), 1) for k, v in sorted(play.items())
                                  if match_days(v.get("m", {}), Q) > 0}
