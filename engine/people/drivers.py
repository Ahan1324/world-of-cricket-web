"""
The five drivers: what every player wants from a team he is tied to, measured from the world.

  money        ln(pay / his worth to the team), uncapped (each doubling adds the same), felt more by low earners;
               on a national side: his central-contract retainer against the grade his rank deserves
  opportunity  playing time (a lift that grows with appearances, much bigger for the young) less unjust
               omissions: matches he was available for but left out while someone in his role in that format he
               outranks (better batting, better bowling, better in most skills) played, hurting by the rating gap
               x his stature (dropping a legend hurts); national sides add the country's patriotism
  stage        ln(the team's fan base / the stage his ability expects)
  status       captaincy, being a locked-in starter, a central grade, against what his stature expects
  success      the team's win share this season and last, and its trophies (small on purpose)

Each driver is relationship points on its own scale (data/org/people.json), multiplied by how it expresses itself
for that kind of team. Their sum plus his memory of events sets the relationship's target (relations.target_of).
There is no personality: every difference between players comes from their situation.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict

from ..dates import season_of
from ..org.common import cached_z, domestic_board, team_formats
from .relations import memory_total, target_of

DRIVERS = ("money", "opportunity", "stage", "status", "success")


class Ctx:
    """What one weekly pass needs, computed once: appearances, ranks, standings, national squads, fan bases."""

    def __init__(self, world, standing: dict | None = None, zcache: dict | None = None):
        self.world = world
        self.season = world.date.cricket_season
        self.zc = zcache if zcache is not None else {}
        self.standing = standing or {}
        self.apps = {s: defaultdict(lambda: {"p": 0, "w": 0, "apps": Counter()}) for s in (self.season, self.season - 1)}
        self.omitted = world.politics.get("omissions", {})              # season -> team -> {player: [n, gap sum, gap, over]}
        for m in world.match_log.values():
            s = season_of(m["d"][0], m["d"][1])
            if s in self.apps:
                for t, xi in m["x"].items():
                    a = self.apps[s][t]
                    a["p"] += 1
                    a["w"] += m["w"] == t
                    a["apps"].update(xi)
        self.regs = defaultdict(list)          # player -> registrations
        self.team_regs = defaultdict(list)     # team -> registrations
        for r in world.registrations:
            self.regs[r.player].append(r)
            self.team_regs[r.team].append(r)
        self.in_squad = defaultdict(set)       # national team -> players in any of its squads
        for t, by_fmt in world.squads.items():
            if world.teams.get(t) is not None and world.teams[t].kind == "national":
                for ids in by_fmt.values():
                    self.in_squad[t].update(ids)
        self.nat_of = {t.name: b for b, t in world.teams.items() if t.kind == "national"}
        self._rank: dict = {}
        self._expected_grades: dict = {}
        self._stature: dict = {}

    def z(self, pid: str, fmts) -> float:
        return cached_z(self.world, pid, fmts, self.zc)

    def candidates(self, tid: str) -> list[str]:
        w = self.world
        t = w.teams[tid]
        if t.kind == "national":
            return [k for k, p in w.players.items() if p.nationality == t.name and not p.retired and not p.franchise_only and p.state]
        return [r.player for r in self.team_regs.get(tid, []) if r.player in w.players and not w.players[r.player].retired]

    def rank(self, tid: str, pid: str, fmt: str | None = None) -> int:
        """His 0-based rank by ability among the team's candidates (in one format, or its formats overall)."""
        key = (tid, fmt)
        if key not in self._rank:
            fmts = (fmt,) if fmt else team_formats(self.world, tid)
            order = sorted(self.candidates(tid), key=lambda k: (-self.z(k, fmts), k))
            self._rank[key] = {k: i for i, k in enumerate(order)}
        return self._rank[key].get(pid, len(self._rank[key]))

    def expected_grade(self, board: str, pid: str) -> str | None:
        if board not in self._expected_grades:
            from ..market.contracts import expected_grades
            self._expected_grades[board] = expected_grades(self.world, board)
        return self._expected_grades[board].get(pid)

    def stature(self, p) -> float:
        if p.id not in self._stature:
            S = self.world.org_config["people"]["stature"]
            seasons = sum(len(v) for v in (p.career_years or {}).values())
            seasons += len({k.split("|", 1)[0] for k in self.world.stats.get(p.id, {})})
            peak = max([self.z(p.id, ("t20", "odi", "test"))] + [h[3] for a in ("ability", "attack")
                       for rows in (p.rating_history or {}).get(a, {}).values() for h in rows if len(h) > 3 and h[3] is not None])
            self._stature[p.id] = round(S["base"] + S["seasons_weight"] * min(1.0, seasons / S["seasons_full"])
                                        + S["peak_weight"] * max(0.0, peak), 3)
        return self._stature[p.id]


ROLE_SUBSTATS = {"bat": ("ability", "tempo", "defense", "power", "rotation", "vs_pace", "vs_spin", "new_ball"),
                 "bowl": ("attack", "control", "phase_pp", "phase_mid", "phase_death", "fitness")}


def format_role(world, p, f: str) -> str:
    """His role in a format: pacer / spinner for front-line and secondary bowlers who bowl at least as well as they
    bat, keeper, else his batting role there (opener / top / middle / lower / tail)."""
    from ..bowler_tiers import tier
    from ..selection import bat_rating, bowl_rating
    if tier(world, p, f) in ("front", "secondary") and bowl_rating(p, f) >= bat_rating(p, f) - 5:
        return "spinner" if p.bowl_type == "spin" else "pacer"
    if p.keeper:
        return "keeper"
    return (p.roles or {}).get(f) or {"top": "top", "middle": "middle", "lower": "lower"}.get(p.position, "middle")


def outranks(world, a, b, f: str, bowler_role: bool = False) -> float:
    """How far a is better than b in format f, or 0 unless a is better at batting overall AND bowling overall AND in
    most of the skills both have (two non-bowlers count as level at bowling). The gap, in rating points, counts the
    role's main suit in full and the other half (bowlers: bowling; everyone else: batting)."""
    from ..selection import bat_rating, bowl_rating, is_bowler
    db = bat_rating(a, f) - bat_rating(b, f)
    dw = bowl_rating(a, f) - bowl_rating(b, f)
    both_bat = not is_bowler(a) and not is_bowler(b)
    if db <= 0 or (dw < 0 if both_bat else dw <= 0):
        return 0.0
    sa, sb = a.skills.get(f, {}), b.skills.get(f, {})
    keys = [k for k in ROLE_SUBSTATS["bat"] + (() if both_bat else ROLE_SUBSTATS["bowl"]) if k in sa and k in sb]
    better = sum(1 for k in keys if sa[k][1] > sb[k][1])
    if not keys or better * 2 <= len(keys):
        return 0.0
    return (dw + 0.5 * db) if bowler_role else (db + 0.5 * max(0.0, dw))


def record_omissions(world) -> None:
    """For this week's played matches: each squad player who was available (not committed to another team, not
    playing another match that day) but left out, while a player in his role in that format who he outranks
    (outranks) was picked. Keeps, per season, team and player: [omissions, sum of gaps, last gap, who was picked]."""
    from ..dates import abs_week, w_abs
    from ..selection import committed, overseas_rule, uses_squads
    now = abs_week(world.date.season, world.date.week)
    played = [f for f in world.fixtures.values() if f["status"] == "played" and f.get("xi") and w_abs(f["date"]) == now]
    if not played:
        return
    commit = committed(world, now)
    by_day = defaultdict(lambda: defaultdict(set))
    for f in played:
        for t, xi in f["xi"].items():
            for x in xi:
                by_day[f["date"]["day"]][x].add(t)
    O = world.politics.setdefault("omissions", {})
    for k in [k for k in O if int(k) < world.date.cricket_season - 1]:
        del O[k]
    rec = O.setdefault(str(world.date.cricket_season), {})
    team_regs = defaultdict(list)
    for r in world.registrations:
        team_regs[r.team].append(r.player)
    for f in sorted(played, key=lambda f: f["id"]):
        fmt = world.rules[f["rules"]]["skill_format"]
        for t, xi in sorted(f["xi"].items()):
            if t not in world.teams:
                continue
            kind = world.teams[t].kind
            squad = world.squads.get(t, {}).get(fmt, []) if uses_squads(world, t) else team_regs.get(t, [])
            picked = [world.players[x] for x in xi if x in world.players]
            rule = overseas_rule(world, f, t)
            roles = {q.id: format_role(world, q, fmt) for q in picked}
            for x in squad:
                q = world.players.get(x)
                if q is None or q.retired or x in xi:
                    continue
                c = commit.get(x)
                if (c == "national" and kind != "national") or (c == "franchise" and kind == "domestic") \
                        or (by_day[f["date"]["day"]].get(x, set()) - {t}):
                    continue
                role = format_role(world, q, fmt)
                rivals = [o for o in picked if roles[o.id] == role]
                if rule is not None and q.nationality != rule[1]:      # overseas: only another overseas pick if the limit is full
                    over = [o for o in picked if o.nationality != rule[1]]
                    if len(over) >= rule[0]:
                        rivals = [o for o in rivals if o in over]
                gaps = [(outranks(world, q, o, fmt, role in ("pacer", "spinner")), o.id) for o in rivals]
                gap, over = max(gaps, default=(0.0, None))
                if gap > 0:
                    e = rec.setdefault(t, {}).setdefault(x, [0, 0.0, 0.0, None])
                    e[0] += 1
                    e[1] = round(e[1] + gap, 1)
                    e[2], e[3] = round(gap, 1), over


def youth(world, p) -> float:
    Y = world.org_config["people"]["youth"]
    age = p.age_in(world.date.season) or 26
    return max(0.0, min(1.0, (Y["zero_at"] - age) / (Y["zero_at"] - Y["full_until"])))


def reg_with(ctx: Ctx, pid: str, tid: str):
    return next((r for r in ctx.regs.get(pid, []) if r.team == tid), None)


def total_pay(ctx: Ctx, pid: str) -> float:
    return sum((r.terms or {}).get("wage", 0.0) for r in ctx.regs.get(pid, []))


def money_points(world, p, tid: str, pay: float, ref: float, total: float, kind: str) -> float:
    C = world.org_config["people"]
    M = C["money"]
    if ref <= 0:
        return 0.0
    poor = 1 + M["poor_bonus"] * (1 - min(1.0, total / M["poor_ref"]))
    return M["scale"] * C["kinds"][kind]["money"] * poor * math.log(max(pay, M["floor"] * ref) / ref)


def stage_points(world, p, fans: float, z: float, kind: str) -> tuple[float, float]:
    """(points, the fans his ability expects)"""
    C = world.org_config["people"]
    S = C["stage"]
    expect = S["ref_fans"] * math.exp(S["z_slope"] * z)
    r = max(-S["clip"], min(S["clip"], math.log(max(fans, 1.0) / expect)))
    return S["scale"] * C["kinds"][kind]["stage"] * r, expect


def drivers(world, p, tid: str, ctx: Ctx) -> dict:
    """{points: {driver: points}, inputs: {...}, memory, target} for a player and one of his teams."""
    from ..market.value import team_value
    C = world.org_config["people"]
    t = world.teams[tid]
    kind = t.kind
    K = C["kinds"][kind]
    org = world.orgs.get(tid, {})
    fmts = team_formats(world, tid)
    z = ctx.z(p.id, fmts)
    z_best = ctx.z(p.id, ("t20", "odi", "test"))
    stature = ctx.stature(p)
    yth = youth(world, p)
    reg = reg_with(ctx, p.id, tid)
    total = total_pay(ctx, p.id)
    pts, inp = {}, dict(stature=stature, youth=round(yth, 2))

    # money
    if kind == "national":
        from ..market.contracts import grade_slots
        retainers = {g: w for g, _, w in grade_slots(world, tid)}
        grade = (reg.terms or {}).get("grade") if reg else None
        exp_g = ctx.expected_grade(tid, p.id)
        pay, ref = retainers.get(grade, 0.0), retainers.get(exp_g, 0.0)
        inp.update(grade=grade, expected_grade=exp_g)
    else:
        pay = (reg.terms or {}).get("wage", 0.0) if reg else 0.0
        ref = team_value(world, p, tid)
    pts["money"] = money_points(world, p, tid, pay, ref, total, kind)
    inp.update(pay=round(pay), worth=round(ref), total_pay=round(total))

    # opportunity
    O = C["opportunity"]
    a_now, a_prev = ctx.apps[ctx.season].get(tid), ctx.apps[ctx.season - 1].get(tid)
    apps = (a_now["apps"][p.id] if a_now else 0) + O["prev_weight"] * (a_prev["apps"][p.id] if a_prev else 0)
    om_now = ctx.omitted.get(str(ctx.season), {}).get(tid, {}).get(p.id)
    om_prev = ctx.omitted.get(str(ctx.season - 1), {}).get(tid, {}).get(p.id)
    gaps = (om_now[1] if om_now else 0.0) + O["prev_weight"] * (om_prev[1] if om_prev else 0.0)
    snub = -O["drop"] * stature * gaps / O["gap_unit"]
    play = O["gain"] * (O["gain_base"] + O["youth_gain"] * yth) * math.log(1 + apps)
    opp = (snub + play) * K["opportunity"]
    last = om_now or om_prev
    patriot = 0.0
    if kind == "national":
        P = C["patriotism"]
        pat = world.ftp_config["boards"].get(tid, {}).get("patriotism", 0.6)
        if p.id in ctx.in_squad.get(tid, ()):
            patriot = P["scale"] * pat * P["in_squad"]
        elif reg is not None:
            patriot = P["scale"] * pat * P["capped"]
        inp["patriotism"] = pat
    pts["opportunity"] = opp + patriot
    inp.update(appearances=round(apps, 1), omissions=(om_now[0] if om_now else 0) + (om_prev[0] if om_prev else 0),
               omission_gaps=round(gaps, 1), last_snub=dict(gap=last[2], over=last[3]) if last else None,
               role=format_role(world, p, fmts[0]), representing=round(patriot, 1))

    # stage
    fans = org.get("num_fans", 0.0)
    pts["stage"], expect = stage_points(world, p, fans, z_best, kind)
    inp.update(num_fans=round(fans), expected_fans=round(expect))

    # status
    S = C["status"]
    st = ctx.standing.get(tid, {}).get(p.id, 0.0)
    captain = p.id in org.get("captain", {}).values()
    have = S["captain"] * captain + S["starter"] * st
    if kind == "national" and reg is not None and (reg.terms or {}).get("grade"):
        have += S["grades"].get(reg.terms["grade"], 0.0)
    pts["status"] = S["scale"] * K["status"] * (have - S["expect_per_stature"] * stature)
    inp.update(captain=captain, standing=st)

    # success
    U = C["success"]
    pw = (a_now["p"] if a_now else 0) + U["prev_weight"] * (a_prev["p"] if a_prev else 0)
    ww = (a_now["w"] if a_now else 0) + U["prev_weight"] * (a_prev["w"] if a_prev else 0)
    ws = ww / pw if pw else 0.5
    tro = sum(org.get("trophies", {}).get(str(s), 0) for s in (ctx.season, ctx.season - 1))
    pts["success"] = U["scale"] * K["success"] * ((ws - 0.5) * 2 + U["trophy"] * min(U["trophies_max"], tro))
    inp.update(win_share=round(ws, 2), trophies=tro)

    pts = {k: round(v, 1) for k, v in pts.items()}
    mem = round(memory_total(world, p, tid), 1)
    return dict(points=pts, inputs=inp, memory=mem, target=round(target_of(world, sum(pts.values()) + mem), 1))


def ties(world, p, ctx: Ctx) -> list[str]:
    """The teams whose drivers he weighs: his registrations, plus his national side by nationality."""
    out = {r.team for r in ctx.regs.get(p.id, []) if r.team in world.teams}
    nat = ctx.nat_of.get(p.nationality)
    if nat and not p.franchise_only:
        out.add(nat)
    return sorted(out)


def num_fans_start(world, tid: str) -> float:
    N = world.org_config["economy"]["num_fans"]
    t = world.teams[tid]
    if t.kind == "national":
        return N["boards"].get(tid, 1e6)
    if t.kind == "franchise":
        from ..org.common import league_of
        return N["leagues"].get(league_of(world, tid), 0.5e6)
    b = domestic_board(world, tid)
    return N["domestic"].get(b, N["domestic"]["default"])
