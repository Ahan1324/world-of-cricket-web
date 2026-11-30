"""Team strength and star players per board, from what the selectors expect of the players (used for scoring and
event qualification)."""
from __future__ import annotations

from ..selection import judged

FORMATS = ("test", "odi", "t20")


def player_value(p, fmt: str) -> float | None:
    """Best of batting (ability) and bowling (mean of attack and control) rating in a format."""
    if not p.skills.get(fmt):
        return None
    bat = (judged(p, fmt, "ability") or (None,))[0]
    bowl = [j[0] for a in ("attack", "control") if (j := judged(p, fmt, a))]
    vals = [v for v in (bat, sum(bowl) / len(bowl) if bowl else None) if v is not None]
    return max(vals) if vals else None


def eligible(world, board: str) -> list:
    """Players eligible for the national side: nationality matches the board's team name."""
    name = world.teams[board].name
    return [p for p in world.players.values() if p.nationality == name and not p.retired]


def board_strength(world, board: str, fmt: str) -> float:
    """Mean rating of the best XI in the format (0-100)."""
    vals = sorted((v for p in eligible(world, board) if (v := player_value(p, fmt)) is not None), reverse=True)[:11]
    return sum(vals) / 11 if vals else 0.0


def top_players(world, board: str, n: int) -> list[str]:
    def overall(p):
        vals = [v for f in FORMATS if (v := player_value(p, f)) is not None]
        return sum(vals) / len(vals) if vals else 0.0
    ranked = sorted(eligible(world, board), key=lambda p: (-overall(p), p.id))
    return [p.id for p in ranked[:n]]
