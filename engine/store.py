"""Save / load worlds and seeds (gzipped JSON), plus a stable hash of the state."""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import random

import numpy as np
from pathlib import Path

from .model import GameDate, World
from .ftp.config import load_default_ftp_config, load_first_cycle
from .ftp.real import origin as real_origin
from .rules import load_default_rules
from .systems.popularity import initial_popularity


def _dump(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")


def state_hash(world: World) -> str:
    return hashlib.sha256(_dump(world.to_dict(copy=False))).hexdigest()[:16]


def save_world(world: World, path: Path) -> None:
    write_save(encode_world(world), path)


def encode_world(world: World) -> str:
    """The save's JSON. Key order is kept (not sorted): systems iterate dicts in order, so a reloaded world must
    see the same order to stay deterministic."""
    return json.dumps(world.to_dict(copy=False), separators=(",", ":"))


def write_save(text: str, path: Path) -> None:
    """Compresses and writes an encoded world (no world needed, so it can run while the world moves on). Written
    beside the save and swapped in, so a crash mid-write leaves the last save whole."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with gzip.open(tmp, "wb", compresslevel=3) as fh:
        fh.write(text.encode("utf-8"))
    os.replace(tmp, path)


DATA = Path(__file__).resolve().parents[1] / "data"
KEEPERS_VERSION = 1


def load_keepers() -> tuple[dict, dict]:
    """Keepers from the data (data/seed/keepers.json) and the manual corrections (data/manual/keepers.csv)."""
    import csv
    f = DATA / "seed" / "keepers.json"
    real = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    manual = {}
    m = DATA / "manual" / "keepers.csv"
    if m.exists():
        with m.open(encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                if row.get("player_id"):
                    manual[row["player_id"].strip()] = str(row.get("keeper", "1")).strip() in ("1", "true", "yes", "y")
    return real, manual


TIERS_VERSION = 5


def apply_lifecycle_defaults(w: World) -> None:
    """Lifecycle settings added since the save was made (format learning), from data/lifecycle/settings.json.
    Settings the save already has are kept; ones the game no longer uses are dropped (the career pull and the
    potential horizon: current, potential and career now come from engine/lifecycle/current.py)."""
    if not w.lifecycle_config:
        return
    w.lifecycle_config.pop("career_pull", None)
    w.lifecycle_config.pop("potential_years", None)
    from .lifecycle import load_default_config
    d = load_default_config()
    for k in ("format_learning", "shock", "potential"):
        if k in d:
            w.lifecycle_config.setdefault(k, d[k])
    R = w.lifecycle_config.get("retirement")
    if R is not None:                          # per-format retirement settings
        for k in ("format_offset", "intl_offset", "format_max_age", "reasons"):
            R.setdefault(k, d["retirement"][k])


def apply_bowler_tiers(w: World) -> None:
    """Bowler tiers from the real records (data/seed/bowler_tiers.json, pipeline/export_bowler_tiers.py) and the
    selection rules, for new worlds and saves from an older TIERS_VERSION (the rules are replaced; the tiers the
    game's own matches have earned are worked out again from its match log)."""
    from .bowler_tiers import apply_real, update_from_log
    from .lifecycle import load_default_config
    if w.lifecycle_config:
        w.lifecycle_config["selection_rules"] = load_default_config()["selection_rules"]
    f = DATA / "seed" / "bowler_tiers.json"
    if f.exists():
        apply_real(w, json.loads(f.read_text(encoding="utf-8")))
    if w.lifecycle_config and w.match_log:
        update_from_log(w)
    w.meta["tiers_version"] = TIERS_VERSION


ROSTERS = Path(__file__).resolve().parents[1] / "starting_rosters"


def load_rosters() -> list[dict]:
    """Real starting squads: starting_rosters/<league>_<season>_squads.csv (Team, Team Name, Player, Type,
    Base Price (Mn), Sold Price (Mn), New Player; USD millions), with each row's team and player id from
    <league>_<season>_ids.csv (tools/match_rosters.py; hand edits there are kept). Rows without an id are left out."""
    import csv
    out = []
    for f in sorted(ROSTERS.glob("*_squads.csv")):
        lg, season = f.stem.rsplit("_", 2)[0], int(f.stem.rsplit("_", 2)[1])
        idf = ROSTERS / f"{lg}_{season}_ids.csv"
        if not idf.exists():
            continue
        with idf.open(encoding="utf-8") as fh:
            ids = {(r["Team"], r["Player"]): r for r in csv.DictReader(fh)}
        rows = []
        with f.open(encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                m = ids.get((r["Team"], r["Player"]))
                if not m or m.get("player_id") in (None, "", "-"):
                    continue
                num = lambda x: float(x) if str(x or "").strip() else None      # noqa: E731
                rows.append(dict(team=m["team_id"], player=m["player_id"].strip(), price=num(r["Sold Price (Mn)"]) or 0.0,
                                 base=num(r["Base Price (Mn)"]), new=str(r.get("New Player", "")).strip().lower() == "true"))
        out.append(dict(league=lg, season=season, rows=rows))
    return out


CAPPED_VERSION = 1


def apply_capped(w: World) -> None:
    """International caps (Tests, ODIs, T20Is) from the real records: {player: first season}. The game adds its
    own as national sides play (engine/systems/matches.py)."""
    f = DATA / "seed" / "real_matches.json.gz"
    caps = w.meta.setdefault("capped", {})
    if f.exists():
        with gzip.open(f, "rt", encoding="utf-8") as fh:
            real = json.load(fh)["players"]
        for k in sorted(real):
            ys = [int(r[0][:4]) for r in real[k] if r[1] in ("test", "odi", "t20i")]
            if ys and k in w.players:
                caps[k] = min(caps.get(k, 9999), min(ys))
    for r in w.registrations:                  # Cricsheet withholds Afghanistan's matches: its national squad counts
        if r.kind == "national" and w.teams[r.team].name == "Afghanistan" and r.player in w.players:
            caps.setdefault(r.player, r.since)
    w.meta["capped_version"] = CAPPED_VERSION


def load_retirements() -> list[dict]:
    """Real retirements before the game (data/manual/retirements.csv, hand-entered: player_id, name, formats
    (space-separated test / odi / t20), scope (intl: for his country; all: the format at every level), season)."""
    import csv
    f = DATA / "manual" / "retirements.csv"
    if not f.exists():
        return []
    with f.open(encoding="utf-8") as fh:
        return [r for r in csv.DictReader(fh) if (r.get("player_id") or "").strip()]


def apply_retirements(w: World) -> None:
    """The real retirements (they always win, so they are applied to saves too): a player retired from every
    international format becomes franchise-only, from every format retired; registrations he can no longer use end."""
    from .lifecycle.population import FORMATS, still_plays
    changed = False
    for r in load_retirements():
        p = w.players.get(r["player_id"].strip())
        if p is None or p.retired:
            continue
        season = int(r.get("season") or w.date.cricket_season)
        for f in (r.get("formats") or "").split():
            if f not in FORMATS:
                continue
            if f not in p.retired_intl:
                p.retired_intl[f], changed = season, True
            if (r.get("scope") or "intl").strip() == "all" and f not in p.retired_formats:
                p.retired_formats[f], changed = season, True
        if all(f in p.retired_formats for f in FORMATS):
            p.retired, p.retired_season, p.state, p.training = True, season, {}, None
        elif not p.franchise_only and not any(p.plays(f, intl=True) for f in FORMATS):
            p.franchise_only = True
    if changed and w.lifecycle_config:
        w.registrations = [r for r in w.registrations if still_plays(w, r)]
        for sq in w.squads.values():
            for f, ids in sq.items():
                if f in FORMATS and ids:
                    sq[f] = [x for x in ids if x in w.players and w.players[x].plays(f, intl=True)]


def apply_manual_ratings(w: World) -> None:
    """Hand-set ratings and potentials from a rating review (data/manual/ratings.csv, engine/lifecycle/manual.py):
    each row once per world, so a save takes new or changed rows when it loads. Skipped rows in
    w.meta["manual_rating_problems"]."""
    if not w.lifecycle_config:
        return
    from .lifecycle import manual
    from .lifecycle import model as LM
    from .lifecycle import reviews
    rows = manual.load(DATA / "manual" / "ratings.csv") + w.meta.pop("_review_rows", []) +         reviews.player_rating_rows(reviews.sheets(REVIEWS, "players"))
    if rows:
        w.meta["manual_rating_problems"] = manual.apply(w, LM.load(), rows)


REVIEWS = DATA / "manual" / "team_reviews"


def apply_manual_details(w: World) -> None:
    """Hand-entered birth years, batting hands and bowling styles (data/manual/players.csv, lifecycle/reviews.py),
    every time a world is made or loaded (they always win); before the rating rows, which may rate a new bowler."""
    from .lifecycle import model as LM
    from .lifecycle import reviews
    L = LM.load() if w.lifecycle_config else None
    w.meta["manual_detail_problems"] = reviews.apply_details(w, L, DATA / "manual" / "players.csv") if L else []


def apply_team_reviews(w: World) -> None:
    """Prospects from the team reviews (data/manual/team_reviews/*_prospects.csv) made once each; their numbers go
    to apply_manual_ratings (with the players sheets' rows), which runs next."""
    if not w.lifecycle_config:
        return
    from .lifecycle import model as LM
    from .lifecycle import reviews
    rows, problems = reviews.apply_prospects(w, LM.load(), REVIEWS)
    w.meta["_review_rows"] = rows
    w.meta["review_problems"] = problems


POS_FORMATS = ("test", "odi", "t20")
POS_GROUPS = ("open", "three", "middle", "lower", "tail")
POS_INNINGS = 20.0


def manual_positions(r: dict) -> list[tuple[str, dict]] | None:
    """A row of data/manual/positions.csv as [(format, {group: innings})], or None if it does not read. position:
    groups (open, three, middle, lower, tail) or slots 1-11, several split evenly ("3 4", "open three")."""
    from .selection import SLOT_GROUP
    fmts = POS_FORMATS if (r.get("format") or "all").strip().lower() in ("", "all") else         tuple(x for x in r["format"].lower().split() if x in POS_FORMATS)
    groups = []
    for x in (r.get("position") or "").lower().replace(",", " ").split():
        if x in POS_GROUPS:
            groups.append(x)
        elif x.isdigit() and 1 <= int(x) <= 11:
            groups.append(POS_GROUPS[SLOT_GROUP[int(x) - 1]])
        else:
            return None
    try:
        n = float(r.get("innings") or POS_INNINGS)
    except ValueError:
        return None
    if not fmts or not groups or n <= 0:
        return None
    share = {}
    for g in groups:
        share[g] = share.get(g, 0.0) + n / len(groups)
    return [(f, share) for f in fmts]


def apply_manual_positions(w: World) -> None:
    """Where players bat, from data/manual/positions.csv (player_id, name, format, position, innings, note): for
    players whose record has no batting positions (season tables), each row adds `innings` (faded; default
    POS_INNINGS, about a domestic career's worth) to Player.position_exp in its formats, so the selectors and the
    lineup screen treat it as his history. Once per row per world (meta["manual_positions"]), so saves take new rows
    and the game's own innings carry on from there. Rows that do not apply in meta["manual_position_problems"]."""
    import csv
    f = DATA / "manual" / "positions.csv"
    if not f.exists():
        return
    with f.open(encoding="utf-8-sig", newline="") as fh:
        rows = [{k: (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(fh)]
    done = w.meta.setdefault("manual_positions", [])
    seen, problems = set(done), []
    for r in rows:
        key = "|".join(r.get(k, "").lower() for k in ("player_id", "format", "position", "innings"))
        if not r.get("player_id") or key in seen:
            continue
        p, adds = w.players.get(r["player_id"]), manual_positions(r)
        if p is None or adds is None:
            problems.append(f"{r['player_id']} {r.get('name', '')}: " + ("not in the world" if p is None else "unreadable row"))
            continue
        for fmt, share in adds:
            pe = p.position_exp.setdefault(fmt, {})
            for g, n in share.items():
                pe[g] = round(pe.get(g, 0.0) + n, 3)
        done.append(key)
        seen.add(key)
    w.meta["manual_position_problems"] = problems


def load_manual_tiers() -> tuple[dict, list[str]]:
    """data/manual/bowler_tiers.csv (player_id, name, format, tier, note) -> ({player: {fmt: tier}}, unreadable rows).
    format: `all` or skill formats (t20 odi test); later rows win."""
    import csv
    from .bowler_tiers import TIERS
    f = DATA / "manual" / "bowler_tiers.csv"
    out, problems = {}, []
    if not f.exists():
        return out, problems
    with f.open(encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            r = {k: (v or "").strip() for k, v in r.items() if k}
            if not r.get("player_id"):
                continue
            fs = (r.get("format") or "all").lower()
            fmts = POS_FORMATS if fs in ("", "all") else tuple(x for x in fs.split() if x in POS_FORMATS)
            t = (r.get("tier") or "").lower()
            if not fmts or t not in TIERS:
                problems.append(f"{r['player_id']} {r.get('name', '')}: unreadable row")
                continue
            for x in fmts:
                out.setdefault(r["player_id"], {})[x] = t
    return out, problems


def apply_manual_tiers(w: World) -> None:
    """Hand-set bowler tiers into w.meta["manual_tiers"], read afresh every time (they always win; bowler_tiers.tier)."""
    tiers, problems = load_manual_tiers()
    w.meta["manual_tiers"] = {pid: v for pid, v in tiers.items() if pid in w.players}
    w.meta["manual_tier_problems"] = problems + [f"{pid}: not in the world" for pid in tiers if pid not in w.players]


def load_names() -> tuple[dict, dict]:
    """(display names from the data: id -> [name, register name, source] (tools/export_display_names.py),
    hand-entered names: id -> name (data/names/names.csv, they always win))."""
    import csv
    f = DATA / "names" / "display_names.json"
    data = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    manual = {}
    m = DATA / "names" / "names.csv"
    if m.exists():
        with m.open(encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                if row.get("player_id") and row.get("name"):
                    manual[row["player_id"].strip()] = row["name"].strip()
    return data, manual


def apply_names(w: World) -> None:
    """The names the game shows: a conventional first name for players the register names by initials (PWH de
    Silva -> Wanindu Hasaranga), the hand-entered ones over all. Done last when a world is made or loaded, so setup
    that matches players by their register names is untouched. w.meta["names"] keeps id -> [register name, shown
    name], so a save follows the files as they change (an entry removed goes back) and searches find either name."""
    data, manual = load_names()
    kept = w.meta.setdefault("names", {})
    for pid in set(data) | set(manual) | set(kept):
        p = w.players.get(pid)
        if p is None:
            continue
        orig, shown = kept.get(pid, (p.name, p.name))
        if p.name != shown:                    # renamed some other way since: leave him be
            continue
        auto = data.get(pid)
        want = manual.get(pid) or (auto[0] if auto and auto[1] == orig else orig)
        p.name = want
        if want == orig:
            kept.pop(pid, None)
        else:
            kept[pid] = [orig, want]


def register_name(w: World, pid: str) -> str:
    """The Cricsheet register's name (what real data join on), whatever name the game shows."""
    return w.meta.get("names", {}).get(pid, (w.players[pid].name,))[0]


def name_matches(w: World, p, q: str) -> bool:
    """A search (lower case) finds a player by the name shown or the register's (e.g. 'de silva' finds Hasaranga)."""
    return q in p.name.lower() or q in w.meta.get("names", {}).get(p.id, ("",))[0].lower()


def apply_keepers(w: World) -> None:
    from .keepers import apply_real, ensure_per_team
    apply_real(w, *load_keepers())
    ensure_per_team(w)
    w.meta["keepers_version"] = KEEPERS_VERSION


def load_squad_tenure() -> dict:
    """Weeks each player has been in his national squad at the start of the game (tools/export_squad_tenure.py)."""
    f = DATA / "seed" / "squad_tenure.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


CLUB_TENURE_VERSION = 1


def load_club_tenure() -> dict:
    """The season each player's unbroken run with his franchise or club began (tools/export_club_tenure.py)."""
    f = DATA / "seed" / "club_tenure.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def apply_club_tenure(w: World) -> None:
    """Registration.since of franchise and club players from their real runs with the side (never later than it is:
    a save keeps whatever it has added since)."""
    data = load_club_tenure()
    for r in w.registrations:
        s = data.get(r.team, {}).get(r.player)
        if s is not None and r.kind in ("franchise", "domestic") and s < r.since:
            r.since = s
    w.meta["club_tenure_version"] = CLUB_TENURE_VERSION


PRIME_VERSION = 2
SHOWN_VERSION = 2          # the 1-99 scale's version: saves made on another (v1, a short-lived scale) are re-worked
SUBSET_VERSION = 1


def apply_subsets(w: World) -> None:
    """Saves from before vs pace / vs spin / new ball were his ability x a factor + his departure: each one's state
    (an absolute mark) becomes the departure from what it is now measured from (current.sub_base)."""
    from .lifecycle import current as CUR
    from .lifecycle import model as LM
    L = LM.load()
    ids = []
    for pid, p in w.players.items():
        if not p.state:
            continue
        for a in [x for x in p.state if L.is_dep(x)]:
            fm, s = L.fmts(a), p.state[a]
            base = np.array([CUR.sub_base(L, p, a, f) for f in fm])
            for key in ("M", "M0", "x", "peak"):
                if key in s and len(s[key]) >= 1 + len(fm):
                    v = np.array(s[key], float)
                    d = v[0] + v[1:1 + len(fm)] - base
                    v[0] = d.mean()
                    v[1:1 + len(fm)] = d - d.mean()
                    s[key] = [round(float(x), 6) for x in v]
            s["late"] = []
        if not p.retired:
            ids.append(pid)
    CUR.refresh(w, L, sorted(ids))
    w.meta["subset_version"] = SUBSET_VERSION


def apply_prime(w: World) -> None:
    """Saves from before ability, form and prime (per-competition currents): each player's form pools start again
    (a real player's from the lifecycle seed, with his prime mark where the save has none), the per-competition
    evidence and the sides' rosters go, and everyone's numbers are worked out in the new layout. His career mark in
    the save is his ability."""
    from .lifecycle import current as CUR
    from .lifecycle import model as LM
    L = LM.load()
    ids = []
    for pid, p in w.players.items():
        mark = p.prime
        p.current, p.season_base, p.career_age, p.selectors = {}, {}, {}, {}
        CUR.seed_player(w, L, p)
        if mark:
            p.prime = mark
        if p.state and not p.retired:
            ids.append(pid)
    w.meta.pop("comp_roster", None)
    CUR.refresh(w, L, sorted(ids))
    w.meta["prime_version"] = PRIME_VERSION


def apply_shown(w: World) -> None:
    """Saves made on another 1-99 scale: every player's numbers worked out again (current.refresh)."""
    from .lifecycle import current as CUR
    from .lifecycle import model as LM
    CUR.refresh(w, LM.load(), sorted(k for k, p in w.players.items() if p.state and not p.retired))
    w.meta["shown_version"] = SHOWN_VERSION


def load_world(path: Path) -> World:
    """Loads a save, migrating it to the current stats model if it was saved with an older one."""
    with gzip.open(path, "rb") as fh:
        return world_from_json(json.loads(fh.read()))


def world_from_text(text: str) -> World:
    """A world from an encoded save (encode_world), as load_world would make it: a copy of a world in memory."""
    return world_from_json(json.loads(text))


def world_from_json(obj: dict) -> World:
    """A save's decoded JSON as a world, migrated and with the manual files applied (load_world)."""
    w = World.from_dict(obj)
    from .migrate import migrate
    migrate(w, DATA / "seed" / "world_seed.json.gz")
    if w.cards and not w.match_log:            # saved before the match log existed: keep what the cards still hold
        from .systems.matches import log_entry
        for fid, inns in w.cards.items():
            f = w.fixtures.get(fid)
            if f and f.get("status") == "played" and f.get("xi"):
                w.match_log[fid] = log_entry(f, inns, f["xi"])
    if w.meta.get("keepers_version") != KEEPERS_VERSION or load_keepers()[1]:
        apply_keepers(w)                       # older save, or manual corrections to apply (they always win)
    if w.meta.get("tiers_version") != TIERS_VERSION:
        apply_bowler_tiers(w)
    apply_lifecycle_defaults(w)
    from .org.setup import INFLUENCE_VERSION, ORG_VERSION
    if w.lifecycle_config and w.meta.get("org_version", 0) < ORG_VERSION:
        from .org.setup import setup_world     # saved before the organisation layer (or its current people model)
        setup_world(w)
    elif w.orgs and w.meta.get("influence_version", 0) < INFLUENCE_VERSION:
        from .org.setup import migrate_influence
        migrate_influence(w)
    if w.meta.get("capped_version") != CAPPED_VERSION:
        apply_capped(w)
    apply_retirements(w)
    if w.org_config:                           # costs added since the save was made
        from .org import load_default_config as org_config
        w.org_config["influence"]["costs"].setdefault("retire_talk", org_config()["influence"]["costs"]["retire_talk"])
    if w.lifecycle_config and w.meta.get("prime_version") != PRIME_VERSION:
        apply_prime(w)
    if w.lifecycle_config and w.meta.get("shown_version") != SHOWN_VERSION:
        apply_shown(w)
    if w.lifecycle_config and w.meta.get("subset_version") != SUBSET_VERSION:
        from .lifecycle import model as LM
        if LM.load().sub:
            apply_subsets(w)
    from .org.setup import CONTRACTS_VERSION, ECONOMY_VERSION, ensure_governance, ensure_market_rules, migrate_contracts, migrate_economy
    ensure_market_rules(w)
    ensure_governance(w)
    if w.orgs and w.meta.get("contracts_version") != CONTRACTS_VERSION:
        migrate_contracts(w, load_squad_tenure())
    if w.orgs and w.meta.get("economy_version") != ECONOMY_VERSION:
        migrate_economy(w)
    if w.meta.get("club_tenure_version") != CLUB_TENURE_VERSION:
        apply_club_tenure(w)
    if w.lifecycle_config and not w.venues.get("grounds"):
        from .venues import setup as setup_venues   # saved before grounds existed
        setup_venues(w)
    apply_manual_details(w)
    apply_team_reviews(w)
    apply_manual_ratings(w)
    apply_manual_positions(w)
    apply_manual_tiers(w)
    apply_names(w)
    return w


GAME_START = (2026, 39)     # season, week: 24 Sep 2026, the first match of the real calendar (upcoming_games.json)


def add_associates(s: dict, ftp_config: dict) -> None:
    """National sides for the associate boards (data/ftp/boards.json associate: true) into the seed's teams, with the
    international competitions in their formats. Their players are already in the seed by nationality."""
    comp = {"test": "intl-test", "odi": "intl-odi", "t20": "intl-t20"}
    for b, d in ftp_config["boards"].items():
        if not d.get("associate") or b in s["teams"]:
            continue
        comps = [comp[f] for f in ("t20", "odi", "test") if f in d.get("formats", comp)]
        s["teams"][b] = dict(id=b, name=d["name"], kind="national", competitions=comps)
        for c in comps:
            if c in s["competitions"] and b not in s["competitions"][c]["teams"]:
                s["competitions"][c]["teams"].append(b)


def new_world_from_seed(seed_path: Path, world_seed: int, premade_ftp: bool = True, start: tuple[int, int] = GAME_START) -> World:
    """A fresh world from the exported starting data (players, teams, competitions), on the day `start` (season, week).
    premade_ftp: start with the premade first FTP cycle (data/ftp/first_cycle.json) when it fits;
    otherwise the FTP system generates the first cycle on the first week."""
    with gzip.open(seed_path, "rb") as fh:
        s = json.loads(fh.read())
    ftp_config = load_default_ftp_config()
    add_associates(s, ftp_config)
    season, week = start
    origin = real_origin(ftp_config)
    origin = origin if origin is not None and origin <= season else season     # the real programme's cycle
    d = dict(seed=world_seed, date={"season": season, "week": week},
             players=s["players"], teams=s["teams"], competitions=s["competitions"],
             registrations=s["registrations"], rules=load_default_rules(),
             popularity=initial_popularity(ftp_config), ftp_config=ftp_config,
             ftp=(premade_ftp and load_first_cycle(season, s["teams"])) or {"origin": origin, "first_season": season},
             meta={"seed_source": s["source"], "prime_version": PRIME_VERSION, "shown_version": SHOWN_VERSION})
    w = World.from_dict(d)
    assert w.date == GameDate(season, week)
    # starting relation with the national board: deterministic per world seed
    N, rng = ftp_config["noc"], random.Random(f"{world_seed}|relations")
    for k in sorted(w.players):
        w.players[k].board_relation = int(max(-100, min(100, round(rng.gauss(N["relation_initial_mean"],
                                                                             N["relation_initial_sd"])))))
    # player lifecycle: domestic clubs and true / public skill states; clubs the data cannot fill get temporary
    # weak fill-ins (placeholders) so every Test nation's domestic game runs
    from .lifecycle import load_default_config
    from .lifecycle import model as LM
    from .lifecycle.population import fill_placeholders, init_seed_states, setup_domestic
    from .migrate import MODEL_VERSION
    if LM.DEFAULT.exists():
        w.lifecycle_config = load_default_config()
        L = LM.load()
        lrng = np.random.default_rng(world_seed * 7919 + 17)
        setup_domestic(w, L)
        init_seed_states(w, L, w.lifecycle_config, lrng)
        fill_placeholders(w, L, w.lifecycle_config, np.random.default_rng(world_seed * 7919 + 29))
    w.meta["model_version"] = MODEL_VERSION
    if w.lifecycle_config and L.sub:
        w.meta["subset_version"] = SUBSET_VERSION
    apply_keepers(w)
    apply_bowler_tiers(w)
    apply_capped(w)
    apply_retirements(w)                       # real retirements, before contracts and squads are seeded
    apply_manual_details(w)
    apply_team_reviews(w)                      # prospects the data lack, before contracts are seeded
    apply_manual_ratings(w)                    # before contracts and values read the ratings
    apply_manual_positions(w)
    apply_manual_tiers(w)
    if w.lifecycle_config:                     # organisations: money, influence, contracts, personalities
        from .market.rosters import apply_rosters
        from .org import load_default_config as org_config
        from .org.setup import setup_world
        w.org_config = org_config()
        w.meta["roster_problems"] = apply_rosters(w, load_rosters())      # real squads before contracts are seeded
        setup_world(w)
        from .org.setup import CONTRACTS_VERSION
        from .org.squads import seed_tenure
        seed_tenure(w, load_squad_tenure())
        apply_club_tenure(w)
        w.meta["contracts_version"] = CONTRACTS_VERSION
        from .venues import setup as setup_venues
        setup_venues(w)
    from .lifecycle.population import note_national_targets
    note_national_targets(w)
    from .rankings import seed as seed_rankings
    seed_rankings(w)
    problems = w.validate_registrations()
    if problems:
        raise ValueError(f"seed registrations invalid: {problems[:5]}")
    apply_names(w)
    return w
