"""
Real starting squads for franchise leagues (starting_rosters/*_squads.csv, read by engine/store.py). In a new world
they replace the seed's squads in their league: every player at his real price, until the end of the mega cycle
(else contract_years). Players the seed does not have are left out; the seed's other players in that league become
free for its next market.

Prices come as USD millions to two decimals. In a rupee league each is put back on the rupee grid it was paid on:
the bid ladder's steps (5 lakh to 1 crore, 10 lakh to 2 crore, 20 lakh above) within the rounding, a base slab
for a player bought at his base, at least the league's floor, the nearest to the USD figure.
"""
from __future__ import annotations

from ..model import Registration
from .contracts import make_terms
from .league_market import barred, cycle_end, is_mega, local_rate, overseas, rules


def rupee_grid(R: dict, lo: float, hi: float) -> list[float]:
    """Every price in [lo, hi) a rupee auction can produce: multiples of each band's step, and the base slabs."""
    out, prev = set(), 0.0
    for upto, s in R["increments"]:
        top = hi if upto is None else min(hi, upto)
        x = max(lo, prev)
        x = (x // s) * s if x % s == 0 else (x // s + 1) * s
        while x < top:
            out.add(x)
            x += s
        if upto is None or upto >= hi:
            break
        prev = upto
    out.update(b for b in R.get("base_prices", []) if lo <= b < hi)
    return sorted(out)


def real_price(world, lg: str, usd_mn: float, at_base: bool = False) -> float:
    """The USD price behind a two-decimal USD-million figure (exact rupees in a rupee league)."""
    R = rules(world, lg)
    k = local_rate(world, lg)
    if k is None or usd_mn <= 0:
        return max(R["floor"], round(usd_mn * 1e6, -2))
    exact = usd_mn * 1e6 * k
    lo, hi = max((usd_mn - 0.005) * 1e6 * k, R["floor"] * k - 1), (usd_mn + 0.005) * 1e6 * k
    cands = rupee_grid(R, lo, hi)
    slabs = [b for b in cands if b in R.get("base_prices", [])]
    pick = cands and min(slabs if at_base and slabs else cands, key=lambda x: (abs(x - exact), -x))
    return (pick or round(exact, -5)) / k


def apply_rosters(world, rosters: list[dict]) -> list[str]:
    """rosters: [{"league", "season", "rows": [{"team", "player", "price", "base", "new"}]}] (USD millions; base None
    for a retained player). Applied when the squads are the current ones: their season is the start season or the
    one before. -> what could not be applied."""
    problems = []
    start = world.date.season
    for ro in rosters:
        lg = ro["league"]
        if lg not in world.competitions or lg not in world.org_config["market"]["leagues"]:
            problems.append(f"{lg}: not a franchise league in this world")
            continue
        if not start - 1 <= ro["season"] <= start:
            problems.append(f"{lg} {ro['season']}: squads are not this season's")
            continue
        R = rules(world, lg)
        teams = set(world.competitions[lg].teams)
        rows, seen = [], set()
        for x in ro["rows"]:
            if x["team"] not in teams:
                problems.append(f"{lg}: no team {x['team']}")
            elif x["player"] in world.players and barred(world, world.players[x["player"]], lg):
                problems.append(f"{lg}: {x['player']} is from a barred country")
            elif x["player"] in world.players and x["player"] not in seen:
                seen.add(x["player"])
                rows.append(x)
        if not rows:
            continue
        end = cycle_end(world, lg, start)
        until = end if end is not None else start + R["contract_years"] - 1
        mini = not is_mega(world, lg, ro["season"])
        exact = local_rate(world, lg) is not None
        world.registrations = [r for r in world.registrations if r.competition != lg]
        for x in rows:
            p = world.players[x["player"]]
            price = real_price(world, lg, x["price"], at_base=x["new"] and x["base"] == x["price"])
            wage = price
            if R.get("overseas_fee_cap") and x["new"] and mini and overseas(world, p, lg):
                wage = min(price, (R.get("retention_costs") or [price])[0])
            reg = Registration(p.id, x["team"], lg, "franchise", ro["season"], until)
            reg.terms = make_terms(wage, start, exact=exact)
            if wage < price:
                reg.terms["charge"] = price
            world.register(reg)
    return problems
