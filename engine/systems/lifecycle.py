"""
Lifecycle system.

Any day: training orders from managers ({"training": {player_id: {"attribute": a} |
{"format": f} | null | {"auto": true}}}) for players registered with one of their teams: a focus (or none) is his
manager's by hand, {"auto": true} hands him back to the coaches; {"position": 1 / 3-7 | null} sets the batting
position he trains in instead (Player.bat_position: domestic clubs bat him there). End of each week: every player
not on hand-set training gets the coaches' focus for the season (engine/lifecycle/training.py), then weeks trained
are counted. After every match (matches system) the players' estimates take in their season-to-date
evidence. End of the scouting week (early January): every domestic club's scouted prospects for next season
(engine/lifecycle/scouting.py). End of the last week of the cricket season (engine/dates.py): playing time -> season update for every
player (the season's evidence, development, history, next season's start) -> batting-position experience fades -> retirements (engine/people/retirement.py closes the season's talks) -> the
clubs sign from their prospects (the rest are gone); associates without a domestic game replace their retirements.
"""
from __future__ import annotations

import numpy as np

from ..events import Event
from ..lifecycle import model as LM
from ..lifecycle.playing import from_matches, season_playing
from ..lifecycle import scouting as SC
from ..lifecycle import training as TR
from ..lifecycle.population import national_intake, retirements
from ..lifecycle.evidence import season_levels, season_observations
from ..bowler_tiers import update_from_log
from ..keepers import ensure_per_team
from ..lifecycle.season import decay_position_experience, season_update
from ..org.economy import development_factors
from ..people import retirement as RET
from ..match.sim import model as match_model
from ..model import WEEKS_PER_SEASON
from ..selection import TRAIN_POSITIONS


class LifecycleSystem:
    name = "lifecycle"
    accepts = ("training",)

    def take(self, world, ctx) -> None:
        if world.lifecycle_config:
            self._training_orders(world, ctx)

    def on_week_end(self, world, ctx) -> None:
        if not world.lifecycle_config:
            return
        TR.apply_auto(world, ctx.date.cricket_season)
        tw = world.meta.setdefault("training_weeks", {})
        for k in sorted(world.players):
            t = world.players[k].training
            if t and not world.players[k].retired:
                key = f"{k}|{t.get('attribute') or 'fmt:' + t.get('format', '')}"
                tw[key] = tw.get(key, 0) + 1
        if ctx.date.season_week == SC.settings(world.lifecycle_config)["week"]:
            rng = np.random.default_rng(int(ctx.rng.random() * 2 ** 63))
            found = SC.scout(world, LM.load(), world.lifecycle_config, rng)
            for tid in sorted(found):
                if world.teams[tid].manager != "ai":
                    ctx.events.append(Event("prospects_scouted", ctx.date.season, ctx.date.week,
                                            data=dict(team=tid, n=found[tid]), actors=[tid]))
        if not ctx.date.season_last_week:
            return
        L, cfg, season = LM.load(), world.lifecycle_config, ctx.date.cricket_season
        rng = np.random.default_rng(int(ctx.rng.random() * 2 ** 63))
        training = {}
        for key, weeks in tw.items():
            pid, focus = key.split("|", 1)
            t = {"format": focus[4:]} if focus.startswith("fmt:") else {"attribute": focus}
            t["share"] = min(1.0, weeks / WEEKS_PER_SEASON)
            training[pid] = t
        evidence, levels = None, None
        world.meta.pop("season_draw", None)              # per-match skill draws (calibration only)
        if world.meta.get("match_sim"):
            play = from_matches(world, cfg, world.meta.pop("season_play", {}))     # the matches actually played
            M = match_model()
            levels = season_levels(world.meta.get("season_ev", {}))
            evidence = season_observations(world.meta.pop("season_ev", {}), dict(
                cv2=M["cv2"], ability_weights=M["ability_weights"], fatigue=M.get("fatigue", {}),
                types={k: p.bowl_type for k, p in world.players.items()}))
        else:
            play = season_playing(world, L, cfg, cfg["domestic"], season)        # estimate (no match system)
        season_update(world, L, cfg, season, play, rng, training=training, evidence=evidence,
                      factors=development_factors(world) if world.orgs else None, levels=levels)
        world.meta["training_weeks"] = {}
        live = sorted(k for k, p in world.players.items() if not p.retired)
        decay_position_experience(world, live, L.raw["source"].get("position_decay", 0.75))
        if cfg.get("selection_rules"):                                  # who bowls how much, from the game's own matches
            update_from_log(world, season)
        gone, steps = retirements(world, L, cfg, season, play, rng)
        RET.settle(world, season, play, steps)
        signed, for_you = SC.sign(world, L, cfg)                        # scouted youngsters (academies already shaped them)
        new = signed + national_intake(world, L, cfg, season + 1, rng)
        for tid, names in for_you:
            ctx.events.append(Event("prospects_signed", ctx.date.season, ctx.date.week,
                                    data=dict(team=tid, names=names, auto=True), actors=[tid]))
        ensure_per_team(world)                                          # keepers among the new generation
        played = [v for v in play.values()]
        ctx.events.append(Event("season_review", ctx.date.season, ctx.date.week, data=dict(season=season,
            players=sum(1 for p in world.players.values() if not p.retired), played=len(played),
            retired=len(gone), debutants=len(new))))
        for k in gone:
            p = world.players[k]
            ctx.events.append(Event("player_retired", ctx.date.season, ctx.date.week,
                                    data=dict(name=p.name, age=season - (p.birth_year or season)), actors=[k]))
        for k, f, scope, teams in steps:
            p = world.players[k]
            ctx.events.append(Event("player_retired_format", ctx.date.season, ctx.date.week,
                                    data=dict(name=p.name, age=season - (p.birth_year or season), format=f, scope=scope),
                                    actors=[k] + teams))

    @staticmethod
    def _training_orders(world, ctx) -> None:
        mine = {}
        for t in world.teams.values():
            if t.manager != "ai":
                mine.setdefault(t.manager, set()).add(t.id)
        L = LM.load()
        for manager, orders in sorted(ctx.decisions.items()):
            for pid, focus in sorted((orders.get("training") or {}).items()):
                p = world.players.get(pid)
                ok = p is not None and any(r.team in mine.get(manager, ()) for r in world.registrations_of(pid))
                if ok and focus is not None and "position" in focus:       # a batting position, beside the focus
                    if focus["position"] is None or focus["position"] in TRAIN_POSITIONS:
                        p.bat_position = focus["position"]
                        ctx.events.append(Event("training_set", ctx.date.season, ctx.date.week,
                                                data=dict(focus=focus), actors=[pid]))
                        continue
                    ok = False
                if ok and focus is not None and focus.get("auto"):
                    TR.set_manual(world, pid, False)
                    p.training = TR.auto_focus(world, p)
                    world.meta.setdefault("training_auto", {})[pid] = ctx.date.cricket_season
                    ctx.events.append(Event("training_set", ctx.date.season, ctx.date.week,
                                            data=dict(focus=dict(p.training or {}, auto=True)), actors=[pid]))
                    continue
                if ok and focus is not None:
                    ok = (focus.get("attribute") in L.attrs and focus["attribute"] in p.state) or \
                         focus.get("format") in ("t20", "odi", "test")
                if not ok:
                    ctx.events.append(Event("training_rejected", ctx.date.season, ctx.date.week,
                                            data=dict(manager=manager, player=pid, focus=focus)))
                    continue
                p.training = focus
                TR.set_manual(world, pid, True)
                ctx.events.append(Event("training_set", ctx.date.season, ctx.date.week,
                                        data=dict(focus=focus), actors=[pid]))
