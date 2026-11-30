"""Shared lookups for the organisation layer: a team's board, league, country, formats, normal revenue, and a
player's standing in a side."""
from __future__ import annotations

from collections import defaultdict

FORMATS = ("t20", "odi", "test")


def domestic_board(world, tid: str) -> str | None:
    best = None
    for b in world.lifecycle_config.get("domestic", {}):
        if tid.startswith(f"dom-{b}-") and (best is None or len(b) > len(best)):
            best = b
    return best


def league_of(world, tid: str) -> str | None:
    t = world.teams[tid]
    if t.kind != "franchise":
        return None
    return next((c for c in t.competitions if c in world.ftp_config.get("leagues", {})), None)


def team_board(world, tid: str) -> str | None:
    """The national board a team belongs to (franchise: its league's home board, None for leagues without one)."""
    t = world.teams[tid]
    if t.kind == "national":
        return tid
    if t.kind == "franchise":
        lg = league_of(world, tid)
        return world.ftp_config["leagues"].get(lg, {}).get("home_board") if lg else None
    return domestic_board(world, tid)


def home_country(world, tid: str) -> str | None:
    """Nationality that counts as local for a team (league country for franchises)."""
    t = world.teams[tid]
    if t.kind == "national":
        return t.name
    if t.kind == "franchise":
        from ..fixtures import league_country
        lg = league_of(world, tid)
        return league_country(world, lg) if lg else None
    b = domestic_board(world, tid)
    return world.teams[b].name if b in world.teams else None


def team_formats(world, tid: str) -> tuple[str, ...]:
    """Skill formats a team plays."""
    t = world.teams[tid]
    if t.kind == "national":
        return FORMATS
    if t.kind == "franchise":
        return ("t20",)
    b = domestic_board(world, tid)
    m = world.lifecycle_config.get("domestic", {}).get(b, {}).get("matches", {})
    out = tuple(f for k, f in (("t20", "t20"), ("la", "odi"), ("fc", "test")) if m.get(k, 0) > 0)
    return out or FORMATS


def _z(p, fmt: str, attr: str):
    """His z as the selectors judge him (selection.judged)."""
    from ..selection import judged
    j = judged(p, fmt, attr)
    return j[1] if j else None


def bat_z(p, fmt: str) -> float:
    z = _z(p, fmt, "ability")
    return -3.0 if z is None else z


def bowl_z(p, fmt: str) -> float:
    if p.bowl_type not in ("pace", "spin"):
        return -3.0
    v = [z for z in (_z(p, fmt, "attack"), _z(p, fmt, "control")) if z is not None]
    return sum(v) / len(v) if v else -3.0


def player_z(p, fmts, allrounder: float = 0.3) -> float:
    """His best format z (batting or bowling; an all-rounder gets credit for the weaker suit above -0.5)."""
    best = -3.0
    for f in fmts:
        b, w = bat_z(p, f), bowl_z(p, f)
        best = max(best, max(b, w) + allrounder * max(0.0, min(b, w) + 0.5))
    return best


def cached_z(world, pid: str, fmts, cache: dict | None) -> float:
    if cache is None:
        return player_z(world.players[pid], fmts)
    k = (pid, tuple(fmts))
    if k not in cache:
        cache[k] = player_z(world.players[pid], fmts)
    return cache[k]


def stars_in(world, tid: str) -> int:
    """Players in the side whose best format z is a star's."""
    z = world.org_config["people"]["status_rank"]["z_star"]
    fmts = team_formats(world, tid)
    return sum(1 for r in world.registrations if r.team == tid and r.player in world.players
               and player_z(world.players[r.player], fmts) >= z)


def squads_by_team(world) -> dict[str, list]:
    """team -> its registrations (one pass over the registrations)."""
    out = defaultdict(list)
    for r in world.registrations:
        out[r.team].append(r)
    return out


def standing(world, tid: str, ids: list[str], cfg: dict, zcache: dict | None = None) -> dict[str, float]:
    """Each player's standing in a side, 0-1: 1 for its top players by format z, falling with rank; at least 0.8
    above z_star. zcache: {(player, formats): z} shared across calls in one pass."""
    S = cfg["people"]["status_rank"]
    fmts = team_formats(world, tid)
    z = {pid: cached_z(world, pid, fmts, zcache) for pid in ids if pid in world.players}
    order = sorted(z, key=lambda k: (-z[k], k))
    n = max(1, len(order))
    out = {}
    for i, pid in enumerate(order):
        s = 1.0 if i < S["top"] else max(0.0, 1.0 - (i - S["top"] + 1) / max(1, n - S["top"] + 1))
        if z[pid] >= S["z_star"]:
            s = max(s, 0.8)
        out[pid] = round(s, 3)
    return out


# ── money baselines ──────────────────────────────────────────────────────────
def board_normal(world, b: str) -> float:
    E = world.org_config["economy"]
    d = E["boards"].get(b, {})
    gate = 20 * d.get("capacity", 10000) * 0.55 * d.get("ticket", 5)
    return d.get("broadcast", 0) + d.get("sponsorship", 0) + E["icc_pool"] * E["icc_share"].get(b, 0.0) + gate


def club_grant(world, b: str) -> float:
    """A club's yearly grant from its board: the board's domestic grants budget (its default share of normal
    revenue before it has an organisation) shared between its clubs."""
    E = world.org_config["economy"]
    clubs = len(world.lifecycle_config.get("domestic", {}).get(b, {}).get("clubs", [])) or 1
    org = world.orgs.get(b)
    if org and "domestic_grants" in org.get("budget", {}):
        return org["budget"]["domestic_grants"] / clubs
    return board_normal(world, b) * E["boards"].get(b, {}).get("domestic_grants", 0.1) / clubs


def board_scale(world, b: str) -> float:
    """A board's size against a small Test nation's (economy.json domestic.default scale_ref), between scale_min and 1:
    what a small board's travel and young domestic game cost, growing with it."""
    D = world.org_config["economy"]["domestic"]["default"]
    org = world.orgs.get(b)
    size = org["normal"] if org else board_normal(world, b)
    return min(1.0, max(D["scale_min"], size / D["scale_ref"]))


def club_scale(world, b: str) -> float:
    """1 for a board whose club cricket has its own figures; otherwise board_scale, so a young domestic game's money
    (club income, wages, match fees, prizes, setting it up) fits its board and grows with it."""
    return 1.0 if b in world.org_config["economy"]["domestic"] else board_scale(world, b)


def club_economy(world, b: str) -> dict:
    """A board's club figures (economy.json domestic), the default scaled by club_scale."""
    E = world.org_config["economy"]["domestic"]
    if b in E:
        return E[b]
    return dict(E["default"], base=E["default"]["base"] * club_scale(world, b))


def domestic_wage_band(world, b: str) -> list[float]:
    """[floor, top] of a domestic contract under this board (market.json domestic_wages, else the default scaled)."""
    M = world.org_config["market"]["domestic_wages"]
    if b in M:
        return M[b]
    k = club_scale(world, b)
    return [round(x * k, -2) for x in M.get("default", [10000, 50000])]


def normal_revenue(world, tid: str) -> float:
    """A team's revenue in a normal year at the game's start (or a new team's), from the economy settings; from
    then on economy.season_end keeps it at what the team has been earning."""
    E = world.org_config["economy"]
    t = world.teams[tid]
    if t.kind == "national":
        return board_normal(world, tid)
    if t.kind == "franchise":
        lg = league_of(world, tid)
        d = E["leagues"].get(lg, {})
        home = world.ftp_config["leagues"].get(lg, {}).get("matches_per_team", 10) / 2
        return d.get("central", 0) + d.get("sponsorship", 0) + home * d.get("capacity", 5000) * 0.6 * d.get("ticket", 5)
    b = domestic_board(world, tid)
    d = club_economy(world, b)
    m = world.lifecycle_config.get("domestic", {}).get(b, {}).get("matches", {})
    home_days = m.get("fc", 0) / 2 * 4 + m.get("la", 0) / 2 + m.get("t20", 0) / 2
    return d["base"] + club_grant(world, b) + home_days * d["capacity"] * 0.5 * d["ticket"]
