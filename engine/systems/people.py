"""
People system (end of each week). For every active player and each team he is tied to (registrations, plus
his national side by nationality): the five drivers (engine/people/drivers.py), the relationship's target from
them and his memory, and a step towards it. Then what he wants (engine/people/intentions.py): his best
league and NOC wish, quitting international cricket. Players whose domestic contract ends this season name
their terms for a new one (intentions.contract_talks; nobody makes demands mid-contract) and AI clubs answer them,
broken promises of a place are remembered and run out, faded memories are forgotten, and each team's employer reputation is updated (the mean relationship of
everyone who has played for it), as is its key players' relationship with it (org["key_relation"]: weighted by
standing, players with standing >= the influence drip's key_standing).

Capped players thinking of retiring from a format for their country tell their board, which may answer
(engine/people/retirement.py).

Decisions: demand_reply, captain (engine/people/actions.py), retire_talk (engine/people/retirement.py).
"""
from __future__ import annotations

from collections import defaultdict

from ..dates import abs_week, w_abs
from ..events import Event
from ..org.common import squads_by_team, standing
from ..people import actions as PA
from ..people import intentions as INT
from ..people import retirement as RET
from ..people.drivers import Ctx, drivers, num_fans_start, record_omissions, ties
from ..people.relations import drift, forget, remember


class PeopleSystem:
    name = "people"
    accepts = ("demand_reply", "captain", "retire_talk")

    def take(self, world, ctx) -> None:
        if not world.orgs:
            return
        fn = dict(demand_reply=PA.demand_reply, captain=PA.captain, retire_talk=RET.reply)
        for manager, orders in sorted(ctx.decisions.items()):
            for kind in self.accepts:
                pl = orders.get(kind)
                if pl is None:
                    continue
                for item in (pl if isinstance(pl, list) else [pl]):
                    ctx.events += fn[kind](world, manager, item or {}, ctx.rng, ctx.date)

    def on_week_start(self, world, ctx) -> None:
        if not world.orgs or not ctx.date.season_first_week:
            return
        for tid in sorted(world.orgs):
            if tid in world.teams:
                PA.ai_captains(world, tid, ctx.date)

    def on_week_end(self, world, ctx) -> None:
        if not world.orgs:
            return
        d = ctx.date

        def ev(kind, data, actors):
            return Event(kind, d.season, d.week, data=data, actors=actors)

        weekly(world, ctx.rng, ctx.events, ev)
        INT.contract_talks(world, ctx.events, ev)
        RET.consider(world, ctx.events, ev)
        self._promises(world, d)
        self._demands(world, ctx, d)
        self._expire(world, d)
        reputation(world)

    @staticmethod
    def _promises(world, d) -> None:
        """A player promised a regular place who sat out this week's matches remembers it."""
        now = abs_week(d.season, d.week)
        played = defaultdict(lambda: defaultdict(int))
        for f in world.fixtures.values():
            if f["status"] == "played" and f.get("xi") and w_abs(f["date"]) == now:
                for t, xi in f["xi"].items():
                    played[t]["_"] += 1
                    for x in xi:
                        played[t][x] += 1
        for tid, org in sorted(world.orgs.items()):
            for pid, until in sorted(org.get("promises", {}).items()):
                if until >= now and played[tid]["_"] and not played[tid][pid] and pid in world.players:
                    remember(world, world.players[pid], tid, "broken_promise")

    @staticmethod
    def _demands(world, ctx, d) -> None:
        """AI clubs answer terms at once; a manager's stay open until the renewal (engine/market/free_agency.py), or
        for an extension until its deadline, then count as refused. Demands from older saves (not tied to a contract)
        lapse."""
        now = abs_week(d.season, d.week)
        for did in sorted(world.politics.get("demands", {})):
            dm = world.politics["demands"][did]
            if dm["status"] != "open":
                continue
            t = world.teams.get(dm["team"])
            if t is None or not dm.get("contract"):
                dm["status"] = "lapsed"
            elif t.manager == "ai":
                ctx.events += PA.resolve_demand(world, dm, PA.ai_answer(world, dm), ctx.rng, d)
            elif dm.get("extension") and now >= dm["deadline"]:
                ctx.events += PA.resolve_demand(world, dm, "refuse", ctx.rng, d)
        dem = world.politics.get("demands", {})
        for did in [k for k, v in dem.items() if v["status"] != "open" and v["created"][0] < d.season - 1]:
            del dem[did]

    @staticmethod
    def _expire(world, d) -> None:
        now = abs_week(d.season, d.week)
        for org in world.orgs.values():
            m = org.get("promises")
            if m:
                for pid in [k for k, v in m.items() if v < now or pid_gone(world, k)]:
                    del m[pid]


def weekly(world, rng, events: list, ev, act: bool = True) -> None:
    """Drivers, relationships and intentions for every active player. act=False (setting up a world): nobody quits."""
    for tid, org in world.orgs.items():
        if "num_fans" not in org and tid in world.teams:
            org["num_fans_start"] = org["num_fans"] = num_fans_start(world, tid)
    if act:
        record_omissions(world)
    zc: dict = {}
    regs_by_team = squads_by_team(world)
    st = {tid: standing(world, tid, [r.player for r in regs], world.org_config, zc) for tid, regs in regs_by_team.items()
          if tid in world.teams}
    ctx = Ctx(world, st, zc)
    for tid, t in world.teams.items():           # national sides: standing among the nationals in the frame
        if t.kind == "national":
            pool = sorted(ctx.candidates(tid), key=lambda k: (ctx.rank(tid, k), k))[:60]
            st[tid] = standing(world, tid, pool, world.org_config, zc)
    for k in sorted(world.players):
        p = world.players[k]
        if p.retired:
            continue
        teams = ties(world, p, ctx)
        if not teams:
            continue
        p.drivers = {}
        for tid in teams:
            drv = drivers(world, p, tid, ctx)
            p.drivers[tid] = drv
            drift(world, p, tid, drv["target"])
        nat = ctx.nat_of.get(p.nationality)
        if nat is not None and nat not in teams:
            nat = None
        INT.update(world, p, ctx.regs.get(k, []), nat)
        if not act:
            continue
        if nat:
            INT.maybe_quit(world, p, nat, rng, events, ev)
        forget(world, p)
    key_relations(world, st)


def key_relations(world, st: dict) -> None:
    from ..people.relations import relation
    lo = world.org_config["influence"]["drip"]["key_standing"]
    for tid, org in world.orgs.items():
        rows = [(s, relation(world, world.players[pid], tid)) for pid, s in st.get(tid, {}).items()
                if s >= lo and pid in world.players and not world.players[pid].retired]
        w = sum(s for s, _ in rows)
        org["key_relation"] = round(sum(s * r for s, r in rows) / w, 2) if w else 0.0


def reputation(world) -> None:
    tot, n = defaultdict(float), defaultdict(int)
    for p in world.players.values():
        for t, v in p.relations.items():
            tot[t] += v
            n[t] += 1
    for tid, org in world.orgs.items():
        if world.teams.get(tid) is not None and world.teams[tid].kind == "national":
            name = world.teams[tid].name
            vals = [p.board_relation for p in world.players.values() if not p.retired and p.nationality == name]
            org["reputation"] = round(sum(vals) / len(vals), 2) if vals else 0.0
        else:
            org["reputation"] = round(tot[tid] / n[tid], 2) if n[tid] else 0.0


def pid_gone(world, pid: str) -> bool:
    p = world.players.get(pid)
    return p is None or p.retired


def title_winners(world, season: int) -> set:
    """Teams that won a final or topped a first-class table this season."""
    from ..fixtures import standings
    out = set()
    for f in world.fixtures.values():
        if f["date"]["season"] == season and f["stage"] == "Final" and f.get("result"):
            r = f["result"]
            out.add(r.get("winner") or r.get("tiebreak") or f["home"])
    for b, dd in world.lifecycle_config.get("domestic", {}).items():
        if dd.get("matches", {}).get("fc", 0) > 0:
            tab = standings(world, f"dom-{b}-fc-{season}")
            if tab and tab[0]["p"]:
                out.add(tab[0]["team"])
    return out
