"""
Match system: plays every fixture on its start day.

Each week start:
  1. season start: domestic fixtures for the season; old cards pruned (results kept a season)
  2. fixtures from the FTP / ICC events / league editions for the next weeks
  3. AI squads refreshed for teams with games coming up (managers' squads are kept)
  4. a "squad_needed" event for each manager team with a new competition / tour starting soon
Each day:
  5. the fixtures starting today (internationals first, then franchise, then domestic): placeholders
     resolved, XIs chosen (a manager's XI from decisions, else the AI), simulated with true skill.
     A multi-day match is played in full on its first day; its players stay busy for its length.
  6. results, scorecards, traditional stats and the season's playing record per player (which the
     lifecycle system turns into evidence and development at season end)

Decisions: {manager: {"xi": {fixture_id: {team: [11 ids]}}, "squads": {team: {fmt: [ids]}},
                      "lineup": {team: {fmt: [11 slots {role, id}]}},
                      "tactics": {fixture_id: {team: {"intent": {phase: offset}, "bowling": {over: id},
                                                     "toss": "bat" | "bowl", "declare_lead": n, "follow_on": bool}}}}}.
A manager's lineup is kept per format and used for every match until he changes it; squads are for
national sides only. Match tactics (engine/match/tactics.py TeamTactics) apply to that fixture; the AI
makes every call they leave open.
"""
from __future__ import annotations

import hashlib
import random
from collections import defaultdict

import numpy as np

from .. import fixtures as FX
from .. import icc as ICC
from .. import match_rules as MR
from .. import rankings as RK
from .. import venues as V
from .. import weather as WX
from ..dates import abs_day, abs_week, d_abs, day_of, season_of, w_abs
from ..events import Event
from ..lifecycle import current as CUR
from ..lifecycle import model as LM
from ..lifecycle.evidence import load_calibration, season_levels, season_observations, tag_level
from ..lifecycle.season import match_update, sample_values
from ..match import pool as POOL
from ..match.cvap import potm
from ..match.players import estimate_values
from ..match.sim import SimPlayer, familiarity, model as match_model, overs_str, pitch_for, simulate
from ..people.relations import effort
from .. import selection as SEL
from ..selection import choose_xi, committed, gloves, lineup, moved_down, refresh_ai_squads, set_lineup, squad_size, uses_squads

PRIORITY = {"tour": 0, "icc": 0, "league": 1, "domestic": 2}


def level_of(world, f: dict) -> float:
    lv = world.lifecycle_config.get("levels", {})
    k = f["source"]["kind"]
    if k in ("tour", "icc"):
        return lv.get("international", 1.0)
    if k == "league":
        return lv.get("ipl", 0.82) if f["comp"] == "ipl" else lv.get("franchise", 0.65)
    b = f["comp"].split("-")[1] if f["comp"].startswith("dom-") else None
    board = next((x for x in world.lifecycle_config.get("domestic", {}) if f["comp"].startswith(f"dom-{x}-")), b)
    return world.lifecycle_config["domestic"].get(board, {}).get("level", 0.4)


def log_entry(f: dict, innings: list, xis: dict) -> dict:
    """A played match as kept for good (scorecards are pruned after a season): the stats engine's source
    for in-game records, in the same per-player shape as the real records (pipeline/export_real_matches.py).
    {"d": [season, week, day], "c": comp, "r": rules, "w": winner, "k": result type, "x": {team: XI}, "m": player of the match,
     "h": the country it was played in,
     "i": [[batting team, [[id, runs, balls, out, 4s, 6s, cvap, ph], ...] in batting order, [[id, balls, runs, wkts, cvap, ph], ...]], ...]}
    cvap is None in multi-day matches (and in matches logged before the game had CVAP). ph: limited overs, per phase
    (powerplay, middle, death) [runs, balls, out, 4s, 6s, cvap] / [balls, runs, wkts, cvap]; None where not kept."""
    r = f.get("result") or {}
    return {"d": [f["date"]["season"], f["date"]["week"], f["date"]["day"]], "c": f["comp"], "r": f["rules"],
            "w": r.get("winner"), "k": r.get("type"), "m": (r.get("potm") or {}).get("id"), "h": f.get("country"),
            "x": {t: list(ids) for t, ids in xis.items()},
            "i": [[inn["team"], [[b["id"], b["runs"], b["balls"], int(bool(b["out"])), b["fours"], b["sixes"], b.get("cvap"), b.get("ph")]
                                 for b in inn["batting"]],
                   [[w["id"], w["balls"], w["runs"], w["wkts"], w.get("cvap"), w.get("ph")] for w in inn["bowling"]]] for inn in innings]}


def add_stats(world, f: dict, res: dict, fmt: str, xis: dict) -> None:
    key = f"{f['date']['season']}|{f['comp']}"
    for team, xi in xis.items():
        if team in world.teams and world.teams[team].kind == "national":
            caps = world.meta.setdefault("capped", {})
            for pid in xi:
                caps.setdefault(pid, f["date"]["season"])
        for pid in xi:
            rec = world.stats.setdefault(pid, {}).setdefault(key, dict(fmt=fmt, m=0, inns=0, no=0, runs=0, bf=0, hs=0, hs_no=False,
                                                                       fours=0, sixes=0, fifties=0, hundreds=0, ducks=0,
                                                                       bb=0, bwk=0, br=0, best=[0, 0], five=0))
            rec["m"] += 1
    for inn in res["innings"]:
        for b in inn["batting"]:
            r = world.stats[b["id"]][key]
            r["inns"] += 1
            r["no"] += not b["out"]
            r["runs"] += b["runs"]; r["bf"] += b["balls"]; r["fours"] += b["fours"]; r["sixes"] += b["sixes"]
            if b["runs"] > r["hs"] or (b["runs"] == r["hs"] and not b["out"]):
                r["hs"], r["hs_no"] = b["runs"], not b["out"]
            r["hundreds"] += b["runs"] >= 100
            r["fifties"] += 50 <= b["runs"] < 100
            r["ducks"] += b["runs"] == 0 and b["out"]
        for w in inn["bowling"]:
            r = world.stats[w["id"]][key]
            r["bb"] += w["balls"]; r["br"] += w["runs"]; r["bwk"] += w["wkts"]
            if (w["wkts"], -w["runs"]) > (r["best"][0], -r["best"][1]) or r["best"] == [0, 0]:
                r["best"] = [w["wkts"], w["runs"]]
            r["five"] += w["wkts"] >= 5


POS_GROUP = {1: "open", 2: "open", 3: "three", 4: "middle", 5: "middle", 6: "lower", 7: "lower"}   # 8-11 tail


def pos_group(slot: int) -> str:
    return POS_GROUP.get(slot, "tail")


def position_share(p, fmt: str, slot: int) -> float | None:
    """Share of his (decayed) innings in this slot's group; None if he has too little experience to have a habit."""
    pe = p.position_exp.get(fmt, {})
    tot = sum(pe.values())
    if tot < 3:
        return None
    return pe.get(pos_group(slot), 0.0) / tot


def position_adjusted(p, L, fmt: str, slot: int, values: dict) -> dict:
    """True skill with the learned cost of batting in an unfamiliar slot (tempo and defense, log scale); none for
    batting lower than usual in a Test (selection.DOWN_FREE)."""
    sh = position_share(p, fmt, slot)
    if sh is None or moved_down(p, fmt, slot):
        return values
    te, de = L.position_cost(fmt, sh)
    v = dict(values)
    if "tempo" in v and v["tempo"] is not None:
        v["tempo"] += te
    if "defense" in v and v["defense"] is not None:
        v["defense"] += de
    return v


def with_effort(world, p, team: str, values: dict) -> dict:
    """His relationship with the team he plays for, as effort on the day (engine/people/relations.effort), added to
    every skill (log scale)."""
    if not world.orgs:
        return values
    e = effort(world, p, team)
    return values if not e else {a: (v + e if v is not None else v) for a, v in values.items()}


def add_play(world, f: dict, res: dict, fmt: str, xis: dict, level: float) -> None:
    sp = world.meta.setdefault("season_play", {})
    for inn in res["innings"]:                       # batting-position experience: one innings in that slot
        for slot, b in enumerate(inn["batting"], start=1):
            pe = world.players[b["id"]].position_exp.setdefault(fmt, {})
            g = pos_group(slot)
            pe[g] = round(pe.get(g, 0.0) + 1.0, 3)
    for xi in xis.values():
        for pid in xi:
            r = sp.setdefault(pid, {"m": {}, "bat": {}, "bowl": {}, "lvl": 0.0})
            r["m"][fmt] = r["m"].get(fmt, 0) + 1
            r["lvl"] += level
    scale = 120 / world.rules[f["rules"]]["balls_per_innings"] if world.rules[f["rules"]].get("balls_per_innings") == 100 else 1.0
    for inn in res["innings"]:
        for b in inn["batting"]:
            r = sp[b["id"]]["bat"]
            r[fmt] = r.get(fmt, 0) + b["balls"] * scale
        for w in inn["bowling"]:
            r = sp[w["id"]]["bowl"]
            r[fmt] = r.get(fmt, 0) + w["balls"] * scale


def summary(world, f: dict, res: dict) -> dict:
    bpo = res["bpo"]
    name = lambda t: world.teams[t].name  # noqa: E731
    inns = [dict(team=i["team"], runs=i["runs"], wkts=i["wkts"], balls=i["balls"], declared=i["declared"],
                 text=f"{i['runs']}" + (f"/{i['wkts']}" if i["wkts"] < 10 else "") + ("d" if i["declared"] else "")
                 + (f" ({overs_str(i['balls'], bpo)} ov)" if world.rules[f["rules"]]["balls_per_innings"] else ""))
            for i in res["innings"]]
    rain = res.get("rain") or {}
    if res["winner"]:
        text = f"{name(res['winner'])} won by {res['margin']}"
    elif res["type"] == "abandoned":
        text = "Abandoned without a ball bowled (rain)" if rain.get("washout") else "No result (rain)"
    else:
        text = "Match drawn" if res["type"] == "draw" else "Match tied"
    if rain.get("overs"):
        text += f" · reduced to {rain['overs']} overs a side"
    elif rain.get("cut") and not rain.get("ended") and res["type"] != "abandoned":
        text += f" · rain revised the target to {rain['target']}"
    elif rain.get("overs_lost"):
        text += f" · {rain['overs_lost']} overs lost to the weather"
    top_bat = max((b for i in res["innings"] for b in i["batting"]), key=lambda b: b["runs"], default=None)
    top_bowl = max((w for i in res["innings"] for w in i["bowling"]), key=lambda w: (w["wkts"], -w["runs"]), default=None)
    return dict(winner=res["winner"], type=res["type"], margin=res["margin"], text=text, innings_summary=inns, rain=rain or None,
                impact=res.get("impact") or None,
                max_balls=(rain["overs"] * bpo if rain.get("overs") else world.rules[f["rules"]]["balls_per_innings"]) or 0,
                potm=potm(res["innings"], world.rules[f["rules"]]["innings_per_side"] == 1, res["winner"]),
                top_bat=top_bat and dict(id=top_bat["id"], runs=top_bat["runs"], balls=top_bat["balls"], out=top_bat["out"]),
                top_bowl=top_bowl and dict(id=top_bowl["id"], wkts=top_bowl["wkts"], runs=top_bowl["runs"]))


SQUAD_NOTICE_WEEKS = 2       # a manager is asked for a squad this many weeks before a competition / tour starts
MAX_MATCH_DAYS = 7


def busy_days(world, today: int) -> dict:
    """Player -> days taken by matches already started (a multi-day match runs past its first day)."""
    busy: dict = defaultdict(set)
    for f in world.fixtures.values():
        xis = f.get("xi") if f["status"] == "played" else (f["live"]["xis"] if f.get("live") else None)
        if not xis:
            continue
        d0 = d_abs(f["date"])
        if today - MAX_MATCH_DAYS < d0 <= today and d0 + f["days"] > today:
            for xi in xis.values():
                for x in xi:
                    busy[x].update(range(d0, d0 + f["days"]))
    return busy


def pick_xis(world, f: dict, busy: dict, commit: dict, chosen: dict, ed) -> dict:
    """The XI of each side: the manager's chosen XI (decision or the live match's), else his saved lineup, else the AI."""
    fmt = world.rules[f["rules"]]["skill_format"]
    xis = {}
    for t in (f["home"], f["away"]):
        managed = world.teams[t].manager != "ai"
        xis[t] = choose_xi(world, f, t, fmt, busy, commit, chosen.get(t)
                           or (world.meta.get("last_xi", {}).get(t, {}).get(fmt) if managed else None),
                           ed, slots=lineup(world, t, fmt) if managed and not chosen.get(t) else None)
    return xis


IMPACT_BENCH = 2           # substitutes named for each job (batting, bowling) under the Impact Player rule


def impact_bench(world, f: dict, xis: dict, busy: dict, commit: dict, ed) -> dict:
    """Each side's named substitutes when the competition plays the Impact Player rule: its best available batters
    and bowlers outside the XI (a national side: its squad first). {} when the rule is off."""
    if not MR.impact(world, f):
        return {}
    from ..selection import bat_rating, bowl_rating, is_bowler, pool, unavailable
    fmt = world.rules[f["rules"]]["skill_format"]
    d0 = d_abs(f["date"])
    days = set(range(d0, d0 + f["days"]))
    out = {}
    for t in (f["home"], f["away"]):
        squad = set(world.squads.get(t, {}).get(fmt) or []) if uses_squads(world, t) else set()
        free = [p for p in pool(world, t, ed) if p.id not in xis[t] and not (busy.get(p.id, set()) & days)
                and unavailable(world, f, t, busy, commit, p.id) is None and (not squad or p.id in squad)]
        bats = sorted(free, key=lambda p: (-bat_rating(p, fmt), p.id))[:IMPACT_BENCH]
        bowls = sorted((p for p in free if is_bowler(p)), key=lambda p: (-bowl_rating(p, fmt), p.id))[:IMPACT_BENCH]
        out[t] = list(dict.fromkeys(p.id for p in bats + bowls))
    return out


def watched_countries(world) -> set:
    """The countries whose domestic and franchise cricket is played on the full model: each manager's own (his
    side's home country and its board's)."""
    from ..org.common import home_country, team_board
    out = set()
    for t in world.teams.values():
        if t.manager != "ai":
            out.add(home_country(world, t.id))
            b = team_board(world, t.id)
            if b in world.teams:
                out.add(world.teams[b].name)
    out.discard(None)
    return out


def fast_match(world, f: dict, watched: set | None = None) -> bool:
    """A match nobody watches, played on the quick model (engine/match/fast.py): only in a world that asks for it
    (meta "fast_sim", the game's own worlds), and then domestic and franchise cricket outside every manager's country
    without a manager's side. Internationals and the managers' own countries are always played in full."""
    if not world.meta.get("fast_sim") or f["source"]["kind"] not in ("domestic", "league"):
        return False
    if any(world.teams[t].manager != "ai" for t in (f["home"], f["away"]) if t in world.teams):
        return False
    return f.get("country") not in (watched if watched is not None else watched_countries(world))


def weather_for(world, f: dict) -> dict:
    """The fixture's weather (engine/weather.py): the same whenever it is asked for, so the forecast before the
    match is what the match plays in."""
    g = V.grounds(world).get(V.ground_for(world, f) or "")
    country = V.country_name((g or {}).get("country") or f.get("country"))
    return WX.draw(world.seed, f["id"], country, f["date"]["week"], f.get("days") or 1)


def play_fixture(world, f: dict, xis: dict, L, center, rec: dict, tac=None, control=None, log=None, bench=None):
    """A fixture played from its XIs (bench: each side's Impact Player substitutes, impact_bench). Pure apart from
    rec, the season's evidence record that play writes into.
    -> (result, draws): draws are the skill values sampled for each player (tools/calibrate_evidence.py)."""
    job, draws, bench = setup_fixture(world, f, xis, L, center, tac, bench)
    res = simulate(job["rng"], job["rules"], job["home"], job["away"], pitch=job["pitch"], rec=rec, tactics=tac, log=log,
                   control=control, weather=job["weather"], wx_key=job["wx_key"], impact=job["impact"])
    return finish_fixture(f, job, res, draws, bench)


def setup_fixture(world, f: dict, xis: dict, L, center, tac=None, bench=None, watched: set | None = None) -> tuple:
    """Everything a fixture's match needs from the world, set up: the job (engine/match/pool.py play: its random
    stream, rules, sides as SimPlayers, pitch, weather, tactics, Impact Player substitutes), the skill values drawn
    for each player, and each side's substitutes. -> (job, draws, bench)"""
    rules = world.rules[f["rules"]]
    fmt = rules["skill_format"]
    family = "multiday" if rules["innings_per_side"] == 2 else fmt
    country = f.get("country")
    vid = V.ground_for(world, f)
    nrng = np.random.default_rng(int(hashlib.sha256(f"{world.seed}|draw|{f['id']}".encode()).hexdigest()[:15], 16))
    bench = {t: [x for x in ids if x not in xis[t]] for t, ids in (bench or {}).items()}
    draws = {x: sample_values(world.players[x], L, fmt, nrng) for t in (f["home"], f["away"])
             for x in list(xis[t]) + bench.get(t, [])}
    for x, vals in draws.items():                  # the rated attributes at ability + form (lifecycle/current.py)
        vals.update(CUR.draw(world, L, world.players[x], fmt, f["comp"], key=f["id"]))

    def sim(p, t, i):
        return SimPlayer(p, with_effort(world, p, t, position_adjusted(p, L, fmt, i + 1, draws[p.id])), center[fmt], i,
                         familiarity(family, "bat", p.nationality, country), familiarity(family, "bowl", p.nationality, country),
                         fmt=fmt, known=estimate_values(p, L, fmt))
    sides = [(t, [sim(world.players[x], t, i) for i, x in enumerate(xis[t])]) for t in (f["home"], f["away"])]
    subs = {t: [sim(world.players[x], t, 6) for x in ids] for t, ids in bench.items() if ids}
    for t, side in sides:                                     # a manager's lineup says which of his keepers keeps
        g = gloves(world, t, fmt, xis[t]) if world.teams[t].manager != "ai" else None
        if g:
            for sp in side:
                sp.keeper = sp.id == g
    if world.lifecycle_config.get("selection_rules"):          # bowler tiers: who bowls how much
        from ..bowler_tiers import tier
        B = world.lifecycle_config["selection_rules"]["bowling"]
        for side in [s for _, s in sides] + list(subs.values()):
            for sp in side:
                sp.tier = tier(world, world.players[sp.id], fmt)
                if sp.tier in ("secondary", "part"):
                    key = "secondary_reluctance" if sp.tier == "secondary" else "part_reluctance"
                    sp.reluct = {True: B[key]["limited"], False: B[key]["test"]}
                elif sp.tier == "front":
                    sp.reluct = {True: 0.0, False: 0.0}
    rng = random.Random(f"{world.seed}|match|{f['id']}")
    pitch = pitch_for(rng, family, country, prof=V.profile(world, vid, family, country) if vid else None)
    wx = weather_for(world, f)
    impact = None
    if subs:
        from ..selection import bat_rating, bowl_rating
        val = {sp.id: (bat_rating(world.players[sp.id], fmt), bowl_rating(world.players[sp.id], fmt))
               for side in [s for _, s in sides] + list(subs.values()) for sp in side}
        impact = {t: (s, val) for t, s in subs.items()}
    job = dict(rng=rng, rules=rules, home=sides[0], away=sides[1], pitch=pitch, tactics=tac, weather=wx,
               wx_key=f"{world.seed}|weather|{f['id']}", impact=impact, log=False, fast=fast_match(world, f, watched))
    return job, draws, bench


def finish_fixture(f: dict, job: dict, res: dict, draws: dict, bench: dict) -> tuple:
    """A played match's result completed (pitch, weather, a knockout tie's super over) and the substitutes who did
    not come on dropped from the draws. job["rng"]: the match's random stream as the match left it."""
    rng, pitch = job["rng"], job["pitch"]
    used = {s["into"] for s in (res.get("impact") or {}).values()}
    for t, ids in bench.items():                    # substitutes who did not come on did not play
        for x in ids:
            if x not in used:
                draws.pop(x, None)
    res["pitch"] = {k: round(v, 3) for k, v in pitch.items()}
    res["weather"] = job["weather"]
    if res["winner"] is None and f["stage"] not in ("League",) and not f["stage"].startswith(("Group", "Test", "ODI", "T20I", "Match")):
        res["tiebreak"] = job["home"][0] if rng.random() < 0.5 else job["away"][0]      # knockout tie: super over coin
    return res, draws


BALL_KEYS = ("inn", "over", "ball", "batter", "non", "bowler", "runs", "extras", "legal", "wkt", "how", "speed", "style",
             "length", "variation", "swing", "seam", "turn", "drama", "shot", "over_eq",
             # added for the commentary (innings._ball_notes, _tally); older rows stop before them
             "bounce", "phase", "lvl", "q", "wq", "loose", "field", "n_out", "fit", "safe", "tire", "late", "shake", "fh",
             "h", "set", "bf", "where", "sc", "bb", "bwk", "tr", "tw", "tgt", "lim")


def keep_balls(world, f: dict, balls: list) -> None:
    """A manager's match keeps its ball-by-ball log (BALL_KEYS rows) for the scorecard's charts, for the season."""
    if not balls or all(world.teams[t].manager == "ai" for t in (f["home"], f["away"])):
        return
    rows = [[round(v, 1) if isinstance(v, float) else v for v in (e.get(k) for k in BALL_KEYS)] for e in balls]
    world.meta.setdefault("ball_logs", {})[f["id"]] = rows


def ball_log(world, fid: str) -> list:
    """A kept ball-by-ball log as event dicts (as the engine logged them), or []."""
    return [dict(zip(BALL_KEYS, r)) for r in world.meta.get("ball_logs", {}).get(fid, [])]


def record_fixture(world, f: dict, d, res: dict, xis: dict, draws: dict, events: list, balls: list | None = None,
                   rec: dict | None = None) -> None:
    """A played fixture goes into the world: result, scorecards, stats, the season's play and evidence, each player's
    current rating in the competition (rec: the match's own evidence record) and, for a manager's match, its
    ball-by-ball log."""
    L = LM.load()
    fmt = world.rules[f["rules"]]["skill_format"]
    sd = world.meta.setdefault("season_draw", {})
    for x, vals in draws.items():                  # for tools/calibrate_evidence.py
        acc = sd.setdefault(x, {}).setdefault(fmt, {})
        for a, val in vals.items():
            s_ = acc.setdefault(a, [0.0, 0])
            s_[0] += val
            s_[1] += 1
    f.pop("live", None)
    f["status"], f["result"], f["xi"] = "played", summary(world, f, res), xis
    f["pitch"] = res["pitch"]
    if res.get("weather"):
        f["weather"] = res["weather"]
    if res.get("tiebreak"):
        f["result"]["tiebreak"] = res["tiebreak"]
        f["result"]["text"] += f" ({world.teams[res['tiebreak']].name} " +             ("go through)" if res["type"] == "abandoned" else "won the super over)")
    world.cards[f["id"]] = res["innings"]
    keep_balls(world, f, balls)
    world.match_log[f["id"]] = log_entry(f, res["innings"], xis)
    add_stats(world, f, res, fmt, xis)
    add_play(world, f, res, fmt, xis, level_of(world, f))
    RK.record(world, f)                            # the team rankings and the WTC
    if f["source"]["kind"] == "icc":
        ICC.on_played(world, f)
    if world.lifecycle_config:                     # the match becomes part of their evidence
        ids = sorted({x for t in (f["home"], f["away"]) for x in xis[t] if world.players[x].state})
        sev = world.meta.get("season_ev", {})
        mm = match_model()
        ev = season_observations({k: sev[k] for k in ids if k in sev}, dict(
            cv2=mm["cv2"], ability_weights=mm["ability_weights"], fatigue=mm.get("fatigue", {}),
            types={k: world.players[k].bowl_type for k in ids}))
        match_update(world, L, ids, ev, current=rec is None,   # with a record, CUR.refresh below covers every id
                     levels=season_levels({k: sev[k] for k in ids if k in sev}))
        if rec is not None:
            mm_ = match_model()
            CUR.refresh(world, L, CUR.after_match(world, L, f, xis, rec, mm_, load_calibration()))
    mine = [t for t in (f["home"], f["away"]) if world.teams[t].manager != "ai"]
    if mine:
        pm = f["result"].get("potm")
        text = f["result"]["text"] + (f". Player of the match: {world.players[pm['id']].name}" if pm else "")
        events.append(Event("match_result", d.season, d.week, data=dict(fixture=f["id"], text=text,
                                                                        scores=[i["text"] for i in f["result"]["innings_summary"]]),
                            actors=[f["home"], f["away"]]))


def _note_managed_xi(world, f: dict, xis: dict) -> None:
    fmt = world.rules[f["rules"]]["skill_format"]
    for t in (f["home"], f["away"]):
        if world.teams[t].manager != "ai":
            world.meta.setdefault("last_xi", {}).setdefault(t, {})[fmt] = list(xis[t])


def play_due(world, d, events: list, skip_live: bool = True) -> tuple:
    """Plays the day's fixtures that are due, in priority order. A captain's match is left to its manager
    (skip_live). -> (fixtures due, fixtures played).
    Each fixture is set up in order and its match started in a worker process when there are several
    (engine/match/pool.py; the last one set up is played here while the workers play the rest); results are
    recorded in the same order. A fixture still waiting on results (a
    placeholder side), with players on another match's bench (who are busy only if they come on), or abandoned
    first has the matches before it recorded, so the world is the same as playing them one by one."""
    now, today = abs_week(d.season, d.week), abs_day(d.season, d.week, d.day)
    games = sorted((f for f in world.fixtures.values() if f["status"] == "scheduled" and w_abs(f["date"]) == now
                    and d_abs(f["date"]) <= today and not (skip_live and f.get("live"))),
                   key=lambda f: (PRIORITY[f["source"]["kind"]], f["id"]))
    if not games:
        return 0, 0
    commit = committed(world, now)
    busy = busy_days(world, today)
    L, center = LM.load(), match_model()["center_log"]
    user_xi = world.meta.setdefault("pending_xi", {})
    parallel = len(games) > 1
    watched = watched_countries(world) if world.meta.get("fast_sim") else set()
    pending: list = []
    played = 0

    def flush():
        nonlocal played
        for i, (f, xis, job, fut, draws, bench, day0) in enumerate(pending):
            if fut is None:                                      # the last one set up: played here meanwhile
                pending[i] = (f, xis, job, POOL.submit(job, False), draws, bench, day0)
        for f, xis, job, fut, draws, bench, day0 in pending:
            res, rec, balls, job["rng"] = POOL.result(fut, job)
            res, draws = finish_fixture(f, job, res, draws, bench)
            xis = with_impact(xis, res)
            for t, s in (res.get("impact") or {}).items():
                busy[s["into"]].update(range(day0, day0 + f["days"]))
            tag_level(rec, level_of(world, f))
            merge_evidence(world.meta.setdefault("season_ev", {}), rec)
            record_fixture(world, f, d, res, xis, draws, events, balls, rec)
            played += 1
        pending.clear()

    for f in games:
        if pending and any(f[s] not in world.teams for s in ("home", "away")):
            flush()                                              # its sides come from results still being played
        if not FX.resolve(world, f):
            if f["date"]["day"] < 7:
                f["date"] = day_of(today + 1)                    # depends on a result later this week
            continue
        V.place(world, f)
        ed = world.leagues.get(f["source"]["id"]) if f["source"]["kind"] == "league" else None
        if pending:
            benched = {x for p in pending for ids in p[5].values() for x in ids}
            if benched and any(p.id in benched for t in (f["home"], f["away"]) for p in SEL.pool(world, t, ed)):
                flush()
        xis = pick_xis(world, f, busy, commit, user_xi.pop(f["id"], {}), ed)
        if min(len(x) for x in xis.values()) < 11:
            flush()
            f["status"], f["result"] = "played", dict(winner=None, type="abandoned", margin="", text="Abandoned (no XI)",
                                                      innings_summary=[])
            if f["source"]["kind"] == "icc":
                ICC.on_played(world, f)
            continue
        day0 = d_abs(f["date"])
        for t in (f["home"], f["away"]):
            for x in xis[t]:
                busy[x].update(range(day0, day0 + f["days"]))
        _note_managed_xi(world, f, xis)
        tac = world.meta.get("pending_tactics", {}).pop(f["id"], None)
        bench = impact_bench(world, f, xis, busy, commit, ed)
        job, draws, bench = setup_fixture(world, f, xis, L, center, tac, bench, watched)
        job["log"] = any(world.teams[t].manager != "ai" for t in (f["home"], f["away"]))
        if pending and pending[-1][3] is None:                   # the one before goes to a worker
            g = pending[-1]
            pending[-1] = g[:3] + (POOL.submit(g[2], parallel),) + g[4:]
        pending.append((f, xis, job, None, draws, bench, day0))
    flush()
    for fid in [k for k in user_xi if world.fixtures.get(k, {}).get("status", "played") == "played"]:
        del user_xi[fid]                                         # orders for matches already gone
    pend = world.meta.get("pending_tactics", {})
    for fid in [k for k in pend if world.fixtures.get(k, {}).get("status", "played") == "played"]:
        del pend[fid]
    return len(games), played


def live_fixture(world):
    """The captain's match in progress, if any (the tick cannot move on past it)."""
    return next((f for f in world.fixtures.values() if f["status"] == "scheduled" and f.get("live")), None)


def start_live(world, f: dict, team: str, d) -> None:
    """Starts a captain's match for the manager's side: its XIs are fixed now (so the day's other games,
    played alongside it, cannot use those players). The match itself runs in engine/match/live.py."""
    if f["status"] != "scheduled" or f.get("live") or team not in (f["home"], f["away"]):
        raise ValueError("this match cannot be started now")
    if not FX.resolve(world, f):
        raise ValueError("this match's teams are not known yet")
    V.place(world, f)
    now, today = abs_week(d.season, d.week), abs_day(d.season, d.week, d.day)
    ed = world.leagues.get(f["source"]["id"]) if f["source"]["kind"] == "league" else None
    xis = pick_xis(world, f, busy_days(world, today), committed(world, now),
                   world.meta.get("pending_xi", {}).pop(f["id"], {}), ed)
    if min(len(x) for x in xis.values()) < 11:
        raise ValueError("not enough players for a full XI")
    _note_managed_xi(world, f, xis)
    f["live"] = dict(team=team, xis=xis, log={}, pos=0,
                     bench=impact_bench(world, f, xis, busy_days(world, today), committed(world, now), ed))


def with_impact(xis: dict, res: dict) -> dict:
    """The sides that played: an Impact Player substitute joins his XI (the player he replaced keeps his match)."""
    if not res.get("impact"):
        return xis
    return {t: list(x) + ([res["impact"][t]["into"]] if t in res["impact"] else []) for t, x in xis.items()}


def merge_evidence(into: dict, rec: dict) -> None:
    """Adds a match's evidence record (player -> format -> counters) into the season's."""
    for pid, by_fmt in rec.items():
        for fmt, ev in by_fmt.items():
            tgt = into.setdefault(pid, {}).setdefault(fmt, dict.fromkeys(ev, 0.0))
            for k, v in ev.items():
                tgt[k] = tgt.get(k, 0.0) + v


def live_runner(world, f: dict, d, lock, events: list):
    """(play, finish) for LiveMatch.start: play runs the match with the captain's hooks and its own evidence
    record; finish records it in the world under lock, like any other match."""
    xis, rec, out = f["live"]["xis"], {}, {}

    def play(captain, sink):
        L, center = LM.load(), match_model()["center_log"]
        res, out["draws"] = play_fixture(world, f, xis, L, center, rec, None, control=captain, log=sink,
                                         bench=f["live"].get("bench"))
        out["balls"] = list(sink)
        return res

    def finish(res):
        with lock:
            tag_level(rec, level_of(world, f))
            merge_evidence(world.meta.setdefault("season_ev", {}), rec)
            record_fixture(world, f, d, res, with_impact(xis, res), out["draws"], events, out.get("balls"), rec)
            world.meta.get("pending_tactics", {}).pop(f["id"], None)
    return play, finish


class MatchSystem:
    name = "matches"
    accepts = ("xi", "squads", "lineup", "tactics")

    def take(self, world, ctx) -> None:
        self._take_decisions(world, ctx)

    def on_week_start(self, world, ctx) -> None:
        if not world.lifecycle_config:
            return
        self.prepare(world, ctx.date)
        self._squad_notices(world, ctx)

    @staticmethod
    def _squad_notices(world, ctx) -> None:
        """One 'squad_needed' per managed national side and competition / tour starting in the next weeks."""
        d = ctx.date
        now = abs_week(d.season, d.week)
        managed = {t.id for t in world.teams.values() if t.manager != "ai" and uses_squads(world, t.id)}
        if not managed:
            return
        sent = world.meta.setdefault("squad_notices", {})
        first: dict = {}
        for f in world.fixtures.values():
            if f["status"] != "scheduled" or not now <= w_abs(f["date"]) < now + SQUAD_NOTICE_WEEKS:
                continue
            for t in (f["home"], f["away"]):
                if t in managed:
                    k = (t, f["source"]["id"], world.rules[f["rules"]]["skill_format"])
                    if k not in first or d_abs(f["date"]) < d_abs(first[k]["date"]):
                        first[k] = f
        for (t, src, fmt), f in sorted(first.items()):
            key = f"{t}|{src}|{fmt}"
            if key in sent:
                continue
            sent[key] = now
            ctx.events.append(Event("squad_needed", d.season, d.week, data=dict(
                team=t, source=src, format=fmt, comp=f["comp"], first=f["date"]), actors=[t]))
        for key in [k for k, v in sent.items() if v < now - 104]:
            del sent[key]

    @staticmethod
    def prepare(world, d) -> None:
        """Fixtures and AI squads for the week of date d (idempotent; also used before a manager picks an XI)."""
        now = abs_week(d.season, d.week)
        if d.week == 1 or not world.meta.get("domestic_season") == d.season:
            world.meta["domestic_season"] = d.season
            if world.org_config and "development" in world.org_config:
                from ..org.development import apply_pending
                apply_pending(world, d.season)                     # clubs added or closed by motion
            for fx in FX.domestic_fixtures(world, d.season):
                world.fixtures.setdefault(fx["id"], fx)
            for fid in [k for k, f in world.fixtures.items() if f["date"]["season"] < d.season - 1]:
                world.fixtures.pop(fid, None)
        if world.meta.get("kept_season") != d.cricket_season:          # scorecards and ball logs last the cricket season
            world.meta["kept_season"] = d.cricket_season

            def old(fid):
                fd = world.fixtures.get(fid, {}).get("date")
                return fd is None or season_of(fd["season"], fd["week"]) < d.cricket_season
            for fid in [k for k in world.cards if old(k)]:
                world.cards.pop(fid, None)
            logs = world.meta.get("ball_logs", {})
            for fid in [k for k in logs if old(k)]:
                del logs[fid]
        FX.sync(world, now, ahead_weeks=3)
        upcoming = defaultdict(set)
        for f in world.fixtures.values():
            if f["status"] == "scheduled" and now <= w_abs(f["date"]) < now + 2:
                for t in (f["home"], f["away"]):
                    upcoming[t].add(world.rules[f["rules"]]["skill_format"])
        refresh_ai_squads(world, now, {t: s for t, s in upcoming.items() if t in world.teams})

    def on_day(self, world, ctx) -> None:
        if not world.lifecycle_config:
            return
        world.meta["match_sim"] = True
        due, played = play_due(world, ctx.date, ctx.events)
        if due:
            ctx.events.append(Event("matches_played", ctx.date.season, ctx.date.week, data=dict(n=played)))

    @staticmethod
    def _take_decisions(world, ctx) -> None:
        mine = defaultdict(set)
        for t in world.teams.values():
            if t.manager != "ai":
                mine[t.manager].add(t.id)
        for manager, orders in sorted(ctx.decisions.items()):
            for team, by_fmt in (orders.get("squads") or {}).items():
                if team not in mine[manager]:
                    continue
                for f, ids in by_fmt.items():
                    ids = [x for x in dict.fromkeys(ids) if x in world.players and any(r.team == team for r in world.registrations_of(x))]
                    if f not in ("t20", "odi", "test"):
                        continue
                    if world.orgs:
                        from ..org.squads import confirm
                        why, _ = confirm(world, team, f, ids)
                        if why:
                            ctx.events.append(Event("squad_set_rejected", ctx.date.season, ctx.date.week,
                                                    data=dict(manager=manager, team=team, format=f, reason=why), actors=[team]))
                            continue
                    elif 11 <= len(ids) <= squad_size(f):
                        world.squads.setdefault(team, {})[f] = ids
                    else:
                        continue
                    ctx.events.append(Event("squad_set", ctx.date.season, ctx.date.week, data=dict(team=team, format=f, n=len(ids))))
            for team, by_fmt in (orders.get("lineup") or {}).items():
                if team in mine[manager]:
                    for f, slots in by_fmt.items():
                        if f in ("t20", "odi", "test"):
                            set_lineup(world, team, f, slots)
            for fid, by_team in (orders.get("xi") or {}).items():
                for team, ids in by_team.items():
                    if team in mine[manager]:
                        world.meta.setdefault("pending_xi", {}).setdefault(fid, {})[team] = list(ids)
            for fid, by_team in (orders.get("tactics") or {}).items():
                for team, t in by_team.items():
                    if team in mine[manager] and isinstance(t, dict):
                        world.meta.setdefault("pending_tactics", {}).setdefault(fid, {})[team] = dict(t)
