"""
Team rankings per format (the ICC's method) and the World Test Championship.

world.meta["intl"] = {"results": rows, "version": n}. A row is one international result:
  [day, format, team a, team b, score of a (1 won, 0 lost, 0.5 tied or drawn), series id, Tests in the series,
   points a earned, points b earned, kind (m match | t tied match | s series | x manual)]
Seeded from the real results (data/seed/intl_results.json.gz, pipeline/export_intl_results.py) between the game's
national sides, replayed from 2016 to the game's start, then every international the game plays is added (record).
Matches against sides the game does not have are left out: under the ICC's rule a side that beats much weaker ones
gains its own rating + 10 a win, so associates that play dozens of them would climb past full members. Fixtures are
pruned after a season; the ledger keeps KEEP_YEARS.

Rating points for a match, from the two ratings before it (a side with no rating yet has START):
  gap under 40   win: the opponent's rating + 50; tie or draw: the opponent's rating; loss: the opponent's - 50
  gap 40 or more the stronger side: win own + 10, draw own - 40, loss own - 90;
                 the weaker side:   win own + 90, draw own + 40, loss own - 10
A rating is points / matches over the window. Each May (UPDATE_WEEK) the oldest year leaves it: after the update in
year Y it holds matches since May Y-3, and those before May Y-1 count half. In Tests a finished series of two or more
counts as one more match, won by the side that won more Tests (drawn if level). A side is listed with MIN_MATCHES in
the window. Abandoned matches do not count.

Cricsheet withholds Afghanistan's matches, so a side with no real results can be given a starting place by hand
(data/manual/rankings.csv: team, format, rank, matches): it takes the rating of the side at that rank, as that many
matches spread over the window, and they fade like real ones.

World Test Championship: every Test between two WTC boards (data/ftp/boards.json wtc) in a series of two or more.
A cycle runs from the week after one final (WTC_START, June of an odd year) to the next final and is named for the
year of its final. 12 points a win, 6 a tie, 4 a draw; sides are ranked on the percentage of the points they played
for. The final is between the top two (engine/icc.py).
"""
from __future__ import annotations

import csv
import gzip
import json
from collections import defaultdict
from pathlib import Path

from .dates import DPW, WPY, abs_day

DATA = Path(__file__).resolve().parents[1] / "data"
SEED = DATA / "seed" / "intl_results.json.gz"
MANUAL = DATA / "manual" / "rankings.csv"
VERSION = 1
FORMATS = ("test", "odi", "t20")
START = 100.0
UPDATE_WEEK = 18            # early May
KEEP_YEARS = 5
MIN_MATCHES = {"test": 6, "odi": 8, "t20": 8}
WTC_START = 25              # the week after a June final
WTC_POINTS = {"win": 12, "tie": 6, "draw": 4}
GAP = 40


def real_day(iso: str) -> int:
    from .ftp.real import real_day as rd
    return rd(iso)


def ledger(world) -> list:
    return world.meta.setdefault("intl", {}).setdefault("results", [])


# ── the method ───────────────────────────────────────────────────────────────
def window(day: int) -> tuple[int, int]:
    """(first day counted, first day at full weight) on this day."""
    season, rest = divmod(day, WPY * DPW)
    y = season if rest // DPW + 1 >= UPDATE_WEEK else season - 1
    return abs_day(y - 3, UPDATE_WEEK), abs_day(y - 1, UPDATE_WEEK)


def match_points(ra: float, rb: float, score: float) -> tuple[float, float]:
    """Points each side earns for a result (score: a's 1 / 0.5 / 0)."""
    if abs(ra - rb) < GAP:
        return rb + 100 * (score - 0.5), ra + 100 * (0.5 - score)
    if ra > rb:
        a = ra + {1: 10, 0.5: -40, 0: -90}[score]
        b = rb + {1: -10, 0.5: 40, 0: 90}[score]
    else:
        a = ra + {1: 90, 0.5: 40, 0: -10}[score]
        b = rb + {1: -90, 0.5: -40, 0: 10}[score]
    return a, b


class Book:
    """Each side's (day, points) per format, for ratings on any day."""

    def __init__(self, rows=()):
        self.by = defaultdict(list)
        for r in rows:
            self.add(r)

    def add(self, r) -> None:
        if r[2] is not None:
            self.by[(r[1], r[2])].append((r[0], r[7]))
        if r[3] is not None:
            self.by[(r[1], r[3])].append((r[0], r[8]))

    def rating(self, fmt: str, team, day: int) -> tuple[float | None, float, int]:
        """(rating or None, weighted matches, matches) on this day."""
        lo, full = window(day)
        pts = w = 0.0
        n = 0
        for d, p in reversed(self.by.get((fmt, team), ())):
            if d < lo:
                break
            if d > day:
                continue
            k = 1.0 if d >= full else 0.5
            pts += k * p
            w += k
            n += 1
        return (pts / w if w else None), w, n


def _row(book: Book, day: int, fmt: str, a, b, score: float, sid: str, n_tests: int, kind: str = "m") -> list:
    ra = book.rating(fmt, a, day)[0]
    rb = book.rating(fmt, b, day)[0]
    pa, pb = match_points(START if ra is None else ra, START if rb is None else rb, score)
    return [day, fmt, a, b, score, sid, n_tests, round(pa, 2), round(pb, 2), kind]


# ── the start of a game ──────────────────────────────────────────────────────
def seed(world) -> None:
    """The ledger at the start of a game: the real results replayed up to the day before it."""
    if not SEED.exists():
        world.meta["intl"] = {"results": [], "version": VERSION}
        return
    with gzip.open(SEED, "rt", encoding="utf-8") as fh:
        raw = json.load(fh)["rows"]
    today = abs_day(world.date.season, world.date.week, world.date.day)
    ids = {t.name: t.id for t in world.teams.values() if t.kind == "national"}
    series = defaultdict(list)
    for r in raw:
        if r[1] == "test":
            series[r[6]].append(r)
    book, rows = Book(), []
    done = set()
    for r in raw:
        day = real_day(r[0])
        if day >= today:
            break
        if r[5] == "nr" or r[2] not in ids or r[3] not in ids:
            continue
        a, b = ids[r[2]], ids[r[3]]
        score = 1.0 if r[4] == r[2] else 0.0 if r[4] == r[3] else 0.5
        nt = len(series[r[6]]) if r[1] == "test" else 0
        row = _row(book, day, r[1], a, b, score, r[6], nt, "t" if r[5] == "tie" else "m")
        book.add(row)
        rows.append(row)
        if r[1] == "test" and nt >= 2 and r[6] not in done and all(real_day(x[0]) <= day for x in series[r[6]]):
            done.add(r[6])                         # the series is over: its result counts as one more match
            s = sum(1.0 if x[4] == r[2] else 0.0 if x[4] == r[3] else 0.5 for x in series[r[6]] if x[5] != "nr")
            n = sum(1 for x in series[r[6]] if x[5] != "nr")
            srow = _row(book, day, "test", a, b, 1.0 if s > n / 2 else 0.0 if s < n / 2 else 0.5, r[6], nt, "s")
            book.add(srow)
            rows.append(srow)
    keep = today - KEEP_YEARS * WPY * DPW
    world.meta["intl"] = {"results": [r for r in rows if r[0] >= keep], "version": VERSION}
    apply_manual(world)


def apply_manual(world) -> None:
    """Hand-entered starting places for sides with no real results (data/manual/rankings.csv)."""
    if not MANUAL.exists():
        return
    rows = ledger(world)
    today = abs_day(world.date.season, world.date.week, world.date.day)
    with MANUAL.open(encoding="utf-8") as fh:
        wanted = [r for r in csv.DictReader(fh) if r.get("team") and r.get("format") in FORMATS]
    for r in wanted:
        tid, fmt = r["team"].strip(), r["format"].strip()
        if tid not in world.teams or any(x[1] == fmt and tid in (x[2], x[3]) for x in rows):
            continue
        tab = [x for x in table(world, fmt, day=today) if x["team"] != tid]
        rank, n = int(r["rank"]), int(r.get("matches") or 10)
        if not tab:
            rating = START
        elif rank > len(tab):
            rating = tab[-1]["rating"] - 1
        elif rank == 1:
            rating = tab[0]["rating"] + 1
        else:                                       # between the sides now at rank - 1 and rank
            rating = (tab[rank - 2]["rating"] + tab[rank - 1]["rating"]) / 2
        lo = window(today)[0]
        for i in range(n):
            d = lo + (today - lo) * (i + 1) // (n + 1)
            rows.append([d, fmt, tid, None, 0.5, "manual", 0, round(rating, 2), 0.0, "x"])
    rows.sort(key=lambda x: x[0])


def ensure(world) -> None:
    if world.meta.get("intl", {}).get("version") != VERSION:
        seed(world)


# ── the game's own results ───────────────────────────────────────────────────
def record(world, f: dict) -> None:
    """A played international between two national sides joins the ledger (a Test series' result too, when it ends)."""
    if f["source"]["kind"] not in ("tour", "icc") or f.get("list_a"):
        return
    a, b = f["home"], f["away"]
    if not all(t in world.teams and world.teams[t].kind == "national" for t in (a, b)):
        return
    r = f.get("result") or {}
    if r.get("type") == "abandoned" or not r:
        return
    ensure(world)
    fmt = world.rules[f["rules"]]["skill_format"]
    w = r.get("winner")
    score = 1.0 if w == a else 0.0 if w == b else 0.5
    day = abs_day(f["date"]["season"], f["date"]["week"], f["date"]["day"])
    sid, nt = f["source"]["id"], 0
    if fmt == "test" and f["source"]["kind"] == "tour":
        nt = tests_in_tour(world, sid)
    rows = ledger(world)
    book = Book(rows)
    row = _row(book, day, fmt, a, b, score, sid, nt, "t" if r.get("type") == "tie" else "m")
    rows.append(row)
    book.add(row)
    if fmt == "test" and nt >= 2:
        fx = [x for x in world.fixtures.values() if x["source"]["id"] == sid and world.rules[x["rules"]]["skill_format"] == "test"]
        if len(fx) >= nt and all(x["status"] == "played" for x in fx):
            res = [x["result"] for x in fx if x.get("result") and x["result"].get("type") != "abandoned"]
            if res:
                s = sum(1.0 if x.get("winner") == a else 0.0 if x.get("winner") == b else 0.5 for x in res)
                rows.append(_row(book, day, "test", a, b, 1.0 if s > len(res) / 2 else 0.0 if s < len(res) / 2 else 0.5,
                                 sid, nt, "s"))
    keep = day - KEEP_YEARS * WPY * DPW
    if rows and rows[0][0] < keep:
        world.meta["intl"]["results"] = [x for x in rows if x[0] >= keep]
    _CACHE.clear()


def tests_in_tour(world, tid: str) -> int:
    for c in world.ftp.get("cycles", {}).values():
        for t in c["tours"]:
            if t["id"] == tid:
                return sum(s["matches"] for s in t["series"] if s["format"] == "test")
    return 0


# ── tables ───────────────────────────────────────────────────────────────────
_CACHE: dict = {}


def table(world, fmt: str, day: int | None = None, all_sides: bool = False) -> list[dict]:
    """The format's ranking on a day (today by default): [{rank, team, rating, matches, points}], the game's national
    sides that play the format with enough matches (all_sides: every side in the ledger, unlisted ones too)."""
    rows = ledger(world)
    day = abs_day(world.date.season, world.date.week, world.date.day) if day is None else day
    key = (id(world), fmt, day, len(rows), all_sides)
    if key in _CACHE:
        return _CACHE[key]
    book = Book(rows)
    plays = {b for b, d in world.ftp_config["boards"].items() if fmt in d.get("formats", FORMATS)}
    out = []
    for t in sorted({t for (f, t) in book.by if f == fmt and t is not None}, key=str):
        if not all_sides and not (t in world.teams and world.teams[t].kind == "national" and t in plays):
            continue
        r, w, n = book.rating(fmt, t, day)
        if r is None or (not all_sides and n < MIN_MATCHES[fmt]):
            continue
        out.append(dict(team=t, rating=round(r, 1), matches=round(w, 1), points=round(r * w), played=n))
    out.sort(key=lambda x: (-x["rating"], str(x["team"])))
    for i, x in enumerate(out):
        x["rank"] = i + 1
    if len(_CACHE) > 64:
        _CACHE.clear()
    _CACHE[key] = out
    return out


def order(world, fmt: str, teams) -> list[str]:
    """Teams best first: ranked sides by rating, then the rest by their selectors' strength."""
    from .ftp.strength import board_strength
    rank = {x["team"]: x["rank"] for x in table(world, fmt)}
    return sorted(teams, key=lambda b: (rank.get(b, 999), -board_strength(world, b, fmt), b))


def rank_of(world, fmt: str, team: str) -> int | None:
    return next((x["rank"] for x in table(world, fmt) if x["team"] == team), None)


# ── the World Test Championship ──────────────────────────────────────────────
def wtc_cycle(day: int) -> int:
    """The year of the final that closes the cycle a day belongs to."""
    season, rest = divmod(day, WPY * DPW)
    week = rest // DPW + 1
    if season % 2:
        return season if week < WTC_START else season + 2
    return season + 1


def wtc_table(world, cycle: int | None = None) -> list[dict]:
    """[{rank, team, p, w, l, d, t, pts, max, pct, series}] for a cycle (the current one by default)."""
    today = abs_day(world.date.season, world.date.week, world.date.day)
    cycle = wtc_cycle(today) if cycle is None else cycle
    members = {b for b, d in world.ftp_config["boards"].items() if d.get("wtc") and b in world.teams}
    rows = {b: dict(team=b, p=0, w=0, l=0, d=0, t=0, pts=0, series=set()) for b in members}
    for r in ledger(world):
        if r[1] != "test" or r[9] not in ("m", "t") or r[6] < 2 or r[2] not in members or r[3] not in members:
            continue
        if wtc_cycle(r[0]) != cycle:
            continue
        a, b = rows[r[2]], rows[r[3]]
        for x in (a, b):
            x["p"] += 1
            x["series"].add(r[5])
        if r[4] == 0.5:
            k = "t" if r[9] == "t" else "d"
            for x in (a, b):
                x[k] += 1
                x["pts"] += WTC_POINTS["tie" if k == "t" else "draw"]
        else:
            w, l_ = (a, b) if r[4] == 1 else (b, a)
            w["w"] += 1
            l_["l"] += 1
            w["pts"] += WTC_POINTS["win"]
    out = []
    for x in rows.values():
        x["series"] = len(x["series"])
        x["max"] = WTC_POINTS["win"] * x["p"]
        x["pct"] = round(100 * x["pts"] / x["max"], 2) if x["max"] else 0.0
        out.append(x)
    out.sort(key=lambda x: (-x["pct"], -x["w"], -x["p"], x["team"]))
    for i, x in enumerate(out):
        x["rank"] = i + 1
    return out


def wtc_finalists(world, cycle: int) -> list[str]:
    tab = [x for x in wtc_table(world, cycle) if x["p"]]
    if len(tab) >= 2:
        return [tab[0]["team"], tab[1]["team"]]
    members = [b for b, d in world.ftp_config["boards"].items() if d.get("wtc") and b in world.teams]
    return order(world, "test", members)[:2]
