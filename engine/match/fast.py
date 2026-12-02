"""
The quick innings for matches nobody watches (match.simulate(fast=True); engine/systems/matches.py fast_match picks
them: other countries' domestic and franchise cricket while a manager plays).

The match around it is the full engine's (toss, rain, the follow-on, declarations, the Impact Player, the result), and
so is the innings' skeleton over by over: who bowls (tactics.plan_over), spells, tiredness and rest, sessions and
stumps, the weather and the wearing pitch, the new ball, nightwatchmen, the CVAP meter and the phase cards. What changes
is the ball. The full engine draws a delivery and asks the AI for its intent on every ball, and works the run
distribution out five times for the evidence. Here, once per over, for each batter who faces and the bowler, one entry
is worked out from the same formulas (ball.play) at the over's state: the bowler's expected delivery without its
ball-to-ball luck (that luck is mean-preserving, delivery.bowl), the AI's intent for the batter, his confidence half way
through the over (MID), the bowler's safe ball after a boundary (flow.HIT_BACK, one entry per boundary so far, at most
two). Every ball of the over is then one draw from that entry.

The evidence a ball leaves (what a neutral batter and a neutral bowler would have expected, ball.play) comes from the
same numbers as the draw, so observed less expected is the players' own effect, as in the full engine: their ratings
move as they would, and the scorecards, CVAP and stats are made the same way. What is lost: the deliveries themselves
(no speeds on the card, no lengths or movement), a dismissal's shape by delivery (ball.dismissal from the bowler's
average ball), and changes within an over.
"""
from __future__ import annotations

import math
from bisect import bisect_left

from . import flow as F
from . import orders as O
from . import tactics as T
from .. import weather as W
from .ball import Ball, _rates, acc, dismissal, early_window, field_of, matchup, hand_effect, run_out, runs_only
from .ball import dist
from .cvap import Meter
from .data import NEUTRAL_PITCH, RUNS, base_cell, lo_cell, neutral
from .delivery import Delivery, attribute_effect, loose_rate
from .innings import (DRINKS, State, _breaks, _phase_add, _phase_snap, _pool, _rest, _unsettle, _weather_day,
                      md_phase)

MID = 1.5                 # balls: a batter's confidence and his read of the bowler are taken half way through his share
LOOSE_WIDE = 0.5          # a loose ball is a wide 1.5 times as often (innings.play_innings): the over's mean


class Entry:
    """One batter against the over's bowler: the ball's outcome and the evidence it leaves, plus what he has done."""
    __slots__ = ("bat", "pw", "pwro", "live", "cum", "intent", "B", "d", "e_bat", "e_bowl", "n", "D", "R", "Z", "BR",
                 "Wk")

    def __init__(self, bat, pw, pro, wts, intent, B, d, e_bat, e_bowl):
        self.bat, self.intent, self.B, self.d = bat, intent, B, d
        self.pw, self.pwro = pw, pw + pro
        self.live = max(1e-9, 1.0 - self.pwro)
        tot, a, cum = sum(wts), 0.0, []
        for x in wts:
            a += x / tot
            cum.append(a)
        cum[-1] = 1.0
        self.cum = cum
        self.e_bat, self.e_bowl = e_bat, e_bowl
        self.n = self.D = self.R = self.Z = self.BR = self.Wk = 0

    def draw(self, r: float) -> tuple[str, int]:
        if r < self.pw:
            return "W", 0
        if r < self.pwro:
            return "RO", 0
        return "R", RUNS[min(5, bisect_left(self.cum, (r - self.pwro) / self.live))]


def entry(bat, bw, d: Delivery, B: Ball, c) -> Entry:
    """ball.play's rates and evidence for this batter, bowler and ball, without the draw."""
    b, w, cell = bat.f, bw.f, B.cell
    m = matchup(bat, bw, d, c, B.help)
    hw, hr = hand_effect(bat, bw, B.fmt, B.help)
    fb, fw = bat.fam_bat ** 0.5, bw.fam_bowl ** 0.5
    gw, gr = F.gear(bat.l, math.log(B.intent), B.fmt, B.n_out)
    i15, si = math.exp(gw), math.exp(gr)
    pw, scale = _rates(cell, B.so, B.sr, i15, si, B.help, B.econ, B.tire, fw, fb,
                       w["attack"], d.w_log + hw, w["control"], d.r_log + hr, b["defense"], m)
    if B.free_hit:
        pw = 0.0
    pro = cell["p_run_out"] * B.intent
    rd, rg = cell["runs_dist"], field_of(B)
    wts = dist(rd, scale, b["tempo"], b["rotation"], b["power"], rg)[0]
    N = neutral(B.fmt)
    pwN, sN = _rates(cell, B.so, B.sr, i15, si, B.help, B.econ, B.tire, fw, fb,
                     w["attack"], d.w_log, w["control"], d.r_log, N["defense"], 1.0)
    if B.free_hit:
        pwN = 0.0
    _, erN, pdN, ebN = dist(rd, sN, N["tempo"], N["rotation"], N["power"], rg)
    pwB, sB = _rates(cell, B.so, B.sr, i15, si, B.help, B.econ, 1.0, fw, fb,
                     N["attack"], d.s_w + hw, N["control"], d.s_r + hr, b["defense"], m)
    _, erB, _, _ = dist(rd, sB, b["tempo"], b["rotation"], b["power"], rg)
    pwP, sP = _rates(cell, B.so, B.sr, i15, si, B.help, B.econ, 1.0, fw, fb,
                     N["attack"], hw, N["control"], hr, b["defense"], m)
    _, erP, _, _ = dist(rd, sP, b["tempo"], b["rotation"], b["power"], rg)
    live_n, live_b, live_p = 1 - pwN - pro, 1 - pwB - pro, 1 - pwP - pro
    e_bat = (pwN + pro, live_n * erN, live_n * pdN, live_n * ebN)
    e_bowl = (pwB, live_b * erB, pwP, live_p * erP)
    return Entry(bat, pw, pro, wts, B.intent, B, d, e_bat, e_bowl)


class Over:
    """The over's state, worked out once: the delivery the bowler sends down on average, the pitch and the field."""

    def __init__(self, st, bw, k: int, tire: float, late: bool, day_w: float, day_r: float, tac_bat, cell: dict):
        fmt, limited, pitch = st.fmt, st.limited, st.pitch
        self.st, self.bw, self.k, self.tire, self.late, self.tac = st, bw, k, tire, late, tac_bat
        self.day_w, self.day_r, self.cell = day_w, day_r, cell
        self.c = c = st.ctx()
        self.pace = not bw.spin
        typ = "spin" if bw.spin else "pace"
        self.s_w, self.s_r = attribute_effect(bw, c)
        work = st.day_overs.get(bw.id, 0) if not limited else 0
        self.speed = bw.speed - (1 - tire) * 25 - (max(0.0, work - 8) * 0.15 if self.pace else 0.0)
        ctrl = math.exp(-0.8 * bw.l["control"])
        self.p_wd = cell["wide_rate"] * ctrl * (1 + LOOSE_WIDE * loose_rate(bw, c, tire))
        self.p_nb = cell["noball_rate"] * (1.4 if self.pace else 0.4) * ctrl
        help_, econ = pitch[f"{typ}_wkt"], pitch[f"{typ}_econ"]
        self.raw_help, self.raw_econ = help_, econ
        if limited:
            econ **= F.pitch_age(fmt, st.ball_h)
        if self.pace:
            help_ *= pitch.get("air", 1.0) ** F.new_ball_pitch(st.ball_h)
            if not limited:
                help_ *= pitch["new_ball_pace"] ** F.new_ball_pitch(st.ball_h)
        self.help, self.econ = help_, econ
        self.n_out = O.fielders_out(st.rules, limited, st.inn.balls, c.over_eq)
        self.phase = T.lo_phase(fmt, c.over_eq) if limited else md_phase(bw, st.ball_age, st.inn_no)
        self.early = st.inn.balls < early_window(fmt) if limited else st.ball_age < early_window(fmt)
        self.nw, self.nr = F.newness(fmt, st.ball_h, self.pace)
        self.hit_back = F.HIT_BACK.get(fmt, 0.0) if limited else 0.0
        self.hcell = lo_cell(fmt, c.over_eq) if limited else None
        self.entries: dict = {}

    def get(self, bat, non, hits: int, free_hit: bool) -> Entry:
        key = (bat.id, min(2, hits) if self.hit_back else 0, free_hit)
        e = self.entries.get(key)
        if e is None:
            e = self.entries[key] = self._make(bat, non, key[1], free_hit)
        return e

    def _make(self, bat, non, hits: int, free_hit: bool) -> Entry:
        st, bw, fmt = self.st, self.bw, self.st.fmt
        card = st.inn.bat[bat.id]
        g = F.settled(fmt, st.settle.get(bat.id, 0.0) + MID, card.get("runs", 0), sum(st.form.get(bat.id, ())))
        sw_, sr_ = F.settle_mult(fmt, g, F.settle_weight(bat.l))
        cw, cr = F.contest(fmt, self.k, st.seen.get((bat.id, bw.id), 0.0) + MID, 0.0)
        bf = st.bfat.get(bat.id, 0.0)
        was = st.free_hit
        st.free_hit = free_hit
        intent = T.intent(st, bat, non, self.tac)
        st.free_hit = was
        r_log = self.s_r - self.hit_back * hits
        d = Delivery(speed=self.speed, length="good", variation=None, w_log=self.s_w, r_log=r_log, s_w=self.s_w, s_r=self.s_r)
        B = Ball(self.cell, sw_ * math.exp(cw + self.nw + bf) * self.day_w, sr_ * math.exp(cr + self.nr - bf) * self.day_r,
                 intent, self.help, self.econ, self.tire, fmt, self.phase, self.late, self.early, free_hit, n_out=self.n_out)
        return entry(bat, bw, d, B, self.c)

    def noball_runs(self, rng, e: Entry) -> int:
        """Runs off the bat from a no-ball (innings.play_innings: no wicket, a little more intent)."""
        B = Ball(self.cell, 1.0, e.B.sr, e.intent * 1.2, self.raw_help, self.raw_econ, self.tire, self.st.fmt, 0, self.late,
                 False)
        return runs_only(rng, e.bat, self.bw, e.d, B, self.c)

    def flush(self, rec: dict | None) -> None:
        """What each batter faced this over goes into the evidence record, as ball.play writes it ball by ball."""
        if rec is None:
            return
        fmt, sub, ph, sl = self.st.fmt, "s" if self.bw.spin else "p", self.phase, int(self.late)
        y = acc(rec, self.bw.id, fmt)
        for e in self.entries.values():
            n = e.n
            if not n:
                continue
            eD, eR, eZ, eBR = e.e_bat
            x = acc(rec, e.bat.id, fmt)
            x["B"] += n; x["ED"] += n * eD; x["ER"] += n * eR; x["EZ"] += n * eZ; x["EBR"] += n * eBR
            x["D"] += e.D; x["R"] += e.R; x["Z"] += e.Z; x["BR"] += e.BR
            x[f"B{sub}"] += n; x[f"ED{sub}"] += n * eD; x[f"ER{sub}"] += n * eR; x[f"D{sub}"] += e.D; x[f"R{sub}"] += e.R
            if self.early:
                x["Bn"] += n; x["EDn"] += n * eD; x["ERn"] += n * eR; x["Dn"] += e.D; x["Rn"] += e.R
            eW, eRb, eWP, eRbP = e.e_bowl
            y["bB"] += n; y["EW"] += n * eW; y["ERb"] += n * eRb; y["W"] += e.Wk; y["Rb"] += e.R
            y[f"bB{ph}"] += n; y[f"EW{ph}"] += n * eWP; y[f"ERb{ph}"] += n * eRbP; y[f"W{ph}"] += e.Wk; y[f"Rb{ph}"] += e.R
            y[f"fB{sl}"] += n; y[f"fEW{sl}"] += n * eW; y[f"fERb{sl}"] += n * eRb; y[f"fW{sl}"] += e.Wk; y[f"fRb{sl}"] += e.R


def play_innings(rng, rules: dict, inn, fielders: list, *, target: int | None = None, inn_no: int = 1,
                 clock: dict | None = None, lead: int = 0, pitch: dict | None = None, rec: dict | None = None,
                 tac_bat=None, tac_bowl=None, cut: dict | None = None, **_):
    """innings.play_innings for an AI-only match (no captain, no ball log, not taken up part way)."""
    pitch = pitch or NEUTRAL_PITCH
    st = State(rules, inn, target=target, inn_no=inn_no, clock=clock, lead=lead, pitch=pitch, rng=rng)
    limited, bpo, fmt = st.limited, st.bpo, st.fmt
    if not limited:
        _weather_day(st)
        st.declare_at = T.declaration_target(clock, inn_no) if not (tac_bat and tac_bat.declare_lead) else tac_bat.declare_lead
    order = list(inn.batters)
    keeper = next((p for p in fielders if p.keeper), None)
    striker, non, nxt = 0, 1, 2
    for i in (0, 1):
        inn.bat[order[i].id]["batted"] = True
        st.settle[order[i].id] = 0.0
    st.to_come = order[nxt:]
    bowlers = _pool(fielders, pitch, limited)
    st.ai_noise = {p.id: rng.gauss(0, 0.07) for p in bowlers}
    day = rng.gauss(0.0, F.DAY_SD.get(fmt, 0.1) * (math.exp(F.DAY_PITCH * T.pitch_read(pitch)) if limited else 1.0))
    day_w, day_r = math.exp(-day - 0.5 * day * day), math.exp(day - 0.5 * day * day)
    for p in bowlers:
        st.used[p.id] = (inn.bowl.get(p.id) or {}).get("balls") or 0
    due_new = rules.get("new_ball_after_overs")
    meter = Meter(inn, fmt, st.limit, target) if limited and st.limit else None
    inn.cvap = meter is not None
    if limited and fmt in ("t20", "odi"):
        inn.ph_bat, inn.ph_bowl = {}, {}
    cell = base_cell(fmt)
    wide5 = max(0.0, (cell.get("wide_runs", 1.0) - 1) / 4)
    bye4 = max(0.0, (cell.get("bye_runs", 1.0) - 1) / 3)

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
            if W.rain_due(clock):
                if not _breaks(st, before, clock["balls"], [order[striker], order[non]]) and clock["balls"] - before >= 30:
                    _rest(st, False, [order[striker], order[non]])
                if clock["balls"] >= clock["max"]:
                    break
            _weather_day(st)
            if T.should_declare(st, tac_bat):
                inn.declared = True
                break
            if due_new and st.ball_age >= due_new * 6 and T.take_new_ball(st, bowlers):
                st.ball_age = 0
                st.new_ball()
        st.at_crease = (order[striker], order[non])
        bw = T.plan_over(st, bowlers, tac_bowl)
        st.bowler = bw
        k = st.next_spell_over(bw)
        st.spell[bw.id] = k
        st.last_over[bw.id] = over
        st.last_bowler = bw.id
        inn.came_on(bw.id)
        st.fat0, st.legal = dict(st.fat), 0
        for p in bowlers:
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
        ov = Over(st, bw, k, tire, late, day_w, day_r, tac_bat, cell)
        bcard = inn.bowl[bw.id]
        legal, over_runs, over_hits = 0, 0, 0
        over_clock = clock["balls"] if not limited else None
        ph = T.lo_phase(fmt, st.over_eq) if inn.ph_bat is not None else None
        snap = _phase_snap(inn, bw) if ph is not None else None
        while legal < bpo and not done():
            bat = order[striker]
            e = ov.get(bat, order[non], over_hits, st.free_hit)
            r = rng.random()
            if r < ov.p_wd + ov.p_nb:                  # a wide or a no-ball
                if r < ov.p_wd:
                    n = 5 if rng.random() < wide5 else 1
                    bcard["wides"] += 1
                    bat_runs = 0
                else:
                    n = 1
                    bcard["noballs"] += 1
                    bat_runs = ov.noball_runs(rng, e)
                    st.balls_h[st.end()] = F.ball_ages(fmt, st.ball_h, bat_runs)
                    card = inn.bat[bat.id]
                    card["runs"] += bat_runs; card["balls"] += 1
                    card["fours"] += bat_runs == 4; card["sixes"] += bat_runs == 6
                    if limited:
                        st.free_hit = True
                inn.runs += n + bat_runs
                inn.extras += n
                bcard["runs"] += n + bat_runs
                over_runs += n + bat_runs
                if meter is not None:
                    meter.extra(ov.hcell, bat.id, bw.id, inn.balls, inn.wkts, inn.runs - n - bat_runs, bat_runs, n + bat_runs,
                                r >= ov.p_wd)
                if (n - 1 + bat_runs) % 2:
                    striker, non = non, striker
                continue
            b0, w0, r0 = inn.balls, inn.wkts, inn.runs
            kind, runs = e.draw(rng.random())
            e.n += 1
            if kind != "R":
                e.D += 1
                e.Wk += kind == "W"
            else:
                e.R += runs
                e.Z += runs == 0
                if runs >= 4:
                    e.BR += runs
            st.free_hit = False
            st.balls_h[st.end()] = F.ball_ages(fmt, st.ball_h, runs)
            st.seen[(bat.id, bw.id)] = st.seen.get((bat.id, bw.id), 0.0) + 1
            legal += 1
            st.legal = legal
            inn.balls += 1
            st.ball_age += 1
            if not limited:
                clock["balls"] += 1
            st.settle[bat.id] = st.settle.get(bat.id, 0.0) + 1
            if kind == "R":
                f = st.form.setdefault(bat.id, [])
                f.append(F.form_value(fmt, runs, None))
                del f[:-F.FORM_N]
            st.used[bw.id] = st.used.get(bw.id, 0) + 1
            bcard["balls"] += 1
            card = inn.bat[bat.id]
            card["balls"] += 1
            st.bfat[bat.id] = st.bfat.get(bat.id, 0.0) + T.bat_drain(bat, fmt, card["balls"]) * st.heat
            if kind != "R":
                inn.wkts += 1
                st.wkt_balls.append(inn.balls)
                if kind == "W":
                    card["how"] = dismissal(rng, bw, e.d, e.intent, limited, fielders, keeper)
                    bcard["wkts"] += 1
                else:
                    card["how"] = run_out(rng, fielders)
                card["out"] = True
                if meter is not None:
                    meter.legal(ov.hcell, bat.id, bw.id, b0, w0, r0, 0, 0, True, kind == "W")
                inn.fow.append(dict(runs=inn.runs, wkts=inn.wkts, balls=inn.balls, id=bat.id))
                if nxt < len(order) and inn.wkts < 10:
                    nw = T.nightwatchman(st, order, nxt)
                    if nw is not None:
                        order.insert(nxt, order.pop(nw))
                    inn.order = [p.id for p in order]
                    striker = nxt
                    inn.bat[order[nxt].id]["batted"] = True
                    st.settle[order[nxt].id] = 0.0
                    st.form.pop(order[nxt].id, None)
                    nxt += 1
                    st.to_come = order[nxt:]
                continue
            if rng.random() < cell["bye_rate"]:        # the ball runs away: byes, and the bat's runs do not count
                n = 4 if rng.random() < bye4 else 1
                inn.runs += n
                inn.extras += n
                over_runs += n
                if meter is not None:
                    meter.legal(ov.hcell, bat.id, bw.id, b0, w0, r0, 0, 0, False, False)
                if n % 2:
                    striker, non = non, striker
                continue
            inn.runs += runs
            over_runs += runs
            over_hits += runs >= 4
            card["runs"] += runs
            bcard["runs"] += runs
            card["fours"] += runs == 4
            card["sixes"] += runs == 6
            if meter is not None:
                meter.legal(ov.hcell, bat.id, bw.id, b0, w0, r0, runs, runs, False, False)
            if runs % 2:
                striker, non = non, striker
        ov.flush(rec)
        if legal == bpo and over_runs == 0:
            bcard["maidens"] += 1
        if ph is not None:
            _phase_add(inn, snap, bw, ph)
        if not limited:
            st.day_overs[bw.id] = st.day_overs.get(bw.id, 0) + 1
            st.ses_overs[bw.id] = st.ses_overs.get(bw.id, 0) + 1
            _breaks(st, over_clock, clock["balls"], [order[striker], order[non]])
        elif over + 1 in DRINKS.get(fmt, ()) and inn.wkts < 10:
            _unsettle(st, [order[striker], order[non]], "drinks")
        striker, non = non, striker
    inn.order = [p.id for p in order]
    return inn
