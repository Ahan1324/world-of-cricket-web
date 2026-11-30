"""
ICC events as they are played: who takes part, the stages and the knockouts (data/ftp/events.json).

An edition is an event in a published FTP cycle (engine/ftp/generator.py): {id, event, name, format, hosts,
participants (the sides the FTP blocked for it), reservation, start, weeks}. When its fixtures are made
(fixtures.sync, a few weeks before it starts) its field is decided and kept on it (field), best ranked first
(engine/rankings.py):
  direct places   the hosts, the previous edition's second-stage sides (previous_top), then the ranking (ranked: that
                  many more; ranked_to: until there are this many)
  qualifier       a pathway event held before its event: its field is the sides it blocked that are not in the direct
                  places of the event's next edition (kept on it: direct), World Cup League 2's top sides first
                  (engine/ftp/pathway.py), then best ranked, up to its size. Its top
                  sides fill the event's other places (regional: the top places[region] of each region; otherwise the
                  final's winner, runner-up and the rest of the Super Six in order). A side it did not block (busy
                  when it was placed) keeps a direct place.
  no qualifier    held (or placed) the ranking fills the field.
  top6 / top8     the hosts, then the best ranked of the sides blocked.
  WTC final       the top two of the cycle's table, when it is played.

Stages (stages.kind):
  groups       snake-seeded groups (A, B ...), round robins; the top `advance` into semi-finals (two groups: A1 v B2,
               B1 v A2; one group: 1 v 4, 2 v 3), a final, and a third-place match with bronze
  super_six    groups; the top `advance` of each into one Super Six (group S) carrying their results against each other,
               each playing the sides from the other group; semi-finals 1 v 4, 2 v 3 (ko final: the top two meet in a final)
  super_eight  four groups; the top two into two Super 8 groups (SA: A1 B2 C1 D2, SB: B1 A2 D1 C2); semi-finals
               SA1 v SB2, SB1 v SA2
  round_robin  one league of everyone; semi-finals 1 v 4, 2 v 3
  quarter_finals  groups; quarter-finals (two groups of the top four: A1 v B4, B2 v A3, A2 v B3, B1 v A4; four groups
               of the top two: A1 v B2, C1 v D2, B1 v A2, D1 v C2), semi-finals, final
  regional     one group per ICC region (data/ftp/boards.json region), a double round robin with three sides or fewer
  final        one match
Placeholders: "<group>#<place>" (once all the group's matches are played), "WTC#1", "Winner SF1", "Loser SF2". Places
go on points, then net run rate. A knockout without a result goes to the side placed higher (listed first).

Days: a round of a group's matches can share a day with other groups' (no side twice a day, at most PER_DAY matches),
every side gets REST days between matches, and the schedule is spread over the event's weeks with the final on its
last day (it runs over if it cannot fit). The edition keeps its outcome when its last match is played (result).
An edition keeps the format and size it was placed with (stages, teams): the ICC can change an event's
(engine/org/proposals.py), and editions not started yet take the change if their weeks allow.
"""
from __future__ import annotations

import math
import re

from . import match_rules as MR
from . import rankings as RK
from .dates import d_abs, day_of

PER_DAY = {"t20": 4, "odi": 2, "test": 1}
REST = {"t20": 2, "odi": 2, "test": 6}
STAGE_GAP = 2
REGIONS = {"europe": "Europe", "africa": "Africa", "asia_eap": "Asia and East Asia-Pacific", "americas": "Americas"}


def config(world, e: dict) -> dict:
    return world.ftp_config["events"].get(e["event"], {})


def stages_of(world, e: dict) -> dict:
    return e.get("stages") or config(world, e).get("stages") or {}


def size_of(world, e: dict) -> int | None:
    return e.get("teams") or config(world, e).get("teams")


def editions(world) -> list[dict]:
    out = {e["id"]: e for c in world.ftp.get("cycles", {}).values() for e in c["events"]}
    return sorted(out.values(), key=lambda e: (d_abs(e["start"]), e["id"]))


def find(world, sid: str) -> dict | None:
    return next((e for e in editions(world) if e["id"] == sid), None)


def teams_of(e: dict) -> list[str]:
    """The sides in an edition: its field once decided, else the sides the FTP blocked for it."""
    return e.get("field") or e["participants"]


def plays(world, fmt: str) -> list[str]:
    return [b for b, d in world.ftp_config["boards"].items() if b in world.teams and fmt in d.get("formats", ("test", "odi", "t20"))]


def _last(world, event: str, before: int, after: int | None = None) -> dict | None:
    eds = [e for e in editions(world) if e["event"] == event and d_abs(e["start"]) < before
           and (after is None or d_abs(e["start"]) > after)]
    return eds[-1] if eds else None


def _next(world, event: str, after: int) -> dict | None:
    return next((e for e in editions(world) if e["event"] == event and d_abs(e["start"]) > after), None)


# ── the field ────────────────────────────────────────────────────────────────
def direct_places(world, event: str, hosts, before: int) -> list[str]:
    cfg = world.ftp_config["events"][event]
    fmt, D = cfg["format"], cfg.get("direct", {})
    pool = plays(world, fmt)
    listed = {h for grp in cfg.get("hosts", []) for h in grp}       # a co-host off the rotation (Namibia 2027) qualifies
    out = [h for h in hosts if h in pool and h in listed] if D.get("hosts", True) else []
    if D.get("previous_top"):
        prev = _last(world, event, before)
        for t in ((prev or {}).get("result") or {}).get("second_stage", [])[:D["previous_top"]]:
            if t in pool and t not in out:
                out.append(t)
    ranked = [t for t in RK.order(world, fmt, pool) if t not in out]
    if D.get("ranked"):
        out += ranked[:D["ranked"]]
    elif D.get("ranked_to"):
        hosts = [h for h in out if h in hosts]
        out = (hosts + [t for t in out if t not in hosts])[:max(len(hosts), D["ranked_to"])]
        out += [t for t in ranked if t not in out][:max(0, D["ranked_to"] - len(out))]
    return out


def decide_field(world, e: dict) -> list[str]:
    if "field" in e:
        return e["field"]
    cfg, fmt = config(world, e), e["format"]
    pool = plays(world, fmt)
    start = d_abs(e["start"])
    n = size_of(world, e) or len(pool)
    if stages_of(world, e).get("kind") == "final":
        return []
    if cfg.get("qualifies_for"):
        main = _next(world, cfg["qualifies_for"], start)
        direct = direct_places(world, cfg["qualifies_for"], main["hosts"] if main else [], start)
        if main and size_of(world, main):
            direct = direct[:size_of(world, main)]
        e["direct"] = direct
        from .ftp import pathway as PW                   # League 2's top sides first (engine/ftp/pathway.py)
        sure = [b for b in PW.qualifiers(world, e["event"], e["start"]["season"]) if b in pool and b not in direct]
        field = (sure + [b for b in RK.order(world, fmt, e["participants"]) if b in pool and b not in direct and b not in sure])[:n]
    elif cfg.get("qualifier"):
        prev = _last(world, e["event"], start)
        q = _last(world, cfg["qualifier"], start, d_abs(prev["start"]) if prev else None)
        if q and "direct" in q:
            listed = {h for grp in cfg.get("hosts", []) for h in grp}
            direct = [h for h in e["hosts"] if h in pool and h in listed]
            direct += [b for b in q["direct"] if b in pool and b not in direct]
            direct += [b for b in RK.order(world, fmt, pool) if b not in q["participants"] and b not in direct]
        else:
            direct = direct_places(world, e["event"], e["hosts"], start)
        if len(direct) > n:
            hosts = [b for b in direct if b in e["hosts"]]
            direct = hosts + [b for b in RK.order(world, fmt, direct) if b not in hosts][:n - len(hosts)]
        field = direct + [b for b in ((q or {}).get("result") or {}).get("qualified", []) if b not in direct and b in pool][:n - len(direct)]
        field += [b for b in RK.order(world, fmt, pool) if b not in field][:n - len(field)]
    elif cfg.get("participants") in ("top6", "top8"):
        field = [h for h in e["hosts"] if h in pool]
        field += [b for b in RK.order(world, fmt, e["participants"]) if b in pool and b not in field][:n - len(field)]
    else:
        field = [b for b in e["participants"] if b in pool][:n] if size_of(world, e) else [b for b in e["participants"] if b in pool]
    if e["reservation"] == "hard":
        field = [b for b in field if b in e["participants"]]
    e["field"] = RK.order(world, fmt, field)
    return e["field"]


# ── stages ───────────────────────────────────────────────────────────────────
def round_robin(teams: list, double: bool = False) -> list[list[tuple]]:
    """Rounds of a round robin (circle method); nobody plays twice in a round."""
    ts = list(teams) + ([None] if len(teams) % 2 else [])
    n, rounds = len(ts), []
    for r in range(n - 1):
        pairs = []
        for i in range(n // 2):
            a, b = ts[i], ts[n - 1 - i]
            if a is not None and b is not None:
                pairs.append((a, b) if r % 2 == 0 else (b, a))
        rounds.append(pairs)
        ts = [ts[0], ts[-1]] + ts[1:-1]
    if double:
        rounds += [[(b, a) for a, b in r] for r in rounds]
    return rounds


def snake(field: list, n: int) -> list[list]:
    groups = [[] for _ in range(n)]
    for i, t in enumerate(field):
        r, k = divmod(i, n)
        groups[k if r % 2 == 0 else n - 1 - k].append(t)
    return groups


def _merge(per_group: list[tuple[str, str, list]]) -> list[list[tuple]]:
    """Rounds of several groups merged by round number: [(home, away, group, stage)]."""
    out = []
    for g, stage, rounds in per_group:
        for i, r in enumerate(rounds):
            while len(out) <= i:
                out.append([])
            out[i] += [(a, b, g, stage) for a, b in r]
    return out


def plan(world, e: dict) -> list[tuple[str, list[list[tuple]]]]:
    """The edition's stages in order: [(fixture id prefix, rounds)], a round being [(home, away, group, stage)]."""
    field = decide_field(world, e)
    st = stages_of(world, e) or {"kind": "groups", "groups": 2 if len(field) >= 8 else 1, "advance": 2}
    kind = st.get("kind", "groups")
    if kind == "final":
        a, b = ("WTC#1", "WTC#2") if e["event"] == "wtc_final" else (field + ["?", "?"])[:2]
        return [("final", [[(a, b, None, "Final")]])]
    if kind == "regional":
        boards = world.ftp_config["boards"]
        per = []
        for reg in st["places"]:
            ts = [b for b in field if boards[b].get("region") == reg]
            if len(ts) >= 2:
                per.append((reg, f"{REGIONS.get(reg, reg)} Qualifier", round_robin(ts, double=len(ts) <= 3)))
        return [("q", _merge(per))]
    ng = 1 if kind == "round_robin" else st.get("groups", 1)
    while ng > 1 and len(field) < ng * (st.get("advance", 2) + 1):
        ng //= 2
    groups = snake(field, ng)
    letters = "ABCDEFGH"[:ng]
    out = [("g", _merge([(g, f"Group {g}", round_robin(ts)) for g, ts in zip(letters, groups)]))]
    k = st.get("advance", 2)
    semis = None
    if kind == "super_six" and ng == 2:
        rounds = [[(f"A#{i + 1}", f"B#{(i + j) % k + 1}", "S", "Super Six") for i in range(k)] for j in range(k)]
        out.append(("s", rounds))
        if st.get("ko") == "final":
            out.append(("final", [[("S#1", "S#2", None, "Final")]]))
            return out
        semis = [("S#1", "S#4"), ("S#2", "S#3")]
    elif kind == "super_six" and st.get("ko") == "final":       # too few sides for two groups: the top two meet
        out.append(("final", [[("A#1", "A#2", None, "Final")]]))
        return out
    elif kind == "quarter_finals" and ng in (2, 4) and len(groups[-1]) >= (4 if ng == 2 else 2):
        qf = ([("A#1", "B#4"), ("B#2", "A#3"), ("A#2", "B#3"), ("B#1", "A#4")] if ng == 2 else
              [("A#1", "B#2"), ("C#1", "D#2"), ("B#1", "A#2"), ("D#1", "C#2")])
        out.append(("qf", [[(a, b, None, f"Quarter-final {i + 1}") for i, (a, b) in enumerate(qf)]]))
        out.append(("sf", [[("Winner QF1", "Winner QF2", None, "Semi-final 1")], [("Winner QF3", "Winner QF4", None, "Semi-final 2")]]))
        out.append(("final", [[("Winner SF1", "Winner SF2", None, "Final")]]))
        return out
    elif kind == "super_eight" and ng == 4:
        sa, sb = ["A#1", "B#2", "C#1", "D#2"], ["B#1", "A#2", "D#1", "C#2"]
        out.append(("s", _merge([("SA", "Super 8 Group 1", round_robin(sa)), ("SB", "Super 8 Group 2", round_robin(sb))])))
        semis = [("SA#1", "SB#2"), ("SB#1", "SA#2")]
    elif ng == 2:
        semis = [("A#1", "B#2"), ("B#1", "A#2")]
    elif len(groups[0]) >= 4:
        semis = [("A#1", "A#4"), ("A#2", "A#3")]
    if semis:
        out.append(("sf", [[(a, b, None, f"Semi-final {i + 1}")] for i, (a, b) in enumerate(semis)]))
        last = [("Winner SF1", "Winner SF2", None, "Final")]
        if st.get("bronze"):
            last.insert(0, ("Loser SF1", "Loser SF2", None, "Third place"))
        out.append(("final", [last]))
    else:
        out.append(("final", [[("A#1", "A#2", None, "Final")]]))
    return out


def schedule(fmt: str, stages: list, days: int) -> list[list[int]]:
    """A day offset for every match of every stage: rounds in order, no side twice a day or without REST days off,
    at most PER_DAY a day, stages STAGE_GAP days apart; then spread so the last match is on the last day."""
    per, rest = PER_DAY.get(fmt, 2), REST.get(fmt, 2)
    last: dict = {}
    day, out = 0, []
    for si, (_, rounds) in enumerate(stages):
        if si:
            day = max(last.values(), default=-1) + STAGE_GAP + 1
        offs = []
        for r in rounds:
            pending = list(range(len(r)))
            got = {}
            while pending:
                today = [i for i in pending if all(last.get(t, -99) + rest <= day for t in r[i][:2])][:per]
                for i in today:
                    got[i] = day
                    for t in r[i][:2]:
                        last[t] = day
                pending = [i for i in pending if i not in got]
                day += 1
            offs.append([got[i] for i in range(len(r))])
        out.append(offs)
    span = max((d for st in out for r in st for d in r), default=0)
    if 0 < span < days - 1:
        f = (days - 1) / span
        out = [[[int(d * f + 1e-9) for d in r] for r in st] for st in out]
    return out


def needed_weeks(world, event: str, stages: dict, teams: int) -> int:
    """The weeks an event needs in this format and size (its schedule packed, plus a fifth for rest)."""
    cfg = world.ftp_config["events"][event]
    probe = dict(id="probe", event=event, format=cfg["format"], hosts=[], participants=[], reservation="hard",
                 start={"season": 0, "week": 1}, weeks=1, stages=stages, teams=teams, field=[f"#{i}" for i in range(teams)])
    if stages.get("kind") == "regional":
        return cfg["weeks"]
    span = max((d for st in schedule(cfg["format"], plan(world, probe), 0) for r in st for d in r), default=0)
    return max(1, math.ceil((span + 1) * 1.2 / 7))


def fixtures(world, e: dict) -> list[dict]:
    """Every match of an edition, dated (placeholders resolved as the stages finish)."""
    from .fixtures import _fx, match_days
    fmt, eid = e["format"], e["id"]
    stages = plan(world, e)
    days = e["weeks"] * 7 if e["format"] != "test" else 1
    offs = schedule(fmt, stages, days)
    start = d_abs(e["start"])
    boards = world.ftp_config["boards"]
    venues = [boards[h]["venue"] for h in e["hosts"] if h in boards] or [None]
    region_venue = {boards[h].get("region"): boards[h]["venue"] for h in e["hosts"] if h in boards}
    out = []
    for (prefix, rounds), st_offs in zip(stages, offs):
        n = 0
        for r, r_offs in zip(rounds, st_offs):
            for (a, b, g, stage), off in zip(r, r_offs):
                n += 1
                if prefix == "final":
                    fid = f"{eid}-final" if stage == "Final" else f"{eid}-3rd"
                elif prefix in ("sf", "qf"):
                    fid = f"{eid}-{prefix}{stage[-1]}"
                else:
                    fid = f"{eid}-{prefix}{n:02d}"
                if prefix == "q":
                    country = region_venue.get(g) or (boards[a]["venue"] if a in boards else venues[0])
                elif prefix == "g":
                    country = venues["ABCDEFGH".index(g) % len(venues)]
                elif prefix in ("sf", "qf"):
                    country = venues[(int(stage[-1]) - 1) % len(venues)]
                else:
                    country = venues[0]
                rules = MR.t20_format(world, "intl-t20") if fmt == "t20" else fmt
                out.append(_fx(fid, f"intl-{fmt}", rules, stage, a, b, day_of(start + off), "icc", eid,
                               match_days(world, fmt), group=g, country=country))
    return out


# ── tables and placeholders ──────────────────────────────────────────────────
def _fx_of(world, sid: str) -> list[dict]:
    return [f for f in world.fixtures.values() if f["source"]["id"] == sid]


def group_table(world, sid: str, g: str, complete: bool = False) -> list[dict] | None:
    """A group's table (the Super Six with its carried results). complete: None until every match counted is played."""
    from .fixtures import table_of
    fx = _fx_of(world, sid)
    mine = [f for f in fx if f.get("group") == g]
    if g == "S" and mine:           # only once both groups are done: their top sides carry their results
        e = find(world, sid)
        k = config(world, e).get("stages", {}).get("advance", 3) if e else 3
        teams = set()
        for x in "AB":
            tab = group_table(world, sid, x, complete=True)
            if tab is None:
                return None
            teams |= {r["team"] for r in tab[:k]}
        carried = [f for f in fx if f.get("group") in ("A", "B") and f["home"] in teams and f["away"] in teams]
        mine = mine + carried
    if not mine:
        return None
    if complete and any(f["status"] != "played" for f in mine):
        return None
    return [r for r in table_of(mine) if "#" not in r["team"]]


def tables(world, sid: str) -> dict[str, list[dict]]:
    """Every group's table of an edition, by label (Group A, Super Six ...)."""
    out = {}
    fx = sorted(_fx_of(world, sid), key=lambda f: (d_abs(f["date"]), f["id"]))
    seen = []
    for f in fx:
        if f.get("group") and f["group"] not in seen:
            seen.append(f["group"])
    for g in seen:
        stage = next(f["stage"] for f in fx if f.get("group") == g)
        out[stage] = group_table(world, sid, g) or []
    return out


def token(world, sid: str, t: str) -> str | None:
    from .fixtures import _winner
    m = re.match(r"^(.+)#(\d+)$", t)
    if m:
        g, n = m.group(1), int(m.group(2))
        if g == "WTC":
            f = next((x for x in _fx_of(world, sid) if x["stage"] == "Final"), None)
            cyc = RK.wtc_cycle(d_abs(f["date"])) if f else world.date.season
            fin = RK.wtc_finalists(world, cyc)
            return fin[n - 1] if len(fin) >= n else None
        tab = group_table(world, sid, g, complete=True)
        return tab[n - 1]["team"] if tab and len(tab) >= n else None
    wl = re.match(r"^(Winner|Loser) (.+)$", t)
    if wl:
        return _winner(world, sid, wl.group(2), loser=wl.group(1) == "Loser")
    return None


def resolve(world, f: dict) -> bool:
    """Fills an ICC fixture's placeholders. False if they can't be resolved yet."""
    for side in ("home", "away"):
        if f[side] in world.teams:
            continue
        team = token(world, f["source"]["id"], f[side])
        if team is None:
            return False
        f[side] = team
    if f["stage"] == "Final" and f.get("group") is None:
        e = find(world, f["source"]["id"])
        if e is not None and not e.get("field"):
            e["field"] = [f["home"], f["away"]]
    return f["home"] != f["away"]


# ── outcome ──────────────────────────────────────────────────────────────────
def on_played(world, f: dict) -> None:
    """Keeps an edition's outcome on it once its last match is played: champion, runner-up, semi-finalists, its
    second-stage sides and (a qualifier) the sides that went through, best first."""
    sid = f["source"]["id"]
    fx = _fx_of(world, sid)
    if any(x["status"] != "played" for x in fx):
        return
    e = find(world, sid)
    if e is None or e.get("result"):
        return
    cfg = config(world, e)
    res = {}
    fin = next((x for x in fx if x["stage"] == "Final"), None)
    if fin and fin.get("result"):
        w = fin["result"].get("winner") or fin["result"].get("tiebreak")
        if w is None and e["event"] != "wtc_final":
            w = fin["home"]
        res["champion"] = w
        res["runner_up"] = None if w is None else (fin["away"] if w == fin["home"] else fin["home"])
        if w is None:
            res["shared"] = [fin["home"], fin["away"]]
    res["semi"] = sorted({t for x in fx if x["stage"].startswith("Semi") for t in (x["home"], x["away"])})
    groups = {x.get("group") for x in fx}
    res["second_stage"] = [r["team"] for g in ("S", "SA", "SB") if g in groups for r in (group_table(world, sid, g) or [])]
    if cfg.get("qualifies_for"):
        st = cfg["stages"]
        if st.get("kind") == "regional":
            q = []
            boards = world.ftp_config["boards"]
            for reg, k in st["places"].items():
                alone = [b for b in e.get("field", []) if boards[b].get("region") == reg]
                q += [r["team"] for r in (group_table(world, sid, reg) or [])[:k]] if len(alone) > 1 else alone[:k]
        else:
            order = [r["team"] for r in (group_table(world, sid, "S" if "S" in groups else "A") or [])]
            top = [t for t in (res.get("champion"), res.get("runner_up")) if t]
            q = top + [t for t in order if t not in top]
        res["qualified"] = q
    e["result"] = res
