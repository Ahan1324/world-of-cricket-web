"""
A day's matches played side by side in worker processes (engine/systems/matches.py play_due).

A match is pure once its sides are set: its own random stream, its sides as SimPlayers, the pitch and the weather, and
it returns its result, its evidence record and its ball log. So the day's fixtures are set up in order in the world,
played here at once, and recorded in order: the same world as playing them one after another.

CRICKET_MATCH_WORKERS sets the number of worker processes (0 or 1: every match in the calling process); by default
one fewer than the CPUs, at most MAX_WORKERS. If the processes cannot be started the matches are played in-process.
"""
from __future__ import annotations

import os
import threading

from .match import simulate

MAX_WORKERS = 6
_POOL: dict = {"pool": None, "failed": False}
_LOCK = threading.Lock()


def workers() -> int:
    v = os.environ.get("CRICKET_MATCH_WORKERS")
    if v is not None and v.strip().isdigit():
        return int(v)
    return max(1, min(MAX_WORKERS, (os.cpu_count() or 1) - 1))


def _pool():
    """The worker processes (started on first use and kept), or None to play in-process."""
    if workers() <= 1 or _POOL["failed"]:
        return None
    with _LOCK:
        if _POOL["pool"] is None:
            try:
                import multiprocessing as mp
                from concurrent.futures import ProcessPoolExecutor
                _POOL["pool"] = ProcessPoolExecutor(max_workers=workers(), mp_context=mp.get_context("spawn"))
            except (OSError, ImportError, ValueError):
                _POOL["failed"] = True
                return None
        return _POOL["pool"]


def play(job: dict) -> tuple:
    """One match from its job (matches.setup_fixture). -> (result, evidence record, ball log or None, rng after)."""
    rec, log = {}, ([] if job["log"] else None)
    res = simulate(job["rng"], job["rules"], job["home"], job["away"], pitch=job["pitch"], rec=rec, tactics=job["tactics"],
                   log=log, weather=job["weather"], wx_key=job["wx_key"], impact=job["impact"], fast=job.get("fast", False))
    return res, rec, log, job["rng"]


class _Done:
    """A match already played in-process, with a future's result()."""
    __slots__ = ("value",)

    def __init__(self, value):
        self.value = value

    def result(self):
        return self.value


def submit(job: dict, parallel: bool = True):
    """Starts a match: in a worker if parallel and there are workers, else here and now. -> an object with result()."""
    pool = _pool() if parallel else None
    if pool is not None:
        try:
            return pool.submit(play, job)
        except RuntimeError:                       # the pool broke or was shut down: play the rest here
            _POOL["failed"] = True
    return _Done(play(job))


def result(fut, job: dict) -> tuple:
    """A started match's play() result; played here if its worker died (the job is untouched by a worker)."""
    from concurrent.futures import BrokenExecutor
    try:
        return fut.result()
    except BrokenExecutor:
        _POOL["failed"] = True
        return play(job)
