"""
How the state of a match shapes each ball, from formulas rather than learned per-over rates: every ball
starts from the format's average ball (data.base_cell), and the phases of an innings come out of what
happens in it.

    ball       the ball's condition h (1 = new): it ages with every ball bowled and with every run hit into
               the outfield (more for a boundary), at a rate set by the format's ball (a white ball goes
               soft fast; an ODI has one at each end; a red ball lasts). A hard new ball swings and seams
               (pace takes more wickets, least in a T20); Swing and the batter's New ball skill count where the
               ball is new; reverse swing needs an old one. Limited overs: how a pitch scores shows as the
               ball softens (pitch_age), so the powerplay plays much alike on every pitch.
    field      fielders allowed outside the circle: the shape of a ball's runs is real overs' with that field at the
               same runs per ball (data.result_shape: the powerplay ring's dots and fours, the spread field's
               singles); with the field up going hard costs less in ODIs (CIRCLE_GEAR).
    settled    a batter's confidence: a new batter scores slower for the same risk, as real ones do (SETTLE_NEW);
               in Tests he is a little more likely out too. It grows with every ball he faces and with his score
               (log; balls count for more the longer the format, CONF_W), moves with the form of his last 10 balls (runs and boundaries up, false shots down) and his
               control this innings, rises slowly and is hard to max; a break in play takes some away
               (SETTLE_BREAK). It matters less to a batter whose attacking stands out from his Ability (SETTLE_ATT).
    gear       the batter's aggression: one frontier of runs against risk per format, fitted on real
               internationals (GEAR_TARGETS): at the home gear he is his skills, each level up buys runs (more
               with Attack) at a price that rises the harder he goes, each level down buys safety (more with
               Defense); his average is best about two levels below home, too slow to bat a side's innings at.
               With the field up (limited overs) going hard costs less (CIRCLE_GEAR).
    rhythm     a bowler finds his rhythm over the first overs of a spell.
    read       a batter gets used to a bowler as he faces him (most in T20, where he is looking to hit).
    day        the batting side's day: one draw per innings moves its runs and wickets (DAY_SD).
    shake      a field change breaks both up: the batter loses some of his read, the bowler some rhythm,
               and the next balls are more volatile both ways, more than they move on average.

All effects are log multipliers centred on what an average ball sees, so an average player's averages stay
those of his skills; data.base_cell's scale (data/seed/engine_scale.json, tools/calibrate_engine.py) puts
the format's totals back where the average ball says they should be.
"""
from __future__ import annotations

import math
from functools import lru_cache

BALL_TAU = {"t20": 26.0, "odi": 34.0, "test": 130.0}     # legal balls (with that ball) for the new ball to fade
BALL_RUN = {"t20": 0.004, "odi": 0.004, "test": 0.003}   # wear per run hit into the outfield
BALL_BOUNDARY = 0.012                                     # extra wear when it hits the rope or the stands
NEW_W = {"t20": 0.08, "odi": 0.2, "test": 0.32}    # log pace wickets per unit of h above the innings' average ball (real
                                                 # T20Is: the powerplay's overs 2-6 lose wickets as the middle overs do,
                                                 # the first fewest; ODIs: the first ten overs about a fifth more wickets
                                                 # than the middle overs at the same runs: openers bat at the middle
                                                 # overs' tempo with two out, tactics.PP_PATH, flow.CIRCLE_GEAR; Tests:
                                                 # real overs 80-90, the second new ball against set batters, lose a
                                                 # quarter more wickets than overs 20-80, tactics.MD_NEW_BALL)
NEW_R = {"test": 0.15}   # log runs per unit of h above the innings' average ball (a design choice, Tests): a hard red ball
                         # comes on to the bat and races away, a soft old one is hard to time and to get off the square
                         # (new ball about +12%, an old ball about -3%; the second new ball brings runs as well as
                         # wickets). Limited overs keep none: their first overs are the slowest (two new batters).
REVERSE_H = 0.22              # multi-day: the ball reverses once it is this worn

FIELD_REF = 5

CONF_SCALE = {"t20": (20.0, 20.0), "odi": (40.0, 30.0), "test": (60.0, 30.0)}   # (balls, runs) of his confidence's log terms
CONF_W = {"t20": (1.0, 1.0), "odi": (1.2, 0.8), "test": (1.5, 0.5)}  # their weights: the longer the format, the more time
                                                                    # at the crease counts against runs (a quick 40 in a
                                                                    # Test is not being in); summing to 2 keeps CONF_K's marks
CONF_K = {"t20": 1.16, "odi": 1.45, "test": 1.27}  # settled = S^2 / (S^2 + K^2): 75% at 40 off 30 (T20), 80 off 94 (ODI), 60 off 120 (Test)
FORM_N, FORM_W = 10, 0.5                     # his last 10 balls: their form counts at this weight
FORM_RUN, FORM_HIT = 0.03, 0.05              # per run against the format's average ball, and a boundary (a shot that came off)
FORM_MOMENT = {1: 0.05, 2: 0.12, 3: 0.2}     # beaten or mistimed, edged or struck on the pad, a let-off (shot.MOMENT_TIER)
CTRL_W, CTRL_BALLS = 2.0, 20                 # control this innings against the format's (CTRL_AVG), in full after 20 balls
CTRL_AVG = {"t20": 0.80, "odi": 0.84, "test": 0.86}
SETTLE_BREAK = {"drinks": 0.1, "session": 0.2, "stumps": 0.45}   # share of his balls' confidence a break takes away
SETTLE_RPB = {"t20": 1.3, "odi": 0.85, "test": 0.55}        # runs per ball, for the average eye
PLAYED_IN_TAU = {"t20": 8.0, "odi": 12.0, "test": 20.0}    # the AI's sense of a batter having played himself in (balls)
# A new batter scores slower at the same risk: real full members' internationals since 2016 (tools/flow_report.py), his
# runs against the frontier for the risk he takes: T20I first 5 balls about -0.2 (log), 5-9 -0.07, set +0.06; ODI first
# 5 about -0.37. He is out as often early as later (limited overs), so his confidence moves his runs, not his risk.
SETTLE_NEW = {"t20": 0.32, "odi": 0.4, "test": 0.1}       # log runs given away on his first ball ...
SETTLE_SET = {"t20": 0.8, "odi": 0.3, "test": 0.5}         # ... gone by this settled meter (squared; fitted by balls faced;
                                                           # Tests: about 50 balls, playing himself in)
SETTLE_OUT = {"t20": 0.0, "odi": 0.0, "test": 0.3}        # log wickets per unit of the meter below the average (Tests)
# How much his confidence matters is his own: a batter whose attacking ((Tempo + Power) / 2) stands out from his Ability
# scores off the start and gains less from being in (Buttler, Head, Bairstow: about 0.6-0.75 of the effect); one
# whose Ability is built on Defense rather than shots (Kohli, Root, Latham) plays himself in (up to SETTLE_ATT_LIM's
# top). The measure centres near 0 in every format (SD 0.08-0.14 among the Test nations' top sevens), so the average
# batter keeps the fitted curve.
SETTLE_ATT, SETTLE_ATT_LIM = 2.5, (0.4, 1.5)
INNINGS_BALLS = {"t20": 17.0, "odi": 34.0, "test": 60.0}  # a typical stay, for centring

# The batting side's day: one draw per innings (log, on its runs and, the other way, its wickets) for what the pitch,
# the light, the dew and the side's form do to that innings alone. Real full members' T20Is: overs five apart in an
# innings correlate 0.18 (0.07 without it), the two innings' first ten overs only 0.39 (the shared pitch; 0.57 without
# it) (tools/flow_report.py).
# Limited overs are held below the fit (0.07): with the engine's spread of players and pitches it gave T20 first innings
# an SD of 50 against real T20Is' 42 and the IPL's 37 (33 at one ground in one season), ODIs 80 against 73, and fed runs
# of boundaries.
DAY_SD = {"t20": 0.07, "odi": 0.07, "test": 0.12}
DAY_PITCH = 0.3      # limited overs: the day swings more on a road (tactics.pitch_read; x1.05 at +0.15), less on a slow pitch

# Hit for a boundary, a bowler goes to his safe ball for the rest of the over (log runs per boundary already hit in it,
# at most two). Without it the engine's boundaries came in runs: real T20Is and the IPL hit a boundary straight after
# one about 1.15 times as often as after any other ball in the over, the engine 1.3-1.5 times (tools/flow_report.py).
HIT_BACK = {"t20": 0.08, "odi": 0.08, "test": 0.0}

RHYTHM, RHYTHM_TAU, RHYTHM_MEAN = 0.08, 1.5, 0.55         # log quality gained over a spell's first overs
READ = {"t20": 0.08, "odi": 0.07, "test": 0.06}            # log, batter on top of a bowler he has seen
READ_TAU, READ_MEAN = 9.0, 0.45
SHAKE_READ, SHAKE_RHYTHM = 0.5, 0.5                         # share of read / rhythm a field change takes away
SHAKE_SD, SHAKE_DECAY = 0.15, 0.8                           # extra log noise right after it, fading per ball


# Multi-day: the pitch through the match, by day of a five-day Test (a shorter match runs through the same days). Real
# full members' Tests since 2016 (tools/test_report.py), wickets per ball by day: pace 16.7, 19.4, 19.3, 19.7, 21.4 a
# thousand balls, spin 12.4, 16.1, 17.7, 19.6 (day 5: batting out time): the first day is the best to bat on, then
# every bowler gets a little more and spin a lot more. Log wickets on every bowler and on spin besides; a ground's own
# wear (its profile's wear_spin, measured in the third and fourth innings) comes in at WEAR_GROUND's share.
# WEAR_PACE and WEAR_RUNS are design choices: seam does less on the last day (log wickets, pace only) and runs come a
# little easier off every bowler (log runs, both econs), so a fourth-innings chase or rearguard is not a seamers' rout.
WEAR_ALL = (-0.1, 0.03, 0.0, -0.04, 0.0)
WEAR_SPIN = (-0.26, 0.04, 0.12, 0.2, 0.2)
WEAR_GROUND = (0.0, 0.5, 1.0, 1.4, 1.6)
WEAR_PACE = (0.0, 0.0, 0.0, 0.0, -0.15)
WEAR_RUNS = (0.0, 0.0, 0.0, 0.0, 0.05)


def _by_day(xs: tuple, day: int, days: int) -> float:
    e = min(4.0, day * 5.0 / max(1, days) + 2.5 / max(1, days) - 0.5)    # the middle of that day, on a Test's days
    i = int(e)
    return xs[i] + (xs[min(4, i + 1)] - xs[i]) * (e - i)


def wear_pitch(pitch: dict, day: int, days: int) -> dict:
    """Multi-day: the pitch on day `day` (0-based) of a `days`-day match, worn (WEAR_*): its wear_spin folded into
    spin_wkt so nothing counts it again."""
    p = dict(pitch)
    a = _by_day(WEAR_ALL, day, days)
    p["pace_wkt"] = p.get("pace_wkt", 1.0) * math.exp(a + _by_day(WEAR_PACE, day, days))
    p["spin_wkt"] = (p.get("spin_wkt", 1.0) * math.exp(a + _by_day(WEAR_SPIN, day, days))
                     * p.get("wear_spin", 1.0) ** _by_day(WEAR_GROUND, day, days))
    r = math.exp(_by_day(WEAR_RUNS, day, days))
    p["pace_econ"] = p.get("pace_econ", 1.0) * r
    p["spin_econ"] = p.get("spin_econ", 1.0) * r
    p["wear_spin"] = 1.0
    return p


def ball_ages(fmt: str, h: float, runs: int) -> float:
    """The ball's condition after one legal ball off which `runs` came off the bat."""
    h *= math.exp(-1.0 / BALL_TAU[fmt])
    if runs:
        h *= math.exp(-BALL_RUN[fmt] * runs - (BALL_BOUNDARY if runs >= 4 else 0.0))
    return h


@lru_cache(maxsize=4)
def h_profile(fmt: str) -> tuple:
    """Nominal condition by legal balls since the new ball (average runs per ball), its innings mean, and the
    mean of h^2 over the new-ball window (normaliser for Swing and the New ball skill)."""
    rpb, n, win = {"t20": 1.3, "odi": 0.85, "test": 0.55}[fmt], {"t20": 120, "odi": 150, "test": 480}[fmt], \
        {"t20": 36, "odi": 60, "test": 90}[fmt]
    hs, h = [], 1.0
    for _ in range(n):
        hs.append(h)
        h = math.exp(-1.0 / BALL_TAU[fmt] - BALL_RUN[fmt] * rpb - BALL_BOUNDARY * 0.1 * rpb) * h
    return tuple(hs), sum(hs) / n, sum(x * x for x in hs[:win]) / win


def project_h(fmt: str, h: float, balls: int) -> float:
    """What the ball will be like `balls` legal balls from now (nominal wear)."""
    hs = h_profile(fmt)[0]
    k = next((i for i, x in enumerate(hs) if x <= h), len(hs) - 1)
    return hs[min(len(hs) - 1, k + max(0, balls))]


def newness(fmt: str, h: float, pace: bool) -> tuple[float, float]:
    """(log wickets, log runs) of the ball's condition: a hard new ball does more for the quicks. In limited overs
    it does not bring runs (real first overs are the slowest of an innings: two new batters, flow.SETTLE_NEW); in
    Tests it comes on to the bat and a soft old ball is hard to score off (NEW_R), off every bowler."""
    d = h - h_profile(fmt)[1]
    return (NEW_W.get(fmt, 0.25) * d if pace else 0.0), NEW_R.get(fmt, 0.0) * d


def swing_weight(fmt: str, h: float) -> float:
    """Time weight of Swing / the New ball skill: where the ball is new (mean 1 over the new-ball window)."""
    return h * h / h_profile(fmt)[2]


@lru_cache(maxsize=4)
def settle_mean(fmt: str) -> float:
    """The average ball's settled meter: its mean over the balls of a stay of geometric length (average form)."""
    q, rpb = 1.0 / INNINGS_BALLS[fmt], SETTLE_RPB[fmt]
    return sum(q * (1 - q) ** k * settled(fmt, k, k * rpb) for k in range(int(40 / q)))


def settled(fmt: str, eye: float, runs: float = 0.0, form: float = 0.0, ctrl: float | None = None, faced: int = 0) -> float:
    """0 (new) .. 1 (never reached): his confidence. It grows with every ball he faces (eye: balls, less what breaks
    took away) and with his score, both on a log scale, moves with the form of his last FORM_N balls (form_value)
    and with his control this innings (share of balls without a false shot; None: not known), and rises slowly:
    S^2 / (S^2 + K^2), hard to get near the top. Balls count more than runs the longer the format (CONF_W)."""
    b, r = CONF_SCALE[fmt]
    wb, wr = CONF_W[fmt]
    x = wb * math.log(1.0 + max(0.0, eye) / b) + wr * math.log(1.0 + max(0.0, runs) / r) + FORM_W * form
    if ctrl is not None:
        x += CTRL_W * (ctrl - CTRL_AVG[fmt]) * min(1.0, faced / CTRL_BALLS)
    x = max(0.0, x)
    return x * x / (x * x + CONF_K[fmt] ** 2)


def form_value(fmt: str, runs: int, tier: int | None) -> float:
    """One ball's form: its runs against the average ball's, a boundary, less a false shot (tier: shot.MOMENT_TIER)."""
    return FORM_RUN * (runs - SETTLE_RPB[fmt]) + (FORM_HIT if runs >= 4 else 0.0) - FORM_MOMENT.get(tier or 0, 0.0)


def played_in(fmt: str, balls: int) -> float:
    """0 .. 1: how far a batter has played himself in by balls faced, as the AI's batting tactics judge it (faster
    than the settled meter, which shapes the ball itself)."""
    return 1.0 - math.exp(-balls / PLAYED_IN_TAU[fmt])


def _eye(fmt: str, g: float) -> float:
    u = max(0.0, 1.0 - g / SETTLE_SET[fmt])
    return -SETTLE_NEW[fmt] * u * u


@lru_cache(maxsize=4)
def eye_mean(fmt: str) -> float:
    """The average ball's scoring efficiency from confidence (_eye), over a stay of geometric length."""
    q, rpb = 1.0 / INNINGS_BALLS[fmt], SETTLE_RPB[fmt]
    return sum(q * (1 - q) ** k * _eye(fmt, settled(fmt, k, k * rpb)) for k in range(int(40 / q)))


def settle_weight(l: dict) -> float:
    """How much his settled meter matters to a batter of log skills l (1 = the fitted curve): less the more his
    attacking stands out from his Ability (SETTLE_ATT)."""
    rel = 0.5 * (l.get("tempo", 0.0) + l.get("power", 0.0)) - l.get("ability", 0.0)
    lo, hi = SETTLE_ATT_LIM
    return max(lo, min(hi, math.exp(-SETTLE_ATT * rel)))


def settle_mult(fmt: str, g: float, wt: float = 1.0) -> tuple[float, float]:
    """(wicket, scoring) multipliers of a batter's settled meter g: a new batter scores slower for the same risk,
    centred on the average ball's so that an average stay is his skills; wt (settle_weight) scales both."""
    return math.exp(-wt * SETTLE_OUT[fmt] * (g - settle_mean(fmt))), math.exp(wt * (_eye(fmt, g) - eye_mean(fmt)))


def rhythm(k: int, shake: float = 0.0) -> float:
    """Log quality from rhythm in the k-th over of a spell (less right after a field change)."""
    r = 1.0 - math.exp(-(k - 1) / RHYTHM_TAU)
    return RHYTHM * (r * (1 - SHAKE_RHYTHM * min(1.0, shake)) - RHYTHM_MEAN)


def read(fmt: str, balls: float) -> float:
    """Log edge a batter has over a bowler after facing him for `balls` balls this innings."""
    return READ[fmt] * (1.0 - math.exp(-balls / READ_TAU) - READ_MEAN)


def contest(fmt: str, k: int, seen: float, shake: float) -> tuple[float, float]:
    """(log wickets, log scoring) of the bowler's rhythm against the batter's read of him."""
    rh, rd = rhythm(k, shake), read(fmt, seen)
    return rh - 0.7 * rd, -rh + rd


# Limited overs: a hard new ball comes on to the bat on any surface; how a pitch scores (pace_econ, spin_econ) shows
# as the ball softens. Real full members' internationals since 2016 by the ground's pitch (tools/flow_report.py,
# powerplay section): from the bowling third of grounds to the batting third T20I powerplays score 9% more against 12%
# for the whole innings, ODI ones 10% against 16%; the engine, with the pitch on every ball, had 27% and 18% in the
# powerplay. Its wickets stay whole: real powerplays lose more of them on bowling pitches. Share of the pitch's runs
# on a brand new ball; the rest comes in as it softens. Not made up later: an old ball given more than the
# whole pitch made a road's death overs flatter still (tests/test_match_results.py CaptainsMatch).
PITCH_NEW = {"t20": 0.0, "odi": 0.0}


def pitch_age(fmt: str, h: float) -> float:
    """Limited overs: exponent on the pitch's runs for a ball in condition h: PITCH_NEW on a new ball, in full once
    the ball is as worn as an innings's average ball (h_profile; about the eighth over of a T20, the tenth of an ODI)."""
    n = PITCH_NEW.get(fmt)
    if n is None:
        return 1.0
    return min(1.0, n + (1.0 - n) * (1.0 - h) / (1.0 - h_profile(fmt)[1]))


def new_ball_pitch(h: float) -> float:
    """Exponent on a pitch's new-ball help for the quicks: all of it on a new ball, fading as it softens."""
    return min(1.0, 2.0 * h)


# Stages of a limited-overs innings for pitch_course: (label, over), the ball's condition read at that over's start.
COURSE_OVERS = {"t20": (("First overs", 1), ("End of powerplay", 6), ("Middle overs", 12), ("Death overs", 18)),
                "odi": (("First overs", 2), ("End of powerplay", 10), ("Middle overs", 30), ("Death overs", 45))}


def pitch_course(fmt: str, pitch: dict, days: int | None = None) -> list[tuple[str, dict]]:
    """How a pitch is expected to play through a match, before the weather: [(label, pitch as it plays then)].
    Multi-day (days given): each day worn (wear_pitch). Limited overs, the same in both innings: through an innings
    on the nominal ball (h_profile), a hard new ball helping the quicks (newness) and the pitch's runs coming in as it
    softens (pitch_age); new_ball_pace and wear_spin play no part there, so they read 1."""
    if days:
        return [(f"Day {d + 1}", wear_pitch(pitch, d, days)) for d in range(days)]
    hs = h_profile(fmt)[0]
    out = []
    for label, over in COURSE_OVERS[fmt]:
        balls = (over - 1) * 6 // (2 if fmt == "odi" else 1)      # an ODI has a new ball at each end
        h = hs[min(len(hs) - 1, balls)]
        p = dict(pitch, new_ball_pace=1.0, wear_spin=1.0)
        p["pace_wkt"] = pitch.get("pace_wkt", 1.0) * math.exp(newness(fmt, h, True)[0])
        for k in ("pace_econ", "spin_econ"):
            p[k] = pitch.get(k, 1.0) ** pitch_age(fmt, h)
        out.append((f"{label} (over {over})", p))
    return out


GEAR_STEP = 0.13               # log scoring per aggression level (live.AGGR_STEP): level 5 is a = 0
A_LO, A_HI = -4 * GEAR_STEP, 5 * GEAR_STEP
# What a gear costs: one frontier between runs and risk. x = log runs against the format's home gear (typical: where
# its batters play, so where a batter is exactly his skills); log wickets f(x), whose slope (wickets per run) rises
# with the pace: f'(x) = max(EPS_MIN, eps + 2 kap x), with its own curvature below home where given (kap_dn). His
# average is best where f' = 1: in every format below home (eps > 1) and slow there, so going for average wastes balls
# a side cannot spare; above home every run costs at least as much as the last. T20 and Tests about level 4 (x0.71
# and x0.82 of his runs). ODIs about level 3, SR about 60-65 for an average set batter, twice the balls per dismissal
# of home and a third more average: milking singles off men in the deep keeps wickets but cannot make 50 overs pay
# (kap_dn). The slog's price is real full members' internationals since 2016 (tools/flow_report.py): from the middle
# overs to the death a T20I set batter's runs rise 0.21 (log) for 0.59 more wickets; an ODI set batter's death overs
# (0.55 above home) cost three to four times the wickets, each run as dear as the last (kap 0). Tests: level 9 (SR
# about 85 for an average batter) halves his average.
GEAR_TARGETS = {
    "t20": dict(eps=2.25, kap=1.8, typical=6.5),
    "odi": dict(eps=2.4, kap=0.0, kap_dn=1.54, typical=6.5),
    "test": dict(eps=1.63, kap=1.57, typical=5.5),
}
EPS_MIN = 0.3                  # however far he digs in, going slower still buys a little safety
K_ATT, K_DEF = 1.0, 1.0        # each level's runs scale with his log Attack ((Tempo + Power) / 2); digging in, its safety
                               # with his Defense (his real pace is in his skills already)
ATT_FLOOR = -0.3               # however little Attack he has, going up still brings runs
# With the field up a batter can go over the top: per fielder fewer outside the circle than FIELD_REF, each log run of
# intent above CIRCLE_X (a level below home) costs this much less in log wickets. ODIs: two out in the first ten overs
# let an opener counter-attack the new ball (real ODI powerplays score as the middle overs do for about a fifth more
# wickets, though the new ball swings); one fewer out in the middle overs. T20 powerplays are calibrated without it.
# Only up to CIRCLE_TOP (a level above home, where openers bat): past it every run costs in full, or a slogging opener
# kept his average (level 10 in an ODI powerplay: SR 200 at an average of 80).
CIRCLE_GEAR, CIRCLE_X, CIRCLE_TOP = {"odi": 0.3}, -GEAR_STEP, GEAR_STEP


def home(fmt: str) -> float:
    """The format's home gear (log intent from level 5)."""
    return ((GEAR_TARGETS.get(fmt) or GEAR_TARGETS["odi"])["typical"] - 5) * GEAR_STEP


def frontier(fmt: str, x: float) -> float:
    """Log wickets of going x (log runs) above the format's home gear, for the average batter."""
    t = GEAR_TARGETS.get(fmt) or GEAR_TARGETS["odi"]
    e = t["eps"]
    if x >= 0:
        return e * x + t["kap"] * x * x
    k = t.get("kap_dn", t["kap"])
    x0 = (EPS_MIN - e) / (2 * k)                 # below this the slope is EPS_MIN
    if x >= x0:
        return e * x + k * x * x
    return e * x0 + k * x0 * x0 + EPS_MIN * (x - x0)


def gear(l: dict, a: float, fmt: str, n_out: int = FIELD_REF) -> tuple[float, float]:
    """(log wicket, log scoring) of batting in gear a (log intent from level 5, GEAR_STEP a level) for a batter of
    log skills l. At the format's home gear he is exactly his skills (0, 0); away from it each level is GEAR_STEP of
    runs, more for a batter with Attack (K_ATT), and the wickets follow the frontier: going up gets dearer the harder
    he goes, digging in buys safety (more with Defense, K_DEF). How set he is and the bowler act on the ball itself
    (settle_mult; the bowler's skills and the delivery), not on what a gear costs. With n_out fielders out, fewer
    than FIELD_REF, going hard costs less, up to CIRCLE_TOP (CIRCLE_GEAR)."""
    x = a - home(fmt)
    k = math.exp(max(ATT_FLOOR, K_ATT * 0.5 * (l.get("tempo", 0.0) + l.get("power", 0.0))))
    w = frontier(fmt, x)
    if x < 0:
        w *= math.exp(K_DEF * l.get("defense", 0.0))
    if n_out < FIELD_REF and x > CIRCLE_X:
        w -= CIRCLE_GEAR.get(fmt, 0.0) * (FIELD_REF - n_out) * (min(x, CIRCLE_TOP) - CIRCLE_X)
    return w, k * x


GEAR_GRID = tuple(A_LO + (A_HI - A_LO) * i / 180 for i in range(181))
