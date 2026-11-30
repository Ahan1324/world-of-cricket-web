"""
A national side's squads as politics: how long each player has been in a format's squad, what dropping him costs
the manager, and the captain's place in it.

Tenure is org["squad_since"][fmt][player] (absolute week he came in). Dropping a player from a confirmed squad costs
influence by how long he has been in it (influence.squad_drop_cost). A captain cannot be dropped: the captaincy has to
change first (engine/people/actions.set_captain, on the Board screen).
"""
from __future__ import annotations

from ..dates import abs_week
from ..selection import pick_squad, pool, squad_size
from . import influence as INF

FMT = {"t20": "T20", "odi": "ODI", "test": "Test"}


def _now(world) -> int:
    return abs_week(world.date.season, world.date.week)


def _since(world, team: str, fmt: str) -> dict:
    return world.orgs[team].setdefault("squad_since", {}).setdefault(fmt, {})


def note(world, team: str, fmt: str, ids: list[str]) -> None:
    """Records the squad: newcomers start counting now, those who stay keep their date, those gone lose it."""
    if team not in world.orgs:
        return
    s, now = _since(world, team, fmt), _now(world)
    keep = {x: s.get(x, now) for x in ids}
    s.clear()
    s.update(keep)


def seed_tenure(world, tenure: dict) -> None:
    """Weeks in each national squad when the game starts ({team: {format: {player: weeks}}}, the real records)."""
    now = _now(world)
    for team, by in tenure.items():
        if team in world.orgs:
            for fmt, rows in by.items():
                s = _since(world, team, fmt)
                s.update({pid: now - int(w) for pid, w in rows.items() if pid in world.players})


def current(world, team: str, fmt: str) -> list[str]:
    """The squad as it stands (before the first one is confirmed: the selectors' pick)."""
    return list(world.squads.get(team, {}).get(fmt) or pick_squad(pool(world, team), fmt, world=world, team=team))


def weeks_in(world, team: str, fmt: str, pid: str) -> int:
    since = world.orgs.get(team, {}).get("squad_since", {}).get(fmt, {}).get(pid)
    return max(0, _now(world) - since) if since is not None else 0


def prices(world, team: str, fmt: str) -> dict:
    """{player: {weeks, cost}} for everyone in the squad as it stands."""
    out = {}
    for pid in current(world, team, fmt):
        w = weeks_in(world, team, fmt, pid)
        out[pid] = dict(weeks=w, cost=INF.squad_drop_cost(world, team, w))
    return out


def drops(world, team: str, fmt: str, ids: list[str]) -> list[dict]:
    """Who the new squad leaves out of the current one (retired players do not count), and what each costs."""
    keep, eligible = set(ids), {p.id for p in pool(world, team)}
    out = []
    for pid, x in prices(world, team, fmt).items():
        if pid not in keep and pid in eligible:
            out.append(dict(player=pid, name=world.players[pid].name, weeks=x["weeks"], cost=x["cost"]))
    return out


def captain_of(world, team: str, fmt: str) -> str | None:
    """The captain in this format, if he can still play."""
    pid = world.orgs.get(team, {}).get("captain", {}).get(fmt)
    p = world.players.get(pid) if pid else None
    return pid if p is not None and not p.retired else None


def captain_options(world, team: str, fmt: str) -> list[str]:
    """Who can be made captain: the format's squad and its open shortlist (national), else the registered players."""
    t = world.teams[team]
    if t.kind != "national":
        return [r.player for r in world.registrations if r.team == team and r.player in world.players]
    ids = set(world.squads.get(team, {}).get(fmt) or [])
    for key, draft in world.meta.get("squad_drafts", {}).items():
        if key.startswith(team + "|") and key.endswith("|" + fmt):
            ids |= set(draft)
    ids = ids or set(current(world, team, fmt))
    cap = captain_of(world, team, fmt)
    if cap:
        ids.add(cap)
    return sorted(x for x in ids if x in world.players and not world.players[x].retired)


def confirm(world, team: str, fmt: str, ids: list[str]) -> tuple[str | None, list[dict]]:
    """A manager's squad: checks its size, keeps the captain in it and charges for the players dropped. -> (why it
    was refused or None, the players dropped)."""
    n = squad_size(fmt)
    if not 11 <= len(ids) <= n:
        return f"a {FMT[fmt]} squad needs 11-{n} players ({len(ids)} picked)", []
    cap = captain_of(world, team, fmt)
    if cap and cap not in ids:
        return f"{world.players[cap].name} is your {FMT[fmt]} captain: change the captaincy on the Board before dropping him", []
    rows = drops(world, team, fmt, ids)
    total = round(sum(r["cost"] for r in rows), 1)
    if not INF.can_afford(world, team, total):
        return f"dropping those players costs {total:.1f} influence and you have {INF.balance(world, team):.1f}", []
    for r in rows:
        if r["cost"]:
            INF.spend(world, team, r["cost"], f"dropped {r['name']} from the {FMT[fmt]} squad")
    world.squads.setdefault(team, {})[fmt] = list(ids)
    note(world, team, fmt, ids)
    return None, rows
