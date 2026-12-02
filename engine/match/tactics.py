"""
Decisions inside a match: batting intent, who bowls, and captaincy (toss, follow-on, declarations,
new ball, nightwatchman). The AI makes every call; a manager can override intent and bowling through
TeamTactics (intent offsets per phase, a bowler for given overs), which the AI then respects.

Intent is the batter's gear (log intent from level 5): what it costs and brings is flow.gear, on top of the
format's average ball, the same curve the manager's slider uses. Nothing in the base rates knows the phase of
an innings, so the batting AI's intent is what makes the death overs go: in limited overs it is the gear that
makes the most of the balls and wickets left for the batters still to come, each on his own gear curve (a
tail adds little), as a path over the innings from a careful start to the death (par_path), or in a chase the
least risk that still gets there; a dangerous bowler takes it down a little, and a new batter plays himself in.
Multi-day starts from the home gear and adds Test match logic: bat time or force the pace by the match
situation, see off the new ball and the day, and a set batter taking it on with the tail.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from functools import lru_cache

import numpy as np

from . import flow as F
from .ball import realised
from .. import weather as W
from .data import RUNS, base_cell, lo_cell, md_run_rate, md_wkts_per_over, model, par as data_par
from .delivery import Ctx, LO_WIN, attribute_effect

DAY_BALLS = 540                 # a multi-day day (engine/match/innings.py DAY)


@dataclass
class TeamTactics:
    """A manager's orders for one side in one match (all optional; the AI fills the rest)."""
    intent: dict = field(default_factory=dict)      # phase ("pp" / "mid" / "death" / "all") -> log offset, -0.3..0.3
    bowling: dict = field(default_factory=dict)     # over index -> player id (used if legal)
    toss: str | None = None                         # "bat" / "bowl" if he wins the toss
    declare_lead: int | None = None                 # multi-day: declare the 3rd innings at this lead
    follow_on: bool | None = None                   # multi-day: enforce the follow-on when he can

    @classmethod
    def from_dict(cls, d: dict | None) -> "TeamTactics":
        d = d or {}
        return cls(intent={k: max(-0.3, min(0.3, float(v))) for k, v in (d.get("intent") or {}).items()},
                   bowling={int(k): v for k, v in (d.get("bowling") or {}).items()},
                   toss=d.get("toss"), declare_lead=d.get("declare_lead"), follow_on=d.get("follow_on"))


def lo_phase(fmt: str, over_eq: int) -> int:
    (_, p1), (_, m1), _ = LO_WIN[fmt]
    return 0 if over_eq < p1 else (1 if over_eq < m1 else 2)


PHASE_KEY = ("pp", "mid", "death")


# ── batting ─────────────────────────────────────────────────────────────────────────────────

AGGR_MIN, AGGR_MAX = F.A_LO, F.A_HI     # the captain's slider, 1..10
THREAT_DOWN = 0.3                            # log gear given up per unit of the bowler's threat (limited overs: less as the
                                             # balls run out)
PP_PUSH = {"t20": 0.05, "odi": 0.0}          # limited overs: the powerplay is attacked (most of its runs are the circle).
                                             # ODI: none; the par path (PP_PATH) and the circle (flow.CIRCLE_GEAR) take
                                             # its openers on already, and at 0.1 its powerplays made 59 +- 19 against
                                             # real 50 +- 15 (tools/flow_report.py)
PP_PATH = ("odi",)                           # the par path in the powerplay no lower than where it ends: the plan's slow
                                             # start is the long innings ahead, but with two out real ODI openers score
                                             # as the middle overs do (tools/flow_report.py)
# Setting a total, the plan reads the pitch only after the powerplay (ai_intent). Real full members' internationals
# (tools/flow_report.py) lose more powerplay wickets on bowling pitches and fewer on roads; read in the powerplay too, the
# plan had sides keep wickets on a slow pitch and go hard on a road there, so the pitch decided the powerplay both ways.
# Tests: a good attack is met by losing wickets more than by stopping scoring (real Test run rates hardly move with the
# attack: about 3 an over against the best). Digging in against the bowler (MD_THREAT_DOWN) is small; a batter not yet
# in sees off the new ball (MD_NEW_BALL, fading over his first MD_NEW_BALL_IN balls: openers, not set batters at the
# second new ball, which takes its wickets as in real Tests); away from saving the match or the day's last overs the plan
# is at most MD_DIG_MAX (a level) below home. Before, the digs stacked to level 1-2 against a strong attack with a new
# ball, 1.5-2 an over. Real Tests since 2016 against the engine (150-250 matches): first ten overs 3.12 / 2.95 an over,
# openers average 32.9 / 34.3 at SR 51 / 54, innings of 30+ overs below 2.5 an over 9% / 14% (17% before).
MD_THREAT_DOWN, MD_NEW_BALL, MD_DIG_MAX = 0.1, 0.25, 0.13
MD_NEW_BALL_IN = 60.0
NEW_BATTER = {True: 0.12, False: 0.05}       # limited / multi-day: a new batter plays himself in over his first balls (real
                                             # T20Is: out as often in his first 5 balls as later, so only a little below
                                             # home; his slow start is his confidence, flow.SETTLE_NEW; flow.played_in)


def intent(st, striker, non_striker, tac: TeamTactics | None) -> float:
    """Intent multiplier for the next ball (st: innings.State). A free hit is swung at, level 10, whatever the
    captain's setting or the AI's plan."""
    if st.free_hit:
        return math.exp(AGGR_MAX)
    if st.aggr is not None:                    # the captain's own setting: absolute, nothing of the AI's added
        return math.exp(st.aggr)
    x = ai_intent(st, striker, non_striker)
    if tac and tac.intent:
        ph = lo_phase(st.fmt, st.over_eq) if st.limited else (0 if st.ball_age < 90 else 1)
        x += tac.intent.get(PHASE_KEY[ph], 0.0) + tac.intent.get("all", 0.0)
    return math.exp(max(AGGR_MIN, min(AGGR_MAX, x)))


def _faced(st, p) -> int:
    return st.inn.bat[p.id]["balls"] if p.id in st.inn.bat else 0


def ai_intent(st, striker, non_striker=None, plan: bool = False) -> float:
    """The AI's log intent for this batter on the next ball (before a manager's offsets): the format's home gear
    (flow.GEAR_TARGETS typical), where his skills come from (real matches: a hitter's already score at his own
    pace, so his tempo does not move him up again), a little down against a dangerous bowler (THREAT_DOWN), and moved
    by the match. Limited overs: up in the powerplay (PP_PUSH), and setting a total, the par path (par_path: from a
    careful start to the death, averaging the home gear, where batters' skills are measured) moved by how the
    innings stands against par (_lo_intent); chasing, the gear that gets there (_lo_intent: the same curve and rates
    the ball is played on). Multi-day: the match situation. A new batter
    plays himself in (NEW_BATTER) unless plan (a manager's batter comes in at the plan)."""
    fmt = st.fmt
    thr = threat(st, st.bowler, striker) if st.bowler is not None else 0.0
    x = F.home(fmt)
    if st.limited:                             # the moment counts less as the balls run out
        x -= THREAT_DOWN * thr * (st.limit - st.balls) / max(1, st.limit)
        if lo_phase(fmt, st.over_eq) == 0:
            x += PP_PUSH.get(fmt, 0.0)
        lo = _lo_intent(st, striker, non_striker)
        if st.target is None:                  # setting a total: the par path, and how the innings stands against par
            s = pitch_read(st.pitch)
            pp = lo_phase(fmt, st.over_eq) == 0
            sp = 0.0 if pp else s                           # the powerplay is batted alike on every pitch (above)
            path = par_path(fmt, st.limit, sp)               # by six balls (the Hundred bowls fives)
            o = min(len(path) - 1, st.balls // 6)
            p = path[o]
            if fmt in PP_PATH and pp:
                p = max(p, path[min(len(path) - 1, LO_WIN[fmt][0][1])])
            x += p + lo - par_intent(fmt, st.limit, st.balls, s) + pitch_level(fmt, st.limit, sp)
        else:                                  # chasing: the gear that gets there, on the same curve
            x += lo - F.home(fmt)
    else:
        x += _md_intent(st, striker, thr)
    if plan:                                   # a manager's batter comes in at the plan, playing in is his own choice
        return x
    return x - NEW_BATTER[st.limited] * (1 - F.played_in(fmt, _faced(st, striker)))


def threat(st, bw, bat) -> float:
    """How dangerous the bowler is to this batter now, as the batting side reads it (log, 0 = an average bowler
    fresh): his quality in these conditions, less his tiredness, his rhythm against the batter's read of him."""
    cw, _ = F.contest(st.fmt, st.spell.get(bw.id, 1), st.seen.get((bat.id, bw.id), 0.0),
                      st.shake.get((bw.id, bat.id), 0.0))
    return value(bw, st.ctx()) + math.log(tire_mult(st, bw)) + cw


PITCH_PLAN = 1.0        # limited overs: how far the plan reads the pitch (pitch_read): on a road a wicket costs fewer runs
                        # than it does on a slow or seaming pitch, so sides go harder; where runs are hard to find and
                        # wickets easy they keep wickets for the end (a platform)
PITCH_STEP = 0.02
PITCH_LEVEL_MAX = 0.06  # however good the pitch, a side bats at most about half a level higher through the innings


def pitch_read(pitch: dict | None) -> float:
    """How good the pitch is to bat on as a captain reads it (log runs less log wickets, both kinds of bowling),
    in steps of PITCH_STEP: 0 on an average pitch."""
    if not pitch:
        return 0.0
    s = 0.5 * math.log(pitch.get("pace_econ", 1.0) * pitch.get("spin_econ", 1.0)
                       / (pitch.get("pace_wkt", 1.0) * pitch.get("spin_wkt", 1.0)))
    return round(max(-0.3, min(0.3, s)) / PITCH_STEP) * PITCH_STEP


@lru_cache(maxsize=64)
def _per_ball(fmt: str, s: float = 0.0) -> tuple[float, float]:
    """(wicket chance, runs) of the format's average ball at intent 0, the wicket chance as the plan reads it on a
    pitch of pitch_read s."""
    c = base_cell(fmt)
    d = c["runs_dist"]
    p0 = (c["p_bowler_wicket"] + c["p_run_out"]) * math.exp(-PITCH_PLAN * s)
    live = sum(r * x for r, x in zip((0, 1, 2, 3, 4, 6), d)) / sum(d) * c.get("run_scale", 1.0)
    return p0, (1 - p0) * live + c["wide_rate"] * c.get("wide_runs", 1.0) + c["bye_rate"] * c.get("bye_runs", 1.0)


GRID = tuple(AGGR_MIN + 0.03 * i for i in range(50))   # the plan looks past level 10 so that its change over an innings
                                                        # (what the AI bats at, from home) is not cut short by it


@lru_cache(maxsize=8192)
def _gear_row(fmt: str, tempo: float, power: float, defense: float) -> tuple:
    """(life, pace) of a batter in each gear of GRID against the average ball's: e^(Defense - W), and the runs
    Tempo + R really bring (ball.realised)."""
    l = dict(tempo=tempo, power=power, defense=defense)
    return tuple((math.exp(defense - w), math.exp(realised(fmt, tempo + r))) for w, r in (F.gear(l, a, fmt) for a in GRID))


def _rows(fmt: str, side: list) -> list:
    return [_gear_row(fmt, round(l.get("tempo", 0.0), 3), round(l.get("power", 0.0), 3), round(l.get("defense", 0.0), 3))
            for l in side]


def _expect(fmt: str, b: int, rows: list, s: float = 0.0):
    """E(i): runs the side expects from b balls in gear GRID[i], the batters to come on their own gear curves
    (rows: _rows; see _lo_intent), on a pitch of pitch_read s."""
    p0, r0 = _per_ball(fmt, s)
    b4 = b ** -4

    def E(i):
        C, U0, tot = 0.0, 0.0, 0.0
        for row in rows:
            life, pace = row[i]
            C += life / p0
            U1 = (C ** -4 + b4) ** -0.25
            tot += r0 * pace * (U1 - U0)
            U0 = U1
        return tot
    return E


@lru_cache(maxsize=8192)
def _gear_arr(fmt: str, tempo: float, power: float, defense: float) -> tuple:
    """_gear_row as two arrays over GRID: (life, pace)."""
    row = _gear_row(fmt, tempo, power, defense)
    return np.array([x[0] for x in row]), np.array([x[1] for x in row])


def _side_row(st, p) -> tuple:
    """His _gear_arr in this innings (his known skills do not change in a match)."""
    rows = st.__dict__.setdefault("gear_arrs", {})
    r = rows.get(p.id)
    if r is None:
        l = p.kl
        r = rows[p.id] = _gear_arr(st.fmt, round(l.get("tempo", 0.0), 3), round(l.get("power", 0.0), 3),
                                   round(l.get("defense", 0.0), 3))
    return r


def _expect_all(fmt: str, b: int, arrs: list, s: float = 0.0) -> list:
    """[E(i) for every gear of GRID] (_expect), for the whole grid at once."""
    if not arrs:                                   # all out (the match screen still asks): nothing to come
        return [0.0] * len(GRID)
    p0, r0 = _per_ball(fmt, s)
    life = np.array([a[0] for a in arrs])
    pace = np.array([a[1] for a in arrs])
    U = (np.cumsum(life / p0, axis=0) ** -4 + b ** -4) ** -0.25
    dU = U.copy()
    dU[1:] -= U[:-1]
    return (r0 * pace * dU).sum(axis=0).tolist()


WKT_RESPONSE = 0.5      # setting a total: share of the plan's swing away from par a side really makes


@lru_cache(maxsize=32768)
def par_intent(fmt: str, limit: int, balls: int, s: float = 0.0) -> float:
    """The plan for ten average batters with the par number of wickets down after `balls` balls (real sides'
    wickets by over, data.par: they fall late, so a side at 40 overs of an ODI is about five down, not seven). Setting a
    total, a side moves only part of the way from this towards its own plan (WKT_RESPONSE): a captain does not
    re-plan the innings at every wicket or stand, so a flying start or an early collapse is not amplified. s: the
    pitch (pitch_read)."""
    b = limit - balls
    if b <= 0:
        return 0.0
    wk = data_par(fmt, limit // 6)[0]
    left = 10 - min(9, round(wk[min(len(wk) - 1, balls // 6)]))
    return GRID[max(range(len(GRID)), key=_expect(fmt, b, _rows(fmt, [{}] * left), s))]


@lru_cache(maxsize=256)
def pitch_level(fmt: str, limit: int, s: float) -> float:
    """How much higher the par side's whole innings is batted on a pitch of pitch_read s than on an average one."""
    return min(PITCH_LEVEL_MAX, par_intent(fmt, limit, 0, s) - par_intent(fmt, limit, 0, 0.0)) if s else 0.0


@lru_cache(maxsize=256)
def par_path(fmt: str, limit: int, s: float = 0.0) -> tuple:
    """The par side's gear over by over, against its average over the innings. par_intent is the best gear held for
    all the balls left, so it is the average of the gears to come, P(b) = mean of p over [b, L): the gear for the over
    itself is p(b) = P(b) - (L - b) P'(b), steeper than the plan (P a cubic fitted over the overs, as the plan moves
    in steps of the GRID)."""
    import numpy as np
    n = max(1, limit // 6)
    o = np.arange(n) + 0.5
    c = np.polyfit(o, np.array([par_intent(fmt, limit, 6 * k, s) for k in range(n)]), 3)
    p = np.polyval(c, o) - (n - o) * np.polyval(np.polyder(c), o)
    return tuple(float(x) for x in p - p.mean())


def _lo_intent(st, striker, non) -> float:
    """
    The gear that makes the most of what is left. The batters still to bat, in order (the pair at the crease
    first), each last about e^(D - W(a)) / p0 balls and score at r0 e^(A + R(a)) (D his Defense, A his Tempo,
    W and R his gear curve: flow.gear); the weakest of the last pair cannot lose a wicket. Of the b balls left
    the side uses U(C) = (C^-4 + b^-4)^-1/4 (a soft minimum: a side's life is many stays, so it varies far less
    than one) by the time it has used up a life of C balls, and expects E(a) = sum_i rate_i (U(C_i) - U(C_i-1))
    more runs: plan to bat out the overs, and going harder as balls run out faster than wickets; going hard
    early brings the tail in with balls left. Setting a total: the gear with the most. Chasing: the least risk
    that expects the runs needed with a margin, else the most that is there, and a bit more.
    """
    b = st.limit - st.balls
    if b <= 0:
        return 0.0
    side = [p for p in (striker, non) if p is not None] + list(st.to_come)
    w = 10 - st.wkts
    if len(side) > w:                                                 # the last man standing loses no wicket
        lo = min(range(len(side)), key=lambda i: side[i].kl.get("defense", 0.0) if i >= len(side) - 2 else 9)
        side = side[:lo] + side[lo + 1:]
    s = pitch_read(st.pitch)
    vals = _expect_all(st.fmt, b, [_side_row(st, p) for p in side], s)
    best = GRID[max(range(len(GRID)), key=vals.__getitem__)]
    if st.target is None:
        par = par_intent(st.fmt, st.limit, st.balls, s)
        x = par + WKT_RESPONSE * (best - par)
    else:
        need = st.target - st.runs
        ok = [a for a, v in zip(GRID, vals) if v >= 1.08 * need]
        x = ok[0] if ok else best + 0.1
        if b <= 6 and need > 0:                                       # last over: whatever it takes
            x = max(x, 0.15 * min(3.0, need / b))
    if st.recent_wkts(12) >= 2:                                       # two quick wickets: steady the ship
        x -= 0.06
    return x


# Batting to save a Test. A side whose win is gone digs in to bat out the time (SAVE_DIG of log gear at full weight).
# Its life is its wickets in hand (the last three count TAIL_WKT each: they fall faster) over the innings' wickets per
# over, longer when dug in (flow.frontier). 4th innings: the win is gone when the runs needed are more than WIN_GONE of
# what the side would make in the time or the life it has; the weight is (dug-in life / time left)^2, at most 1, so a
# side digs in hard once the end is in reach and only a little with days to bat. 3rd innings: the win is gone when it
# cannot get SAVE_LEAD ahead and still leave WIN_OVERS to bowl the other side out; it digs in (weighted the same) when,
# all out at its own pace, it would leave a chase the other side would get at CHASE_RATE of a 4th innings' rate.
# Real full members' Tests since 2016 (tools/test_report.py): 12% drawn, day 5 at 2.8 an over; the engine 9% and 3.0
# without this, 13% and 2.9 with it.
SAVE_DIG = 0.25
TAIL_WKT = 0.5
WIN_GONE = 1.15
SAVE_LEAD, WIN_OVERS, CHASE_RATE = 150, 60, 1.2


def _life(st, dig: float = 0.0) -> float:
    """Overs the batting side lasts from here at the home gear less dig (log)."""
    left = 10 - st.wkts
    eff = min(left, max(0, 7 - st.wkts)) + TAIL_WKT * max(0, left - max(0, 7 - st.wkts))
    return eff / md_wkts_per_over(st.inn_no) / math.exp(F.frontier(st.fmt, -dig))


def save_weight(st) -> float:
    """0-1: how hard the batting side plays for the draw now (multi-day, 3rd and 4th innings)."""
    if st.limited or st.inn_no < 3:
        return 0.0
    ov = time_left(st.clock) / 6
    if ov <= 0:
        return 0.0
    life, dug = _life(st), _life(st, SAVE_DIG)
    if st.inn_no == 4:
        if st.target is None:
            return 0.0
        need = st.target - st.runs
        if need > WIN_GONE * md_run_rate(4) * min(ov, life):
            return min(1.0, dug / ov) ** 2
        return 0.0
    ahead = st.runs + st.lead
    rr = md_run_rate(3)
    if (SAVE_LEAD - ahead) / rr <= min(life, ov - WIN_OVERS):
        return 0.0                                                  # the win is still there
    if life >= ov:
        return 0.0                                                  # at its own pace it bats out the time anyway
    lead_end = ahead + rr * life
    chase = CHASE_RATE * md_run_rate(4) * (ov - life)
    return min(1.0, dug / ov) ** 2 if lead_end < chase else 0.0


def _seeing_out(st, striker) -> bool:
    """Multi-day: the day's last three overs, with a new batter or the tail on strike."""
    return 90 - (st.clock["balls"] % 540) / 6 <= 3 and (_faced(st, striker) < 10 or striker.pos >= 7)


def _md_intent(st, striker, thr: float = 0.0) -> float:
    """Multi-day: the AI's log gear against home from the match situation and the bowler's threat (thr), no
    lower than MD_DIG_MAX below home unless it is batting for the draw or seeing out the day."""
    rr = md_run_rate(st.inn_no)
    ov_left = time_left(st.clock) / 6
    x = 0.0
    save = save_weight(st)
    shut = bool(save)
    if save:
        x -= SAVE_DIG * save                                        # bat out time for the draw
    elif st.inn_no == 4 and st.target is not None:
        need = st.target - st.runs
        ratio = need / max(1.0, rr * ov_left)
        if st.wkts >= 6 and ratio > 0.95:
            x -= 0.3                                                # too many down to chase it
            shut = True
        elif ratio > 0.8 and st.wkts <= 5:
            x += 0.15                                               # gettable: go for it
    elif st.inn_no == 3 and st.declare_at is not None:
        lead = st.runs + st.lead
        if lead >= st.declare_at - 120:
            x += 0.3                                                # quick runs before a declaration
    elif st.inn_no in (1, 2) and st.clock["balls"] > 3 * 540 and st.runs > 350:
        x += 0.15
    if _seeing_out(st, striker):
        x -= 0.15                                                   # see out the day
        shut = True
    if st.recent_wkts(30) >= 2:
        x -= 0.05
    x -= (MD_NEW_BALL * (st.ball_h - F.h_profile("test")[1])        # a batter not yet in sees off the new ball
          * math.exp(-_faced(st, striker) / MD_NEW_BALL_IN))
    x -= MD_THREAT_DOWN * max(0.0, thr)
    if not save and st.wkts >= 7 and striker.pos < 7 and F.played_in(st.fmt, _faced(st, striker)) > 0.6:
        x += 0.15                                                   # the tail is in: the set batter takes it on
    return x if shut else max(x, -MD_DIG_MAX)


def nightwatchman(st, order: list, nxt: int):
    """Index in order of a nightwatchman to send in now instead of order[nxt], or None."""
    if st.limited or nxt >= len(order) or nxt > 5:
        return None
    day_left = 540 - st.clock["balls"] % 540
    if day_left > 30 or st.clock["max"] - st.clock["balls"] < 540:
        return None
    cands = [i for i in range(max(nxt + 1, 7), min(len(order), 10)) if order[i].bowler]
    return max(cands, key=lambda i: order[i].f["defense"]) if cands else None


# ── bowling ─────────────────────────────────────────────────────────────────────────────────

def tiredness(p, k: int, fmt: str) -> float:
    """
    (Superseded in play by the fatigue model below; kept for tools.) Factor on a bowler's attack and control
    in the k-th over of a spell. From over LONG_SPELL on: the learned
    average late-spell change for his type (match_model.json fatigue) plus his fitness (relative to the pool),
    split evenly between attack and control.
    """
    fb = model().get("fatigue", {}).get(fmt, {}).get("spin" if p.spin else "pace")
    if not fb or k < fb["long_spell"]:
        return 1.0
    return min(1.3, max(0.6, math.exp(0.5 * (fb["perf"] + p.l["fitness"]))))


def long_spell(p, fmt: str) -> int:
    fb = model().get("fatigue", {}).get(fmt, {}).get("spin" if p.spin else "pace")
    return fb["long_spell"] if fb else 99


# ── fatigue: spells of 5+ overs are taxing ─────────────────────────────────────────────────
# Every over costs BASE_DRAIN; from over FRESH_OVERS + 1 of a spell each costs DRAIN x (overs beyond) more. A spinner
# tires slower than a quick but does tire: past 5 overs the batters line him up and the fizz goes (real Test spells:
# quicks 4 overs on average, 95% within 8; spinners 5.4, 95% within 14, tools/spell_report.py).
DRAIN = {"pace": 0.025, "spin": 0.017}
BASE_DRAIN = {"pace": 0.010, "spin": 0.006}
FRESH_OVERS = {"pace": 4, "spin": 5}
REST = 0.85                               # fatigue kept per over he does not bowl
REST_IN_SPELL = 0.95                      # ... and per over at the other end between two of his own: little rest
SESSION_REST, STUMPS_REST = 0.4, 0.0
# multi-day: a day's work (State.load) on top of the spell's. Each over beyond DAY_FREE in a day adds DAY_LOAD x
# (overs beyond), and it is not shaken off between spells, only partly at lunch and tea (LOAD_SESSION_KEEP) and
# mostly overnight (LOAD_STUMPS_KEEP). A quick is fine for 14-16 overs a day, labouring past 20: four quicks alone
# cannot bowl a 90-over day without the part-timers. A spinner is fine for about 18, labouring past 28.
DAY_FREE = {"pace": 12, "spin": 16}
DAY_LOAD = {"pace": 0.007, "spin": 0.004}
# ... and a session's: each over beyond SES_FREE in one session adds DAY_LOAD x (overs beyond) as well, so two long
# spells either side of a short rest are hard work (real Tests: the busiest quick of a session bowls about 7, 10 at
# the 90th percentile; tools/spell_report.py)
SES_FREE = {"pace": 8, "spin": 12}
LOAD_SESSION_KEEP, LOAD_STUMPS_KEEP = 0.75, 0.15
# A fresh bowler is better than the average ball's bowler, a tired one worse: fatigue acts against FAT_CENTRE, the
# log quality the stronger drain above takes from the average ball beyond what the engine was calibrated with
# (tools/spell_report.py --fatigue), so the format's averages are unchanged.
FAT_CENTRE = {"t20": {"pace": 0.005, "spin": 0.005}, "odi": {"pace": 0.010, "spin": 0.005},
              "test": {"pace": 0.007, "spin": 0.0046}}


def fit_mult(p, known: bool = False) -> float:
    """Fitness (relative to the pool) slows how fast he tires: about x0.6 at +0.3, x1.6 at -0.3."""
    l = p.kl if known else p.l
    return max(0.5, min(2.0, math.exp(-1.5 * l["fitness"])))


def drain(p, k: int, known: bool = False) -> float:
    """Spell fatigue added by bowling the k-th over of a spell."""
    t = "spin" if p.spin else "pace"
    return (BASE_DRAIN[t] + DRAIN[t] * max(0, k - FRESH_OVERS[t])) * fit_mult(p, known)


def day_load(p, day_overs: int, ses_overs: int = 0, known: bool = False) -> float:
    """Multi-day: the load added by his next over, with day_overs bowled today and ses_overs this session already."""
    t = "spin" if p.spin else "pace"
    over = max(0, day_overs + 1 - DAY_FREE[t]) + max(0, ses_overs + 1 - SES_FREE[t])
    return DAY_LOAD[t] * over * fit_mult(p, known)


def fatigue(st, p) -> float:
    """His fatigue now (log quality lost): the spell's and the day's."""
    return st.fat.get(p.id, 0.0) + st.load.get(p.id, 0.0)


def tire_mult(st, p) -> float:
    """Factor on his attack and control from fatigue, against the format's average (FAT_CENTRE): above 1 fresh."""
    return math.exp(FAT_CENTRE.get(st.fmt, {}).get("spin" if p.spin else "pace", 0.0) - fatigue(st, p))


# batters tire too: deep into an innings (beyond BAT_FRESH balls) each ball costs BAT_DRAIN (x fitness), shown as
# a higher chance of getting out and a lower scoring rate; breaks restore it like a bowler's
BAT_FRESH = {"t20": 30, "hundred": 30, "odi": 60, "first_class": 120, "test": 120}
BAT_DRAIN = 0.0004


def bat_drain(p, fmt: str, balls: int) -> float:
    """Fatigue added to a batter by facing his `balls`-th ball of the innings."""
    if balls <= BAT_FRESH.get(fmt, 120):
        return 0.0
    return BAT_DRAIN * max(0.5, min(2.0, math.exp(-1.5 * p.l.get("fitness", 0.0))))


def predicted_fatigue(st, p) -> float:
    """What his captain expects his fatigue to be if he bowls the next over."""
    d = drain(p, st.next_spell_over(p), known=True)
    if not st.limited:
        d += day_load(p, st.day_overs.get(p.id, 0), st.ses_overs.get(p.id, 0), known=True)
    return fatigue(st, p) + d * st.heat


def value(p, c: Ctx, known: bool = True) -> float:
    """Log quality of a bowler on a ball in context c (attack + control + attributes now + conditions), as his
    captain sees it (known = the public estimate) or as he really is."""
    sw, sr = attribute_effect(p, c, known)
    pitch = c.pitch or {}
    t = "spin" if p.spin else "pace"
    help_ = math.log(pitch.get(f"{t}_wkt", 1.0) / pitch.get(f"{t}_econ", 1.0))
    if c.limited and t == "pace":
        help_ += F.newness(c.fmt, c.ball_h, True)[0]               # a hard new ball takes wickets for the quicks
    if not c.limited and t == "pace":
        help_ += math.log(pitch.get("new_ball_pace", 1.0)) * F.new_ball_pitch(c.ball_h)
    l = p.kl if known else p.l
    return l["attack"] + l["control"] + sw - sr + help_ + math.log(p.fam_bowl)


def crease_matchup(st, p) -> float:
    """Log quality of this bowler against the two batters in now by their hands (ball.hand_effect: spin turning
    away from the bat, right-arm pace to right-handers), the striker counting more. Hands are public."""
    pair = getattr(st, "at_crease", None)
    if not pair or not p.bowler:
        return 0.0
    from .ball import hand_effect
    help_ = (getattr(st, "pitch", None) or {}).get("spin_wkt" if p.spin else "pace_wkt", 1.0)
    v = 0.0
    for x, wt in zip(pair, CREASE_W):
        if x is not None:
            hw, hr = hand_effect(x, p, st.fmt, help_)
            v += wt * (hw - hr)
    return v


CREASE_W = (0.6, 0.4)          # striker, non-striker: who the over's matchup is mostly against


PART_TIMER = {True: 0.12, False: 0.3}      # limited / multi-day: reluctance to bowl a non-frontline bowler (no tiers)
NON_BOWLER = {True: 0.5, False: 0.6}       # tiers known: one who does not bowl at all, the last resort


def reluctance(p, limited: bool) -> float:
    """How reluctant the captain is to bowl him: by his tier when known (data/rules/selection.json: front-line
    none, secondary some, part-time a lot, a non-bowler most), else frontline or not."""
    if p.reluct is not None:
        return p.reluct[limited]
    if p.tier == "none":
        return NON_BOWLER[limited]
    return 0.0 if p.frontline else PART_TIMER[limited]


def plan_over(st, bowlers: list, tac: TeamTactics | None):
    """Bowler for the next over."""
    if tac and tac.bowling:
        pid = tac.bowling.get(st.over)
        cand = next((p for p in bowlers if p.id == pid), None)
        if cand is not None and cand.id != st.last_bowler and _quota_left(st, cand) > 0:
            return cand
    return _plan_lo(st, bowlers, tac) if st.limited else _pick_md(st, bowlers)


HIT_OFF = 0.3                   # log quality per over's worth of runs above par in his spell: a punished bowler comes off


def punished(st, p) -> float:
    """How much the captain wants a bowler off for being hit in the spell he is in (st.hit: runs above par, recent
    overs counting most). Only a captain's match keeps st.hit, so the AI's own matches are unchanged."""
    h = st.hit.get(p.id, 0.0)
    return HIT_OFF * h if h > 0 and st.next_spell_over(p) > 1 else 0.0


def note_over(st, p, runs: int, k: int) -> None:
    """After an over by p (the k-th of his spell): his runs against par go into st.hit, the spell's earlier overs
    halved."""
    par = _per_ball(st.fmt)[1] * st.bpo
    st.hit[p.id] = (0.5 * st.hit.get(p.id, 0.0) if k > 1 else 0.0) + runs / par - 1


def _quota_left(st, p) -> int:
    if not st.max_b:
        return 10 ** 6
    return (st.max_b - st.used.get(p.id, 0)) // st.bpo


def _plan_lo(st, bowlers, tac: TeamTactics | None = None):
    """
    Plan the rest of the innings and bowl whoever the plan gives this over. Each (bowler, over) is worth his value
    there times what the over is worth (stakes: the runs an over there usually goes for); the plan is the
    allocation of the overs left with the most worth in all, keeping quotas, no bowler in consecutive overs, and
    spells of a few overs (LO_SPELL; each over beyond costs SPELL_OVER). So a bowler is used where he is best
    against what he could do elsewhere: the best keep their overs for the dear ones (the death, the new ball),
    and the lesser options, spinners in conditions that do not suit them, and part-timers when they are needed,
    take the cheap middle overs. The powerplay's overs are cheap too, but only for a proper bowler with a hard
    ball: with the field up a lesser option's reluctance counts PP_RELUCT more there. Tiredness and being hit count for the over at hand. A manager's bowler for a
    later over (TeamTactics.bowling) is held in the plan. The plan carries over to the next over as the start of
    the search (st.lo_plan), so it changes only where the innings has.
    """
    n_over = -(-st.limit // st.bpo)
    overs = list(range(st.over, n_over))
    byid = {p.id: p for p in bowlers}
    w = stakes(st.fmt, n_over)
    pp = {o: lo_phase(st.fmt, st.eq_of_ball(o * st.bpo)) == 0 for o in overs}
    val = {}
    known = st.__dict__.setdefault("plan_values", {})    # value(p, over) depends only on the bowler and the over
    for o in overs:
        c = None
        for p in bowlers:
            k = (p.id, o)
            if k not in known:
                c = c or st.ctx_for_over(o)
                known[k] = value(p, c)
            v = known[k] + st.ai_noise.get(p.id, 0.0) - reluctance(p, True) * (1 + pp[o] * PP_RELUCT)
            if o == st.over:
                v -= 2 * predicted_fatigue(st, p) + punished(st, p)
                v += crease_matchup(st, p)
            val[(p.id, o)] = v
    # the bowler at this end carries on (spells of a few overs) unless someone is clearly better now
    end = next((p for p in bowlers if st.last_over.get(p.id) == st.over - 2 and p.id != st.last_bowler), None)
    if end is not None and st.next_spell_over(end) <= LO_SPELL[st.fmt]:
        val[(end.id, st.over)] += CONTINUITY_LO[st.fmt]
    for k in val:
        val[k] *= w[k[1]]
    quota = {p.id: _quota_left(st, p) for p in bowlers}
    held = {}                                             # a manager's later overs
    if tac and tac.bowling:
        for o, pid in tac.bowling.items():
            if o > st.over and o < n_over and pid in byid:
                held[o] = pid
    cap, cost = LO_SPELL[st.fmt], SPELL_OVER[st.fmt]
    last = {pid: st.last_over.get(pid) for pid in byid}
    run0 = {pid: st.spell.get(pid, 1) for pid in byid}

    def worth(pid, os):
        """His overs os (sorted) in the plan: their worth less the cost of over-long spells."""
        t, run, prev = 0.0, 0, last[pid]
        for o in os:
            t += val[(pid, o)]
            if prev is not None and o - prev == 2:
                run = (run0[pid] if prev == last[pid] else run) + 1
            else:
                run = 1
            if run > cap:
                t -= cost * w[o] * (run - cap)
            prev = o
        return t

    def fits(pid, o, os):
        return o - 1 not in os and o + 1 not in os and not (o == st.over and pid == st.last_bowler)

    # start from the last over's plan where it still holds, then fill the gaps with the best that fits
    assign = {}
    mine = {pid: [] for pid in byid}
    for o in sorted(set(overs) - set(held)):
        pid = (st.__dict__.get("lo_plan") or {}).get(o)
        if pid in byid and len(mine[pid]) < quota[pid] - sum(1 for x in held.values() if x == pid)                 and fits(pid, o, mine[pid]):
            assign[o] = pid
            mine[pid].append(o)
    for o, pid in held.items():
        if len(mine[pid]) < quota[pid]:
            for x in (o - 1, o + 1):                      # his order wins over the plan around it
                if assign.get(x) == pid:
                    del assign[x]
                    mine[pid].remove(x)
            assign[o] = pid
            mine[pid].append(o)
    for pid in mine:
        mine[pid].sort()
    free = [o for o in overs if o not in assign]
    for o in sorted(free, key=lambda o: (-w[o], o)):
        opts = [p.id for p in bowlers if len(mine[p.id]) < quota[p.id] and fits(p.id, o, mine[p.id])]
        if opts:
            pid = max(opts, key=lambda q: val[(q, o)])
            assign[o] = pid
            mine[pid] = sorted(mine[pid] + [o])
    # improve: move an over to another bowler, or swap two overs between bowlers, while either adds worth. A change
    # gains at most its value difference plus the spell penalties the two bowlers carry now (pen), so most are
    # passed over without working out the spells
    score = {pid: worth(pid, mine[pid]) for pid in byid}
    pen = {pid: sum(val[(pid, o)] for o in mine[pid]) - score[pid] for pid in byid}
    movable = [o for o in overs if o not in held]

    def take(pid, os, sc):
        mine[pid], score[pid] = os, sc
        pen[pid] = sum(val[(pid, o)] for o in os) - sc

    ids = list(byid)
    for _ in range(PLAN_PASSES):
        better = False
        for o in movable:
            for b in ids:
                a = assign.get(o)
                if b == a or len(mine[b]) >= quota[b]:
                    continue
                if a and val[(b, o)] - val[(a, o)] + pen[a] + pen[b] <= PLAN_EPS:
                    continue
                if not fits(b, o, mine[b]):
                    continue
                with_b = sorted(mine[b] + [o])
                sb = worth(b, with_b)
                if a:
                    rest_a = [x for x in mine[a] if x != o]
                    sa = worth(a, rest_a)
                    if sb - score[b] + sa - score[a] <= PLAN_EPS:
                        continue
                    take(a, rest_a, sa)
                take(b, with_b, sb)
                assign[o], better = b, True
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                pab = pen[a] + pen[b] - PLAN_EPS
                for o1 in [o for o in mine[a] if o not in held]:
                    va1, vb1 = val[(a, o1)], val[(b, o1)]
                    for o2 in [o for o in mine[b] if o not in held]:
                        if o1 not in mine[a] or o2 not in mine[b]:
                            continue
                        if val[(a, o2)] + vb1 - va1 - val[(b, o2)] + pab <= 0:
                            continue
                        na = [x for x in mine[a] if x != o1]
                        nb = [x for x in mine[b] if x != o2]
                        if not fits(a, o2, na) or not fits(b, o1, nb):
                            continue
                        na, nb = sorted(na + [o2]), sorted(nb + [o1])
                        sa, sb = worth(a, na), worth(b, nb)
                        if sa + sb - score[a] - score[b] > PLAN_EPS:
                            take(a, na, sa)
                            take(b, nb, sb)
                            assign[o1], assign[o2], better = b, a, True
                            pab = pen[a] + pen[b] - PLAN_EPS
                            break
        if not better:
            break
    st.lo_plan = assign
    pid = assign.get(st.over)
    if pid is None or pid == st.last_bowler:
        ok = [p for p in bowlers if p.id != st.last_bowler and _quota_left(st, p) > 0] or [p for p in bowlers if p.id != st.last_bowler]
        return max(ok, key=lambda p: val.get((p.id, st.over), -9))
    return byid[pid]


# Checked against real full members' internationals since 2016 (tools/spell_report.py --formats t20,odi, "by phase"):
# spin's and each bowler tier's share of the powerplay, middle and death overs, spell lengths, spinners opening.
LO_SPELL = {"t20": 2, "odi": 4}           # white-ball spells his captain plans; each over beyond costs SPELL_OVER
SPELL_OVER = {"t20": 0.1, "odi": 0.1}     # log quality (x the over's stakes) per over beyond LO_SPELL in one spell
PLAN_PASSES, PLAN_EPS = 6, 1e-9
PP_RELUCT = 1.0                           # share added to a lesser option's reluctance in the powerplay (field up)


@lru_cache(maxsize=8)
def stakes(fmt: str, n_over: int) -> tuple:
    """What each over of a limited-overs innings is worth to the bowling captain: the runs it usually goes for
    (real per-over rates), mean 1."""
    r = []
    for o in range(n_over):
        c = lo_cell(fmt, round(o * len(model()[fmt]["overs"]) / n_over))
        d = c["runs_dist"]
        r.append(sum(x * y for x, y in zip(RUNS, d)) / sum(d))
    m = sum(r) / len(r)
    return tuple(x / m for x in r)
CONTINUITY_LO = {"t20": 0.25, "odi": 0.35}   # log quality: keeping the bowler on at his end within a spell


def _pick_md(st, bowlers):
    """
    Multi-day: the best option now, judged on what the captain knows, how tired each bowler would be
    (fatigue builds from the 5th over of a spell, and over a long day, faster for quicks and the unfit), whether
    he has rested since his last spell (a quick about three overs for each he bowled, so an opener who bowls six
    comes back late in the session, not for a second full spell), how much he has bowled today (DAY_PLAN), and
    keeping the new ball for the quicks. Four front-line bowlers and one more option cover a session without leaning
    on anyone, so a sixth bowler adds little; with fewer the part-timers are needed.
    The day is planned: the share of the overs left today that the front line cannot bowl (part_need) goes to the
    others through the day, not in a heap before stumps. Close to stumps or the end of the match (endgame) there are
    no later spells to rest anyone for: a tired bowler counts only for how much worse he bowls, spells run on, and
    on the last day nothing is kept back for the days to come. A bowler out of stamina (SPENT) is the last resort.
    """
    c = st.ctx_for_over(st.over)
    cands = [p for p in bowlers if p.id != st.last_bowler]
    fresh = [p for p in cands if predicted_fatigue(st, p) <= SPENT]
    cands = fresh or cands
    need = part_need(st, bowlers)
    e = endgame(st)
    later_days = st.clock["max"] - st.clock["balls"] > DAY_BALLS - st.clock["balls"] % DAY_BALLS

    def score(p):
        k = st.next_spell_over(p)
        v = value(p, c) - (1 + e) * predicted_fatigue(st, p) + st.ai_noise.get(p.id, 0.0) - punished(st, p)
        v += crease_matchup(st, p)
        cap = spell_cap(p, c)
        if k > 1 and k <= cap:
            v += CONTINUITY                                             # keep him on at his end
        if k > cap:
            v -= e * OVER_CAP * (k - cap)                               # end the spell
        if k == 1 and p.id in st.last_over:                             # a new spell: has he rested enough?
            need_rest = st.spell.get(p.id, 1) * (REST_PACE if not p.spin else REST_SPIN)
            if st.rested(p) < need_rest:
                v -= e * REST_SHORT * (need_rest - st.rested(p)) / max(1.0, need_rest)
        v -= reluctance(p, False)
        if _support(p):
            v += PART_SPREAD * need                                     # his share of the day, through the day
        if st.ball_age < NEW_BALL_OVERS * 6:                            # quicks share the new ball
            v += NEW_BALL_PACE if not p.spin else -NEW_BALL_PACE
        v -= e * INNINGS_LOAD * max(0.0, st.used.get(p.id, 0) / 6 - INNINGS_FREE)   # spread the work over the attack
        if later_days:
            v -= OVERWORK * max(0, st.day_overs.get(p.id, 0) + 1 - DAY_PLAN["spin" if p.spin else "pace"])
        return v
    return max(cands, key=score)


SPENT = 0.30                   # fatigue (log quality lost) past which a bowler is out of stamina (the match screen's stamina)
PART_SPREAD = 2.0              # log quality for a lesser bowler per unit of part_need
ENDGAME_OVERS = 15             # within this many overs of stumps or the end of the match, resting fades to nothing


def _front(p) -> bool:
    """One of the side's main bowlers: front-line by tier, else (no tiers) by the pool's own choice."""
    return p.tier == "front" if p.tier else p.frontline


def _support(p) -> bool:
    """A bowler behind the main ones: second-line or part-time by tier, else (no tiers) a bowler outside the front line.
    Someone who does not bowl at all is not one: he stays the last resort."""
    return p.tier in ("secondary", "part") if p.tier else (p.bowler and not p.frontline)


def _overs_left_today(st) -> int:
    """Overs left before stumps today (or the end of the match, if sooner)."""
    c = st.clock
    return max(1, min(DAY_BALLS - c["balls"] % DAY_BALLS, c["max"] - c["balls"]) // 6)


def part_need(st, bowlers) -> float:
    """The share of the overs left today that the front-line bowlers cannot bowl within the day their captain plans
    for them (DAY_PLAN less what each has bowled today): 0 when they can bowl the lot."""
    left = _overs_left_today(st)
    cap = sum(max(0, DAY_PLAN["spin" if p.spin else "pace"] - st.day_overs.get(p.id, 0)) for p in bowlers if _front(p))
    return max(0.0, (left - cap) / left)


def endgame(st) -> float:
    """How much later spells still matter: 1 with ENDGAME_OVERS or more left today, falling to 0 at the close."""
    return min(1.0, (_overs_left_today(st) - 1) / ENDGAME_OVERS)


NEW_BALL_OVERS, NEW_BALL_PACE = 12, 0.1
INNINGS_LOAD, INNINGS_FREE = 0.008, 20
DAY_PLAN = {"pace": 19, "spin": 22}       # overs in a day a captain plans for a bowler (a front-line quick goes 18-20); beyond, he is wary of
OVERWORK = 0.2                            # breaking him for the days to come (per over beyond)


CONTINUITY, OVER_CAP, REST_SHORT = 0.1, 0.15, 1.0
# overs of rest wanted per over of his last spell. Real Tests since 2016: the busiest quick of a 30-over block bowls
# 6.7 (10 at the 90th percentile); at 1.6 openers came straight back for a second full spell (8.6, 12)
REST_PACE, REST_SPIN = 3.0, 1.0


SPIN_CAP_HELP = 1.5                       # a spinner's planned spell x e^(this x the pitch's help to spin)


def spell_cap(p, c: Ctx | None = None) -> int:
    """Longest spell his captain plans (the cap costs OVER_CAP an over beyond, it does not forbid): quicks 5-7
    overs by fitness; spinners about a third longer on an average pitch, by how much the pitch helps them in
    context c: about 6 on a seamer, 12-14 on a turner or a worn last-day pitch, where real spinners bowl long."""
    fm = fit_mult(p, known=True)
    base = 5 if fm > 1.25 else (7 if fm < 0.65 else 6)
    if not p.spin:
        return base
    help_ = 0.0
    if c is not None and c.pitch:
        help_ = math.log(c.pitch.get("spin_wkt", 1.0) / c.pitch.get("spin_econ", 1.0))
    return max(4, round(base * 1.35 * math.exp(SPIN_CAP_HELP * help_)))


# ── captaincy ───────────────────────────────────────────────────────────────────────────────

def toss_choice(rng, rules: dict, pitch: dict, tac: TeamTactics | None) -> str:
    """'bat' or 'bowl' for the toss winner."""
    if tac and tac.toss in ("bat", "bowl"):
        return tac.toss
    air = pitch.get("air", 1.0)                                        # cloud over the first morning / the start
    if rules["innings_per_side"] == 2:
        green = pitch.get("pace_wkt", 1.0) * pitch.get("new_ball_pace", 1.0) * air
        return "bowl" if green > 1.12 and pitch.get("wear_spin", 1.0) < 1.05 else "bat"
    chase = 0.62 if rules["skill_format"] == "t20" else 0.5
    chase -= 0.25 * (pitch.get("spin_wkt", 1.0) - 1.0)                # a turner gets worse: bat first
    chase += 0.8 * (air - 1.0)                                         # under cloud: bowl first
    return "bowl" if rng.random() < chase else "bat"


# multi-day captaincy. Time is what the captains see on the clock less what the forecast says rain will take.
# Declaring the 3rd innings: at a lead the other side would have to chase at well above a 4th-innings rate in the
# overs left (DECL_RATE x md_run_rate(4), more in a short chase: DECL_SHORT e^(-overs/DECL_TAU)), capped at a
# lead no side chases. So a side 320 ahead with a day left declares overnight, rather than batting on to 460.
DECL_RATE, DECL_SHORT, DECL_TAU = 1.12, 1.6, 25.0
DECL_CAP = 430
DECL_MIN_OVERS = 12             # with fewer overs left there is no point declaring
# the follow-on: overs the attack has just bowled, weighted by the heat, against the time left to win the match
FO_TIRED, FO_FRESH = 110, 75


def time_left(clock: dict) -> float:
    """Balls left in the match as the captains see it: the clock less the rain they expect."""
    return max(0.0, clock["max"] - clock["balls"] - W.expected_loss(clock))


def enforce_follow_on(lead: int, clock: dict, bowled_balls: int, rules: dict, tac: TeamTactics | None) -> bool:
    fo = rules.get("follow_on_lead") or 200
    if lead < fo:
        return False
    if tac and tac.follow_on is not None:
        return tac.follow_on
    days = time_left(clock) / DAY_BALLS
    tired = bowled_balls / 6 * W.day_heat(clock)
    if days < 1.6:                                                     # no time to bat again and bowl them out
        return True
    if tired > FO_TIRED:                                               # his bowlers have just had a long day in the field
        return False
    if days < 2.6:
        return tired < FO_TIRED - 15 or lead >= 300
    return lead >= 350 and tired < FO_FRESH                            # modern captains bat again unless time is short


def declaration_target(clock: dict, inn_no: int) -> int | None:
    """Multi-day 3rd innings: the lead to declare at, for the time left now."""
    if inn_no != 3:
        return None
    ov = max(0.0, (time_left(clock) - 12) / 6)
    rate = md_run_rate(4) * (DECL_RATE + DECL_SHORT * math.exp(-ov / DECL_TAU))
    return int(min(DECL_CAP, rate * ov))


def should_declare(st, tac: TeamTactics | None) -> bool:
    left = time_left(st.clock)
    ahead = st.runs + st.lead
    played = st.clock["balls"] / DAY_BALLS * 5 / st.days               # days played, on a 5-day scale
    if st.inn_no == 1:
        return st.runs >= 650 or (st.runs >= 550 and played >= 1.5) or (st.runs >= 450 and played >= 1.85)
    if st.inn_no == 2:
        if st.runs >= 650 and ahead > 0:
            return True
        return (ahead >= 250 and left < 2.0 * DAY_BALLS) or (ahead >= 150 and left < 1.4 * DAY_BALLS)
    if st.inn_no == 3:
        tgt = tac.declare_lead if tac and tac.declare_lead else declaration_target(st.clock, 3)
        st.declare_at = tgt
        return left / 6 >= DECL_MIN_OVERS and tgt is not None and ahead >= tgt
    return False


def take_new_ball(st, bowlers) -> bool:
    """When the new ball is due: take it unless the spinners are doing the job better."""
    c, cn = st.ctx_for_over(st.over), st.ctx_for_over(st.over, new_ball=True)
    pace = [value(p, cn) - predicted_fatigue(st, p) for p in bowlers if p.frontline and not p.spin]
    spin = [value(p, c) for p in bowlers if p.frontline and p.spin]
    if not pace:
        return st.ball_age >= 100 * 6
    if spin and max(spin) > max(pace) + 0.1 and st.ball_age < 90 * 6:
        return False
    return True
