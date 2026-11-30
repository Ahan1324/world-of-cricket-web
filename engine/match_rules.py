"""
Competition match rules that the governing bodies decide (engine/org/proposals.py), kept in
world.org_config["governance"]["match_rules"] (start: data/org/governance.json):
  format          t20 | hundred for a T20 competition (the Hundred's 100 balls); a franchise league's is its
                  competition's format
  impact_player   the IPL's rule: each side names substitutes and brings one in at the innings break
                  (engine/match/match.py)
Keys: intl-t20 (T20 internationals and ICC T20 events), dom-<board>-t20 (a board's domestic T20), a league id.
"""
from __future__ import annotations

LIMITED_T20 = ("t20", "hundred")


def rules_of(world) -> dict:
    return (world.org_config or {}).get("governance", {}).get("match_rules", {})


def key_of(world, f: dict) -> str:
    """The rule key a fixture plays under."""
    if f["source"]["kind"] in ("tour", "icc"):
        return f"intl-{world.rules[f['rules']]['skill_format']}"
    return f["comp"]


def impact(world, f: dict) -> bool:
    """Impact Player in this fixture (T20-type matches only)."""
    return f["rules"] in LIMITED_T20 and bool(rules_of(world).get(key_of(world, f), {}).get("impact_player"))


def t20_format(world, comp: str) -> str:
    """t20 or hundred: the rules a T20 competition plays (a league: its competition's format)."""
    if comp in world.competitions and not comp.startswith(("intl-", "dom-")):
        return world.competitions[comp].format
    return rules_of(world).get(comp, {}).get("format", "t20")


def get(world, comp: str, key: str):
    if key == "format":
        return t20_format(world, comp)
    return rules_of(world).get(comp, {}).get(key, False)


def set_rule(world, comp: str, key: str, value) -> None:
    if key == "format" and comp in world.competitions and not comp.startswith(("intl-", "dom-")):
        world.competitions[comp].format = value
        return
    world.org_config.setdefault("governance", {}).setdefault("match_rules", {}).setdefault(comp, {})[key] = value
    if key == "format" and comp.startswith("dom-") and comp in world.competitions:
        world.competitions[comp].format = value
