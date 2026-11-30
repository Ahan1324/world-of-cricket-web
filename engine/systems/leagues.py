"""
League and NOC systems.

LeagueSystem: when a published edition window is within SCHEDULE_LEAD weeks, builds its fixtures
(world.leagues); announces league starts and ends.
NOCSystem: noc.lead_weeks before an edition starts, decides every player's NOC (engine/noc.py).
Both use only published data, so the same decisions come out of planning.plan_cycle.
"""
from __future__ import annotations

from .. import leagues as LG
from .. import noc as NOC
from ..dates import abs_week, w_abs
from ..events import Event

SCHEDULE_LEAD = 12


def published_windows(world):
    """(league, window) for every published window from the game's first season on, by start."""
    origin = world.ftp.get("first_season", world.ftp.get("origin", world.date.season))
    rows = [(lg, r) for ftp in world.ftp.get("cycles", {}).values()
            for lg, rs in ftp.get("league_windows", {}).items() for r in rs if r["season"] >= origin]
    seen, out = set(), []
    for lg, r in sorted(rows, key=lambda x: (w_abs(x[1]["start"]), x[0])):
        if (lg, r["season"]) not in seen:
            seen.add((lg, r["season"]))
            out.append((lg, r))
    return out


SQUAD_MIN, LOCAL_SHARE = 20, 0.65


def recruit(world, lg: str, season: int) -> list[str]:
    """
    The market for worlds without the organisation layer (engine/market/league_market.py replaces it): before each edition every franchise tops its
    squad up to SQUAD_MIN with the best T20 players not yet signed in this league (by public rating),
    keeping about LOCAL_SHARE of its squad from the league's home country.
    """
    from ..fixtures import league_country
    from ..model import Registration
    from ..selection import bat_rating, bowl_rating
    home = league_country(world, lg)
    teams = world.competitions[lg].teams
    signed_here = {r.player for r in world.registrations if r.competition == lg}
    free = sorted((p for p in world.players.values() if not p.retired and p.id not in signed_here and p.state),
                  key=lambda p: (-max(bat_rating(p, "t20"), bowl_rating(p, "t20")), p.id))
    out = []
    for tid in sorted(teams):
        squad = [r.player for r in world.registrations if r.team == tid]
        local = sum(1 for x in squad if world.players[x].nationality == home)
        while len(squad) < SQUAD_MIN and free:
            want_local = local < LOCAL_SHARE * SQUAD_MIN
            pick = next((p for p in free if (p.nationality == home) == want_local), free[0])
            free.remove(pick)
            world.register(Registration(pick.id, tid, lg, "franchise", season, season + 1))
            squad.append(pick.id)
            local += pick.nationality == home
            out.append(pick.id)
    return out


class LeagueSystem:
    name = "leagues"

    def on_week_start(self, world, ctx) -> None:
        now = abs_week(ctx.date.season, ctx.date.week)
        for lg, r in published_windows(world):
            eid = f"{lg}-{r['season']}"
            start = w_abs(r["start"])
            if (eid not in world.leagues and start - now <= SCHEDULE_LEAD and now < start + r["weeks"]
                    and lg in world.competitions):
                world.leagues[eid] = LG.make_edition(world, lg, r)
                signed = [] if world.orgs else recruit(world, lg, r["season"])    # the market system signs players
                if signed:
                    ctx.events.append(Event("franchise_signings", ctx.date.season, ctx.date.week,
                                            data=dict(league=lg, n=len(signed)), actors=signed[:50]))
                ctx.events.append(Event("league_scheduled", ctx.date.season, ctx.date.week,
                                        data=dict(id=eid, matches=len(world.leagues[eid]["matches"]),
                                                  start=world.leagues[eid]["start"], shift=r["shift"])))
        for eid, ed in world.leagues.items():
            if w_abs(ed["start"]) == now:
                ctx.events.append(Event("league_start", ctx.date.season, ctx.date.week, data=dict(id=eid)))
            if w_abs(ed["end"]) == now:
                ctx.events.append(Event("league_end", ctx.date.season, ctx.date.week, data=dict(id=eid)))
        for eid in [e for e, ed in world.leagues.items() if w_abs(ed["end"]) < now - 52]:
            del world.leagues[eid]


class NOCSystem:
    """Decisions (a national board's manager):
      noc_policy    {"board", "league", "policy"} and / or {"board", "max_foreign_leagues": n}: the board's standing
                    policy (applies to editions not yet decided)
      noc_override  {"board", "player", "league" (or "*"), "decision": "grant" | "partial" | "refuse" | null}: one
                    player's ruling; costs influence (more to refuse a star who wants to go)"""
    name = "noc"
    accepts = ("noc_policy", "noc_override")

    def take(self, world, ctx) -> None:
        from ..ftp.config import NOC_POLICIES
        for manager, orders in sorted(ctx.decisions.items()):
            for kind in self.accepts:
                pl = orders.get(kind)
                for item in (pl if isinstance(pl, list) else [pl] if pl else []):
                    b = (item or {}).get("board")
                    t = world.teams.get(b)
                    if t is None or t.kind != "national" or t.manager != manager:
                        ctx.events.append(Event(f"{kind}_rejected", ctx.date.season, ctx.date.week,
                                                data=dict(manager=manager, reason="not this manager's board")))
                        continue
                    ev = self._policy(world, b, item, NOC_POLICIES, ctx) if kind == "noc_policy" else self._override(world, b, item, ctx)
                    ctx.events.append(ev)

    @staticmethod
    def _policy(world, b, item, policies, ctx):
        noc = world.ftp_config["boards"][b].setdefault("noc", {})
        lg, pol = item.get("league"), item.get("policy")
        if lg is not None:
            if (lg != "default" and lg not in world.ftp_config["leagues"]) or pol not in policies:
                return Event("noc_policy_rejected", ctx.date.season, ctx.date.week, data=dict(reason=f"policy must be one of {policies}"))
            noc[lg] = pol
        if item.get("max_foreign_leagues") is not None:
            noc["max_foreign_leagues"] = max(0, min(12, int(item["max_foreign_leagues"])))
        return Event("noc_policy_set", ctx.date.season, ctx.date.week, data=dict(board=b, noc=dict(noc)), actors=[b])

    @staticmethod
    def _override(world, b, item, ctx):
        from ..org import influence as INF
        from ..people.actions import status_of
        pid, lg, dec = item.get("player"), item.get("league", "*"), item.get("decision")
        p = world.players.get(pid)
        if p is None or p.nationality != world.teams[b].name or (lg != "*" and lg not in world.ftp_config["leagues"]):
            return Event("noc_override_rejected", ctx.date.season, ctx.date.week, data=dict(reason="unknown player or league"))
        ov = world.orgs[b].setdefault("noc_overrides", {})
        key = f"{lg}|{pid}"
        if dec is None:
            ov.pop(key, None)
            return Event("noc_override_set", ctx.date.season, ctx.date.week, data=dict(board=b, player=pid, league=lg, decision=None), actors=[b])
        if dec not in ("grant", "partial", "refuse"):
            return Event("noc_override_rejected", ctx.date.season, ctx.date.week, data=dict(reason="grant, partial or refuse"))
        hard = dec == "refuse"
        cost = INF.cost(world, b, "noc_override", p if hard else None, status_of(world, b, pid) if hard else 0.0)
        if not INF.spend(world, b, cost, f"NOC ruling for {p.name}"):
            return Event("noc_override_rejected", ctx.date.season, ctx.date.week, data=dict(reason=f"needs {cost:.0f} influence"))
        ov[key] = dec
        return Event("noc_override_set", ctx.date.season, ctx.date.week,
                     data=dict(board=b, player=pid, name=p.name, league=lg, decision=dec, influence=cost), actors=[b, pid])

    def on_week_start(self, world, ctx) -> None:
        now = abs_week(ctx.date.season, ctx.date.week)
        lead = world.ftp_config["noc"]["lead_weeks"]
        for eid, ed in sorted(world.leagues.items(), key=lambda x: (w_abs(x[1]["start"]), x[0])):
            if ed["noc"] is None and w_abs(ed["start"]) - lead <= now:
                rows = NOC.resolve_edition(world, ed, NOC.edition_rng(world, eid))
                counts: dict[str, int] = {}
                for row in rows:
                    counts[row["status"]] = counts.get(row["status"], 0) + 1
                ctx.events.append(Event("noc_decisions", ctx.date.season, ctx.date.week, data=dict(id=eid, **counts)))
                for row in rows:
                    if row["status"] == "quit_international":
                        ctx.events.append(Event("player_franchise_only", ctx.date.season, ctx.date.week,
                                                data=dict(edition=eid, reason=row["reason"]),
                                                actors=[row["player"], row["board"]]))
