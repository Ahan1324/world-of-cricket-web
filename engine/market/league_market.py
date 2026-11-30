"""
A franchise league's market before each edition, by the league's own rules (world.org_config["market"]["leagues"]).

Timeline (weeks before the edition starts, from the league's calendar: the real-life one where it has one,
else window = lead + 4, retention = lead + 1, market = lead with lead = market_lead_weeks):
  window     retention window opens (news for a manager's franchise, with the deadline)
  retention  the deadline: contracts close. In a mega year every contract ends and each franchise keeps up to
             `retentions` (capped / uncapped limits), at the retention slabs; in an auction league's other years
             it keeps whoever it likes at their current terms; elsewhere only contracts in their last season end
             and up to `retentions` of them are kept. A manager's list (default: everyone outside a mega year),
             else the AI's. The rest join the pool
  market     the auction, draft or signing round. If a manager's franchise is in the league a live room opens
             (the clock stops until it closes); otherwise it resolves at once
  5          franchises below squad_min sign the best unsigned eligible players at the floor price
  3          replacements: after the NOCs, a franchise with fewer than squad_min available players signs
             short-term replacements
A window that opens after the real deadline (a new game's first edition) still gives NOTICE_WEEKS to choose.
The pool: players not signed in this league whose board does not refuse NOCs for it (home players always),
good enough (pool_min_z) and willing (their NOC desire).

Auctions with `sets` run as the IPL does: marquee sets in a mega year, then capped and uncapped batters,
all-rounders, keepers, pace and spin in sets (each in a seeded random order), then (`accelerated`) up to
accelerated_rounds rounds of the unsold players any team nominates (a manager names his first; the room waits), else
one second round of every unsold player below his base. Bids climb a ladder (rupee increments in an INR league); in a
mega year a right-to-match card lets a player's last team match the final bid, after the winner's one final raise.
The AI teams decide by engine/market/auction_ai.py. Every auction runs as a room (an AI-only one headless): each lot
holds the AI teams' limits and their bids from the current price as a tape; a manager's bid applies the bids he has
watched and adds his own, and the AI answers with a new tape; the hammer applies the rest of the tape.

Purse = yearly salary cap: every contract in the squad for that season counts against it (its `charge` where
the price and the wage differ: the overseas fee cap).
"""
from __future__ import annotations

import random

from ..dates import abs_week, w_abs, week_of
from ..events import Event
from ..fixtures import league_country, standings
from ..model import Registration
from ..org.common import player_z
from . import auction_ai as AI
from .contracts import make_terms
from .value import league_value

MARKET_STAGES = ("pending", "window", "retained", "live", "done", "topped", "replaced")
NOTICE_WEEKS = 2
SET_ROLES = ("BA", "AL", "WK", "FA", "SP")


def rules(world, lg: str) -> dict:
    return world.org_config["market"]["leagues"][lg]


def purse(world, lg: str, season: int) -> float:
    """The salary cap for an edition: purse as it stood in purse_season (the market's purse_base until a motion sets
    it), up purse_growth a season."""
    R, M = rules(world, lg), world.org_config["market"]
    g = R.get("purse_growth", M.get("purse_growth", 0.0))
    base = R.get("purse_season") or M.get("purse_base") or season
    return round(R["purse"] * (1 + g) ** (season - base), 2)


def cap_moved(world, lg: str, season: int, tid: str) -> float:
    """What trade fees have moved onto (> 0) or off a franchise's cap for an edition."""
    return world.market.get("cap_moves", {}).get(f"{lg}-{season}", {}).get(tid, 0.0)


def move_cap(world, lg: str, season: int, tid: str, amount: float) -> None:
    m = world.market.setdefault("cap_moves", {}).setdefault(f"{lg}-{season}", {})
    m[tid] = round(m.get(tid, 0.0) + amount, 2)


def is_mega(world, lg: str, season: int) -> bool:
    R = rules(world, lg)
    return bool(R["mega_every"]) and (season - R["mega_base"]) % R["mega_every"] == 0


def cycle_end(world, lg: str, season: int) -> int | None:
    """The last season before the next mega year (None when the league has none)."""
    R = rules(world, lg)
    if not R["mega_every"]:
        return None
    return season + (R["mega_base"] - season - 1) % R["mega_every"]


def calendar(world, lg: str, season: int) -> dict:
    """Weeks before the edition: the retention window opens, the deadline, the market."""
    R = rules(world, lg)
    lead = R["market_lead_weeks"]
    cal = dict(window=lead + 4, retention=lead + 1, market=lead)
    c = R.get("calendar") or {}
    cal.update({k: v for k, v in c.items() if k in cal})
    if is_mega(world, lg, season):
        cal.update(c.get("mega") or {})
    return cal


def schedule(cal: dict, start: int, now: int) -> dict:
    """Absolute weeks of the deadline (contracts close as that week starts) and the market. A window opening
    after the real deadline still gives NOTICE_WEEKS, the market following, both before the edition."""
    deadline, market = start - cal["retention"], start - cal["market"]
    if deadline < now + NOTICE_WEEKS:
        deadline = now + NOTICE_WEEKS
        market = max(market, deadline + min(NOTICE_WEEKS, cal["retention"] - cal["market"]))
    market = max(now, min(market, start - 1))
    return dict(deadline=max(now, min(deadline, market)), market_week=market)


def capped(world, pid: str) -> bool:
    """Has played international cricket (real records, then the game's own matches)."""
    return pid in world.meta.get("capped", {})


# ── money: USD inside; an INR league prices its auction in rupees ───────────
def inr_rate(world) -> float:
    return world.org_config["market"].get("currency", {}).get("inr_per_usd", 90)


def local_rate(world, lg: str) -> float | None:
    """Units of the league's auction currency per USD (None: USD with proportional steps)."""
    R = rules(world, lg)
    return inr_rate(world) if R.get("currency") == "INR" and R.get("increments") else None


def bid_after(world, lg: str, price: float) -> float:
    """The next bid on the league's ladder."""
    k = local_rate(world, lg)
    if k is None:
        return round_price(price + step(price, world.org_config["market"]["auction"]))
    x = round(price * k, -3)
    inc = next(s for upto, s in rules(world, lg)["increments"] if upto is None or x < upto)
    return (x + inc) / k


def clearing_price(world, lg: str, base: float, v1: float, v2: float) -> float:
    """An English auction on the ladder from base: the runner-up stays in while he can (v2); the winner (v1) pays
    the next step, or the runner-up's last bid when that step is beyond him."""
    p = base
    while bid_after(world, lg, p) <= v2 + 1e-6:
        p = bid_after(world, lg, p)
    n = bid_after(world, lg, p)
    return n if n <= v1 + 1e-6 else p


def snap_bid(world, lg: str, x: float, base: float) -> float:
    """The highest bid on the ladder from base that is at most x (base when x is below it)."""
    p = base
    while bid_after(world, lg, p) <= x + 1e-6:
        p = bid_after(world, lg, p)
    return p


def base_price(world, lg: str, value: float) -> float:
    """The base price he registers at: about 40% of his worth, on the league's slabs where it has them."""
    R = rules(world, lg)
    k = local_rate(world, lg)
    if k and R.get("base_prices"):
        x = value * 0.4 * k
        return max([b for b in R["base_prices"] if b <= x + 1e-6] or [R["base_prices"][0]]) / k
    return max(R["floor"], round_price(value * 0.4))


def overseas(world, p, lg: str) -> bool:
    return p.nationality != league_country(world, lg)


def nat_boards(world) -> dict[str, str]:
    """nationality -> national board id"""
    return {t.name: b for b, t in world.teams.items() if t.kind == "national"}


def barred(world, p, lg: str, nat_of: dict | None = None) -> bool:
    """His country's players are not signed by this league (rules' barred)."""
    bar = rules(world, lg).get("barred")
    return bool(bar) and (nat_of if nat_of is not None else nat_boards(world)).get(p.nationality) in bar


def eligible(world, p, lg: str, signed: set, nat_of: dict | None = None) -> bool:
    if not p.plays("t20") or not p.state or p.id in signed or p.placeholder:
        return False
    home = world.ftp_config["leagues"][lg]["home_board"]
    nat = (nat_of if nat_of is not None else nat_boards(world)).get(p.nationality)
    if barred(world, p, lg, nat_of):
        return False
    if nat is None or nat == home or p.franchise_only:
        return True
    noc = world.ftp_config["boards"].get(nat, {}).get("noc", {})
    return noc.get(lg, noc.get("default", "always")) != "never" and noc.get("max_foreign_leagues", 99) > 0


def league_regs(world, lg: str) -> dict[str, list]:
    out = {t: [] for t in world.competitions[lg].teams}
    for r in world.registrations:
        if r.competition == lg and r.team in out:
            out[r.team].append(r)
    return out


# ── team book: purse, places and needs during a market ───────────────────────
def charge(r) -> float:
    """What a contract costs against the purse."""
    t = r.terms or {}
    return t.get("charge", t.get("wage", 0))


def team_book(world, lg: str, season: int) -> dict:
    R = rules(world, lg)
    out = {}
    rtm = R.get("rtm", 0) if is_mega(world, lg, season) else 0
    for tid, regs in league_regs(world, lg).items():
        live = [r for r in regs if r.until is None or r.until >= season]
        ps = [world.players[r.player] for r in live if r.player in world.players]
        out[tid] = dict(purse=round(purse(world, lg, season) - cap_moved(world, lg, season, tid) - sum(charge(r) for r in live), 2),
                        count=len(live),
                        overseas=sum(overseas(world, p, lg) for p in ps), keep=sum(p.keeper for p in ps),
                        pace=sum(p.bowl_type == "pace" for p in ps), spin=sum(p.bowl_type == "spin" for p in ps),
                        bat=sum(p.bowl_type not in ("pace", "spin") for p in ps), rtm=rtm,
                        ids=[p.id for p in ps])
    return out


def need(book: dict, p) -> float:
    if p.keeper and book["keep"] < 2:
        return 1.0
    if p.bowl_type == "pace":
        return 1.0 if book["pace"] < 5 else -0.4 if book["pace"] >= 8 else 0.0
    if p.bowl_type == "spin":
        return 1.0 if book["spin"] < 3 else -0.4 if book["spin"] >= 5 else 0.0
    return 1.0 if book["bat"] < 7 else -0.4 if book["bat"] >= 10 else 0.0


def max_bid(world, lg: str, book: dict) -> float:
    R = rules(world, lg)
    still = max(0, R["squad_min"] - book["count"] - 1)
    return book["purse"] - R["floor"] * still


def can_take(world, lg: str, book: dict, p, price: float, relax_overseas: bool = False) -> bool:
    R = rules(world, lg)
    if book["count"] >= R["squad_max"] or price > max_bid(world, lg, book) + 1e-6:
        return False
    if overseas(world, p, lg) and book["overseas"] >= R["overseas_squad"] and not relax_overseas:
        return False
    return True


def valuation(world, eid: str, lg: str, tid: str, book: dict, p) -> float:
    """What an AI team would pay in a draft or a signing round: his worth scaled by need. (Auctions: auction_ai.)"""
    A = world.org_config["market"]["auction"]
    noise = max(0.5, random.Random(f"{world.seed}|val|{eid}|{tid}|{p.id}").gauss(1.0, A["noise"]))
    return league_value(world, p, lg) * (1 + A["need_weight"] * need(book, p)) * noise


def add_to_book(world, lg: str, book: dict, p, price: float) -> None:
    book["purse"] = round(book["purse"] - price, 2)
    book["count"] += 1
    book["overseas"] += overseas(world, p, lg)
    book["keep"] += p.keeper
    book.setdefault("ids", []).append(p.id)
    if p.bowl_type == "pace":
        book["pace"] += 1
    elif p.bowl_type == "spin":
        book["spin"] += 1
    else:
        book["bat"] += 1


def step(price: float, A: dict) -> float:
    return max(A["min_increment"], round(price * A["increment"], -3))


def round_price(x: float) -> float:
    return round(x, -3) if x >= 10000 else round(x, -2)


# ── pool ─────────────────────────────────────────────────────────────────────
def edition_days(world, lg: str, season: int) -> tuple[int, int] | None:
    """First and last absolute day of the league's edition in that season (None if not published)."""
    from ..systems.leagues import published_windows
    for l2, r in published_windows(world):
        if l2 == lg and r["season"] == season:
            lo = w_abs(r["start"]) * 7
            return lo, lo + r["weeks"] * 7 - 1
    return None


def build_pool(world, lg: str, eid: str, released: list[str], open_slots: int, os_room: int | None = None) -> list[list]:
    """[[player, base price], ...] best first: players released this market plus registrants (in sets for
    leagues that auction in sets: [[player, base, set], ...], see auction_sets). The best pool_factor x open places;
    with os_room (the overseas places the teams have left) that many times pool_factor of the overseas players at
    most, home players for the rest (only they can fill the other places)."""
    A = world.org_config["market"]["auction"]
    signed = {r.player for r in world.registrations if r.competition == lg}
    country = league_country(world, lg)
    from ..noc import desire, predicted
    rng = random.Random(f"{world.seed}|pool|{eid}")
    season, days, noc_cache = int(eid.rsplit("-", 1)[1]), edition_days(world, lg, int(eid.rsplit("-", 1)[1])), {}
    cands = []
    nat_of = nat_boards(world)
    for k in sorted(world.players):
        p = world.players[k]
        if not eligible(world, p, lg, signed, nat_of):
            continue
        z = player_z(p, ("t20",))
        if k in released:
            cands.append(p)
            continue
        if z < A["pool_min_z"] and p.nationality != country:
            continue
        if p.nationality != country and rng.random() > min(1.0, 0.25 + desire(world, p, lg, world.date.season) * 1.2):
            continue
        if days and predicted(world, p, lg, season, *days, noc_cache) == "refused":
            continue                                  # he asked his board and would not get the NOC
        cands.append(p)
    R = rules(world, lg)
    vals = {p.id: league_value(world, p, lg) for p in cands}
    cands.sort(key=lambda p: (-vals[p.id], p.id))
    cap = max(int(open_slots * A["pool_factor"]), open_slots + 10)
    if os_room is None:
        pool = cands[:cap]
    else:
        away = [p for p in cands if p.nationality != country]
        home = [p for p in cands if p.nationality == country]
        n_away = min(len(away), max(int(os_room * A["pool_factor"]), os_room + 5))
        n_home = max(cap - n_away, int(max(0, open_slots - os_room) * A["pool_factor"]))
        keep = {p.id for p in away[:n_away] + home[:n_home]}
        pool = [p for p in cands if p.id in keep]
    have = {p.id for p in pool}
    for p in cands:
        if p.id in released and p.id not in have:
            pool.append(p)
    lots = [[p.id, base_price(world, lg, vals[p.id])] for p in pool]
    if R["mechanism"] == "auction" and R.get("sets"):
        return auction_sets(world, lg, eid, lots, is_mega(world, lg, int(eid.rsplit("-", 1)[1])))
    return lots


def lot_role(p) -> str:
    """BA / AL / WK / FA / SP for the auction's sets."""
    from ..selection import bat_rating, bowl_rating
    bat = bat_rating(p, "t20")
    bowl = bowl_rating(p, "t20") if p.bowl_type in ("pace", "spin") else 0
    if bat >= 50 and bowl >= 50:
        return "AL"
    if bowl > bat:
        return "FA" if p.bowl_type == "pace" else "SP"
    return "WK" if p.keeper else "BA"


def auction_sets(world, lg: str, eid: str, lots: list, mega: bool) -> list[list]:
    """The IPL order: in a mega year the best players in marquee sets of 6, then sets of set_size by capped status,
    role and origin (capped overseas batters, capped home batters, ... then the uncapped), cycling set 1 of each,
    set 2 of each ...; each set in a seeded random order. Codes: M1, C-OS-BA1, U-IN-SP2 ..."""
    A = world.org_config["market"]["auction"]
    rng = random.Random(f"{world.seed}|sets|{eid}")
    rest, out = list(lots), []
    if mega:
        top, rest = rest[:A["marquee"]], rest[A["marquee"]:]
        for k in range(0, len(top), 6):
            s = [[pid, base, f"M{k // 6 + 1}"] for pid, base in top[k:k + 6]]
            rng.shuffle(s)
            out += s
    groups = {}
    for pid, base in rest:
        p = world.players[pid]
        code = f"{'C' if capped(world, pid) else 'U'}-{'OS' if overseas(world, p, lg) else 'IN'}-{lot_role(p)}"
        groups.setdefault(code, []).append([pid, base])
    n = A["set_size"]
    rounds = max((len(g) + n - 1) // n for g in groups.values()) if groups else 0
    order = [f"{c}-{o}-{r}" for c in "CU" for r in SET_ROLES for o in ("OS", "IN")]
    for k in range(rounds):
        for code in order:
            s = [[pid, base, f"{code}{k + 1}"] for pid, base in groups.get(code, [])[k * n:(k + 1) * n]]
            rng.shuffle(s)
            out += s
    return out


# ── retention / contract close ───────────────────────────────────────────────
def retention_rules(world, lg: str, season: int) -> dict:
    """What a franchise may keep before this edition's market. open: an auction league outside a mega year, where
    it keeps anyone at his current terms (releasing costs nothing); otherwise at most `max`."""
    R = rules(world, lg)
    mega = is_mega(world, lg, season)
    if R["mechanism"] == "auction" and not mega:
        return dict(mega=False, open=True, max=None, max_capped=None, max_uncapped=None)
    return dict(mega=mega, open=False, max=R["retentions"] if mega else max(R["retentions"], 3),
                max_capped=R.get("max_capped") if mega else None, max_uncapped=R.get("max_uncapped") if mega else None)


def retainable(world, lg: str, tid: str, season: int, regs: list | None = None) -> list:
    """The registrations the franchise's retention list covers (the rest simply stay)."""
    regs = regs if regs is not None else league_regs(world, lg).get(tid, [])
    rr = retention_rules(world, lg, season)
    return [r for r in regs if r.player in world.players and not world.players[r.player].retired
            and (rr["mega"] or rr["open"] or r.until is None or r.until < season)]


def retention_wages(world, lg: str, season: int, keep: list[str], regs: list) -> dict[str, float]:
    """Each kept player's new wage: in a mega year the retention slabs (the most valuable takes the first; uncapped
    players at uncapped_cost where the league has one), otherwise his current wage."""
    R = rules(world, lg)
    by = {r.player: r for r in regs}
    if not is_mega(world, lg, season):
        return {pid: (by[pid].terms or {}).get("wage", R["floor"]) for pid in keep}
    costs, unc = R.get("retention_costs", []), R.get("uncapped_cost")
    out, i = {}, 0
    for pid in sorted(keep, key=lambda x: (-league_value(world, world.players[x], lg), x)):
        if unc is not None and not capped(world, pid):
            out[pid] = unc
        else:
            out[pid] = costs[i] if i < len(costs) else (by[pid].terms or {}).get("wage", R["floor"])
            i += 1
    return out


def retention_cost(world, lg: str, tid: str, season: int, keep: list[str]) -> tuple[float, int]:
    """(purse used, squad size) after these retentions: the kept players plus the contracts the list does not cover."""
    regs = league_regs(world, lg).get(tid, [])
    cover = retainable(world, lg, tid, season, regs)
    ids = {r.player for r in cover}
    stay = [r for r in regs if r.player not in ids and (r.until is None or r.until >= season)]
    if is_mega(world, lg, season):
        kept = sum(retention_wages(world, lg, season, keep, cover).values())
    else:
        kept = sum(charge(r) for r in cover if r.player in keep)
    return kept + sum(charge(r) for r in stay), len(stay) + len(keep)


def check_retentions(world, lg: str, tid: str, season: int, keep: list[str]) -> str | None:
    """Why this retention list breaks the league's rules (None: it doesn't)."""
    R, rr = rules(world, lg), retention_rules(world, lg, season)
    nc = sum(capped(world, x) for x in keep)
    if rr["max"] is not None and len(keep) > rr["max"]:
        return f"at most {rr['max']} retentions{' in a mega year' if rr['mega'] else ''}"
    if rr["max_capped"] is not None and nc > rr["max_capped"]:
        return f"at most {rr['max_capped']} capped players"
    if rr["max_uncapped"] is not None and len(keep) - nc > rr["max_uncapped"]:
        return f"at most {rr['max_uncapped']} uncapped players"
    cost, n = retention_cost(world, lg, tid, season, keep)
    if n > R["squad_max"]:
        return f"the squad can hold {R['squad_max']}"
    if rr["mega"] and cost + cap_moved(world, lg, season, tid) > purse(world, lg, season) + 1e-6:          # otherwise keeping players adds nothing to what they cost now
        return "over the purse"
    return None


def ai_retain(world, lg: str, tid: str, regs: list, season: int | None = None) -> list[str]:
    """The AI's list (and the advice to a manager). Open years: the mini_core most valuable, then the others worth at
    least mini_release of their wage, the weakest going until mini_open_slots places are free and mini_os_open
    overseas places (most of the pool is overseas). Otherwise its icons first (contracts.icon: long-serving stars,
    whatever their age or form), then the most valuable, within the limits, whose worth justifies the slab they would
    cost. Worth counts his years with the side (contracts.loyalty)."""
    from .contracts import icon, loyalty, tenure
    R, A = rules(world, lg), world.org_config["market"]["auction"]
    season = season if season is not None else next_edition_season(world, lg)
    rr = retention_rules(world, lg, season)
    worth = {r.player: league_value(world, world.players[r.player], lg) * (1 + loyalty(world, r)) for r in regs}
    icons = {r.player for r in regs if icon(world, r)}
    order = sorted(regs, key=lambda r: (r.player not in icons, -tenure(world, r) if r.player in icons else 0,
                                        -worth[r.player], r.player))
    if rr["open"]:
        keep = [r.player for i, r in enumerate(order) if i < A["mini_core"] or r.player in icons
                or worth[r.player] >= A["mini_release"] * ((r.terms or {}).get("wage") or 0)]
        others = [r for r in league_regs(world, lg).get(tid, []) if r not in regs and (r.until is None or r.until >= season)]
        os_room = R["overseas_squad"] - A["mini_os_open"] - sum(overseas(world, world.players[r.player], lg) for r in others
                                                                  if r.player in world.players)
        out = []
        for pid in keep:
            if overseas(world, world.players[pid], lg):
                if os_room <= 0:
                    continue
                os_room -= 1
            out.append(pid)
        return out[:max(0, R["squad_max"] - A["mini_open_slots"] - len(others))]
    costs, unc = (R.get("retention_costs", []), R.get("uncapped_cost")) if rr["mega"] else ([], None)
    out, nc, nu = [], 0, 0
    for r in order:
        if len(out) >= rr["max"]:
            break
        star = r.player in icons
        if not star and player_z(world.players[r.player], ("t20",)) <= -0.5:
            continue
        if unc is not None and not capped(world, r.player):
            if (rr["max_uncapped"] is not None and nu >= rr["max_uncapped"]) or (not star and worth[r.player] < 0.5 * unc):
                continue
            nu += 1
        else:
            if rr["max_capped"] is not None and nc >= rr["max_capped"]:
                continue
            if not star and nc < len(costs) and worth[r.player] < 0.6 * costs[nc]:
                continue
            nc += 1
        out.append(r.player)
    return out


def default_retain(world, lg: str, tid: str, season: int, regs: list | None = None) -> list[str]:
    """A manager's list until he changes it: everyone in an open year, else his scouts' advice."""
    regs = regs if regs is not None else retainable(world, lg, tid, season)
    if retention_rules(world, lg, season)["open"]:
        return [r.player for r in regs]
    return ai_retain(world, lg, tid, regs, season)


def chosen_retentions(world, lg: str, tid: str, season: int, regs: list) -> list[str]:
    org = world.orgs.get(tid, {})
    if org.get("retain") is None:
        return default_retain(world, lg, tid, season, regs)
    ids = {r.player for r in regs}
    keep = [x for x in org["retain"] if x in ids]
    rr = retention_rules(world, lg, season)
    return keep if rr["max"] is None else keep[:rr["max"]]


def close_contracts(world, lg: str, season: int, eid: str, events: list, ev) -> list[str]:
    """Contracts end (all in a mega year); retentions are applied. -> released players."""
    R = rules(world, lg)
    mega = is_mega(world, lg, season)
    rr = retention_rules(world, lg, season)
    end = cycle_end(world, lg, season) if R["mechanism"] == "auction" else None
    exact = local_rate(world, lg) is not None
    released, gone = [], set()
    st = world.market.setdefault("editions", {}).setdefault(eid, {})
    for tid, regs in sorted(league_regs(world, lg).items()):
        ending = retainable(world, lg, tid, season, regs)
        team = world.teams[tid]
        org = world.orgs.get(tid, {})
        keep = chosen_retentions(world, lg, tid, season, ending) if team.manager != "ai" else ai_retain(world, lg, tid, ending, season)
        wages = retention_wages(world, lg, season, keep, ending)
        for pid in keep:
            r = next(r for r in ending if r.player == pid)
            if rr["open"] and (r.until is None or r.until >= season):
                continue                                  # still under contract: his terms stand
            r.terms = make_terms(wages[pid], season, exact=exact)
            r.until = end if end is not None else season + R["contract_years"] - 1
        for r in ending:
            if r.player not in keep:
                gone.add((r.player, tid))
                released.append(r.player)
        staying = sorted((r for r in regs if (r.player, tid) not in gone and r.player in world.players),
                         key=lambda r: (-league_value(world, world.players[r.player], lg), r.player))
        for r in staying[R["squad_max"]:]:          # over the squad limit (e.g. the seed's squads): the weakest go
            gone.add((r.player, tid))
            released.append(r.player)
        st.setdefault("released_by", {}).update({r.player: tid for r in ending if r.player not in keep})
        if mega and R.get("rtm_unused"):
            st.setdefault("rtm", {})[tid] = max(0, R["retentions"] - len(keep))
        for k in ("retain", "retain_for", "retain_submitted"):
            org.pop(k, None)
        if team.manager != "ai" and ending:
            events.append(ev("retentions_done", dict(team=tid, league=lg, kept=[world.players[x].name for x in keep],
                                                     released=len(ending) - len(keep), mega=mega), [tid]))
    if gone:
        world.registrations = [r for r in world.registrations if (r.player, r.team) not in gone]
    return released


def retention_due(world, tid: str) -> dict | None:
    """The open retention window of a franchise: league, edition, deadline (absolute week), confirmed or not."""
    t = world.teams.get(tid)
    if t is None or t.kind != "franchise":
        return None
    lg = next((c for c in t.competitions if c in world.org_config["market"]["leagues"]), None)
    for eid, st in sorted(world.market.get("editions", {}).items()):
        if lg and eid.rsplit("-", 1)[0] == lg and st.get("stage") == "window":
            return dict(id=eid, league=lg, season=int(eid.rsplit("-", 1)[1]), deadline=st.get("deadline"),
                        market_week=st.get("market_week"), submitted=world.orgs.get(tid, {}).get("retain_submitted") == eid)
    return None


def set_retentions(world, manager: str, item: dict, date) -> list:
    """{"team", "players": [...], "submit": bool}: the players a franchise keeps (checked against the rules as it
    is set) and whether the list is confirmed. Either part may come alone."""
    tid = item.get("team")
    t = world.teams.get(tid)

    def rej(reason):
        return [Event("retain_rejected", date.season, date.week, data=dict(manager=manager, reason=reason))]
    if t is None or t.manager != manager or t.kind != "franchise":
        return rej("not your franchise")
    lg = next(c for c in t.competitions if c in world.org_config["market"]["leagues"])
    season = next_edition_season(world, lg)
    eid = f"{lg}-{season}"
    if world.market.get("editions", {}).get(eid, {}).get("stage", "pending") not in ("pending", "window"):
        return rej("the retention deadline has passed")
    regs = retainable(world, lg, tid, season)
    org = world.orgs[tid]
    if "players" in item:
        ids = [x for x in dict.fromkeys(item.get("players") or []) if any(r.player == x for r in regs)]
    else:
        ids = chosen_retentions(world, lg, tid, season, regs)
    err = check_retentions(world, lg, tid, season, ids)
    if err:
        return rej(err)
    org["retain"], org["retain_for"] = ids, eid
    if item.get("submit") is not None:
        org["retain_submitted"] = eid if item["submit"] else None
    return [Event("retain_set", date.season, date.week, data=dict(team=tid, n=len(ids), submitted=org.get("retain_submitted") == eid),
                  actors=[tid])]


# ── registrations ────────────────────────────────────────────────────────────
def sign(world, lg: str, tid: str, pid: str, price: float, season: int, short: bool = False) -> Registration:
    """Auction buys run to the end of the mega cycle. In a mini auction an overseas player earns at most the top
    retention slab (overseas_fee_cap); the purse still pays his price."""
    R = rules(world, lg)
    end = cycle_end(world, lg, season)
    until = season if short else season + R["contract_years"] - 1
    reg = Registration(pid, tid, lg, "franchise", season, until if end is None else min(until, end))
    wage = price
    if R.get("overseas_fee_cap") and not short and not is_mega(world, lg, season) and overseas(world, world.players[pid], lg):
        wage = min(price, (R.get("retention_costs") or [price])[0])
    reg.terms = make_terms(wage, season, short=short, exact=local_rate(world, lg) is not None)
    if wage < price:
        reg.terms["charge"] = price
    world.register(reg)
    p = world.players[pid]
    p.relations.setdefault(tid, 15)
    return reg


# ── AI-only auction ──────────────────────────────────────────────────────────
def resolve_auction(world, lg, season, eid, lots, books, results, released_by) -> None:
    """The auction with no manager in it: the same room, every lot played out to the hammer."""
    room = new_room(world, lg, season, eid, lots, books, None)
    room["released_by"] = released_by
    ai = AI.Room(world, room)
    _open_lot(world, room, ai)
    while room["status"] == "live" and room.get("cur"):
        _apply(room, len(room["cur"]["tape"]))
        _settle(world, room, ai)
    results.extend(room["results"])


def fill_minimums(world, lg, eid, books, results, pool_ids) -> None:
    """Anyone still short of squad_min takes the best remaining players at the floor price."""
    R = rules(world, lg)
    taken = {x[0] for x in results}
    rest = [pid for pid in pool_ids if pid not in taken]
    for tid in sorted(books):
        b = books[tid]
        for relax in (False, True):
            for pid in list(rest):
                if b["count"] >= R["squad_min"]:
                    break
                p = world.players[pid]
                if can_take(world, lg, b, p, R["floor"], relax_overseas=relax) or (relax and b["count"] < R["squad_min"]):
                    add_to_book(world, lg, b, p, R["floor"])
                    results.append([pid, tid, R["floor"]])
                    rest.remove(pid)


# ── draft ────────────────────────────────────────────────────────────────────
def draft_order(world, lg: str, season: int, teams: list[str]) -> list[str]:
    """Worst first by last edition's table (else a seeded shuffle)."""
    tab = standings(world, f"{lg}-{season - 1}")
    order = [r["team"] for r in reversed(tab) if r["team"] in teams]
    rest = [t for t in teams if t not in order]
    random.Random(f"{world.seed}|draft|{lg}|{season}").shuffle(rest)
    return order + rest


def draft_sequence(world, lg: str, season: int, books: dict) -> list[str]:
    R = rules(world, lg)
    base = draft_order(world, lg, season, sorted(books))
    rounds = max(0, max(R["squad_min"] + 1 - b["count"] for b in books.values()))
    seq = []
    for k in range(rounds):
        o = base if (k % 2 == 0 or R.get("draft_order", "snake") != "snake") else list(reversed(base))
        seq += o
    return seq


def band(world, lg: str, pick_no: int, n_teams: int) -> float:
    bands = rules(world, lg).get("pay_bands") or [rules(world, lg)["floor"]]
    return bands[min(pick_no // max(1, n_teams), len(bands) - 1)]


def ai_pick(world, lg, eid, tid, book, pool_ids, taken, price) -> str | None:
    best, bv = None, -1.0
    for pid in pool_ids:
        if pid in taken:
            continue
        p = world.players[pid]
        if not can_take(world, lg, book, p, price):
            continue
        v = valuation(world, eid, lg, tid, book, p)
        if v > bv:
            best, bv = pid, v
    return best


def resolve_draft(world, lg, season, eid, pool, books, results, start=0, seq=None, stop_at=None) -> int:
    """Runs AI picks from pick `start`; stops before a pick by `stop_at` (a manager). -> next pick index."""
    seq = seq if seq is not None else draft_sequence(world, lg, season, books)
    R = rules(world, lg)
    ids = [x[0] for x in pool]
    taken = {x[0] for x in results}
    n = len(books)
    i = start
    while i < len(seq):
        tid = seq[i]
        if tid == stop_at:
            return i
        b = books[tid]
        if b["count"] < R["squad_max"]:
            price = band(world, lg, i, n)
            pid = ai_pick(world, lg, eid, tid, b, ids, taken, min(price, max(R["floor"], max_bid(world, lg, b))))
            if pid:
                price = min(price, max(R["floor"], max_bid(world, lg, b)))
                add_to_book(world, lg, b, world.players[pid], price)
                results.append([pid, tid, price])
                taken.add(pid)
        i += 1
    return i


# ── signing round (direct offers) ────────────────────────────────────────────
def resolve_signing(world, lg, season, eid, pool, books, results, rng) -> None:
    from .free_agency import choose
    R = rules(world, lg)
    ids = [x[0] for x in pool]
    taken = set()
    for _round in range(R["squad_max"]):
        offers = {}
        for tid in sorted(books):
            b = books[tid]
            if b["count"] >= R["squad_min"] + 1 or world.teams[tid].manager != "ai":
                continue
            pid = ai_pick(world, lg, eid, tid, b, [x for x in ids if x not in offers], taken, R["floor"])
            if pid:
                v = league_value(world, world.players[pid], lg)
                offers.setdefault(pid, []).append(dict(team=tid, wage=min(v, max_bid(world, lg, b)), value=v, regular=0.7))
        if not offers:
            break
        for pid in sorted(offers):
            o = choose(world, world.players[pid], offers[pid], rng) or max(offers[pid], key=lambda o: (o["wage"], o["team"]))
            b = books[o["team"]]
            if can_take(world, lg, b, world.players[pid], o["wage"]):
                add_to_book(world, lg, b, world.players[pid], o["wage"])
                results.append([pid, o["team"], o["wage"]])
                taken.add(pid)


def direct_signing(world, manager, tid, p, wage, years, rng, date) -> list:
    """A manager's direct offer to a player for his franchise: allowed in signing leagues from the market on,
    and in any league for replacements while the squad is below squad_min."""
    from .free_agency import choose
    lg = next(c for c in world.teams[tid].competitions if c in world.org_config["market"]["leagues"])
    R = rules(world, lg)
    season = next_edition_season(world, lg)
    books = team_book(world, lg, season)
    b = books[tid]
    signed = {r.player for r in world.registrations if r.competition == lg}
    if not eligible(world, p, lg, signed):
        return [Event("contract_offer_rejected", date.season, date.week, data=dict(
            manager=manager, reason=f"{p.name} is not available to {world.competitions[lg].name}"), actors=[tid])]
    if R["mechanism"] != "signing" and b["count"] >= R["squad_min"]:
        return [Event("contract_offer_rejected", date.season, date.week, data=dict(
            manager=manager, reason=f"{world.competitions[lg].name} signs players through its {R['mechanism']} "
                                    f"(direct signings only to replace players while below {R['squad_min']})"), actors=[tid])]
    if not can_take(world, lg, b, p, wage):
        return [Event("contract_offer_rejected", date.season, date.week, data=dict(
            manager=manager, reason="no room under the purse, the squad limit or the overseas limit"), actors=[tid])]
    v = league_value(world, p, lg)
    if choose(world, p, [dict(team=tid, wage=wage, value=v, regular=0.7)], rng) is None:
        return [Event("offer_rejected", date.season, date.week, data=dict(player=p.id, name=p.name, team=tid, wage=wage), actors=[tid, p.id])]
    reg = sign(world, lg, tid, p.id, wage, season, short=R["mechanism"] != "signing")
    if R["mechanism"] == "signing":
        reg.until = season + max(1, years) - 1
    return [Event("offer_accepted", date.season, date.week, data=dict(player=p.id, name=p.name, team=tid, wage=wage), actors=[tid, p.id])]


def next_edition_season(world, lg: str) -> int:
    """The season of the league's next (or current) edition."""
    from ..systems.leagues import published_windows
    now = abs_week(world.date.season, world.date.week)
    for l2, r in published_windows(world):
        if l2 == lg and w_abs(r["start"]) + r["weeks"] >= now:
            return r["season"]
    return world.date.season


# ── market rooms: the auction or draft live for a manager's franchise (an AI-only auction runs one headless) ──
def extra_rounds(world, lg: str) -> int:
    """Rounds after the sets that bring unsold players back: the accelerated rounds (teams nominate them, at their
    base) where the league has them, else one second round of all of them at second_round of their base."""
    R = rules(world, lg)
    if not R.get("accelerated"):
        return 1
    return R.get("accelerated_rounds", world.org_config["market"]["auction_ai"]["accelerated_rounds"])


def new_room(world, lg, season, eid, pool, books, human) -> dict:
    R = rules(world, lg)
    return dict(id=eid, league=lg, season=season, kind=R["mechanism"], team=human, status="live",
                lots=pool, i=0, cur=None, results=[], books=books, shortlist=[], log=[], phase="main", round=0,
                mega=is_mega(world, lg, season), xi=None, last=None, nominate=None, plan=None,
                released_by=world.market.get("editions", {}).get(eid, {}).get("released_by", {}))


def open_room(world, lg, season, eid, pool, books, human) -> dict:
    room = new_room(world, lg, season, eid, pool, books, human)
    if room["kind"] == "draft":
        room["seq"] = draft_sequence(world, lg, season, books)
        room["i"] = resolve_draft(world, lg, season, eid, pool, books, room["results"], 0, room["seq"], stop_at=human)
        if room["i"] >= len(room["seq"]):
            _close(world, room)
    else:
        _open_lot(world, room, AI.Room(world, room))
    world.market.setdefault("rooms", {})[eid] = room
    return room


def upgrade_room(world, room) -> None:
    """A live auction room saved before bids were played out as a tape: its books get their players and the lot
    starts again from its base."""
    if room["kind"] != "auction" or room["status"] != "live":
        return
    for k, v in (("round", 0), ("xi", None), ("last", None), ("nominate", None), ("phase", "main"), ("plan", None)):
        room.setdefault(k, v)
    if any("ids" not in b for b in room["books"].values()):
        regs = league_regs(world, room["league"])
        for tid, b in room["books"].items():
            b["ids"] = [r.player for r in regs.get(tid, []) if r.until is None or r.until >= room["season"]] \
                + [x[0] for x in room["results"] if x[1] == tid]
    if room.get("cur") and "tape" not in room["cur"]:
        room["cur"] = None
        _open_lot(world, room, AI.Room(world, room))


def _ai_books(room) -> dict:
    return {t: b for t, b in room["books"].items() if t != room["team"]}


def unsold(room) -> list[list]:
    """[pid, base] of the players auctioned and not sold, in the order they came up."""
    sold, seen, out = {x[0] for x in room["results"]}, set(), []
    for l in room["lots"][:room["i"]]:
        if l[0] not in sold and l[0] not in seen:
            seen.add(l[0])
            out.append([l[0], l[1]])
    return out


def _open_lot(world, room, ai) -> None:
    """The next lot, with the AI teams' limits and their bids from the base as a tape. When the lots run out, the
    next round of unsold players (in an accelerated round the manager nominates his first), else the end."""
    while True:
        sold = {x[0] for x in room["results"]}
        while room["i"] < len(room["lots"]) and room["lots"][room["i"]][0] in sold:
            room["i"] += 1
        if room["i"] < len(room["lots"]):
            pid, base = room["lots"][room["i"]][:2]
            lims = ai.lot_limits(pid, base)
            room["cur"] = dict(player=pid, base=base, price=base, leader=None, bids=[], auto=None,
                               lim={t: round(v, 2) for t, v in lims.items()},
                               scout=round(lims[room["team"]], 2) if room["team"] in lims else None)
            _retape(room, ai)
            return
        room["cur"] = None
        if room["round"] >= extra_rounds(world, room["league"]) or not unsold(room):
            break
        room["round"] += 1
        room["phase"] = "accelerated" if rules(world, room["league"]).get("accelerated") else "second"
        if room["team"] and room["phase"] == "accelerated":
            room["nominate"] = dict(round=room["round"])
            return
        if not _add_round(world, room, ai, []):
            break
    _finish_auction(world, room)


def _add_round(world, room, ai, mine: list[str]) -> bool:
    """The players brought back for this round, in a seeded random order: those any team nominates (an accelerated
    round), else every unsold player at second_round of his base. -> any?"""
    lg, back = room["league"], unsold(room)
    if room["phase"] == "accelerated":
        names = set(x for x in mine if any(u[0] == x for u in back))
        for tid in sorted(_ai_books(room)):
            names.update(ai.nominations(tid, back))
        lots = [[pid, base, f"ACC{room['round']}"] for pid, base in back if pid in names]
    else:
        A = world.org_config["market"]["auction"]
        lots = [[pid, round_price(max(rules(world, lg)["floor"], base * A["second_round"])), "R2"] for pid, base in back]
    random.Random(f"{world.seed}|round|{room['id']}|{room['round']}").shuffle(lots)
    room["lots"] = room["lots"] + lots
    return bool(lots)


def _retape(room, ai) -> None:
    cur = room["cur"]
    cur["tape"] = ai.tape(cur, cur["lim"], room["team"])
    cur["v"] = len(cur["bids"])


def _apply(room, k: int) -> None:
    """The first k bids of the tape happen."""
    cur = room["cur"]
    for t, price, kind in cur["tape"][:max(0, k)]:
        cur["bids"].append([t, price, kind])
        cur["price"], cur["leader"] = price, t
    cur["tape"] = cur["tape"][max(0, k):]


def _sell(world, room, ai, pid, tid, price, card=None) -> None:
    if tid is not None:
        add_to_book(world, room["league"], room["books"][tid], world.players[pid], price)
        ai.bought(tid, pid)
        room["results"].append([pid, tid, price])
    room["log"].append([room["i"], pid, tid, price])
    room["last"] = dict(i=room["i"], player=pid, team=tid, price=price, rtm=card)
    room["i"] += 1


def _settle(world, room, ai) -> None:
    """The hammer falls (no leader: unsold). In a mega year the player's last team may hold a right-to-match card: a
    question for the manager when it is his card or his buy, else the AI teams settle it."""
    cur, lg, me, books = room["cur"], room["league"], room["team"], room["books"]
    pid, tid, price = cur["player"], cur["leader"], cur["price"]
    h = room["released_by"].get(pid) if room.get("mega") else None
    card = None
    if tid is not None and h and h != tid and h in books and books[h].get("rtm", 0) > 0:
        p = world.players[pid]
        if h == me:
            if can_take(world, lg, books[me], p, price):
                cur["rtm"] = dict(stage="offer", holder=me, winner=tid, price=price)
                return
        else:
            lim_h = cur["lim"].get(h)
            if lim_h is not None and can_take(world, lg, books[h], p, price) and ai.card_ok(h, pid, price, lim_h):
                if tid == me:
                    cur["rtm"] = dict(stage="raise", holder=h, winner=me, price=price)
                    return
                raised = ai.final_raise(tid, h, pid, price, max(cur["lim"].get(tid, price), price), lim_h)
                if lim_h >= raised - 1e-6 and can_take(world, lg, books[h], p, raised):
                    books[h]["rtm"] -= 1
                    room["log"].append([room["i"], pid, "rtm", h, raised])
                    tid, card = h, h
                price = raised
    _sell(world, room, ai, pid, tid, price, card)
    _open_lot(world, room, ai)


def next_bid(world, room) -> float | None:
    cur = room.get("cur")
    if not cur:
        return None
    return cur["base"] if cur["leader"] is None else bid_after(world, room["league"], cur["price"])


def _live_lot(room, v) -> bool:
    cur = room.get("cur")
    return (room["status"] == "live" and room["kind"] == "auction" and bool(cur) and not cur.get("rtm")
            and (v is None or v == cur.get("v")))


def room_bid(world, eid: str, max_price: float | None = None, seen: int | None = None, v: int | None = None) -> dict:
    """The manager bids: the AI bids he has watched (seen of the tape; all of it when not given) stand, then he bids
    the next step and the AI teams answer (a new tape). With max_price he bids for himself up to it (an auto-bid in
    the tape). v: the bid count his tape started from (a tape that has since changed is ignored)."""
    room = world.market["rooms"][eid]
    if not _live_lot(room, v):
        return room
    ai = AI.Room(world, room)
    cur, me, lg = room["cur"], room["team"], room["league"]
    _apply(room, len(cur["tape"]) if seen is None else seen)
    if max_price is not None:
        cur["auto"] = max_price
    else:
        nxt, p = next_bid(world, room), world.players[cur["player"]]
        if cur["leader"] != me and can_take(world, lg, room["books"][me], p, nxt):
            cur["bids"].append([me, nxt, "me"])
            cur["price"], cur["leader"] = nxt, me
            room["log"].append([room["i"], cur["player"], "bid", nxt])
    _retape(room, ai)
    return room


def room_hammer(world, eid: str, v: int | None = None) -> dict:
    """The bidding runs out (the rest of the tape) and the hammer falls."""
    room = world.market["rooms"][eid]
    if not _live_lot(room, v):
        return room
    ai = AI.Room(world, room)
    _apply(room, len(room["cur"]["tape"]))
    _settle(world, room, ai)
    return room


def room_pass(world, eid: str, v: int | None = None) -> dict:
    """The manager stays out of this lot (with a right-to-match question open: declines it)."""
    room = world.market["rooms"][eid]
    if room.get("cur") and room["cur"].get("rtm"):
        return room_rtm(world, eid, "decline")
    return room_hammer(world, eid, v)


def room_rtm(world, eid: str, action: str, amount: float | None = None) -> dict:
    """The manager's answer while a right-to-match card is in play.
    offer (his card, an AI team bought): use | decline; after use the buyer may raise once, then match: use | decline.
    raise (he bought, the player's last team used its card): raise (to amount, at least one step) | decline (no raise:
    they take him at the price)."""
    room = world.market["rooms"][eid]
    cur = room.get("cur")
    rt = cur and cur.get("rtm")
    if room["status"] != "live" or not rt:
        return room
    ai = AI.Room(world, room)
    lg, me, books = room["league"], room["team"], room["books"]
    p = world.players[cur["player"]]
    if rt["stage"] == "offer":
        if action != "use":
            return _rtm_end(world, room, ai, rt["winner"], rt["price"])
        w = rt["winner"]
        raised = ai.final_raise(w, me, p.id, rt["price"], max(cur["lim"].get(w, rt["price"]), rt["price"]),
                                cur.get("scout") or rt["price"])
        if raised <= rt["price"] + 1e-6:
            return _rtm_end(world, room, ai, me, rt["price"], card=me)
        rt.update(stage="match", price=raised)
        return room
    if rt["stage"] == "match":
        if action in ("use", "match") and can_take(world, lg, books[me], p, rt["price"]):
            return _rtm_end(world, room, ai, me, rt["price"], card=me)
        return _rtm_end(world, room, ai, rt["winner"], rt["price"])
    h = rt["holder"]
    if action != "raise":
        return _rtm_end(world, room, ai, h, rt["price"], card=h)
    x = snap_bid(world, lg, float(amount or 0), bid_after(world, lg, rt["price"]))
    if not can_take(world, lg, books[me], p, x):
        return room
    if cur["lim"].get(h, 0) >= x - 1e-6 and can_take(world, lg, books[h], p, x):
        return _rtm_end(world, room, ai, h, x, card=h)
    return _rtm_end(world, room, ai, me, x)


def _rtm_end(world, room, ai, tid, price, card=None) -> dict:
    cur = room["cur"]
    if card:
        room["books"][card]["rtm"] -= 1
        room["log"].append([room["i"], cur["player"], "rtm", card, price])
    cur.pop("rtm", None)
    _sell(world, room, ai, cur["player"], tid, price, card)
    _open_lot(world, room, ai)
    return room


def _rtm_auto(world, room, ai) -> None:
    """His scouts answer a right-to-match question for him (when he lets the AI finish)."""
    cur, me = room["cur"], room["team"]
    rt, scout = cur["rtm"], cur.get("scout") or 0.0
    if rt["stage"] in ("offer", "match"):
        ok = scout >= rt["price"] and (rt["stage"] == "match" or ai.card_ok(me, cur["player"], rt["price"], scout))
        room_rtm(world, room["id"], "use" if ok else "decline")
        return
    lim_h = cur["lim"].get(rt["holder"], rt["price"])
    x = ai.final_raise(me, rt["holder"], cur["player"], rt["price"], max(scout, rt["price"]), lim_h)
    room_rtm(world, room["id"], "raise" if x > rt["price"] + 1e-6 else "decline", x)


def room_nominate(world, eid: str, ids: list[str]) -> dict:
    """The manager's nominations for the accelerated round (the AI teams add theirs)."""
    room = world.market["rooms"][eid]
    if room["status"] != "live" or not room.get("nominate"):
        return room
    room["nominate"] = None
    ai = AI.Room(world, room)
    if _add_round(world, room, ai, list(ids or [])):
        _open_lot(world, room, ai)
    else:
        _finish_auction(world, room)
    return room


def room_skip(world, eid: str, to_shortlist: bool = True) -> dict:
    """Lets lots go (he does not bid; an auto-bid he set still stands) until the next shortlisted player or a
    question for him, or, letting the AI finish, to the end (his scouts answer and nominate for him)."""
    room = world.market["rooms"][eid]
    ai = AI.Room(world, room)
    first = True
    while room["status"] == "live" and room["kind"] == "auction":
        if room.get("nominate"):
            if to_shortlist:
                break
            room["nominate"] = None
            if _add_round(world, room, ai, ai.nominations(room["team"], unsold(room))):
                _open_lot(world, room, ai)
            else:
                _finish_auction(world, room)
            continue
        cur = room.get("cur")
        if not cur:
            break
        if cur.get("rtm"):
            if to_shortlist:
                break
            _rtm_auto(world, room, ai)
            continue
        if to_shortlist and not first and cur["player"] in room["shortlist"]:
            break
        first = False
        _apply(room, len(cur["tape"]))
        _settle(world, room, ai)
    return room


def room_pick(world, eid: str, pid: str | None = None) -> dict:
    """The manager's draft pick (None = the best by his scouts' valuation); AI picks follow to his next turn."""
    room = world.market["rooms"][eid]
    if room["status"] != "live" or room["kind"] != "draft":
        return room
    lg, me = room["league"], room["team"]
    seq = room["seq"]
    if room["i"] >= len(seq) or seq[room["i"]] != me:
        return room
    b = room["books"][me]
    n = len(room["books"])
    price = min(band(world, lg, room["i"], n), max(rules(world, lg)["floor"], max_bid(world, lg, b)))
    taken = {x[0] for x in room["results"]}
    ids = [x[0] for x in room["lots"]]
    if pid is None:
        pid = ai_pick(world, lg, room["id"], me, b, ids, taken, price)
    if pid is not None:
        if pid in taken or pid not in ids or not can_take(world, lg, b, world.players[pid], price):
            return room
        add_to_book(world, lg, b, world.players[pid], price)
        room["results"].append([pid, me, price])
        room["log"].append([room["i"], pid, me, price])
    room["i"] = resolve_draft(world, lg, room["season"], room["id"], room["lots"], room["books"], room["results"],
                              room["i"] + 1, seq, stop_at=me)
    if room["i"] >= len(seq):
        _close(world, room)
    return room


def room_shortlist(world, eid: str, ids: list[str]) -> dict:
    room = world.market["rooms"][eid]
    room["shortlist"] = [x for x in dict.fromkeys(ids or []) if any(l[0] == x for l in room["lots"])]
    return room


def room_xi(world, eid: str, ids: list | None) -> dict:
    """The XI the manager is building toward (11 places in batting order; None for a place he leaves open). ids None:
    back to his scouts' best XI, which follows his buys."""
    room = world.market["rooms"][eid]
    if ids is None:
        room["xi"] = None
        return room
    have = set(room["books"][room["team"]].get("ids", []))
    xi, seen = [], set()
    for x in list(ids or [])[:11]:
        ok = x in have and x not in seen
        xi.append(x if ok else None)
        seen.add(x)
    room["xi"] = xi + [None] * (11 - len(xi))
    return room


def _finish_auction(world, room) -> None:
    room["cur"] = None
    room["nominate"] = None
    _close(world, room)


def _close(world, room) -> None:
    fill_minimums(world, room["league"], room["id"], _ai_books(room), room["results"], [x[0] for x in room["lots"]])
    room["status"] = "closed"
    room["cur"] = None


def finalize_room(world, room, events: list, ev) -> None:
    """Writes a closed room's signings into the world (on the next tick)."""
    lg, season = room["league"], room["season"]
    for pid, tid, price in room["results"]:
        if not any(r.player == pid and r.competition == lg for r in world.registrations):
            sign(world, lg, tid, pid, price, season)
    room["status"] = "done"
    mine = [x for x in room["results"] if x[1] == room["team"]]
    events.append(ev("market_closed", dict(id=room["id"], league=lg, kind=room["kind"], signed=len(room["results"]),
                                           mine=[world.players[x[0]].name for x in mine], spent=round(sum(x[2] for x in mine))),
                     [room["team"]]))
    st = world.market.setdefault("editions", {}).setdefault(room["id"], {})
    st["stage"] = "done"
    _history(world, room["id"], lg, room["results"])


def _history(world, eid, lg, results) -> None:
    top = sorted(results, key=lambda x: -x[2])[:10]
    h = world.market.setdefault("history", [])
    h.append(dict(id=eid, league=lg, signed=len(results), spent=round(sum(x[2] for x in results)),
                  top=[[world.players[p].name, t, pr] for p, t, pr in top]))
    world.market["history"] = h[-40:]


# ── the weekly driver ────────────────────────────────────────────────────────
def run_market(world, lg, season, eid, events, ev, rng) -> None:
    st = world.market.setdefault("editions", {}).setdefault(eid, {})
    R = rules(world, lg)
    books = team_book(world, lg, season)
    if R.get("rtm_unused") and is_mega(world, lg, season):
        for tid, b in books.items():
            b["rtm"] = st.get("rtm", {}).get(tid, 0)
    open_slots = sum(max(0, R["squad_max"] - b["count"]) for b in books.values())
    os_room = sum(max(0, R["overseas_squad"] - b["overseas"]) for b in books.values())
    pool = build_pool(world, lg, eid, st.get("released", []), open_slots, os_room)
    human = next((t for t in sorted(books) if world.teams[t].manager != "ai"), None)
    if human and R["mechanism"] in ("auction", "draft"):
        room = open_room(world, lg, season, eid, pool, books, human)
        st["stage"] = "live"
        events.append(ev("auction_open" if R["mechanism"] == "auction" else "draft_open",
                         dict(id=eid, league=lg, lots=len(pool), status=room["status"]), [human]))
        return
    results = []
    if R["mechanism"] == "auction":
        resolve_auction(world, lg, season, eid, pool, books, results, st.get("released_by", {}))
    elif R["mechanism"] == "draft":
        resolve_draft(world, lg, season, eid, pool, books, results)
    else:
        resolve_signing(world, lg, season, eid, pool, {t: b for t, b in books.items()}, results, rng)
    if R["mechanism"] != "signing" or not human:
        fill_minimums(world, lg, eid, {t: b for t, b in books.items() if world.teams[t].manager == "ai"},
                      results, [x[0] for x in pool])
    for pid, tid, price in results:
        sign(world, lg, tid, pid, price, season)
    st["stage"] = "done"
    _history(world, eid, lg, results)
    events.append(ev("franchise_signings", dict(league=lg, n=len(results), mechanism=R["mechanism"]),
                     [x[0] for x in results][:50] + ([human] if human else [])))


def top_up(world, lg, season, eid, events, ev, replacements: bool = False) -> None:
    """Franchises below squad_min (available players, after NOCs for replacements) sign unsigned players at the
    floor price (short-term for replacements)."""
    R = rules(world, lg)
    ed = world.leagues.get(eid)
    bad = {r["player"] for r in (ed or {}).get("noc") or [] if r["status"] in ("refused", "quit_international")}
    signed = {r.player for r in world.registrations if r.competition == lg}
    pool = None
    out = []
    books = team_book(world, lg, season)
    for tid in sorted(books):
        have = sum(1 for r in world.registrations if r.team == tid and r.competition == lg and (r.until is None or r.until >= season)
                   and (not replacements or r.player not in bad))
        short = R["squad_min"] - have
        if short <= 0:
            continue
        if pool is None:
            nat_of = nat_boards(world)
            pool = sorted((p for p in world.players.values() if eligible(world, p, lg, signed, nat_of)),
                          key=lambda p: (-league_value(world, p, lg), p.id))
        b = books[tid]
        for relax in (False, True):
            for p in list(pool):
                if short <= 0:
                    break
                if can_take(world, lg, b, p, R["floor"], relax_overseas=relax) or relax:
                    sign(world, lg, tid, p.id, R["floor"], season, short=replacements)
                    add_to_book(world, lg, b, p, R["floor"])
                    pool.remove(p)
                    signed.add(p.id)
                    out.append(p.id)
                    short -= 1
    if out:
        events.append(ev("franchise_signings", dict(league=lg, n=len(out), mechanism="replacements" if replacements else "top-up"),
                         out[:50] + [t for t in books if world.teams[t].manager != "ai"]))


def weekly(world, ctx, ev) -> None:
    from ..systems.leagues import published_windows
    now = abs_week(ctx.date.season, ctx.date.week)
    eds = world.market.setdefault("editions", {})
    for eid in sorted(k for k, r in world.market.get("rooms", {}).items() if r["status"] == "closed"):
        finalize_room(world, world.market["rooms"][eid], ctx.events, ev)
    for lg, r in published_windows(world):
        if lg not in world.competitions or lg not in world.org_config["market"]["leagues"]:
            continue
        season, start = r["season"], w_abs(r["start"])
        eid = f"{lg}-{season}"
        if now > start + r["weeks"]:
            continue
        cal = calendar(world, lg, season)
        st = eds.setdefault(eid, {"stage": "pending"})
        if st["stage"] == "pending" and now >= start - cal["window"]:
            st["stage"] = "window"
            st.update(schedule(cal, start, now))
            rr = retention_rules(world, lg, season)
            for t in world.competitions[lg].teams:
                if world.teams[t].manager != "ai":
                    ctx.events.append(ev("retention_window", dict(
                        id=eid, league=lg, team=t, mega=rr["mega"], open=rr["open"], retentions=rr["max"],
                        deadline=dict(week_of(st["deadline"] - 1), day=7), market=week_of(st["market_week"])), [t]))
        if st["stage"] == "window" and now >= st.get("deadline", start - cal["retention"]):
            st["released"] = close_contracts(world, lg, season, eid, ctx.events, ev)
            st["stage"] = "retained"
        if st["stage"] == "retained" and now >= st.get("market_week", start - cal["market"]):
            run_market(world, lg, season, eid, ctx.events, ev, ctx.rng)
        if st["stage"] == "done" and now >= start - 5:
            top_up(world, lg, season, eid, ctx.events, ev)
            st["stage"] = "topped"
        if st["stage"] == "topped" and now >= start - 3:
            top_up(world, lg, season, eid, ctx.events, ev, replacements=True)
            st["stage"] = "replaced"
    for eid in [k for k in eds if int(k.rsplit("-", 1)[1]) < ctx.date.season - 1]:
        del eds[eid]
    return_loans(world, ctx.events, ev)
    rooms = world.market.get("rooms", {})
    for eid in [k for k, r in rooms.items() if r["status"] == "done"]:
        del rooms[eid]


def live_room(world):
    """The live market room waiting for a manager, if any."""
    return next((r for r in world.market.get("rooms", {}).values() if r["status"] == "live"), None)


# ── domestic loans ───────────────────────────────────────────────────────────
def loan(world, manager, item, rng, date) -> list:
    """{"from", "to", "player", "weeks"}: a short loan between two clubs of one board. The other club (AI) agrees
    when it suits it: lending a player outside its best XI, or borrowing while short of its target size."""
    from ..org.common import domestic_board
    frm, to, pid = item.get("from"), item.get("to"), item.get("player")
    weeks = max(2, min(26, int(item.get("weeks", 6))))

    def rej(reason):
        return [Event("loan_rejected", date.season, date.week, data=dict(manager=manager, reason=reason), actors=[frm or "", to or ""])]
    if frm not in world.teams or to not in world.teams or world.teams[frm].kind != "domestic" or world.teams[to].kind != "domestic":
        return rej("loans are between domestic clubs")
    if manager not in (world.teams[frm].manager, world.teams[to].manager):
        return rej("neither club is yours")
    if domestic_board(world, frm) != domestic_board(world, to):
        return rej("both clubs must be in the same domestic game")
    r = next((x for x in world.registrations if x.player == pid and x.team == frm and x.kind == "domestic"), None)
    if r is None:
        return rej("he is not registered with the lending club")
    from .free_agency import club_regs, target_size
    regs = club_regs(world)
    other = to if world.teams[frm].manager == manager else frm
    if world.teams[other].manager == "ai":
        if other == frm:
            fmts = ("t20", "odi", "test")
            order = sorted(regs[frm], key=lambda x: -player_z(world.players[x.player], fmts))
            if [x.player for x in order[:11]].count(pid):
                return rej(f"{world.teams[frm].name} will not lend one of their best XI")
        elif len(regs[to]) >= target_size(world, to) + 2:
            return rej(f"{world.teams[to].name} have no room for him")
    r.team = to
    loans = world.market.setdefault("loans", {})
    loans[pid] = dict(player=pid, home=frm, to=to, back=abs_week(date.season, date.week) + weeks)
    world.players[pid].relations.setdefault(to, 15)
    return [Event("loan_agreed", date.season, date.week, data=dict(player=pid, name=world.players[pid].name, home=frm, to=to, weeks=weeks),
                  actors=[frm, to, pid])]


def return_loans(world, events: list, ev) -> None:
    now = abs_week(world.date.season, world.date.week)
    loans = world.market.get("loans", {})
    for pid in sorted(loans):
        ln = loans[pid]
        if now < ln["back"]:
            continue
        r = next((x for x in world.registrations if x.player == pid and x.team == ln["to"] and x.kind == "domestic"), None)
        if r is not None and ln["home"] in world.teams:
            r.team = ln["home"]
            events.append(ev("loan_ended", dict(player=pid, name=world.players[pid].name, home=ln["home"], to=ln["to"]),
                             [ln["home"], ln["to"]]))
        del loans[pid]
