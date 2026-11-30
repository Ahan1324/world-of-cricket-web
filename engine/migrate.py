"""
Save migration: bring a world saved with an older stats model up to the current one.

Model 3 (2026-10-16): the stats are rebuilt on a new basis. Every competition is converted to the
reference level by a measurement model (offset, scale and noise per league, with selection into the
reference level modelled), real-life selection is evidence about skill, aging is learned from the
form-free yearly estimates of every player in the data (domestic players included), internal values
are z scores of the international / top-franchise pool, and the old potential is gone (the current
model's potential is format adaptation, Player.skills entries 5-6). The old skill states
are on the old scale, so they are replaced:
  real players       the new seed's state (public estimate) with a true value drawn from it; their
                     in-game rating history is kept
  generated players  a fresh true value and public estimate from the learned domestic debut prior for
                     their current age (their in-game history is kept for display)
Batting-position experience comes from the seed for real players (none for generated ones).
"""
from __future__ import annotations

import gzip
import json

import numpy as np

MODEL_VERSION = 3


def migrate(world, seed_path) -> bool:
    if world.meta.get("model_version", 1) >= MODEL_VERSION or not world.lifecycle_config:
        return False
    from .lifecycle import load_default_config
    from .lifecycle import model as LM
    from .lifecycle.generate import seed_player_state
    from .lifecycle.model import pack_upper
    from .lifecycle.season import refresh_skills
    L = LM.load()
    new_cfg = load_default_config()
    new_cfg["domestic"] = world.lifecycle_config.get("domestic", new_cfg["domestic"])
    new_cfg["regions"] = world.lifecycle_config.get("regions", {})
    world.lifecycle_config = new_cfg
    seed = json.load(gzip.open(seed_path, "rt", encoding="utf-8"))
    rng = np.random.default_rng(world.seed * 31 + 7)
    for k in sorted(world.players):
        p = world.players[k]
        if p.retired:
            continue
        p.state, p.skills = {}, {}
        sp = seed["players"].get(k)
        if sp is not None and not p.generated:
            p.position_exp = sp.get("position_exp", {})
            seed_player_state(world, L, world.lifecycle_config, p, rng)
            continue
        age = world.date.season - p.birth_year if p.birth_year else 24
        for a in L.attrs:
            if L.role(a) == "bowl" and p.bowl_type not in ("pace", "spin"):
                continue
            m, C = L.domestic_prior(a, age, p.position, p.bowl_type)
            ns = L.ns(a)
            x = m[:ns] + np.linalg.cholesky(C[:ns, :ns] + 1e-10 * np.eye(ns)) @ rng.standard_normal(ns)
            p.state[a] = dict(x=x.tolist(), form=0.0, u=0.0, peak=x.tolist(), M=m.tolist(), C=pack_upper(C), last={})
    live = sorted(k for k, p in world.players.items() if not p.retired)
    refresh_skills(world, L, live)
    world.meta["model_version"] = MODEL_VERSION
    return True
