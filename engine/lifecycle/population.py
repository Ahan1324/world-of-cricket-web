"""
Population: domestic clubs, the starting domestic population, temporary fill-ins and retirements.

Domestic clubs (data/lifecycle/domestic.json) become teams "dom-<board>-<club>" with first-class,
List A and T20 competitions per board. Every player holds at most one domestic registration per
board ("dom-<board>"); real players get the club they last played for (Cricsheet domestic
matches, Ranji summaries) or, failing that, the emptiest club of their country.

The clubs get the real players of the corpus (county, Shield, Plunket, Sri Lankan, Indian domestic players ...),
rated by the ingestion like everyone else. Where the data cannot fill a club to its squad_size, it is filled with
temporary generated players (Player.placeholder, fill_placeholders): weak ones, copied from the bottom of the real
domestic-only players of that country, so that every Test nation's competitions run. They stand for the players
the data still lacks (world.meta["placeholders"]; tools/coverage_report.py lists them) and are replaced when the
data are added. They are not in franchise auctions or free agency.

New players arrive through scouting (engine/lifecycle/scouting.py): each club picks from its scouted youngsters.
Associate sides without a domestic game only replace their retirements: each keeps the number of active players of
its nationality it started with (world.meta["national_target"]), each newcomer's estimate copied from a real
associate player of about his age and bowling type (national_intake); once a board has clubs, they scout instead.
"""
from __future__ import annotations

import math
from collections import defaultdict

from ..model import Competition, Registration, Team
from .generate import copy_state_from, draw_debut_age, names_in_use, new_player, seed_player_state
from .playing import club_id
from . import current as CUR
from .season import refresh_skills, season_prior


def boards_of(dom: dict) -> list[str]:
    return [b for b in dom if not b.startswith("_")]


COMP_FORMAT = {"fc": "test", "la": "odi", "t20": "t20"}          # skill format of each domestic competition


def has_evidence(p, fmt: str) -> bool:
    """A real player with seasons in that skill format in the data (first-class counts as test)."""
    return not p.generated and bool(p.career_years.get(fmt) or p.career_pre.get(fmt))


def setup_domestic(world, L) -> None:
    dom = world.lifecycle_config["domestic"]
    for b in boards_of(dom):
        if b not in world.teams:
            continue
        for club in dom[b]["clubs"]:
            tid = club_id(b, club)
            world.teams[tid] = Team(tid, club, "domestic", [])
    name_board = {world.teams[b].name: b for b in boards_of(dom) if b in world.teams}
    load = defaultdict(int)
    for k in sorted(world.players):
        p = world.players[k]
        c = L.clubs.get(k)
        tid = None
        if c and club_id(c["board"], c["club"]) in world.teams:
            b, tid = c["board"], club_id(c["board"], c["club"])
        elif p.nationality in name_board:
            b = name_board[p.nationality]
            clubs = [club_id(b, x) for x in dom[b]["clubs"]]
            tid = min(clubs, key=lambda t: (load[t], t))
        if tid:
            load[tid] += 1
            world.register(Registration(k, tid, f"dom-{b}", "domestic", world.date.season))
    squad = defaultdict(list)
    for r in world.registrations:
        if r.kind == "domestic":
            squad[r.team].append(world.players[r.player])
    target = {}
    for b in boards_of(dom):
        if b not in world.teams:
            continue
        d = dom[b]
        clubs = [club_id(b, c) for c in d["clubs"]]
        for tid in clubs:
            target[tid] = d["squad_size"]
        for k, n in list(d["matches"].items()):
            if n <= 0:
                continue
            cid = f"dom-{b}-{k}"
            fmt = {"fc": "first_class", "la": "odi", "t20": "t20"}[k]
            world.competitions[cid] = Competition(cid, f"{world.teams[b].name} {dict(fc='first-class', la='List A', t20='T20')[k]}", fmt, list(clubs))
            for tid in clubs:
                world.teams[tid].competitions.append(cid)
    world.meta["domestic_disabled"] = {}
    world.meta["club_target"] = target


def fill_placeholders(world, L, cfg, rng) -> list[str]:
    """Temporary weak players for clubs the data cannot fill to squad_size: each copies the estimate of a real
    domestic-only player of his country from the bottom quarter by rating (the margin of who makes the data)."""
    dom = world.lifecycle_config["domestic"]
    pro = {r.player for r in world.registrations if r.kind in ("national", "franchise")}
    count = defaultdict(int)
    for r in world.registrations:
        if r.kind == "domestic":
            count[r.team] += 1
    taken = names_in_use(world)
    new, record = [], {}
    for b in boards_of(dom):
        if b not in world.teams:
            continue
        nat = world.teams[b].name
        pool = sorted((q for q in world.players.values() if not q.generated and q.state and q.birth_year and q.id not in pro
                       and q.nationality == nat), key=lambda q: (_best_z(q), q.id))
        if len(pool) < 8:
            pool = sorted((q for q in world.players.values() if not q.generated and q.state and q.birth_year and q.id not in pro),
                          key=lambda q: (_best_z(q), q.id))
        weak = pool[:max(4, len(pool) // 4)]
        for club in dom[b]["clubs"]:
            tid = club_id(b, club)
            n = dom[b]["squad_size"] - count[tid]
            for _ in range(max(0, n)):
                age = draw_debut_age(L, cfg, rng) + int(rng.integers(0, 9))
                p = new_player(world, L, cfg, _next_id(world, world.date.season), nat, world.date.season - age + 18, 18, rng,
                               club, taken)
                p.birth_year = world.date.season - age
                like = [q for q in weak if q.bowl_type == p.bowl_type] or weak
                copy_state_from(L, cfg, p, like[int(rng.integers(len(like)))], rng)
                p.placeholder = True
                world.players[p.id] = p
                world.register(Registration(p.id, tid, f"dom-{b}", "domestic", world.date.season))
                new.append(p.id)
            if n > 0:
                record.setdefault(b, {})[world.teams[tid].name] = n
    world.meta["placeholders"] = record
    refresh_skills(world, L, new)
    return new


def _best_z(p) -> float:
    return max((v[3] for f in p.skills.values() for a, v in f.items() if a in ("ability", "attack") and len(v) > 3), default=-2.0)


def init_seed_states(world, L, cfg, rng) -> None:
    for k in sorted(world.players):
        seed_player_state(world, L, cfg, world.players[k], rng)
    CUR.seed_rosters(world, L)
    season_prior(world, L, world.date.season, sorted(k for k, p in world.players.items() if p.state))


def _next_id(world, season: int) -> str:
    n = world.meta.get("next_player", 1)
    world.meta["next_player"] = n + 1
    return f"g{season}-{n:05d}"


def hazard(cfg, age: float, best_z: float, domestic_only: bool, unselected: bool, max_age: float | None = None) -> float:
    R = cfg["retirement"]
    if age >= (max_age if max_age is not None else R["max_age"]):
        return 1.0
    h = R["base"] + R["peak"] / (1 + math.exp(-(age - R["mid_age"]) / R["spread"]))
    h *= math.exp(-R["level_slope"] * 0.3 * best_z)
    if domestic_only:
        h *= R["domestic_multiplier"]
    if unselected:
        h *= R["unselected_multiplier"]
    return min(1.0, h)


FORMATS = ("test", "odi", "t20")


def format_z(p, fmt: str) -> float:
    v = [x[3] for a, x in p.skills.get(fmt, {}).items() if a in ("ability", "attack") and len(x) > 3]
    return max(v, default=-2.0)


def retirements(world, L, cfg, season: int, play: dict, rng) -> tuple[list[str], list[tuple[str, str, str]]]:
    """Season end, per format: a player may retire from international cricket in a format (capped players still
    available to their country in it) and from the format altogether, each by the hazard at his age moved by that
    format's offset (settings.json retirement: intl_offset, format_offset, format_max_age), his level in it and
    whether he played it this season (for internationals: the hazard times his reasons, engine/people/retirement.py:
    squad place, workload, money, his board, a title won; the board may have answered them). One draw per player a season
    decides them all, so the formats go in the order of their hazards (the international game before the format,
    Tests before franchise T20). Retired from every format: retired. Retired from every international format:
    franchise-only. Registrations he can no longer use end. -> (fully retired, [(player, format, "intl" | "all", the
    teams he was with)])."""
    R = cfg["retirement"]
    kinds, teams = defaultdict(set), defaultdict(set)
    for r in world.registrations:
        kinds[r.player].add(r.kind)
        teams[r.player].add(r.team)
    from ..people import retirement as RET
    capped = world.meta.get("capped", {})
    in_squad = RET.in_squads(world)
    won = RET.icc_winners(world, season)
    Q = RET.settings(cfg)
    out, steps = [], []
    for k in sorted(world.players):
        p = world.players[k]
        if p.retired or p.birth_year is None:
            continue
        age = season - p.birth_year
        played = (play.get(k) or {}).get("m", {})
        u = rng.random()
        for f in FORMATS:
            if f in p.retired_formats:
                continue
            z = format_z(p, f)
            mx = R["format_max_age"][f]
            if u < hazard(cfg, age + R["format_offset"][f], z, kinds[k] <= {"domestic"}, played.get(f, 0) <= 0, mx):
                p.retired_formats[f] = season
                steps.append((k, f, "all"))
            elif k in capped and p.plays(f, intl=True) and not p.franchise_only and \
                    u < RET.reasons(world, cfg, p, f, season, in_squad, RET.load_of(world, k, Q, played), won)[0]:
                p.retired_intl[f] = season
                steps.append((k, f, "intl"))
        if all(f in p.retired_formats for f in FORMATS):
            p.retired, p.retired_season, p.state = True, season, {}
            p.training = None
            out.append(k)
        elif k in capped and not p.franchise_only and not any(p.plays(f, intl=True) for f in FORMATS):
            p.franchise_only = True
    gone = set(out)
    world.registrations = [r for r in world.registrations if r.player not in gone and still_plays(world, r)]
    return out, [(k, f, sc, sorted(teams[k])) for k, f, sc in steps if k not in gone]


def still_plays(world, r) -> bool:
    """Whether a registration still has a format he plays: a franchise his T20, a club any format its domestic game
    plays, a national side any format he still plays for his country."""
    p = world.players.get(r.player)
    if p is None:
        return False
    if r.kind == "national":
        return any(p.plays(f, intl=True) for f in FORMATS)
    if r.kind == "franchise":
        return p.plays("t20")
    dom = world.lifecycle_config.get("domestic", {}).get((r.competition or "")[4:], {})
    fmts = [COMP_FORMAT[c] for c, n in dom.get("matches", {}).items() if n > 0 and c in COMP_FORMAT] or list(FORMATS)
    return any(p.plays(f) for f in fmts)


def note_national_targets(world) -> None:
    """Each associate side's starting number of active players (national_intake keeps it)."""
    out = {}
    for b, d in world.ftp_config["boards"].items():
        if d.get("associate") and b in world.teams:
            nat = world.teams[b].name
            out[b] = sum(1 for p in world.players.values() if p.nationality == nat and not p.retired and p.state)
    world.meta["national_target"] = out


def national_intake(world, L, cfg, season: int, rng) -> list[str]:
    """Newcomers for the associate sides without a domestic game, back to their starting number of active players."""
    dom = world.lifecycle_config.get("domestic", {})
    target = {b: n for b, n in world.meta.get("national_target", {}).items() if b not in dom}
    names = {world.teams[b].name for b in target if b in world.teams}
    real = sorted((q for q in world.players.values() if not q.generated and q.state and q.birth_year and q.nationality in names),
                  key=lambda q: q.id)
    taken = names_in_use(world)
    active = defaultdict(int)
    for p in world.players.values():
        if not p.retired and p.state:
            active[p.nationality] += 1
    new = []
    for b, n in sorted(target.items()):
        if b not in world.teams:
            continue
        nat = world.teams[b].name
        for _ in range(max(0, n - active[nat])):
            da = draw_debut_age(L, cfg, rng)
            p = new_player(world, L, cfg, _next_id(world, season), nat, season, da, rng, None, taken)
            like = [q for q in real if q.bowl_type == p.bowl_type] or real
            if like:
                like.sort(key=lambda q: (abs(season - q.birth_year - da), q.id))
                copy_state_from(L, cfg, p, like[int(rng.integers(min(5, len(like))))], rng)
            world.players[p.id] = p
            new.append(p.id)
    refresh_skills(world, L, new)
    return new


def new_squad(world, L, cfg, b: str, tid: str, n: int, season: int, rng, like_nationals: bool = False) -> list[str]:
    """n generated players registered with a new club (a club or domestic game the board has just set up).
    like_nationals: estimates copied from the board's own real players (associates), else from real domestic-only
    players of about the same age."""
    nat = world.teams[b].name
    taken = names_in_use(world)
    real = sorted((q for q in world.players.values() if not q.generated and q.state and q.birth_year and q.nationality == nat),
                  key=lambda q: q.id) if like_nationals else []
    new = []
    for _ in range(max(0, n)):
        da = draw_debut_age(L, cfg, rng)
        age = da + int(rng.integers(0, 8))
        p = new_player(world, L, cfg, _next_id(world, season), nat, season - age + da, da, rng, world.teams[tid].name, taken,
                       like_real=not real)
        like = [q for q in real if q.bowl_type == p.bowl_type] or real
        if like:
            like.sort(key=lambda q: (abs(season - q.birth_year - age), q.id))
            copy_state_from(L, cfg, p, like[int(rng.integers(min(8, len(like))))], rng)
        world.players[p.id] = p
        world.register(Registration(p.id, tid, f"dom-{b}", "domestic", season))
        new.append(p.id)
    refresh_skills(world, L, new)
    return new
