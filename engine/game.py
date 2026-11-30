"""
Single-manager game loop helpers.

prepare(world)    makes sure the current week has started (FTP, league editions, NOCs, fixtures,
                  AI squads), so a manager can see today's games and pick an XI. Idempotent.
play_day(world, manager, orders)            one daily tick with the manager's decisions.
advance(world, manager, orders, until)      plays day by day until something needs the manager
                                            (see stop_reason), or a single day.
play_week(...)                              the rest of the week (tools and tests).

What counts as news for a manager (the inbox) and what stops the clock are data here, so the
webapp, AI managers and a future multiplayer server share one definition.
"""
from __future__ import annotations

from .dates import abs_day, d_abs
from .tick import advance_day, start_week

NEWS_ALWAYS = {"match_result", "squad_set", "training_set", "ftp_published", "season_review"}
NEWS_IF_MINE = {"player_retired", "player_retired_format", "player_franchise_only", "tour_start", "icc_event_start", "league_start",
                "franchise_signings", "noc_decisions", "squad_needed",
                # organisation layer: contracts, market, people, board
                "contracts_settled", "offer_made", "offer_accepted", "offer_rejected", "player_released", "renewal_choice",
                "central_contracts", "central_contract_declined", "retention_window", "retentions_done", "retain_set",
                "auction_open", "draft_open", "market_closed", "loan_agreed", "loan_ended",
                "player_demand", "demand_resolved", "captain_set", "player_mulls_retirement", "retire_talk",
                "noc_policy_set", "noc_override_set", "budget_set", "debt_warning", "debt_crisis",
                "stadium_started", "stadium_cancelled", "stadium_done",
                "objectives_set", "objective_result", "objective_changed", "confidence_warning", "change_of_direction",
                "board_ultimatum", "ultimatum_final", "ultimatum_lifted", "manager_sacked",
                "proposal_open", "proposal_result", "vote_cast", "tour_proposed", "tour_proposal_result", "domestic_level",
                "prospects_scouted", "prospects_signed", "domestic_setup_started", "domestic_founded",
                "trade_done", "trade_offer"}
STOP_ALWAYS = {"match_result", "ftp_published", "season_review"}       # (match_result only reaches managers it involves)
STOP_IF_MINE = {"tour_start", "icc_event_start", "league_start", "squad_needed", "player_franchise_only",
                "auction_open", "draft_open", "retention_window", "player_demand", "player_mulls_retirement",
                "confidence_warning", "change_of_direction", "debt_crisis", "objectives_set",
                "objective_result", "board_ultimatum", "ultimatum_final", "manager_sacked", "trade_offer"}
STOP_IF_ASKED = {"proposal_open": "proposer", "tour_proposed": "opponent"}   # stop when someone else asks him
MAX_DAYS = 7 * 26                                                      # never run more than half a season unattended
QUIET = ("tour_start", "icc_event_start", "league_start", "league_end")


def managed_teams(world, manager: str) -> set[str]:
    return {t.id for t in world.teams.values() if t.manager == manager}


def concerns(world, manager: str, e, players: set[str] | None = None) -> bool:
    """Does this event involve one of the manager's teams (or players, if given)?"""
    mine = managed_teams(world, manager)
    return any(a in mine or (players is not None and a in players) for a in e.actors)


def is_news(world, manager: str, e, players: set[str] | None = None) -> bool:
    if e.kind.endswith("_rejected") and e.data.get("manager") == manager:
        return True
    return e.kind in NEWS_ALWAYS or (e.kind in NEWS_IF_MINE and concerns(world, manager, e, players))


def todays_matches(world, manager: str) -> list[dict]:
    """The manager's fixtures still to be played today."""
    mine = managed_teams(world, manager)
    today = abs_day(world.date.season, world.date.week, world.date.day)
    return sorted((f for f in world.fixtures.values() if f["status"] == "scheduled" and d_abs(f["date"]) == today
                   and (f["home"] in mine or f["away"] in mine)), key=lambda f: f["id"])


def next_match(world, manager: str) -> dict | None:
    mine = managed_teams(world, manager)
    today = abs_day(world.date.season, world.date.week, world.date.day)
    fx = [f for f in world.fixtures.values() if f["status"] == "scheduled" and d_abs(f["date"]) >= today
          and (f["home"] in mine or f["away"] in mine)]
    return min(fx, key=lambda f: (d_abs(f["date"]), f["id"]), default=None)


def stop_reason(world, manager: str, events: list) -> str | None:
    """Why the clock should stop after a day (None = keep going)."""
    for e in events:
        if e.kind in STOP_ALWAYS and (e.kind != "match_result" or concerns(world, manager, e)):
            return e.kind
        if e.kind in STOP_IF_MINE and concerns(world, manager, e):
            return e.kind
        if e.kind in STOP_IF_ASKED and concerns(world, manager, e):
            mine = managed_teams(world, manager)
            asker = e.data.get(STOP_IF_ASKED[e.kind])
            if (e.kind == "proposal_open" and asker not in mine) or (e.kind == "tour_proposed" and asker in mine):
                return e.kind
    if todays_matches(world, manager):
        return "match_day"
    return None


def prepare(world) -> list:
    """Starts the current week if it has not started. Returns its events (e.g. NOC decisions, signings)."""
    return [e for e in start_week(world) if e.kind not in QUIET]


def _orders(xi=None, squads=None, training=None) -> dict:
    return {k: v for k, v in (("xi", xi), ("squads", squads), ("training", training)) if v}


def play_day(world, manager: str, xi: dict | None = None, squads: dict | None = None, training: dict | None = None):
    orders = _orders(xi, squads, training)
    return advance_day(world, {manager: orders} if orders else {})


def advance(world, manager: str, xi: dict | None = None, until: str = "stop", max_days: int = MAX_DAYS,
            orders: dict | None = None) -> dict:
    """
    until="day": one day. until="stop": day by day until stop_reason fires (the manager's match day,
    one of his results, a tour / league starting for him, a squad to pick, the season review ...).
    Today is always played first, with the manager's XI for today's games and any queued orders.
    -> {"events", "days", "reason"}
    """
    events, days, reason = [], 0, None
    orders = {**(orders or {}), **_orders(xi)}           # queued orders (offers, proposals ...) go in on the first day
    while True:
        ev = advance_day(world, {manager: orders} if orders else {})
        orders = {}
        events += ev
        days += 1
        reason = stop_reason(world, manager, ev)
        if until == "day" or reason or days >= max_days:
            break
    return dict(events=events, days=days, reason=reason or ("day" if until == "day" else "limit"))   # "day": nothing needs him yet


def play_week(world, manager: str, xi: dict | None = None, squads: dict | None = None, training: dict | None = None):
    """The rest of the current week, day by day (decisions taken on the first day)."""
    events, start = [], (world.date.season, world.date.week)
    orders = _orders(xi, squads, training)
    while (world.date.season, world.date.week) == start:
        events += advance_day(world, {manager: orders} if orders else {})
        orders = {}
    return events + prepare(world)
