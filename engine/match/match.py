"""
A whole match in any format, from format rules as data (data/rules/formats.json): T20 / Hundred / ODI
(one innings each, chases) and Test / first-class (two innings each against the clock: declarations,
follow-on, draws). With the Impact Player rule (engine/match_rules.py) each side may bring in one of its named
substitutes at the innings break: the side that batted first a bowler for its weakest bowler (a batter whose work is
done), the side chasing a batter for its weakest batter (a bowler who has bowled), who bats seventh. The player
replaced takes no further part. The weather (engine/weather.py) can shorten a limited-overs match before it starts, wash it
out, or cut a chase short (a revised target from DLS-style resources); in a multi-day match it takes time off
the clock and changes how each day plays.
"""
from __future__ import annotations

from . import fast as FAST
from . import tactics as T
from .. import weather as W
from .data import NEUTRAL_PITCH
from .innings import CHANGEOVER, DAY, Innings, play_innings


def _w(n: int) -> str:
    return f"{n} wicket" + ("" if n == 1 else "s")


def _r(n: int) -> str:
    return f"{n} run" + ("" if n == 1 else "s")


def overs_str(balls: int, bpo: int = 6) -> str:
    return f"{balls // bpo}" + (f".{balls % bpo}" if balls % bpo else "")


IMPACT_GAIN = 5          # a substitute comes in only if he is this much better (rating points) at the job


def impact_swap(side: tuple, role: str, bench: list, val: dict):
    """(new side, (out id, in id)) for one side's Impact Player, or (side, None). role: 'bowl' (batted first) or
    'bat' (chasing). val: id -> (batting, bowling) rating."""
    k = 1 if role == "bowl" else 0
    xi = [p for p in side[1] if not p.keeper]
    if not bench or not xi:
        return side, None
    out = min(xi, key=lambda p: (val[p.id][k], p.id))
    sub = max(bench, key=lambda p: (val[p.id][k], p.id))
    if val[sub.id][k] < val[out.id][k] + IMPACT_GAIN:
        return side, None
    order = [p for p in side[1] if p is not out]
    if role == "bat":
        order.insert(min(6, len(order)), sub)
    else:
        order.append(sub)
    return (side[0], order), (out.id, sub.id)


def simulate(rng, rules: dict, home: tuple, away: tuple, pitch: dict | None = None, rec: dict | None = None,
             tactics: dict | None = None, log: list | None = None, control=None, weather: dict | None = None,
             wx_key: str = "", impact: dict | None = None, start: dict | None = None, fast: bool = False) -> dict:
    """
    home / away: (team id, XI in batting order as SimPlayers). tactics: team id -> TeamTactics (or dict) for
    manager orders; the AI decides everything else. log: if a list, every delivery is appended to it.
    control: a captain (engine/match/live.py) who makes the calls for one side: toss, bowling, batting order,
    aggression and, in multi-day matches, declarations, the new ball and the follow-on.
    weather: the match's days (engine/weather.py draw); wx_key seeds where a limited-overs day's rain falls.
    impact: team id -> (substitutes as SimPlayers, {id: (batting, bowling) rating}) when the Impact Player rule is on.
    start: a match taken up part way (engine/challenge.py): {toss: [team, decision] or None, done: [cards of the
    finished innings], current: {card, striker, non, ball_age, new_day} or None (the innings in progress), clock:
    balls of a multi-day match gone, follow_on}. No toss is drawn and a limited-overs day's rain plan is skipped.
    fast: each innings on the quick model (engine/match/fast.py), for a match nobody watches; only without a captain,
    a ball log or a start.
    -> result dict: winner, margin, type, toss, decision, innings cards (and rain: what the weather did).
    """
    pitch = pitch or NEUTRAL_PITCH
    tac = {t: (v if isinstance(v, T.TeamTactics) else T.TeamTactics.from_dict(v)) for t, v in (tactics or {}).items()}
    limited = rules["innings_per_side"] == 1
    plan = W.limited_plan(weather, rules, f"{wx_key}|rain") if limited and start is None else None
    if plan and plan["pre"]:
        rules = W.shortened_rules(rules, plan["pre"])
    day1 = W.day_pitch(pitch, weather, 0)
    if control is not None:
        control.begin(rules, pitch, weather, plan)
    if plan and plan["washout"]:
        return dict(winner=None, margin="", type="abandoned", toss=None, decision=None, innings=[], bpo=rules["balls_per_over"],
                    rain=dict(washout=True))
    by_id = {home[0]: home, away[0]: away}
    if start is None:
        toss = home if rng.random() < 0.5 else away
        other = away if toss is home else home
        if control is not None and toss[0] == control.team:
            decision = control.choose_toss()
        else:
            decision = T.toss_choice(rng, rules, day1, tac.get(toss[0]))
        toss_id = toss[0]
        bat_first, bowl_first = (toss, other) if decision == "bat" else (other, toss)
    else:
        toss_id, decision = start.get("toss") or (None, None)
        cards = list(start.get("done") or []) + ([start["current"]["card"]] if start.get("current") else [])
        if cards:
            bat_first = by_id[cards[0]["team"]]
        else:                                          # from the first ball: the real toss
            won = by_id[toss_id]
            bat_first = won if decision == "bat" else (away if won is home else home)
        bowl_first = away if bat_first is home else home
    if control is not None and toss_id is not None:
        control.on_toss(toss_id, decision)
    pre = [Innings(c["team"], by_id[c["team"]][1], (away if by_id[c["team"]] is home else home)[1]).load(c)
           for c in (start or {}).get("done") or []]
    if control is not None and start is not None and hasattr(control, "resumed"):
        control.resumed(pre, start)
    kw = dict(pitch=pitch, rec=rec, log=log)
    play = FAST.play_innings if fast and control is None and log is None and start is None else play_innings

    def inn(bat, bowl, **more):
        return play(rng, rules, Innings(bat[0], bat[1], bowl[1]), bowl[1], tac_bat=tac.get(bat[0]),
                            tac_bowl=tac.get(bowl[0]), captain=control, bat_team=bat[0], bowl_team=bowl[0],
                            **kw, **more)

    def take(k, bat, bowl, **more):
        """Innings k (0-based): finished before the start, taken up part way, or played from its first ball."""
        if k < len(pre):
            return pre[k]
        return inn(bat, bowl, resume=start.get("current") if start is not None and k == len(pre) else None, **more)

    extra = {}
    if limited:
        kw["pitch"] = day1
        i1 = take(0, bat_first, bowl_first)
        cut = None
        if plan and plan["chase"]:
            lim = rules["balls_per_innings"]
            cut = dict(at=int(plan["chase"]["at"] * lim / rules["balls_per_over"]) * rules["balls_per_over"],
                       mins=plan["chase"]["mins"], s1=i1.runs, r1=W.resources(lim, 0))
        if impact:
            subs = {}
            for side, role in ((bat_first, "bowl"), (bowl_first, "bat")):
                bench, val = impact.get(side[0], ([], {}))
                new, swap = impact_swap(side, role, bench, val)
                if swap:
                    subs[side[0]] = dict(out=swap[0], into=swap[1])
                    if side is bat_first:
                        bat_first = new
                    else:
                        bowl_first = new
            if subs:
                extra["impact"] = subs
        i2 = take(1, bowl_first, bat_first, target=i1.runs + 1, inn_no=2, cut=cut)
        inns = [i1, i2]
        res = _limited_result(rules, bat_first, bowl_first, i1, i2)
        extra["rain"] = dict(overs=plan["pre"], cut=bool(i2.rain_cut), target=i2.target, ended=i2.rain_end)             if plan and (plan["pre"] or i2.rain_cut) else None
    else:
        res, inns, extra = _multi_day(rules, bat_first, bowl_first, take, tac, control, weather, start, len(pre))
    res["toss"], res["decision"] = toss_id, decision
    res.update(extra)
    res["innings"] = [i.card() for i in inns]
    res["bpo"] = rules["balls_per_over"]
    return res


def _limited_result(rules, bat_first, bowl_first, i1, i2) -> dict:
    """The result of a limited-overs match; a chase cut short by rain goes by its revised target (par = target - 1),
    or is no result if the side batting second had not faced enough overs."""
    target = i2.target or i1.runs + 1
    dls = " (DLS)" if i2.rain_cut else ""
    if i2.runs >= target:
        return dict(winner=bowl_first[0], margin=_w(10 - i2.wkts) + dls, type="wickets")
    if i2.rain_end and i2.wkts < 10:
        key = "odi" if rules["skill_format"] == "odi" else "t20"
        if i2.balls < W.MIN_OVERS[key] * rules["balls_per_over"]:
            return dict(winner=None, margin="", type="abandoned")
    par = target - 1
    if i2.runs < par:
        return dict(winner=bat_first[0], margin=_r(par - i2.runs) + dls, type="runs")
    return dict(winner=None, margin="tie", type="tie")


def _multi_day(rules, A, B, take, tac, control=None, weather=None, start=None, n_pre=0):
    """take(k, bat, bowl, **kw): innings k (simulate's take). start / n_pre: a match taken up part way, with the
    clock where it stood and the innings finished before it, which are not played again."""
    clock = {"balls": 0, "max": rules["days"] * DAY, "wx": weather, "rain": W.clock_events(weather), "ri": 0, "lost": 0}
    if start is not None:
        clock["balls"] = start.get("clock", 0)
        clock["ri"] = sum(1 for e in clock["rain"] if e[0] < clock["balls"])

    def change(k):                                     # between innings k - 1 and k
        if k < n_pre or (start is not None and k == n_pre):
            return
        clock["balls"] = min(clock["max"], clock["balls"] + CHANGEOVER)

    i1 = take(0, A, B, inn_no=1, clock=clock)
    change(1)
    i2 = take(1, B, A, inn_no=2, clock=clock, lead=-i1.runs)
    inns = [i1, i2]
    lead_a = i1.runs - i2.runs
    if n_pre >= 3:
        follow = bool(start.get("follow_on"))
    elif control is not None and A[0] == control.team and lead_a >= (rules.get("follow_on_lead") or 200)             and clock["balls"] < clock["max"]:
        follow = control.choose_follow_on(lead_a)       # the captain's call when he can enforce it
    else:
        follow = T.enforce_follow_on(lead_a, clock, i2.balls, rules, tac.get(A[0])) and clock["balls"] < clock["max"]
    third, fourth = (B, A) if follow else (A, B)
    lead_third = -lead_a if follow else lead_a
    res = None
    if clock["balls"] < clock["max"]:
        change(2)
        i3 = take(2, third, fourth, inn_no=3, clock=clock, lead=lead_third)
        inns.append(i3)
        target = i3.runs + lead_third + 1
        if target <= 0 and (i3.wkts >= 10 or i3.declared):     # still behind when time runs out: a draw
            res = dict(winner=fourth[0], margin=f"an innings and {_r(1 - target)}", type="innings")
        elif target > 0 and clock["balls"] < clock["max"]:
            change(3)
            i4 = take(3, fourth, third, inn_no=4, clock=clock, target=target, lead=-(target - 1))
            inns.append(i4)
            if i4.runs >= target:
                res = dict(winner=fourth[0], margin=_w(10 - i4.wkts), type="wickets")
            elif i4.wkts >= 10:
                res = dict(winner=third[0], margin=_r(target - 1 - i4.runs), type="runs")
    if res is None:
        res = dict(winner=None, margin="draw", type="draw")
    return res, inns, dict(follow_on=follow, days_used=round(clock["balls"] / DAY, 2),
                           rain=dict(overs_lost=clock["lost"] // 6) if clock["lost"] else None)
