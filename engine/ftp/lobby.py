"""
Lobbying: boards (a user's board or, later, AI boards) ask for changes to the next FTP.
Each lobby is resolved once, at generation: success adds a modifier for that cycle only; a
failed disruptive lobby causes backlash (other boards' affinity towards the lobbying board drops).

Lobby dicts (world.ftp["lobbies"]):
  {"board": b, "type": "request_series", "home": h, "away": a, "tests": 5, "odis": 0, "t20is": 3}
  {"board": b, "type": "format_bias", "format": "t20", "factor": 1.5}
  {"board": b, "type": "protect_window", "weeks": [[30, 36]]}
  {"board": b, "type": "block_tour", "home": h, "away": a}
  {"board": b, "type": "host_event", "event": "t20_world_cup"}   hosting rights for the event's next edition
With the organisation layer, each lobby costs the board influence when it is submitted (systems/ftp.py).
"""
from __future__ import annotations

TYPES = ("request_series", "format_bias", "protect_window", "block_tour", "host_event")


def pair_key(a: str, b: str) -> str:
    return "|".join(sorted((a, b)))


def validate_lobby(lb: dict, boards: dict) -> None:
    if lb.get("type") not in TYPES:
        raise ValueError(f"unknown lobby type {lb.get('type')}")
    if lb.get("board") not in boards:
        raise ValueError(f"unknown board {lb.get('board')}")
    for k in ("home", "away"):
        if k in lb and lb[k] not in boards:
            raise ValueError(f"unknown board {lb[k]}")
    if lb["type"] == "format_bias" and lb.get("format") not in ("test", "odi", "t20"):
        raise ValueError("format_bias needs format test / odi / t20")


def recover_affinity(ftp_state: dict, rate: float) -> None:
    aff = ftp_state.setdefault("affinity", {})
    for k in sorted(aff):
        aff[k] = 1.0 + (aff[k] - 1.0) * (1.0 - rate)
        if abs(aff[k] - 1.0) < 1e-3:
            del aff[k]


def resolve(ftp_state: dict, cfg: dict, rng) -> tuple[dict, list[dict]]:
    """→ (modifiers for this generation, outcome per lobby). Clears the pending lobbies."""
    L, boards = cfg["settings"]["lobby"], cfg["boards"]
    aff = ftp_state.setdefault("affinity", {})
    mods = {"format_bias": {}, "request": {}, "protect": {}, "block": [], "host": {}}
    outcomes = []
    for lb in ftp_state.get("lobbies", []):
        b, typ = lb["board"], lb["type"]
        others = [o for o in boards if o != b]
        mean_aff = sum(aff.get(pair_key(b, o), 1.0) for o in others) / len(others)
        p = L["base_success"] + L["power_weight"] * boards[b]["commercial_power"] / 100 \
            + L["affinity_weight"] * (mean_aff - 1.0) - L["disruption"].get(typ, 0.2)
        p = min(0.95, max(0.05, p))
        ok = rng.random() < p
        if ok:
            if typ == "format_bias":
                mods["format_bias"].setdefault(b, {})[lb["format"]] = float(lb.get("factor", 1.5))
            elif typ == "request_series":
                mods["request"][f"{lb['home']}>{lb['away']}"] = [int(lb.get("tests", 0)), int(lb.get("odis", 0)),
                                                                int(lb.get("t20is", 0))]
            elif typ == "protect_window":
                mods["protect"].setdefault(b, []).extend(lb["weeks"])
            elif typ == "block_tour":
                mods["block"].append(pair_key(lb["home"], lb["away"]))
            elif typ == "host_event":
                mods["host"].setdefault(lb["event"], b)
        elif L["disruption"].get(typ, 0.2) >= L["backlash_threshold"]:
            for o in others:
                k = pair_key(b, o)
                aff[k] = aff.get(k, 1.0) * L["backlash_factor"]
        outcomes.append(dict(lobby=lb, success_chance=round(p, 3), success=ok,
                             backlash=(not ok and L["disruption"].get(typ, 0.2) >= L["backlash_threshold"])))
    ftp_state["lobbies"] = []
    return mods, outcomes
