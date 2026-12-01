"""
Global challenge stats and leaderboards for the hosted web version (webapp/app.py WEB).

Every finished attempt the server plays is recorded here, so the numbers are of matches really played, never posted
by a page. A player is the random id his browser keeps (sent as X-Player) with the name he chose (default "Player"
plus the id's first letters). The store is SQLite (CRICKET_BOARD_DB, default saves/challenge_board.db); on Render it
sits on the persistent disk (render.yaml), or a redeploy would wipe it.

A challenge's leaderboard counts attempts made on its own day (a daily challenge; with `closes`, any day up to it,
since none can start after it) or on any day (one without a date):
each player's best stars, then fewest attempts to first reach them, then who got there first. The overall board adds
up each player's best stars over all challenges.
"""
from __future__ import annotations

import os
import re
import sqlite3
import threading
import time
import unicodedata
from contextlib import contextmanager

import saves as SAVES

DB = os.environ.get("CRICKET_BOARD_DB") or str(SAVES.SAVES / "challenge_board.db")
TOP = 50                                  # rows shown on a leaderboard
_LOCK = threading.Lock()
_READY = False
_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")


@contextmanager
def _db():
    """A connection for one call: committed and closed after."""
    global _READY
    if not _READY:
        os.makedirs(os.path.dirname(os.path.abspath(DB)), exist_ok=True)
    c = sqlite3.connect(DB, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        if not _READY:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript("""
                CREATE TABLE IF NOT EXISTS attempts (id INTEGER PRIMARY KEY, challenge TEXT NOT NULL, version INTEGER,
                    daily TEXT, player TEXT NOT NULL, side TEXT NOT NULL, outcome TEXT NOT NULL, stars INTEGER NOT NULL,
                    max_stars INTEGER NOT NULL, played TEXT NOT NULL, at REAL NOT NULL, on_day INTEGER NOT NULL);
                CREATE INDEX IF NOT EXISTS attempts_ch ON attempts (challenge, on_day, at);
                CREATE TABLE IF NOT EXISTS players (id TEXT PRIMARY KEY, name TEXT NOT NULL, at REAL NOT NULL);
            """)
            _READY = True
        yield c
        c.commit()
    finally:
        c.close()


def player_id(raw: str | None) -> str | None:
    """The browser's id, if it looks like one."""
    return raw if raw and _ID.match(raw) else None


def default_name(pid: str) -> str:
    return "Player " + pid.replace("-", "")[:4].upper()


def clean_name(name: str) -> str:
    """2 to 20 printable characters, spaces collapsed. Raises ValueError otherwise."""
    s = "".join(ch for ch in unicodedata.normalize("NFKC", str(name or "")) if unicodedata.category(ch)[0] not in "CZ" or ch == " ")
    s = " ".join(s.split())
    if not 2 <= len(s) <= 20:
        raise ValueError("a name is 2 to 20 characters")
    return s


def set_name(pid: str, name: str) -> str:
    name = clean_name(name)
    with _LOCK, _db() as c:
        c.execute("INSERT INTO players (id, name, at) VALUES (?, ?, ?) ON CONFLICT(id) DO UPDATE SET name = excluded.name, at = excluded.at",
                  (pid, name, time.time()))
    return name


def name_of(pid: str | None) -> str | None:
    if not pid:
        return None
    with _db() as c:
        r = c.execute("SELECT name FROM players WHERE id = ?", (pid,)).fetchone()
    return r["name"] if r else default_name(pid)


def record(ch: dict, side: str, pid: str, out: dict, day: str) -> None:
    """A finished attempt (day: the date it was started on)."""
    daily = ch.get("daily")
    with _LOCK, _db() as c:
        c.execute("INSERT INTO attempts (challenge, version, daily, player, side, outcome, stars, max_stars, played, at, on_day) "
                  "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                  (ch["id"], ch.get("version", 1), daily, pid, side, out["outcome"], int(out["stars"]), int(out["max_stars"]),
                   day, time.time(), int(not daily or daily == day or bool(ch.get("closes")) and daily <= day)))


def _names(c, ids) -> dict:
    ids = list(ids)
    out = {}
    for k in range(0, len(ids), 500):
        part = ids[k:k + 500]
        q = f"SELECT id, name FROM players WHERE id IN ({','.join('?' * len(part))})"
        out.update({r["id"]: r["name"] for r in c.execute(q, part)})
    return {p: out.get(p) or default_name(p) for p in ids}


def _ranked(rows: list, key) -> list:
    """rows sorted by key, each given its rank (equal keys share one)."""
    rows = sorted(rows, key=key)
    last, rank = None, 0
    for i, r in enumerate(rows, 1):
        k = key(r)
        if k != last:
            rank, last = i, k
        r["rank"] = rank
    return rows


def challenge(ch: dict, me: str | None) -> dict:
    """A challenge's global numbers: attempts, players, how each side has gone, the spread of best stars, and its
    leaderboard (top TOP, plus me if I am lower)."""
    with _db() as c:
        rows = [dict(r) for r in c.execute("SELECT player, side, outcome, stars, max_stars, at, on_day FROM attempts "
                                           "WHERE challenge = ? ORDER BY at, id", (ch["id"],))]
        sides = {}
        for t in ch["teams"]:
            rs = [r for r in rows if r["side"] == t]
            oc = {o: sum(r["outcome"] == o for r in rs) for o in ("win", "tie", "draw", "loss")}
            sides[t] = dict(name=ch["team_names"][t], attempts=len(rs), outcomes=oc,
                            win_pct=round(100 * oc["win"] / len(rs)) if rs else None,
                            stars=round(sum(r["stars"] for r in rs) / len(rs), 2) if rs else None)
        best: dict = {}
        for r in rows:
            if not r["on_day"]:
                continue
            b = best.setdefault(r["player"], dict(player=r["player"], stars=-1, tries=0, reached=0, at=0.0, side=None,
                                                  outcome=None, max_stars=r["max_stars"], attempts=0))
            b["attempts"] += 1
            if r["stars"] > b["stars"]:
                b.update(stars=r["stars"], reached=b["attempts"], at=r["at"], side=r["side"], outcome=r["outcome"])
        board = _ranked(list(best.values()), lambda b: (-b["stars"], b["reached"], b["at"]))
        dist: dict = {}
        for b in board:
            dist[b["stars"]] = dist.get(b["stars"], 0) + 1
        shown = board[:TOP]
        mine = next((b for b in board if b["player"] == me), None)
        names = _names(c, {b["player"] for b in shown} | ({me} if mine else set()))
    view = lambda b: dict(rank=b["rank"], name=names[b["player"]], stars=b["stars"], max_stars=b["max_stars"],
                          tries=b["reached"], attempts=b["attempts"], side=ch["team_names"].get(b["side"], b["side"]),
                          outcome=b["outcome"], me=b["player"] == me)
    return dict(attempts=len(rows), players=len({r["player"] for r in rows}), ranked=len(board), sides=sides,
                best_stars={str(k): v for k, v in sorted(dist.items(), reverse=True)},
                leaderboard=[view(b) for b in shown], me=view(mine) if mine else None)


def overall(me: str | None, ids: set | None = None) -> dict:
    """Every player's best stars added up over the challenges (on their day), then wins, then fewer attempts.
    ids: the challenges that count (the ones already out)."""
    with _db() as c:
        rows = c.execute("SELECT challenge, player, MAX(stars) AS stars, SUM(outcome = 'win') AS wins, COUNT(*) AS n "
                         "FROM attempts WHERE on_day = 1 GROUP BY challenge, player").fetchall()
        tot: dict = {}
        for r in rows:
            if ids is not None and r["challenge"] not in ids:
                continue
            t = tot.setdefault(r["player"], dict(player=r["player"], stars=0, won=0, played=0, attempts=0))
            t["stars"] += r["stars"]
            t["won"] += r["wins"] > 0
            t["played"] += 1
            t["attempts"] += r["n"]
        board = _ranked(list(tot.values()), lambda t: (-t["stars"], -t["won"], t["attempts"]))
        shown = board[:TOP]
        mine = next((t for t in board if t["player"] == me), None)
        names = _names(c, {t["player"] for t in shown} | ({me} if mine else set()))
    view = lambda t: dict(rank=t["rank"], name=names[t["player"]], stars=t["stars"], won=t["won"], played=t["played"],
                          attempts=t["attempts"], me=t["player"] == me)
    return dict(players=len(board), leaderboard=[view(t) for t in shown], me=view(mine) if mine else None)
