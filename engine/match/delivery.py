"""
One delivery: what the bowler sends down (speed, length, movement, variation) and how much harder or
easier that makes the ball than his average, as log multipliers on the wicket and scoring rates.

Attributes act through time weights w_k (see weights()): each is strongest where it naturally belongs.
Multi-day, the bowler's quality is attack + control plus the weighted blend sum(w_k dev_k) / sum(w_k) of
what each attribute adds (players.py), so over the ingestion's measurement window of a phase skill it is
close to that skill itself. Limited overs, the weights are absolute (sum(w_k dev_k)), each following the
state of the ball and the innings rather than switching on per phase:
    pace   Swing      high with a brand-new ball, gone within a few overs (h^3 of the ball's condition)
           Bounce     hitting the deck once the ball stops swinging, less at the death
           Variation  slower balls and yorkers, ramping up into the death
    spin   nothing while the powerplay field is up; after it, as the ball softens and grips:
           Flight     dip and drift, less when batters are slogging at the death
           Turn       with grip and wear (more later in the match)
           Variation  the other one, pace changes: ramping up into the death (wrist spin more than finger)
On top, the type of bowler has its own shape over the innings (TYPE_CURVE): express pace and spin are at
their best in the middle overs, medium pace at the ends, finger spin can bowl in the powerplay without
penalty but suffers at the death, wrist spin the other way round.

Each attribute splits its effect between wickets and economy (SHARE_W): swing mostly takes wickets,
death variation mostly saves runs. Control is read as the rate of loose balls; its realisation is
mean-preserving, so a bowler's economy and strike rate stay those his control and attack imply.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .flow import REVERSE_H, swing_weight

# effect of each attribute on wickets (the rest on economy)
SHARE_W = {"pace": (0.7, 0.5, 0.35), "spin": (0.55, 0.6, 0.4)}
# limited overs: phase windows [start, end) on the format's over scale (as the ingestion's phases)
LO_WIN = {"t20": ((0, 6), (6, 16), (16, 20)), "odi": ((0, 10), (10, 40), (40, 50))}
NEWBALL_BAT_WIN = {"t20": 12, "odi": 30, "test": 60}        # the ingestion's new-ball window (balls)
LOOSE_BASE = {"t20": 0.10, "odi": 0.08, "test": 0.06}       # loose-ball rate of an average bowler
LOOSE_RUNS, LOOSE_WKT = 1.45, 0.6                           # a loose ball vs his average ball
EXEC_SD = 0.25                                              # ball-to-ball execution (log)
OUTSIDE = 0.15                                              # an attribute away from its own window
SWING_PEAK, SWING_POW = 1.4, 3                              # limited overs: Swing weight = peak x h^pow
WRIST_VAR = 1.0
FINGER_VAR = 0.6                                            # a finger spinner's variations do less at the death
# limited overs: log quality of each type of bowler at five points of the innings (start, end of the
# powerplay, middle of the middle overs, start of the death, end), linear in between; mean about 0
TYPE_CURVE = {"fast": (-0.05, 0.0, 0.07, 0.0, -0.05), "finger": (0.0, 0.0, 0.06, -0.03, -0.08),
              "wrist": (-0.10, -0.03, 0.06, 0.03, 0.02)}
FAST_KMH, FAST_SPAN = 135.0, 8.0                            # pace: -1 (medium) .. 1 (express) by his speed
TYPE_SHARE_W = 0.5


@dataclass
class Ctx:
    """Where the ball is bowled."""
    fmt: str                      # skill format: t20 / odi / test
    limited: bool
    over_eq: int = 0              # limited overs: over on the format's scale
    ball_age: int = 0             # legal balls since the new ball
    inn_no: int = 1
    day: float = 0.0              # multi-day: days played so far (0 = start of day 1)
    days: int = 5
    pitch: dict = field(default_factory=dict)
    balls_inn: int = 0            # legal balls into the innings
    ball_h: float = 1.0           # the ball's condition (flow.py): 1 = new


def _smooth(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def progress(c: Ctx) -> float:
    """Limited overs: how far into the innings this ball is, 0..1."""
    return (c.over_eq + 0.5) / LO_WIN[c.fmt][2][1]


def death_ramp(c: Ctx) -> float:
    """0 before the run-in to the death overs, 1 by a few overs into them."""
    d0 = LO_WIN[c.fmt][2][0] / LO_WIN[c.fmt][2][1]
    return _smooth((progress(c) - (d0 - 0.2)) / 0.3)


def weights(kind: str, c: Ctx, style: str | None = None) -> tuple[float, float, float]:
    """Time weights of a bowler's three attributes for this ball (style: finger / wrist for a spinner)."""
    if c.limited:
        h, dr = c.ball_h, death_ramp(c)
        if kind == "pace":
            return SWING_PEAK * h ** SWING_POW, 0.1 + 0.9 * (1 - h) * (1 - 0.7 * dr), 0.1 + 0.7 * dr
        if c.over_eq < LO_WIN[c.fmt][0][1]:
            return 0.0, 0.0, 0.0
        grip = (1 - h) ** 2
        wear = 0.75 + 0.25 * progress(c) + (0.15 if c.inn_no >= 2 else 0.0)
        var = (0.1 + 0.7 * dr) * (WRIST_VAR if style == "wrist" else FINGER_VAR)
        return 0.55 * grip * (1 - 0.6 * dr), 0.5 * grip * wear, var
    a = c.ball_age // 6
    if kind == "pace":
        sw = swing_weight("test", c.ball_h)
        bo = 1.0 if 15 <= a < 50 else OUTSIDE
        rev = (0.7 + 0.6 * min(1.0, (a - 50) / 30)) if a >= 50 else 0.05
        return sw, bo, rev
    fresh = max(0.0, 1.0 - c.day / c.days)
    wear = min(1.0, c.day / c.days)
    if a >= 50:
        return OUTSIDE * fresh / 0.75, 0.3 * wear / 0.75, 1.0
    if c.inn_no <= 2:
        return fresh / 0.75 + 0.05, OUTSIDE * wear / 0.75, 0.05
    return OUTSIDE * fresh / 0.75, wear / 0.75 + 0.05, 0.05


def newball_weight(c: Ctx) -> float:
    """How much the batter's New ball skill counts on this ball: as much as the ball is new (mean 1 over the
    new-ball window)."""
    return swing_weight(c.fmt, c.ball_h)


@dataclass
class Delivery:
    speed: float
    length: str                   # yorker / full / good / short / bouncer / full toss / long hop
    variation: str | None         # slower / yorker / bouncer / reverse / googly / arm ball / quicker ...
    swing: float = 0.0            # degrees (drift for spinners)
    seam: float = 0.0             # degrees off the pitch
    bounce: float = 0.0           # cm above a normal ball from that length
    turn: float = 0.0             # degrees
    loose: bool = False
    w_log: float = 0.0            # realised log multiplier on wickets, beyond his attack (incl. expected attribute effect)
    r_log: float = 0.0            # same on scoring, beyond his control
    s_w: float = 0.0              # expected attribute effect (for evidence: no ball-to-ball luck)
    s_r: float = 0.0


def type_effect(bw, c: Ctx) -> float:
    """Limited overs: log quality of his type of bowler at this point of the innings (TYPE_CURVE)."""
    if bw.kind == "pace":
        curve, k = TYPE_CURVE["fast"], max(-1.0, min(1.0, (bw.speed - FAST_KMH) / FAST_SPAN))
    elif bw.kind in TYPE_CURVE:
        curve, k = TYPE_CURVE[bw.kind], 1.0
    else:
        return 0.0
    (_, p1), (m0, m1), (d0, d1) = LO_WIN[c.fmt]
    xs = (0.0, p1 / d1, (m0 + m1) / 2 / d1, d0 / d1, 1.0)
    x = progress(c)
    i = next(i for i in range(4) if x <= xs[i + 1] or i == 3)
    t = max(0.0, min(1.0, (x - xs[i]) / (xs[i + 1] - xs[i])))
    return k * (curve[i] + t * (curve[i + 1] - curve[i]))


def attribute_effect(bw, c: Ctx, known: bool = False, w: tuple | None = None) -> tuple[float, float]:
    """Expected (log wickets, log runs) shift from his attributes on this ball (known: as his captain sees them;
    w: his weights() here, if already known)."""
    if not bw.bowler:
        return 0.0, 0.0
    t = "spin" if bw.spin else "pace"
    w = w or weights(t, c, bw.kind)
    tot = 1.0 if c.limited else w[0] + w[1] + w[2]
    sh = SHARE_W[t]
    dev = bw.kdev if known else bw.dev
    sw = sum(wk * dk * s for wk, dk, s in zip(w, dev, sh)) / tot
    sr = sum(wk * dk * (1 - s) for wk, dk, s in zip(w, dev, sh)) / tot
    if c.limited:
        ty = type_effect(bw, c)
        sw, sr = sw + TYPE_SHARE_W * ty, sr + (1 - TYPE_SHARE_W) * ty
    return sw, -sr


def loose_rate(bw, c: Ctx, tire: float) -> float:
    return min(0.35, LOOSE_BASE[c.fmt] * math.exp(-1.5 * bw.l["control"]) / tire ** 2)


def bowl(rng, bw, c: Ctx, tire: float = 1.0, workload: float = 0.0) -> Delivery:
    """Generate one delivery. workload: overs he has bowled today (multi-day) or this innings."""
    pace = not bw.spin
    t = "spin" if bw.spin else "pace"
    w = weights(t, c, bw.kind)
    s_w, s_r = attribute_effect(bw, c, w=w)
    e = rng.gauss(0.0, EXEC_SD)                                  # execution of this ball
    # speed: his default, down when tired (late in a spell, long day), up and down ball to ball
    sp = bw.speed - (1 - tire) * 25 - (max(0.0, workload - 8) * 0.15 if pace else 0.0)
    jit = rng.gauss(0.0, 2.0 if pace else 2.5)
    sp += jit + (4 * e if pace else 0)
    # variation balls: more often where Variation counts
    p_var = min(0.35, 0.04 + 0.12 * w[2]) if bw.bowler else 0.02
    var = None
    if rng.random() < p_var:
        if pace:
            if not c.limited and c.ball_h <= REVERSE_H:
                var = "reverse"
            else:
                var = rng.choices(("slower", "yorker", "bouncer"), (0.45, 0.35, 0.2) if c.limited else (0.15, 0.3, 0.55))[0]
        else:
            var = rng.choice(("googly", "flipper", "quicker") if bw.kind == "wrist" else ("arm ball", "carrom", "quicker"))
    if var == "slower":
        sp *= 0.82
    elif var == "quicker":
        sp *= 1.08
    # control: loose balls (mean-preserving realisation of his economy and strike rate)
    pl = loose_rate(bw, c, tire)
    loose = rng.random() < pl
    r_good = (1 - pl * LOOSE_RUNS) / (1 - pl)
    w_good = (1 - pl * LOOSE_WKT) / (1 - pl)
    if loose:
        length = rng.choice(("full toss", "long hop", "half volley", "wide of off", "on the pads"))
    elif var in ("yorker", "bouncer"):
        length = var
    else:
        length = rng.choices(("full", "good", "short"), (0.25, 0.55, 0.2) if pace else (0.3, 0.6, 0.1))[0]
    pitch = c.pitch or {}
    newness = c.ball_h
    swing = seam = bounce = turn = 0.0
    if pace:
        swing = 2.4 * newness * pitch.get("new_ball_pace", 1.0) * pitch.get("air", 1.0) ** 2 * math.exp(0.9 * (bw.spec[0] + e)) \
            if bw.bowler else 0.3
        if var == "reverse":
            swing = 1.6 * math.exp(0.9 * (bw.spec[2] + e))
        seam = 0.7 * pitch.get("pace_wkt", 1.0) * math.exp(0.8 * (bw.spec[1] + e))
        bounce = (sp - 125) / 4 + 6 * bw.spec[1] + (12 if length in ("short", "bouncer") else 0) + rng.gauss(0, 3)
    else:
        swing = 0.8 * math.exp(0.9 * (bw.spec[0] + e))          # drift
        wear = 0.5 + (c.day / c.days if not c.limited else 0.5 * (1 - c.ball_h))
        turn = (3.5 if bw.kind == "wrist" else 2.5) * wear * pitch.get("spin_wkt", 1.0) * math.exp(0.8 * (bw.spec[1] + e))
        bounce = 4 * bw.spec[1] + rng.gauss(0, 2) + (3 if bw.kind == "wrist" else 0)
    # realised effects: expected attributes + execution + speed vs his norm + variation (hit or miss) + loose / good
    w_log = s_w + 0.6 * e - (0.6 * EXEC_SD) ** 2 / 2 + (0.012 * jit if pace else 0.0)
    r_log = s_r - 0.3 * e - (0.3 * EXEC_SD) ** 2 / 2
    if var is not None:
        w_log += math.log(1.3)
        r_log += math.log(1.1)
    w_log -= math.log(1 + p_var * 0.3)                              # variation balls are riskier both ways, same mean
    r_log -= math.log(1 + p_var * 0.1)
    w_log += math.log(LOOSE_WKT if loose else w_good)
    r_log += math.log(LOOSE_RUNS if loose else r_good)
    return Delivery(speed=round(sp, 1), length=length, variation=var, swing=round(swing, 2), seam=round(seam, 2),
                    bounce=round(bounce, 1), turn=round(turn, 2), loose=loose, w_log=w_log, r_log=r_log, s_w=s_w, s_r=s_r)
