"""
A season of simulated balls -> observations, exactly as the ingestion turns real balls into them.

The simulator records, for every legal ball, the actual outcome and what a neutral batter (against
that bowler, in those conditions) and a neutral bowler (against that batter) would have expected.
Per player and skill format the sums give (formulas as in player_attributes bbb.py / yearly.py):

  defense    ln((ED + .5) / (D + .5))             v = 1 / (ED + .5)            relative balls per dismissal
  tempo      ln((R + .5) / (ER + .5))             v = cv2 / B                  attack: relative strike rate
  ability    Test: tempo + defense                v = 1 / (D + 1) + cv2 / B    (= ln match factor)
             ODI / T20: CVAP per dismissal, ln(1 + C / ((D + .5) rpd)), with the season's CVAP
             C = a (R - ER) - b (D - ED)  (a, b, rpd: analysis_alignment.py section 3, R2 ~ 0.75-0.78)
  power      ln((BR + .5) / (EBR + .5))           v = 5 / (EBR + 2.5)
  rotation   ln((EZ + .5) / (Z + .5))             v = .6 / (EZ + .5)
  vs_pace / vs_spin / new_ball   on those balls: Test tempo + defense; ODI / T20 CVAP per dismissal
  attack     ln((W + .5) / (EW + .5))             v = 1 / (EW + .5)            bowling: relative wickets
  control    ln((ERb + .5) / (Rb + .5))           v = cv2 / B                  relative economy
  phase_k    attack + control on that phase's balls
  (bowling: attack, control and the phases are divided by the engine's bowling gain, engine/match/players.py
   BOWL_GAIN, and their variance by its square, so a bowler who plays to his rating is measured at it)
  fitness    (attack + control late in spells - earlier) - his type's average + ln(overs per spell) -
             his type's average ln spell length (match_model.json fatigue, from the ingestion)
Calibration (data/seed/evidence_calibration.json, tools/calibrate_evidence.py): the simulator knows the
truth, so for each skill x format its average offset is removed, the error that grows with his level (a
measure that stretches the gaps between players) and with how easy his opposition was (calibrate) are taken
out, and its variance is inflated to the noise actually seen. This covers skills whose ingestion measure is
on another scale (CVAP-based phases). Uncorrected, the level and opposition errors compound: a player plays
at his rating, so a flattering season raises the level he plays the next one at.
Sample size n: balls (limited overs); Test-format: batting balls / 60, bowling balls / 100. Observations
below the ingestion's thresholds (30 balls; 2 innings-equivalents) are dropped.
"""
from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

from ..match.data import bowl_gain

CAL_FILE = Path(__file__).resolve().parents[2] / "data" / "seed" / "evidence_calibration.json"


@lru_cache(maxsize=1)
def load_calibration() -> dict:
    """Offsets / variance inflation per skill x format (tools/calibrate_evidence.py); empty if not calibrated."""
    return json.loads(CAL_FILE.read_text(encoding="utf-8")).get("calibration", {}) if CAL_FILE.exists() else {}

MIN_LO, MIN_TEST = 30, 2.0


def _ln(a, e):
    return math.log((a + 0.5) / (e + 0.5))


def _cvap_pd(R, ER, D, ED, B, cv2, w):
    """CVAP per dismissal from the simulated sums (see the docstring): (y, v)."""
    a, b, rpd = w.get("a", 1.0), w.get("b", 7.0), w.get("rpd", 25.0)
    C = a * (R - ER) - b * (D - ED)
    de = D + 0.5
    x = C / (de * rpd)
    var = (a * a * cv2 * ER * ER / max(B, 1) + (b * b + (C / de) ** 2) * (ED + 0.5)) / (de * rpd) ** 2
    one = 1 + x
    return math.log(max(one, 0.1)), var / max(one, 0.3) ** 2


def observations(acc: dict, fmt: str, cv2: float, weights: dict, fatigue: dict | None = None,
                 btype: str | None = None) -> dict:
    """acc: the recorder's sums for one player in one skill format -> {attr: (y, v, n)}."""
    out = {}
    B, bB = acc["B"], acc["bB"]
    unit_bat = B / 60 if fmt == "test" else B
    unit_bowl = bB / 100 if fmt == "test" else bB
    lim = MIN_TEST if fmt == "test" else MIN_LO
    if unit_bat >= lim and B > 0:
        dfn, rr = _ln(acc["ED"], acc["D"]), _ln(acc["R"], acc["ER"])
        out["defense"] = (dfn, 1 / (acc["ED"] + 0.5), unit_bat)
        out["tempo"] = (rr, cv2 / B, unit_bat)
        w = weights.get(fmt, {})
        if fmt == "test":
            out["ability"] = (rr + dfn, 1 / (acc["D"] + 1) + cv2 / B, unit_bat)
        else:
            out["ability"] = (*_cvap_pd(acc["R"], acc["ER"], acc["D"], acc["ED"], B, cv2, w), unit_bat)
        out["power"] = (_ln(acc["BR"], acc["EBR"]), 5 / (acc["EBR"] + 2.5), unit_bat)
        out["rotation"] = (_ln(acc["EZ"], acc["Z"]), 0.6 / (acc["EZ"] + 0.5), unit_bat)
        for attr, s in (("vs_pace", "p"), ("vs_spin", "s"), ("new_ball", "n")):
            bs = acc[f"B{s}"]
            u = bs / 60 if fmt == "test" else bs
            if u >= lim and bs > 0:
                if fmt == "test":            # ln relative average on those balls
                    rs, ds = _ln(acc[f"R{s}"], acc[f"ER{s}"]), _ln(acc[f"ED{s}"], acc[f"D{s}"])
                    out[attr] = (rs + ds, cv2 / bs + 1 / (acc[f"ED{s}"] + 1), u)
                else:                        # CVAP per dismissal on those balls
                    out[attr] = (*_cvap_pd(acc[f"R{s}"], acc[f"ER{s}"], acc[f"D{s}"], acc[f"ED{s}"], bs, cv2, w), u)
    if unit_bowl >= lim and bB > 0:
        g = bowl_gain(fmt)
        out["attack"] = (_ln(acc["W"], acc["EW"]) / g, 1 / (acc["EW"] + 0.5) / g ** 2, unit_bowl)
        out["control"] = (_ln(acc["ERb"], acc["Rb"]) / g, cv2 / bB / g ** 2, unit_bowl)
        for k, attr in enumerate(("phase_pp", "phase_mid", "phase_death")):
            bk = acc[f"bB{k}"]
            u = bk / 100 if fmt == "test" else bk
            if u >= lim and bk > 0:
                out[attr] = ((_ln(acc[f"W{k}"], acc[f"EW{k}"]) + _ln(acc[f"ERb{k}"], acc[f"Rb{k}"])) / g,
                             (1 / (acc[f"EW{k}"] + 0.5) + cv2 / bk) / g ** 2, u)
        fb = (fatigue or {}).get(fmt, {}).get(btype or "")
        e_, l_ = acc.get("fB0", 0.0), acc.get("fB1", 0.0)
        if fb and e_ >= 30 and l_ >= 6 and acc.get("sp", 0) > 0:
            pe = _ln(acc["fW0"], acc["fEW0"]) + _ln(acc["fERb0"], acc["fRb0"])
            pl = _ln(acc["fW1"], acc["fEW1"]) + _ln(acc["fERb1"], acc["fRb1"])
            y = (pl - pe - fb["perf"]) + (math.log(acc["ov"] / acc["sp"]) - fb["lnL"])
            v = 1 / (acc["fEW0"] + 0.5) + 1 / (acc["fEW1"] + 0.5) + cv2 / e_ + cv2 / l_ + 0.1 / acc["sp"]
            out["fitness"] = (y, v, unit_bowl)
    return out


BOWL_ATTRS = ("attack", "control", "phase_pp", "phase_mid", "phase_death", "fitness")


def opposition(acc: dict, attr: str) -> float:
    """How easy the opposition he met was, from the neutral player's expectations against it: a bowler's, the
    neutral bowler's log wickets a ball against those batters; a batter's, the neutral batter's log runs per
    dismissal against those bowlers."""
    if attr in BOWL_ATTRS:
        return math.log((acc["EW"] + 0.5) / max(acc["bB"], 1.0))
    return math.log((acc["ER"] + 0.5) / (acc["ED"] + 0.5))


def calibrate(y: float, v: float, c: dict, ease: float) -> tuple[float, float]:
    """An observation on the skill's own scale. The calibration fits obs - truth = offset + slope (truth - level)
    + opp (ease - opp_mean), so a constant offset, a measure that stretches the gaps between players (slope) and
    one that flatters results against weak opposition (opp) are all taken out."""
    b = c.get("slope", 0.0)
    y = (y - c["offset"] - c.get("opp", 0.0) * (ease - c.get("opp_mean", 0.0)) + b * c.get("level", 0.0)) / (1 + b)
    return y, v * c["inflation"] / (1 + b) ** 2


def tag_level(rec: dict, level: float) -> None:
    """Marks a match's evidence record with its level (engine/systems/matches.level_of), weighted by the balls each
    player was in, so the season's sums carry the level of the evidence behind them (season_levels)."""
    for by_fmt in rec.values():
        for acc in by_fmt.values():
            w = float(acc.get("B", 0.0)) + float(acc.get("bB", 0.0))
            acc["lvl_x"], acc["lvl_w"] = level * w, w


def season_levels(season_ev: dict) -> dict:
    """{player: {fmt: the evidence-weighted level of his season's matches}} (international 1), for those tagged."""
    out = {}
    for pid, by_fmt in season_ev.items():
        for fmt, acc in by_fmt.items():
            if acc.get("lvl_w", 0.0) > 0:
                out.setdefault(pid, {})[fmt] = acc["lvl_x"] / acc["lvl_w"]
    return out


def season_observations(season_ev: dict, consts: dict, cal: dict | None = None) -> dict:
    """{player: {fmt: acc}} -> {player: {attr: {fmt: (y, v, n)}}}, with the evidence calibration applied
    (cal: the calibration to use; {} for the raw measure)."""
    cal = load_calibration() if cal is None else cal
    out = {}
    for pid, by_fmt in season_ev.items():
        for fmt, acc in by_fmt.items():
            for attr, (y, v, n) in observations(acc, fmt, consts["cv2"][fmt], consts["ability_weights"],
                                                consts.get("fatigue"), consts.get("types", {}).get(pid)).items():
                c = cal.get(attr, {}).get(fmt)
                if c:
                    y, v = calibrate(y, v, c, opposition(acc, attr))
                out.setdefault(pid, {}).setdefault(attr, {})[fmt] = (y, v, n)
    return out
