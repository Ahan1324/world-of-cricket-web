"""
Challenges: a real match taken up at a chosen moment and played as captain of either side, outside any save.

A challenge (data/challenges/*.json, its players filled in by tools/make_challenge.py) carries all the match needs:
both XIs with each player's ratings as they stood then (a snapshot: the mean and spread of every skill as a match
would draw it, what his captain knows of him, his familiarity with the country, his bowler tier), the ground's
pitch, the innings already played and the state of the one in progress. Nothing is read from a world, so a challenge
plays the same in any copy of the game, and an old match keeps its old players.

Each attempt has a seed of its own: the players' day (each skill drawn around the snapshot), the weather and every
ball. The same seed and the same captain's calls give the same match.
"""
from __future__ import annotations

import random
from types import SimpleNamespace

from . import weather as WX
from .match.data import model
from .match.match import simulate
from .match.players import SimPlayer

OUTCOMES = ("win", "draw", "tie", "loss")


def other(ch: dict, team: str) -> str:
    return next(t for t in ch["teams"] if t != team)


def _player(ch: dict, pid: str, team: str, slot: int, center: dict, fmt: str, rng: random.Random) -> SimPlayer:
    snap = ch["players"][pid]
    p = SimpleNamespace(id=pid, name=snap["name"], bowl_type=snap.get("bowl_type"), bowl_style=snap.get("bowl_style"),
                        keeper=pid == ch["sides"][team].get("keeper"), bat_hand=snap.get("bat_hand"))
    sd = snap.get("sd") or {}
    values = {a: (v + sd.get(a, 0.0) * rng.gauss(0.0, 1.0) if v is not None else None) for a, v in snap["mean"].items()}
    sp = SimPlayer(p, values, center, slot, snap.get("fam_bat", 1.0), snap.get("fam_bowl", 1.0), fmt=fmt,
                   known=snap.get("known"))
    sp.tier = snap.get("tier")
    r = snap.get("reluct")
    sp.reluct = {True: r["limited"], False: r["test"]} if r else None
    return sp


def sides(ch: dict, rng: random.Random) -> dict:
    """team id -> (team id, XI in batting order as SimPlayers), each player's day drawn from rng."""
    fmt = ch["rules"]["skill_format"]
    center = model()["center_log"][fmt]
    return {t: (t, [_player(ch, pid, t, i, center, fmt, rng) for i, pid in enumerate(ch["sides"][t]["xi"])])
            for t in ch["teams"]}


def start_state(ch: dict) -> dict:
    """simulate's start: the innings so far, the one in progress, the clock; the match centre's opening words."""
    s = ch["state"]
    return dict(toss=s.get("toss"), done=s.get("done") or [], current=s.get("current"), clock=s.get("clock", 0),
                follow_on=s.get("follow_on", False), hub=dict(title=ch.get("hub_title") or ch["title"], text=ch.get("situation")))


def weather(ch: dict, seed) -> dict:
    """The attempt's weather at the ground (the country's climate for that week of the year)."""
    days = ch["rules"].get("days") or 1
    wx = WX.draw(seed, f"challenge|{ch['id']}", ch.get("country"), ch.get("week", 26), days)
    if ch.get("rain") and days > 1:
        set_rain(ch, wx, random.Random(f"{seed}|rain|{ch['id']}"))
    if ch.get("sky"):
        today = ch["state"].get("clock", 0) // WX.DAY if days > 1 else 0
        for d in wx["days"][today:]:
            d["cloud"] = min(d["cloud"], ch["sky"].get("cloud_max", 1.0))
            d["humidity"] = min(d["humidity"], ch["sky"].get("humidity_max", 100))
    return wx


def set_rain(ch: dict, wx: dict, rng: random.Random) -> None:
    """A multi-day challenge's set rain (`rain`: {overs, from, until}): about `overs` lost in one or two spells, drawn
    per attempt between ball `from` (default the start's clock) and `until` of the match, in place of the climate's
    rain from today on."""
    spec, D = ch["rain"], WX.DAY
    clock = ch["state"].get("clock", 0)
    lo, hi = max(clock, spec.get("from", 0)), spec.get("until", len(wx["days"]) * D)
    segs = [(max(lo, d * D), min(hi, (d + 1) * D)) for d in range(lo // D, len(wx["days"]))]
    segs = [s for s in segs if s[1] - s[0] >= 6]
    for d in wx["days"][clock // D:]:
        d.update(rain=[], wet=False, light=False, mins=0)
    if not segs:
        return
    total = 6 * max(1, round(spec["overs"] * (0.8 + 0.4 * rng.random())))
    parts = [total] if rng.random() < 0.5 else [total // 12 * 6 + 6, total - (total // 12 * 6 + 6)]
    free = list(segs)
    for n in (p for p in parts if p > 0):
        a, b = rng.choices(free, weights=[e - s for s, e in free])[0]
        n = min(n, b - a)
        at = a + 6 * rng.randrange((b - a - n) // 6 + 1)
        free.remove((a, b))
        free += [s for s in ((a, at), (at + n, b)) if s[1] - s[0] >= 6]
        day = wx["days"][at // D]
        day["rain"] = sorted(day["rain"] + [[at % D, n]])
        day.update(wet=True, forecast=max(day["forecast"], round(0.6 + 0.3 * rng.random(), 2)),
                   mins=round(sum(l for _, l in day["rain"]) / 6 * WX.MIN_PER_OVER))
        if not free:
            break


def play(ch: dict, seed, control=None, log: list | None = None) -> dict:
    """Plays the challenge from where it stands to the end (control: the user's captain, else AI v AI)."""
    rng = random.Random(f"{seed}|challenge|{ch['id']}")
    sd = sides(ch, random.Random(f"{seed}|day|{ch['id']}"))
    home, away = (sd[t] for t in ch["teams"])
    return simulate(rng, ch["rules"], home, away, pitch=ch["pitch"], control=control, log=log,
                    weather=weather(ch, seed), wx_key=f"{seed}|weather|{ch['id']}", start=start_state(ch))


def outcome(ch: dict, team: str, res: dict) -> dict:
    """How the attempt went for the side he captained: win / draw / tie / loss, the stars it earns (the challenge's
    `stars` for that side, by outcome) and the line to show."""
    if res.get("winner") == team:
        out = "win"
    elif res.get("winner") is None:
        out = "tie" if res.get("type") == "tie" else "draw"
    else:
        out = "loss"
    side = ch["sides"][team]
    stars = (side.get("stars") or {}).get(out, {"win": 3, "tie": 2, "draw": 1}.get(out, 0))
    return dict(outcome=out, stars=stars, max_stars=max((side.get("stars") or {"win": 3}).values()),
                line=(side.get("lines") or {}).get(out))
