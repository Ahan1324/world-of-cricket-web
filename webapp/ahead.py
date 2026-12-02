"""
Days played ahead while the manager does nothing, so Continue has them ready.

Once the game has sat idle and the clock could move (no squad, match day, market room or retention deadline waiting,
no captain's match), a copy of the world (its save JSON, decoded as a reload would) plays on in a background thread,
day by day, through the same day function as Continue (app.play_day), up to the day that needs the manager. Every
request that may change the world bumps a version, and a copy is only good for the version it was made from: any
change throws it away, and the next idle spell starts again from the world as it now is. The copy pauses while the
page is busy, so browsing stays quick.

On Continue (a run to the next stop, not a single day and not a match the manager simulates today):
  - every day already played: the copy becomes the world at once and the page gets the days one per request, PACE
    seconds apart, so the run looks as it always did, only quicker;
  - still playing: the page gets each day as the copy finishes it, and the copy becomes the world at the end, when the
    run is stopped, or before anything else is changed (as of the last day it finished, so the change lands on it).
Stopping a run that was played ahead leaves the world where the copy got to, at most the next stop.

CRICKET_AHEAD=0 turns it off; CRICKET_AHEAD_PACE sets the seconds between days handed back (default 0.1).
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import traceback

ENABLED = os.environ.get("CRICKET_AHEAD", "1").strip().lower() not in ("0", "false", "no", "off")
PACE = float(os.environ.get("CRICKET_AHEAD_PACE", "0.1") or 0.1)
IDLE = 15.0             # seconds without a request before a copy is made by encoding the world (a lock held for seconds)
STASH_IDLE = 2.0        # ... or this long, when the autosave has just encoded the world as it is (no extra encode)
QUIET = 1.5             # an idle copy waits while the page has made a request this recently
MAX_DAYS = 370          # at most a year ahead


class Run:
    """A copy of the world and the days it has played."""

    def __init__(self, ver: int, slot, date: dict):
        self.ver, self.slot, self.date = ver, slot, date
        self.world = None
        self.days: list = []
        self.finished = False       # no more days will come
        self.replay = None          # None (idle), "swap" (handed over whole), "live" (handed over as it plays)
        self.committed = False      # the copy is the world now
        self.served = 0
        self.halt = False           # stop after the day in hand
        self.busy = False           # a day is being played
        self.failed = False         # a day went wrong: the copy is never used


class Ahead:
    def __init__(self, hooks):
        """hooks: the app's side. snapshot(ver) -> (text, slot, date) or None (with the world's lock: a world that
        could move on now, encoded unless the stash fits), decode(text) -> world, gate(w) -> a reason the clock
        cannot move or None, day(w) -> the page's answer for one day, commit(w) (the copy becomes the world, with
        the lock), forget(w) (a copy thrown away: caches keyed to it go)."""
        self.h = hooks
        self.ver = 0
        self.lock = threading.RLock()
        self.cond = threading.Condition(self.lock)
        self.last_req = time.time()
        self.active = 0
        self.stash = None           # (text, version) from the last autosave's encode
        self.run: Run | None = None
        self.thread = None

    # ── the app's signals ──
    def start(self) -> None:
        if ENABLED and self.thread is None:
            self.thread = threading.Thread(target=self._loop, name="ahead", daemon=True)
            self.thread.start()

    def request_started(self) -> None:
        with self.lock:
            self.active += 1
            self.last_req = time.time()

    def request_ended(self) -> None:
        with self.lock:
            self.active = max(0, self.active - 1)
            self.last_req = time.time()

    def bump(self) -> None:
        """The world may change: a copy made before is no good. A run being handed over live is committed first,
        so the change lands on the world as it stands after the days already played."""
        with self.lock:
            self.ver += 1
            self.stash = None
            run = self.run
        if run is None:
            return
        if run.replay == "live" and not run.committed:
            self._commit(run)
        elif run.replay is None:
            self._drop(run)

    def encoded(self, text: str, ver: int) -> None:
        """The autosave encoded the world at this version: the next copy can start from it without another encode."""
        with self.cond:
            if ENABLED and ver == self.ver and self.run is None:
                self.stash = (text, ver)
                self.cond.notify_all()

    def reset(self) -> None:
        """The game is put away or another opened: everything ahead goes."""
        with self.lock:
            self.ver += 1
            self.stash = None
            run, self.run = self.run, None
        if run is not None:
            run.halt = True
            self._wait_idle(run)
            if not run.committed:
                self.h.forget(run.world)

    # ── Continue ──
    def serve(self) -> dict | None:
        """The next day of a run already played ahead, or None (then the day is played for real)."""
        with self.lock:
            run = self.run
            if run is None or run.world is None:
                return self._none(run)
            if run.replay is None:
                if run.ver != self.ver or (run.finished and not run.days):
                    return self._none(run)
                run.replay = "swap" if run.finished else "live"
        if run.replay == "swap" and not run.committed:
            self._commit(run)
        with self.cond:
            while len(run.days) <= run.served and not run.finished:
                self.cond.wait(0.5)
            if len(run.days) <= run.served:              # it ended short of a stop (halted, or a year played)
                done = True
                out = None
            else:
                out = run.days[run.served]
                run.served += 1
                done = run.finished and run.served == len(run.days)
        if run.failed and not run.committed:            # the copy broke: the rest is played for real
            return None
        if done:
            if not run.committed:
                self._commit(run)
            with self.lock:
                if self.run is run:
                    self.run = None
        if out is not None and run.replay == "swap":
            time.sleep(PACE)
        return out

    def end_replay(self) -> None:
        """The run was stopped: the copy (as far as it got) is the world, and what was left of it goes."""
        with self.lock:
            run = self.run
            if run is None or run.replay is None:
                return
            self.run = None
        if not run.committed:
            self._commit(run)

    def stop(self) -> None:
        """A day is about to be played for real: a copy being handed over becomes the world, any other goes."""
        with self.lock:
            run, self.run = self.run, None
        if run is None:
            return
        if run.replay is not None and not run.committed:
            self._commit(run)
        elif not run.committed:
            self._drop(run, gone=True)

    # ── inside ──
    def _none(self, run):
        if run is not None and run.replay is None:
            self._drop(run)
        return None

    def _drop(self, run: Run, gone: bool = False) -> None:
        """Throws a copy away without waiting: one in the middle of a day is let go by its thread after it."""
        with self.lock:
            if self.run is run:
                self.run = None
            elif not gone:
                return
            run.halt = True
            if run.busy:
                return
            w, run.world = run.world, None
        if w is not None:
            self.h.forget(w)

    def _wait_idle(self, run: Run) -> None:
        if threading.current_thread() is self.thread:
            return
        with self.cond:
            while run.busy:
                self.cond.wait(0.5)

    def _commit(self, run: Run) -> None:
        """The copy becomes the world, as of the last day it finished."""
        run.halt = True
        self._wait_idle(run)
        with self.cond:
            if run.committed or run.failed or run.world is None:
                return
            run.committed = True
            run.finished = True
            self.cond.notify_all()
        self.h.commit(run.world)
        with self.lock:
            self.ver += 1
            self.stash = None

    def _loop(self) -> None:
        while True:
            with self.cond:
                self.cond.wait(1.0)
            try:
                self._tick()
            except Exception:                            # a copy that fails costs nothing: Continue plays for real
                print("ahead: the days played ahead failed", file=sys.stderr)
                traceback.print_exc()
                with self.cond:
                    run, self.run = self.run, None
                    if run is not None:
                        run.failed = run.finished = True
                        self.cond.notify_all()
                if run is not None and not run.committed and run.world is not None:
                    self.h.forget(run.world)

    def _tick(self) -> None:
        with self.lock:
            if self.run is not None or self.active:
                return
            idle = time.time() - self.last_req
            stash = self.stash if self.stash and self.stash[1] == self.ver else None
            if idle < (STASH_IDLE if stash else IDLE):
                return
            ver = self.ver
        snap = self.h.snapshot(ver, stash[0] if stash else None)
        with self.lock:
            self.stash = None
            if snap is None or self.ver != ver or self.run is not None:
                return
            text, slot, date = snap
            run = self.run = Run(ver, slot, date)
        world = self.h.decode(text)
        del text, snap
        with self.lock:
            if self.run is not run or self.ver != ver or world.date.__dict__ != date:
                if self.run is run:
                    self.run = None
                self.h.forget(world)
                return
            run.world = world
        self._play(run)

    def _play(self, run: Run) -> None:
        while not run.halt:
            if run.replay is None:                       # nobody waiting for it: keep out of the page's way
                while not run.halt and run.replay is None and (self.active or time.time() - self.last_req < QUIET):
                    time.sleep(0.2)
                if run.halt or (run.replay is None and run.ver != self.ver):
                    break
            with self.cond:
                if run.halt:
                    break
                run.busy = True
            out = None
            try:
                if not self.h.gate(run.world):
                    out = json.loads(json.dumps(self.h.day(run.world)))
            finally:
                with self.cond:
                    run.busy = False
                    if out is not None:
                        run.days.append(out)
                    self.cond.notify_all()
            if out is None or out["reason"] != "day" or len(run.days) >= MAX_DAYS:
                break
        with self.cond:
            run.finished = True
            self.cond.notify_all()
            drop = not run.committed and run.replay is None and (run.halt or run.ver != self.ver)
            if drop:
                if self.run is run:
                    self.run = None
                w, run.world = run.world, None
        if drop and w is not None:
            self.h.forget(w)
