"""
Domestic contracts and free agency.

At season end (before retirements and the intake) every domestic contract in its last season is renewed or
let go. AI clubs keep the best of their squad by value (not the oldest); a manager's club follows his
choices (Organisation > Contracts), else the same advice. A player turns a renewal down when his relation
with the club is very poor. A star whose relation has soured names his terms in the weeks before
(engine/people/intentions.contract_talks): met, he signs on them (a pay rise is his new wage); refused or
unanswered, he leaves when the contract ends. Players without a club in their own board's domestic
game are free agents: clubs make offers (AI clubs by need and budget, managers through contract_offer) and
each player takes the offer he scores best (engine/market/free_agency.choose), or none if all are below
his worth. Clubs never drop below min_squad: they are topped up from free agents at the floor wage.
"""
from __future__ import annotations

from collections import defaultdict

from ..model import Registration
from ..org.common import domestic_board, domestic_wage_band, player_z, team_formats
from ..org.economy import post, wage_bill
from ..people.relations import relation, remember
from .contracts import make_terms, remaining
from .value import domestic_value


def clubs_of(world, board: str) -> list[str]:
    from ..lifecycle.playing import club_id
    d = world.lifecycle_config.get("domestic", {}).get(board, {})
    return [club_id(board, c) for c in d.get("clubs", []) if club_id(board, c) in world.teams]


def domestic_boards(world) -> list[str]:
    return [b for b in world.lifecycle_config.get("domestic", {}) if b in world.teams]


def club_regs(world) -> dict[str, list]:
    out = defaultdict(list)
    for r in world.registrations:
        if r.kind == "domestic":
            out[r.team].append(r)
    return out


def free_agents(world, board: str, regs=None) -> list:
    """Active players of this board's nationality with no club in its domestic game."""
    name = world.teams[board].name
    have = {r.player for r in world.registrations if r.kind == "domestic" and r.competition == f"dom-{board}"}
    return sorted((p for p in world.players.values() if not p.retired and p.state and p.nationality == name
                   and p.id not in have and not p.placeholder), key=lambda p: p.id)


def target_size(world, tid: str) -> int:
    b = domestic_board(world, tid)
    d = world.lifecycle_config["domestic"].get(b, {})
    return int(world.meta.get("club_target", {}).get(tid, d.get("squad_size", 20)))


# ── how a player chooses ────────────────────────────────────────────────────
def score(world, p, tid: str, wage: float, value: float, rng, regular: float = 0.5) -> float:
    """An offer in relationship points: the money, opportunity, stage and success drivers he would have there
    (engine/people/drivers.py), plus his relationship with the team and its employer reputation, plus noise."""
    from ..people.drivers import money_points, stage_points
    C, Pp = world.org_config["market"]["player_choice"], world.org_config["people"]
    kind = world.teams[tid].kind
    org = world.orgs.get(tid, {})
    total = sum((r.terms or {}).get("wage", 0.0) for r in world.registrations if r.player == p.id)
    s = money_points(world, p, tid, wage, value, total, kind)
    s += C["regular"] * Pp["kinds"][kind]["opportunity"] * (regular - 0.5)
    s += stage_points(world, p, org.get("num_fans", 0.0), player_z(p, ("t20", "odi", "test")), kind)[0]
    h = (org.get("history") or [{}])[-1]
    if h.get("played"):
        s += Pp["success"]["scale"] * Pp["kinds"][kind]["success"] * (h["won"] / h["played"] - 0.5) * 2
    s += C["relation"] * relation(world, p, tid) + C["reputation"] * org.get("reputation", 0.0)
    return s + rng.gauss(0, C["noise"])


def regular_chance(world, p, tid: str, regs) -> float:
    fmts = team_formats(world, tid)
    mine = player_z(p, fmts)
    better = sum(1 for r in regs if r.player in world.players and player_z(world.players[r.player], fmts) > mine)
    return 1.0 if better < 9 else 0.6 if better < 13 else 0.25


def choose(world, p, offers: list[dict], rng) -> dict | None:
    """The offer he takes (or None): the best score among offers worth at least reject_below of his value."""
    C = world.org_config["market"]["player_choice"]
    best, best_s = None, -1e9
    for o in sorted(offers, key=lambda o: (o["team"], o["wage"])):
        if o["wage"] < C["reject_below"] * o["value"]:
            continue
        s = score(world, p, o["team"], o["wage"], o["value"], rng, o.get("regular", 0.5))
        if s > best_s:
            best, best_s = o, s
    return best


def sign(world, p, tid: str, wage: float, years: int, short: bool = False) -> Registration:
    b = domestic_board(world, tid)
    reg = Registration(p.id, tid, f"dom-{b}", "domestic", world.date.season)
    reg.terms = make_terms(wage, world.date.cricket_season, short=short)
    reg.until = world.date.cricket_season + max(1, years) - 1
    world.register(reg)
    if tid not in p.relations:
        p.relations[tid] = 10
    return reg


# ── season-end renewals ──────────────────────────────────────────────────────
def renewal_advice(world, tid: str, regs: list) -> dict[str, bool]:
    """Which of a club's expiring players the AI would keep: the best renew_keep share of the squad by value (more
    for his years at the club, contracts.loyalty), rarely anyone past renew_age_cut."""
    from .contracts import loyalty
    M = world.org_config["market"]["domestic"]
    b = domestic_board(world, tid)
    fmts = team_formats(world, tid)
    val = {r.player: domestic_value(world, world.players[r.player], b, fmts) * (1 + loyalty(world, r))
           for r in regs if r.player in world.players}
    order = sorted(val, key=lambda k: (-val[k], k))
    keep_n = max(M["min_squad"], int(round(M["renew_keep"] * min(len(order), target_size(world, tid) + M["max_over_target"]))))
    keep = set(order[:keep_n])
    out = {}
    for r in regs:
        if r.until is None or r.until > world.date.cricket_season or r.player not in world.players:
            continue
        p = world.players[r.player]
        age = p.age_in(world.date.cricket_season + 1) or 26
        out[r.player] = r.player in keep and (age <= M["renew_age_cut"] or order.index(r.player) < 5)
    return out


def renewal_plan(world, tid: str, regs: list) -> dict[str, bool]:
    """Expiring players -> whether the club renews: a manager's choice where he made one, else the advice."""
    advice = renewal_advice(world, tid, regs)
    org = world.orgs.get(tid, {})
    choices = org.get("renewals", {}) if world.teams[tid].manager != "ai" else {}
    return {pid: choices.get(pid, "renew" if a else "release") == "renew" for pid, a in advice.items()}


def season_renewals(world, rng, events: list, ev) -> None:
    """Every domestic contract in its last season is renewed or ends. ev(kind, data, actors) makes an Event."""
    from ..people.intentions import contract_terms
    M = world.org_config["market"]["domestic"]
    S = world.date.cricket_season
    gone = set()
    for tid, regs in sorted(club_regs(world).items()):
        org = world.orgs.get(tid)
        if org is None:
            continue
        plan = renewal_plan(world, tid, regs)
        mine = world.teams[tid].manager != "ai"
        b = domestic_board(world, tid)
        kept, left = [], []
        for r in sorted(regs, key=lambda r: r.player):
            if r.player not in plan:
                continue
            p = world.players[r.player]
            terms = contract_terms(world, r.player, tid)
            if terms is not None and terms["status"] == "open":
                terms["status"] = "lapsed"
            if plan[r.player]:
                wage = domestic_value(world, p, b, team_formats(world, tid))
                unhappy = relation(world, p, tid) < world.org_config["people"]["intentions"]["transfer_relation"]
                if unhappy:
                    left.append((r.player, "turned down a new contract"))
                elif terms is not None and terms["status"] in ("refused", "lapsed"):
                    if terms["status"] == "lapsed":
                        remember(world, p, tid, "demand_refused")
                    left.append((r.player, "left when his terms were not met"))
                else:
                    if terms is not None and terms["status"] == "accepted" and terms.get("wage"):
                        wage = terms["wage"]
                    r.terms = make_terms(wage, S + 1)
                    r.until = S + rng.randint(*M["years"])
                    kept.append(r.player)
                    continue
            else:
                left.append((r.player, "released at the end of his contract"))
                remember(world, p, tid, "not_renewed")
            gone.add((r.player, tid))
        org["renewals"] = {}
        if mine and (kept or left):
            events.append(ev("contracts_settled", dict(team=tid, renewed=len(kept), left=len(left),
                                                       names=[world.players[k].name for k, _ in left][:12]), [tid]))
    if gone:
        world.registrations = [r for r in world.registrations if (r.player, r.team) not in gone]


# ── offers and signings ──────────────────────────────────────────────────────
def ai_offers(world, board: str, fas: list, regs_by_club: dict, rng) -> list[dict]:
    """Offers from AI clubs that are short of their target size (and can afford it), best free agents first."""
    M = world.org_config["market"]["domestic"]
    out = []
    taken = set()
    clubs = sorted(clubs_of(world, board), key=lambda t: (len(regs_by_club.get(t, [])) - target_size(world, t), t))
    by_value = sorted(fas, key=lambda p: (-domestic_value(world, p, board), p.id))
    for tid in clubs:
        if world.teams[tid].manager != "ai":
            continue
        org = world.orgs[tid]
        need = target_size(world, tid) - len(regs_by_club.get(tid, []))
        if need <= 0:
            continue
        bill = wage_bill(world, tid, regs_by_club.get(tid, []))
        room = max(0.0, org["budget"].get("wages", 0) * 1.1 - bill) if org["cash"] > 0 else 0.0
        fmts = team_formats(world, tid)
        for p in by_value:
            if need <= 0:
                break
            if p.id in taken:
                continue
            v = domestic_value(world, p, board, fmts)
            if v > room and need <= 1:
                continue
            wage = round(v * rng.uniform(0.92, 1.1), -2)
            out.append(dict(player=p.id, team=tid, wage=wage, value=v, years=rng.randint(*M["years"]),
                            regular=regular_chance(world, p, tid, regs_by_club.get(tid, []))))
            taken.add(p.id)
            room -= wage
            need -= 1
    return out


def free_agency_round(world, rng, events: list, ev) -> int:
    """One round of offers and choices in every domestic game. -> signings made."""
    M = world.org_config["market"]["domestic"]
    pending = world.market.setdefault("offers", {})
    n = 0
    for b in domestic_boards(world):
        regs_by_club = club_regs(world)
        fas = free_agents(world, b)
        if not fas:
            continue
        offers = defaultdict(list)
        for o in ai_offers(world, b, fas, regs_by_club, rng):
            offers[o["player"]].append(o)
        fa_ids = {p.id for p in fas}
        for pid in sorted(pending):
            for o in pending[pid]:
                if o.get("kind") == "domestic" and pid in fa_ids and domestic_board(world, o["team"]) == b:
                    offers[pid].append(dict(o, value=domestic_value(world, world.players[pid], b),
                                            regular=regular_chance(world, world.players[pid], o["team"], regs_by_club.get(o["team"], []))))
        for pid in sorted(offers):
            p = world.players[pid]
            o = choose(world, p, offers[pid], rng)
            mine = [x for x in offers[pid] if world.teams[x["team"]].manager != "ai"]
            if o is None:
                for x in mine:
                    events.append(ev("offer_rejected", dict(player=pid, name=p.name, team=x["team"], wage=x["wage"]), [x["team"], pid]))
                continue
            size = len(regs_by_club.get(o["team"], []))
            if size >= target_size(world, o["team"]) + M["max_over_target"] and world.teams[o["team"]].manager == "ai":
                continue
            reg = sign(world, p, o["team"], o["wage"], o.get("years", 1))
            regs_by_club[o["team"]].append(reg)
            n += 1
            for x in mine:
                kind = "offer_accepted" if x["team"] == o["team"] else "offer_rejected"
                events.append(ev(kind, dict(player=pid, name=p.name, team=x["team"], wage=x["wage"],
                                            chose=world.teams[o["team"]].name), [x["team"], pid]))
            pending.pop(pid, None)
    for pid in [k for k in pending if k not in world.players or world.players[k].retired]:
        del pending[pid]
    return n


def top_up(world, rng) -> int:
    """Clubs below min_squad sign the best free agents at the floor wage (squads never run short)."""
    M = world.org_config["market"]
    n = 0
    regs_by_club = club_regs(world)
    for b in domestic_boards(world):
        floor = domestic_wage_band(world, b)[0]
        fas = None
        for tid in clubs_of(world, b):
            have = len(regs_by_club.get(tid, []))
            need = min(M["domestic"]["min_squad"], target_size(world, tid)) - have
            if need <= 0:
                continue
            if fas is None:
                fas = sorted(free_agents(world, b), key=lambda p: (-domestic_value(world, p, b), p.id))
            while need > 0 and fas:
                p = fas.pop(0)
                regs_by_club[tid].append(sign(world, p, tid, floor, 1, short=True))
                need -= 1
                n += 1
    return n


def release(world, r: Registration, reason: str = "released", pay: bool = True) -> float:
    """Ends a contract now; the club pays out the rest of it. -> payout."""
    owed = remaining(r, world.date.season, world.date.week) if pay else 0.0
    if owed and r.team in world.orgs:
        post(world, r.team, "payouts", -owed)
    world.registrations = [x for x in world.registrations if x is not r]
    return owed


def retire_unsigned(world, rng, events: list, ev) -> list[str]:
    """When the window closes, older free agents nobody signed may retire."""
    chance = world.org_config["market"]["free_agent_retire"]
    out = []
    tied = {r.player for r in world.registrations}
    for b in domestic_boards(world):
        for p in free_agents(world, b):
            age = p.age_in(world.date.season) or 0
            if age >= 31 and p.id not in tied and rng.random() < chance:
                p.retired, p.retired_season, p.state, p.training = True, world.date.cricket_season, {}, None
                out.append(p.id)
    return out
