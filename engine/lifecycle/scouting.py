"""
Grassroots intake: every domestic club's scouts find young players each season, and the club chooses whom to sign.

Scouting (season week settings "scouting" week, early January): each club gets a list of prospects for next season,
as many as it is expected to need (its squad target + extra_per_club - its players + the retirements its squad's ages
make likely) plus `choice` more to choose from, and up to `academy_choice` more for a strong academy (its own and its
board's). A prospect is a generated player (engine/lifecycle/generate.py: the debut prior, his region, the estimate of
a real domestic player of his age), shaped by those academies. Prospects live in world.meta["prospects"][club] until the
season ends; they play nowhere and belong to nobody.

Signing (the end of the season, after retirements): a club signs prospects on a rookie domestic contract (the market's
rookie terms). An AI club signs the best by value until it is back at its target size; a manager's club signs the
ones he ticked (Domestic > Scouting, saved at once in world.orgs[club]["prospect_picks"]), up to target +
max_over_target; a manager who ticked nothing gets the AI's choice and is told. Prospects nobody signs are gone.
Signed players are like any other domestic player: free agency, franchise auctions, drafts and direct signings
take them by each league's own rules.
"""
from __future__ import annotations

from dataclasses import asdict

from ..market.free_agency import club_regs, clubs_of, domestic_boards, target_size
from ..market.value import domestic_value
from ..model import PLAYER_FIELDS, Player, Registration
from ..org.common import team_formats
from .generate import draw_debut_age, names_in_use, new_player
from .population import _next_id, hazard
from .season import refresh_skills


def settings(cfg) -> dict:
    return dict(dict(week=44, choice=3, academy_choice=2), **cfg.get("scouting", {}))


def prospects(world) -> dict:
    return world.meta.setdefault("prospects", {})


def to_player(d: dict) -> Player:
    return Player(**{k: v for k, v in d.items() if k in PLAYER_FIELDS})


def expected_leavers(world, cfg, tid: str, regs) -> float:
    s = world.date.cricket_season
    out = 0.0
    for r in regs:
        p = world.players.get(r.player)
        if p and p.birth_year:
            out += hazard(cfg, s - p.birth_year, -0.5, True, False)
    return out


def academy_level(world, tid: str, b: str) -> float:
    """-1 .. 1: the club's and its board's academies against an ordinary one (50)."""
    lv = [world.orgs.get(tid, {}).get("academy", 50.0)] + ([world.orgs[b]["academy"]] if b in world.orgs else [])
    return (sum(lv) / len(lv) - 50) / 50


def scout(world, L, cfg, rng) -> dict[str, int]:
    """This season's prospects for every club. -> club -> how many."""
    S = settings(cfg)
    season = world.date.cricket_season + 1
    regs = club_regs(world)
    taken = names_in_use(world)
    P = prospects(world)
    P.clear()
    out = {}
    for b in domestic_boards(world):
        nat = world.teams[b].name
        for tid in clubs_of(world, b):
            have = regs.get(tid, [])
            need = max(0, target_size(world, tid) + cfg["intake"]["extra_per_club"] - len(have)
                       + round(expected_leavers(world, cfg, tid, have)))
            a = academy_level(world, tid, b)
            n = need + S["choice"] + max(0, round(S["academy_choice"] * a))
            ids = []
            for _ in range(n):
                da = draw_debut_age(L, cfg, rng)
                p = new_player(world, L, cfg, _next_id(world, season), nat, season, da, rng, world.teams[tid].name, taken,
                               like_real=True)
                world.players[p.id] = p                      # rated, then kept aside
                ids.append(p.id)
            _academy(world, L, cfg, ids, a)
            refresh_skills(world, L, ids)
            P[tid] = [asdict(world.players.pop(k)) for k in ids]
            out[tid] = n
    return out


def _academy(world, L, cfg, ids: list[str], a: float) -> None:
    """The same academy effect as engine/org/economy.apply_academy, for players not yet at a club."""
    import math
    if not world.orgs or abs(a) < 1e-6:
        return
    X, T = world.org_config["economy"]["effects"], cfg["talent"]
    for k in ids:
        for attr, st in world.players[k].state.items():
            sd_u = math.sqrt(T["persistent_share"] * L.A[attr]["q"] / T["horizon"])
            st["u"] = round(st["u"] + X["academy_talent"] * sd_u * a, 6)
            for key in ("x", "M"):
                st[key][0] = round(st[key][0] + X["academy_offset"] * a, 6)


def ai_picks(world, tid: str, rows: list[dict], room: int) -> list[str]:
    """The best prospects by value to the club, up to room."""
    b = next((x for x in domestic_boards(world) if tid in clubs_of(world, x)), None)
    fmts = team_formats(world, tid)
    val = {d["id"]: domestic_value(world, to_player(d), b, fmts) for d in rows}
    return sorted(val, key=lambda k: (-val[k], k))[:max(0, room)]


def sign(world, L, cfg) -> tuple[list[str], list[tuple[str, list[str]]]]:
    """Season end: each club signs from its prospects; the rest are gone.
    -> (new player ids, [(manager's club, names signed for him by the AI)])"""
    M = world.org_config["market"]["domestic"] if world.org_config else {"max_over_target": 3}
    season = world.date.cricket_season + 1
    regs = club_regs(world)
    new, for_you = [], []
    for tid, rows in sorted(prospects(world).items()):
        if tid not in world.teams or not rows:
            continue
        b = next((x for x in domestic_boards(world) if tid in clubs_of(world, x)), None)
        if b is None:
            continue
        have = len(regs.get(tid, []))
        room = target_size(world, tid) + cfg["intake"]["extra_per_club"] - have
        org = world.orgs.get(tid, {})
        picks = org.get("prospect_picks")
        ids = {d["id"] for d in rows}
        if world.teams[tid].manager != "ai" and picks is not None:
            chosen = [k for k in picks if k in ids][:max(0, target_size(world, tid) + M["max_over_target"] - have)]
        else:
            chosen = ai_picks(world, tid, rows, room)
            if world.teams[tid].manager != "ai" and chosen:
                for_you.append((tid, [d["name"] for d in rows if d["id"] in chosen]))
        for d in rows:
            if d["id"] not in chosen:
                continue
            p = to_player(d)
            p.debut_season = season
            world.players[p.id] = p
            world.register(Registration(p.id, tid, f"dom-{b}", "domestic", season))
            p.relations.setdefault(tid, 20)
            new.append(p.id)
        org.pop("prospect_picks", None)
    prospects(world).clear()
    return new, for_you
