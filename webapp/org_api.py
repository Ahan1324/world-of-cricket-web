"""
Organisation views of the game webapp: board (influence, objectives, proposals, tours), finances, contracts,
market (free agents, league rules, the live auction / draft room), trades, domestic structure, stadiums, and a player's
relationship with the manager's side.

Settings without chance (budget, captain, retentions, NOC policy, renewal choices) apply at once under the
lock, like training. Actions with an outcome (offers, releases, central contracts, demand
replies, proposals, votes, tours, NOC rulings, FTP lobbies, stadium projects) are queued in world.meta["queued_orders"] and go
into the engine as decisions on the next day (engine/game.advance). The exception is a series arranged from the
calendar: the manager sees the odds and pays the influence, and the other board answers at once (seeded by the date);
and trades, where the manager sees every factor in the other side's answer, so a proposal is answered at once.
"""
from __future__ import annotations

import json
import random
from collections import defaultdict

from flask import Blueprint, jsonify, request

from engine.store import name_matches
from engine import selection as SEL
from engine import venues as V
from engine.dates import abs_day, abs_week, d_abs, day_of, season_of, week_of
from engine.events import Event
from engine.market import auction_ai as AI
from engine.market import contracts as CT
from engine.market import free_agency as FA
from engine.market import league_market as LMK
from engine.market import trades as TRD
from engine.market.value import domestic_value, league_value, team_value
from engine.org import economy as ECO
from engine.org import influence as INF
from engine.org import proposals as PR
from engine.org import tours as TR
from engine.org import squads as SQ
from engine.org.common import domestic_board, league_of, player_z, standing, team_board, team_formats
from engine.people import actions as PA
from engine.people.intentions import biggest_drag
from engine.people.relations import memory_items, relation

bp = Blueprint("org", __name__)
H: dict = {}             # helpers from app.py: W, my_team, LOCK, save_soon, name, comp_name, role, inbox, player_row, agg_stats, fixture_view

QUEUED = ("contract_offer", "contract_release", "central_contracts", "loan", "demand_reply", "proposal",
          "vote", "lobby", "propose_tour", "tour_reply", "objective_renegotiate", "noc_override", "ftp_lobby", "stadium",
          "domestic_setup", "retire_talk")
DIRECT = ("budget", "captain", "retain", "noc_policy", "renewal", "prospects")


def init(**helpers) -> None:
    H.update(helpers)


def _w():
    return H["W"]()


def _me(w):
    return H["my_team"](w)


def money(x) -> float:
    return round(float(x or 0))


# ── queued orders ────────────────────────────────────────────────────────────
def queued(w) -> dict:
    return w.meta.setdefault("queued_orders", {})


def take_queued(w) -> dict:
    """The orders for the next day (called by /api/advance)."""
    return w.meta.pop("queued_orders", None) or {}


def pending_list(w) -> list:
    return [dict(kind=k, i=i, item=x) for k, xs in queued(w).items() for i, x in enumerate(xs)]


@bp.route("/api/org/order", methods=["POST"])
def order():
    body = request.get_json(force=True) or {}
    kind, item = body.get("kind"), body.get("item") or {}
    with H["LOCK"]:
        w = _w()
        me = _me(w)
        if w is None or me is None:
            return jsonify(error="no game"), 400
        if kind in DIRECT:
            err = direct(w, me, kind, item)
            if err:
                return jsonify(error=err), 400
            H["save_soon"](1.0)
            return jsonify(ok=True, applied=True)
        if kind not in QUEUED:
            return jsonify(error=f"unknown order {kind}"), 400
        q = queued(w)
        xs = q.setdefault(kind, [])
        key = {"contract_offer": "player", "contract_release": "player", "demand_reply": "id",
               "vote": "id", "tour_reply": "id", "noc_override": "player", "central_contracts": "board", "stadium": "venue",
               "retire_talk": "id"}.get(kind)
        if key:
            xs[:] = [x for x in xs if x.get(key) != item.get(key)]
        if kind == "central_contracts" and xs:
            item = dict(item, grades={**xs[-1].get("grades", {}), **item.get("grades", {})})
            xs.clear()
        xs.append(item)
    H["save_soon"](1.0, full=False)
    return jsonify(ok=True, queued=True, pending=pending_list(w))


@bp.route("/api/org/order/cancel", methods=["POST"])
def cancel():
    body = request.get_json(force=True) or {}
    with H["LOCK"]:
        w = _w()
        xs = queued(w).get(body.get("kind"), [])
        i = int(body.get("i", -1))
        if 0 <= i < len(xs):
            xs.pop(i)
        if not xs:
            queued(w).pop(body.get("kind"), None)
    H["save_soon"](1.0, full=False)
    return jsonify(ok=True, pending=pending_list(w))


def direct(w, me, kind, item) -> str | None:
    if kind == "budget":
        ECO.manager_budget(w, me.id, item)
        return None
    if kind == "captain":
        fmt = item.get("format") if item.get("format") in team_formats(w, me.id) else team_formats(w, me.id)[0]
        if item.get("player") not in SQ.captain_options(w, me.id, fmt):
            return "he is not in that format's squad"
        PA.set_captain(w, me.id, fmt, item["player"], w.date)
        return None
    if kind == "retain":
        ev = LMK.set_retentions(w, me.manager, dict(item, team=me.id), w.date)
        return None if ev and ev[0].kind == "retain_set" else (ev[0].data.get("reason") if ev else "not possible")
    if kind == "noc_policy":
        if me.kind != "national":
            return "only national boards set NOC policy"
        from engine.ftp.config import NOC_POLICIES
        noc = w.ftp_config["boards"][me.id].setdefault("noc", {})
        if item.get("league"):
            if item.get("policy") not in NOC_POLICIES:
                return f"policy must be one of {NOC_POLICIES}"
            noc[item["league"]] = item["policy"]
        if item.get("max_foreign_leagues") is not None:
            noc["max_foreign_leagues"] = max(0, min(12, int(item["max_foreign_leagues"])))
        return None
    if kind == "renewal":
        if not any(r.player == item.get("player") and r.team == me.id for r in w.registrations):
            return "not your player"
        w.orgs[me.id].setdefault("renewals", {})[item["player"]] = "renew" if item.get("choice") == "renew" else "release"
        return None
    if kind == "prospects":
        rows = w.meta.get("prospects", {}).get(me.id)
        if not rows:
            return "your club has no scouted prospects now"
        ids = {d["id"] for d in rows}
        w.orgs[me.id]["prospect_picks"] = [x for x in item.get("players") or [] if x in ids]
        return None
    return "unknown"


# ── board ────────────────────────────────────────────────────────────────────
def proposal_view(w, p, me):
    """A motion: what it changes, where it stands, and every member's vote with what turning it would cost."""
    nm = H["name"]
    V = PR.voters(w, p["scope"])
    tot = sum(V.values()) or 1.0
    is_open = p["status"] == "open"
    members = []
    for t, wt in sorted(V.items(), key=lambda x: (-x[1], nm(w, x[0]))):
        s = p.get("stance", {}).get(t)
        managed = w.teams[t].manager != "ai" if t in w.teams else False
        members.append(dict(id=t, name=nm(w, t), share=round(wt / tot, 3), vote=p["votes"].get(t), managed=managed,
                            proposer=t == p["proposer"], certainty=None if s is None else round(PR.certainty(w, s), 2),
                            lobby_cost=PR.lobby_cost(w, p, t) if is_open and s is not None and t != me.id and me.id in V else None,
                            lobbied=[l["by"] for l in p.get("lobbied", []) if l["target"] == t]))
    return dict(id=p["id"], scope=p["scope"], body=PR.body_name(w, p["scope"]), rule=p["rule"], value=p["value"],
                old=p.get("old"), text=PR.describe(w, p), status=p["status"], proposer=p["proposer"],
                proposer_name=nm(w, p["proposer"]), support=round(PR.support(w, p), 3) if is_open else p.get("support"),
                chance=PR.chance(w, p) if is_open else None, need=PR.G(w)["pass_share"], cost=p.get("cost"),
                my_vote=p["votes"].get(me.id), can_vote=me.id in p["stakeholders"] and is_open, member=me.id in V,
                season=p.get("season"), members=members,
                yes=round(sum(m["share"] for m in members if m["vote"] == "yes"), 3),
                no=round(sum(m["share"] for m in members if m["vote"] == "no"), 3))


def scopes_for(w, me) -> list[dict]:
    """The rule scopes this side can propose in, with each rule's current value, options and cost."""
    out = []
    t = me
    if t.kind == "franchise":
        lg = league_of(w, t.id)
        if lg in w.org_config["market"]["leagues"]:
            out.append(("league:" + lg, H["comp_name"](w, lg)))
    if t.kind == "national":
        for lg, d in w.ftp_config["leagues"].items():
            if d.get("home_board") == t.id and lg in w.org_config["market"]["leagues"]:
                out.append(("league:" + lg, H["comp_name"](w, lg)))
    b = team_board(w, t.id) if t.kind != "franchise" else None
    if b and b in w.lifecycle_config.get("domestic", {}):
        out.append(("domestic:" + b, f"{w.teams[b].name} domestic game"))
    if t.kind == "national":
        out.append(("icc", "the ICC"))
    res = []
    for scope, label in out:
        owner, _ = PR.scope_teams(w, scope)
        is_owner = owner == t.id
        rules = []
        if scope.startswith("league:"):
            for r, spec in w.org_config["market"]["proposable"].items():
                rules.append(dict(rule=r, current=PR.current(w, scope, r), options=spec if isinstance(spec, list) else None, type=spec))
        elif scope.startswith("domestic:"):
            for r, spec in w.org_config["domestic_rules"]["rules"].items():
                if r == "noc":
                    for lg in w.ftp_config["leagues"]:
                        rules.append(dict(rule=f"noc.{lg}", current=PR.current(w, scope, f"noc.{lg}"), options=spec["values"], type="list"))
                    continue
                rules.append(dict(rule=r, label=DOM_RULE_LABEL.get(r), current=PR.current(w, scope, r), options=spec.get("values"),
                                  min=spec.get("min"), max=spec.get("max"), type="list" if "values" in spec else "int"))
        else:
            for ev, e in w.ftp_config["events"].items():
                F = PR.event_formats(w, ev)
                if F:
                    rules.append(dict(rule=f"events.{ev}.format", label=e["name"] + ": format", current=PR.format_id(w, ev),
                                      options=list(F), labels={k: o["label"] for k, o in F.items()}, type="list"))
                    lo, hi = PR.team_range(w, ev)
                    rules.append(dict(rule=f"events.{ev}.teams", label=e["name"] + ": teams", current=e.get("teams"), min=lo, max=hi, type="int"))
                rules.append(dict(rule=f"events.{ev}.active", label=e["name"] + ": held", current=e.get("active", True), options=[True, False], type="list"))
                rules.append(dict(rule=f"events.{ev}.every", label=e["name"] + ": every (years)", current=e.get("every"), min=1, max=8, type="int"))
            for r in PR.rules_of(w, "icc"):
                if r.startswith("membership."):
                    rules.append(dict(rule=r, label=f"{w.teams[r.split('.', 1)[1]].name}: full membership (Test status)",
                                      current="associate", options=["full"], labels={"full": "full member"}, type="list"))
        comp = PR.match_comp(scope)
        what = "T20 internationals" if scope == "icc" else H["comp_name"](w, comp) if comp in w.competitions else "its T20 competition"
        if not scope.startswith("domestic:") or w.lifecycle_config.get("domestic", {}).get(scope[9:], {}).get("matches", {}).get("t20", 0) > 0:
            rules.append(dict(rule="match.format", label=f"{what}: format", current=PR.current(w, scope, "match.format"),
                              options=["t20", "hundred"], labels={"t20": "20 overs", "hundred": "100 balls (the Hundred)"}, type="list"))
            rules.append(dict(rule="match.impact_player", label=f"{what}: Impact Player", current=PR.current(w, scope, "match.impact_player"),
                              options=[True, False], type="list"))
        for r in rules:
            r["cost"] = PR.fee(w, scope, r["rule"], t.id)
        V = PR.voters(w, scope)
        res.append(dict(scope=scope, label=label, owner=owner, owner_name=H["name"](w, owner) if owner else None,
                        is_owner=is_owner, rules=rules, my_share=round(V.get(t.id, 0) / max(1e-9, sum(V.values())), 3),
                        members=len(V)))
    return res


@bp.route("/api/org/board")
def board():
    w = _w()
    me = _me(w)
    org = w.orgs[me.id]
    C = w.org_config["influence"]
    mine = {s for s, _ in [(x["scope"], 0) for x in scopes_for(w, me)]}
    props = [proposal_view(w, p, me) for p in sorted(w.politics.get("proposals", {}).values(), key=lambda p: p["id"], reverse=True)
             if me.id == p["proposer"] or me.id in p["stakeholders"] or p["scope"] in mine]
    tours = []
    for p in sorted(w.politics.get("tours", {}).values(), key=lambda p: p["id"], reverse=True):
        if me.id in (p["proposer"], p["opponent"]):
            tours.append(dict(id=p["id"], proposer=p["proposer"], opponent=p["opponent"], host=p["host"], status=p["status"],
                              counts=p["counts"], start=day_of(p["start"]), chance=p.get("chance"), mine=p["proposer"] == me.id,
                              proposer_name=H["name"](w, p["proposer"]), opponent_name=H["name"](w, p["opponent"])))
    boards = [dict(id=b, name=w.teams[b].name) for b, t in sorted(w.teams.items()) if t.kind == "national" and b != me.id]
    lobby = None
    if me.kind == "national":
        lobby = dict(costs={k: INF.cost(w, me.id, f"lobby:{k}") for k in C["costs"]["lobby"]},
                     pending=[lb for lb in w.ftp.get("lobbies", []) if lb.get("board") == me.id],
                     events=[dict(id=k, name=e["name"]) for k, e in w.ftp_config["events"].items()])
    captains = [dict(format=f, captain=SQ.captain_of(w, me.id, f),
                     options=sorted((dict(id=x, name=w.players[x].name, role=H["role"](w.players[x])) for x in SQ.captain_options(w, me.id, f)),
                                    key=lambda o: o["name"])) for f in team_formats(w, me.id)]
    pr = org.get("priorities") or {}
    dims = [dict(id=k, **v) for k, v in sorted(pr.get("dims", {}).items(), key=lambda x: -x[1].get("pull", 0))]
    crisis = dict(until=day_of(org["crisis_until"] * 7), why=org.get("crisis_why")) if INF.in_crisis(w, me.id) else None
    ult = org.get("ultimatum")
    ultimatum = ult and dict(until=day_of(ult["until"] * 7), weeks_left=ult["until"] - abs_week(w.date.season, w.date.week))
    gap = (C["confidence"]["warn"] - org["confidence"]) / C["confidence"]["warn"]
    displeasure = round(C["confidence"].get("displeasure", 0) * INF.weight(w, me.id) * gap, 1) if gap > 0 else 0.0
    season_log = [l[2] for l in org.get("influence_log", []) if season_of(l[0], l[1]) == w.date.cricket_season]
    return jsonify(team=me.id, kind=me.kind, influence=org["influence"], confidence=org["confidence"],
                   earned=round(sum(x for x in season_log if x > 0), 1), spent=round(-sum(x for x in season_log if x < 0), 1),
                   conf_warn=C["confidence"]["warn"], conf_crisis=C["confidence"]["crisis"], ultimatum=ultimatum,
                   sackable=bool(C["confidence"].get("sackable")), displeasure=displeasure,
                   log=list(reversed(org.get("influence_log", [])))[:30], priorities=dims,
                   satisfaction=pr.get("satisfaction", 0.0), eased=pr.get("eased"), past=org.get("priorities_past"),
                   payout=w.org_config["objectives"]["payout"], weight=round(INF.weight(w, me.id), 2), crisis=crisis,
                   crisis_rate=C["crisis"]["rate"], key_relation=org.get("key_relation", 0.0),
                   renegotiate_cost=INF.cost(w, me.id, "objective_renegotiate"),
                   renegotiated=org.get("renegotiated") == w.date.cricket_season, proposals=props, scopes=scopes_for(w, me),
                   motions_open=PR.open_now(w), open_weeks=PR.G(w)["open_weeks"], season_week=w.date.season_week,
                   captains=captains, tours=tours, boards=boards, tour_cost=INF.cost(w, me.id, "propose_tour"), lobby=lobby,
                   reputation=org.get("reputation", 0), pending=pending_list(w))


@bp.route("/api/org/proposal_cost")
def proposal_cost():
    """What a proposed change would cost (the size of the change matters)."""
    w = _w()
    me = _me(w)
    scope, rule = request.args.get("scope", ""), request.args.get("rule", "")
    try:
        value = PR.validate(w, scope, rule, json.loads(request.args.get("value", "null")))
    except (ValueError, TypeError, KeyError) as e:
        return jsonify(error=str(e)), 400
    old = PR.current(w, scope, rule)
    probe = dict(id="probe", scope=scope, rule=rule, value=value, old=old, proposer=me.id)
    V = PR.voters(w, scope)
    lean = {t: PR.utility(w, probe, t) for t in V if t != me.id and w.teams[t].manager == "ai"}
    tot = sum(V.values()) or 1.0
    yes = (V.get(me.id, 0) + sum(V[t] for t, u in lean.items() if u > 0)) / tot
    return jsonify(cost=PR.fee(w, scope, rule, me.id, old, value), cost_full_support=PR.fee(w, scope, rule, me.id, old, value),
                   lean_yes=round(yes, 3), need=PR.G(w)["pass_share"])


# ── extra series arranged from the calendar ──────────────────────────────────
@bp.route("/api/org/series_plan")
def series_plan():
    w = _w()
    me = _me(w)
    if me.kind != "national":
        return jsonify(error="only national boards arrange series"), 400
    try:
        start = abs_day(int(request.args["season"]), int(request.args["week"]))
        weeks = max(1, min(16, int(request.args.get("weeks", 1))))
    except (KeyError, ValueError):
        return jsonify(error="season, week and weeks are needed"), 400
    return jsonify(TR.plan(w, me.id, start, weeks))


@bp.route("/api/org/series_arrange", methods=["POST"])
def series_arrange():
    item = request.get_json(force=True) or {}
    with H["LOCK"]:
        w = _w()
        me = _me(w)
        if me is None or me.kind != "national":
            return jsonify(error="only national boards arrange series"), 400
        d = w.date
        rng = random.Random(f"{w.seed}|arrange|{d.season}|{d.week}|{d.day}|{w.politics.get('seq', 0)}")
        prop, tour, why = TR.arrange(w, me.id, item, rng)
        if prop is None:
            return jsonify(error=why), 400
        H["inbox"](w, [Event("tour_proposal_result", d.season, d.week, data=TR.result_data(prop, tour),
                             actors=[me.id, prop["opponent"]], day=d.day)])
    H["save_soon"](1.0)
    return jsonify(ok=True, status=prop["status"], chance=prop["chance"], tour=tour, influence=round(INF.balance(w, me.id), 1),
                   opponent_name=H["name"](w, prop["opponent"]))


# ── finances ─────────────────────────────────────────────────────────────────
@bp.route("/api/org/finances")
def finances():
    w = _w()
    me = _me(w)
    org = w.orgs[me.id]
    s = str(w.date.cricket_season)
    auto = ECO.auto_budget(w, me.id, apply=False)
    levers = {lv: dict(level=round(org.get(lv, 50), 1) if lv != "marketing" else None, target=round(ECO.lever_target(w, me.id, lv), 1),
                       spend=org["budget"].get(lv, 0), start=round(ECO.lever_ref(w, me.id, lv), -3), auto=auto[lv])
              for lv in ECO.LEVERS}
    extra = {}
    if me.kind == "national":
        extra["domestic_grants"] = dict(spend=org["budget"].get("domestic_grants", 0), auto=auto["domestic_grants"])
    s_led = org["ledger"].get(s, {})
    return jsonify(cash=money(org["cash"]), normal=money(org["normal"]), fans=org["fans"], fans_start=org["fans_start"],
                   autopilot=bool(org.get("autopilot", True)), reserve=money(ECO.reserve(w, me.id)), scale=round(ECO.spend_scale(w, me.id), 2),
                   auto_wages=auto["wages"], earned=money(ECO.earned(w, s_led)),
                   ledger={k: money(v) for k, v in sorted(org["ledger"].get(s, {}).items())},
                   last={k: money(v) for k, v in sorted(org["ledger"].get(str(w.date.cricket_season - 1), {}).items())},
                   budget=org["budget"], levers=levers, extra=extra, wage_bill=money(ECO.wage_bill(w, me.id)),
                   history=org.get("history", []), season=w.date.cricket_season, week=w.date.season_week,
                   effects=w.org_config["economy"]["effects"])


# ── stadium ──────────────────────────────────────────────────────────────────
FAMILIES = ("multiday", "odi", "t20")


def my_grounds(w, me) -> list[str]:
    """Grounds this side can work on: its home ground; a national board's international grounds (busiest first; it can
    work on any ground in its country, opened from the ground's page)."""
    out = [V.home(w, me.id)] if V.home(w, me.id) else []
    if me.kind == "national":
        S = V.seed()
        rest = [v for v in V.grounds(w) if v not in out and V.can_invest(w, me.id, v) and S.get(v, {}).get("intl")]
        out += sorted(rest, key=lambda v: (-sum(S.get(v, {}).get("intl", {}).values()), -sum(S.get(v, {}).get("matches", {}).values()), v))
    return out


@bp.route("/api/org/stadium")
def stadium():
    """A ground: its pitch now, as learned and in its country, per format family; works, size, the project under way,
    recent matches; and what this side can do there."""
    w = _w()
    me = _me(w)
    mine = my_grounds(w, me)
    vid = request.args.get("venue") or (mine[0] if mine else None)
    g = V.grounds(w).get(vid or "")
    if g is None:
        return jsonify(mine=[dict(id=v, name=V.grounds(w)[v]["name"]) for v in mine], ground=None)
    S = V.seed().get(vid, {})
    nm = H["name"]
    C = w.org_config.get("stadium", {})
    pr = g.get("project")
    played = sorted((f for f in w.fixtures.values() if f.get("venue") == vid and f["status"] == "played" and f.get("result")),
                    key=lambda f: -d_abs(f["date"]))[:8]
    rnd = lambda p: {k: round(v, 3) for k, v in p.items()}  # noqa: E731
    owner = V.owner(w, vid)
    return jsonify(
        mine=[dict(id=v, name=V.grounds(w)[v]["name"]) for v in mine],
        ground=dict(id=vid, name=g["name"], city=S.get("city"), country=g["country"], owner=owner, owner_name=owner and nm(w, owner),
                    home_of=[dict(id=t, name=nm(w, t)) for t in g["home_of"]], size=g["size"], works=g["works"],
                    matches=S.get("matches", {}), balls=S.get("balls", {}), intl=S.get("intl", {}), last=S.get("last"),
                    formats={fm: dict(now=rnd(V.profile(w, vid, fm)), natural=rnd(V.natural(vid, fm, g["country"])),
                                      country=rnd(V.country_profile(fm, g["country"]))) for fm in FAMILIES},
                    project=pr and dict(pr, label=C["projects"][pr["kind"]]["label"], payer_name=nm(w, pr["payer"]), mine=pr["payer"] == me.id),
                    recent=[H["fixture_view"](w, f, me.id) for f in played]),
        can_invest=V.can_invest(w, me.id, vid), cash=money(w.orgs[me.id]["cash"]) if me.id in w.orgs else None,
        projects=C.get("projects", {}), max_shift=C.get("max_shift"), max_size=C.get("max_size"),
        pending=[p for p in pending_list(w) if p["kind"] == "stadium"])


# ── contracts ────────────────────────────────────────────────────────────────
def _real_note(w, b):
    """Where a board's starting contracts came from (None: it has no real list)."""
    L = CT.real_list(w, b)
    return L and dict(period=L["period"], pay=L["pay"], grades=L["grades"], note=L["note"], source=L["source"])


def player_brief(w, p, me, regs, st):
    r = next((x for x in regs if x.team == me.id), None)
    open_d = [d for d in w.politics.get("demands", {}).values() if d["player"] == p.id and d["team"] == me.id and d["status"] == "open"]
    org = w.orgs[me.id]
    return dict(id=p.id, name=p.name, age=p.age_in(w.date.season), role=H["role"](p), nat=p.nationality,
                wage=money((r.terms or {}).get("wage")) if r else None, until=r.until if r else None,
                grade=(r.terms or {}).get("grade") if r else None, short=bool((r.terms or {}).get("short")) if r else False,
                value=money(team_value(w, p, me.id)), relation=round(relation(w, p, me.id)),
                drivers=(p.drivers.get(me.id) or {}).get("points", {}), issue=biggest_drag(p.drivers.get(me.id, {})),
                wants=p.intent.get("league") if p.intent.get("wants_noc") else None, quit_risk=bool(p.intent.get("quit_risk")),
                standing=st.get(p.id, 0), demands=[dict(id=d["id"], kind=d["kind"]) for d in open_d],
                captain=[f for f, x in org.get("captain", {}).items() if x == p.id],
                renewal=org.get("renewals", {}).get(p.id), z=round(player_z(p, team_formats(w, me.id)), 2),
                **_rec(w, p, team_formats(w, me.id)))


@bp.route("/api/org/contracts")
def contracts():
    w = _w()
    me = _me(w)
    regs = defaultdict(list)
    for r in w.registrations:
        regs[r.player].append(r)
    if me.kind == "national":
        ids = [p.id for p in CT.candidates(w, me.id)[:70]]
        cur = {r.player for r in w.registrations if r.team == me.id and (r.terms or {}).get("grade")}
        ids = list(dict.fromkeys(ids + sorted(cur)))
    else:
        ids = [r.player for r in w.registrations if r.team == me.id]
    st = standing(w, me.id, ids, w.org_config)
    rows = [player_brief(w, w.players[k], me, regs[k], st) for k in ids if k in w.players]
    advice = {}
    if me.kind == "domestic":
        advice = FA.renewal_advice(w, me.id, [r for r in w.registrations if r.team == me.id])
    out = dict(team=me.id, kind=me.kind, season=w.date.cricket_season, players=rows, advice=advice, pending=pending_list(w),
               wage_bill=money(ECO.wage_bill(w, me.id)), wage_budget=money(w.orgs[me.id]["budget"].get("wages")),
               demands=[d for d in w.politics.get("demands", {}).values() if d["team"] == me.id and d["status"] == "open"],
               formats=list(team_formats(w, me.id)))
    if me.kind == "national":
        org = w.orgs[me.id]
        out.update(retire_talks=[dict(r, contracted=CT.is_contracted(w, r["player"], me.id))
                                 for r in w.politics.get("retirements", {}).values()
                                 if r["board"] == me.id and r["status"] == "open"],
                   grades=[dict(grade=g, n=n, retainer=r) for g, n, r in CT.grade_slots(w, me.id)],
                   expected=CT.expected_grades(w, me.id), declined=org.get("declined", []),
                   noc_overrides=org.get("noc_overrides", {}), real=_real_note(w, me.id),
                   noc=w.ftp_config["boards"][me.id].get("noc", {}), leagues=sorted(w.ftp_config["leagues"]))
    if me.kind == "franchise":
        lg = league_of(w, me.id)
        R = LMK.rules(w, lg)
        season = LMK.next_edition_season(w, lg)
        bk = LMK.team_book(w, lg, season).get(me.id, {})
        due = LMK.retention_due(w, me.id)
        out.update(league=lg, rules=R, book=bk, mega=LMK.is_mega(w, lg, season), edition=season,
                   market=w.market.get("editions", {}).get(f"{lg}-{season}", {}).get("stage", "pending"),
                   retention=due and dict(due, deadline=due["deadline"] and day_text(dict(week_of(due["deadline"] - 1), day=7))))
    return jsonify(out)


# ── retentions (franchise, before its league's market) ─────────────────────
def day_text(d) -> str:
    """{season, week, day} -> "12 Nov 2026" (the game's calendar: week 1 starts on 1 January)."""
    import datetime
    x = datetime.date(d["season"], 1, 1) + datetime.timedelta(days=(d["week"] - 1) * 7 + d.get("day", 1) - 1)
    return f"{x.day} {x.strftime('%b')} {x.year}"


def _rec(w, p, fmts) -> dict:
    """His record in the format he is best at among these: shown beside him in every list."""
    f = H["main_format"](p, fmts)
    return dict(rec=H["career_brief"](w, p.id, f), rec_fmt=f)


def _stat_brief(a: dict) -> dict:
    return {k: a.get(k) for k in ("m", "runs", "avg", "sr", "hs", "bwk", "econ", "bavg", "best", "cvap_pd", "bcvap_ov")}


@bp.route("/api/org/retentions")
def retentions():
    """The franchise's retention screen: rules, deadline, the list (default: everyone outside a mega year) and each
    player's T20 record and ratings."""
    w = _w()
    me = _me(w)
    if me.kind != "franchise":
        return jsonify(error="only franchises retain players"), 400
    lg = league_of(w, me.id)
    R = LMK.rules(w, lg)
    season = LMK.next_edition_season(w, lg)
    eid = f"{lg}-{season}"
    st = w.market.get("editions", {}).get(eid, {})
    rr = LMK.retention_rules(w, lg, season)
    regs = LMK.retainable(w, lg, me.id, season)
    cover = {r.player for r in regs}
    keep = LMK.chosen_retentions(w, lg, me.id, season, regs)
    advice = set(LMK.ai_retain(w, lg, me.id, regs, season))
    slab = LMK.retention_wages(w, lg, season, [r.player for r in regs], regs) if rr["mega"] else {}
    rows = []
    for r in LMK.league_regs(w, lg).get(me.id, []):
        p = w.players.get(r.player)
        if p is None:
            continue
        pr = H["player_row"](w, p, "t20", [r], lg)
        rows.append(dict(id=p.id, name=p.name, age=p.age_in(season), role=H["role"](p), nat=p.nationality, keeper=p.keeper,
                         overseas=LMK.overseas(w, p, lg), capped=LMK.capped(w, p.id), wage=(r.terms or {}).get("wage"),
                         charge=LMK.charge(r), until=r.until, value=money(league_value(w, p, lg)), covered=p.id in cover,
                         slab=slab.get(p.id), advice=p.id in advice, relation=round(relation(w, p, me.id)),
                         bat=pr["bat"], bowl_r=pr["bowl_r"], tier=pr["tier"], ratings=pr["ratings"], conf=pr["conf"], prime=pr["prime"], form=pr["form"],
                         **{k: pr[k] for k in PP_KEYS},
                         t20=_stat_brief(H["agg_stats"](w, p.id, fmt="t20", src="all")),
                         league=_stat_brief(H["agg_stats"](w, p.id, fmt="t20", comp=lg, src="all"))))
    cost, n = LMK.retention_cost(w, lg, me.id, season, keep)
    cal = LMK.calendar(w, lg, season)
    dl = st.get("deadline")
    return jsonify(team=me.id, league=lg, league_name=H["comp_name"](w, lg), edition=season, stage=st.get("stage", "pending"),
                   mega=rr["mega"], open=rr["open"], max=rr["max"], max_capped=rr["max_capped"], max_uncapped=rr["max_uncapped"],
                   costs=R.get("retention_costs", []) if rr["mega"] else [], uncapped_cost=R.get("uncapped_cost") if rr["mega"] else None,
                   rtm=(max(0, R["retentions"] - len(keep)) if R.get("rtm_unused") else R.get("rtm", 0)) if rr["mega"] else 0,
                   purse=LMK.purse(w, lg, season) - LMK.cap_moved(w, lg, season, me.id), squad_max=R["squad_max"], squad_min=R["squad_min"], overseas_squad=R["overseas_squad"],
                   keep=keep, chosen=w.orgs[me.id].get("retain") is not None, cost=cost, count=n,
                   error=LMK.check_retentions(w, lg, me.id, season, keep),
                   submitted=w.orgs[me.id].get("retain_submitted") == eid,
                   deadline=dl and day_text(dict(week_of(dl - 1), day=7)),
                   market=st.get("market_week") and day_text(week_of(st["market_week"])),
                   weeks=dict(window=cal["window"], retention=cal["retention"], market=cal["market"]),
                   players=rows, rate=LMK.inr_rate(w), currency=R.get("currency", "USD"), pending=pending_list(w))


# ── market ───────────────────────────────────────────────────────────────────
@bp.route("/api/org/market")
def market():
    w = _w()
    me = _me(w)
    args = request.args
    q = (args.get("q") or "").lower()
    rows = []
    info = {}
    if me.kind == "domestic":
        b = domestic_board(w, me.id)
        for p in FA.free_agents(w, b):
            if q and not name_matches(w, p, q):
                continue
            rows.append(dict(id=p.id, name=p.name, age=p.age_in(w.date.season), role=H["role"](p), nat=p.nationality,
                             value=money(domestic_value(w, p, b, team_formats(w, me.id))), z=round(player_z(p, team_formats(w, me.id)), 2),
                             relation=relation(w, p, me.id), **_rec(w, p, team_formats(w, me.id))))
        info = dict(kind="free_agency", board=b, window_weeks=w.org_config["market"]["domestic"]["free_agency_weeks"])
        clubs = [dict(id=c, name=w.teams[c].name) for c in FA.clubs_of(w, b) if c != me.id]
        info["clubs"] = clubs
    elif me.kind == "franchise":
        lg = league_of(w, me.id)
        signed = {r.player for r in w.registrations if r.competition == lg}
        nat_of = LMK.nat_boards(w)
        for p in w.players.values():
            if not LMK.eligible(w, p, lg, signed, nat_of):
                continue
            if q and not name_matches(w, p, q):
                continue
            z = player_z(p, ("t20",))
            if z < -1.2 and not q:
                continue
            rows.append(dict(id=p.id, name=p.name, age=p.age_in(w.date.season), role=H["role"](p), nat=p.nationality,
                             value=money(league_value(w, p, lg)), z=round(z, 2), overseas=LMK.overseas(w, p, lg),
                             relation=relation(w, p, me.id), rec=H["career_brief"](w, p.id, "t20"), rec_fmt="t20"))
        season = LMK.next_edition_season(w, lg)
        info = dict(kind="league", league=lg, league_name=H["comp_name"](w, lg), rules=LMK.rules(w, lg), edition=season,
                    stage=w.market.get("editions", {}).get(f"{lg}-{season}", {}).get("stage", "pending"),
                    mega=LMK.is_mega(w, lg, season), book=LMK.team_book(w, lg, season).get(me.id))
    else:
        info = dict(kind="national")
    rows.sort(key=lambda r: (-r["value"], r["id"]))
    offers = [dict(player=pid, name=w.players[pid].name, **o) for pid, os in w.market.get("offers", {}).items()
              for o in os if o["team"] == me.id and pid in w.players]
    history = [h for h in w.market.get("history", []) if me.kind == "franchise" and h["league"] == league_of(w, me.id)]
    return jsonify(info=info, players=rows[:300], offers=offers, pending=pending_list(w), history=history[-6:],
                   room=room_brief(w, LMK.live_room(w)))


def room_brief(w, room):
    if room is None:
        return None
    return dict(id=room["id"], kind=room["kind"], league=room["league"], status=room["status"])


PP_KEYS = ("bat_prime", "bowl_prime", "bat_play", "bowl_play")    # prime and ability + form (app.player_row)


def _card(w, p, lg) -> dict:
    """A player as the auction room shows him: role, ratings (this league's own where he has played it) and T20
    record (all T20, and in this league)."""
    pr = H["player_row"](w, p, "t20", [], lg)
    return dict(id=p.id, name=p.name, role=H["role"](p), keeper=p.keeper, bowl=p.bowl_type, overseas=LMK.overseas(w, p, lg),
                bat=pr["bat"], bowl_r=pr["bowl_r"], tier=pr["tier"], ratings=pr["ratings"], conf=pr["conf"], prime=pr["prime"], form=pr["form"],
                age=p.age_in(w.date.season), nat=p.nationality, style=p.bowl_style,
                **{k: pr[k] for k in PP_KEYS},
                t20=_stat_brief(H["agg_stats"](w, p.id, fmt="t20", src="all")),
                league=_stat_brief(H["agg_stats"](w, p.id, fmt="t20", comp=lg, src="all")))


def _member(w, p, lg) -> dict:
    """A squad member in the room's lists (lighter than a card)."""
    pr = H["player_row"](w, p, "t20", [], lg)
    return dict(id=p.id, name=p.name, role=H["role"](p), keeper=p.keeper, bowl=p.bowl_type, overseas=LMK.overseas(w, p, lg),
                bat=pr["bat"], bowl_r=pr["bowl_r"], tier=pr["tier"], age=p.age_in(w.date.season), nat=p.nationality,
                rec=H["career_brief"](w, p.id, "t20"), **{k: pr[k] for k in PP_KEYS})


def _squad(w, r, tid) -> list:
    """A team's squad in the room: kept contracts, then this auction's buys (price, new)."""
    lg, P = r["league"], w.players
    bought = {x[0]: x[2] for x in r["results"] if x[1] == tid}
    kept = {x.player: LMK.charge(x) for x in LMK.league_regs(w, lg).get(tid, []) if x.until is None or x.until >= r["season"]}
    out = []
    for pid in r["books"][tid].get("ids", []):
        if pid in P:
            out.append(dict(_member(w, P[pid], lg), price=bought.get(pid, kept.get(pid)), new=pid in bought))
    return out


def _xi_slots(w, r, ai, tid, xi: list | None = None) -> list:
    """The XI as 11 places in batting order ({id} or {gap: role}): the manager's own if he has set one, else the scouts'
    best (selection.batting_order; the gaps where their role bats)."""
    if xi is not None:
        return [dict(id=x) if x else dict(gap="open") for x in (list(xi) + [None] * 11)[:11]]
    s = ai.side(tid)
    real = [w.players[x] for x in s.xi if not x.startswith("~")]
    kinds = AI.gap_kinds(s)
    gaps = [kinds[x] for x in s.xi if x in kinds]
    order = [dict(id=p.id) for p in SEL.batting_order(real, "t20")]
    bats = [g for g in gaps if g in ("bat", "keeper")]
    bowls = [g for g in gaps if g not in ("bat", "keeper")]
    tail = next((i for i, x in enumerate(order) if SEL.is_bowler(w.players[x["id"]])
                 and SEL.bowl_rating(w.players[x["id"]], "t20") > SEL.bat_rating(w.players[x["id"]], "t20") + 5), len(order))
    return order[:tail] + [dict(gap=g) for g in bats] + order[tail:] + [dict(gap=g) for g in bowls]


def _fit(w, r, ai, me, pid) -> dict | None:
    """Where the player on the block would go in the manager's best XI, and what he adds."""
    if me not in r["books"]:
        return None
    s = ai.side(me)
    f = ai.f(pid)
    v, xi, at = s._with(f)
    gain = max(0.0, v - s.total)
    if at < 0:
        return dict(gain=round(gain, 2), into=None, cover=gain > 0.005)
    out = s.xi[at] if at < len(s.xi) else None
    if out is None or out.startswith("~"):
        kind = AI.gap_kinds(s).get(out, "open")
        if kind == "keeper" and not f[2] and sum(1 for x in s.xi if x != out and (s.fs[x][2])) > 0:
            kind = "bat"                          # another keeper stand-in keeps; he takes a batting place
        return dict(gain=round(gain, 2), gap=kind)
    return dict(gain=round(gain, 2), into=out, into_name=w.players[out].name)


def room_view(w, r, full: bool = True) -> dict:
    lg, P, nm = r["league"], w.players, H["name"]
    me = r["team"]
    auction = r["kind"] == "auction"
    ai = AI.Room(w, r) if auction else None
    out = dict(id=r["id"], kind=r["kind"], league=lg, league_name=H["comp_name"](w, lg), status=r["status"], team=me,
               rules=LMK.rules(w, lg), rate=LMK.inr_rate(w), currency=LMK.rules(w, lg).get("currency", "USD"),
               mega=r.get("mega", False), phase=r.get("phase", "main"), round=r.get("round", 0), i=r["i"],
               rounds=LMK.extra_rounds(w, lg) if auction else 0, shortlist=r["shortlist"])
    sold = {x[0]: x for x in r["results"]}
    rtm_by = {g[1]: g[3] for g in r["log"] if len(g) == 5 and g[2] == "rtm"}
    if full:
        latest = {}
        for i, l in enumerate(r["lots"]):          # a player back in a later round shows once, at his latest lot
            latest[l[0]] = (i, l)
        out["lots"] = [dict(id=pid, name=P[pid].name, base=l[1], set=l[2] if len(l) > 2 else None, n=i, role=H["role"](P[pid]),
                            nat=P[pid].nationality, overseas=LMK.overseas(w, P[pid], lg), capped=LMK.capped(w, pid),
                            age=P[pid].age_in(w.date.season), bat=round(SEL.bat_rating(P[pid], "t20", True) or 0),
                            bowl_r=round(SEL.bowl_rating(P[pid], "t20", True)),
                            keeper=P[pid].keeper, rec=H["career_brief"](w, pid, "t20"),
                            z=round(player_z(P[pid], ("t20",)), 2), value=money(league_value(w, P[pid], lg)),
                            sold=[sold[pid][1], nm(w, sold[pid][1]), sold[pid][2], pid in rtm_by] if pid in sold else None,
                            up=i >= r["i"], last_team=r["released_by"].get(pid))
                       for pid, (i, l) in sorted(latest.items(), key=lambda x: x[1][0])]
    out["remaining"] = sum(1 for l in r["lots"][r["i"]:] if l[0] not in sold)
    teams = []
    sums = {t: ai.summary(t) for t in sorted(r["books"])} if auction else {}
    rank = {t: i + 1 for i, t in enumerate(sorted(sums, key=lambda t: (-sums[t]["score"], t)))}
    cur = r.get("cur")
    in_lot = {}
    if cur and auction:
        for t, *_ in cur.get("bids", []):
            in_lot[t] = in_lot.get(t, 0) + 1
    start = LMK.purse(w, lg, r["season"])
    for t, b in sorted(r["books"].items()):
        row = dict(team=t, name=nm(w, t), purse=money(b["purse"]), cap=money(start), count=b["count"], overseas=b["overseas"],
                   rtm=b.get("rtm", 0), max_bid=money(LMK.max_bid(w, lg, b)), keep=b.get("keep", 0), pace=b.get("pace", 0),
                   spin=b.get("spin", 0), bought=sum(1 for x in r["results"] if x[1] == t),
                   spent=money(sum(x[2] for x in r["results"] if x[1] == t)), bids=in_lot.get(t, 0))
        if auction:
            row.update(xi=sums[t]["score"], rank=rank[t], lacks=sums[t]["lacks"])
        teams.append(row)
    out["books"] = teams
    if r.get("last"):
        L = r["last"]
        out["last"] = dict(L, name=P[L["player"]].name, team_name=nm(w, L["team"]) if L["team"] else None)
    out["recent"] = [dict(id=x[0], name=P[x[0]].name, team=x[1], team_name=nm(w, x[1]), price=x[2], rtm=x[0] in rtm_by)
                     for x in r["results"][-14:]][::-1]
    if me in r["books"]:
        out["squad"] = _squad(w, r, me)
        if auction:
            out["xi"] = _xi_slots(w, r, ai, me, r.get("xi"))
            out["xi_mine"] = r.get("xi") is not None
            out["xi_best"] = _xi_slots(w, r, ai, me)
    out["cur"] = None
    if cur and auction:
        p = P[cur["player"]]
        book = r["books"][me]
        nxt = LMK.next_bid(w, r)
        lot = r["lots"][r["i"]] if r["i"] < len(r["lots"]) else None
        rt = cur.get("rtm")
        show = lambda xs: [[x[0], x[1], x[2] == "me" or x[2] == "auto"] for x in xs]  # noqa: E731  (no AI bid reveals a push)
        out["cur"] = dict(player=cur["player"], name=p.name, base=cur["base"], price=cur["price"], leader=cur["leader"],
                          bids=show(cur["bids"]), tape=show(cur["tape"]), v=cur.get("v", 0), auto=cur.get("auto"),
                          next=nxt, can_bid=LMK.can_take(w, lg, book, p, nxt), value=money(league_value(w, p, lg)),
                          scout=cur.get("scout"), fit=_fit(w, r, ai, me, p.id),
                          overseas=LMK.overseas(w, p, lg), capped=LMK.capped(w, p.id), lot_no=r["i"] + 1,
                          set=lot[2] if lot and len(lot) > 2 else None, last_team=r["released_by"].get(p.id),
                          last_team_name=nm(w, r["released_by"][p.id]) if p.id in r["released_by"] else None,
                          card=_card(w, p, lg),
                          rtm=rt and dict(rt, holder_name=nm(w, rt["holder"]), winner_name=nm(w, rt["winner"]),
                                          next=LMK.bid_after(w, lg, rt["price"])))
    if r.get("nominate"):
        back = LMK.unsold(r)
        out["nominate"] = dict(round=r["nominate"]["round"], players=[
            dict(_member(w, P[pid], lg), base=base, set=next((l[2] for l in r["lots"] if l[0] == pid and len(l) > 2), None),
                 shortlist=pid in r["shortlist"]) for pid, base in back])
    if r["kind"] == "draft" and r["status"] == "live" and r["i"] < len(r["seq"]):
        out["turn"] = dict(pick=r["i"] + 1, team=r["seq"][r["i"]], band=LMK.band(w, lg, r["i"], len(r["books"])))
    out["mine"] = [dict(id=x[0], name=P[x[0]].name, price=x[2]) for x in r["results"] if x[1] == me]
    return out


def _room_for(w, me):
    r = LMK.live_room(w) or next((x for x in w.market.get("rooms", {}).values() if x["team"] == me.id), None)
    if r is not None and r["kind"] == "auction" and r["status"] == "live" and (
            any("ids" not in b for b in r["books"].values()) or (r.get("cur") and "tape" not in r["cur"])):
        with H["LOCK"]:
            LMK.upgrade_room(w, r)
    return r


@bp.route("/api/org/room")
def room():
    w = _w()
    r = _room_for(w, _me(w))
    return jsonify(room=room_view(w, r) if r is not None else None)


@bp.route("/api/org/room/team/<tid>")
def room_team(tid):
    """Another franchise in the room: its squad, its best XI and its gaps, its money."""
    w = _w()
    r = _room_for(w, _me(w))
    if r is None or tid not in r["books"]:
        return jsonify(error="no such team in the room"), 404
    b = r["books"][tid]
    ai = AI.Room(w, r) if r["kind"] == "auction" else None
    s = ai.summary(tid) if ai else {}
    return jsonify(team=dict(team=tid, name=H["name"](w, tid), purse=money(b["purse"]), count=b["count"], overseas=b["overseas"],
                             rtm=b.get("rtm", 0), max_bid=money(LMK.max_bid(w, r["league"], b)), squad=_squad(w, r, tid),
                             xi=_xi_slots(w, r, ai, tid) if ai else [], lacks=s.get("lacks", []), score=s.get("score"),
                             rules=LMK.rules(w, r["league"]), rate=LMK.inr_rate(w)))


@bp.route("/api/org/room", methods=["POST"])
def room_act():
    body = request.get_json(force=True) or {}
    act = body.get("action")
    with H["LOCK"]:
        w = _w()
        r = LMK.live_room(w)
        if r is None:
            return jsonify(error="no live room"), 400
        eid, i0, round0 = r["id"], r["i"], r.get("round", 0)
        if act in ("bid", "auto", "hammer", "pass", "rtm") and body.get("lot") is not None and body["lot"] != r["i"]:
            return jsonify(room=room_view(w, r))      # a click meant for a lot that has already gone
        v = body.get("v")
        if act == "bid":
            LMK.room_bid(w, eid, seen=body.get("seen"), v=v)
        elif act == "auto":
            LMK.room_bid(w, eid, max_price=float(body.get("max") or 0), seen=body.get("seen"), v=v)
        elif act == "hammer":
            LMK.room_hammer(w, eid, v=v)
        elif act == "pass":
            LMK.room_pass(w, eid, v=v)
        elif act == "skip":
            LMK.room_skip(w, eid, to_shortlist=body.get("to_shortlist", True))
        elif act == "pick":
            LMK.room_pick(w, eid, body.get("player"))
        elif act == "shortlist":
            LMK.room_shortlist(w, eid, body.get("ids") or [])
        elif act == "rtm":
            LMK.room_rtm(w, eid, body.get("answer", "decline"), body.get("amount"))
        elif act == "nominate":
            LMK.room_nominate(w, eid, body.get("ids") or [])
        elif act == "xi":
            LMK.room_xi(w, eid, body.get("xi"))
        else:
            return jsonify(error="unknown action"), 400
        same = r["i"] == i0 and r.get("round", 0) == round0 and act not in ("shortlist", "skip", "nominate", "pick")
        out = room_view(w, r, full=not same or not body.get("lite"))
    H["save_soon"](1.0, full=False)
    return jsonify(room=out)


# ── trades ───────────────────────────────────────────────────────────────────
def trade_brief(w, t) -> dict | None:
    """For the header: whether the manager's side trades, its window, and the open offers to it."""
    if t is None or w is None or not w.orgs:
        return None
    sc = TRD.scope(w, t.id)
    if sc is None:
        return None
    n = sum(1 for o in TRD.offers(w).values() if o["status"] == "open" and o["b"] == t.id)
    return dict(open=TRD.window(w, sc)["open"], offers=n)


def _week_text(x, day=7):
    return day_text(dict(week_of(x), day=day)) if x is not None else None


def _trade_row(w, V, tid, pid, sq) -> dict:
    p = w.players[pid]
    comp = V.sc[1] if V.sc[0] == "league" else None
    pr = H["player_row"](w, p, V.main, [], comp)
    r = V.reg(tid, pid)
    L = TRD.listed(w).get(pid)
    return dict(id=pid, name=p.name, role=H["role"](p), rk=V.role(pid), keeper=p.keeper, bowl=p.bowl_type,
                overseas=V.overseas(pid), age=p.age_in(w.date.season), nat=p.nationality,
                wage=money(LMK.charge(r)) if r else None, until=r.until if r else None,
                bat=pr["bat"], bowl_r=pr["bowl_r"], tier=pr["tier"], **{k: pr[k] for k in PP_KEYS},
                rec=H["career_brief"](w, pid, V.main), rec_fmt=V.main, regular=V.in_xi(sq, pid),
                wants=TRD.wants_out(w, pid, tid), listed=bool(L and L["team"] == tid),
                captain=pid in w.orgs.get(tid, {}).get("captain", {}).values(),
                relation=round(relation(w, p, tid)), loan=pid in w.market.get("loans", {}))


def _squad_rows(w, V, tid) -> list:
    """The squad: the XI in batting order (then the Impact Player), then the rest by rating."""
    sq = V.squad(tid)
    order = {x: i for i, x in enumerate(V.lineup(sq))}
    sub = V.impact_sub(sq)
    rows = [dict(_trade_row(w, V, tid, x, sq), impact=x == sub,
                 bat_no=order[x] + 1 if x in order and x != sub else None) for x in sq]
    return sorted(rows, key=lambda x: (not x["regular"], order.get(x["id"], 99), -(max(x["bat"] or 0, x["bowl_r"] or 0)),
                                       x["name"]))


def _deal_in(me, body) -> dict:
    """The page's deal {partner, give, get, fee (> 0: the manager pays)} as the engine's (a = the manager's side)."""
    d = body.get("deal") or {}
    try:
        fee = float(d.get("fee") or 0)
    except (TypeError, ValueError):
        fee = 0.0
    return dict(a=me.id, b=d.get("partner"), a_gives=list(d.get("give") or []), b_gives=list(d.get("get") or []), fee=fee)


def _deal_out(deal, me) -> dict:
    mine = deal["a"] == me
    return dict(partner=deal["b"] if mine else deal["a"], give=deal["a_gives"] if mine else deal["b_gives"],
                get=deal["b_gives"] if mine else deal["a_gives"], fee=deal["fee"] if mine else -deal["fee"])


def _eval_view(w, e, me) -> dict:
    nm = H["name"]
    sides = e.get("sides", {})
    them = next((s for t, s in sides.items() if t != me), None)
    return dict(ok=e["ok"], problems=e["problems"], deal=_deal_out(e["deal"], me),
                them=them and dict(them, name=nm(w, them["team"])), us=sides.get(me),
                consent=[dict(c, from_name=nm(w, c["frm"]), to_name=nm(w, c["to"])) for c in e.get("consent", [])])


def _offer_view(w, V, o, me) -> dict:
    e = TRD.evaluate(w, o, me, V) if o["status"] == "open" else None
    P = w.players
    return dict(id=o["id"], team=o["a"], name=H["name"](w, o["a"]), status=o["status"], expires=_week_text(o["expires"] - 1),
                give=[dict(id=x, name=P[x].name) for x in o["a_gives"] if x in P],
                get=[dict(id=x, name=P[x].name) for x in o["b_gives"] if x in P], fee=-o["fee"],
                eval=e and _eval_view(w, e, me))


@bp.route("/api/org/trades")
def trades():
    with H["LOCK"]:
        w = _w()
        me = _me(w)
        sc = TRD.scope(w, me.id) if me else None
        if sc is None:
            return jsonify(error="only franchises and domestic clubs trade players"), 400
        V = TRD.valuer(w, sc)
        win = TRD.window(w, sc)
        nm, P = H["name"], w.players
        partners = [t for t in V.teams if t != me.id]
        partner = request.args.get("partner")
        partner = partner if partner in partners else (partners[0] if partners else None)
        teams = []
        for t in partners:
            sq = V.squad(t)
            teams.append(dict(id=t, name=nm(w, t), needs=V.needs(t), count=len(sq), overseas=sum(V.overseas(x) for x in sq),
                              wages=money(sum(LMK.charge(r) for r in V.regs[t])), cash=money(w.orgs.get(t, {}).get("cash")),
                              unhappy=sum(1 for x in sq if TRD.wants_out(w, x, t)), manager=w.teams[t].manager != "ai"))
        block = []
        for t in V.teams:
            sq = V.squad(t)
            for x in sq:
                L = TRD.listed(w).get(x)
                if TRD.wants_out(w, x, t) or (L and L["team"] == t):
                    block.append(dict(_trade_row(w, V, t, x, sq), team=t, team_name=nm(w, t)))
        block.sort(key=lambda r: (r["team"] == me.id, not r["wants"], -(max(r["bat"] or 0, r["bowl_r"] or 0)), r["name"]))
        hist = [dict(h, a_name=nm(w, h["a"]), b_name=nm(w, h["b"]), when=_week_text(h["week"], h.get("day", 1)),
                     a_names=[h["names"].get(x, x) for x in h["a_gives"]], b_names=[h["names"].get(x, x) for x in h["b_gives"]])
                for h in TRD.history(w) if list(h["scope"]) == list(sc)][::-1][:60]
        if sc[0] == "league":
            R = LMK.rules(w, sc[1])
            rules = dict(squad_max=R["squad_max"], overseas=R["overseas_squad"], purse=money(LMK.purse(w, sc[1], V.season)), cap=True,
                         season=V.season)
            league_name, cur = H["comp_name"](w, sc[1]), R.get("currency", "USD")
        else:
            D = w.org_config["market"]["domestic"]
            rules = dict(squad_max=FA.target_size(w, me.id) + D["max_over_target"], squad_min=D["min_squad"],
                         overseas=V.S[V.main]["cap"], cap=False)
            league_name, cur = f"{nm(w, sc[1])} domestic cricket", "USD"
        now = abs_week(w.date.season, w.date.week)
        my_sq = V.squad(me.id)
        out = dict(team=me.id, team_name=me.name, scope=list(sc), league_name=league_name, rate=LMK.inr_rate(w), currency=cur,
                   window=dict(open=win["open"], why=win["why"], closes=_week_text(win["closes"]), opens=_week_text(win["opens"], 1)),
                   rules=dict(rules, max_players=V.C["max_players"]), teams=teams, partner=partner,
                   mine=_squad_rows(w, V, me.id), my_needs=V.needs(me.id),
                   my_wages=money(sum(LMK.charge(r) for r in V.regs[me.id])
                                  + (LMK.cap_moved(w, sc[1], V.season, me.id) if sc[0] == "league" else 0)), my_cash=money(w.orgs[me.id]["cash"]),
                   my_overseas=sum(V.overseas(x) for x in my_sq),
                   theirs=_squad_rows(w, V, partner) if partner else [],
                   offers=[_offer_view(w, V, o, me.id) for o in sorted(TRD.offers(w).values(), key=lambda o: -o["created"])
                           if o["b"] == me.id and (o["status"] == "open" or now - o["created"] <= 8)],
                   block=block, history=hist)
    return jsonify(out)


@bp.route("/api/org/trade", methods=["POST"])
def trade_act():
    body = request.get_json(force=True) or {}
    act = body.get("action")
    with H["LOCK"]:
        w = _w()
        me = _me(w)
        sc = TRD.scope(w, me.id) if me else None
        if sc is None:
            return jsonify(error="only franchises and domestic clubs trade players"), 400
        d = w.date

        def ev(kind, data, actors):
            return Event(kind, d.season, d.week, data=data, actors=actors, day=d.day)
        if act in ("eval", "propose", "counter"):
            deal = _deal_in(me, body)
            if deal["b"] not in TRD.teams_of(w, sc) or deal["b"] == me.id:
                return jsonify(error="choose a side to trade with"), 400
            if act == "counter":
                deal, note = TRD.counter(w, deal, me.id)
                return jsonify(note=note, eval=_eval_view(w, TRD.evaluate(w, deal, me.id), me.id))
            if act == "eval":
                return jsonify(eval=_eval_view(w, TRD.evaluate(w, deal, me.id), me.id))
            done, e, events = TRD.propose(w, deal, d, ev, by="manager")
            if done:
                H["inbox"](w, events)
            out = dict(done=done, eval=_eval_view(w, e, me.id))
        elif act == "reply":
            ok, msg, events = TRD.reply(w, body.get("id"), body.get("answer"), d, ev, me.id)
            if events:
                H["inbox"](w, events)
            out = dict(done=bool(events), ok=ok, message=msg)
        elif act == "interest":
            pid, V = body.get("player"), TRD.valuer(w, sc)
            if pid not in V.squad(me.id):
                return jsonify(error="not your player"), 400
            rows = []
            for r in TRD.interest(w, V, me.id, pid):
                dl = _deal_out(r["deal"], me.id) if r["deal"] else None
                rows.append(dict(team=r["team"], name=H["name"](w, r["team"]), pts=r["pts"], fit=r["fit"], deal=dl, mine=r["mine"],
                                 back=[dict(id=x, name=w.players[x].name) for x in (dl["get"] if dl else [])]))
            return jsonify(player=pid, rows=rows)
        elif act == "list":
            pid = body.get("player")
            if pid not in TRD.valuer(w, sc).squad(me.id):
                return jsonify(error="not your player"), 400
            L = TRD.listed(w).get(pid)
            if body.get("on"):
                if not L:
                    TRD.list_player(w, pid, me.id)
            elif L and L["why"] == "club":
                TRD.unlist(w, pid)
            out = dict(ok=True)
        else:
            return jsonify(error=f"unknown action {act}"), 400
    H["save_soon"](1.0)
    return jsonify(out)


# ── domestic structure ───────────────────────────────────────────────────────
DOM_RULE_LABEL = {"start.fc": "First-class: first week", "end.fc": "First-class: last week", "start.la": "List A: first week",
                  "end.la": "List A: last week", "start.t20": "T20: first week", "end.t20": "T20: last week", "clubs": "Number of clubs"}


def setup_view(w, b, me) -> dict:
    """What a board building its own domestic game can start, the project under way, and its case for Test status."""
    from engine.org import development as DEV
    G = DEV.D(w)
    pr = DEV.projects(w).get(b)
    opts = []
    for k in DEV.can_found(w, b):
        c = DEV.found_cost(w, b, k, G["new_game"]["default_clubs"])
        opts.append(dict(format=k, label=G["found"][k]["label"], first=c["first"], weeks=c["weeks"], influence=c["influence"],
                         base=G["found"][k]["base_cost"], per_club=G["found"][k]["cost_per_club"] if c["first"] else 0))
    cand = DEV.candidacy(w, b) if DEV.is_associate(w, b) else None
    return dict(founder=DEV.founder(w, b), options=opts, clubs=G["new_game"]["clubs"], default_clubs=G["new_game"]["default_clubs"],
                project=pr and dict(pr, label=G["found"][pr["format"]]["label"]), can_act=me.id == b,
                candidacy=cand, eligible=DEV.eligible(w, b) if cand else None, cash=money(w.orgs[b]["cash"]),
                influence=round(INF.balance(w, b), 1))


def prospect_rows(w, tid) -> list:
    from engine.lifecycle.scouting import to_player
    rows = []
    picks = set(w.orgs.get(tid, {}).get("prospect_picks") or [])
    for d in w.meta.get("prospects", {}).get(tid, []):
        p = to_player(d)
        rows.append(dict(id=p.id, name=p.name, age=p.age_in(w.date.cricket_season + 1), role=H["role"](p), bowl_type=p.bowl_type,
                         bat=max((p.skills.get(f, {}).get("ability", [0, 0])[1] for f in ("t20", "odi", "test")), default=0),
                         bowl=max((p.skills.get(f, {}).get("attack", [0, 0])[1] for f in ("t20", "odi", "test")), default=0),
                         value=money(team_value(w, p, tid)), picked=p.id in picks))
    return sorted(rows, key=lambda r: -max(r["bat"], r["bowl"]))


@bp.route("/api/org/domestic")
def domestic():
    w = _w()
    me = _me(w)
    b = me.id if me.kind == "national" else domestic_board(w, me.id) if me.kind == "domestic" else None
    if b is None:
        return jsonify(board=None)
    setup = setup_view(w, b, me)
    if b not in w.lifecycle_config.get("domestic", {}):
        return jsonify(board=b, board_name=w.teams[b].name, mine=me.id == b, none=True, setup=setup)
    from engine.org import domestic as DOM
    from engine.fixtures import window_weeks
    d = w.lifecycle_config["domestic"][b]
    clubs = []
    regs = FA.club_regs(w)
    fill = {}
    for r in w.registrations:
        if r.kind == "domestic" and r.player in w.players and w.players[r.player].placeholder:
            fill[r.team] = fill.get(r.team, 0) + 1
    for c in FA.clubs_of(w, b):
        o = w.orgs.get(c, {})
        clubs.append(dict(id=c, name=w.teams[c].name, players=len(regs.get(c, [])), cash=money(o.get("cash")), placeholders=fill.get(c, 0),
                          facilities=round(o.get("facilities", 50)), academy=round(o.get("academy", 50)), fans=o.get("fans")))
    windows = {}
    for k in ("fc", "la", "t20"):
        wd = DOM.window(w, b, k)
        ws = window_weeks(wd, w.date.season)
        windows[k] = dict(start=wd[0], end=wd[1], first=day_text(dict(season=ws[0][0], week=ws[0][1], day=1)),
                          last=day_text(dict(season=ws[-1][0], week=ws[-1][1], day=7)), weeks=len(ws))
    B = w.ftp_config["boards"].get(b, {})
    typical = {}                                      # the size a competition switched back on starts at: the boards' median
    for k in ("fc", "la", "t20"):
        ns = sorted(x["matches"].get(k, 0) for x in w.lifecycle_config["domestic"].values() if x.get("matches", {}).get(k, 0) > 0)
        typical[k] = ns[len(ns) // 2] if ns else None
    scouting = None
    if me.kind == "domestic":
        from engine.lifecycle.scouting import settings as SCS
        wk = SCS(w.lifecycle_config)["week"]
        scouting = dict(rows=prospect_rows(w, me.id), week=wk, now=w.date.season_week,
                        chosen=w.orgs[me.id].get("prospect_picks") is not None,
                        room=FA.target_size(w, me.id) + w.lifecycle_config["intake"]["extra_per_club"] - len(regs.get(me.id, [])),
                        max_room=FA.target_size(w, me.id) + w.org_config["market"]["domestic"]["max_over_target"] - len(regs.get(me.id, [])))
    return jsonify(board=b, board_name=w.teams[b].name, mine=me.id == b, matches=d["matches"], finals=d.get("finals", {}),
                   squad_size=d["squad_size"], level=d["level"], level_start=w.orgs[b].get("domestic_level") or d["level"],
                   pathway=d.get("pathway_min_domestic", 0), noc=B.get("noc", {}), plays_during_home_league=B.get("plays_during_home_league"),
                   overseas_slots=PR.current(w, f"domestic:{b}", "overseas_slots"), clubs=clubs, windows=windows,
                   clubs_target=d.get("clubs_target"), founded=d.get("founded", {}), placeholders=sum(c["placeholders"] for c in clubs),
                   disabled=w.meta.get("domestic_disabled", {}).get(b, {}), leagues=sorted(w.ftp_config["leagues"]),
                   grants=money(w.orgs[b]["budget"].get("domestic_grants", 0)), setup=setup, scouting=scouting, typical=typical,
                   league_names={lg: H["comp_name"](w, lg) for lg in w.ftp_config["leagues"]})


# ── a player and the manager's side ──────────────────────────────────────────
@bp.route("/api/org/player/<pid>")
def player(pid):
    w = _w()
    me = _me(w)
    p = w.players.get(pid)
    if p is None or me is None or not w.orgs:
        return jsonify(player=None)
    regs = [r for r in w.registrations if r.player == pid]
    tied = any(r.team == me.id for r in regs) or (me.kind == "national" and p.nationality == me.name)
    contracts_ = [dict(team=r.team, team_name=H["name"](w, r.team), kind=r.kind, wage=money((r.terms or {}).get("wage")),
                       until=r.until, grade=(r.terms or {}).get("grade")) for r in regs if r.terms]
    over = lambda pid_: w.players[pid_].name if pid_ in w.players else pid_  # noqa: E731
    teams = []
    for t, drv in sorted(p.drivers.items(), key=lambda x: (x[0] != me.id, x[0])):
        inp = dict(drv.get("inputs", {}))
        if inp.get("last_snub"):
            inp["last_snub"] = dict(inp["last_snub"], over_name=over(inp["last_snub"]["over"]))
        teams.append(dict(team=t, name=H["name"](w, t), kind=w.teams[t].kind, relation=round(relation(w, p, t), 1),
                          target=drv.get("target"), points=drv.get("points", {}), inputs=inp, memory_total=drv.get("memory", 0),
                          memory=[dict(reason=r, points=v, week=wk) for r, v, wk in memory_items(w, p, t)],
                          issue=biggest_drag(drv)))
    out = dict(player=pid, mine=tied, contracts=contracts_, teams=teams, intent=p.intent,
               left=[dict(team=t, name=H["name"](w, t), value=round(v, 1)) for t, v in sorted(p.relations.items(), key=lambda x: -x[1])
                     if t not in p.drivers][:6],
               board_relation=round(p.board_relation, 1))
    if tied:
        org = w.orgs[me.id]
        st = PA.status_of(w, me.id, pid)
        acts = []
        if me.kind != "national":
            r = next((x for x in regs if x.team == me.id), None)
            if r is not None:
                acts.append(dict(action="release", label="Release him now", cost=INF.cost(w, me.id, "release", p, st),
                                 note=f"pays out {money(CT.remaining(r, w.date.season, w.date.week)):,}"))
        for a in acts:
            if not a.get("disabled") and not INF.can_afford(w, me.id, a["cost"]):
                a["disabled"] = f"needs {a['cost']:.0f} influence"
        out.update(relation=relation(w, p, me.id), standing=st, relevance=round(INF.relevance(w, p, me.id, st), 2),
                   form=round(INF.form(w, p), 2), actions=acts, influence=INF.balance(w, me.id),
                   cushion=INF.cost(w, me.id, "cushion"), value=money(team_value(w, p, me.id)))
    elif me.kind in ("domestic", "franchise"):
        out.update(value=money(team_value(w, p, me.id)), relation=relation(w, p, me.id))
        sc = TRD.scope(w, me.id)
        comp = sc and (sc[1] if sc[0] == "league" else f"dom-{sc[1]}")
        other = next((r.team for r in regs if sc and r.competition == comp and r.team != me.id), None)
        if other:
            out["trade"] = dict(team=other, name=H["name"](w, other))
    return jsonify(out)


# ── inbox text for the organisation events ───────────────────────────────────
VERDICT = {"pleased": "The board is pleased with the season.", "content": "The board is content with the season.",
           "disappointed": "The board is disappointed with the season.",
           "on_notice": "The board puts you on notice: confidence is at its warning level.",
           "ultimatum": "The board's verdict: you are on an ultimatum.",
           "change_of_direction": "The board's verdict: confidence has collapsed and it forces a change of direction."}


def describe(w, e) -> str | None:
    d, k = e.data, e.kind
    nm = H["name"]
    M = lambda x: f"${x / 1e6:,.2f}M" if abs(x) >= 1e6 else f"${x:,.0f}"  # noqa: E731
    if k.endswith("_rejected"):
        return f"Not done ({k[:-9].replace('_', ' ')}): {d.get('reason', '')}."
    if k == "contracts_settled":
        return f"Contracts: {d['renewed']} renewed, {d['left']} leave" + (f" ({', '.join(d['names'])})" if d.get("names") else "") + "."
    if k == "offer_made":
        return f"Offer to {d['name']}: {M(d['wage'])} a season. He will answer within a week."
    if k == "offer_accepted":
        return f"{d['name']} accepts {M(d['wage'])} a season" + (" (extension)." if d.get("extension") else ".")
    if k == "offer_rejected":
        return f"{d['name']} turns down {M(d['wage'])}" + (f": he chose {d['chose']}." if d.get("chose") else ".")
    if k == "player_released":
        if d.get("reason"):
            return f"{d['name']} released: {d['reason']}."
        return f"{d['name']} released (payout {M(d.get('payout', 0))}" + (f", {d['influence']:.0f} influence" if d.get("influence") else "") + ")."
    if k == "renewal_choice":
        return f"{d['name']}: {'renew' if d['choice'] == 'renew' else 'let go'} when his contract ends."
    if k == "central_contracts":
        msg = f"Central contracts for the season: {d['awarded']} players contracted." if "awarded" in d else             f"Central contracts: {d.get('changes', 0)} changed."
        if d.get("declined"):
            msg += f" Declined: {', '.join(d['declined'])}."
        if d.get("unhappy"):
            msg += f" Unhappy with their grade: {', '.join(d['unhappy'])}."
        return msg
    if k == "central_contract_declined":
        return f"{d['name']} declined a central contract and will play freelance."
    if k == "retention_window":
        when = f" Submit by {day_text(d['deadline'])}; the auction is in the week of {day_text(d['market'])}." if d.get("deadline") else ""
        rule = (f"mega auction year: keep up to {d['retentions']}" if d.get("mega") else
                "keep anyone you like, release the rest" if d.get("open") else f"up to {d['retentions']} retentions")
        return f"{H['comp_name'](w, d['league'])}: the retention window is open ({rule}).{when} Go to Retentions."
    if k == "retentions_done":
        return f"Retentions in: {len(d['kept'])} kept, {d['released']} released into the auction pool."
    if k == "retain_set":
        return "Retentions submitted." if d.get("submitted") else f"Retention list saved ({d['n']} players)."
    if k in ("auction_open", "draft_open"):
        return f"The {H['comp_name'](w, d['league'])} {'auction' if k == 'auction_open' else 'draft'} is open: {d['lots']} players. Go to Market."
    if k == "market_closed":
        return f"{H['comp_name'](w, d['league'])} {d['kind']} closed: you signed {', '.join(d['mine']) or 'nobody'} ({M(d.get('spent', 0))})."
    if k == "loan_agreed":
        return f"{d['name']} joins {nm(w, d['to'])} on loan from {nm(w, d['home'])} for {d['weeks']} weeks."
    if k == "loan_ended":
        return f"{d['name']}'s loan at {nm(w, d['to'])} ends."
    if k == "player_demand":
        what = dict(pay_rise=f"a pay rise to {M(d.get('wage') or 0)} a season", regular_place="a regular place",
                    captaincy="the captaincy", investment="investment in facilities").get(d["kind"], d["kind"])
        why = f" (his {d['driver']} is what is souring things)" if d.get("driver") else ""
        if d.get("extension"):
            return (f"Before {d['name']} signs the extension he wants {what}{why}. Answer in Contracts within 4 weeks; "
                    "refused or unanswered, he stays on his current contract.")
        return (f"{d['name']}'s contract ends this season. To sign again he wants {what}{why}. Answer in Contracts "
                "before the season ends; refused or unanswered, he leaves.")
    if k == "trade_done":
        fee = d.get("fee") or 0
        side = lambda xs: ", ".join(xs) or "nothing"  # noqa: E731
        return (f"Trade: {d['a_name']} get {side(d['b_gives'])} from {d['b_name']} for {side(d['a_gives'])}"
                + (f" and a fee of {M(abs(fee))} ({d['a_name'] if fee > 0 else d['b_name']} pay)" if fee else "") + ".")
    if k == "trade_offer":
        want, give, fee = ", ".join(d["want"]) or "nothing", ", ".join(d["give"]), d.get("fee") or 0
        return (f"{d['name']} offer a trade: they want {want}" + (f" for {give}" if give else "")
                + (f", {'paying' if fee > 0 else 'asking'} a fee of {M(abs(fee))}" if fee else "") + ". Answer in Trades.")
    if k == "demand_resolved":
        return f"{d['name']}'s demand ({d['kind'].replace('_', ' ')}): {d['answer']}" + (f" ({d['note']})" if d.get("note") else "") + "."
    if k == "captain_set":
        return f"{d['name']} is the new {d['format'].upper()} captain."
    if k == "noc_policy_set":
        return "NOC policy updated."
    if k == "noc_override_set":
        return f"NOC ruling for {d.get('name', d['player'])} ({d['league']}): {d['decision'] or 'cleared'}."
    if k == "budget_set":
        return "Budget updated."
    if k in ("stadium_started", "stadium_cancelled", "stadium_done"):
        P = w.org_config.get("stadium", {}).get("projects", {})
        label = P.get(d.get("project") or "", {}).get("label", "Work")
        return {"stadium_started": f"{label} at {d['name']}: work has started.",
                "stadium_cancelled": f"Work at {d['name']} stopped. What has been done so far stays.",
                "stadium_done": f"{label} at {d['name']} is finished."}[k]
    if k == "debt_warning":
        return f"The accounts show debt of {M(d['debt'])}. The board is watching."
    if k == "debt_crisis":
        return f"Debt crisis: {M(d['debt'])}. Confidence and influence are falling."
    if k == "objectives_set":
        return "The board's priorities this season: " + "; ".join(d["labels"]) + "."
    if k == "objective_result":
        head = VERDICT.get(d.get("verdict"), "The board's verdict on the season.")
        if d.get("until") is not None:
            u = week_of(d["until"])
            head += f" Get influence back to 0 by week {u['week']} of {u['season']} or lose your job."
        now = d.get("now") or {}
        return (f"{head} Satisfaction {d['satisfaction']:+.2f} (influence {d['influence']:+.1f}, confidence {d['confidence']:+.0f})"
                + (f"; now ◆{now['influence']:.0f}, ♥{now['confidence']:.0f}." if now else "."))
    if k == "objective_changed":
        return f"The board eases off this season: {d['label']}."
    if k == "influence_earned":
        return f"Influence +{d['influence']:.1f}: {d['reason']}."
    if k == "confidence_warning":
        return (f"Warning: the board's confidence is low ({d['confidence']:.0f}). Influence earns less and the board's "
                "displeasure costs a little every week until it recovers.")
    if k == "change_of_direction":
        return ("The board forces a change of direction: budgets cut, influence halved and charged, the priorities start afresh"
                + (f" (influence now {d['influence']:.0f})." if "influence" in d else "."))
    if k == "board_ultimatum":
        u = week_of(d["until"])
        return (f"Ultimatum: influence is {d['influence']:.1f}, below zero. Get it back to 0 or more by week {u['week']} of "
                f"{u['season']} ({d['weeks']} weeks) or the board will sack you.")
    if k == "ultimatum_final":
        u = week_of(d["until"])
        return (f"Final warning: {d['weeks']} weeks left to get influence (now {d['influence']:.1f}) back to 0 "
                f"(deadline week {u['week']} of {u['season']}).")
    if k == "ultimatum_lifted":
        return f"The ultimatum is lifted: influence is back to {d['influence']:.1f}."
    if k == "manager_sacked":
        return (f"Sacked: {nm(w, d['team'])} have dismissed you with influence at {d['influence']:.1f}. "
                f"You take over {nm(w, d['new'])}.")
    if k == "proposal_open":
        return f"Motion by {nm(w, d['proposer'])}: {d.get('text') or d['rule'] + ' -> ' + str(d['value'])}. Decided at the start of next season; vote and lobby in Board."
    if k == "proposal_result":
        return f"Motion {d['status']}: {d.get('text') or d['rule'] + ' -> ' + str(d['value'])} ({d['support']:.0%} of the vote)."
    if k == "vote_lobbied":
        return f"You lobbied {nm(w, d['target'])} to vote {d['side']} (◆{d['cost']:.0f})."
    if k == "vote_cast":
        return f"Vote cast: {d['vote']}."
    if k == "tour_proposed":
        return f"Series proposed: {nm(w, d['host'])} host {nm(w, d['opponent'] if d['host'] != d['opponent'] else '')}." \
            if False else f"Extra series proposed ({nm(w, d['host'])} hosting, with {nm(w, d['opponent'])})."
    if k == "tour_proposal_result":
        return f"Extra series {nm(w, d['away'])} at {nm(w, d['host'])}: {d['status']}" + (f" ({d['tour']})" if d.get("tour") else "") + "."
    if k == "domestic_level":
        return f"The domestic level moves from {d['old']:.3f} to {d['new']:.3f}."
    if k == "prospects_scouted":
        return f"Your scouts have found {d['n']} young players for next season. Choose whom to sign in Domestic > Scouting before the season ends."
    if k == "prospects_signed":
        return (f"No prospects chosen, so the club signed its scouts' picks: {', '.join(d['names'])}." if d.get("auto")
                else f"Signed: {', '.join(d['names'])}.")
    if k == "domestic_setup_started":
        from engine.org.development import NAMES
        return (f"Work on a {NAMES.get(d['format'], d['format'])} competition has started: {d['weeks']} weeks, "
                f"{M(d['money'])} paid weekly." if "weeks" in d else f"{nm(w, d['team'])} start building a {NAMES.get(d['format'], d['format'])} competition.")
    if k == "domestic_founded":
        from engine.org.development import NAMES
        return f"The {NAMES.get(d['format'], d['format'])} competition is founded ({d['clubs']} clubs). It starts with the new year."
    return None
