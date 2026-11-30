"""
Procedural Future Tours Programme (FTP) for one 4-year cycle, modelled on the ICC process.

Phases (each constrains the next):
  R  The real calendar (engine/ftp/real.py), when given for the first cycle: its series and ICC events are
     placed as they are, and every full member is kept clear of anything else until its period ends (associates,
     whose series it does not list, only until the game starts).
  0  ICC anchors: World Cups and their qualifiers, T20 World Cups and their regional qualifiers, Champions
     Trophy, WTC final, Olympics. Hard reservations block the participants (plus buffer weeks); soft ones only
     lower scores. Who is blocked comes from the rankings (engine/rankings.py, engine/icc.py): every side with
     status in the format for a World Cup, the hosts and the best ranked for top6 / top8 (two spare), and for a
     qualifier the sides outside the event's likely direct places (two spare); a full member busy then is left out
     of a qualifier (it keeps a direct place).
  0b Franchise league windows: each edition shifted (within flex weeks) off ICC events that take
     its players. Boards then avoid the windows according to their policies.
  1  Iconic series (Ashes, Border-Gavaskar, ...), hosts alternating from the last edition,
     one edition per part of the cycle, best-scoring slot.
  1b The associates' pathway (engine/ftp/pathway.py): World Cup League 2 and Challenge League rounds (tri-series),
     spread evenly over the cycle after its World Cup Qualifier.
  2  All other bilaterals, best score first (lazy priority queue: a pair's candidate is
     recomputed only when one of its boards has changed since it was scored). Test tours and
     white-ball tours are counted separately, so a pair can meet in a Test tour and a separate
     white-ball tour (or one combined tour).
  3  Tri-series in the gaps (more of them when the structural ODI rule is active).
  4  Workload pass: where a board has too many busy weeks in a rolling window, the
     lowest-scoring non-iconic tour in it is shortened or dropped.
  5  Publish: concrete match dates, series order, venues.

Durations come from match lengths: a series of n matches lasts n x match_days + (n - 1) x
days_between_matches; series on one tour are series_gap_days apart; a tour takes ceil(days / 7) weeks.

Phase 2 score for "home h hosts away a with template (tests, odis, t20is) starting week s":
  value(format mix, popularity, series length, format need) x commercial(h, a) x strength
  x rivalry x affinity x home/away balance x reciprocity(last cycle) x WTC need x Test-summer quota
  x workload room(h) x (a) x repeat / combined-tour factors x season fit at h's venue
  x league-window factor(h) x (a) x soft reservations / weeks^k
Every term is data-driven (world.ftp_config) and listed in the debug log.
Deterministic for a given world, config and rng.
"""
from __future__ import annotations

import heapq
import itertools
import math
from dataclasses import dataclass, field

from .. import leagues as LG
from ..dates import DPW, d_abs, day_of
from .config import season_fit, week_set
from . import pathway as PW
from .strength import board_strength, top_players

WPY = 52
SERIES = (("tests", "test"), ("odis", "odi"), ("t20is", "t20"))
SPARE = 2               # sides blocked beyond the likely field of a top6 / top8 event or a qualifier


@dataclass
class Cand:
    score: float
    teams: tuple                     # host first
    tpl: tuple                       # (tests, odis, t20is); tri-series: ()
    start: int
    weeks: int
    parts: dict = field(default_factory=dict)
    kind: str = "bilateral"
    name: str | None = None
    iconic: str | None = None
    fmt: str | None = None           # tri-series format
    fixed: list | None = None        # real series: published series list with its own match dates
    pathway: str | None = None       # a World Cup League 2 / Challenge League round


def _shape(cfg: dict) -> dict:
    """The format and size an edition is placed with (it keeps them if the ICC changes the event later)."""
    return {k: cfg[k] for k in ("stages", "teams") if k in cfg}


def _bits(lo: int, hi: int) -> int:
    return ((1 << (hi - lo)) - 1) << lo if hi > lo else 0


def layout_parts(S: dict, n_of: dict) -> tuple[list[tuple], int]:
    """A tour's series in order: [(format, matches, first day offset, match day offsets)], total days."""
    parts, day = [], 0
    for f in S["combined_order"]:
        n = n_of.get(f)
        if not n:
            continue
        if parts:
            day += S["series_gap_days"]
        step = S["match_days"][f] + S["days_between_matches"][f]
        offs = [day + i * step for i in range(n)]
        parts.append((f, n, day, offs))
        day = offs[-1] + S["match_days"][f]
    return parts, day


def tour_kinds(tpl) -> list[str]:
    """'test' and / or 'wb' (white-ball) parts of a template."""
    return (["test"] if tpl[0] else []) + (["wb"] if tpl[1] or tpl[2] else [])


class Planner:
    def __init__(self, world, start: int, rng, mods: dict, effects: dict, previous: dict | None, real: dict | None = None):
        cfg = world.ftp_config
        self.world, self.cfg, self.S, self.rng, self.mods, self.effects = world, cfg, cfg["settings"], rng, mods, effects
        S, B = self.S, cfg["boards"]
        self.start, self.years = start, S["cycle_years"]
        self.W = WPY * self.years
        self.boards = [b for b in B if b in world.teams]
        self.B = B
        self.G = dict(world.popularity["global"])
        self.pref = {b: dict(world.popularity.get("boards", {}).get(b, B[b]["format_pref"])) for b in self.boards}
        self.bias = {b: mods["format_bias"].get(b, {}) for b in self.boards}
        self.strength = {b: {f: board_strength(world, b, f) for f in ("test", "odi", "t20")} for b in self.boards}
        self.formats = {b: set(B[b].get("formats", ("test", "odi", "t20"))) for b in self.boards}
        tile = lambda week_values: [week_values[w % WPY] for w in range(self.W)]  # noqa: E731
        self.fit = {b: tile(season_fit(B[b]["home_seasons"], S["season_shoulder_weeks"], S["season_shoulder_fit"]))
                    for b in self.boards}
        self.summer = {b: self._summer_ids(b) for b in self.boards if B[b].get("test_summer")}
        self.summer_n: dict[str, dict] = {b: {} for b in self.summer}
        self.league = {b: [1.0] * self.W for b in self.boards}      # set after phase 0b
        self.league_share: dict = {}
        self.league_windows: dict = {}
        self.soft = {b: [1.0] * self.W for b in self.boards}
        self.occ = {b: 0 for b in self.boards}
        self.used = {b: [0] * self.years for b in self.boards}
        self.version = {b: 0 for b in self.boards}
        self.dir_count: dict[str, int] = {}                         # "h>a:test" / "h>a:wb"
        nwin = max(1, self.years // 2)
        self.wtc_n = {b: {"home": [0] * nwin, "away": [0] * nwin} for b in self.boards}
        prev_tours = (previous or {}).get("tours", [])
        self.prev_dir = {f"{t['host']}>{x}" for t in prev_tours if t["kind"] == "bilateral" for x in t["teams"][1:]}
        self.prev_tests = {f"{t['host']}>{x}" for t in prev_tours if t["kind"] == "bilateral"
                           and any(s["format"] == "test" for s in t["series"]) for x in t["teams"][1:]}
        ser = cfg["series"]
        self.rivalry = {"|".join(sorted(r["teams"])): r["bonus"] for r in ser["rivalry_bonus"]}
        self.no_bilateral = {"|".join(sorted(p["teams"])) for p in ser["political"] if p["flag"] == "no_bilateral"}
        self.no_bilateral |= set(mods["block"])
        self.no_bilateral |= set(world.ftp.get("rows", {}))       # pairs in a political row (engine/ftp/amend.py)
        self.aff = world.ftp.get("affinity", {})
        self.desired: dict = {}
        self.got = {b: {"test": 0.0, "odi": 0.0, "t20": 0.0} for b in self.boards}
        self.home_weeks = {b: 0 for b in self.boards}
        self.away_weeks = {b: 0 for b in self.boards}
        self.tours: list[Cand] = []
        self.events: list[dict] = []
        self.debug: list[dict] = []
        self.unplaced: list[dict] = []
        self._static: dict = {}
        self._layout: dict = {}
        self.real = real
        self.real_editions: set = set()           # (event id, year) taken from the real calendar
        self.real_iconic: dict = {}               # iconic id -> week indices of real editions
        self.embargo = 0                          # weeks before this index belong to the real calendar

    # ── durations ───────────────────────────────────────────────────────────
    def layout(self, tpl) -> tuple[list[tuple], int]:
        """[(format, matches, first day offset, match day offsets)], total days."""
        if tpl not in self._layout:
            self._layout[tpl] = layout_parts(self.S, {f: n for (_, f), n in zip(SERIES, tpl) if n})
        return self._layout[tpl]

    def weeks_of(self, tpl) -> int:
        return math.ceil(self.layout(tpl)[1] / DPW)

    def tri_days(self) -> int:
        T = self.S["tri_series"]
        return T["matches"] + (T["matches"] - 1) * T["days_between_matches"]

    # ── static factors ──────────────────────────────────────────────────────
    def _summer_ids(self, b: str) -> list[int]:
        """Week -> id of the home summer it belongs to (start week of the in-season run), -1 outside."""
        fit, ids = self.fit[b], [-1] * self.W
        run = -1
        for w in range(self.W):
            if fit[w] >= 1.0:
                run = w if run < 0 or fit[w - 1] < 1.0 else run
                ids[w] = run
        sh = self.S["season_shoulder_weeks"]
        for w in range(self.W):
            if ids[w] < 0 and fit[w] > 0:
                near = [ids[x] for d in range(1, sh + 1) for x in (w + d, w - d) if 0 <= x < self.W and ids[x] >= 0]
                ids[w] = near[0] if near else -1
        return ids

    def plan_leagues(self) -> None:
        """Phase 0b: league windows for every edition touching the cycle, then the board factors."""
        self.league_windows = LG.plan_windows(self.world, self.start, self.years, self.events)
        self.league, self.league_share = self._league_factors()
        for lg, rows in self.league_windows.items():
            for r in rows:
                if r["shift"]:
                    self.debug.append(dict(phase="0b", kind="league", what=f"{lg} {r['season']}", reason=r["reason"]))

    def _league_factors(self):
        """
        Per board and week. In its home league's window and the IPL window the board's flags decide:
        not allowed (hard block) or allowed with a mild penalty. In other windows the penalty is
        protect x the share of the board's top players registered there.
        """
        S, world = self.S, self.world
        comps_of: dict[str, set] = {}
        for r in world.registrations:
            if r.competition:
                comps_of.setdefault(r.player, set()).add(r.competition)
        factor = {b: [1.0] * self.W for b in self.boards}
        shares = {}
        for b in self.boards:
            top = top_players(world, b, S["league_top_players"])
            for lg, rows in self.league_windows.items():
                d = self.cfg["leagues"][lg]
                share = sum(1 for p in top if lg in comps_of.get(p, ())) / max(1, len(top))
                shares[f"{b}/{lg}"] = round(share, 2)
                if d["home_board"] == b:
                    f = 1.0 - 0.5 * d["protect"] * share if self.B[b].get("plays_during_home_league") else 0.0
                elif lg == "ipl":
                    f = 1.0 - 0.5 * d["protect"] * share if self.B[b].get("plays_during_ipl") else 0.0
                else:
                    f = max(0.3, 1.0 - d["protect"] * share)
                for r in rows:
                    for w in range(max(0, r["start"]), min(self.W, r["start"] + r["weeks"])):
                        factor[b][w] = min(factor[b][w], f)
        for b, ranges in self.mods["protect"].items():          # lobbied protected windows: hard
            if b in factor:
                mask = week_set(ranges)
                for w in range(self.W):
                    if mask[w % WPY]:
                        factor[b][w] = 0.0
        return factor, shares

    def static(self, host: str, teams: tuple, L: int) -> list[float]:
        """Per start week: season fit at host venue x league factor x soft reservations (0 = not allowed)."""
        key = (host, teams, L)
        if key in self._static:
            return self._static[key]
        S, out = self.S, [0.0] * self.W
        fit = self.fit[host]
        for s in range(self.W - L + 1):
            wk = range(s, s + L)
            f = [fit[w] for w in wk]
            if min(f) <= 0 or sum(f) / L < S["min_season_fit"]:
                continue
            v = sum(f) / L
            for b in teams:
                lf = min(self.league[b][w] for w in wk)
                if lf < S["league_hard_block"]:
                    v = 0.0
                    break
                v *= lf * min(self.soft[b][w] for w in wk)
            out[s] = v
        self._static[key] = out
        return out

    # ── scoring terms ───────────────────────────────────────────────────────
    def pop(self, teams, f: str) -> float:
        bw = self.S["popularity"]["board_weight"]
        p = (1 - bw) * self.G[f] + bw * sum(self.pref[b][f] for b in teams) / len(teams)
        return p * math.prod(self.bias[b].get(f, 1.0) for b in teams) ** (1 / len(teams))

    def value(self, teams, tpl) -> float:
        S = self.S
        return sum(n * S["match_value"][f] * self.pop(teams, f) / 100 * S["length_multiplier"][k][str(n)]
                   * sum(self.need(b, f) for b in teams) / len(teams)
                   for (k, f), n in zip(SERIES, tpl) if n)

    def set_desired_mix(self) -> None:
        """
        Desired bilateral matches per format this cycle: the board's target_matches (per 4 years)
        scaled by (current popularity / starting popularity) ^ elasticity, so a T20 boom asks for
        more T20Is. Boards without targets fall back to a weekly volume split by popularity.
        A format's value falls as the board's matches in it approach the target.
        """
        e, init = self.S["popularity_elasticity"], self.S["popularity"]["initial"]
        k = self.years / 4
        for b in self.boards:
            tm = self.B[b].get("target_matches")
            if tm:
                self.desired[b] = {f: tm[f] * k * (self.pop((b,), f) / max(1e-6, (1 - self.S["popularity"]["board_weight"])
                                   * init[f] + self.S["popularity"]["board_weight"] * self.B[b]["format_pref"][f])) ** e
                                   for f in tm}
            else:
                ww = self.S["format_week_weight"]
                room = max(0.0, self.B[b]["target_weeks"] * self.years - sum(self.used[b]))
                w = {f: ww[f] * self.pop((b,), f) for f in ww}
                tot = sum(w.values())
                self.desired[b] = {f: room * w[f] / tot / 2 for f in w}

    def need(self, b: str, f: str) -> float:
        d = self.desired.get(b, {}).get(f)
        if not d:
            return 1.0
        return max(self.S["format_need_floor"], 1.0 - self.got[b][f] / d)

    def commercial(self, h: str, a: str) -> float:
        return (self.B[h]["commercial_power"] / 100) ** 0.6 * (self.B[a]["commercial_power"] / 100) ** 0.4

    def strength_f(self, teams) -> float:
        m = sum(sum(self.strength[b].values()) / 3 for b in teams) / len(teams)
        return 1 + self.S["strength_weight"] * (m / 100 - 0.5)

    def affinity(self, h: str, a: str) -> float:
        k = "|".join(sorted((h, a)))
        return self.rivalry.get(k, 1.0) * self.aff.get(k, 1.0)

    def reciprocity(self, h: str, a: str, tpl) -> float:
        R, r = self.S["reciprocity"], 1.0
        if f"{a}>{h}" in self.prev_dir and f"{h}>{a}" not in self.prev_dir:
            r *= R["return_bonus"]
        if tpl[0] and f"{h}>{a}" in self.prev_tests:
            r *= R["repeat_penalty"]
        return r

    def wtc_f(self, h: str, a: str, tpl, win: int) -> float:
        W = self.S["wtc"]
        if not (self.B[h].get("wtc") and self.B[a].get("wtc")) or tpl[0] < W["min_tests"]:
            return 1.0
        need_h = self.wtc_n[h]["home"][win] < W["series_home"]
        need_a = self.wtc_n[a]["away"][win] < W["series_away"]
        return W["bonus"] if need_h and need_a else (1.0 if need_h or need_a else W["done_factor"])

    def summer_f(self, h: str, sid: int, tpl) -> float:
        """Test-summer boards: hosting fills each summer's quota of Test / white-ball visitors."""
        cfg = self.B[h].get("test_summer")
        if not cfg or sid < 0:
            return 1.0
        T, f = self.S["test_summer"], 1.0
        for k in tour_kinds(tpl):
            quota = cfg["test_tours"] if k == "test" else cfg["white_ball_tours"]
            f *= T["bonus"] if self.summer_n[h].get(f"{sid}:{k}", 0) < quota else T["over_quota"]
        return f

    def repeat_f(self, h: str, a: str, tpl) -> float:
        """0 if this direction already had two tours of a kind; second tours and combined tours score less."""
        f = self.S["combined_tour_factor"] if len(tour_kinds(tpl)) == 2 else 1.0
        for k in tour_kinds(tpl):
            n = self.dir_count.get(f"{h}>{a}:{k}", 0)
            if n >= self.S.get("max_tours_per_direction", 2):
                return 0.0
            f *= self.S["second_tour_factor"] ** n
        return f

    def balance(self, h: str, a: str) -> float:
        """Pushes boards towards half their bilateral weeks at home and half away."""
        k = self.S["home_away_balance"]

        def home_share(b):
            t = self.home_weeks[b] + self.away_weeks[b]
            return 0.5 if t == 0 else self.home_weeks[b] / t
        return max(0.2, 1 + k * (0.5 - home_share(h))) * max(0.2, 1 + k * (home_share(a) - 0.5))

    def workload(self, b: str, s: int, L: int) -> float:
        """Room left in the board's yearly volume; 0 if any year the tour touches would pass the cap."""
        cap = self.B[b].get("max_weeks_per_year", self.B[b]["target_weeks"] * self.S["workload_cap_factor"])
        add = [0] * self.years
        for w in range(s, s + L):
            add[w // WPY] += 1
        if any(u + x > cap for u, x in zip(self.used[b], add)):
            return 0.0
        return max(0.0, 1 - self.used[b][s // WPY] / cap) ** 0.7

    def _use(self, b: str, s: int, L: int) -> None:
        for w in range(s, s + L):
            self.used[b][w // WPY] += 1

    def free(self, teams, s: int, L: int, rest: int | None = None) -> bool:
        r = self.S["rest_weeks_between_tours"] if rest is None else rest
        m = _bits(max(0, s - r), min(self.W, s + L + r))
        return all(self.occ[b] & m == 0 for b in teams)

    def templates(self, iconic: bool = False) -> list[tuple]:
        T, out = self.S["templates"], []
        mo, mt = self.effects.get("max_odis"), self.effects.get("max_tests_non_iconic")
        for tpl in itertools.product(T["tests"], T["odis"], T["t20is"]):
            if not any(tpl) or (mo and tpl[1] > mo) or (mt and not iconic and tpl[0] > mt):
                continue
            out.append(tpl)
        return out

    # ── placement ───────────────────────────────────────────────────────────
    def place(self, c: Cand, phase: str) -> None:
        for b in c.teams:
            self.occ[b] |= _bits(c.start, c.start + c.weeks)
            self._use(b, c.start, c.weeks)
            self.version[b] += 1
        for b in c.teams:
            if c.kind == "bilateral":
                for f, n, _, offs in self.layout(c.tpl)[0]:
                    self.got[b][f] += n
            else:
                self.got[b][c.fmt] += 4 if c.pathway else 3
        h = c.teams[0]
        self.home_weeks[h] += c.weeks
        for b in c.teams[1:]:
            self.away_weeks[b] += c.weeks
        if c.kind == "bilateral":
            a = c.teams[1]
            for k in tour_kinds(c.tpl):
                self.dir_count[f"{h}>{a}:{k}"] = self.dir_count.get(f"{h}>{a}:{k}", 0) + 1
            if self.B[h].get("wtc") and self.B[a].get("wtc") and c.tpl[0] >= self.S["wtc"]["min_tests"]:
                win = min(c.start // (2 * WPY), len(self.wtc_n[h]["home"]) - 1)
                self.wtc_n[h]["home"][win] += 1
                self.wtc_n[a]["away"][win] += 1
            if h in self.summer:
                sid = self.summer[h][c.start]
                if sid >= 0:
                    for k in tour_kinds(c.tpl):
                        self.summer_n[h][f"{sid}:{k}"] = self.summer_n[h].get(f"{sid}:{k}", 0) + 1
        self.tours.append(c)
        self.debug.append(dict(phase=phase, kind=c.kind, teams=list(c.teams), tpl=list(c.tpl), start=c.start,
                               weeks=c.weeks, score=round(c.score, 4), parts={k: round(v, 3) for k, v in c.parts.items()}))

    def best_bilateral(self, h: str, a: str, tpls, window=(0, None), extra: float = 1.0, iconic: bool = False):
        lo, hi = window[0], window[1] or self.W
        if "|".join(sorted((h, a))) in self.no_bilateral:
            return None
        bal = 1.0 if iconic else self.balance(h, a)
        base = self.commercial(h, a) * self.strength_f((h, a)) * self.affinity(h, a) * bal * extra
        max_t = min(self.B[h].get("max_test_series", 5), self.B[a].get("max_test_series", 5))
        both = self.formats[h] & self.formats[a]
        tpls = [t for t in tpls if not (t[1] and "odi" not in both) and not (t[2] and "t20" not in both)]
        tpls = [t for t in tpls if t[0] <= max_t] or [(min(t[0], max_t),) + tuple(t[1:]) for t in tpls[:1]]
        tpls = [t for t in tpls if any(t)]
        if not tpls:
            return None
        summer = self.summer.get(h)
        best = None
        by_len: dict[int, list] = {}
        for tpl in tpls:
            by_len.setdefault(self.weeks_of(tpl), []).append(tpl)
        for L, group in sorted(by_len.items()):
            st = self.static(h, (h, a), L)
            buckets: dict = {}                      # (year, host summer) -> best (static value, start)
            for s in range(lo, min(hi, self.W) - L + 1):
                v = st[s]
                if v <= 0:
                    continue
                key = (s // WPY, summer[s] if summer else -1)
                if key in buckets and buckets[key][0] >= v:
                    continue
                if self.free((h, a), s, L):
                    buckets[key] = (v, s)
            for tpl in group:
                rep = 1.0 if iconic else self.repeat_f(h, a, tpl)
                if rep <= 0:
                    continue
                val, rec = self.value((h, a), tpl), (1.0 if iconic else self.reciprocity(h, a, tpl))
                for (y, sid), (v, s) in sorted(buckets.items()):
                    wl = self.workload(h, s, L) * self.workload(a, s, L)
                    if wl <= 0:
                        continue
                    wt = self.wtc_f(h, a, tpl, min(s // (2 * WPY), len(self.wtc_n[h]["home"]) - 1))
                    sm = self.summer_f(h, sid, tpl)
                    sc = base * val * rec * rep * wt * sm * wl * v / L ** self.S["week_cost_exponent"]
                    if best is None or sc > best.score:
                        best = Cand(sc, (h, a), tpl, s, L, parts=dict(
                            value=val, commercial=self.commercial(h, a), strength=self.strength_f((h, a)),
                            affinity=self.affinity(h, a), balance=bal, reciprocity=rec, repeat=rep, wtc=wt,
                            summer=sm, workload=wl, fit_league_soft=v, extra=extra, weeks=L))
        return best

    # ── phase R: the real calendar ──────────────────────────────────────────
    def phase_real(self, hist: dict) -> None:
        R = self.real
        if not R:
            return
        c0, buf = self.start * WPY * DPW, self.S["event_buffer_weeks"]
        hosts_hist = hist.setdefault("event_hosts", {})
        for e in R["events"]:
            cfg = self.cfg["events"][e["event"]]
            s, year = (e["start"] - c0) // DPW, day_of(e["start"])["season"]
            L = max(1, math.ceil((e["end"] + 1 - c0) / DPW) - s)
            hosts = e["hosts"] or cfg["hosts"][0]
            idx = next((i for i, h in enumerate(cfg["hosts"]) if set(hosts) & set(h)), None)
            if idx is not None:
                hosts_hist[e["event"]] = idx
            parts = self._participants(cfg, hosts)
            for b in parts:
                if cfg["reservation"] == "hard":
                    self.occ[b] |= _bits(max(0, s - buf), min(self.W, s + L + buf))
                    self._use(b, s, L)
                    self.version[b] += 1
                else:
                    for w in range(s, min(self.W, s + L)):
                        self.soft[b][w] = min(self.soft[b][w], self.S["soft_reservation_factor"])
            self.real_editions.add((e["event"], year))
            self.events.append(dict(id=f"{e['event']}-{year}", event=e["event"], name=cfg["name"], format=cfg["format"],
                                    hosts=hosts, participants=parts, reservation=cfg["reservation"], start=s, weeks=L,
                                    day=day_of(e["start"])["day"], real=True, **_shape(cfg)))
            self.debug.append(dict(phase="R", kind="event", what=f"{e['event']} {year}", hosts=hosts, start=s, weeks=L))
        icons = {"|".join(sorted(i["teams"])): i for i in self.cfg["series"]["iconic"]}
        md = self.S["match_days"]
        for t in R["tours"]:
            h, a = t["host"], t["away"]
            if h not in self.boards or a not in self.boards:
                continue
            by_fmt: dict = {}
            for f, d in t["matches"]:
                by_fmt.setdefault(f, []).append(d)
            series = [dict(format=f, matches=len(ds), start=day_of(ds[0]), end=day_of(ds[-1] + md[f] - 1),
                           match_dates=[dict(date=day_of(d), days=md[f]) for d in ds]) for f, ds in by_fmt.items()]
            first, last = t["matches"][0][1], max(d + md[f] for f, d in t["matches"])
            s = (first - c0) // DPW
            L = max(1, math.ceil((last - c0) / DPW) - s)
            tpl = tuple(len(by_fmt.get(f, [])) for _, f in SERIES)
            icon = icons.get("|".join(sorted((h, a))))
            iconic = icon["id"] if icon and tpl[0] >= 3 else None
            if iconic:
                self.real_iconic.setdefault(iconic, []).append(s)
                hist.setdefault("iconic_last_host", {})[iconic] = h
            self.place(Cand(0.0, (h, a), tpl, s, L, kind="bilateral", name=t["name"], iconic=iconic, fixed=series), "R")
        U = self.embargo = min(self.W, math.ceil((R["until"] - c0) / DPW))
        now = max(0, (self.world.date.season - self.start) * WPY + self.world.date.week - 1)
        for b in self.boards:
            self.occ[b] |= _bits(0, now if self.B[b].get("associate") else U)
        for name in R.get("skipped", []):
            self.unplaced.append(dict(phase="R", what=name, reason="real series with a side the game does not have"))

    # ── phase 0: ICC events ─────────────────────────────────────────────────
    def phase0_events(self, hist: dict) -> None:
        S, rng = self.S, self.rng
        buf = S["event_buffer_weeks"]
        hosts_hist = hist.setdefault("event_hosts", {})
        for eid, e in self.cfg["events"].items():
            if not e.get("active", True):
                continue
            for y in range(self.start, self.start + self.years):
                if y < e["first"] or (y - e["first"]) % e["every"] or (eid, y) in self.real_editions \
                        or (y - self.start + 1) * WPY <= self.embargo:
                    continue
                n_h = len(e["hosts"])
                idx = (hosts_hist.get(eid, -1) + 1) % n_h
                if n_h > 1 and rng.random() < 0.15:          # light variation in the rotation
                    idx = (idx + 1) % n_h
                want = self.mods.get("host", {}).pop(eid, None)    # a successful hosting lobby
                if want:
                    idx = next((i for i, h in enumerate(e["hosts"]) if want in h), idx)
                hosts_hist[eid] = idx
                hosts = e["hosts"][idx] if not want or want in e["hosts"][idx] else [want]
                if "venue_seasons" in e:
                    fit = season_fit(e["venue_seasons"], 0, 0.0)
                else:
                    fits = [season_fit(self.B[h]["home_seasons"], 0, 0.0) for h in hosts if h in self.B]
                    fit = [max(f[w] for f in fits) for w in range(WPY)] if fits else [1.0] * WPY
                parts = self._participants(e, hosts)
                L, y0 = e["weeks"], (y - self.start) * WPY
                best = None
                for woy in range(WPY):
                    s = y0 + woy
                    if s + L > self.W:
                        break
                    f = sum(fit[(s + i) % WPY] for i in range(L)) / L
                    if f <= 0:
                        continue
                    dist = min(abs(woy + 1 - e["preferred_week"]), WPY - abs(woy + 1 - e["preferred_week"]))
                    sc = f - 0.01 * dist + 0.005 * rng.random()
                    busy = [b for b in parts if self.occ[b] & _bits(max(0, s - buf), min(self.W, s + L + buf))]
                    if e["participants"] == "pathway":          # a busy full member keeps a direct place instead
                        busy = [b for b in busy if self.B[b].get("associate")]
                    ok = e["reservation"] == "soft" or not busy
                    if ok and (best is None or sc > best[0]):
                        best = (sc, s)
                if best is None:
                    self.unplaced.append(dict(phase="0", what=f"{eid} {y}", reason="no free window in host season"))
                    continue
                s = best[1]
                if e["participants"] == "pathway":
                    parts = [b for b in parts if not self.occ[b] & _bits(max(0, s - buf), min(self.W, s + L + buf))]
                for b in parts:
                    if e["reservation"] == "hard":
                        self.occ[b] |= _bits(max(0, s - buf), min(self.W, s + L + buf))
                        self._use(b, s, L)
                        self.version[b] += 1
                    else:
                        for w in range(s, s + L):
                            self.soft[b][w] = min(self.soft[b][w], S["soft_reservation_factor"])
                self.events.append(dict(id=f"{eid}-{y}", event=eid, name=e["name"], format=e["format"], hosts=hosts,
                                        participants=parts, reservation=e["reservation"], start=s, weeks=L,
                                        **_shape(e)))
                self.debug.append(dict(phase="0", kind="event", what=f"{eid} {y}", hosts=hosts, start=s, weeks=L))

    def _participants(self, e: dict, hosts) -> list[str]:
        """The sides an edition blocks: see the module doc (engine/icc.py decides the field among them)."""
        from .. import rankings as RK
        p, fmt = e["participants"], e["format"]
        pool = [b for b in self.boards if fmt in self.formats[b]]
        if p == "all":
            return pool
        if p == "wtc":
            return [b for b in pool if self.B[b].get("wtc")]
        ranked = RK.order(self.world, fmt, pool)
        if p == "pathway":
            D = self.cfg["events"][e["qualifies_for"]].get("direct", {})
            sure = max(0, (D.get("ranked_to") or D.get("ranked", 0) + 2) - SPARE)
            return [b for b in ranked[sure:]]
        n = int(p[3:]) + SPARE
        out = [h for h in hosts if h in pool]
        return out + [b for b in ranked if b not in out][:max(0, n - len(out))]

    # ── phase 1: iconic series ──────────────────────────────────────────────
    def phase1_iconic(self, hist: dict) -> None:
        last = hist.setdefault("iconic_last_host", {})
        icons = [s for s in self.cfg["series"]["iconic"] if all(t in self.boards for t in s["teams"])]
        icons.sort(key=lambda s: (-s["bonus"] * self.commercial(*s["teams"]), s["id"]))
        for i in range(max((s["per_cycle"] for s in icons), default=0)):
            for s in icons:
                n = s["per_cycle"]
                if i >= n:
                    continue
                t1, t2 = s["teams"]
                prev = last.get(s["id"], s["last_host"])
                h = t2 if prev == t1 else t1
                a = t1 if h == t2 else t2
                mo = self.effects.get("max_odis")
                tpl = (s["tests"], min(s["odis"], mo) if mo else s["odis"], s["t20is"])
                seg = (i * self.W // n, (i + 1) * self.W // n)
                if seg[0] < self.embargo or any(seg[0] <= w < seg[1] for w in self.real_iconic.get(s["id"], [])):
                    continue
                c = None
                for t in (tpl, (s["tests"], 0, 0)):
                    c = self.best_bilateral(h, a, [t], window=seg, extra=s["bonus"], iconic=True)
                    if c:
                        break
                if c is None:
                    self.unplaced.append(dict(phase="1", what=f"{s['name']} in {h} (edition {i + 1})",
                                              reason="no slot in host season clear of ICC events and league windows"))
                    continue
                c.kind, c.name, c.iconic = "bilateral", s["name"], s["id"]
                self.place(c, "1")
                last[s["id"]] = h

    # ── phase 1b: the associates' pathway ───────────────────────────────────
    def pathway_window(self) -> tuple[int, int]:
        """Weeks [lo, hi) the cycle's pathway rounds go in: after its World Cup Qualifier (and the real calendar)."""
        T = self.S.get("pathway") or {}
        now = max(0, (self.world.date.season - self.start) * WPY + self.world.date.week - 1)
        lo = max(self.embargo, now)
        feeds = {T[k].get("feeds") for k in PW.LEAGUES if k in T}
        for e in self.events:
            if e["event"] in feeds:
                lo = max(lo, e["start"] + e["weeks"] + self.S["rest_weeks_between_tours"])
        return lo, self.W

    def phase_pathway(self) -> None:
        T = self.S.get("pathway")
        if not T:
            return
        lo, hi = self.pathway_window()
        for lid in PW.LEAGUES:
            if lid not in T:
                continue
            teams = [b for b in PW.members(self.world, lid) if b in self.boards]
            rounds = PW.draw_rounds(teams, PW.rounds_wanted(self.world, lid, teams))
            hosted = {b: 0 for b in teams}
            for i, trio in enumerate(rounds):
                L = math.ceil(PW.round_days(self.world, trio) / DPW)
                target = lo + (i + 0.5) * (hi - lo) / len(rounds)
                best = None
                for h in sorted(trio, key=lambda b: (hosted[b], b)):
                    st = self.static(h, trio, L)
                    for s in range(lo, hi - L + 1):
                        if st[s] <= 0 or not self.free(trio, s, L) or any(self.workload(b, s, L) <= 0 for b in trio):
                            continue
                        key = (abs(s - target) - 2 * (hosted[h] == min(hosted[b] for b in trio)), s)
                        if best is None or key < best[0]:
                            best = (key, h, s)
                if best is None:
                    self.unplaced.append(dict(phase="1b", what=f"{T[lid]['name']} round {i + 1}",
                                              reason="no free weeks in a host's season"))
                    continue
                _, h, s = best
                hosted[h] += 1
                self.place(Cand(0.0, (h,) + tuple(b for b in trio if b != h), (), s, L, kind="tri_series", fmt=T[lid]["format"],
                                name=str(i + 1), pathway=lid), "1b")

    # ── phase 2: bilaterals ─────────────────────────────────────────────────
    def phase2_bilaterals(self) -> None:
        tpls, heap, seq = self.templates(), [], itertools.count()
        minimum = self.S["min_score"]

        def push(h, a):
            req = self.mods["request"].get(f"{h}>{a}")
            fresh_req = req and all(self.dir_count.get(f"{h}>{a}:{k}", 0) == 0 for k in tour_kinds(req))
            c = self.best_bilateral(h, a, [tuple(req)] if fresh_req else tpls,
                                    extra=self.S["lobby"]["request_bonus"] if fresh_req else 1.0)
            if c and c.score >= minimum:
                heapq.heappush(heap, (-c.score, next(seq), h, a, self.version[h], self.version[a], c))

        for h in self.boards:
            for a in self.boards:
                if h != a:
                    push(h, a)
        while heap:
            _, _, h, a, vh, va, c = heapq.heappop(heap)
            if vh != self.version[h] or va != self.version[a]:
                push(h, a)
                continue
            self.place(c, "2")
            push(h, a)

    # ── phase 3: tri-series ─────────────────────────────────────────────────
    def phase3_tri_series(self) -> None:
        T, S = self.S["tri_series"], self.S
        n = T["base_max_per_cycle"] + self.effects.get("tri_series_extra", 0)
        fmt = "odi" if "odi_decline" in self.effects.get("active", []) else max(("odi", "t20"), key=lambda f: self.G[f])
        L = math.ceil(self.tri_days() / DPW)
        for _ in range(n):
            best = None
            for trio in itertools.combinations([b for b in self.boards if fmt in self.formats[b]], 3):
                if any("|".join(sorted(p)) in self.no_bilateral for p in itertools.combinations(trio, 2)):
                    continue
                val = T["matches"] * S["match_value"][fmt] * self.pop(trio, fmt) / 100
                comm = sum(self.commercial(x, y) for x, y in itertools.combinations(trio, 2)) / 3
                for host in trio:
                    st = self.static(host, trio, L)
                    for s in range(self.W - L + 1):
                        if st[s] <= 0 or not self.free(trio, s, L):
                            continue
                        wl = math.prod(self.workload(b, s, L) for b in trio)
                        sc = val * comm * self.strength_f(trio) * wl * st[s] / L ** S["week_cost_exponent"]
                        if sc > 0 and (best is None or sc > best.score):
                            best = Cand(sc, (host,) + tuple(b for b in trio if b != host), (), s, L,
                                        parts=dict(value=val, commercial=comm, workload=wl, fit_league_soft=st[s]),
                                        kind="tri_series", fmt=fmt)
            if best is None or best.score < S["min_score"]:
                break
            self.place(best, "3")

    # ── phase 4: workload ───────────────────────────────────────────────────
    def phase4_workload(self) -> None:
        S = self.S
        win, cap = S["workload_window"], S["max_weeks_in_window"]
        accepted: set = set()          # (board, window start) made only of ICC / iconic content
        for _ in range(500):
            busy = {b: [0] * self.W for b in self.boards}
            for t in self.tours:
                for b in t.teams:
                    for w in range(t.start, min(self.W, t.start + t.weeks)):
                        busy[b][w] = 1
            for e in self.events:
                if e["reservation"] == "hard":
                    for b in e["participants"]:
                        for w in range(e["start"], e["start"] + e["weeks"]):
                            busy[b][w] = 1
            hit = None
            for b in self.boards:
                run = sum(busy[b][:win])
                for s in range(self.W - win + 1):
                    if s:
                        run += busy[b][s + win - 1] - busy[b][s - 1]
                    if run > cap and (b, s) not in accepted:
                        hit = (b, s)
                        break
                if hit:
                    break
            if hit is None:
                return
            b, s = hit
            cands = [t for t in self.tours if b in t.teams and t.iconic is None and t.fixed is None and t.pathway is None
                     and t.start < s + win
                     and t.start + t.weeks > s]
            if not cands:
                if not any(u["what"].startswith(f"{b} overloaded") and abs(u["start"] - s) < win for u in self.unplaced
                           if u["phase"] == "4"):
                    self.unplaced.append(dict(phase="4", what=f"{b} overloaded from {self.date(s)['season']} "
                                              f"wk {self.date(s)['week']}", start=s,
                                              reason="window holds only ICC events / iconic series; left as is"))
                accepted.add((b, s))
                continue
            t = min(cands, key=lambda c: c.score)
            self._shorten(t, b)

    def _shorten(self, t: Cand, b: str) -> None:
        if t.kind == "tri_series":
            self.tours.remove(t)
            self.debug.append(dict(phase="4", kind="drop", teams=list(t.teams), start=t.start, reason=f"{b} workload"))
            return
        tests, odis, t20is = t.tpl
        options = [(tests, odis, 0), (tests, 0, t20is), (min(tests, 3), odis, t20is), (min(tests, 2), odis, t20is)]
        for o in options:
            if o != t.tpl and any(o):
                self.debug.append(dict(phase="4", kind="shorten", teams=list(t.teams), start=t.start,
                                       before=list(t.tpl), after=list(o), reason=f"{b} workload"))
                t.tpl, t.weeks = o, self.weeks_of(o)
                return
        self.tours.remove(t)
        self.debug.append(dict(phase="4", kind="drop", teams=list(t.teams), start=t.start, reason=f"{b} workload"))

    # ── phase 5: publish ────────────────────────────────────────────────────
    def date(self, idx: int) -> dict:
        return {"season": self.start + idx // WPY, "week": idx % WPY + 1}

    def day(self, week_idx: int, offset: int) -> dict:
        d = week_idx * DPW + offset
        w, dow = divmod(d, DPW)
        return dict(self.date(w), day=dow + 1)

    def publish(self) -> tuple[list[dict], list[dict], dict]:
        name = lambda b: self.world.teams[b].name  # noqa: E731
        tours = []
        for n, t in enumerate(sorted(self.tours, key=lambda c: (c.start, c.teams))):
            host = t.teams[0]
            series = []
            if t.pathway:
                T = self.S["pathway"]
                pairs = PW.round_matches(t.teams)
                offs = [i * (1 + T.get("days_between_matches", 1)) for i in range(len(pairs))]
                series.append(dict(format=t.fmt, matches=len(pairs), start=self.day(t.start, 0), end=self.day(t.start, offs[-1]),
                                   match_dates=[dict(date=self.day(t.start, o), home=host, teams=list(p)) for o, p in zip(offs, pairs)]))
                title = f"{T[t.pathway]['name']}, round {t.name} in {self.B[host]['venue']}"
                days = offs[-1] + 1
            elif t.kind == "tri_series":
                T = self.S["tri_series"]
                fmt_name = {"odi": "ODI", "t20": "T20I"}[t.fmt]
                pairs = list(itertools.combinations(t.teams, 2))
                offs = [i * (1 + T["days_between_matches"]) for i in range(T["matches"])]
                matches = [dict(date=self.day(t.start, o), home=host, teams=list(pairs[i % 3]) if i < T["matches"] - 1
                                else ["Finalist 1", "Finalist 2"]) for i, o in enumerate(offs)]
                series.append(dict(format=t.fmt, matches=T["matches"], start=self.day(t.start, 0),
                                   end=self.day(t.start, offs[-1]), match_dates=matches))
                title = f"{fmt_name} tri-series in {self.B[host]['venue']}: " + ", ".join(name(b) for b in t.teams)
                days = self.tri_days()
            elif t.fixed:
                series, title = t.fixed, t.name
                days = max(d_abs(x["end"]) for x in series) - min(d_abs(x["start"]) for x in series) + 1
            else:
                parts, days = self.layout(t.tpl)
                for f, m, first, offs in parts:
                    series.append(dict(format=f, matches=m, start=self.day(t.start, first),
                                       end=self.day(t.start, offs[-1] + self.S["match_days"][f] - 1),
                                       match_dates=[dict(date=self.day(t.start, o), days=self.S["match_days"][f])
                                                    for o in offs]))
                away = t.teams[1]
                title = t.name or (f"{name(away)} tour of {name(host)}" if self.B[host]["venue"] == name(host)
                                   else f"{name(away)} v {name(host)} in {self.B[host]['venue']}")
            sid = self.summer.get(host, [-1] * self.W)[t.start] if host in self.summer else -1
            tours.append(dict(id=f"{self.start}-{n + 1:03d}", kind=t.kind, name=title, host=host, teams=list(t.teams),
                              venue=self.B[host]["venue"], start=self.date(t.start), weeks=t.weeks, days=days,
                              series=series, iconic=t.iconic, score=round(t.score, 4),
                              summer=None if sid < 0 else self.date(sid),
                              parts={k: round(v, 3) for k, v in t.parts.items()}, **({"real": True} if t.fixed else {}),
                              **(dict(pathway=t.pathway, edition=self.start, list_a=t.pathway == "cl") if t.pathway else {})))
        events = [dict({k: v for k, v in e.items() if k != "day"}, start=dict(self.date(e["start"]), **({"day": e["day"]} if "day" in e else {})))
                  for e in sorted(self.events, key=lambda e: e["start"])]
        windows = {lg: [dict(r, start=self.date(r["start"]) if r["start"] >= 0 else
                             {"season": self.start - 1, "week": WPY + r["start"] + 1}) for r in rows]
                   for lg, rows in self.league_windows.items()}
        return tours, events, windows


def structural_effects(cfg: dict, pop_history: list[dict]) -> dict:
    """Rules that unlock / lock features from the popularity at recent generations."""
    eff: dict = {"active": []}
    for r in cfg["settings"]["structural_rules"]:
        recent = pop_history[-r["cycles"]:]
        if len(recent) == r["cycles"] and all(h["global"][r["format"]] < r["below"] for h in recent):
            eff["active"].append(r["id"])
            for k, v in r["effect"].items():
                eff[k] = eff.get(k, 0) + v if k.endswith("_extra") else v
    return eff


def generate(world, cycle_start: int, rng, mods: dict, real: dict | None = None) -> dict:
    """Builds the FTP for [cycle_start, cycle_start + cycle_years). Updates world.ftp['history'].
    real: the real calendar opening this cycle (engine/ftp/real.py load), placed before everything else."""
    hist = world.ftp.setdefault("history", {})
    pops = hist.setdefault("pop_at_generation", [])
    pops.append({"cycle": cycle_start, "global": dict(world.popularity["global"])})
    effects = structural_effects(world.ftp_config, pops)
    previous = world.ftp.get("cycles", {}).get(str(cycle_start - world.ftp_config["settings"]["cycle_years"]))
    P = Planner(world, cycle_start, rng, mods, effects, previous, real)
    P.phase_real(hist)
    P.phase0_events(hist)
    P.plan_leagues()
    P.set_desired_mix()
    P.phase1_iconic(hist)
    P.phase_pathway()
    P.phase2_bilaterals()
    P.phase3_tri_series()
    P.phase4_workload()
    tours, events, windows = P.publish()
    return dict(cycle_start=cycle_start, cycle_end=cycle_start + P.years - 1, generated=dict(
                    season=world.date.season, week=world.date.week),
                popularity={"global": dict(P.G), "boards": P.pref}, effects=effects, events=events, tours=tours,
                league_windows=windows, unplaced=P.unplaced, league_shares=P.league_share, debug=P.debug)
