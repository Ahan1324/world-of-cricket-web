"""Market decisions from managers: offers, releases, central contracts, retentions and loans. Each returns events;
a refusal is an event with the reason (nothing changes)."""
from __future__ import annotations

from ..events import Event
from ..org import influence as INF
from ..org.common import domestic_board, standing
from ..people.relations import remember
from . import contracts as CT
from . import free_agency as FA
from .value import team_value


def _ev(date, kind, data, actors):
    return Event(kind, date.season, date.week, data=data, actors=actors)


def _owned(world, manager, tid) -> bool:
    t = world.teams.get(tid)
    return t is not None and t.manager == manager


def reject(date, kind, manager, item, reason) -> list:
    return [_ev(date, f"{kind}_rejected", dict(manager=manager, item=item, reason=reason), [item.get("team") or item.get("board") or ""])]


def apply(world, manager: str, kind: str, item: dict, rng, date) -> list:
    item = item or {}
    if kind == "contract_offer":
        return offer(world, manager, item, rng, date)
    if kind == "contract_release":
        return release(world, manager, item, rng, date)
    if kind == "central_contracts":
        return central(world, manager, item, rng, date)
    if kind == "retain":
        from .league_market import set_retentions
        return set_retentions(world, manager, item, date)
    if kind == "loan":
        from .league_market import loan
        return loan(world, manager, item, rng, date)
    return reject(date, kind, manager, item, "unknown")


def offer(world, manager, item, rng, date) -> list:
    tid, pid = item.get("team"), item.get("player")
    p = world.players.get(pid)
    if not _owned(world, manager, tid) or p is None or p.retired:
        return reject(date, "contract_offer", manager, item, "not your team or unknown player")
    try:
        wage, years = float(item.get("wage", 0)), max(1, min(5, int(item.get("years", 2))))
    except (TypeError, ValueError):
        return reject(date, "contract_offer", manager, item, "bad terms")
    t = world.teams[tid]
    own = next((r for r in world.registrations if r.player == pid and r.team == tid), None)
    value = team_value(world, p, tid)
    if own is not None:
        if own.kind == "national":
            return reject(date, "contract_offer", manager, item, "national players get central contracts")
        if own.kind == "domestic":
            ev = extension_terms(world, manager, p, tid, wage, years, value, date)
            if ev is not None:
                return ev
        o = dict(team=tid, wage=wage, value=value, regular=0.8)
        if FA.choose(world, p, [o], rng) is None:
            return [_ev(date, "offer_rejected", dict(player=pid, name=p.name, team=tid, wage=wage, extension=True), [tid, pid])]
        own.terms = CT.make_terms(wage, date.cricket_season)
        own.until = date.cricket_season + years - 1
        remember(world, p, tid, "extension")
        return [_ev(date, "offer_accepted", dict(player=pid, name=p.name, team=tid, wage=wage, extension=True), [tid, pid])]
    if t.kind == "domestic":
        b = domestic_board(world, tid)
        if any(r.player == pid and r.competition == f"dom-{b}" for r in world.registrations):
            return reject(date, "contract_offer", manager, item, "under contract with another club")
        if p.nationality != world.teams[b].name:
            slots = world.org_config["market"]["domestic"]["overseas_slots"]
            have = sum(1 for r in world.registrations if r.team == tid and world.players[r.player].nationality != world.teams[b].name)
            if have >= slots.get(b, slots["default"]):
                return reject(date, "contract_offer", manager, item, "no overseas place left")
        world.market.setdefault("offers", {}).setdefault(pid, [])
        world.market["offers"][pid] = [o for o in world.market["offers"][pid] if o["team"] != tid] + [
            dict(team=tid, wage=round(wage, -2), years=years, kind="domestic")]
        return [_ev(date, "offer_made", dict(player=pid, name=p.name, team=tid, wage=wage), [tid, pid])]
    if t.kind == "franchise":
        from .league_market import direct_signing
        return direct_signing(world, manager, tid, p, wage, years, rng, date)
    return reject(date, "contract_offer", manager, item, "national players get central contracts")


def extension_terms(world, manager: str, p, tid: str, wage: float, years: int, value: float, date) -> list | None:
    """A soured star asked to extend a domestic contract names his terms first (people.intentions.terms_drag),
    answered in Contracts within extension_deadline weeks; None when he answers the offer as it stands."""
    from ..dates import abs_week
    from ..people import intentions as INT
    I = world.org_config["people"]["intentions"]
    cur = INT.contract_terms(world, p.id, tid)
    if cur is not None and cur["status"] == "open":
        return reject(date, "contract_offer", manager, dict(team=tid, player=p.id), "he has named his terms: answer them in Contracts")
    if wage < world.org_config["market"]["player_choice"]["reject_below"] * value:
        return None
    drag = INT.terms_drag(world, p, tid)
    if drag is None:
        return None
    row = INT.name_terms(world, p, tid, drag, abs_week(date.season, date.week) + I["extension_deadline"],
                         extension=dict(wage=wage, years=years))
    return [_ev(date, "player_demand", dict(id=row["id"], kind=row["kind"], driver=drag, name=p.name, team=tid,
                                            contract=True, extension=True, wage=row.get("wage")), [tid, p.id])]


def release(world, manager, item, rng, date) -> list:
    tid, pid = item.get("team"), item.get("player")
    if not _owned(world, manager, tid):
        return reject(date, "contract_release", manager, item, "not your team")
    r = next((x for x in world.registrations if x.player == pid and x.team == tid and x.kind != "national"), None)
    if r is None:
        return reject(date, "contract_release", manager, item, "not under contract with this team")
    p = world.players[pid]
    org = world.orgs[tid]
    if not item.get("now"):
        org.setdefault("renewals", {})[pid] = "renew" if item.get("choice") == "renew" else "release"
        return [_ev(date, "renewal_choice", dict(player=pid, name=p.name, team=tid, choice=org["renewals"][pid]), [tid])]
    st = standing(world, tid, [x.player for x in world.registrations if x.team == tid], world.org_config).get(pid, 0.0)
    cushion = bool(item.get("cushion"))
    cost = INF.cost(world, tid, "release", p, st, cushion=cushion)
    if not INF.spend(world, tid, cost, f"released {p.name}"):
        return reject(date, "contract_release", manager, item, f"needs {cost:.0f} influence (his standing with the public)")
    owed = FA.release(world, r)
    d = remember(world, p, tid, "released", cushion=cushion)
    return [_ev(date, "player_released", dict(player=pid, name=p.name, team=tid, payout=owed, influence=cost, relation=d), [tid, pid])]


def central(world, manager, item, rng, date) -> list:
    b = item.get("board")
    t = world.teams.get(b)
    if t is None or t.kind != "national" or t.manager != manager:
        return reject(date, "central_contracts", manager, item, "not this manager's board")
    grades = {k: v for k, v in (item.get("grades") or {}).items() if v in CT.GRADES or v is None}
    cur = {r.player: r.terms["grade"] for r in world.registrations if r.team == b and r.kind == "national" and (r.terms or {}).get("grade")}
    cur.update(grades)
    rows = CT.award(world, b, {k: v for k, v in cur.items() if v}, rng)
    return [_ev(date, "central_contracts", dict(team=b, changes=len(rows),
                                                declined=[r["name"] for r in rows if r["result"] == "declined"],
                                                unhappy=[r["name"] for r in rows if r.get("relation", 0) < 0][:10]), [b])]
