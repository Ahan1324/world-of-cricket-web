"""
Economy system.

Week start: in the season's first week, every organisation on autopilot (AI sides always; a manager's until the
manager sets the budget) sets its budget for the season (economy.auto_budget). Week end: matches played this
week are settled (gate, fees, travel, finals' prize money), a week of income and running costs is posted,
the dressing-room influence drip is paid, debt is checked every four weeks (a debt crisis is a public crisis:
influence earns less for a while), and in the last week the season's accounts are closed
(first-class prizes, fans, normal revenue).

Decisions: {manager: {"budget": {"team": t, "staff": usd, "facilities": usd, ...}}} (yearly amounts; switches
autopilot off), or {"team": t, "autopilot": true} (back on: the autopilot's budget from now).
"""
from __future__ import annotations

from ..events import Event
from ..org import economy as ECO
from ..org import influence as INF
from ..org.setup import ensure_new_teams


class EconomySystem:
    name = "economy"
    accepts = ("budget",)

    def take(self, world, ctx) -> None:
        if not world.orgs:
            return
        for manager, orders in sorted(ctx.decisions.items()):
            b = orders.get("budget") or {}
            t = world.teams.get(b.get("team"))
            if t is None or t.manager != manager:
                ctx.events.append(Event("budget_rejected", ctx.date.season, ctx.date.week,
                                        data=dict(manager=manager, reason="not this manager's team")))
                continue
            ECO.manager_budget(world, t.id, b)
            ctx.events.append(Event("budget_set", ctx.date.season, ctx.date.week, data=dict(team=t.id), actors=[t.id]))

    def on_week_start(self, world, ctx) -> None:
        if not world.orgs:
            return
        ensure_new_teams(world)
        if ctx.date.season_first_week:
            for tid in sorted(world.orgs):
                if tid in world.teams and (world.teams[tid].manager == "ai" or world.orgs[tid].get("autopilot", True)):
                    ECO.auto_budget(world, tid)

    def on_week_end(self, world, ctx) -> None:
        if not world.orgs:
            return
        d = ctx.date
        ECO.settle_week(world)
        ECO.weekly(world)
        INF.drip(world)
        if d.week % 4 == 0:
            self._debt(world, ctx)
        if d.season_last_week:
            ECO.season_end(world, d.cricket_season)

    @staticmethod
    def _debt(world, ctx) -> None:
        D = world.org_config["economy"]["debt"]
        for tid in sorted(world.orgs):
            org = world.orgs[tid]
            if tid not in world.teams or org["cash"] >= 0:
                continue
            share = -org["cash"] / max(1.0, org["normal"])
            if share >= D["crisis"]:
                org["confidence"] = max(0.0, org["confidence"] - D["confidence_hit"])
                INF.earn(world, tid, -D["influence_hit"], "debt crisis")
                INF.mark_crisis(world, tid, world.org_config["influence"]["crisis"]["debt_weeks"], "debt crisis")
                ctx.events.append(Event("debt_crisis", ctx.date.season, ctx.date.week,
                                        data=dict(team=tid, debt=round(-org["cash"])), actors=[tid]))
            elif share >= D["warn"] and org.get("debt_warned") != ctx.date.cricket_season:
                org["debt_warned"] = ctx.date.cricket_season
                ctx.events.append(Event("debt_warning", ctx.date.season, ctx.date.week,
                                        data=dict(team=tid, debt=round(-org["cash"])), actors=[tid]))
