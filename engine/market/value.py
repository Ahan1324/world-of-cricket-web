"""What a player is worth (USD a season): the league's or board's value curve on his public rating z, by age."""
from __future__ import annotations

from ..org.common import domestic_wage_band, home_country, player_z, team_formats


def curve(z: float, floor: float, top: float, V: dict) -> float:
    s = min(1.0, max(0.0, (z - V["z_floor"]) / (V["z_top"] - V["z_floor"])))
    return floor * (top / floor) ** (s ** V["curve"])


def age_factor(p, season: int, V: dict) -> float:
    age = p.age_in(season) or 27
    for upto, f in V["age"]:
        if age <= upto:
            return f
    return V["age"][-1][1]


def league_value(world, p, lg: str, z: float | None = None) -> float:
    """z: his T20 player_z (with the market's all-rounder credit), if already known."""
    M = world.org_config["market"]
    V, L = M["value"], M["leagues"][lg]
    from ..fixtures import league_country
    z = player_z(p, ("t20",), V["allrounder"]) if z is None else z
    v = curve(z, L["floor"], L["top"], dict(V, z_top=V.get("league_z_top", V["z_top"]))) * age_factor(p, world.date.season, V)
    if p.nationality == league_country(world, lg):
        v *= V["local_premium"]
    return round(v, -2)


def domestic_value(world, p, board: str, fmts=None) -> float:
    M = world.org_config["market"]
    V = M["value"]
    floor, top = domestic_wage_band(world, board)
    fmts = fmts or ("t20", "odi", "test")
    return round(curve(player_z(p, fmts, V["allrounder"]), floor, top, V) * age_factor(p, world.date.season, V), -2)


def team_value(world, p, tid: str) -> float:
    """His worth to this team (its competition's scale)."""
    from ..org.common import domestic_board, league_of
    t = world.teams[tid]
    if t.kind == "franchise":
        return league_value(world, p, league_of(world, tid))
    if t.kind == "domestic":
        return domestic_value(world, p, domestic_board(world, tid), team_formats(world, tid))
    return domestic_value(world, p, tid)


def is_local(world, p, tid: str) -> bool:
    return p.nationality == home_country(world, tid)
