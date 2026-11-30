"""
A national board's domestic structure: the rules it can change (through proposals, scope domestic:<board>)
and how the domestic level responds over time.

Rules: matches per club per competition (0 switches it off; switching one on creates it), the one-day
finals format, squad size (professional contracts per club, which the intake keeps clubs at), NOC policy per
league, max foreign leagues, whether internationals may clash with the home league, a selection pathway
(domestic matches last season before a national debut), overseas places per club, each competition's dates
(start.<k> / end.<k>: its calendar weeks) and the number of clubs (made in calendar week 1, engine/org/development.py).

Level: each season the domestic level moves towards its starting value x (1 + facilities_weight x (mean club
facilities - 50) / 50 + stars_weight x (share of their possible domestic matches the national players
played - stars_baseline)), by at most max_step. Investing in clubs and keeping stars at home strengthens the
pipeline; releasing them to franchise leagues weakens it.
"""
from __future__ import annotations

from ..model import Competition

COMP_RULES = {"fc": "first_class", "la": "odi", "t20": "t20"}
COMP_NAMES = {"fc": "first-class", "la": "List A", "t20": "T20"}


def apply_rule(world, b: str, rule: str, value) -> None:
    d = world.lifecycle_config["domestic"][b]
    if rule.startswith("matches."):
        k = rule[8:]
        d["matches"][k] = int(value)
        if value > 0:
            ensure_competition(world, b, k)
            world.meta.get("domestic_disabled", {}).get(b, {}).pop(k, None)
    elif rule.startswith("finals."):
        d.setdefault("finals", {})[rule[7:]] = value
    elif rule == "squad_size":
        d["squad_size"] = int(value)
        from ..market.free_agency import clubs_of
        tgt = world.meta.setdefault("club_target", {})
        for c in clubs_of(world, b):
            tgt[c] = int(value)
    elif rule.startswith("noc."):
        world.ftp_config["boards"][b].setdefault("noc", {})[rule[4:]] = value
    elif rule == "max_foreign_leagues":
        world.ftp_config["boards"][b].setdefault("noc", {})["max_foreign_leagues"] = int(value)
    elif rule == "plays_during_home_league":
        world.ftp_config["boards"][b]["plays_during_home_league"] = bool(value)
    elif rule == "pathway_min_domestic":
        d["pathway_min_domestic"] = int(value)
    elif rule == "overseas_slots":
        world.org_config["market"]["domestic"]["overseas_slots"][b] = int(value)
    elif rule.startswith(("start.", "end.")):
        k = rule.split(".", 1)[1]
        w = window(world, b, k)
        w[0 if rule.startswith("start.") else 1] = int(value)
        d.setdefault("windows", {})[k] = w
    elif rule == "clubs":
        d["clubs_target"] = int(value)                  # made in calendar week 1 (development.apply_pending)


def window(world, b: str, k: str) -> list[int]:
    """A competition's [first, last] calendar weeks."""
    from ..fixtures import default_window
    return list(world.lifecycle_config["domestic"][b].get("windows", {}).get(k) or default_window(world, b, k))


def window_short(world, b: str, k: str, w: list[int], clubs: int | None = None) -> int:
    """How many weeks short a window is of what the competition's rounds need (0: it fits)."""
    from ..fixtures import domestic_rounds, weeks_needed
    d = world.lifecycle_config["domestic"][b]
    per_team = d["matches"].get(k, 0)
    n = clubs or len(d["clubs"])
    if per_team <= 0 or n < 2:
        return 0
    rounds = domestic_rounds([str(i) for i in range(n)], min(per_team, 2 * (n - 1)))
    finals = d.get("finals", {}).get(k, "semis") if k != "fc" else "none"
    need = weeks_needed(k, len(rounds), finals != "none" and n >= (4 if finals == "semis" else 2))
    return max(0, need - ((w[1] - w[0]) % 52 + 1))


def clash_weeks(world, b: str, k: str, w: list[int] | None = None, season: int | None = None) -> int:
    """Weeks of a competition's next calendar-year edition (window w, else its own) when the national side is busy
    (every published FTP cycle): its national players miss those rounds."""
    from ..dates import abs_week
    from ..fixtures import window_weeks
    from ..noc import national_days
    busy = {d // 7 for d in national_days(world, b)}
    season = world.date.season + 1 if season is None else season
    return sum(1 for s, wk in window_weeks(w or window(world, b, k), season) if abs_week(s, wk) in busy)


def in_home_season(world, b: str, w: list[int]) -> bool:
    """Every week of the window inside the board's home season."""
    from ..ftp.config import week_set
    from ..fixtures import window_weeks
    home = week_set(world.ftp_config["boards"].get(b, {}).get("home_seasons") or [[14, 38]])
    return all(home[wk - 1] for _, wk in window_weeks(w, 0))


def ensure_competition(world, b: str, k: str) -> None:
    from ..market.free_agency import clubs_of
    cid = f"dom-{b}-{k}"
    if cid in world.competitions:
        return
    clubs = clubs_of(world, b)
    world.competitions[cid] = Competition(cid, f"{world.teams[b].name} {COMP_NAMES[k]}", COMP_RULES[k], list(clubs))
    for t in clubs:
        if cid not in world.teams[t].competitions:
            world.teams[t].competitions.append(cid)


def level_drift(world, season: int) -> list[tuple[str, float, float]]:
    """Moves each board's domestic level. -> [(board, old, new)]"""
    from ..market.free_agency import clubs_of
    R = world.org_config["domestic_rules"]["level"]
    out = []
    for b, d in sorted(world.lifecycle_config.get("domestic", {}).items()):
        org = world.orgs.get(b)
        if org is None:
            continue
        if org.get("domestic_level") is None:
            org["domestic_level"] = d["level"]
        start = org["domestic_level"]
        clubs = [c for c in clubs_of(world, b) if c in world.orgs]
        fac = sum(world.orgs[c]["facilities"] for c in clubs) / len(clubs) if clubs else 50.0
        per_club = sum(d.get("matches", {}).values())
        nat = {x for ids in world.squads.get(b, {}).values() for x in ids}
        played = sum(r["m"] for x in nat for k, r in world.stats.get(x, {}).items()
                     if k.startswith(f"{season}|dom-{b}-"))
        share = played / (len(nat) * per_club) if nat and per_club else R["stars_baseline"]
        target = start * (1 + R["facilities_weight"] * (fac - 50) / 50 + R["stars_weight"] * (share - R["stars_baseline"]))
        step = max(-R["max_step"], min(R["max_step"], R["drift"] * (target - d["level"])))
        old = d["level"]
        d["level"] = round(old + step, 4)
        out.append((b, old, d["level"]))
    return out


def pathway_ok(world, b: str, p, season: int) -> bool:
    """The board's pathway rule: an uncapped player needs this many domestic matches last season."""
    n = world.lifecycle_config.get("domestic", {}).get(b, {}).get("pathway_min_domestic", 0)
    if not n:
        return True
    if any(r.player == p.id and r.kind == "national" for r in world.registrations):
        return True
    played = sum(r["m"] for k, r in world.stats.get(p.id, {}).items() if k.startswith(f"{season - 1}|dom-{b}-"))
    return played >= n
