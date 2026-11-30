"""
Match simulator for every format: the public entry point (the engine lives in the modules below).

    data.py      base rates (data/seed/match_model.json), conditions, par tables
    players.py   SimPlayer: raw skill values read as attributes, bowling action and default speed
    delivery.py  one delivery: speed, length, swing / seam / bounce / turn, variations, loose balls;
                 attributes weighted by when they matter (Swing in over 1 > over 5, Turn as the pitch wears)
    ball.py      the outcome of a legal ball given the delivery, dismissal type, evidence recording
    tactics.py   AI (and manager overrides): batting intent, bowling plan, toss, follow-on, declarations,
                 new ball, nightwatchman
    innings.py   one innings ball by ball (extras, free hits, sessions, stumps, ball log)
    match.py     a whole match: limited overs or multi-day against the clock

    simulate(rng, rules, (team, XI), (team, XI), pitch=None, rec=None, tactics=None, log=None)
"""
from __future__ import annotations

from .ball import EV_KEYS, acc as _acc, dist as _dist  # noqa: F401
from .data import BAT, BOWL, NEUTRAL_PITCH, RUNS, conditions, familiarity, model, neutral, pitch_for  # noqa: F401
from .innings import Innings, md_phase, play_innings  # noqa: F401
from .match import overs_str, simulate  # noqa: F401
from .players import SimPlayer  # noqa: F401
from .tactics import TeamTactics, tiredness  # noqa: F401

HAS_LOG = True
