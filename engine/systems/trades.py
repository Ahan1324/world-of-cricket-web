"""
Trade system: at the start of each week, offers to managers lapse, players on the block at their own wish are released
when their window closes, and AI franchises and clubs in an open trade window look for deals among themselves (or offer
them to a manager). engine/market/trades.py. A manager's own proposals and answers are answered at once (webapp).
"""
from __future__ import annotations

from ..events import Event


class TradeSystem:
    name = "trades"

    def on_week_start(self, world, ctx) -> None:
        if not world.orgs:
            return
        from ..market import trades as TRD
        d = ctx.date
        TRD.weekly(world, ctx.rng, ctx.events, lambda kind, data, actors: Event(kind, d.season, d.week, data=data, actors=actors))
