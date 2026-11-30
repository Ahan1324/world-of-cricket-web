"""
Stadium system: investment in grounds (engine/venues.py).

Week end: each project under way pays its weekly instalment and moves the pitch (or the ground's size) by its share;
a finished project is reported to the team that paid for it.

Decisions: {manager: {"stadium": {"team": t, "venue": ground id (default: t's home ground), "project": kind}}}
or {"team": t, "venue": id, "cancel": true} (the change made so far stays).
"""
from __future__ import annotations

from .. import venues as V
from ..events import Event


class VenueSystem:
    name = "venues"
    accepts = ("stadium",)

    def take(self, world, ctx) -> None:
        if not V.grounds(world):
            return
        d = ctx.date
        for manager, orders in sorted(ctx.decisions.items()):
            items = orders.get("stadium") or []
            for it in items if isinstance(items, list) else [items]:
                t = world.teams.get(it.get("team"))
                vid = it.get("venue") or (t and V.home(world, t.id))
                if t is None or t.manager != manager:
                    why = "not this manager's team"
                elif it.get("cancel"):
                    why = V.cancel_project(world, t.id, vid)
                else:
                    why = V.start_project(world, t.id, vid, it.get("project"))
                kind = "stadium_cancelled" if it.get("cancel") else "stadium_started"
                if why:
                    ctx.events.append(Event("stadium_rejected", d.season, d.week, data=dict(manager=manager, reason=why)))
                else:
                    ctx.events.append(Event(kind, d.season, d.week, data=dict(team=t.id, venue=vid, project=it.get("project"),
                                                                              name=V.grounds(world)[vid]["name"]), actors=[t.id]))

    def on_week_end(self, world, ctx) -> None:
        if not V.grounds(world):
            return
        for payer, vid, kind in V.project_week(world):
            ctx.events.append(Event("stadium_done", ctx.date.season, ctx.date.week,
                                    data=dict(team=payer, venue=vid, project=kind, name=V.grounds(world)[vid]["name"]),
                                    actors=[payer]))
