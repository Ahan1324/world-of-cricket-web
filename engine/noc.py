"""
No-objection certificates: who actually plays a franchise league edition.

For every player registered with a team in the edition, before it starts:
  home league (his board runs it)  -> no NOC; if his national side plays during it, national duty
  franchise-only / no national tie -> plays freely
  foreign league                   -> asks his board for an NOC:
     desire   = attractiveness/100 x (0.7 + 0.3 x age factor) x (1 + max(0, -relation)/100)
     pull     = pull_base + pull_slope x relation/100   (how much he wants national duty)
     clash    = days his national side is busy during the edition
     He wants to skip national duty when clash and desire > pull.
     Board policy for this league (boards[b].noc[league] or noc.default):
       never          refuse
       always         grant
       no_clash       grant only if he isn't skipping national duty
       core_no_clash  as no_clash for the board's core players, grant otherwise
     plus max_foreign_leagues NOCs per season.
  Results: granted (misses clashing national days), partial (plays the league around national
  duty), refused. A refusal he wanted costs relation; once relation is below the
  franchise_only_threshold each refusal may make him quit international cricket (franchise-only).
"""
from __future__ import annotations

import random

from .dates import d_abs
from .ftp.strength import top_players


def edition_rng(world, edition_id: str) -> random.Random:
    return random.Random(f"{world.seed}|noc|{edition_id}")


def national_days(world, team: str) -> set[int]:
    """Absolute days the national side is busy, from every published FTP cycle."""
    out = set()
    for ftp in world.ftp.get("cycles", {}).values():
        for t in ftp["tours"]:
            if team in t["teams"]:
                for s in t["series"]:
                    out.update(range(d_abs(s["start"]), d_abs(s["end"]) + 1))
        for e in ftp["events"]:
            if team in (e.get("field") or e["participants"]) and e["reservation"] == "hard":
                a = d_abs(e["start"])
                out.update(range(a, a + 7 * e["weeks"]))
    return out


def desire(world, player, league: str, season: int) -> float:
    """How much he wants this league (0-1). With the organisation layer: from his league appeal
    (engine/people/intentions.desire)."""
    if world.orgs and league in world.org_config["market"]["leagues"]:
        from .people.intentions import desire as appeal_desire
        return appeal_desire(world, player, league)
    P, L = world.ftp_config["noc"], world.ftp_config["leagues"][league]
    age = player.age_in(season)
    af = 0.5 if age is None else min(1.0, max(0.0, (age - P["age_factor_from"]) / P["age_factor_span"]))
    return L["attractiveness"] / 100 * (0.7 + 0.3 * af) * (1 + max(0, -player.board_relation) / 100)


def national_pull(world, player, board: str | None = None) -> float:
    """How much he wants national duty; a player without a central contract feels less of it."""
    P = world.ftp_config["noc"]
    pull = P["pull_base"] + P["pull_slope"] * player.board_relation / 100
    if world.orgs:
        from .people.intentions import pull as relation_pull
        pull = relation_pull(world, player)
    if board and world.orgs:
        from .market.contracts import is_contracted
        if not is_contracted(world, player.id, board):
            pull -= P.get("uncontracted_pull", 0.15)
    return pull


def override(world, board: str, lg: str, pid: str) -> str | None:
    """The board's ruling for this player and league: an NOC override ('grant' / 'partial' / 'refuse'), else None
    (the policy decides)."""
    org = world.orgs.get(board) if world.orgs else None
    if not org:
        return None
    ov = org.get("noc_overrides", {})
    return ov.get(f"{lg}|{pid}") or ov.get(f"*|{pid}")


def ruling_for(world, p, lg: str, season: int, nat: str, clash: int, granted: dict, core_cache: dict) -> tuple[str, str, dict]:
    """His board's answer to an NOC request for a foreign league (no side effects): (status, reason, details)."""
    P = world.ftp_config["noc"]
    noc = world.ftp_config["boards"].get(nat, {}).get("noc", {})
    policy = noc.get(lg, noc.get("default", "always"))
    maxf = noc.get("max_foreign_leagues", 99)
    want = desire(world, p, lg, season)
    pull = national_pull(world, p, nat)
    skip = clash > 0 and want > pull
    key = f"{season}|{p.id}"
    ruling = override(world, nat, lg, p.id)
    if ruling == "refuse":
        status, reason = "refused", "the board refused his NOC (override)"
    elif ruling == "grant":
        status, reason = "granted", "the board released him (override)" + ("; misses national matches" if skip else "")
    elif ruling == "partial":
        status, reason = "partial", "released around national duty (board's condition)"
    elif policy == "never":
        status, reason = "refused", "board does not release players for this league"
    elif granted.get(key, 0) >= maxf:
        status, reason = "refused", f"already has {maxf} foreign-league NOCs this season"
    elif not clash:
        status, reason = "granted", "no clash with national duty"
    elif not skip:
        status, reason = "partial", "plays around national duty (prefers playing for his country)"
    elif policy == "always":
        status, reason = "granted", "board always releases; misses national matches"
    elif policy == "no_clash":
        status, reason = "refused", "clashes with national duty"
    else:
        core = core_cache.setdefault(nat, set(top_players(world, nat, P["core_size"])))
        status, reason = (("refused", "core player needed for national duty") if p.id in core
                          else ("granted", "not a core player; released"))
    return status, reason, dict(policy=policy, desire=round(want, 3), pull=round(pull, 3), wants_skip=skip)


def predicted(world, p, lg: str, season: int, lo: int, hi: int, cache: dict | None = None) -> str:
    """What his NOC request for this edition (days lo..hi) would get: home / free / granted / partial / refused."""
    nat = world.national_team_of(p.id)
    if nat is None or p.franchise_only:
        return "free"
    if nat == world.ftp_config["leagues"][lg]["home_board"]:
        return "home"
    cache = cache if cache is not None else {}
    busy = cache.setdefault(("busy", nat), national_days(world, nat))
    clash = sum(1 for d in busy if lo <= d <= hi)
    return ruling_for(world, p, lg, season, nat, clash, world.noc.get("granted", {}), cache.setdefault("core", {}))[0]


def resolve_edition(world, ed: dict, rng: random.Random) -> list[dict]:
    """Decides every NOC for the edition, updates relations / registrations, stores ed['noc']."""
    P, lg = world.ftp_config["noc"], ed["league"]
    home = world.ftp_config["leagues"][lg]["home_board"]
    lo, hi = d_abs(ed["start"]), d_abs(ed["end"])
    teams = set(world.competitions[lg].teams)
    granted = world.noc.setdefault("granted", {})
    core_cache: dict[str, set] = {}
    busy_cache: dict[str, set] = {}
    out = []
    for r in sorted((r for r in world.registrations if r.team in teams), key=lambda r: r.player):
        p = world.players[r.player]
        nat = world.national_team_of(p.id)
        row = dict(player=p.id, name=p.name, franchise=r.team, board=nat, clash_days=0, policy=None,
                   desire=None, pull=None, wants_skip=False, relation_before=p.board_relation)
        if nat is None or p.franchise_only:
            row.update(status="free", reason="no national tie" if nat is None else "franchise-only player")
            row["relation_after"] = p.board_relation
            out.append(row)
            continue
        if nat not in busy_cache:
            busy_cache[nat] = national_days(world, nat)
        clash = sum(1 for d in busy_cache[nat] if lo <= d <= hi)
        row["clash_days"] = clash
        if nat == home:
            row.update(status="home_national_duty" if clash else "home",
                       reason="home league: national duty first" if clash else "home league, no NOC needed",
                       relation_after=p.board_relation)
            out.append(row)
            continue
        status, reason, extra = ruling_for(world, p, lg, ed["season"], nat, clash, granted, core_cache)
        row.update(extra)
        key = f"{ed['season']}|{p.id}"
        want, skip = extra["desire"], extra["wants_skip"]
        if status == "granted":
            granted[key] = granted.get(key, 0) + 1
        if world.orgs:                              # the people layer: he remembers it (engine/people/relations.py)
            from .people.relations import remember
            if status == "granted":
                remember(world, p, nat, "noc_granted")
            elif status == "partial":
                remember(world, p, nat, "noc_partial")
            else:
                remember(world, p, nat, "noc_refused", max(want, 0.25) * (1.5 if skip else 1.0))
        elif status == "granted":
            p.board_relation = min(100, p.board_relation + P["grant_gain"])
        elif status == "partial":
            p.board_relation = min(100, p.board_relation + P["partial_gain"])
        else:
            p.board_relation = max(-100, p.board_relation - round(P["refusal_hit"] * want * (1.5 if skip else 1.0)))
        if status not in ("granted", "partial"):
            if p.board_relation < P["franchise_only_threshold"]:
                chance = (P["franchise_only_threshold"] - p.board_relation) * P["franchise_only_chance_per_point"]
                if rng.random() < chance:
                    p.franchise_only = True
                    world.registrations = [x for x in world.registrations if not (x.player == p.id and x.kind == "national")]
                    status, reason = "quit_international", reason + "; relation broke down, he becomes a franchise-only player"
        row.update(status=status, reason=reason, relation_after=p.board_relation)
        out.append(row)
    ed["noc"] = out
    return out
