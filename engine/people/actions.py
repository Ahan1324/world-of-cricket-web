"""
A manager's captains, and how a player's terms for renewing his contract are answered.

captain {"team", "format", "player"}: the format's captain (the old one remembers losing it); Board screen.
demand_reply {"id", "answer": "accept" | "refuse" | "appease"}: terms a player named for renewing his domestic
contract (engine/people/intentions.contract_talks). Accepted, he signs on them when the contract ends; appeased
(influence), he signs on the usual terms; refused, he leaves when it ends. Terms named for an extension offer
(engine/market/actions.extension_terms): accepted, the extension is signed now on them; appeased, as offered;
refused, he stays on his current contract.
"""
from __future__ import annotations

from ..dates import abs_week
from ..events import Event
from ..org import influence as INF
from ..org.common import player_z, standing, team_formats
from .relations import remember


def _ev(date, kind, data, actors):
    return Event(kind, date.season, date.week, data=data, actors=actors)


def _rej(date, kind, manager, reason, actors=()):
    return [_ev(date, f"{kind}_rejected", dict(manager=manager, reason=reason), list(actors))]


def status_of(world, tid: str, pid: str) -> float:
    ids = [r.player for r in world.registrations if r.team == tid]
    if world.teams[tid].kind == "national":
        ids = sorted(set(ids) | set(x for f in world.squads.get(tid, {}).values() for x in f) | {pid})
    return standing(world, tid, ids, world.org_config).get(pid, 0.0)


def captain(world, manager: str, item: dict, rng, date) -> list:
    tid, pid, fmt = item.get("team"), item.get("player"), item.get("format")
    t, p = world.teams.get(tid), world.players.get(pid)
    if t is None or t.manager != manager or p is None:
        return _rej(date, "captain", manager, "not your team or unknown player", [tid or ""])
    fmts = team_formats(world, tid)
    if fmt not in fmts:
        fmt = fmts[0]
    return [set_captain(world, tid, fmt, pid, date)]


def set_captain(world, tid: str, fmt: str, pid: str, date) -> Event:
    """The new captain's status driver rises by itself; the old one remembers losing it."""
    caps = world.orgs[tid].setdefault("captain", {})
    old = caps.get(fmt)
    caps[fmt] = pid
    if old and old != pid and old in world.players and old not in caps.values():
        remember(world, world.players[old], tid, "captaincy_lost")
    return _ev(date, "captain_set", dict(team=tid, format=fmt, player=pid, name=world.players[pid].name), [tid, pid])


# ── terms for a renewal ──────────────────────────────────────────────────────────────────
def demand_reply(world, manager: str, item: dict, rng, date) -> list:
    d = world.politics.get("demands", {}).get(item.get("id"))
    if d is None or d["status"] != "open":
        return _rej(date, "demand_reply", manager, "no such open demand")
    t = world.teams.get(d["team"])
    if t is None or t.manager != manager:
        return _rej(date, "demand_reply", manager, "not your player", [d["team"]])
    return resolve_demand(world, d, item.get("answer", "refuse"), rng, date)


def resolve_demand(world, d: dict, answer: str, rng, date) -> list:
    tid, p = d["team"], world.players.get(d["player"])
    if p is None or p.retired or tid not in world.teams or not d.get("contract"):
        d["status"] = "lapsed"
        return []
    org = world.orgs[tid]
    ext = d.get("extension")
    reg = next((r for r in world.registrations if r.player == p.id and r.team == tid and r.kind == "domestic"), None)
    if ext and reg is None:
        d["status"] = "lapsed"
        return []
    note = ""
    if answer == "appease":
        cost = INF.cost(world, tid, "demand_appease", p, status_of(world, tid, p.id))
        if not INF.spend(world, tid, cost, f"appeased {p.name}"):
            answer = "refuse"
            note = "not enough influence to talk him round"
        else:
            remember(world, p, tid, "demand_accepted", 0.5)
            d.update(status="appeased")
            note = "signs on the usual terms when his contract ends"
            if ext:
                note = extend(world, p, tid, reg, ext["wage"], ext["years"], date)
            return [_ev(date, "demand_resolved", dict(id=d["id"], name=p.name, team=tid, kind=d["kind"], answer="appease",
                                                      influence=cost, note=note), [tid, p.id])]
    if answer == "accept":
        if d["kind"] == "pay_rise" and not ext:
            note = f"signs at {d.get('wage', 0):,.0f} a season when his contract ends"
        elif d["kind"] == "regular_place":
            org.setdefault("promises", {})[p.id] = (abs_week(date.season, date.week) if ext else d["deadline"]) + 8
        elif d["kind"] == "captaincy":
            fmts, squads = team_formats(world, tid), world.squads.get(tid, {})
            fmt = next((f for f in fmts if p.id in squads.get(f, [])), fmts[0])
            set_captain(world, tid, fmt, p.id, date)
            remember(world, p, tid, "backed")
        elif d["kind"] == "investment":
            from ..org.economy import set_budget
            set_budget(world, tid, {"facilities": org["budget"].get("facilities", 0) * 1.1})
        remember(world, p, tid, "demand_accepted")
        d["status"] = "accepted"
        if ext:
            note = extend(world, p, tid, reg, d.get("wage") or ext["wage"], ext["years"], date)
    else:
        remember(world, p, tid, "demand_refused")
        d["status"] = "refused"
        note = note or ("he stays on his current contract" if ext else "he leaves when his contract ends")
    return [_ev(date, "demand_resolved", dict(id=d["id"], name=p.name, team=tid, kind=d["kind"], answer=d["status"], note=note),
                [tid, p.id])]


def extend(world, p, tid: str, reg, wage: float, years: int, date) -> str:
    from ..market.contracts import make_terms
    reg.terms = make_terms(wage, date.cricket_season)
    reg.until = date.cricket_season + years - 1
    remember(world, p, tid, "extension")
    return f"extended to {reg.until} at {wage:,.0f} a season"


def ai_answer(world, d: dict) -> str:
    """An AI club's answer to a player's terms: give in when it is cheap or he is too important to lose."""
    tid, p = d["team"], world.players.get(d["player"])
    if p is None:
        return "refuse"
    st = status_of(world, tid, p.id)
    org = world.orgs[tid]
    kind = d["kind"]
    if kind == "pay_rise":
        return "accept" if org["cash"] > 0 and st >= 0.6 else "refuse"
    if kind == "regular_place":
        return "accept" if st >= 0.6 else "refuse"
    if kind == "captaincy":
        return "accept" if st >= 0.9 and (p.age_in(world.date.season) or 0) >= 27 else "refuse"
    if kind == "investment":
        return "accept" if org["cash"] > 0.2 * org["normal"] else "refuse"
    return "refuse"


def ai_captains(world, tid: str, date, force: bool = False) -> None:
    """Every format has a captain: where there is none (or he has gone), the senior star of the side (27+ preferred).
    A national side's comes from that format's squad; one who is out of it but still eligible keeps the job (the AI's
    squads take him back in, selection.refresh_ai_squads). A manager's own choice stays."""
    from ..org.squads import current
    from ..selection import pool
    t = world.teams[tid]
    caps = world.orgs[tid].setdefault("captain", {})
    regs = [r.player for r in world.registrations if r.team == tid]
    eligible = {p.id for p in pool(world, tid)} if t.kind == "national" else set(regs)
    for fmt in team_formats(world, tid):
        ids = sorted(current(world, tid, fmt)) if t.kind == "national" else regs
        cur = caps.get(fmt)
        p = world.players.get(cur) if cur else None
        if not force and p is not None and not p.retired and (cur in ids or (
                cur in eligible and p.plays(fmt, intl=t.kind == "national"))):
            continue
        best, bs = None, -1e9
        for pid in ids:
            p = world.players.get(pid)
            if p is None or p.retired:
                continue
            age = p.age_in(date.season) or 25
            s = player_z(p, (fmt,)) + (0.4 if 27 <= age <= 35 else 0.0)
            if s > bs:
                best, bs = pid, s
        if best:
            caps[fmt] = best
