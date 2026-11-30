"""
Automatic training: the coaches' focus for every player whose manager has not set one by hand.

A player is on auto unless he is in world.meta["training_manual"] (a manager's own choice, kept only while he is
in one of that manager's sides). Auto works on his weakness: in his main format (of the formats his teams play, the
one he is rated best in), for his main role there (batting unless he is a bowler rated higher with the ball), the
format's style skill he is rated lowest in against his peers. It never trains the headline skill (Ability, Attack)
or a format focus, so auto training rebalances a player without raising the pool's level season on season.
The focus is chosen once a cricket season (world.meta["training_auto"]: player -> season it was set), so the weeks
trained add up to one focus.
"""
from __future__ import annotations

from ..selection import bat_rating, bowl_rating, is_bowler

SKILL_FMT = {"t20": "t20", "hundred": "t20", "odi": "odi", "test": "test", "first_class": "test"}
FORMATS = ("t20", "odi", "test")
# the style skills auto training works on, per format and role
WORK_ON = {
    "t20": {"bat": ("tempo", "power", "rotation"), "bowl": ("control", "phase_pp", "phase_death", "variation")},
    "odi": {"bat": ("rotation", "tempo", "defense", "power"), "bowl": ("control", "phase_mid", "phase_death")},
    "test": {"bat": ("defense", "vs_pace", "vs_spin"), "bowl": ("control", "accuracy", "swing")},
}


def manual_set(world) -> set:
    """Players on a manager's hand-set training. Saves from before auto training: every focus then was a manager's."""
    m = world.meta.get("training_manual")
    if m is None:
        m = sorted(k for k, p in world.players.items() if p.training)
        world.meta["training_manual"] = m
    return set(m)


def set_manual(world, pid: str, manual: bool) -> None:
    m = manual_set(world)
    (m.add if manual else m.discard)(pid)
    world.meta["training_manual"] = sorted(m)
    if not manual:
        world.meta.setdefault("training_auto", {}).pop(pid, None)


def _teams_of(world) -> dict:
    out = {}
    for r in world.registrations:
        out.setdefault(r.player, []).append(r.team)
    return out


def _formats(world, p, teams) -> list:
    fs = set()
    for tid in teams:
        t = world.teams.get(tid)
        for c in (t.competitions if t else ()):
            comp = world.competitions.get(c)
            if comp and comp.format in SKILL_FMT:
                fs.add(SKILL_FMT[comp.format])
    fs = [f for f in FORMATS if f in fs and p.plays(f)]
    return fs or [f for f in FORMATS if p.plays(f)]


def auto_focus(world, p, teams=None) -> dict | None:
    """The coaches' focus for him: {"attribute": a}, or None (nothing to work on)."""
    if p.retired or not p.state:
        return None
    teams = _teams_of(world).get(p.id, []) if teams is None else teams
    fs = _formats(world, p, teams)
    if not fs:
        return None
    f = max(fs, key=lambda x: max(bat_rating(p, x, True), bowl_rating(p, x, True)))
    role = "bowl" if is_bowler(p) and bowl_rating(p, f, True) > bat_rating(p, f, True) else "bat"
    rated = [(s[1], a) for a in WORK_ON[f][role]
             if a in p.state and (s := p.skills.get(f, {}).get(a)) and len(s) > 1 and s[1] is not None]
    return {"attribute": min(rated)[1]} if rated else None


def managed_ids(world, teams_of: dict | None = None) -> set:
    """Players a manager can train: registered with a managed side, or eligible for a managed national side."""
    mine = {t.id for t in world.teams.values() if t.manager != "ai"}
    nations = {world.teams[t].name for t in mine if world.teams[t].kind == "national"}
    teams_of = _teams_of(world) if teams_of is None else teams_of
    return {k for k, p in world.players.items()
            if any(t in mine for t in teams_of.get(k, ())) or (p.nationality in nations and not p.franchise_only)}


def apply_auto(world, season: int) -> None:
    """Sets the auto focus of every live player not on manual training whose focus is not yet this season's."""
    teams_of = _teams_of(world)
    manual = manual_set(world)
    if manual:
        kept = manual & managed_ids(world, teams_of)           # left a manager's sides: back on auto
        if kept != manual:
            for k in manual - kept:
                set_manual(world, k, False)
            manual = kept
    done = world.meta.setdefault("training_auto", {})
    for k in sorted(world.players):
        p = world.players[k]
        if p.retired or k in manual:
            done.pop(k, None)
            continue
        if done.get(k) != season:
            p.training = auto_focus(world, p, teams_of.get(k, []))
            done[k] = season
