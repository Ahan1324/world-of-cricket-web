"""
Organisations: every team (national board, franchise, domestic club) as an institution with money,
influence, a budget, the board's priorities and its confidence.

  common.py      config, which board a team belongs to, normal revenue, player standing
  setup.py       organisations, personalities, ambitions and contracts for a new world (and old saves)
  influence.py   the one currency for soft power: weight, earn (series, titles, drip), cost (by stakes), spend
  results.py     influence paid as series and finals are decided
  economy.py     revenue, wages, running costs, budgets, levers (facilities, academy, staff), debt
  objectives.py  the board's priorities (continuous, weighted by neglect and need) and its confidence
  proposals.py   how rules are decided: motions in each body (ICC, a board's domestic game, a league), weighted
                 votes, lobbying, a season to decide (data/org/governance.json)
  tours.py       extra bilateral series in the gaps of the published FTP
  domestic.py    a board's control of its domestic structure
  development.py setting up a domestic game, adding and removing clubs, full membership (Test status)

Design settings: data/org/*.json, copied into world.org_config so the game (and proposals) can change them.
"""
from __future__ import annotations

import json
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "data" / "org"
PARTS = ("economy", "influence", "people", "market", "objectives", "domestic_rules", "stadium", "central_contracts", "governance",
         "development")


def _strip(o):
    if isinstance(o, dict):
        return {k: _strip(v) for k, v in o.items() if not k.startswith("_")}
    return o


def load_default_config() -> dict:
    C = {p: _strip(json.loads((DATA / f"{p}.json").read_text(encoding="utf-8"))) for p in PARTS}
    for b, d in C["central_contracts"]["boards"].items():         # a board with a real list: its grades are that list
        n = {g: sum(1 for x in d["players"] if x[2] == g) for g in d["retainers"]}
        C["economy"]["central_contracts"][b] = {g: [n[g], w] for g, w in d["retainers"].items()}
    return C
