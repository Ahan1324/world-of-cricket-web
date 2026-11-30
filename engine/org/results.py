"""
Influence from results, paid as they are decided: a bilateral series when its last match is played
(influence.series_reward), a title, lost final or knockout run when the final is played
(influence.tournament_reward), a first-class table at season end. Titles are also counted in org["trophies"].
"""
from __future__ import annotations

from collections import Counter

from ..dates import abs_week, w_abs
from . import influence as INF

KO = ("Semi", "Quarter", "Qualifier", "Eliminator")


def _winner(f) -> str | None:
    r = f.get("result") or {}
    return r.get("winner") or r.get("tiebreak")


def _icc_event(world, src: str) -> str | None:
    return next((e["event"] for c in world.ftp.get("cycles", {}).values() for e in c["events"] if e["id"] == src), None)


def _trophy(world, tid: str) -> None:
    tro = world.orgs[tid].setdefault("trophies", {})
    s = str(world.date.cricket_season)
    tro[s] = tro.get(s, 0) + 1


def _pay(world, out: list, tid: str, amount: float, reason: str) -> None:
    if tid in world.orgs and amount > 0:
        d = INF.earn(world, tid, amount, reason, income=True)
        out.append((tid, round(d, 2), reason))


def settle_week(world, by_source: dict, pct_cache: dict | None = None) -> list[tuple[str, float, str]]:
    """Series and finals completed this week. -> [(team, influence, reason)]."""
    now = abs_week(world.date.season, world.date.week)
    pct_cache = pct_cache if pct_cache is not None else {}
    out = []
    done = [f for f in world.fixtures.values() if f["status"] == "played" and w_abs(f["date"]) == now]
    series = sorted({(f["source"]["id"], f["rules"]) for f in done if f["source"]["kind"] == "tour" and f["stage"] != "Final"
                     and not f["stage"].startswith("Match")})
    for src, rules in series:
        fx = [f for f in by_source.get(src, []) if f["rules"] == rules]
        if not fx or any(f["status"] != "played" for f in fx) or max(w_abs(f["date"]) for f in fx) != now:
            continue
        a, b = fx[0]["home"], fx[0]["away"]
        wins = Counter(_winner(f) for f in fx)
        fmt = world.rules[rules]["skill_format"]
        name = f"{world.teams[b].name} in {world.teams[a].name}" if a in world.teams and b in world.teams else src
        if wins[a] == wins[b]:
            for x, y in ((a, b), (b, a)):
                _pay(world, out, x, INF.series_reward(world, x, y, fmt, a, len(fx), drawn=True, cache=pct_cache),
                     f"drew the {fmt.upper()} series ({name})")
        else:
            w, l_ = (a, b) if wins[a] > wins[b] else (b, a)
            _pay(world, out, w, INF.series_reward(world, w, l_, fmt, a, len(fx), cache=pct_cache),
                 f"won the {fmt.upper()} series {wins[w]}-{wins[l_]} ({name})")
    for fin in sorted((f for f in done if f["stage"] == "Final"), key=lambda f: f["id"]):
        kind, src = fin["source"]["kind"], fin["source"]["id"]
        if kind == "icc":
            tk, ev = "icc", _icc_event(world, src)
        elif kind == "league":
            tk, ev = "league", None
        elif kind == "domestic":
            tk, ev = "domestic", fin["comp"].rsplit("-", 1)[1]
        else:
            tk, ev = "tri_series", None
        champ = _winner(fin) or fin["home"]
        runner = fin["away"] if champ == fin["home"] else fin["home"]
        name = world.competitions[fin["comp"]].name if kind in ("league", "domestic") and fin["comp"] in world.competitions \
            else next((e["name"] for c in world.ftp.get("cycles", {}).values() for e in c["events"] if e["id"] == src), "the tri-series")
        if ev == "wtc_final" and _winner(fin) is None:        # a drawn WTC final: the title is shared
            for t in (fin["home"], fin["away"]):
                if t in world.orgs:
                    _trophy(world, t)
                _pay(world, out, t, INF.tournament_reward(world, t, tk, ev, "title"), f"shared the {name}")
            continue
        if champ in world.orgs:
            _trophy(world, champ)
        _pay(world, out, champ, INF.tournament_reward(world, champ, tk, ev, "title"), f"won the {name}")
        _pay(world, out, runner, INF.tournament_reward(world, runner, tk, ev, "final"), f"runners-up in the {name}")
        ko = {t for f in by_source.get(src, []) if f["stage"].startswith(KO) for t in (f["home"], f["away"])} - {champ, runner}
        for t in sorted(ko):
            _pay(world, out, t, INF.tournament_reward(world, t, tk, ev, "knockouts"), f"reached the {name} knockouts")
    return out


def settle_tables(world, season: int) -> list[tuple[str, float, str]]:
    """Season end: first-class tables (top = title, second = runner-up)."""
    from ..fixtures import standings
    out = []
    for b, dd in sorted(world.lifecycle_config.get("domestic", {}).items()):
        if dd.get("matches", {}).get("fc", 0) <= 0:
            continue
        tab = standings(world, f"dom-{b}-fc-{season}")
        if not tab or not tab[0]["p"]:
            continue
        comp = world.competitions.get(f"dom-{b}-fc")
        name = comp.name if comp else "first-class competition"
        if tab[0]["team"] in world.orgs:
            _trophy(world, tab[0]["team"])
        _pay(world, out, tab[0]["team"], INF.tournament_reward(world, tab[0]["team"], "domestic", "fc", "title"), f"won the {name}")
        if len(tab) > 1:
            _pay(world, out, tab[1]["team"], INF.tournament_reward(world, tab[1]["team"], "domestic", "fc", "final"),
                 f"runners-up in the {name}")
    return out
