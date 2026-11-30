"""
Wicketkeepers.

Real players: from the ball-by-ball data (pipeline/export_keepers.py), then the manual corrections in
data/manual/keepers.csv (store.py reads both files and passes them in).
Generated players have no data, so every team is topped up to MIN_PER_TEAM keepers from its generated
batters (best batting first, deterministic). Runs at world creation, on load, and after each intake.
"""
from __future__ import annotations

MIN_PER_TEAM = 2


def apply_real(world, real: dict, manual: dict) -> None:
    """real: {player_id: {...}} keepers from the data; manual: {player_id: bool} overrides."""
    for k, p in world.players.items():
        if not p.generated:
            p.keeper = k in real
        if k in manual:
            p.keeper = manual[k]
    world.meta["keepers_manual"] = sorted(k for k, v in manual.items() if v is False)


def ensure_per_team(world) -> list[str]:
    """Flags generated batters as keepers where a team has fewer than MIN_PER_TEAM. -> new keepers."""
    from .selection import bat_rating
    no = set(world.meta.get("keepers_manual", []))
    by_team: dict = {}
    for r in world.registrations:
        by_team.setdefault(r.team, []).append(r.player)
    out = []
    for t in sorted(by_team):
        ps = [world.players[x] for x in by_team[t] if x in world.players and not world.players[x].retired]
        need = MIN_PER_TEAM - sum(p.keeper for p in ps)
        if need <= 0:
            continue
        f = "test" if world.teams[t].kind != "franchise" else "t20"
        cands = sorted((p for p in ps if p.generated and not p.keeper and not p.bowl_type and p.id not in no),
                       key=lambda p: (-bat_rating(p, f), p.id))
        for p in cands[:need]:
            p.keeper = True
            out.append(p.id)
    return out
