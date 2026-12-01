"""
Challenges for the webapp: the catalogue, today's challenge, the user's history, and what the match screen needs to
play one (engine/challenge.py runs the match; it needs no save).

The catalogue is every challenge file shipped with the game (data/challenges/*.json) plus any in the user's own
challenges folder next to the saves (saves/challenges/, packaged: %LOCALAPPDATA%\\CricketManager\\saves\\challenges),
where downloaded challenges go; a file there with a challenge's id and a higher `version` wins.

A daily challenge (one with a `daily` date) can be played on that day only (or, with `closes`, from that day until
that fixed instant, the same moment in every time zone): before it, it is hidden (the launcher
learns only the next one's date), after it it is listed as played or missed. One without a date is open every day, and on a day with no daily challenge one of
those is today's, picked by the date (the same for everyone). For testing, CRICKET_UNLOCK_CHALLENGES=1 opens them
all and CRICKET_TODAY=YYYY-MM-DD sets the day (environment variables, read on each request). On the web server
(webapp/app.py WEB) the day is the player's own date, which the page sends with each request (use_day).

History (saves/challenge_history.json) keeps every finished attempt on this computer: the challenge, the side, the
seed, the result and stars, the scorecards and the captain's calls (with the seed, enough to replay the match).
data/challenges/config.json holds the share card's link to download the game.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from engine.paths import DATA

import saves as SAVES

BUILTIN = DATA / "challenges"
USER_DIR = SAVES.SAVES / "challenges"
HISTORY = SAVES.SAVES / "challenge_history.json"
CONFIG = BUILTIN / "config.json"
ENGINE_VERSION = 1                       # bumped when a change to the match engine stops old attempts replaying
_LOCK = threading.Lock()
_REQ = threading.local()                 # the web server's request thread: the player's own date
_CACHE: dict = {"key": None, "all": {}}


def _files() -> list[Path]:
    out = sorted(BUILTIN.glob("*.json")) if BUILTIN.exists() else []
    out = [p for p in out if p.name != "config.json"]
    if USER_DIR.exists():
        out += sorted(USER_DIR.glob("*.json"))
    return out


def catalog() -> dict:
    """id -> challenge (only complete ones: made by tools/make_challenge.py). Read again when a file changes."""
    files = _files()
    key = tuple((str(p), p.stat().st_mtime_ns) for p in files)
    with _LOCK:
        if _CACHE["key"] == key:
            return _CACHE["all"]
        out = {}
        for p in files:
            try:
                ch = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(ch, dict) or not ch.get("id") or not ch.get("players") or not ch.get("sides"):
                continue
            have = out.get(ch["id"])
            if have is None or ch.get("version", 0) >= have.get("version", 0):
                out[ch["id"]] = ch
        _CACHE.update(key=key, all=out)
        return out


def config() -> dict:
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def today() -> dt.date:
    """Today (CRICKET_TODAY sets it, for testing; on the web server, the player's own date when use_day took it)."""
    try:
        return dt.date.fromisoformat(os.environ["CRICKET_TODAY"])
    except (KeyError, ValueError):
        pass
    return getattr(_REQ, "day", None) or dt.date.today()


def use_day(iso: str | None) -> None:
    """The web server, at the start of each request: the date on the player's device, if that date is today
    somewhere on Earth (UTC-12 to UTC+14), so a changed clock opens nothing early; else the server's own."""
    _REQ.day = None
    try:
        d = dt.date.fromisoformat(iso or "")
    except ValueError:
        return
    now = dt.datetime.now(dt.timezone.utc)
    if (now - dt.timedelta(hours=12)).date() <= d <= (now + dt.timedelta(hours=14)).date():
        _REQ.day = d


def unlocked() -> bool:
    """Every challenge playable whatever the day (CRICKET_UNLOCK_CHALLENGES=1, for testing)."""
    return os.environ.get("CRICKET_UNLOCK_CHALLENGES", "").strip().lower() in ("1", "true", "yes", "on")


def closes(ch: dict) -> dt.datetime | None:
    """A daily challenge's fixed closing instant (`closes`, ISO with its UTC offset), the same moment everywhere; None:
    it closes at the end of its day on the player's own clock."""
    try:
        t = dt.datetime.fromisoformat(ch.get("closes") or "")
    except ValueError:
        return None
    return t if t.tzinfo else None


def status(ch: dict, day: dt.date | None = None) -> str:
    """today (its day, or from its day until `closes`), upcoming, past, or open (no date: any day)."""
    d = ch.get("daily")
    if not d:
        return "open"
    iso = (day or today()).isoformat()
    if d > iso:
        return "upcoming"
    end = closes(ch)
    if end:
        return "today" if dt.datetime.now(dt.timezone.utc) < end else "past"
    return "today" if d == iso else "past"


def can_play(ch: dict) -> bool:
    return unlocked() or status(ch) in ("today", "open")


def today_id(day: dt.date | None = None) -> str | None:
    """Today's challenge: the one dated today, else an earlier one still open (`closes`), else one of those with no
    date picked by the date, else none."""
    iso = (day or today()).isoformat()
    cat = catalog()
    dated = [c for c in cat.values() if c.get("daily") == iso]
    if dated:
        return sorted(dated, key=lambda c: c["id"])[0]["id"]
    running = [c for c in cat.values() if c.get("daily") and status(c, day) == "today"]
    if running:
        return sorted(running, key=lambda c: (c["daily"], c["id"]))[-1]["id"]
    ids = sorted(k for k, c in cat.items() if not c.get("daily"))
    return ids[int(hashlib.sha256(iso.encode()).hexdigest()[:8], 16) % len(ids)] if ids else None


# ── history ──────────────────────────────────────────────────────────────────
def history() -> list[dict]:
    try:
        d = json.loads(HISTORY.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return d.get("attempts", []) if isinstance(d, dict) else []


def add_attempt(row: dict) -> None:
    with _LOCK:
        rows = history()
        rows.append(row)
        HISTORY.parent.mkdir(parents=True, exist_ok=True)
        tmp = HISTORY.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(version=1, attempts=rows), ensure_ascii=False), encoding="utf-8")
        tmp.replace(HISTORY)


def share_card(ch: dict, side: str, res: dict, out: dict, day: dt.date | None = None) -> dict:
    """What the share image shows: the challenge, the side, how it went, each innings' score and, for the innings
    played in the attempt, its two best batters and bowlers."""
    name = lambda pid: (ch["players"].get(pid) or {}).get("name", pid)
    first = len((ch.get("state") or {}).get("done") or [])
    inns = []
    for k, c in enumerate(res.get("innings") or []):
        row = dict(team=ch["team_names"].get(c["team"], c["team"]), runs=c["runs"], wkts=c["wkts"],
                   declared=bool(c.get("declared")), balls=c.get("balls"), played=k >= first)
        if k >= first:
            bat = sorted(c["batting"], key=lambda b: (-b["runs"], b.get("balls") or 0))[:2]
            bowl = sorted(c["bowling"], key=lambda b: (-b["wkts"], b["runs"]))[:2]
            row.update(bat=[[name(b["id"]), b["runs"], b.get("balls"), not b["out"]] for b in bat],
                       bowl=[[name(b["id"]), b["wkts"], b["runs"], b.get("balls")] for b in bowl])
        inns.append(row)
    return dict(title=ch["title"], subtitle=ch.get("subtitle"), side=ch["team_names"][side], outcome=out["outcome"],
                stars=out["stars"], max_stars=out["max_stars"], line=out.get("line"), result=result_text(ch, res),
                innings=inns, played=(day or today()).isoformat(), daily=ch.get("daily"))


def record(ch: dict, side: str, seed: int, res: dict, out: dict, log: dict, started: float,
           day: dt.date | None = None) -> dict:
    """A finished attempt, as history keeps it. day: the day it was started (the engine's thread has no request)."""
    day = day or today()
    return dict(challenge=ch["id"], version=ch.get("version", 1), title=ch["title"], side=side,
                side_name=ch["team_names"][side], daily=ch.get("daily"), played=day.isoformat(),
                at=time.strftime("%Y-%m-%d %H:%M"), seconds=round(time.time() - started), seed=seed,
                engine=ENGINE_VERSION, outcome=out["outcome"], stars=out["stars"], max_stars=out["max_stars"],
                result=result_text(ch, res), card=share_card(ch, side, res, out, day), innings=res.get("innings"), log=log)


def summary(rows: list[dict] | None = None) -> dict:
    """The user's record: attempts and wins, stars, per challenge (attempts, best), and the streak of days with a
    challenge won (today counts once it is won; yesterday's keeps the streak alive until today is played)."""
    rows = history() if rows is None else rows
    by: dict = {}
    rows = [r for r in rows if isinstance(r, dict) and r.get("challenge") and r.get("outcome") and r.get("played")]
    for r in rows:
        b = by.setdefault(r["challenge"], dict(attempts=0, wins=0, best=0, best_outcome=None, last=None))
        b["attempts"] += 1
        b["wins"] += r["outcome"] == "win"
        stars = r.get("stars") if isinstance(r.get("stars"), int) else 0
        if b["best_outcome"] is None or stars > b["best"]:
            b["best"], b["best_outcome"] = stars, r["outcome"]
        b["last"] = r.get("at")
    won_days = {r["played"] for r in rows if r["outcome"] == "win"}
    day, streak = today(), 0
    if day.isoformat() not in won_days:
        day -= dt.timedelta(days=1)
    while day.isoformat() in won_days:
        streak += 1
        day -= dt.timedelta(days=1)
    return dict(attempts=len(rows), wins=sum(r["outcome"] == "win" for r in rows),
                stars=sum(b["best"] for b in by.values()), streak=streak, by=by)


# ── a challenge on the match screen ──────────────────────────────────────────
def result_text(ch: dict, res: dict) -> str:
    names = ch["team_names"]
    if res.get("winner"):
        return f"{names[res['winner']]} won by {res['margin']}"
    if res.get("type") == "tie":
        return "Match tied"
    if res.get("type") == "abandoned":
        return "No result"
    return "Match drawn"


def world(ch: dict, fid: str) -> SimpleNamespace:
    """A stand-in world for the match screen's views: the challenge's players and teams, its rules, its cards."""
    keepers = {s.get("keeper") for s in ch["sides"].values()}
    players = {pid: SimpleNamespace(id=pid, name=s["name"], keeper=pid in keepers, bat_hand=s.get("bat_hand"),
                                    bowl_style=s.get("bowl_style"), bowl_type=s.get("bowl_type"))
               for pid, s in ch["players"].items()}
    teams = {t: SimpleNamespace(id=t, name=n, manager="user") for t, n in ch["team_names"].items()}
    return SimpleNamespace(players=players, teams=teams, rules={"challenge": ch["rules"]}, cards={}, fixtures={},
                           challenge=ch)


def fixture(ch: dict, side: str, fid: str) -> dict:
    home, away = ch["teams"]
    return dict(id=fid, home=home, away=away, rules="challenge", status="scheduled", comp="challenge", stage=ch.get("stage") or "Challenge",
                country=ch.get("country"), days=ch["rules"].get("days") or 1, result=None,
                live=dict(team=side, xis={t: list(ch["sides"][t]["xi"]) for t in ch["teams"]}),
                challenge=dict(id=ch["id"], side=side))


def fixture_view(ch: dict, f: dict) -> dict:
    """The match screen's fixture block (app.fixture_view's shape)."""
    r = f.get("result")
    home, away = ch["teams"]
    return dict(id=f["id"], comp="challenge", comp_name=ch["title"], stage=f["stage"], rules="challenge",
                fmt=ch["rules"]["skill_format"], country=ch.get("country"), venue=ch.get("ground"),
                venue_name=ch.get("ground_name"), home=home, away=away, home_name=ch["team_names"][home],
                away_name=ch["team_names"][away], date=None, days=f["days"], status=f["status"], source=None,
                result=r and dict(text=r["text"], winner=r["winner"], scores=[], top_bat=None, top_bowl=None, potm=None),
                mine=True)


def playable(ch: dict) -> list:
    """The sides the user may captain (`playable`, default both), in the challenge's order."""
    return [t for t in ch["teams"] if t in (ch.get("playable") or ch["teams"])]


def brief(ch: dict, rows: dict | None = None) -> dict:
    """A challenge for the launcher's list and card (no players' ratings)."""
    keep = ("id", "version", "daily", "title", "subtitle", "situation", "intro", "real", "notes", "sources", "format_name",
            "teams", "team_names", "ground_name")
    out = {k: ch.get(k) for k in keep}
    out["playable"] = playable(ch)
    out["status"], out["can_play"] = status(ch), can_play(ch)
    out["closes"] = closes(ch) and ch["closes"]
    out["sides"] = {t: dict(goal=s.get("goal"), stars=s.get("stars"), xi=[ch["players"][x]["name"] for x in s["xi"]])
                    for t, s in ch["sides"].items()}
    st = ch.get("state") or {}
    out["score"] = [dict(team=ch["team_names"][c["team"]], runs=c["runs"], wkts=c["wkts"], declared=c.get("declared"))
                    for c in (st.get("done") or []) + ([st["current"]["card"]] if st.get("current") else [])]
    out["record"] = (rows or {}).get(ch["id"])
    return out
