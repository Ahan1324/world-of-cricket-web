"""
The daily tick: (world, decisions) -> world advanced one day + events.

A system is any object with a `name` and any of these hooks, each called as hook(world, ctx):

    on_week_start   once per week, as soon as the calendar enters it (so a world at rest is always
                    prepared for its current day: fixtures, squads, NOCs ...)
    on_day          every day
    on_week_end     on the last day of the week, after every system's on_day
    on_day_end      every day, last (the calendar moves the date here)

Decisions: {manager_id: {kind: payload}}. A system that owns decision kinds lists them in `accepts`
and implements take(world, ctx); ctx.decisions then holds only those kinds. Decisions are taken
before the day is played, whatever day it is. A kind no system accepts is rejected with an event.

Deterministic: every hook gets its own random.Random seeded from (world seed, date, system name);
weekly hooks are seeded by the week, daily hooks by the day. The same world and decisions always
give the same result, and adding a system does not change the random numbers the others draw.
Matches draw from their own per-fixture stream, so the order they are played in does not matter.
"""
from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass, field

from .dates import abs_week
from .events import Event
from .model import DAYS_PER_WEEK, GameDate, World
from .systems import System, default_systems

DAILY_HOOKS = ("on_day", "on_day_end")


def system_rng(world_seed: int, date: GameDate, system: str, hook: str = "") -> random.Random:
    key = f"{world_seed}|{date.season}|{date.week}|{system}"
    if hook in DAILY_HOOKS:
        key += f"|{hook}|{date.day}"
    h = hashlib.sha256(key.encode()).digest()
    return random.Random(int.from_bytes(h[:8], "big"))


@dataclass
class TickContext:
    date: GameDate                    # the day being played (before the calendar moves on)
    decisions: dict                   # manager id -> that manager's orders (only the kinds this system accepts)
    events: list[Event] = field(default_factory=list)
    rng: random.Random | None = None


def _run(world: World, ctx: TickContext, systems, hook: str) -> None:
    for s in systems:
        fn = getattr(s, hook, None)
        if fn is None:
            continue
        ctx.rng = system_rng(world.seed, ctx.date, s.name, hook)
        n = len(ctx.events)
        fn(world, ctx)
        for e in ctx.events[n:]:
            e.day = ctx.date.day


def _take_decisions(world: World, ctx: TickContext, systems, decisions: dict) -> None:
    owners = {k: s for s in systems for k in getattr(s, "accepts", ())}
    for manager, orders in sorted(decisions.items()):
        for kind in sorted(orders or {}):
            if kind not in owners:
                ctx.events.append(Event("decision_rejected", ctx.date.season, ctx.date.week, day=ctx.date.day,
                                        data=dict(manager=manager, kind=kind, reason="unknown decision")))
    for s in systems:
        kinds = getattr(s, "accepts", ())
        mine = {m: {k: v for k, v in (o or {}).items() if k in kinds} for m, o in decisions.items()}
        mine = {m: o for m, o in mine.items() if o}
        if mine:
            sub = TickContext(date=ctx.date, decisions=mine, events=ctx.events)
            sub.rng = system_rng(world.seed, ctx.date, s.name, "take")
            n = len(ctx.events)
            s.take(world, sub)
            for e in ctx.events[n:]:
                e.day = ctx.date.day


def start_week(world: World, systems: list[System] | None = None) -> list[Event]:
    """Runs the on_week_start hooks for the current week if they have not run yet (idempotent)."""
    now = abs_week(world.date.season, world.date.week)
    if world.meta.get("week_started") == now:
        return []
    ctx = TickContext(date=world.date, decisions={})
    _run(world, ctx, systems if systems is not None else default_systems(), "on_week_start")
    world.meta["week_started"] = now
    return ctx.events


def advance_day(world: World, decisions: dict | None = None,
                systems: list[System] | None = None) -> list[Event]:
    """Plays one day in place. Returns the day's events (including the next week's start, if it begins)."""
    systems = systems if systems is not None else default_systems()
    events = start_week(world, systems)
    ctx = TickContext(date=world.date, decisions={}, events=events)
    _take_decisions(world, ctx, systems, decisions or {})
    _run(world, ctx, systems, "on_day")
    if ctx.date.day == DAYS_PER_WEEK:
        _run(world, ctx, systems, "on_week_end")
    _run(world, ctx, systems, "on_day_end")
    if world.date.day == 1:
        ctx.events += start_week(world, systems)
    return ctx.events


def advance_week(world: World, decisions: dict | None = None,
                 systems: list[System] | None = None) -> list[Event]:
    """Plays the rest of the current week day by day (decisions are taken on the first day)."""
    events, start = [], (world.date.season, world.date.week)
    while (world.date.season, world.date.week) == start:
        events += advance_day(world, decisions, systems)
        decisions = None
    return events
