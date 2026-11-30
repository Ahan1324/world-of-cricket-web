"""
Bowler tiers per skill format: front (a front-line bowler: bowls his quota / a full share of the overs), secondary
(bowls regularly, but a smaller share; not expected to bowl his quota), part (bowls now and then, when conditions
or match-ups suit, or to rest the others), none.

From how much he actually bowls, as a share of his side's balls in each match: real records at the start
(data/seed/bowler_tiers.json), then the game's own match log once he has enough matches in a format (refreshed at
season end). His role then moves the record up: a player who plays as a bowler (bowls better than he bats) and is
rated good enough is front-line even if his record says he bowled less (a deep attack, an impact sub); players with
no record get a tier from their rating and role. Settings: data/rules/selection.json
(world.lifecycle_config["selection_rules"]).

Hand-set tiers (data/manual/bowler_tiers.csv: player_id, name, format, tier, note; format `all` or e.g. `t20 odi`)
always win: they are read into world.meta["manual_tiers"] whenever a world is made or loaded (store.apply_manual_tiers),
so a row removed goes back to the record, and tier() returns them before anything else. A player the game knows no
bowling type for stays a non-bowler (the match engine cannot bowl him).
"""
from __future__ import annotations

from statistics import median

TIERS = ("front", "secondary", "part", "none")
RANK = {t: i for i, t in enumerate(TIERS)}
FAMILY = {"t20": "t20", "t20i": "t20", "odi": "odi", "lista": "odi", "test": "test", "fc": "test"}


def share(fmt: str, balls: int, team_balls: int | None, T: dict) -> float:
    """His share of his side's balls in a match (a typical match's balls when the side's are not known)."""
    return balls / max(1, team_balls or T["team_balls"][fmt])


def classify(fmt: str, matches: list[tuple[int, int | None]], T: dict) -> tuple[str, int, float, float] | None:
    """(tier, matches, median share, share of matches he bowled in) from (his balls, his side's balls) in each
    match he played (most recent last), or None if too few."""
    xs = matches[-T["recent_matches"]:]
    if len(xs) < T["min_matches"]:
        return None
    sh = [share(fmt, b, tb, T) for b, tb in xs]
    med = median(sh)
    bowled = [s for s in sh if s > 0]
    often = len(bowled) / len(xs)
    if med >= T["front"][fmt]:
        tier = "front"
    elif often >= T["regular"] and median(bowled) >= T["secondary"][fmt]:
        tier = "secondary"
    elif often >= T["part_share"]:
        tier = "part"
    else:
        tier = "none"
    return tier, len(xs), round(med, 3), round(often, 2)


def plays_as_bowler(p, fmt: str) -> bool:
    from .selection import bat_rating, bowl_rating, is_bowler
    return is_bowler(p) and bowl_rating(p, fmt) >= bat_rating(p, fmt)


def from_rating(p, fmt: str, T: dict) -> str:
    """No record: a bowler by his rating; a batter who bowls is at most secondary."""
    from .selection import bowl_rating, is_bowler
    if not is_bowler(p):
        return "none"
    r = bowl_rating(p, fmt)
    F = T["rating_fallback"]
    if plays_as_bowler(p, fmt):
        return "front" if r >= F["front"] else "secondary" if r >= F["secondary"] else "part" if r >= F["part"] else "none"
    return "secondary" if r >= F["front"] else "part" if r >= F["part"] else "none"


def tier(world, p, fmt: str) -> str:
    """His tier in a skill format: the record if there is one (moved up a tier for a player who plays as a bowler
    and is rated for it), else from his rating and role."""
    hand = (world.meta.get("manual_tiers") or {}).get(p.id, {}).get(fmt)
    if hand:
        from .selection import is_bowler
        return hand if is_bowler(p) else "none"
    rules = world.lifecycle_config.get("selection_rules") if world.lifecycle_config else None
    t = (p.bowl_tier or {}).get(fmt)
    if not rules:
        if t:
            return t
        from .selection import bowl_rating, is_bowler
        return "front" if is_bowler(p) and bowl_rating(p, fmt) >= 55 else "part" if is_bowler(p) else "none"
    T = rules["tiers"]
    from .selection import is_bowler
    if not is_bowler(p):                                  # the match engine treats him as a non-bowler
        return "none"
    if not t:
        return from_rating(p, fmt, T)
    if t in ("secondary", "part") and plays_as_bowler(p, fmt):
        from .selection import bowl_rating
        F = T["rating_fallback"]
        if bowl_rating(p, fmt) >= F["front" if t == "secondary" else "secondary"]:
            return TIERS[RANK[t] - 1]
    return t


def apply_real(world, real: dict) -> None:
    """Tiers from the real records ({player: {fmt: tier}}) for players who have them."""
    for pid, by in real.items():
        p = world.players.get(pid)
        if p is not None:
            p.bowl_tier = {f: v["tier"] for f, v in by.items()}


def update_from_log(world, season: int | None = None) -> int:
    """At season end: tiers from the game's own matches (this season and before, most recent kept) for players
    with enough of them in a format. -> players updated."""
    T = world.lifecycle_config["selection_rules"]["tiers"]
    rows: dict = {}
    for fid in sorted(world.match_log, key=lambda k: (world.match_log[k]["d"], k)):
        m = world.match_log[fid]
        rules = world.rules.get(m["r"], {})
        fmt = rules.get("skill_format")
        if fmt not in ("t20", "odi", "test"):
            continue
        bowled: dict = {}
        for inn in m["i"]:
            for row in inn[2]:
                bowled[row[0]] = bowled.get(row[0], 0) + row[1]
        for xi in m["x"].values():
            side = sum(bowled.get(pid, 0) for pid in xi)
            for pid in xi:
                rows.setdefault((pid, fmt), []).append((bowled.get(pid, 0), side or None))
    n = 0
    for (pid, fmt), xs in rows.items():
        p = world.players.get(pid)
        if p is None or p.retired:
            continue
        c = classify(fmt, xs, T)
        if c is not None:
            p.bowl_tier = dict(p.bowl_tier or {}, **{fmt: c[0]})
            n += 1
    return n
