"""
Ability, form and prime: the three numbers behind each rated skill (batting and the bowling headline), per format.
Fitted numbers come from player_attributes/progression.py (lifecycle_seed "current"; pipeline/export_lifecycle.py).

  ability  what he is now: his career mark (season.py: base + the format's multiplier, moved by his results at the
           career filter's own small gain) plus the inexperience offset of a format he is new to. One per format and
           skill; a competition has no rating of its own.
  form     a months-long wave around his ability. Player.current[fmt] keeps his matches in the format as faded
           counts per skill, [N1, D1, N2, D2, W, X, Y] (X, Y: the neutral player's expectations against his
           opposition, which say how easy it was, evidence.opposition; older pools have none): time multiplies them
           by lt per year, a match adds its counts.
           Form is what those counts say he is, anchored on his ability by K typical matches, less his ability. lt
           and K are fitted per skill so that form has the size and life it has in real cricket.
  prime    his potential, one number read by age: before his prime window (the skill's peak age, plus his own shift,
           and the year each side) the level he is expected to reach in it, from his ability, what his other formats
           say of this one (xf_other: e.g. ODI ability from T20 tempo / defense and Test ability / defense, each
           format by the evidence behind it, Player.current[fmt]["n"]) and his top-level opportunities (matches in
           internationals and franchise leagues, fading), on top of his expected improvement by age, with a boost
           for being picked at the top level (selection_boost); in and after it, his mean season-end ability in the
           window (his prime mark, Player.prime).
  subsets  vs pace / vs spin / new ball: his ability in the format x a fitted factor (vs pace and vs spin by his
           country too) + his own departure on those balls (the state, L.is_dep), so they move with his batting;
           their prime is his batting prime with the same departure.

A match is played at ability + form (draw). What he does goes into the form pool here and into his career mark in
season.py, where age decides what sticks (season.absorb): a young player keeps more of a good season. Past his peak
age does nothing by itself to his rating. His good days stay at his level when he passed his peak (Player.decline)
and a rising share of his matches are off days (playing_level: the age profile's fall times decline_share, times his
own draw, so some hardly lose a thing); his results and with them his ability fall a little, his best days stay his
prime's. From his own onset age (batters
about 36) his game goes: slowly, then fast, about half his rating three years on, and on down; he fails, his
form shows it and his results take his ability down. The first time he plays at a higher level than before (domestic < franchise league <
international) his career mark's uncertainty in that format is widened (step_up), so his first matches there move
him quickly, either way.
Counts are on the format's scale: the game's measure of a simulated match (engine/lifecycle/evidence.py) less the
evidence calibration offset (applied to the denominator, as the league offset is in the pipeline). Where form's
measure is the evidence's own (SAME_MEASURE), form reads it through the rest of that calibration too (the error
that grows with his level and with weak opposition): read raw, a strong player's form stayed above zero, he played
above his rating, his results took his rating up, and on.
"""
from __future__ import annotations

import hashlib
import math
from functools import lru_cache
from statistics import NormalDist

import numpy as np

from ..match.data import GAINED, bowl_gain
from .evidence import BOWL_ATTRS, load_calibration
from .model import pack_batch, unpack_batch

ATTRS = ("ability", "defense", "power", "rotation", "tempo", "vs_pace", "vs_spin", "new_ball", "attack", "control")
BAT_ATTRS = ATTRS[:8]
BOWL_HEAD = ("attack", "control")
RATIO = (0.3, 1 / 0.3)
CLIP = 1.5
MAIN = {"t20": "intl-t20", "odi": "intl-odi", "test": "intl-test"}
SUBSETS = (("vs_pace", "p"), ("vs_spin", "s"), ("new_ball", "n"))
TIER = {"domestic": 0, "franchise": 1, "intl": 2}
NO_FORM_K = 400.0                    # a pool anchored this hard is no form at all (progression.MAX_K)
FORM_CAP = 2.5                       # form stays within this many of its fitted spreads
# skills whose form measure is the season evidence's (evidence.observations), so the evidence calibration fits it;
# ability and the vs_pace / vs_spin / new_ball subsets are measured per expected dismissal here, per dismissal there
SAME_MEASURE = ("defense", "tempo", "power", "rotation", "attack", "control")


def cfg(L) -> dict | None:
    c = L.raw.get("current")
    return c if c and c.get("version") == 2 else None


def game_time(date) -> float:
    """A game date as decimal years (season + week / 52)."""
    return date.season + (date.week - 1 + (getattr(date, "day", 1) - 1) / 7.0) / 52.0


def lr(n: float, d: float) -> float:
    r = n / d if d > 1e-12 else RATIO[1]
    return math.log(min(max(r, RATIO[0]), RATIO[1]))


def new_pool(t: float) -> dict:
    """A format's form pool: counts per skill as of t, his faded top-level matches (top, as of tt) and the highest
    level he has played at."""
    return {"t": t, "top": 0.0, "tt": t, "tier": 0, "a": {}}


def fade(C: dict, fmt: str, cs: dict, t: float) -> None:
    """The pool's counts brought to t."""
    dt = max(t - cs["t"], 0.0)
    if dt > 0:
        F = C["form"][fmt]
        for a, v in cs["a"].items():
            f = (F.get(a) or {}).get("lt", 1.0) ** dt
            for i in range(len(v)):
                v[i] *= f
    cs["t"] = max(cs["t"], t)


def play(C: dict, fmt: str, cs: dict, t: float, parts: dict) -> None:
    """He played a match at t: parts {attr: (num1, den1, num2, den2, exposure in typical matches[, X, Y: the
    neutral player's expectations against his opposition])}."""
    fade(C, fmt, cs, t)
    for a, part in parts.items():
        v = cs["a"].setdefault(a, [0.0] * 7)
        v.extend([0.0] * (7 - len(v)))             # an older pool: its opposition is read from matches from now on
        for i, x in enumerate(part):
            v[i] += x


def form(C: dict, fmt: str, cs: dict | None, a: str, t: float, abil: float, abil2: float) -> float:
    """His form in attribute a at time t (format scale): what his faded matches measure against his ability,
    weighted by their worth W against the anchor K (W / (W + K)), within FORM_CAP of the fitted spread of form.
    Weighed as values, not counts: mixed as counts, two fluke innings at the measure's clip outweighed his ability.
    abil2: his defense ability, the second part of a two-part measure (Test relative average: runs + defense)."""
    P = (C["form"].get(fmt) or {}).get(a)
    if not P or cs is None or a not in cs["a"] or P["K"] >= NO_FORM_K:
        return 0.0
    N1, D1, N2, D2, W = cs["a"][a][:5]
    X, Y = cs["a"][a][5:7] if len(cs["a"][a]) >= 7 else (0.0, 0.0)
    if W <= 1e-9 or D1 <= 1e-12:
        return 0.0
    y = lr(N1, D1)
    if a in GAINED:                                  # the engine plays bowling at a gain (engine/match/data.py)
        y /= bowl_gain(fmt)
    if a in C["two"][fmt]:
        y += lr(N2, D2) if D2 > 1e-12 else abil2
    # the game's own matches carry their opposition (X, Y); counts from the data or the career lab are not the
    # evidence's measure and keep the offset only
    c = load_calibration().get(a, {}).get(fmt) if a in SAME_MEASURE and X > 0 and Y > 0 else None
    if c:                                            # the offset is in D1 already (match_parts)
        b = c.get("slope", 0.0)
        ease = math.log((X + 0.5) / max(Y, 1.0) if a in BOWL_ATTRS else (X + 0.5) / (Y + 0.5))    # evidence.opposition
        y = (y - c.get("opp", 0.0) * (ease - c.get("opp_mean", 0.0)) + b * c.get("level", 0.0)) / (1 + b)
    W *= P["lt"] ** max(t - cs["t"], 0.0)
    f = W / (W + P["K"]) * (min(max(y, -CLIP), CLIP) - abil)
    cap = FORM_CAP * (P.get("sd") or 0.0)
    return min(max(f, -cap), cap) if cap > 0 else f


def match_parts(acc: dict, fmt: str, mm: dict, cal: dict, typ: dict) -> dict:
    """A match's evidence counters (engine/lifecycle/evidence.py's recorder, one player, one format) -> parts per
    attribute as play() takes them, on the format's scale."""
    out = {}

    def off(a):
        c = cal.get(a, {}).get(fmt)
        return math.exp(c["offset"] * (bowl_gain(fmt) if a in GAINED else 1.0)) if c else 1.0

    def put(a, n1, d1, n2, d2, expo):
        if expo > 0 and a in typ:
            x, y_ = (acc["EW"], acc["bB"]) if a in BOWL_ATTRS else (acc["ER"], acc["ED"])
            out[a] = (n1, d1 * off(a), n2, d2, min(expo / typ[a][0], 3.0), x, y_)
    w = mm.get("ability_weights", {}).get(fmt, {})
    ka, kb, rpd = w.get("a", 1.0), w.get("b", 7.0), w.get("rpd", 25.0)

    def ability_(R, ER, D, ED):
        if fmt == "test":
            return R, ER, ED, D
        C_ = ka * (R - ER) - kb * (D - ED)
        return C_ + ED * rpd, ED * rpd, 0.0, 0.0
    if acc.get("B", 0) > 0:
        put("ability", *ability_(acc["R"], acc["ER"], acc["D"], acc["ED"]), acc["ED"])
        put("defense", acc["ED"], acc["D"], 0.0, 0.0, acc["ED"])
        put("power", acc["BR"], acc["EBR"], 0.0, 0.0, acc["B"])
        put("rotation", acc["EZ"], acc["Z"], 0.0, 0.0, acc["B"])
        put("tempo", acc["R"], acc["ER"], 0.0, 0.0, acc["B"])
        for a, s in SUBSETS:
            if acc.get(f"B{s}", 0) > 0:
                put(a, *ability_(acc[f"R{s}"], acc[f"ER{s}"], acc[f"D{s}"], acc[f"ED{s}"]), acc[f"ED{s}"])
    if acc.get("bB", 0) > 0:
        put("attack", acc["W"], acc["EW"], 0.0, 0.0, acc["EW"])
        put("control", acc["ERb"], acc["Rb"], 0.0, 0.0, acc["bB"])
    return out


# ---------------------------------------------------------------------------------------------- ability and prime

def career(L, p, a: str, fmt: str) -> float:
    """His career mark: the season-end estimate's base + format multiplier (season.py); for a subset, his departure."""
    s = p.state.get(a)
    if not s or fmt not in L.fmts(a):
        return 0.0 if L.is_dep(a) else L.zs.get(f"{a}|{fmt}", (0.0, 1.0))[0]
    return s["M"][0] + s["M"][1 + L.fmts(a).index(fmt)]


def sub_base(L, p, a: str, fmt: str) -> float:
    """What a subset's departure is measured from: his ability in the format x the factor (in logs, + its log)."""
    return ability(L, p, "ability", fmt) + L.sub_ref(a, fmt, p.nationality)


def ability(L, p, a: str, fmt: str) -> float:
    """His ability now: the career mark plus the inexperience offset of a format he is new to (season.py). A subset:
    his ability in the format x the factor, with his departure."""
    if L.is_dep(a):
        return sub_base(L, p, a, fmt) + career(L, p, a, fmt)
    s = p.state.get(a)
    if not s or fmt not in L.fmts(a):
        return career(L, p, a, fmt)
    return career(L, p, a, fmt) + L.offset(a, fmt, fmt in s.get("late", ()), s.get("n", {}).get(fmt, 0.0),
                                           s.get("speed", {}).get(fmt, 1.0))


def kind(p, a: str) -> str:
    """Which age profile and peak a skill goes by: batting skills one for all, bowling skills by his type."""
    return p.bowl_type if a in BOWL_HEAD and p.bowl_type in ("pace", "spin") else "all"


def _by_kind(table: dict, fmt: str, a: str, kd: str):
    row = (table.get(fmt) or {}).get(a) or {}
    return row.get(kd, row.get("all"))


@lru_cache(maxsize=20000)
def _shift_unit(pid: str) -> float:
    """A standard normal fixed for the player: how much earlier or later than his kind he peaks."""
    h = hashlib.sha256(f"peak|{pid}".encode()).digest()
    u1 = (int.from_bytes(h[:7], "big") + 1) / (2 ** 56 + 1)
    u2 = int.from_bytes(h[7:14], "big") / 2 ** 56
    return math.sqrt(-2.0 * math.log(u1)) * math.cos(2.0 * math.pi * u2)


def peak_shift(C: dict, p) -> float:
    """Years his own peak is from his kind's (a real player whose prime is on record included: his mark was earned
    at the ages it was)."""
    return C.get("peak_shift_sd", 0.0) * _shift_unit(p.id)


@lru_cache(maxsize=4096)
def _age_index(age) -> int:
    return int(min(max(round(age if age == age else 28), 17), 42)) - 17


AGING = {"off_day_size": 1.0, "off_day_max": 0.5, "decline_spread": 1.0,
         "onset_age": {"all": 36.0, "spin": 35.0, "pace": 34.0}, "onset_sd": 2.0, "half_years": 3.0, "shape": 2.0}
_FALLS: dict = {}


def aging(C: dict) -> dict:
    """The aging settings (data/lifecycle/settings.json "progression" "aging", exported in C), over the defaults."""
    return {**AGING, **(C.get("aging") or {})}


@lru_cache(maxsize=200000)
def _unit(*parts) -> float:
    """A uniform fixed by its parts (world seed, what it is for, player, ...)."""
    h = hashlib.sha256("|".join(map(str, parts)).encode()).digest()
    return (int.from_bytes(h[:7], "big") + 0.5) / 2 ** 56


_NORMAL = NormalDist()


def _side(a: str) -> str:
    return "bowl" if a in BOWL_HEAD else "bat"


def _fall(C: dict, fmt: str, a: str, kd: str):
    """The age profile's fall from his kind's peak by age index 17-42, never shrinking (value units), or None."""
    key = (id(C), fmt, a, kd)
    hit = _FALLS.get(key)
    if hit is not None and hit[0] is C:
        return hit[1]
    prof, pk = _by_kind(C["profile"], fmt, a, kd), _by_kind(C["peak"], fmt, a, kd)
    out = None
    if prof is not None and pk is not None:
        pr = np.asarray(prof, float)
        f = np.clip(pr[_age_index(pk)] - pr, 0.0, None)
        f[:_age_index(pk) + 1] = 0.0
        out = np.maximum.accumulate(f)
    _FALLS[key] = (C, out)
    return out


def past_peak(C: dict, p, fmt: str, a: str, age: float) -> bool:
    pk = _by_kind(C["peak"], fmt, a, kind(p, a))
    return pk is not None and age - peak_shift(C, p) >= pk


def expected_fall(C: dict, L, p, fmt: str, a: str, age: float, seed=0) -> float:
    """How far past his peak he is expected to have fallen by `age` (value units): the age profile's fall from his
    peak, times decline_share (the rest of the profile's fall is who stopped playing), times his own draw
    (decline_spread: some players hardly lose a thing, some twice the average)."""
    f = _fall(C, fmt, a, kind(p, a))
    if f is None:
        return 0.0
    own = 1.0 + aging(C)["decline_spread"] * (2.0 * _unit(seed, "decline", _side(a), p.id) - 1.0)
    return C.get("decline_share", 0.5) * f[_age_index(age - peak_shift(C, p))] * own


def off_day_chance(C: dict, L, p, fmt: str, a: str, age: float, seed=0) -> float:
    """The share of his matches that are off days: his expected fall over the size of an off day, so that his good
    days stay at his prime's level."""
    g = aging(C)
    return min(expected_fall(C, L, p, fmt, a, age, seed) / (g["off_day_size"] * L._musd(a, fmt)[1]), g["off_day_max"])


def onset_age(C: dict, p, a: str, seed=0) -> float:
    """The age from which his game goes: his kind's (onset_age) plus his own normal draw (onset_sd)."""
    g = aging(C)
    ca = g["onset_age"]
    u1, u2 = _unit(seed, "onset", _side(a), p.id), _unit(seed, "onset2", _side(a), p.id)
    z = math.sqrt(-2.0 * math.log(u1)) * math.cos(2.0 * math.pi * u2)
    return ca.get(kind(p, a), ca["all"]) + g["onset_sd"] * z


def kept(C: dict, years: float) -> float:
    """The share of his rating left `years` after his game started to go: 0.5 ** ((years / half_years) ** shape),
    slow at first, then fast, and still falling after it has halved."""
    g = aging(C)
    return 0.5 ** ((max(years, 0.0) / g["half_years"]) ** g["shape"])


def note_anchor(C: dict, p, t: float, ab: dict) -> None:
    """Records, the first time he is past his peak, his ability then per format and skill (ab {fmt: {attr: value}}):
    the level of his good days from then on (playing_level)."""
    age = _age(p, t)
    for f, row in ab.items():
        for a, x in row.items():
            if a not in (p.decline.get(f) or {}) and past_peak(C, p, f, a, age):
                p.decline.setdefault(f, {})[a] = [round(t, 3), round(x, 4)]


def playing_level(C: dict, L, p, fmt: str, a: str, x: float, t: float, seed=0, key=None) -> float:
    """What he plays at before form. Before his peak, his ability x. Past it, on average his ability, at most his
    ability when he passed his peak (Player.decline; for a player first seen past it, at the game's start) less his
    expected fall since. From his onset age (or the game's start, if later) that cap falls to the level rated
    kept(years since) of his rating then: slowly at first, half in half_years, and on down. Around the average a
    rising share of his matches are off days, off_day_size of the pool's spread lower, and the rest are his good
    days, about his prime's level: he can still play as he did, only less often. key (the fixture) draws whether
    this match is an off day; without one, the average."""
    d = (p.decline.get(fmt) or {}).get(a) if p.decline else None
    if not d:
        return x
    age, age0, g = _age(p, t), _age(p, d[0]), aging(C)
    fall = lambda y: expected_fall(C, L, p, fmt, a, y, seed) - expected_fall(C, L, p, fmt, a, age0, seed)  # noqa: E731
    c = max(onset_age(C, p, a, seed), age0)
    cap = d[1] - fall(min(age, c))
    if age > c:
        r = float(L.rating(a, fmt, cap)) * kept(C, age - c)
        cap = min(d[1] - fall(age), float(L.value_of_z(a, fmt, _NORMAL.inv_cdf(min(max(r, 0.5), 99.5) / 100.0))))
    mean = min(x, cap)
    if key is None:
        return mean
    q, dv = off_day_chance(C, L, p, fmt, a, age, seed), g["off_day_size"] * L._musd(a, fmt)[1]
    return mean + q * dv - (dv if _unit(seed, key, "off", _side(a), p.id) < q else 0.0)


def drift(C: dict, p, fmt: str, a: str, age: float) -> float:
    """The age profile's change over the year from `age`, for his kind of player and his own peak."""
    prof = _by_kind(C["profile"], fmt, a, kind(p, a))
    if prof is None:
        return 0.0
    ea = age - peak_shift(C, p)
    return prof[_age_index(ea + 1)] - prof[_age_index(ea)]


def selection_boost(C: dict, opp: float, sd: float) -> float:
    """Potential for being picked at the top level over others (settings.json progression.selection_boost): sd pool
    sds x log(1 + his top-level matches, fading) / log(1 + matches), at most sd pool sds."""
    sb = C.get("selection_boost") or {}
    if not sb.get("sd") or opp <= 0 or sd <= 0:
        return 0.0
    return sb["sd"] * sd * min(math.log1p(opp) / math.log1p(sb.get("matches", 40)), 1.0)


def prime(C: dict, p, fmt: str, a: str, age: float, abil: float, other: float | None, opp: float,
          mark: float | None, n: float, sd: float = 0.0) -> float:
    """His prime, one number read by age (player_attributes progression.prime_level):
      - before his prime window: the level he is expected to reach in it, his ability plus his expected improvement
        (the age profile's gain to his peak, x growth_scale), the prime fit's departure from that by his ability,
        what his other formats say (other: xf_other) and top-level opportunities (only the part above zero:
        prime_fit_down of a negative one), and a boost for being picked at the top level (selection_boost, sd the
        pool's spread); it is revised as he plays, and his real prime may come out above or below it;
      - through the window: blended into what he is there (his prime mark so far, else his ability now);
      - after: his prime mark (mark, over n seasons); without one, his ability moved back along the profile."""
    kd = kind(p, a)
    prof, pk = _by_kind(C["profile"], fmt, a, kd), _by_kind(C["peak"], fmt, a, kd)
    if prof is None or pk is None:
        return abil
    ea = age - peak_shift(C, p)
    rel = ea - pk
    gain = prof[int(pk) - 17] - prof[_age_index(ea)]
    base = abil + gain
    proj = base + (C.get("growth_scale", 1.0) - 1.0) * max(gain, 0.0)
    m = _by_kind(C["prime_fit"], fmt, a, kd)
    if m:
        rz = (abil - m["mu"]) / m["sd"]
        oz = (other - m["mu"]) / m["sd"] if other is not None else rz
        r_, d_ = rz - m["rz_mu"], (oz - rz) - m["d_mu"]
        op = math.log1p(max(opp, 0.0)) - m["lo_mu"]
        yrs = max(-1.0 - rel, 0.0)
        dep = sum(b * v for b, v in zip(m["beta"], (r_, yrs * r_, d_, yrs * d_, op, yrs * op)))
        proj += dep if dep > 0 else C.get("prime_fit_down", 1.0) * dep
    proj += selection_boost(C, opp, sd)
    if n > 0 and mark is not None:
        obs = mark
    elif -1 <= rel < 2:
        obs = abil
    else:
        obs = base
    w = min(max((2.0 - rel) / 3.0, 0.0), 1.0)
    return w * proj + (1 - w) * obs


def upside(p, fmt: str, a: str) -> float:
    """What the shock held back of his lower-level evidence in a format (season.shock / season.upside; the start
    world's from export_lifecycle.anchored): on top of his prime, it is the potential he may or may not reach."""
    return float(((p.state.get(a) or {}).get("up") or {}).get(fmt, 0.0))


def reach_chance(share: float, spread: float, seed, pid: str, a: str, fmt: str) -> float:
    """His hidden chance, each season, of making a step toward his upside: the share of the shocking lift his
    evidence kept (more shocking, less evidence: lower), moved by his own normal draw (spread on the log-odds),
    fixed for the player, skill and format in this world. Never shown."""
    q = min(max(share, 0.02), 0.98)
    u1, u2 = _unit(seed, "reach_z", a, fmt, pid), _unit(seed, "reach_z2", a, fmt, pid)
    z = math.sqrt(-2.0 * math.log(u1)) * math.cos(2.0 * math.pi * u2)
    return 1.0 / (1.0 + math.exp(-(math.log(q / (1.0 - q)) + spread * z)))


def rising(C: dict, p, fmt: str, a: str, t: float) -> bool:
    """Before his prime window at time t, where his prime is a forecast of the level he is expected to reach."""
    pk = _by_kind(C["peak"], fmt, a, kind(p, a))
    return pk is not None and _age(p, t) - peak_shift(C, p) - pk < -1


def _mark(p, fmt: str, a: str) -> tuple[float | None, float]:
    """His prime mark in a format: (mean season-end ability in his prime window, seasons)."""
    v = (p.prime.get(fmt) or {}).get(a)
    return (v[0], v[1]) if v else (None, 0.0)


def evidence_n(p, fmt: str, a: str) -> float:
    """His evidence in a format and skill, in typical matches (the data's at the start, + his matches since)."""
    return float((((p.current or {}).get(fmt) or {}).get("n") or {}).get(a, 0.0))


def xf_other(C: dict, p, fmt: str, a: str, ab: dict) -> float | None:
    """What his other formats say of skill a in fmt (progression.xf_fit): b0 + sum of beta r (value - mu) / sd over
    the other formats' skills, r = n / (n + k) by his evidence in each, taken R of the way from his ability there
    (R his best other format's r); None when they say too little."""
    m = ((C.get("xfmt") or {}).get(fmt) or {}).get(a)
    x0 = (ab.get(fmt) or {}).get(a)
    if not m or x0 is None:
        return None
    acc, R = m["b0"], 0.0
    for g, b, beta, mu, sd, k in m["terms"]:
        x = (ab.get(g) or {}).get(b)
        n = evidence_n(p, g, b)
        if x is None or n <= 0:
            continue
        r = n / (n + k)
        acc += beta * r * (x - mu) / sd
        R = max(R, r)
    return x0 + R * (acc - x0) if R >= m.get("min_r", 0.05) else None


def opportunities(C: dict, cs: dict | None, t: float) -> float:
    """His top-level matches in the format, fading by the year."""
    if not cs:
        return 0.0
    return cs.get("top", 0.0) * C.get("opp_fade", 0.7) ** max(t - cs.get("tt", t), 0.0)


# ---------------------------------------------------------------------------------------------- in the world

def level(world, f: dict) -> str:
    """intl / franchise / domestic."""
    if f["comp"].startswith("intl-"):
        return "intl"
    return "franchise" if f["source"]["kind"] == "league" else "domestic"


def _age(p, t: float) -> float:
    return t - p.birth_year - 0.5 if p.birth_year else 28.0


def step_up(C: dict, L, p, fmt: str, old: int, new: int) -> None:
    """His first match at a higher level: his career mark in the format is less certain than his record below it
    says, by the fitted spread of how players turn out there (a share of it per level climbed). Widened now and at
    the season's start, which the season's update runs from."""
    share = (new - old) / 2.0
    for a in ATTRS:
        s, sd = p.state.get(a), (C["step"].get(fmt) or {}).get(a)
        if not s or not sd or fmt not in L.fmts(a):
            continue
        d, jj = len(s["M"]), 1 + L.fmts(a).index(fmt)
        for key in ("C", "C0"):
            if key in s:
                m = unpack_batch(np.array([s[key]], float), d)
                m[0, jj, jj] += share * sd * sd
                s[key] = pack_batch(m)[0].tolist()
        st = s.setdefault("step", {})                # on top of the cap on the game's evidence (season.capped), this season
        st[fmt] = round(st.get(fmt, 0.0) + share * sd * sd, 6)


def after_match(world, L, f: dict, xis: dict, rec: dict, mm: dict, cal: dict) -> list[str]:
    """A played fixture: every player in it adds the match to his form pool in the format, counts it among his
    top-level matches if it is one, and is stepped up if the level is new to him. Returns the players."""
    C = cfg(L)
    if not C:
        return []
    fmt = world.rules[f["rules"]]["skill_format"]
    t = game_time(world.date)
    tier = TIER[level(world, f)]
    touched = []
    for ids in xis.values():
        for pid in ids:
            p = world.players[pid]
            cs = p.current.get(fmt)
            if not cs or "a" not in cs or "tier" not in cs:
                cs = p.current[fmt] = new_pool(t)
            acc = (rec.get(pid) or {}).get(fmt)
            parts = match_parts(acc, fmt, mm, cal, C["typ"][fmt]) if acc else {}
            play(C, fmt, cs, t, parts)
            nn = cs.setdefault("n", {})
            for a, part in parts.items():
                nn[a] = round(nn.get(a, 0.0) + part[4], 2)
            if tier >= 1:
                cs["top"] = opportunities(C, cs, t) + 1.0
                cs["tt"] = t
            if tier > cs["tier"]:
                if p.state:
                    step_up(C, L, p, fmt, cs["tier"], tier)
                cs["tier"] = tier
            touched.append(pid)
    return sorted(set(touched))


def numbers(C: dict, L, p, t: float) -> dict:
    """{fmt: {attr: (ability, form, prime)}} now, for the skills this module rates."""
    age = _age(p, t)
    ab = {f: {a: ability(L, p, a, f) for a in ATTRS if a in p.state and f in L.fmts(a)} for f in MAIN}
    out = {}
    for f in MAIN:
        cs = (p.current or {}).get(f)
        if cs is not None and "a" not in cs:
            cs = None
        opp = opportunities(C, cs, t)
        row = {}
        for a, x in ab[f].items():
            if L.is_dep(a):
                continue
            if C.get("xfmt"):
                other = xf_other(C, p, f, a, ab)
            else:
                other = max((ab[g][a] for g in MAIN if g != f and a in ab[g]), default=None)
            row[a] = (x, form(C, f, cs, a, t, x, ab[f].get("defense", 0.0)),
                      prime(C, p, f, a, age, x, other, opp, *_mark(p, f, a), sd=L._musd(a, f)[1]) + upside(p, f, a))
        for a, x in ab[f].items():       # a subset's potential: his batting prime, with his departure
            if L.is_dep(a):
                fm = form(C, f, cs, a, t, x, ab[f].get("defense", 0.0))
                pa = row.get("ability")
                row[a] = (x, fm, pa[2] + x - pa[0] if pa else x)
        out[f] = row
    return out


def refresh(world, L, ids) -> None:
    """Each player's numbers now: Player.ratings[the format's international competition][attr] = [ability 1-99,
    prime 1-99, ability value, prime value]; Player.skills[fmt][attr] carries them for the rest of the game
    ([ability value, ability 1-99, confidence, z, prime 1-99, prime z, form in rating points]); Player.selectors
    [fmt][attr] = [ability + form, its rating, its z, form value] is what he is expected to play at now, which the
    AI selectors pick on."""
    C = cfg(L)
    if not C:
        return
    t = game_time(world.date)
    for pid in ids:
        p = world.players[pid]
        if not p.state:
            continue
        rat, sel = {}, {}
        nums = numbers(C, L, p, t)
        note_anchor(C, p, t, {f: {a: v[0] for a, v in row.items()} for f, row in nums.items()})
        for fmt, row in nums.items():
            for a, (x, fm, pr) in row.items():
                rx, rp, rf = (float(L.rating(a, fmt, v)) for v in (x, pr, x + fm))
                rat.setdefault(MAIN[fmt], {})[a] = [int(rx), int(rp), round(x, 4), round(pr, 4)]
                old = p.skills.get(fmt, {}).get(a) or []
                conf = old[2] if len(old) > 2 else 0.0
                p.skills.setdefault(fmt, {})[a] = [round(x, 4), int(rx), conf, round(float(L.z(a, fmt, x)), 3), int(rp),
                                                   round(float(L.z(a, fmt, pr)), 3), round(rf - rx, 1)]
                sel.setdefault(fmt, {})[a] = [round(x + fm, 4), int(rf), round(float(L.z(a, fmt, x + fm)), 3),
                                              round(fm, 4)]
        p.ratings, p.selectors = rat, sel


def season_end(world, L, ids) -> None:
    """Season end: numbers now, and in his prime window his prime mark (the mean of his season-end abilities there)."""
    C = cfg(L)
    refresh(world, L, ids)
    if not C:
        return
    t = game_time(world.date)
    for pid in ids:
        p = world.players[pid]
        if not p.ratings:
            continue
        ea = _age(p, t) - peak_shift(C, p)
        done = False
        for fmt, comp in MAIN.items():
            for a, v in (p.ratings.get(comp) or {}).items():
                pk = _by_kind(C["peak"], fmt, a, kind(p, a))
                if pk is not None and -1 <= ea - pk < 2:
                    mk, n = _mark(p, fmt, a)
                    p.prime.setdefault(fmt, {})[a] = [round(((mk or 0.0) * n + v[2]) / (n + 1), 4), n + 1]
                    done = True
        if done:
            refresh(world, L, [pid])


def draw(world, L, p, fmt: str, comp: str | None = None, key=None) -> dict:
    """His skills in a match, for the attributes this module rates: his playing level + form, {attr: value}. key
    (the fixture) draws a veteran's off days (playing_level); without one, the average."""
    C = cfg(L)
    if not C or fmt not in MAIN:
        return {}
    t = game_time(world.date)
    cs = (p.current or {}).get(fmt)
    if cs is not None and "a" not in cs:
        cs = None
    out = {}
    d2 = ability(L, p, "defense", fmt) if "defense" in p.state else 0.0
    for a in ATTRS:
        if a in p.state and fmt in L.fmts(a):
            x = ability(L, p, a, fmt)
            out[a] = playing_level(C, L, p, fmt, a, x, t, world.seed, key) + form(C, fmt, cs, a, t, x, d2)
    return out


# ---------------------------------------------------------------------------------------------- the seed

def seed_player(world, L, p) -> None:
    """A real player's form pools, top-level matches, highest level and prime marks at the start, from the data
    (export_lifecycle current_export), moved from the data's last date to the game's start."""
    C = cfg(L)
    if not C:
        return
    row = (C.get("players") or {}).get(p.id)
    if not row:
        p.current = {}
        return
    shift = game_time(world.date) - C["t_end"]
    cur = {}
    for fmt in MAIN:
        x = (row.get("pool") or {}).get(fmt)
        top, tier = (row.get("opp") or {}).get(fmt, 0.0), (row.get("tier") or {}).get(fmt, 0)
        ev = (row.get("ev") or {}).get(fmt)
        if not x and not top and not tier and not ev:
            continue
        cs = new_pool((x["t"] if x else C["t_end"]) + shift)
        cs["top"], cs["tt"], cs["tier"] = top, C["t_end"] + shift, tier
        if x:
            cs["a"] = {a: list(v) for a, v in x["a"].items()}
        if ev:
            cs["n"] = dict(ev)
        cur[fmt] = cs
    p.current = cur
    p.prime = {f: {a: list(x) for a, x in v.items()} for f, v in (row.get("prime") or {}).items()}
    for f, attrs in (row.get("up") or {}).items():        # what the shock held back (export_lifecycle.anchored)
        for a, (u, q) in attrs.items():
            s = p.state.get(a)
            if s is not None and f in L.fmts(a):
                for k, v in (("up", u), ("up0", u), ("upq", q), ("upq0", q)):
                    s.setdefault(k, {})[f] = v


def seed_rosters(world, L) -> None:
    """Kept for callers: nothing is seeded per side now (a player left out is not marked down for it)."""
    world.meta.pop("comp_roster", None)
