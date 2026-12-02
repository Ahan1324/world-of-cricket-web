"""
One innings, ball by ball: the state tactics read, extras, strike, wickets, the scorecard and
(optionally) a ball-by-ball log with each delivery's speed and movement.

Every ball starts from the format's average ball (data.base_cell); what happens in the innings shapes
it (flow.py: the ball's condition, the fielding circle, settled batters, bowlers' rhythm, batters' read of
a bowler, field changes) together with each side's intent (tactics.py).

Multi-day time: 90 overs a day in three sessions; a break lets batters lose some of their eye (the
settled meter drops, more at stumps) and bowlers recover; a day's workload tires the quicks; the
pitch wears day by day (flow.wear_pitch: the first day is the best to bat on, then every bowler gets a little
more and spin a lot more; spin's Turn grows, Flight fades).

Weather (engine/weather.py): each day plays on that day's pitch (cloud helps the new ball swing, sun bakes
the pitch), heat tires bowlers and batters faster, rain and bad light take time off the clock (a long
stoppage rests everyone like a break), and a limited-overs chase can be cut short with a revised target.
"""
from __future__ import annotations

import math
import random

from . import flow as F
from . import orders as O
from . import shot as S
from . import tactics as T
from .. import weather as W
from .ball import Ball, acc, dismissal, early_window, play, run_out, runs_only
from .cvap import Meter
from .data import base_cell, lo_cell, md_cell, NEUTRAL_PITCH
from .delivery import Ctx, bowl
from .orders import LEG_WIDES

DAY = 540                        # balls in a day (90 overs)
SESSION = 180
CHANGEOVER = 12                  # balls of time lost between innings
DRINKS = {"t20": (10,), "odi": (14, 28, 42)}   # limited overs: drinks after these overs (multi-day: mid-session)
CLOSE_CATCH = 1.4                # a close field: more of the wickets are catches


def _ball_notes(d, st, bw, bat, field: str, n_out: int, tire: float, late: bool, safe, shake: float, fit) -> dict:
    """What the log keeps of a ball beyond the delivery itself, for the commentary: its execution against his
    norm on runs (q, + good, as shot.read sees it) and on wickets (wq, log), a loose ball, the field (fit: how it
    suits him, captain's matches), fielders out, his safe ball after a boundary (flow.HIT_BACK), his tiredness and a
    long spell, a field change still unsettling them, a free hit, the ball's condition (1 new) and how set and tired
    the batter is. Defaults are left out to keep saved logs small."""
    out = dict(q=round(max(-2.0, min(2.0, -(d.r_log - d.s_r) / 0.15)), 1), wq=round(d.w_log - d.s_w, 2),
               field=field, n_out=n_out, tire=round(tire, 2), h=round(st.ball_h, 2))
    for k, v in (("loose", d.loose), ("safe", bool(safe)), ("late", late), ("fh", st.free_hit),
                 ("shake", round(shake, 2) if shake > 0.05 else 0), ("fit", round(fit, 2) if fit else 0),
                 ("bf", round(st.bfat.get(bat.id, 0.0), 2))):
        if v:
            out[k] = v
    return out


def _tally(ev: dict, st, bat: str, bw: str) -> dict:
    """After the ball, for the commentary's milestones and match situation: the batter's score and balls, the
    bowler's wickets, the team's runs and wickets, and the chase's target and the innings' balls if there are any."""
    inn = st.inn
    c, b = inn.bat[bat], inn.bowl[bw]
    ev.update(sc=c["runs"], bb=c["balls"], bwk=b["wkts"], tr=inn.runs, tw=inn.wkts)
    if st.target is not None:
        ev["tgt"] = st.target
    if st.limit:
        ev["lim"] = st.limit
    return ev


class Innings:
    def __init__(self, team: str, batters: list, bowlers: list):
        self.team, self.batters, self.bowlers = team, batters, bowlers
        self.runs = self.wkts = self.balls = self.extras = 0
        self.declared = False
        self.target = None               # limited overs: a chase's target, revised if rain cut it short
        self.rain_cut = self.rain_end = False
        self.bat = {p.id: dict(id=p.id, runs=0, balls=0, fours=0, sixes=0, out=False, how=None, batted=False) for p in batters}
        self.bowl = {p.id: dict(id=p.id, balls=0, runs=0, wkts=0, maidens=0, wides=0, noballs=0) for p in bowlers}
        self.order = [p.id for p in batters]
        self.bowl_order: list = []       # bowlers in the order they came on, for the card
        self.fow: list = []
        self.speeds: dict = {}
        self.cvap = False                # limited overs: batting and bowling cards carry CVAP (engine/match/cvap.py)
        self.ph_bat: dict | None = None  # limited overs: id -> per phase (powerplay, middle, death) [runs, balls, out, 4s, 6s, cvap]
        self.ph_bowl: dict | None = None  # id -> per phase [balls, runs, wkts, cvap]

    def load(self, card: dict) -> "Innings":
        """Its card so far, for a match taken up part way (engine/challenge.py). The card's players may include some
        no longer in the XI (a concussion substitute's man); a figure the source lacks may be None."""
        self.runs, self.wkts, self.balls = card["runs"], card["wkts"], card["balls"]
        self.extras, self.declared = card.get("extras", 0), bool(card.get("declared"))
        for b in card.get("batting", []):
            self.bat[b["id"]] = dict(id=b["id"], runs=b["runs"], balls=b.get("balls"), fours=b.get("fours"),
                                     sixes=b.get("sixes"), out=bool(b.get("out")), how=b.get("how"), batted=True)
        done = [b["id"] for b in card.get("batting", [])]
        self.order = done + [i for i in self.order if i not in done]
        for b in card.get("bowling", []):
            self.bowl[b["id"]] = dict(id=b["id"], balls=b.get("balls"), runs=b["runs"], wkts=b["wkts"],
                                      maidens=b.get("maidens"), wides=b.get("wides", 0), noballs=b.get("noballs", 0))
        self.bowl_order = [b["id"] for b in card.get("bowling", [])]
        self.fow = [dict(x) for x in card.get("fow", [])]
        return self

    def came_on(self, pid: str):
        if pid not in self.bowl_order:
            self.bowl_order.append(pid)

    def bowl_on(self, pid: str) -> int:
        return self.bowl_order.index(pid) if pid in self.bowl_order else len(self.bowl_order)

    def card(self) -> dict:
        cv = (lambda v: dict(v, cvap=round(v.get("cvap", 0.0), 2))) if self.cvap else dict
        if self.ph_bat is not None:
            base = cv
            cv = lambda v: dict(base(v), ph=_ph_round((self.ph_bat if "fours" in v else self.ph_bowl).get(v["id"])))
        bowling = []
        for v in sorted(self.bowl.values(), key=lambda v: self.bowl_on(v["id"])):
            if v["balls"] or v["wides"] or v["noballs"] or v["runs"]:
                s = self.speeds.get(v["id"])
                bowling.append(dict(cv(v), speed_avg=round(s[0] / s[1], 1), speed_max=round(s[2], 1)) if s else cv(v))
        extra = dict(target=self.target, rain_cut=True, rain_end=self.rain_end) if self.rain_cut else {}
        return dict(team=self.team, runs=self.runs, wkts=self.wkts, balls=self.balls, extras=self.extras, declared=self.declared,
                    **extra, batting=[cv(self.bat[i]) for i in self.order if self.bat[i]["batted"]], bowling=bowling, fow=self.fow)


class State:
    """What the tactics see."""

    def __init__(self, rules, inn: Innings, *, target, inn_no, clock, lead, pitch, rng):
        self.rules, self.inn = rules, inn
        self.fmt = rules["skill_format"]
        self.limited = rules["innings_per_side"] == 1
        self.bpo = rules["balls_per_over"]
        self.limit = rules["balls_per_innings"]
        self.max_b = rules["max_balls_per_bowler"]
        self.days = rules.get("days", 5)
        self.target, self.inn_no, self.clock, self.lead = target, inn_no, clock, lead
        self.pitch = pitch
        self.base_pitch = pitch
        self.wx_day = None                    # multi-day: the day whose weather self.pitch is for
        self.ball_age = 0
        self.free_hit = False
        self.settle: dict = {}                # batter id -> balls of confidence (less what breaks took): settled()
        self.form: dict = {}                  # ... -> form of his last flow.FORM_N balls
        self.ctrl: dict = {}                  # ... -> [balls with shots read, of them played without a false shot]
        self.wkt_balls: list = []
        self.last_bowler = None
        self.used: dict = {}
        self.spell: dict = {}
        self.last_over: dict = {}
        self.day_overs: dict = {}
        self.ses_overs: dict = {}             # bowler -> overs this session (multi-day)
        self.fat: dict = {}                   # bowler -> spell fatigue (log quality lost), tactics.drain
        self.fat0: dict = {}                  # ... and as it was before this over (the page drains it ball by ball)
        self.legal = 0                        # legal balls of this over bowled
        self.load: dict = {}                  # bowler -> the day's load (multi-day), tactics.day_load
        self.bfat: dict = {}                  # batter -> fatigue (log), tactics.bat_drain
        self.ai_noise: dict = {}
        self.declare_at = None
        self.aggr = None                      # the captain's batting aggression for the striker (log intent), else the AI's
        self.cap_mod = None                   # the captain's orders on this ball (orders.py: aggression response, field)
        self.cap_field = None                 # the captain's field on this ball, when his side bowls
        self.n_ov = 20 if self.fmt == "t20" else 50
        self.balls_h = [1.0, 1.0]             # the ball's condition (flow.py); an ODI has a ball at each end
        self.seen: dict = {}                  # (batter, bowler) -> balls he has faced from him this innings
        self.shake: dict = {}                 # (bowler, batter) -> how recently the field was changed (1 = now)
        self.last_field: dict = {}            # (bowler, batter) -> the field on the last ball between them
        self.bowler = None                    # the bowler on now
        self.to_come: list = []               # batters still to come in, in order
        self.hit: dict = {}                   # a captain's match, his side batting: bowler -> runs above par in his spell
        self.farm = None                      # a captain's match: the set batter keeping the strike (keep_strike)

    runs = property(lambda s: s.inn.runs)
    heat = property(lambda s: s.pitch.get("heat", 1.0))
    wkts = property(lambda s: s.inn.wkts)
    balls = property(lambda s: s.inn.balls)
    over = property(lambda s: s.inn.balls // s.bpo)

    @property
    def over_eq(self) -> int:
        return self.eq_of_ball(self.inn.balls)

    def eq_of_ball(self, b: int) -> int:
        return min(self.n_ov - 1, int(b * self.n_ov * 6 / self.limit) // 6) if self.limit else 0

    def end(self, over: int | None = None) -> int:
        """Which ball: an ODI's two new balls are used from one end each."""
        return (self.over if over is None else over) % 2 if self.limited and self.fmt == "odi" else 0

    @property
    def ball_h(self) -> float:
        return self.balls_h[self.end()]

    def new_ball(self) -> None:
        self.balls_h = [1.0, 1.0]

    def recent_wkts(self, n: int) -> int:
        return sum(1 for b in self.wkt_balls if self.inn.balls - b < n)

    def ctx_for_over(self, o: int, new_ball: bool = False) -> Ctx:
        ahead = (o - self.over) * self.bpo // (2 if self.fmt == "odi" and self.limited else 1)
        h = 1.0 if new_ball else F.project_h(self.fmt, self.balls_h[self.end(o)], ahead)
        if self.limited:
            b = o * self.bpo
            return Ctx(self.fmt, True, over_eq=self.eq_of_ball(b), pitch=self.pitch, balls_inn=b, inn_no=self.inn_no,
                       ball_h=h)
        age = 0 if new_ball else self.ball_age + (o - self.over) * 6
        return Ctx(self.fmt, False, ball_age=age, inn_no=self.inn_no, day=self.clock["balls"] / DAY, days=self.days,
                   pitch=self.pitch, ball_h=h)

    def settled(self, pid: str) -> float:
        """His confidence now (flow.settled): balls faced, his score, his last balls' form and his control."""
        card, c = self.inn.bat.get(pid) or {}, self.ctrl.get(pid)
        return F.settled(self.fmt, self.settle.get(pid, 0.0), card.get("runs", 0), sum(self.form.get(pid, ())),
                         c[1] / c[0] if c and c[0] else None, c[0] if c else 0)

    def ctx(self) -> Ctx:
        if self.limited:
            return Ctx(self.fmt, True, over_eq=self.over_eq, pitch=self.pitch, balls_inn=self.inn.balls, inn_no=self.inn_no,
                       ball_h=self.ball_h)
        return Ctx(self.fmt, False, ball_age=self.ball_age, inn_no=self.inn_no, day=self.clock["balls"] / DAY,
                   days=self.days, pitch=self.pitch, balls_inn=self.inn.balls, ball_h=self.ball_h)

    def next_spell_over(self, p) -> int:
        return self.spell.get(p.id, 0) + 1 if p.id in self.last_over and self.over - self.last_over[p.id] <= 2 else 1

    def rested(self, p) -> int:
        return self.over - self.last_over[p.id] - 1 if p.id in self.last_over else 99


def _ph_round(ph):
    return [[round(x, 2) if isinstance(x, float) else x for x in row] for row in ph] if ph else None


def _phase_snap(inn: Innings, bw) -> tuple:
    b = inn.bowl[bw.id]
    return ({i: (c["runs"], c["balls"], c["out"], c["fours"], c["sixes"], c.get("cvap", 0.0)) for i, c in inn.bat.items()},
            (b["balls"], b["runs"], b["wkts"], b.get("cvap", 0.0)))


def _phase_add(inn: Innings, snap: tuple, bw, ph: int) -> None:
    """What the over added to each card goes to its phase."""
    for i, c in inn.bat.items():
        r0, b0, o0, f0, s0, v0 = snap[0][i]
        now = (c["runs"], c["balls"], c["out"], c["fours"], c["sixes"], c.get("cvap", 0.0))
        if now != (r0, b0, o0, f0, s0, v0):
            row = inn.ph_bat.setdefault(i, [[0, 0, 0, 0, 0, 0.0] for _ in range(3)])[ph]
            row[0] += now[0] - r0; row[1] += now[1] - b0; row[2] += int(now[2]) - int(o0)
            row[3] += now[3] - f0; row[4] += now[4] - s0; row[5] += now[5] - v0
    b = inn.bowl[bw.id]
    row = inn.ph_bowl.setdefault(bw.id, [[0, 0, 0, 0.0] for _ in range(3)])[ph]
    for k, (now, was) in enumerate(zip((b["balls"], b["runs"], b["wkts"], b.get("cvap", 0.0)), snap[1])):
        row[k] += now - was


def md_phase(p, ball_age: int, inn_no: int) -> int:
    """Multi-day phase by bowler type, as in the ingestion (for evidence)."""
    age_ov = ball_age // 6
    if p.spin:
        return 2 if age_ov >= 50 else (1 if inn_no >= 3 else 0)
    return 0 if age_ov < 15 else (1 if age_ov < 50 else 2)


FRONTLINE = 5


def _pool(fielders, pitch, limited: bool):
    """
    Bowling options as the captain sees them. With bowler tiers (engine/bowler_tiers.py): the front-line bowlers
    are the frontline attack, then secondary and part-time bowlers in that order. Without them: his five best
    bowlers are the frontline attack. The best of the rest are there if needed (enough for every quota, and to
    rest a tired attack).
    """
    if any(p.tier for p in fielders):
        order = {"front": 0, "secondary": 1, "part": 2}
        pool = sorted(fielders, key=lambda p: (order.get(p.tier, 3), -(p.kl["attack"] + p.kl["control"]), p.id))
        for p in pool:
            p.frontline = p.tier == "front"
        n = 7 if limited else 8
        bowlers = [p for p in pool if p.tier in order][:n]
        if len(bowlers) < n:
            bowlers += [p for p in pool if p not in bowlers][:n - len(bowlers)]
        return bowlers
    pool = sorted(fielders, key=lambda p: (-(p.kl["attack"] + p.kl["control"] + (0 if p.bowler else -1)), p.id))
    spec = [p for p in pool if p.bowler]
    for i, p in enumerate(pool):
        p.frontline = p in spec[:FRONTLINE]
    n = 7 if limited else 8
    bowlers = spec[:n]
    if len(bowlers) < n:
        bowlers += [p for p in pool if p not in bowlers][:n - len(bowlers)]
    return bowlers


def play_innings(rng, rules: dict, inn: Innings, fielders: list, *, target: int | None = None, inn_no: int = 1,
                 clock: dict | None = None, lead: int = 0, pitch: dict | None = None, rec: dict | None = None,
                 tac_bat=None, tac_bowl=None, log: list | None = None, captain=None, bat_team=None, bowl_team=None,
                 cut: dict | None = None, resume: dict | None = None, **_) -> Innings:
    """Bats until all out, the over / time limit, the target, or a declaration (multi-day). cut: limited overs,
    rain in the chase (engine/weather.py cut_chase): at which ball, and the first innings' runs and resources.
    resume: the innings taken up part way (engine/challenge.py): {card, striker, non, ball_age, new_day}."""
    pitch = pitch or NEUTRAL_PITCH
    st = State(rules, inn, target=target, inn_no=inn_no, clock=clock, lead=lead, pitch=pitch, rng=rng)
    limited, bpo, limit, fmt = st.limited, st.bpo, st.limit, st.fmt
    max_b = st.max_b or 10 ** 9
    if not limited:
        _weather_day(st)
        st.declare_at = T.declaration_target(clock, inn_no) if not (tac_bat and tac_bat.declare_lead) else tac_bat.declare_lead
    order = list(inn.batters)
    keeper = next((p for p in fielders if p.keeper), None)
    if resume is None:
        striker, non, nxt = 0, 1, 2
        for i in (0, 1):
            inn.bat[order[i].id]["batted"] = True
            st.settle[order[i].id] = 0.0
            st.form.pop(order[i].id, None)
            st.ctrl.pop(order[i].id, None)
    else:
        striker, non, nxt = _resume(st, inn, order, resume)
    st.to_come = order[nxt:]
    bowlers = _pool(fielders, pitch, limited)
    st.ai_noise = {p.id: rng.gauss(0, 0.07) for p in bowlers}      # captains are not perfect judges
    day = rng.gauss(0.0, F.DAY_SD.get(fmt, 0.1) * (math.exp(F.DAY_PITCH * T.pitch_read(pitch)) if limited else 1.0))
    day_w, day_r = math.exp(-day - 0.5 * day * day), math.exp(day - 0.5 * day * day)
    for p in bowlers:
        st.used[p.id] = (inn.bowl.get(p.id) or {}).get("balls") or 0
    early_n = early_window(fmt)
    due_new = rules.get("new_ball_after_overs")
    meter = Meter(inn, fmt, limit, target) if limited and limit else None
    inn.cvap = meter is not None
    if limited and fmt in ("t20", "odi"):
        inn.ph_bat, inn.ph_bowl = {}, {}

    def done():
        if inn.wkts >= 10 or (st.limit and inn.balls >= st.limit) or (st.target is not None and inn.runs >= st.target):
            return True
        return not limited and clock["balls"] >= clock["max"]

    while not done():
        over = st.over
        if cut is not None and not cut.get("done") and inn.balls >= cut["at"]:     # rain stops the chase
            cut["done"] = True
            st.limit, st.target, over_ = W.cut_chase(cut, inn.balls, inn.wkts, st.limit, bpo, fmt)
            inn.target, inn.rain_cut = st.target, True
            if captain is not None:
                captain.rain(dict(kind="cut", target=st.target, overs=st.limit // bpo, ended=over_))
            if meter is not None:
                meter.left, meter.target = st.limit, st.target
            _rest(st, False, [order[striker], order[non]])
            if over_:
                inn.rain_end = True
                break
            if done():
                break
        if not limited:
            before = clock["balls"]
            lost = W.rain_due(clock)
            if lost:                                   # rain or bad light: time lost, and a rest if it crossed a break
                if captain is not None:
                    days = (clock.get("wx") or {}).get("days") or [{}]
                    light = days[min(before // DAY, len(days) - 1)].get("light")
                    captain.rain(dict(kind="light" if light else "rain", overs=lost // 6, day=before // DAY + 1))
                if not _breaks(st, before, clock["balls"], [order[striker], order[non]]) and clock["balls"] - before >= 30:
                    _rest(st, False, [order[striker], order[non]])
                if clock["balls"] >= clock["max"]:
                    break
            _weather_day(st)
        pitch = st.pitch
        if captain is not None:                        # between overs: the captain's calls for the over to come
            captain.crease(order[striker], order[non])
            captain.over_start(st, inn_no, over, bat_team, bowl_team)
        if not limited:
            if captain is not None and captain.team == bat_team:
                pass                                   # he declares once he has seen who bowls (below)
            elif T.should_declare(st, tac_bat):
                inn.declared = True
                break
            if due_new and st.ball_age >= due_new * 6 and not (captain is not None and captain.team == bowl_team):
                if T.take_new_ball(st, bowlers):
                    st.ball_age = 0
                    st.new_ball()
        st.at_crease = (order[striker], order[non])  # the AI's bowler reads their hands (tactics.crease_matchup)
        if captain is not None and captain.team == bowl_team:
            bw = captain.choose_bowler(st, bowlers, inn_no, over, bat_team, bowl_team)
            if not limited and due_new and st.ball_age >= due_new * 6 and captain.new_ball(inn_no, over):
                st.ball_age = 0                        # asked for while he chose the over's bowler
                st.new_ball()
        else:
            bw = T.plan_over(st, bowlers, tac_bowl)
        st.bowler = bw                                 # before the captain's stop: what he sees is against this bowler
        if captain is not None and captain.team == bat_team:
            captain.over_ready(st, inn_no, over, bw)
            if not limited and captain.declares(inn_no, over):
                inn.declared = True
                break
        k = st.next_spell_over(bw)
        st.spell[bw.id] = k
        st.last_over[bw.id] = over
        st.last_bowler = bw.id
        inn.came_on(bw.id)
        st.fat0, st.legal = dict(st.fat), 0
        for p in bowlers:                              # the others rest (the bowler at the other end hardly)
            if p is not bw and st.fat.get(p.id):
                st.fat[p.id] *= T.REST_IN_SPELL if st.last_over.get(p.id) == over - 1 else T.REST
        st.fat[bw.id] = st.fat.get(bw.id, 0.0) + T.drain(bw, k) * st.heat
        if not limited:
            st.load[bw.id] = st.load.get(bw.id, 0.0) + T.day_load(bw, st.day_overs.get(bw.id, 0),
                                                                  st.ses_overs.get(bw.id, 0)) * st.heat
        tire = T.tire_mult(st, bw)
        late = k >= T.long_spell(bw, fmt)
        if rec is not None:
            xb = acc(rec, bw.id, fmt)
            xb["ov"] += 1
            xb["sp"] += k == 1
        typ = "spin" if bw.spin else "pace"
        legal, over_runs, over_hits = 0, 0, 0
        hit_back = F.HIT_BACK.get(fmt, 0.0) if limited else 0.0
        over_clock = clock["balls"] if not limited else None
        ph = T.lo_phase(fmt, st.over_eq) if inn.ph_bat is not None else None
        snap = _phase_snap(inn, bw) if ph is not None else None
        while legal < bpo and not done():
            if captain is not None:
                captain.before_ball(st, order[striker], order[non], bw, bat_team, bowl_team, inn_no, st.target)
            c = st.ctx()
            cell = base_cell(fmt)
            hcell = lo_cell(fmt, c.over_eq) if limited else md_cell(inn_no, st.ball_age)   # real rates, for CVAP
            work = st.day_overs.get(bw.id, 0) if not limited else 0
            d = bowl(rng, bw, c, tire, work)
            if over_hits and hit_back:                 # hit for a boundary this over: his safe ball (flow.HIT_BACK)
                d.r_log -= hit_back * min(2, over_hits)
            bat = order[striker]
            # the field: the circle, the captain's orders (or the AI's batting response), and a change of field
            fkey = st.cap_field or "balanced"
            mu = (bw.id, bat.id)
            if st.last_field.get(mu, fkey) != fkey:
                st.shake[mu] = 1.0
                for x in (order[striker], order[non]):
                    if (x.id, bw.id) in st.seen:
                        st.seen[(x.id, bw.id)] *= 1 - F.SHAKE_READ
            st.last_field[mu] = fkey
            sh = st.shake.get(mu, 0.0)
            if sh > 0.01:                              # unsettled both ways: more volatile, the same on average
                sd = F.SHAKE_SD * sh
                d.w_log += rng.gauss(0.0, sd) - sd * sd / 2
                d.r_log += rng.gauss(0.0, sd) - sd * sd / 2
            n_out = O.fielders_out(rules, limited, inn.balls, c.over_eq)
            if captain is not None:                    # shot by shot (shot.py): aggression, the field and the circle act through it
                syn = O.synergy(bw, fkey, bat)
                mod = (O.SYN_W * syn, -O.SYN_S * syn, 0.0, 0.0, 0.0)
            else:
                mod = st.cap_mod
            g_ = st.settled(bat.id)
            sw_, sr_ = F.settle_mult(fmt, g_, F.settle_weight(bat.l))
            cw, cr = F.contest(fmt, k, st.seen.get((bat.id, bw.id), 0.0), sh)
            nw, nr = F.newness(fmt, st.ball_h, typ == "pace")
            ctx_w, ctx_r = math.exp(cw + nw), math.exp(cr + nr)
            ev = dict(inn=inn_no, over=over, over_eq=c.over_eq, ball=legal + 1, bowler=bw.id, batter=bat.id, non=order[non].id, speed=d.speed,
                      style=bw.kind, length=d.length, variation=d.variation, swing=d.swing, seam=d.seam, bounce=d.bounce,
                      turn=d.turn, runs=0, extras=0, wkt=False, how=None, legal=True) if log is not None else None
            if ev is not None:                         # what the ball was, for the commentary (no draws: results unchanged)
                ev.update(_ball_notes(d, st, bw, bat, fkey, n_out, tire, late, over_hits and hit_back, sh,
                                      captain is not None and syn))
            s = inn.speeds.setdefault(bw.id, [0.0, 0, 0.0]) if bw.kind == "pace" else None
            if s is not None:
                s[0] += d.speed; s[1] += 1; s[2] = max(s[2], d.speed)
            # extras: wides, no-balls (worse control: more of both)
            ctrl = math.exp(-0.8 * bw.l["control"])
            p_wd = cell["wide_rate"] * ctrl * (1.5 if d.loose else 1.0)
            if st.cap_field == "leg" and limited:
                p_wd *= LEG_WIDES
            p_nb = cell["noball_rate"] * (1.4 if typ == "pace" else 0.4) * ctrl
            r = rng.random()
            if r < p_wd + p_nb:
                if r < p_wd:
                    n = 5 if rng.random() < max(0.0, (cell.get("wide_runs", 1.0) - 1) / 4) else 1
                    inn.bowl[bw.id]["wides"] += 1
                    bat_runs = 0
                else:
                    n = 1
                    inn.bowl[bw.id]["noballs"] += 1
                    help_ = pitch[f"{typ}_wkt"]
                    B = Ball(cell, 1.0, sr_ * ctx_r * day_r, T.intent(st, bat, order[non], tac_bat) * 1.2, help_,
                             pitch[f"{typ}_econ"], tire, fmt, 0, late, False, mod=mod)
                    bat_runs = runs_only(rng, bat, bw, d, B, c)
                    if st.farm is not None:
                        _, bat_runs = keep_strike(rng, st, bat.id, legal, bpo, bat_runs, legal=False)
                    st.balls_h[st.end()] = F.ball_ages(fmt, st.ball_h, bat_runs)
                    card = inn.bat[bat.id]
                    card["runs"] += bat_runs; card["balls"] += 1
                    card["fours"] += bat_runs == 4; card["sixes"] += bat_runs == 6
                    if limited:
                        st.free_hit = True
                inn.runs += n + bat_runs
                inn.extras += n
                inn.bowl[bw.id]["runs"] += n + bat_runs
                over_runs += n + bat_runs
                if meter is not None:
                    meter.extra(hcell, bat.id, bw.id, inn.balls, inn.wkts, inn.runs - n - bat_runs, bat_runs, n + bat_runs, r >= p_wd)
                if (n - 1 + bat_runs) % 2:
                    striker, non = non, striker
                if ev is not None:
                    ev.update(runs=bat_runs, extras=n, legal=False, how="wide" if r < p_wd else "no ball")
                    log.append(_tally(ev, st, bat.id, bw.id))
                continue
            # a legal ball
            intent = T.intent(st, bat, order[non], tac_bat)
            phase = T.lo_phase(fmt, c.over_eq) if limited else md_phase(bw, st.ball_age, inn_no)
            if ev is not None:
                ev["phase"] = phase
                ev["lvl"] = round(max(1.0, min(10.0, 5 + math.log(intent) / F.GEAR_STEP)), 1)
            help_, econ = pitch[f"{typ}_wkt"], pitch[f"{typ}_econ"]
            if limited:                                # how the pitch scores shows as the ball softens
                econ **= F.pitch_age(fmt, st.ball_h)
            if typ == "pace":                          # swing in the air (the day's weather), with a new ball
                help_ *= pitch.get("air", 1.0) ** F.new_ball_pitch(st.ball_h)
            if not limited:
                if typ == "pace":
                    help_ *= pitch["new_ball_pace"] ** F.new_ball_pitch(st.ball_h)
            early = inn.balls < early_n if limited else st.ball_age < early_n
            bf = st.bfat.get(bat.id, 0.0)
            spec = S.Spec(math.log(intent) - F.home(fmt), fkey, n_out, g_, st.free_hit) if captain is not None else None
            B = Ball(cell, sw_ * ctx_w * math.exp(bf) * day_w, sr_ * ctx_r * math.exp(-bf) * day_r, intent, help_,
                     econ, tire, fmt, phase, late, early, st.free_hit, mod=mod, shot=spec, n_out=n_out)
            b0, w0, r0 = inn.balls, inn.wkts, inn.runs
            kind, runs = play(rng, bat, bw, d, B, c, rec)
            det = B.detail
            if st.farm is not None and kind == "R":
                kind, runs = keep_strike(rng, st, bat.id, legal + 1, bpo, runs)
                if det is not None and det.get("drama") == "missed run out" and not 1 <= runs <= 3:
                    det["drama"] = None
            if ev is not None and det is not None:
                ev.update(shot=det["shot"], drama=det.get("drama"), field=fkey, set=round(spec.g, 2))
            st.free_hit = False
            st.balls_h[st.end()] = F.ball_ages(fmt, st.ball_h, runs if kind == "R" else 0)
            st.seen[(bat.id, bw.id)] = st.seen.get((bat.id, bw.id), 0.0) + 1
            if sh:
                st.shake[mu] = sh * F.SHAKE_DECAY
            legal += 1
            st.legal = legal
            inn.balls += 1
            st.ball_age += 1
            if not limited:
                clock["balls"] += 1                    # a session's time running out mid-over: the over is finished first
            st.settle[bat.id] = st.settle.get(bat.id, 0.0) + 1
            if kind == "R":                            # his form over his last balls, and his control
                tier = S.MOMENT_TIER.get(det.get("drama")) if det is not None else None
                f = st.form.setdefault(bat.id, [])
                f.append(F.form_value(fmt, runs, tier))
                del f[:-F.FORM_N]
                if det is not None:
                    cc = st.ctrl.setdefault(bat.id, [0, 0])
                    cc[0] += 1
                    cc[1] += not tier
            st.used[bw.id] = st.used.get(bw.id, 0) + 1
            inn.bowl[bw.id]["balls"] += 1
            card = inn.bat[bat.id]
            card["balls"] += 1
            st.bfat[bat.id] = st.bfat.get(bat.id, 0.0) + T.bat_drain(bat, fmt, card["balls"]) * st.heat
            if kind in ("W", "RO"):
                inn.wkts += 1
                st.wkt_balls.append(inn.balls)
                if kind == "W" and det is not None:
                    card["how"], where = S.dismissal(rng, det["shot"], bw, d, fkey, fielders, keeper)
                    if ev is not None:
                        ev["where"] = where
                    inn.bowl[bw.id]["wkts"] += 1
                elif kind == "W":
                    card["how"] = dismissal(rng, bw, d, intent, limited, fielders, keeper,
                                            CLOSE_CATCH if st.cap_field == "close" else 1.0)
                    inn.bowl[bw.id]["wkts"] += 1
                else:
                    card["how"] = run_out(rng, fielders)
                card["out"] = True
                if meter is not None:
                    meter.legal(hcell, bat.id, bw.id, b0, w0, r0, 0, 0, True, kind == "W")
                inn.fow.append(dict(runs=inn.runs, wkts=inn.wkts, balls=inn.balls, id=bat.id))
                if ev is not None:
                    ev.update(wkt=True, how=card["how"])
                    log.append(_tally(ev, st, bat.id, bw.id))
                if nxt < len(order) and inn.wkts < 10:
                    if captain is not None and captain.team == bat_team:
                        options = list(range(nxt, len(order)))
                        pid = captain.choose_batter(inn_no, inn.wkts, [order[i].id for i in options])
                        j = next(i for i in options if order[i].id == pid)
                        order[nxt], order[j] = order[j], order[nxt]
                    else:
                        nw = T.nightwatchman(st, order, nxt)
                        if nw is not None:
                            order.insert(nxt, order.pop(nw))
                    inn.order = [p.id for p in order]       # the card shows who came in when, not the team sheet
                    striker = nxt
                    inn.bat[order[nxt].id]["batted"] = True
                    st.settle[order[nxt].id] = 0.0
                    st.form.pop(order[nxt].id, None)
                    st.ctrl.pop(order[nxt].id, None)
                    nxt += 1
                    st.to_come = order[nxt:]
                    if captain is not None:
                        captain.crease(order[striker], order[non])
                continue
            bye = rng.random() < cell["bye_rate"]
            if bye:
                n = 4 if rng.random() < max(0.0, (cell.get("bye_runs", 1.0) - 1) / 3) else 1
                if st.farm is not None and n == 1 and keep_strike(rng, st, bat.id, legal, bpo, 1)[1] == 0:
                    bye, runs = False, 0                   # a bye that would give his partner the strike is not run
            if bye:
                inn.runs += n
                inn.extras += n
                over_runs += n
                if meter is not None:
                    meter.legal(hcell, bat.id, bw.id, b0, w0, r0, 0, 0, False, False)
                if n % 2:
                    striker, non = non, striker
                if ev is not None:
                    ev.update(extras=n)
                    log.append(_tally(ev, st, bat.id, bw.id))
                continue
            inn.runs += runs
            over_runs += runs
            over_hits += runs >= 4
            card["runs"] += runs
            inn.bowl[bw.id]["runs"] += runs
            card["fours"] += runs == 4
            card["sixes"] += runs == 6
            if meter is not None:
                meter.legal(hcell, bat.id, bw.id, b0, w0, r0, runs, runs, False, False)
            if ev is not None:
                ev.update(runs=runs)
                log.append(_tally(ev, st, bat.id, bw.id))
            if runs % 2:
                striker, non = non, striker
        if legal == bpo and over_runs == 0:
            inn.bowl[bw.id]["maidens"] += 1
        if ph is not None:
            _phase_add(inn, snap, bw, ph)
        if not limited:
            st.day_overs[bw.id] = st.day_overs.get(bw.id, 0) + 1
            st.ses_overs[bw.id] = st.ses_overs.get(bw.id, 0) + 1
            _breaks(st, over_clock, clock["balls"], [order[striker], order[non]])   # lunch, tea, stumps: at the over's end
        elif over + 1 in DRINKS.get(fmt, ()) and inn.wkts < 10:
            _unsettle(st, [order[striker], order[non]], "drinks")
        if captain is not None and captain.team == bat_team:
            T.note_over(st, bw, over_runs, k)
        striker, non = non, striker
    inn.order = [p.id for p in order]
    return inn


def _resume(st, inn: Innings, order: list, r: dict) -> tuple[int, int, int]:
    """An innings taken up part way: its card so far, the batting order as it stands (those out, the two in, then
    the rest in team-sheet order), how set the two in are (a new day takes stumps' share of their eye), the ball's
    age and nominal condition, and when the wickets fell. -> (striker, non-striker, next in) as order indices."""
    inn.load(r["card"])
    for c in list(inn.bat.values()) + list(inn.bowl.values()):       # play adds to them: unknowns count from 0
        for k in ("balls", "fours", "sixes", "maidens"):
            if k in c and c[k] is None:
                c[k] = 0
    ids = {p.id: p for p in order}
    out = [ids[i] for i in inn.order if i in ids and inn.bat[i]["out"]]
    pair = [ids[r["striker"]], ids[r["non"]]]
    order[:] = out + pair + [p for p in order if p not in out and p not in pair]
    inn.order = [p.id for p in order]
    keep = 1.0 - F.SETTLE_BREAK["stumps"] if r.get("new_day") else 1.0
    for p in pair:
        inn.bat[p.id]["batted"] = True
        st.settle[p.id] = (inn.bat[p.id]["balls"] or 0) * keep
    st.ball_age = r.get("ball_age", inn.balls)
    h = F.project_h(st.fmt, 1.0, st.ball_age // (2 if st.limited and st.fmt == "odi" else 1))
    st.balls_h = [h, h]
    st.wkt_balls = [x["balls"] for x in inn.fow if x.get("balls") is not None]
    return len(out), len(out) + 1, len(out) + 2


FARM_REFUSE, FARM_SEEK, FARM_GIVE, FARM_RISK = 0.98, 0.85, 0.9, 0.06


def keep_strike(rng, st, bat_id: str, ball: int, bpo: int, runs: int, legal: bool = True) -> tuple[str, int]:
    """A captain's order for his set batter (st.farm) batting with the tail: both run so that he faces the next
    ball. The ends change after the over's last ball, so mid-over he wants an even number of runs off his own
    balls and an odd number off his partner's; off the last ball the other way round: he turns down singles early
    and looks for one at the end, and his partner looks for a single early and turns one down at the end.
    A no-ball (legal False, ball the legal balls so far) does not end the over. The innings' last ball and a run
    that wins the chase are run in full. -> (kind, runs) of the ball: an odd run turned down (FARM_REFUSE), a two
    cut to one (FARM_REFUSE), or a single forced off a dot (FARM_SEEK, his partner FARM_GIVE), sometimes a run out
    (FARM_RISK). The order is a hard one: they all but never give the partner the strike (a single bye is not run
    either); the partner faces only when a boundary or a dot they could not turn into a run leaves him there."""
    inn = st.inn
    ends = legal and ball >= bpo
    if ends and st.limit and inn.balls + 1 >= st.limit:
        return "R", runs                               # the innings' last ball: the strike no longer matters
    if st.target is not None and inn.runs + runs + (0 if legal else 1) >= st.target:
        return "R", runs                               # the winning runs
    mine = bat_id == st.farm
    odd = mine == ends                                 # he faces next: odd runs off his last ball or his partner's mid-over
    if runs in (1, 3) and not odd and rng.random() < FARM_REFUSE:
        return "R", runs - 1
    if runs == 2 and odd and rng.random() < FARM_REFUSE:
        return "R", 1                                  # runs one and stays
    if runs == 0 and odd and rng.random() < (FARM_SEEK if mine else FARM_GIVE):
        return ("RO", 0) if legal and rng.random() < FARM_RISK else ("R", 1)
    return "R", runs


def _weather_day(st) -> None:
    """Multi-day: the pitch as it plays today, in today's weather and worn by the days before (flow.wear_pitch)."""
    d = min(st.days - 1, st.clock["balls"] // DAY)
    if d != st.wx_day:
        st.wx_day = d
        st.pitch = F.wear_pitch(W.day_pitch(st.base_pitch, st.clock.get("wx"), d), d, st.days)


def _breaks(st, before: int, now: int, at_crease: list) -> bool:
    """Session breaks and stumps between two clock readings: batters lose some of their eye, bowlers rest."""
    if now // SESSION == before // SESSION:
        if before % SESSION < SESSION // 2 <= now % SESSION:
            _unsettle(st, at_crease, "drinks")
        return False
    _rest(st, now // DAY != before // DAY, at_crease)
    return True


def _unsettle(st, at_crease: list, why: str) -> None:
    for p in at_crease:
        st.settle[p.id] = st.settle.get(p.id, 0.0) * (1.0 - F.SETTLE_BREAK[why])


def _rest(st, stumps: bool, at_crease: list) -> None:
    """A break in play (a session break, stumps, or a long stoppage for rain)."""
    _unsettle(st, at_crease, "stumps" if stumps else "session")
    if stumps:                                         # a new day: everyone starts fresh spells
        st.spell.clear()
        st.last_over.clear()
    else:                                              # a session break counts as rest: half a spell's worth
        for k in st.spell:
            st.spell[k] = max(1, st.spell[k] // 2)
            st.last_over[k] = st.last_over[k] - 3
    for k in st.fat:
        st.fat[k] *= T.STUMPS_REST if stumps else T.SESSION_REST
    for k in st.load:
        st.load[k] *= T.LOAD_STUMPS_KEEP if stumps else T.LOAD_SESSION_KEEP
    for k in st.bfat:
        st.bfat[k] *= T.STUMPS_REST if stumps else T.SESSION_REST
    st.ses_overs.clear()
    if stumps:
        st.day_overs.clear()


def new_rng(seed) -> random.Random:
    return random.Random(seed)
