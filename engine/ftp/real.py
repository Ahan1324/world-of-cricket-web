"""
The real international calendar (upcoming_games.json) that opens the first FTP cycle.

The generator places these series and ICC events as they are, keeps every board clear of anything else until
the file's period ends, and fills the rest of the cycle itself. Only matches on or after the cycle start count.
A series lists its formats (in playing order) between start_date and end_date; the matches are spread evenly
over those dates. A series with "legs" (each with its own formats and dates) becomes one tour per leg.
Real dates map to game days the way the webapp shows them: day of year d is week d // 7 + 1, day d % 7 + 1.
The real programme is its own FTP cycle, the one ending in the season of its last match (origin); the generator
only fills what is left of that cycle after the file's period, and every later cycle.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

REAL_FILE = Path(__file__).resolve().parents[2] / "upcoming_games.json"
FORMATS = {"test": "test", "odi": "odi", "t20i": "t20", "t20": "t20"}
EVENTS = {"world test championship final": "wtc_final", "t20 world cup": "t20_world_cup",
          "champions trophy": "champions_trophy", "cricket world cup": "odi_world_cup"}


def real_day(iso: str) -> int:
    """Absolute game day of a real date (the year's last day or two share week 52, day 7)."""
    y, m, d = map(int, iso.split("-"))
    return y * 364 + min(363, (date(y, m, d) - date(y, 1, 1)).days)


def board_id(name: str, boards) -> str | None:
    """A board from a side's name in the file: its id spelled out, or an associate's full name (boards.json name)."""
    b = name.split("(")[0].strip().lower().replace(" ", "-")
    if b in boards:
        return b
    return next((k for k, d in boards.items() if d.get("name", "").lower().replace(" ", "-") == b), None)


def origin(cfg: dict, path: Path = REAL_FILE) -> int | None:
    """First season of the FTP cycle the real programme belongs to (it ends in the season of the last match)."""
    if not path.exists():
        return None
    end = json.loads(path.read_text(encoding="utf-8"))["period"]["end"]
    return int(end[:4]) - cfg["settings"]["cycle_years"] + 1


def spread(S: dict, formats: list[tuple[str, int]], a: int, b: int) -> list[tuple[str, int]]:
    """[(format, start day)] for the matches, evenly spaced so the last one ends on day b."""
    md = [S["match_days"][f] for f, n in formats for _ in range(n)]
    fm = [f for f, n in formats for _ in range(n)]
    slack, gaps = (b - a + 1) - sum(md), len(md) - 1
    out, day = [], a
    for i, f in enumerate(fm):
        if slack >= 0:
            out.append((f, a + sum(md[:i]) + (slack * i // gaps if gaps else 0)))
        else:                                   # dates too tight for the matches: the generator's own spacing
            if i and fm[i - 1] != f:
                day += S["series_gap_days"] - S["days_between_matches"][fm[i - 1]]
            out.append((f, day))
            day += md[i] + S["days_between_matches"][f]
    return out


def load(cfg: dict, cycle_start: int, path: Path = REAL_FILE) -> dict | None:
    """{until, tours, events} for the part of the real calendar inside this cycle, or None if there is none.
    tours: {name, host, away, matches: [(format, start day)]}; events: {event, name, hosts, start, end}."""
    if not path.exists():
        return None
    raw = json.loads(path.read_text(encoding="utf-8"))
    boards, S = cfg["boards"], cfg["settings"]
    c0, c1 = cycle_start * 364, (cycle_start + S["cycle_years"]) * 364
    until = real_day(raw["period"]["end"]) + 1
    if until <= c0 or real_day(raw["period"]["start"]) >= c1:
        return None
    tours, events, skipped = [], [], []
    for s in raw["series"]:
        low = s["name"].lower()
        eid = next((e for k, e in EVENTS.items() if k in low and e in cfg["events"]), None)
        if eid:
            a, b = real_day(s["start_date"]), real_day(s["end_date"])
            if a >= c0:
                hosts = [h for h in (board_id(x, boards) for x in s.get("hosts") or [s.get("home_team", "")]) if h]
                events.append(dict(event=eid, name=s["name"], hosts=hosts, start=a, end=b))
            continue
        host = board_id(s.get("home_team", ""), boards)
        away = [x for x in (board_id(t, boards) for t in s.get("away_teams") or [s.get("away_team", "")]) if x and x != host]
        if host is None and len(away) == 2:     # neutral venue: the first named side is the host board
            host, away = away[0], away[1:]
        for leg in s.get("legs") or [s]:
            fmts = [(FORMATS[f.lower()], int(n)) for f, n in leg["formats"].items() if f.lower() in FORMATS and int(n) > 0]
            a, b = real_day(leg["start_date"]), real_day(leg["end_date"])
            if b < c0 or not fmts:
                continue
            if host is None or len(away) != 1:
                skipped.append(s["name"])
                continue
            ms = [(f, d) for f, d in spread(S, fmts, a, b) if d >= c0]
            if ms:
                tours.append(dict(name=s["name"], host=host, away=away[0], matches=ms))
    return dict(until=until, tours=tours, events=events, skipped=skipped)
