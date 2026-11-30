"""
Format popularity (0-100): global per format, and each board's own appetite.

At the end of each week every value reverts slightly towards its long-run level plus a small random shock.
Other systems move it with shock() (e.g. a T20 World Cup final, a viral league, a great Test
series); the FTP generator reads the values when it builds the next cycle.
"""
from __future__ import annotations

FORMATS = ("test", "odi", "t20")


def initial_popularity(ftp_config: dict) -> dict:
    P = ftp_config["settings"]["popularity"]
    return {"global": dict(P["initial"]),
            "boards": {b: dict(d["format_pref"]) for b, d in ftp_config["boards"].items()}}


def shock(world, fmt: str, delta: float, board: str | None = None) -> None:
    target = world.popularity["boards"][board] if board else world.popularity["global"]
    target[fmt] = min(100.0, max(0.0, target[fmt] + delta))


class PopularitySystem:
    name = "popularity"

    def on_week_end(self, world, ctx) -> None:
        P = world.ftp_config["settings"]["popularity"]
        r, sd, rng = P["weekly_reversion"], P["weekly_sd"], ctx.rng
        g = world.popularity["global"]
        for f in FORMATS:
            g[f] = round(min(100.0, max(0.0, g[f] + r * (P["long_run"][f] - g[f]) + rng.gauss(0, sd))), 3)
        for b, pref in sorted(world.popularity["boards"].items()):
            home = world.ftp_config["boards"][b]["format_pref"]
            for f in FORMATS:
                pref[f] = round(min(100.0, max(0.0, pref[f] + r * (home[f] - pref[f]) + rng.gauss(0, sd / 2))), 3)
