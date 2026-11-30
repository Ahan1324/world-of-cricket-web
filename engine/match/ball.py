"""
Outcome of a legal ball, given the delivery, and the evidence it leaves.

Per legal ball (base rates: the over's / innings x ball-age cell; factors 1.0 = format average):
    P(bowler wicket) = base x attack x delivery x tiredness / DEFENSE x settled_out x matchup^-1/2
                       x the gear's risk (flow.gear) x pitch help x familiarity
    P(run out)       = base x intent
    runs | not out     mean = base x ATTACK (tempo) x settled_run x matchup^1/2 / control x delivery
                       x the gear's scoring x pitch economy x familiarity; POWER sets the boundary share, ROTATION the dots
    matchup          = the batter's vs pace / vs spin relative to his own average of the two, times his
                       New ball skill (weighted to the first balls of the new ball), emphasised where the
                       pitch helps that type and (pace) by the bowler's speed
    hand             = the bowler's kind (arm, pace / finger / wrist) against the batter's hand (data.hand_matchup,
                       fitted on real careers): spin turning away from the bat goes for fewer runs (off-spin to
                       left-handers, left-arm orthodox and leg-spin to right-handers), right-arm pace takes more
                       wickets against right-handers; spin's emphasised where the pitch turns. Like the matchup it is
                       the batter's, so the bowler's evidence is read with it and the neutral batter's without
The delivery carries the bowler's attributes for that moment (delivery.py) and the luck of the ball.

Evidence: every legal ball records what a NEUTRAL batter would have expected facing this delivery and
what a neutral bowler would have expected against this batter (with this bowler's expected attribute
effects, without his ball-to-ball luck), so simulated seasons are measured as the ingestion measures
real ball-by-ball data.
"""
from __future__ import annotations

import math
from functools import lru_cache

from . import shot as S
from .data import PP_OVERS, RUNS, base_cell, hand_matchup, neutral, result_shape, ring_weight
from .delivery import NEWBALL_BAT_WIN, Delivery, newball_weight
from .flow import GEAR_GRID, gear, home


def dist(d, scale, tempo, rot, pw, field=None):
    """
    Runs off a ball the batter survives, so that each batting skill is realised as the ingestion measures it:
      shape      the context's (base mean x context scale): limited overs (field given: the format and
                 data.ring_weight of the field) what real overs at those runs per ball with that field look like (data.result_shape), so
                 going harder costs singles more than dots and brings twos and boundaries, and the powerplay ring
                 has its own dots and fours; multi-day the base's, its dots falling and boundary runs rising with
                 the context scale
      dots       odds / ROTATION;  boundaries x POWER;  all runs x ATTACK (tempo), the ones to threes making up
                 the rest; limited overs only within BAND of the shape's runs a ball there, beyond which they trade
                 with the dots (a busy batter without the shots runs more; a hitter without the tempo swings and
                 misses), so skills that disagree never turn a third of the balls into twos
    -> (weights 0,1,2,3,4,6; E[runs]; P(dot); E[boundary runs])
    """
    tot0 = d[0] + d[1] + d[2] + d[3] + d[4] + d[5]
    p0, p1, p2, p3, p4, p6 = (x / tot0 for x in d)
    mean0 = p1 + 2 * p2 + 3 * p3 + 4 * p4 + 6 * p6
    if field is not None:
        return _lo_dist(mean0 * scale, tempo, field, rot, pw)
    bd0 = 4 * p4 + 6 * p6
    pd_ctx = min(0.95, max(0.05, 1 - (1 - p0) * scale))
    odds = pd_ctx / (1 - pd_ctx) / rot
    pdot = odds / (1 + odds)
    bd = bd0 * scale * pw
    q4, q6 = bd * p4 / bd0, bd * p6 / bd0
    if pdot + q4 + q6 > 0.97:
        f = (0.97 - pdot) / (q4 + q6)
        q4, q6 = q4 * f, q6 * f
        bd = 4 * q4 + 6 * q6
    m13 = 1 - pdot - q4 - q6
    r13 = mean0 * scale * tempo - bd
    s13 = p1 + p2 + p3
    base13 = (p1 + 2 * p2 + 3 * p3) / s13
    r = p3 / p2 if p2 > 0 else 0.1
    mu23 = (2 + 3 * r) / (1 + r)
    avg13 = min(mu23 - 1e-3, max(1.0, r13 / m13 if m13 > 1e-6 else base13))
    a1 = (mu23 - avg13) / (mu23 - 1)
    a2, a3 = (1 - a1) / (1 + r), (1 - a1) * r / (1 + r)
    norm = a1 + a2 + a3
    w = (pdot, m13 * a1 / norm, m13 * a2 / norm, m13 * a3 / norm, q4, q6)
    er = w[1] + 2 * w[2] + 3 * w[3] + 4 * q4 + 6 * q6
    return w, er, pdot, 4 * q4 + 6 * q6


# Limited overs: a batter's Tempo (all his runs), Rotation (dots) and Power (boundaries) are rated each on its own
# evidence and seldom agree ball by ball (taken as given, Rotation and Power leave his ones to threes 0.4-0.8 runs a
# ball off what real overs give them, SD across the full members' batters); the old engine put the difference in twos
# and threes, a third of some batters' balls. Here Rotation moves the dots and pays for their runs with
# the boundaries, as real batters do at the same strike rate (he nurdles); Power moves the boundaries. What Tempo's runs
# and Power's leave over goes to the ones to threes, up to BAND a ball, then SHARE_DOTS of it through the dots and the
# rest through the boundaries (so a quicker scorer has fewer dots and more boundaries, a hitter without the tempo more
# dots). Tempo and Power go together in real batters, so the rest is small and each skill is realised about as rated.
BAND = 0.04
SHARE_DOTS = 0.35
# Real overs' shapes are mixtures of balls that differ (new and set batters, loose balls, the bowler's execution); read
# ball by ball they average to more dots than the over had, so the dots' odds are brought back per format and field
# (ring, out), fitted with tools/flow_report.py against real internationals, and paid for as Rotation is.
DOT_CAL = {"t20": (0.8, 0.86), "odi": (0.94, 0.94)}
DOTS = (0.4, 1.8)              # the dots stay within these multiples of the shape's
BOUNDS = (0.25, 3.0)           # and the boundaries within these


@lru_cache(maxsize=200000)
def _lo_dist_c(ctx: float, tempo: float, fmt: str, ring: float, rot: float, pw: float):
    s0, s1, s2, s3, s4, s6 = result_shape(round(ctx, 3), ring)
    cr, co = DOT_CAL.get(fmt, (1.0, 1.0))
    o0 = s0 / (1 - s0) * (cr ** ring * co ** (1 - ring))
    d0 = o0 / (1 + o0)                                 # the context's dots, calibrated as a Rotation of its own
    own = (s1 + 2 * s2 + 3 * s3) / max(1e-9, s1 + s2 + s3)
    target = ctx * tempo
    per = 4 * s4 + 6 * s6 - own * (s4 + s6)            # runs one more unit of the boundary scale brings
    o1 = o0 / rot
    pdot = o1 / (1 + o1)
    b = pw - (s0 - pdot) * own / per                   # Rotation's runs (and the calibration's) paid for with boundaries
    lo, hi = DOTS[0] * d0, min(0.9, DOTS[1] * d0)
    pdot, b = min(hi, max(lo, pdot)), min(BOUNDS[1], max(BOUNDS[0], b))
    q4, q6 = s4 * b, s6 * b
    m13 = max(1e-6, 1 - pdot - q4 - q6)
    rest = target - own * m13 - 4 * q4 - 6 * q6        # Tempo's runs less Power's (and what the bounds held back)
    avg13 = own + max(-BAND, min(BAND, rest / m13))
    rest -= (avg13 - own) * m13
    if abs(rest) > 1e-9:
        pdot = min(hi, max(lo, pdot - SHARE_DOTS * rest / avg13))
        rest = target - avg13 * (1 - pdot - q4 - q6) - 4 * q4 - 6 * q6
        per_b = 4 * s4 + 6 * s6 - avg13 * (s4 + s6)
        b2 = min(BOUNDS[1], max(BOUNDS[0], b + rest / per_b))
        q4, q6 = s4 * b2, s6 * b2
        if pdot + q4 + q6 > 0.97:
            f = (0.97 - pdot) / (q4 + q6)
            q4, q6 = q4 * f, q6 * f
        m13 = max(0.0, 1 - pdot - q4 - q6)
    r = s3 / s2 if s2 > 0 else 0.05
    mu23 = (2 + 3 * r) / (1 + r)
    avg13 = min(mu23 - 1e-3, max(1.0, avg13))
    a1 = (mu23 - avg13) / (mu23 - 1)
    a2, a3 = (1 - a1) / (1 + r), (1 - a1) * r / (1 + r)
    w = [pdot, m13 * a1, m13 * a2, m13 * a3, q4, q6]
    if abs(w[1] + 2 * w[2] + 3 * w[3] + 4 * q4 + 6 * q6 - target) > 1e-4:   # out of reach: tilt every result
        w = S.tilt(w, target)
    er = w[1] + 2 * w[2] + 3 * w[3] + 4 * w[4] + 6 * w[5]
    return tuple(w), er, w[0], 4 * w[4] + 6 * w[5]


def _lo_dist(ctx, tempo, field, rot, pw):
    return _lo_dist_c(round(ctx, 4), round(tempo, 3), field[0], round(field[1], 2), round(rot, 3), round(pw, 3))


def field_of(B) -> tuple | None:
    """The ball's field for dist(): (format, ring weight) in limited overs, None multi-day."""
    return (B.fmt, ring_weight(B.n_out)) if B.fmt in PP_OVERS else None


RUN_X0, RUN_DX, RUN_N = -1.5, 0.05, 81     # log scoring multipliers the realised-runs table covers


@lru_cache(maxsize=4)
def _run_curve(fmt: str) -> tuple:
    rd, rs = base_cell(fmt)["runs_dist"], base_cell(fmt).get("run_scale", 1.0)
    rg = (fmt, 0.0) if fmt in PP_OVERS else None
    e1 = dist(rd, rs, 1.0, 1.0, 1.0, rg)[1]
    return tuple(math.log(dist(rd, rs * math.exp(RUN_X0 + RUN_DX * i), 1.0, 1.0, 1.0, rg)[1] / e1) for i in range(RUN_N))


def realised(fmt: str, x: float) -> float:
    """Log runs a ball really brings for a log scoring multiplier x on the format's average ball (dist): about x,
    less and less as the dots and the ones to threes run out."""
    t = _run_curve(fmt)
    u = min(RUN_N - 1.0, max(0.0, (x - RUN_X0) / RUN_DX))
    i = min(RUN_N - 2, int(u))
    return t[i] + (t[i + 1] - t[i]) * (u - i)


@lru_cache(maxsize=20000)
def _best(fmt: str, tempo: float, power: float, defense: float) -> float:
    l = dict(tempo=tempo, power=power, defense=defense)
    return max(GEAR_GRID, key=lambda a: (lambda w, r: realised(fmt, tempo + r) - w)(*gear(l, a, fmt)))


def best_gear(l: dict, fmt: str) -> float:
    """The gear with his best average (log intent from level 5) for his skills: the gear curve (flow.gear) with the
    runs a ball can really bring."""
    return _best(fmt, round(l.get("tempo", 0.0), 3), round(l.get("power", 0.0), 3), round(l.get("defense", 0.0), 3))


def matchup(bat, bw, d: Delivery, ctx, help_: float) -> float:
    """The batter's relative weakness against this ball (> 1 = he is better than his average here)."""
    b = bat.f
    ref = (b["vs_pace"] * b["vs_spin"]) ** 0.5
    m = (b["vs_spin"] if bw.spin else b["vs_pace"]) / ref
    m *= (b["new_ball"] / ref) ** newball_weight(ctx)
    emph = max(0.5, min(1.6, 1 + 2 * (help_ - 1)))
    if not bw.spin:
        emph *= max(0.8, min(1.25, (d.speed / 135.0) ** 1.5))
    return m ** emph


def hand_effect(bat, bw, fmt: str, help_: float = 1.0) -> tuple[float, float]:
    """(log wickets, log runs) of this bowler's kind against this batter's hand (data.hand_matchup); a spinner's
    turn, away or in, counts more where the pitch helps spin."""
    if not bw.bowler:
        return 0.0, 0.0
    hw, hr = hand_matchup(fmt, bw.arm, bw.kind, getattr(bat, "hand", None))
    if bw.spin:
        e = max(0.5, min(1.6, 1 + 2 * (help_ - 1)))
        hw, hr = hw * e, hr * e
    return hw, hr


class Ball:
    """Everything one legal ball needs besides the two players and the delivery."""
    __slots__ = ("cell", "so", "sr", "intent", "help", "econ", "tire", "fmt", "phase", "late", "early", "free_hit", "mod",
                 "shot", "detail", "n_out")

    def __init__(self, cell, so, sr, intent, help_, econ, tire, fmt, phase, late, early, free_hit=False, mod=None, shot=None, n_out=5):
        self.cell, self.so, self.sr, self.intent = cell, so, sr, intent
        self.help, self.econ, self.tire, self.fmt = help_, econ, tire, fmt
        self.phase, self.late, self.early, self.free_hit = phase, late, early, free_hit
        self.mod = mod          # captain's orders (orders.py): log (wickets, scale, runs, rotation, power), or None
        self.shot = shot        # a captain's match: the batter's side of the ball (shot.Spec); play then goes shot by shot
        self.detail = None      # ... and leaves the shot, the moment and the profile here
        self.n_out = n_out      # fielders allowed outside the circle (flow.gear: going over the top)


def _rates(cell, so, sr, i15, intent, help_, econ, tire, fw, fb, w_attack, w_shift, control, r_shift, defense, m):
    pw = cell["p_bowler_wicket"] * w_attack * math.exp(w_shift) * tire / defense * so * m ** -0.5 * i15 * help_ * fw / fb
    scale = sr * m ** 0.5 * math.exp(r_shift) / (control * tire) * intent * econ * fb / fw * cell.get("run_scale", 1.0)
    return pw, scale


def play(rng, bat, bw, d: Delivery, B: Ball, ctx, rec: dict | None = None):
    """-> ('W', 0) bowler wicket, ('RO', 0) run out, or ('R', runs). Records expectations into rec."""
    if B.shot is not None:
        return _play_shot(rng, bat, bw, d, B, ctx, rec)
    b, w = bat.f, bw.f
    cell = B.cell
    m = matchup(bat, bw, d, ctx, B.help)
    hw, hr = hand_effect(bat, bw, B.fmt, B.help)
    fb, fw = bat.fam_bat ** 0.5, bw.fam_bowl ** 0.5
    gw, gr = gear(bat.l, math.log(B.intent), B.fmt, B.n_out)
    i15, si = math.exp(gw), math.exp(gr)
    if B.mod is not None:
        lw, ls, lt, lr, lp = B.mod
        i15, si = i15 * math.exp(lw), si * math.exp(ls)
        b = dict(b, tempo=b["tempo"] * math.exp(lt), rotation=b["rotation"] * math.exp(lr), power=b["power"] * math.exp(lp))
    pw, scale = _rates(cell, B.so, B.sr, i15, si, B.help, B.econ, B.tire, fw, fb,
                       w["attack"], d.w_log + hw, w["control"], d.r_log + hr, b["defense"], m)
    if B.free_hit:
        pw = 0.0
    pro = cell["p_run_out"] * B.intent
    rd, rg = cell["runs_dist"], field_of(B)
    if rec is not None:
        N = neutral(B.fmt)
        mt = m
        # batting: a neutral batter facing this very delivery (same bowler, ball context, his familiarity; no matchup)
        pwN, sN = _rates(cell, B.so, B.sr, i15, si, B.help, B.econ, B.tire, fw, fb,
                         w["attack"], d.w_log, w["control"], d.r_log, N["defense"], 1.0)
        if B.free_hit:
            pwN = 0.0
        fm = (1.0, 1.0, 1.0) if B.mod is None else tuple(math.exp(x) for x in B.mod[2:])
        _, erN, pdN, ebN = dist(rd, sN, N["tempo"] * fm[0], N["rotation"] * fm[1], N["power"] * fm[2], rg)
        # bowling: a neutral bowler with this bowler's attribute context (for attack / control) ...
        pwB, sB = _rates(cell, B.so, B.sr, i15, si, B.help, B.econ, 1.0, fw, fb,
                         N["attack"], d.s_w + hw, N["control"], d.s_r + hr, b["defense"], mt)
        _, erB, _, _ = dist(rd, sB, b["tempo"], b["rotation"], b["power"], rg)
        # ... and without it, for the phase skills themselves
        pwP, sP = _rates(cell, B.so, B.sr, i15, si, B.help, B.econ, 1.0, fw, fb,
                         N["attack"], hw, N["control"], hr, b["defense"], mt)
        _, erP, _, _ = dist(rd, sP, b["tempo"], b["rotation"], b["power"], rg)
        live_n, live_b, live_p = 1 - pwN - pro, 1 - pwB - pro, 1 - pwP - pro
        x = acc(rec, bat.id, B.fmt)
        x["B"] += 1; x["ED"] += pwN + pro; x["ER"] += live_n * erN; x["EZ"] += live_n * pdN; x["EBR"] += live_n * ebN
        sub = "s" if bw.spin else "p"
        x[f"B{sub}"] += 1; x[f"ED{sub}"] += pwN + pro; x[f"ER{sub}"] += live_n * erN
        if B.early:
            x["Bn"] += 1; x["EDn"] += pwN + pro; x["ERn"] += live_n * erN
        y = acc(rec, bw.id, B.fmt)
        ph, sl = B.phase, int(B.late)
        y["bB"] += 1; y["EW"] += pwB; y["ERb"] += live_b * erB
        y[f"bB{ph}"] += 1; y[f"EW{ph}"] += pwP; y[f"ERb{ph}"] += live_p * erP
        y[f"fB{sl}"] += 1; y[f"fEW{sl}"] += pwB; y[f"fERb{sl}"] += live_b * erB
    r = rng.random()
    if r < pw:
        out = ("W", 0)
    elif r < pw + pro:
        out = ("RO", 0)
    else:
        wts, _, _, _ = dist(rd, scale, b["tempo"], b["rotation"], b["power"], rg)
        z = rng.random() * sum(wts)
        runs, a = 6, 0.0
        for rv, wv in zip(RUNS, wts):
            a += wv
            if z <= a:
                runs = rv
                break
        out = ("R", runs)
    if rec is not None:
        kind, runs = out
        x["D"] += kind != "R"; x["R"] += runs; x["Z"] += kind == "R" and runs == 0; x["BR"] += runs if runs >= 4 else 0
        x[f"D{sub}"] += kind != "R"; x[f"R{sub}"] += runs
        if B.early:
            x["Dn"] += kind != "R"; x["Rn"] += runs
        y["W"] += kind == "W"; y["Rb"] += runs
        y[f"W{ph}"] += kind == "W"; y[f"Rb{ph}"] += runs
        y[f"fW{sl}"] += kind == "W"; y[f"fRb{sl}"] += runs
    return out


def _running_ref(cell) -> float:
    rd = cell["runs_dist"]
    t = sum(rd)
    return S.running([x / t for x in rd])


def _play_shot(rng, bat, bw, d: Delivery, B: Ball, ctx, rec: dict | None):
    """play() in a captain's match: the engine's expected wickets and runs against the standard field, moved by the
    field and the circle (shot.field_effect), with every result drawn through the shot he plays."""
    b, w, sp, cell = bat.f, bw.f, B.shot, B.cell
    m = matchup(bat, bw, d, ctx, B.help)
    hw, hr = hand_effect(bat, bw, B.fmt, B.help)
    fb, fw = bat.fam_bat ** 0.5, bw.fam_bowl ** 0.5
    hm = home(B.fmt)                                                  # his runs' shape at home, the shots' change from it
    gw, gr = gear(bat.l, sp.a + hm, B.fmt)             # against five out: the circle acts through the shot (field_effect)
    i15, si = math.exp(gw), math.exp(gr)
    lt = lr = lp = 0.0
    if B.mod is not None:                              # a field's fit to the bowler (the circle acts through the shot)
        mw, ms, lt, lr, lp = B.mod
        i15, si = i15 * math.exp(mw), si * math.exp(ms)
        b = dict(b, tempo=b["tempo"] * math.exp(lt), rotation=b["rotation"] * math.exp(lr), power=b["power"] * math.exp(lp))
    pw, scale = _rates(cell, B.so, B.sr, i15, si, B.help, B.econ, B.tire, fw, fb,
                       w["attack"], d.w_log + hw, w["control"], d.r_log + hr, b["defense"], m)
    sb = S.read(d, bw.spin)
    fwk, frn, prof = S.field_effect(sp, sb, bat.l, B.fmt)
    pw = 0.0 if B.free_hit else min(0.6, pw * fwk)
    rd, rg = cell["runs_dist"], field_of(B)
    _, er, _, _ = dist(rd, scale, b["tempo"], b["rotation"], b["power"], rg)
    wts = dist(rd, scale * math.exp(gear(bat.l, hm, B.fmt)[1] - gr), b["tempo"], b["rotation"], b["power"], rg)[0]
    _, surv = S.shape(prof, pw)
    q = S.tilt(S.split(wts, sp, sb, B.fmt), er * frn)
    pro = cell["p_run_out"] * S.run_out_factor(sp, q, _running_ref(cell))
    if rec is not None:
        N = neutral(B.fmt)
        pwN, sN = _rates(cell, B.so, B.sr, i15, si, B.help, B.econ, B.tire, fw, fb,
                         w["attack"], d.w_log, w["control"], d.r_log, N["defense"], 1.0)
        pwN = 0.0 if B.free_hit else pwN * fwk
        fm = tuple(math.exp(x) for x in (lt, lr, lp))
        _, erN, pdN, ebN = dist(rd, sN, N["tempo"] * fm[0], N["rotation"] * fm[1], N["power"] * fm[2], rg)
        erN *= frn
        pwB, sB = _rates(cell, B.so, B.sr, i15, si, B.help, B.econ, 1.0, fw, fb,
                         N["attack"], d.s_w + hw, N["control"], d.s_r + hr, b["defense"], m)
        _, erB, _, _ = dist(rd, sB, b["tempo"], b["rotation"], b["power"], rg)
        pwP, sP = _rates(cell, B.so, B.sr, i15, si, B.help, B.econ, 1.0, fw, fb,
                         N["attack"], hw, N["control"], hr, b["defense"], m)
        _, erP, _, _ = dist(rd, sP, b["tempo"], b["rotation"], b["power"], rg)
        pwB, pwP, erB, erP = pwB * fwk, pwP * fwk, erB * frn, erP * frn
        live_n, live_b, live_p = 1 - pwN - pro, 1 - pwB - pro, 1 - pwP - pro
        x = acc(rec, bat.id, B.fmt)
        x["B"] += 1; x["ED"] += pwN + pro; x["ER"] += live_n * erN; x["EZ"] += live_n * pdN; x["EBR"] += live_n * ebN
        sub = "s" if bw.spin else "p"
        x[f"B{sub}"] += 1; x[f"ED{sub}"] += pwN + pro; x[f"ER{sub}"] += live_n * erN
        if B.early:
            x["Bn"] += 1; x["EDn"] += pwN + pro; x["ERn"] += live_n * erN
        y = acc(rec, bw.id, B.fmt)
        ph, sl = B.phase, int(B.late)
        y["bB"] += 1; y["EW"] += pwB; y["ERb"] += live_b * erB
        y[f"bB{ph}"] += 1; y[f"EW{ph}"] += pwP; y[f"ERb{ph}"] += live_p * erP
        y[f"fB{sl}"] += 1; y[f"fEW{sl}"] += pwB; y[f"fERb{sl}"] += live_b * erB
    r = rng.random()
    if r < pw:
        out, det = ("W", 0), dict(shot=S.wicket_shot(rng, prof))
    elif r < pw + pro:
        out, det = ("RO", 0), dict(shot=rng.choices(S.SHOTS[1:], [prof.mix[1], prof.mix[2], prof.mix[3]])[0])
    else:
        runs = rng.choices(RUNS, q)[0]
        drama, shot = S.moment(rng, prof, surv, q, runs, pw, pro, cell["p_bowler_wicket"], bw.spin, d, sp.field)
        out, det = ("R", runs), dict(shot=shot, drama=drama)
    B.detail = det
    if rec is not None:
        kind, runs = out
        x["D"] += kind != "R"; x["R"] += runs; x["Z"] += kind == "R" and runs == 0; x["BR"] += runs if runs >= 4 else 0
        x[f"D{sub}"] += kind != "R"; x[f"R{sub}"] += runs
        if B.early:
            x["Dn"] += kind != "R"; x["Rn"] += runs
        y["W"] += kind == "W"; y["Rb"] += runs
        y[f"W{ph}"] += kind == "W"; y[f"Rb{ph}"] += runs
        y[f"fW{sl}"] += kind == "W"; y[f"fRb{sl}"] += runs
    return out


def runs_only(rng, bat, bw, d: Delivery, B: Ball, ctx) -> int:
    """Runs the batter makes off a no-ball (no wicket possible except a run out, not counted here)."""
    m = matchup(bat, bw, d, ctx, B.help)
    fb, fw = bat.fam_bat ** 0.5, bw.fam_bowl ** 0.5
    b, si = bat.f, B.intent
    if B.mod is not None:
        _, ls, lt, lr, lp = B.mod
        si *= math.exp(ls)
        b = dict(b, tempo=b["tempo"] * math.exp(lt), rotation=b["rotation"] * math.exp(lr), power=b["power"] * math.exp(lp))
    _, scale = _rates(B.cell, 1.0, B.sr, 1.0, si, B.help, B.econ, B.tire, fw, fb, 1.0, 0.0,
                      bw.f["control"], d.r_log + hand_effect(bat, bw, B.fmt, B.help)[1], 1.0, m)
    wts, _, _, _ = dist(B.cell["runs_dist"], scale, b["tempo"], b["rotation"], b["power"], field_of(B))
    return rng.choices(RUNS, wts)[0]


# ── how he got out ──────────────────────────────────────────────────────────────────────────

BASE_MODE = {  # share of bowler wickets: caught, bowled, lbw, stumped (spin only), hit wicket
    True: {"pace": (0.70, 0.18, 0.11, 0.0, 0.01), "spin": (0.64, 0.15, 0.12, 0.08, 0.01)},
    False: {"pace": (0.62, 0.18, 0.19, 0.0, 0.01), "spin": (0.58, 0.16, 0.21, 0.04, 0.01)},
}
BEHIND = {True: {"pace": 0.20, "spin": 0.08}, False: {"pace": 0.33, "spin": 0.12}}


def dismissal(rng, bw, d: Delivery, intent: float, limited: bool, fielders: list, keeper, catch: float = 1.0) -> str:
    """Scorecard text for a bowler's wicket off this delivery."""
    t = "spin" if bw.spin else "pace"
    c, bo, lb, st, hw = BASE_MODE[limited][t]
    if d.length in ("yorker", "full", "half volley") or d.variation in ("yorker", "arm ball", "flipper", "slower"):
        bo, lb = bo * 1.8, lb * 1.6
    if d.length in ("short", "bouncer", "long hop"):
        c *= 1.5
        bo, lb = bo * 0.4, lb * 0.3
    if d.swing > 2.0 or d.seam > 1.0:
        lb *= 1.3
    if d.turn > 3.5 or d.variation in ("googly", "carrom"):
        st *= 1.5
    c *= intent ** 2 * catch
    st *= intent ** 2
    if keeper is None:
        st = 0.0
    mode = rng.choices(("caught", "bowled", "lbw", "stumped", "hit wicket"), (c, bo, lb, st, hw))[0]
    if mode == "bowled":
        return f"b {bw.name}"
    if mode == "lbw":
        return f"lbw b {bw.name}"
    if mode == "hit wicket":
        return f"hit wicket b {bw.name}"
    if mode == "stumped":
        return f"st {keeper.name} b {bw.name}"
    behind = BEHIND[limited][t] * (1.6 if d.swing > 2.0 or d.seam > 1.0 or d.turn > 3.5 else 1.0)
    r = rng.random()
    if keeper is not None and r < behind:
        return f"c {keeper.name} b {bw.name}"
    if r < behind + 0.06:
        return f"c & b {bw.name}"
    others = [p for p in fielders if p is not bw and p is not keeper] or [bw]
    return f"c {rng.choice(others).name} b {bw.name}"


def run_out(rng, fielders: list) -> str:
    return f"run out ({rng.choice(fielders).name})"


EV_KEYS = ("B", "R", "ER", "D", "ED", "BR", "EBR", "Z", "EZ", "Bp", "Rp", "ERp", "Dp", "EDp", "Bs", "Rs", "ERs", "Ds", "EDs",
           "Bn", "Rn", "ERn", "Dn", "EDn", "bB", "W", "EW", "Rb", "ERb",
           "bB0", "W0", "EW0", "Rb0", "ERb0", "bB1", "W1", "EW1", "Rb1", "ERb1", "bB2", "W2", "EW2", "Rb2", "ERb2",
           # fitness: early (0) / late (1) spell overs, overs bowled and spells
           "fB0", "fW0", "fEW0", "fRb0", "fERb0", "fB1", "fW1", "fEW1", "fRb1", "fERb1", "ov", "sp")


def acc(rec, pid, fmt):
    d = rec.setdefault(pid, {}).get(fmt)
    if d is None:
        d = rec[pid][fmt] = dict.fromkeys(EV_KEYS, 0.0)
    return d


def early_window(fmt: str) -> int:
    return NEWBALL_BAT_WIN[fmt]
