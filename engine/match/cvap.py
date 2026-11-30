"""
CVAP of the game's own limited-overs matches, ball by ball, on the ingestion's scale (pipeline/batting_cvap.py,
bowling_cvap.py, chase_value.py), from data/seed/cvap_model.json (pipeline/export_cvap_model.py).

Per legal ball, with e = the average player's runs off the ball (the base-rate cell) and p = P(wicket):
  batting   (runs - e) + wicket value x (p if he survives, -(1 - p) if out)
  bowling   (e + expected extras - runs conceded) + wicket value x ((1 if he took it) - p)
  wicket value = RE(b', w) - RE(b', w + 1): the runs-from-here the batting side loses with one more wicket
In a chase each term is mostly the same runs value, with a capped share of how it moves the chase win probability,
in runs (x kappa, runs per win):
  blend(runs value, WP value) = (1 - wp_weight) x runs value + wp_weight x clip(WP value, +-wp_cap)
  WP = Phi((RE(b, w) - need + 0.5) / (c x sd(b, w))), less the per-ball recentre. Wides and no-balls cost the
bowler what they gave away. Unlike the ingestion there is no lineup or opponent adjustment (eff, rel).

Multi-day matches have no CVAP; they use Match Factor (webapp/stats.py) and potm() below.
"""
from __future__ import annotations

import json
import math
from functools import lru_cache

from .data import DATA, RUNS

FILE = DATA / "cvap_model.json"
SD_FLOOR = 0.75
WICKET_PAR = 0.6        # multi-day player of the match: a wicket is worth 0.6 of the match's top-6 average
WIN_BONUS = 1.25        # ... and the winning side's performances count this much more
SQRT2 = math.sqrt(2.0)


@lru_cache(maxsize=1)
def model() -> dict:
    return json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else {}


def _mean(d) -> float:
    return sum(r * x for r, x in zip(RUNS, d)) / sum(d)


class Meter:
    """CVAP of one limited-overs innings, credited into the innings' batting and bowling cards."""

    def __init__(self, inn, fmt: str, limit: int, target: int | None):
        self.inn, self.target, self.left = inn, target, limit
        m = model().get("odi" if fmt == "odi" else "t20")
        self.m = m
        self.scale = m["balls"] / limit if m else 1.0          # The Hundred and short games on the format's scale

    def _re(self, b: int, w: int, key: str = "re") -> float:
        if b <= 0 or w >= 10:
            return 0.0
        return self.m[key][min(self.m["balls"], round(b * self.scale))][w]

    def _wp(self, need: float, b: int, w: int) -> float:
        if need <= 0:
            return 1.0
        if b <= 0 or w >= 10:
            return 0.5 if need <= 1 else 0.0
        z = (self._re(b, w) - need + 0.5) / (self.m["c"] * max(self._re(b, w, "sd"), SD_FLOOR))
        return 0.5 * (1 + math.erf(z / SQRT2))

    def _blend(self, runs_v: float, wp_v: float) -> float:
        lam, cap = self.m["wp_weight"], self.m["wp_cap"]
        return (1 - lam) * runs_v + lam * max(-cap, min(cap, wp_v))

    def _add(self, card: dict, v: float) -> None:
        card["cvap"] = card.get("cvap", 0.0) + v

    def legal(self, cell: dict, batter: str, bowler: str, balls: int, wkts: int, runs: int,
              bat_runs: int, conceded: int, out: bool, credited: bool) -> None:
        """balls / wkts / runs: the innings before this ball."""
        if not self.m:
            return
        p_bw, p_ro = cell["p_bowler_wicket"], cell["p_run_out"]
        e = (1 - p_bw - p_ro) * (1 - cell["bye_rate"]) * _mean(cell["runs_dist"])
        x = cell["wide_rate"] * cell.get("wide_runs", 1.0) + cell["noball_rate"] * (cell.get("noball_extra", 1.0)
                                                                                  + cell.get("noball_bat_runs", 0.0))
        b = self.left - balls - 1
        if self.target is None:
            wv = max(self._re(b, wkts) - self._re(b, wkts + 1), 0.0)
            bat_v, bowl_v = bat_runs - e, e + x - conceded
        else:
            k, need = self.m["kappa"], self.target - runs
            wp_e = self._wp(need - e, b, wkts)
            wv = self._blend(max(self._re(b, wkts) - self._re(b, wkts + 1), 0.0),
                             max(k * (wp_e - self._wp(need - e, b, wkts + 1)), 0.0))
            bat_v = self._blend(bat_runs - e, k * (self._wp(need - bat_runs, b, wkts) - wp_e)) - self.m["recentre_bat"]
            bowl_v = self._blend(e + x - conceded, k * (self._wp(need - e - x, b, wkts) - self._wp(need - conceded, b, wkts))
                                 ) - self.m["recentre_bowl"]
        p = p_bw + p_ro
        bat_v += -(1 - p) * wv if out else p * wv
        bowl_v += (wv if credited else 0.0) - p_bw * wv
        self._add(self.inn.bat[batter], bat_v)
        self._add(self.inn.bowl[bowler], bowl_v)

    def extra(self, cell: dict, batter: str, bowler: str, balls: int, wkts: int, runs: int, bat_runs: int, conceded: int,
              noball: bool) -> None:
        """A wide or no-ball: the bowler pays for what he gave; a no-ball's runs off the bat count for the batter."""
        if not self.m:
            return
        b = self.left - balls
        e = (1 - cell["p_bowler_wicket"] - cell["p_run_out"]) * _mean(cell["runs_dist"])
        if self.target is None:
            bowl_v, bat_v = -conceded, bat_runs - e
        else:
            k, need = self.m["kappa"], self.target - runs
            bowl_v = self._blend(-conceded, -k * (self._wp(need - conceded, b, wkts) - self._wp(need, b, wkts)))
            bat_v = self._blend(bat_runs - e, k * (self._wp(need - bat_runs, b, wkts) - self._wp(need - e, b, wkts)))
        self._add(self.inn.bowl[bowler], bowl_v)
        if noball:
            self._add(self.inn.bat[batter], bat_v)


def potm(innings: list, limited: bool, winner: str | None) -> dict | None:
    """
    Player of the match. Limited overs: the highest CVAP (batting + bowling). Multi-day: runs plus each wicket at
    WICKET_PAR x the match's top-6 batting average, the winning side's figures x WIN_BONUS.
    -> {id, team, score, cvap | runs + wkts} or None.
    """
    tot, team_of, runs, wk = {}, {}, {}, {}
    for inn in innings:
        fielding = next((i["team"] for i in innings if i["team"] != inn["team"]), None)
        for b in inn["batting"]:
            team_of[b["id"]] = inn["team"]
            runs[b["id"]] = runs.get(b["id"], 0) + b["runs"]
            tot[b["id"]] = tot.get(b["id"], 0.0) + (b.get("cvap") or 0.0)
        for w in inn["bowling"]:
            team_of.setdefault(w["id"], fielding)
            wk[w["id"]] = wk.get(w["id"], 0) + w["wkts"]
            tot[w["id"]] = tot.get(w["id"], 0.0) + (w.get("cvap") or 0.0)
    if not team_of:
        return None
    if limited:
        if not any("cvap" in b for inn in innings for b in inn["batting"] + inn["bowling"]):
            return None
        pid = max(sorted(tot), key=lambda k: tot[k])
        return dict(id=pid, team=team_of[pid], cvap=round(tot[pid], 1), runs=runs.get(pid, 0), wkts=wk.get(pid, 0))
    top_r = sum(b["runs"] for inn in innings for b in inn["batting"][:6])
    top_o = sum(bool(b["out"]) for inn in innings for b in inn["batting"][:6])
    par = top_r / top_o if top_o else 30.0
    score = {k: (runs.get(k, 0) + WICKET_PAR * par * wk.get(k, 0)) * (WIN_BONUS if winner and team_of[k] == winner else 1.0)
             for k in team_of}
    pid = max(sorted(score), key=lambda k: score[k])
    return dict(id=pid, team=team_of[pid], score=round(score[pid], 1), runs=runs.get(pid, 0), wkts=wk.get(pid, 0))
