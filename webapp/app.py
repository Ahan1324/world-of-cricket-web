"""
Cricket manager: the first playable version (single manager, local).

    python webapp/app.py            -> http://127.0.0.1:8070

One game at a time, in one of several save slots (saves/<name>.json.gz; webapp/saves.py), saved a few seconds after
the last advance (and on shutdown). New games start from the prebuilt starting world (webapp/start_world.py). The clock runs day by day:
"Continue" plays until the manager is needed (his match day, a result, a squad to pick ...). The manager ("user") runs one
team; every other team is run by the AI selectors. Views: portal, squad & XI, training, scouting
(ratings + traditional stats), stats leaders, results / scorecards, competitions & tables,
calendar.
"""
from __future__ import annotations

import atexit
import json
import os
import sys
import threading
import time
from collections import Counter, defaultdict
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

HERE = Path(__file__).resolve().parent
GAME = HERE.parent
sys.path.insert(0, str(GAME))
from engine import fixtures as FX  # noqa: E402
from engine import icc as ICC  # noqa: E402
from engine import rankings as RK  # noqa: E402
from engine import game as G  # noqa: E402
from engine import selection as SEL  # noqa: E402
from engine.lifecycle import training as TRN  # noqa: E402
from engine import venues as V  # noqa: E402
from engine import weather as WX  # noqa: E402
from engine.bowler_tiers import tier as bowl_tier  # noqa: E402
from engine.store import name_matches  # noqa: E402
from engine.dates import abs_day, abs_week, d_abs, day_of, season_of, w_abs, week_of  # noqa: E402
from engine.lifecycle import model as LM  # noqa: E402
from engine.paths import GAME  # noqa: E402  (the bundle's folder when packaged)
from engine.store import encode_world, load_world, world_from_text, write_save  # noqa: E402
from engine.match.live import LiveMatch  # noqa: E402
from engine.match import shot as S  # noqa: E402
from engine.match import data as MD, flow as MF  # noqa: E402
from engine.match.orders import FIELDS  # noqa: E402
from engine.systems import matches as MS  # noqa: E402
from engine.systems.matches import busy_days  # noqa: E402
from engine.market import league_market as LMK  # noqa: E402
from engine.org import influence as INF  # noqa: E402
from engine.org import squads as SQ  # noqa: E402
sys.path.insert(0, str(HERE))
import stats as STATS  # noqa: E402  (one stats engine for every view)
import org_api as ORG  # noqa: E402  (organisation views: board, finances, contracts, market, domestic)
import commentary as COMM  # noqa: E402  (a commentary line per ball)
import saves as SAVES  # noqa: E402  (save slots)
import start_world as SW  # noqa: E402  (the prebuilt starting world)
import team_preview as TP  # noqa: E402  (the start screen's team preview)
import challenges as CHL  # noqa: E402  (daily challenges: catalogue, history)
import challenge_board as BOARD  # noqa: E402  (web: global challenge stats and leaderboards)
import support as SUP  # noqa: E402  (log file, bug reports, update notice)
import ahead as AH  # noqa: E402  (days played ahead while the manager does nothing)
from engine import challenge as ECH  # noqa: E402

HERE = GAME / "webapp"
USER = "user"
VERSION = "Beta 1.0"                              # the release, shown on the launcher
API_VERSION = 13                                  # the page checks this to spot a server still running old code
# The hosted web version (CRICKET_WEB=1, webapp/wsgi.py): daily challenges only, for many players at once. No world or
# saves; each player's history stays in his browser; the day is the player's own (challenges.use_day).
WEB = os.environ.get("CRICKET_WEB", "").strip().lower() in ("1", "true", "yes", "on")
FMTS = ("test", "odi", "t20")
FMT_NAME = {"test": "Test", "odi": "ODI", "t20": "T20"}
BAT_ATTRS = ("ability", "tempo", "defense", "power", "rotation", "vs_pace", "vs_spin", "new_ball")
BOWL_ATTRS = ("attack", "control", "phase_pp", "phase_mid", "phase_death")
app = Flask(__name__, static_folder=str(HERE / "static"), static_url_path="/static")
if WEB:
    app.config["MAX_CONTENT_LENGTH"] = 1_000_000           # a player's history and bug reports are small
LOCK = threading.Lock()
STATE: dict = {"world": None, "slot": SAVES.env_slot()}     # slot: the game being played (None: the start screen)
_LOAD_LOCK = threading.Lock()
PRE: dict = {}                                    # the last game played, loaded in the background at startup


# ── helpers ──────────────────────────────────────────────────────────────────
# The game's worlds play other countries' domestic and franchise cricket on the quick match model
# (engine/match/fast.py, engine/systems/matches.py fast_match); CRICKET_FAST_SIM=0 plays every match in full.
FAST_SIM = os.environ.get("CRICKET_FAST_SIM", "1").strip().lower() not in ("0", "false", "no", "off")


def W():
    w = STATE["world"]
    slot = STATE["slot"]
    if w is None and slot and SAVES.save_file(slot).exists():
        with _LOAD_LOCK:                          # loaded once, also when the startup warm-up and a request race
            w = STATE["world"]
            if w is None:
                w = _load_slot(slot)
                STATE["saved_date"] = dict(w.date.__dict__)
                STATE["world"] = w
    if w is not None and bool(w.meta.get("fast_sim")) != FAST_SIM:
        w.meta["fast_sim"] = FAST_SIM
    return w


def _load_slot(slot):
    """A save slot's world with its edits file. Call with _LOAD_LOCK held."""
    if PRE.get("slot") == slot and PRE.get("world") is not None:
        w = PRE["world"]
    else:
        with IO_LOCK:                             # a save still being written finishes first
            pass
        w = load_world(SAVES.save_file(slot))
        read_edits(w, slot)
    PRE.clear()
    return w


def preload(slot):
    """Loads a slot in the background (the last game played, so Continue on the start screen is quick)."""
    def run():
        with _LOAD_LOCK:
            if STATE["world"] is None and not PRE and SAVES.save_file(slot).exists():
                w = load_world(SAVES.save_file(slot))
                read_edits(w, slot)
                PRE.update(slot=slot, world=w)
    threading.Thread(target=run, daemon=True).start()


def close_game():
    """Puts the game being played away: its pending save written, the day's games and any captain's match stopped
    (the match's log stays in its side file and the save, so it carries on when the slot is opened again)."""
    AHEAD.reset()
    t = BG["thread"]
    if t is not None:
        t.join()
    flush_save()
    with LOCK:
        drop_live()
        STATE.update(world=None, slot=None, saved_date=None, edits_gen=0)
    with IO_LOCK:
        pass
    STATS.forget()


def open_game(slot):
    close_game()
    with _LOAD_LOCK:
        w = _load_slot(slot)
    with LOCK:
        STATE.update(world=w, slot=slot, saved_date=dict(w.date.__dict__), edits_gen=0)
    SAVES.remember(slot)
    SW.drop()


def my_team(w):
    return next((t for t in w.teams.values() if t.manager == USER), None)


def org_brief(w, org):
    if not org:
        return None
    ult = org.get("ultimatum")
    return dict(cash=round(org["cash"]), influence=org["influence"], confidence=org["confidence"],
                ultimatum=ult and day_of(ult["until"] * 7))


def retention_brief(w, t):
    """The manager's open retention window (franchise): for the header chip and the deadline gate."""
    ret = t and LMK.retention_due(w, t.id)
    return ret and dict(league=ret["league"], submitted=ret["submitted"],
                        deadline=ret["deadline"] and dict(week_of(ret["deadline"] - 1), day=7))


def name(w, t):
    return w.teams[t].name if t in w.teams else t


def age(w, p):
    return None if p.birth_year is None else w.date.season - p.birth_year


def role(p):
    if p.keeper and not (p.bowl_type and p.skills.get("t20", {}).get("attack")):
        return "Wicketkeeper"
    if p.bowl_type and p.skills.get("t20", {}).get("attack"):
        bat = max(p.skills[f]["ability"][1] for f in FMTS if "ability" in p.skills.get(f, {}))
        bowl = max(SEL.bowl_rating(p, f, True) for f in FMTS)
        if bat >= 55 and bowl >= 55:
            return "All-rounder"
        return f"{p.bowl_type.title()} bowler" if bowl > bat else "Batter"
    return "Batter"


def comp_name(w, c):
    if c in w.competitions:
        return w.competitions[c].name
    return c


def _prime(p, fmt, comp=None):
    """Batting (ability) and bowling (attack and control, as SEL.bowl_rating) prime and what he is playing at
    (ability + form, SEL's judged): rating-scale numbers for the list views' ratings lens (one ability per format:
    comp is not used)."""
    s = p.skills.get(fmt, {})
    ab = s.get("ability") or []
    bw = [s[a] for a in ("attack", "control") if a in s and SEL.is_bowler(p)]
    mean = lambda i: round(sum(v[i] for v in bw) / len(bw), 1) if bw and all(len(v) > i for v in bw) else None  # noqa: E731
    return dict(bat_prime=ab[4] if len(ab) > 4 else None, bowl_prime=mean(4),
                bat_play=SEL.bat_rating(p, fmt, view="play") if ab else None,
                bowl_play=round(SEL.bowl_rating(p, fmt, view="play"), 1) if bw else None)


def _comp_label(w, comp):
    if comp.startswith("x-"):
        return comp[2:].replace("-", " ").title()
    if comp.startswith("dom-") and comp not in w.competitions:
        board, kind = comp[4:].rsplit("-", 1)
        return f"{board.replace('-', ' ').title()} {dict(fc='first-class', la='List A', t20='T20').get(kind, kind)}"
    return comp_name(w, comp)


def expectations(p):
    """What he is playing at per format (ability + form, which the AI selectors pick on): batting, bowling, and how
    much of each is form (rating points)."""
    out = {}
    for f in FMTS:
        e = (p.selectors or {}).get(f) or {}
        s = p.skills.get(f, {})
        if "ability" not in e:
            continue
        bw = [a for a in ("attack", "control") if a in e and a in s] if SEL.is_bowler(p) else []
        bowl = round(sum(e[a][1] for a in bw) / len(bw)) if bw else None
        out[f] = dict(bat=e["ability"][1], bowl=bowl,
                      bat_form=e["ability"][1] - s["ability"][1] if "ability" in s else None,
                      bowl_form=round(bowl - sum(s[a][1] for a in bw) / len(bw)) if bw else None)
    return out


def player_row(w, p, fmt, regs=None, comp=None):
    """A player in a list; comp: show that competition's own current / prime where he has them."""
    s = p.skills.get(fmt, {})
    teams = [name(w, r.team) for r in (regs if regs is not None else w.registrations_of(p.id))]
    row = dict(id=p.id, name=p.name, age=age(w, p), nat=p.nationality, role=role(p), bowl=p.bowl_type, style=p.bowl_style,
                pos=p.position, fav=p.id in w.meta.get("favourites", []), teams=teams, generated=p.generated, retired=p.retired,
                bat=s.get("ability", [0, 0, 0])[1], bat_conf=s.get("ability", [0, 0, 0])[2], bowl_r=round(SEL.bowl_rating(p, fmt, True)),
                ratings={a: s[a][1] for a in BAT_ATTRS + BOWL_ATTRS if a in s and (a in p.state or a in BAT_ATTRS)},
                conf={a: s[a][2] for a in BAT_ATTRS + BOWL_ATTRS if a in s},
                z={a: (s[a][3] if len(s[a]) > 3 else None) for a in BAT_ATTRS + BOWL_ATTRS if a in s},
                prime={a: (s[a][4] if len(s[a]) > 4 else None) for a in BAT_ATTRS + BOWL_ATTRS if a in s},
                form={a: (s[a][6] if len(s[a]) > 6 else None) for a in BAT_ATTRS + BOWL_ATTRS if a in s},
                training=p.training, relation=p.board_relation, placeholder=p.placeholder, keeper=p.keeper,
                tier=bowl_tier(w, p, fmt))
    row.update(_comp_now(p, fmt, comp))
    return row


def _comp_now(p, fmt, comp):
    """The list chips' numbers: a competition's own when asked for and he has them (bat / bowl_r then follow it)."""
    d = _prime(p, fmt, comp)
    out = {k: v for k, v in d.items() if k not in ("bat_now", "bowl_now")}
    if d.get("bat_now") is not None:
        out["bat"] = d["bat_now"]
    if d.get("bowl_now") is not None:
        out["bowl_r"] = round(d["bowl_now"])
    return out


def hidden_state(w, p, L):
    """
    The numbers the game works with behind each rating (engine/lifecycle/current.py, season.py,
    engine/match/players.py). current: per format, for the skills current.py rates, his ability, his form (with the
    pool behind it: his faded matches W against the anchor K), what he plays at (ability + form), his prime, his
    prime mark, his peak age, his top-level matches and the highest level he has played at. attrs: per attribute the
    career mark's estimate (base, format multipliers, form, SDs now and at the season start), the match engine's
    factor and this season's evidence and draws.
    """
    import math
    import numpy as np
    from engine.lifecycle import current as CUR
    from engine.lifecycle.evidence import season_observations
    from engine.match.data import phase_beta
    from engine.match.sim import model as match_model

    def r(x, k=4):
        return None if x is None or not math.isfinite(x) else round(float(x), k)

    mm = match_model()
    sev = w.meta.get("season_ev", {}).get(p.id)
    ev = season_observations({p.id: sev}, dict(cv2=mm["cv2"], ability_weights=mm["ability_weights"],
                                               fatigue=mm.get("fatigue", {}), types={p.id: p.bowl_type})).get(p.id, {}) if sev else {}
    draws = w.meta.get("season_draw", {}).get(p.id, {})
    bowler = p.bowl_type in ("pace", "spin")
    attrs, eng = {}, {f: {} for f in FMTS}           # eng[f][a]: his value relative to the format's pool centre
    for a, s in p.state.items():
        if a not in L.A:
            continue
        fm, ns = L.fmts(a), L.ns(a)
        d = ns + 1
        M, C = np.array(s["M"], float), LM.unpack_batch(np.array([s["C"]], float), d)[0]
        M0 = np.array(s.get("M0", s["M"]), float)
        C0 = LM.unpack_batch(np.array([s.get("C0", s["C"])], float), d)[0]
        comps = [dict(name=n, mean=r(M[i]), sd=r(math.sqrt(max(C[i, i], 0.0))), start=r(M0[i]),
                      start_sd=r(math.sqrt(max(C0[i, i], 0.0)))) for i, n in enumerate(["base", *fm, "form"])]
        per = {}
        for f in FMTS:
            j = fm.index(f) if f in fm else None
            h = np.zeros(d)
            h[0] = h[d - 1] = 1.0
            if j is not None:
                h[1 + j] = 1.0
            mean, sd = float(h @ M), math.sqrt(max(float(h @ C @ h), 0.0))
            off = L.offset(a, f, f in s.get("late", ()), s.get("n", {}).get(f, 0.0), s.get("speed", {}).get(f, 1.0)) if j is not None else 0.0
            val = mean + off
            cen = mm["center_log"].get(f, {}).get(a)
            row = dict(own=j is not None, mean=r(mean), sd=r(sd), offset=r(off), value=r(val),
                       z=r(float(L.z(a, f, val)), 3), rating=r(float(L.rating(a, f, val)), 1),
                       no_form=r(float(L.rating(a, f, val - M[d - 1])), 1), start=r(float(h @ M0) + off),
                       late=f in s.get("late", ()), n=r((s.get("n") or {}).get(f), 1),
                       speed=r((s.get("speed") or {}).get(f), 3), top=r((s.get("top") or {}).get(f), 3),
                       last=[r(x) for x in (s.get("last") or {}).get(f, [])] or None,
                       evidence=[r(x) for x in ev.get(a, {}).get(f, ())] or None, centre=r(cen))
            dr = (draws.get(f) or {}).get(a)
            if dr and dr[1]:
                row["draws"] = [r(dr[0] / dr[1]), dr[1]]
            if cen is not None:
                eng[f][a] = val - cen
            per[f] = row
        attrs[a] = dict(role=L.role(a), fmts=fm, comps=comps, formats=per, kappa=r(L.A[a].get("kappa")),
                        form_a=r(L.A[a].get("form_a")))
    cur = {}
    C_ = CUR.cfg(L)
    if C_ and p.ratings:
        t = CUR.game_time(w.date)
        age = CUR._age(p, t)
        shift = CUR.peak_shift(C_, p)
        for f, comp in CUR.MAIN.items():
            cs = (p.current or {}).get(f) or {}
            for a, v in ((p.ratings.get(comp) or {}).items()):
                mk, n_ = CUR._mark(p, f, a)
                fm = ((p.selectors.get(f) or {}).get(a) or [v[2], v[0], 0, 0.0])
                P_ = (C_["form"].get(f) or {}).get(a) or {}
                pool = (cs.get("a") or {}).get(a)
                W_ = pool[4] * P_.get("lt", 1.0) ** max(t - cs.get("t", t), 0.0) if pool else 0.0
                pk = CUR._by_kind(C_["peak"], f, a, CUR.kind(p, a))
                rt = lambda x: None if x is None else r(float(L.rating(a, f, x)), 1)  # noqa: E731
                cur.setdefault(f, {})[a] = dict(
                    value=r(v[2]), rating=v[0], form=r(fm[3]), played=r(fm[0]), played_r=fm[1], W=r(W_, 1),
                    K=r(P_.get("K"), 1) if P_.get("K", 999) < CUR.NO_FORM_K else None, prime=r(v[3]), prime_r=v[1],
                    mark=r(mk), mark_r=rt(mk), mark_n=n_, peak=r(pk + shift, 1) if pk is not None else None,
                    opp=r(CUR.opportunities(C_, cs, t), 1), tier=["domestic", "franchise", "international"][cs.get("tier", 0)])
                if a in attrs and f in attrs[a]["formats"] and mm["center_log"].get(f, {}).get(a) is not None:
                    eng[f][a] = fm[0] - mm["center_log"][f][a]   # the engine plays rated skills at ability + form
        cur = dict(by_fmt=cur, age=r(age, 1))
    # what SimPlayer makes of the mean values: part-timers capped, phase skills only beyond attack + control
    for f, l in eng.items():
        if not bowler:
            for a, cap in (("attack", 0.55), ("control", 0.75)):
                if a in l:
                    l[a] = min(l[a], math.log(cap))
        ac = l.get("attack", math.log(0.55)) + l.get("control", math.log(0.7))
        for k, b in zip(("phase_pp", "phase_mid", "phase_death"), phase_beta(f)):
            if k in l:
                l[k] = max(-0.6, min(0.6, l[k] - b * ac))
        for a, v in l.items():
            row = attrs[a]["formats"][f]
            row["engine"] = r(math.exp(v))
            if a not in ("phase_pp", "phase_mid", "phase_death") and row["sd"] is not None:
                row["engine_range"] = [r(math.exp(v - row["sd"])), r(math.exp(v + row["sd"]))]
    return dict(attrs=attrs, current=cur, bowler=bowler, has_evidence=bool(ev))


def agg_stats(w, pid, fmt=None, comp=None, season=None, src="game"):
    """A player's record from the stats engine. fmt: a ratings format (test / odi / t20 -> its whole family),
    a level (test, fc, odi, lista, t20i, t20) or a family; comp: a competition id or name."""
    lv = STATS.SKILL_FAMILY.get(fmt, fmt) if fmt else None
    return STATS.aggregate(STATS.filt(STATS.rows_for(w, pid, src), lv, comp=comp and comp_name(w, comp), season=season))


_BRIEF: dict = {"key": None, "rows": {}}


def career_brief(w, pid, fmt):
    """His whole record in a format (real and game): the line shown beside a player wherever he is picked.
    Kept until the day or the match log changes (the auction room lists hundreds of players on every bid)."""
    key = (id(w), w.date.season, w.date.week, w.date.day, len(w.match_log))
    if _BRIEF["key"] != key:
        _BRIEF.update(key=key, rows={})
    rows = _BRIEF["rows"]
    if (pid, fmt) not in rows:
        a = agg_stats(w, pid, fmt=fmt, src="all")
        rows[(pid, fmt)] = {k: a.get(k) for k in ("m", "runs", "avg", "sr", "hs", "bwk", "bavg", "econ", "best")}
    return rows[(pid, fmt)]


def main_format(p, fmts=FMTS):
    """The format he is best at (by the scouts' batting or bowling rating), for a one-line record."""
    return max(fmts, key=lambda f: max(SEL.bat_rating(p, f, True), SEL.bowl_rating(p, f, True)))


def fixture_view(w, f, me=None):
    r = f.get("result")
    vid = V.ground_for(w, f)
    return dict(id=f["id"], comp=f["comp"], comp_name=comp_name(w, f["comp"]), stage=f["stage"], rules=f["rules"],
                fmt=w.rules[f["rules"]]["skill_format"], country=f.get("country"),
                venue=vid, venue_name=V.grounds(w)[vid]["name"] if vid else None,
                home=f["home"], away=f["away"], home_name=name(w, f["home"]), away_name=name(w, f["away"]),
                date=f["date"], days=f["days"], status=f["status"], source=f["source"],
                result=r and dict(text=r["text"], winner=r["winner"], scores=[dict(team=i["team"], text=i["text"]) for i in r["innings_summary"]],
                                  top_bat=r.get("top_bat") and dict(r["top_bat"], name=w.players[r["top_bat"]["id"]].name),
                                  top_bowl=r.get("top_bowl") and dict(r["top_bowl"], name=w.players[r["top_bowl"]["id"]].name),
                                  potm=r.get("potm") and dict(r["potm"], name=w.players[r["potm"]["id"]].name)),
                mine=me is not None and me in (f["home"], f["away"]))


def fmt_of(w, f):
    return w.rules[f["rules"]]["skill_format"]


def result_letter(f, team):
    r = f.get("result") or {}
    if r.get("type") == "abandoned":
        return "A"
    if r.get("winner") is None:
        return "D" if r.get("type") == "draw" else "T"
    return "W" if r["winner"] == team else "L"


def team_form(w, team, n=5, fmt=None):
    """Last n results, newest first: [{r: W/L/D/T/A, fixture, opp, text}]."""
    fx = [f for f in w.fixtures.values() if f["status"] == "played" and team in (f["home"], f["away"])
          and (fmt is None or fmt_of(w, f) == fmt)]
    fx.sort(key=lambda f: (-d_abs(f["date"]), f["id"]))
    return [dict(r=result_letter(f, team), fixture=f["id"], opp=name(w, f["away"] if f["home"] == team else f["home"]),
                 text=f["result"]["text"], fmt=fmt_of(w, f)) for f in fx[:n]]


def head_to_head(w, a, b, fmt=None):
    out = Counter()
    for f in w.fixtures.values():
        if f["status"] == "played" and {f["home"], f["away"]} == {a, b} and (fmt is None or fmt_of(w, f) == fmt):
            out[result_letter(f, a)] += 1
    return dict(won=out["W"], lost=out["L"], drawn=out["D"] + out["T"], played=sum(out.values()))


def key_players(w, team, fmt, n=3):
    """The side's best players in its latest XI for this format (else its pool)."""
    last = None
    for f in w.fixtures.values():
        if f["status"] == "played" and (f.get("xi") or {}).get(team) and fmt_of(w, f) == fmt:
            if last is None or d_abs(f["date"]) > d_abs(last["date"]):
                last = f
    ps = [w.players[x] for x in last["xi"][team]] if last else SEL.pool(w, team)
    ps = sorted(ps, key=lambda p: -max(SEL.bat_rating(p, fmt, True), SEL.bowl_rating(p, fmt, True)))[:n]
    return [dict(id=p.id, name=p.name, role=role(p), bat=round(SEL.bat_rating(p, fmt, True)), bowl=round(SEL.bowl_rating(p, fmt, True)),
                 rec=career_brief(w, p.id, fmt)) for p in ps]


def family_of(w, f):
    rules = w.rules[f["rules"]]
    return "multiday" if rules["innings_per_side"] == 2 else rules["skill_format"]


def rounded(p):
    return {k: round(v, 3) for k, v in p.items()}


def match_conditions(w, f):
    """Actual pitch once played; before that the middle of the ground's range (no hidden information). Both with the
    range a pitch there can be (match/data.py pitch_range), how it is expected to play through the match
    (pitch_course), the ground (its data and works) and its country's typical profile to compare."""
    family = family_of(w, f)
    vid = V.ground_for(w, f)
    g = V.grounds(w).get(vid or "")
    country = (g or {}).get("country") or f.get("country")
    prof = V.profile(w, vid, family, f.get("country")) if vid else None       # as matches.setup_fixture draws it
    rules = w.rules[f["rules"]]
    limited = rules["innings_per_side"] == 1
    base = dict(country=country, venue=vid, venue_name=g and g["name"], works=bool(g and g["works"]), limited=limited,
                balls=V.seed().get(vid or "", {}).get("balls", {}).get(family, 0),
                country_profile=rounded(V.country_profile(family, country)),
                range={k: [round(lo, 3), round(hi, 3)] for k, (lo, hi) in MD.pitch_range(family, f.get("country"), prof).items()})
    if f.get("pitch"):
        r = f.get("result") or {}
        return dict(kind="actual", **base, **f["pitch"], course=pitch_course(f["pitch"], fmt_of(w, f), rules),
                    weather=WX.report(f.get("weather"), limited, True, r.get("rain"), r.get("type") == "abandoned"))
    mid = MD.pitch_centre(family, f.get("country"), prof)
    return dict(kind="typical", **base, **rounded(mid), course=pitch_course(mid, fmt_of(w, f), rules),
                weather=WX.report(MS.weather_for(w, f), limited, False))


def preview(w, f, me):
    """What a manager wants to know before a match: opponent form, head to head, threats, conditions."""
    fmt = fmt_of(w, f)
    opp = f["away"] if f["home"] == me else f["home"]
    if opp not in w.teams or me not in w.teams:
        return dict(conditions=match_conditions(w, f), format=fmt)
    return dict(format=fmt, opp=opp, opp_name=name(w, opp), home=f["home"] == me,
                form=team_form(w, me, 5, fmt), opp_form=team_form(w, opp, 5, fmt),
                h2h=head_to_head(w, me, opp, fmt), threats=key_players(w, opp, fmt), conditions=match_conditions(w, f))


def next_brief(w, me):
    nxt = G.next_match(w, USER)
    if nxt is None:
        return None
    opp = nxt["away"] if nxt["home"] == me.id else nxt["home"]
    return dict(id=nxt["id"], opp=opp, opp_name=name(w, opp), home=nxt["home"] == me.id, comp_name=comp_name(w, nxt["comp"]),
                stage=nxt["stage"], date=nxt["date"], format=fmt_of(w, nxt), days=d_abs(nxt["date"]) - d_abs(w.date.__dict__))


def team_leaders(w, team, season, fmt=None):
    """The team's top run scorers and wicket takers in its own matches this season (all competitions of one format)."""
    runs, wkts, m = Counter(), Counter(), Counter()
    for fid, f in w.fixtures.items():
        if f["status"] != "played" or season_of(f["date"]["season"], f["date"]["week"]) != season or team not in (f["home"], f["away"]):
            continue
        if fmt is not None and fmt_of(w, f) != fmt:
            continue
        for x in (f.get("xi") or {}).get(team, []):
            m[x] += 1
        for inn in w.cards.get(fid, []):
            if inn["team"] == team:
                for b in inn["batting"]:
                    runs[b["id"]] += b["runs"]
            else:
                for b in inn["bowling"]:
                    wkts[b["id"]] += b["wkts"]

    def row(pid, v):
        a = agg_stats(w, pid, fmt=fmt, season=season)
        return dict(id=pid, name=w.players[pid].name, v=v, m=m[pid], avg=a.get("avg"), sr=a.get("sr"), bavg=a.get("bavg"), econ=a.get("econ"))
    return dict(runs=[row(k, v) for k, v in runs.most_common(3) if v],
                wkts=[row(k, v) for k, v in wkts.most_common(3) if v])


def availability(w, me):
    """Who is away this week (club sides lose players to national duty and franchise leagues)."""
    if me.kind == "national":
        return []
    commit = SEL.committed(w, abs_week(w.date.season, w.date.week))
    regs = defaultdict(list)
    for r in w.registrations:
        regs[r.player].append(r)
    out = []
    for p in SEL.pool(w, me.id):
        c = commit.get(p.id)
        if c == "national" or (c == "franchise" and me.kind != "franchise"):
            t = next((r.team for r in regs[p.id] if r.kind == c and r.team != me.id), None)
            out.append(dict(id=p.id, name=p.name, role=role(p), why=f"with {name(w, t)}" if t else c))
    return out


EDIT_META = ("lineups", "favourites", "squad_due", "squad_drafts", "inbox", "inbox_seq", "queued_orders",
             "training_manual", "training_auto")
_SOON: dict = {"timer": None, "full": False}
_SOON_LOCK = threading.Lock()
IO_LOCK = threading.Lock()                       # one save file write at a time, in the order they were encoded
SAVE_IDLE = 6.0                                  # seconds without a click before the day's full save is written


def save_soon(delay: float = 3.0, full: bool = True):
    """Debounced autosave, written a few seconds after the last change. full=False: the change only touches the
    sections in the edits file (lineups, squads, training, favourites, queued orders, the market rooms), so while the
    world is still on the day of its last full save only that small file is written."""
    with _SOON_LOCK:
        _SOON["full"] = _SOON["full"] or full
        if _SOON["timer"] is not None:
            _SOON["timer"].cancel()
        _SOON["timer"] = threading.Timer(delay, _save_due)
        _SOON["timer"].daemon = True
        _SOON["timer"].start()


def _save_due():
    with _SOON_LOCK:
        full, _SOON["full"] = _SOON["full"], False
    job = None
    with LOCK:
        w = STATE["world"]
        if w is None:
            return
        if full or w.date.__dict__ != STATE.get("saved_date"):
            job = _encode_save(w)
        else:
            write_edits(w)
    if job:
        _finish_save(job)


def flush_save():
    """A save still waiting for the clicks to stop is written now (the server is shutting down)."""
    with _SOON_LOCK:
        t, _SOON["timer"] = _SOON["timer"], None
    if t is not None:
        t.cancel()
        _save_due()
    with IO_LOCK:
        pass


atexit.register(flush_save)


def _encode_save(w):
    """The world as the save's JSON (seconds). Call with LOCK held; _finish_save then writes it without the lock,
    so the next click does not wait for the compression and the disk."""
    sync_live(w)
    text = encode_world(w)
    AHEAD.encoded(text, AHEAD.ver)
    STATE["saved_date"] = dict(w.date.__dict__)
    t = my_team(w)
    meta = dict(team=t and t.id, team_name=t and t.name, kind=t and t.kind, date=dict(w.date.__dict__), seed=w.seed)
    IO_LOCK.acquire()
    return text, STATE.get("edits_gen", 0), STATE["slot"], meta


def _finish_save(job, locked: bool = False):
    """Writes an encoded save to its slot (the one it was encoded for, even if another game is open by now)."""
    text, gen, slot, meta = job
    try:
        write_save(text, SAVES.save_file(slot))
        SAVES.write_meta(slot, meta)
    finally:
        IO_LOCK.release()
    if locked:
        _drop_edits(gen, slot)
        return
    with LOCK:
        _drop_edits(gen, slot)


def _drop_edits(gen, slot):
    if STATE["slot"] == slot and STATE.get("edits_gen", 0) == gen:   # the edits file is folded in (unless written since)
        try:
            SAVES.side_file(slot, "edits").unlink()
        except OSError:
            pass


def _write_save(w):
    """The whole world, written before returning. Call with LOCK held."""
    _finish_save(_encode_save(w), locked=True)


def save(background: bool = False, then=None):
    """Autosave. In the background after a captain's match, so the result returns at once; the lock keeps the next
    change waiting only while the world is encoded. then: run once the save is on disk."""
    w = STATE["world"]
    if not background:
        _write_save(w)
        return

    def run():
        with LOCK:
            if STATE["world"] is not w:          # the game was put away (and saved) in the meantime
                return
            job = _encode_save(w)
        _finish_save(job)
        if then:
            then()
    threading.Thread(target=run, daemon=True).start()


def write_edits(w):
    """The manager's small edits since the last full save, as a side file of the sections they touch (KBs, not the
    whole world). Call with LOCK held, with the world still on the day of that save."""
    STATE["edits_gen"] = STATE.get("edits_gen", 0) + 1
    d = dict(date=w.date.__dict__, meta={k: w.meta[k] for k in EDIT_META if k in w.meta}, squads=w.squads,
             market=w.market, training={k: p.training for k, p in w.players.items() if p.training},
             bat_position={k: p.bat_position for k, p in w.players.items() if p.bat_position})
    f = SAVES.side_file(STATE["slot"], "edits")
    tmp = f.with_name(f.name + ".tmp")
    try:
        tmp.write_text(json.dumps(d, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, f)
    except OSError:
        _write_save(w)


def read_edits(w, slot):
    """Puts a just-loaded world's edits file (written on top of that save) back into it."""
    try:
        d = json.loads(SAVES.side_file(slot, "edits").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if d.get("date") != w.date.__dict__:
        return
    for k in EDIT_META:
        if k in d["meta"]:
            w.meta[k] = d["meta"][k]
        else:
            w.meta.pop(k, None)
    w.squads, w.market = d["squads"], d["market"]
    pos = d.get("bat_position")
    for k, p in w.players.items():
        p.training = d["training"].get(k)
        if pos is not None:
            p.bat_position = pos.get(k)


# ── routes ───────────────────────────────────────────────────────────────────
from werkzeug.exceptions import HTTPException  # noqa: E402


@app.errorhandler(Exception)
def crashed(e):
    """An error behind a request: its traceback to the log, a JSON answer the page can show (not Flask's HTML)."""
    if isinstance(e, HTTPException):
        return e
    import traceback
    print(f"error in {request.method} {request.path}", file=sys.stderr)
    traceback.print_exc()
    return jsonify(error=f"{type(e).__name__}: {e}", crash=True), 500


WEB_ROUTES = {"index", "static", "status", "challenges_list", "challenge_start", "live_get", "live_cmd", "live_pick",
              "live_aggr", "live_orders", "live_player", "live_balls", "live_h2h", "about", "bug_report", "update_check",
              "challenge_global", "challenge_name"}


AHEAD_FREE = {"advance", "save_now", "static"}      # POSTs that leave the world as it is (or see to the copy themselves)


def _changes_world() -> bool:
    return request.method not in ("GET", "HEAD", "OPTIONS") and request.endpoint not in AHEAD_FREE


@app.before_request
def ahead_watch():
    """Days played ahead (webapp/ahead.py) wait while the page is busy, and anything that may change the world
    throws away a copy made before it (a run being handed over becomes the world first)."""
    if WEB:
        return None
    AHEAD.request_started()
    if _changes_world():
        AHEAD.bump()
    return None


@app.teardown_request
def ahead_done(_exc=None):
    if WEB:
        return
    if _changes_world():
        AHEAD.bump()
    AHEAD.request_ended()


@app.before_request
def web_only():
    """The web version answers the challenge screens only, and only for challenge matches."""
    if not WEB:
        return None
    CHL.use_day(request.headers.get("X-Local-Date"))
    if request.endpoint not in WEB_ROUTES:
        return jsonify(error="not available in the web version"), 404
    if request.endpoint.startswith("live_") and request.endpoint != "live_player":
        body = request.get_json(silent=True) if request.method == "POST" else None
        fid = request.args.get("fixture") or (body or {}).get("fixture")
        if not str(fid or "").startswith("ch-"):
            return jsonify(error="no such match"), 404
    return None


@app.route("/")
def index():
    return send_from_directory(HERE / "static", "index.html")


@app.route("/api/status")
def status():
    if WEB:
        return jsonify(game=False, web=True, api=API_VERSION, version=VERSION, share=CHL.config().get("share") or {})
    w = W()
    if w is None:
        return jsonify(game=False, api=API_VERSION, version=VERSION)
    t = my_team(w)
    org = w.orgs.get(t.id) if t else None
    return jsonify(game=True, version=VERSION, slot=STATE["slot"], date=w.date.__dict__, team=t and dict(id=t.id, name=t.name, kind=t.kind,
                                                                     competitions=t.competitions),
                   next=t and next_brief(w, t), inbox_n=inbox_n(w), api=API_VERSION,
                   live=(MS.live_fixture(w) or {}).get("id"), squad_due=squad_due(w),
                   org=org_brief(w, org), retention=retention_brief(w, t),
                   room=(LMK.live_room(w) or {}).get("id"), pending=len(ORG.pending_list(w)) if org else 0,
                   trades=ORG.trade_brief(w, t))


@app.route("/api/teams")
def teams():
    """The start screen's teams by category and group (data/start/teams.json). Asking for them also starts loading
    the starting world, so it is ready when a team is picked."""
    seed = request.args.get("seed", SW.DEFAULT_SEED, type=int)
    SW.warm(seed)
    TP.warm()
    cat = SW.catalog()
    if cat is None:                              # never built: the first starting world writes it
        t = SW._POOL["thread"]
        if t is not None:
            t.join()
        cat = SW.catalog() or []
    return jsonify(teams=cat, start=SW.status(seed))


@app.route("/api/team_preview")
def team_preview():
    """A team before a career with it starts (team_preview.py), read from the warmed starting world."""
    seed = request.args.get("seed", SW.DEFAULT_SEED, type=int)
    tid = request.args.get("team", "")
    SW.warm(seed)
    w = SW._POOL["world"] if SW._POOL["seed"] == seed else None
    if w is None:
        return jsonify(loading=True, start=SW.status(seed))
    if tid not in w.teams:
        return jsonify(error="unknown team"), 404
    grp = next((t["group"] for t in SW.catalog() or [] if t["id"] == tid), None)
    return jsonify(TP.preview(w, tid, role, grp))


@app.route("/api/start_state")
def start_state():
    return jsonify(start=SW.status(request.args.get("seed", SW.DEFAULT_SEED, type=int)))


@app.route("/api/saves")
def saves_list():
    return jsonify(saves=SAVES.listing(), active=STATE["slot"] if STATE["world"] is not None else None,
                   last=SAVES.last(), dir=str(SAVES.SAVES))


@app.route("/api/load", methods=["POST"])
def load_game():
    slot = (request.get_json(force=True) or {}).get("slot")
    if not slot or not SAVES.save_file(slot).exists():
        return jsonify(error="No such save."), 404
    if STATE["slot"] != slot or STATE["world"] is None:
        open_game(slot)
    return status()


@app.route("/api/saves/delete", methods=["POST"])
def saves_delete():
    slot = (request.get_json(force=True) or {}).get("slot")
    if slot == STATE["slot"] and STATE["world"] is not None:
        return jsonify(error="That game is open: load another one first."), 409
    if not slot or not SAVES.save_file(slot).exists():
        return jsonify(error="No such save."), 404
    with _LOAD_LOCK:
        if PRE.get("slot") == slot:
            PRE.clear()
    SAVES.delete(slot)
    return jsonify(saves=SAVES.listing())


@app.route("/api/saves/copy", methods=["POST"])
def saves_copy():
    """Save as: the open game written to a new slot, which becomes the one being played (the old slot stays as it
    was at its last save)."""
    name = (request.get_json(force=True) or {}).get("name") or ""
    if W() is None:
        return jsonify(error="No game is open."), 409
    t = BG["thread"]
    if t is not None:
        t.join()
    flush_save()
    with LOCK:
        if MS.live_fixture(STATE["world"]) is not None:
            return jsonify(error="Finish your captain's match first."), 409
        slot = SAVES.new_slot(name or STATE["slot"])
        STATE["slot"] = slot
        _write_save(STATE["world"])
    SAVES.remember(slot)
    return jsonify(slot=slot, saves=SAVES.listing())


@app.route("/api/quit", methods=["POST"])
def quit_game():
    """Save & quit: the pending save written, then the server stops (the desktop app has no window of its own)."""
    def run():
        close_game()
        os._exit(0)
    threading.Timer(0.3, run).start()            # the page gets its answer first
    return jsonify(ok=True)


@app.route("/api/new", methods=["POST"])
def new_game():
    body = request.get_json(force=True)
    seed = int(body.get("seed") or SW.DEFAULT_SEED)
    cat = SW.catalog()
    if cat is not None and body["team"] not in {t["id"] for t in cat}:
        return jsonify(error="unknown team"), 400
    close_game()
    w = SW.take(seed)                             # the prebuilt starting world (seconds; minutes if it must be built)
    if body["team"] not in w.teams:
        return jsonify(error="unknown team"), 400
    slot = SAVES.new_slot(body.get("name") or w.teams[body["team"]].name)
    with LOCK:
        w.teams[body["team"]].manager = USER
        w.meta["inbox"] = []
        ev = G.prepare(w)
        inbox(w, ev)
        note_squads(w, ev)
        STATE.update(world=w, slot=slot, saved_date=None, edits_gen=0)
        save(background=True)                     # the first save is written while the manager looks around
    SAVES.remember(slot)
    return status()


def inbox(w, events):
    me = my_team(w)
    ids = {p.id for p in SEL.pool(w, me.id)} if me else set()
    box = w.meta.setdefault("inbox", [])
    for e in events:
        if G.is_news(w, USER, e, ids):
            w.meta["inbox_seq"] = w.meta.get("inbox_seq", len(box)) + 1      # never shrinks: the page counts unread from it
            text = e.data.get("text") or describe(w, e)
            box.append(dict(kind=e.kind, season=e.season, week=e.week, day=e.day, text=text,
                            data={k: v for k, v in e.data.items() if k in ("fixture", "id", "cycle_start", "format", "league", "player")}))
    del box[:-300]


def describe(w, e):
    d = e.data
    k = e.kind
    if k == "season_review":
        s = d.get("season", e.season)
        return f"Season {s}-{(s + 1) % 100:02d} review: {d['retired']} players retired, {d['debutants']} debutants join the domestic game."
    if k == "ftp_published":
        return f"The Future Tours Programme {d['cycle_start']}-{d['cycle_start'] + 3} is published: {d['tours']} tours."
    if k == "player_retired":
        return f"{d['name']} has retired (aged {d['age']})."
    if k == "player_retired_format":
        what = {"test": "Test", "odi": "ODI" if d["scope"] == "intl" else "one-day", "t20": "T20I" if d["scope"] == "intl" else "T20"}[d["format"]]
        if d["scope"] == "intl":
            return f"{d['name']} retires from {what} cricket for his country (aged {d['age']})."
        return f"{d['name']} retires from {what if d['format'] != 'test' else 'first-class'} cricket (aged {d['age']})."
    if k == "player_mulls_retirement":
        why = {"age": "feels his age", "opportunity": "has lost his place", "workload": "wants to manage his workload",
               "money": "is drawn to franchise cricket", "relation": "has fallen out with the board",
               "high": "wants to go out on a high"}.get(d["reason"], d["reason"])
        what = {"test": "Test", "odi": "ODI", "t20": "T20I"}[d["format"]]
        return f"{d['name']} is thinking of retiring from {what} cricket: he {why}. The board can try to change his mind."
    if k == "retire_talk":
        what = {"test": "Test", "odi": "ODI", "t20": "T20I"}[d["format"]]
        how = {"pay_rise": "a better central contract", "rest": "a workload deal", "place": "a promised place",
               "talk": "a talk", "let_go": None}[d["answer"]]
        if how is None:
            return f"The board lets {d['name']} decide on his {what} future alone{': ' + d['note'] if d.get('note') else ''}."
        return f"The board tries to keep {d['name']} in {what} cricket with {how} ({d['note']})."
    if k == "player_franchise_only":
        return f"{w.players[e.actors[0]].name} quits international cricket: {d['reason']}."
    if k in ("tour_start", "icc_event_start"):
        return f"{d['name']} begins."
    if k == "league_start":
        return f"{comp_name(w, d['id'].rsplit('-', 1)[0])} {d['id'].rsplit('-', 1)[1]} begins."
    if k == "squad_needed":
        return f"Pick your {d['format'].upper()} squad: {comp_name(w, d['comp'])} starts soon."
    if k == "squad_set":
        return f"{d['format'].upper()} squad of {d['n']} confirmed."
    if k == "training_set":
        p = w.players[e.actors[0]]
        f = d["focus"] or {}
        if "position" in f:
            n = f["position"]
            return f"{p.name} now training to {'open' if n == 1 else f'bat at {n}'}." if n else \
                f"{p.name} no longer training in a batting position."
        what = f.get('attribute') or (f.get('format') or '').upper() or 'general'
        return f"{p.name} back on the coaches' training: {what}." if f.get("auto") else f"{p.name} now training: {what}."
    if k == "franchise_signings":
        return f"{comp_name(w, d['league'])}: franchises signed {d['n']} players for the coming edition."
    if k == "noc_decisions":
        return f"NOC decisions for {d['id']}: " + ", ".join(f"{v} {s}" for s, v in d.items() if s != "id")
    return ORG.describe(w, e) or k


@app.route("/api/portal")
def portal():
    w = W()
    me = my_team(w)
    now = abs_week(w.date.season, w.date.week)
    fx = [f for f in w.fixtures.values() if me.id in (f["home"], f["away"])]
    upcoming = sorted((f for f in fx if f["status"] == "scheduled"), key=lambda f: d_abs(f["date"]))[:8]
    recent = sorted((f for f in fx if f["status"] == "played"), key=lambda f: -d_abs(f["date"]))[:8]
    tables = []
    for sid in sorted({f["source"]["id"] for f in fx if f["source"]["kind"] in ("league", "domestic")
                       and season_of(f["date"]["season"], f["date"]["week"]) == w.date.cricket_season}):
        tab = FX.standings(w, sid)
        pos = next((i + 1 for i, r in enumerate(tab) if r["team"] == me.id), None)
        f0 = next(f for f in fx if f["source"]["id"] == sid)
        rows = [dict(pos=i + 1, team=r["team"], name=name(w, r["team"]), p=r["p"], w=r["w"], l=r["l"], pts=r["pts"], nrr=r["nrr"])
                for i, r in enumerate(tab)]
        near = [r for r in rows if r["pos"] <= 4 or (pos and abs(r["pos"] - pos) <= 1)]
        tables.append(dict(source=sid, name=f"{comp_name(w, f0['comp'])} {f0['date']['season']}", position=pos, of=len(tab),
                           pts=next((r["pts"] for r in tab if r["team"] == me.id), 0), rows=near))
    nxt_tour = None
    if me.kind == "national":
        for ftp in w.ftp.get("cycles", {}).values():
            for t in sorted(ftp["tours"], key=lambda t: w_abs(t["start"])):
                if me.id in t["teams"] and w_abs(t["start"]) + t["weeks"] > now:
                    nxt_tour = dict(name=t["name"], start=t["start"], weeks=t["weeks"],
                                    series=[dict(format=s["format"], matches=s["matches"]) for s in t["series"]])
                    break
            if nxt_tour:
                break
    squads = []
    if SEL.uses_squads(w, me.id):                      # national side: the squads it has to pick soon
        seen = set()
        for f in upcoming:
            k = (f["source"]["id"], fmt_of(w, f))
            if k in seen:
                continue
            seen.add(k)
            squads.append(dict(format=k[1], comp_name=comp_name(w, f["comp"]), first=f["date"],
                               days=d_abs(f["date"]) - d_abs(w.date.__dict__), n=len(w.squads.get(me.id, {}).get(k[1]) or [])))
    return jsonify(date=w.date.__dict__, team=dict(id=me.id, name=me.name, kind=me.kind),
                   upcoming=[fixture_view(w, f, me.id) for f in upcoming], recent=[fixture_view(w, f, me.id) for f in recent],
                   tables=tables, next_tour=nxt_tour, inbox=list(reversed(w.meta.get("inbox", [])[-40:])),
                   by_format={fmt: dict(form=team_form(w, me.id, 6, fmt), leaders=team_leaders(w, me.id, w.date.cricket_season, fmt),
                                        record=Counter(result_letter(f, me.id) for f in fx if f["status"] == "played"
                                                       and season_of(f["date"]["season"], f["date"]["week"]) == w.date.cricket_season
                                                       and fmt_of(w, f) == fmt))
                              for fmt in FMTS},
                   away=availability(w, me), squads=squads, next=next_brief(w, me))


def bat_positions(p, fmt: str) -> dict:
    """Where he bats and what each place in the order is worth to him (engine/selection.py slot_parts): his share of
    innings by position group (open, three, middle, lower, tail; None with no habit yet), and per slot 1-11 his
    familiarity and style fit in form points (z x the display's points per SD, the same at every rating)."""
    per = LM.load().per_sd
    parts = [SEL.slot_parts(p, fmt, s) for s in range(1, 12)]
    h = SEL.history(p, fmt)
    return dict(hist=[round(x, 3) for x in h] if h else None,
                fam=[round(per * fz) for _, fz, _ in parts], style=[round(per * sz) for _, _, sz in parts])


def lineup_view(w, f, team):
    """A match's lineup editor: the saved slots (or a default from the AI's XI), who would actually play
    (empty / unavailable slots filled by role), and every candidate with availability and his fit for each role at
    each slot (fit[role][slot - 1]; the gloves are applied by the page)."""
    fmt = w.rules[f["rules"]]["skill_format"]
    ed = w.leagues.get(f["source"]["id"]) if f["source"]["kind"] == "league" else None
    commit = SEL.committed(w, w_abs(f["date"]))
    busy = busy_days(w, d_abs(f["date"]))
    slots = SEL.lineup(w, team, fmt)
    if not slots:
        ai = SEL.choose_xi(w, f, team, fmt, busy, commit, w.meta.get("last_xi", {}).get(team, {}).get(fmt), ed)
        slots = SEL.default_lineup([w.players[x] for x in ai], fmt)
    playing = SEL.choose_xi(w, f, team, fmt, busy, commit, None, ed, slots=slots)
    pool = SEL.pool(w, team, ed)
    if SEL.uses_squads(w, team):                       # national side: its squad for this format
        keep = set(w.squads.get(team, {}).get(fmt) or []) | {sl["id"] for sl in slots} | set(playing)
        pool = [x for x in pool if x.id in keep]
    regs = defaultdict(list)
    for r in w.registrations:
        regs[r.player].append(r)
    cands = []
    for x in pool:
        row = player_row(w, x, fmt, regs[x.id], f["comp"])
        why = SEL.unavailable(w, f, team, busy, commit, x.id)
        if why == "international duty":
            nat = next((r.team for r in regs[x.id] if r.kind == "national"), None)
            why = f"with {name(w, nat)}" if nat else why
        elif why == "franchise league":
            fr = next((r.team for r in regs[x.id] if r.kind == "franchise" and w.leagues.get(f"{r.competition}-{w.date.season}")), None)
            why = f"at {name(w, fr)}" if fr else why
        row["unavailable"] = why
        row["fit"] = {r: [round(SEL.role_score(x, fmt, r, s), 1) for s in range(1, 12)] for r in SEL.ROLES}
        row["bp"] = bat_positions(x, fmt)
        row["rec"] = career_brief(w, x.id, fmt)
        cands.append(row)
    return dict(format=fmt, slots=slots, playing=playing, candidates=cands)


def card_view(w, card: dict) -> dict:
    """An innings scorecard so far, with names. A figure a real card lacks (a challenge's innings before it began)
    is None and shows blank."""
    def who(pid):
        return w.players[pid].name

    def n(v):
        return "" if v is None else v
    return dict(team=name(w, card["team"]), runs=card["runs"], wkts=card["wkts"], overs=overs_of(card["balls"]), balls=card["balls"],
                declared=card.get("declared", False),
                batting=[dict(id=b["id"], name=who(b["id"]), runs=b["runs"], balls=n(b["balls"]), fours=n(b["fours"]), sixes=n(b["sixes"]),
                              out=b["out"], how=b["how"] or "", cvap=b.get("cvap")) for b in card["batting"]],
                bowling=[dict(id=b["id"], name=who(b["id"]), overs=overs_of(b["balls"]), balls=n(b["balls"]), runs=b["runs"], wkts=b["wkts"],
                              maidens=n(b["maidens"]), wides=b.get("wides", 0), noballs=b.get("noballs", 0), cvap=b.get("cvap"))
                         for b in card["bowling"]],
                fow=[dict(runs=x["runs"], wkts=x["wkts"], name=who(x["id"])) for x in card["fow"]])


def overs_of(balls: int | None) -> str:
    if balls is None:
        return ""
    return f"{balls // 6}" + (f".{balls % 6}" if balls % 6 else "")


def player_mini(w, pid):
    p = w.players[pid]
    return dict(id=pid, name=p.name, style=p.bowl_style, role=role(p))


class _Names(dict):
    """Player id -> name, looked up in the world as needed."""
    def __init__(self, w):
        super().__init__()
        self.w = w

    def __missing__(self, pid):
        p = self.w.players.get(pid)
        return p.name if p else None

    def get(self, pid, default=None):
        v = self[pid]
        return default if v is None else v


def keepers(w, f) -> frozenset:
    """The wicketkeepers in a fixture's XIs (for 'caught behind')."""
    xis = f.get("xi") or (f.get("live") or {}).get("xis") or {}
    return frozenset(p for xi in xis.values() for p in xi if w.players.get(p) and w.players[p].keeper)


def commentary(w, f, e: dict, extra: tuple | None = None) -> str:
    return COMM.line(e, _Names(w), keepers(w, f), fmt_of(w, f), extra)


FEEDS: dict = {}                 # fixture id -> (world, source, commentary.Reader): each ball of a match is read once
FEED_LOCK = threading.Lock()


def match_feed(w, f, balls: list, src) -> list:
    """commentary.feed of a match's balls so far. src is what holds them (the LiveMatch, or "log" for a played
    match's ball log): a running match reads only the balls bowled since the last call, not the whole match."""
    with FEED_LOCK:
        ent = FEEDS.get(f["id"])
        if ent is None or ent[0] is not w or ent[1] != src or len(ent[2].out) > len(balls):
            while len(FEEDS) >= 4 and f["id"] not in FEEDS:
                FEEDS.pop(next(iter(FEEDS)))
            ent = FEEDS[f["id"]] = (w, src, COMM.Reader(_Names(w), keepers(w, f), fmt_of(w, f)))
        return list(ent[2].read(balls))


def ball_rows(w, f, full: list, since: int, src) -> dict:
    """The deliveries from number `since` on, as /api/live/balls lists them (from 0 when `since` is past the end:
    the match was rebuilt after a restart)."""
    since = since if 0 <= since <= len(full) else 0
    comm = match_feed(w, f, full, src)
    return dict(since=since, n=len(full),
                balls=[[e["inn"], e["over"], e["ball"], e["batter"], e.get("non"), e["bowler"], e["runs"], e["extras"],
                        int(e["legal"]), int(e["wkt"]), e["how"], c[1], e.get("drama"), c[0], c[2]]
                       for e, c in zip(full[since:], comm[since:])])


def _since(src) -> int | None:
    """The page's count of balls it holds, sent with each match request so the reply carries the new ones."""
    try:
        return int(src["since"])
    except (KeyError, TypeError, ValueError):
        return None


DRAMA = {"beaten": "beaten", "mistimed": "mistimed", "edge": "edged, safe", "pads": "struck on the pad", "lbw shout": "lbw shout",
         "no man's land": "in the air, safe", "dropped": "dropped", "missed stumping": "stumping missed", "not given": "plumb, not given",
         "missed run out": "run out missed"}
DRAMA_MARK = {1: "!", 2: "!!", 3: "!!!"}                 # shot.MOMENT_TIER


def ball_text(w, e: dict) -> str:
    who = f"{w.players[e['bowler']].name} to {w.players[e['batter']].name}"
    if e["wkt"]:
        res = f"OUT, {e['how']}"
    elif not e["legal"]:
        res = f"{e['how']}" + (f" {e['extras']}" if e.get("extras") else "")
    elif e.get("extras") and not e.get("runs"):
        res = f"{e['extras']} bye" + ("s" if e["extras"] > 1 else "")
    else:
        res = {4: "FOUR", 6: "SIX"}.get(e["runs"], str(e["runs"]))
    if e.get("drama"):
        res += f" ({DRAMA.get(e['drama'], e['drama'])})"
    return f"{e['over']}.{e['ball']} {who}, {res}"


@app.route("/api/today")
def today():
    """The manager's games today (with lineup editors, or the captain's match in progress) and his next fixture."""
    w = W()
    me = my_team(w)
    out = []
    for f in G.todays_matches(w, USER):
        FX.resolve(w, f)
        game = dict(fixture=fixture_view(w, f, me.id), preview=preview(w, f, me.id), format=fmt_of(w, f), captain=True)
        if f.get("live"):
            game["live"] = True
        else:
            game.update(lineup_view(w, f, me.id))
        out.append(game)
    nxt = G.next_match(w, USER)
    if nxt is not None:
        FX.resolve(w, nxt)
    return jsonify(date=w.date.__dict__, games=out, next=nxt and fixture_view(w, nxt, me.id),
                   next_preview=nxt and preview(w, nxt, me.id),
                   days_to_next=nxt and d_abs(nxt["date"]) - d_abs(w.date.__dict__), roles=list(SEL.ROLES))


# ── the captain's match ──────────────────────────────────────────────────────
LIVE: dict = {}                  # fixture id -> LiveMatch, running in its own thread (engine/match/live.py)
BG = {"thread": None}            # the day's other games, played alongside the captain's match


def drop_live():
    for lv in LIVE.values():
        lv.abort()
    LIVE.clear()


def sync_live(w):
    """The running matches' logs into their fixtures, so a save can rebuild them."""
    for fid, lv in LIVE.items():
        f = w.fixtures.get(fid) if w is not None else None
        if f and f.get("live"):
            f["live"]["log"], f["live"]["pos"] = lv.saved(), lv.pos


def write_live(fid, lv):
    """The match's log to its small side file. A full save (seconds, and it stalls every thread) waits for the
    end of the match; the side file is enough to rebuild the match after a restart."""
    import json
    if str(fid).startswith("ch-") or not STATE["slot"]:      # a challenge is not part of a save
        return
    try:
        SAVES.side_file(STATE["slot"], "live").write_text(json.dumps(dict(fixture=fid, log=lv.saved(), pos=lv.pos)),
                                                          encoding="utf-8")
    except OSError:
        pass


def read_live(fid):
    import json
    try:
        d = json.loads(SAVES.side_file(STATE["slot"], "live").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if d.get("fixture") == fid else None


def _profile(w, pid, fmt):
    p = w.players[pid]
    row = player_row(w, p, fmt)
    car = agg_stats(w, pid, fmt=fmt, src="all")
    return dict(id=pid, name=p.name, role=row["role"], style=p.bowl_style, bat_hand=p.bat_hand, age=row["age"],
                bat=row["bat"], bat_conf=row["bat_conf"], bowl_r=row["bowl_r"], keeper=p.keeper,
                **{k: row[k] for k in ("bat_prime", "bowl_prime")},
                bat_ratings={a: row["ratings"][a] for a in BAT_ATTRS if a in row["ratings"]},
                bowl_ratings={a: row["ratings"][a] for a in BOWL_ATTRS if a in row["ratings"]},
                conf=row["conf"],
                career={k: car.get(k) for k in ("m", "inns", "runs", "avg", "sr", "hs", "hundreds", "fifties",
                                                "bwk", "bavg", "econ", "bsr", "best")})


def live_profiles(w, f) -> dict:
    fmt = fmt_of(w, f)
    return {x: _profile(w, x, fmt) for xi in f["live"]["xis"].values() for x in xi}


def live_match(w, f, profiles: bool = True) -> LiveMatch:
    """The running match of a live fixture; after a restart it is rebuilt from the fixture's saved log.
    Call with LOCK held. profiles=False leaves the players' career lines to be filled in later."""
    lv = LIVE.get(f["id"])
    if lv is not None:
        return lv
    live = f["live"]
    side = read_live(f["id"])
    if side and side.get("pos", 0) >= live.get("pos", 0):
        live["log"], live["pos"] = side["log"], side["pos"]
    lv = LiveMatch(live["team"], live.get("log"), live.get("pos", 0))
    lv.profiles = live_profiles(w, f) if profiles else {}
    events: list = []
    play, finish = MS.live_runner(w, f, w.date, LOCK, events)

    live_file = SAVES.side_file(STATE["slot"], "live")      # the match's log between full saves

    def drop_side_file():
        try:
            live_file.unlink()
        except OSError:
            pass

    def finished(res):
        finish(res)
        with LOCK:
            inbox(w, events)
        save(background=True, then=drop_side_file)     # the page shows the result now, not after the save
    lv.start(play, finished)
    LIVE[f["id"]] = lv
    return lv


def _chip(e) -> str:
    if e["wkt"]:
        return "W"
    if not e["legal"]:
        tag = "wd" if e["how"] == "wide" else "nb"
        n = e.get("extras", 1) + e.get("runs", 0)
        return tag if n <= 1 else f"{n}{tag}"
    if e.get("extras"):
        return f"{e['extras']}b"
    return ("·" if not e["runs"] else str(e["runs"])) + (DRAMA_MARK[S.MOMENT_TIER.get(e["drama"], 1)] if e.get("drama") else "")


def live_view(w, f, lv: LiveMatch, since: int | None = None) -> dict:
    """Everything the match screen shows. Reads only the match's snapshot, the cached profiles and names
    (no stats queries), so it never waits for the day's other games. since: the balls the page holds; the reply
    then carries the ones after them ("log", as /api/live/balls), so a ball takes one round trip."""
    s = lv.snapshot()
    P = lv.profiles

    def nm(pid):
        return P[pid]["name"] if pid in P else w.players[pid].name
    final = w.cards.get(f["id"]) if f["status"] == "played" else None
    src = dict(enumerate(final, 1)) if final else s["cards"]
    cards = [dict(card_view(w, c), n=k, team_id=c["team"], extras=c["extras"]) for k, c in sorted(src.items())]
    if s["multi"] and not final:               # an innings over with wickets in hand was declared (the snapshot predates the flag)
        for c in cards:
            if c["n"] < s["cur"]["inn"] and c["wkts"] < 10:
                c["declared"] = True
    cur = next((c for c in cards if c["n"] == s["cur"]["inn"]), None)
    bat_row = {b["id"]: b for b in cur["batting"]} if cur else {}
    bowl_row = {b["id"]: b for b in cur["bowling"]} if cur else {}
    def faced(x):
        k = s["faced"].get(x)
        return k and dict(key=k, name=FIELDS[k][0], desc=FIELDS[k][1])
    crease = [dict(P.get(x, {}), id=x, name=nm(x), now=bat_row.get(x), striker=x == s["striker"], aggr=s["aggr"].get(x, 5),
                   frozen=s.get("frozen_of", {}).get(x, s["frozen"]),
                   proj=s["proj"].get(x), field=faced(x), settled=s["settled"].get(x), tempo_lvl=s["tempo"].get(x),
                   threat=s["threat"].get(x),
                   farm=s["farm"] == x) for x in s["at_crease"]]

    def option(pid):
        return dict(P.get(pid, {}), id=pid, name=nm(pid), now=bowl_row.get(pid), stamina=s["stamina"].get(pid))
    bowler = s["bowler"] and option(s["bowler"])
    CHOICE = {"toss": {"bat": "Bat first", "bowl": "Bowl first"},
              "follow_on": {"enforce": "Enforce the follow-on", "bat": "Bat again"}}
    q = s["waiting"]
    if q and q["kind"] in CHOICE:
        waiting = dict(q, options=[dict(id=x, name=CHOICE[q["kind"]].get(x, x)) for x in q["options"]])
    else:
        waiting = q and dict(q, options=[option(x) for x in q["options"]])
    with lv.cond:
        full = list(lv.balls)
    fd = dict(zip(map(id, full), match_feed(w, f, full, lv)))   # each ball in its match
    over = [dict(chip=_chip(e), text=ball_text(w, e), before=fd[id(e)][0], comm=fd[id(e)][1], after=fd[id(e)][2])
            if id(e) in fd else dict(chip=_chip(e), text=ball_text(w, e), comm=commentary(w, f, e)) for e in s["this_over"]]
    last_over = [_chip(e) for e in s["last_over"]]
    chase = None
    if s["target"] and cur and s["limit"]:
        need, left = s["target"] - cur["runs"], s["limit"] - cur["balls"]
        chase = dict(need=need, balls=left, rate=round(6 * need / left, 2) if left > 0 else None)
    elif s["target"] and cur:
        chase = dict(need=s["target"] - cur["runs"], balls=None, rate=None)
    days = None
    if s["multi"] and s["clock"]:
        b, D, S = s["clock"]["balls"], s["day_balls"], s["session_balls"]
        tot = {}
        for c in cards:
            tot[c["team_id"]] = tot.get(c["team_id"], 0) + c["runs"]
        lead = None
        if cur and len(cards) >= 2:
            other = next(t for t in (f["home"], f["away"]) if t != cur["team_id"])
            lead = dict(team=cur["team"], runs=tot.get(cur["team_id"], 0) - tot.get(other, 0))
        days = dict(day=min(b // D + 1, s["clock"]["max"] // D), of=s["clock"]["max"] // D,
                    # whole overs: an over that ran past a session's or day's time leaves the rest a ball or two short
                    session=("Morning", "Afternoon", "Evening")[(b % D) // S], overs_left_today=-(-(D - b % D) // 6),
                    overs_left=max(0, -(-(s["clock"]["max"] - b) // 6)), brk=s["break_label"], lead=lead,
                    ball_age=round(s["ball_age"] / 6, 1), new_ball_due=s["new_ball_due"], newball_req=s["newball_req"],
                    declare_req=s["declare_req"], can_declare=s.get("can_declare", False), lost=round(s["clock"].get("lost", 0) / 6),
                    weather=WX.words(s["weather"]["days"][min(b // D, len(s["weather"]["days"]) - 1)]) if s.get("weather") else None)
    toss = s["toss"] and f"{name(w, s['toss'][0])} won the toss and chose to {s['toss'][1]}"
    played = f["status"] == "played"
    hub = s["hub"] and dict(s["hub"])
    if hub and hub["kind"] == "innings" and cards and s["bat_team"]:
        if s["multi"]:
            hub["next"] = f"{name(w, s['bat_team'])} bat next"
        else:
            ov = s["limit"] // s["bpo"] if s["limit"] else None
            hub["next"] = f"{name(w, s['bat_team'])} need {cards[0]['runs'] + 1} to win" + (f" from {ov} overs" if ov else "")
    r = f.get("result") or {}
    wx = WX.report(s.get("weather"), not s["multi"], played, r.get("rain"), r.get("type") == "abandoned")
    fields = s["fields"] and dict(s["fields"], name=nm(s["fields"]["bowler"]),
                                  batter_name=nm(s["fields"]["batter"]) if s["fields"]["batter"] else None)
    view = dict(fixture=CHL.fixture_view(w.challenge, f) if f.get("challenge") else fixture_view(w, f, s["team"]), format=fmt_of(w, f), team=s["team"], mode=s["mode"], auto=s.get("auto", False),
                done=s["done"] or played, error=s["error"], restoring=s["restoring"],
                bat_team=s["bat_team"], bowl_team=s["bowl_team"], innings=cards, current=s["cur"],
                over=over, crease=crease, bowler=bowler, waiting=waiting, chase=chase,
                change_options=[option(x) for x in s["eligible_next"]],
                between=s["between"], upcoming_over=s["upcoming"][1] + 1 if s["between"] else s["cur"]["over"] + 2,
                next_bowler=s["next_bowler"] and option(s["next_bowler"]),
                xis=xi_view(w, (f.get("live") or {}).get("xis") or f.get("xi") or {}, P),
                team_names={t: name(w, t) for t in (f["home"], f["away"])}, ball=s["ball"], n_out=s["n_out"],
                result=f["result"]["text"] if played and f.get("result") else None, multi=s["multi"], days=days, toss=toss,
                hub=hub, pitch=pitch_report(s["pitch"], wx, pitch_course(s["pitch"], fmt_of(w, f), w.rules[f["rules"]]),
                                            not s["multi"]), rain_notes=s.get("rain_notes") or [], last_over=last_over, frozen=s["frozen"], fields=fields, stamina=s["stamina"],
                pos=s["pos"], my_bat=s["bat_team"] == s["team"], my_bowl=s["bowl_team"] == s["team"], review=False)
    view["winner"] = (f.get("result") or {}).get("winner") if played else None
    if f.get("challenge"):
        view["challenge"] = challenge_view(w.challenge, f)
    if since is not None:
        view["log"] = ball_rows(w, f, full, since, lv)
    return view


def review_view(w, f) -> dict:
    """A played match on the match screen (scorecards, charts, ball by ball), as live_view lays it out."""
    me = my_team(w)
    final = w.cards.get(f["id"]) or []
    cards = [dict(card_view(w, c), n=k, team_id=c["team"], extras=c["extras"]) for k, c in enumerate(final, 1)]
    rules = w.rules[f["rules"]]
    xis = f.get("xi") or {}
    r = f.get("result") or {}
    wx = WX.report(f.get("weather"), rules["innings_per_side"] == 1, True, r.get("rain"), r.get("type") == "abandoned")
    return dict(fixture=fixture_view(w, f, me and me.id), format=fmt_of(w, f), team=me and me.id, mode="pause",
                done=True, error=None, restoring=False, bat_team=None, bowl_team=None, innings=cards,
                current=dict(inn=len(cards), over=0), over=[], crease=[], bowler=None, waiting=None, chase=None, change_options=[],
                between=False, upcoming_over=0, next_bowler=None,
                xis=xi_view(w, xis), ball=None, n_out=None,
                team_names={t: name(w, t) for t in (f["home"], f["away"])}, result=r.get("text"),
                multi=rules["innings_per_side"] == 2, days=None, toss=None, hub=None,
                pitch=pitch_report(f.get("pitch"), wx, pitch_course(f.get("pitch"), fmt_of(w, f), rules),
                                   rules["innings_per_side"] == 1), rain_notes=rain_lines(wx),
                last_over=[], frozen=True, fields=None, stamina={}, pos=len(MS.ball_log(w, f["id"])), my_bat=False,
                my_bowl=False, review=True)


def xi_view(w, xis: dict, profiles: dict | None = None) -> dict:
    """Both XIs in batting order for the match screen: name, role, keeper, batting hand."""
    P = profiles or {}

    def row(x):
        if x in P:
            p = P[x]
            return dict(id=x, name=p["name"], role=p.get("role"), keeper=p.get("keeper"), bat_hand=p.get("bat_hand"))
        p = w.players[x]
        return dict(id=x, name=p.name, keeper=p.keeper, bat_hand=p.bat_hand)
    return {t: [row(x) for x in ids] for t, ids in xis.items()}


def rain_lines(rows) -> list:
    """What the weather did to a played match, in words (the rows of weather.report with time lost)."""
    rows = rows or []
    return [(f"Day {r['day']}: " if len(rows) > 1 else "") + r["rain"] for r in rows if r["level"] in ("lost", "light", "washout")]


def pitch_values(p, limited=False):
    """(seam, spin, scoring) of a pitch, % against an average one. The new-ball help and wear count only in
    multi-day cricket, where the engine uses them."""
    pct = lambda x: round(100 * (x - 1))
    nb, ws = (1.0, 1.0) if limited else (p.get("new_ball_pace", 1.0), p.get("wear_spin", 1.0))
    return (pct(p["pace_wkt"] * nb ** 0.5), pct(p["spin_wkt"] * ws ** 0.5), pct((p["pace_econ"] + p["spin_econ"]) / 2))


def pitch_course(p, fmt, rules):
    """How a pitch is expected to play through the match (match/flow.py pitch_course), before the weather:
    {rows: [{label, seam, spin, scoring}], words}."""
    if not p:
        return None
    multi = rules["innings_per_side"] == 2
    stages = MF.pitch_course(fmt, p, (rules.get("days") or 5) if multi else None)
    rows = [dict(zip(("label", "seam", "spin", "scoring"), (lab, *pitch_values(q, not multi)))) for lab, q in stages]
    a, z = rows[0], rows[-1]
    sg = lambda v: f"{'+' if v > 0 else ''}{v}%"
    words = [f"{k.capitalize()} {sg(a[k])} on {('day 1' if multi else 'the new ball')}, {sg(z[k])} by {('the last day' if multi else 'the death')}"
             for k in ("seam", "spin", "scoring") if abs(z[k] - a[k]) >= 3]
    if multi:
        words.append("Hot, sunny days dry it out faster; rain and cloud freshen it for the quicks")
    else:
        words.append("Plays the same in both innings; cloud and humid air add swing with the new ball")
    return dict(rows=rows, words=words)


def pitch_report(p, weather=None, course=None, limited=False):
    """The pitch in words and percentages against an average one (1.0 factors), with the weather day by day and
    how it is expected to play through the match."""
    if not p:
        return None
    pace, spin, runs = pitch_values(p, limited)
    rows = [dict(k="Seam and swing", v=pace), dict(k="Spin", v=spin), dict(k="Scoring", v=runs)]
    if pace >= 6 and pace >= spin:
        word = "A green pitch: the quicks will enjoy the new ball"
    elif spin >= 6:
        word = "A dry pitch: the spinners will come into it, more so as it wears"
    elif runs >= 4 and pace < 3 and spin < 3:
        word = "A flat pitch: one for the batters"
    elif runs <= -4:
        word = "A slow, low pitch: runs will be hard work"
    else:
        word = "A good, even pitch: something for everyone"
    return dict(summary=word, rows=rows, weather=weather, course=course)


def _live(args):
    """(world, fixture, running match) for a request naming a fixture; the match is rebuilt if needed."""
    fid = args.get("fixture")
    if str(fid).startswith("ch-"):                     # a challenge: its own stand-in world, no save
        if fid in CH_LIVE:
            CH_SEEN[fid] = time.time()
        return CH_LIVE.get(fid) or (None, None, None)
    w = W()
    f = w.fixtures.get(fid) if w else None
    lv = LIVE.get(fid)
    if f is None or (lv is None and not f.get("live")):
        return w, f, None
    if lv is None:
        with LOCK:
            lv = live_match(w, f)
    return w, f, lv


@app.route("/api/live/start", methods=["POST"])
def live_start():
    """Plays today's match as captain (any format): {"fixture": id}. The match starts at once; the other games of
    the day are played alongside it in a background thread."""
    body = request.get_json(force=True) or {}
    with LOCK:
        w = W()
        me = my_team(w)
        f = w.fixtures.get(body.get("fixture"))
        if f is None or f["id"] not in {x["id"] for x in G.todays_matches(w, USER)}:
            return jsonify(error="only today's match can be played as captain"), 400
        if me.id not in (f["home"], f["away"]):
            return jsonify(error="not your fixture"), 400
        try:
            MS.start_live(w, f, me.id, w.date)
        except ValueError as e:
            return jsonify(error=str(e)), 400
        lv = live_match(w, f, profiles=False)
        d = w.date

        def others():                          # career lines for the match screen first, then the day's other games
            with LOCK:
                lv.profiles = live_profiles(w, f)
                ev: list = []
                MS.play_due(w, d, ev)
                inbox(w, ev)
                job = _encode_save(w)          # once, so a restart can find the match (its log is in the side file)
            _finish_save(job)
        BG["thread"] = threading.Thread(target=others, daemon=True, name="other-games")
        BG["thread"].start()
    write_live(f["id"], lv)
    return jsonify(live_view(w, f, lv, _since(body)))


@app.route("/api/live")
def live_get():
    w, f, lv = _live(request.args)
    if lv is None:
        if f is not None and f["status"] == "played":
            return jsonify(review_view(w, f))
        return jsonify(error="no captain's match"), 404
    return jsonify(live_view(w, f, lv, _since(request.args)))


@app.route("/api/live/cmd", methods=["POST"])
def live_cmd():
    """{"fixture", "cmd": "ball" | "over" | "sim" | "auto" | "pause" | "declare" | "newball" | "continue"}. "over" (and "sim")
    plays to the end of the over, stopping at a wicket; "auto" plays the over with the AI making the manager's calls (autoplay);
    declare / newball toggle a request taken at the end of the over."""
    body = request.get_json(force=True) or {}
    w, f, lv = _live(body)
    if lv is None:
        return jsonify(error="no captain's match"), 404
    try:
        lv.command(body.get("cmd"))
    except ValueError as e:
        return jsonify(error=str(e)), 400
    if body.get("cmd") in ("ball", "over", "sim", "auto", "continue"):
        lv.settle()                    # reply with the ball (or over) just bowled, not the state before it
    write_live(f["id"], lv)
    return jsonify(live_view(w, f, lv, _since(body)))


@app.route("/api/live/pick", methods=["POST"])
def live_pick():
    """{"fixture", "kind": "bowler" | "batter", "id"}: the answer to the open question, or the bowler for the next over."""
    body = request.get_json(force=True) or {}
    w, f, lv = _live(body)
    if lv is None:
        return jsonify(error="no captain's match"), 404
    try:
        lv.pick(body.get("kind"), body.get("id"))
    except ValueError as e:
        return jsonify(error=str(e)), 400
    lv.settle(1.0)
    write_live(f["id"], lv)
    return jsonify(live_view(w, f, lv, _since(body)))


@app.route("/api/live/aggr", methods=["POST"])
def live_aggr():
    """{"fixture", "batter", "value": 1..10}"""
    body = request.get_json(force=True) or {}
    w, f, lv = _live(body)
    if lv is None:
        return jsonify(error="no captain's match"), 404
    try:
        lv.set_aggr(body["batter"], int(body["value"]))
    except (KeyError, TypeError, ValueError):
        return jsonify(error="aggression is 1-10 for a batter"), 400
    write_live(f["id"], lv)
    return jsonify(ok=True)


@app.route("/api/live/orders", methods=["POST"])
def live_orders():
    """{"fixture", "freeze": bool, "batter"?} (one batter's aggression, without a batter every one's), {"fixture", "farm": batter id | null} (his set batter keeps the strike) or
    {"fixture", "bowler", "field", "batter"?}: from the next ball (with a batter, for him only; without, for every
    batter)."""
    body = request.get_json(force=True) or {}
    w, f, lv = _live(body)
    if lv is None:
        return jsonify(error="no captain's match"), 404
    try:
        if "freeze" in body:
            lv.set_freeze(bool(body["freeze"]), body.get("batter") or None)
        if "farm" in body:
            lv.set_farm(body["farm"] or None)
        if "field" in body:
            lv.set_field(body.get("bowler"), body["field"], body.get("batter"))
    except ValueError as e:
        return jsonify(error=str(e)), 400
    write_live(f["id"], lv)
    return jsonify(live_view(w, f, lv, _since(body)))


@app.route("/api/live/player/<pid>")
def live_player(pid):
    """A player's profile for the match screen: ratings and career in each format."""
    for cw, _, _ in list(CH_LIVE.values()):             # a challenge's players carry their profiles as they were
        snap = cw.challenge["players"].get(pid)
        if snap and snap.get("profile"):
            return jsonify(id=pid, name=snap["name"], by_format=snap["profile"])
    if WEB:
        return jsonify(error="unknown player"), 404
    w = W()
    if w is None or pid not in w.players:
        return jsonify(error="unknown player"), 404
    with LOCK:
        out = {fmt: _profile(w, pid, fmt) for fmt in FMTS}
    return jsonify(id=pid, name=w.players[pid].name, by_format=out)


@app.route("/api/live/balls")
def live_balls():
    """The match's deliveries from number `since` on, for the match screen's charts and ball by ball:
    [inn, over, ball, batter, non-striker, bowler, runs off the bat, extras, legal, wicket, how, commentary,
    moment, side comments before the ball, side comments after it]."""
    w, f, lv = _live(request.args)
    since = request.args.get("since", 0, type=int)
    if lv is None:
        if f is None or f["status"] != "played":
            return jsonify(error="no captain's match"), 404
        return jsonify(ball_rows(w, f, MS.ball_log(w, f["id"]), since, "log"))
    with lv.cond:
        full = list(lv.balls)
    return jsonify(ball_rows(w, f, full, since, lv))


# ── challenges: a real match taken up at a chosen moment (engine/challenge.py), outside any save ─────────────────
CH_LIVE: dict = {}               # attempt's fixture id -> (stand-in world, fixture, LiveMatch)
CH_KEEP = 3                      # finished or abandoned attempts kept on hand (their screens stay open)
CH_SEEN: dict = {}               # fixture id -> when its screen last asked for it
CH_OWNER: dict = {}              # web: fixture id -> the player's address
CH_LOCK = threading.Lock()
WEB_MAX = int(os.environ.get("CRICKET_WEB_MAX_MATCHES", 300))      # matches held at once on the web server
WEB_PER_PLAYER = 2               # a player's attempts held at once (his older ones close)
WEB_IDLE = 40 * 60               # seconds without a look before an attempt in progress is closed
WEB_IDLE_DONE = 10 * 60          # the same for a finished one


def _ch_drop(fid):
    ent = CH_LIVE.pop(fid, None)
    CH_SEEN.pop(fid, None)
    CH_OWNER.pop(fid, None)
    if ent:
        ent[2].abort()


def _ch_room(who: str) -> bool:
    """Web: closes idle attempts and this player's oldest beyond WEB_PER_PLAYER; False when the server is full."""
    now = time.time()
    for fid, (_, f, lv) in list(CH_LIVE.items()):
        if now - CH_SEEN.get(fid, now) > (WEB_IDLE_DONE if lv.done or lv.error else WEB_IDLE):
            _ch_drop(fid)
    mine = [fid for fid in CH_LIVE if CH_OWNER.get(fid) == who]
    for fid in mine[:max(0, len(mine) - WEB_PER_PLAYER + 1)]:
        _ch_drop(fid)
    return len(CH_LIVE) < WEB_MAX


def _who() -> str:
    """The player's address (Render's proxy puts it first in X-Forwarded-For)."""
    return (request.headers.get("X-Forwarded-For") or request.remote_addr or "").split(",")[0].strip()


def challenge_view(ch: dict, f: dict) -> dict:
    """The challenge on the match screen: what it is, the side, the goal and, at the end, how it went."""
    c = f["challenge"]
    side = ch["sides"][c["side"]]
    return dict(id=ch["id"], title=ch["title"], subtitle=ch.get("subtitle"), side=c["side"],
                side_name=ch["team_names"][c["side"]], goal=side.get("goal"), stars=side.get("stars"),
                outcome=c.get("outcome"), card=c.get("card"), attempt=c.get("attempt"), share=CHL.config().get("share") or {})


@app.route("/api/challenges", methods=["GET", "POST"])
def challenges_list():
    """The launcher's Challenges: today's, the catalogue, the user's record and his latest attempts. The web version
    keeps the history in the player's browser, which posts it: {"history": [attempt, ...]}."""
    if WEB:
        body = request.get_json(silent=True) or {}
        rows = [r for r in (body.get("history") or [])[-2000:] if isinstance(r, dict)]
    else:
        rows = CHL.history()
    summ = CHL.summary(rows)
    cat = CHL.catalog()
    tid = CHL.today_id()
    order = sorted(cat.values(), key=lambda c: (c.get("daily") or "", c["id"]))
    coming = [c["daily"] for c in order if CHL.status(c) == "upcoming"]
    if not CHL.unlocked():                             # a future day's challenge stays hidden until its day
        order = [c for c in order if CHL.status(c) != "upcoming"]
    recent = [{k: v for k, v in r.items() if k not in ("log", "innings")} for r in rows][::-1][:40]
    out = dict(today=tid and CHL.brief(cat[tid], summ["by"]), all=[CHL.brief(c, summ["by"]) for c in order],
               summary={k: v for k, v in summ.items() if k != "by"}, recent=recent, next_daily=coming[0] if coming else None,
               share=CHL.config().get("share") or {}, date=CHL.today().isoformat(), unlocked=CHL.unlocked(), board=WEB)
    if WEB and tid:
        me = BOARD.player_id(request.headers.get("X-Player"))
        g = BOARD.challenge(cat[tid], me)
        out["today_global"] = dict(players=g["players"], attempts=g["attempts"], me=g["me"],
                                   sides={t: dict(name=v["name"], win_pct=v["win_pct"]) for t, v in g["sides"].items()})
    return jsonify(out)


@app.route("/api/challenges/global")
def challenge_global():
    """Web: a challenge's global stats and leaderboard (?id=), or the overall leaderboard (no id), with the
    player's own place (X-Player) and name."""
    if not WEB:
        return jsonify(error="global stats are on the web version"), 404
    me = BOARD.player_id(request.headers.get("X-Player"))
    cat = CHL.catalog()
    cid = request.args.get("id")
    out = dict(name=BOARD.name_of(me), player=me)
    if not cid:
        shown = {k for k, c in cat.items() if CHL.unlocked() or CHL.status(c) != "upcoming"}
        out.update(BOARD.overall(me, shown), kind="overall")
        return jsonify(out)
    ch = cat.get(cid)
    if ch is None or (CHL.status(ch) == "upcoming" and not CHL.unlocked()):
        return jsonify(error="unknown challenge"), 404
    out.update(BOARD.challenge(ch, me), kind="challenge", id=cid, title=ch["title"], subtitle=ch.get("subtitle"),
               daily=ch.get("daily"), status=CHL.status(ch))
    return jsonify(out)


@app.route("/api/challenges/name", methods=["POST"])
def challenge_name():
    """Web: {"name"}: the name the player shows on the leaderboards."""
    if not WEB:
        return jsonify(error="global stats are on the web version"), 404
    me = BOARD.player_id(request.headers.get("X-Player"))
    if not me:
        return jsonify(error="this browser has no player id"), 400
    try:
        return jsonify(name=BOARD.set_name(me, (request.get_json(silent=True) or {}).get("name")))
    except ValueError as e:
        return jsonify(error=str(e)), 400


@app.route("/api/challenge/start", methods=["POST"])
def challenge_start():
    """{"id", "side", "replace"?}: a new attempt with a fresh seed, played on the match screen (/api/live?fixture=<its
    id>). replace: the attempt being restarted, closed unfinished (not recorded)."""
    import secrets
    body = request.get_json(force=True) or {}
    ch = CHL.catalog().get(body.get("id"))
    if ch is None:
        return jsonify(error="unknown challenge"), 404
    side = body.get("side")
    if side not in CHL.playable(ch):
        return jsonify(error="this challenge is not played as that side"), 400
    if not CHL.can_play(ch):
        when = CHL.dt.date.fromisoformat(ch["daily"]).strftime("%a %d %b %Y")
        end = CHL.closes(ch)
        if end:
            return jsonify(error=f"this is the daily challenge for {when}: it closed at {end.strftime('%H:%M %a %d %b')} "
                                 f"(UTC{end.strftime('%z')[:3]}:{end.strftime('%z')[3:]})"), 403
        return jsonify(error=f"this is the daily challenge for {when}: it can only be played that day"), 403
    seed = secrets.randbelow(2 ** 31)
    fid = f"ch-{ch['id']}-{seed}"
    day = CHL.today()
    player = BOARD.player_id(request.headers.get("X-Player")) if WEB else None
    w, f = CHL.world(ch, fid), CHL.fixture(ch, side, fid)
    f["challenge"]["seed"] = seed
    fmt = ch["rules"]["skill_format"]
    lv = LiveMatch(side)
    lv.profiles = {pid: s["profile"][fmt] for pid, s in ch["players"].items() if (s.get("profile") or {}).get(fmt)}
    started = time.time()

    def play(captain, sink):
        return ECH.play(ch, seed, control=captain, log=sink)

    def finish(res):
        out = ECH.outcome(ch, side, res)
        row = CHL.record(ch, side, seed, res, out, lv.saved(), started, day)
        f["challenge"].update(outcome=out, card=row["card"])      # before "played", so the page never sees one without the other
        if WEB:                                                    # the page keeps it in its browser's history
            f["challenge"]["attempt"] = {k: v for k, v in row.items() if k not in ("log", "innings")} | dict(fixture=fid)
        w.cards[fid] = res["innings"]
        f["result"] = dict(text=CHL.result_text(ch, res), winner=res.get("winner"))
        f["status"] = "played"
        if not WEB:
            CHL.add_attempt(row)
        elif player:
            try:
                BOARD.record(ch, side, player, out, day.isoformat())
            except Exception as e:                     # the board never stops a result reaching the page
                print(f"challenge board: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
    with CH_LOCK:
        old = str(body.get("replace") or "")
        if old.startswith("ch-") and old in CH_LIVE and (not WEB or CH_OWNER.get(old) == _who()):
            _ch_drop(old)
        if WEB:
            who = _who()
            if not _ch_room(who):
                return jsonify(error="the server is full just now: try again in a few minutes"), 503
            CH_OWNER[fid] = who
        else:
            for old in list(CH_LIVE)[:-CH_KEEP + 1] if len(CH_LIVE) >= CH_KEEP else []:
                _ch_drop(old)
        CH_LIVE[fid] = (w, f, lv)
        CH_SEEN[fid] = time.time()
    lv.start(play, finish)
    lv.settle(2.0)                                     # to the match centre before the first ball
    return jsonify(live_view(w, f, lv, _since(body)))


# ── support: about, bug reports, the update notice (webapp/support.py) ──────────────────────────────────────────
@app.route("/api/about")
def about():
    cfg = SUP.config()
    if WEB:
        return jsonify(version=VERSION, web=True, support=cfg.get("support") or {}, credits=cfg.get("credits") or [],
                       has_game=False)
    return jsonify(version=VERSION, system=SUP.system(), saves=str(SAVES.SAVES), logs=str(SUP.LOG_DIR),
                   reports=str(SUP.REPORTS), support=cfg.get("support") or {}, credits=cfg.get("credits") or [],
                   has_game=STATE["world"] is not None)


def _report_match(fid) -> dict | None:
    """The captain's match or challenge named by the page: enough to play it again (seed, every call, where it was)."""
    if not fid:
        return None
    if str(fid).startswith("ch-"):
        ent = CH_LIVE.get(fid)
        if not ent:
            return dict(fixture=fid, missing=True)
        _, f, lv = ent
        c = f["challenge"]
        return dict(kind="challenge", fixture=fid, challenge=c.get("id"), side=c.get("side"), seed=c.get("seed"),
                    engine=CHL.ENGINE_VERSION, log=lv.saved(), pos=lv.pos, done=lv.done, error=lv.error, result=lv.result)
    lv = LIVE.get(fid)
    w = STATE["world"]
    f = w.fixtures.get(fid) if w is not None else None
    if lv is None and f is None:
        return dict(fixture=fid, missing=True)
    return dict(kind="captain", fixture=fid, log=lv.saved() if lv else (f.get("live") or {}).get("log"),
                pos=lv.pos if lv else (f.get("live") or {}).get("pos"), done=lv.done if lv else None,
                error=lv.error if lv else None, status=f and f.get("status"), date=f and f.get("date"))


@app.route("/api/report", methods=["POST"])
def bug_report():
    """{"kind": "bug" | "idea", "text", "steps", "include_save", "context": {...}, "errors": [...]} -> the report zip
    (webapp/support.py): {name, path, summary, support}."""
    body = request.get_json(force=True) or {}
    text = (body.get("text") or "").strip()
    if not text:
        return jsonify(error="say what happened (or what you'd like)"), 400
    ctx = body.get("context") or {}
    if WEB:                                            # to the server's log, where the owner reads it
        live = _report_match((ctx.get("live") or {}).get("fid"))
        report = dict(kind=body.get("kind") or "bug", text=text[:5000], steps=(body.get("steps") or "")[:5000],
                      version=VERSION, web=True, at=time.strftime("%Y-%m-%d %H:%M:%S"), page=ctx,
                      errors=(body.get("errors") or [])[-20:], match=live)
        print("BUG REPORT " + json.dumps(report, ensure_ascii=False, default=str)[:60000], flush=True)
        return jsonify(web=True, support=SUP.config().get("support") or {})
    w = STATE["world"]
    game = None
    if w is not None:
        t = my_team(w)
        game = dict(slot=STATE["slot"], date=w.date.__dict__, team=t and t.id, live=(MS.live_fixture(w) or {}).get("id"))
    report = dict(kind=body.get("kind") or "bug", text=text[:20000], steps=(body.get("steps") or "")[:20000],
                  version=VERSION, api=API_VERSION, at=time.strftime("%Y-%m-%d %H:%M:%S"), system=SUP.system(),
                  page=ctx, errors=(body.get("errors") or [])[-30:], game=game)
    files = []
    if body.get("include_save") and STATE["slot"]:
        flush_save()
        files = [SAVES.save_file(STATE["slot"])] + [SAVES.side_file(STATE["slot"], k) for k in SAVES.SIDES]
    live = _report_match((ctx.get("live") or {}).get("fid"))
    path = SUP.make_report(report, live, files, CHL.history())
    first = text.splitlines()[0][:80]
    summary = f"[{VERSION}] {'Idea' if report['kind'] == 'idea' else 'Bug'}: {first}"
    print(f"bug report written: {SUP.scrub(str(path))}", flush=True)
    return jsonify(name=path.name, path=str(path), summary=summary, size=path.stat().st_size,
                   support=SUP.config().get("support") or {})


@app.route("/api/report/open", methods=["POST"])
def bug_report_open():
    """{"name"}: shows a report in the system's file browser."""
    name = ((request.get_json(force=True) or {}).get("name") or "")
    path = SUP.REPORTS / Path(name).name
    if not name or not path.exists():
        return jsonify(error="no such report"), 404
    try:
        SUP.open_folder(path)
    except OSError as e:
        return jsonify(error=str(e)), 500
    return jsonify(ok=True)


@app.route("/api/update")
def update_check():
    """A newer release, if the update feed (data/app/app.json) names one."""
    if WEB:
        return jsonify(current=VERSION, available=None)
    return jsonify(current=VERSION, available=SUP.update(VERSION))


MATCHUP_FILE = GAME / "data" / "seed" / "matchups.json.gz"
_MATCHUPS: dict = {}


def matchups(fmt):
    """Real careers batter v bowler in a format (pipeline/export_matchups.py): {batter: {bowler: [balls, runs, outs,
    dots, fours, sixes]}}, or None when the file has not been made. Read again when the file changes, so making it
    needs no restart."""
    try:
        mt = MATCHUP_FILE.stat().st_mtime
    except OSError:
        mt = None
    if _MATCHUPS.get("mtime", -1) != mt:
        import gzip
        import json
        _MATCHUPS["mtime"], _MATCHUPS["all"] = mt, None
        if mt is not None:
            try:
                with gzip.open(MATCHUP_FILE, "rt", encoding="utf-8") as fh:
                    _MATCHUPS["all"] = json.load(fh)["formats"]
            except (OSError, ValueError, KeyError):
                pass
    return None if _MATCHUPS["all"] is None else _MATCHUPS["all"].get(fmt, {})


@app.route("/api/live/h2h")
def live_h2h():
    """Career matchups between the two XIs: {batter: {bowler: [balls, runs, outs, dots, 4s, 6s]}}."""
    w, f, lv = _live(request.args)
    if lv is None and (f is None or f["status"] != "played"):
        return jsonify(error="no captain's match"), 404
    xis = (f.get("live") or {}).get("xis") or f.get("xi") or {}
    sides = list(xis.values())
    M = matchups(fmt_of(w, f))
    if M is None or len(sides) != 2:
        return jsonify(available=False, pairs={})
    out = {}
    for a, b in ((sides[0], sides[1]), (sides[1], sides[0])):
        for x in a:
            row = M.get(x) or {}
            hit = {y: row[y] for y in b if y in row}
            if hit:
                out[x] = hit
    return jsonify(available=True, pairs=out)


@app.route("/api/lineup", methods=["POST"])
def set_lineup():
    """Autosaved on every change: {"fixture": id, "slots": [11 x {role, id, keeper}]} -> who would play now."""
    body = request.get_json(force=True) or {}
    with LOCK:
        w = W()
        me = my_team(w)
        f = w.fixtures.get(body.get("fixture"))
        if f is None or me.id not in (f["home"], f["away"]):
            return jsonify(error="not your fixture"), 400
        fmt = w.rules[f["rules"]]["skill_format"]
        SEL.set_lineup(w, me.id, fmt, body.get("slots") or [])
        view = lineup_view(w, f, me.id)
    save_soon(full=False)
    return jsonify(slots=view["slots"], playing=view["playing"])


@app.route("/api/lineup/order", methods=["POST"])
def lineup_order():
    """The XI as it would play now, put in the selectors' batting order (selection.batting_order): each slot moves
    with its player (his pick, role and the gloves; a slot whose pick is unavailable moves with the stand-in);
    openers' slots are openers, an opener's slot further down becomes a batter's. {"fixture": id} -> as /api/lineup."""
    body = request.get_json(force=True) or {}
    with LOCK:
        w = W()
        me = my_team(w)
        f = w.fixtures.get(body.get("fixture"))
        if f is None or me.id not in (f["home"], f["away"]):
            return jsonify(error="not your fixture"), 400
        fmt = w.rules[f["rules"]]["skill_format"]
        view = lineup_view(w, f, me.id)
        slots, playing = view["slots"], view["playing"]
        if len(playing) != 11 or len(set(playing)) != 11:
            return jsonify(error="pick eleven players first"), 400
        order = SEL.batting_order([w.players[x] for x in playing], fmt)
        new = []
        for i, p in enumerate(order):
            sl = dict(slots[playing.index(p.id)])
            if sl["role"] in ("opener", "batter"):
                sl["role"] = "opener" if i < 2 else "batter"
            new.append(sl)
        SEL.set_lineup(w, me.id, fmt, new)
        view = lineup_view(w, f, me.id)
    save_soon(full=False)
    return jsonify(slots=view["slots"], playing=view["playing"])


SEL_STAT_KEYS = ("m", "inns", "no", "runs", "hs", "avg", "sr", "fifties", "hundreds", "bdry", "imp_m",
                 "binns", "bb", "bwk", "best", "bavg", "econ", "bsr", "five", "bimp_m", "est_m")


@app.route("/api/lineup/stats")
def lineup_stats():
    """The selection page's records for a match's candidates (?fixture=id&ids=a|b|...), real and game, in the
    match's format family: career, the last 12 months, this competition and against this opponent, plus each
    player's last five matches."""
    from datetime import date as _date, timedelta
    w = W()
    me = my_team(w)
    f = w.fixtures.get(request.args.get("fixture", ""))
    if f is None or me.id not in (f["home"], f["away"]):
        return jsonify(error="not your fixture"), 400
    fam = STATS.SKILL_FAMILY[fmt_of(w, f)]
    cn = comp_name(w, f["comp"])
    opp = name(w, f["away"] if f["home"] == me.id else f["home"])
    since = (_date.fromisoformat(STATS._iso(w.date.season, w.date.week, w.date.day)) - timedelta(days=365)).isoformat()
    pick = lambda a: {k: a.get(k) for k in SEL_STAT_KEYS}
    out = {}
    for pid in [x for x in request.args.get("ids", "").split("|") if x in w.players][:80]:
        rows = STATS.filt(STATS.rows_for(w, pid, "all"), fam)
        out[pid] = dict(career=pick(STATS.aggregate(rows)),
                        recent=pick(STATS.aggregate([r for r in rows if r[1] >= since])),
                        comp=pick(STATS.aggregate([r for r in rows if r[4] == cn])),
                        opp=pick(STATS.aggregate([r for r in rows if r[6] == opp])),
                        last=STATS.recent_matches(w, pid, "all", fam, 5))
    return jsonify(players=out, comp=cn, opp=opp, family=STATS.FAMILY_NAME[fam])


def advance_gate(w, play_today: bool = False):
    """Why the clock cannot move today, as (code, message), or None. The page answers each code (409)."""
    if MS.live_fixture(w) is not None:
        return None, "Finish your captain's match first."
    due = squad_due(w)
    if due is not None:
        return "squad_due", f"The selectors need your {FMT_NAME.get(due['format'])} squad for {due['comp_name']}."
    if G.todays_matches(w, USER) and not play_today:
        return "match_choice", "Match day: simulate the match or play it as captain."
    room = LMK.live_room(w)
    if room is not None:
        return "market_room", f"The {comp_name(w, room['league'])} {room['kind']} is waiting for you."
    me = my_team(w)
    ret = LMK.retention_due(w, me.id) if me else None
    if ret and not ret["submitted"] and ret["deadline"] is not None and \
            abs_week(w.date.season, w.date.week) + (w.date.day == 7) >= ret["deadline"]:
        return "retentions", f"Today is the {comp_name(w, ret['league'])} retention deadline: submit your retentions."
    return None


def play_day(w, xi: dict | None = None) -> dict:
    """One day of the manager's game and the page's answer for it (reason "day": nothing needed him). Played on the
    world by /api/advance with the lock held, and on a copy ahead of time by webapp/ahead.py."""
    me = my_team(w)
    t0 = time.time()
    before = set(k for k, f in w.fixtures.items() if f["status"] == "played")
    out = G.advance(w, USER, xi=xi or {}, until="day", orders=ORG.take_queued(w))
    inbox(w, out["events"])
    note_squads(w, out["events"])
    played = [f for k, f in w.fixtures.items() if f["status"] == "played" and k not in before]
    views = [fixture_view(w, f, me.id) for f in played]      # every result of the day, for the page's results feed
    mine = [v for v in views if v["mine"]]
    if my_team(w) is not me:                         # sacked: a new side, and the old side's orders lapse
        me = my_team(w)
        w.meta.pop("queued_orders", None)
    org = w.orgs.get(me.id)
    return dict(date=dict(w.date.__dict__), my_results=mine, played=views, matches=len(played), days=out["days"],
                reason=out["reason"], seconds=round(time.time() - t0, 1), next=next_brief(w, me), inbox_n=inbox_n(w),
                squad_due=squad_due(w), org=org_brief(w, org), retention=retention_brief(w, me),
                room=(LMK.live_room(w) or {}).get("id"), pending=len(ORG.pending_list(w)), trades=ORG.trade_brief(w, me))


@app.route("/api/advance", methods=["POST"])
def advance():
    """
    Plays ONE day per call, so the page can show each day pass. body: {"until": "stop" | "day"}.
    reason "running" = nothing needed the manager today: the page calls again (until "stop").
    The XI comes from the manager's saved lineup (autosaved as he edits it). A run to the next stop takes its days
    from those played ahead while the manager was idle (webapp/ahead.py) when there are any ("ahead": true).
    """
    body = request.get_json(force=True) or {}
    until = "day" if body.get("until") == "day" else "stop"
    play_today = bool(body.get("play_today"))
    day = None
    if until == "stop" and not play_today and not body.get("xi"):
        day = AHEAD.serve()
    if day is None:
        AHEAD.stop()
        with LOCK:
            w = W()
            if BG["thread"] is not None and BG["thread"].is_alive():
                return jsonify(error="The day's other games are still being played."), 409
            gate = advance_gate(w, play_today)
            if gate is not None:
                code, msg = gate
                return (jsonify(error=msg, code=code) if code else jsonify(error=msg)), 409
            me = my_team(w)
            xi = {fid: {me.id: ids} for fid, ids in (body.get("xi") or {}).items()}
            day = play_day(w, xi)
        AHEAD.bump()
        save_soon(SAVE_IDLE)                             # written once the manager stops clicking (each click puts it off)
    else:
        day = dict(day, ahead=True)
    if day["reason"] == "day" and until == "stop":
        day["reason"] = "running"
    return jsonify(day)


class _AheadHooks:
    """The app's side of webapp/ahead.py."""

    @staticmethod
    def snapshot(ver, text):
        with LOCK:
            w = STATE["world"]
            if w is None or WEB or AHEAD.ver != ver or STATE["slot"] is None or my_team(w) is None:
                return None
            if (BG["thread"] is not None and BG["thread"].is_alive()) or LIVE or advance_gate(w) is not None:
                return None
            if text is None:
                text = encode_world(w)
            return text, STATE["slot"], dict(w.date.__dict__)

    @staticmethod
    def decode(text):
        return world_from_text(text)

    @staticmethod
    def gate(w):
        return advance_gate(w)

    @staticmethod
    def day(w):
        return play_day(w)

    @staticmethod
    def commit(w):
        with LOCK:
            STATE["world"] = w
            _forget_world_caches()
        save_soon(SAVE_IDLE)

    @staticmethod
    def forget(w):
        _forget_world_caches()


def _forget_world_caches():
    """Caches keyed by a world's id: a world that is let go may lend its id to the next one."""
    from engine import rankings as _RK
    from engine.market import trades as _TRD
    _RK._CACHE.clear()
    _TRD._CACHE.clear()
    _TRD._EDS.clear()
    _BRIEF.update(key=None, rows={})


AHEAD = AH.Ahead(_AheadHooks)


@app.route("/api/save", methods=["POST"])
def save_now():
    """After the manager stops a run mid-way (a run played ahead ends where its copy got to)."""
    AHEAD.end_replay()
    if W() is not None:
        save_soon(SAVE_IDLE)
    return jsonify(ok=True)


@app.route("/api/favourite", methods=["POST"])
def set_favourite():
    """Star or unstar a player for this save: {"id": player id, "on": true | false}."""
    body = request.get_json(force=True) or {}
    with LOCK:
        w = W()
        if w is None:
            return jsonify(error="no game"), 400
        if body.get("id") not in w.players:
            return jsonify(error="unknown player"), 400
        favs = [x for x in w.meta.get("favourites", []) if x != body["id"]]
        if body.get("on"):
            favs.append(body["id"])
        w.meta["favourites"] = favs
    save_soon(1.0, full=False)
    return jsonify(ok=True, favourites=favs)


@app.route("/api/squad")
def squad():
    w = W()
    me = my_team(w)
    fmt = request.args.get("fmt", "t20")
    league_comp = (next((c for c in me.competitions if not c.startswith(("intl-", "dom-"))), None)
                   if me.kind == "franchise" else None)
    pool = SEL.pool(w, me.id)
    if me.kind == "national":
        pool = sorted(pool, key=lambda p: -max(SEL.bat_rating(p, fmt, True), SEL.bowl_rating(p, fmt, True)))[:250]
    due = squad_due(w, fmt)
    draft = w.meta.get("squad_drafts", {}).get(due["key"]) if due else None
    sq = draft if draft is not None else w.squads.get(me.id, {}).get(fmt) or SEL.pick_squad(SEL.pool(w, me.id), fmt, world=w, team=me.id)
    national = SEL.uses_squads(w, me.id)
    cap = SQ.captain_of(w, me.id, fmt) if national else None
    if cap and cap not in sq:                       # a captain cannot be dropped: he stays until the Board changes him
        sq = [*sq, cap]
    regs = defaultdict(list)
    for r in w.registrations:
        regs[r.player].append(r)
    now = abs_week(w.date.season, w.date.week)
    commit = SEL.committed(w, now)
    rows = []
    for p in pool:
        row = player_row(w, p, fmt, regs[p.id], league_comp)
        row["in_squad"] = p.id in sq
        row["away"] = commit.get(p.id) if me.kind != "national" else None
        row["season"] = agg_stats(w, p.id, fmt=fmt, season=w.date.season)
        row["rec"] = career_brief(w, p.id, fmt)
        rows.append(row)
    return jsonify(format=fmt, squad=sq, pool=rows, max=SEL.squad_size(fmt), min=11, club=not national, due=due,
                   last_xi=w.meta.get("last_xi", {}).get(me.id, {}).get(fmt, []), captain=cap,
                   captain_name=w.players[cap].name if cap else None, influence=INF.balance(w, me.id) if national else None,
                   prices=SQ.prices(w, me.id, fmt) if national else {},
                   misses=duty_misses(w, due, [p.id for p in SEL.pool(w, me.id)]) if national else None)


@app.route("/api/squad", methods=["POST"])
def set_squad():
    body = request.get_json(force=True)
    with LOCK:
        w = W()
        me = my_team(w)
        due = squad_due(w, body.get("fmt"))
        if due is None:
            return jsonify(error="The selectors have not asked for this squad: squads are picked when they do."), 403
        ids = [x for x in dict.fromkeys(body["ids"]) if x in {p.id for p in SEL.pool(w, me.id)}]
        drafts = w.meta.setdefault("squad_drafts", {})
        if not body.get("confirm"):                 # a shortlist: any size, kept until he confirms
            cap = SQ.captain_of(w, me.id, body["fmt"])
            if cap and cap not in ids:
                ids.append(cap)
            drafts[due["key"]] = ids
            save_soon(1.0, full=False)
            return jsonify(ok=True, squad=ids, confirmed=False)
        why, dropped = SQ.confirm(w, me.id, body["fmt"], ids)
        if why:
            return jsonify(error=why), 400
        drafts.pop(due["key"], None)
        w.meta["squad_due"].pop(due["key"], None)
        paid = sum(r["cost"] for r in dropped)
        inbox_add(w, f"{FMT_NAME.get(body['fmt'], body['fmt'])} squad of {len(ids)} confirmed for {due['comp_name']}."
                  + (f" Dropped: {', '.join(r['name'] for r in dropped)}" + (f" (◆{paid:.1f})." if paid else ".") if dropped else ""),
                  dict(squad=body["fmt"]))
    save_soon(1.0, full=False)
    return jsonify(ok=True, squad=ids, confirmed=True, dropped=dropped)


def note_squads(w, events):
    """A squad_needed for the manager's side opens a squad window: the clock waits until he confirms that squad."""
    me = my_team(w)
    due = w.meta.setdefault("squad_due", {})
    for e in events:
        if e.kind == "squad_needed" and me and e.data.get("team") == me.id:
            k = f"{me.id}|{e.data['source']}|{e.data['format']}"
            due[k] = dict(key=k, format=e.data["format"], source=e.data["source"], comp=e.data.get("comp"),
                          comp_name=comp_name(w, e.data.get("comp")), first=e.data.get("first"))


def squad_due(w, fmt=None):
    """The open squad window (the earliest first match first), for one format if given."""
    me = my_team(w)
    xs = [d for d in w.meta.get("squad_due", {}).values() if me and d["key"].startswith(me.id + "|")
          and (fmt is None or d["format"] == fmt)]
    return min(xs, key=lambda d: (d_abs(d["first"]) if d.get("first") else 0, d["key"]), default=None)


def duty_window(w, source):
    """[first week, end week) the tour or ICC event a squad is picked for holds its players, as SEL.committed counts
    it: the whole tour whatever the format, a hard ICC event's reserved weeks."""
    for ftp in w.ftp.get("cycles", {}).values():
        for t in ftp["tours"]:
            if t["id"] == source:
                return w_abs(t["start"]), w_abs(t["start"]) + t["weeks"]
    e = ICC.find(w, source)
    if e and e["reservation"] == "hard":
        return w_abs(e["start"]), w_abs(e["start"]) + e["weeks"]
    return None


def duty_misses(w, due, pids):
    """What club cricket (domestic and franchise) each player would miss on the squad's tour or event: his clubs'
    scheduled fixtures in its weeks, in which the engine counts him away on international duty."""
    win = duty_window(w, due["source"]) if due else None
    if win is None:
        return None
    a, z = win
    by_team = defaultdict(list)
    for f in w.fixtures.values():
        if f["status"] == "scheduled" and f["source"]["kind"] in ("domestic", "league") and a <= w_abs(f["date"]) < z:
            for t in (f["home"], f["away"]):
                by_team[t].append(f)
    want = set(pids)
    regs = defaultdict(list)
    for r in w.registrations:
        if r.player in want and r.team in by_team and w.teams[r.team].kind != "national":
            regs[r.player].append(r.team)
    out = {}
    for pid, teams in regs.items():
        seen, comps = set(), Counter()
        for t in teams:
            for f in by_team[t]:
                if f["id"] not in seen:
                    seen.add(f["id"])
                    comps[comp_name(w, f["comp"])] += 1
        out[pid] = dict(n=len(seen), teams=[w.teams[t].name for t in dict.fromkeys(teams)],
                        comps=sorted(comps.items(), key=lambda x: (-x[1], x[0])))
    last = week_of(z - 1)
    # domestic fixtures are made per calendar year in its week 1: a window into a year not yet scheduled counts short
    later = last["season"] > w.date.season and not any(
        f["source"]["kind"] == "domestic" and f["date"]["season"] == last["season"] for f in w.fixtures.values())
    return dict(start=dict(week_of(a), day=1), end=dict(last, day=7), players=out, partial=later)


def inbox_add(w, text, data=None):
    w.meta.setdefault("inbox", []).append(dict(kind="note", season=w.date.season, week=w.date.week, day=w.date.day,
                                               text=text, data=data or {}))


def inbox_n(w):
    return w.meta.get("inbox_seq", len(w.meta.get("inbox", [])))


@app.route("/api/inbox")
def inbox_all():
    w = W()
    return jsonify(items=list(reversed(w.meta.get("inbox", []))), total=inbox_n(w))


@app.route("/api/training")
def training():
    w = W()
    me = my_team(w)
    pool = SEL.pool(w, me.id)
    if me.kind == "national":
        sq = set().union(*[set(v) for v in w.squads.get(me.id, {}).values()]) if w.squads.get(me.id) else set()
        pool = [p for p in pool if p.id in sq] or pool[:40]
    weeks = w.meta.get("training_weeks", {})
    manual = TRN.manual_set(w)
    rows = []
    for p in pool:
        row = player_row(w, p, "t20")
        row["formats"] = {f: {a: p.skills.get(f, {}).get(a, [0, 0, 0])[1] for a in ("ability", "attack")} for f in FMTS}
        t = p.training or {}
        key = f"{p.id}|{t.get('attribute') or 'fmt:' + t.get('format', '')}" if t else None
        row["weeks_trained"] = weeks.get(key, 0) if key else 0
        row["bat_position"] = p.bat_position
        row["auto"] = p.id not in manual
        row["auto_focus"] = p.training if row["auto"] and p.training else TRN.auto_focus(w, p)
        row["attrs"] = [a for a in BAT_ATTRS + BOWL_ATTRS if a in p.state]
        row["rec_fmt"] = main_format(p)
        row["rec"] = career_brief(w, p.id, row["rec_fmt"])
        rows.append(row)
    return jsonify(players=rows, settings=w.lifecycle_config["training"], attrs=list(BAT_ATTRS + BOWL_ATTRS),
                   positions=list(SEL.TRAIN_POSITIONS))


@app.route("/api/training", methods=["POST"])
def set_training():
    body = request.get_json(force=True)
    with LOCK:
        w = W()
        me = my_team(w)
        p = w.players.get(body["player"])
        if p is None or p.id not in {x.id for x in SEL.pool(w, me.id)}:
            return jsonify(error="not your player"), 400
        if "position" in body:
            if body["position"] is not None and body["position"] not in SEL.TRAIN_POSITIONS:
                return jsonify(error="bad position"), 400
            p.bat_position = body["position"]
            save_soon(1.0, full=False)
            return jsonify(ok=True)
        f = body.get("focus")
        if f and f.get("auto"):
            TRN.set_manual(w, p.id, False)
            p.training = TRN.auto_focus(w, p)
            w.meta.setdefault("training_auto", {})[p.id] = w.date.cricket_season
            save_soon(1.0, full=False)
            return jsonify(ok=True, focus=p.training)
        if f and not ((f.get("attribute") in p.state) or f.get("format") in FMTS):
            return jsonify(error="bad focus"), 400
        p.training = f or None
        TRN.set_manual(w, p.id, True)
    save_soon(1.0, full=False)
    return jsonify(ok=True, focus=p.training)


@app.route("/api/training/all", methods=["POST"])
def set_training_all():
    """Every player on the Training screen back on the coaches' focus (auto), or all kept as they are now (manual)."""
    body = request.get_json(force=True)
    auto = bool(body.get("auto", True))
    with LOCK:
        w = W()
        me = my_team(w)
        for p in SEL.pool(w, me.id):
            TRN.set_manual(w, p.id, not auto)
            if auto:
                p.training = TRN.auto_focus(w, p)
                w.meta.setdefault("training_auto", {})[p.id] = w.date.cricket_season
    save_soon(1.0, full=False)
    return jsonify(ok=True)


@app.route("/api/filters")
def filters():
    w = W()
    comps = [dict(id=c.id, name=c.name, kind="international" if c.id.startswith("intl-") else
                  "domestic" if c.id.startswith("dom-") else "league") for c in w.competitions.values()]
    tm = [dict(id=t.id, name=t.name, kind=t.kind, comps=t.competitions) for t in w.teams.values()]
    return jsonify(competitions=sorted(comps, key=lambda c: (c["kind"], c["name"])), teams=sorted(tm, key=lambda t: (t["kind"], t["name"])),
                   attrs=dict(bat=BAT_ATTRS, bowl=BOWL_ATTRS))


@app.route("/api/players")
def players():
    w = W()
    a = request.args
    fmt = a.get("fmt", "t20")
    comp, team, q, rl = a.get("comp"), a.get("team"), (a.get("q") or "").lower(), a.get("role")
    src, lvl = a.get("src", "game"), a.get("lvl") or STATS.SKILL_FAMILY.get(fmt, "t20s")
    regs = defaultdict(list)
    for r in w.registrations:
        regs[r.player].append(r)
    if comp:
        in_comp = {t for t, x in w.teams.items() if comp in x.competitions}
    out = []
    for p in w.players.values():
        if p.retired and not a.get("retired"):
            continue
        R = regs[p.id]
        if team and not any(r.team == team for r in R) and not (w.teams.get(team) and w.teams[team].kind == "national"
                                                                and p.nationality == w.teams[team].name):
            continue
        if comp and not any(r.team in in_comp for r in R):
            continue
        if q and not name_matches(w, p, q):
            continue
        row = player_row(w, p, fmt, R, comp)
        if rl and not row["role"].lower().startswith(rl):
            continue
        out.append(row)
    sort = a.get("sort", "bat")
    stat_sort = sort.startswith("s:")                  # traditional / derived stats: s:runs, s:cvap_pd, s:mf ...
    every = STATS.everyone(w, src, lvl, comp=comp and comp_name(w, comp)) if stat_sort or a.get("mode") == "stats" else {}
    empty = STATS.aggregate([])
    if stat_sort:
        for r in out:
            r["stats"] = every.get(r["id"], empty)
        k = sort[2:]
        low = k in ("bavg", "econ", "bsr")             # lower is better; players without a value go last
        out.sort(key=lambda r: (r["stats"].get(k) is None or not STATS.qualifies(r["stats"], k),     # small samples last
                                (r["stats"].get(k) or 0) * (1 if low else -1), r["name"]))
    else:
        key = {"bat": lambda r: -r["bat"], "bowl": lambda r: -r["bowl_r"], "age": lambda r: r["age"] or 99,
               "name": lambda r: r["name"], "bat_play": lambda r: -(r["bat_play"] or 0), "bowl_play": lambda r: -(r["bowl_play"] or 0),
               "bat_prime": lambda r: -(r["bat_prime"] or 0), "bowl_prime": lambda r: -(r["bowl_prime"] or 0),
               "bat_form": lambda r: -((r["bat_play"] or r["bat"]) - r["bat"]),
               "bowl_form": lambda r: -((r["bowl_play"] or r["bowl_r"]) - r["bowl_r"]),
               }.get(sort, lambda r: -r["ratings"].get(sort, 0))
        out.sort(key=key)
    n = len(out)
    out = out[:int(a.get("limit", 200))]
    for r in out:
        if not stat_sort:
            r["stats"] = every.get(r["id"], empty) if every else agg_stats(w, r["id"], fmt=lvl, comp=comp or None, src=src)
    return jsonify(total=n, players=out)


def grid_spec(a) -> dict:
    """A stats grid's filters from the query string: level (or the format's family), competitions (| separated),
    seasons from-to, opponent, result, phase (0-2), innings (1 / 2) and batting position (top / mid / low)."""
    F = dict(fmt=a.get("lvl") or STATS.SKILL_FAMILY.get(a.get("fmt", "t20"), "t20s"))
    if a.get("comps"):
        F["comps"] = frozenset(a["comps"].split("|"))
    for k in ("y0", "y1", "phase", "inn"):
        if (a.get(k) or "").lstrip("-").isdigit():
            F[k] = int(a[k])
    if a.get("opp"):
        F["opp"] = a["opp"]
    if a.get("res") in ("W", "L"):
        F["result"] = a["res"]
    if a.get("pos") in STATS.POSITIONS:
        F["pos"] = a["pos"]
    return F


GRID_LOW = ("bavg", "econ", "bsr", "bpb")            # lower is better


@app.route("/api/statgrid")
def statgrid():
    """Scouting and squad selection: players with their record under any filters (grid_spec) beside the scouts'
    ratings. scope=world: every player, filtered by registration, role, country, age and name, paged; only players
    with a matching record unless sorted by a rating. scope=squad: the manager's whole selection pool for fmt.
    kind (bat / bowl / all) sets what min (innings batted / innings bowled / matches) counts; the squad page applies
    it itself, so his shortlist always shows. ratings=1 adds the scouts' attribute ratings (and sorts by them)."""
    w = W()
    a = request.args
    fmt, src, scope, kind = a.get("fmt", "t20"), a.get("src", "all"), a.get("scope", "world"), a.get("kind", "bat")
    F = grid_spec(a)
    regs = defaultdict(list)
    for r in w.registrations:
        regs[r.player].append(r)
    q, rl, nat = (a.get("q") or "").lower(), a.get("role"), a.get("nat")
    age0, age1 = (int(a[k]) if (a.get(k) or "").isdigit() else None for k in ("age0", "age1"))
    team, comp = a.get("team"), a.get("comp")
    in_comp = {t for t, x in w.teams.items() if comp in x.competitions} if comp else None
    tm = w.teams.get(team) if team else None
    if scope == "squad":
        players = SEL.pool(w, my_team(w).id)
    else:
        players = [p for p in w.players.values() if not p.retired]
    sel = []
    for p in players:
        R = regs[p.id]
        if tm and not any(r.team == team for r in R) and not (tm.kind == "national" and p.nationality == tm.name):
            continue
        if in_comp is not None and not any(r.team in in_comp for r in R):
            continue
        if q and not name_matches(w, p, q):
            continue
        if nat and p.nationality != nat:
            continue
        ag = age(w, p)
        if (age0 is not None and (ag is None or ag < age0)) or (age1 is not None and (ag is None or ag > age1)):
            continue
        rol = role(p)
        if rl and not rol.lower().startswith(rl):
            continue
        sel.append((p, rol))
    if scope == "squad":
        every = {p.id: STATS.aggregate(STATS.spec_rows(STATS.rows_for(w, p.id, src), F)) for p, _ in sel}
    else:
        every = STATS.everyone(w, src, spec=F)
    empty = STATS.aggregate([])
    sort = a.get("sort", "s:runs")
    stat_sort = sort.startswith("s:")
    mn = int(a.get("min") or 0)
    count = {"bat": "inns", "bowl": "binns"}.get(kind, "m")
    rows = []
    for p, rol in sel:
        s_ = every.get(p.id, empty)
        if scope == "world" and ((s_[count] or 0) < mn or (stat_sort and not s_["m"])):
            continue
        rows.append((p, rol, s_))
    d = -1 if a.get("dir", "-1") == "-1" else 1
    if stat_sort:
        k = sort[2:]

        def sv(s_):
            v = s_.get(k)
            if v and k == "best":                  # most wickets, then fewest runs
                wk, rn = v.split("/")
                return int(wk) * 1000 - int(rn)
            if v and k == "hs":
                return int(str(v).rstrip("*"))
            return v
        rows.sort(key=lambda x: ((v := sv(x[2])) is None or not STATS.qualifies(x[2], k), d * (v or 0), x[0].name))
    else:
        val = {"bat": lambda p: SEL.bat_rating(p, fmt, True), "bowl": lambda p: SEL.bowl_rating(p, fmt, True), "age": lambda p: age(w, p) or 99,
               "name": lambda p: p.name, "bat_play": lambda p: SEL.bat_rating(p, fmt), "bowl_play": lambda p: SEL.bowl_rating(p, fmt),
               "bat_form": lambda p: SEL.bat_rating(p, fmt) - SEL.bat_rating(p, fmt, True),
               "bowl_form": lambda p: SEL.bowl_rating(p, fmt) - SEL.bowl_rating(p, fmt, True),
               "bat_prime": lambda p: _prime(p, fmt)["bat_prime"] or 0, "bowl_prime": lambda p: _prime(p, fmt)["bowl_prime"] or 0,
               }.get(sort, lambda p: (p.skills.get(fmt, {}).get(sort) or [0, 0])[1])
        rows.sort(key=lambda x: val(x[0]), reverse=d == -1)
    n = len(rows)
    if scope != "squad":
        rows = rows[:int(a.get("limit", 150))]
    out = []
    my_id = my_team(w).id if scope == "squad" else None

    def contract(p):
        """His central contract with the manager's board, for the squad screen."""
        t = next((r.terms for r in regs[p.id] if r.team == my_id and (r.terms or {}).get("grade")), None)
        return dict(grade=t["grade"], salary=t["wage"]) if t else dict(grade=None, salary=None)

    for p, rol, s_ in rows:
        if a.get("ratings"):
            out.append(dict(player_row(w, p, fmt, regs[p.id]), role=rol, stats=s_, **contract(p)))
            continue
        ab = p.skills.get(fmt, {}).get("ability", [0, 0, 0])
        out.append(dict(id=p.id, name=p.name, age=age(w, p), nat=p.nationality, role=rol, bowl=p.bowl_type, style=p.bowl_style,
                        keeper=p.keeper, fav=p.id in w.meta.get("favourites", []), teams=[name(w, r.team) for r in regs[p.id]],
                        bat=ab[1], bat_conf=ab[2], bowl_r=round(SEL.bowl_rating(p, fmt, True)), tier=bowl_tier(w, p, fmt), stats=s_,
                        **contract(p), **_prime(p, fmt)))
    return jsonify(total=n, players=out, options=STATS.grid_options(w, src, F["fmt"]), phases=STATS.PHASES,
                   min_key=count, mins=STATS.MINS)


@app.route("/api/player/<pid>")
def player(pid):
    w = W()
    p = w.players[pid]
    regs = w.registrations_of(pid)
    L = LM.load()
    ratings = {f: {a: p.skills.get(f, {}).get(a) for a in BAT_ATTRS + BOWL_ATTRS if a in p.skills.get(f, {})} for f in FMTS}
    from engine.match.sim import model as match_model
    from statistics import NormalDist
    situ = {}
    for f, cells in (p.situations or {}).items():
        ab = p.skills.get(f, {}).get("ability")
        if ab and len(ab) > 3 and ab[3] is not None:
            situ[f] = {c: max(1, min(99, round(100 * NormalDist().cdf(ab[3] + o)))) for c, o in cells.items()}
    commit = SEL.committed(w, abs_week(w.date.season, w.date.week)).get(pid)
    status_txt = None
    if commit:
        t = next((r.team for r in regs if r.kind == commit), None)
        status_txt = f"{'International duty' if commit == 'national' else 'Franchise league'}{' with ' + name(w, t) if t else ''}"
    me = my_team(w)
    return jsonify(history=p.rating_history, status=status_txt, mine=bool(me and any(r.team == me.id for r in regs)), position_exp=p.position_exp, game_start=w.ftp.get("origin"),
                   roles=p.roles or {}, situations=situ,
                   bat_pos={f: dict(bat_positions(p, f), slots=[SEL.slot_rating(p, f, s) for s in range(1, 12)])
                            for f in FMTS if p.skills.get(f, {}).get("ability")},
                   ability_weights=match_model().get("ability_weights", {}),
                   info=dict(player_row(w, p, "t20", regs), birth_year=p.birth_year, bat_hand=p.bat_hand, bowl_style=p.bowl_style,
                             debut=p.debut_season, franchise_only=p.franchise_only,
                             retired_intl=p.retired_intl, retired_formats=p.retired_formats),
                   registrations=[dict(team=r.team, team_name=name(w, r.team), kind=r.kind, since=r.since,
                                       comp=comp_name(w, r.competition) if r.competition else None) for r in regs],
                   ratings=ratings, expect=expectations(p), real_attrs=[a for a in L.attrs if a in p.state],
                   hidden=hidden_state(w, p, L),
                   career={f: career_brief(w, pid, f) for f in FMTS})


@app.route("/api/pstats/<pid>")
def pstats(pid):
    """A player's record, the same everywhere: src real / game / all, fmt a level or family, comp, opp, season, host
    (the country played in), grouped by fmt / season / comp / opp / host / team / result / match."""
    a = request.args
    return jsonify(**STATS.player_stats(W(), pid, a.get("src", "all"), a.get("fmt") or None, a.get("comp") or None,
                                        a.get("opp") or None, a.get("season") or None, a.get("group", "fmt"),
                                        a.get("host") or None),
                   levels=STATS.LEVELS, families=STATS.FAMILY_NAME)


@app.route("/api/pmatches/<pid>")
def pmatches(pid):
    """His last n matches with their impact (CVAP, or runs against the Match Factor yardstick)."""
    a = request.args
    return jsonify(matches=STATS.recent_matches(W(), pid, a.get("src", "real"), a.get("fmt") or None, int(a.get("n", 20))))


@app.route("/api/leaders")
def leaders():
    w = W()
    a = request.args
    kind, src = a.get("type", "bat"), a.get("src", "game")
    lvl = a.get("lvl") or STATS.SKILL_FAMILY.get(a.get("fmt", "t20"), "t20s")
    comp, season, sid = a.get("comp") or None, a.get("season") or None, a.get("source") or None
    if sid:                                             # one edition of a competition, by its fixtures
        every = STATS.edition(w, sid, {f["id"] for f in w.fixtures.values() if f["source"]["id"] == sid})
    else:
        every = STATS.everyone(w, src, lvl, comp=comp and comp_name(w, comp), season=int(season) if season else None)
    out = []
    for pid, s_ in every.items():
        if (kind == "bat" and s_["inns"]) or (kind == "bowl" and s_["bb"]):
            p = w.players.get(pid)
            if p:
                out.append(dict(id=pid, name=p.name, nat=p.nationality, **s_))
    sort = a.get("sort") or ("runs" if kind == "bat" else "bwk")
    low = sort in ("bavg", "econ", "bsr")
    if sort in STATS.MINS:                             # rate stats need a minimum sample
        out = [r for r in out if STATS.qualifies(r, sort) and r.get(sort) is not None]
    out.sort(key=lambda r: (r.get(sort) is None, (r.get(sort) or 0) * (1 if low else -1), -r["m"]))
    return jsonify(rows=out[:60], seasons=STATS.seasons(w, src), min=STATS.MINS.get(sort))


@app.route("/api/fixtures")
def fixtures_list():
    w = W()
    a = request.args
    team, comp, status, season = a.get("team"), a.get("comp"), a.get("status"), a.get("season")
    me = my_team(w)
    rows = []
    for f in w.fixtures.values():
        if team and team not in (f["home"], f["away"]):
            continue
        if comp and f["comp"] != comp and f["source"]["id"] != comp:
            continue
        if status and f["status"] != status:
            continue
        if season and f["date"]["season"] != int(season):
            continue
        rows.append(f)
    rows.sort(key=lambda f: d_abs(f["date"]), reverse=status == "played")
    return jsonify(total=len(rows), fixtures=[fixture_view(w, f, me.id) for f in rows[:int(a.get("limit", 300))]])


def match_factors(inns):
    """Multi-day scorecard: each innings' Match Factor against the match's top-6 average with the player's own top-6
    innings left out (webapp/stats.py): batting runs / that average (a lower bound when not out), bowling
    wickets x that average / runs conceded."""
    top_r = sum(b["runs"] for i in inns for b in i["batting"][:6])
    top_o = sum(bool(b["out"]) for i in inns for b in i["batting"][:6])
    own = {}
    for i in inns:
        for b in i["batting"][:6]:
            o = own.setdefault(b["id"], [0, 0])
            o[0] += b["runs"]; o[1] += bool(b["out"])
    par = lambda pid: (top_r - own.get(pid, [0, 0])[0]) / max(1, top_o - own.get(pid, [0, 0])[1])  # noqa: E731
    out = {}
    if not top_o:
        return out
    for n, i in enumerate(inns):
        for b in i["batting"]:
            out[("bat", n, b["id"])] = dict(mf=round(b["runs"] / par(b["id"]), 2))
        for x in i["bowling"]:
            out[("bowl", n, x["id"])] = dict(mf=round(x["wkts"] * par(x["id"]) / x["runs"], 2) if x["runs"] else None)
    return out


def card_from_log(f, e: dict) -> list:
    """A scorecard rebuilt from the match log once the full card has been pruned: totals from the result, each
    player's line from the log (no fall of wickets, and dismissals only as 'out')."""
    tot = (f.get("result") or {}).get("innings_summary") or []
    out = []
    for n, (team, bats, bowls) in enumerate(e["i"]):
        s = tot[n] if n < len(tot) else {}
        runs = s.get("runs", sum(b[1] for b in bats))
        out.append(dict(team=team, runs=runs, wkts=s.get("wkts", sum(b[3] for b in bats)), balls=s.get("balls", sum(x[1] for x in bowls)),
                        extras=runs - sum(b[1] for b in bats), declared=s.get("declared", False),
                        batting=[dict(id=b[0], runs=b[1], balls=b[2], out=bool(b[3]), how="out" if b[3] else "", fours=b[4], sixes=b[5],
                                      cvap=b[6] if len(b) > 6 else None) for b in bats],
                        bowling=[dict(id=x[0], balls=x[1], runs=x[2], wkts=x[3], cvap=x[4] if len(x) > 4 else None) for x in bowls]))
    return out


@app.route("/api/match/<fid>")
def match(fid):
    w = W()
    f = w.fixtures.get(fid)
    if f is None:
        return jsonify(error="This match is more than two seasons old: only its players' figures are kept, in their records."), 404
    card = []
    inns = w.cards.get(fid) or (card_from_log(f, w.match_log[fid]) if fid in w.match_log else [])
    mf = match_factors(inns) if not w.rules[f["rules"]]["balls_per_innings"] else {}
    for n, inn in enumerate(inns):
        card.append(dict(team=inn["team"], team_name=name(w, inn["team"]), runs=inn["runs"], wkts=inn["wkts"], balls=inn["balls"],
                         extras=inn["extras"], declared=inn["declared"],
                         batting=[dict(b, name=w.players[b["id"]].name, **mf.get(("bat", n, b["id"]), {})) for b in inn["batting"]],
                         bowling=[dict(x, name=w.players[x["id"]].name, **mf.get(("bowl", n, x["id"]), {}))
                                  for x in inn["bowling"]]))
    xi = {t: [dict(id=x, name=w.players[x].name) for x in ids] for t, ids in (f.get("xi") or {}).items()}
    me = my_team(w)
    side = me.id if me and me.id in (f["home"], f["away"]) else f["home"]
    pv = preview(w, f, side) if f["home"] in w.teams and f["away"] in w.teams else None
    return jsonify(fixture=fixture_view(w, f, me and me.id), card=card, xi=xi, bpo=w.rules[f["rules"]]["balls_per_over"],
                   format=fmt_of(w, f), conditions=match_conditions(w, f), preview=pv, perspective=side,
                   balls=fid in w.meta.get("ball_logs", {}))


@app.route("/api/competitions")
def competitions():
    w = W()
    me = my_team(w)
    src = defaultdict(lambda: dict(n=0, played=0))
    for f in w.fixtures.values():
        s = src[f["source"]["id"]]
        y = f["date"]["season"]                         # an edition can span two calendar years (windows over the new year)
        s.update(kind=f["source"]["kind"], comp=f["comp"], season=min(y, s.get("season", y)), end=max(y, s.get("end", y)))
        s["n"] += 1
        s["played"] += f["status"] == "played"
        if me.id in (f["home"], f["away"]):
            s["mine"] = True
    names = {}
    for ftp in w.ftp.get("cycles", {}).values():
        for t in ftp["tours"]:
            names[t["id"]] = t["name"]
        for e in ftp["events"]:
            names[e["id"]] = f"{e['name']} {e['start']['season']}"
    out = []
    for sid, s in src.items():
        if s["kind"] in ("domestic", "league"):
            yrs = f"{s['season']}/{str(s['end'])[2:]}" if s["end"] != s["season"] else s["season"]
            nm = f"{comp_name(w, s['comp'])} {yrs}"
        else:
            nm = names.get(sid, sid)
        board = next((b for b in w.lifecycle_config.get("domestic", {}) if s["comp"].startswith(f"dom-{b}-")), None)
        out.append(dict(id=sid, name=nm, kind=s["kind"], comp=s["comp"], season=s["season"], end=s["end"], n=s["n"], played=s["played"],
                        mine=s.get("mine", False), board=board and w.teams[board].name))
    out.sort(key=lambda x: (not x["mine"], x["kind"], x["name"]))
    return jsonify(out)


@app.route("/api/table/<sid>")
def table(sid):
    w = W()
    ed = ICC.find(w, sid)
    if ed is not None:                                  # an ICC event: its stages' tables by label
        tabs = ICC.tables(w, sid)
    else:
        groups = sorted({f.get("group") for f in w.fixtures.values() if f["source"]["id"] == sid and f.get("group")})
        tabs = {f"Group {g}": FX.standings(w, sid, group=g) for g in groups} if groups else {"": FX.standings(w, sid)}
    for rows in tabs.values():
        for r in rows:
            r["name"] = name(w, r["team"])
    fx = sorted((f for f in w.fixtures.values() if f["source"]["id"] == sid), key=lambda f: d_abs(f["date"]))
    me = my_team(w)
    return jsonify(tables=tabs, fixtures=[fixture_view(w, f, me.id) for f in fx], event=ed and edition_view(w, ed))


def edition_view(w, e):
    """An ICC edition for the screens: its field (or who it blocked), how it is decided and its outcome."""
    cfg = ICC.config(w, e)
    nm = lambda ts: [dict(id=t, name=name(w, t)) for t in ts or []]  # noqa: E731
    res = dict(e.get("result") or {})
    for k in ("champion", "runner_up"):
        if res.get(k):
            res[k] = dict(id=res[k], name=name(w, res[k]))
    for k in ("semi", "second_stage", "qualified", "shared"):
        if k in res:
            res[k] = nm(res[k])
    return dict(id=e["id"], event=e["event"], name=e["name"], format=e["format"], start=e["start"], weeks=e["weeks"],
                hosts=nm(e["hosts"]), field=nm(e.get("field")), blocked=nm(e["participants"]), direct=nm(e.get("direct")),
                teams=cfg.get("teams"), stages=cfg.get("stages", {}).get("kind"), qualifier=cfg.get("qualifier"),
                qualifies_for=cfg.get("qualifies_for"), result=res, reservation=e["reservation"])


@app.route("/api/rankings")
def rankings():
    """The team rankings per format, the WTC table and the ICC events of the published cycles."""
    w = W()
    RK.ensure(w)
    me = my_team(w)
    today = abs_day(w.date.season, w.date.week, w.date.day)
    lo, full = RK.window(today)
    tables = {}
    for fmt in RK.FORMATS:
        rows = RK.table(w, fmt)
        before = {x["team"]: x["rank"] for x in RK.table(w, fmt, day=today - 28)}
        tables[fmt] = [dict(x, name=name(w, x["team"]), move=(before[x["team"]] - x["rank"]) if x["team"] in before else None)
                       for x in rows]
    cyc = RK.wtc_cycle(today)
    final = next((e for e in ICC.editions(w) if e["event"] == "wtc_final" and e["start"]["season"] == cyc), None)
    wtc = [dict(x, name=name(w, x["team"])) for x in RK.wtc_table(w, cyc)]
    eds = [edition_view(w, e) for e in ICC.editions(w) if d_abs(e["start"]) + 7 * e["weeks"] >= today - 2 * 364]
    return jsonify(tables=tables, wtc=dict(cycle=cyc, rows=wtc, final=final and edition_view(w, final)),
                   window=dict(start=day_of(lo), full=day_of(full)), events=eds, me=me and me.id, min_matches=RK.MIN_MATCHES)


def tour_grounds(w, t):
    """A published tour with its country's typical conditions per format and the ground of each match."""
    fam = {"test": "multiday", "odi": "odi", "t20": "t20"}
    series = []
    for s in t["series"]:
        dates = []
        for i, m in enumerate(s["match_dates"]):
            fid = f"{t['id']}-{s['format']}{i + 1}"
            f = w.fixtures.get(fid) or dict(id=fid, source={"kind": "tour", "id": t["id"]}, rules=s["format"], stage="",
                                           country=t.get("venue"), home=t["host"])
            vid = V.ground_for(w, f)
            dates.append(dict(m, venue=vid, venue_name=V.grounds(w)[vid]["name"] if vid else None))
        series.append(dict(s, match_dates=dates, conditions=rounded(V.country_profile(fam.get(s["format"], s["format"]), t.get("venue")))))
    return dict(t, series=series)


@app.route("/api/calendar")
def calendar():
    w = W()
    me = my_team(w)
    team = request.args.get("team") or me.id
    cycles = [w.ftp["cycles"][k] for k in sorted(w.ftp.get("cycles", {}), key=int)]
    first, last = w.date.season, max(c["cycle_end"] for c in cycles)        # every published cycle, from this season on
    lo = abs_week(first, 1) * 7
    tours = [tour_grounds(w, t) for c in cycles for t in c["tours"] if d_abs(t["series"][-1]["end"]) >= lo]
    events = [e for c in cycles for e in c["events"] if d_abs(e["start"]) + 7 * e["weeks"] >= lo]
    eds = [dict({k: e[k] for k in ("id", "league", "name", "season", "start", "end", "weeks", "days", "shift", "reason")},
                matches=len(e["matches"]), noc_counts=dict(Counter(r["status"] for r in (e.get("noc") or []))))
           for e in w.leagues.values()]
    team_fx = [fixture_view(w, f) for f in w.fixtures.values() if team in (f["home"], f["away"])]
    boards = [b for b in w.ftp_config["boards"] if b in w.teams]
    hard = {b: [lg for lg, d in w.ftp_config["leagues"].items() if lg in w.competitions and (
        (d["home_board"] == b and not w.ftp_config["boards"][b].get("plays_during_home_league")) or
        (lg == "ipl" and d["home_board"] != b and not w.ftp_config["boards"][b].get("plays_during_ipl")))] for b in boards}
    return jsonify(cycle=dict(start=first, end=last), tours=tours, events=events,
                   editions=eds, boards=[dict(id=b, name=w.teams[b].name) for b in boards], hard_blocks=hard,
                   names={t: x.name for t, x in w.teams.items()}, team=team, team_name=name(w, team),
                   team_kind=w.teams[team].kind, team_fixtures=team_fx, today=w.date.__dict__)


ORG.init(W=W, my_team=my_team, LOCK=LOCK, save_soon=save_soon, name=name, comp_name=comp_name, role=role, inbox=inbox,
         player_row=player_row, agg_stats=agg_stats, fixture_view=fixture_view, career_brief=career_brief, main_format=main_format)
app.register_blueprint(ORG.bp)


def main(port: int | None = None, on_ready=None):
    """Runs the server. on_ready(url): called once it is listening (the desktop launcher opens the browser)."""
    SUP.start_log(VERSION)                             # what it prints goes to saves/logs/game.log too
    if not WEB:                                        # the web version: challenges only, no world, saves or model
        STATS.preload()                                # the real match records load in the background
        slot = STATE["slot"] or SAVES.last()
        if STATE["slot"]:                              # one fixed save (CRICKET_SAVE): straight into it
            threading.Thread(target=W, daemon=True).start()
        elif slot:                                     # the last game played, so Continue is quick
            preload(slot)
        threading.Thread(target=LM.load, daemon=True).start()   # the ratings model too
        AHEAD.start()                                  # days played ahead while the manager is idle
    port = port or int(os.environ.get("PORT", 8070))
    url = f"http://127.0.0.1:{port}"
    print(f"Cricket manager on {url}", flush=True)
    if on_ready:
        threading.Timer(0.5, on_ready, args=(url,)).start()
    app.run(host="127.0.0.1", port=port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
