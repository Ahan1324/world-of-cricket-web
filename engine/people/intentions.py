"""
What a player wants to do, read from his relationships and drivers.

  league appeal   the money and stage points he would get at an average franchise of a league: his worth in that
                  league against his best current pay, its fan base against the stage he expects
  NOC             desire for a league = 1 / (1 + exp(-appeal / appeal_scale)); national pull = 0.5 + 0.5 x
                  tanh(national relationship / noc_pull_curve) (less without a central contract). engine/noc.py
                  asks to skip national duty when desire beats pull; the board's policy then decides
  quit            national relationship below quit_relation and a league that appeals: he may quit
                  international cricket (franchise-only)
  terms           only when a domestic contract comes up for renewal (contract_talks): a star whose relationship
                  with the club has soured names the fix to his biggest drag as the price of signing again:
                  money -> pay rise, opportunity -> a regular place, status -> captaincy, success -> investment.
                  A manager's offer to extend a domestic contract early is met the same way (market/actions.offer).
                  Nobody makes demands otherwise, and franchise (auction, draft) and central contracts have none.
Player.intent keeps the summary for the UI and the AI.
"""
from __future__ import annotations

import math

from ..dates import abs_week, season_weeks_left
from ..org.common import player_z
from .drivers import money_points, stage_points
from .relations import relation

FIX = {"money": "pay_rise", "opportunity": "regular_place", "status": "captaincy", "success": "investment"}


def league_fans(world, lg: str) -> float:
    teams = world.competitions[lg].teams if lg in world.competitions else []
    vals = [world.orgs[t].get("num_fans", 0.0) for t in teams if t in world.orgs]
    return sum(vals) / len(vals) if vals else world.org_config["economy"]["num_fans"]["leagues"].get(lg, 0.5e6)


def best_pay(world, p, regs=None) -> float:
    regs = regs if regs is not None else [r for r in world.registrations if r.player == p.id]
    return max(((r.terms or {}).get("wage", 0.0) for r in regs), default=0.0)


def league_appeal(world, p, lg: str, regs=None, pay: float | None = None, zs: tuple | None = None) -> dict:
    """{appeal, money, stage, worth} of playing in a league for this player. zs: (his player_z over every format, his
    T20 one as the market values him), if already known."""
    from ..market.value import league_value
    worth = league_value(world, p, lg, zs[1] if zs else None)
    pay = best_pay(world, p, regs) if pay is None else pay
    total = pay
    m = money_points(world, p, "", worth, max(pay, worth * 0.25), total, "franchise")
    s, _ = stage_points(world, p, league_fans(world, lg), zs[0] if zs else player_z(p, ("t20", "odi", "test")),
                        "franchise")
    return dict(appeal=round(m + s, 1), money=round(m, 1), stage=round(s, 1), worth=round(worth))


def desire(world, p, lg: str) -> float:
    I = world.org_config["people"]["intentions"]
    return 1.0 / (1.0 + math.exp(-league_appeal(world, p, lg)["appeal"] / I["appeal_scale"]))


def pull(world, p) -> float:
    I = world.org_config["people"]["intentions"]
    return 0.5 + 0.5 * math.tanh(p.board_relation / I["noc_pull_curve"])


def update(world, p, regs, nat: str | None) -> dict:
    """His intentions now (stored in Player.intent)."""
    I = world.org_config["people"]["intentions"]
    z = player_z(p, ("t20", "odi", "test"))
    if z < I["min_z"]:
        p.intent = {}
        return p.intent
    pay = best_pay(world, p, regs)
    zs = (z, player_z(p, ("t20",), world.org_config["market"]["value"]["allrounder"]))
    home = {lg for lg, d in world.ftp_config["leagues"].items() if d.get("home_board") == nat}
    best = None
    for lg in sorted(world.org_config["market"]["leagues"]):
        if lg not in world.competitions:
            continue
        a = league_appeal(world, p, lg, regs, pay, zs)
        if best is None or a["appeal"] > best[1]["appeal"]:
            best = (lg, a)
    if best is None:
        p.intent = {}
        return p.intent
    lg, a = best
    d = 1.0 / (1.0 + math.exp(-a["appeal"] / I["appeal_scale"]))
    pl = pull(world, p) if nat else 0.0
    age = p.age_in(world.date.season) or 0
    p.intent = dict(league=lg, appeal=a["appeal"], desire=round(d, 2), pull=round(pl, 2),
                    wants_noc=bool(nat) and lg not in home and d > pl and a["appeal"] > 0,
                    prefers="league" if a["appeal"] > 0 else "home",
                    quit_risk=bool(nat) and p.board_relation < I["quit_relation"] and a["appeal"] > I["quit_appeal"]
                    and age >= I["quit_min_age"])
    return p.intent


def biggest_drag(drv: dict, among=None) -> str | None:
    pts = drv.get("points", {})
    neg = {k: v for k, v in pts.items() if v < 0 and (among is None or k in among)}
    return min(neg, key=lambda k: (neg[k], k)) if neg else None


def new_id(world) -> str:
    world.politics["seq"] = world.politics.get("seq", 0) + 1
    return f"d{world.politics['seq']:05d}"


def open_demands(world, pid: str) -> list[dict]:
    return [d for d in world.politics.get("demands", {}).values() if d["status"] == "open" and d["player"] == pid]


def contract_terms(world, pid: str, tid: str) -> dict | None:
    """The latest terms he named for his contract with this club this season (at renewal or for an extension)."""
    S = world.date.cricket_season
    rows = [d for d in world.politics.get("demands", {}).values()
            if d["player"] == pid and d["team"] == tid and d.get("contract") == S]
    return max(rows, key=lambda d: d["id"]) if rows else None


def terms_drag(world, p, tid: str) -> str | None:
    """The drag he wants fixed before he signs again with a domestic club, or None (he signs on the usual terms).
    Only a star (standing >= demand_star) whose relationship is below demand_relation names one: the biggest a
    club can fix. Below transfer_relation he will not sign at all, which is not a matter of terms."""
    from .actions import status_of
    I = world.org_config["people"]["intentions"]
    rel = relation(world, p, tid)
    if not I["transfer_relation"] <= rel < I["demand_relation"] or status_of(world, tid, p.id) < I["demand_star"]:
        return None
    return biggest_drag(p.drivers.get(tid, {}), FIX)


def name_terms(world, p, tid: str, drag: str, deadline: int, extension: dict | None = None) -> dict:
    """Records his terms (a demand tied to this season's contract) and returns them. extension: {wage, years} of the
    manager's extension offer they answer; a pay rise then asks for at least that wage."""
    from ..market.value import domestic_value
    from ..org.common import domestic_board, team_formats
    I = world.org_config["people"]["intentions"]
    d = world.date
    kind = FIX[drag]
    did = new_id(world)
    row = dict(id=did, player=p.id, name=p.name, team=tid, kind=kind, driver=drag, status="open",
               contract=d.cricket_season, created=[d.season, d.week], deadline=deadline)
    if extension:
        row["extension"] = dict(wage=float(extension["wage"]), years=int(extension["years"]))
    if kind == "pay_rise":
        ask = round(domestic_value(world, p, domestic_board(world, tid), team_formats(world, tid)) * (1 + I["pay_rise"]), -2)
        row["wage"] = max(ask, row.get("extension", {}).get("wage", 0.0))
    world.politics.setdefault("demands", {})[did] = row
    return row


def contract_talks(world, events: list, ev) -> None:
    """From season week talks_week to the one before renewals, every player in the last season of a domestic contract
    his club means to renew (the manager's choice, else the advice) is asked to sign again and may name terms
    (terms_drag). Once per contract: terms already named this season (for an extension too) stand."""
    from ..market.free_agency import club_regs, renewal_plan
    I = world.org_config["people"]["intentions"]
    d = world.date
    if d.season_week < I["talks_week"] or d.season_last_week:
        return
    renewal = abs_week(d.season, d.week) + season_weeks_left(d.week) - 1
    for tid, regs in sorted(club_regs(world).items()):
        if tid not in world.orgs:
            continue
        for pid, want in sorted(renewal_plan(world, tid, regs).items()):
            if not want or contract_terms(world, pid, tid) is not None:
                continue
            p = world.players[pid]
            drag = terms_drag(world, p, tid)
            if drag is None:
                continue
            row = name_terms(world, p, tid, drag, renewal)
            events.append(ev("player_demand", dict(id=row["id"], kind=row["kind"], driver=drag, name=p.name, team=tid,
                                                   contract=True, wage=row.get("wage")), [tid, pid]))


def maybe_quit(world, p, nat: str, rng, events: list, ev) -> None:
    I = world.org_config["people"]["intentions"]
    if not p.intent.get("quit_risk") or p.franchise_only:
        return
    if rng.random() < I["quit_chance"]:
        p.franchise_only = True
        world.registrations = [x for x in world.registrations if not (x.player == p.id and x.kind == "national")]
        events.append(ev("player_franchise_only", dict(reason=f"fell out with the board and chose the {p.intent['league'].upper()}"),
                         [p.id, nat]))


def declines_central(world, p, board: str, rng) -> bool:
    I = world.org_config["people"]["intentions"]
    if relation(world, p, board) >= I["decline_relation"]:
        return False
    appeal = p.intent.get("appeal", -99)
    return appeal > I["decline_appeal"] and rng.random() < I["decline_chance"]
