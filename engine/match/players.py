"""
A player as the match engine sees him: his skills for this match (raw log values, true skill incl.
form, relative to the format's pool centre) read as attributes, plus his bowling action.

Skill values are the stats pipeline's raw log ratios (not z values or 1-99 ratings). Each is centred
on the format's ball-weighted active pool (match_model.json center_log), so a typical player
reproduces the base rates: factor = exp(value - centre), 1.0 = format average.

Bowling phase skills are read as the attributes they name:
    pace   Swing (phase_pp)      movement of the new ball: strongest in the first over, fading with ball age
           Bounce (phase_mid)    hitting the pitch hard: seam and lift, mostly through the middle overs
           Variation (phase_death)  slower balls, yorkers, reverse swing: old ball and death overs
    spin   Flight (phase_pp)     dip and drift: a fresh pitch (multi-day); limited overs, once the ball grips after
                                 the powerplay
           Turn (phase_mid)      grows as the pitch wears
           Variation (phase_death)  the other one, pace changes: old ball and death
The ingestion measures a phase skill as attack + control on that phase's balls (white ball: CVAP per
ball there). Those estimates are heavily shrunk (phase specialisation is barely a stable trait), so a
phase skill rises only beta ~ 0.2-0.6 per unit of attack + control across bowlers. What an attribute
says beyond his overall bowling is therefore dev_k = phase_k - beta_k (attack + control) (beta fitted on
the pool, tools/calibrate_centers.py). On a ball, his quality is attack + control + the time-weighted
blend of the dev_k (delivery.py); spec (dev centred on his own mean) only shapes speed and movement.

Bowling is read at a gain (BOWL_GAIN): a unit of rated Attack, Control or a phase skill moves a limited-overs ball
by less than a unit, as real results move with the ratings.

Speed: not in the data yet, so a default from his bowling style, nudged by attributes: bowlers whose
Bounce stands out are a little quicker, swing specialists a little slower, wicket-takers slightly quicker.
"""
from __future__ import annotations

import math

from .data import BAT, BOWL, GAINED, bowl_gain, phase_beta

# km/h, by the words in a bowling style (first match wins)
STYLE_SPEED = (("fast-medium", 136.0), ("medium-fast", 130.0), ("fast", 143.0), ("medium", 122.0),
               ("wrist-spin", 82.0), ("googly", 82.0), ("legbreak", 83.0), ("orthodox", 87.0), ("offbreak", 87.0),
               ("slow", 100.0))
DEFAULT_SPEED = {"pace": 131.0, "spin": 85.0}


def style_info(bowl_type: str | None, style: str | None) -> tuple[str, str, float]:
    """-> (kind, arm, base speed). kind: pace | finger | wrist | none."""
    s = (style or "").lower().split(";")[0]
    arm = "left" if s.startswith("left") or "left-arm" in s else "right"
    if bowl_type == "spin":
        kind = "wrist" if any(k in s for k in ("legbreak", "googly", "wrist")) else "finger"
    elif bowl_type == "pace":
        kind = "pace"
    else:
        kind = "none"
    base = next((v for k, v in STYLE_SPEED if k in s), None)
    if base is None or (kind == "pace" and base < 110) or (kind in ("finger", "wrist") and base > 100):
        base = DEFAULT_SPEED["spin" if kind in ("finger", "wrist") else "pace"]
    return kind, arm, base


class SimPlayer:
    """Per-match skill factors (1.0 = format average) from true skill, plus conditions."""
    __slots__ = ("id", "name", "spin", "bowler", "f", "l", "pos", "fam_bat", "fam_bowl", "spec", "kind", "arm",
                 "speed", "keeper", "style", "dev", "kl", "kdev", "frontline", "tier", "reluct", "hand")

    def __init__(self, p, values: dict, center: dict | None, pos: int, fam_bat: float = 1.0, fam_bowl: float = 1.0,
                 fmt: str | None = None, known: dict | None = None):
        """
        values: his skills in this match (true skill incl. form, raw log values); center: the format's pool
        centre; fmt: skill format (else inferred); known: what his captain knows (the public estimate,
        estimate_values()), which the AI judges him on. Without it the captain sees the true values.
        """
        center = center or {}
        fmt = fmt or _fmt_of(center)
        gain = bowl_gain(fmt)
        self.id, self.name, self.pos = p.id, p.name, pos
        bt = getattr(p, "bowl_type", None)
        self.spin = bt == "spin"
        self.bowler = bt in ("pace", "spin")
        self.style = getattr(p, "bowl_style", None)
        self.kind, self.arm, base = style_info(bt, self.style)
        self.keeper = bool(getattr(p, "keeper", False))
        self.hand = getattr(p, "bat_hand", None)            # right / left / None (unknown: no matchup by hand)
        l = {}
        for a in BAT + BOWL:
            v = values.get(a)
            l[a] = float(v - center.get(a, 0.0)) * (gain if a in GAINED else 1.0) if v is not None else math.log(
                0.55 if a == "attack" else 1.0 if a == "fitness" else 0.7 if a in BOWL else 1.0)
        if not self.bowler:                                  # part-timers: never better than a weak specialist
            l["attack"], l["control"] = min(l["attack"], math.log(0.55)), min(l["control"], math.log(0.75))
        self.l = l
        self.f = {a: math.exp(v) for a, v in l.items()}
        ac = l["attack"] + l["control"]
        beta = phase_beta(fmt)
        raw = [max(-0.6, min(0.6, l[k] - b * ac)) for k, b in zip(("phase_pp", "phase_mid", "phase_death"), beta)]
        self.dev = tuple(raw)                                # what a phase skill says beyond his overall bowling
        self.kl, self.kdev = self.l, self.dev                # the captain's view (replaced below if known is given)
        if known:
            kl = dict(l)
            for a in BAT + BOWL:
                if known.get(a) is not None:
                    kl[a] = float(known[a] - center.get(a, 0.0)) * (gain if a in GAINED else 1.0)
            if not self.bowler:
                kl["attack"], kl["control"] = min(kl["attack"], math.log(0.55)), min(kl["control"], math.log(0.75))
            kac = kl["attack"] + kl["control"]
            self.kl = kl
            self.kdev = tuple(max(-0.6, min(0.6, kl[k] - b * kac)) for k, b in zip(("phase_pp", "phase_mid", "phase_death"), beta))
        self.frontline = self.bowler                         # set per innings: one of the side's main bowlers
        self.tier = None                                     # front / secondary / part / none (engine/bowler_tiers.py), if known
        self.reluct = None                                   # {limited: bool -> reluctance to bowl him} from his tier
        m = sum(raw) / 3
        self.spec = tuple(x - m for x in raw)                # Swing / Bounce / Variation (pace), Flight / Turn / Variation (spin): relative strengths
        sp = base
        if self.kind == "pace":
            sp += 10 * self.spec[1] - 4 * self.spec[0] + 5 * l["attack"]
            sp = max(base - 8, min(base + 8, sp))
        elif self.kind in ("finger", "wrist"):
            sp += 3 * self.spec[0] - 2 * self.spec[1]
        self.speed = sp
        self.fam_bat, self.fam_bowl = fam_bat, fam_bowl

    # for callers that rank bowlers (selection, tools): his strength in a phase relative to attack x control
    def phase_factor(self, phase: int) -> float:
        return math.exp(self.dev[phase])

    def bowl_quality(self, phase: int, pitch: dict | None = None) -> float:
        help_ = 1.0 if pitch is None else pitch["spin_wkt" if self.spin else "pace_wkt"] / pitch["spin_econ" if self.spin else "pace_econ"]
        return self.f["attack"] * self.f["control"] * self.phase_factor(phase) * help_ * self.fam_bowl

    def __repr__(self):
        return f"<SimPlayer {self.name} #{self.pos + 1}>"


def _fmt_of(center: dict | None) -> str:
    """The skill format whose pool centre this is (callers that pass only the centre)."""
    from .data import model
    for f, c in model()["center_log"].items():
        if c is center or c == center:
            return f
    return "t20"


def estimate_values(p, L, fmt: str) -> dict:
    """The public estimate of his skills in a format (the mean that engine.lifecycle.season.sample_values draws around)."""
    out = {}
    for a, s in p.state.items():
        if a not in L.A:
            continue
        fm, M = L.fmts(a), s["M"]
        v = M[0] + M[len(M) - 1]
        if fmt in fm:
            v += M[1 + fm.index(fmt)]
        out[a] = float(v)
    for a in out:                          # a subset's state is his departure from his ability x the factor
        if L.is_dep(a) and fmt in L.fmts(a):
            out[a] += out.get("ability", 0.0) + L.sub_ref(a, fmt, getattr(p, "nationality", None))
    return out
