"""
One stats engine for every view: the player page, scouting, squads and leaderboards all ask here, so a
number means the same thing wherever it shows.

Rows: one per player x match, from two sources in the same shape
  real   data/seed/real_matches.json.gz (pipeline/export_real_matches.py): careers before the game
  game   world.match_log (every match played in the game, kept for good)
Row = (src, date "YYYY-MM-DD", season, level, comp, team, opp, result, bat, bowl, base, fixture id, player of the match
       (, tot))
  level  test / fc / odi / lista / t20i / t20: the international and domestic version of each format
  comp   canonical competition name: the game's name where the game has that competition (so a filter
         spans real and game records), else the real one
  bat    [[pos, runs, balls, out, fours, sixes, cvap | None, inn, ph], ...] one per innings
  bowl   [[balls, runs, wkts, cvap | None, inn, ph], ...]
  base   multi-day: [runs, dismissals] of positions 1-6 of both sides (Match Factor's yardstick)
  inn    the match's innings number; ph limited overs, per phase (powerplay, middle, death) the innings' own
         numbers in the same order ([runs, balls, out, 4s, 6s, cvap] / [balls, runs, wkts, cvap]). Either may be
         missing (older records): an innings without them drops out when a filter needs them.
  tot    real season tables without match detail (Ranji, Duleep, CSA, NCL ... and Afghanistan's international
         careers): one row per competition and season holding its totals (export_real_matches). opp and result are
         null and bat / bowl empty, so an opponent, result, phase, innings or position filter leaves it out. The
         numbers that need the match (Impact, Match Factor) are estimated from its totals (webapp/estimates.py,
         tot["est"]); est_m counts the matches whose numbers are estimated. Its runs count in the strike rate only
         where its balls faced are known.

Filters: match-level (format, competitions, opponent, seasons from-to, result) and innings-level (phase,
batting first or second, batting position). A phase filter puts the phase's numbers in place of the innings'.

Derived stats
  Impact     in runs: CVAP where there is CVAP (real T20 / ODI data; every limited-overs match in the game,
             engine/match/cvap.py); in multi-day cricket runs above the top-6 average (batting) and wickets x that
             average minus runs conceded (bowling). imp / bimp the total, imp_m / bimp_m a match (of the matches
             that have it)
  Impact/dis batting CVAP per dismissal (cvap_pd)
  Impact/ov  bowling CVAP per over (bcvap_ov)
  MF         Match Factor (multi-day): runs / (dismissals x the match's top-6 average, his own innings left
             out); 1 = an average top-6 batter in the same matches
  Bowl MF    the same yardstick for bowlers: (wickets x top-6 average) / runs conceded
"""
from __future__ import annotations

import gzip
import json
import threading
from collections import defaultdict
from datetime import date, timedelta

from engine.paths import DATA  # noqa: E402  (the bundle's data when packaged)
import estimates  # noqa: E402  (the season tables' estimated Impact and Match Factor)

REAL_FILE = DATA / "seed" / "real_matches.json.gz"
EST_FILE = DATA / "stats" / "impact_estimates.json"

LEVELS = {"test": "Test", "fc": "First-class", "odi": "ODI", "lista": "List A", "t20i": "T20I", "t20": "T20"}
FAMILIES = {"multi": ("test", "fc"), "oneday": ("odi", "lista"), "t20s": ("t20i", "t20")}
FAMILY_NAME = {"multi": "All multi-day", "oneday": "All one-day", "t20s": "All T20"}
FAMILY_OF = {lv: fam for fam, lvs in FAMILIES.items() for lv in lvs}
SKILL_FAMILY = {"test": "multi", "odi": "oneday", "t20": "t20s"}       # the ratings' formats
REAL_COMP = {      # real competition code -> the game's competition name (or a readable one)
    "Test": "Test cricket", "ODI": "One-Day Internationals", "T20I": "T20 Internationals",
    "County": "England first-class", "Shield": "Australia first-class", "Plunket": "New Zealand first-class",
    "SL First-class": "Sri Lanka first-class", "County OD": "England List A", "Australia OD": "Australia List A",
    "SL One-day": "Sri Lanka List A", "Ireland OD": "Ireland List A", "Blast": "England T20", "SMAT": "India T20",
    "Intercontinental": "ICC Intercontinental Cup", "Associate OD": "Associate one-day", "Other FC": "Other first-class",
    # season tables (player_attributes/summary.py)
    "Ranji": "India first-class", "VHT": "India List A", "Duleep": "Duleep Trophy",
    "QeA": "Pakistan first-class", "Pakistan Cup": "Pakistan List A",
    "NCL": "Bangladesh first-class", "Ford Trophy": "New Zealand List A",
    "CSA 4-Day": "South Africa first-class", "CSA One-Day": "South Africa List A",
    "Logan Cup": "Zimbabwe first-class", "Pro50": "Zimbabwe List A",
    "WI 4-Day": "West Indies first-class", "Super50": "West Indies List A",
    "Ahmad Shah Abdali": "Afghanistan first-class", "Ghazi Amanullah Khan": "Afghanistan List A", "Shpageeza": "Afghanistan T20",
    "A side FC": "A sides first-class", "A side OD": "A sides List A", "A side T20": "A sides T20",
}
GAME_LEVEL = {"first_class": "fc", "odi": "lista", "t20": "t20", "hundred": "t20"}
INTL_LEVEL = {"intl-test": "test", "intl-odi": "odi", "intl-t20": "t20i"}

_REAL: dict = {"raw": None, "rows": {}}
_LOCK = threading.Lock()


def _real_raw():
    if _REAL["raw"] is None:
        with _LOCK:
            if _REAL["raw"] is None:
                raw = json.load(gzip.open(REAL_FILE, "rt", encoding="utf-8"))["players"] if REAL_FILE.exists() else {}
                estimates.annotate(raw, json.loads(EST_FILE.read_text(encoding="utf-8")) if EST_FILE.exists() else None)
                _REAL["raw"] = raw
    return _REAL["raw"]


def preload():
    """The real records and their rows, built in the background at start so the first stats view does not wait."""
    def run():
        for pid in list(_real_raw()):
            real_rows(pid)
    threading.Thread(target=run, daemon=True).start()


def forget():
    """Drops the game rows and views of a world that was put away (another save is opened)."""
    _GAME.update(world=None, done=0, rows=defaultdict(list), gen=_GAME["gen"] + 1)
    _EVERY.clear()
    _SRC.clear()
    _OPTS.clear()


def real_rows(pid):
    if pid not in _REAL["rows"]:
        rows = []
        for x in _real_raw().get(pid, []):
            d, lv, comp, team, opp, res, bat, bowl, base = x[:9]
            rows.append(("real", d, int(d[:4]), lv, REAL_COMP.get(comp, comp), team, opp, res, bat, bowl, base, None, False,
                         x[9] if len(x) > 9 else None, x[10] if len(x) > 10 else None))
        _REAL["rows"][pid] = rows
    return _REAL["rows"][pid]


# ── game rows from the match log, indexed incrementally ──────────────────────────────────────────────────────
_GAME: dict = {"world": None, "done": 0, "rows": defaultdict(list), "gen": 0}


def _iso(s, w, d):
    return (date(s, 1, 1) + timedelta(days=(w - 1) * 7 + d - 1)).isoformat()


def _game_index(world):
    G = _GAME
    if G["world"] is not world:
        G.update(world=world, done=0, rows=defaultdict(list), gen=G["gen"] + 1)
    log = world.match_log
    if G["done"] == len(log):
        return G["rows"]
    from engine.fixtures import league_country
    from engine.venues import country_name
    # where a match was played: its log's, else its fixture's, else (pruned) its competition's when that is one country
    home = {}
    for f in world.fixtures.values():
        if f["source"]["kind"] == "domestic" and f.get("country"):
            home[f["comp"]] = f["country"] if home.get(f["comp"], f["country"]) == f["country"] else None
    home.update({lg: league_country(world, lg) for lg in world.ftp_config.get("leagues", {})})
    tn = {t: x.name for t, x in world.teams.items()}
    cn = {c: x.name for c, x in world.competitions.items()}
    for fid, e in list(log.items())[G["done"]:]:
        lv = INTL_LEVEL.get(e["c"]) or GAME_LEVEL.get(e["r"], "t20")
        d = _iso(*e["d"])
        teams = list(e["x"])
        multi = lv in ("test", "fc")
        host = country_name(e.get("h") or (world.fixtures.get(fid) or {}).get("country") or home.get(e["c"]))
        top = [0, 0]
        if multi:
            for _, bats, _ in e["i"]:
                for b in bats[:6]:
                    top[0] += b[1]
                    top[1] += b[3]
        for team, ids in e["x"].items():
            opp = next((t for t in teams if t != team), None)
            res = "W" if e["w"] == team else "L" if e["w"] else ("D" if e["k"] == "draw" else "T" if e["k"] == "tie" else "N")
            bat, bowl = defaultdict(list), defaultdict(list)
            for n, (bt, bats, bowls) in enumerate(e["i"], 1):
                if bt == team:
                    for pos, b in enumerate(bats, 1):
                        bat[b[0]].append([pos, b[1], b[2], b[3], b[4], b[5], b[6] if len(b) > 6 else None, n,
                                          b[7] if len(b) > 7 else None])
                else:
                    for w in bowls:
                        bowl[w[0]].append([w[1], w[2], w[3], w[4] if len(w) > 4 else None, n, w[5] if len(w) > 5 else None])
            for pid in ids:
                G["rows"][pid].append(("game", d, e["d"][0], lv, cn.get(e["c"], e["c"]), tn.get(team, team), tn.get(opp, opp), res,
                                       bat.get(pid, []), bowl.get(pid, []), top if multi else None, fid, e.get("m") == pid,
                                       None, host))
    G["done"] = len(log)
    return G["rows"]


def game_rows(world, pid):
    return _game_index(world).get(pid, [])


def all_game_players(world):
    return _game_index(world)


def rows_for(world, pid, src="all"):
    if src == "real":
        return real_rows(pid)
    if src == "game":
        return game_rows(world, pid)
    return real_rows(pid) + game_rows(world, pid)


# ── filters, aggregation ───────────────────────────────────────────────────────────────────────────────────
def level_set(fmt):
    if not fmt:
        return None
    return set(FAMILIES.get(fmt, (fmt,)))


def _host(r):
    return r[14] if len(r) > 14 else None


def filt(rows, fmt=None, comp=None, opp=None, season=None, comps=None, y0=None, y1=None, result=None, host=None):
    """Match-level filters. comps: a set of competition names (any of them); y0 / y1 seasons from-to; opp "~": the
    season totals (no opponent); host "~": where the country is not known."""
    lv = level_set(fmt)
    return [r for r in rows if (lv is None or r[3] in lv) and (not comp or r[4] == comp) and (not opp or r[6] == opp or (opp == "~" and r[6] is None))
            and (not season or r[2] == int(season)) and (not comps or r[4] in comps) and (y0 is None or r[2] >= y0)
            and (y1 is None or r[2] <= y1) and (not result or r[7] == result)
            and (not host or _host(r) == host or (host == "~" and _host(r) is None))]


PHASES = ("Powerplay", "Middle overs", "Death overs")
POSITIONS = {"top": (1, 3), "mid": (4, 7), "low": (8, 11)}


def _at(x, i):
    return x[i] if len(x) > i else None


def innings_filter(rows, phase=None, inn=None, pos=None):
    """Innings-level filters -> rows holding only the matching innings (matches with none drop out).
    phase 0-2: limited overs only, the phase's numbers in place of the innings'; inn 1 = batting (bowling) first,
    2 = second (multi-day: the match's innings 1-2 / 3-4); pos: top / mid / low order (batting only)."""
    if phase is None and inn is None and pos is None:
        return rows
    lo, hi = POSITIONS.get(pos, (0, 99))

    def inn_ok(n, multi):
        return inn is None or (n is not None and ((n <= 2) if multi else (n == 1)) == (inn == 1))

    out = []
    for r in rows:
        multi = r[3] in ("test", "fc")
        bat = [b for b in r[8] if (pos is None or lo <= b[0] <= hi) and inn_ok(_at(b, 7), multi)]
        bowl = [w for w in r[9] if inn_ok(_at(w, 4), multi)]
        base = r[10]
        if phase is not None:
            bat = [[b[0], *ph[:5], ph[5]] for b in bat if (p_ := _at(b, 8)) and ((ph := p_[phase])[1] or ph[2])]
            bowl = [list(p_[phase][:4]) for w in bowl if (p_ := _at(w, 5)) and p_[phase][0]]
            base = None
        elif base and len(bat) != len(r[8]):          # keep the yardstick without any of his own top-6 innings
            own = [b for b in r[8] if 0 < b[0] <= 6]
            kept = [b for b in bat if 0 < b[0] <= 6]
            base = [base[0] - sum(b[1] for b in own) + sum(b[1] for b in kept), base[1] - sum(b[3] for b in own) + sum(b[3] for b in kept)]
        if bat or bowl:
            out.append(r[:8] + (bat, bowl, base) + r[11:])
    return out


def spec_rows(rows, F):
    """rows through a filter spec (dict): fmt, comps, opp, y0, y1, result, phase, inn, pos."""
    rows = filt(rows, F.get("fmt"), comps=F.get("comps"), opp=F.get("opp"), y0=F.get("y0"), y1=F.get("y1"), result=F.get("result"))
    return innings_filter(rows, F.get("phase"), F.get("inn"), F.get("pos"))


def spec_key(F):
    return tuple((k, tuple(sorted(v)) if isinstance(v, (set, frozenset, list)) else v) for k, v in sorted(F.items()))


def _own_base(r):
    """The match's top-6 average with this player's own top-6 innings left out."""
    if not r[10]:
        return None
    own_r = sum(b[1] for b in r[8] if 0 < b[0] <= 6)
    own_o = sum(b[3] for b in r[8] if 0 < b[0] <= 6)
    R, O = r[10][0] - own_r, r[10][1] - own_o
    return R / O if O > 0 else None


def _totals(r):
    return r[13] if len(r) > 13 else None


def aggregate(rows):
    m = len(rows)
    inns = no = runs = bf = fours = sixes = fifties = hundreds = ducks = 0
    sr_runs = bd_balls = 0           # runs and balls of the innings whose balls faced are known (strike rate, boundaries)
    hs, hs_no = -1, False
    cv = cv_outs = 0.0
    cv_any = False
    mf_r = mf_e = 0.0
    bb = br = bw = five = binns = 0
    bcv = 0.0
    bcv_balls = 0
    best = None
    bmf_e = bmf_r = 0.0
    imp = bimp = 0.0
    imp_n = bimp_n = est_m = 0       # matches with a batting / bowling Impact; matches estimated from season totals
    potm = 0
    for r in rows:
        potm += r[12]
        tot = _totals(r)
        if tot:
            m += tot["m"] - 1
            est = tot.get("est") or {}
            yard = est.get("yard")
            if est:
                est_m += tot["m"]
            if tot.get("bat"):
                i_, no_, rn, b, f4, s6, h, h_no, c100, c50, c0 = tot["bat"]
                inns += i_; no += no_; runs += rn; bf += b; fours += f4; sixes += s6
                hundreds += c100; fifties += c50; ducks += c0
                if b:
                    sr_runs += rn; bd_balls += b
                if h is not None and (h > hs or (h == hs and h_no)):
                    hs, hs_no = h, h_no
                if est.get("bat") is not None or yard:
                    imp_n += tot["m"]
                if est.get("bat") is not None:
                    cv += est["bat"]; cv_outs += i_ - no_; cv_any = True; imp += est["bat"]
                elif yard:
                    mf_r += rn; mf_e += (i_ - no_) * yard; imp += rn - (i_ - no_) * yard
            if tot.get("bowl"):
                bi, b, rn, w, best_w, best_r, f5 = tot["bowl"]
                binns += bi; bb += b; br += rn; bw += w; five += f5
                if best_w is not None and (best is None or (best_w, -best_r) > (best[0], -best[1])):
                    best = (best_w, best_r)
                if est.get("bowl") is not None or yard:
                    bimp_n += tot["m"]
                if est.get("bowl") is not None:
                    bcv += est["bowl"]; bcv_balls += b; bimp += est["bowl"]
                elif yard:
                    bmf_e += w * yard; bmf_r += rn; bimp += w * yard - rn
            continue
        base = _own_base(r) if r[10] else None
        measured = bool(base) or any(x[6] is not None for x in r[8]) or any(x[3] is not None for x in r[9]) or not (r[8] or r[9])
        imp_n += measured; bimp_n += measured
        for x in r[8]:
            pos, rn, b, out, f4, s6, c = x[:7]
            sr_runs += rn; bd_balls += b
            inns += 1
            no += not out
            runs += rn; bf += b; fours += f4; sixes += s6
            hundreds += rn >= 100
            fifties += 50 <= rn < 100
            ducks += rn == 0 and out
            if rn > hs or (rn == hs and not out):
                hs, hs_no = rn, not out
            if c is not None:
                cv += c; cv_outs += out; cv_any = True; imp += c
            elif base:
                imp += rn - out * base
            if base:
                mf_r += rn; mf_e += out * base
        for x in r[9]:
            b, rn, w, c = x[:4]
            binns += b > 0
            bb += b; br += rn; bw += w
            five += w >= 5
            if best is None or (w, -rn) > (best[0], -best[1]):
                best = (w, rn)
            if c is not None:
                bcv += c; bcv_balls += b; bimp += c
            elif base:
                bimp += w * base - rn
            if base:
                bmf_e += w * base; bmf_r += rn
    outs = inns - no
    return dict(
        m=m, potm=potm, inns=inns, no=no, runs=runs, bf=bf, hs=f"{hs}{'*' if hs_no else ''}" if inns else None,
        avg=round(runs / outs, 2) if outs else None, sr=round(100 * sr_runs / bd_balls, 1) if bd_balls else None,
        hundreds=hundreds, fifties=fifties, ducks=ducks, fours=fours, sixes=sixes,
        bdry=round(100 * (fours + sixes) / bd_balls, 1) if bd_balls else None,
        bpb=round(bd_balls / (fours + sixes), 1) if fours + sixes and bd_balls else None,
        binns=binns,
        cvap=round(cv, 1) if cv_any else None, cvap_pd=round(cv / cv_outs, 2) if cv_any and cv_outs else None,
        mf=round(mf_r / mf_e, 2) if mf_e else None,
        bb=bb, br=br, bwk=bw, bavg=round(br / bw, 2) if bw else None, econ=round(6 * br / bb, 2) if bb else None,
        bsr=round(bb / bw, 1) if bw else None, best=f"{best[0]}/{best[1]}" if best else None, five=five,
        bcvap=round(bcv, 1) if bcv_balls else None, bcvap_ov=round(6 * bcv / bcv_balls, 2) if bcv_balls else None,
        bmf=round(bmf_e / bmf_r, 2) if bmf_r and bmf_e else None,
        imp=round(imp, 1) if imp_n and inns else None, imp_m=round(imp / imp_n, 1) if imp_n and inns else None,
        bimp=round(bimp, 1) if bimp_n and bb else None, bimp_m=round(bimp / bimp_n, 1) if bimp_n and bb else None,
        est_m=est_m)


# rate stats need a sample before a player is ranked on them (leaderboards, scouting sorts)
MINS = {"avg": ("inns", 10), "sr": ("bf", 250), "cvap_pd": ("inns", 10), "mf": ("inns", 10), "bdry": ("bf", 250), "bpb": ("bf", 250),
        "bavg": ("bwk", 10), "econ": ("bb", 300), "bsr": ("bwk", 10), "bcvap_ov": ("bb", 300), "bmf": ("bwk", 10),
        "imp_m": ("inns", 10), "bimp_m": ("bb", 300)}


def qualifies(agg, stat):
    k, n = MINS.get(stat, (None, 0))
    return k is None or (agg.get(k) or 0) >= n


RESULTS = {"W": "Won", "L": "Lost", "D": "Drawn", "T": "Tied", "N": "No result"}
GROUPS = {
    "fmt": lambda r: (("0" if r[0] == "real" else "1") + "|" + str(list(LEVELS).index(r[3])), LEVELS[r[3]] + (" · game" if r[0] == "game" else "")),
    "season": lambda r: (str(r[2]), str(r[2])),
    "comp": lambda r: (r[4], r[4]),
    "opp": lambda r: (r[6] or "~", f"v {r[6]}" if r[6] else "Season totals (no match detail)"),
    "host": lambda r: (_host(r) or "~", f"in {_host(r)}" if _host(r) else "Country not known"),
    "team": lambda r: (r[5] or "~", r[5] or "Team not known"),
    "result": lambda r: (r[7] or "~", RESULTS.get(r[7], "Season totals (no match detail)")),
    "match": lambda r: (r[1] + "|" + (r[11] or r[6] or r[4]),
                        f"{r[1]} · v {r[6]} · {r[4]}" if not _totals(r) else f"{r[4]} {_totals(r).get('span') or r[2]} · season totals"),
}


def player_stats(world, pid, src="all", fmt=None, comp=None, opp=None, season=None, group="fmt", host=None):
    base = rows_for(world, pid, src)
    by_fmt = filt(base, fmt)
    by_comp = filt(by_fmt, comp=comp)
    rows = filt(by_comp, opp=opp, season=season, host=host)
    groups = defaultdict(list)
    key = GROUPS.get(group, GROUPS["fmt"])
    for r in rows:
        groups[key(r)].append(r)
    if group in ("season", "match"):
        order = sorted(groups, key=lambda k: k[0], reverse=True)
    elif group in ("comp", "opp", "host", "team"):           # most played first, the unknowns last
        order = sorted(groups, key=lambda k: (k[0] == "~", -len(groups[k]), k[0]))
    else:
        order = sorted(groups, key=lambda k: (list(RESULTS).index(k[0]) if k[0] in RESULTS else 9) if group == "result" else k[0])
    lv = {r[3] for r in rows}
    return dict(
        total=aggregate(rows), groups=[dict(key=k[0], label=k[1], **aggregate(groups[k])) for k in order],
        options=dict(comps=sorted({r[4] for r in by_fmt}), opps=sorted({r[6] for r in by_comp if r[6]}),
                     seasons=sorted({r[2] for r in by_fmt}, reverse=True),
                     hosts=sorted({_host(r) for r in by_comp if _host(r)}),
                     levels=[k for k in LEVELS if any(r[3] == k for r in base)]),
        show=dict(cvap=bool(lv & {"odi", "t20i", "t20"}) or any(b[6] is not None for r in rows for b in r[8])
                  or any("bat" in e or "bowl" in e for r in rows if (e := (_totals(r) or {}).get("est"))),
                  mf=bool(lv & {"test", "fc"}), potm=any(r[0] == "game" for r in rows)))


def impact(r):
    """(batting, bowling) impact of one match in runs: CVAP where available, else the Match Factor yardstick."""
    base = _own_base(r) if r[10] else None
    bat = bowl = None
    if r[8]:
        cs = [b[6] for b in r[8] if b[6] is not None]
        if cs:
            bat = round(sum(cs), 1)
        elif base:
            bat = round(sum(b[1] - b[3] * base for b in r[8]), 1)
    if r[9]:
        cs = [b[3] for b in r[9] if b[3] is not None]
        if cs:
            bowl = round(sum(cs), 1)
        elif base:
            bowl = round(sum(b[2] * base - b[1] for b in r[9]), 1)
    return bat, bowl


def recent_matches(world, pid, src="real", fmt=None, n=20):
    rows = sorted((r for r in filt(rows_for(world, pid, src), fmt) if not _totals(r)), key=lambda r: r[1])[-n:]
    out = []
    for r in reversed(rows):
        bi, wi = impact(r)
        out.append(dict(src=r[0], date=r[1], level=r[3], level_name=LEVELS[r[3]], comp=r[4], team=r[5], opp=r[6], result=r[7],
                        bat=[f"{b[1]}{'' if b[3] else '*'} ({b[2]})" for b in r[8]],
                        bowl=[f"{w[2]}/{w[1]} ({w[0] // 6}.{w[0] % 6})" for w in r[9]], bat_imp=bi, bowl_imp=wi, fixture=r[11],
                        potm=r[12]))
    return out


_EVERY: dict = {}


def everyone(world, src, fmt=None, comp=None, season=None, spec=None):
    """Aggregates of every player with matching rows (scouting, leaderboards). Kept per filter; when matches have
    been played since, only the players with new game rows are aggregated again.
    spec: a filter spec (spec_rows) in place of fmt / comp / season."""
    game = all_game_players(world)
    key = (id(world), _GAME["gen"], src, fmt, comp, season, spec_key(spec) if spec else None)
    n = len(world.match_log)
    hit = _EVERY.get(key)
    if hit is not None and hit["n"] == n:
        return hit["out"]
    if src not in ("game", "all"):
        game = {}
    if hit is not None:
        out, cnt = dict(hit["out"]), dict(hit["cnt"])
        ids = [pid for pid, rows in game.items() if cnt.get(pid, 0) != len(rows)]
    else:
        out, cnt = {}, {}
        ids = set(game)
        if src in ("real", "all"):
            ids |= set(_real_raw())
    for pid in ids:
        rows = rows_for(world, pid, src)
        rows = spec_rows(rows, spec) if spec else filt(rows, fmt, comp=comp, season=season)
        if rows:
            out[pid] = aggregate(rows)
        else:
            out.pop(pid, None)
        if pid in game:
            cnt[pid] = len(game[pid])
    if hit is None and len(_EVERY) > 40:
        _EVERY.clear()
    _EVERY[key] = dict(n=n, out=out, cnt=cnt)
    return out


_SRC: dict = {}


def edition(world, sid, fids):
    """Aggregates of every player in one edition's matches (fids: its fixture ids). Editions are not calendar years:
    a window that wraps over the new year (Sheffield Shield, Ranji Trophy, BBL) has matches in two, so a competition's
    leaders go by its fixtures, not by comp and season. Kept until a match is played."""
    key = (id(world), _GAME["gen"], sid)
    n = len(world.match_log)
    hit = _SRC.get(key)
    if hit is not None and hit["n"] == n:
        return hit["out"]
    out = {}
    for pid, rows in all_game_players(world).items():
        mine = [r for r in rows if r[11] in fids]
        if mine:
            out[pid] = aggregate(mine)
    if len(_SRC) > 40:
        _SRC.clear()
    _SRC[key] = dict(n=n, out=out)
    return out


_OPTS: dict = {}


def real_splits():
    """Whether the real records carry innings numbers and phase splits (export version 2)."""
    for rows in _real_raw().values():
        for r in rows:
            if r[6] or r[7]:
                return len((r[6] or r[7])[0]) > (7 if r[6] else 4)
    return False


def _options(rows_by_pid, lv, comps, opps, years):
    for rows in rows_by_pid:
        for r in rows:
            if lv is None or r[3] in lv:
                comps.add(r[4]); years.add(r[2])
                if r[6]:
                    opps.add(r[6])


_REAL_OPTS: dict = {}


def grid_options(world, src, fmt=None):
    """What a stats grid's filters can offer for a source and format: competitions, opponents, seasons, and
    whether the records carry innings numbers and phase splits (game matches always do; real ones once the real-match
    export has them). Cached until a match is played (the real records' part for good)."""
    key = (id(world), len(world.match_log), src, fmt)
    if key not in _OPTS:
        lv = level_set(fmt)
        comps, opps, years = set(), set(), set()
        if src in ("game", "all"):
            _options(all_game_players(world).values(), lv, comps, opps, years)
        if src in ("real", "all"):
            if fmt not in _REAL_OPTS:
                rc, ro, ry = set(), set(), set()
                _options((real_rows(pid) for pid in list(_real_raw())), lv, rc, ro, ry)
                _REAL_OPTS[fmt] = (rc, ro, ry, real_splits())
            rc, ro, ry, _ = _REAL_OPTS[fmt]
            comps |= rc; opps |= ro; years |= ry
        if len(_OPTS) > 20:
            _OPTS.clear()
        _OPTS[key] = dict(comps=sorted(comps), opps=sorted(opps), years=[min(years), max(years)] if years else None,
                          phases=src == "game" or _REAL_OPTS[fmt][3])
    return _OPTS[key]


_REAL_YEARS: list = []


def seasons(world, src):
    ys = set()
    if src in ("game", "all"):
        ys |= {e["d"][0] for e in world.match_log.values()}
    if src in ("real", "all"):
        if not _REAL_YEARS:
            _REAL_YEARS.append({int(r[0][:4]) for rows in _real_raw().values() for r in rows})
        ys |= _REAL_YEARS[0]
    return sorted(ys, reverse=True)
