"""
Stadiums. Every ground the game plays at has its own pitch, learned from the ball-by-ball data (data/seed/venues.json,
pipeline/export_venues.py): its country's profile x how the ground plays against the rest of its country, shrunk, so
a ground with little data plays like its country, and a ground with none plays exactly like it. Every domestic club and
franchise has a home ground (data/venues/homes.json).

world.venues = {"grounds": {id: ground}, "home": {team: ground id}}. A ground:
  name, country, owner (the club, else the franchise, that has it as home; None = the national board's)
  home_of   teams whose home ground it is
  works     pitch changes paid for in the game: {pitch key: log offset} on top of the learned profile, every format
  size      gate multiplier (new stands)
  project   work under way: {kind, payer, weeks, left, cost_week, start}

Where a match is played (ground_for): a domestic or league match at the home side's ground; a tour or ICC match at
one of the host country's international grounds for that format, in a seeded order per series or event, weighted by
the internationals each has staged since 2018 (an ICC final at the busiest). Without a ground the match plays on the
country's profile, as before grounds existed.

Projects (data/org/stadium.json, world.org_config["stadium"]): started by the "stadium" decision, paid weekly and
phased in week by week by engine/systems/venues.py. A team can work on its home ground; a national board on any
ground in its country. One project at a time per ground.
"""
from __future__ import annotations

import json
import math
import random
import re
from functools import lru_cache
from pathlib import Path

from .match.data import NEUTRAL_PITCH, conditions

DATA = Path(__file__).resolve().parents[1] / "data"
SEED_FILE = DATA / "seed" / "venues.json"
HOMES_FILE = DATA / "venues" / "homes.json"
COUNTRY = {"United Arab Emirates": "UAE", "United States of America": "USA"}
RECENT = 2022            # a ground staging internationals since this year can host a home series
PITCH = tuple(NEUTRAL_PITCH)


@lru_cache(maxsize=1)
def seed() -> dict:
    return json.loads(SEED_FILE.read_text(encoding="utf-8"))["venues"] if SEED_FILE.exists() else {}


def country_name(c: str | None) -> str | None:
    return COUNTRY.get(c, c) if c else c


def _key(s: str) -> str:
    s = s.lower().replace("&", "and").replace("'", "").replace(".", "")
    return re.sub(r"^the ", "", re.sub(r"[^a-z0-9]+", " ", s).strip())


def _first(s: str) -> str:
    return _key(s.split(",")[0])


def find(name: str, country: str | None) -> str | None:
    """A ground in the data by id or name (the full name, or the part before its first comma), in that country
    first, else anywhere if the name is unique."""
    S = seed()
    if name in S:
        return name
    k, kf = _key(name), _first(name)
    for pool in ([v for v in S if S[v]["country"] == country], list(S)):
        for test in (lambda v: _key(S[v]["name"]) == k, lambda v: _first(S[v]["name"]) == kf):
            hits = [v for v in pool if test(v)]
            if len(hits) == 1:
                return hits[0]
    return None


def grounds(world) -> dict:
    return world.venues.get("grounds", {})


def home(world, tid: str) -> str | None:
    return world.venues.get("home", {}).get(tid)


def setup(world) -> None:
    """Grounds and home grounds for a new world or an older save (what a save has is kept)."""
    from .fixtures import league_country
    from .lifecycle.playing import club_id
    from .org import load_default_config
    from .org.common import league_of
    if world.org_config and "stadium" not in world.org_config:
        world.org_config["stadium"] = load_default_config()["stadium"]
    G = world.venues.setdefault("grounds", {})
    H = world.venues.setdefault("home", {})
    for vid, v in sorted(seed().items()):
        G.setdefault(vid, dict(name=v["name"], country=v["country"], owner=None, home_of=[], works={}, size=1.0, project=None))
    cfg = json.loads(HOMES_FILE.read_text(encoding="utf-8")) if HOMES_FILE.exists() else {}
    want = []
    for b, d in world.lifecycle_config.get("domestic", {}).items():
        if b in world.teams:
            for club in d["clubs"]:
                tid = club_id(b, club)
                if tid in world.teams:
                    want.append((tid, cfg.get("clubs", {}).get(b, {}).get(club) or f"{club} Cricket Ground", world.teams[b].name))
    for tid, t in sorted(world.teams.items()):
        if t.kind == "franchise":
            lg = league_of(world, tid)
            want.append((tid, cfg.get("franchises", {}).get(tid) or f"{t.name} Ground",
                         country_name(league_country(world, lg)) if lg else None))
    for tid, name, country in want:                     # clubs first: a club owns its ground, a franchise rents
        if tid in H:
            continue
        if isinstance(name, dict):                      # a new ground in another country than the team's
            name, country = name["name"], name.get("country", country)
        vid = find(name, country)
        if vid is None:
            vid = "x-" + re.sub(r"[^a-z0-9]+", "-", _key(name)).strip("-")
            G.setdefault(vid, dict(name=name, country=country, owner=None, home_of=[], works={}, size=1.0, project=None))
        g = G[vid]
        H[tid] = vid
        g["home_of"].append(tid)
        if g["owner"] is None:
            g["owner"] = tid


def board_of_country(world, country: str | None) -> str | None:
    return next((t.id for t in world.teams.values() if t.kind == "national" and country_name(t.name) == country), None)


def owner(world, vid: str) -> str | None:
    """The team that owns a ground (its club or franchise, else the country's national board)."""
    g = grounds(world).get(vid)
    return g and (g["owner"] or board_of_country(world, g["country"]))


# ── where matches are played ─────────────────────────────────────────────────
def international_grounds(world, country: str | None, fmt: str) -> list[tuple[str, int]]:
    """(ground, weight) for a home international in this format: grounds that staged one recently, by how many."""
    S, G = seed(), grounds(world)
    pool = [v for v in G if G[v]["country"] == country and v in S and S[v].get("last", 0) >= RECENT]
    for weight in (lambda v: S[v]["intl"].get(fmt, 0), lambda v: sum(S[v]["intl"].values()),
                   lambda v: sum(S[v]["matches"].values())):
        out = [(v, weight(v)) for v in sorted(pool) if weight(v) > 0]
        if out:
            return out
    return []


def _order(world, salt: str, cands: list[tuple[str, int]]) -> list[str]:
    """The grounds in a seeded order, each drawn in proportion to its weight (no repeats until all are used)."""
    rng = random.Random(f"{world.seed}|ground|{salt}")
    left, out = list(cands), []
    while left:
        x = rng.random() * sum(w for _, w in left)
        for i, (v, w) in enumerate(left):
            x -= w
            if x <= 0 or i == len(left) - 1:
                out.append(v)
                left.pop(i)
                break
    return out


def ground_for(world, f: dict) -> str | None:
    """The ground a fixture is played at (its stored one, else worked out from its source; None = no ground known)."""
    if f.get("venue"):
        return f["venue"]
    if not grounds(world):
        return None
    kind = f["source"]["kind"]
    if kind in ("domestic", "league"):
        return home(world, f["home"])
    fmt = world.rules[f["rules"]]["skill_format"]
    cands = international_grounds(world, country_name(f.get("country")), fmt)
    if not cands:
        return None
    if kind == "icc" and f["stage"] == "Final":
        return max(cands, key=lambda c: (c[1], c[0]))[0]
    m = re.search(r"(\d+)$", f["id"])
    order = _order(world, f"{f['source']['id']}|{fmt}", cands)
    return order[(int(m.group(1)) - 1 if m else 0) % len(order)]


def place(world, f: dict) -> None:
    """Fixes a fixture's ground (once its home side is known); a domestic or league match takes the ground's country."""
    if f.get("venue") or (f["source"]["kind"] in ("domestic", "league") and f["home"] not in world.teams):
        return
    vid = ground_for(world, f)
    if vid:
        f["venue"] = vid
        if f["source"]["kind"] in ("domestic", "league") and grounds(world)[vid]["country"]:
            f["country"] = grounds(world)[vid]["country"]


# ── pitch ────────────────────────────────────────────────────────────────────
def country_profile(family: str, country: str | None) -> dict:
    prof = conditions().get("profiles", {}).get(family, {}).get(country_name(country) or "", {})
    return {k: prof.get(k, v) for k, v in NEUTRAL_PITCH.items()}


def natural(vid: str | None, family: str, country: str | None) -> dict:
    """A ground's learned profile in a format family (its country's where the ground has no data in it)."""
    base = country_profile(family, country)
    s = seed().get(vid or "", {}).get("profiles", {}).get(family)
    return {k: s.get(k, base[k]) for k in PITCH} if s else base


def profile(world, vid: str | None, family: str, country: str | None = None) -> dict:
    """The pitch a ground has now: learned, plus the works paid for in the game."""
    g = grounds(world).get(vid or "")
    p = natural(vid, family, (g or {}).get("country") or country)
    if g and g["works"]:
        p = {k: v * math.exp(g["works"].get(k, 0.0)) for k, v in p.items()}
    return p


def size(world, vid: str | None) -> float:
    return grounds(world).get(vid or "", {}).get("size", 1.0)


# ── investment ───────────────────────────────────────────────────────────────
def can_invest(world, tid: str, vid: str) -> bool:
    g = grounds(world).get(vid)
    if g is None or tid not in world.teams:
        return False
    t = world.teams[tid]
    return tid in g["home_of"] or tid == g["owner"] or (t.kind == "national" and country_name(t.name) == g["country"])


def start_project(world, tid: str, vid: str, kind: str) -> str | None:
    """Starts a project; returns why not, or None."""
    P = world.org_config.get("stadium", {}).get("projects", {})
    if kind not in P:
        return f"unknown project {kind}"
    if not can_invest(world, tid, vid):
        return "not a ground this side can work on"
    g = grounds(world)[vid]
    if g.get("project"):
        return "a project is already under way there"
    p = P[kind]
    if kind == "capacity" and g["size"] >= world.org_config["stadium"]["max_size"] - 1e-9:
        return "the ground cannot grow any more"
    from .dates import abs_week
    g["project"] = dict(kind=kind, payer=tid, weeks=p["weeks"], left=p["weeks"], cost_week=round(p["cost"] / p["weeks"], 2),
                        start=abs_week(world.date.season, world.date.week))
    return None


def cancel_project(world, tid: str, vid: str) -> str | None:
    g = grounds(world).get(vid)
    if not g or not g.get("project") or g["project"]["payer"] != tid:
        return "no project of yours there"
    g["project"] = None
    return None


def project_week(world) -> list[tuple[str, str, str]]:
    """One week of every project: its instalment and its share of the change. -> [(payer, ground, kind)] finished."""
    from .org.economy import post
    C = world.org_config.get("stadium", {})
    cap, done = C.get("max_shift", 0.2), []
    for vid in sorted(grounds(world)):
        g = grounds(world)[vid]
        pr = g.get("project")
        if not pr:
            continue
        p = C["projects"][pr["kind"]]
        if pr["payer"] in world.orgs:
            post(world, pr["payer"], "stadium", -pr["cost_week"])
        step = 1.0 / pr["weeks"]
        for k, v in p.get("shift", {}).items():
            g["works"][k] = round(max(-cap, min(cap, g["works"].get(k, 0.0) + v * step)), 4)
        if "restore" in p:
            keep = (1 - p["restore"]) ** step
            g["works"] = {k: round(v * keep, 4) for k, v in g["works"].items() if abs(v * keep) >= 1e-4}
        if "size" in p:
            g["size"] = round(min(C["max_size"], g["size"] + p["size"] * step), 4)
        pr["left"] -= 1
        if pr["left"] <= 0:
            g["project"] = None
            done.append((pr["payer"], vid, pr["kind"]))
    return done
