"""
The manager's job: warnings, the ultimatum, the season's verdict and the sack.

Only sides with a human manager have a job at stake; AI sides just live with what they hold.
- Confidence at or below warn: a warning the first time it gets there (cleared once it recovers), and the board's
  displeasure costs a little influence every week (displeasure(), every organisation).
- Influence ending a week below 0: an ultimatum. The manager has `weeks` to get it back to 0 or more, with a final
  warning `final_warning` weeks before the deadline. Still below 0 at the deadline: he is sacked and takes over a
  worse side (successor()). sackable: false turns ultimatums and sackings off.
- At season end, verdict() sums the board's view in one line the manager can act on.
"""
from __future__ import annotations

from ..dates import abs_week
from . import influence as INF
from .objectives import reset_memory

KINDS = ("national", "franchise")


def _cfg(world):
    I = world.org_config["influence"]
    return I["confidence"], I.get("ultimatum", {"weeks": 52, "final_warning": 8, "drop": 0.9, "choices": 4, "new_confidence": 50})


def displeasure(world, tid: str) -> None:
    """Weekly: confidence at or below warn costs influence, more the lower it is."""
    C, _ = _cfg(world)
    org = world.orgs[tid]
    gap = (C["warn"] - org["confidence"]) / C["warn"]
    if gap > 0 and C.get("displeasure"):
        INF.earn(world, tid, -C["displeasure"] * INF.weight(world, tid) * gap / 52, "the board's displeasure", log=False)


def collapse(world, tid: str) -> None:
    """A change of direction: budgets cut, influence halved (if any) and then charged, the priorities start afresh."""
    C, _ = _cfg(world)
    org = world.orgs[tid]
    for k in ("staff", "facilities", "academy", "marketing"):
        org["budget"][k] = round(org["budget"].get(k, 0) * (1 - C["budget_cut"]), -3)
    org["budget_cut"] = [world.date.cricket_season + 1, C["budget_cut"]]     # the autopilot keeps it next season
    if org["influence"] > 0:
        org["influence"] = round(org["influence"] * C["influence_cut"], 2)
    INF.earn(world, tid, -C.get("collapse_cost", 0) * INF.weight(world, tid), "a change of direction")
    org["confidence"] = C["reset"]
    reset_memory(world, tid)


def check(world, tid: str, rng) -> list[tuple[str, dict]]:
    """Week end, for a managed side: warnings and the ultimatum. -> [(event kind, data)]; a sacking is
    ("manager_sacked", {..., "new": successor}) and has already moved the manager."""
    C, U = _cfg(world)
    org = world.orgs[tid]
    out = []
    if org["confidence"] <= C["warn"]:
        if not org.get("warned"):
            org["warned"] = True
            out.append(("confidence_warning", dict(team=tid, confidence=org["confidence"])))
    elif org["confidence"] > C["warn"] + 5:
        org.pop("warned", None)
    now = abs_week(world.date.season, world.date.week)
    ult = org.get("ultimatum")
    if not C.get("sackable"):
        org.pop("ultimatum", None)
        return out
    if ult is None:
        if org["influence"] < 0:
            org["ultimatum"] = ult = dict(since=now, until=now + U["weeks"])
            out.append(("board_ultimatum", dict(team=tid, influence=org["influence"], until=ult["until"], weeks=U["weeks"])))
        return out
    if org["influence"] >= 0:
        org.pop("ultimatum")
        out.append(("ultimatum_lifted", dict(team=tid, influence=org["influence"])))
    elif now >= ult["until"]:
        new = successor(world, tid, rng)
        data = dict(team=tid, new=new, influence=org["influence"], manager=world.teams[tid].manager)
        sack(world, tid, new)
        out.append(("manager_sacked", data))
    elif now == ult["until"] - U["final_warning"]:
        out.append(("ultimatum_final", dict(team=tid, influence=org["influence"], until=ult["until"],
                                            weeks=U["final_warning"])))
    return out


def successor(world, tid: str, rng) -> str:
    """The worse side a sacked manager takes over: one of the AI-run national or franchise sides just below his
    old side's commercial weight (x drop), in good standing; a domestic club when nothing is lower."""
    _, U = _cfg(world)
    top = INF.weight(world, tid) * U["drop"]

    def pool(kinds):
        return sorted(((INF.weight(world, t), t) for t, x in world.teams.items()
                       if x.kind in kinds and x.manager == "ai" and t != tid and t in world.orgs
                       and world.orgs[t]["influence"] >= 0 and INF.weight(world, t) <= top), key=lambda v: (-v[0], v[1]))
    cands = pool(KINDS) or pool(("domestic",))
    if not cands:
        cands = sorted((INF.weight(world, t), t) for t, x in world.teams.items() if x.manager == "ai" and t != tid)
    return rng.choice([t for _, t in cands[:U["choices"]]])


def sack(world, old: str, new: str) -> None:
    """The manager moves from old to new. The old side starts afresh under the AI."""
    C, U = _cfg(world)
    manager = world.teams[old].manager
    world.teams[old].manager, world.teams[new].manager = "ai", manager
    o, n = world.orgs[old], world.orgs[new]
    for org in (o, n):
        org.pop("ultimatum", None)
        org.pop("warned", None)
    if o["influence"] < 0:
        INF.earn(world, old, -o["influence"], "a new manager")
    o["confidence"] = C["start"]
    reset_memory(world, old)
    n["confidence"] = U["new_confidence"]
    n.setdefault("managers", []).append([world.date.season, world.date.week, manager, old])


def verdict(world, tid: str, sat: float, collapsed: bool) -> str:
    """The season's verdict in one word: change_of_direction | ultimatum | on_notice | disappointed | content | pleased."""
    C, _ = _cfg(world)
    org = world.orgs[tid]
    if collapsed:
        return "change_of_direction"
    if org.get("ultimatum"):
        return "ultimatum"
    if org["confidence"] <= C["warn"]:
        return "on_notice"
    return "pleased" if sat >= 0.2 else "content" if sat >= -0.1 else "disappointed"
