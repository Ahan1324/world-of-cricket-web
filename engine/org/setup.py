"""
The organisation layer for a new world (and for saves made before it): an organisation per team,
contract terms on every registration, each board's central contracts, and every player's first drivers and
relationships (engine/people). Deterministic per world seed.
"""
from __future__ import annotations

import random

from . import load_default_config
from .common import normal_revenue

ORG_VERSION = 2
INFLUENCE_VERSION = 3          # 2: influence from series and titles, stakes-scaled costs, continuous priorities; 3: negative influence, ultimatums
CONTRACTS_VERSION = 1          # 1: real central contracts, tenure and drop costs for squads, a captain per format
ECONOMY_VERSION = 1            # 1: levers against the start's spend, normal revenue from earnings, autopilot


def new_org(world, tid: str) -> dict:
    C = world.org_config
    t = world.teams[tid]
    I, E, F = C["influence"]["start"], C["economy"], C["economy"]["fans"]
    normal = normal_revenue(world, tid)
    cash = E["autopilot"]["reserve"][t.kind]
    if t.kind == "national":
        cp = world.ftp_config["boards"].get(tid, {}).get("commercial_power", 30)
        infl, fans = I["national_base"] + I["national_power"] * cp / 100, F["national_base"] + F["national_power"] * cp / 100
    elif t.kind == "franchise":
        from .common import league_of
        att = world.ftp_config["leagues"].get(league_of(world, tid), {}).get("attractiveness", 50)
        infl, fans = I["franchise_base"] + I["franchise_attract"] * att / 100, F["franchise_base"] + F["franchise_attract"] * att / 100
    else:
        infl, fans = I["domestic"], F["domestic"]
    shares = E["budget_shares"][t.kind]
    budget = {k: round(normal * v, -3) for k, v in shares.items()}
    if t.kind == "national":
        budget["domestic_grants"] = round(normal * E["boards"].get(tid, {}).get("domestic_grants", 0.1), -3)
    org = dict(kind=t.kind, normal=round(normal, -3), cash=round(normal * cash, -3), influence=round(infl, 1),
               confidence=C["influence"]["confidence"]["start"], fans=round(fans, 1), fans_start=round(fans, 1),
               facilities=50.0, academy=50.0, staff=50.0, lever_ref={k: budget[k] for k in shares}, autopilot=True,
               budget=budget, ledger={}, history=[],
               captain={}, reputation=0.0, influence_log=[], trophies={})
    from ..people.drivers import num_fans_start
    org["num_fans_start"] = org["num_fans"] = num_fans_start(world, tid)
    if t.kind == "national":
        org.update(noc_overrides={}, declined=[], domestic_level=None)
    return org


def init_people(world) -> None:
    """Every player's first drivers, and relationships set straight to their targets (nothing random: a
    relationship is what his situation gives him)."""
    from ..events import Event
    from ..people.relations import set_relation
    from ..systems.people import weekly
    weekly(world, None, [], lambda kind, data, actors: Event(kind, 0, 0, data=data, actors=actors), act=False)
    for p in world.players.values():
        for tid, drv in p.drivers.items():
            set_relation(world, p, tid, drv["target"])
    world.politics["demands"] = {}


def setup_world(world) -> None:
    """Everything the organisation layer needs on a world that has none of it yet."""
    from ..market.contracts import ai_grades, award, award_real, seed_contracts
    from ..people.actions import ai_captains
    if not world.org_config:
        world.org_config = load_default_config()
    elif world.meta.get("org_version", 0) < ORG_VERSION:      # a save from the first people model
        fresh = load_default_config()
        for part in ("people", "influence", "objectives"):
            world.org_config[part] = fresh[part]
        for part, d in fresh.items():
            for k, v in d.items():
                world.org_config.setdefault(part, {}).setdefault(k, v)
        world.org_config["market"]["player_choice"] = fresh["market"]["player_choice"]
    for tid in sorted(world.teams):
        if tid not in world.orgs:
            world.orgs[tid] = new_org(world, tid)
    seed_contracts(world, random.Random(f"{world.seed}|contracts"))
    crng = random.Random(f"{world.seed}|central")
    for b in sorted(t.id for t in world.teams.values() if t.kind == "national"):
        if not award_real(world, b, crng):
            award(world, b, ai_grades(world, b), crng, react=False)
    apply_real_captains(world)
    for tid in sorted(world.orgs):
        if tid in world.teams:
            ai_captains(world, tid, world.date)
    from .economy import wage_bill
    for tid, org in sorted(world.orgs.items()):
        org["budget"]["wages"] = round(max(wage_bill(world, tid) * 1.15, org["normal"] * 0.05), -3)
    for k in ("rooms", "offers", "history", "loans"):
        world.market.setdefault(k, {} if k != "history" else [])
    for k in ("proposals", "tours", "demands"):
        world.politics.setdefault(k, {})
    world.politics.setdefault("seq", 0)
    init_people(world)
    world.meta["org_version"] = ORG_VERSION
    world.meta["influence_version"] = INFLUENCE_VERSION
    world.meta["economy_version"] = ECONOMY_VERSION


def load_real_captains() -> list[tuple[str, str, str]]:
    """(team, format, player) from data/manual/captains.csv: the real captains at the game's start, entered by hand."""
    import csv
    from ..paths import DATA
    f = DATA / "manual" / "captains.csv"
    if not f.exists():
        return []
    with f.open(encoding="utf-8") as fh:
        return [(r["team"].strip(), r["format"].strip(), r["player_id"].strip())
                for r in csv.DictReader(fh) if r.get("team") and r.get("player_id")]


def apply_real_captains(world) -> None:
    """The real captains (a row whose team or player is not in the world, or who has retired, is skipped; the AI
    fills the rest)."""
    for tid, fmt, pid in load_real_captains():
        p = world.players.get(pid)
        if tid in world.orgs and tid in world.teams and p is not None and not p.retired:
            world.orgs[tid].setdefault("captain", {})[fmt] = pid


def migrate_contracts(world, tenure: dict) -> None:
    """A save from before real contracts: the real lists and their retainers, squad tenure (the real records, then
    each squad as it stands), a captain in every format. Its squads stay until they are next picked."""
    from ..market.contracts import award_real
    from ..people.actions import ai_captains
    from .economy import wage_bill
    from .squads import note, seed_tenure
    fresh = load_default_config()
    world.org_config["central_contracts"] = fresh["central_contracts"]
    world.org_config["economy"]["central_contracts"] = fresh["economy"]["central_contracts"]
    world.org_config["influence"]["squad_drop"] = fresh["influence"]["squad_drop"]
    crng = random.Random(f"{world.seed}|central")
    nats = sorted(t.id for t in world.teams.values() if t.kind == "national")
    for b in nats:
        if award_real(world, b, crng):
            org = world.orgs[b]
            org["budget"]["wages"] = round(max(wage_bill(world, b) * 1.15, org["normal"] * 0.05), -3)
    seed_tenure(world, tenure)
    for b in nats:
        for fmt, ids in world.squads.get(b, {}).items():
            note(world, b, fmt, ids)
    for tid in sorted(world.orgs):
        if tid in world.teams:
            ai_captains(world, tid, world.date)
    world.meta["contracts_version"] = CONTRACTS_VERSION


def migrate_economy(world) -> None:
    """A save from before economy version 1: the new economy settings, each lever's 50 fixed at today's default spend,
    the fitted overheads, and autopilot on for AI sides (a manager keeps the current budget until switching it on)."""
    fresh = load_default_config()
    E, FE = world.org_config["economy"], fresh["economy"]
    for k in ("autopilot", "normal"):
        E[k] = FE[k]
    for part in ("boards", "leagues", "domestic"):          # overheads fitted to the new economy; new club entries
        for name, row in FE[part].items():
            if name not in E[part]:
                E[part][name] = dict(row)
            else:
                E[part][name]["overhead"] = row["overhead"]
                for k, v in row.items():
                    E[part][name].setdefault(k, v)
    world.org_config["market"]["domestic_wages"].setdefault("default", fresh["market"]["domestic_wages"]["default"])
    world.org_config.setdefault("development", fresh["development"])["full_member"].setdefault(
        "icc_share", fresh["development"]["full_member"]["icc_share"])
    for tid, org in sorted(world.orgs.items()):
        if tid not in world.teams:
            continue
        shares = E["budget_shares"][org["kind"]]
        org["lever_ref"] = {k: round(org["normal"] * v, -3) for k, v in shares.items()}
        org["autopilot"] = world.teams[tid].manager == "ai"
    world.meta["economy_version"] = ECONOMY_VERSION


def ensure_governance(world) -> None:
    """The governance settings (data/org/governance.json) for a save made before them; what a save has is kept."""
    if not world.org_config:
        return
    fresh = load_default_config()
    G = world.org_config.setdefault("governance", {})
    for k, v in fresh["governance"].items():
        G.setdefault(k, v)
    world.org_config.setdefault("development", fresh["development"])


def ensure_market_rules(world) -> None:
    """Market settings added since a save was made (league calendars, auction sets, currency): missing keys come from
    data/org/market.json; rules the save already has (perhaps changed by proposals) stay."""
    if not world.org_config or "market" not in world.org_config:
        return
    full = load_default_config()
    fresh, M = full["market"], world.org_config["market"]
    events = world.org_config.get("people", {}).get("memory", {}).get("events")
    if events is not None:                               # memory events the market adds (traded_against_will)
        for k, v in full["people"]["memory"]["events"].items():
            events.setdefault(k, v)
    intents = world.org_config.get("people", {}).get("intentions")
    if intents is not None:                              # renewal and extension terms (talks_week, extension_deadline)
        for k, v in full["people"]["intentions"].items():
            intents.setdefault(k, v)
    for k, v in fresh.items():
        if isinstance(v, dict) and isinstance(M.get(k), dict):
            for k2, v2 in v.items():
                if k == "leagues" and isinstance(v2, dict) and isinstance(M[k].get(k2), dict):
                    for k3, v3 in v2.items():
                        M[k][k2].setdefault(k3, v3)
                else:
                    M[k].setdefault(k2, v2)
        else:
            M.setdefault(k, v)
    M["trades"] = fresh["trades"]                        # design settings no motion changes: always the file's


def migrate_influence(world) -> None:
    """A save from an older influence version: the new influence and priorities settings replace the old ones (balances,
    confidence and logs are kept); the old discrete objectives go and the priorities start from where the season is."""
    fresh = load_default_config()
    for part in ("influence", "objectives"):
        world.org_config[part] = fresh[part]
    for org in world.orgs.values():
        for k in ("objectives", "objectives_past"):
            org.pop(k, None)
    from . import objectives as OBJ
    cache, summary = OBJ.week_cache(world), OBJ.season_summary(world, world.date.cricket_season)
    for tid in sorted(world.orgs):
        if tid in world.teams:
            OBJ.evaluate(world, tid, summary, cache)
    world.meta["influence_version"] = INFLUENCE_VERSION


def ensure_new_teams(world) -> None:
    """Organisations for teams created since (cheap; called weekly)."""
    for tid, t in world.teams.items():
        if tid not in world.orgs and t.kind != "defunct":
            world.orgs[tid] = new_org(world, tid)
