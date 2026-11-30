"""
Hand-entered player details and team reviews (data/manual/players.csv, data/manual/team_reviews/).

players.csv (player_id, name, birth_year, bat_hand, bowl_type, bowl_style, note) corrects what the data have wrong
about a player. Filled cells always win and are applied every time a world is made or loaded; empty cells keep the
data's value, `-` clears it. bowl_type is read from bowl_style when left empty. A player who becomes a bowler gets
bowling skills from the debut prior for his age, batting role and type (as a real player the ratings model has no
bowling state for), so a review's rows can then place them.

Team reviews (data/manual/team_reviews/README.md), every file but the `_blank` ones:
  - <team>_players.csv: the your_* columns become rating rows (engine/lifecycle/manual.py, mode prior, certainty from
    `confidence`), applied once each like data/manual/ratings.csv. your_bowl moves Attack and Control together by
    its gap to game_bowl (the headline is their mean); your_attack / your_control set them on their own.
  - <team>_prospects.csv: real players the data lack, made once (meta["review_prospects"]) with id `cricsheet_id`,
    `ci:<cricinfo_id>` or `rv:<nationality>-<name>`: details from the row, skills from the debut prior, then the
    row's numbers set (mode set: a record the model never saw), a club (the stand-in he `replaces`, the team if it is
    a club, else the emptiest club of his board), his national side if the team is one, where he bats,
    keeper. Formats he is not listed for count as given up at every level. The stand-in he replaces retires.
Problems (rows that could not be applied) in meta["review_problems"].
"""
from __future__ import annotations

import csv
import hashlib
import re
from pathlib import Path

import numpy as np

from ..model import Player, Registration
from .model import pack_upper, unpack_upper

FORMATS = ("t20", "odi", "test")
GROUPS = ("open", "three", "middle", "lower", "tail")
CLEAR = "-"
POSITION_INNINGS = 10.0


def read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return [{k.strip(): (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(fh)]


def style_type(style: str | None) -> str | None:
    """pace / spin / None from a Cricinfo bowling style."""
    s = (style or "").lower()
    if not s:
        return None
    if any(w in s for w in ("break", "orthodox", "googly", "chinaman", "wrist", "spin", "slow")):
        return "spin"
    if any(w in s for w in ("fast", "medium", "seam", "pace")):
        return "pace"
    return None


def _rng(world, pid: str):
    h = hashlib.sha256(f"{world.seed}|review|{pid}".encode()).digest()
    return np.random.default_rng(int.from_bytes(h[:8], "big"))


def _age(world, p) -> int:
    return world.date.cricket_season - p.birth_year if p.birth_year else 22


def prior_state(world, L, cfg, p, attrs) -> None:
    """Skills he has no state for, from the debut prior for his age, role and bowling type (as
    generate.seed_player_state gives a real player the model has no row for)."""
    T, rng = cfg["talent"], _rng(world, p.id)
    g = rng.standard_normal()
    for a in attrs:
        if a in p.state:
            continue
        m, C = L.domestic_prior(a, _age(world, p), p.position, p.bowl_type)
        ns = L.ns(a)
        Cu = pack_upper(C)
        Cm = unpack_upper(Cu, ns + 1)
        x = np.array(m[:ns]) + np.linalg.cholesky(Cm[:ns, :ns] + 1e-10 * np.eye(ns)) @ rng.standard_normal(ns)
        q = L.A[a]["q"]
        u = np.sqrt(T["persistent_share"] * q / T["horizon"]) * (T["general_weight"] * g + np.sqrt(1 - T["general_weight"] ** 2) * rng.standard_normal())
        p.state[a] = dict(x=[round(float(v), 6) for v in x], form=0.0, u=round(float(u), 6),
                          peak=[round(float(v), 6) for v in x], M=[round(float(v), 6) for v in m],
                          C=[round(float(v), 8) for v in Cu], last={})


def apply_details(world, L, path: Path) -> list[str]:
    """data/manual/players.csv onto the world, every time. -> problems."""
    problems, touched = [], []
    for r in read(path):
        pid = r.get("player_id", "")
        p = world.players.get(pid)
        if not pid or p is None:
            if pid or r.get("name"):
                problems.append(f"{pid or r.get('name')}: not in the world")
            continue
        val = {k: (None if r.get(k) == CLEAR else r.get(k)) for k in ("birth_year", "bat_hand", "bowl_type", "bowl_style")
               if r.get(k)}
        if "birth_year" in val:
            try:
                val["birth_year"] = int(val["birth_year"]) if val["birth_year"] else None
            except ValueError:
                problems.append(f"{pid} {p.name}: birth_year {r['birth_year']!r} is not a year")
                val.pop("birth_year")
        if val.get("bat_hand") is not None:
            val["bat_hand"] = val["bat_hand"].lower()
            if val["bat_hand"] not in ("right", "left"):
                problems.append(f"{pid} {p.name}: bat_hand must be right or left")
                val.pop("bat_hand")
        if "bowl_style" in val and "bowl_type" not in val:
            val["bowl_type"] = style_type(val["bowl_style"])
        if val.get("bowl_type") is not None:
            val["bowl_type"] = val["bowl_type"].lower()
            if val["bowl_type"] in ("none", ""):
                val["bowl_type"] = None
            elif val["bowl_type"] not in ("pace", "spin"):
                problems.append(f"{pid} {p.name}: bowl_type must be pace, spin or none")
                val.pop("bowl_type")
        changed = any(getattr(p, k) != v for k, v in val.items())
        for k, v in val.items():
            setattr(p, k, v)
        if p.state and not p.retired and p.bowl_type in ("pace", "spin") and world.lifecycle_config:
            missing = [a for a in L.attrs if L.role(a) == "bowl" and a not in p.state]
            if missing:
                prior_state(world, L, world.lifecycle_config, p, missing)
                changed = True
        if changed and p.state and not p.retired:
            touched.append(pid)
    if touched:
        from .season import refresh_skills
        refresh_skills(world, L, sorted(touched))
    return problems


# ── team reviews ────────────────────────────────────────────────────────────

def sheets(folder: Path, kind: str) -> list[tuple[str, dict]]:
    """(file name, row) for every <team>_<kind>.csv but the blank ones."""
    out = []
    for f in sorted(folder.glob(f"*_{kind}.csv")):
        if not f.name.startswith("_"):
            out += [(f.name, r) for r in read(f)]
    return out


def _num(x: str) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _clip(x: float) -> str:
    return str(int(round(min(max(x, 1), 99))))


def player_rating_rows(rows: list[tuple[str, dict]]) -> list[dict]:
    """The players sheets' your_* columns as rating rows (manual.apply's columns)."""
    out = []
    for src, r in rows:
        pid, f = r.get("player_id", ""), r.get("format", "").lower()
        if not pid or f not in FORMATS:
            continue
        base = dict(player_id=pid, name=r.get("name", ""), format=f, certainty=(r.get("confidence") or "medium").lower(),
                    mode="prior", source=src)

        def add(skill, cur, pot):
            if cur or pot:
                out.append(dict(base, skill=skill, new_current=cur or "", new_potential=pot or ""))

        add("ability", r.get("your_bat"), r.get("your_bat_prime"))
        gb, yb, yp = _num(r.get("game_bowl")), _num(r.get("your_bowl")), _num(r.get("your_bowl_prime"))
        for a in ("attack", "control"):
            ga, own = _num(r.get(f"game_{a}")), r.get(f"your_{a}")
            cur = own or (_clip(yb + (ga - gb)) if yb is not None and ga is not None and gb is not None else
                          (_clip(yb) if yb is not None else ""))
            pot = (_clip(yp + (ga - gb)) if yp is not None and ga is not None and gb is not None else
                   _clip(yp) if yp is not None else "")
            add(a, cur, pot)
        for a in ("defense", "tempo", "power", "rotation", "vs_pace", "vs_spin", "new_ball"):
            add(a, r.get(f"your_{a}"), "")
    return out


def slug(x: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", x.lower()).strip("-")


def prospect_id(r: dict) -> str:
    if r.get("cricsheet_id"):
        return r["cricsheet_id"]
    if r.get("cricinfo_id"):
        return f"ci:{r['cricinfo_id']}"
    return f"rv:{slug(r.get('nationality', ''))}-{slug(r['name'])}"


def _slots(text: str) -> list[int]:
    """'1-2' / '3' / '4-5' / '6-7' / '8+' / '1 2' -> batting slots."""
    t = (text or "").replace("+", "-11").replace(",", " ")
    out = []
    for part in t.split():
        a, _, b = part.partition("-")
        if a.isdigit():
            lo, hi = int(a), int(b) if b.isdigit() else int(a)
            out += [s for s in range(lo, hi + 1) if 1 <= s <= 11]
    return out


def _position(slots: list[int], role: str) -> str | None:
    if slots:
        s = sum(slots) / len(slots)
        return "top" if s <= 3.5 else "middle" if s <= 5.5 else "lower" if s <= 7.5 else None
    return {"batter": "top", "keeper": "middle", "allrounder": "lower"}.get(role)


def _board_of(world, tid: str) -> str | None:
    from ..market.free_agency import clubs_of, domestic_boards
    return next((b for b in domestic_boards(world) if tid in clubs_of(world, b)), None)


def _national_of(world, nationality: str) -> str | None:
    return next((t.id for t in world.teams.values() if t.kind == "national" and t.name == nationality), None)


def _emptiest_club(world, b: str) -> str | None:
    from ..market.free_agency import club_regs, clubs_of
    regs = club_regs(world)
    clubs = clubs_of(world, b)
    return min(clubs, key=lambda t: (len(regs.get(t, [])), t)) if clubs else None


def make_prospect(world, L, r: dict, pid: str) -> tuple[Player | None, str | None]:
    """A new real player from a prospects row (registered, skills from the prior). -> (player, problem)."""
    cfg = world.lifecycle_config
    team = world.teams.get(r.get("team", ""))
    if team is None:
        return None, f"team {r.get('team')!r} is not in the world"
    if team.kind not in ("national", "domestic"):
        return None, "team must be a national side or a domestic club (franchises sign players in the game)"
    try:
        birth = int(r.get("birth_year", ""))
    except ValueError:
        return None, "birth_year missing"
    nat = r.get("nationality") or (team.name if team.kind == "national" else
                                   (world.teams[_board_of(world, team.id)].name if _board_of(world, team.id) else ""))
    if not nat:
        return None, "nationality missing"
    style = r.get("bowl_style") or None
    btype = (r.get("bowl_type") or "").lower() or style_type(style)
    btype = btype if btype in ("pace", "spin") else None
    role = (r.get("role") or "").lower()
    if role in ("pacer", "spinner") and btype is None:
        btype = "pace" if role == "pacer" else "spin"
    hand = (r.get("bat_hand") or "right").lower()
    slots = _slots(r.get("bat_position", ""))
    season = world.date.cricket_season
    p = Player(id=pid, name=r["name"], birth_year=birth, nationality=nat,
               bat_hand=hand if hand in ("right", "left") else "right", bowl_type=btype, bowl_style=style)
    p.position = _position(slots, role)
    p.debut_season = season
    p.keeper = (r.get("keeper") or "").lower() in ("yes", "y", "1", "true") or role == "keeper"
    N = world.ftp_config.get("noc", {})
    p.board_relation = int(N.get("relation_initial_mean", 30))
    fmts = [f for f in (r.get("formats") or "").lower().split() if f in FORMATS] or list(FORMATS)
    for f in FORMATS:
        if f not in fmts:
            p.retired_formats[f] = season
    if slots:
        from ..selection import SLOT_GROUP
        share = {}
        for s in slots:
            g = GROUPS[SLOT_GROUP[s - 1]]
            share[g] = share.get(g, 0.0) + POSITION_INNINGS / len(slots)
        p.position_exp = {f: dict(share) for f in fmts}
    tier = {"pacer": "front", "spinner": "front", "allrounder": "secondary"}.get(role, "part" if btype else "none")
    p.bowl_tier = {f: tier for f in fmts}
    prior_state(world, L, cfg, p, [a for a in L.attrs if L.role(a) != "bowl" or btype])
    from . import current as CUR
    CUR.seed_player(world, L, p)
    # where he plays
    club = None
    rep = world.players.get(r.get("replaces", ""))
    if r.get("replaces") and (rep is None or not rep.placeholder):
        return None, f"replaces {r['replaces']!r}: not a stand-in in the world"
    if rep is not None:
        club = next((x.team for x in world.registrations if x.player == rep.id and x.kind == "domestic"), None)
    if club is None and team.kind == "domestic":
        club = team.id
    if club is None:
        nb = _national_of(world, nat)
        club = _emptiest_club(world, nb) if nb else None
    world.players[pid] = p
    if rep is not None:
        rep.retired, rep.retired_season, rep.state, rep.training = True, season, {}, None
        world.registrations = [x for x in world.registrations if x.player != rep.id]
        for sq in world.squads.values():
            for f, ids in sq.items():
                if isinstance(ids, list) and rep.id in ids:
                    sq[f] = [x for x in ids if x != rep.id]
    if club is not None:
        b = _board_of(world, club)
        world.register(Registration(pid, club, f"dom-{b}", "domestic", season))
        p.relations.setdefault(club, 20)
    if team.kind == "national":
        world.register(Registration(pid, team.id, None, "national", season))
    return p, None


def prospect_rating_rows(r: dict, pid: str) -> list[dict]:
    """A prospects row's numbers as rating rows (mode set)."""
    out = []
    base = dict(player_id=pid, name=r["name"], certainty=(r.get("confidence") or "low").lower(), mode="set")
    for f in FORMATS:
        bat, batp = r.get(f"{f}_bat", ""), r.get(f"{f}_bat_prime", "")
        if bat or batp:
            out.append(dict(base, format=f, skill="ability", new_current=bat, new_potential=batp))
        bowl, bowlp = r.get(f"{f}_bowl", ""), r.get(f"{f}_bowl_prime", "")
        if bowl or bowlp:
            for a in ("attack", "control"):
                out.append(dict(base, format=f, skill=a, new_current=bowl, new_potential=bowlp))
    return out


def apply_prospects(world, L, folder: Path) -> tuple[list[dict], list[str]]:
    """Makes the prospects not made yet; keeps keepers and names on the ones made. -> (their rating rows, problems)."""
    made = world.meta.setdefault("review_prospects", {})
    rows, problems, new = [], [], []
    for src, r in sheets(folder, "prospects"):
        if not r.get("name"):
            continue
        pid = prospect_id(r)
        label = f"{src}: {r['name']}"
        p = world.players.get(pid)
        if pid not in made:
            if p is not None:
                problems.append(f"{label}: already in the game as {pid} {p.name} (use the players sheet)")
                continue
            if not world.lifecycle_config:
                continue
            p, why = make_prospect(world, L, r, pid)
            if p is None:
                problems.append(f"{label}: {why}")
                continue
            made[pid] = src
            new.append(pid)
        elif p is not None and not p.retired:
            p.keeper = (r.get("keeper") or "").lower() in ("yes", "y", "1", "true") or (r.get("role") or "").lower() == "keeper"
        rows += prospect_rating_rows(r, pid)
    if new:
        from .season import refresh_skills
        refresh_skills(world, L, new)
        if world.orgs:
            from ..market import contracts as CT
            for x in world.registrations:
                if x.player in new and x.terms is None and x.kind == "domestic":
                    CT.rookie_terms(world, x)
    return rows, problems
