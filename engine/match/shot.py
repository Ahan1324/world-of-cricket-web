"""
The captain's match ball, shot by shot: what the bowler sends down, what the batter tries to do with it given
his aggression and the field, and what comes of it. Used only when a manager captains a match, so the AI's
matches (and the evidence the campaign learns from) are unchanged.

    delivery   its length, movement and execution (delivery.py): a loose ball invites a shot, a full straight
               one is defended, a moving one beats the bat
    shot       defend, work (into the gaps for ones and twos), drive (along the ground) or loft (in the air),
               chosen by aggression, the field (a ring is hit over, a spread field is milked), how set he is,
               the ball and his game (Rotation works it around, Power lofts it)
    outcome    each shot has its own runs and risk against each field: a ring makes twos almost impossible and
               a ball through it races away; a spread field gives singles and stops fours, and a lofted shot
               into it is caught in the deep; close catchers take the edges

Expected wickets and runs start from the engine's (ball.py) for the format's average ball, read as what a batter
scores against the standard field: balanced, five out (CAL puts a format's totals back where they are with the
fields the AI sets). The shot model sets how the field in use and the circle move them against that one, at this
aggression and against this ball; the split of the runs is the engine's, kept simple (split). The reference is the same at every
stage of the innings, so the powerplay is its circle and new ball, not a scoring rate of its own: with two out,
what goes through or over the ring races away and the loft is safer, but nudges find fewer gaps. What each gear
costs and brings is flow.gear's, as in every match. Also the moments that leave the score alone (MOMENT_TIER).
"""
from __future__ import annotations

import math

SHOTS = ("defend", "work", "drive", "loft")
RUNS = (0, 1, 2, 3, 4, 6)
LOG_RUNS = tuple(math.log(1 + r) for r in RUNS)
RO_SCALE = 0.6                    # run outs, against the engine's base rate (which counts every mix-up)

# mix logits (defend, work, drive, loft) added by a field
FIELD_MIX = {"balanced": (0, 0, 0, 0), "spread": (0, 0.5, 0, -0.35), "ring": (0, -0.5, 0.15, 0.35),
             "close": (0.1, -0.1, 0.25, 0), "off": (0, 0.1, -0.15, 0), "leg": (0, 0, 0, 0.1)}
# runs off each shot (0, 1, 2, 3, 4, 6) when he survives it, against the standard field; fields are a modest trade-off
# (stronger, the AI's fields decided an innings: a ring or close catchers made the powerplay a dot, a boundary or out)
SHOT_RUNS = {"defend": (0.90, 0.085, 0.008, 0.0, 0.007, 0.0), "work": (0.36, 0.53, 0.085, 0.005, 0.02, 0.0),
             "drive": (0.33, 0.27, 0.10, 0.015, 0.27, 0.015), "loft": (0.22, 0.17, 0.09, 0.01, 0.24, 0.27)}
FIELD_RUNS = {"balanced": (1, 1, 1, 1, 1, 1), "spread": (0.95, 1.1, 1.08, 1.1, 0.85, 0.9),
              "ring": (1.08, 0.9, 0.7, 0.6, 1.1, 1.05), "close": (1.0, 0.97, 1.0, 1.0, 1.2, 1.05),
              "off": (1.05, 0.97, 0.97, 1.0, 0.9, 0.95), "leg": (1, 1, 1, 1, 1.05, 1.1)}
# wicket risk of each shot (defend, work, drive, loft), and what a field does to it
SHOT_RISK = (0.55, 0.55, 1.0, 2.4)
FIELD_RISK = {"balanced": (1, 1, 1, 1), "spread": (1.0, 0.95, 0.95, 1.35), "ring": (1.02, 1.1, 1.08, 0.88),
              "close": (1.2, 1.02, 1.15, 0.95), "off": (0.9, 0.95, 1.0, 0.95), "leg": (1.0, 1.05, 1.0, 1.15)}
FIELD_RO = {"ring": 1.2, "spread": 0.92, "close": 0.95}
ADAPT = 0.5                       # a batter plays to the field less the harder he goes: not at all by this aggression
# per fielder fewer outside the circle than five: (runs 0, 1, 2, 4, 6) and the loft's risk
CIRCLE_RUNS, CIRCLE_LOFT = (0.03, -0.03, -0.06, 0.06, 0.05), -0.1   # with two out a lofted shot mostly clears the ring
REF_FIELD, CIRCLE_REF = "balanced", 5     # the standard field the engine's rates are read against
CAL = {"t20": (1.04, 1.06), "odi": (0.95, 1.025), "test": (0.9, 1.0)}   # (wickets, runs) against it: the AI's fields cost the format's average
WORK = 1.0                        # log ones and twos per unit of gear below the home gear: digging in, he works it around
LENGTH_RUNS = {"loose": (0.7, 1, 1, 1, 1.6, 1.5), "yorker": (1.3, 1.1, 0.8, 1, 0.5, 0.4),
               "short": (1.2, 0.9, 1, 1, 1.1, 1.4), "full": (0.95, 1, 1, 1, 1.15, 1.1), "good": (1.05, 1, 1, 1, 0.9, 0.85)}
# Moments that leave the score alone, each against how often the matching wicket falls on this ball, so they rise
# and fall with the danger he is in (his aggression, the ball, the field). Three tiers (MOMENT_TIER):
#   1  "!"    commonplace, out of control: beaten, a swing and a miss, mistimed (Tests: about 13% of balls)
#   2  "!!"   dangerous: an edge that falls short or flies safe, struck on the pad, a mishit into no man's land
#   3  "!!!"  should have been out: a dropped catch, a missed stumping, a plumb lbw turned down, a missed run out
FALSE_SHOT, FALSE_MAX = 8.0, 0.5  # tier 1: per wicket chance in Tests (scaled by format), at most
EDGE = 4.0                        # tier 2: edges that don't go to hand, against edges caught behind
PADS = 3.0                        #         balls into the pads (shouts included), against lbws
NO_MANS = 1.2                     #         mishits that drop safe, against catches in the ring and the deep
DROP_SHARE = 0.33                 # tier 3: catches put down, against those taken (a quarter of the chances once they fall unevenly)
MISSED_STUMPING = 0.3             #         against stumpings
NOT_GIVEN = 0.12                  #         plumb lbws turned down, against lbws given
MISSED_RUN_OUT = 0.5              #         run-out chances missed, against run outs
MOMENT_TIER = {"beaten": 1, "mistimed": 1, "edge": 2, "pads": 2, "lbw shout": 2, "no man's land": 2,
               "dropped": 3, "missed stumping": 3, "not given": 3, "missed run out": 3}
FALSE_TEST_BASE = 0.0176          # a Test's average wicket chance per ball (data.base_cell), the scale for the others


class Spec:
    """The batter's side of one ball: log aggression from the format's home gear (flow.home), the field, fielders
    allowed out and how set he is (0..1)."""
    __slots__ = ("a", "field", "n_out", "g", "free_hit")

    def __init__(self, a: float, field: str, n_out: int, g: float, free_hit: bool = False):
        self.a, self.field, self.n_out, self.g, self.free_hit = a, field or "balanced", n_out, g, free_hit


class Ball:
    """What the batter sees of the delivery."""
    __slots__ = ("kind", "move", "q", "spin")

    def __init__(self, kind="good", move=0.7, q=0.0, spin=False):
        self.kind, self.move, self.q, self.spin = kind, move, q, spin


AVERAGE = Ball()


def read(d, spin: bool) -> Ball:
    """The delivery as a shot sees it: its length class, movement (about 0.7 average) and execution (+ = good)."""
    if d.loose:
        kind = "loose"
    elif d.length == "yorker" or d.variation == "yorker":
        kind = "yorker"
    elif d.length in ("short", "bouncer"):
        kind = "short"
    elif d.length == "full":
        kind = "full"
    else:
        kind = "good"
    move = (d.turn / 3.0 + d.swing / 2.0) / 2 if spin else (d.swing / 2.4 + d.seam / 0.7) / 2
    q = max(-2.0, min(2.0, -(d.r_log - d.s_r) / 0.15))
    return Ball(kind, max(0.0, min(3.0, move)), q, spin)


LOOSE = ("full toss", "long hop", "half volley", "wide of off", "on the pads")


def read_logged(e: dict) -> Ball:
    """The delivery of a logged ball as a shot sees it (read() without the execution, which the log does not keep)."""
    spin = e.get("style") in ("finger", "wrist")
    L, var = e.get("length"), e.get("variation")
    kind = ("loose" if L in LOOSE else "yorker" if L == "yorker" or var == "yorker"
            else "short" if L in ("short", "bouncer") else "full" if L == "full" else "good")
    sw, se, tu = e.get("swing") or 0.0, e.get("seam") or 0.0, e.get("turn") or 0.0
    move = (tu / 3.0 + sw / 2.0) / 2 if spin else (sw / 2.4 + se / 0.7) / 2
    return Ball(kind, round(max(0.0, min(3.0, move)), 1), 0.0, spin)


def _mix(s: Spec, b: Ball, l: dict) -> list:
    ad = max(0.0, 1 - max(0.0, s.a) / ADAPT)
    fm = [x * ad for x in FIELD_MIX.get(s.field, FIELD_MIX["balanced"])]
    loose, york, short = b.kind == "loose", b.kind == "yorker", b.kind == "short" and not b.spin
    k = 5 - s.n_out
    z = (0.9 - 3.5 * s.a + 0.9 * (1 - s.g) + 0.25 * b.q - 0.9 * loose + 0.4 * york + fm[0],
         0.8 + 0.8 * l.get("rotation", 0.0) + fm[1],
         2.0 * s.a + 0.6 * loose + 0.4 * l.get("tempo", 0.0) - 0.3 * york + fm[2],
         -1.4 + 3.0 * s.a + 0.5 * loose + 0.8 * l.get("power", 0.0) + 0.06 * k + 0.3 * short + fm[3])
    m = max(z)
    e = [math.exp(x - m) for x in z]
    t = sum(e)
    return [x / t for x in e]


def _risk(s: Spec, b: Ball) -> list:
    fr = FIELD_RISK.get(s.field, FIELD_RISK["balanced"])
    mv = max(0.6, min(1.8, 1 + 0.4 * (b.move - 0.7) + 0.1 * b.q))
    k = 5 - s.n_out
    out = []
    for i, base in enumerate(SHOT_RISK):
        x = base * fr[i]
        if i in (0, 2):
            x *= mv
        if i == 3:
            x *= max(0.5, 1 + CIRCLE_LOFT * k) * (1.3 if b.kind == "short" else 1.0)
        if i == 0 and b.kind == "yorker":
            x *= 1.4
        if b.kind == "loose":
            x *= 0.6
        out.append(x)
    return out


def _runs(shot: str, s: Spec, b: Ball, l: dict) -> list:
    base, fr, lr = SHOT_RUNS[shot], FIELD_RUNS.get(s.field, FIELD_RUNS["balanced"]), LENGTH_RUNS[b.kind]
    k = 5 - s.n_out
    c0, c1, c2, c4, c6 = (max(0.2, 1 + x * k) for x in CIRCLE_RUNS)
    circ = (c0, c1, c2, c2, c4, c6)
    pw = l.get("power", 0.0)
    bat = (1.0, math.exp(0.5 * l.get("rotation", 0.0)), 1.0, 1.0, math.exp(0.5 * pw), math.exp(1.5 * pw))
    w = [base[i] * fr[i] * lr[i] * circ[i] * bat[i] for i in range(6)]
    t = sum(w)
    return [x / t for x in w]


class Profile:
    """One ball against one field: shot mix, risk per shot, runs per shot."""
    __slots__ = ("mix", "risk", "runs", "H", "E")

    def __init__(self, s: Spec, b: Ball, l: dict):
        self.mix, self.risk = _mix(s, b, l), _risk(s, b)
        self.runs = [_runs(sh, s, b, l) for sh in SHOTS]
        self.H = sum(m * r for m, r in zip(self.mix, self.risk))
        self.E = sum(m * sum(r * p for r, p in zip(RUNS, rs)) for m, rs in zip(self.mix, self.runs))


def field_effect(s: Spec, b: Ball, l: dict, fmt: str = "t20") -> tuple:
    """(wicket factor, runs factor, profile) of the field and the circle against the standard field, at this
    aggression and ball (multi-day: no circle)."""
    p = Profile(s, b, l)
    cw, cr = CAL.get(fmt, (1.0, 1.0))
    n_ref = max(s.n_out, CIRCLE_REF)
    if s.field == REF_FIELD and s.n_out == n_ref:
        return cw, cr, p
    p0 = Profile(Spec(s.a, REF_FIELD, n_ref, s.g, s.free_hit), b, l)
    return cw * p.H / p0.H, cr * p.E / p0.E, p


def shape(p: Profile, pw: float) -> tuple[list, list]:
    """(runs distribution of the balls he survives, each shot's share of them): riskier shots survive less often."""
    k = pw / p.H if p.H > 0 else 0.0
    surv = [m * max(0.0, 1 - k * r) for m, r in zip(p.mix, p.risk)]
    q = [sum(sv * rs[j] for sv, rs in zip(surv, p.runs)) for j in range(6)]
    t = sum(q) or 1.0
    return [x / t for x in q], surv


def split(w: list, s: Spec, b: Ball, fmt: str) -> list:
    """The chances of each result (RUNS) before tilt() fits them to the ball's expected runs: the engine's at the home
    gear (w: ball.dist, real overs' shape at those runs with this circle, as in the AI's matches), more ones and twos
    the more he digs in (WORK), and the field and the delivery (FIELD_RUNS, LENGTH_RUNS). Simple on purpose: taking
    the shape from the shots made every ball a dot or a boundary."""
    fr, lr = FIELD_RUNS.get(s.field, FIELD_RUNS["balanced"]), LENGTH_RUNS[b.kind]
    wk = math.exp(WORK * max(0.0, -s.a))
    m = (1.0, wk, wk, wk, 1.0, 1.0)
    return [x * fr[i] * lr[i] * m[i] for i, x in enumerate(w)]


def tilt(q: list, target: float) -> list:
    """q reweighted by (1 + runs)^theta so that its mean is target: the shot model's relative chances, the
    engine's expected runs."""
    th = 0.0
    for _ in range(12):                              # Newton: the mean rises with theta at the covariance
        w = [x * math.exp(th * v) for x, v in zip(q, LOG_RUNS)]
        t = sum(w)
        m = sum(x * r for x, r in zip(w, RUNS)) / t
        if abs(m - target) < 1e-6:
            break
        ml = sum(x * v for x, v in zip(w, LOG_RUNS)) / t
        cov = sum(x * r * v for x, r, v in zip(w, RUNS, LOG_RUNS)) / t - m * ml
        if cov <= 1e-9:
            break
        th = max(-6.0, min(6.0, th + (target - m) / cov))
    return [x / t for x in w]


def running(q: list) -> float:
    """How much running a distribution of runs asks for (twos and threes are riskier than singles)."""
    return q[1] + 2.5 * q[2] + 4 * q[3]


def run_out_factor(s: Spec, q: list, ref: float) -> float:
    """Run-out chance against the engine's base rate: his running, the field (a ring's direct hits), his hurry."""
    return RO_SCALE * running(q) / ref * FIELD_RO.get(s.field, 1.0) * math.exp(0.5 * max(0.0, s.a))


# ── how he got out, and the moments that leave the score alone ─────────────────────────────────────────────

MODES = {  # bowled, lbw, behind (keeper / slips), ring, caught and bowled, deep, stumped
    "defend": (0.35, 0.35, 0.30, 0.0, 0.0, 0.0, 0.0),
    "work": (0.15, 0.25, 0.0, 0.45, 0.15, 0.0, 0.0),
    "drive": (0.25, 0.10, 0.35, 0.30, 0.0, 0.0, 0.0),
    "loft": (0.03, 0.0, 0.05, 0.15, 0.0, 0.72, 0.05),
}


def wicket_shot(rng, p: Profile) -> str:
    return rng.choices(SHOTS, [m * r for m, r in zip(p.mix, p.risk)])[0]


def mode_weights(shot: str, spin: bool, d, field: str, keeper: bool = True) -> tuple:
    """Weights of the ways a wicket off this shot comes (MODES order), for this delivery and field."""
    bo, lb, be, ri, cb, de, st = MODES[shot]
    if d.length in ("yorker", "full", "half volley") or d.variation in ("yorker", "arm ball", "flipper", "slower"):
        bo, lb = bo * 1.8, lb * 1.6
    if d.length in ("short", "bouncer", "long hop"):
        be, ri, de, bo, lb = be * 1.5, ri * 1.5, de * 1.3, bo * 0.4, lb * 0.3
    if d.swing > 2.0 or d.seam > 1.0:
        lb *= 1.3
    if field == "close":
        be *= 1.4
    elif field == "spread":
        de *= 1.3
    if not spin or not keeper:
        st = 0.0
    elif d.turn > 3.5 or d.variation in ("googly", "carrom"):
        st *= 1.5
    if not keeper and be > 0:
        ri += be * 0.5
        be *= 0.5
    return bo, lb, be, ri, cb, de, st


def dismissal(rng, shot: str, bw, d, field: str, fielders: list, keeper) -> tuple[str, str]:
    """(scorecard text, where: bowled / lbw / behind / ring / cb / deep / stumped) of a bowler's wicket off this shot."""
    wts = mode_weights(shot, bw.spin, d, field, keeper is not None)
    where = rng.choices(("bowled", "lbw", "behind", "ring", "cb", "deep", "stumped"), wts)[0]
    if where == "bowled":
        return f"b {bw.name}", where
    if where == "lbw":
        return f"lbw b {bw.name}", where
    if where == "stumped":
        return f"st {keeper.name} b {bw.name}", where
    if where == "cb":
        return f"c & b {bw.name}", where
    others = [x for x in fielders if x is not bw and x is not keeper] or [bw]
    if where == "behind":
        if keeper is not None and rng.random() < (0.45 if field == "close" else 0.65):
            return f"c {keeper.name} b {bw.name}", where
        return f"c {rng.choice(others).name} b {bw.name}", where
    return f"c {rng.choice(others).name} b {bw.name}", where


def moment(rng, p: Profile, surv: list, q: list, runs: int, pw: float, pro: float, pw_base: float, spin: bool, d,
           field: str) -> tuple[str | None, str]:
    """(moment, shot) of a ball he survived, and the shot he played (MOMENT_TIER above). Each moment's chance per
    ball is its ratio times the matching wicket's chance on this ball, given out on the balls whose result fits it."""
    j = RUNS.index(runs)
    w = [sv * rs[j] for sv, rs in zip(surv, p.runs)]
    shot = rng.choices(SHOTS, w)[0] if sum(w) > 0 else "defend"
    if pw <= 0:
        return None, shot
    live = max(0.3, 1 - pw - pro)                    # per ball bowled, though only a ball he survives can have one
    mw = [m * r for m, r in zip(p.mix, p.risk)]
    t = sum(mw) or 1.0
    share = [0.0] * 7                                # how this ball's wickets would come (MODES order)
    for wi, sh in zip(mw, SHOTS):
        x = mode_weights(sh, spin, d, field)
        for k in range(7):
            share[k] += wi / t * x[k] / sum(x)
    dot, low, run = q[0], q[0] + q[1] + q[2], q[1] + q[2] + q[3]
    cands = (  # (moment, chance per ball, share of balls it may come on, fits this result)
        ("dropped", DROP_SHARE * pw * (share[2] + share[3] + share[4] + share[5]), low, runs <= 2),
        ("missed stumping", MISSED_STUMPING * pw * share[6], dot, runs == 0),
        ("not given", NOT_GIVEN * pw * share[1], dot, runs == 0),
        ("missed run out", MISSED_RUN_OUT * pro, run, 1 <= runs <= 3),
        ("edge", EDGE * pw * share[2], 1 - q[5], runs != 6),
        ("pads", PADS * pw * share[1], dot, runs == 0),
        ("no man's land", NO_MANS * pw * (share[3] + share[5]), low, runs <= 2),
    )
    r = rng.random()
    for name, chance, room, fits in cands:
        if fits:
            c = min(0.5, chance / live / max(1e-6, room))
            if r < c:
                return name, shot
            r -= c
    if r < min(FALSE_MAX, FALSE_SHOT * pw * FALSE_TEST_BASE / pw_base):
        return ("beaten" if runs == 0 else "mistimed"), shot
    return None, shot
