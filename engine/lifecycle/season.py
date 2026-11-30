"""
A player's CAREER mark in the game: one estimate per attribute (all his evidence), updated by every match he plays.
For the rated skills it is his ability; his form and prime come from engine/lifecycle/current.py.

There is no hidden true skill. Each player has, per attribute a (formats F_a, ns = 1 + |F_a|):
  M, C   the estimate: mean and covariance of [base, multiplier_f ..., form] on the model's log-ratio
         scale, exactly as the ingestion pipeline estimates it from real ball-by-ball data; base + multiplier_f
         is his career mark in f
  M0, C0 the same at the start of this season (before any of this season's matches)
  late, n  formats he took up after his career began, and his volume in each format (balls; Test units
         as in the ingestion). In a late format his level is M plus the learned inexperience offset
         -D * exp(-n / n0) (L.offset), which fades as he plays it.

vs pace / vs spin / new ball (L.is_dep) keep his DEPARTURE from his ability in the format x a fitted factor: their
evidence is read against that (dep_base), so they move with his batting and his balls of that kind move only the
departure; age reaches them through his ability.

Every match (engine/systems/matches.py) the rated attributes are played at ability + form (current.draw), the
others drawn from this estimate; afterwards the estimate is recomputed from the season-start estimate and his
season-to-date evidence (match_update), the same observations the ingestion makes from a real season
(engine/lifecycle/evidence.py), as if the simulated matches were part of the data.

Age does not move a rated skill by itself: it decides what sticks (absorb). Before his peak the age profile says
how much players of his age gain in a year on average, and a player gets that through his results: a good season's
gain is kept in larger part and a bad one's loss in smaller, the share set so that the average over players is the
profile's year; what his results cannot carry (he hardly played) comes as plain drift, less of it for a young player
who is not playing (settings idle_growth). After his peak he is as good as his results say: a rising share of off
days and, from his onset age, a fall that gathers pace (current.playing_level) take his results and with them his ability down.

A season (season_update, at its end):
  1. the estimate from the season-start estimate and the whole season's evidence (with no match system:
     a season drawn from the estimate, measured as the ingestion would), then absorb;
  2. training;
  3. the history snapshot;
  4. next season's start (season_prior): form fades by its learned persistence, + the learned yearly variance Q
     (larger late in a career, L.Q_age).
"""
from __future__ import annotations

import math

import numpy as np

from . import current as CUR
from .model import FORMATS, pack_batch, unpack_batch


def _arrays(world, a, rows, key_m="M", key_c="C"):
    st = [world.players[k].state[a] for k in rows]
    d = len(st[0]["M"])
    M = np.array([s.get(key_m, s["M"]) for s in st], float)
    C = unpack_batch(np.array([s.get(key_c, s["C"]) for s in st], float), d)
    return st, M, C, d


def _offsets(L, a, st, fm):
    """(P, F) inexperience offset of each player in each of the attribute's formats (none on a departure: his ability
    carries it)."""
    if L.is_dep(a):
        return np.zeros((len(st), len(fm)))
    return np.array([[L.offset(a, f, f in s.get("late", ()), s.get("n", {}).get(f, 0.0), s.get("speed", {}).get(f, 1.0))
                      for f in fm] for s in st],
                    float).reshape(len(st), len(fm))


def _update(M, C, y, v, kappa, diag=None, a=None, off=None):
    """Kalman update of [base, mult_f..., form] with one observation per format j:
    y_j = base + mult_j + form + offset_j + e."""
    d = M.shape[1]
    for j in range(y.shape[1]):
        o = np.isfinite(y[:, j])
        if not o.any():
            continue
        jj = 1 + j
        Co, Mo = C[o], M[o]
        PH = Co[:, :, 0] + Co[:, :, jj] + Co[:, :, d - 1]
        S = PH[:, 0] + PH[:, jj] + PH[:, d - 1] + kappa * v[o, j]
        e = y[o, j] - (Mo[:, 0] + Mo[:, jj] + Mo[:, d - 1]) - (off[o, j] if off is not None else 0.0)
        if diag is not None:
            diag.setdefault(a, []).extend((e / np.sqrt(S)).tolist())
        K = PH / S[:, None]
        M[o] = Mo + K * e[:, None]
        C[o] = Co - K[:, :, None] * PH[:, None, :]
    return M, C


SHOCK = {"rate": 1.0}
POTENTIAL = {"spread": 1.0, "fade": 0.5, "min": 0.002}


def _setting(world, key: str, default: dict) -> dict:
    return {**default, **((world.lifecycle_config or {}).get(key) or {})}


def shock(world, L, a, players, M, y, v, off, levels) -> np.ndarray:
    """(P, F) the evidence's variance, inflated where it is shocking for its level (settings "shock"): a season
    that puts him d pool sds above both the pool's average and his own estimate counts as exp(-rate x (1 - level) x
    d) of itself, level the season's evidence-weighted level in that format (evidence.season_levels: 1 at
    international level, a domestic game's level below). Exponential, so a fluke run in a weak domestic game needs
    far more matches to be believed than a good one at the top. Rated skills only, not the subsets' departures."""
    if not levels or a not in CUR.ATTRS or L.is_dep(a):
        return v
    rate = _setting(world, "shock", SHOCK)["rate"]
    d = M.shape[1]
    out = None
    for j, f in enumerate(L.fmts(a)):
        lv = np.array([(levels.get(p.id) or {}).get(f, 1.0) for p in players], float)
        ok = np.isfinite(y[:, j]) & (lv < 1.0)
        if not ok.any():
            continue
        out = v.copy() if out is None else out
        pred = M[:, 0] + M[:, 1 + j] + M[:, d - 1] + off[:, j]
        zy = np.where(ok, L.z(a, f, np.where(ok, y[:, j], 0.0)), 0.0)
        ex = np.maximum(zy - np.maximum(L.z(a, f, pred), 0.0), 0.0)
        out[:, j] = np.where(ok, v[:, j] * np.exp(rate * (1.0 - lv) * ex), v[:, j])
    return v if out is None else out


def _move_var(L, a, f, players, age, Q, jj) -> np.ndarray:
    """(P,) how far a season moves a career mark in real careers, as a variance: the fitted year-on-year spread of
    his age band (progression.career_moves; bands as tools/career_lab.band, by his own peak), else his yearly
    variance Q."""
    q = Q[:, 0, 0] + Q[:, jj, jj] + 2 * Q[:, 0, jj]
    C_ = CUR.cfg(L)
    real = ((C_ or {}).get("moves", {}).get(f) or {}).get(a)
    if not real:
        return q
    out = q.copy()
    for i, (p, g) in enumerate(zip(players, age)):
        pk = CUR._by_kind(C_["peak"], f, a, CUR.kind(p, a))
        if pk is None:
            continue
        g -= CUR.peak_shift(C_, p)
        b = real.get(str(0 if g < pk - 1 else 1 if g < pk + 4 else 2))
        if b:
            out[i] = b[1] ** 2
    return out


def capped(L, a, players, st, C, v, kappa, season) -> np.ndarray:
    """(P, d, d) the estimate's covariance that the game's own evidence moves his mark by. There is no hidden truth:
    the evidence comes from his mark, so all a season's evidence carries beyond it is its own noise (R = kappa x
    its variance), and a mark as uncertain as a thin real record leaves it turned that noise into skill (such
    players wandered twice as far a year as real careers move, the lucky ones to the top of the scale). So in each
    format he has evidence in, his career mark's variance is at most the steady state of a player whose seasons
    move him as real careers move, P = (m + sqrt(m^2 + 4 m R)) / 2 (m the real year-on-year variance of his age
    band, _move_var), plus what a step up to a new level added this season (current.step_up). His seasons then move
    him a little less than real careers (0.6-0.9 of their spread in an 8-season Indian domestic run): the looser
    gain m / sqrt(R), which matches them, let the best first-class batters' evidence, which reads high at the top
    of the range, compound again. Only the mean moves by it; the stored covariance (his confidence) is updated as
    before."""
    fm = L.fmts(a)
    d, ns = C.shape[1], L.ns(a)
    age = np.array([(season - p.birth_year) if p.birth_year else 27.0 for p in players], float)
    Q = L.Q_age(a, age)
    scale = np.ones(len(players))
    for j, f in enumerate(fm):
        has = np.isfinite(v[:, j])
        if not has.any():
            continue
        jj = 1 + j
        q = _move_var(L, a, f, players, age, Q, jj)
        r = kappa * np.where(has, v[:, j], 1.0)
        cap = 0.5 * (q + np.sqrt(q * q + 4 * q * r)) + np.array([(s.get("step") or {}).get(f, 0.0) for s in st], float)
        P = C[:, 0, 0] + C[:, jj, jj] + 2 * C[:, 0, jj]
        scale = np.where(has & (P > cap), np.minimum(scale, cap / np.maximum(P, 1e-12)), scale)
    if (scale >= 1.0).all():
        return C
    out = C.copy()
    out[:, :ns, :ns] *= scale[:, None, None]
    root = np.sqrt(scale)
    out[:, :ns, ns:] *= root[:, None, None]
    out[:, ns:, :ns] *= root[:, None, None]
    return out


def _held(M, Mf, M0, fm) -> tuple[np.ndarray, np.ndarray]:
    """(P, F) what the shock held back of the season's lift in each format (the undiscounted estimate Mf less the
    estimate M, on his career mark) and the share of that lift it kept."""
    held, share = np.zeros((M.shape[0], len(fm))), np.ones((M.shape[0], len(fm)))
    for j in range(len(fm)):
        kept = (M[:, 0] + M[:, 1 + j]) - (M0[:, 0] + M0[:, 1 + j])
        full = (Mf[:, 0] + Mf[:, 1 + j]) - (M0[:, 0] + M0[:, 1 + j])
        held[:, j] = np.maximum(full - np.maximum(kept, 0.0), 0.0)
        share[:, j] = np.where(full > 1e-9, np.clip(kept / np.maximum(full, 1e-9), 0.0, 1.0), 1.0)
    return held, share


def upside(st, has, held, share, fm) -> None:
    """A player's upside per format (state "up", on his career mark's scale): what the shock held back this season,
    on top of what he carried into it ("up0"); "upq" the share of the shocking lift the evidence kept, which his
    hidden chance of reaching it is read from (current.reach_chance)."""
    for i, s in enumerate(st):
        if not has[i]:
            continue
        up0, q0 = s.get("up0") or {}, s.get("upq0") or {}
        up, q = {}, {}
        for j, f in enumerate(fm):
            u0, h = up0.get(f, 0.0), float(held[i, j])
            if abs(u0 + h) > 1e-6:          # a hand-set potential below the forecast is a negative upside
                up[f] = round(u0 + h, 5)
                q[f] = round((abs(u0) * q0.get(f, 1.0) + h * float(share[i, j])) / (abs(u0) + h), 4)
        if up or "up" in s:
            s["up"], s["upq"] = up, q


def reach(world, L, a, players, st, M, M0, season) -> None:
    """Season end: each upside (above or below the forecast) is worked toward or lost. With his hidden chance (current.reach_chance, drawn per
    season) he makes a step of it: the upside over his years to the peak (at least one), added to his career mark
    in the format; otherwise it fades (settings "potential" fade). A lift his results earned this season comes off
    the upside he carried in (the evidence caught up)."""
    P_ = _setting(world, "potential", POTENTIAL)
    C_ = CUR.cfg(L)
    fm = L.fmts(a)
    for i, (p, s) in enumerate(zip(players, st)):
        up = dict(s.get("up") or {})
        if not up:
            s.pop("up0", None)
            s.pop("upq0", None)
            continue
        q = s.get("upq") or {}
        age = (season - p.birth_year) if p.birth_year else 27.0
        for f in list(up):
            if f not in fm:
                continue
            j = fm.index(f)
            sg = 1.0 if up[f] > 0 else -1.0             # below the forecast (manual.py): a fall his results bear out
            earned = max(sg * ((M[i, 0] + M[i, 1 + j]) - (M0[i, 0] + M0[i, 1 + j])), 0.0)
            carried = max(sg * (s.get("up0") or {}).get(f, 0.0), 0.0)
            u = up[f] - sg * min(carried, earned)
            chance = CUR.reach_chance(q.get(f, 1.0), P_["spread"], world.seed, p.id, a, f)
            if CUR._unit(world.seed, season, "reach", a, f, p.id) < chance:
                pk = CUR._by_kind(C_["peak"], f, a, CUR.kind(p, a)) if C_ else None
                years = max((pk + CUR.peak_shift(C_, p) - age) if pk is not None else 1.0, 1.0)
                step = u / years
                M[i, 1 + j] += step
                u -= step
            else:
                u *= P_["fade"]
            if sg * u > P_["min"]:
                up[f] = round(u, 5)
            else:
                up.pop(f)
        s["up"] = s["up0"] = up
        s["upq"] = s["upq0"] = {f: q[f] for f in up if f in q}


HALF_NORMAL = math.sqrt(2.0 * math.pi) / 2.0       # 1 / E|z| for a standard normal z


def absorb(L, a, fm, players, M, M0, C0, y, v, kappa, season, progress=1.0):
    """Age through his results, for a rated skill: M (the season's estimate from M0, C0 and evidence y, v) with each
    format's change since the season's start kept more or less of, by the age profile's year D for him
    (current.drift). s is how far a season's evidence moves the mark on average (its predictive sd); x = D / (s x
    E|z|), within [-1, 1], is the share: the change d becomes d + x |d|, whose average over players is x s E|z| = D.
    The rest of D (x was capped, or he has no evidence in the format) is plain drift, by the share of the season
    gone (progress), and for a format he did not play less of it when it is a gain (idle_growth). All this before
    his peak only; past it the change stands as his results make it."""
    C_ = CUR.cfg(L)
    if not C_ or a not in CUR.ATTRS or L.is_dep(a):
        return M
    d = M.shape[1]
    idle = C_.get("idle_growth", 0.5)
    for j, f in enumerate(fm):
        ages = [(season - p.birth_year) if p.birth_year else 27.0 for p in players]
        old = np.array([CUR.past_peak(C_, p, f, a, g) for p, g in zip(players, ages)])
        D = np.array([0.0 if o else CUR.drift(C_, p, f, a, g) for p, g, o in zip(players, ages, old)])
        if not D.any():
            continue
        jj = 1 + j
        has = np.isfinite(y[:, j])
        PH = C0[:, :, 0] + C0[:, :, jj] + C0[:, :, d - 1]
        S = PH[:, 0] + PH[:, jj] + PH[:, d - 1] + kappa * np.where(has, v[:, j], 1.0)
        s = np.where(has, np.abs(PH[:, 0] + PH[:, jj]) / np.sqrt(np.maximum(S, 1e-12)), 0.0)
        x = np.where(s > 1e-9, np.clip(D * HALF_NORMAL / np.maximum(s, 1e-9), -1.0, 1.0), 0.0)
        rem = D - x * s / HALF_NORMAL
        delta = (M[:, 0] + M[:, jj]) - (M0[:, 0] + M0[:, jj])
        # past his peak the change stands as his results make it (current.playing_level makes them fall)
        M[:, jj] += np.where(old, 0.0, x * np.abs(delta) + rem * progress * np.where(has | (D < 0), 1.0, idle))
    return M


def dep_base(L, a, players, fm) -> np.ndarray:
    """(P, F) what a subset's departure is measured from: his ability in each format x the factor (current.sub_base)."""
    return np.array([[CUR.sub_base(L, p, a, f) for f in fm] for p in players], float).reshape(len(players), len(fm))


def _evidence_arrays(rows, fm, a, evidence):
    y = np.full((len(rows), len(fm)), np.nan)
    v = np.full((len(rows), len(fm)), np.nan)
    for i, k in enumerate(rows):
        ev = evidence.get(k, {}).get(a, {})
        for j, f in enumerate(fm):
            if f in ev:
                y[i, j], v[i, j] = ev[f][0], ev[f][1]
    return y, v


def _store(st, M, C, prior=False):
    Ms, Cs = M.tolist(), pack_batch(C).tolist()
    for i, s in enumerate(st):
        s["M"], s["C"] = Ms[i], Cs[i]
        if prior:
            s["M0"], s["C0"] = Ms[i], Cs[i]


def learning_speed(L, a, X, late, cfg):
    """
    (P, F) how fast each player picks up a format he is new to: 1 + quality_speed x his best z in the formats
    he does play (a Test-T20 pair counts at test_t20_weight: ODI sits between them). 1 for a format he plays.
    """
    fm = L.fmts(a)
    F, P = len(fm), X.shape[0]
    out = np.ones((P, F))
    if not cfg or not any(x for row in late for x in row):
        return out
    z = np.column_stack([L.z(a, f, X[:, 0] + X[:, 1 + j]) for j, f in enumerate(fm)])
    for j, f in enumerate(fm):
        best = np.full(P, -np.inf)
        for g_, g in enumerate(fm):
            if g == f:
                continue
            w = cfg.get("test_t20_weight", 0.5) if {f, g} == {"test", "t20"} else 1.0
            plays = np.array([not row[g_] for row in late])
            best = np.where(plays, np.maximum(best, w * z[:, g_]), best)
        out[:, j] = 1.0 + cfg.get("quality_speed", 0.75) * np.clip(best, 0.0, 3.0)
    return out


def season_prior(world, L, season: int, ids: list[str]) -> None:
    """Start of `season`: form fades, + the learned yearly variance, and this season's learning speed in formats he
    is new to (state "speed"). This is his career mark (his ability, for a rated skill); age moves it through the
    season's results (absorb)."""
    cfgs = world.lifecycle_config or {}
    LS = cfgs.get("format_learning")
    for a in L.attrs:
        rows = [k for k in ids if a in world.players[k].state]
        if not rows:
            continue
        ns = L.ns(a)
        fm = L.fmts(a)
        st, M, C, d = _arrays(world, a, rows)
        players = [world.players[k] for k in rows]
        age = np.array([season - p.birth_year if p.birth_year else 27 for p in players], float)
        Fd = L.Fd(a)
        M = M * Fd
        C = C * np.outer(Fd, Fd) + L.Q_age(a, age - 1)
        _store(st, M, C, prior=True)
        late = [[f in s.get("late", ()) for f in fm] for s in st]
        sp = learning_speed(L, a, M[:, :ns], late, LS)
        spl = np.round(sp, 3).tolist()
        for i, s in enumerate(st):
            s["speed"] = {f: spl[i][j] for j, f in enumerate(fm) if late[i][j]}
            for k_ in ("career", "sw", "pot", "pz", "intact", "dur", "pabs", "rec", "step"):
                s.pop(k_, None)
    refresh_skills(world, L, ids)


def match_update(world, L, ids: list[str], evidence: dict, current: bool = True, levels: dict | None = None) -> None:
    """After a match: estimate = season-start estimate updated with his season-to-date evidence. current=False leaves
    the per-competition ratings to the caller, which refreshes them next (refresh_skills). levels: {player: {fmt:
    level}} of that evidence (evidence.season_levels), for the shock and the upside it holds back."""
    for a in L.attrs:
        rows = [k for k in ids if a in world.players[k].state]
        if not rows:
            continue
        for k in rows:
            s = world.players[k].state[a]
            if "M0" not in s:          # a player new this season (scouted, intake, a new club): his start is where he
                s["M0"], s["C0"] = list(s["M"]), list(s["C"])      # is now, else each match compounds on the last
        st, M, C, d = _arrays(world, a, rows, "M0", "C0")
        y, v = _evidence_arrays(rows, L.fmts(a), a, evidence)
        if L.is_dep(a):
            y = y - dep_base(L, a, [world.players[k] for k in rows], L.fmts(a))
        has = np.isfinite(y).any(axis=1)
        if not has.any():
            continue
        M0, C0 = M.copy(), C.copy()
        players = [world.players[k] for k in rows]
        kappa = L.A[a]["kappa"]
        Cc = capped(L, a, players, st, C0, v, kappa, world.date.cricket_season)
        off = _offsets(L, a, st, L.fmts(a))
        vs = shock(world, L, a, players, M0, y, v, off, levels)
        if vs is not v:
            Mf, _ = _update(M0.copy(), Cc.copy(), y, v, kappa, off=off)
        M, _ = _update(M, Cc.copy(), y, vs, kappa, off=off)
        _, C = _update(M0.copy(), C, y, vs, kappa, off=off)
        if vs is not v:
            upside(st, has, *_held(M, Mf, M0, L.fmts(a)), L.fmts(a))
        M = absorb(L, a, L.fmts(a), players, M, M0, Cc, y, vs, kappa,
                   world.date.cricket_season, _progress(world))
        _store([s for s, h in zip(st, has) if h], M[has], C[has])
    refresh_skills(world, L, ids, current)


def _progress(world) -> float:
    """The share of the cricket season gone."""
    from ..dates import WPY, season_week
    return min(max((season_week(world.date.week) - 1 + (getattr(world.date, "day", 1) - 1) / 7.0) / WPY, 0.0), 1.0)


def sample_values(p, L, fmt: str, rng: np.random.Generator) -> dict:
    """His skills in this match, drawn from his estimate: {attr: base + mult_fmt + form}."""
    out = {}
    for a, s in p.state.items():
        if a not in L.A:
            continue
        fm, d = L.fmts(a), len(s["M"])
        h = np.zeros(d)
        h[0], h[d - 1] = 1.0, 1.0
        if fmt in fm:
            h[1 + fm.index(fmt)] = 1.0
        C = unpack_batch(np.array([s["C"]], float), d)[0]
        mean, var = float(h @ np.array(s["M"])), float(h @ C @ h)
        if L.is_dep(a):
            off = CUR.sub_base(L, p, a, fmt) if fmt in fm else 0.0
        else:
            off = L.offset(a, fmt, fmt in s.get("late", ()), s.get("n", {}).get(fmt, 0.0), s.get("speed", {}).get(fmt, 1.0))
        out[a] = mean + np.sqrt(max(var, 0.0)) * float(rng.standard_normal()) + off
    return out


def season_update(world, L, cfg: dict, season: int, play: dict, rng: np.random.Generator,
                  ids: list[str] | None = None, training: dict | None = None, diag: dict | None = None,
                  evidence: dict | None = None, factors: tuple[dict, dict] | None = None,
                  levels: dict | None = None) -> None:
    """
    End of `season`. play: player id -> {"m": {fmt: matches}, "bat": {fmt: balls}, "bowl": {fmt: balls}, "E": exposure}
    evidence: player id -> {attr: {fmt: (y, v, n)}} measured from the season's simulated balls
              (engine/lifecycle/evidence.py); without it a season is drawn from each estimate and measured
    training: player id -> {"attribute": a, "share": s} or {"format": f, "share": s}
    factors: (development multiplier, training multiplier) per player id from his teams' facilities and coaching
             staff (engine/org/economy.development_factors); the multiplier applies to gains from playing only
    levels: player id -> {fmt: the evidence's level} (evidence.season_levels): shocking evidence below the top level
            counts for less (shock), what it holds back is upside, worked toward or lost (reach)
    """
    ids = sorted(ids if ids is not None else [k for k, p in world.players.items() if p.state and not p.retired])
    training = training or {}
    D, full, tr = cfg["development"], cfg["full_season_matches"], cfg["training"]
    for a in L.attrs:
        rows = [k for k in ids if a in world.players[k].state]
        if not rows:
            continue
        h, fm, ns = L.A[a], L.fmts(a), L.ns(a)
        st, M, C, d = _arrays(world, a, rows, "M0", "C0")
        P = len(rows)
        players = [world.players[k] for k in rows]
        age = np.array([season - p.birth_year if p.birth_year else 27 for p in players], float)
        side = "bat" if h["role"] == "bat" else "bowl"
        n = np.zeros((P, len(fm)))
        share_f = np.zeros((P, len(fm)))
        share_all = np.zeros(P)
        E = np.zeros(P)
        for i, k in enumerate(rows):
            r = play.get(k)
            if not r:
                continue
            E[i] = r["E"]
            act = r.get("active", r["m"])                    # incl. second-XI matches
            share_all[i] = min(1.0, sum(act.values()) / cfg["full_season_total"])
            for j, f in enumerate(fm):
                share_f[i, j] = min(1.0, act.get(f, 0) / full[f])
                balls = r[side].get(f, 0) * L.subset_share(a, f)
                n[i, j] = balls / (60 if side == "bat" else 100) if f == "test" else balls
        played = share_all >= L.peak_min_share

        # ── 1. the season's evidence ────────────────────────────────────────
        if evidence is not None:
            y, v = _evidence_arrays(rows, fm, a, evidence)
            if L.is_dep(a):
                y = y - dep_base(L, a, players, fm)
        else:                                       # no match system: a season drawn from the estimate
            y = np.full((P, len(fm)), np.nan)
            v = np.full((P, len(fm)), np.nan)
            for j, f in enumerate(fm):
                has = n[:, j] > 0
                if not has.any():
                    continue
                hv = np.zeros(d)
                hv[0], hv[1 + j], hv[d - 1] = 1.0, 1.0, 1.0
                mean = M[has] @ hv + _offsets(L, a, [s for s, x in zip(st, has) if x], fm)[:, j]
                var = np.einsum("i,pij,j->p", hv, C[has], hv)
                vv = L.obs_var(a, f, n[has, j])
                v[has, j] = vv
                y[has, j] = mean + rng.standard_normal(has.sum()) * np.sqrt(np.maximum(var, 0) + h["kappa"] * vv)
        off = _offsets(L, a, st, fm)
        # how far the season bore out his level (the chance he played at or above it): only then does
        # top-level cricket shield the age lean, so being picked does not keep an old player's rating
        perf = np.full((P, len(fm)), 0.5)
        for j in range(len(fm)):
            hv = np.zeros(d)
            hv[0], hv[1 + j], hv[d - 1] = 1.0, 1.0, 1.0
            ok = np.isfinite(y[:, j])
            if ok.any():
                sv = np.einsum("i,pij,j->p", hv, C[ok], hv) + h["kappa"] * v[ok, j]
                z = (y[ok, j] - M[ok] @ hv - off[ok, j]) / np.sqrt(np.maximum(sv, 1e-12))
                perf[ok, j] = 0.5 * (1 + np.vectorize(math.erf)(z / math.sqrt(2)))
        M0, C0 = M.copy(), C.copy()
        Cc = capped(L, a, players, st, C0, v, h["kappa"], season) if evidence is not None else C0
        vs = shock(world, L, a, players, M0, y, v, off, levels)
        if vs is not v:
            Mf, _ = _update(M0.copy(), Cc.copy(), y, v, h["kappa"], None, a, off)
        M, _ = _update(M, Cc.copy(), y, vs, h["kappa"], None, a, off)
        _, C = _update(M0.copy(), C, y, vs, h["kappa"], diag, a, off)
        if vs is not v:
            upside(st, np.isfinite(y).any(axis=1), *_held(M, Mf, M0, fm), fm)
        M = absorb(L, a, fm, players, M, M0, Cc, y, vs, h["kappa"], season)
        if a in CUR.ATTRS and not L.is_dep(a):
            reach(world, L, a, players, st, M, M0, season)

        # ── 2. training ──
        for i, k in enumerate(rows):
            t = training.get(k)
            if not t:
                continue
            g = tr["gain"] * max(tr["min_factor"], min(1.0, (tr["age_from"] - age[i]) / tr["age_span"])) * t.get("share", 1.0)
            if factors:
                g *= factors[1].get(k, 1.0)
            if t.get("attribute"):
                group = [b for b in L.attrs if L.role(b) == L.role(t["attribute"]) and b in world.players[k].state]
                if a == t["attribute"]:
                    M[i, 0] += g
                elif a in group and len(group) > 1:
                    M[i, 0] -= g * tr["cost_ratio"] / (len(group) - 1)
            elif t.get("format") in fm:
                gf = tr["format_gain"] / tr["gain"] * g
                j = fm.index(t["format"])
                M[i, 1 + j] += gf
                others = [jj for jj in range(len(fm)) if jj != j]
                for jj in others:
                    M[i, 1 + jj] -= gf / len(others)

        pk = np.array([s.get("peak", s["M"][:ns]) for s in st], float)
        top = played & ~(M[:, 0] < pk[:, 0] - L.peak_decay)
        since = np.where(top, 0.0, np.array([s.get("since", 0.0) for s in st], float) + 1)
        pk = np.where(played[:, None], np.maximum(pk - L.peak_decay, M[:, :ns]), pk - L.peak_decay)
        _store(st, M, C)
        ps_, ys, nl = pk.tolist(), y.tolist(), n.tolist()
        for i, s in enumerate(st):
            s["peak"], s["played"], s["since"] = ps_[i], bool(played[i]), float(since[i])
            # how much of last season was top-level cricket (level-weighted exposure above a domestic season's
            # reference, scaled so a full international season is 1), times how far he played to his level:
            # shields the age lean (L.lean)
            lvl = float(np.clip((E[i] - D["reference_exposure"]) / (1.0 - D["reference_exposure"]), 0.0, 1.0))
            s["top"] = {f: round(float(share_f[i, j] * perf[i, j]) * lvl, 3) for j, f in enumerate(fm)}
            s["last"] = {f: [ys[i][j], nl[i][j]] for j, f in enumerate(fm) if ys[i][j] == ys[i][j]}
            if any(nl[i]):
                nn = s.setdefault("n", {})
                for j, f in enumerate(fm):
                    if nl[i][j]:
                        nn[f] = round(nn.get(f, 0.0) + nl[i][j], 1)
    refresh_skills(world, L, ids)
    CUR.season_end(world, L, ids)
    # ── 3. history, 4. next season's start ──────────────────────────────
    snapshot(world, ids, season)
    season_prior(world, L, season + 1, ids)


def refresh_skills(world, L, ids, current: bool = True) -> None:
    """
    Ratings (Player.skills[fmt][attr] = [value, UI rating 1-99, confidence, z, potential rating, potential z, form,
    career rating, 1]) from the season-end estimate: base + multiplier + current form + inexperience in that format,
    confidence = 1 - its variance / the debut variance. The attributes engine/lifecycle/current.py rates (batting
    and the bowling headline) are then replaced by its ability, prime and form (unless current is False: the
    caller refreshes those itself right after).
    """
    players = [world.players[k] for k in ids]
    for a in L.attrs:
        ps = [p for p in players if a in p.state]
        if not ps:
            continue
        fm, d = L.fmts(a), L.ns(a) + 1
        M = np.array([p.state[a]["M"] for p in ps], float)
        C = unpack_batch(np.array([p.state[a]["C"] for p in ps], float), d)
        h = L.A[a]
        form_var = h["form_s"] / (1 - h["form_a"] ** 2)
        for f in FORMATS:
            hv = np.zeros(d)
            hv[0], hv[d - 1] = 1.0, 1.0
            if f in fm:
                hv[1 + fm.index(f)] = 1.0
            now = M @ hv
            if L.is_dep(a):
                off = np.array([CUR.sub_base(L, p, a, f) if f in fm else 0.0 for p in ps])
            else:
                off = np.array([L.offset(a, f, f in p.state[a].get("late", ()), p.state[a].get("n", {}).get(f, 0.0),
                                         p.state[a].get("speed", {}).get(f, 1.0)) if f in fm else 0.0 for p in ps])
            val = now + off
            var = np.einsum("i,pij,j->p", hv, C, hv)
            z = L.z(a, f, val)
            rt = L.rating(a, f, val)
            rf = rt - L.rating(a, f, val - M[:, d - 1])
            conf = np.clip(1 - var / (L.prior_var(a, f) + form_var), 0, 1)
            for p, v_, r_, c_, z_, f_ in zip(ps, np.round(val, 4).tolist(), rt.tolist(), np.round(conf, 3).tolist(),
                                             np.round(z, 3).tolist(), np.round(rf, 1).tolist()):
                p.skills.setdefault(f, {})[a] = [v_, r_, c_, z_, r_, z_, f_, r_, 1.0]
    if current:
        CUR.refresh(world, L, ids)


def snapshot(world, ids, season: int) -> None:
    """Appends this season's ratings to each player's rating history: [season, rating, confidence, z]."""
    for k in ids:
        p = world.players[k]
        for f, attrs in p.skills.items():
            for a, v in attrs.items():
                if a in p.state:
                    rt, cf = v[1], v[2]
                    z = v[3] if len(v) > 3 else None
                    h = p.rating_history.setdefault(a, {}).setdefault(f, [])
                    if h and h[-1][0] == season:
                        h[-1] = [season, rt, cf, z]
                    else:
                        h.append([season, rt, cf, z])


def decay_position_experience(world, ids, decay: float) -> None:
    """Batting-position experience fades each season (as in the ingestion: innings x decay per season)."""
    for k in ids:
        pe = world.players[k].position_exp
        for f, groups in pe.items():
            for g in list(groups):
                groups[g] = round(groups[g] * decay, 3)
