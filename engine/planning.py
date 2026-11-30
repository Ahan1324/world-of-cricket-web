"""
Plan a whole cycle in one pass (for the calendar viewer, reports and tests): FTP, every league
edition in it, its market (worlds with the organisation layer) and every NOC decision, in date order. The weekly systems make the same calls at
the right times, so this matches what a running world produces for that cycle.
"""
from __future__ import annotations

import random

from . import ftp as FTP
from . import leagues as LG
from . import noc as NOC
from .dates import w_abs


def plan_cycle(world, cycle_start: int, seed: int = 1) -> dict:
    world.ftp.setdefault("origin", cycle_start)
    ftp = FTP.generate_cycle(world, cycle_start, random.Random(seed))
    eds = []
    for lg, rows in ftp["league_windows"].items():
        for r in rows:
            if cycle_start <= r["season"] <= ftp["cycle_end"] and lg in world.competitions:
                ed = LG.make_edition(world, lg, r)
                world.leagues[ed["id"]] = ed
                eds.append(ed)
    eds.sort(key=lambda e: (w_abs(e["start"]), e["id"]))
    for ed in eds:
        if world.orgs and ed["league"] in world.org_config["market"]["leagues"]:    # the market before the NOCs
            from .market import league_market as LMK
            sink: list = []
            ev = lambda kind, data, actors: (kind, data, actors)  # noqa: E731
            st = world.market.setdefault("editions", {}).setdefault(ed["id"], {})
            st["released"] = LMK.close_contracts(world, ed["league"], ed["season"], ed["id"], sink, ev)
            LMK.run_market(world, ed["league"], ed["season"], ed["id"], sink, ev, random.Random(f"{seed}|{ed['id']}"))
        NOC.resolve_edition(world, ed, NOC.edition_rng(world, ed["id"]))
    return dict(ftp=ftp, editions=eds)
