"""
Hand-set ratings (data/manual/ratings.csv, the CSV block of a rating review, docs/RATING_REVIEW_PROMPT.md).

Each row sets one player's skill in one format, once (a world records the rows it has taken, so a save takes a new or
changed row the next time it loads and never repeats one):
  - new_current: his ability, exactly that rating now. His form is kept (his recent matches read the same against it),
    and so are his prime mark and his decline anchor, moved with it. certainty (high / medium / low) is what the number
    is worth in typical matches of the format (settings "manual" matches): his career mark's uncertainty is set to a
    mark resting on that many, so a low one gives way quickly to how he plays and a high one slowly.
  - new_potential: his shown potential, exactly that rating now: the gap to the game's own forecast (his prime, read
    from his ability) becomes his upside (state "up", as the shock's), above or below it. potential_certainty is the
    share his hidden chance of reaching it is drawn around (current.reach_chance); each season end he steps toward
    it with that chance or it fades (season.reach). Without new_potential it sets the chance on the upside he has.
mode "prior" (rather than the default "set") makes new_current one more source of evidence instead: worth `certainty`
matches, it joins what his mark already rests on, so it moves him by the share of the two uncertainties (shift): a
long record hardly moves, a thin one most of the way. Its weight stays in the mark, so his game results move him
from there as they would. Empty cells keep the game's number. Rows without a player id (missing players), for players not in the world or
retired, and for skills the review does not set are skipped and reported.
"""
from __future__ import annotations

import csv
import math
from pathlib import Path

import numpy as np

from . import current as CUR
from .model import pack_batch, unpack_batch

SUBSETS = ("vs_pace", "vs_spin", "new_ball")         # new_current only: their potential is his batting prime
SKILLS = ("ability", "defense", "tempo", "power", "rotation", "attack", "control") + SUBSETS
BAT = ("ability", "defense", "tempo", "power", "rotation") + SUBSETS
DEFAULT = {"certainty": {"high": 40, "medium": 15, "low": 5},
           "reach": {"high": 0.8, "medium": 0.5, "low": 0.2},
           "units": {"t20": [15.0, 24.0], "odi": [30.0, 48.0], "test": [1.7, 1.7]},
           "k_start": {"t20": 5.0, "odi": 5.0, "test": 3.0}}
KEYS = ("player_id", "format", "skill", "new_current", "new_potential", "certainty", "potential_certainty", "mode")


def load(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return [{k: (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(fh)]


def row_key(r: dict) -> str:
    return "|".join(r.get(k, "").lower() for k in KEYS)


def settings(world) -> dict:
    s = (world.lifecycle_config or {}).get("manual") or {}
    return {k: {**v, **(s.get(k) or {})} for k, v in DEFAULT.items()}


def _value(L, a: str, f: str, rating: float) -> float:
    """The value shown as `rating` (1-99, the pool percentile)."""
    return float(L.value_of_z(a, f, CUR._NORMAL.inv_cdf(min(max(rating, 0.5), 99.5) / 100.0)))


def _rating(text: str) -> float | None:
    try:
        x = float(text)
    except ValueError:
        return None
    return x if 1 <= x <= 99 else None


def _set_variance(L, s: dict, a: str, j: int, target: float) -> None:
    """His career mark in format j (base + multiplier j) given variance `target`, by scaling the multiplier's row and
    column of the covariance by c (kept positive semi-definite): C00 + 2c C0j + c^2 Cjj = target, else the nearest."""
    d, jj = len(s["M"]), 1 + j
    for key in ("C", "C0"):
        if key not in s:
            continue
        m = unpack_batch(np.array([s[key]], float), d)[0]
        c00, c0j, cjj = m[0, 0], m[0, jj], m[jj, jj]
        if cjj <= 1e-12:
            continue
        disc = c0j * c0j - cjj * (c00 - target)
        c = (-c0j + math.sqrt(disc)) / cjj if disc >= 0 else -c0j / cjj
        c = max(c, 1e-3)
        m[jj, :] *= c
        m[:, jj] *= c
        s[key] = pack_batch(m[None])[0].tolist()


def _keep_form(p, f: str, a: str, delta: float) -> None:
    """His form pool's measure moved with his ability, so his recent matches say the same of him against it."""
    cs = (p.current or {}).get(f)
    v = (cs or {}).get("a", {}).get(a) if cs else None
    if v and v[1] > 1e-12:
        v[0] = round(v[0] * math.exp(delta * (CUR.bowl_gain(f) if a in CUR.GAINED else 1.0)), 6)


def mark_var(s: dict, j: int) -> float | None:
    """The variance of his career mark in format j (base + multiplier j), from the stored covariance."""
    if "C" not in s:
        return None
    m = unpack_batch(np.array([s["C"]], float), len(s["M"]))[0]
    return float(m[0, 0] + 2 * m[0, 1 + j] + m[1 + j, 1 + j])


def evidence(S: dict, p, a: str, f: str) -> float:
    """What his mark rests on, in typical matches: the start's worth (progression.anchor_now's k, settings "manual"
    k_start) plus his evidence (Player.current[fmt]["n"]: the data's and his game matches)."""
    n = (((p.current or {}).get(f) or {}).get("n") or {}).get(a, 0.0) or 0.0
    return float(S["k_start"].get(f, 5.0)) + float(n)


def shift(L, S: dict, s: dict, p, a: str, f: str, j: int, rating: float, cert: str, mode: str,
          now: float) -> tuple[float, float, float]:
    """(the move of his mark, its new variance, the view's weight) for a review's number. "set": the mark becomes the
    number, resting on `certainty` matches (and the pool's prior). "prior": the number joins the start his mark was
    anchored on as one more source worth m = `certainty` matches, as progression.anchor_now weighs a start: weight
    m / (m + E), E what the mark rests on (evidence()), so a long record hardly moves and a thin one goes most of the
    way. The mark's variance shrinks by the same share."""
    km = float(S["certainty"].get(cert or "medium", S["certainty"]["medium"]))
    target = _value(L, a, f, rating)
    V = mark_var(s, j) if mode == "prior" else None
    if V is None or V <= 0:
        units = km * S["units"][f][0 if a in BAT else 1]
        ev = L.A[a]["kappa"] * float(L.obs_var(a, f, units))
        return target - now, 1.0 / (1.0 / L.prior_var(a, f) + 1.0 / ev), 1.0
    E = evidence(S, p, a, f)
    wv = km / (km + E)
    return (target - now) * wv, V * E / (E + km), wv


def apply(world, L, rows: list[dict]) -> list[str]:
    """Applies the rows the world has not taken yet (world.meta["manual_ratings"]); returns what was skipped."""
    C = CUR.cfg(L)
    if not C:
        return []
    S = settings(world)
    done = world.meta.setdefault("manual_ratings", [])
    seen, problems, touched = set(done), [], set()
    t = CUR.game_time(world.date)
    for r in rows:
        k = row_key(r)
        if k in seen:
            continue
        pid, f, a = r.get("player_id", ""), r.get("format", "").lower(), r.get("skill", "").lower()
        p = world.players.get(pid)
        label = f"{pid or r.get('name', '?')} {f} {a}"
        if not pid or p is None or p.retired or p.placeholder:
            problems.append(f"{label}: no such real player in the world" if not pid or p is None else
                            f"{label}: retired or a stand-in")
            continue
        s = p.state.get(a)
        if a not in SKILLS or f not in CUR.MAIN or not s or f not in L.fmts(a):
            problems.append(f"{label}: not a skill the review sets for this player and format")
            continue
        cur, pot = _rating(r.get("new_current", "")), _rating(r.get("new_potential", ""))
        if pot is not None and a in SUBSETS:
            problems.append(f"{label}: a subset's potential follows his batting prime (new_potential ignored)")
            pot = None
        cert, pcert = r.get("certainty", "").lower(), r.get("potential_certainty", "").lower()
        j = L.fmts(a).index(f)
        if cur is not None:
            delta, var, _ = shift(L, S, s, p, a, f, j, cur, cert, (r.get("mode") or "set").lower(),
                                  CUR.ability(L, p, a, f))
            for key in ("M", "M0"):
                if key in s:
                    s[key][1 + j] = round(s[key][1 + j] + delta, 6)
            _keep_form(p, f, a, delta)
            if (p.decline.get(f) or {}).get(a):
                p.decline[f][a][1] = round(p.decline[f][a][1] + delta, 4)
            if (p.prime.get(f) or {}).get(a):
                p.prime[f][a][0] = round(p.prime[f][a][0] + delta, 4)
            _set_variance(L, s, a, j, var)
        if pot is not None:
            nums = CUR.numbers(C, L, p, t)
            base = nums[f][a][2] - CUR.upside(p, f, a)
            u = round(_value(L, a, f, pot) - base, 5)
            q = S["reach"].get(pcert or "medium", S["reach"]["medium"])
            for key, v in (("up", u), ("up0", u), ("upq", q), ("upq0", q)):
                s.setdefault(key, {})[f] = v
        elif pcert in S["reach"] and f in (s.get("up") or {}):
            for key in ("upq", "upq0"):
                s.setdefault(key, {})[f] = S["reach"][pcert]
        done.append(k)
        seen.add(k)
        touched.add(pid)
    if touched:
        CUR.refresh(world, L, sorted(touched))
    return problems
