"""
How cricket's rules are decided (settings: data/org/governance.json, world.org_config["governance"]).

Bodies (a motion's scope) and who votes:
  icc               every national board, weighted by icc_votes (the Big Three most, then the other Test nations, the
                    newer full members, each associate a little)
  domestic:<board>  the board (board_share of the vote) and its clubs (the rest, equally): e.g. England and the
                    counties decide the County Championship, the One-Day Cup and the Blast
  league:<lg>       its host board (board_share) and its franchises (the rest): e.g. England and the eight Hundred
                    sides decide the Hundred (a league with no host board in the game: the franchises alone)
Motions (rule -> value):
  icc        events.<ev>.format (event_formats: e.g. the World Cup's Super Six, one league or quarter-finals),
             events.<ev>.teams, events.<ev>.active, events.<ev>.every; match.format (T20 internationals as T20 or
             100 balls), match.impact_player; membership.<board> -> "full" (Test status for an associate that runs a
             first-class competition; stances mostly on its results, engine/org/development.py)
  domestic   the board's domestic rules (data/org/domestic_rules.json: matches, finals, squad size, each
             competition's dates, the number of clubs ...), noc.<league>; match.format and match.impact_player for its
             T20 competition
  league     its market rules (market.proposable); match.format, match.impact_player
The season: a member raises a motion in the first open_weeks of the cricket season, paying its fee
(influence.proposal_cost with full support). It is decided at the start of the next season: it passes with more
than pass_share of the weight that voted and then applies (an ICC event's new format or size from its next edition
with no fixtures yet that has the weeks for it, and every edition the FTP places after).
Voting: every AI member takes a stance from its interests (utility, > 0 = yes); |stance| is how certain it is.
A manager's side votes itself (no vote = abstains); the proposer votes yes. Lobbying (lobby): any member of the body
spends influence to turn another AI member's vote, at a price that grows with that member's certainty and its share
of the vote (lobby_cost); it then holds the new side only just, so it can be turned back cheaply. An AI proposer
lobbies the cheapest opponents with part of its spare influence.
AI motions (each in season week 8): AI boards sometimes raise the ICC motion they want (ai_motions) and their own
domestic change (ai_domestic_motion: a club more when the board is flush and its unsigned players could fill one, a
club fewer when it is in debt, a competition's dates moved off the national side's commitments, a match more or
fewer); in each franchise league, now and then, the AI franchise that wants a market or match rule changed most raises
it (ai_league_motions). Cricket leans to growth (expansion): members like a bigger salary cap and one more club a
little more than their interests alone say.
"""
from __future__ import annotations

import math
import random

from .. import match_rules as MR
from . import development as DEV
from . import influence as INF

DOMESTIC_KEYS = ("matches.fc", "matches.la", "matches.t20", "finals.la", "finals.t20", "squad_size", "max_foreign_leagues",
                 "plays_during_home_league", "pathway_min_domestic", "overseas_slots", "start.<fc|la|t20>", "end.<fc|la|t20>",
                 "clubs")
MATCH_RULES = {"match.format": ["t20", "hundred"], "match.impact_player": [True, False]}


def G(world) -> dict:
    return world.org_config["governance"]


# ── bodies ───────────────────────────────────────────────────────────────────
def scope_teams(world, scope: str) -> tuple[str | None, list[str]]:
    """(owner, members other than the owner) of a body. The ICC has no owner."""
    if scope == "icc":
        return None, sorted(t for t, x in world.teams.items() if x.kind == "national")
    kind, key = scope.split(":", 1)
    if kind == "league":
        owner = world.ftp_config["leagues"].get(key, {}).get("home_board")
        return (owner if owner in world.teams else None), sorted(world.competitions[key].teams) if key in world.competitions else []
    if kind == "domestic":
        from ..market.free_agency import clubs_of
        return key, sorted(clubs_of(world, key))
    return None, []


def voters(world, scope: str) -> dict[str, float]:
    """Every member of the body and its vote weight."""
    owner, teams = scope_teams(world, scope)
    if scope == "icc":
        V = G(world)["icc_votes"]
        B = world.ftp_config["boards"]
        return {t: V.get(t, V["associate"] if B.get(t, {}).get("associate") else 2.0) for t in teams}
    if owner is None:
        return {t: 1.0 for t in teams}
    share = G(world)["board_share"]
    out = {t: (1 - share) / max(1, len(teams)) for t in teams}
    out[owner] = share
    return out


def weight(world, scope: str, tid: str) -> float:
    return voters(world, scope).get(tid, 0.0)


def body_name(world, scope: str) -> str:
    if scope == "icc":
        return "the ICC"
    kind, key = scope.split(":", 1)
    if kind == "league":
        return world.competitions[key].name if key in world.competitions else key
    return f"{world.teams[key].name} domestic cricket" if key in world.teams else key


def match_comp(scope: str) -> str:
    """The competition a body's match rules apply to."""
    if scope == "icc":
        return "intl-t20"
    kind, key = scope.split(":", 1)
    return key if kind == "league" else f"dom-{key}-t20"


# ── rules ────────────────────────────────────────────────────────────────────
def rule_name(rule: str) -> str:
    """The cost key of a rule ('matches.fc' -> 'matches', 'noc.ipl' -> 'noc', 'events.x.teams' -> 'teams',
    'match.impact_player' -> 'match')."""
    if rule.startswith("events."):
        return rule.rsplit(".", 1)[1]
    return rule.split(".", 1)[0]


def event_formats(world, ev: str) -> dict:
    return G(world)["event_formats"].get(ev, {})


def format_id(world, ev: str) -> str | None:
    """The event's current format: the option it was set to, else the option with its stages."""
    cfg = world.ftp_config["events"][ev]
    if cfg.get("format_id"):
        return cfg["format_id"]
    kind = cfg.get("stages", {}).get("kind")
    return next((k for k, o in event_formats(world, ev).items() if o["stages"]["kind"] == kind), None)


def team_range(world, ev: str, fid: str | None = None) -> tuple[int, int]:
    o = event_formats(world, ev).get(fid or format_id(world, ev) or "")
    if o:
        return tuple(o["teams"])
    n = world.ftp_config["events"][ev].get("teams") or 8
    return n, n


def rules_of(world, scope: str) -> list[str]:
    """Every rule a body can change."""
    if scope == "icc":
        out = []
        for ev in world.ftp_config["events"]:
            out += [f"events.{ev}.active", f"events.{ev}.every"]
            if event_formats(world, ev):
                out += [f"events.{ev}.format", f"events.{ev}.teams"]
        out += [f"membership.{b}" for b in sorted(world.ftp_config["boards"]) if b in world.teams and DEV.eligible(world, b) is None]
        return out + list(MATCH_RULES)
    kind, key = scope.split(":", 1)
    if kind == "league":
        return list(world.org_config["market"]["proposable"]) + list(MATCH_RULES)
    rules = [r for r in world.org_config["domestic_rules"]["rules"] if r != "noc"]
    return rules + [f"noc.{lg}" for lg in world.ftp_config["leagues"]] + list(MATCH_RULES)


def validate(world, scope: str, rule: str, value):
    """-> the cleaned value, or raises ValueError with the reason."""
    if rule in MATCH_RULES:
        if scope.startswith("domestic:") and world.lifecycle_config.get("domestic", {}).get(scope[9:], {}).get("matches", {}).get("t20", 0) <= 0:
            raise ValueError("the board has no domestic T20 competition")
        if value not in MATCH_RULES[rule]:
            raise ValueError(f"{rule}: one of {MATCH_RULES[rule]}")
        return value
    if scope == "icc" and rule.startswith("membership."):
        b = rule.split(".", 1)[1]
        if b not in world.teams:
            raise ValueError(f"unknown board {b}")
        why = DEV.eligible(world, b)
        if why:
            raise ValueError(why)
        if value != "full":
            raise ValueError("membership: full")
        return value
    if scope == "icc":
        parts = rule.split(".")
        if len(parts) != 3 or parts[0] != "events" or parts[1] not in world.ftp_config["events"] \
                or parts[2] not in ("active", "every", "format", "teams"):
            raise ValueError("ICC rules: events.<event>.active | every | format | teams, membership.<board>, match.format, "
                             "match.impact_player")
        ev, k = parts[1], parts[2]
        if k == "active":
            return bool(value)
        if k == "format":
            if value not in event_formats(world, ev):
                raise ValueError(f"format: one of {list(event_formats(world, ev))}")
            return value
        v = int(value)
        if k == "teams":
            lo, hi = team_range(world, ev)
            if not lo <= v <= hi:
                raise ValueError(f"teams: {lo}-{hi} in this format")
            return v
        if not 1 <= v <= 8:
            raise ValueError("every: 1-8 years")
        return v
    kind, key = scope.split(":", 1)
    if kind == "league":
        if key not in world.org_config["market"]["leagues"]:
            raise ValueError(f"unknown league {key}")
        allowed = world.org_config["market"]["proposable"]
        if rule not in allowed:
            raise ValueError(f"league rules: {', '.join(list(allowed) + list(MATCH_RULES))}")
        spec = allowed[rule]
        if isinstance(spec, list):
            if value not in spec:
                raise ValueError(f"{rule}: one of {spec}")
            return value
        v = float(value) if spec == "number" else int(value)
        if v < 0:
            raise ValueError(f"{rule} cannot be negative")
        return v
    if kind == "domestic":
        R = world.org_config["domestic_rules"]["rules"]
        spec = R.get(rule) or (R["noc"] if rule.startswith("noc.") and rule[4:] in world.ftp_config["leagues"] else None)
        if spec is None:
            raise ValueError(f"domestic rules: {', '.join(DOMESTIC_KEYS)}, noc.<league>, {', '.join(MATCH_RULES)}")
        if "values" in spec:
            if value not in spec["values"]:
                raise ValueError(f"{rule}: one of {spec['values']}")
            return value
        v = int(value)
        if not spec["min"] <= v <= spec["max"]:
            raise ValueError(f"{rule}: {spec['min']}-{spec['max']}")
        if rule.startswith("matches.") and v > 0:
            from ..market.free_agency import club_regs, clubs_of
            regs = club_regs(world)
            short = [c for c in clubs_of(world, key) if len(regs.get(c, [])) < 13]
            if short:
                raise ValueError(f"{len(short)} clubs have fewer than 13 players")
        if rule.startswith(("start.", "end.")):
            from . import domestic as DOM
            k = rule.split(".", 1)[1]
            w = DOM.window(world, key, k)
            w[0 if rule.startswith("start.") else 1] = v
            short = DOM.window_short(world, key, k, w)
            if short:
                raise ValueError(f"weeks {w[0]}-{w[1]} are {short} weeks short of the competition's rounds")
        if rule == "clubs":
            from ..market.free_agency import clubs_of
            have = clubs_of(world, key)
            ai = [c for c in have if world.teams[c].manager == "ai"]
            if v < len(have) and len(have) - v > len(ai):
                raise ValueError("a club a manager runs cannot be closed")
        return v
    raise ValueError(f"unknown scope {scope}")


def current(world, scope: str, rule: str):
    if rule in MATCH_RULES:
        return MR.get(world, match_comp(scope), rule.split(".", 1)[1])
    if scope == "icc" and rule.startswith("membership."):
        return "associate" if DEV.is_associate(world, rule.split(".", 1)[1]) else "full"
    if scope == "icc":
        _, ev, k = rule.split(".")
        if k == "format":
            return format_id(world, ev)
        if k == "teams":
            return world.ftp_config["events"][ev].get("teams")
        return world.ftp_config["events"][ev].get(k)
    kind, key = scope.split(":", 1)
    if kind == "league":
        if rule == "purse":
            from ..market import league_market as LMK
            return LMK.purse(world, key, LMK.next_edition_season(world, key))
        return world.org_config["market"]["leagues"][key].get(rule)
    d = world.lifecycle_config["domestic"].get(key, {})
    if rule.startswith("matches."):
        return d.get("matches", {}).get(rule[8:])
    if rule.startswith("finals."):
        return d.get("finals", {}).get(rule[7:], "semis")
    if rule == "squad_size":
        return d.get("squad_size")
    if rule.startswith("noc."):
        noc = world.ftp_config["boards"].get(key, {}).get("noc", {})
        return noc.get(rule[4:], noc.get("default"))
    if rule in ("max_foreign_leagues",):
        return world.ftp_config["boards"].get(key, {}).get("noc", {}).get(rule)
    if rule == "plays_during_home_league":
        return world.ftp_config["boards"].get(key, {}).get(rule)
    if rule == "pathway_min_domestic":
        return d.get(rule, 0)
    if rule == "overseas_slots":
        s = world.org_config["market"]["domestic"]["overseas_slots"]
        return s.get(key, s["default"])
    if rule.startswith(("start.", "end.")):
        from . import domestic as DOM
        return DOM.window(world, key, rule.split(".", 1)[1])[0 if rule.startswith("start.") else 1]
    if rule == "clubs":
        return len(d.get("clubs", []))
    return None


def apply_change(world, scope: str, rule: str, value) -> None:
    if rule in MATCH_RULES:
        MR.set_rule(world, match_comp(scope), rule.split(".", 1)[1], value)
        return
    if scope == "icc" and rule.startswith("membership."):
        DEV.promote(world, rule.split(".", 1)[1])
        return
    if scope == "icc":
        _, ev, k = rule.split(".")
        if k in ("format", "teams"):
            set_event_shape(world, ev, value if k == "format" else None, value if k == "teams" else None)
            return
        world.ftp_config["events"][ev][k] = value
        return
    kind, key = scope.split(":", 1)
    if kind == "league":
        world.org_config["market"]["leagues"][key][rule] = value
        if rule == "purse":                              # the cap voted for is the next edition's; it grows from there
            from ..market import league_market as LMK
            world.org_config["market"]["leagues"][key]["purse_season"] = LMK.next_edition_season(world, key)
        return
    from . import domestic as DOM
    DOM.apply_rule(world, key, rule, value)


def set_event_shape(world, ev: str, fid: str | None = None, teams: int | None = None) -> None:
    """A new format and / or size for an ICC event: its stages, field, direct places (the same share of the field)
    and the weeks it needs; editions not started yet take it if their weeks allow."""
    from .. import icc as ICC
    from ..dates import d_abs, abs_day
    cfg = world.ftp_config["events"][ev]
    fid = fid or format_id(world, ev)
    o = event_formats(world, ev).get(fid, {})
    lo, hi = tuple(o.get("teams", (cfg.get("teams", 8), cfg.get("teams", 8))))
    n = max(lo, min(hi, teams or cfg.get("teams") or lo))
    if o:
        cfg["stages"] = dict(o["stages"])
        cfg["format_id"] = fid
    cfg["teams"] = n
    if o.get("direct_share") and cfg.get("direct"):
        D = {k: v for k, v in cfg["direct"].items() if k in ("hosts", "previous_top")}
        D["ranked_to"] = round(n * o["direct_share"])
        cfg["direct"] = D
    need = ICC.needed_weeks(world, ev, cfg["stages"], n)
    cfg["weeks"] = max(cfg["weeks"], need)
    soon = abs_day(world.date.season, world.date.week)
    for e in ICC.editions(world):
        if e["event"] == ev and d_abs(e["start"]) > soon and "field" not in e and need <= e["weeks"] \
                and not any(f.startswith(e["id"] + "-") for f in world.fixtures):
            e["stages"], e["teams"] = dict(cfg["stages"]), n


# ── stances ──────────────────────────────────────────────────────────────────
def _wealth(world, tid: str, teams: list[str]) -> float:
    """0-1: where a team ranks by normal revenue + cash among the members."""
    sc = {t: world.orgs[t]["normal"] + world.orgs[t]["cash"] for t in teams if t in world.orgs}
    order = sorted(sc, key=lambda t: (sc[t], t))
    return order.index(tid) / max(1, len(order) - 1) if tid in order else 0.5


def _rank_pct(world, fmt: str, tid: str) -> float:
    """1 for the best ranked side with status in the format, 0 for the worst."""
    from .. import icc as ICC
    from .. import rankings as RK
    order = RK.order(world, fmt, ICC.plays(world, fmt))
    return 1 - order.index(tid) / max(1, len(order) - 1) if tid in order else 0.0


def _event_utility(world, ev: str, tid: str, old_fid, new_fid, old_n: int, new_n: int) -> float:
    """A board's interest in an ICC event's shape: the strong want formats with more matches between the strongest
    sides (elite) and small fields; the weaker want room for upsets and more places, most of all the sides near the
    cut."""
    cfg = world.ftp_config["events"][ev]
    if tid not in world.ftp_config["boards"] or cfg["format"] not in world.ftp_config["boards"][tid].get("formats", ("test", "odi", "t20")):
        return 0.0
    pct = _rank_pct(world, cfg["format"], tid)
    F = event_formats(world, ev)
    elite = F.get(new_fid, {}).get("elite", 0) - F.get(old_fid, {}).get("elite", 0)
    u = elite * (pct - 0.45) * 0.8
    if new_n != old_n:
        from .. import icc as ICC
        from .. import rankings as RK
        d = (new_n - old_n) / max(1, old_n)
        u += d * (0.55 - pct) * 1.5
        pos = RK.order(world, cfg["format"], ICC.plays(world, cfg["format"])).index(tid) + 1 \
            if tid in ICC.plays(world, cfg["format"]) else 99
        if min(old_n, new_n) < pos <= max(old_n, new_n) + 2:         # on the bubble: the size decides whether it plays
            u += 0.5 * (1 if new_n > old_n else -1)
    return u


def utility(world, prop: dict, tid: str) -> float:
    """How much a member likes a motion (> 0 = yes), from its interests, plus a little noise."""
    scope, rule, value = prop["scope"], prop["rule"], prop["value"]
    owner, teams = scope_teams(world, scope)
    old = prop.get("old")
    w = _wealth(world, tid, teams)
    org = world.orgs.get(tid, {})
    u = 0.0
    name = rule_name(rule)
    up = isinstance(value, (int, float)) and not isinstance(value, bool) and isinstance(old, (int, float)) and value > old
    t = world.teams.get(tid)
    board = world.ftp_config["boards"].get(tid, {})
    if rule.startswith("membership."):
        u = DEV.membership_utility(world, rule.split(".", 1)[1], tid)
    elif rule == "match.impact_player":
        if scope == "icc":
            u = -0.2 + 0.25 * board.get("commercial_power", 20) / 100          # boards keep the international game pure
        elif t and t.kind == "national":
            u = 0.05
        else:
            u = (w - 0.4) * 0.5                                            # deep, rich squads use a 12th player best
        u *= 1 if value else -1
    elif rule == "match.format":
        if scope == "icc":
            u = -0.3 + 0.3 * (board.get("format_pref", {}).get("t20", 70) / 100 - 0.7) * 3
        elif t and t.kind == "national":
            u = -0.05 + 0.2 * board.get("commercial_power", 20) / 100      # a new product sells, but splits the game
        else:
            u = -0.1 + (w - 0.5) * 0.3
        u *= 1 if value == "hundred" else -1
    elif scope.startswith("league:"):
        if rule == "mechanism":
            u = (w - 0.5) * (1 if value == "auction" else -1 if value == "draft" else 0)
        elif rule in ("purse", "retentions", "mega_every", "contract_years", "overseas_squad", "overseas_xi"):
            u = (w - 0.45) * (1 if up else -1)
            if rule == "purse":
                u += G(world).get("expansion", {}).get("purse", 0.0) * (1 if up else -1)
        else:
            u = 0.05 if up else -0.05
    elif scope.startswith("domestic:"):
        flush = org.get("cash", 0) > 0.2 * org.get("normal", 1)
        if name == "matches":
            u = (0.25 if flush else -0.25) * (1 if up else -1)
        elif name == "finals":
            u = 0.1 if value != "none" else -0.2
        elif name == "squad_size":
            u = (0.2 if flush else -0.3) * (1 if up else -1)
        elif name == "noc":
            strict = {"always": 0, "no_clash": 1, "core_no_clash": 1, "never": 2}
            u = 0.3 if strict.get(value, 0) > strict.get(old, 0) else -0.2
            if t and t.kind == "domestic":
                u = -u * 0.5                                               # clubs lose their stars either way
        elif name in ("pathway_min_domestic",):
            u = 0.2 if up else -0.1
        elif name == "overseas_slots":
            u = (w - 0.5) * (1 if up else -1)
        elif name == "clubs":
            if t and t.kind == "domestic":
                u = -0.15 if up else -0.4                                  # a share of the grants, or the axe
            else:
                u = (0.25 if flush else -0.25) * (1 if up else -1)
            u += G(world).get("expansion", {}).get("clubs", 0.0) if up else 0.0
        elif name in ("start", "end"):                                     # the calendar everyone has planned around,
            u = -0.05 + min(0.4, 0.06 * _clash_gain(world, scope.split(":", 1)[1], rule, value))    # against rounds
            # played without the national players
    else:
        ev, k = rule.split(".")[1], rule.split(".")[2]
        cfg = world.ftp_config["events"][ev]
        if k in ("format", "teams"):
            old_f, old_n = format_id(world, ev), cfg.get("teams") or 0
            new_f = value if k == "format" else old_f
            lo, hi = team_range(world, ev, new_f)
            new_n = max(lo, min(hi, value if k == "teams" else old_n))
            u = _event_utility(world, ev, tid, old_f, new_f, old_n, new_n)
        else:
            from .. import icc as ICC
            plays = ICC.plays(world, cfg["format"])
            rank = 1 - _rank_pct(world, cfg["format"], tid) if tid in plays else 1.0
            if k == "active":
                u = (0.5 - rank) * (1 if value else -1) + (0.15 if not value else 0.0)
            else:
                u = (rank - 0.5) * (1 if up else -1)
        aff = world.ftp.get("affinity", {}).get("|".join(sorted((tid, prop["proposer"]))), 1.0)
        u += aff - 1.0
    noise = random.Random(f"{world.seed}|vote|{prop['id']}|{tid}").gauss(0, 0.2)
    return u + noise


def _clash_gain(world, b: str, rule: str, value) -> int:
    """Weeks of national duty a new start / end takes out of a competition's window (engine/org/domestic.py)."""
    from . import domestic as DOM
    k = rule.split(".", 1)[1]
    if b not in world.lifecycle_config.get("domestic", {}):
        return 0
    old = DOM.window(world, b, k)
    new = list(old)
    new[0 if rule.startswith("start.") else 1] = int(value)
    return DOM.clash_weeks(world, b, k, old) - DOM.clash_weeks(world, b, k, new)


def certainty(world, s: float) -> float:
    return min(1.0, abs(s) / G(world)["lobby"]["certainty_scale"])


def lobby_cost(world, prop: dict, tid: str) -> float:
    """Influence to turn this member's vote."""
    L = G(world)["lobby"]
    V = voters(world, prop["scope"])
    share = V.get(tid, 0.0) / max(1e-9, sum(V.values()))
    c = certainty(world, prop["stance"].get(tid, 0.0))
    return round(L["base"] * (0.4 + L["certainty"] * c) * (1 + L["weight"] * share), 1)


def _set_votes(world, prop: dict) -> None:
    for t, s in prop["stance"].items():
        if world.teams.get(t) and world.teams[t].manager == "ai":
            prop["votes"][t] = "yes" if s > 0 else "no"


def support(world, prop: dict) -> float:
    """Weighted share of yes among the members who voted."""
    V = voters(world, prop["scope"])
    yes = sum(V.get(t, 0.0) for t, v in prop["votes"].items() if v == "yes")
    no = sum(V.get(t, 0.0) for t, v in prop["votes"].items() if v == "no")
    return yes / (yes + no) if yes + no else 0.0


# ── raising, voting, lobbying, deciding ──────────────────────────────────────
def open_now(world) -> bool:
    """Motions can be raised in the first open_weeks of the cricket season."""
    return world.date.season_week <= G(world)["open_weeks"]


def new_id(world) -> str:
    world.politics["seq"] = world.politics.get("seq", 0) + 1
    return f"p{world.politics['seq']:05d}"


def fee(world, scope: str, rule: str, proposer: str, old=None, value=None) -> float:
    owner, _ = scope_teams(world, scope)
    return INF.proposal_cost(world, scope, rule, proposer == owner, 1.0, old, value)


def submit(world, proposer: str, scope: str, rule: str, value) -> tuple[dict | None, str]:
    """-> (motion, "") or (None, reason)."""
    if not open_now(world):
        return None, f"motions are raised in the first {G(world)['open_weeks']} weeks of the season"
    try:
        value = validate(world, scope, rule, value)
    except (ValueError, TypeError, KeyError) as e:
        return None, str(e)
    V = voters(world, scope)
    if proposer not in V:
        return None, f"only members of {body_name(world, scope)} can raise this"
    old = current(world, scope, rule)
    if old == value:
        return None, "that is already the rule"
    if any(p["status"] == "open" and p["scope"] == scope and p["rule"] == rule for p in world.politics.get("proposals", {}).values()):
        return None, "a motion on this rule is already open"
    cost = fee(world, scope, rule, proposer, old, value)
    if not INF.spend(world, proposer, cost, f"motion: {rule} -> {value}"):
        return None, f"needs {cost:.0f} influence"
    owner, _ = scope_teams(world, scope)
    pid = new_id(world)
    prop = dict(id=pid, scope=scope, rule=rule, value=value, old=old, proposer=proposer, owner=owner, reserved=cost, cost=cost,
                created=[world.date.season, world.date.week], season=world.date.cricket_season, status="open",
                votes={proposer: "yes"}, stance={}, lobbied=[], stakeholders=sorted(t for t in V if t != proposer))
    for t in prop["stakeholders"]:
        if world.teams[t].manager == "ai":
            prop["stance"][t] = round(utility(world, prop, t), 3)
    _set_votes(world, prop)
    world.politics.setdefault("proposals", {})[pid] = prop
    if world.teams[proposer].manager == "ai":
        ai_lobby(world, prop, proposer)
    return prop, ""


def vote(world, tid: str, pid: str, v: str) -> str:
    prop = world.politics.get("proposals", {}).get(pid)
    if prop is None or prop["status"] != "open":
        return "no such open motion"
    if tid not in prop["stakeholders"]:
        return "not a member of this body"
    prop["votes"][tid] = "yes" if v == "yes" else "no"
    return ""


def lobby(world, by: str, pid: str, target: str, side: str) -> tuple[float, str]:
    """`by` spends influence to turn `target`'s vote to `side`. -> (cost, "") or (0, reason)."""
    prop = world.politics.get("proposals", {}).get(pid)
    if prop is None or prop["status"] != "open":
        return 0.0, "no such open motion"
    V = voters(world, prop["scope"])
    if by not in V:
        return 0.0, f"only members of {body_name(world, prop['scope'])} can lobby on it"
    if target not in prop["stance"] or target == by:
        return 0.0, "that member decides its own vote"
    if side not in ("yes", "no"):
        return 0.0, "side: yes or no"
    if prop["votes"].get(target) == side:
        return 0.0, f"{world.teams[target].name} already votes {side}"
    cost = lobby_cost(world, prop, target)
    if not INF.spend(world, by, cost, f"lobbying {world.teams[target].name} on {prop['rule']}"):
        return 0.0, f"needs {cost:.0f} influence"
    hold = G(world)["lobby"]["hold"]
    prop["stance"][target] = hold if side == "yes" else -hold
    prop["lobbied"].append(dict(by=by, target=target, side=side, cost=cost, week=[world.date.season, world.date.week]))
    _set_votes(world, prop)
    return cost, ""


def ai_lobby(world, prop: dict, tid: str) -> None:
    """An AI proposer turns the cheapest opponents while it can afford to and the motion still falls short."""
    A = G(world)["ai"]
    budget = max(0.0, (INF.balance(world, tid) - A["min_reserve"]) * A["lobby_share"])
    need = G(world)["pass_share"]
    for _ in range(20):
        if support(world, prop) > need:
            return
        opp = sorted((t for t, v in prop["votes"].items() if v == "no" and t in prop["stance"]),
                     key=lambda t: (lobby_cost(world, prop, t) / max(1e-9, weight(world, prop["scope"], t)), t))
        if not opp or lobby_cost(world, prop, opp[0]) > budget:
            return
        cost, why = lobby(world, tid, prop["id"], opp[0], "yes")
        if why:
            return
        budget -= cost


def resolve(world, prop: dict, rng=None) -> None:
    """Decides a motion: passes with more than pass_share of the weight that voted, and applies."""
    sup = support(world, prop)
    prop["support"] = round(sup, 3)
    ok = sup > G(world)["pass_share"]
    prop["status"] = "passed" if ok else "failed"
    prop["decided"] = [world.date.season, world.date.week]
    if ok:
        try:
            value = validate(world, prop["scope"], prop["rule"], prop["value"])
        except (ValueError, TypeError, KeyError):
            prop["status"] = "lapsed"                   # no longer possible (e.g. the competition was switched off)
            return
        apply_change(world, prop["scope"], prop["rule"], value)


def ai_motions(world, rng) -> list[dict]:
    """AI boards sometimes raise the ICC motion they want most (the shape of an ICC event, or the T20 rules)."""
    A, out = G(world)["ai"], []
    boards = sorted(t for t, x in world.teams.items() if x.kind == "national" and x.manager == "ai")
    for b in boards:
        r = random.Random(f"{world.seed}|motion|{b}|{world.date.cricket_season}")
        if r.random() >= A["icc_motion_chance"] or INF.balance(world, b) < A["min_reserve"] + 20:
            continue
        cands = []
        for ev in G(world)["event_formats"]:
            if ev not in world.ftp_config["events"] or not world.ftp_config["events"][ev].get("active", True):
                continue
            n = world.ftp_config["events"][ev].get("teams") or 0
            lo, hi = team_range(world, ev)
            step = 4 if world.ftp_config["events"][ev]["format"] == "t20" else 2
            cands += [(f"events.{ev}.teams", v) for v in (n - step, n + step) if lo <= v <= hi]
            cands += [(f"events.{ev}.format", fid) for fid in event_formats(world, ev) if fid != format_id(world, ev)]
        cands += [("match.impact_player", not MR.get(world, "intl-t20", "impact_player"))]
        if DEV.eligible(world, b) is None:                                 # its own case for Test status
            probe = dict(id=f"probe|{b}|membership", scope="icc", rule=f"membership.{b}", value="full", old="associate", proposer=b)
            V = voters(world, "icc")
            yes = sum(V[t] for t in V if t == b or (world.teams[t].manager == "ai" and utility(world, probe, t) > 0))
            if yes / sum(V.values()) >= DEV.D(world)["ai"]["membership_support"]:
                prop, _ = submit(world, b, "icc", f"membership.{b}", "full")
                if prop:
                    out.append(prop)
                    continue
        best = None
        for rule, v in cands:
            probe = dict(id=f"probe|{b}|{rule}|{v}", scope="icc", rule=rule, value=v, old=current(world, "icc", rule), proposer=b)
            u = utility(world, probe, b)
            if best is None or u > best[0]:
                best = (u, rule, v)
        if best and best[0] > 0.35:
            prop, _ = submit(world, b, "icc", best[1], best[2])
            if prop:
                out.append(prop)
    return out


def _open_on(world, scope: str, rule: str) -> bool:
    return any(p["status"] == "open" and p["scope"] == scope and p["rule"] == rule for p in world.politics.get("proposals", {}).values())


def league_options(world, lg: str) -> list[tuple[str, object]]:
    """The changes an AI franchise considers: each market rule a step either way (the salary cap by purse_step), the
    other mechanisms, and the Impact Player rule switched."""
    A = G(world)["ai"]
    L = world.org_config["market"]["leagues"][lg]
    scope = f"league:{lg}"
    out = []
    for rule, spec in world.org_config["market"]["proposable"].items():
        cur = current(world, scope, rule)
        if cur is None:
            continue
        if isinstance(spec, list):
            out += [(rule, v) for v in spec if v != cur]
        elif rule == "purse":
            step = A.get("purse_step", 0.1)
            out += [(rule, float(round(cur * (1 + step), -3))), (rule, float(round(cur * (1 - step), -3)))]
        else:
            out += [(rule, int(cur) + d) for d in (1, -1) if int(cur) + d >= 0]

    def sane(rule, v):
        x = dict(L, **{rule: v})
        return (x.get("overseas_xi", 0) <= min(x.get("overseas_squad", 99), 11) and 11 <= x.get("squad_min", 11) <= x.get("squad_max", 99)
                and (rule != "mega_every" or v != 1) and (rule != "contract_years" or v >= 1))
    out = [(r, v) for r, v in out if sane(r, v)]
    return out + [("match.impact_player", not MR.get(world, lg, "impact_player"))]


def ai_league_motions(world) -> list[dict]:
    """In each franchise league, now and then (league_motion_chance a season), the AI franchise that wants a change
    most raises it, if it wants it enough (league_motion_min) and can pay the fee above its reserve."""
    A, out = G(world)["ai"], []
    for lg in sorted(world.org_config["market"].get("leagues", {})):
        if lg not in world.competitions or not world.competitions[lg].teams:
            continue
        r = random.Random(f"{world.seed}|league_motion|{lg}|{world.date.cricket_season}")
        if r.random() >= A.get("league_motion_chance", 0.0):
            continue
        scope = f"league:{lg}"
        best = None
        for rule, v in league_options(world, lg):
            if _open_on(world, scope, rule):
                continue
            old = current(world, scope, rule)
            for f in sorted(world.competitions[lg].teams):
                if f not in world.teams or world.teams[f].manager != "ai":
                    continue
                u = utility(world, dict(id=f"probe|{f}|{rule}|{v}", scope=scope, rule=rule, value=v, old=old, proposer=f), f)
                if best is None or u > best[0]:
                    best = (u, f, rule, v, old)
        if best is None or best[0] <= A.get("league_motion_min", 0.3):
            continue
        u, f, rule, v, old = best
        if INF.balance(world, f) < A.get("franchise_reserve", A["min_reserve"]) + fee(world, scope, rule, f, old, v):
            continue
        prop, _ = submit(world, f, scope, rule, v)
        if prop:
            out.append(prop)
    return out


def ai_domestic_motion(world, b: str) -> dict | None:
    """An AI board's own domestic change, the one it wants most that can be raised: one club more when it is flush and
    its unsigned players could fill one (cricket grows), one fewer when it is in debt, a competition's start or end moved
    up to four weeks to take at least two weeks of national duty out of it (inside the home season, its rounds still
    fitting), else a match more (flush, first-class) or fewer (T20)."""
    from ..market.free_agency import free_agents
    from . import domestic as DOM
    d = world.lifecycle_config.get("domestic", {}).get(b)
    if not d or len(d.get("clubs", [])) < 2:
        return None
    A = G(world)["ai"]
    org = world.orgs[b]
    flush, broke = org["cash"] > 0.3 * org["normal"], org["cash"] < 0
    n = len(d["clubs"])
    cands = []
    size = d.get("squad_size") or 18
    if flush and n < 40 and len(free_agents(world, b)) >= A.get("new_club_free_agents", 0.6) * size:
        cands.append((0.3, "clubs", n + 1))
    elif broke and n > 4:
        cands.append((0.2, "clubs", n - 1))
    for k in ("fc", "la", "t20"):
        if d["matches"].get(k, 0) <= 0:
            continue
        w0 = DOM.window(world, b, k)
        c0 = DOM.clash_weeks(world, b, k, w0)
        if c0 < 2:
            continue
        for i, end in ((0, "start"), (1, "end")):
            for dv in (-4, -3, -2, -1, 1, 2, 3, 4):
                w = list(w0)
                w[i] = (w[i] - 1 + dv) % 52 + 1
                if DOM.window_short(world, b, k, w) or not DOM.in_home_season(world, b, w):
                    continue
                gain = c0 - DOM.clash_weeks(world, b, k, w)
                if gain >= 2:
                    cands.append((0.05 * gain - 0.01 * abs(dv), f"{end}.{k}", w[i]))
    k = "fc" if flush else "t20"
    if d["matches"].get(k, 0) > 0:
        cur = d["matches"][k]
        cands.append((0.1, f"matches.{k}", cur + 1 if flush else max(1, cur - 1)))
    for _, rule, v in sorted(cands, key=lambda c: (-c[0], c[1], str(c[2]))):
        if _open_on(world, f"domestic:{b}", rule):
            continue
        prop, _ = submit(world, b, f"domestic:{b}", rule, v)
        if prop:
            return prop
    return None


def describe(world, prop: dict) -> str:
    """A motion in words."""
    rule, v, old = prop["rule"], prop["value"], prop.get("old")
    if rule.startswith("membership."):
        return f"Full membership and Test status for {world.teams[rule.split('.', 1)[1]].name}"
    if rule == "match.impact_player":
        return f"{'Bring in' if v else 'Drop'} the Impact Player rule"
    if rule == "clubs":
        return f"{'More' if v > (old or 0) else 'Fewer'} clubs: {old} -> {v}"
    if rule.startswith(("start.", "end.")):
        k = {"fc": "first-class", "la": "List A", "t20": "T20"}.get(rule.split(".", 1)[1], rule)
        return f"The {k} competition {'starts' if rule.startswith('start.') else 'ends'} in week {v} (now {old})"
    if rule == "match.format":
        return "Play it as 100-ball cricket (the Hundred's rules)" if v == "hundred" else "Go back to 20 overs a side"
    if rule.startswith("events."):
        _, ev, k = rule.split(".")
        name = world.ftp_config["events"][ev]["name"]
        if k == "format":
            return f"{name}: {event_formats(world, ev).get(v, {}).get('label', v)}"
        if k == "teams":
            return f"{name}: {old} -> {v} teams"
        if k == "active":
            return f"{'Hold' if v else 'Scrap'} the {name}"
        return f"{name} every {v} years"
    return f"{rule}: {old} -> {v}"


def lapse_old(world) -> None:
    props = world.politics.get("proposals", {})
    for k in [k for k, v in props.items() if v["status"] != "open" and v["created"][0] < world.date.season - 2]:
        del props[k]


def chance(world, prop: dict) -> float:
    """How it stands now, as a rough chance of passing (the margin over the line, squashed)."""
    return round(1 / (1 + math.exp(-12 * (support(world, prop) - G(world)["pass_share"]))), 2)
