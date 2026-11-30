"""
Money. Every organisation keeps cash (negative = debt) and a ledger per season and category; all money
moves through post() and transfer(), so transfers between organisations (board grants) net to zero.

Weekly: income instalments (broadcast / central pool, sponsorship, club base income; scaled by popularity and
fans), the board's grants to its clubs, wages and retainers, the budget levers (staff, facilities, academy,
marketing), overheads and interest. Each played match: gate for the home side, match fees, travel. Finals pay
prize money when they are played (first-class: the table at season end). The ICC's distribution is paid weekly
with the broadcast money. Season end: fans, the season's accounts, and normal revenue moves towards what the season
earned.

Normal revenue is the organisation's size: overheads and the default budget are shares of it, so an organisation
that earns more (fans, popularity, a bigger ground, full membership, titles) runs bigger budgets.

Levers are measured against what the organisation spent on them at the start (lever_ref, fixed in dollars): that
spend holds a level at 50, double it and the level heads for 100. So the world starts as the data have it, and a
side that invests beyond its start, or grows and spends more, produces better players (facilities, staff, academy)
and wins fans (marketing); one that shrinks falls behind. A level moves a little each week towards its target.

Autopilot (every AI side, and a manager's until the manager sets the budget): each season the budget is the
default scaled by how cash stands against a reserve, so spending follows income and savings return to the reserve.
"""
from __future__ import annotations

import math
from collections import defaultdict

from ..dates import abs_week, season_of, w_abs
from .common import FORMATS, board_scale, club_economy, club_scale, domestic_board, league_of, squads_by_team

LEVERS = ("staff", "facilities", "academy", "marketing")


def post(world, tid: str, cat: str, amount: float) -> None:
    org = world.orgs[tid]
    led = org["ledger"].setdefault(str(world.date.cricket_season), {})
    led[cat] = round(led.get(cat, 0.0) + amount, 2)
    org["cash"] = round(org["cash"] + amount, 2)


def transfer(world, frm: str, to: str, cat: str, amount: float) -> None:
    post(world, frm, cat, -amount)
    post(world, to, cat, amount)


def wage_bill(world, tid: str, regs=None) -> float:
    regs = regs if regs is not None else [r for r in world.registrations if r.team == tid]
    return sum((r.terms or {}).get("charge", (r.terms or {}).get("wage", 0.0)) for r in regs)


def default_spend(world, tid: str, lever: str) -> float:
    org = world.orgs[tid]
    return org["normal"] * world.org_config["economy"]["budget_shares"][org["kind"]].get(lever, 0.0)


def lever_ref(world, tid: str, lever: str) -> float:
    """The yearly spend that holds a lever at 50: the organisation's default when it was set up (the game's start)."""
    ref = world.orgs[tid].get("lever_ref", {}).get(lever)
    return default_spend(world, tid, lever) if ref is None else ref


def lever_target(world, tid: str, lever: str) -> float:
    """Where a lever is heading at its budget: 50 x spend / lever_ref, 0-100 (marketing has no level; its target
    says how hard it pushes the fans)."""
    d = lever_ref(world, tid, lever)
    return 50.0 if d <= 0 else min(100.0, max(0.0, 50.0 * world.orgs[tid]["budget"].get(lever, 0.0) / d))


def pop_factor(world, tid: str) -> float:
    """Popularity of the formats a team sells, against the start of the game."""
    pop = world.popularity
    t = world.teams[tid]
    if t.kind == "franchise":
        now, start = pop["global"]["t20"], world.ftp_config["settings"]["popularity"]["initial"]["t20"]
    else:
        b = tid if t.kind == "national" else domestic_board(world, tid)
        cur = pop.get("boards", {}).get(b) or pop["global"]
        now = sum(cur[f] for f in FORMATS) / 3
        start = sum(world.ftp_config["boards"].get(b, {}).get("format_pref", {f: 60 for f in FORMATS}).values()) / 3
    return min(1.6, max(0.5, 0.6 + 0.4 * now / max(1.0, start)))


def fan_factor(org: dict) -> float:
    return min(1.6, max(0.4, 1.0 + 0.5 * (org["fans"] - org["fans_start"]) / 50))


def weekly(world, rng=None) -> None:
    """One week of income and costs for every organisation."""
    E = world.org_config["economy"]
    regs = squads_by_team(world)
    move = E["level_move"]
    for tid in sorted(world.orgs):
        if tid not in world.teams:
            continue
        org, t = world.orgs[tid], world.teams[tid]
        pf, ff = pop_factor(world, tid), fan_factor(org)
        if t.kind == "national":
            d = E["boards"].get(tid, {})
            post(world, tid, "broadcast", d.get("broadcast", 0) * pf / 52)
            post(world, tid, "sponsorship", d.get("sponsorship", 0) * ff / 52)
            if E["icc_share"].get(tid):
                post(world, tid, "icc", E["icc_pool"] * E["icc_share"][tid] / 52)
            post(world, tid, "overhead", -org["normal"] * d.get("overhead", 0.5) / 52)
            clubs = [c for c in world.teams if world.teams[c].kind == "domestic" and domestic_board(world, c) == tid]
            if clubs:
                each = org["budget"].get("domestic_grants", 0.0) / 52 / len(clubs)
                for c in sorted(clubs):
                    if c in world.orgs:
                        transfer(world, tid, c, "grants", each)
        elif t.kind == "franchise":
            lg = league_of(world, tid)
            d = E["leagues"].get(lg, {})
            post(world, tid, "central", d.get("central", 0) * pf * league_growth(world, lg) / 52)
            post(world, tid, "sponsorship", d.get("sponsorship", 0) * ff / 52)
            post(world, tid, "overhead", -org["normal"] * d.get("overhead", 0.45) / 52)
        else:
            d = club_economy(world, domestic_board(world, tid))
            post(world, tid, "commercial", d["base"] * ff * pf / 52)
            post(world, tid, "overhead", -org["normal"] * d["overhead"] / 52)
        bill = wage_bill(world, tid, regs.get(tid, []))
        if bill:
            post(world, tid, "wages", -bill / 52)
        for lv in LEVERS:
            spend = org["budget"].get(lv, 0.0)
            if spend:
                post(world, tid, lv, -spend / 52)
            if lv != "marketing":
                org[lv] = round(org[lv] + (lever_target(world, tid, lv) - org[lv]) * move, 3)
        if org["cash"] < 0:
            post(world, tid, "interest", org["cash"] * E["debt"]["interest"] / 52)
        org["weeks"] = org.get("weeks", 0) + 1                  # weeks of accounts this season (normal revenue)


def league_growth(world, lg: str) -> float:
    """A league's media rights grow with its salary cap: (1 + purse_growth) ^ seasons since the market's purse_base."""
    M = world.org_config["market"]
    g = M.get("leagues", {}).get(lg, {}).get("purse_growth", M.get("purse_growth", 0.0))
    return (1 + g) ** max(0, world.date.cricket_season - M.get("purse_base", world.date.cricket_season))


# ── matches ──────────────────────────────────────────────────────────────────
def _rival(world, a: str, b: str) -> float:
    key = sorted((a, b))
    for r in world.ftp_config["series"].get("rivalry_bonus", []):
        if sorted(r["teams"]) == key:
            return 1.0 + world.org_config["economy"]["gate_curve"]["rival_bonus"]
    return 1.0


def gate(world, f: dict) -> tuple[str | None, float]:
    """(team that takes the gate, amount) for a played fixture."""
    E, G = world.org_config["economy"], world.org_config["economy"]["gate_curve"]
    kind = f["source"]["kind"]
    fmt = world.rules[f["rules"]]["skill_format"]
    home = f["home"]
    if kind == "icc" or home not in world.orgs:
        return None, 0.0
    org = world.orgs[home]
    if kind == "tour":
        d = E["boards"].get(home, {})
        pop = world.popularity.get("boards", {}).get(home, world.popularity["global"])[fmt]
        rival = _rival(world, f["home"], f["away"])
    elif kind == "league":
        d = E["leagues"].get(f["comp"], {})
        pop, rival = world.popularity["global"]["t20"], 1.0
    else:
        b = domestic_board(world, home)
        d = club_economy(world, b)
        pop = world.popularity.get("boards", {}).get(b, world.popularity["global"])[fmt]
        rival = 1.0
    stage = 1.0 + (G["final_bonus"] if f["stage"] == "Final" else G["knockout_bonus"]
                   if f["stage"].startswith(("Semi", "Qualifier", "Eliminator")) else 0.0)
    fill = G["base_fill"] * (1 + G["pop_weight"] * (pop - 50) / 50) * (1 + G["fans_weight"] * (org["fans"] - 50) / 50) * stage * rival
    fill = min(1.0, max(0.05, fill))
    days = 1 + G["test_days_fill"] * (max(1, f.get("days", 1)) - 1)
    from ..venues import size
    return home, round(d.get("capacity", 5000) * size(world, f.get("venue")) * fill * d.get("ticket", 5) * days, 2)


def settle_fixture(world, f: dict) -> None:
    """Gate, match fees and travel for a played fixture (once)."""
    from ..market.contracts import match_fee
    E = world.org_config["economy"]
    if f.get("paid") or f["status"] != "played":
        return
    f["paid"] = True
    who, amt = gate(world, f)
    if who and amt:
        post(world, who, "gate", amt)
    kind, fmt = f["source"]["kind"], world.rules[f["rules"]]["skill_format"]
    xis = f.get("xi") or {}
    for side in (f["home"], f["away"]):
        if side not in world.orgs:
            continue
        n = len(xis.get(side, []))
        if kind in ("tour", "icc"):
            post(world, side, "match_fees", -match_fee(world, side, fmt) * n)
            if kind == "icc" or side != f["home"]:
                post(world, side, "travel", -E["travel"]["tour_week"] * board_scale(world, side) * (f.get("days", 1) + 2) / 7)
        elif kind == "domestic":
            b = domestic_board(world, side)
            fee = E["domestic_match_fee"].get(b, E["domestic_match_fee"]["default"] * club_scale(world, b))
            post(world, side, "match_fees", -fee * n * max(1, f.get("days", 1)))
            if side != f["home"]:
                post(world, side, "travel", -E["travel"]["domestic_match"])
        elif kind == "league" and side != f["home"]:
            post(world, side, "travel", -E["travel"]["league_match"])
    if f["stage"] == "Final" and f.get("result"):
        _final_prizes(world, f)


def _final_prizes(world, f: dict) -> None:
    E = world.org_config["economy"]["prize"]
    r = f["result"]
    win = r.get("winner") or r.get("tiebreak") or f["home"]
    lose = f["away"] if win == f["home"] else f["home"]
    kind, sid = f["source"]["kind"], f["source"]["id"]
    if kind == "icc":
        ev = next((e for c in world.ftp.get("cycles", {}).values() for e in c["events"] if e["id"] == sid), None)
        pz = E["icc"].get(ev["event"] if ev else "", E["icc"]["default"])
        semis = {x for g in world.fixtures.values() if g["source"]["id"] == sid and g["stage"].startswith("Semi")
                 and g.get("result") for x in (g["home"], g["away"])} - {win, lose}
        paid = {win: pz[0], lose: pz[1], **{s: pz[2] for s in semis}}
        for b in (ev or {}).get("field") or (ev or {}).get("participants", []):
            paid.setdefault(b, pz[3])
        for b, a in sorted(paid.items()):
            if b in world.orgs and a:
                post(world, b, "prize", a)
    elif kind == "league":
        pz = world.org_config["economy"]["leagues"].get(f["comp"], {}).get("prize", [0, 0, 0])
        playoff = {x for g in world.fixtures.values() if g["source"]["id"] == sid and g["stage"] not in ("League", "Final")
                   for x in (g["home"], g["away"]) if x in world.orgs} - {win, lose}
        for b, a in [(win, pz[0]), (lose, pz[1])] + [(x, pz[2]) for x in sorted(playoff)]:
            if b in world.orgs and a:
                post(world, b, "prize", a)
    elif kind == "domestic":
        b = domestic_board(world, win) or ""
        pz = E["domestic"].get(b) or [x * club_scale(world, b) for x in E["domestic"]["default"]]
        for t, a in ((win, pz[0]), (lose, pz[1])):
            if t in world.orgs:
                post(world, t, "prize", a)


def settle_week(world) -> None:
    now = abs_week(world.date.season, world.date.week)
    for fid in sorted(world.fixtures):
        f = world.fixtures[fid]
        if f["status"] == "played" and not f.get("paid") and w_abs(f["date"]) <= now:
            settle_fixture(world, f)


# ── season end ───────────────────────────────────────────────────────────────
def season_results(world, season: int) -> dict[str, list[int]]:
    """team -> [played, won] in matches of this season (from the match log)."""
    out = defaultdict(lambda: [0, 0])
    for m in world.match_log.values():
        if season_of(m["d"][0], m["d"][1]) != season:
            continue
        for t in m["x"]:
            out[t][0] += 1
            out[t][1] += m["w"] == t
    return out


def first_class_prizes(world, season: int) -> None:
    from ..fixtures import standings
    E = world.org_config["economy"]["prize"]["domestic"]
    for b, d in world.lifecycle_config.get("domestic", {}).items():
        if d.get("matches", {}).get("fc", 0) <= 0 or b not in world.teams:
            continue
        tab = standings(world, f"dom-{b}-fc-{season}")
        if len(tab) >= 2 and tab[0]["p"]:
            pz = E.get(b) or [x * club_scale(world, b) for x in E["default"]]
            for row, a in zip(tab[:2], pz):
                if row["team"] in world.orgs:
                    post(world, row["team"], "prize", a)


def season_end(world, season: int) -> None:
    E = world.org_config["economy"]
    F = E["fans"]
    first_class_prizes(world, season)
    res = season_results(world, season)
    from .common import stars_in
    for tid in sorted(world.orgs):
        if tid not in world.teams:
            continue
        org = world.orgs[tid]
        p, w = res.get(tid, [0, 0])
        ws = w / p if p else 0.5
        mk = lever_ref(world, tid, "marketing")
        mfx = E["effects"]["marketing_fans"] * ((org["budget"].get("marketing", 0) / mk) - 1) if mk > 0 else 0.0
        org["fans"] = round(min(100.0, max(3.0, org["fans"] + F["result_weight"] * (ws - 0.5) * 2 + mfx
                                           + F["star_weight"] * min(3, stars_in(world, tid)) / 3
                                           - F["reversion"] * (org["fans"] - org["fans_start"]))), 2)
        N = E["num_fans"]
        if "num_fans_start" in org:
            org["num_fans"] = round(org["num_fans_start"] * math.exp((org["fans"] - org["fans_start"]) / N["fan_index_scale"]))
        led = org["ledger"].get(str(season), {})
        inc = sum(v for v in led.values() if v > 0)
        exp = sum(v for v in led.values() if v < 0)
        org["history"].append(dict(season=season, revenue=round(inc), expenses=round(-exp), profit=round(inc + exp),
                                   cash=round(org["cash"]), fans=org["fans"], played=p, won=w,
                                   influence=org["influence"], confidence=org["confidence"]))
        org["history"] = org["history"][-12:]
        for s in [k for k in org["ledger"] if int(k) < season - 3]:
            del org["ledger"][s]
        if org.pop("weeks", 0) >= E["normal"]["min_weeks"]:
            org["normal"] = round(normal_after(world, org, led), -3)


def earned(world, led: dict) -> float:
    """A season's operating income (the categories in economy.json normal.income; not one-off fees)."""
    return sum(max(0.0, led.get(c, 0.0)) for c in world.org_config["economy"]["normal"]["income"])


def normal_after(world, org: dict, led: dict) -> float:
    """Normal revenue after a full season: memory x the old + the rest x what the season earned."""
    m = world.org_config["economy"]["normal"]["memory"]
    return m * org["normal"] + (1 - m) * earned(world, led)


def reserve(world, tid: str) -> float:
    """The cash the autopilot keeps in hand: a share of normal revenue by kind (also the starting cash)."""
    org = world.orgs[tid]
    return world.org_config["economy"]["autopilot"]["reserve"][org["kind"]] * org["normal"]


def spend_scale(world, tid: str) -> float:
    """The autopilot's scale on the default budget: 1 with cash at the reserve, gain x the gap (as a share of normal
    revenue) above or below, within range."""
    A = world.org_config["economy"]["autopilot"]
    org = world.orgs[tid]
    k = 1 + A["gain"] * (org["cash"] - reserve(world, tid)) / max(1.0, org["normal"])
    return min(A["range"][1], max(A["range"][0], k))


def auto_budget(world, tid: str, apply: bool = True) -> dict:
    """The season's budget on autopilot (AI sides, and a manager's while autopilot is on): each lever at its default
    x the scale; a board's grants to its clubs move by `grants` of the scale's change; the wage budget leaves room
    for signings (wage_room) only while cash is at the reserve or above. apply=False: what it would be now."""
    org = world.orgs[tid]
    E = world.org_config["economy"]
    A = E["autopilot"]
    k = spend_scale(world, tid)
    cut = org.get("budget_cut") or [None, 0.0]                      # a change of direction (tenure.collapse)
    keep = 1 - cut[1] if cut[0] == world.date.cricket_season else 1.0
    out = {lv: round(default_spend(world, tid, lv) * k * keep, -3) for lv in LEVERS}
    if org["kind"] == "national":
        base = org["normal"] * E["boards"].get(tid, {}).get("domestic_grants", 0.1)
        out["domestic_grants"] = round(base * (1 + A["grants"] * (k - 1)), -3)
    out["wages"] = round(max(wage_bill(world, tid) * (1 + A["wage_room"]) * min(1.0, k), org["normal"] * 0.05), -3)
    if apply:
        org["budget"].update(out)
    return out


def manager_budget(world, tid: str, item: dict) -> dict:
    """A manager's budget order: {"autopilot": true} hands the budget to the autopilot (its budget from now);
    any budget line takes it over (autopilot off)."""
    org = world.orgs[tid]
    if item.get("autopilot"):
        org["autopilot"] = True
        return auto_budget(world, tid)
    org["autopilot"] = False
    return set_budget(world, tid, {k: v for k, v in item.items() if k not in ("team", "autopilot")})


def set_budget(world, tid: str, budget: dict) -> dict:
    """A manager's budget (validated: non-negative, at most 3x the default per lever)."""
    org = world.orgs[tid]
    out = dict(org["budget"])
    for k, v in (budget or {}).items():
        if k not in LEVERS + ("domestic_grants", "wages"):
            continue
        if k == "domestic_grants" and org["kind"] != "national":
            continue
        try:
            v = float(v)
        except (TypeError, ValueError):
            continue
        cap = 3 * (max(default_spend(world, tid, k), lever_ref(world, tid, k)) if k in LEVERS else org["normal"])
        out[k] = round(min(max(0.0, v), cap), -3)
    org["budget"] = out
    return out


def development_factors(world) -> tuple[dict, dict]:
    """player -> development multiplier (facilities of his teams), player -> training multiplier (staff)."""
    if not world.orgs:
        return {}, {}
    X = world.org_config["economy"]["effects"]
    fac, stf = defaultdict(list), defaultdict(list)
    for r in world.registrations:
        o = world.orgs.get(r.team)
        if o:
            fac[r.player].append(o["facilities"])
            stf[r.player].append(o["staff"])
    dev = {k: 1 + X["facilities_dev"] * (sum(v) / len(v) - 50) / 50 for k, v in fac.items()}
    tr = {k: 1 + X["staff_training"] * (sum(v) / len(v) - 50) / 50 for k, v in stf.items()}
    return dev, tr


def apply_academy(world, L, cfg, new_ids: list[str]) -> None:
    """New intake players gain hidden talent and a little skill from their club's and board's academies."""
    import math
    if not world.orgs:
        return
    X, T = world.org_config["economy"]["effects"], cfg["talent"]
    club = {r.player: r.team for r in world.registrations if r.kind == "domestic"}
    for k in new_ids:
        p = world.players[k]
        tid = club.get(k)
        if tid is None or tid not in world.orgs:
            continue
        b = domestic_board(world, tid)
        lv = [world.orgs[tid]["academy"]] + ([world.orgs[b]["academy"]] if b in world.orgs else [])
        a = (sum(lv) / len(lv) - 50) / 50
        if abs(a) < 1e-6:
            continue
        for attr, st in p.state.items():
            sd_u = math.sqrt(T["persistent_share"] * L.A[attr]["q"] / T["horizon"])
            st["u"] = round(st["u"] + X["academy_talent"] * sd_u * a, 6)
            if L.is_dep(attr):             # a departure from his ability, which takes the academy's offset
                continue
            for key in ("x", "M"):
                st[key][0] = round(st[key][0] + X["academy_offset"] * a, 6)
