"""
FTP generator data (data/ftp/*.json), copied into each World at creation so in-game decisions
(influence, rule changes) can edit it: world.ftp_config = {boards, events, series, leagues, settings}.
"""
from __future__ import annotations

import json
from pathlib import Path

FTP_DIR = Path(__file__).resolve().parents[2] / "data" / "ftp"
FIRST_CYCLE_FILE = FTP_DIR / "first_cycle.json"     # premade first cycle (tools/make_first_ftp.py)
PARTS = ("boards", "events", "series", "leagues", "settings", "noc")
NOC_POLICIES = ("always", "no_clash", "core_no_clash", "never")


def _strip_docs(obj):
    if isinstance(obj, dict):
        return {k: _strip_docs(v) for k, v in obj.items() if not k.startswith("_")}
    if isinstance(obj, list):
        return [_strip_docs(v) for v in obj]
    return obj


def _check_ranges(where: str, ranges) -> None:
    for r in ranges:
        if len(r) != 2 or not all(isinstance(w, int) and 1 <= w <= 52 for w in r):
            raise ValueError(f"{where}: week range {r} must be [start, end] with weeks 1-52")


def validate(cfg: dict) -> dict:
    boards = cfg["boards"]
    for b, d in boards.items():
        _check_ranges(f"board {b}", d["home_seasons"])
        if set(d["format_pref"]) != {"test", "odi", "t20"}:
            raise ValueError(f"board {b}: format_pref needs test, odi and t20")
        for lg, pol in d.get("noc", {}).items():
            if lg != "max_foreign_leagues" and pol not in NOC_POLICIES:
                raise ValueError(f"board {b}: NOC policy {pol!r} for {lg} must be one of {NOC_POLICIES}")
    for e, d in cfg["events"].items():
        _check_ranges(f"event {e}", d.get("venue_seasons", []))
        if d["participants"] not in ("all", "top6", "top8", "wtc", "pathway"):
            raise ValueError(f"event {e}: unknown participants {d['participants']}")
        if d.get("stages", {}).get("kind", "groups") not in ("super_six", "super_eight", "groups", "round_robin", "quarter_finals", "regional", "final"):
            raise ValueError(f"event {e}: unknown stages {d['stages']}")
        for k in ("qualifier", "qualifies_for"):
            if d.get(k) and d[k] not in cfg["events"]:
                raise ValueError(f"event {e}: {k} {d[k]} is not an event")
        if d["reservation"] not in ("hard", "soft"):
            raise ValueError(f"event {e}: reservation must be hard or soft")
    for s in cfg["series"]["iconic"]:
        if s["last_host"] not in s["teams"]:
            raise ValueError(f"iconic {s['id']}: last_host must be one of its teams")
    for lg, d in cfg["leagues"].items():
        if not 1 <= d["start_week"] <= 52 or d["playoffs"] not in ("page4", "top3", "semis"):
            raise ValueError(f"league {lg}: start_week 1-52 and playoffs page4 / top3 / semis")
    return cfg


def load_default_ftp_config(folder: Path = FTP_DIR) -> dict:
    cfg = {p: _strip_docs(json.loads((folder / f"{p}.json").read_text(encoding="utf-8"))) for p in PARTS}
    return validate(cfg)


def load_first_cycle(start_season: int, teams, path: Path = FIRST_CYCLE_FILE) -> dict | None:
    """The premade world.ftp state for a world starting in start_season, or None if there is no file
    or it no longer fits (other start season, a team it schedules no longer exists, or other national sides than
    it was made for: ftp["boards"])."""
    if not path.exists():
        return None
    ftp = json.loads(path.read_text(encoding="utf-8"))["ftp"]
    cycles = ftp.get("cycles", {}).values()
    if ftp.get("first_season") != start_season or not any(c["cycle_start"] <= start_season <= c["cycle_end"] for c in cycles):
        return None
    used = {b for c in cycles for t in c["tours"] for b in t["teams"]} | {b for c in cycles for e in c["events"] for b in e["participants"]}
    nats = {k for k, t in teams.items() if (t.get("kind") if isinstance(t, dict) else t.kind) == "national"}
    return ftp if used <= set(teams) and set(ftp.get("boards", ())) == nats else None


def week_set(ranges) -> list[bool]:
    """52 flags (index 0 = week 1) for inclusive week-of-year ranges; a range may wrap the year end."""
    m = [False] * 52
    for a, b in ranges:
        w = a
        while True:
            m[w - 1] = True
            if w == b:
                break
            w = w % 52 + 1
    return m


def season_fit(ranges, shoulder: int, shoulder_fit: float) -> list[float]:
    """1 inside the season, shoulder_fit within `shoulder` weeks of it, 0 elsewhere (by week of year)."""
    inside = week_set(ranges)
    fit = [1.0 if x else 0.0 for x in inside]
    for i in range(52):
        if not inside[i] and any(inside[(i + d) % 52] for d in range(-shoulder, shoulder + 1)):
            fit[i] = shoulder_fit
    return fit
