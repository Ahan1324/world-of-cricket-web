"""
Board system: the board's priorities and confidence, influence from results, rule-change proposals, extra
tours and the domestic level.

Week start: in week 1 every organisation starts the season's priorities (engine/org/objectives.py), and last
season's motions are decided (engine/org/proposals.py: weighted votes; passed ones apply); tour proposals that
are due are resolved; AI boards sometimes propose an extra series, a domestic change (clubs, dates, matches) or an
ICC motion, and AI franchises a change to their league's rules (engine/org/proposals.py).
Week end: domestic-game projects pay their instalment and finished ones found their competition; series and finals
decided this week pay influence (engine/org/results.py); every priority is
re-measured; a board whose confidence is at its warning level is in a public crisis (influence earns less)
and its displeasure costs influence. At season end first-class tables pay, the priorities are settled
(confidence and a little influence), the domestic levels move, and boards whose confidence has collapsed
force a change of direction. Then, for managed sides, the warnings, the ultimatum (influence below 0: a year
to recover) and the sack (engine/org/tenure.py), and at season end the board's verdict.

Decisions:
  proposal               {"team", "scope", "rule", "value"}            a motion in a body (engine/org/proposals.py)
  vote                   {"team", "id", "vote": "yes" | "no"}          on an open motion
  lobby                  {"team", "id", "target", "side": "yes" | "no"}  spend influence to turn a member's vote
  propose_tour           {"board", "opponent", "host", "tests", "odis", "t20is", "start"?, "sweetener"?}
  tour_reply             {"board", "id", "answer": "yes" | "no"}       to another board's proposal
  objective_renegotiate  {"team", "id": priority}                      ease off one priority (once a season, influence)
  domestic_setup         {"board", "format": "t20" | "la" | "fc", "clubs"?}   start building a domestic competition
                                                                       (engine/org/development.py: money weekly, influence now)
  noc_policy             {"board", "league", "policy"} / {"board", "max_foreign_leagues"}   (owned by the NOC system)
"""
from __future__ import annotations

import random

from ..events import Event
from ..org import development as DEV
from ..org import domestic as DOM
from ..org import influence as INF
from ..org import objectives as OBJ
from ..org import proposals as PR
from ..org import results as RES
from ..org import tenure as TEN
from ..org import tours as TR


class BoardSystem:
    name = "board"
    accepts = ("proposal", "vote", "lobby", "propose_tour", "tour_reply", "objective_renegotiate", "domestic_setup")

    def take(self, world, ctx) -> None:
        if not world.orgs:
            return
        d = ctx.date

        def ev(kind, data, actors):
            return Event(kind, d.season, d.week, data=data, actors=actors)

        for manager, orders in sorted(ctx.decisions.items()):
            for kind in self.accepts:
                pl = orders.get(kind)
                if pl is None:
                    continue
                for item in (pl if isinstance(pl, list) else [pl]):
                    ctx.events += self._decide(world, manager, kind, item or {}, ev)

    @staticmethod
    def _decide(world, manager, kind, item, ev) -> list:
        team = item.get("team") or item.get("board")
        t = world.teams.get(team)
        if t is None or t.manager != manager:
            return [ev(f"{kind}_rejected", dict(manager=manager, reason="not this manager's team"), [team or ""])]
        if kind == "proposal":
            prop, why = PR.submit(world, team, item.get("scope", ""), item.get("rule", ""), item.get("value"))
            if prop is None:
                return [ev("proposal_rejected", dict(manager=manager, reason=why), [team])]
            return [ev("proposal_open", dict(id=prop["id"], scope=prop["scope"], rule=prop["rule"], value=prop["value"],
                                             old=prop["old"], proposer=team, reserved=prop["reserved"], text=PR.describe(world, prop)),
                       [team] + prop["stakeholders"])]
        if kind == "lobby":
            cost, why = PR.lobby(world, team, item.get("id"), item.get("target"), item.get("side"))
            if why:
                return [ev("lobby_rejected", dict(manager=manager, reason=why), [team])]
            return [ev("vote_lobbied", dict(id=item.get("id"), target=item.get("target"), side=item.get("side"), cost=cost), [team])]
        if kind == "vote":
            why = PR.vote(world, team, item.get("id"), item.get("vote"))
            return [ev("vote_rejected", dict(manager=manager, reason=why), [team])] if why else \
                [ev("vote_cast", dict(id=item.get("id"), vote=item.get("vote")), [team])]
        if kind == "propose_tour":
            if t.kind != "national":
                return [ev("propose_tour_rejected", dict(manager=manager, reason="only national boards arrange tours"), [team])]
            prop, why = TR.propose(world, team, item)
            if prop is None:
                return [ev("propose_tour_rejected", dict(manager=manager, reason=why), [team])]
            return [ev("tour_proposed", dict(id=prop["id"], opponent=prop["opponent"], host=prop["host"], chance=prop["chance"]),
                       [team, prop["opponent"]])]
        if kind == "tour_reply":
            why = TR.reply(world, team, item.get("id"), item.get("answer"))
            return [ev("tour_reply_rejected", dict(manager=manager, reason=why), [team])] if why else []
        if kind == "domestic_setup":
            why = DEV.start_found(world, team, item.get("format"), item.get("clubs"))
            if why:
                return [ev("domestic_setup_rejected", dict(manager=manager, reason=why), [team])]
            pr = DEV.projects(world)[team]
            return [ev("domestic_setup_started", dict(team=team, format=pr["format"], weeks=pr["weeks"], money=pr["money"]), [team])]
        if kind == "objective_renegotiate":
            org = world.orgs[team]
            if org.get("renegotiated") == world.date.cricket_season:
                return [ev("objective_renegotiate_rejected", dict(manager=manager, reason="already renegotiated this season"), [team])]
            cost = INF.cost(world, team, "objective_renegotiate")
            if not INF.can_afford(world, team, cost):
                return [ev("objective_renegotiate_rejected", dict(manager=manager, reason=f"needs {cost:.0f} influence"), [team])]
            name = OBJ.renegotiate(world, team, item.get("id"))
            if name is None:
                return [ev("objective_renegotiate_rejected", dict(manager=manager, reason="not one of the board's priorities"), [team])]
            INF.spend(world, team, cost, f"the board eases off: {name}")
            return [ev("objective_changed", dict(team=team, label=name), [team])]
        return []

    def on_week_start(self, world, ctx) -> None:
        if not world.orgs:
            return
        d = ctx.date

        def ev(kind, data, actors):
            return Event(kind, d.season, d.week, data=data, actors=actors)

        if d.season_first_week:
            cache = OBJ.week_cache(world)
            summary = OBJ.season_summary(world, d.cricket_season)
            for tid in sorted(world.orgs):
                if tid not in world.teams:
                    continue
                OBJ.start_season(world, tid, cache)
                pr = OBJ.evaluate(world, tid, summary, cache)
                if world.teams[tid].manager != "ai":
                    top = sorted(pr["dims"].values(), key=lambda v: -v["pull"])[:3]
                    ctx.events.append(ev("objectives_set", dict(team=tid, labels=[v["label"] for v in top]), [tid]))
        for pid in sorted(world.politics.get("proposals", {})):
            prop = world.politics["proposals"][pid]
            if prop["status"] == "open" and prop.get("season", d.cricket_season - 1) < d.cricket_season:
                PR.resolve(world, prop, ctx.rng)
                ctx.events.append(ev("proposal_result", dict(id=pid, scope=prop["scope"], rule=prop["rule"], value=prop["value"],
                                                             status=prop["status"], support=prop["support"], cost=prop["cost"],
                                                             proposer=prop["proposer"], text=PR.describe(world, prop)),
                                     [prop["proposer"]] + prop["stakeholders"]))
        PR.lapse_old(world)
        TR.resolve_due(world, ctx.rng, ctx.events, ev)
        if d.season_first_week:
            for b, k in DEV.ai_found(world):
                ctx.events.append(ev("domestic_setup_started", dict(team=b, format=k, ai=True), [b]))
        if d.season_week == 8:
            self._ai_initiatives(world, ctx, ev)
            for prop in PR.ai_motions(world, ctx.rng) + PR.ai_league_motions(world):
                ctx.events.append(ev("proposal_open", dict(id=prop["id"], scope=prop["scope"], rule=prop["rule"], value=prop["value"],
                                                           old=prop["old"], proposer=prop["proposer"], reserved=prop["reserved"],
                                                           text=PR.describe(world, prop)), [prop["proposer"]] + prop["stakeholders"]))

    @staticmethod
    def _ai_initiatives(world, ctx, ev) -> None:
        I = world.org_config["influence"]["ai"]
        for b in sorted(t for t, x in world.teams.items() if x.kind == "national" and x.manager == "ai"):
            r = random.Random(f"{world.seed}|initiative|{b}|{ctx.date.cricket_season}")
            if r.random() < I["tour_proposal_chance"]:
                prop = TR.ai_propose(world, b, r)
                if prop:
                    ctx.events.append(ev("tour_proposed", dict(id=prop["id"], opponent=prop["opponent"], host=prop["host"],
                                                               chance=prop["chance"]), [b, prop["opponent"]]))
            if r.random() < I["rule_proposal_chance"] and INF.balance(world, b) > I["min_reserve"] + 15:
                prop = PR.ai_domestic_motion(world, b)
                if prop:
                    ctx.events.append(ev("proposal_open", dict(id=prop["id"], scope=prop["scope"], rule=prop["rule"],
                                                               value=prop["value"], old=prop["old"], proposer=b,
                                                               reserved=prop["reserved"], text=PR.describe(world, prop)),
                                         [b] + prop["stakeholders"]))

    def on_week_end(self, world, ctx) -> None:
        if not world.orgs:
            return
        d = ctx.date

        def ev(kind, data, actors):
            return Event(kind, d.season, d.week, data=data, actors=actors)

        for b, k in DEV.project_week(world):
            ctx.events.append(ev("domestic_founded", dict(team=b, format=k, clubs=len(world.lifecycle_config["domestic"][b]["clubs"])),
                                 [b]))
        over = d.season_last_week
        summary = OBJ.season_summary(world, d.cricket_season)
        cache = OBJ.week_cache(world)
        self._honours(world, ctx, ev, RES.settle_week(world, cache["fx"], cache["pct"]))
        if over:
            self._honours(world, ctx, ev, RES.settle_tables(world, d.cricket_season))
        C = world.org_config["influence"]
        for tid in sorted(world.orgs):
            if tid not in world.teams:
                continue
            OBJ.evaluate(world, tid, summary, cache, over)
            if world.orgs[tid]["confidence"] <= C["confidence"]["warn"]:
                INF.mark_crisis(world, tid, C["crisis"]["confidence_weeks"], "the board's confidence is low")
            TEN.displeasure(world, tid)
        season = self._season_end(world, ctx, ev) if over else {}
        for tid in sorted(t for t, x in world.teams.items() if x.manager != "ai" and t in world.orgs):
            for kind, data in TEN.check(world, tid, ctx.rng):
                ctx.events.append(ev(kind, data, [tid] + ([data["new"]] if "new" in data else [])))
        for tid, (sat, di, dc, collapsed) in sorted(season.items()):
            org = world.orgs[tid]
            ctx.events.append(ev("objective_result", dict(team=tid, satisfaction=sat, influence=di, confidence=dc,
                                                          verdict=TEN.verdict(world, tid, sat, collapsed),
                                                          now=dict(influence=org["influence"], confidence=org["confidence"]),
                                                          until=(org.get("ultimatum") or {}).get("until")), [tid]))

    @staticmethod
    def _honours(world, ctx, ev, paid) -> None:
        for tid, amount, reason in paid:
            if world.teams[tid].manager != "ai":
                ctx.events.append(ev("influence_earned", dict(team=tid, influence=amount, reason=reason), [tid]))

    @staticmethod
    def _season_end(world, ctx, ev) -> dict:
        """-> {managed side: (satisfaction, influence, confidence, collapsed)} for the verdicts."""
        C = world.org_config["influence"]["confidence"]
        out = {}
        for tid in sorted(world.orgs):
            if tid not in world.teams:
                continue
            org = world.orgs[tid]
            sat, di, dc = OBJ.settle(world, tid)
            collapsed = org["confidence"] <= C["crisis"]
            if collapsed:
                TEN.collapse(world, tid)
                ctx.events.append(ev("change_of_direction", dict(team=tid, influence=org["influence"]), [tid]))
            if world.teams[tid].manager != "ai":
                out[tid] = (sat, di, dc, collapsed)
        for b, old, new in DOM.level_drift(world, ctx.date.cricket_season):
            if world.teams.get(b) and world.teams[b].manager != "ai" and abs(new - old) > 1e-4:
                ctx.events.append(ev("domestic_level", dict(team=b, old=old, new=new), [b]))
        return out
