"""
The learned progression model, as exported by pipeline/export_lifecycle.py (static data, loaded
once and cached like the default rules). Everything vectorised over players with numpy.

  drift_all(attr, age, x, peak, tix, pix, since)
                                              learned E[yearly change] of every component (base, format
                                              multipliers), from per-format grids over age x level (the format
                                              value) x gap below past peak x seasons since that peak,
                                              interpolated; the base moves with the reference format, each
                                              multiplier by the difference
  Q_age(attr, age)                            Q with the skill part scaled by the learned late-career
                                              volatility exp(γ·max(age − from, 0))
  offset(attr, fmt, late, n)                  inexperience in a format taken up after his career began:
                                              −Δ·exp(−n / n0) (n = his volume in it); the state is his adapted
                                              level (potential), current = state + offset
  prior(attr, feats)                          learned debut prior (debut age, batting position, bowler type),
                                              plus the measured offset of real domestic debutants
  Q(attr), Fd(attr)                           yearly state noise and transition (form AR(1))
  obs_var(attr, fmt, n)                       observation variance for a season of n units
  z(attr, fmt, values)                        z value: (value - mu) / sd of the format's international /
                                              top-franchise pool (the internal scale)
  rating(attr, fmt, values)                   UI number 1-99 = pool percentile of z (normal CDF)
  position_cost(fmt, share)                   learned log effect on tempo / defense of batting in a slot with
                                              this share of his innings
  is_dep(attr), sub_ref(attr, fmt, nation)    vs pace / vs spin / new ball are his ability in the format x a factor
                                              (sub_ref: its log, by his country for vs pace and vs spin) + his own
                                              departure, and their state is the departure (progression.subset_fit)
"""
from __future__ import annotations

import gzip
import json
import math
from functools import lru_cache
from pathlib import Path

import numpy as np

SQRT2 = math.sqrt(2)

DEFAULT = Path(__file__).resolve().parents[2] / "data" / "seed" / "lifecycle_seed.json.gz"
FORMATS = ("t20", "odi", "test")
MAX_DRIFT_Z = 0.15
SUBSET_ATTRS = ("vs_pace", "vs_spin", "new_ball")


def unpack_upper(u, n):
    C = np.zeros((n, n))
    k = 0
    for i in range(n):
        for j in range(i, n):
            C[i, j] = C[j, i] = u[k]
            k += 1
    return C


def pack_upper(C):
    n = C.shape[0]
    return [float(C[i, j]) for i in range(n) for j in range(i, n)]


@lru_cache(maxsize=16)
def _triu(n: int):
    iu, ju = np.triu_indices(n)
    iu.flags.writeable = ju.flags.writeable = False
    return iu, ju


def unpack_batch(U, n):
    """(P, n(n+1)/2) upper triangles -> (P, n, n)."""
    iu, ju = _triu(n)
    C = np.zeros((U.shape[0], n, n))
    C[:, iu, ju] = U
    C[:, ju, iu] = U
    return C


def pack_batch(C):
    iu, ju = _triu(C.shape[1])
    return C[:, iu, ju]


class Learned:
    def __init__(self, raw: dict):
        self.raw = raw
        self.A = raw["attributes"]
        self.attrs = list(self.A)
        self.peak_decay = raw["source"]["peak_decay"]
        self.peak_min_share = raw["source"]["peak_min_share"]
        self._grid = {}
        for a, g in raw["aging"].items():
            fm = {}
            for f, c in g["formats"].items():
                arr = np.array(c["grid"], float)               # type x pos x age x level x gap x since
                if arr.ndim == 5:
                    arr = arr[..., None]
                fm[f] = (np.array(c["levels"]), np.array(c["gaps"]), arr)
            self._grid[a] = (g["types"], g["positions"], np.array(g["ages"], float), fm, g["reference"],
                             np.array(g.get("sinces", [0]), float))
        self.zs = {k: tuple(v) for k, v in raw["z_scale"].items()}        # "attr|fmt" -> (mu, sd)
        self.per_sd = raw["source"].get("display_per_sd", 15)
        self.pos_cost = raw.get("position_cost", {})
        self.states = raw["states"]
        self.templates = raw["templates"]
        self.regions = raw["regions"]
        self.names = raw["names"]
        self.clubs = raw["clubs"]
        self.debut_ages = {int(k): v for k, v in raw["debut_ages"].items()}
        self.subset = raw["subset_share"]
        self.noise = raw["obs_noise"]
        self.sub = (raw.get("current") or {}).get("subset") or {}      # {fmt: {attr: alpha, k, sd, country}}
        self._dep = {a for row in self.sub.values() for a in row if a in SUBSET_ATTRS}
        self._prior_cache = {}
        self._musd_cache = {}
        self._template_means()

    # ── structure ───────────────────────────────────────────────────────────
    def fmts(self, a):
        return self.A[a]["fmts"]

    def ns(self, a):
        return 1 + len(self.fmts(a))

    def role(self, a):
        return self.A[a]["role"]

    def is_dep(self, a) -> bool:
        """Is the attribute's state his departure from his ability x the factor (vs pace / vs spin / new ball)?"""
        return a in self._dep

    def sub_ref(self, a, f, nation=None) -> float:
        """The log factor on his ability in f for a subset: the format's, plus his country's."""
        p = (self.sub.get(f) or {}).get(a)
        return 0.0 if not p else p["alpha"] + (p.get("country") or {}).get(nation, 0.0)

    def _g(self, a):
        h = self.A[a]
        return np.array([1.0] + [-(1.0 - h["transfer"][f]) for f in h["fmts"]])

    def Fd(self, a):
        return np.array([1.0] * self.ns(a) + [self.A[a]["form_a"]])

    def _hub(self, a):
        """Scale on each format multiplier's spread and yearly change: ODI sits between Test and T20."""
        h = self.A[a]
        return np.array([h.get("hub", {}).get(f, 1.0) for f in h["fmts"]])

    def Q(self, a):
        h, F = self.A[a], len(self.fmts(a))
        Q = np.diag([h["q"]] + list(h["rho"] * h["q"] * self._hub(a)) + [h["form_s"]])
        g = self._g(a)
        Q[:1 + F, :1 + F] += h["q"] * (np.outer(g, g) - np.diag(np.r_[1.0, np.zeros(F)]))
        return Q

    def Q_age(self, a, age):
        """(P, d, d) yearly noise going into the season after `age`: the skill part x exp(γ·max(age − from, 0))."""
        h, Q = self.A[a], self.Q(a)
        age = np.asarray(age, float)
        sc = np.exp(h.get("q_gamma", 0.0) * np.maximum(age - h.get("q_age_from", 30), 0.0))
        p = self.raw.get("age_permanence")
        if p:          # as the ratings model: more of a change sticks for the young and the old (U-shaped, capped)
            young = np.clip((p["young_end"] - age) / (p["young_end"] - p["young_full"]), 0.0, 1.0)
            old = np.clip((age - p["old_start"]) / (p["old_full"] - p["old_start"]), 0.0, 1.0)
            sc = sc * (1.0 + (p["young_max"] - 1.0) * young + (p["old_max"] - 1.0) * old)
        Qs = Q.copy()
        Qs[-1, :] = 0.0
        Qs[:, -1] = 0.0
        return Q[None] + (sc - 1.0)[:, None, None] * Qs[None]

    def offset(self, a, f, late: bool, n: float, speed: float = 1.0) -> float:
        """
        Inexperience in format f: −Δ·exp(−n·speed / n0) if he is new to f, else 0. n0 is in the same units as
        n (balls; Test units balls / 60 or / 100). speed > 1 for a player who is good in his other formats
        (learning_speed): quality players pick a new format up faster.
        """
        ad = self.A[a].get("adapt", {}).get(f)
        if not late or not ad:
            return 0.0
        return -ad[0] * math.exp(-max(n, 0.0) * speed / ad[1])

    def prior(self, a, feats: dict):
        """Learned debut prior. feats: debut_age (years), position (top / middle / lower / None), bowl_type."""
        key = (a, tuple(sorted((k, str(v)) for k, v in feats.items())))
        if key not in self._prior_cache:
            self._prior_cache[key] = self._prior(a, feats)
        m, C = self._prior_cache[key]
        return m.copy(), C.copy()

    def _prior(self, a, feats: dict):
        h, F = self.A[a], len(self.fmts(a))
        p = h["prior"]
        da = float(np.clip((feats.get("debut_age", 22) - 22) / 5, -1.4, 2.6))
        pos, bt = feats.get("position"), feats.get("bowl_type")
        dev = (p["debut_age"] * da + p["debut_age_sq"] * da * da + p["pos_top"] * (pos == "top")
               + p["pos_middle"] * (pos == "middle") + p["pos_lower"] * (pos == "lower")
               + p["pace_bowler"] * (bt == "pace") + p["spin_bowler"] * (bt == "spin")
               + p.get("top_level_debut", 0.0) * feats.get("top_level_debut", 0.0))
        off = h.get("debut_offset", {})
        m = np.array([p["intercept"] + dev + off.get("base", 0.0)] +
                     [h["alpha"][f] - (1 - h["transfer"][f]) * dev + off.get(f, 0.0) for f in h["fmts"]] + [0.0])
        hb = self._hub(a)
        C = np.diag([h["tau2"]] + [h["s2m"] / h["omega"][f] * hb[i] for i, f in enumerate(h["fmts"])]
                    + [h["form_s"] / (1 - h["form_a"] ** 2)])
        g = self._g(a)
        C[:1 + F, :1 + F] += h["tau2"] * (np.outer(g, g) - np.diag(np.r_[1.0, np.zeros(F)]))
        if self.is_dep(a):             # a departure: none on average, its fitted spread
            sd2 = np.mean([(self.sub.get(f) or {}).get(a, {}).get("sd", 0.0) ** 2 for f in h["fmts"]])
            m[:1 + F] = 0.0
            C[:1 + F, :1 + F] *= sd2 / max(C[0, 0], 1e-12)
        return m, C

    def domestic_prior(self, a, debut_age: float, position=None, bowl_type=None):
        """Prior for a new domestic debutant (the learned debut prior with the domestic-debutant offset)."""
        return self.prior(a, dict(debut_age=debut_age, position=position, bowl_type=bowl_type))

    def prior_var(self, a, f):
        h = self.A[a]
        return h["tau2"] + (h["s2m"] / h["omega"][f] if f in h["fmts"] else 0.0)

    # ── learned aging ───────────────────────────────────────────────────────
    def format_drift(self, a, f, age, level, gap, tix, pix, since=None):
        """Expected yearly change of the format value (base + multiplier f)."""
        types, poss, ages, fm, _, sinces = self._grid[a]
        if f not in fm:
            return np.zeros(len(age))
        lv, gp, arr = fm[f]
        tmap = np.array([types.index(t) if t in types else len(types) - 1 for t in range(3)])
        pmap = np.array([poss.index(p) if p in poss else len(poss) - 1 for p in range(4)])
        ti, pi = tmap[np.asarray(tix, int)], pmap[np.asarray(pix, int)]
        out = np.zeros(len(age))
        x0, w0 = _locate(ages, np.asarray(age, float))
        x1, w1 = _locate(lv, np.asarray(level, float), extrapolate=True)   # keep the learned reversion beyond the data
        x2, w2 = _locate(gp, np.asarray(gap, float))
        x3, w3 = _locate(sinces, np.zeros(len(age)) if since is None else np.asarray(since, float))
        n0, n1, n2, n3 = arr.shape[2:]
        for d0 in (0, 1):
            for d1 in (0, 1):
                for d2 in (0, 1):
                    for d3 in (0, 1):
                        w = ((w0 if d0 else 1 - w0) * (w1 if d1 else 1 - w1) * (w2 if d2 else 1 - w2)
                             * (w3 if d3 else 1 - w3))
                        out += w * arr[ti, pi, np.minimum(x0 + d0, n0 - 1), np.minimum(x1 + d1, n1 - 1),
                                       np.minimum(x2 + d2, n2 - 1), np.minimum(x3 + d3, n3 - 1)]
        # the learned curves are noisy at the extremes: at most MAX_DRIFT_Z pool SDs of change a season
        sd = self.zs.get(f"{a}|{f}", (0.0, 1.0))[1]
        return np.clip(out, -MAX_DRIFT_Z * sd, MAX_DRIFT_Z * sd)

    def drift_all(self, a, age, x, peak, tix, pix, since=None):
        """(P, ns) expected change of [base, multipliers]: base = reference format's, multiplier = difference."""
        x = np.asarray(x, float)
        pk = np.where(np.isfinite(peak), peak, x)
        fm, ref = self.fmts(a), self._grid[a][4]
        out = np.zeros_like(x)
        by = {}
        for j, f in enumerate(fm, start=1):
            val = x[:, 0] + x[:, j]
            gap = np.maximum(pk[:, 0] + pk[:, j] - val, 0.0)
            by[f] = self.format_drift(a, f, age, val, gap, tix, pix, since)
        base = by.get(ref, np.zeros(len(x)))
        out[:, 0] = base
        for j, f in enumerate(fm, start=1):
            out[:, j] = by[f] - base
        return out

    def lean(self, a, age, top):
        """
        (P, ns) the design age lean on [base, multipliers] for next season (ratings model settings.AGE_LEAN):
        per season, a share of each format's skill spread, up for the young and down for the old, shielded
        (x (1 - shield x top)) per format by his share of top-level cricket in it last season ((P, F), 0..1):
        a player still playing at the top level is judged on his own results, one who has dropped out is not.
        """
        L_ = self.raw.get("age_lean")
        fm = self.fmts(a)
        out = np.zeros((len(age), 1 + len(fm)))
        sd = self.A[a].get("lean_sd")
        if not L_ or not sd:
            return out
        age = np.asarray(age, float)
        ln = np.zeros(len(age))
        done = np.zeros(len(age), bool)
        for upto, v in (self.A[a].get("lean_table") or L_["table"]):
            m = ~done & (age <= upto)
            ln[m] = v
            done |= m
        top = np.clip(np.asarray(top, float).reshape(len(age), len(fm)), 0.0, 1.0)
        per = np.column_stack([ln * sd.get(f, 0.0) * (1.0 - L_["shield"] * top[:, j]) for j, f in enumerate(fm)])
        ref = self._grid[a][4]
        r = fm.index(ref) if ref in fm else 0
        out[:, 0] = per[:, r]
        out[:, 1:] = per - per[:, [r]]
        return out

    # ── observations and ratings ────────────────────────────────────────────
    def obs_var(self, a, f, n):
        c = self.noise[a][f]
        return np.exp(c["a"] + c["b"] * np.log(np.maximum(n, 1e-6)))

    def subset_share(self, a, f):
        return self.subset.get(a, {}).get(f, 1.0)

    def _musd(self, a, f):
        m = self._musd_cache.get((a, f))
        if m is None:
            k = f"{a}|{f}"
            m = self._musd_cache[(a, f)] = self.zs.get(k) or next((v for k_, v in self.zs.items() if k_.startswith(a + "|")), (0.0, 1.0))
        return m

    def z(self, a, f, values):
        mu, sd = self._musd(a, f)
        if isinstance(values, (float, int)):
            return (values - mu) / sd
        return (np.asarray(values, float) - mu) / sd

    def value_of_z(self, a, f, z):
        mu, sd = self.zs.get(f"{a}|{f}") or next((v for k, v in self.zs.items() if k.startswith(a + "|")), (0.0, 1.0))
        return mu + np.asarray(z, float) * sd

    def rating(self, a, f, values):
        """UI number 1-99 from the value: his percentile in the format's pool (50 = pool average)."""
        if isinstance(values, (float, int)):          # one value (most callers): no numpy round trip
            mu, sd = self._musd(a, f)
            return float(min(max(round(50 * (1 + math.erf((values - mu) / sd / SQRT2))), 1), 99))
        z = self.z(a, f, values)
        return np.clip(np.round(50 * (1 + np.vectorize(math.erf)(z / math.sqrt(2)))), 1, 99)

    def position_cost(self, f, share):
        """Learned (tempo, defense) log effect of batting in a slot holding this share of his innings."""
        c = self.pos_cost.get(f)
        if not c:
            return 0.0, 0.0
        s = float(np.clip(share, 0.0, 1.0))
        return float(np.interp(s, c["share"], c["tempo"])), float(np.interp(s, c["share"], c["defense"]))

    def _template_means(self):
        """Mean and SD of the real debutants' skill vectors per bowler-type group (to standardise a template)."""
        self.tmean, self.tsd = {}, {}
        for grp in ("pace", "spin", None):
            ts = [t for t in self.templates if t["type"] == grp]
            for a in self.attrs:
                vs = [t["skills"][a] for t in ts if a in t["skills"]]
                if len(vs) > 2:
                    arr = np.array(vs, float)
                    self.tmean[(grp, a)] = arr.mean(axis=0)
                    self.tsd[(grp, a)] = arr.std(axis=0) + 1e-9


def _locate(grid, x, extrapolate: bool = False):
    """
    Index of the lower grid point and interpolation weight. Clamped to the grid, or (extrapolate)
    linear beyond its ends using the end segment, so a trend such as mean reversion carries on.
    """
    if not extrapolate:
        x = np.clip(x, grid[0], grid[-1])
    if len(grid) == 1:
        return np.zeros(len(x), int), np.zeros(len(x))
    i = np.clip(np.searchsorted(grid, x, side="right") - 1, 0, len(grid) - 2)
    lo, hi = grid[i], grid[i + 1]
    w = np.where(hi > lo, (x - lo) / np.where(hi > lo, hi - lo, 1), 0.0)
    if extrapolate:
        w = np.clip(w, -1.5, 2.5)                      # at most 1.5 segments beyond the data
    return i, w


@lru_cache(maxsize=2)
def load(path: str = str(DEFAULT)) -> Learned:
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return Learned(json.load(fh))
