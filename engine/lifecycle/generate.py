"""
New players.

A new player enters domestic cricket (a club of his board) at a debut age drawn from the
observed age at first first-class season (home players), plus a small share of late bloomers.

His skills are built so that they are both learned and jointly realistic:
  mean    the learned debut prior for his debut age, batting position and bowler type (the same
          prior the ingestion uses for a new player), plus the measured offset of real domestic
          debutants, split into base and format multipliers with the learned transfer weights
  spread  his deviation from that mean has the prior's learned spread, with the SHAPE of a real
          debutant's (templates from skill_by_year, standardised per skill: keeps defense / tempo /
          power ... and pace / spin skills correlated as they are in real players)
  region  + the board's region profile: bowler-type and batting-position mix and per-skill
          offsets learned from current players of that nationality (shrunk). Clubs can carry their
          own profile later ("regions" in world.lifecycle_config overrides the learned one).
  talent  hidden persistent development speed: a share of the learned yearly variance, part
          shared across his skills, part per skill.

The public estimate starts at the learned prior (scouts know his age and level, not his true
skill), exactly as the ingestion treats a debutant.
"""
from __future__ import annotations

import numpy as np

from ..model import Player
from . import current as CUR
from .model import pack_upper, unpack_upper


def draw_debut_age(L, cfg, rng) -> int:
    I = cfg["intake"]
    if rng.random() < I["late_bloomer_share"]:
        lo, hi = I["late_bloomer_ages"]
        return int(rng.integers(lo, hi + 1))
    ages = np.array(sorted(L.debut_ages))
    w = np.array([L.debut_ages[a] for a in ages], float) + 0.5
    return int(rng.choice(ages, p=w / w.sum()))


def region_profile(world, L, nationality: str, club: str | None = None) -> dict:
    over = world.lifecycle_config.get("regions", {})
    return over.get(f"club:{club}") or over.get(nationality) or L.regions.get(nationality) or \
        {"bowl_type": {"pace": 0.4, "spin": 0.3, "none": 0.3}, "position": {"0": .25, "1": .25, "2": .25, "3": .25}, "offsets": {}}


def names_in_use(world) -> set:
    """Every name in use, case-folded: all players (retired too), their register names behind a shown name, and the
    scouted prospects held aside. Built once per batch; make_name adds what it picks."""
    out = {p.name.casefold() for p in world.players.values()}
    out.update(v[0].casefold() for v in world.meta.get("names", {}).values())
    out.update(d["name"].casefold() for ps in world.meta.get("prospects", {}).values() for d in ps if d.get("name"))
    return out


def make_name(L, nationality: str, rng, taken: set) -> str:
    """A name no player has (taken: case-folded, from names_in_use); added to taken."""
    pool = L.names.get(nationality) or L.names.get("England")
    n = None
    for _ in range(50):
        n = f"{rng.choice(pool['first'])} {rng.choice(pool['last'])}"
        if n.casefold() not in taken:
            break
    else:
        k = 2
        while f"{n} {k}".casefold() in taken:
            k += 1
        n = f"{n} {k}"
    taken.add(n.casefold())
    return n


def new_player(world, L, cfg, pid: str, nationality: str, debut_season: int, debut_age: int, rng,
               club: str | None = None, taken_names: set | None = None, like_real: bool = False) -> Player:
    """like_real: copy the skill estimate of a real domestic-only player of his age and type (placeholders, intake)."""
    reg = region_profile(world, L, nationality, club)
    bt = reg["bowl_type"]
    btype = rng.choice(["pace", "spin", "none"], p=np.array([bt["pace"], bt["spin"], bt["none"]]) / sum(bt.values()))
    group = None if btype == "none" else str(btype)
    pool = [t for t in L.templates if t["type"] == group] or L.templates
    tpl = pool[int(rng.integers(len(pool)))]
    pos_p = reg["position"]
    pos = int(rng.choice(4, p=np.array([pos_p[str(i)] for i in range(4)]) / sum(pos_p.values())))
    if group is not None and rng.random() < 0.6:
        pos = tpl["pos"]                                   # bowlers keep their template's batting role
    g = rng.standard_normal()
    T = cfg["talent"]
    p = Player(id=pid, name=make_name(L, nationality, rng, taken_names if taken_names is not None else names_in_use(world)), birth_year=debut_season - debut_age,
               nationality=nationality, bat_hand="left" if rng.random() < 0.25 else "right",
               bowl_type=group, bowl_style=None)
    p.position = {0: "top", 1: "middle", 2: "lower", 3: None}[pos]
    p.generated = True
    p.debut_season = debut_season
    for a in L.attrs:
        if L.role(a) == "bowl" and group is None:
            continue
        m, C = L.domestic_prior(a, debut_age, p.position, group)
        ns = L.ns(a)
        sd = np.sqrt(np.diag(C)[:ns])
        if a in tpl["skills"] and (group, a) in L.tmean:
            zt = (np.array(tpl["skills"][a], float) - L.tmean[(group, a)]) / L.tsd[(group, a)]
        else:
            zt = rng.standard_normal(ns)
        off = reg.get("offsets", {}).get(a, {})
        fm = L.fmts(a)
        o = np.array([off.get(f, 0.0) for f in fm]) if fm else np.zeros(0)
        x = m[:ns].copy() + sd * zt
        if len(o):
            x[0] += o.mean()
            x[1:] += o - o.mean()
        q = L.A[a]["q"]
        u = np.sqrt(T["persistent_share"] * q / T["horizon"]) * (T["general_weight"] * g + np.sqrt(1 - T["general_weight"] ** 2) * rng.standard_normal())
        p.state[a] = dict(x=[round(float(v), 6) for v in x], form=0.0, u=round(float(u), 6),
                          peak=[round(float(v), 6) for v in x], M=[round(float(v), 6) for v in m],
                          C=[round(v, 8) for v in pack_upper(C)], last={})
    if like_real:
        src = real_domestic_like(world, p, rng)
        if src is not None:
            copy_state_from(L, cfg, p, src, rng)
    return p


def real_domestic_like(world, p: Player, rng):
    """
    A real domestic-only player (no national or franchise registration) of about the same age and bowling type,
    whose public estimate a new player copies: real players are only seen while they are good enough to keep
    playing, so the learned debut prior is too kind to an unselected newcomer; real domestic players are not.
    """
    pro = {r.player for r in world.registrations if r.kind in ("national", "franchise")}
    age = world.date.season - p.birth_year if p.birth_year else 24
    for width in (1, 2, 4, 99):
        cands = [q for q in world.players.values() if not q.generated and not q.retired and q.id not in pro
                 and q.state and q.birth_year and abs(world.date.season - q.birth_year - age) <= width
                 and q.bowl_type == p.bowl_type]
        if len(cands) >= 5:
            cands.sort(key=lambda q: q.id)
            return cands[int(rng.integers(len(cands)))]
    return None


def copy_state_from(L, cfg, p: Player, src: Player, rng) -> None:
    """Public estimate copied from src (a real player); true skill drawn from it; his own hidden talent."""
    T = cfg["talent"]
    g = rng.standard_normal()
    p.state = {}
    p.position = src.position or p.position
    for a, st in src.state.items():
        ns = L.ns(a)
        M = np.array(st["M"], float)
        M[-1] = 0.0                                    # no inherited form
        C = unpack_upper(st["C"], ns + 1)
        x = M[:ns] + np.linalg.cholesky(C[:ns, :ns] + 1e-10 * np.eye(ns)) @ rng.standard_normal(ns)
        q = L.A[a]["q"]
        u = np.sqrt(T["persistent_share"] * q / T["horizon"]) * (T["general_weight"] * g + np.sqrt(1 - T["general_weight"] ** 2) * rng.standard_normal())
        p.state[a] = dict(x=[round(float(v), 6) for v in x], form=0.0, u=round(float(u), 6),
                          peak=[round(float(v), 6) for v in x], M=[round(float(v), 6) for v in M],
                          C=[round(float(v), 8) for v in pack_upper(C)], last={})


def seed_player_state(world, L, cfg, p: Player, rng) -> None:
    """True state for a real player: drawn from his public posterior (truth is uncertain), plus talent."""
    T = cfg["talent"]
    g = rng.standard_normal()
    for a in L.attrs:
        row = L.states.get(a, {}).get(p.id)
        if row is None:
            if L.role(a) == "bowl" and p.bowl_type not in ("pace", "spin"):
                continue
            m, C = L.domestic_prior(a, 22, p.position, p.bowl_type)
            M, Cu, peak = list(m), pack_upper(C), list(m[:L.ns(a)])
        else:
            M, Cu, peak = row["M"], row["C"], row["peak"]
            extra = dict(since=row.get("since", 0.0), late=list(row.get("late", [])), n=dict(row.get("n", {})))
            if row.get("top") is not None:
                extra["top"] = dict(row["top"])
            if p.position is None:
                p.position = {0: "top", 1: "middle", 2: "lower"}.get(row["pix"])
        ns = L.ns(a)
        Cm = unpack_upper(Cu, ns + 1)
        Ls = np.linalg.cholesky(Cm[:ns, :ns] + 1e-10 * np.eye(ns))
        x = np.array(M[:ns]) + Ls @ rng.standard_normal(ns)
        q = L.A[a]["q"]
        u = np.sqrt(T["persistent_share"] * q / T["horizon"]) * (T["general_weight"] * g + np.sqrt(1 - T["general_weight"] ** 2) * rng.standard_normal())
        p.state[a] = dict(x=[round(float(v), 6) for v in x], form=round(float(M[-1]), 6), u=round(float(u), 6),
                          peak=[round(float(max(v, w)), 6) for v, w in zip(peak, x)],
                          M=[round(float(v), 6) for v in M], C=[round(float(v), 8) for v in Cu], last={})
        if row is not None:
            p.state[a].update(extra)
    CUR.seed_player(world, L, p)
