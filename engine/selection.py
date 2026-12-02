"""
Squads, availability and XI selection (the AI selectors; a manager's choices override them).

Squads (national sides only): world.squads[team][fmt] = up to 15 player ids in white-ball cricket, 18 in Tests
(SQUAD_SIZE). The AI refreshes a squad before its team's next matches in that format; a manager's squad is kept
(remembered per format) until he changes it. Franchise and domestic sides pick from their whole registered
squad. Selectors keep a player's ability, form and prime apart (judged, squad_judged): his ability, plus the share
of his form (Player.selectors less his ability, engine/lifecycle/current.py) they expect to last while the pick stands
(form_weight: nearly all for a match's XI, about half for a squad picked for a season). A national squad also counts
part of the gap up to a young player's prime while it is a forecast, and keeps the squad as it stands (at the start:
the real recent internationals) unless an outsider is clearly better (selection.json squad). Players with no
expectation yet fall back to their ratings.

Lineups (managers): world.meta["lineups"][team][fmt] = 11 slots {"role", "id", "keeper"} in batting order. A
slot's player plays if available; an empty or unavailable slot is filled with the best available player for its
role (ROLES) at that place in the order (and a keeper if the slot has the gloves), so the manager's batting order
is never reshuffled. One slot at most has the gloves; that keeper keeps wicket in the match.

Pools: national side = players registered with it (not franchise-only); franchise = its registered
players whose NOC lets them play this edition; domestic club = its registered players.

Availability on a match day: not already playing that day; national squad members on a tour that is
under way are with the national side; players at a franchise league are not available to their club.

XI (AI): with bowler tiers (engine/bowler_tiers.py, data/rules/selection.json) the XI follows a composition shape
(its front-line bowlers exactly, so no extra one comes in as a batter): limited overs four or five front-line bowlers
and six options (or batting to eight with three front-line and two
secondary); Tests four front-line bowlers and a secondary bowler (or a part-timer, or three front-line and two
secondary), a fifth front-line bowler only as a batter who wins his place on batting alone. The front-line attack has at least two quicks (Tests three, two on a turner) and the spinners the pitch
wants, never more than it allows (a spinner beyond that only if he bats). The league's overseas limit is kept while
filling (pick_xi_tiered); its batting places go by position, two openers first, then 3, 4,
... Without tiers: 5 frontline bowlers (at least 3 quicks in Tests, 2 in white-ball cricket, and a frontline spinner
when a good one is available) + 6 batters by format rating.

Batting positions (slot_z, settings in data/rules/positions.json): a player's value at a slot is his batting ability
plus familiarity (the learned cost of batting where he has little experience, by his share of innings near that
position: Player.position_exp, real innings at the start, then every game innings, so a player kept or trained at a
position grows into it) plus style fit (his Tempo, Power, Defense and New ball skill at the gears and with the ball
that batters at that slot face in the engine's own matches: a blocker gains little at the death, a hitter loses some
against the new ball). Batting order: the tail at the bottom, the rest assigned to the slots that make the most of
them (best_order, in z so a star does not shrug off a position).
A player a manager has training in a batting position (Player.bat_position) bats there for an AI-picked domestic
XI (trained_order); the others keep their order around him.
"""
from __future__ import annotations

import functools
import math
from statistics import NormalDist

from .dates import d_abs, w_abs

SQUAD_SIZE = {"t20": 15, "odi": 15, "test": 18}


def squad_size(f: str) -> int:
    return SQUAD_SIZE[f]


# Years a pick stands, over which the selectors expect his form to last (an XI: about a series; a squad: a season).
FORM_HORIZON = {"xi": 0.15, "squad": 1.0}


@functools.lru_cache(maxsize=256)
def form_weight(f: str, a: str, view: str) -> float:
    """The share of his form the selectors count: its mean persistence over the pick's horizon, from form's fitted
    fade a year (lifecycle seed current.form lt): an XI counts nearly all of it, a squad about half."""
    h = FORM_HORIZON.get(view)
    if not h:
        return 1.0
    try:
        from .lifecycle import current as CUR
        from .lifecycle.model import load
        lt = ((CUR.cfg(load()) or {}).get("form", {}).get(f, {}).get(a) or {}).get("lt", 1.0)
    except (OSError, ValueError):
        return 1.0
    return 1.0 if not 0 < lt < 1 else (lt ** h - 1.0) / (h * math.log(lt))


def rating_of_z(z: float) -> float:
    """The 1-99 rating of a z (the pool percentile, as lifecycle.model.Learned.rating)."""
    return float(min(max(round(50 * (1 + math.erf(z / math.sqrt(2.0)))), 1), 99))


def judged(p, f: str, a: str, shown: bool = False, view: str = "xi") -> tuple | None:
    """(rating 1-99, z) the selectors go by: his ability, plus the share of his form they expect to last while the
    pick stands (form_weight; view "xi" a match's XI, "squad" a national squad), else his rating. Ability and form
    are Player.skills[f][a] and Player.selectors[f][a] (ability + form). shown (or view "shown"): his ability
    (screens); view "play": ability + all his form (what he plays at now)."""
    s = p.skills.get(f, {}).get(a)
    shown = shown or view == "shown"
    e = None if shown else (getattr(p, "selectors", None) or {}).get(f, {}).get(a)
    if e and (view == "play" or not s or len(s) < 4 or s[3] is None or e[2] is None):
        return e[1], e[2]
    if e:
        z = s[3] + form_weight(f, a, view) * (e[2] - s[3])
        return rating_of_z(z), z
    return (s[1], s[3] if len(s) > 3 else None) if s else None


def bat_rating(p, f, shown: bool = False, view: str = "xi"):
    return (judged(p, f, "ability", shown, view) or (0, None))[0]


def is_bowler(p) -> bool:
    """A bowler the game knows the type of (bowl_type 'unknown' / None: treated as a non-bowler)."""
    return p.bowl_type in ("pace", "spin")


def bowl_rating(p, f, shown: bool = False, view: str = "xi"):
    if not is_bowler(p):
        return 0.0
    v = [j[0] for a in ("attack", "control") if (j := judged(p, f, a, shown, view))]
    return sum(v) / len(v) if v else 0.0


def rating(p, f, a):
    return (judged(p, f, a) or (0, None))[0]


ROLES = ("opener", "batter", "allrounder", "pacer", "spinner")
NOT_FIT = -1000.0

# How much each slot matters when ordering an XI (roughly the balls a batter there faces, slot 1 = 1).
SLOT_WEIGHT = {
    "t20": [1.0, .95, .85, .7, .55, .42, .3, .2, .12, .07, .04],
    "odi": [1.0, .95, .9, .8, .7, .58, .45, .32, .2, .12, .07],
    "test": [1.0, 1.0, 1.0, .95, .9, .8, .65, .5, .35, .25, .15],
}
TOP_ORDER = 7               # the batting places the selectors fill by position
# Formats where batting lower than usual costs nothing: a Test No. 4 is no worse at No. 6 (the same job, a softer
# ball). In limited overs the lower slots are a different job (finishing).
DOWN_FREE = {"test"}
POS_GROUPS = ("open", "three", "middle", "lower", "tail")       # as Player.position_exp (engine/systems/matches.py)
SLOT_GROUP = (0, 0, 1, 2, 2, 3, 3, 4, 4, 4, 4)                  # slot 1-11 -> its group


@functools.lru_cache(maxsize=1)
def positions() -> dict:
    """data/rules/positions.json without its notes."""
    import json
    from .paths import DATA
    try:
        raw = json.loads((DATA / "rules" / "positions.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in raw.items() if not k.startswith("_")}


@functools.lru_cache(maxsize=1)
def _scales() -> tuple:
    """(z_scale {attr|fmt: (mu, sd)}, the engine's centres {fmt: {attr: log}})."""
    from .lifecycle.model import load
    from .match.data import model
    return load().zs, model()["center_log"]


def _ab_sd(f: str) -> float:
    return _scales()[0].get(f"ability|{f}", (0.0, 0.15))[1]


def history(p, f: str) -> list[float] | None:
    """His share of (faded) innings in each position group (POS_GROUPS), or None with too few to have a habit."""
    pe = p.position_exp.get(f) or {}
    n = [pe.get(g, 0.0) for g in POS_GROUPS]
    tot = sum(n)
    if tot < positions().get("min_innings", 3):
        return None
    return [x / tot for x in n]


def familiarity(p, f: str, slot: int) -> float:
    """The learned cost (log, Ability's scale) of batting at slot for his record: by his share of innings near
    that position (one group away counts exp(-kernel)), times the selectors' familiarity_weight. 0 with no habit
    yet. In DOWN_FREE formats batting lower costs nothing: the best of this slot and every slot above it."""
    P = positions()
    h = history(p, f)
    c = (P.get("familiarity") or {}).get(f)
    if h is None or not c:
        return 0.0
    k, wt = P.get("kernel", 1.0), (P.get("familiarity_weight") or {}).get(f, 1.0)

    def at(s):
        g = SLOT_GROUP[min(max(s, 1), 11) - 1]
        near = min(1.0, sum(x * math.exp(-k * abs(i - g)) for i, x in enumerate(h)))
        xs, ys = c["share"], c["cost"]
        if near >= xs[-1]:
            return ys[-1]
        i = next(i for i in range(1, len(xs)) if near < xs[i])
        return ys[i - 1] + (ys[i] - ys[i - 1]) * (near - xs[i - 1]) / (xs[i] - xs[i - 1])
    if f in DOWN_FREE:
        return wt * max(at(s) for s in range(1, max(slot, 1) + 1))
    return wt * at(slot)


def _slope(f: str, x: float) -> float:
    """The frontier's slope at gear x (log wickets per log run, flow.frontier): what a run costs in wickets there.
    The AI's plan bats where the two balance, so a wicket there is worth 1 / slope of a log run."""
    from .match import flow as F
    t = F.GEAR_TARGETS.get(f) or F.GEAR_TARGETS["odi"]
    return max(F.EPS_MIN, t["eps"] + 2 * (t.get("kap_dn", t["kap"]) if x < 0 else t["kap"]) * x)


@functools.lru_cache(maxsize=1 << 16)
def _style(f: str, slot: int, tempo: float, power: float, defense: float, nb: float) -> float:
    """What a batter with these log skills (the engine's scale) makes of slot, in log runs: over the gears its balls
    are played at (flow.gear: Attack pays above the home gear and costs below it, Defense buys safety below it), his
    log runs less his log wickets at the plan's price of a wicket at that gear (1 / _slope), and the slot's New ball
    weight (ball.matchup: New ball against his vs pace / vs spin moves runs by m^0.5 and wickets by m^-0.5)."""
    from .match import flow as F
    G = (positions().get("slot_gears") or {}).get(f)
    if not G:
        return 0.0
    s = G[min(max(slot, 1), len(G)) - 1]
    l, hm = dict(tempo=tempo, power=power, defense=defense), F.home(f)
    tot = sum(w for _, w in s["gears"]) or 1.0
    v = sum(w * (lambda gw, gr: gr - gw / _slope(f, x))(*F.gear(l, x + hm, f)) for x, w in s["gears"]) / tot
    return v + s["new_ball"] * nb * 0.5 * (1 + 1 / _slope(f, 0.0))


_STYLE = ("tempo", "power", "defense")


def style_fit(p, f: str, slot: int) -> float:
    """His style's fit to slot against the average batter's (log runs; on Ability's scale near enough): _style for
    his skills as the engine plays them (players.estimate_values less the format's centre, as SimPlayer) less
    _style for the pool's average batter (z_scale's means)."""
    from .lifecycle.model import load
    from .match.players import estimate_values
    zs, centre = _scales()
    c = centre.get(f, {})
    v = estimate_values(p, load(), f)
    if "ability" not in v:
        return 0.0
    mine = {a: v.get(a, zs.get(f"{a}|{f}", (0.0, 0.0))[0]) - c.get(a, 0.0) for a in _STYLE + ("new_ball", "vs_pace", "vs_spin")}
    avg = {a: zs.get(f"{a}|{f}", (0.0, 0.0))[0] - c.get(a, 0.0) for a in mine}
    nb = lambda d: round(d["new_ball"] - (d["vs_pace"] + d["vs_spin"]) / 2, 3)  # noqa: E731
    return (_style(f, slot, *(round(mine[a], 3) for a in _STYLE), nb(mine))
            - _style(f, slot, *(round(avg[a], 3) for a in _STYLE), nb(avg)))


def _ability_z(p, f: str) -> float:
    ab = judged(p, f, "ability")
    if not ab:
        return NormalDist().inv_cdf(0.01)
    if ab[1] is not None:
        return ab[1]
    return NormalDist().inv_cdf(min(max(ab[0], 1), 99) / 100.0)


def slot_parts(p, f: str, slot: int) -> tuple[float, float, float]:
    """(ability z, familiarity z, style z) at slot: the parts of slot_z."""
    sd, wt = _ab_sd(f), (positions().get("style_weight") or {}).get(f, 1.0)
    return _ability_z(p, f), familiarity(p, f, slot) / sd, wt * style_fit(p, f, slot) / sd


def slot_z(p, f: str, slot: int) -> float:
    """His batting at slot (1-11) as a z on Ability's scale: ability + familiarity + style fit."""
    return sum(slot_parts(p, f, slot))


def slot_rating(p, f: str, slot: int) -> float:
    """His batting rating (1-99) at slot: slot_z as a pool percentile."""
    return rating_of_z(slot_z(p, f, slot))


def moved_down(p, f: str, slot: int) -> bool:
    """Batting at or below where he usually bats in a DOWN_FREE format (no unfamiliarity cost in the match)."""
    return f in DOWN_FREE and slot >= usual_slot(p, f)


def role_score(p, f: str, role: str, slot: int | None = None, keeper: bool = False) -> float:
    """How well a player fits a lineup slot (higher is better; NOT_FIT = cannot do it): its role at its place in
    the order (an opener is rated opening wherever the slot is), and the gloves if it is the keeper's slot."""
    if role == "keeper":                                  # lineups saved before the gloves were a flag
        role, keeper = "batter", True
    if role == "opener":
        bat = slot_rating(p, f, 1)
    else:
        bat = slot_rating(p, f, slot) if slot else bat_rating(p, f)
    bowl = bowl_rating(p, f)
    if role == "allrounder":
        s = (min(bat, bowl) + (bat + bowl) / 2) / 2 if is_bowler(p) else NOT_FIT + bat
    elif role in ("pacer", "spinner"):
        s = bowl if p.bowl_type == ("pace" if role == "pacer" else "spin") else NOT_FIT + bowl
    else:
        s = bat
    return s if p.keeper or not keeper else 10 * NOT_FIT + s     # the gloves come before the role


def role_of(p, f: str, slot: int) -> str:
    """The role a player most naturally fills at batting slot `slot` (1-11)."""
    bat, bowl = bat_rating(p, f), bowl_rating(p, f)
    if is_bowler(p) and bat >= 50 and bowl >= 50 and abs(bat - bowl) <= 12:
        return "allrounder"
    if is_bowler(p) and bowl >= bat - 5:
        return "pacer" if p.bowl_type == "pace" else "spinner"
    return "opener" if slot <= 2 else "batter"


def norm_slots(slots: list) -> list[dict]:
    """11 slots {role, id, keeper}: unknown roles become batters, the gloves go to one slot at most (the old
    'keeper' role becomes a batter with the gloves)."""
    out, kept = [], False
    for sl in (slots or [])[:11]:
        sl = sl or {}
        role = sl.get("role")
        k = (bool(sl.get("keeper")) or role == "keeper") and not kept
        kept = kept or k
        out.append(dict(role=role if role in ROLES else "batter", id=sl.get("id"), keeper=k))
    while len(out) < 11:
        out.append(dict(role="batter", id=None, keeper=False))
    return out


def default_lineup(players_in_order, f: str) -> list[dict]:
    """Slots for an XI in batting order: two openers, then each player's natural role; the gloves to the first
    keeper (the one the match engine would give them)."""
    out, kept = [], False
    for i, p in enumerate(players_in_order[:11]):
        k = bool(p.keeper) and not kept
        kept = kept or k
        out.append(dict(role="opener" if i < 2 else role_of(p, f, i + 1), id=p.id, keeper=k))
    return norm_slots(out)


def fill_lineup(slots: list[dict], avail: list, f: str) -> list[str]:
    """Players for the slots in order: the chosen one if available, else the best available for the slot's role at
    its place in the order. The keeper's slot is filled first, so a free keeper is not used up elsewhere."""
    by = {p.id: p for p in avail}
    slots = norm_slots(slots)
    out: list = []
    for sl in slots:
        pid = sl["id"]
        out.append(pid if pid in by and pid not in out else None)
    taken = {x for x in out if x}
    for i in sorted(range(11), key=lambda i: (not slots[i]["keeper"], i)):
        if out[i] is None:
            sl = slots[i]
            cands = sorted((p for p in avail if p.id not in taken),
                           key=lambda p: (-role_score(p, f, sl["role"], i + 1, sl["keeper"]), p.id))
            if cands:
                out[i] = cands[0].id
                taken.add(cands[0].id)
    return [x for x in out if x]


def set_lineup(world, team: str, f: str, slots: list) -> list[dict]:
    """Validates and stores a manager's lineup (11 slots; unknown players and roles are cleared)."""
    ids = {p.id for p in pool(world, team)}
    clean, seen = norm_slots(slots), set()
    for sl in clean:
        if sl["id"] not in ids or sl["id"] in seen:
            sl["id"] = None
        seen.add(sl["id"])
    world.meta.setdefault("lineups", {}).setdefault(team, {})[f] = clean
    return clean


def lineup(world, team: str, f: str) -> list[dict] | None:
    raw = world.meta.get("lineups", {}).get(team, {}).get(f)
    return norm_slots(raw) if raw else None


def gloves(world, team: str, f: str, xi: list[str]) -> str | None:
    """The keeper the manager gave the gloves (his lineup's keeper slot), if he plays in this XI."""
    for sl in lineup(world, team, f) or []:
        if sl["keeper"] and sl["id"] in xi and world.players[sl["id"]].keeper:
            return sl["id"]
    return None


def uses_squads(world, team: str) -> bool:
    return world.teams[team].kind == "national"


def pool(world, team_id: str, edition: dict | None = None) -> list:
    t = world.teams[team_id]
    if t.kind == "national":
        # every eligible player: registered with the side, or of its nationality and not franchise-only
        reg = {r.player for r in world.registrations if r.team == team_id}
        return sorted((p for p in world.players.values() if not p.retired and not p.franchise_only
                       and (p.id in reg or p.nationality == t.name)), key=lambda p: p.id)
    out = []
    for r in world.registrations:
        if r.team != team_id:
            continue
        p = world.players.get(r.player)
        if p is None or p.retired or (t.kind == "national" and p.franchise_only):
            continue
        out.append(p)
    if t.kind == "franchise" and edition and edition.get("noc"):
        bad = {r["player"] for r in edition["noc"] if r["status"] in ("refused", "quit_international")}
        out = [p for p in out if p.id not in bad]
    return sorted(out, key=lambda p: p.id)


def squad_judged(world, p, f: str, a: str, Q: dict, inc: set, t: float | None) -> float | None:
    """His z as the selectors judge him for a squad (selection.json squad): ability, the share of his form that
    lasts a season (judged, view "squad"), `potential` of the gap up to his prime while it is a forecast (before his
    prime window), and `incumbent` for a player in the squad as it stands (at the start: real recent internationals)."""
    j = judged(p, f, a, view="squad")
    if not j:
        return None
    z = j[1] if j[1] is not None else NormalDist().inv_cdf(min(max(j[0], 1), 99) / 100.0)
    s = p.skills.get(f, {}).get(a) or []
    if t is not None and Q.get("potential") and len(s) > 5 and s[5] is not None and s[3] is not None:
        from .lifecycle import current as CUR
        from .lifecycle.model import load
        C = CUR.cfg(load())
        if C and CUR.rising(C, p, f, a, t):
            z += Q["potential"] * max(0.0, s[5] - s[3])
    return z + (Q.get("incumbent", 0.0) if p.id in inc else 0.0)


def pick_squad(players, f: str, size: int | None = None, world=None, team: str | None = None) -> list[str]:
    """The squad: its bowlers, then the rest by batting. With a world that has bowler tiers (selection.json squad):
    the best front-line / secondary pacers and spinners, the best other bowlers, the keepers, then the rest by
    batting with their bowling as an option (SIXTH_OPTION x the tier's weight), all as judged for a squad
    (squad_judged: team's squad as it stands keeps its places unless an outsider is clearly better); team's captain
    in the format, if eligible, takes the last place when he is not picked. Otherwise the
    eight best bowlers whatever their type. Squads are national: players retired from the format for their country
    are left out."""
    players = [p for p in players if f not in ("t20", "odi", "test") or p.plays(f, intl=True)]
    size = size or squad_size(f)
    R = world.lifecycle_config.get("selection_rules") if world is not None and world.lifecycle_config else None
    if R and "squad" in R:
        from .bowler_tiers import tier
        from .lifecycle.current import game_time
        Q = R["squad"]
        inc = set(((world.orgs or {}).get(team) or {}).get("squad_since", {}).get(f, {})) if team else set()
        t = game_time(world.date) if world.date is not None else None
        bat = {p.id: rating_of_z(z) if (z := squad_judged(world, p, f, "ability", Q, inc, t)) is not None else 0.0
               for p in players}
        bowl = {}
        for p in players:
            zs = [z for a in ("attack", "control") if (z := squad_judged(world, p, f, a, Q, inc, t)) is not None]
            bowl[p.id] = sum(rating_of_z(z) for z in zs) / len(zs) if zs and is_bowler(p) else 0.0
        tiers = {p.id: tier(world, p, f) for p in players}
        by_bowl = sorted((p for p in players if is_bowler(p)), key=lambda p: (-bowl[p.id], p.id))
        real = [p for p in by_bowl if tiers[p.id] in ("front", "secondary")]
        bowlers = [p for p in real if p.bowl_type == "pace"][:Q["pace"][f]] + [p for p in real if p.bowl_type == "spin"][:Q["spin"][f]]
        bowlers += [p for p in by_bowl if p not in bowlers][:Q["bowlers"][f] - len(bowlers)]
        keepers = [p for p in players if p.keeper and p not in bowlers]
        bowlers += sorted(keepers, key=lambda p: (-bat[p.id], p.id))[:Q["keepers"]]
        rest = sorted((p for p in players if p not in bowlers),
                      key=lambda p: (-(bat[p.id] + SIXTH_OPTION[f] * TIER_WEIGHT[tiers[p.id]] * bowl[p.id]), p.id))
        sq = bowlers + rest[:size - len(bowlers)]
        cap = ((world.orgs or {}).get(team) or {}).get("captain", {}).get(f) if team else None
        if cap and cap not in {p.id for p in sq} and any(p.id == cap for p in players) and len(sq) >= size:
            sq = sq[:-1] + [next(p for p in players if p.id == cap)]   # the captain takes the weakest batter's place
        if len(sq) < size:
            sq += [p for p in sorted(players, key=lambda p: p.id) if p not in sq][:size - len(sq)]
        return [p.id for p in sq]
    bowlers = sorted((p for p in players if is_bowler(p)), key=lambda p: (-bowl_rating(p, f), p.id))[:8]
    rest = sorted((p for p in players if p not in bowlers), key=lambda p: (-bat_rating(p, f), p.id))
    sq = bowlers + rest[:size - len(bowlers)]
    if len(sq) < size:
        sq += [p for p in sorted(players, key=lambda p: p.id) if p not in sq][:size - len(sq)]
    return [p.id for p in sq]


SLOT_MID = {"open": 1.5, "three": 3.0, "middle": 4.5, "lower": 6.5, "tail": 9.5}
POS_SLOT = {"top": 2.0, "middle": 4.5, None: 5.5, "lower": 7.0}


def usual_slot(p, f: str) -> float:
    """Experience-weighted mean slot in format f (falls back to his usual position)."""
    pe = p.position_exp.get(f, {})
    tot = sum(pe.values())
    if tot >= 3:
        return sum(SLOT_MID[g] * n for g, n in pe.items()) / tot
    return POS_SLOT.get(p.position, 5.5)


ROLE_RANK = {"opener": 0, "top": 1, "middle": 2, "lower": 3, "tail": 4}


ORDER_MAX = 9              # batters ordered exactly (the rest bat after them by rating)


def best_order(players, f: str) -> list:
    """The players in slots 1, 2, ... that make the most of them, solved exactly over subsets (the first ORDER_MAX
    by batting rating; any more follow by rating): max sum of SLOT_WEIGHT x (ability + style fit), the slot's balls,
    plus familiarity at the top order's mean weight in every slot. Familiarity is the selectors' reluctance to move
    a player from where he bats, the same wherever he goes, so a surplus opener bats at 3, not at 8 where few balls
    would hide it."""
    ps = sorted(players, key=lambda p: (-bat_rating(p, f), p.id))
    ps, extra = ps[:ORDER_MAX], ps[ORDER_MAX:]
    n, W = len(ps), SLOT_WEIGHT[f]
    wbar = sum(W[:TOP_ORDER]) / TOP_ORDER

    def v(p, s):
        a, fz, sz = slot_parts(p, f, s + 1)
        return W[s] * (a + sz) + wbar * fz
    val = [[v(p, s) for s in range(n)] for p in ps]
    best: list = [None] * (1 << n)
    back = [0] * (1 << n)
    best[0] = 0.0
    for mask in range(1 << n):
        v = best[mask]
        if v is None:
            continue
        s = mask.bit_count()
        for i in range(n):
            if not mask >> i & 1:
                m2, c = mask | 1 << i, v + val[i][s]
                if best[m2] is None or c > best[m2] + 1e-9:
                    best[m2], back[m2] = c, i
    order, mask = [], (1 << n) - 1
    while mask:
        order.append(ps[back[mask]])
        mask &= ~(1 << back[mask])
    return order[::-1] + extra


def batting_order(players, f: str) -> list:
    """The tail (batting role 'tail', or a bowler who bowls better than he bats and bats below an all-rounder's
    AR_BAT, whatever his usual role) at the bottom by batting rating; the rest in their best order by entry point
    (best_order), so the two who open best open."""
    role = {p.id: ROLE_RANK.get((p.roles or {}).get(f)) for p in players}
    bowlers = [p for p in players if role[p.id] == 4 or (is_bowler(p) and bowl_rating(p, f) > bat_rating(p, f) + 5
                                                          and (role[p.id] is None or bat_rating(p, f) < AR_BAT))]
    bats = [p for p in players if p not in bowlers]
    bowlers.sort(key=lambda p: (-bat_rating(p, f), p.id))
    return best_order(bats, f) + bowlers


TRAIN_POSITIONS = (1, 3, 4, 5, 6, 7)   # batting positions a player can train in (1 = opening, slot 1 or 2)


def trained_order(world, order: list[str]) -> list[str]:
    """The XI's batting order with each player training in a position (Player.bat_position) moved there: an opener
    already in the top two stays, else he takes slot 2 (then 1); two wanting one slot, the higher in the order gets it
    and the other the next free one. Everyone else keeps his order in the slots left."""
    want = {x: world.players[x].bat_position for x in order if world.players[x].bat_position in TRAIN_POSITIONS}
    if not want:
        return order
    out: list = [None] * len(order)
    for x in sorted(want, key=lambda x: (want[x], order.index(x))):
        s = want[x]
        tries = ([order.index(x)] if s == 1 and order.index(x) < 2 else []) + ([1, 0] if s == 1 else [s - 1])
        tries += list(range(tries[-1] + 1, len(out))) + list(range(len(out)))
        i = next(i for i in tries if i < len(out) and out[i] is None)
        out[i] = x
    rest = iter(x for x in order if x not in want)
    return [x if x is not None else next(rest) for x in out]


MIN_PACE = {"test": 3, "odi": 2, "t20": 2}
SPINNER_MIN = 45          # a frontline spinner is picked when the best one is at least this good ...
SPINNER_GAP = 20          # ... and no more than this far behind the pace bowler he displaces
SIXTH_OPTION = {"test": 0.1, "odi": 0.2, "t20": 0.2}   # weight on bowling when choosing among the batters


def pick_bowlers(players, f: str, n: int = 5) -> list:
    """
    The frontline attack: n bowlers (five; a Test side needs four at the very least and five to keep spells
    short), at least MIN_PACE[f] quicks and a frontline spinner when the squad has a good one, then the
    best of the rest by rating.
    """
    ranked = sorted((p for p in players if is_bowler(p)), key=lambda p: (-bowl_rating(p, f), p.id))
    pace = [p for p in ranked if p.bowl_type == "pace"][:MIN_PACE.get(f, 2)]
    spin = [p for p in ranked if p.bowl_type == "spin"][:1]
    rest = [p for p in ranked if p not in pace][:n - len(pace)]
    pick = pace + rest
    if spin and spin[0] not in pick and bowl_rating(spin[0], f) >= SPINNER_MIN:
        swap = [p for p in rest if p.bowl_type == "pace"]
        if swap and bowl_rating(spin[0], f) >= bowl_rating(swap[-1], f) - SPINNER_GAP:
            pick[pick.index(swap[-1])] = spin[0]
    return sorted(pick, key=lambda p: (-bowl_rating(p, f), p.id))


SPIN_LEAN = 0.10          # log(spin wickets / pace wickets) on the pitch beyond which spinners are the weapon
AR_BAT, AR_BOWL = 50, 40  # a proper all-rounder: a real batter who also bowls
PART_BAT = 30             # a bowler who can bat "at least a little"


def expected_pitch(world, fixture: dict) -> dict:
    """The pitch the captain can expect at this ground (its typical profile, not tonight's draw)."""
    from . import venues as V
    rules = world.rules[fixture["rules"]]
    family = "multiday" if rules["innings_per_side"] == 2 else rules["skill_format"]
    prof = V.profile(world, V.ground_for(world, fixture), family, fixture.get("country"))
    return {k: prof.get(k, 1.0) for k in ("pace_wkt", "spin_wkt")}


def spinners_wanted(pitch: dict | None, n: int) -> int:
    """Of n frontline bowlers, how many spinners the pitch asks for: two on a turner, none on a seamer."""
    lean = math.log((pitch or {}).get("spin_wkt", 1.0) / (pitch or {}).get("pace_wkt", 1.0))
    if lean > SPIN_LEAN:
        return min(2, n)
    if lean < -SPIN_LEAN:
        return 0
    return min(1, n)


def pick_xi(players, f: str, pitch: dict | None = None, world=None, overseas: tuple | None = None) -> list[str]:
    """With a world that has bowler tiers (data/rules/selection.json): pick_xi_tiered. Otherwise:
    The XI in priority order: keeper, then the four frontline bowlers (their mix of pace and spin set by the
    pitch; one of them must bat a little), a proper all-rounder, a batter who can bowl a few overs, then the
    best batters. Tests: four bowlers, a proper all-rounder, and six batters including the keeper.
    Each step falls back to the next-best available player if the squad lacks that type.
    """
    if world is not None and world.lifecycle_config and world.lifecycle_config.get("selection_rules"):
        xi = pick_xi_tiered(world, players, f, pitch, overseas)
        if xi:
            return xi
    test = f == "test"
    used: set = set()

    def take(pool_):
        for p in pool_:
            if p.id not in used:
                used.add(p.id)
                return p
        return None

    def by_bat(ps):
        return sorted(ps, key=lambda p: (-bat_rating(p, f), p.id))

    def by_bowl(ps):
        return sorted(ps, key=lambda p: (-bowl_rating(p, f), p.id))

    xi = []
    keeper = take(by_bat([p for p in players if p.keeper]))            # the keeper: best available, if any
    if keeper:
        xi.append(keeper)

    # four frontline bowlers: the spinners the pitch asks for, the rest pace (at least two quicks if there are any)
    pace = by_bowl([p for p in players if p.bowl_type == "pace"])
    spin = by_bowl([p for p in players if p.bowl_type == "spin"])
    spin_n = min(spinners_wanted(pitch, 4), len(spin))
    pace_n = min(max(4 - spin_n, min(2, len(pace))), len(pace))
    spin_n = min(4 - pace_n, len(spin))
    bowlers = [take(pace) for _ in range(pace_n)] + [take(spin) for _ in range(spin_n)]
    bowlers = [b for b in bowlers if b]
    rest_bowl = by_bowl([p for p in players if p.id not in used and is_bowler(p)])
    while len(bowlers) < 4 and rest_bowl:
        bowlers.append(take(rest_bowl))
    # one of the four bats a little: if none does, the best-batting bowler of the same type replaces the weakest of them
    if bowlers and not any(bat_rating(b, f) >= PART_BAT for b in bowlers):
        cands = [p for p in by_bat(players) if p.id not in used and is_bowler(p) and bat_rating(p, f) >= PART_BAT]
        if cands:
            worst = min(bowlers, key=lambda b: bowl_rating(b, f))
            pick = cands[0]
            used.add(pick.id)
            used.discard(worst.id)
            bowlers[bowlers.index(worst)] = pick
    xi += bowlers

    ar = [p for p in by_bat(players) if p.id not in used and is_bowler(p)
          and bat_rating(p, f) >= AR_BAT and bowl_rating(p, f) >= AR_BOWL]
    ar = ar or sorted((p for p in players if p.id not in used and is_bowler(p)),
                      key=lambda p: (-role_score(p, f, "allrounder"), p.id))
    xi += [q for q in [take(ar)] if q]

    batters_wanted = (6 if test else 5) - (1 if keeper else 0)
    specialists = [p for p in by_bat(players) if p.id not in used and not is_bowler(p)]
    part_bats = [p for p in by_bat(players) if p.id not in used and is_bowler(p)]
    bats = (specialists + part_bats)[:batters_wanted]                  # specialist batters first
    used.update(p.id for p in bats)
    xi += bats
    if not test:
        part = sorted((p for p in players if p.id not in used and is_bowler(p)),
                      key=lambda p: (-(bat_rating(p, f) + 0.5 * bowl_rating(p, f)), p.id))
        xi += [q for q in [take(part)] if q]                           # the batter who bowls a few overs
    while len(xi) < 11:                                                 # short squads: whoever is left, by batting
        q = take(by_bat([p for p in players if p.id not in used]))
        if q is None:
            break
        xi.append(q)
    return [p.id for p in batting_order(xi[:11], f)]


TIER_WEIGHT = {"front": 1.0, "secondary": 0.7, "part": 0.35, "none": 0.0}


def pitch_kind(pitch: dict | None, A: dict) -> str:
    """green / neutral / turner / big_turner, by how the pitch leans to spin (data/rules/selection.json attack)."""
    lean = math.log((pitch or {}).get("spin_wkt", 1.0) / (pitch or {}).get("pace_wkt", 1.0))
    if lean > A["big_turner_lean"]:
        return "big_turner"
    return "turner" if lean > SPIN_LEAN else "green" if lean < -SPIN_LEAN else "neutral"


def cond_bowl(p, f: str, pitch: dict | None, pts: float) -> float:
    """His bowling rating in these conditions: the pitch's help for his type, in rating points."""
    if not is_bowler(p):
        return 0.0
    return bowl_rating(p, f) + pts * math.log((pitch or {}).get(f"{p.bowl_type}_wkt", 1.0))


def pick_xi_tiered(world, players, f: str, pitch: dict | None = None, overseas: tuple | None = None) -> list[str] | None:
    """
    The XI by the composition shapes in data/rules/selection.json. Limited overs: four front-line bowlers, a
    secondary bowler and one more option; five front-line and one more; batting to eight with three front-line, two
    secondary and two more options; four front-line and two part-timers. Tests: four front-line and a secondary
    bowler; four and a part-timer; three front-line and two secondary (no fifth front-line bowler for his bowling: one
    plays only if his batting alone wins a top-seven place). Each shape is filled in order: the
    keeper; the front-line attack (the spinners the pitch wants, the minimum of quicks, then the best in these
    conditions, never more spinners than the pitch allows); secondary bowlers who also bat best; the batting places
    by position (slots 1-2 the two best openers, then 3, 4, ... by slot_rating; anyone may fill any position, and
    the batters already picked take the positions that suit them), keeping places for the bowling options still
    needed. A shape's front-line count is also its most: no more front-line bowlers come in as batters (unless
    no one else can fill the place). A front-line spinner beyond the pitch's limit plays only as a batter who bats
    well (attack.spin).
    Shapes are scored on the top seven in their best batting order (rated at their slots) and the five best bowlers
    in these conditions (weighted by tier), less the shape's penalty; the best wins. overseas = (players allowed,
    local nationality): the league's XI limit, kept while filling (relaxed only when there are not enough home
    players). None if no shape can be filled (the old selectors then pick).
    """
    from .bowler_tiers import tier
    R = world.lifecycle_config["selection_rules"]
    A, test = R["attack"], f == "test"
    shapes = R["composition"]["test" if test else "limited"]
    tiers = {p.id: tier(world, p, f) for p in players}
    cond = {p.id: cond_bowl(p, f, pitch, A["conditions_points"]) for p in players}
    kind = pitch_kind(pitch, A)
    want, spin_max, spin_bat_max = A["spin"]["test" if test else "limited"][kind]
    pace_min = A["min_pace"]["limited" if not test else "test_turner" if kind in ("turner", "big_turner") else "test"]
    fronts = sorted((p for p in players if tiers[p.id] == "front"), key=lambda p: (-cond[p.id], p.id))
    n_pace = sum(1 for p in fronts if p.bowl_type == "pace")
    by_bat = sorted(players, key=lambda p: (-bat_rating(p, f), p.id))
    best, memo = None, {}
    cap, local = overseas if overseas else (99, None)
    n_local = sum(1 for p in players if p.nationality == local) if overseas else 99
    if n_local < 11 - cap:
        cap = 11 - n_local                               # not enough home players: the limit relaxes
    for shape in shapes:
        xi: list = []
        n_front = shape.get("front", 0)
        p_min = min(pace_min, n_pace, n_front)
        s_max = max(spin_max, n_front - n_pace)          # too few front-line quicks: the spinners fill in

        def nf(typ=None):
            return sum(1 for q in xi if tiers[q.id] == "front" and (typ is None or q.bowl_type == typ))

        def ok(p, strict=True, batter=False):
            if local is not None and p.nationality != local and sum(1 for q in xi if q.nationality != local) >= cap:
                return False
            if strict and tiers[p.id] == "front" and nf() >= n_front:     # the shape's attack is full
                if not (test and batter):                 # Tests: unless his batting alone wins a top-order place
                    return False
            if tiers[p.id] != "front" or p.bowl_type != "spin":
                return True
            ns = nf("spin")
            return ns < s_max or (ns < spin_bat_max and bat_rating(p, f) >= A["third_spinner_bat"])

        keeper = next((p for p in by_bat if p.keeper and ok(p)), None)
        if keeper:
            xi.append(keeper)
        for p in [q for q in fronts if q.bowl_type == "spin"]:      # the spinners the pitch wants
            if nf("spin") >= min(want, s_max, n_front - p_min) or nf() >= n_front:
                break
            if p not in xi and ok(p):
                xi.append(p)
        for p in [q for q in fronts if q.bowl_type == "pace"]:      # the quicks, at least the minimum
            if nf("pace") >= p_min or nf() >= n_front:
                break
            if p not in xi and ok(p):
                xi.append(p)
        for p in fronts:                                            # then the best in these conditions
            if nf() >= n_front:
                break
            if p not in xi and ok(p) and (p.bowl_type != "spin" or nf("spin") < s_max):
                xi.append(p)
        if nf() < n_front:
            continue
        need_fs = shape.get("front_secondary", 0) - sum(1 for p in xi if tiers[p.id] in ("front", "secondary"))
        if need_fs > 0:
            sec = sorted((p for p in players if p not in xi and tiers[p.id] in ("front", "secondary")),
                         key=lambda p: (-(bat_rating(p, f) + cond[p.id]), p.id))
            for p in sec:
                if need_fs <= 0:
                    break
                if ok(p):
                    xi.append(p)
                    need_fs -= 1
            if need_fs > 0:
                continue
        options = lambda: sum(1 for p in xi if tiers[p.id] != "none")  # noqa: E731
        slots = list(range(1, TOP_ORDER + 1))            # batting positions still to fill, openers first

        def at(p, s):
            k = (p.id, s)
            if k not in memo:
                memo[k] = slot_rating(p, f, s)
            return memo[k]

        def claim(p):                                    # a batter already picked takes the position that suits him
            if slots:
                slots.remove(max(slots, key=lambda s: (at(p, s), -s)))

        for p in sorted(xi, key=lambda p: (-bat_rating(p, f), p.id)):
            if p.keeper or bat_rating(p, f) >= AR_BAT:
                claim(p)
        while len(xi) < 11:
            short = shape["options"] - options()
            pos = None
            if short >= 11 - len(xi):                    # the remaining places must go to bowling options
                cands = sorted((p for p in players if p not in xi and tiers[p.id] != "none"),
                               key=lambda p: (-(bat_rating(p, f) + 0.5 * TIER_WEIGHT[tiers[p.id]] * cond[p.id]), p.id))
            elif slots:                                  # the best for the next open position (anyone may fill it)
                pos = slots[0]
                cands = sorted((p for p in players if p not in xi), key=lambda p: (-at(p, pos), p.id))
            else:
                cands = [p for p in by_bat if p not in xi]
            cands = [p for p in cands if ok(p, batter=pos is not None)] or [p for p in cands if ok(p, strict=False)]
            if not cands:
                break
            xi.append(cands[0])
            if pos is not None:
                slots.remove(pos)
            elif bat_rating(cands[0], f) >= AR_BAT:
                claim(cands[0])
        if len(xi) < 11 or options() < shape["options"]:
            continue
        order = batting_order(xi, f)
        bats = [at(p, i + 1) for i, p in enumerate(order[:TOP_ORDER])]
        bowls = sorted((TIER_WEIGHT[tiers[p.id]] * cond[p.id] for p in xi), reverse=True)[:5]
        pen = shape.get("penalty", 0.0)
        score = (sum(bats) + sum(bowls)) * (1 - (pen.get(f, 0.0) if isinstance(pen, dict) else pen))
        if best is None or score > best[0]:
            best = (score, order)
    if best is None:
        return None
    return [p.id for p in best[1]]


def committed(world, week_abs: int) -> dict:
    """Player -> 'national' / 'franchise' commitments in this week (tours under way, league editions)."""
    out = {}
    for ftp in world.ftp.get("cycles", {}).values():
        for t in ftp["tours"]:
            a, z = w_abs(t["start"]), w_abs(t["start"]) + t["weeks"]
            if a <= week_abs < z:
                fmts = {s["format"] for s in t["series"]}
                for team in t["teams"]:
                    for f in fmts:
                        for pid in world.squads.get(team, {}).get(f, []):
                            out[pid] = "national"
        for e in ftp["events"]:
            a = w_abs(e["start"])
            if e["reservation"] == "hard" and a <= week_abs < a + e["weeks"]:
                for team in e.get("field") or e["participants"]:
                    for pid in world.squads.get(team, {}).get(e["format"], []):
                        out[pid] = "national"
    for ed in world.leagues.values():
        if w_abs(ed["start"]) <= week_abs <= w_abs(ed["end"]):
            ok = {r["player"]: r for r in (ed.get("noc") or [])}
            for tid in world.competitions[ed["league"]].teams:
                for r in world.registrations:
                    if r.team == tid and r.player not in out:
                        st = ok.get(r.player, {}).get("status", "free")
                        if st not in ("refused", "quit_international"):
                            out[r.player] = "franchise"
    return out


def refresh_ai_squads(world, week_abs: int, teams_with_games: dict) -> None:
    """teams_with_games: team -> set of formats it plays in the next weeks."""
    for team, fmts in sorted(teams_with_games.items()):
        t = world.teams.get(team)
        if t is None or not uses_squads(world, team):
            continue
        sq = world.squads.setdefault(team, {})
        players = pool(world, team)
        if world.orgs and t.manager == "ai":
            from .org.domestic import pathway_ok
            season = week_abs // 52
            players = [p for p in players if pathway_ok(world, team, p, season)]
        ids = {p.id for p in players}
        for f in sorted(fmts):
            mine = t.manager != "ai" and sq.get(f)
            if mine:
                sq[f] = [x for x in sq[f] if x in ids and world.players[x].plays(f, intl=True)]   # drop retired / departed, keep the manager's picks
            if not mine or len(sq[f]) < 11:
                sq[f] = pick_squad(players, f, world=world, team=team)     # the captain included
            if world.orgs:
                from .org.squads import note
                note(world, team, f, sq[f])


def unavailable(world, fixture: dict, team: str, busy: dict, commit: dict, pid: str) -> str | None:
    """Why a player cannot play this fixture for this team (None = available)."""
    t = world.teams[team]
    p = world.players.get(pid)
    fmt = world.rules[fixture["rules"]]["skill_format"] if fixture.get("rules") in world.rules else None
    if p is not None and fmt in ("t20", "odi", "test") and not p.plays(fmt, intl=t.kind == "national"):
        return "retired from the format"
    if p is not None and t.kind == "national" and fmt and world.politics.get("retirements"):
        from .people.retirement import rested
        if rested(world, pid, fixture, fmt):
            return "rested (workload deal)"
    d0 = d_abs(fixture["date"])
    if busy.get(pid, set()) & set(range(d0, d0 + fixture["days"])):
        return "playing another match"
    c = commit.get(pid)
    if t.kind == "national" or c is None:
        return None
    if c == "national":
        return "international duty"
    if t.kind != "franchise":
        return "franchise league"
    return None


def overseas_rule(world, fixture: dict, team: str) -> tuple[int, str] | None:
    """(overseas players allowed in the XI, local nationality) in a franchise league fixture, else None."""
    if not world.org_config or world.teams[team].kind != "franchise":
        return None
    R = world.org_config["market"]["leagues"].get(fixture["comp"])
    if not R:
        return None
    from .fixtures import league_country
    return R["overseas_xi"], league_country(world, fixture["comp"])


def cap_overseas(world, xi: list[str], free_ids: list[str], f: str, pitch, rule) -> list[str]:
    """Overseas players beyond the league's XI limit make way (from the bottom of the order) for the best
    available home players; the limit relaxes when there are not enough home players."""
    if rule is None:
        return xi
    cap, local = rule
    over = [x for x in xi if world.players[x].nationality != local]
    if len(over) <= cap:
        return xi
    spare = [world.players[x] for x in free_ids if x not in xi and world.players[x].nationality == local]
    drop = over[cap:][::-1]
    out = list(xi)
    for x in drop:
        if not spare:
            break
        i = out.index(x)
        role = role_of(world.players[x], f, i + 1)
        rep = max(spare, key=lambda p: (role_score(p, f, role, i + 1), p.id))   # the best home player for his role and slot
        out[i] = rep.id
        spare = [p for p in spare if p.id != rep.id]
    return out


def choose_xi(world, fixture: dict, team: str, f: str, busy: dict, commit: dict, chosen: list[str] | None,
              edition: dict | None = None, slots: list[dict] | None = None) -> list[str]:
    """The XI for a fixture: from a manager's lineup slots, else his chosen ids, else the AI selectors."""
    rule = overseas_rule(world, fixture, team)
    xi = _choose_xi(world, fixture, team, f, busy, commit, chosen, edition, slots, rule)
    if rule is not None:
        d0 = d_abs(fixture["date"])
        days = set(range(d0, d0 + fixture["days"]))
        free = [p.id for p in pool(world, team, edition) if unavailable(world, fixture, team, busy, commit, p.id) is None
                and not (busy.get(p.id, set()) & days)]
        xi = cap_overseas(world, xi, free, f, expected_pitch(world, fixture), rule)
    return xi


def _choose_xi(world, fixture: dict, team: str, f: str, busy: dict, commit: dict, chosen: list[str] | None,
               edition: dict | None = None, slots: list[dict] | None = None, rule=None) -> list[str]:
    d0 = d_abs(fixture["date"])
    days = set(range(d0, d0 + fixture["days"]))
    pitch = expected_pitch(world, fixture)
    allp = {p.id: p for p in pool(world, team, edition)}
    squad = (world.squads.get(team, {}).get(f) if uses_squads(world, team) else None) or sorted(allp)

    def free(pid):
        return pid in allp and unavailable(world, fixture, team, busy, commit, pid) is None

    if slots:
        xi = fill_lineup(slots, [allp[x] for x in sorted(allp) if free(x)], f)
        if len(xi) == 11:
            return xi
        chosen = xi
    if chosen:
        xi = [x for x in dict.fromkeys(chosen) if free(x)][:11]
        if len(xi) == 11:
            return xi
    else:
        xi = []
    avail = [allp[x] for x in squad if free(x) and x not in xi]
    if len(xi) + len(avail) < 11:
        avail += [p for k, p in sorted(allp.items()) if free(k) and k not in xi and p not in avail]
    if len(xi) + len(avail) < 11:                      # short: players away but not playing those days
        avail += [p for k, p in sorted(allp.items()) if k not in xi and p not in avail and not (busy.get(k, set()) & days)]
    if chosen:
        need = pick_xi(avail, f, pitch, world, rule)[:11 - len(xi)]
        return xi + need                               # the manager's order kept; replacements bat at the end
    xi = pick_xi(avail, f, pitch, world, rule)
    return trained_order(world, xi) if world.teams[team].kind == "domestic" else xi
