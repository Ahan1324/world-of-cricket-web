"""
Player lifecycle: development, playing time, training, retirement and new players.

  model.py       the learned progression model (aging grid, priors, noise, rating pools)
  season.py      one season of development: true skill + evidence + public (ingestion) estimate
  playing.py     playing time per season from the FTP, league editions (NOCs) and domestic cricket
  generate.py    new players (debut age, learned prior, real-player templates, region profiles)
  population.py  domestic clubs (real players), which domestic competitions the data support, retirements, intake

Design settings: data/lifecycle/settings.json and domestic.json, copied into
world.lifecycle_config so the game can change them.
"""
from __future__ import annotations

import json
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "data" / "lifecycle"


def _strip(o):
    if isinstance(o, dict):
        return {k: _strip(v) for k, v in o.items() if not k.startswith("_")}
    return o


def load_default_config() -> dict:
    cfg = _strip(json.loads((DATA / "settings.json").read_text(encoding="utf-8")))
    cfg["domestic"] = _strip(json.loads((DATA / "domestic.json").read_text(encoding="utf-8")))
    cfg["regions"] = {}
    cfg["selection_rules"] = _strip(json.loads((DATA.parent / "rules" / "selection.json").read_text(encoding="utf-8")))
    return cfg
