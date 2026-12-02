"""
The captain's match: a match the manager plays himself, ball by ball.

The match runs once, in its own thread, and waits inside the engine's captain hooks:
  begin           the rules and the pitch, before the toss
  resumed         a match taken up part way (a challenge): the innings already played; no toss
  choose_toss     when he wins it (asked on the match centre)
  over_start      between overs (the match centre's stops, lunch, tea and stumps among them: a session ends with
                  the over in progress)
  choose_bowler   over n is bowled by whoever bowled over n-2 (the bowler at that end carries on); the manager
                  picks when he queued a change, and must pick when that bowler has bowled his quota or is out
                  of stamina (fatigue past FAT_OUT), and for the first over at each end. Play stops here, with the
                  over's bowler known, so he can still change him (for this over), set his field or take the new
                  ball
  over_ready      his side batting: the bowler for the over is known; play stops here, and he can declare
  crease          a new batter (or the change of ends): the page shows who is in at once, and "end of over"
                  stops before a new batter's first ball
  before_ball     play stops before each ball while paused; then the orders for this ball are applied:
                  batting aggression (1-10 per batter, the same for every bowler while he is frozen, otherwise one
                  per batter and bowler; his until he changes it), keeping the strike (innings.keep_strike) and,
                  bowling, the field set for that bowler (orders.py); batting, the AI captain sets the field
                  (orders.ai_field)
  choose_batter   at each wicket the manager must pick who comes in
  choose_follow_on when he can enforce it
  rain            rain or bad light took time (multi-day) or cut the chase short with a revised target
The match centre (`hub`) is where play stops before the first ball (unless he made the toss call), at each
innings break, when rain or bad light stops play and, in multi-day matches, at lunch, tea and stumps; the page
shows it at the end too. What the weather did stays on the page (`rain_notes`).
The page reads `snapshot()` and sends commands; nothing is replayed.

Everything the manager decides goes into `log`, keyed by where it applies (bowler: innings|over; batter:
innings|wickets down; orders (aggression, freeze, fields, keeping the strike): delivery number, in the order given; declarations and new balls:
innings|over; the toss and the follow-on), and `pos` counts the deliveries bowled. After a restart the match
is rebuilt by running it once with the log fed back in, without waiting, up to `pos`; the same seed and the
same log give the same match.
"""
from __future__ import annotations

import math
import threading
import time

from . import flow as F
from . import orders as O
from . import shot as S
from . import tactics as T
from .ball import best_gear
from .innings import DAY, SESSION

AGGR_STEP = F.GEAR_STEP          # log intent per slider step (a gear: flow.gear)
FAT_OUT = T.SPENT                 # fatigue (log quality lost) past which a bowler is out of stamina: a quick of average
                                 # fitness lasts about 7 overs in a spell, a spinner about 10 (fewer late in a long day)
READ_BALLS, READ_PRIOR_SD = 24, 3.0   # the fielding captain reads a batter's intent from his last shots, from a prior


def aggr_offset(v: int) -> float:
    """1-10 slider -> log intent. An absolute level, not an adjustment of the AI's judgement: 5 is intent 1, the
    level the engine's base ball is: where each format's batters really play depends on the gear curve.
    What each gear costs and brings depends on his game, how set he is and the bowler (flow.gear)."""
    return (max(1, min(10, int(v))) - 5) * AGGR_STEP


def ai_level(st, p, other=None, plan: bool = False) -> int:
    """The level the AI would bat p at on the next ball (tactics.ai_intent; plan: without playing himself in, the
    level he keeps, so a free hit's level 10 is left out)."""
    if st.free_hit and not plan:
        return 10
    x = T.ai_intent(st, p, other, plan)
    return max(1, min(10, 5 + round(x / AGGR_STEP)))


def shown_fatigue(st, p) -> float:
    """His fatigue as the page shows it: the over's toll (and the others' rest) taken ball by ball, so the bowler
    on tires through his over rather than all at its start."""
    f = T.fatigue(st, p)
    if st.legal >= st.bpo:
        return f
    f0 = st.fat0.get(p.id, 0.0) + st.load.get(p.id, 0.0)
    return f0 + (f - f0) * st.legal / st.bpo


def stamina(st, p) -> int:
    """0-100: how much of his stamina is left (0 = out of stamina)."""
    return max(0, round(100 * (1 - shown_fatigue(st, p) / FAT_OUT)))


def spent(st, p) -> bool:
    """Would bowling the next over take him past FAT_OUT (as his captain judges his fitness)?"""
    return T.predicted_fatigue(st, p) > FAT_OUT


class Aborted(Exception):
    """The match was dropped (a new game, or the server is shutting it down)."""


class _Sink(list):
    """The innings' ball log: every delivery appended also updates the page's snapshot."""

    def __init__(self, live):
        super().__init__()
        self.live = live

    def append(self, ev):
        super().append(ev)
        self.live._after_ball(ev)


class LiveMatch:
    def __init__(self, team: str, log: dict | None = None, pos: int = 0):
        self.team = team
        log = log or {}
        orders = [[d, "aggr", pid, v, None] for d, pid, v in log.get("aggr", [])]     # saves from before "orders"
        self.log = {"bowler": dict(log.get("bowler", {})), "batter": dict(log.get("batter", {})),
                    "orders": orders + [list(x) for x in log.get("orders", [])], "declare": dict(log.get("declare", {})),
                    "newball": dict(log.get("newball", {})), "toss": log.get("toss"), "follow": log.get("follow")}
        self.restore_to = pos                  # deliveries to replay without waiting after a restart
        self.pos = 0
        self.cond = threading.Condition()
        self.mode = "pause"                    # "pause", "ball" (one ball, then "ball_done"), "over" (to its end,
                                               # stopping at a wicket), "sim" (the same: older pages)
        self.auto = False                      # autoplay: the AI makes his calls (bowlers, batters, aggression, fields,
                                               # declarations, the new ball), logged like his own; "auto" plays an over
        self.idle = False                      # the match thread is waiting for the page
        self.waiting = None                    # {"kind": "bowler" | "batter" | "toss" | "follow_on", "options", "reason"}
        self.answer = None
        self.aborted = False
        self.aggr: dict = {}                   # batter id -> 1..10: for every bowler while frozen, and the default
        self.aggr_vs: dict = {}                # (batter, bowler) -> 1..10 while not frozen
        self.frozen = True                     # the default for batters without a freeze of their own
        self.freeze_of: dict = {}              # batter id -> frozen or not, set per batter
        self.fields: dict = {}                 # bowler id -> field key (orders.FIELDS), for every batter
        self.fields_vs: dict = {}              # (bowler, batter) -> field key, set for that batter
        self.farm = None                       # his set batter keeping the strike with the tail (innings.keep_strike)
        self.ai_aggr = False                   # saves from before: the AI set the aggression in auto play ("ai" orders)
        self._ix = 0                           # orders in the log applied so far
        self.applied = -1                      # the delivery the orders were last applied for
        self.st = None
        self.rules = self.pitch = self.weather = None
        self.players: dict = {}                # id -> SimPlayer, both XIs
        self.proj: dict = {}                   # (batter, his state, the field) -> projections at aggression 1..10
        self._reads: dict = {}                 # read_aggression, by (innings, batter, balls faced, prior)
        self.ai_fields: dict = {}              # (innings, over, bowler, batter) -> the AI captain's field, his side batting
        self.bowlers: list = []
        self.cards: dict = {}                  # innings number -> card so far
        self.over_bowler: dict = {}            # "inn|over" -> bowler id
        self.last_chosen = (0, -1, None)       # (innings, over, bowler) of the latest over given a bowler
        self.between = False                   # an over is complete and the next has not started
        self.upcoming = (1, 0)                 # (innings, over) about to start, while between
        self.this_over: list = []
        self.last_over: list = []              # the over before this one
        self.balls: list = []                  # every delivery of the match so far, in order
        self.cur = dict(inn=0, over=0)
        self.bat_team = self.bowl_team = None
        self.at_crease: list = []
        self.striker = None
        self.bowler = None
        self.target = None
        self.done = False
        self.error = None
        self.result = None
        self.thread = None
        self.multi = False                     # a multi-day match: sessions, declarations, the new ball
        self.clock = None
        self.toss = None                       # (winner, "bat" | "bowl")
        self.toss_mine = False                 # the manager made the toss call (play then starts without a stop)
        self.declare_req = self.newball_req = False
        self.new_ball_due = False
        self.ball_age = 0
        self.last_session = None
        self.break_label = None                # "Lunch, day 2" / "Tea, day 2" / "Stumps, day 2" while play waits there
        self.hub = None                        # {"kind": "start" | "innings" | "break" | "rain", "title", "text"}: play waits at the match centre
        self.pending_hub = None                # ... from the next stop on
        self.held_over = False                 # play stopped at choose_bowler / over_ready: the over's first ball needs no second stop
        self.rain_notes: list = []             # what the weather did to the match so far, in words

    # ── persistence ──────────────────────────────────────────────────────────────────────────
    def saved(self) -> dict:
        with self.cond:
            L = self.log
            return dict(bowler=dict(L["bowler"]), batter=dict(L["batter"]), orders=[list(x) for x in L["orders"]],
                        declare=dict(L["declare"]), newball=dict(L["newball"]), toss=L["toss"], follow=L["follow"])

    @property
    def restoring(self) -> bool:
        return self.pos < self.restore_to

    # ── waiting ──────────────────────────────────────────────────────────────────────────────
    def _wait_for(self, pred) -> None:
        self.idle = True
        self.cond.notify_all()
        try:
            while not pred():
                if self.aborted:
                    raise Aborted()
                self.cond.wait(0.5)
        finally:
            self.idle = False
        if self.aborted:
            raise Aborted()

    def _hold(self) -> None:
        """Stops here while the page has the match paused (or after the one ball it asked for)."""
        if self.mode in ("pause", "ball_done"):
            self.mode = "pause"
            self._wait_for(lambda: self.mode not in ("pause", "ball_done"))

    def _hub_stop(self) -> bool:
        """Waits at the match centre if a stop is due there. -> whether it stopped (play is then paused)."""
        h, self.pending_hub = self.pending_hub, None
        if h is None or self.restoring:
            return False
        self.hub = h
        self._wait_for(lambda: self.hub is None)
        self.mode = "pause"
        return True

    def _ask(self, kind: str, options: list, reason: str):
        self.waiting = dict(kind=kind, options=options, reason=reason)
        self.answer = None
        self._wait_for(lambda: self.answer is not None)
        a, self.answer = self.answer, None
        return a

    # ── engine hooks ─────────────────────────────────────────────────────────────────────────
    def begin(self, rules: dict, pitch: dict, weather: dict | None = None, plan: dict | None = None) -> None:
        """plan: a limited-overs day's rain (weather.limited_plan), already applied to the rules."""
        with self.cond:
            self.rules, self.pitch, self.weather = rules, dict(pitch), weather
            self.multi = rules["innings_per_side"] == 2
            if plan and plan["washout"]:
                self.rain_notes.append("Washed out: rain meant no play was possible")
            elif plan and plan["pre"]:
                self.rain_notes.append(f"Rain delayed the start: reduced to {plan['pre']} overs a side")

    def resumed(self, done: list, start: dict) -> None:
        """A match taken up part way (engine/challenge.py): the cards of the innings finished before it, and play
        waits at the match centre before its first ball (start["hub"]: its title and text)."""
        with self.cond:
            for k, inn in enumerate(done, 1):
                self.cards[k] = inn.card()
            cur = start.get("current")
            if cur:                                    # the innings in progress, as it stands before the first ball
                self.cards[len(done) + 1] = cur["card"]
                self.cur = dict(inn=len(done) + 1, over=cur["card"]["balls"] // 6)
                self.at_crease, self.striker = [cur["striker"], cur["non"]], cur["striker"]
            self.toss_mine = True                      # no toss to stop for
            h = start.get("hub")
            if h and not self.restoring:
                self.pending_hub = dict(kind="start", title=h.get("title", "Match centre"), text=h.get("text"), resumed=True)
            self.cond.notify_all()

    def rain(self, info: dict) -> None:
        """Rain or bad light stopped play: {kind: "rain" | "light", overs, day} (multi-day) or {kind: "cut", target,
        overs, ended} (a limited-overs chase)."""
        with self.cond:
            if info["kind"] == "cut":
                title = "Rain ended the match" if info["ended"] else "Rain stopped play"
                text = ("No more play was possible." if info["ended"] else
                        f"Revised target (DLS): {info['target']} from {info['overs']} overs.")
            else:
                title = "Bad light stopped play" if info["kind"] == "light" else "Rain stopped play"
                text = f"Day {info['day']}: {info['overs']} overs lost."
            self.rain_notes.append(f"{title}. {text}")
            if self.restoring or info.get("ended"):
                return
            if self.pending_hub is None:
                self.pending_hub = dict(kind="rain", title=title, text=text)
            else:
                self.pending_hub["title"] += f" · {title}"
                self.pending_hub["text"] = " ".join(x for x in (self.pending_hub.get("text"), text) if x)
            self.cond.notify_all()

    def _see(self, st, bat_team, bowl_team) -> None:
        self.st, self.bat_team, self.bowl_team = st, bat_team, bowl_team
        for p in st.inn.batters + st.inn.bowlers:
            self.players[p.id] = p

    def crease(self, striker, non) -> None:
        with self.cond:
            new = bool(self.at_crease) and not {striker.id, non.id} <= set(self.at_crease)
            self.at_crease, self.striker = [striker.id, non.id], striker.id
            if new and self.mode in ("over", "sim") and not self.auto and not self.restoring:
                self.mode = "pause"                    # a wicket: stop before the new batter's first ball
            self.cond.notify_all()

    def _new_over(self, inn_no: int, over: int) -> None:
        if self.this_over:
            self.last_over = self.this_over
        self.between = False
        self.cur = dict(inn=inn_no, over=over)
        self.this_over = []

    def over_start(self, st, inn_no: int, over: int, bat_team, bowl_team) -> None:
        """Between overs (and before an innings' first)."""
        with self.cond:
            self._see(st, bat_team, bowl_team)
            self.held_over = False                     # (an over that never started: a declaration)
            self.between, self.upcoming = True, (inn_no, over)
            self.cards[inn_no] = st.inn.card()
            self._clock(st)
            if over == 0 and not self.restoring and not (self.pending_hub or {}).get("resumed"):
                h = (dict(kind="innings", title="Innings break" if not self.multi else "End of the innings") if inn_no > 1 else
                     dict(kind="start", title="The toss") if not self.toss_mine else None)
                if h and self.pending_hub:                 # rain at the start of an innings
                    h["title"] += f" · {self.pending_hub['title']}"
                    h["text"] = self.pending_hub.get("text")
                self.pending_hub = h or self.pending_hub
            self._check_session(st)
            self.cond.notify_all()
            if self.restoring:
                return
            if self.mode in ("over", "sim"):
                self.mode = "pause"                    # the end of the over asked for
            self._hub_stop()

    def over_ready(self, st, inn_no: int, over: int, bowler) -> None:
        """His side batting: the over's bowler is known. Play stops here when paused (a declaration comes after)."""
        with self.cond:
            self._new_over(inn_no, over)
            self.bowler = bowler.id
            self.cond.notify_all()
            if self.restoring:
                return
            self._hub_stop()
            if not (self.declare_req and self.multi):  # a declaration asked for goes in now, without another stop
                self._hold()
            self.held_over = True

    def before_ball(self, st, striker, non, bowler, bat_team, bowl_team, inn_no, target) -> None:
        with self.cond:
            self._see(st, bat_team, bowl_team)
            self.target = target
            if self.between or (inn_no, st.over) != (self.cur["inn"], self.cur["over"]):
                self._new_over(inn_no, st.over)
            self.at_crease, self.striker, self.bowler = [striker.id, non.id], striker.id, bowler.id
            self.cards[inn_no] = st.inn.card()
            self._clock(st)
            self.cond.notify_all()
            if not self.restoring:
                stopped = self._hub_stop()
                if self.held_over and not stopped:
                    self.held_over = False
                else:
                    self.held_over = False
                    self._hold()
                if self.mode == "ball":
                    self.mode = "ball_done"
            # the orders for this ball, read after the stop so that a change made while play waited counts here,
            # live and on a replay alike
            self._apply_orders()
            mine_bat, mine_bowl = bat_team == self.team, bowl_team == self.team
            if mine_bat and not self.restoring:
                self._aggr_control(st, striker, non)
            if mine_bowl and self.auto and not self.restoring:
                self._auto_field(st, bowler, striker, non)
            self.applied = self.pos
            st.aggr = aggr_offset(self.level(striker.id, bowler.id, st, non)) if mine_bat else None
            st.farm = self.farm if mine_bat and self.farm in (striker.id, non.id) else None
            st.cap_field = self.field_now(st, bowler, striker.id) if mine_bowl else self.ai_field(st, inn_no, bowler, striker, non)
            st.cap_mod = None                          # aggression and the field act shot by shot (shot.py)

    def _clock(self, st) -> None:
        self.multi = not st.limited
        self.clock = dict(st.clock) if st.clock is not None else None
        due = st.rules.get("new_ball_after_overs")
        self.ball_age = st.ball_age
        self.new_ball_due = bool(self.multi and due and st.ball_age >= due * 6)

    def _check_session(self, st) -> None:
        """A session break or stumps since the last over (breaks come at the end of an over): play stops at the match
        centre."""
        if st is None or st.clock is None:
            return
        sk = st.clock["balls"] // SESSION
        if self.last_session is not None and sk != self.last_session:
            if sk // 3 != self.last_session // 3:
                self.break_label = f"Stumps, day {self.last_session // 3 + 1}"
            else:
                self.break_label = ("Lunch" if sk % 3 == 1 else "Tea") + f", day {sk // 3 + 1}"
            if not self.restoring:
                if self.pending_hub is None:
                    self.pending_hub = dict(kind="break", title=self.break_label)
                else:                                  # rain that ran into the break: play resumes after it
                    self.pending_hub["title"] += f" · {self.break_label}"
                    self.pending_hub["kind"] = "break"
        self.last_session = sk

    def _after_ball(self, ev) -> None:
        with self.cond:
            self.break_label = None
            self.pos += 1
            self.this_over.append(ev)
            self.balls.append(ev)
            if self.st is not None:
                self.cards[ev["inn"]] = self.st.inn.card()
            self.cond.notify_all()

    def choose_bowler(self, st, bowlers, inn_no: int, over: int, bat_team, bowl_team):
        """The bowler for this over (the manager's side is bowling). Play stops here when paused, with the over's
        bowler known: a change made now is for this over."""
        with self.cond:
            self._see(st, bat_team, bowl_team)
            self.bowlers = bowlers
            key = f"{inn_no}|{over}"
            ok = self.eligible(st, bowlers)
            legal = [b.id for b in bowlers if b.id != st.last_bowler and T._quota_left(st, b) > 0]
            pick = self.log["bowler"].get(key)
            if pick is not None and pick not in legal:
                del self.log["bowler"][key]            # queued, but he cannot bowl it after all
                pick = None
            if pick is None and self.auto and not self.restoring:
                pick = self._ai_bowler(st, bowlers, ok or legal)
                self.log["bowler"][key] = pick
            if pick is None:
                prev = self.over_bowler.get(f"{inn_no}|{over - 2}")
                if prev is None:
                    reason = "start"
                elif prev not in ok:
                    p = next((b for b in bowlers if b.id == prev), None)
                    reason = "quota" if p is not None and T._quota_left(st, p) <= 0 else "tired"
                else:
                    pick, reason = prev, None
                if pick is None:
                    pick = self._ask("bowler", ok or legal, reason)
                    self.log["bowler"][key] = pick
            if not self.restoring:
                self._hold()                           # he can still change this over's bowler or take the new ball
                self.held_over = True
                q = self.log["bowler"].get(key)
                if q is not None and q in legal:
                    pick = q
            self.over_bowler[key] = pick
            self.last_chosen = (inn_no, over, pick)
            return next(b for b in bowlers if b.id == pick)

    def can_declare(self) -> bool:
        """His side batting in a multi-day match, and not in the 4th innings or a 3rd innings still behind."""
        st = self.st
        if not (self.multi and self.bat_team == self.team and st is not None and not self.done):
            return False
        if st.inn_no >= 4:
            return False
        return st.inn_no != 3 or st.runs + st.lead > 0

    def declares(self, inn_no: int, over: int) -> bool:
        """Does the manager declare now (his side batting, between overs)?"""
        with self.cond:
            key = f"{inn_no}|{over}"
            if key in self.log["declare"]:
                return True
            if not self.can_declare():
                self.declare_req = False
                return False
            if self.auto and not self.restoring and self.st is not None and self.st.clock is not None:
                keep = self.st.declare_at              # (should_declare moves the AI's own target: not ours)
                self.declare_req = self.declare_req or T.should_declare(self.st, None)
                self.st.declare_at = keep
            if self.declare_req and not self.restoring:
                self.declare_req = False
                self.log["declare"][key] = True
                return True
            return False

    def new_ball(self, inn_no: int, over: int) -> bool:
        """Does the manager take the new ball now (it is due, his side bowling)?"""
        with self.cond:
            key = f"{inn_no}|{over}"
            if key in self.log["newball"]:
                return True
            if self.auto and not self.restoring and self.st is not None:
                self.newball_req = self.newball_req or T.take_new_ball(self.st, self.bowlers)
            if self.newball_req and not self.restoring:
                self.newball_req = False
                self.log["newball"][key] = True
                return True
            return False

    def choose_toss(self) -> str:
        with self.cond:
            self.toss_mine = True
            if self.log["toss"] is None:
                self.log["toss"] = self._ask("toss", ["bat", "bowl"], "toss")
            return self.log["toss"]

    def on_toss(self, winner: str, decision: str) -> None:
        with self.cond:
            self.toss = (winner, decision)

    def choose_follow_on(self, lead: int) -> bool:
        with self.cond:
            if self.log["follow"] is None:
                self.log["follow"] = self._ask("follow_on", ["enforce", "bat"], f"lead by {lead}") == "enforce"
            return bool(self.log["follow"])

    @staticmethod
    def eligible(st, bowlers) -> list:
        """Who may bowl the next over: not the last over's bowler, quota left, stamina for another over."""
        return [b.id for b in bowlers if b.id != st.last_bowler and T._quota_left(st, b) > 0 and not spent(st, b)]

    def choose_batter(self, inn_no: int, wkts: int, options: list) -> str:
        """Who comes in at this wicket (the manager's side is batting)."""
        with self.cond:
            key = f"{inn_no}|{wkts}"
            pick = self.log["batter"].get(key)
            if pick is None and self.auto and not self.restoring:
                pick = options[0]                      # the batting order as it stands
                self.log["batter"][key] = pick
            if pick is None:
                pick = self._ask("batter", options, "wicket")
                self.log["batter"][key] = pick
            if pick not in options:
                raise ValueError("that batter is not waiting to bat")
            return pick

    # ── orders ───────────────────────────────────────────────────────────────────────────────
    def _apply_orders(self) -> None:
        """Orders in the log for deliveries up to this one, in the order they were given (a freeze keeps the levels
        set before it)."""
        L = self.log["orders"]
        while self._ix < len(L) and L[self._ix][0] <= self.pos:
            _, kind, *a = L[self._ix]
            if kind == "aggr":
                self._set_level(*a)
            elif kind == "freeze":
                self._freeze(*a)
            elif kind == "field":
                self._set_field(*a)
            elif kind == "ai":
                self.ai_aggr = a[0]
            elif kind == "farm":
                self.farm = a[0]
            self._ix += 1

    def _at(self) -> int:
        """The delivery a change made now applies from: this one, unless its orders are already applied."""
        return self.pos + 1 if self.applied == self.pos else self.pos

    def _set_level(self, pid, v, bowler) -> None:
        if bowler is None:
            self.aggr[pid] = v
        else:
            self.aggr_vs[(pid, bowler)] = v

    def is_frozen(self, pid) -> bool:
        return self.freeze_of.get(pid, self.frozen)

    def _freeze(self, on: bool, bowler, pid=None) -> None:
        """Freeze one batter (pid), or every batter (None: older saves' match-wide switch)."""
        if on and bowler is not None:                  # freezing keeps the batter's level against this bowler
            for (b, bw), v in self.aggr_vs.items():
                if bw == bowler and (pid is None or b == pid):
                    self.aggr[b] = v
        if pid is None:
            self.frozen = on
            self.freeze_of.clear()
        else:
            self.freeze_of[pid] = on

    def _aggr_control(self, st, striker, non) -> None:
        """Each batter starts where the AI would put him (on coming in) and stays there until the captain moves him,
        through every stop. Logged so a replay follows; a match saved while the AI had control ("ai" orders) hands
        it back to the captain here."""
        L = self.log["orders"]
        if self.ai_aggr:
            L.append([self.pos, "ai", False])
        for p in (striker, non):
            unset = p.id not in self.aggr and not any(k[0] == p.id for k in self.aggr_vs)
            if unset or self.ai_aggr:
                L.append([self.pos, "aggr", p.id, ai_level(st, p, non if p is striker else striker, True), None])
            elif self.auto:                            # autoplay: the AI's level, logged when it moves
                v, bw = ai_level(st, p, non if p is striker else striker, True), None if self.is_frozen(p.id) else st.bowler.id
                if self.level(p.id, st.bowler.id) != v:
                    L.append([self.pos, "aggr", p.id, v, bw])
        self._apply_orders()

    def _auto_field(self, st, bowler, striker, non) -> None:
        """Autoplay, his side bowling: the field the AI captain would set to this batter (orders.ai_field), logged
        when it changes."""
        n_out = O.fielders_out(st.rules, st.limited, st.inn.balls, st.over_eq)
        phase = T.lo_phase(st.fmt, st.over_eq) if st.limited else 0
        f = O.ai_field(st.fmt, bowler, striker, aggr_offset(ai_level(st, striker, non)), n_out, st.settled(striker.id), phase,
                       lambda k: O.field_allowed(k, st.rules, st.limited, st.inn.balls, st.over_eq))
        if self.field_set(bowler.id, striker.id) != f:
            self.log["orders"].append([self.pos, "field", bowler.id, f, striker.id])
            self._apply_orders()

    @staticmethod
    def _ai_bowler(st, bowlers, ok: list) -> str:
        """Autoplay: the bowler the AI captain would bowl this over (tactics.plan_over), from those who may."""
        b = T.plan_over(st, bowlers, None)
        return b.id if b.id in ok else ok[0]

    def level(self, pid, bowler, st=None, other=None) -> int:
        """A batter's aggression against this bowler: the AI's choice while it has control (or before he is set),
        else the captain's."""
        base = None if self.ai_aggr else self.aggr.get(pid)
        v = base if self.is_frozen(pid) or self.ai_aggr else self.aggr_vs.get((pid, bowler), base)
        if v is None:
            p = self.players.get(pid)
            v = ai_level(st, p, other, True) if st is not None and p is not None else 5
        return v

    def field_set(self, bowler, batter) -> str:
        """The field this bowler has to this batter: set for him, else the bowler's field for every batter."""
        return self.fields_vs.get((bowler, batter), self.fields.get(bowler, "balanced"))

    def _set_field(self, bowler, key, batter=None) -> None:
        if batter is None:                             # for every batter: drops the ones set for a single batter
            self.fields[bowler] = key
            self.fields_vs = {k: v for k, v in self.fields_vs.items() if k[0] != bowler}
        else:
            self.fields_vs[(bowler, batter)] = key

    def read_aggression(self, st, inn_no: int, batter, other=None) -> float:
        """How hard the fielding captain reckons one of the manager's batters is going (log intent), without seeing
        the slider: what he would expect of a batter like him here (ai_level), corrected by the shots he has
        actually played this innings (READ_BALLS most recent: blocks, nudges, drives, lofts, and what they brought),
        each judged against the ball it was played to, the field and how set he was then (shot.py)."""
        prior = ai_level(st, batter, other)
        faced, eye, seen = 0, 0.0, []                  # eye: his settled meter then (logged with the ball, else rebuilt)
        for e in self.balls:
            if e["inn"] == inn_no and e["batter"] == batter.id and e["legal"]:
                g = e["set"] if "set" in e else F.settled(st.fmt, eye)
                if e.get("shot") and not (e["wkt"] and (e["how"] or "").startswith("run out")):
                    n_out = O.fielders_out(st.rules, st.limited, e["over"] * st.bpo + e["ball"] - 1, e["over_eq"])
                    seen.append((e["shot"], S.read_logged(e), e.get("field") or "balanced", n_out,
                                 round(20 * g) / 20, e["runs"], e["wkt"]))
                faced += 1
                eye += 1
        seen = seen[-READ_BALLS:]
        key = (inn_no, batter.id, faced, prior)
        if key in self._reads:
            return self._reads[key]
        best, score = prior, None
        for v in range(1, 11):
            x = -0.5 * ((v - prior) / READ_PRIOR_SD) ** 2
            for shot, ball, field, n_out, g, runs, out in seen:
                x += math.log(max(1e-9, O.seen_odds(st.fmt, batter.kl, aggr_offset(v), field, n_out, g, ball, shot, runs, out)))
            if score is None or x > score:
                best, score = v, x
        if len(self._reads) > 500:
            self._reads.clear()
        self._reads[key] = aggr_offset(best)
        return self._reads[key]

    def ai_field(self, st, inn_no: int, bowler, batter, other=None, keep: bool = True) -> str:
        """The AI captain's field for this bowler to one of the manager's batters: chosen when they first meet in an
        over, against how hard he reads the batter to be going (read_aggression: never the slider itself), and kept
        for the rest of the over. Only the engine keeps it (keep): the page's look must not fix it earlier than a
        replay would."""
        key = (inn_no, st.over, bowler.id, batter.id)
        if key in self.ai_fields:
            return self.ai_fields[key]
        n_out = O.fielders_out(st.rules, st.limited, st.inn.balls, st.over_eq)
        g = st.settled(batter.id)
        a = self.read_aggression(st, inn_no, batter, other)
        phase = T.lo_phase(st.fmt, st.over_eq) if st.limited else 0
        f = O.ai_field(st.fmt, bowler, batter, a, n_out, g, phase,
                       lambda k: O.field_allowed(k, st.rules, st.limited, st.inn.balls, st.over_eq))
        if keep:
            self.ai_fields[key] = f
        return f

    def field_now(self, st, bowler, batter=None) -> str:
        """The field set for this bowler to this batter, if the restrictions allow it now (else the balanced field)."""
        key = self.field_set(bowler.id, batter)
        if O.field_allowed(key, st.rules, st.limited, st.inn.balls, st.over_eq):
            return "balanced"
        return key

    def set_aggr(self, pid: str, v: int) -> None:
        with self.cond:
            v = max(1, min(10, int(v)))
            bw = None if self.is_frozen(pid) else self.bowler
            self._set_level(pid, v, bw)
            self.log["orders"].append([self._at(), "aggr", pid, v, bw])
            self.cond.notify_all()

    def set_freeze(self, on: bool, pid: str | None = None) -> None:
        """Freeze or unfreeze one batter's aggression (None: every batter)."""
        with self.cond:
            self._freeze(bool(on), self.bowler, pid)
            self.log["orders"].append([self._at(), "freeze", bool(on), self.bowler, pid])
            self.cond.notify_all()

    def set_farm(self, pid: str | None) -> None:
        """His set batter keeps the strike with the tail (None: they bat normally)."""
        with self.cond:
            if pid is not None and (self.bat_team != self.team or pid not in self.at_crease):
                raise ValueError("only one of your batters at the crease can keep the strike")
            self.farm = pid
            self.log["orders"].append([self._at(), "farm", pid])
            self.cond.notify_all()

    def set_field(self, bowler: str, key: str, batter: str | None = None) -> None:
        with self.cond:
            if key not in O.FIELDS:
                raise ValueError("unknown field")
            if self.bowl_team != self.team or bowler not in {b.id for b in self.bowlers}:
                raise ValueError("you can only set the field for your own bowlers")
            self._set_field(bowler, key, batter)
            self.log["orders"].append([self._at(), "field", bowler, key, batter])
            self.cond.notify_all()

    # ── the page's commands ──────────────────────────────────────────────────────────────────
    def command(self, cmd: str) -> None:
        with self.cond:
            if cmd == "continue":
                self.hub = None
                self.idle = False                      # until the match stops again: settle() waits for that
            elif self.hub is not None and cmd in ("ball", "over", "sim", "auto"):
                raise ValueError("play resumes from the match centre")
            elif cmd == "auto":                        # autoplay: an over with the AI making his calls
                self.auto, self.mode = True, "over"
                self._auto_answer()
            elif cmd in ("ball", "over", "sim", "pause"):
                self.auto, self.mode = False, cmd
            elif cmd == "declare":
                if not self.can_declare():
                    raise ValueError("you can only declare while your side is batting in a multi-day match, "
                                     "not in the 4th innings or while still behind in the 3rd")
                self.declare_req = not self.declare_req
            elif cmd == "newball":
                if not (self.new_ball_due and self.bowl_team == self.team):
                    raise ValueError("the new ball is not due yet")
                self.newball_req = not self.newball_req
            self.cond.notify_all()

    def _auto_answer(self) -> None:
        """Autoplay switched on while a bowler or batter is asked for: the AI answers."""
        q = self.waiting
        if q is None or q["kind"] not in ("bowler", "batter"):
            return
        opts = q["options"]
        if q["kind"] == "batter":
            pick = opts[0]
        else:
            pick = self._ai_bowler(self.st, self.bowlers, opts) if self.st is not None else opts[0]
        self.answer, self.waiting, self.idle = pick, None, False

    def settle(self, timeout: float = 3.0) -> None:
        """Waits (briefly) until the match stops for the page again: after "next ball" or "end of over" the page
        gets the ball just bowled in its reply instead of at its next poll."""
        end = time.time() + timeout
        with self.cond:
            self.cond.wait_for(lambda: self.done or self.error or self.hub is not None
                               or (self.idle and self.mode in ("pause", "ball_done")) or self.waiting is not None
                               or time.time() >= end, timeout)

    def _next_slot(self) -> tuple:
        """(innings, over) of the first over still without a bowler: the one about to start while between overs."""
        if self.between:
            return self.upcoming
        inn, over, _ = self.last_chosen
        nxt = over + 1 if inn == self.cur["inn"] and over >= self.cur["over"] else self.cur["over"] + 1
        return self.cur["inn"], nxt

    def pick(self, kind: str, pid: str) -> int | None:
        """A bowler or batter chosen on the page: the answer to the open question, or (bowler) the next over's man.
        -> the over a queued bowler will bowl (0-based), else None."""
        with self.cond:
            if self.waiting and self.waiting["kind"] == kind:
                if pid not in self.waiting["options"]:
                    raise ValueError("not one of the options")
                self.answer, self.waiting = pid, None
                self.idle = False                      # the reply waits for the match to take the answer in
                self.cond.notify_all()
                return None
            if kind == "bowler" and self.st is not None and self.bowl_team == self.team:
                if pid not in self.eligible_next():
                    raise ValueError("he cannot bowl the next over")
                inn, over = self._next_slot()
                self.log["bowler"][f"{inn}|{over}"] = pid
                self.cond.notify_all()
                return over
            raise ValueError("there is nothing to choose now")

    def next_bowler(self):
        """Who bowls the next over if nothing changes (queued change, else the bowler at that end), or None."""
        inn, over = self._next_slot()
        return self.log["bowler"].get(f"{inn}|{over}") or self.over_bowler.get(f"{inn}|{over - 2}")

    def eligible_next(self) -> list:
        """Bowlers who could take the next open over (the Change bowler list): not whoever bowls the over before it."""
        st = self.st
        if st is None:
            return []
        if self.between:
            before = st.last_bowler
        else:
            inn, over, who = self.last_chosen
            before = who if inn == self.cur["inn"] and over >= self.cur["over"] else self.bowler
        return [b.id for b in self.bowlers if b.id != before and T._quota_left(st, b) > 0 and not spent(st, b)]

    def abort(self) -> None:
        with self.cond:
            self.aborted = True
            self.cond.notify_all()

    # ── what the page shows ──────────────────────────────────────────────────────────────────
    def _faced(self, pid) -> str | None:
        """The field the AI has set to one of the manager's batters, against the bowler on now."""
        st, bw = self.st, self.players.get(self.bowler)
        if st is None or bw is None or pid not in self.players:
            return None
        other = next((self.players[x] for x in self.at_crease if x != pid and x in self.players), None)
        return self.ai_field(st, self.cur["inn"], bw, self.players[pid], other, keep=False)

    def _threat(self, pid) -> float | None:
        """How dangerous the bowler on (or about to bowl) is to this batter now, as the batting side reads him
        (tactics.threat: his quality in these conditions, less his tiredness, his rhythm against the batter's read)."""
        on = self.next_bowler() if self.between and self.bowl_team == self.team else self.bowler
        st, bw, p = self.st, self.players.get(on), self.players.get(pid)
        if st is None or bw is None or p is None or bw not in st.inn.bowlers:
            return None
        return T.threat(st, bw, p)

    def _projections(self, pid, field, thr) -> list:
        """His strike rate, balls per dismissal and average at aggression 1..10 on this very ball, on average
        (orders.ball_now): his skills, confidence and tiredness now, against the field he faces, the circle and the
        bowler on as he is now (cached while those stay the same)."""
        st, p = self.st, self.players[pid]
        n_out = O.fielders_out(st.rules, st.limited, st.inn.balls, st.over_eq)
        g, bf, thr = round(st.settled(pid), 2), round(st.bfat.get(pid, 0.0), 3), round(thr or 0.0, 2)
        key = (pid, g, bf, field or "balanced", n_out, thr)
        if key not in self.proj:
            if len(self.proj) > 200:
                self.proj.clear()
            self.proj[key] = [O.ball_now(p, st.fmt, aggr_offset(v), field or "balanced", n_out, g, bf, thr)
                              for v in range(1, 11)]
        return self.proj[key]

    def _ball_state(self) -> dict | None:
        """The ball in use at the end the next ball comes from (an ODI has one at each end): its condition h
        (1 = new, flow.py), how it compares with the innings' average ball, its age, and whether it reverses."""
        st = self.st
        if st is None:
            return None
        two = st.limited and st.fmt == "odi"
        end = st.end(self.upcoming[1] if self.between else None)
        h = st.balls_h[end]
        age = st.ball_age / 6 / (2 if two else 1)
        return dict(h=round(h, 3), mean=round(F.h_profile(st.fmt)[1], 3), overs=round(age, 1), two=two,
                    other=round(st.balls_h[1 - end], 3) if two else None, reverse=not st.limited and h <= F.REVERSE_H,
                    multi=not st.limited)

    def _field_options(self, bid) -> dict:
        """Fields for this bowler now: allowed or why not, how well each suits him, and what it projects to (his
        stamina now, the over of his spell he is in or would start, what his attributes do at this stage)."""
        st, p = self.st, self.players[bid]
        tire = math.exp(T.FAT_CENTRE.get(st.fmt, {}).get("spin" if p.spin else "pace", 0.0) - shown_fatigue(st, p))
        k = st.spell.get(bid, 1) if bid == self.bowler and not self.between else st.next_spell_over(p)
        n_out = O.fielders_out(st.rules, st.limited, st.inn.balls, st.over_eq)
        c = st.ctx()
        sp = self.players.get(self.striker) if self.striker else None   # the side his spin turns to is the striker's
        out = []
        for key in O.FIELD_ORDER:
            name, desc = O.FIELDS[key]
            syn = O.synergy(p, key, sp)
            out.append(dict(key=key, name=name, desc=desc, why_not=O.field_allowed(key, st.rules, st.limited, st.inn.balls, st.over_eq),
                            fit="good" if syn > 0.25 else "poor" if syn < -0.25 else None,
                            proj=O.bowler_projection(p, st.fmt, key, n_out, tire, k, c, sp)))
        bat = self.striker
        return dict(bowler=bid, batter=bat, set=self.field_set(bid, bat), set_all=self.fields.get(bid, "balanced"),
                    own=(bid, bat) in self.fields_vs, now=self.field_now(st, p, bat), options=out)

    def snapshot(self) -> dict:
        with self.cond:
            st = self.st
            mine_bowl, mine_bat = self.bowl_team == self.team, self.bat_team == self.team
            nb = self.next_bowler() if mine_bowl else None
            levels = {x: self.level(x, self.bowler, st) for x in self.at_crease}
            faced = {x: self._faced(x) for x in self.at_crease} if mine_bat and st else {}
            threat = {x: self._threat(x) for x in self.at_crease} if st else {}
            proj = {x: self._projections(x, faced.get(x), threat.get(x)) for x in self.at_crease if x in self.players}                 if mine_bat and st else {}
            settled = {x: round(st.settled(x), 3) for x in self.at_crease} if st else {}
            tempo = {x: round(5 + best_gear(self.players[x].kl, st.fmt) / AGGR_STEP, 1) for x in self.at_crease if x in self.players} if st else {}
            field_for = (nb if self.between else self.bowler) if mine_bowl else None
            fields = self._field_options(field_for) if field_for and st and field_for in self.players else None
            stam = {}
            if st is not None:
                for p in st.inn.bowlers:
                    stam[p.id] = dict(pct=stamina(st, p), spent=spent(st, p) if mine_bowl else False)
            return dict(team=self.team, mode=self.mode, auto=self.auto, waiting=self.waiting and dict(self.waiting),
                        cards={k: v for k, v in self.cards.items()}, this_over=list(self.this_over),
                        last_over=list(self.last_over), cur=dict(self.cur),
                        between=self.between, upcoming=list(self.upcoming),
                        bat_team=self.bat_team, bowl_team=self.bowl_team, at_crease=list(self.at_crease),
                        striker=self.striker, bowler=self.bowler, target=self.target, aggr=levels, frozen=self.frozen,
                        frozen_of={x: self.is_frozen(x) for x in self.at_crease},
                        proj=proj, faced=faced, fields=fields, stamina=stam, settled=settled, tempo=tempo, threat=threat,
                        farm=self.farm if mine_bat and self.farm in self.at_crease else None, ball=self._ball_state(),
                        n_out=O.fielders_out(st.rules, st.limited, st.inn.balls, st.over_eq) if st is not None else None,
                        bowlers=[b.id for b in self.bowlers], eligible_next=self.eligible_next() if mine_bowl else [],
                        next_bowler=nb, hub=self.hub and dict(self.hub), pitch=self.pitch, weather=self.weather,
                        restoring=self.restoring, done=self.done, error=self.error, result=self.result, pos=self.pos,
                        multi=self.multi, clock=self.clock and dict(self.clock), toss=self.toss and list(self.toss),
                        declare_req=self.declare_req, can_declare=self.can_declare(), newball_req=self.newball_req, new_ball_due=self.new_ball_due,
                        ball_age=self.ball_age, break_label=self.break_label, day_balls=DAY, session_balls=SESSION,
                        rain_notes=list(self.rain_notes),
                        bpo=st.bpo if st is not None else (self.rules or {}).get("balls_per_over", 6),
                        limit=st.limit if st is not None else (self.rules or {}).get("balls_per_innings"))

    # ── running ──────────────────────────────────────────────────────────────────────────────
    def start(self, play, finish) -> None:
        """play(live, sink) -> result runs the match; finish(result) records it. Both run in the match thread."""
        def run():
            try:
                res = play(self, _Sink(self))
                with self.cond:
                    self.result = dict(winner=res["winner"], margin=res["margin"], type=res["type"])
                finish(res)
                with self.cond:
                    self.done = True
                    self.cond.notify_all()
            except Aborted:
                pass
            except Exception as e:                   # surfaced to the page rather than lost in a thread
                import traceback
                traceback.print_exc()
                with self.cond:
                    self.error = f"{type(e).__name__}: {e}"
                    self.cond.notify_all()
        self.thread = threading.Thread(target=run, daemon=True, name="captain-match")
        self.thread.start()
