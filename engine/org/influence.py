"""
Influence: one currency per organisation for soft power and institutional authority. A stock with no upper limit:
organisations that win more and matter more commercially hold more and can do more. Losses (debt, the board's
verdict and displeasure, a change of direction) can take it below 0, down to `floor`; a managed side below 0 is on
an ultimatum (engine/systems/board.py).

Earned by doing what the public and the institution care about: winning series (series_reward: the
organisation's commercial weight x the beaten side's strength x away from home x how much the public cares
about the format x length) and tournaments (tournament_reward: a fixed tier by event x prestige x weight x
stage reached). A modest weekly drip comes from the key players' relationship with the side, and the board's
priorities pay a little at season end (engine/org/objectives.py). There is no passive base income. A public
crisis (debt, very low confidence) cuts what is earned for a while.

Spent on actions that override normal expectations. cost() prices an action by its stakes: the organisation's
weight ^ cost_power (a big board pays more for the same move, but less in proportion to what it earns), and for an action on a player his public standing (centrality, rating, recent form) and, when it goes
against him, how bad the relationship already is. proposal_cost() prices a rule change by the competition's
weight and how disruptive it is. spend() refuses when the balance is short. Every movement is logged.
"""
from __future__ import annotations

from ..dates import abs_week
from ..people.relations import relation
from .common import player_z, team_formats


def balance(world, tid: str) -> float:
    return world.orgs.get(tid, {}).get("influence", 0.0)


def _log(world, tid: str, amount: float, reason: str) -> None:
    org = world.orgs[tid]
    org.setdefault("influence_log", []).append([world.date.season, world.date.week, round(amount, 2), reason])
    org["influence_log"] = org["influence_log"][-60:]


def weight(world, tid: str) -> float:
    """The organisation's commercial weight: scales what it earns and what it pays."""
    W = world.org_config["influence"]["weight"]
    t = world.teams.get(tid)
    if t is None:
        return W["floor"]
    if t.kind == "national":
        v = world.ftp_config["boards"].get(tid, {}).get("commercial_power", 30)
    elif t.kind == "franchise":
        from .common import league_of
        v = world.ftp_config["leagues"].get(league_of(world, tid), {}).get("attractiveness", 40)
    else:
        from .common import domestic_board
        b = domestic_board(world, tid)
        return W["domestic_share"] * (weight(world, b) if b in world.teams else W["floor"])
    return W["floor"] + (1 - W["floor"]) * v / 100


def in_crisis(world, tid: str) -> bool:
    return world.orgs.get(tid, {}).get("crisis_until", -1) >= abs_week(world.date.season, world.date.week)


def mark_crisis(world, tid: str, weeks: int, why: str) -> None:
    org = world.orgs[tid]
    org["crisis_until"] = max(org.get("crisis_until", -1), abs_week(world.date.season, world.date.week) + weeks)
    org["crisis_why"] = why


def earn(world, tid: str, amount: float, reason: str, log: bool = True, income: bool = False) -> float:
    """income: earned by results or standing (cut to the crisis rate during a public crisis), not a refund."""
    org = world.orgs.get(tid)
    if org is None or not amount:
        return 0.0
    if income and amount > 0 and in_crisis(world, tid):
        amount *= world.org_config["influence"]["crisis"]["rate"]
    before = org["influence"]
    org["influence"] = round(max(min(before, world.org_config["influence"].get("floor", 0.0)), before + amount), 2)
    d = org["influence"] - before
    if log and abs(d) >= 0.05:
        _log(world, tid, d, reason)
    return d


def can_afford(world, tid: str, cost: float) -> bool:
    return cost <= 0 or balance(world, tid) + 1e-9 >= cost


def spend(world, tid: str, cost: float, reason: str) -> bool:
    if not can_afford(world, tid, cost):
        return False
    if cost > 0:
        world.orgs[tid]["influence"] = round(world.orgs[tid]["influence"] - cost, 2)
        _log(world, tid, -cost, reason)
    return True


# ── what an action costs ─────────────────────────────────────────────────────
def form(world, p) -> float:
    """Recent form, -1..1: batting average and wickets per match this season and last against format norms."""
    R = world.org_config["influence"]["relevance"]
    s = world.date.season
    m = tot = 0.0
    for key, rec in world.stats.get(p.id, {}).items():
        if int(key.split("|", 1)[0]) < s - 1 or rec.get("fmt") not in R["form_norm"]:
            continue
        avg, wpm = R["form_norm"][rec["fmt"]]
        bat = rec["runs"] / max(1, rec["inns"] - rec["no"]) / avg
        bowl = rec["bwk"] / max(1, rec["m"]) / wpm
        m += rec["m"]
        tot += rec["m"] * max(bat, bowl)
    if m < R["form_min_matches"]:
        return 0.0
    return max(-1.0, min(1.0, tot / m - 1.0))


def relevance(world, p, tid: str, status: float) -> float:
    """His public standing / fan relevance, 0-1: centrality in the side, rating, recent form."""
    R = world.org_config["influence"]["relevance"]
    z = player_z(p, team_formats(world, tid))
    rating = max(0.0, min(1.0, (z - R["z_lo"]) / (R["z_hi"] - R["z_lo"])))
    return R["standing"] * status + R["rating"] * rating + R["form"] * (form(world, p) + 1) / 2


def stakes(world, p, tid: str, status: float, against: bool = True) -> float:
    R = world.org_config["influence"]["relevance"]
    f = R["stakes_floor"] + R["stakes_span"] * relevance(world, p, tid, status) ** R["stakes_power"]
    if against:
        f *= 1.0 + R["against_relation"] * max(0, -relation(world, p, tid)) / 100
    return f


def cost(world, tid: str, action: str, player=None, status: float = 0.0, against: bool = True, cushion: bool = False) -> float:
    """Influence an action costs this organisation now. player: the action is on him (priced by his stakes)."""
    I = world.org_config["influence"]
    C = I["costs"]
    base = C["lobby"].get(action[6:], 8) if action.startswith("lobby:") else C.get(action, 0)
    w = weight(world, tid) ** I["weight"]["cost_power"]
    c = base * w
    if player is not None:
        c *= stakes(world, player, tid, status, against)
        if c < I["relevance"]["free_below"]:
            c = 0.0
    if cushion:
        c += C["cushion"] * w
    return round(c, 1)


def squad_drop_cost(world, tid: str, weeks: int) -> float:
    """Dropping a player from a squad: by how long he has been in it for that format, and the side's weight."""
    I = world.org_config["influence"]
    D = I["squad_drop"]
    c = D["per_year"] * min(weeks / 52, D["max_years"]) * weight(world, tid) ** I["weight"]["cost_power"]
    return 0.0 if c < I["relevance"]["free_below"] else round(c, 1)


def comp_weight(world, scope: str) -> float:
    P = world.org_config["influence"]["proposals"]
    if scope == "icc":
        return 1.0
    kind, key = scope.split(":", 1)
    if kind == "league":
        v = world.ftp_config["leagues"].get(key, {}).get("attractiveness", 40)
    else:
        v = world.ftp_config["boards"].get(key, {}).get("commercial_power", 30)
    return P["comp_floor"] + (1 - P["comp_floor"]) * v / 100


def change_size(world, old, value) -> float:
    """How disruptive a change is: 1 + size x relative change for numbers, 1 + switch for anything else.
    value None: the smallest change (1)."""
    P = world.org_config["influence"]["proposals"]
    if value is None:
        return 1.0
    num = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)  # noqa: E731
    if num(old) and num(value):
        return 1.0 + P["size"] * min(P["size_cap"], abs(value - old) / max(1.0, abs(old)))
    return 1.0 + P["switch"]


def proposal_cost(world, scope: str, rule: str, owner: bool, support: float = 0.0, old=None, value=None) -> float:
    from .proposals import rule_name
    P = world.org_config["influence"]["proposals"]
    base = P["base"].get(rule_name(rule), P["default"]) * comp_weight(world, scope) * change_size(world, old, value)
    if owner or scope == "icc":
        return round(base * (1 + P["harm"] * (1 - support)), 1)
    return round(base * P["non_owner"] * (1 - P["support_discount"] * support), 1)


# ── what results earn ────────────────────────────────────────────────────────
def strength_pct(world, board: str, fmt: str, cache: dict | None = None) -> float:
    """A board's strength rank in a format among the national sides with status in it, 0 (weakest) .. 1 (strongest)."""
    from ..ftp.strength import board_strength
    cache = cache if cache is not None else {}
    if fmt not in cache:
        B = world.ftp_config["boards"]
        boards = sorted(b for b, t in world.teams.items() if t.kind == "national"
                        and fmt in B.get(b, {}).get("formats", ("test", "odi", "t20")))
        sc = {b: board_strength(world, b, fmt) for b in boards}
        order = sorted(boards, key=lambda b: (sc[b], b))
        cache[fmt] = {b: i / max(1, len(order) - 1) for i, b in enumerate(order)}
    return cache[fmt].get(board, 0.0)


def series_reward(world, winner: str, loser: str, fmt: str, host: str, matches: int, drawn: bool = False,
                  cache: dict | None = None) -> float:
    S = world.org_config["influence"]["series"]
    lo, hi = S["opposition"]
    opp = lo + (hi - lo) * strength_pct(world, loser, fmt, cache)
    venue = 1.0 if winner == host else S["away"] if loser == host else S["neutral"]
    pop = world.popularity.get("boards", {}).get(winner, world.popularity.get("global", {})).get(fmt, S["pop_ref"]) / S["pop_ref"]
    length = min(S["length_cap"], (max(1, matches) / S["length_ref"]) ** 0.5)
    v = S["base"] * weight(world, winner) * opp * venue * pop * length
    return round(v * (S["draw_share"] if drawn else 1.0), 2)


def tournament_reward(world, tid: str, kind: str, event: str | None, stage: str) -> float:
    """kind: icc | league | domestic | tri_series; event: the ICC event key or the domestic format (fc / la / t20);
    stage: title | final | knockouts."""
    T = world.org_config["influence"]["tournaments"]
    prestige = T["prestige"].get(event, 1.0) if event else 1.0
    return round(T["base"][kind] * prestige * weight(world, tid) * T["stage"][stage], 2)


def drip(world) -> None:
    """Weekly: the key players' relationship with the side (org["key_relation"], from the people system)."""
    D = world.org_config["influence"]["drip"]
    for tid in sorted(world.orgs):
        if tid not in world.teams:
            continue
        kr = world.orgs[tid].get("key_relation", 0.0)
        share = max(0.0, min(1.0, (kr - D["from"]) / (D["full"] - D["from"])))
        if share > 0:
            earn(world, tid, D["yearly"] * weight(world, tid) * share / 52, "dressing room", log=False, income=True)
