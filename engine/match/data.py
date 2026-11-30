"""
Static inputs of the match engine: learned base rates (data/seed/match_model.json), conditions
(data/seed/conditions.json), and tables derived from them (par wickets / runs by ball).
"""
from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "data" / "seed"
MODEL_FILE = DATA / "match_model.json"
COND_FILE = DATA / "conditions.json"
CENTERS_FILE = DATA / "match_centers.json"         # pool centres on the game's scale (tools/calibrate_centers.py)
HAND_FILE = DATA / "hand_matchups.json"            # bowler kind x batting hand (tools/fit_hand_matchups.py)
RUNS = (0, 1, 2, 3, 4, 6)
BAT = ("defense", "tempo", "power", "rotation", "vs_pace", "vs_spin", "new_ball", "ability")
BOWL = ("attack", "control", "phase_pp", "phase_mid", "phase_death", "fitness")
NEUTRAL_PITCH = {"pace_wkt": 1.0, "spin_wkt": 1.0, "pace_econ": 1.0, "spin_econ": 1.0, "new_ball_pace": 1.0, "wear_spin": 1.0}


@lru_cache(maxsize=1)
def model() -> dict:
    m = json.loads(MODEL_FILE.read_text(encoding="utf-8"))
    if CENTERS_FILE.exists():
        cal = json.loads(CENTERS_FILE.read_text(encoding="utf-8"))
        for f, c in cal["center_log"].items():
            m["center_log"].setdefault(f, {}).update(c)
        m["settle_norm"] = cal.get("settle_norm", {})
        m["phase_beta"] = cal.get("phase_beta", {})
    return m


SETTLE_CAP = {"t20": None, "odi": 12, "test": 12}   # longer formats: no T20-style late slog after the start


@lru_cache(maxsize=4)
def settle(fmt: str, normed: bool = True) -> dict:
    """
    Settled meter for a format: out / run multipliers by balls faced (the learned T20 curve). In ODIs and
    Tests a set batter does not slog harder the longer he bats, so after the start (SETTLE_CAP balls) the
    curve stays flat; each curve is scaled to average 1 over the format's balls (settle_norm, measured by
    tools/calibrate_centers.py), so the settled meter shapes an innings without moving a batter's averages.
    """
    s = model()["settle"]
    cap = SETTLE_CAP.get(fmt)
    n = s["max_balls"]
    out = [s["out"][min(k, cap) if cap else k] for k in range(n + 1)]
    run = [s["run"][min(k, 2 * cap) if cap else k] for k in range(n + 1)]
    nm = model().get("settle_norm", {}).get(fmt, {}) if normed else {}
    fo, fr = nm.get("out", 1.0), nm.get("run", 1.0)
    return {"max_balls": n, "out": [x / fo for x in out], "run": [x / fr for x in run]}


@lru_cache(maxsize=1)
def conditions() -> dict:
    return json.loads(COND_FILE.read_text(encoding="utf-8")) if COND_FILE.exists() else {}


@lru_cache(maxsize=1)
def _hands() -> dict:
    return json.loads(HAND_FILE.read_text(encoding="utf-8"))["formats"] if HAND_FILE.exists() else {}


@lru_cache(maxsize=256)
def hand_matchup(fmt: str, arm: str, kind: str, hand: str | None) -> tuple[float, float]:
    """(log bowler wickets, log batter runs) of a bowler of this arm and kind (pace / finger / wrist) against a
    batter of this hand, beyond both players' own levels: a pure interaction fitted on real careers, so it is 0 on
    average over each kind's batters and each hand's bowlers, and 0 for an unknown hand."""
    if hand not in ("right", "left") or kind not in ("pace", "finger", "wrist"):
        return 0.0, 0.0
    x = _hands().get(fmt, {}).get(f"{arm}-{kind}", {}).get(hand)
    return (float(x[0]), float(x[1])) if x else (0.0, 0.0)


# A design choice: how far a ground's runs and wickets sit from the neutral pitch, against its profile (log). The
# profiles are shrunk towards the country's. The game's aim: 150 on a slow pitch, 185 on an average one, 220 on a road
# (Mirpur x0.81, Centurion x1.19 against a neutral pitch, the AI batting). The AI reads the pitch (tactics.pitch_read)
# and bats harder on a road, so it gets there at 1.3; at 2.2 a road made 40% more and a batter held at one level
# averaged half as much again on a flat pitch (tests/test_match_results.py CaptainsMatch).
PITCH_SPREAD = {"t20": 1.3}
SPREAD_KEYS = ("pace_wkt", "spin_wkt", "pace_econ", "spin_econ")
# Match-to-match variation of each pitch factor (log sd), held within PITCH_RANGE sds of the ground's middle so that the
# range shown before a match (pitch_range) is the whole of what the draw can give.
PITCH_SD = 0.06
PITCH_RANGE = 2.0


def pitch_centre(family: str, country: str | None, prof: dict | None = None) -> dict:
    """The middle of a ground's pitches: its profile (prof, engine/venues.py), else the country's, its runs and
    wickets spread by PITCH_SPREAD."""
    if prof is None:
        prof = conditions().get("profiles", {}).get(family, {}).get(country or "", {})
    k = PITCH_SPREAD.get(family, 1.0)
    return {key: prof.get(key, v) ** k if key in SPREAD_KEYS else prof.get(key, v) for key, v in NEUTRAL_PITCH.items()}


def pitch_for(rng, family: str, country: str | None, sd: float = PITCH_SD, prof: dict | None = None) -> dict:
    """A match's pitch: pitch_centre with match-to-match variation (lognormal, held within PITCH_RANGE sds)."""
    lim = PITCH_RANGE * sd
    return {key: c * math.exp(max(-lim, min(lim, rng.gauss(0, sd))))
            for key, c in pitch_centre(family, country, prof).items()}


def pitch_range(family: str, country: str | None, prof: dict | None = None, sd: float = PITCH_SD) -> dict:
    """{key: (lowest, highest)} a match's pitch at this ground can be (pitch_for)."""
    m = math.exp(PITCH_RANGE * sd)
    return {key: (c / m, c * m) for key, c in pitch_centre(family, country, prof).items()}


def familiarity(family: str, side: str, nationality: str | None, country: str | None) -> float:
    """exp(learned log effect) of a player from one region playing in another."""
    C = conditions()
    reg = C.get("region", {})
    rp, rh = reg.get(nationality or ""), reg.get(country or "")
    if not rp or not rh or rp == rh:
        return 1.0
    fam = C.get("familiarity", {})
    if family == "multiday":
        v = fam.get("multiday", {}).get(side, {}).get(rp, {}).get(rh, 0.0)
    else:
        v = fam.get(family, {}).get(rp, {}).get(rh, 0.0) * (1.0 if side == "bat" else 0.5)
    return math.exp(max(-0.35, min(0.25, v)))


DEFAULT_BETA = (0.3, 0.45, 0.3)


def phase_beta(fmt: str) -> tuple:
    """Slope of each phase skill on attack + control in the pool (tools/calibrate_centers.py)."""
    return tuple(model().get("phase_beta", {}).get(fmt) or DEFAULT_BETA)


# How far a unit of rated bowling (Attack, Control and the phase skills, from the pool centre) moves a ball's wickets
# and runs. Real domestic cricket since 2021 against the same players' ratings (tools/level_report.py and the
# slopes it prints): a bowling average moves about 0.7 log per unit of Attack + Control (Blast 0.79, County OD 0.72,
# others 0.5-0.85), and the same in internationals and domestic cricket at equal rating; at full strength the game's
# moved 1.0-1.5, so internationals' bowling ran away with domestic cricket. Batting matched and is left whole.
# The evidence the game measures is read through the same gain (engine/lifecycle/evidence.py) against a
# neutral bowler read the same way (neutral), so ratings hold.
BOWL_GAIN = {"t20": 0.62, "odi": 0.67}
GAINED = ("attack", "control", "phase_pp", "phase_mid", "phase_death")


def bowl_gain(fmt: str | None) -> float:
    return BOWL_GAIN.get(fmt or "", 1.0)


@lru_cache(maxsize=4)
def neutral(fmt: str) -> dict:
    """
    Factors of a value-0 player (the ingestion's reference-level average player), the reference for
    evidence. Values are centred on the active pool (center_log), so value 0 = factor exp(-center).
    """
    c, g = model()["center_log"][fmt], bowl_gain(fmt)
    return {a: math.exp(-c.get(a, 0.0) * (g if a in GAINED else 1.0)) for a in BAT + BOWL}


def lo_cell(fmt: str, over_eq: int) -> dict:
    """Base-rate cell of a limited-overs over (over_eq on the format's own scale: 0-19 T20, 0-49 ODI)."""
    o = model()[fmt]["overs"]
    return o[min(len(o) - 1, over_eq)]


def md_cell(inn_no: int, ball_age: int) -> dict:
    return model()["test"]["cells"][min(inn_no, 4) - 1][min(ball_age // 60, 7)]


SCALE_FILE = DATA / "engine_scale.json"             # tools/calibrate_engine.py


@lru_cache(maxsize=1)
def engine_scale() -> dict:
    return json.loads(SCALE_FILE.read_text(encoding="utf-8")) if SCALE_FILE.exists() else {}


@lru_cache(maxsize=4)
def base_cell(fmt: str) -> dict:
    """
    The format's average ball, the only base rate the ball model uses (engine/match/flow.py shapes it ball by
    ball): every over of a limited-overs innings, or the first 80 overs of every Test innings, weighted
    equally. Its wicket and run scale (engine_scale.json) make up for how the in-match effects shift the
    average, so a format's totals are what its average ball implies.
    """
    if fmt in ("t20", "odi"):
        cells = model()[fmt]["overs"]
    else:
        cells = [c for inn in model()["test"]["cells"] for c in inn[:8]]
    n = len(cells)
    out = {k: sum(c.get(k, 1.0 if k.endswith("_runs") else 0.0) for c in cells) / n
           for k in ("p_bowler_wicket", "p_run_out", "wide_rate", "wide_runs", "noball_rate", "bye_rate", "bye_runs")}
    out["runs_dist"] = tuple(sum(c["runs_dist"][i] / sum(c["runs_dist"]) for c in cells) / n for i in range(6))
    sc = engine_scale().get(fmt, {})
    out["p_bowler_wicket"] *= sc.get("w", 1.0)
    out["run_scale"] = sc.get("r", 1.0)
    return out


# The shape of a limited-overs ball's runs (0, 1, 2, 3, 4, 6 given not out) is what real overs at the same runs per
# ball look like with the same field: real full members' internationals over by over (data/seed/result_shapes.json,
# pipeline/export_result_shapes.py; else match_model.json's over cells). Two ladders, each pooling T20Is and ODIs:
# "ring" (the powerplays, two out: many dots and fours, few ones and sixes) and "out" (four or five out: ODI middle
# overs at 0.8 runs a ball run on into ODI death overs and T20I middle and death overs, one smooth curve). Per result,
# log share is a polynomial in log runs per ball (LADDER_DEG), held at the data's edges and tilted to the mean beyond.
LADDER_DEG = {"ring": 1, "out": 2}
PP_OVERS = {"t20": 6, "odi": 10}
SHAPES_FILE = DATA / "result_shapes.json"


def _over_shapes(fmt: str) -> list:
    if SHAPES_FILE.exists():
        return json.loads(SHAPES_FILE.read_text(encoding="utf-8"))[fmt]["overs"]
    return [c["runs_dist"] for c in model()[fmt]["overs"]]


@lru_cache(maxsize=2)
def _ladder(kind: str) -> tuple:
    pts = []
    for fmt, pp in PP_OVERS.items():
        for o, c in enumerate(_over_shapes(fmt)):
            if (o < pp) == (kind == "ring"):
                t = sum(c)
                d = [x / t for x in c]
                pts.append((math.log(sum(r * x for r, x in zip(RUNS, d))), [math.log(max(1e-5, x)) for x in d]))
    deg = LADDER_DEG[kind]
    us = [u for u, _ in pts]
    u0 = sum(us) / len(us)
    X = [[(u - u0) ** k for k in range(deg + 1)] for u in us]
    n = deg + 1
    XtX = [[sum(r[i] * r[j] for r in X) for j in range(n)] for i in range(n)]
    coefs = []
    for j in range(6):
        Xty = [sum(r[i] * y[j] for r, (_, y) in zip(X, pts)) for i in range(n)]
        coefs.append(tuple(_solve(XtX, Xty)))
    return u0, min(us), max(us), tuple(coefs)


def _solve(A: list, b: list) -> list:
    n = len(b)
    M = [list(A[i]) + [b[i]] for i in range(n)]
    for i in range(n):
        p = max(range(i, n), key=lambda r: abs(M[r][i]))
        M[i], M[p] = M[p], M[i]
        for r in range(n):
            if r != i:
                f = M[r][i] / M[i][i]
                M[r] = [a - f * c for a, c in zip(M[r], M[i])]
    return [M[i][n] / M[i][i] for i in range(n)]


def _ladder_shape(kind: str, u: float) -> list:
    u0, lo, hi, coefs = _ladder(kind)
    x = max(lo, min(hi, u)) - u0
    w = [math.exp(sum(c * x ** k for k, c in enumerate(cs))) for cs in coefs]
    t = sum(w)
    return [v / t for v in w]


def ring_weight(n_out: int) -> float:
    """How far a field is the powerplay's ring (1: two out) rather than spread (0: four or more out)."""
    return max(0.0, min(1.0, (4 - n_out) / 2))


@lru_cache(maxsize=50000)
def result_shape(mean: float, ring: float) -> tuple:
    """Chances of 0, 1, 2, 3, 4, 6 off a limited-overs ball the batter survives, with `mean` runs expected, as real
    overs at that rate with that field (ring: ring_weight) split them. Callers round mean (cache)."""
    from .shot import tilt
    u = math.log(max(0.05, mean))
    s = _ladder_shape("out", u)
    if ring > 0:
        r = _ladder_shape("ring", u)
        s = [(1 - ring) * a + ring * b for a, b in zip(s, r)]
    return tuple(tilt(s, min(5.5, max(0.02, mean))))


def _live_mean(c: dict) -> float:
    d = c["runs_dist"]
    return sum(r * x for r, x in zip(RUNS, d)) / sum(d)


@lru_cache(maxsize=8)
def par(fmt: str, n_overs: int) -> tuple:
    """
    Per over of a limited-overs innings (on the format's 0-based over scale): expected wickets lost
    before it and expected runs from it to the end, for the average side (base rates, all overs bowled).
    -> (wkts_before[n_overs + 1], runs_after[n_overs + 1]); the batting AI's 'par' to judge a situation.
    """
    wk, ra = [0.0], [0.0] * (n_overs + 1)
    for o in range(n_overs):
        c = lo_cell(fmt, o)
        wk.append(wk[-1] + 6 * (c["p_bowler_wicket"] + c["p_run_out"]))
    for o in range(n_overs - 1, -1, -1):
        c = lo_cell(fmt, o)
        live = 1 - c["p_bowler_wicket"] - c["p_run_out"]
        ra[o] = ra[o + 1] + 6 * (live * _live_mean(c) + c["wide_rate"] * c.get("wide_runs", 1.0) + c["bye_rate"])
    return tuple(wk), tuple(ra)


@lru_cache(maxsize=8)
def md_run_rate(inn_no: int) -> float:
    """Average runs per over in an innings of a multi-day match (base cells, new ball to 80 overs)."""
    cells = model()["test"]["cells"][min(inn_no, 4) - 1]
    rs = [6 * ((1 - c["p_bowler_wicket"] - c["p_run_out"]) * _live_mean(c) + c["wide_rate"] + c["bye_rate"]) for c in cells[:8]]
    return sum(rs) / len(rs)


@lru_cache(maxsize=8)
def md_wkts_per_over(inn_no: int) -> float:
    cells = model()["test"]["cells"][min(inn_no, 4) - 1]
    return sum(6 * (c["p_bowler_wicket"] + c["p_run_out"]) for c in cells[:8]) / 8
