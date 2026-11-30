"""
Building a domestic game, changing its clubs, and full membership (settings: data/org/development.json).

Founding (associates, and any board the data give no domestic game): one competition at a time (T20, List A or
first-class). The board pays the influence when work starts and the money weekly over the project's weeks
(world.politics["development"][board]); when it is done the clubs exist (named from club_names), the board's players
without a club are spread over them (strongest first, in turn), each club is filled to squad_size with generated
players modelled on the board's own real players, and the competition is in the board's domestic game from the next
calendar year (its window from the board's home season). Later competitions reuse the clubs and cost base_cost.
From then on the board's domestic body (board and clubs) decides its structure by motion like any other, and its
clubs scout their own youngsters.

Clubs (domestic motion `clubs`): the change is kept as the target and made in calendar week 1, before the year's
fixtures. New clubs get a ground, an organisation and a squad (free agents first, up to half, then generated players).
A club that goes (the last one added, else the one with fewest fans; never one a manager runs) releases its players
to free agency; its team stays in the world as "defunct" for the records.

Full membership (ICC motion membership.<board> -> "full"): an associate that runs a first-class competition can be
put to the ICC. Each member's stance weighs mostly the candidate's results (its ranking in its main format and its
win share against full members), then its commercial weight and its readiness (first-class seasons run, club
facilities, solvency), as Ireland and Afghanistan were judged in 2017. A new full member plays Tests (the FTP adds them
from its next cycle), holds full_member votes at the ICC, takes a full member's share of the ICC's distribution
(full_member icc_share) and is outside the WTC.

Money for a young domestic game (setting it up, its clubs' income, wages, match fees and prizes) is scaled to the
board's size (common.club_scale), so it fits a small associate and grows with it.
"""
from __future__ import annotations

import random

import numpy as np

from ..lifecycle.playing import club_id
from ..model import Team
from . import influence as INF
from .common import club_scale, domestic_wage_band
from .economy import post

FMT_ORDER = ("t20", "la", "fc")
NAMES = {"t20": "T20", "la": "List A", "fc": "first-class"}


def D(world) -> dict:
    return world.org_config["development"]


def dom(world) -> dict:
    return world.lifecycle_config.setdefault("domestic", {})


def projects(world) -> dict:
    return world.politics.setdefault("development", {})


def _rng(world, *key) -> np.random.Generator:
    return np.random.default_rng(random.Random("|".join(str(k) for k in (world.seed,) + key)).getrandbits(63))


# ── founding a domestic game ─────────────────────────────────────────────────
def founder(world, b: str) -> bool:
    """A board that builds its domestic game itself: one the real data give none (the associates)."""
    d = dom(world).get(b)
    return world.teams.get(b) is not None and world.teams[b].kind == "national" and (d is None or bool(d.get("founded")))


def can_found(world, b: str) -> list[str]:
    """Competitions this board could start now."""
    if not founder(world, b) or b in projects(world):
        return []
    d = dom(world).get(b)
    return [k for k in FMT_ORDER if d is None or d["matches"].get(k, 0) <= 0]


def found_cost(world, b: str, k: str, clubs: int) -> dict:
    F = D(world)["found"][k]
    first = b not in dom(world)
    money = round((F["base_cost"] + (F["cost_per_club"] * clubs if first else 0)) * club_scale(world, b), -3)
    return dict(money=money, influence=F["influence"], weeks=F["weeks"],
                week=round(money / F["weeks"], -2), clubs=clubs if first else len(dom(world)[b]["clubs"]), first=first)


def start_found(world, b: str, k: str, clubs: int | None = None) -> str | None:
    """-> None, or why not."""
    if k not in can_found(world, b):
        return "not possible now" if founder(world, b) else "this board's domestic game is changed by motion"
    lo, hi = D(world)["new_game"]["clubs"]
    n = int(clubs or D(world)["new_game"]["default_clubs"])
    if b not in dom(world) and not lo <= n <= hi:
        return f"clubs: {lo}-{hi}"
    c = found_cost(world, b, k, n)
    if not INF.spend(world, b, c["influence"], f"setting up a {NAMES[k]} competition"):
        return f"needs {c['influence']} influence"
    projects(world)[b] = dict(format=k, clubs=c["clubs"], weeks=c["weeks"], left=c["weeks"], week=c["week"], money=c["money"],
                              started=[world.date.season, world.date.week])
    return None


def project_week(world) -> list[tuple[str, str]]:
    """Weekly instalments; finished projects found their competition. -> [(board, format)] finished."""
    done = []
    for b in sorted(projects(world)):
        pr = projects(world)[b]
        post(world, b, "development", -pr["week"])
        pr["left"] -= 1
        if pr["left"] <= 0:
            found(world, b, pr["format"], pr["clubs"])
            del projects(world)[b]
            done.append((b, pr["format"]))
    return done


def default_windows(world, b: str) -> dict:
    a, z = (world.ftp_config["boards"].get(b, {}).get("home_seasons") or [[14, 38]])[0]
    n = (z - a) % 52 + 1
    mid = (a - 1 + n // 2) % 52 + 1
    return {"fc": [a, z], "la": [a, (mid - 2) % 52 + 1], "t20": [mid, z]}


def club_names(world, b: str, n: int) -> list[str]:
    used = {t.name for t in world.teams.values()} | set(dom(world).get(b, {}).get("clubs", []))
    pool = [x for x in D(world)["club_names"].get(b, []) if x not in used]
    out, i = [], 1
    while len(out) < n:
        if pool:
            out.append(pool.pop(0))
            continue
        x = f"{world.teams[b].name} XI {i}"
        i += 1
        if x not in used:
            out.append(x)
    return out


def found(world, b: str, k: str, clubs: int) -> None:
    """The competition exists: clubs (and their squads) first if the board has none yet."""
    from .domestic import ensure_competition
    G = D(world)["new_game"]
    if b not in dom(world):
        dom(world)[b] = dict(clubs=[], matches={"fc": 0, "la": 0, "t20": 0}, squad_size=G["squad_size"], level=G["level"],
                             windows=default_windows(world, b), founded={})
        add_clubs(world, b, clubs, spread_nationals=True)
    d = dom(world)[b]
    d["founded"][k] = world.date.cricket_season
    d["matches"][k] = min(G["max_matches"][k], 2 * (len(d["clubs"]) - 1))
    ensure_competition(world, b, k)


# ── adding and removing clubs ────────────────────────────────────────────────
def add_clubs(world, b: str, n: int, spread_nationals: bool = False) -> list[str]:
    from ..lifecycle import model as LM
    from ..lifecycle.population import new_squad
    from ..market.free_agency import free_agents, sign
    from ..market.value import domestic_value
    from ..model import Registration
    from .. import venues as V
    from .setup import new_org
    d = dom(world)[b]
    comps = [f"dom-{b}-{k}" for k in FMT_ORDER if f"dom-{b}-{k}" in world.competitions]
    tids = []
    for name in club_names(world, b, n):
        tid = club_id(b, name)
        world.teams[tid] = Team(tid, name, "domestic", list(comps))
        for c in comps:
            world.competitions[c].teams.append(tid)
        d["clubs"].append(name)
        d.setdefault("added", []).append(name)
        world.meta.setdefault("club_target", {})[tid] = d["squad_size"]
        if world.org_config:
            world.orgs[tid] = new_org(world, tid)
        tids.append(tid)
    if world.venues.get("grounds"):
        V.setup(world)
    size = d["squad_size"]
    have = {t: 0 for t in tids}
    fas = sorted(free_agents(world, b), key=lambda p: (-domestic_value(world, p, b), p.id))
    if not spread_nationals:
        fas = fas[:len(tids) * size // 2]
    for i, p in enumerate(fas):                                  # in turn, so the strongest are spread out
        tid = tids[i % len(tids)] if (i // len(tids)) % 2 == 0 else tids[-1 - i % len(tids)]
        if have[tid] >= size:
            continue
        if world.org_config:
            sign(world, p, tid, domestic_wage_band(world, b)[0], 2)
        else:
            world.register(Registration(p.id, tid, f"dom-{b}", "domestic", world.date.season))
        have[tid] += 1
    L, cfg = LM.load(), world.lifecycle_config
    for tid in tids:
        new_squad(world, L, cfg, b, tid, size - have[tid], world.date.season, _rng(world, "club", tid),
                  like_nationals=b not in world.ftp_config["boards"] or bool(world.ftp_config["boards"][b].get("associate")))
    from ..keepers import ensure_per_team
    ensure_per_team(world)
    return tids


def remove_clubs(world, b: str, n: int) -> list[str]:
    d = dom(world)[b]
    added = d.get("added", [])
    cand = [club_id(b, c) for c in d["clubs"] if world.teams.get(club_id(b, c)) and world.teams[club_id(b, c)].manager == "ai"]
    order = sorted(cand, key=lambda t: (-(added.index(world.teams[t].name) + 1) if world.teams[t].name in added else 0,
                                        world.orgs.get(t, {}).get("fans", 0), t))
    gone = order[:n]
    for tid in gone:
        t = world.teams[tid]
        for c in t.competitions:
            if c in world.competitions and tid in world.competitions[c].teams:
                world.competitions[c].teams.remove(tid)
        t.competitions, t.kind = [], "defunct"
        world.registrations = [r for r in world.registrations if r.team != tid]
        world.orgs.pop(tid, None)
        world.meta.get("club_target", {}).pop(tid, None)
        world.meta.get("prospects", {}).pop(tid, None)
        d["clubs"].remove(t.name)
        if t.name in added:
            added.remove(t.name)
    return gone


def apply_pending(world, season: int) -> list[tuple[str, int, int]]:
    """Club numbers decided by motion, made before the calendar year's fixtures. -> [(board, old, new)]"""
    out = []
    for b in sorted(dom(world)):
        d = dom(world)[b]
        want = d.pop("clubs_target", None)
        if want is None or b not in world.teams:
            continue
        old = len(d["clubs"])
        if want > old:
            add_clubs(world, b, want - old)
        elif want < old:
            remove_clubs(world, b, old - want)
        out.append((b, old, len(d["clubs"])))
    return out


# ── full membership ──────────────────────────────────────────────────────────
def is_associate(world, b: str) -> bool:
    return bool(world.ftp_config["boards"].get(b, {}).get("associate"))


def eligible(world, b: str) -> str | None:
    """None if the board can be put up for full membership, else why not."""
    if not is_associate(world, b):
        return "already a full member"
    if dom(world).get(b, {}).get("matches", {}).get("fc", 0) <= 0:
        return "needs a first-class competition of its own"
    return None


def main_format(world, b: str) -> str:
    return "odi" if "odi" in world.ftp_config["boards"].get(b, {}).get("formats", ("odi",)) else "t20"


def candidacy(world, b: str) -> dict:
    """The case for full membership, each part 0-1: results, commercial weight, readiness."""
    from .. import icc as ICC
    from .. import rankings as RK
    from ..dates import WPY, DPW, abs_day
    F = D(world)["full_member"]
    fmt = main_format(world, b)
    order = RK.order(world, fmt, ICC.plays(world, fmt))
    rank = order.index(b) + 1 if b in order else None
    pct = 1 - (rank - 1) / max(1, len(order) - 1) if rank else 0.0
    since = abs_day(world.date.season, world.date.week) - F["window_years"] * WPY * DPW
    B = world.ftp_config["boards"]
    wins = games = 0.0
    for row in RK.ledger(world):
        day, _, a, o, score, kind = row[0], row[1], row[2], row[3], row[4], row[9] if len(row) > 9 else "m"
        if day < since or kind not in ("m", "t") or b not in (a, o):
            continue
        opp = o if a == b else a
        if opp not in B or B[opp].get("associate"):
            continue
        s = score if a == b else 1 - score
        wins += s
        games += 1
    share = (wins + F["prior_share"] * F["prior_matches"]) / (games + F["prior_matches"])
    results = 0.5 * pct + 0.5 * min(1.0, share / 0.5)
    commercial = min(1.0, B.get(b, {}).get("commercial_power", 5) / 30)
    d = dom(world).get(b, {})
    fc_from = d.get("founded", {}).get("fc")
    seasons = 0 if fc_from is None else max(0, world.date.cricket_season - fc_from)
    from ..market.free_agency import clubs_of
    clubs = [c for c in clubs_of(world, b) if c in world.orgs]
    fac = sum(world.orgs[c]["facilities"] for c in clubs) / len(clubs) if clubs else 0.0
    readiness = 0.5 * min(1.0, seasons / F["fc_seasons"]) + 0.3 * fac / 100 + 0.2 * (world.orgs.get(b, {}).get("cash", 0) >= 0)
    return dict(format=fmt, rank=rank, of=len(order), wins=round(wins, 1), games=int(games), results=round(results, 3),
                commercial=round(commercial, 3), readiness=round(readiness, 3), fc_seasons=seasons)


def membership_utility(world, b: str, tid: str) -> float:
    if tid == b:
        return 1.0
    F = D(world)["full_member"]
    c = candidacy(world, b)
    u = F["results"] * (c["results"] - F["results_bar"]) + F["commercial"] * (c["commercial"] - F["commercial_bar"]) \
        + F["readiness"] * (c["readiness"] - 0.5)
    u += F["associate_bias"] if is_associate(world, tid) else F["full_member_bias"]
    B = world.ftp_config["boards"]
    if B.get(tid, {}).get("region") and B.get(tid, {}).get("region") == B.get(b, {}).get("region"):
        u += F["region"]
    return u


def promote(world, b: str) -> None:
    """Full membership: Test status, a full member's ICC votes and share of the ICC's distribution."""
    B = world.ftp_config["boards"][b]
    B["associate"] = False
    B["formats"] = ["test", "odi", "t20"]
    B["full_member"] = world.date.cricket_season
    world.org_config["governance"]["icc_votes"][b] = D(world)["full_member"]["votes"]
    shares = world.org_config["economy"]["icc_share"]
    shares[b] = max(shares.get(b, 0.0), D(world)["full_member"]["icc_share"])
    t = world.teams[b]
    for c in ("intl-test", "intl-odi", "intl-t20"):
        if c in world.competitions and b not in world.competitions[c].teams:
            world.competitions[c].teams.append(b)
        if c not in t.competitions:
            t.competitions.append(c)


# ── the AI ───────────────────────────────────────────────────────────────────
def ai_found(world) -> list[tuple[str, str]]:
    """AI associates start their next competition now and then, when they can afford it. -> [(board, format)]"""
    A, out = D(world)["ai"], []
    for b in sorted(t for t, x in world.teams.items() if x.kind == "national" and x.manager == "ai"):
        ks = can_found(world, b)
        if not ks:
            continue
        r = random.Random(f"{world.seed}|found|{b}|{world.date.cricket_season}")
        if r.random() >= A["found_chance"]:
            continue
        k = ks[0]
        c = found_cost(world, b, k, D(world)["new_game"]["default_clubs"])
        org = world.orgs[b]
        if org["cash"] < A["cash_cover"] * c["money"] or INF.balance(world, b) < c["influence"] + world.org_config["governance"]["ai"]["min_reserve"]:
            continue
        if start_found(world, b, k) is None:
            out.append((b, k))
    return out
