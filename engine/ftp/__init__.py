"""
Future Tours Programme: a procedural international calendar regenerated every cycle (4 years).

world.ftp layout:
  origin        first cycle's start season (cycles start at origin + 4k)
  cycles        {"2027": ftp, ...}   published programmes (generator.generate output)
  lobbies       pending lobby requests for the next generation (lobby.py)
  affinity      {"a|b": factor}      board relations changed by backlash; recovers each cycle
  history       event host rotation, iconic last hosts, popularity at each generation
  rows          {"a|b": row}       political rows: no bilateral cricket between the pair until it ends (amend.py)
  pathway       World Cup League 2 / Challenge League results and reviews (pathway.py)
"""
from __future__ import annotations

from . import lobby, real
from .generator import generate

KEEP_CYCLES = 3


def cycle_of(world, season: int) -> int:
    n = world.ftp_config["settings"]["cycle_years"]
    origin = world.ftp["origin"]
    return origin + n * ((season - origin) // n)


def generate_cycle(world, cycle_start: int, rng, real: dict | None = None) -> dict:
    """Resolves pending lobbies, generates and stores the cycle. Returns the FTP.
    real: the real calendar to open the cycle with (real.load), for the first cycle."""
    L = world.ftp_config["settings"]["lobby"]
    lobby.recover_affinity(world.ftp, L["affinity_recovery"])
    mods, outcomes = lobby.resolve(world.ftp, world.ftp_config, rng)
    ftp = generate(world, cycle_start, rng, mods, real)
    ftp["lobby_outcomes"] = outcomes
    cycles = world.ftp.setdefault("cycles", {})
    cycles[str(cycle_start)] = ftp
    for k in sorted(cycles, key=int)[:-KEEP_CYCLES]:
        del cycles[k]
    return ftp


def submit_lobby(world, lb: dict) -> None:
    lobby.validate_lobby(lb, world.ftp_config["boards"])
    world.ftp.setdefault("lobbies", []).append(lb)


from . import amend, pathway  # noqa: E402  (they use cycle_of)
