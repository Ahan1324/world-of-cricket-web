"""
World state: plain dataclasses that serialise to / from JSON-able dicts.

The engine never touches files, the network or the wall clock; everything it needs is in World.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from .dates import SEASON_START, season_of, season_week

WEEKS_PER_SEASON = 52
DAYS_PER_WEEK = 7
FORMATS = ("t20", "odi", "test")


@dataclass(frozen=True, order=True)
class GameDate:
    season: int          # calendar year
    week: int            # 1 .. WEEKS_PER_SEASON, from 1 January
    day: int = 1         # 1 .. DAYS_PER_WEEK (1 = Monday); the tick advances one day at a time

    @property
    def cricket_season(self) -> int:
        """The cricket season (March to February, named for the year it starts in); see engine/dates.py."""
        return season_of(self.season, self.week)

    @property
    def season_week(self) -> int:
        """Week of the cricket season, 1 .. 52."""
        return season_week(self.week)

    @property
    def season_first_week(self) -> bool:
        return self.week == SEASON_START

    @property
    def season_last_week(self) -> bool:
        return self.season_week == WEEKS_PER_SEASON

    def next(self) -> "GameDate":
        """The next day."""
        if self.day < DAYS_PER_WEEK:
            return GameDate(self.season, self.week, self.day + 1)
        return self.next_week()

    def next_week(self) -> "GameDate":
        """Day 1 of the next week."""
        if self.week >= WEEKS_PER_SEASON:
            return GameDate(self.season + 1, 1)
        return GameDate(self.season, self.week + 1)

    def __str__(self) -> str:
        return f"{self.season} wk {self.week:02d} d{self.day}"


@dataclass
class Player:
    id: str
    name: str
    birth_year: int | None
    nationality: str
    bat_hand: str | None             # "right" / "left"
    bowl_type: str | None            # "pace" / "spin" / None
    bowl_style: str | None           # e.g. "Right-arm fast-medium"
    # skills[format][attribute] = [value_log, UI rating 1-99, confidence 0-1, z]; z = standard deviations from
    # the average of that format's international / top-franchise pool (the internal scale; rating = pool percentile of z)
    skills: dict[str, dict[str, list[float]]] = field(default_factory=dict)
    retired: bool = False
    board_relation: float = 0.0      # -100 .. 100, with his national board
    franchise_only: bool = False     # quit international cricket
    position: str | None = None      # usual batting position: top / middle / lower
    generated: bool = False          # created by the game (not a real player)
    placeholder: bool = False        # generated at the start to fill a club the data cannot (no history)
    debut_season: int | None = None
    state: dict = field(default_factory=dict)      # per attribute: true skill, form, talent, peak, public estimate
    training: dict | None = None     # {"attribute": a} or {"format": f}: current training focus
    bat_position: int | None = None  # batting position he trains in (1 = opener, 3-7); domestic clubs bat him there
    retired_season: int | None = None
    career_pre: dict = field(default_factory=dict)      # real career totals before the game (by skill format)
    career_years: dict = field(default_factory=dict)    # real season stats before the game {fmt: [[year, runs, bf, outs, inns, bb, br, wkts]]}
    rating_history: dict = field(default_factory=dict)  # {attr: {fmt: [[season, rating, confidence, z]]}} real seasons + in-game
    position_exp: dict = field(default_factory=dict)    # {fmt: {open / three / middle / lower / tail: innings (decayed)}}
    roles: dict = field(default_factory=dict)           # {fmt: opener / top / middle / lower / tail} (player_attributes/situations.py)
    situations: dict = field(default_factory=dict)      # {fmt: {cell: z offset from his Ability}} cell = 10 x wickets down + over band
    keeper: bool = False             # wicketkeeper (real players: from stumpings in the data; engine/keepers.py)
    bowl_tier: dict = field(default_factory=dict)       # {fmt: front / secondary / part / none} (engine/bowler_tiers.py)
    relations: dict = field(default_factory=dict)       # {team: -100 .. 100} franchises and clubs (national: board_relation)
    memory: dict = field(default_factory=dict)          # {team: [[reason, points, abs week], ...]} events he remembers (fading)
    drivers: dict = field(default_factory=dict)         # {team: {points, inputs, memory, target}} last week's drivers (engine/people/drivers.py)
    intent: dict = field(default_factory=dict)          # what he wants: best league, its appeal, NOC wish, risk of quitting (intentions.py)
    current: dict = field(default_factory=dict)         # {comp: faded match evidence} (engine/lifecycle/current.py)
    ratings: dict = field(default_factory=dict)         # {comp: {attr: [current, prime 1-99, current value, prime value]}}
    prime: dict = field(default_factory=dict)           # {fmt: {attr: [prime mark, seasons]}}: mean season-end rating at prime ages
    season_base: dict = field(default_factory=dict)     # {season, rows: {comp: {attr: [value, prime]}}}: what the engine draws this season around
    career_age: dict = field(default_factory=dict)      # {fmt: {attr: the age his career mark was earned at}}
    selectors: dict = field(default_factory=dict)       # {fmt: {attr: [value, rating 1-99, z, form]}}: what the AI expects
    decline: dict = field(default_factory=dict)         # {fmt: {attr: [time he passed his peak, his ability then]}} (lifecycle/current.playing_level)
    retired_intl: dict = field(default_factory=dict)    # {fmt: season} retired from international cricket in that format
    retired_formats: dict = field(default_factory=dict) # {fmt: season} retired from that format at every level (lifecycle/population.retirements)

    def plays(self, fmt: str, intl: bool = False) -> bool:
        """Still plays this skill format (t20 / odi / test); intl: for his country too."""
        if self.retired or fmt in self.retired_formats:
            return False
        return not intl or (not self.franchise_only and fmt not in self.retired_intl)

    def age(self, date: GameDate) -> int | None:
        return self.age_in(date.season)

    def age_in(self, season: int) -> int | None:
        return None if self.birth_year is None else season - self.birth_year

    def rating(self, fmt: str, attr: str) -> float | None:
        s = self.skills.get(fmt, {}).get(attr)
        return None if s is None else s[1]

    def z(self, fmt: str, attr: str) -> float | None:
        s = self.skills.get(fmt, {}).get(attr)
        return None if s is None or len(s) < 4 else s[3]


PLAYER_FIELDS = set(Player.__dataclass_fields__)      # older saves may carry fields since removed (e.g. potential)


@dataclass
class Team:
    id: str
    name: str
    kind: str                        # "national" / "franchise" / "domestic"
    competitions: list[str]
    manager: str = "ai"              # "ai" or a user id


@dataclass
class Registration:
    """
    A player's tie to a team. A player can hold many at once (national side + one franchise per
    league), which is what lets teams compete for his services; World enforces at most one
    national registration and at most one team per competition.
    """
    player: str
    team: str
    competition: str | None          # None for a national registration (covers every international format)
    kind: str                        # "national" / "franchise"
    since: int                       # season the tie started
    until: int | None = None         # last season of the contract (None = open-ended / national)
    terms: dict | None = None        # the contract: {wage, match_fee, win_bonus, release, grade, signed, short} (engine/market/contracts.py)


@dataclass
class Competition:
    id: str
    name: str
    format: str                      # key into the rules table (t20, odi, test, hundred)
    teams: list[str]


@dataclass
class World:
    seed: int
    date: GameDate
    players: dict[str, Player]
    teams: dict[str, Team]
    competitions: dict[str, Competition]
    rules: dict[str, dict]           # format id -> FormatRules fields (data, editable in game)
    registrations: list[Registration] = field(default_factory=list)
    popularity: dict = field(default_factory=dict)   # {"global": {fmt: 0-100}, "boards": {board: {fmt: 0-100}}}
    ftp_config: dict = field(default_factory=dict)   # FTP generator data (boards, events, leagues ...), editable in game
    ftp: dict = field(default_factory=dict)          # published FTP cycles + generator state (history, lobbies)
    leagues: dict = field(default_factory=dict)      # franchise league editions {id: edition} (engine/leagues.py)
    noc: dict = field(default_factory=dict)          # NOC bookkeeping (engine/noc.py)
    lifecycle_config: dict = field(default_factory=dict)  # player lifecycle settings + domestic structure (engine/lifecycle)
    fixtures: dict = field(default_factory=dict)     # every match {id: fixture} (engine/fixtures.py)
    cards: dict = field(default_factory=dict)        # scorecards of this season's matches {fixture id: innings}
    stats: dict = field(default_factory=dict)        # traditional stats {player: {"season|comp": record}}
    match_log: dict = field(default_factory=dict)    # every played match, kept for good (slim card, see matches.log_entry)
    squads: dict = field(default_factory=dict)       # {team: {fmt: [18 player ids]}}
    meta: dict = field(default_factory=dict)
    orgs: dict = field(default_factory=dict)         # per team: money, influence, budget, objectives ... (engine/org)
    market: dict = field(default_factory=dict)       # rooms (auctions / drafts), offers, free agents, history (engine/market)
    politics: dict = field(default_factory=dict)     # proposals, tour proposals, demands, influence log (engine/org, engine/people)
    org_config: dict = field(default_factory=dict)   # data/org/*.json, editable in game (proposals change it)
    venues: dict = field(default_factory=dict)       # grounds, home grounds, stadium works (engine/venues.py)

    # ── registrations ────────────────────────────────────────────────────────
    def squad(self, team_id: str) -> list[str]:
        return [r.player for r in self.registrations if r.team == team_id]

    def registrations_of(self, player_id: str) -> list[Registration]:
        return [r for r in self.registrations if r.player == player_id]

    def national_team_of(self, player_id: str) -> str | None:
        return next((r.team for r in self.registrations if r.player == player_id and r.kind == "national"), None)

    def register(self, reg: Registration) -> None:
        """Adds a registration, refusing a second national side or a second team in one competition."""
        for r in self.registrations:
            if r.player != reg.player:
                continue
            if reg.kind == "domestic" and r.kind == "domestic" and r.competition == reg.competition:
                raise ValueError(f"{reg.player} already registered with domestic side {r.team}")
            if reg.kind == "national" and r.kind == "national":
                raise ValueError(f"{reg.player} already registered with national side {r.team}")
            if reg.competition is not None and r.competition == reg.competition:
                raise ValueError(f"{reg.player} already registered with {r.team} in {reg.competition}")
        self.registrations.append(reg)

    def validate_registrations(self) -> list[str]:
        problems, seen = [], set()
        for r in self.registrations:
            key = (r.player, "national" if r.kind == "national" else r.competition)  # domestic: "dom-<board>"
            if key in seen:
                problems.append(f"duplicate registration {key}")
            seen.add(key)
            if r.player not in self.players or r.team not in self.teams:
                problems.append(f"dangling registration {r}")
        return problems

    # ── serialisation ────────────────────────────────────────────────────────
    def to_dict(self, copy: bool = True) -> dict:
        """copy=False shares the players' nested data instead of deep-copying it (asdict): for writing the
        world out (save, hash), where nothing changes it, and several times faster."""
        return {
            "seed": self.seed,
            "date": asdict(self.date),
            "players": {k: asdict(v) for k, v in self.players.items()} if copy
            else {k: {f: getattr(v, f) for f in v.__dataclass_fields__} for k, v in self.players.items()},
            "teams": {k: asdict(v) for k, v in self.teams.items()},
            "competitions": {k: asdict(v) for k, v in self.competitions.items()},
            "rules": self.rules,
            "registrations": [asdict(r) for r in self.registrations],
            "popularity": self.popularity,
            "ftp_config": self.ftp_config,
            "ftp": self.ftp,
            "leagues": self.leagues,
            "noc": self.noc,
            "lifecycle_config": self.lifecycle_config,
            "fixtures": self.fixtures,
            "cards": self.cards,
            "stats": self.stats,
            "match_log": self.match_log,
            "squads": self.squads,
            "meta": self.meta,
            "orgs": self.orgs,
            "market": self.market,
            "politics": self.politics,
            "org_config": self.org_config,
            "venues": self.venues,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "World":
        return cls(
            seed=int(d["seed"]),
            date=GameDate(**d["date"]),
            players={k: Player(**{f: x for f, x in v.items() if f in PLAYER_FIELDS}) for k, v in d["players"].items()},
            teams={k: Team(**v) for k, v in d["teams"].items()},
            competitions={k: Competition(**v) for k, v in d["competitions"].items()},
            rules=d["rules"],
            registrations=[Registration(**r) for r in d.get("registrations", [])],
            popularity=d.get("popularity", {}),
            ftp_config=d.get("ftp_config", {}),
            ftp=d.get("ftp", {}),
            leagues=d.get("leagues", {}),
            noc=d.get("noc", {}),
            lifecycle_config=d.get("lifecycle_config", {}),
            fixtures=d.get("fixtures", {}),
            cards=d.get("cards", {}),
            stats=d.get("stats", {}),
            match_log=d.get("match_log", {}),
            squads=d.get("squads", {}),
            meta=d.get("meta", {}),
            orgs=d.get("orgs", {}),
            market=d.get("market", {}),
            politics=d.get("politics", {}),
            org_config=d.get("org_config", {}),
            venues=d.get("venues", {}),
        )
