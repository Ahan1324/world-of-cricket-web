"""
A player's relationship (-100 .. 100) with a team, and the events he remembers.

The relationship with his own national board is Player.board_relation (the NOC rules read it); with
franchises and clubs it is Player.relations[team]. It stays after he leaves a team, so how a team treated
its players is remembered (its employer reputation).

Each week the relationship moves part of the way to its target: 100 x tanh((base + driver points + memory)
/ curve) (engine/people/drivers.py). Memory is a list of events per team, each worth points that halve
every half_life weeks. An event also moves the relationship at once by `immediate` of its points.
"""
from __future__ import annotations

import math

from ..dates import abs_week

DEFAULT = 0.0


def relation(world, p, tid: str) -> float:
    t = world.teams.get(tid)
    if t is not None and t.kind == "national" and p.nationality == t.name:
        return p.board_relation
    return p.relations.get(tid, DEFAULT)


def set_relation(world, p, tid: str, value: float) -> None:
    value = round(max(-100.0, min(100.0, value)), 1)
    t = world.teams.get(tid)
    if t is not None and t.kind == "national" and p.nationality == t.name:
        p.board_relation = value
    else:
        p.relations[tid] = value


def now_week(world) -> int:
    return abs_week(world.date.season, world.date.week)


def remember(world, p, tid: str, reason: str, scale: float = 1.0, cushion: bool = False) -> float:
    """He remembers an event with this team (points from people.json memory.events x scale; halved if
    cushioned). Moves the relationship at once by `immediate` of it. -> the points remembered."""
    M = world.org_config["people"]["memory"]
    pts = M["events"].get(reason, 0.0) * scale * (0.5 if cushion else 1.0)
    if abs(pts) < M["min"]:
        return 0.0
    p.memory.setdefault(tid, []).append([reason, round(pts, 2), now_week(world)])
    set_relation(world, p, tid, relation(world, p, tid) + M["immediate"] * pts)
    return round(pts, 2)


def faded(world, pts: float, week: int, now: int | None = None) -> float:
    hl = world.org_config["people"]["memory"]["half_life"]
    return pts * 0.5 ** (((now if now is not None else now_week(world)) - week) / hl)


def memory_items(world, p, tid: str) -> list[tuple[str, float, int]]:
    """(reason, current points, week) of what he still remembers about this team."""
    now = now_week(world)
    return [(r, round(faded(world, pts, wk, now), 1), wk) for r, pts, wk in p.memory.get(tid, [])]


def memory_total(world, p, tid: str) -> float:
    return sum(v for _, v, _ in memory_items(world, p, tid))


def forget(world, p) -> None:
    """Drops events that have faded below the minimum."""
    if not p.memory:
        return
    M, now = world.org_config["people"]["memory"], now_week(world)
    for tid in list(p.memory):
        keep = [e for e in p.memory[tid] if abs(faded(world, e[1], e[2], now)) >= M["min"]]
        if keep:
            p.memory[tid] = keep
        else:
            del p.memory[tid]


def target_of(world, points: float) -> float:
    R = world.org_config["people"]["relationship"]
    return 100.0 * math.tanh((R["base"] + points) / R["curve"])


def drift(world, p, tid: str, target: float) -> None:
    R = world.org_config["people"]["relationship"]
    cur = relation(world, p, tid)
    set_relation(world, p, tid, cur + R["drift"] * (target - cur))


def effort(world, p, tid: str | None) -> float:
    """Skill offset (log scale) in a match from his relationship with the team he is playing for."""
    if not world.org_config or tid is None:
        return 0.0
    E = world.org_config["people"]["effort"]
    r = relation(world, p, tid)
    if r < E["low"]:
        return E["low_max"] * (E["low"] - r) / (E["low"] + 100)
    if r > E["high"]:
        return E["high_max"] * (r - E["high"]) / (100 - E["high"])
    return 0.0
