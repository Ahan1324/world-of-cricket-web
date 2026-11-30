"""
FTP system: keeps a published Future Tours Programme for the current and next cycle.

- First tick of a world (no programme yet): generate the current cycle, opening with the real calendar
  (upcoming_games.json, engine/ftp/real.py) where it covers the cycle.
- At settings.publish (year 2, week 26 of a cycle): generate the next cycle from the latest
  popularity, team strength, registrations and lobbies. Lobbies submitted before then count.
  A world that starts after that point generates it on its first tick.
- Each week start: keep the World Cup League 2 / Challenge League results (engine/ftp/pathway.py); in a cycle's first
  week review the pathway (promotion, relegation) and draw the cycle's rounds again if its members changed; make the
  week's mid-cycle amendments (engine/ftp/amend.py: political rows, scrapped ICC editions, replacement series, league
  windows moved off ICC events); then announce tours and ICC events starting that week.

Decisions: {manager_id: {"ftp_lobby": [lobby, ...]}} from the manager of a national team.
"""
from __future__ import annotations

from .. import ftp as FTP
from ..events import Event


class FTPSystem:
    name = "ftp"
    accepts = ("ftp_lobby",)

    def take(self, world, ctx) -> None:
        self._take_lobbies(world, ctx)

    def on_week_start(self, world, ctx) -> None:
        d = ctx.date
        world.ftp.setdefault("origin", d.season)
        S = world.ftp_config["settings"]
        cur = FTP.cycle_of(world, d.season)
        cycles = world.ftp.setdefault("cycles", {})
        todo = []
        if str(cur) not in cycles:
            todo.append(cur)
        if (d.season - cur, d.week) >= (S["publish"]["year_offset"], S["publish"]["week"]) and str(cur + S["cycle_years"]) not in cycles:
            todo.append(cur + S["cycle_years"])
        for c in todo:
            real = FTP.real.load(world.ftp_config, c) if c == world.ftp["origin"] else None
            ftp = FTP.generate_cycle(world, c, ctx.rng, real)
            ctx.events.append(Event("ftp_published", d.season, d.week, data=dict(
                cycle_start=c, tours=len(ftp["tours"]), events=len(ftp["events"]), unplaced=len(ftp["unplaced"]),
                effects=ftp["effects"]["active"], lobbies=[o["success"] for o in ftp["lobby_outcomes"]])))
        self._amend(world, ctx, cur)
        ftp = cycles.get(str(cur))
        if ftp:
            for e in ftp["events"]:
                if (e["start"]["season"], e["start"]["week"]) == (d.season, d.week):
                    ctx.events.append(Event("icc_event_start", d.season, d.week, data=dict(id=e["id"], name=e["name"]),
                                            actors=list(e.get("field") or e["participants"])))
            for t in ftp["tours"]:
                if (t["start"]["season"], t["start"]["week"]) == (d.season, d.week):
                    ctx.events.append(Event("tour_start", d.season, d.week, data=dict(id=t["id"], name=t["name"]),
                                            actors=list(t["teams"])))

    @staticmethod
    def _amend(world, ctx, cur: int) -> None:
        d = ctx.date
        FTP.pathway.note_results(world)
        prev = cur - world.ftp_config["settings"]["cycle_years"]
        if d.season == cur and d.week == 1 and (str(prev) in world.ftp.get("cycles", {})
                                                 or any(k.endswith(f"-{prev}") for k in world.ftp.get("pathway", {}).get("results", {}))):
            changes = FTP.pathway.review(world, prev)
            for c in changes:
                name = world.teams[c["team"]].name
                text = (f"{name} win promotion to World Cup League 2 and gain ODI status." if c["change"] == "promoted"
                        else f"{name} are relegated to the Challenge League and lose ODI status.")
                ctx.events.append(Event("pathway_review", d.season, d.week, data=dict(c, text=text), actors=[c["team"]]))
                if c["change"] == "relegated":
                    FTP.amend.drop_format(world, c["team"], "odi", ctx.events)
            if changes:
                FTP.amend.redraw_pathway(world, cur)
        FTP.amend.week(world, ctx.events)

    @staticmethod
    def _take_lobbies(world, ctx) -> None:
        for manager, orders in sorted(ctx.decisions.items()):
            for lb in orders.get("ftp_lobby", []):
                board = lb.get("board")
                team = world.teams.get(board)
                if team is None or team.kind != "national" or team.manager != manager:
                    ctx.events.append(Event("ftp_lobby_rejected", ctx.date.season, ctx.date.week,
                                            data=dict(manager=manager, lobby=lb, reason="not this manager's board")))
                    continue
                try:
                    FTP.lobby.validate_lobby(lb, world.ftp_config["boards"])
                except ValueError as e:
                    ctx.events.append(Event("ftp_lobby_rejected", ctx.date.season, ctx.date.week,
                                            data=dict(manager=manager, lobby=lb, reason=str(e))))
                    continue
                if world.orgs:                       # lobbying costs influence
                    from ..org import influence as INF
                    if lb.get("type") == "host_event" and lb.get("event") not in world.ftp_config["events"]:
                        ctx.events.append(Event("ftp_lobby_rejected", ctx.date.season, ctx.date.week,
                                                data=dict(manager=manager, lobby=lb, reason="unknown event")))
                        continue
                    cost = INF.cost(world, board, f"lobby:{lb.get('type')}")
                    if not INF.spend(world, board, cost, f"FTP lobby: {lb.get('type')}"):
                        ctx.events.append(Event("ftp_lobby_rejected", ctx.date.season, ctx.date.week,
                                                data=dict(manager=manager, lobby=lb, reason=f"needs {cost:.0f} influence")))
                        continue
                FTP.submit_lobby(world, lb)
                ctx.events.append(Event("ftp_lobby_submitted", ctx.date.season, ctx.date.week,
                                        data=dict(lobby=lb), actors=[board]))
