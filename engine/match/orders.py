"""
The captain's on-field orders and what they are worth: batting aggression, field settings (with the format's
fielding restrictions), the AI captain's field, and projections for the match screen. Used only when a manager
captains a match, so the AI's matches are unchanged.

Aggression a (log intent from level 5) is a gear (flow.gear, the same in every match): the high gears buy runs,
more so for a batter with Attack, at a price that rises the harder he goes, the low gears balls per dismissal, more
so for one with Defense. How set he is and the bowler act on the ball, not on what a gear costs.

A field works shot by shot (shot.py): what the batter tries against it and what each shot brings.

Projections are about the player being directed, from where he is now: a batter's skills as his captain knows
them, his settled meter and tiredness, at each aggression against the field set for him; a bowler's skills,
stamina, rhythm and what his attributes do at this stage of the innings, with each field against an average
batter in his normal game. The opposition and the pitch are left out (an average bowler, batter and pitch).
"""
from __future__ import annotations

import math
from functools import lru_cache

from .ball import dist
from .delivery import FAST_KMH, FAST_SPAN
from . import flow as F
from . import shot as S
from .data import base_cell

FIELDS = {
    "balanced": ("Balanced", "The standard field: no gaps to aim at, no extra chances."),
    "spread": ("Spread", "Boundary riders out: singles for the taking, fours hard to find. Fewer wickets, unless "
                         "he tries to clear them: a lofted shot is caught in the deep."),
    "ring": ("Ring", "Saving the single: twos all but gone, singles hard work, dots build pressure. A ball "
                     "through or over the ring goes for four."),
    "close": ("Close catchers", "Slips, gully and bat-pad: edges and the defensive push are caught (most against a "
                                "new batter), but the gaps leak boundaries."),
    "off": ("Off side", "Stacked off side, bowl outside off: suits swing and tight, defensive bowling."),
    "leg": ("Leg side", "Packed leg side for the short ball and the attacking line: suits bounce and wicket-takers."),
}
FIELD_ORDER = ("balanced", "spread", "ring", "close", "off", "leg")
SYN_W, SYN_S = 0.14, 0.04       # a field that suits the bowler: more wickets, fewer runs (and the reverse)
# style_fit: pace by speed (FAST_KMH +- FAST_SPAN: medium .. express) up to 2 x STYLE_PACE towards leg or off; spin
# STYLE_TURN for the side the ball turns to, -STYLE_AGAINST for the other
STYLE_PACE, STYLE_TURN, STYLE_AGAINST = 0.25, 0.5, 0.3
LEG_WIDES = 1.25                # limited overs: a leg-side line gives away wides
WKT_RUNS = {"t20": (10.0, 9.0, 4.0), "odi": (20.0, 16.0, 6.0), "test": (30.0, 30.0, 30.0)}   # AI: a wicket in runs, by phase


def fielders_out(rules: dict, limited: bool, balls: int, over_eq: int) -> int:
    """Fielders allowed outside the circle on this ball (multi-day: no limit that matters)."""
    if not limited:
        return 6
    if balls < (rules.get("powerplay_balls") or 0):
        return rules.get("fielders_outside_circle_powerplay") or 2
    n = rules.get("fielders_outside_circle") or 5
    if rules["skill_format"] == "odi" and over_eq >= 40:
        n = rules.get("fielders_outside_circle_death") or 5
    return n


def field_allowed(key: str, rules: dict, limited: bool, balls: int, over_eq: int) -> str | None:
    """None if the field may be set now, else why not."""
    if key == "spread" and fielders_out(rules, limited, balls, over_eq) < 4:
        return "Powerplay: only 2 fielders may be outside the circle"
    return None


def turns_away(bw, bat) -> bool | None:
    """A spinner's stock ball against this batter: True turning away from the bat (off-spin and left-arm wrist spin
    to a left-hander, left-arm orthodox and leg-spin to a right-hander), False into him, None if not a spinner or
    his hand is unknown."""
    hand = getattr(bat, "hand", None)
    if bw is None or bw.kind not in ("finger", "wrist") or hand not in ("right", "left"):
        return None
    away_from_right = (bw.arm == "left") == (bw.kind == "finger")
    return away_from_right == (hand == "right")


def style_fit(bw, key: str, bat=None) -> float:
    """What his style says of an off or leg field. Pace: the quicker he is, the more a leg-side field for the short
    ball and the attacking line suits him; the slower (swing, seam, medium pace), the more an off-side field for the
    channel outside off. Spin: the field on the side the ball turns to (off when it turns away from this batter,
    with catchers waiting for the edge; leg when it turns in, for the bat-pad and the sweep)."""
    if bw.kind == "pace":
        k = max(-1.0, min(1.0, (bw.speed - FAST_KMH) / FAST_SPAN))
        return STYLE_PACE * (1 + k) if key == "leg" else STYLE_PACE * (1 - k)
    away = turns_away(bw, bat)
    if away is None:
        return 0.0
    return (STYLE_TURN if (key == "off") == away else -STYLE_AGAINST)


def synergy(bw, key: str, bat=None) -> float:
    """-1..1: how well a field suits this bowler to this batter, as his captain knows him (off: Swing / Flight and a
    tight line; leg: Bounce / Turn and wicket-taking), plus his style (style_fit)."""
    if key not in ("off", "leg") or bw is None or not bw.bowler:
        return 0.0
    kl, dev = bw.kl, bw.kdev
    if key == "off":
        x = 2.5 * dev[0] + 1.5 * (kl["control"] - kl["attack"])
    else:
        x = 2.5 * dev[1] + 1.5 * (kl["attack"] - kl["control"])
    return max(-1.0, min(1.0, x + style_fit(bw, key, bat)))


def combine(*mods) -> tuple | None:
    ms = [m for m in mods if m]
    if not ms:
        return None
    return tuple(sum(x) for x in zip(*ms))


def _ro_ref(c) -> float:
    rd = c["runs_dist"]
    t = sum(rd)
    return S.running([x / t for x in rd])


def _lkey(l: dict) -> tuple:
    return tuple(sorted((k, round(v, 4)) for k, v in l.items()))


def ball_value(fmt: str, l: dict, a: float, field: str, n_out: int, g: float, so: float = 1.0, sr: float = 1.0,
               w_log: float = 0.0, r_log: float = 0.0) -> tuple[float, float, float]:
    """(P(dismissal), E(runs | not out), P(run out)) of one ball under average conditions: batter skills l (log),
    aggression a, the field, fielders out, settled 0..1; so / sr his settled and tiredness multipliers; w_log /
    r_log the bowler's side (attack, control, stamina, rhythm, attributes, the field's fit to him). Cached: the
    page and the AI captain ask the same questions often."""
    return _ball_value(fmt, _lkey(l), round(a, 3), field, n_out, round(g, 2), round(so, 3), round(sr, 3),
                       round(w_log, 3), round(r_log, 3))


@lru_cache(maxsize=50000)
def _ball_value(fmt, lk, a, field, n_out, g, so, sr, w_log, r_log):
    l = dict(lk)
    c = base_cell(fmt)
    gw, gr = F.gear(l, a, fmt)                 # the circle acts through the shot (field_effect), as in ball._play_shot
    sp = S.Spec(a - F.home(fmt), field, n_out, g)
    fwk, frn, prof = S.field_effect(sp, S.AVERAGE, l, fmt)
    pw = c["p_bowler_wicket"] * math.exp(gw + w_log - l.get("defense", 0.0)) * so * fwk
    pw = min(0.6, pw)
    _, er, _, _ = dist(c["runs_dist"], sr * math.exp(gr + r_log) * c.get("run_scale", 1.0),
                       math.exp(l.get("tempo", 0.0)), math.exp(l.get("rotation", 0.0)), math.exp(l.get("power", 0.0)))
    q, _ = S.shape(prof, pw)
    q = S.tilt(q, er * frn)
    pro = c["p_run_out"] * S.run_out_factor(sp, q, _ro_ref(c))
    return pw, er * frn, pro


def seen_odds(fmt: str, l: dict, a: float, field: str, n_out: int, g: float, ball, shot: str, runs: int,
              out: bool) -> float:
    """Chance, for a batter at aggression a, of what the fielding side saw on one ball: the shot he played and
    the runs it brought (or that it got him out), as the engine makes them (shot.py)."""
    outs, table = _seen_table(fmt, _lkey(l), round(a, 3), field, n_out, round(g, 2), ball.kind, ball.move, ball.spin)
    k = S.SHOTS.index(shot)
    return outs[k] if out else table[S.RUNS.index(runs) if runs in S.RUNS else 1][k]


@lru_cache(maxsize=50000)
def _seen_table(fmt, lk, a, field, n_out, g, kind, move, spin):
    """(chance of being out off each shot, chance of each (runs, shot)) for one kind of ball, as seen_odds reads it."""
    l = dict(lk)
    pw, er, _ = ball_value(fmt, l, a, field, n_out, g)
    prof = S.Profile(S.Spec(a - F.home(fmt), field, n_out, g), S.Ball(kind, move, 0.0, spin), l)
    w = [m * r for m, r in zip(prof.mix, prof.risk)]
    outs = tuple(pw * x / sum(w) for x in w)
    q, surv = S.shape(prof, pw)
    q = S.tilt(q, er)
    table = []
    for j in range(len(S.RUNS)):
        x = [sv * rs[j] for sv, rs in zip(surv, prof.runs)]
        t = sum(x)
        table.append(tuple((1 - pw) * q[j] * (xi / t if t > 0 else 0.25) for xi in x))
    return outs, tuple(table)


def ai_field(fmt: str, bw, bat, a: float, n_out: int, g: float, phase: int, why_not) -> str:
    """The AI captain's field for this bowler to this batter: the one that costs least, runs against wickets
    (a wicket worth WKT_RUNS by the phase), given how hard the batter is going; off / leg only for a bowler they
    suit. why_not(key): None if the field may be set now."""
    v = WKT_RUNS.get(fmt, WKT_RUNS["t20"])[phase]
    best, cost = "balanced", None
    for key in FIELD_ORDER:
        syn = synergy(bw, key, bat)
        if why_not(key) or (key in ("off", "leg") and syn <= 0.25):
            continue
        pw, er, pro = ball_value(fmt, bat.kl, a, key, n_out, g, w_log=SYN_W * syn, r_log=-SYN_S * syn)
        x = (1 - pw - pro) * er - v * (pw + pro)
        if cost is None or x < cost - 1e-4:
            best, cost = key, x
    return best


# ── projections ────────────────────────────────────────────────────────────────────────────────────────────

THREAT_FADE = 12.0              # projections: balls over which the bowler on now gives way to an average one


def ball_now(bat, fmt: str, a: float, field: str = "balanced", n_out: int = 5, g: float | None = None,
             bfat: float = 0.0, thr: float = 0.0) -> dict:
    """Strike rate, balls per dismissal and average (the two together) of this batter (as his captain knows him) in
    gear a on this very ball, on average: his confidence and tiredness now, against this field and circle, and the
    bowler on as he is now (thr, tactics.threat: his quality in these conditions, tiredness and rhythm against the
    batter's read; on the ball, split evenly between wickets and runs)."""
    g = F.settle_mean(fmt) if g is None else g
    so, sr = F.settle_mult(fmt, g, F.settle_weight(bat.kl))
    pw, er, pro = ball_value(fmt, bat.kl, a, field, n_out, g, so * math.exp(bfat), sr * math.exp(-bfat),
                             0.5 * thr, -0.5 * thr)
    q = min(0.95, pw + pro)
    return dict(sr=round(100 * (1 - q) * er, 1), bpd=round(1 / q, 1), avg=round((1 - q) * er / q, 1))


def batter_projection(bat, fmt: str, a: float, field: str = "balanced", n_out: int = 5, settle: float = 0.0,
                      faced: int = 0, bfat: float = 0.0, thr: float = 0.0, runs0: float = 0.0) -> dict:
    """Average (runs from here until he is out), strike rate and balls per dismissal of this batter (as his captain
    knows him) at aggression a against this field, from his confidence (settle: balls, runs0: his score) and
    tiredness now: against the bowler on now (thr, split evenly between wickets and runs, fading over THREAT_FADE
    balls), then an average bowler, on an average pitch."""
    from .tactics import bat_drain
    c, n = base_cell(fmt), 120
    S_, runs, balls, cache = 1.0, 0.0, 0.0, {}
    bal, score = settle, runs0                       # his balls of confidence and his score while he is still in
    for k in range(n + 1):
        gv = F.settled(fmt, bal, score)
        so, sr = F.settle_mult(fmt, gv, F.settle_weight(bat.kl))
        g = round(20 * gv) / 20
        t = round(thr * math.exp(-k / THREAT_FADE), 2) if k < 3 * THREAT_FADE else 0.0
        if (g, t) not in cache:
            cache[(g, t)] = ball_value(fmt, bat.kl, a, field, n_out, g, w_log=0.5 * t, r_log=-0.5 * t)
        pw, er, pro = cache[(g, t)]
        pw = min(0.6, pw * so * math.exp(bfat))
        er *= sr * math.exp(-bfat)
        q = min(0.95, pw + pro)
        bal += 1
        score += er
        if k < n:
            balls += S_
            runs += S_ * (1 - q) * er
            S_ *= 1 - q
            bfat += bat_drain(bat, fmt, faced + k + 1)
        else:                                          # settled: the same every ball from here
            balls += S_ / q
            runs += S_ * (1 - q) * er / q
    return dict(avg=round(runs, 1), sr=round(100 * runs / balls, 1), bpd=round(balls, 1))


def bowler_projection(bw, fmt: str, field: str = "balanced", n_out: int = 5, tire: float = 1.0, k: int = 1,
                      ctx=None, bat=None) -> dict:
    """Economy, strike rate and average of this bowler (as his captain knows him) with this field: as tired as he
    is, in the k-th over of his spell, with what his attributes do at this stage of the innings (ctx), against an
    average batter in his normal game on an average pitch (bat: the batter on strike, for the field's fit to the
    side a spinner turns the ball to)."""
    from .delivery import attribute_effect
    sw, sr_ = attribute_effect(bw, ctx, known=True) if ctx is not None else (0.0, 0.0)
    rh = F.rhythm(k)
    syn = synergy(bw, field, bat)
    w_log = bw.kl["attack"] + math.log(tire) + sw + rh + SYN_W * syn
    r_log = sr_ - rh - bw.kl["control"] - math.log(tire) - SYN_S * syn
    pw, er, pro = ball_value(fmt, {}, 0.0, field, n_out, 0.75, w_log=w_log, r_log=r_log)
    econ = 6 * (1 - pw - pro) * er
    return dict(econ=round(econ, 2), sr=round(1 / pw, 1), avg=round(econ / (6 * pw), 1))
