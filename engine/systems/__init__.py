"""
Systems: each owns one part of the world. The daily tick (engine/tick.py) calls their hooks in a
fixed order.

A system is any object with
    name: str
and any of the hooks (each hook(world, ctx) -> None; mutates world, appends to ctx.events)
    on_week_start, on_day, on_week_end, on_day_end
plus, if it owns decision kinds,
    accepts: tuple[str, ...]          e.g. ("training",)
    take(world, ctx) -> None          ctx.decisions = {manager: {kind: payload}} for those kinds
ctx gives the date, this hook's own seeded RNG and the decisions.
"""
from __future__ import annotations

from typing import Protocol

from .board import BoardSystem
from .calendar import CalendarSystem
from .economy import EconomySystem
from .ftp import FTPSystem
from .leagues import LeagueSystem, NOCSystem
from .lifecycle import LifecycleSystem
from .market import MarketSystem
from .matches import MatchSystem
from .people import PeopleSystem
from .popularity import PopularitySystem
from .trades import TradeSystem
from .venues import VenueSystem


class System(Protocol):
    name: str


def default_systems() -> list[System]:
    # Order matters within each hook: the FTP before leagues before the market (retention, auctions, drafts)
    # before trades (whose windows follow the market's stages) before NOCs before match preparation at the start of a week; at its end the market renews contracts
    # before development, retirements and the intake, then people (drivers, relationships, intentions), stadium works
    # (paid before the economy closes the week), the economy (money, influence income) and the board (objectives,
    # proposals, tours) see the week's results; the calendar moves the date last. Later steps add injuries, events and AI managers.
    return [FTPSystem(), LeagueSystem(), MarketSystem(), TradeSystem(), NOCSystem(), MatchSystem(), LifecycleSystem(),
            PeopleSystem(), VenueSystem(), EconomySystem(), BoardSystem(), PopularitySystem(), CalendarSystem()]


def accepted_decisions(systems: list[System] | None = None) -> dict[str, str]:
    """Decision kind -> owning system (what managers, the AI and clients may submit)."""
    return {k: s.name for s in (systems or default_systems()) for k in getattr(s, "accepts", ())}
