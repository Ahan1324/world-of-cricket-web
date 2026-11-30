"""
The start screen's team preview: where a side stands before a career with it begins. Read from the starting world
(nothing in it is changed, since the same world becomes the new game) and the real ball-by-ball records
(data/seed/real_matches.json.gz): squad strength against its peers by format, money, fans, ICC rankings, key players,
young talent and veterans, real results by season and finals won, the first fixtures, a difficulty and the pros and
cons that make it up.

Peers: a franchise's league, a domestic club's board, a national side's fellow national sides.
"""
from __future__ import annotations

import re
import threading
from collections import Counter, defaultdict
from datetime import date

from engine import rankings as RK
from engine import selection as SEL
from engine.dates import d_abs

import stats as STATS

FMTS = ("test", "odi", "t20")
FMT_NAME = {"test": "Test", "odi": "ODI", "t20": "T20"}
FAMILY = {"test": "test", "fc": "test", "odi": "odi", "lista": "odi", "t20": "t20", "t20i": "t20"}
# real competitions with a final, so the last match of an edition decides the title
FINALS = {"IPL", "BBL", "BPL", "CPL", "PSL", "SA20", "IL20", "MLC", "LPL", "Hundred", "SuperSmash", "CSA T20", "Blast",
          "SMAT", "County OD", "Australia OD", "Shield", "NPL", "ETPL", "MSL", "SL T20", "Ireland T20"}
ALIASES = {      # the franchise's earlier names in the real records
    "Punjab Kings": ["Kings XI Punjab"], "Delhi Capitals": ["Delhi Daredevils"],
    "Royal Challengers Bengaluru": ["Royal Challengers Bangalore"],
}
ICC_EVENTS = ("World Cup", "Champions Trophy", "World Test Championship")
LEVELS = [(0.2, 1, "Easy"), (0.4, 2, "Comfortable"), (0.6, 3, "Challenging"), (0.8, 4, "Hard"), (9, 5, "Very hard")]


# ── real history ─────────────────────────────────────────────────────────────────────────────────────────────
_HIST: dict = {"by_team": None, "finals": None}
_LOCK = threading.Lock()


def _history():
    """Every real match once per side: {team name: [(date, comp, family, opp, result)]}, and the finals:
    [(date, comp, winner)] (the last match of each edition of a competition with a final)."""
    if _HIST["by_team"] is None:
        with _LOCK:
            if _HIST["by_team"] is None:
                seen, by_team, by_comp = set(), defaultdict(list), defaultdict(dict)
                for ms in STATS._real_raw().values():
                    for x in ms:
                        d, lv, comp, team, opp, res = x[:6]
                        if opp is None or (d, comp, team, opp) in seen:
                            continue
                        seen.add((d, comp, team, opp))
                        by_team[team].append((d, comp, FAMILY.get(lv, "t20"), opp, res))
                        if comp in FINALS:
                            k = (d, frozenset((team, opp)))
                            if res in ("W", "L") and k not in by_comp[comp]:
                                by_comp[comp][k] = team if res == "W" else opp
                finals = []
                for comp, games in by_comp.items():
                    rows = sorted(games.items(), key=lambda kv: kv[0][0])
                    for i, ((d, _), winner) in enumerate(rows):       # an edition ends where play stops for 4 months
                        nxt = rows[i + 1][0][0] if i + 1 < len(rows) else None
                        if nxt is None or (date.fromisoformat(nxt) - date.fromisoformat(d)).days > 120:
                            finals.append((d, comp, winner))
                _HIST.update(by_team=dict(by_team), finals=finals)
    return _HIST


def warm():
    threading.Thread(target=_history, daemon=True).start()


def _icc_titles(w, tid) -> list[dict]:
    """ICC events won since 2016 (the rankings ledger): the winner of each event's last match."""
    last = {}
    for r in (w.meta.get("intl") or {}).get("results", []):
        ev = r[5] or ""
        if "ICC" in ev and any(k in ev for k in ICC_EVENTS) and not any(k in ev for k in ("Qualifier", "League", "Region")):
            if ev not in last or r[0] >= last[ev][0]:
                last[ev] = r
    out = []
    for ev, r in last.items():
        if r[4] in (0.0, 1.0) and (r[2] if r[4] == 1.0 else r[3]) == tid:
            y = re.search(r"((?:19|20)\d\d)(/\d\d)?", ev)       # 2025/26: the final is in 2026
            year = int(y.group(1)) + (1 if y.group(2) else 0) if y else None
            out.append(dict(name=re.sub(r"\s*(19|20)\d\d(/\d\d)?$", "", ev), year=year))
    return sorted(out, key=lambda x: -(x["year"] or 0))


def history(w, t) -> dict:
    """Real results by calendar year (last ten), by format family, and finals won."""
    H = _history()
    names = [t.name, *ALIASES.get(t.name, [])]
    rows = [r for n in names for r in H["by_team"].get(n, [])]
    if t.kind == "national":       # internationals only (the A side and domestic games share no name, but be sure)
        rows = [r for r in rows if r[1] in ("Test", "ODI", "T20I", "ODI_A")]
    by_year = defaultdict(Counter)
    by_fam = defaultdict(Counter)
    for d, _, fam, _, res in rows:
        y = int(d[:4])
        by_year[y][res or "N"] += 1
        if y >= w.date.season - 3:
            by_fam[fam][res or "N"] += 1
    years = sorted(by_year)[-10:]
    seasons = [dict(year=y, w=by_year[y]["W"], l=by_year[y]["L"], d=by_year[y]["D"] + by_year[y]["T"], nr=by_year[y]["N"]) for y in years]
    titles = [dict(name=comp, year=int(d[:4])) for d, comp, win in H["finals"] if win in names] if t.kind != "national" else []
    titles = sorted(titles, key=lambda x: -x["year"]) + (_icc_titles(w, t.id) if t.kind == "national" else [])

    def pct(c):
        n = c["W"] + c["L"] + c["D"] + c["T"]
        return None if n == 0 else round(100 * (c["W"] + 0.5 * (c["D"] + c["T"])) / n)
    recent = sum((by_year[y] for y in years if y >= w.date.season - 3), Counter())
    return dict(seasons=seasons, titles=titles, matches=len(rows), first=min(by_year) if by_year else None,
                recent_pct=pct(recent), recent_n=sum(recent.values()),
                by_format={f: dict(w=c["W"], l=c["L"], d=c["D"] + c["T"], pct=pct(c)) for f, c in by_fam.items()})


# ── the squad ────────────────────────────────────────────────────────────────────────────────────────────────
def formats_of(w, t) -> list[str]:
    if t.kind == "national":
        fs = (w.ftp_config.get("boards", {}).get(t.id) or {}).get("formats") or list(FMTS)
    else:
        fs = {w.rules[w.competitions[c].format]["skill_format"] for c in t.competitions if c in w.competitions}
    return [f for f in FMTS if f in fs]


def best_xi(ps, fmt) -> tuple[float, list, float]:
    """A plain best XI (five bowlers, then the six best batters left): its strength (the mean of the batters'
    batting and the bowlers' bowling), its players, and the next five's mean (the bench)."""
    bowl = sorted((p for p in ps if SEL.is_bowler(p)), key=lambda p: -SEL.bowl_rating(p, fmt, True))[:5]
    rest = sorted((p for p in ps if p not in bowl), key=lambda p: -SEL.bat_rating(p, fmt, True))
    bat = rest[:6]
    if not bat or not bowl:
        return 0.0, bat + bowl, 0.0
    s = 0.5 * sum(SEL.bat_rating(p, fmt, True) for p in bat) / len(bat) + 0.5 * sum(SEL.bowl_rating(p, fmt, True) for p in bowl) / len(bowl)
    bench = [max(SEL.bat_rating(p, fmt, True), SEL.bowl_rating(p, fmt, True)) for p in rest[6:11]]
    return s, bat + bowl, (sum(bench) / len(bench) if bench else 0.0)


def peers_of(w, t) -> list:
    """Franchise: its league; domestic club: its board's clubs; full member: the full members; associate: every
    national side."""
    if t.kind == "franchise":
        return [x for x in w.teams.values() if x.kind == "franchise" and x.competitions[:1] == t.competitions[:1]]
    if t.kind == "domestic":
        board = t.id.split("-")[1]
        return [x for x in w.teams.values() if x.kind == "domestic" and x.id.split("-")[1] == board]
    nat = [x for x in w.teams.values() if x.kind == "national"]
    if _associate(w, t):
        return nat
    return [x for x in nat if not _associate(w, x)]


def _associate(w, t) -> bool:
    return t.kind == "national" and bool((w.ftp_config.get("boards", {}).get(t.id) or {}).get("associate"))


def _pool(w, t):
    return [p for p in SEL.pool(w, t.id) if not p.retired]


_XI: dict = {}


def xi_of(w, t, fmt) -> dict:
    """The side's best XI in a format: strength, the gap down to the bench, the XI's mean age."""
    k = (id(w), t.id, fmt)
    if k not in _XI:
        if len(_XI) > 4000:
            _XI.clear()
        s, xi, bench = best_xi(_pool(w, t), fmt)
        ages = [a for p in xi if (a := _age(w, p)) is not None]
        _XI[k] = dict(s=s, gap=s - bench if bench else 0.0, age=sum(ages) / len(ages) if ages else 0.0,
                      old=sum(1 for a in ages if a >= 33), bench=bench)
    return _XI[k]


def _age(w, p):
    return None if p.birth_year is None else w.date.season - p.birth_year


def _rank(v, vals) -> int:
    return 1 + sum(1 for x in vals if x > v)


def _share(v, vals) -> float | None:
    """Where v stands among its peers, 0 the best (highest) to 1 the worst; None when they are all level."""
    if len(vals) < 2 or max(vals) - min(vals) < 1e-9:
        return None
    return (_rank(v, vals) - 1) / (len(vals) - 1)


def _ord(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _record(pid, fmt) -> dict:
    a = STATS.aggregate(STATS.filt(STATS.real_rows(pid), STATS.SKILL_FAMILY[fmt]))
    return {k: a.get(k) for k in ("m", "runs", "avg", "sr", "bwk", "bavg", "econ")}


def preview(w, tid, role, group: str | None = None) -> dict:
    t = w.teams[tid]
    fmts = formats_of(w, t)
    peers = peers_of(w, t)
    ps = _pool(w, t)
    main = max(fmts, key=lambda f: {"t20": 2, "odi": 1, "test": 0}[f] if t.kind != "national" else 0) if fmts else "t20"
    if t.kind == "national":
        main = max(fmts, key=lambda f: (w.ftp_config.get("boards", {}).get(t.id) or {}).get("format_pref", {}).get(f, 0)) if fmts else "t20"

    by_fmt = {}
    for f in fmts:
        ps_f = [x for x in peers if f in formats_of(w, x)]
        others = [xi_of(w, x, f) for x in ps_f]
        vals = [o["s"] for o in others]
        me = xi_of(w, t, f)
        row = dict(rating=round(me["s"], 1), rank=_rank(me["s"], vals), of=len(vals), share=_share(me["s"], vals),
                   peer_avg=round(sum(vals) / len(vals), 1) if vals else None,
                   peer_max=round(max(vals), 1) if vals else None, peer_min=round(min(vals), 1) if vals else None,
                   bench=round(me["bench"], 1), xi_age=round(me["age"], 1) if me["age"] else None, old=me["old"],
                   thin=(_share(-me["gap"], [-o["gap"] for o in others]) or 0) >= 0.75,       # among the biggest drops
                   ageing=me["old"] >= 3 and (_share(me["age"], [o["age"] for o in others]) or 1) <= 0.25)
        if t.kind == "national":
            r = next((x for x in RK.table(w, f) if x["team"] == tid), None)
            row["icc"] = r and dict(rank=r["rank"], rating=r["rating"], of=len(RK.table(w, f)))
        by_fmt[f] = row

    def best(p):
        return max(max(SEL.bat_rating(p, f, True), SEL.bowl_rating(p, f, True)) for f in fmts) if fmts else 0

    def card(p, f=None):
        f = f or max(fmts, key=lambda g: max(SEL.bat_rating(p, g, True), SEL.bowl_rating(p, g, True)))
        s = p.skills.get(f, {})
        ab = s.get("ability") or []
        return dict(id=p.id, name=p.name, age=_age(w, p), role=role(p), nat=p.nationality, fmt=f,
                    bat=round(SEL.bat_rating(p, f, True)), bowl=round(SEL.bowl_rating(p, f, True)), rating=round(best(p)),
                    prime=round(prime(p)) or None, placeholder=p.placeholder, rec=_record(p.id, f))
    # national sides: the players its selectors would look at (the strongest 40), not everyone of the nationality
    core = sorted(ps, key=lambda p: -best(p))[:40 if t.kind == "national" else len(ps)]
    stars = core[:6]
    def prime(p):
        """His best prime (batting, or bowling as the mean of attack and control) over the side's formats."""
        out = 0.0
        for f in fmts:
            s = p.skills.get(f, {})
            ab = s.get("ability") or []
            out = max(out, ab[4] if len(ab) > 4 and ab[4] else 0)
            if SEL.is_bowler(p):
                bw = [s[a][4] for a in ("attack", "control") if len(s.get(a) or []) > 4 and s[a][4]]
                out = max(out, sum(bw) / len(bw) if bw else 0)
        return out
    xi_bar = min((by_fmt[f]["rating"] for f in fmts), default=50)
    young = sorted((p for p in core if (_age(w, p) or 99) <= 23 and p not in stars and prime(p) >= xi_bar),
                   key=lambda p: -prime(p))[:4]
    vets = [p for p in core[:15] if (_age(w, p) or 0) >= 33][:4]
    placeholders = sum(1 for p in core[:20] if p.placeholder)
    foreign = sum(1 for p in core[:15] if t.kind != "national" and p.nationality not in (t.name, _home_of(w, t)))

    org = w.orgs.get(tid) or {}
    p_orgs = [w.orgs.get(x.id) or {} for x in peers]
    def standing(key):
        vals = [o.get(key) or 0 for o in p_orgs]
        v = org.get(key) or 0
        return dict(rank=_rank(v, vals), of=len(vals), share=_share(v, vals), peer_avg=round(sum(vals) / max(len(vals), 1), 1))
    money = dict(cash=org.get("cash"), revenue=org.get("normal"), wages=(org.get("budget") or {}).get("wages"), **standing("normal"))
    fans = dict(level=org.get("fans"), count=org.get("num_fans"), **standing("fans"))
    infl = dict(value=org.get("influence"), **standing("influence"))
    hist = history(w, t)

    # difficulty: mostly the squad against its peers, then the money, then the following
    def sh(x):
        return 0.5 if x is None else x
    sq = sum(sh(r["share"]) for r in by_fmt.values()) / max(len(by_fmt), 1)
    hard = 0.7 * sq + 0.2 * sh(money["share"]) + 0.1 * sh(fans["share"])
    if placeholders >= 4:
        hard += 0.1
    if _associate(w, t):
        hard += 0.15
    hard = max(0.0, min(1.0, hard))
    lvl = next((n, lab) for cut, n, lab in LEVELS if hard < cut)

    pros, cons = _pros_cons(w, t, by_fmt, money, fans, hist, stars, young, vets, placeholders, foreign, card)
    return dict(id=tid, name=t.name, kind=t.kind, group=group, league=_league(w, t), formats=fmts, main=main,
                difficulty=dict(level=lvl[0], label=lvl[1], score=round(hard, 2)),
                strength=by_fmt, money=money, fans=fans, influence=infl,
                squad=dict(size=len(core) if t.kind != "national" else len(ps), placeholders=placeholders, foreign=foreign,
                           stars=[card(p) for p in stars], young=[card(p) for p in young], veterans=[card(p) for p in vets]),
                history=hist, pros=pros, cons=cons, ahead=_ahead(w, t), date=w.date.__dict__)


def _home_of(w, t):
    if t.kind == "domestic":
        b = t.id.split("-")[1]
        return w.teams[b].name if b in w.teams else None
    home = (w.ftp_config.get("leagues", {}).get(t.competitions[0]) or {}).get("home_board") if t.competitions else None
    return w.teams[home].name if home in w.teams else None


def _league(w, t):
    if t.kind == "national":
        return "Associate nation" if _associate(w, t) else "Full member"
    return ", ".join(w.competitions[c].name for c in t.competitions if c in w.competitions)


def _week_after(w, week: int) -> dict:
    """The next time a calendar week comes round, from the game's start."""
    return dict(season=w.date.season + (1 if week < w.date.week else 0), week=week, day=1)


def _ahead(w, t) -> list[dict]:
    """The first year's programme, soonest first: tours and ICC events (national), the league's edition, the
    domestic competitions' windows. [{name, start (a date), detail}]"""
    out = []
    now = (w.date.season, w.date.week)
    if t.kind == "national":
        for cyc in w.ftp.get("cycles", {}).values():
            for tour in cyc.get("tours", []):
                st = (tour["start"]["season"], tour["start"]["week"])
                if t.id in tour["teams"] and now <= st < (now[0] + 1, now[1]):
                    out.append(dict(name=tour["name"], start=dict(tour["start"], day=1),
                                    detail=" · ".join(f"{x['matches']} {FMT_NAME[x['format']]}{'s' if x['matches'] > 1 else ''}"
                                                      for x in tour.get("series", []))))
    elif t.kind == "franchise":
        for c in t.competitions:
            lg = w.ftp_config.get("leagues", {}).get(c) or {}
            if "start_week" in lg:
                where = f" · in {lg['country']}" if lg.get("country") else ""
                out.append(dict(name=w.competitions[c].name if c in w.competitions else c.upper(), start=_week_after(w, lg["start_week"]),
                                detail=f"{lg.get('matches_per_team', '?')} league games, then the playoffs{where}"))
    else:
        dom = (w.lifecycle_config.get("domestic") or {}).get(t.id.split("-")[1]) or {}
        kinds = {"fc": "first-class", "la": "List A", "t20": "T20"}
        for c in t.competitions:
            k = c.rsplit("-", 1)[-1]
            win = (dom.get("windows") or {}).get(k)
            if win:
                out.append(dict(name=w.competitions[c].name if c in w.competitions else kinds.get(k, k),
                                start=_week_after(w, win[0]), detail=f"{(dom.get('matches') or {}).get(k, '?')} matches · {kinds.get(k, k)}"))
    out.sort(key=lambda x: (x["start"]["season"], x["start"]["week"]))
    return out[:8]


def _pros_cons(w, t, by_fmt, money, fans, hist, stars, young, vets, placeholders, foreign, card):
    pros, cons = [], []
    peer = {"franchise": "the league", "domestic": "the domestic game", "national": "the international game"}[t.kind]
    for f, r in by_fmt.items():
        lab = FMT_NAME[f]
        top = r["share"] is not None and (r["rank"] == 1 or r["share"] <= 0.25)
        bot = r["share"] is not None and r["share"] >= 0.75
        icc = f" {_ord(r['icc']['rank'])} in the ICC rankings." if r.get("icc") else ""
        if top:
            pros.append(dict(t=f"{'The strongest' if r['rank'] == 1 else 'A top'} {lab} side", d=f"Best XI rated {_ord(r['rank'])} of {r['of']} in {peer}.{icc}"))
        elif bot:
            cons.append(dict(t=f"A weak {lab} side", d=f"Best XI rated {_ord(r['rank'])} of {r['of']} in {peer}: you start as underdogs.{icc}"))
        if r.get("icc") and not (top or bot):
            if r["icc"]["rank"] <= 3:
                pros.append(dict(t=f"{_ord(r['icc']['rank'])} in the ICC {FMT_NAME[f]} rankings", d="Seeded high for ICC events and big home series."))
            elif r["icc"]["rank"] >= 9:
                cons.append(dict(t=f"{_ord(r['icc']['rank'])} in the ICC {FMT_NAME[f]} rankings", d="Qualification for ICC events is not a given."))
        if r["thin"]:
            cons.append(dict(t=f"Thin {lab} bench", d=f"The next five average {r['bench']:.0f} against the XI's {r['rating']:.0f}: injuries will hurt."))
        if r["ageing"]:
            cons.append(dict(t=f"An ageing {lab} XI", d=f"{r['old']} of the best XI are 33 or older (average age {r['xi_age']})."))
    if money["share"] is not None:
        if money["share"] <= 0.25:
            pros.append(dict(t="Deep pockets", d=f"Revenue {_ord(money['rank'])} of {money['of']}: room for wages, facilities and the academy."))
        elif money["share"] >= 0.75:
            cons.append(dict(t="A tight budget", d=f"Revenue {_ord(money['rank'])} of {money['of']}: every contract counts."))
    if fans["share"] is not None and fans["share"] <= 0.25:
        pros.append(dict(t="A big following", d="Strong crowds and sponsorship, and a patient board."))
    elif fans["share"] is not None and fans["share"] >= 0.75:
        cons.append(dict(t="A small fan base", d="Less money from the gate and sponsors."))
    elite = [p for p in stars if card(p)["rating"] >= 75]
    if elite:
        pros.append(dict(t=f"{len(elite)} star player{'s' if len(elite) > 1 else ''}", d=", ".join(p.name for p in elite[:4]) + "."))
    if len(young) >= 2:
        pros.append(dict(t="Young talent coming through", d=", ".join(p.name for p in young[:3]) + " are 23 or younger."))
    if hist["recent_pct"] is not None and hist["recent_n"] >= 10:
        if hist["recent_pct"] >= 60:
            pros.append(dict(t="A winning habit", d=f"Won {hist['recent_pct']}% of real matches since {w.date.season - 3}."))
        elif hist["recent_pct"] <= 38:
            cons.append(dict(t="Used to losing", d=f"Won {hist['recent_pct']}% of real matches since {w.date.season - 3}."))
    recent_titles = [x for x in hist["titles"] if x.get("year") and x["year"] >= w.date.season - 5]
    if recent_titles:
        pros.append(dict(t="Recent silverware", d=", ".join(f"{x['name']} {x['year']}" for x in recent_titles[:3]) + "."))
    if placeholders:
        cons.append(dict(t=f"{placeholders} stand-in player{'s' if placeholders > 1 else ''}",
                         d="The data has no real record for part of this squad: weak temporary players fill it."))
    if _associate(w, t):
        cons.append(dict(t="Associate status", d="No Test cricket and fewer fixtures against the big sides until you earn more."))
    return pros, cons
