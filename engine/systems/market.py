"""
Market system: contracts, free agency, central contracts and each franchise league's market.

Week start:
  - new registrations get rookie terms
  - first week of the season (early March, engine/dates.py): every board awards its central contracts for the season (a manager's board starts from the
    board's advice and can change them at any time)
  - the free-agency window (domestic): offers and choices every week, older unsigned players may retire
    when it closes; pending offers from managers are answered within a week at any time
  - clubs below the minimum squad are topped up from free agents
  - franchise leagues: retention, auction / draft / signing round and top-ups before each edition
    (engine/market/league_market.py); a live room stops the clock for a manager whose team is in it
Week end, last week of the season: domestic contracts are renewed or end, and one free-agency round runs
before the youth intake fills the gaps.

Decisions:
  contract_offer     {"team", "player", "wage", "years"}: sign a free agent (answered within a week), extend
                     one of your own players (answered at once), or sign directly in a league that allows it
  contract_release   {"team", "player", "now": bool, "choice": "release" | "renew", "cushion": bool}: release
                     now (the rest of the contract is paid out; influence for a star), or decide what happens
                     when his contract ends
  central_contracts  {"board", "grades": {player: "A" | "B" | "C" | "D" | null}}
  retain             {"team", "players": [...]}: players a franchise keeps before its league's market
  loan               {"from", "to", "player", "weeks"}: a domestic loan between clubs of one board
"""
from __future__ import annotations


from ..events import Event
from ..market import contracts as CT
from ..market import free_agency as FA


class MarketSystem:
    name = "market"
    accepts = ("contract_offer", "contract_release", "central_contracts", "retain", "loan")

    def take(self, world, ctx) -> None:
        if not world.orgs:
            return
        from ..market import actions as MA
        for manager, orders in sorted(ctx.decisions.items()):
            for kind in self.accepts:
                pl = orders.get(kind)
                if pl is None:
                    continue
                for item in (pl if isinstance(pl, list) else [pl]):
                    ctx.events += MA.apply(world, manager, kind, item, ctx.rng, ctx.date)

    def on_week_start(self, world, ctx) -> None:
        if not world.orgs:
            return
        d = ctx.date

        def ev(kind, data, actors):
            return Event(kind, d.season, d.week, data=data, actors=actors)

        self._ensure(world)
        if d.season_first_week:
            self._central(world, ctx, ev)
        M = world.org_config["market"]["domestic"]
        if d.season_week <= M["free_agency_weeks"] or world.market.get("offers"):
            FA.free_agency_round(world, ctx.rng, ctx.events, ev)
        if d.season_week == M["free_agency_weeks"]:
            gone = FA.retire_unsigned(world, ctx.rng, ctx.events, ev)
            for k in gone:
                p = world.players[k]
                ctx.events.append(ev("player_retired", dict(name=p.name, age=d.season - (p.birth_year or d.season),
                                                            reason="no club"), [k]))
        FA.top_up(world, ctx.rng)
        from ..market import league_market as LMK
        LMK.weekly(world, ctx, ev)

    def on_day(self, world, ctx) -> None:
        """A live room the manager has closed is written into the world on the next day."""
        rooms = world.market.get("rooms", {}) if world.orgs else {}
        if not any(r["status"] == "closed" for r in rooms.values()):
            return
        from ..market import league_market as LMK
        d = ctx.date
        for eid in sorted(k for k, r in rooms.items() if r["status"] == "closed"):
            LMK.finalize_room(world, rooms[eid], ctx.events,
                              lambda kind, data, actors: Event(kind, d.season, d.week, data=data, actors=actors))

    def on_week_end(self, world, ctx) -> None:
        if not world.orgs or not ctx.date.season_last_week:
            return
        d = ctx.date

        def ev(kind, data, actors):
            return Event(kind, d.season, d.week, data=data, actors=actors)

        FA.season_renewals(world, ctx.rng, ctx.events, ev)
        FA.free_agency_round(world, ctx.rng, ctx.events, ev)

    @staticmethod
    def _ensure(world) -> None:
        """Rookie terms for new registrations."""
        for r in world.registrations:
            if r.terms is None and r.kind == "domestic" and r.player in world.players:
                CT.rookie_terms(world, r)
                world.players[r.player].relations.setdefault(r.team, 20)

    @staticmethod
    def _central(world, ctx, ev) -> None:
        for b in sorted(t.id for t in world.teams.values() if t.kind == "national"):
            if CT.real_list(world, b) is not None and ctx.date.cricket_season <= world.meta.get("real_contracts_through", -1):
                continue                                 # still on the real contracts the game started with
            org = world.orgs[b]
            org["declined"] = []
            grades = CT.ai_grades(world, b) if world.teams[b].manager == "ai" else CT.carry_grades(world, b)
            rows = CT.award(world, b, grades, ctx.rng)
            if world.teams[b].manager != "ai":
                ctx.events.append(ev("central_contracts", dict(
                    team=b, awarded=sum(1 for r in world.registrations if r.team == b and (r.terms or {}).get("grade")),
                    declined=[r["name"] for r in rows if r["result"] == "declined"],
                    unhappy=[r["name"] for r in rows if r.get("relation", 0) < 0][:10]), [b]))
            else:
                for r in rows:
                    if r["result"] == "declined":
                        ctx.events.append(ev("central_contract_declined", dict(team=b, name=r["name"]), [b, r["player"]]))
