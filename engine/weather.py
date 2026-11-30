"""
Weather. Each match's days are drawn from its country's climate for the month (data/rules/weather.json) on their
own stream (world seed, "weather", fixture id), so the forecast can be shown before the match and the match's
own draws are untouched. A day has a temperature, humidity, cloud cover and the rain (or bad light) that stops
play: [ball of the day it starts, balls lost].

How a day plays (day_pitch, on top of the ground's pitch):
    overcast   cloud and humid air help the new ball swing ("air", on pace wickets, fading as the ball softens)
               and make scoring a little harder; a damp pitch after rain seams more
    sun, heat  a hot dry day bakes the pitch: it wears faster for the spinners and is easier to bat on
    heat       bowlers and batters tire faster (fatigue x heat(); cooler than average, a little slower)
    rain       multi-day: time lost from the clock (rain_due); limited overs: a shortened match, a washout, or a
               chase cut short with a revised target from DLS-style resources (limited_plan, resources)
"""
from __future__ import annotations

import json
import math
import random
from functools import lru_cache
from pathlib import Path

FILE = Path(__file__).resolve().parents[1] / "data" / "rules" / "weather.json"

DAY = 540                       # balls in a multi-day day (as engine/match/innings.py)
RAIN_SCALE = 0.4                # share of the climate's wet days whose rain stops play (most showers miss the match
                                # or pass in the buffer): an English summer T20 is hit about one time in twelve
WET_PERSIST = 0.08              # a wet day makes the next one likelier to be wet
TEMP_SD, CLOUD_SD, HUM_SD = 2.0, 0.22, 6.0
LIGHT_CLOUD, LIGHT_P = 0.72, 0.06   # an overcast dry day: chance of losing the last overs to bad light
AIR_CLOUD, AIR_HUMID = 0.20, 0.07  # log pace help with a new ball at full cloud / in very humid air
DAMP_SEAM = 0.05                # log pace wickets the day after rain (or after rain earlier today)
OVERCAST_RUNS = 0.03            # log scoring lost at full cloud
SUN_WEAR, SUN_SPIN, SUN_RUNS = 0.10, 0.04, 0.03   # a baking hot day: spin wear, spin wickets, easier batting
HEAT_REF, HEAT_K, HEAT_LO, HEAT_HI = 27.0, 0.045, 0.9, 1.7
FORECAST_W = (0.9, 0.7, 0.55)   # how much a captain counts the rain forecast today, tomorrow, later
# limited overs
MIN_PER_OVER = 4.2              # minutes a side's over takes
BUFFER = {"odi": 60, "t20": 20}     # minutes of rain the schedule absorbs before overs are cut
MIN_OVERS = {"odi": 20, "t20": 5}   # overs the side batting second must face for a result
PRE_START = 0.55                # share of a limited-overs day's rain that falls before the start
# DLS-style resources (share of a 50-over innings): F = resources with 50 overs left by wickets lost
DLS_F = (1.0, 0.934, 0.851, 0.749, 0.627, 0.49, 0.349, 0.22, 0.119, 0.047)
DLS_B = 0.035


@lru_cache(maxsize=1)
def climate() -> dict:
    return json.loads(FILE.read_text(encoding="utf-8"))


def month_of(week: int) -> int:
    """0..11 from a week of the year (week 1 = the first week of January)."""
    return max(0, min(11, (week - 1) * 12 // 52))


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def draw(seed, fid: str, country: str | None, week: int, days: int) -> dict:
    """The match's weather: {country, month, days: [{temp, humidity, cloud, rain: [[at, lost]], wet, light,
    forecast}]}. Multi-day `at` / `lost` are balls of the day; a limited-overs day gives minutes (`mins`)."""
    C = climate().get(country or "") or climate()["default"]
    m = month_of(week)
    rng = random.Random(f"{seed}|weather|{fid}")
    t0, h0, c0, r0 = C["temp"][m], C["humidity"][m], C["cloud"][m], C["rain"][m]
    r = RAIN_SCALE * r0
    out, wet, z = [], rng.random() < r, rng.gauss(0, 1)
    for i in range(days):
        z = 0.6 * z + 0.8 * rng.gauss(0, 1)                       # fronts last a few days
        wet = rng.random() < _clamp(r + (WET_PERSIST if wet else -0.01), 0.0, 0.9)
        cloud = _clamp(0.78 + 0.2 * rng.random(), 0, 1) if wet else _clamp(c0 + CLOUD_SD * z, 0.0, 1.0)
        temp = t0 + TEMP_SD * rng.gauss(0, 1) - 5.0 * (cloud - c0)
        hum = _clamp(h0 + 18 * (cloud - c0) + HUM_SD * rng.gauss(0, 1) + (8 if wet else 0), 12, 98)
        rain, light = [], False
        if wet:
            heavy = _clamp(r0, 0.0, 0.7)                          # a monsoon's rain lasts longer
            if rng.random() < 0.04 + 0.15 * heavy:
                rain.append([0, DAY])                             # washed out
            else:
                for _ in range(1 if rng.random() < 0.7 else 2):
                    lost = int(6 * min(90, math.exp(rng.gauss(math.log(14) + 1.2 * heavy, 0.8))))
                    at = rng.randrange(0, DAY - 30)
                    rain.append([at, min(lost, DAY - at)])
        elif cloud > LIGHT_CLOUD and rng.random() < LIGHT_P:
            light = True
            lost = 6 * rng.randint(3, 12)                        # bad light: the last overs of the day
            rain.append([DAY - lost, lost])
        rain.sort()
        mins = round(sum(l for _, l in rain) / 6 * MIN_PER_OVER) if not light else 0
        # the forecast: how sure it was of rain (a wet day was usually forecast, a dry one sometimes was)
        chance = _clamp((0.45 + 0.45 * rng.random()) if rain and not light else 0.6 * r + 0.12 * rng.random(), 0.02, 0.95)
        out.append(dict(temp=round(temp, 1), humidity=round(hum), cloud=round(cloud, 2), rain=rain, wet=bool(rain) and not light,
                        light=light, mins=mins, forecast=round(chance, 2)))
    return dict(country=country, month=m, days=out)


def words(day: dict) -> str:
    c, t = day["cloud"], day["temp"]
    sky = "overcast" if c >= 0.75 else "cloudy" if c >= 0.55 else "partly cloudy" if c >= 0.3 else "sunny"
    feel = "baking hot" if t >= 37 else "hot" if t >= 32 else "warm" if t >= 25 else "mild" if t >= 17 else "cold"
    hum = ", humid" if day["humidity"] >= 75 else ""
    return f"{sky.capitalize()}, {feel}{hum} ({round(t)}°C)"


def outlook(p: float) -> tuple[str, str]:
    """The forecast in words: (level, label) for a chance of rain that stops play."""
    pc = round(100 * p)
    if p < 0.15:
        return "dry", "Dry"
    if p < 0.35:
        return "low", f"Small chance of rain ({pc}%)"
    if p < 0.6:
        return "possible", f"Rain possible ({pc}%)"
    return "likely", f"Rain likely ({pc}%)"


def _limited_effect(d: dict, eff: dict | None, abandoned: bool) -> tuple[str, str]:
    """What the rain did to a limited-overs match: (level, label), from the result's rain record."""
    eff = eff or {}
    if eff.get("washout"):
        return "washout", "Washed out: no play"
    if eff.get("cut") and (eff.get("ended") or abandoned):
        return "washout", "Rain ended the match" + (": no result" if abandoned else "")
    if eff.get("overs"):
        return "lost", f"Rain before the start: {eff['overs']} overs a side"
    if eff.get("cut"):
        return "lost", f"Rain in the chase: target revised to {eff['target']} (DLS)"
    if d["wet"]:
        return "delay", "A short shower: no overs lost"
    return "none", "No rain"


def report(wx: dict | None, limited: bool, played: bool, effect: dict | None = None, abandoned: bool = False) -> list | None:
    """The weather, day by day, for the match page: the forecast before the match, what happened after. Each row
    has `level` (forecast: dry / low / possible / likely; played: none / delay / light / lost / washout) and `rain`,
    its label. effect: a played limited-overs match's rain record (systems/matches.py summary)."""
    if not wx:
        return None
    rows = []
    for i, d in enumerate(wx["days"]):
        r = dict(day=i + 1, text=words(d), temp=d["temp"], humidity=d["humidity"], cloud=d["cloud"],
                 swing=round(100 * (math.exp(_air_log(d)) - 1)), heat=round(100 * (heat(d) - 1)))
        if played and limited:
            r["level"], r["rain"] = _limited_effect(d, effect, abandoned)
        elif played:
            lost = sum(l for _, l in d["rain"]) // 6
            r["level"], r["rain"] = (("washout", "Washed out: no play") if lost >= 90 else
                                     ("light", f"Bad light: {lost} overs lost") if d["light"] and lost else
                                     ("lost", f"Rain: {lost} overs lost") if d["wet"] else ("none", "No rain"))
        else:
            r["level"], r["rain"] = outlook(d["forecast"])
        rows.append(r)
    return rows


def _air_log(d: dict) -> float:
    ov = _clamp((d["cloud"] - 0.35) / 0.6, 0.0, 1.0)
    return AIR_CLOUD * ov + AIR_HUMID * _clamp((d["humidity"] - 60) / 35, 0.0, 1.0)


def heat(d: dict | None) -> float:
    """Fatigue multiplier for the day's heat (and humidity)."""
    if not d:
        return 1.0
    feel = d["temp"] + 0.1 * max(0.0, d["humidity"] - 50)
    return _clamp(1 + HEAT_K * (feel - HEAT_REF), HEAT_LO, HEAT_HI)


def day_pitch(pitch: dict, wx: dict | None, i: int) -> dict:
    """The pitch as it plays on day i (0-based) of the match in that day's weather."""
    if not wx or not wx.get("days"):
        return pitch
    days = wx["days"]
    d = days[min(i, len(days) - 1)]
    p = dict(pitch)
    ov = _clamp((d["cloud"] - 0.35) / 0.6, 0.0, 1.0)
    p["air"] = math.exp(_air_log(d))
    damp = d["wet"] or (i > 0 and days[min(i, len(days)) - 1]["wet"])
    if damp:
        p["pace_wkt"] *= math.exp(DAMP_SEAM)
    sun = (1 - d["cloud"]) * _clamp((d["temp"] - 26) / 12, 0.0, 1.0)
    p["wear_spin"] *= math.exp(SUN_WEAR * sun * (1 + i))          # baked day after day
    p["spin_wkt"] *= math.exp(SUN_SPIN * sun)
    for k in ("pace_econ", "spin_econ"):
        p[k] *= math.exp(SUN_RUNS * sun - OVERCAST_RUNS * ov)
    p["heat"] = heat(d)
    return p


# ── multi-day: time lost ────────────────────────────────────────────────────────────────────

def clock_events(wx: dict | None) -> list:
    """[[absolute ball of the match, balls lost, forecast weight]] in order."""
    out = []
    for i, d in enumerate((wx or {}).get("days", [])):
        for at, lost in d["rain"]:
            out.append([i * DAY + at, lost, d["forecast"] if not d["light"] else 0.3])
    return out


def rain_due(clock: dict) -> int:
    """Moves the clock past any rain or bad light due by now. -> balls lost."""
    ev, lost = clock.get("rain") or [], 0
    while clock.get("ri", 0) < len(ev) and ev[clock["ri"]][0] <= clock["balls"]:
        at, n, _ = ev[clock["ri"]]
        clock["ri"] = clock.get("ri", 0) + 1
        end = min(clock["max"], (at // DAY) * DAY + min(DAY, at % DAY + n))   # never past that day's close
        if end > clock["balls"]:
            lost += end - clock["balls"]
            clock["balls"] = end
    clock["lost"] = clock.get("lost", 0) + lost
    return lost


def expected_loss(clock: dict) -> float:
    """Balls the captain expects to lose to the weather from now on (the forecast, discounted further ahead)."""
    ev, today = clock.get("rain") or [], clock["balls"] // DAY
    tot = 0.0
    for at, n, fc in ev[clock.get("ri", 0):]:
        ahead = at // DAY - today
        tot += n * fc * FORECAST_W[min(2, max(0, ahead))]
    return tot


def day_heat(clock: dict, day: int | None = None) -> float:
    wx = clock.get("wx")
    if not wx:
        return 1.0
    i = clock["balls"] // DAY if day is None else day
    return heat(wx["days"][min(i, len(wx["days"]) - 1)])


# ── limited overs ───────────────────────────────────────────────────────────────────────────

def resources(balls: float, wkts: int) -> float:
    """Share of a 50-over innings' resources with `balls` (6-ball overs' worth) left and `wkts` down."""
    if wkts >= 10 or balls <= 0:
        return 0.0
    f = DLS_F[wkts]
    return f * (1 - math.exp(-DLS_B * balls / 6 / f)) / (1 - math.exp(-DLS_B * 50 / f))


def limited_plan(wx: dict | None, rules: dict, rng_key: str) -> dict:
    """How the day's rain falls on a limited-overs match: {pre: overs lost per side before the start (None = none),
    washout: bool, chase: {at: fraction of the chase, mins} or None}."""
    plan = dict(pre=None, washout=False, chase=None)
    d = (wx or {}).get("days", [None])[0]
    if not d or not d["wet"]:
        return plan
    fmt = rules["skill_format"]
    key = "odi" if fmt == "odi" else "t20"
    rng = random.Random(rng_key)
    mins = d["mins"]
    bpo, full = rules["balls_per_over"], rules["balls_per_innings"]
    if any(l >= DAY for _, l in d["rain"]) or rng.random() < PRE_START:
        cut = math.ceil(max(0, mins - BUFFER[key]) / (2 * MIN_PER_OVER))
        overs = full // bpo - cut
        if overs * bpo < MIN_OVERS[key] * 6:
            plan["washout"] = True
        elif cut > 0:
            plan["pre"] = overs
    elif mins > BUFFER[key] / 2:                                  # a shorter stop costs the chase nothing
        plan["chase"] = dict(at=0.15 + 0.8 * rng.random(), mins=mins)
    return plan


def shortened_rules(rules: dict, overs: int) -> dict:
    """Format rules for a match cut to `overs` a side (bowlers' quota and the powerplay in proportion)."""
    bpo, full = rules["balls_per_over"], rules["balls_per_innings"]
    balls = overs * bpo
    r = dict(rules, balls_per_innings=balls)
    if rules.get("max_balls_per_bowler"):
        r["max_balls_per_bowler"] = math.ceil(rules["max_balls_per_bowler"] * balls / full / bpo) * bpo
    if rules.get("powerplay_balls"):
        r["powerplay_balls"] = max(bpo, round(rules["powerplay_balls"] * balls / full / bpo) * bpo)
    return r


def cut_chase(cut: dict, balls: int, wkts: int, limit: int, bpo: int, fmt: str) -> tuple[int, int, bool]:
    """Rain stops the chase at `balls` bowled, `wkts` down. -> (new limit, revised target, no more play). cut holds
    the first innings' runs (s1) and resources (r1) and the minutes lost."""
    key = "odi" if fmt == "odi" else "t20"
    lost_overs = math.ceil(max(0, cut["mins"] - BUFFER[key] / 2) / MIN_PER_OVER)
    left = limit - balls
    new_left = max(0, (left // bpo - lost_overs) * bpo)
    r2 = cut["r1"] - resources(left, wkts) + resources(new_left, wkts)
    target = int(cut["s1"] * r2 / cut["r1"]) + 1
    return balls + new_left, target, new_left == 0
