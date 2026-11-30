"""
Trades: players, and a fee if wanted, between two franchises of one league or two clubs of one domestic game, while
its trade window is open. Settings in data/org/market.json "trades" (world.org_config["market"]["trades"]).

Window (`window`): a league's opens when an edition ends and runs to the retention deadline; it opens again when the
auction or draft is over and closes close_before weeks before the next edition. A domestic game's runs through season
weeks domestic_window.

A side's view of a deal (`assess`) is a list of factors in points (XI points x 10, rounded); an AI side agrees when they
sum to 0 or more. XI points are the auction's squad worth (auction_ai.Side) in each format the side plays, weighted by
its matches in each, against replacement-level stand-ins (the repl_rank-th best unsigned home player of each role), the
bench counting depth x the auction's cover weights. Players are what matters; money and feelings weigh little:
  each player out, then in   the squad's worth as each leaves (biggest loss first), then as each arrives (biggest gain
                             first): one who takes a stand-in's place fills a need, one who displaces a regular is an
                             upgrade on him, one who does neither is depth
  first-XI player            first_xi for each regular it gives up (the Impact Player counts)
  wages, fee                 wages x wages, fee x fee, over the scope's rate (money per XI point at the margin: rate_sample teams' wages
                             over what each of their players adds to his squad)
  potential, age             youth per rating point a player under youth_age is expected to gain by his prime (at most
                             youth_cap); ageing per year past age_from of a player worth age_counts or more to it
  captain, fan favourite     captain, star (standing at least star_standing) for one it gives up
  wants out                  unhappy for one whose relationship with it is below unhappy_relation
  bad blood                  bad_blood for one coming in whose relationship with it is below unhappy_relation
  reluctance, recent trades  base (AI sides only), recent per trade with that partner in the last 52 weeks (AI only)
The rules (`problems`): the window, max_players a side, contracts (not on loan), the fee payer's cash, and each squad
after the deal: a league's squad_max, overseas_squad and salary cap (the purse for the coming edition, grown by
purse_growth a season, less fees moved onto it: a fee counts against the payer's cap and frees the payee's), a domestic
game's squad size and overseas places. Before a league's retention deadline (`Valuer.pre_auction`) overseas places and
the cap are not checked: they count from the auction on. A squad already over a limit may trade as long as it gets no
further over.
Before the deadline each side also looks at the squad it would keep (`Valuer.kept`: an AI side's ai_retain list, a
manager's retention list): a player it would release anyway costs nothing to give up, one it would release on arrival
adds nothing, and wages count only for the players it would keep.

Each player moving gives his answer (`consent`), in relationship points: settled, his relationship with each side
(x relation), regular for a regular place won or lost, the stage
(people.drivers.stage_points), success (last season's win share, x success) and captain if he captains the side he
leaves. He is willing at 0 or more. His answer does not stop a deal: one traded against his will remembers it against
his new side (traded_against_will, unwilling x how far below 0 he was), so he starts there unhappy.

AI sides (`weekly`): each week, in ai_scopes of the leagues and domestic games with an open window (drawn), ai_try of a
league's teams (ai_clubs of a domestic game's clubs) look for a deal: the players elsewhere they expect most from, by
what each would add to their squad less what he adds to his own (ai_wants_out x more for one who wants out). They ask
for him alone; if the other side says no or a squad would break the rules, they add the squad player of theirs it
likes best (from ai_sweeteners), then a fee for the rest. A deal both sides agree to, with ai_margin to
spare for the side asking, goes through, or is offered to the manager (open offer_weeks, one per side). A manager's
side is also sought out: offer_tries AI sides a week look for a deal for his players until he has max_offers open.
At most ai_per_week trades a scope a week and max_recent a team in recent_weeks. The block is the manager's own list
of players he would trade; players never ask to be put on it. For each, `interest` ranks the AI sides by what he
would add to them, with each one's `best_offer`.

Each team's own squad gets the auction's full XI search once a day (`Valuer`, kept by `valuer`); a squad with players
out or in is worked out from it (`Valuer.sides`), and only the players who could make an XI or its cover count.
"""
from __future__ import annotations

from statistics import median

from ..dates import WPY, abs_week, season_week, w_abs
from ..fixtures import league_country
from ..org.common import FORMATS, domestic_board, league_of, player_z, standing
from ..people.relations import relation, remember
from . import auction_ai as AI
from . import free_agency as FA
from . import league_market as LMK

DEMONYM = {"India": "Indian", "Australia": "Australian", "England": "English", "South Africa": "South African",
           "Pakistan": "Pakistani", "New Zealand": "New Zealand", "Sri Lanka": "Sri Lankan", "West Indies": "West Indian",
           "Bangladesh": "Bangladeshi", "Afghanistan": "Afghan", "Zimbabwe": "Zimbabwean", "Ireland": "Irish",
           "Scotland": "Scottish", "Netherlands": "Dutch", "Nepal": "Nepali", "United Arab Emirates": "Emirati",
           "United States of America": "American", "USA": "American", "Canada": "Canadian", "Namibia": "Namibian",
           "Oman": "Omani"}
WORD = {"bat": "batter", "keeper": "wicketkeeper", "pace": "seamer", "spin": "spinner", "ar": "all-rounder"}


def config(world) -> dict:
    return world.org_config["market"]["trades"]


def article(s: str) -> str:
    return f"{'an' if s[:1].lower() in 'aeiou' else 'a'} {s}"


# ── where trades happen ──────────────────────────────────────────────────────
def scope(world, tid: str) -> tuple | None:
    """("league", lg) for a franchise, ("domestic", board) for a club, None for a national side."""
    t = world.teams.get(tid)
    if t is None:
        return None
    if t.kind == "franchise":
        lg = league_of(world, tid)
        return ("league", lg) if lg in world.org_config["market"]["leagues"] and lg in world.competitions else None
    if t.kind == "domestic":
        b = domestic_board(world, tid)
        return ("domestic", b) if b and len(FA.clubs_of(world, b)) > 1 else None
    return None


def scopes(world) -> list[tuple]:
    out = [("league", lg) for lg in sorted(world.org_config["market"]["leagues"]) if lg in world.competitions]
    return out + [("domestic", b) for b in sorted(FA.domestic_boards(world)) if len(FA.clubs_of(world, b)) > 1]


def teams_of(world, sc: tuple) -> list[str]:
    kind, key = sc
    if kind == "league":
        return sorted(t for t in world.competitions[key].teams if t in world.teams)
    return sorted(FA.clubs_of(world, key))


def window(world, sc: tuple) -> dict:
    """{open, closes, opens, why}: closes is the last week it is open, opens the first week it opens again (absolute
    weeks; None when not known)."""
    C = config(world)
    now = abs_week(world.date.season, world.date.week)
    kind, key = sc
    if kind == "domestic":
        lo, hi = C["domestic_window"]
        sw = season_week(world.date.week)
        if lo <= sw <= hi:
            return dict(open=True, closes=now + hi - sw, opens=None, why="")
        return dict(open=False, closes=None, opens=now + (lo - sw) % WPY, why="the domestic season is under way")
    eds = _editions(world).get(key, [])
    for s, e, _ in eds:
        if s <= now < e:
            return dict(open=False, closes=None, opens=e, why="the season is on")
    nxt = next((x for x in eds if x[0] > now), None)
    if nxt is None:
        return dict(open=True, closes=None, opens=None, why="")
    s, e, season = nxt
    cal = LMK.calendar(world, key, season)
    st = world.market.get("editions", {}).get(f"{key}-{season}", {})
    stage = st.get("stage", "pending")
    deadline, mk, shut = st.get("deadline", s - cal["retention"]), st.get("market_week", s - cal["market"]), s - C["close_before"]
    if stage in ("pending", "window") and now < deadline:
        return dict(open=True, closes=deadline - 1, opens=None, why="")
    if stage in ("pending", "window", "retained", "live"):
        return dict(open=False, closes=None, opens=mk + 1 if mk + 1 < shut else e,
                    why="retentions are in and the auction is still to come")
    if now < shut:
        return dict(open=True, closes=shut - 1, opens=None, why="")
    return dict(open=False, closes=None, opens=e, why=f"it closes {C['close_before']} weeks before the season")


_EDS: dict = {}


def _editions(world) -> dict:
    """{league: [(first week, week after the last, season)]} of the published editions (kept for the day)."""
    from ..systems.leagues import published_windows
    k = (id(world), world.date.season, world.date.week, world.date.day, len(world.ftp.get("cycles", {})))
    if _EDS.get("key") != k:
        out = {}
        for lg, r in published_windows(world):
            out.setdefault(lg, []).append((w_abs(r["start"]), w_abs(r["start"]) + r["weeks"], r["season"]))
        _EDS.update(key=k, eds={lg: sorted(v) for lg, v in out.items()})
    return _EDS["eds"]


# ── what squads are worth ────────────────────────────────────────────────────
class Valuer:
    """One scope's squads as trades see them: features per format, worth above replacement, money per point."""

    def __init__(self, world, sc: tuple):
        from .. import match_rules
        from ..selection import SLOT_WEIGHT
        self.w, self.sc = world, sc
        kind, key = sc
        M, A = world.org_config["market"], AI.config(world)
        self.C, self.A = config(world), A
        self.teams = teams_of(world, sc)
        impact = 0.0
        if kind == "league":
            R = LMK.rules(world, key)
            self.home, cap, self.season = league_country(world, key), R["overseas_xi"], LMK.next_edition_season(world, key)
            wt = {"t20": 1.0}
            if match_rules.rules_of(world).get(key, {}).get("impact_player"):
                impact = A["impact"]
        else:
            self.home, self.season = world.teams[key].name, world.date.cricket_season
            slots = M["domestic"]["overseas_slots"]
            cap = slots.get(key, slots["default"])
            m = world.lifecycle_config.get("domestic", {}).get(key, {}).get("matches", {})
            wt = {f: float(m[k]) for k, f in (("t20", "t20"), ("la", "odi"), ("fc", "test")) if m.get(k, 0) > 0} or {"t20": 1.0}
        tot = sum(wt.values())
        self.wt = {f: v / tot for f, v in wt.items()}
        self.main = max(self.wt, key=lambda f: (self.wt[f], f))
        self.S = {f: dict(cap=cap, bw=SLOT_WEIGHT[f], ow=[1, 1, 1, 1, 1, A["sixth_bowler"]], pace_min=A["pace_min"],
                          pace_short=A["pace_short"], spin_min=A["spin_min"], spin_short=A["spin_short"],
                          no_keeper=A["no_keeper"], impact=impact if f == "t20" else 0.0,
                          cover={k: [x * self.C["depth"] for x in v] for k, v in A["cover"].items()}) for f in self.wt}
        self._f, self._sides, self._refs, self._rel, self._sub = {}, {}, None, {}, {}
        self.regs = self._regs()
        self.repl = self._replacement()
        self.ghosts = {f: AI.ghosts(self.repl[f]) for f in self.wt}
        self.base = {f: AI.Side(self.S[f], dict(self.ghosts[f])).total for f in self.wt}
        self.rate = self._rate()

    def _regs(self) -> dict:
        kind, key = self.sc
        comp = key if kind == "league" else f"dom-{key}"
        out = {t: [] for t in self.teams}
        for r in self.w.registrations:
            if r.competition != comp or r.team not in out or r.player not in self.w.players or self.w.players[r.player].retired:
                continue
            if kind == "league" and r.until is not None and r.until < self.season:
                continue                                     # leaves at the retention deadline
            out[r.team].append(r)
        return out

    @property
    def pre_auction(self) -> bool:
        """A league before its retention deadline: squads, overseas places and the cap are settled at the auction."""
        if self.sc[0] != "league":
            return False
        st = self.w.market.get("editions", {}).get(f"{self.sc[1]}-{self.season}", {}).get("stage", "pending")
        return st in ("pending", "window")

    def kept(self, tid: str, ids) -> frozenset:
        """Which of these players the side would still have after the coming retention deadline: an AI side keeps its
        ai_retain list, a manager's side his retention list (players coming in count as kept). Outside a league's
        pre-auction window, all of them."""
        ids = tuple(sorted(ids))
        if not self.pre_auction:
            return frozenset(ids)
        k = (tid, ids)
        if k not in self._rel:
            lg = self.sc[1]
            rr = LMK.retention_rules(self.w, lg, self.season)
            by = {r.player: r for rs in self.regs.values() for r in rs}
            cover = [by[x] for x in ids if x in by and (rr["open"] or rr["mega"])]
            if self.w.teams[tid].manager == "ai":
                drop = {r.player for r in cover} - set(LMK.ai_retain(self.w, lg, tid, cover, self.season))
            else:
                own = [r for r in cover if r.team == tid]
                drop = {r.player for r in own} - set(LMK.chosen_retentions(self.w, lg, tid, self.season, own))
            self._rel[k] = frozenset(x for x in ids if x not in drop)
        return self._rel[k]

    def squad(self, tid: str) -> tuple:
        return tuple(sorted(r.player for r in self.regs.get(tid, [])))

    def team_of(self, pid: str) -> str | None:
        return next((t for t, rs in self.regs.items() if any(r.player == pid for r in rs)), None)

    def reg(self, tid: str, pid: str):
        return next((r for r in self.regs.get(tid, []) if r.player == pid), None)

    def f(self, pid: str, fmt: str) -> tuple:
        k = (pid, fmt)
        if k not in self._f:
            lg = self.sc[1] if self.sc[0] == "league" else None
            self._f[k] = AI.feat(self.w, lg, self.w.players[pid], self.A, fmt, self.home)
        return self._f[k]

    def _replacement(self) -> dict:
        """Per format, the repl_rank-th best unsigned home batter, keeper, quick and spinner."""
        kind, key = self.sc
        w = self.w
        if kind == "league":
            signed = {r.player for r in w.registrations if r.competition == key}
            nat_of = LMK.nat_boards(w)
            pool = [p.id for p in w.players.values() if p.nationality == self.home and LMK.eligible(w, p, key, signed, nat_of)]
        else:
            pool = [p.id for p in FA.free_agents(w, key)]
        rk, out = self.C["repl_rank"], {}
        for fmt in self.wt:
            fs = [self.f(x, fmt) for x in pool]
            r = {}
            for k, vals in (("bat", [x[0] for x in fs]), ("keeper", [x[0] for x in fs if x[2]]),
                            ("pace", [x[1] for x in fs if x[3] == "pace"]), ("spin", [x[1] for x in fs if x[3] == "spin"])):
                vals.sort(reverse=True)
                r[k] = round(vals[rk], 3) if rk < len(vals) else 0.0
            out[fmt] = r
        return out

    def sides(self, ids) -> dict:
        """{format: auction_ai.Side} of a squad. A team's own squad gets the full search; any other set of players
        (a team's squad with players out or in) starts from the team it shares most with: a player out of the XI is
        replaced by the best of the bench, a player in takes the one place where he adds most."""
        key = tuple(sorted(ids))
        s = self._sides.get(key)
        if s is not None:
            return s
        own = {t: self.squad(t) for t in self.teams}
        base = next((t for t, sq in own.items() if sq == key), None)
        if base is not None:
            s = {}
            for fmt in self.wt:
                fs = dict(self.ghosts[fmt])
                fs.update(self._contenders({x: self.f(x, fmt) for x in key}, self.S[fmt]["cap"]))
                s[fmt] = AI.Side(self.S[fmt], fs)
        else:
            ks = set(key)
            t = max(self.teams, key=lambda t: (len(ks & set(own[t])), -len(own[t]), t))
            s = dict(self.sides(own[t]))
            for x in sorted(set(own[t]) - ks):
                s = {fmt: self._minus(self.S[fmt], sd, x) for fmt, sd in s.items()}
            for x in sorted(ks - set(own[t])):
                s = {fmt: sd.plus(x, self.f(x, fmt)) for fmt, sd in s.items()}
        self._sides[key] = s
        return s

    @staticmethod
    def _minus(S: dict, side, pid: str):
        """The side without a player: if he was in the XI, the bench player who makes the best XI takes his place."""
        if pid not in side.fs:
            return side
        fs = {k: v for k, v in side.fs.items() if k != pid}
        xi = [x for x in side.xi if x != pid]
        if len(xi) == len(side.xi):
            return AI.Side(S, fs, xi)
        rest = [fs[x] for x in xi]
        best, bv, tried = None, AI.NEG, set()
        for k in sorted(fs):
            if k in xi or fs[k] in tried:
                continue
            tried.add(fs[k])
            v = AI.xi_score(rest + [fs[k]], S)
            if v > bv + 1e-12:
                best, bv = k, v
        return AI.Side(S, fs, xi + [best] if best is not None else xi)

    @staticmethod
    def _contenders(fs: dict, cap: int) -> dict:
        """The players who could be in the XI or its cover (a big county squad has 40): the best 14 batters, 8 quicks,
        8 spinners, 3 keepers and 14 overall, and the same among home players when it has more overseas players than
        an XI may hold."""
        if len(fs) <= 16:
            return fs
        keep = set()
        groups = [fs] + ([{k: f for k, f in fs.items() if not f[4]}] if sum(f[4] for f in fs.values()) > cap else [])
        for g in groups:
            for n, key, pick in ((14, lambda f: f[0], lambda f: True), (8, lambda f: f[1], lambda f: f[3] == "pace"),
                                 (8, lambda f: f[1], lambda f: f[3] == "spin"), (3, lambda f: f[0], lambda f: f[2]),
                                 (14, AI.quality, lambda f: True)):
                keep.update(sorted((k for k, f in g.items() if pick(f)), key=lambda k: (-key(g[k]), k))[:n])
        return {k: fs[k] for k in keep}

    def worth(self, ids) -> float:
        s = self.sides(ids)
        return sum(w * (s[f].total - self.base[f]) for f, w in self.wt.items())

    def quick_gain(self, ids, pid: str) -> float:
        """What he would add to the squad as its XI stands (no reshuffle: cheap, for searching)."""
        s = self.sides(ids)
        return sum(w * s[f].gain(self.f(pid, f)) for f, w in self.wt.items())

    def marginal(self, tid: str) -> dict:
        """{player: what he adds to his own squad} (its worth less its worth without him); nothing for one who could
        not make its XI or cover."""
        k = (tid, "marginal")
        if k not in self._f:
            sq = self.squad(tid)
            w0, s0 = self.worth(sq), self.sides(sq)
            self._f[k] = {x: (max(0.0, w0 - self.worth([y for y in sq if y != x])) if any(x in sd.fs for sd in s0.values()) else 0.0)
                          for x in sq}
        return self._f[k]

    def in_xi(self, ids, pid: str) -> bool:
        """A regular: in the XI of a format that counts for at least a third of the side's cricket (else the main one),
        or its Impact Player."""
        s = self.sides(ids)
        return (any(pid in s[f].xi for f, w in self.wt.items() if w >= 1 / 3 or f == self.main)
                or pid == self.impact_sub(ids))

    def impact_sub(self, ids) -> str | None:
        """Where the league plays the Impact Player rule, the bench player who would come in: the one adding most as a
        7th batter or 5th bowler (an overseas one only while the XI has an overseas place free)."""
        S = self.S[self.main]
        if not S["impact"]:
            return None
        key = tuple(sorted(ids))
        if key not in self._sub:
            s = self.sides(ids)[self.main]
            b7, o5 = AI._b7(s._bats), AI._o5(s._bowls)
            room, best, bv = s._os < S["cap"], None, 0.0
            for x in sorted(s.fs):
                f = s.fs[x]
                if x in s.xi or x.startswith("~") or (f[4] and not room):
                    continue
                v = max(S["bw"][6] * (f[0] - b7), f[1] - o5)
                if v > bv + 1e-12:
                    best, bv = x, v
            self._sub[key] = best
        return self._sub[key]

    def lineup(self, ids) -> list[str]:
        """The main format's XI in batting order, then the Impact Player where there is one."""
        from ..selection import batting_order
        P = self.w.players
        xi = [P[x] for x in self.sides(ids)[self.main].xi if x in P]
        sub = self.impact_sub(ids)
        return [p.id for p in batting_order(xi, self.main)] + ([sub] if sub else [])

    def _rate(self) -> float:
        """Money per XI point at the margin: the wages of up to rate_sample teams spread through the list over what each
        of their players adds to his squad (the squad's worth less its worth without him)."""
        n = len(self.teams)
        k = min(n, self.C["rate_sample"])
        money = marg = 0.0
        for t in ([self.teams[i * n // k] for i in range(k)] if k else []):
            money += sum(LMK.charge(r) for r in self.regs[t])
            marg += sum(self.marginal(t).values())
        return max(1.0, money / marg) if marg > 0 else max(1.0, money)

    # words
    def overseas(self, pid: str) -> bool:
        return self.w.players[pid].nationality != self.home

    def role(self, pid: str) -> str:
        """bat / keeper / pace / spin / ar, from what he brings in the main format."""
        bat, bowl, keeper, kind, _ = self.f(pid, self.main)
        if keeper:
            return "keeper"
        if kind and bowl >= 1.0 and bat >= 1.6:
            return "ar"
        return kind if kind and bowl >= 0.6 else "bat"

    def kind_text(self, role: str, overseas: bool) -> str:
        """'an Indian seamer', 'an overseas spinner' (a domestic game: 'a seamer')."""
        if self.sc[0] != "league":
            return article(WORD[role])
        return article(f"{'overseas' if overseas else DEMONYM.get(self.home, self.home)} {WORD[role]}")

    def arrival(self, ids, pid: str) -> tuple[str, str]:
        """(kind, text) of how a player would fit: the need he fills, the regular he displaces, or depth."""
        before, after = self.sides(ids), self.sides(list(ids) + [pid])
        P = self.w.players
        for fmt in sorted(self.wt, key=lambda f: (-self.wt[f], f)):
            if pid not in after[fmt].xi or (self.wt[fmt] < 1 / 3 and fmt != self.main):
                continue
            out = [x for x in before[fmt].xi if x not in after[fmt].xi]
            if any(x.startswith("~") for x in out) or not out:
                return "need", f"Need {self.kind_text(self.role(pid), self.overseas(pid))}: {P[pid].name}"
            weakest = min(out, key=lambda x: (AI.quality(before[fmt].fs[x]), x))
            return "upgrade", f"{P[pid].name} is an upgrade on {P[weakest].name}"
        return "depth", f"{P[pid].name} adds depth"

    def potential(self, pid: str) -> float:
        """Rating points he is expected to gain by his prime, in the main format."""
        p = self.w.players[pid]
        s = p.skills.get(self.main, {})

        def gap(a):
            v = s.get(a)
            return v[4] - v[1] if v and len(v) > 4 and v[4] is not None and v[1] is not None else 0.0
        g = gap("ability")
        if p.bowl_type in ("pace", "spin"):
            g = max(g, (gap("attack") + gap("control")) / 2)
        return max(0.0, min(self.C["youth_cap"], g))

    def needs(self, tid: str, n: int = 3) -> list[dict]:
        """What the side would most like: the roles where a good player (need_ref down the scope's list of that role)
        adds most to its squad."""
        C, ids = self.C, self.squad(tid)
        R = LMK.rules(self.w, self.sc[1]) if self.sc[0] == "league" else None
        os_full = R is not None and sum(self.overseas(x) for x in ids) >= R["overseas_squad"]
        out = []
        for (role, os), ref in sorted(self.refs().items()):
            if os and os_full:
                continue
            g = self.quick_gain(ids, ref)
            if g >= C["need_min"]:
                out.append(dict(role=role, overseas=os, text=self.kind_text(role, os), pts=round(10 * g)))
        out.sort(key=lambda x: (-x["pts"], x["text"]))
        return out[:n]

    def refs(self) -> dict:
        if self._refs is None:
            by = {}
            for t in self.teams:
                for pid in self.squad(t):
                    by.setdefault((self.role(pid), self.overseas(pid)), []).append(pid)
            self._refs = {}
            for k, ids in by.items():
                if len(ids) >= 3:
                    ids.sort(key=lambda x: (-AI.quality(self.f(x, self.main)), x))
                    self._refs[k] = ids[int(len(ids) * self.C["need_ref"])]
        return self._refs


_CACHE: dict = {}


def valuer(world, sc: tuple) -> Valuer:
    """The scope's Valuer for today and its registrations as they stand (kept for repeated looks the same day)."""
    kind, key = sc
    comp = key if kind == "league" else f"dom-{key}"
    fp = hash(tuple((r.player, r.team, r.until) for r in world.registrations if r.competition == comp))
    k = (id(world), world.seed, sc)
    day = (world.date.season, world.date.week, world.date.day, fp, len(world.registrations))
    hit = _CACHE.get(k)
    if hit is None or hit[0] != day:
        if len(_CACHE) > 16:
            _CACHE.clear()
        hit = (day, Valuer(world, sc))
        _CACHE[k] = hit
    return hit[1]


# ── who wants out ────────────────────────────────────────────────────────────
def listed(world) -> dict:
    return world.market.setdefault("listed", {})


def wants_out(world, pid: str, tid: str) -> str | None:
    """'unhappy' (his relationship with the side is below unhappy_relation) or None."""
    p = world.players.get(pid)
    if p is not None and relation(world, p, tid) < config(world)["unhappy_relation"]:
        return "unhappy"
    return None


def list_player(world, pid: str, tid: str) -> None:
    """On the block: his side will trade him."""
    listed(world)[pid] = dict(team=tid, why="club", since=abs_week(world.date.season, world.date.week), release=None)


def unlist(world, pid: str) -> None:
    listed(world).pop(pid, None)


# ── a deal as each side sees it ──────────────────────────────────────────────
def norm(deal: dict) -> dict:
    return dict(a=deal["a"], b=deal["b"], a_gives=list(dict.fromkeys(deal.get("a_gives") or [])),
                b_gives=list(dict.fromkeys(deal.get("b_gives") or [])), fee=round(float(deal.get("fee") or 0.0), -2))


def _sides(deal: dict, tid: str) -> tuple:
    """(gives, gets, fee received, partner) for one side of a deal (fee > 0: a pays b)."""
    if tid == deal["a"]:
        return deal["a_gives"], deal["b_gives"], -deal["fee"], deal["b"]
    return deal["b_gives"], deal["a_gives"], deal["fee"], deal["a"]


def after(V: Valuer, deal: dict, tid: str) -> list[str]:
    gives, gets, _, _ = _sides(deal, tid)
    return [x for x in V.squad(tid) if x not in gives] + list(gets)


def history(world) -> list:
    return world.market.setdefault("trades", [])


def recent(world, a: str, b: str | None = None, weeks: int = 52) -> int:
    now = abs_week(world.date.season, world.date.week)
    return sum(1 for h in history(world) if now - h["week"] < weeks and a in (h["a"], h["b"]) and (b is None or b in (h["a"], h["b"])))


def assess(world, V: Valuer, tid: str, deal: dict, ai: bool = True) -> dict:
    """{team, score, accept, factors: [{k, pts, label, pid, amount}]}: what the side thinks of the deal. ai=False: its own
    analysts' view for a manager (no reluctance, no memory of past trades)."""
    C, P = V.C, world.players
    gives, gets, fee_in, other = _sides(deal, tid)
    fx = []

    def add(k, v, label, pid=None, amount=None, scale=10):
        pts = round(scale * v)
        if pts:
            fx.append(dict(k=k, pts=pts, label=label, pid=pid, amount=amount))
    # before an auction the side looks at the squad it would keep: a player it would release anyway costs nothing
    # to give up, and one it would release on arrival adds nothing
    before = V.kept(tid, V.squad(tid))
    keep = V.kept(tid, after(V, deal, tid))
    gives_kept = [j for j in gives if j in before]
    cur = [x for x in V.squad(tid) if x in before]
    worth = {}
    w0 = V.worth(cur)
    loss = {j: w0 - V.worth([x for x in cur if x != j]) for j in gives_kept}
    for j in sorted(gives_kept, key=lambda j: (-loss[j], j)):
        nxt = [x for x in cur if x != j]
        v = V.worth(nxt) - V.worth(cur)
        reg = V.in_xi(cur, j)
        add("out", v, f"Losing {P[j].name}, {'a regular' if reg else 'from the squad'} ({WORD[V.role(j)]})", j)
        if reg:
            add("xi", -C["first_xi"], f"Asking for a first-XI player ({P[j].name})", j)
        worth[j] = -v
        cur = nxt
    for j in sorted(x for x in cur if x not in keep):     # pushed out of the retentions by the players coming in
        nxt = [x for x in cur if x != j]
        add("out", V.worth(nxt) - V.worth(cur), f"{P[j].name} would no longer be retained", j)
        cur = nxt
    gets_kept = [i for i in gets if i in keep]
    w1 = V.worth(cur)
    gain = {i: V.worth(cur + [i]) - w1 for i in gets_kept}
    for i in sorted(gets_kept, key=lambda i: (-gain[i], i)):
        nxt = cur + [i]
        v = V.worth(nxt) - V.worth(cur)
        add("in", v, V.arrival(cur, i)[1], i)
        worth[i] = v
        cur = nxt
    wage = {r.player: LMK.charge(r) for t in (tid, other) for r in V.regs.get(t, [])}
    dw = sum(wage.get(x, 0.0) for x in before) - sum(wage.get(x, 0.0) for x in keep)
    if abs(dw) >= 1:
        add("wages", C["wages"] * dw / V.rate, "Wages saved a season" if dw > 0 else "Wages taken on a season", amount=round(abs(dw)))
    if fee_in:
        add("fee", C["fee"] * fee_in / V.rate, "Fee received" if fee_in > 0 else "Fee paid", amount=round(abs(fee_in)))
    season = world.date.season
    for pid, sign in [(j, -1) for j in gives_kept] + [(i, 1) for i in gets_kept]:
        p = P[pid]
        age = p.age_in(season) or 27
        up = V.potential(pid)
        if age < C["youth_age"] and up >= 1:
            add("youth", sign * C["youth"] * up, f"{'Giving up ' if sign < 0 else ''}{p.name}'s potential ({age}, +{up:.0f} to come)", pid)
        if age > C["age_from"] and worth.get(pid, 0.0) >= C["age_counts"]:
            add("age", -sign * C["ageing"] * (age - C["age_from"]),
                f"{p.name} is {age}" + (": moving him on" if sign < 0 else ": his best years are behind him"), pid)
    caps = set(world.orgs.get(tid, {}).get("captain", {}).values())
    st = standing(world, tid, list(V.squad(tid)), world.org_config) if gives else {}
    for j in gives_kept:
        if j in caps:
            add("captain", -C["captain"], f"{P[j].name} is our captain", j)
        elif st.get(j, 0.0) >= C["star_standing"]:
            add("star", -C["star"], f"{P[j].name} is a fan favourite", j)
        if wants_out(world, j, tid):
            add("wants_out", C["unhappy"], f"{P[j].name} is unhappy here", j)
    for i in gets_kept:
        if relation(world, P[i], tid) < C["unhappy_relation"]:
            add("bad_blood", -C["bad_blood"], f"{P[i].name} has fallen out with us", i)
    if ai:
        add("base", -C["base"], "Reluctance to trade")
        n = recent(world, tid, other)
        if n:
            add("recent", -C["recent"] * n, f"Traded with {world.teams[other].name} {n}x this past year")
    score = sum(x["pts"] for x in fx)
    return dict(team=tid, score=score, accept=score >= 0, factors=fx)


def win_share(world, tid: str) -> float:
    h = (world.orgs.get(tid, {}).get("history") or [{}])[-1]
    return h["won"] / h["played"] if h.get("played") else 0.5


def consent(world, V: Valuer, pid: str, frm: str, to: str, deal: dict) -> dict:
    """{player, score, ok, factors, grudge}: whether he is willing to go (relationship points; ok at 0 or more) and,
    if not, the points he would hold against his new side."""
    from ..people.drivers import stage_points
    K, p = V.C["consent"], world.players[pid]
    fx = []

    def add(k, v, label):
        pts = round(v)
        if pts:
            fx.append(dict(k=k, pts=pts, label=label))
    nf, nt = world.teams[frm].name, world.teams[to].name
    add("settled", -K["settled"], "Settled where he is")
    rf, rt = relation(world, p, frm), relation(world, p, to)
    add("rel_from", -K["relation"] * rf, f"{'Happy' if rf >= 0 else 'Unhappy'} at {nf} ({rf:+.0f})")
    if rt:
        add("rel_to", K["relation"] * rt, f"{'Likes' if rt > 0 else 'Dislikes'} {nt} ({rt:+.0f})")
    now_reg, new_reg = V.in_xi(V.squad(frm), pid), V.in_xi(after(V, deal, to), pid)
    if new_reg and not now_reg:
        add("regular", K["regular"], f"A regular place at {nt}")
    elif now_reg and not new_reg:
        add("regular", -K["regular"], "Would lose his regular place")
    z = player_z(p, FORMATS)
    kind = world.teams[to].kind
    ds = (stage_points(world, p, world.orgs.get(to, {}).get("num_fans", 0.0), z, kind)[0]
          - stage_points(world, p, world.orgs.get(frm, {}).get("num_fans", 0.0), z, kind)[0])
    add("stage", ds, "A bigger stage" if ds > 0 else "A smaller stage")
    dsu = K["success"] * (win_share(world, to) - win_share(world, frm))
    add("success", dsu, "A more successful side" if dsu > 0 else "A less successful side")
    if pid in world.orgs.get(frm, {}).get("captain", {}).values():
        add("captain", -K["captain"], f"Captain of {nf}")
    score = sum(x["pts"] for x in fx)
    grudge = round(-world.org_config["people"]["memory"]["events"].get("traded_against_will", 0.0)
                   * K.get("unwilling", 1.0) * max(0, -score), 1)
    return dict(player=pid, name=p.name, frm=frm, to=to, score=score, ok=score >= 0, factors=fx, grudge=grudge)


def problems(world, V: Valuer, deal: dict, check_window: bool = True) -> list[str]:
    """Why the deal cannot happen as it stands (empty: it can, if both sides agree)."""
    C, M, T, P = V.C, world.org_config["market"], world.teams, world.players
    a, b, ag, bg = deal["a"], deal["b"], deal["a_gives"], deal["b_gives"]
    if a == b or a not in V.teams or b not in V.teams:
        return ["both sides must be in the same league or domestic game"]
    out = []
    if check_window and not window(world, V.sc)["open"]:
        out.append("the trade window is closed")
    if not ag and not bg:
        out.append("nobody is moving")
    if len(ag) > C["max_players"] or len(bg) > C["max_players"]:
        out.append(f"at most {C['max_players']} players a side")
    loans = world.market.get("loans", {})
    for t, gs in ((a, ag), (b, bg)):
        sq = set(V.squad(t))
        for pid in gs:
            if pid not in sq:
                out.append(f"{P[pid].name if pid in P else pid} is not under contract with {T[t].name}"
                           + (" for the next season" if V.sc[0] == "league" else ""))
            elif pid in loans:
                out.append(f"{P[pid].name} is on loan")
    fee = deal["fee"]
    if fee:
        payer = a if fee > 0 else b
        if world.orgs[payer]["cash"] < abs(fee):
            out.append(f"{T[payer].name} cannot pay the fee")
    for t in (a, b):
        ids = after(V, deal, t)
        nos = sum(V.overseas(x) for x in ids)
        if V.sc[0] == "league":
            R = LMK.rules(world, V.sc[1])
            gives = set(_sides(deal, t)[0])
            charges = sum(LMK.charge(r) for r in V.regs[t] if r.player not in gives)
            charges += sum(LMK.charge(V.reg(o, x)) for o in (a, b) if o != t for x in _sides(deal, t)[1] if V.reg(o, x))
            moved = LMK.cap_moved(world, V.sc[1], V.season, t)
            charges += moved - _sides(deal, t)[2]              # a fee paid counts against the cap, one received frees it
            if len(ids) > R["squad_max"]:
                out.append(f"{T[t].name} would have more than {R['squad_max']} players")
            if V.pre_auction:                                  # overseas places and the cap count from the auction on
                continue
            if nos > R["overseas_squad"] and nos > sum(V.overseas(x) for x in V.squad(t)):
                out.append(f"{T[t].name} would have more than {R['overseas_squad']} overseas players")
            if (charges > LMK.purse(world, V.sc[1], V.season) + 1
                    and charges > sum(LMK.charge(r) for r in V.regs[t]) + moved + 1):
                out.append(f"{T[t].name} would be over the salary cap")
        else:
            D = M["domestic"]
            hi = FA.target_size(world, t) + D["max_over_target"]
            if len(ids) > max(hi, len(V.squad(t))):
                out.append(f"{T[t].name} would have more than {hi} players")
            if len(ids) < min(D["min_squad"], len(V.squad(t))):
                out.append(f"{T[t].name} would fall below {D['min_squad']} players")
            if nos > V.S[V.main]["cap"] and nos > sum(V.overseas(x) for x in V.squad(t)):
                out.append(f"{T[t].name} has no overseas place for him")
    return out


def evaluate(world, deal: dict, viewer: str | None = None, V: Valuer | None = None) -> dict:
    """Everything about a deal: what each side thinks (an AI side's verdict; viewer's own analysts), whether each player
    is willing, what stands in the way. ok: it would go through now."""
    deal = norm(deal)
    V = V or valuer(world, scope(world, deal["a"]))
    probs = problems(world, V, deal)
    if probs and probs[0].startswith("both sides"):
        return dict(deal=deal, problems=probs, sides={}, consent=[], ok=False)
    sides = {t: assess(world, V, t, deal, ai=world.teams[t].manager == "ai") for t in (deal["a"], deal["b"])}
    if viewer in sides and world.teams[viewer].manager != "ai":
        sides[viewer]["analysts"] = True
    cons = [consent(world, V, pid, frm, to, deal) for frm, to, ids in ((deal["a"], deal["b"], deal["a_gives"]),
                                                                       (deal["b"], deal["a"], deal["b_gives"])) for pid in ids]
    ok = (not probs
          and all(s["accept"] for t, s in sides.items() if world.teams[t].manager == "ai"))
    return dict(deal=deal, problems=probs, sides=sides, consent=cons, ok=ok, rate=V.rate)


# ── making it happen ─────────────────────────────────────────────────────────
def execute(world, V: Valuer, deal: dict, date, ev, by: str = "ai") -> list:
    """Moves the players (their contracts go with them) and the fee; one moved against his will remembers it against
    his new side. -> events."""
    from ..org.economy import transfer
    from ..people.actions import ai_captains
    a, b, T, P = deal["a"], deal["b"], world.teams, world.players
    K = V.C["consent"]
    now = abs_week(date.season, date.week)
    for frm, to, ids in ((a, b, deal["a_gives"]), (b, a, deal["b_gives"])):
        org_to, org_from = world.orgs.get(to, {}), world.orgs.get(frm, {})
        for pid in ids:
            r = V.reg(frm, pid)
            if r is None:
                continue
            p = P[pid]
            unwilling = -consent(world, V, pid, frm, to, deal)["score"]
            r.team = to
            r.since = world.date.cricket_season               # his years with the side start again
            p.relations.setdefault(to, K["new_relation"])
            if unwilling > 0:
                remember(world, p, to, "traded_against_will", K.get("unwilling", 1.0) * unwilling)
            unlist(world, pid)
            for d in world.politics.get("demands", {}).values():
                if d["player"] == pid and d["team"] == frm and d["status"] == "open":
                    d["status"] = "lapsed"
            for k in ("renewals", "promises"):
                (org_from.get(k) or {}).pop(pid, None)
            if org_from.get("retain") is not None and pid in org_from["retain"]:
                org_from["retain"].remove(pid)
            if org_to.get("retain") is not None and pid not in org_to["retain"]:
                org_to["retain"].append(pid)
    fee = deal["fee"]
    if fee:
        payer, payee = (a, b) if fee > 0 else (b, a)
        transfer(world, payer, payee, "transfers", abs(fee))
        if V.sc[0] == "league":                          # and comes off the payer's cap for the coming edition
            LMK.move_cap(world, V.sc[1], V.season, payer, abs(fee))
            LMK.move_cap(world, V.sc[1], V.season, payee, -abs(fee))
    for t in (a, b):
        ai_captains(world, t, date)
    seq = world.market.get("trade_seq", 0) + 1
    world.market["trade_seq"] = seq
    h = dict(id=f"x{seq:05d}", week=now, day=date.day, season=date.cricket_season, scope=list(V.sc), a=a, b=b,
             a_gives=list(deal["a_gives"]), b_gives=list(deal["b_gives"]), fee=fee, by=by,
             names={x: P[x].name for x in deal["a_gives"] + deal["b_gives"]})
    hist = history(world)
    hist.append(h)
    del hist[:-300]
    return [ev("trade_done", dict(id=h["id"], a=a, b=b, a_name=T[a].name, b_name=T[b].name,
                                  a_gives=[P[x].name for x in deal["a_gives"]], b_gives=[P[x].name for x in deal["b_gives"]],
                                  fee=fee), [a, b] + deal["a_gives"] + deal["b_gives"])]


def propose(world, deal: dict, date, ev, by: str) -> tuple[bool, dict, list]:
    """A manager's proposal, answered at once: (done, the evaluation, events)."""
    deal = norm(deal)
    sc = scope(world, deal["a"])
    if sc is None:
        return False, dict(deal=deal, problems=["only franchises and domestic clubs trade players"], sides={}, consent=[], ok=False), []
    V = valuer(world, sc)
    e = evaluate(world, deal, by, V)
    if not e["ok"]:
        return False, e, []
    return True, e, execute(world, V, deal, date, ev, by)


def fee_for(pts: float, rate: float) -> float:
    """The fee worth pts points (rounded up to two significant figures)."""
    x = max(0.0, pts) / 10 * rate
    if x <= 0:
        return 0.0
    from math import ceil, floor, log10
    q = 10 ** max(2, floor(log10(x)) - 1)
    return float(ceil(x / q) * q)


def counter(world, deal: dict, viewer: str) -> tuple[dict, str]:
    """What the other (AI) side would want for this: when it would say no, or the deal breaks a squad rule, more from the
    viewer (one player at a time: the one that breaks fewest rules, then gets a yes for least, else comes nearest to
    one; then a fee for what is still missing); when the viewer only offers, what it would give back (a player of its
    own the viewer's analysts like, then a fee up to what it would pay, keeping counter_keep). -> (the deal, a note)."""
    deal = norm(deal)
    sc = scope(world, deal["a"])
    if sc is None:
        return deal, "no trades here"
    V = valuer(world, sc)
    them = deal["b"] if deal["a"] == viewer else deal["a"]
    mine_key, their_key = ("a_gives", "b_gives") if deal["a"] == viewer else ("b_gives", "a_gives")
    sign = 1 if deal["a"] == viewer else -1                 # fee from the viewer, in the deal's terms
    C, loans = V.C, world.market.get("loans", {})

    def key(d):
        """Fewer broken rules first, then whether they would say yes, then (if so) the least it costs the viewer, else
        how much nearer to a yes it is."""
        s2 = assess(world, V, them, d)["score"]
        cost = assess(world, V, viewer, d, ai=False)["score"] if s2 >= 0 else s2
        return (-len(problems(world, V, d, check_window=False)), s2 >= 0, cost)
    k = key(deal)
    start = (list(deal[mine_key]), list(deal[their_key]), deal["fee"])
    if not k[1] or k[0] < 0:
        pool = [x for x in V.squad(viewer) if x not in deal[mine_key] and x not in loans]
        for _ in range(C["max_players"] - len(deal[mine_key])):
            if k[1] and k[0] == 0:
                break
            best = None
            for x in pool:
                d2 = dict(deal, **{mine_key: deal[mine_key] + [x]})
                k2 = key(d2)
                if k2 > k and (best is None or k2 > best[0]):
                    best = (k2, d2)
            if best is None:
                break
            k, deal = best
            pool = [x for x in pool if x not in deal[mine_key]]
        sc_ = assess(world, V, them, deal)["score"]
        if sc_ < 0:
            deal = dict(deal, fee=round(deal["fee"] + sign * fee_for(-sc_ + 1, V.rate / C["fee"]), -2))
        changed = (deal[mine_key], deal[their_key], deal["fee"]) != start
        return deal, ("what they would want" if changed else "nothing they would take makes this work")
    if deal[mine_key] and not deal[their_key]:
        mine = assess(world, V, viewer, deal, ai=False)["score"]
        s, best = assess(world, V, them, deal)["score"], None
        for x in V.squad(them):
            if x in loans:
                continue
            d2 = dict(deal, **{their_key: [x]})
            if problems(world, V, d2, check_window=False):
                continue
            s2 = assess(world, V, them, d2)["score"]
            if s2 < 0:
                continue
            m2 = assess(world, V, viewer, d2, ai=False)["score"]
            if m2 > mine and (best is None or m2 > best[0]):
                best = (m2, s2, d2)
        if best is not None:
            deal, s = best[2], best[1]
        if s > C["counter_keep"]:
            give = min(fee_for(s - C["counter_keep"], V.rate / C["fee"]), max(0.0, world.orgs[them]["cash"]))
            give -= give % 100
            if give > 0:
                deal = dict(deal, fee=round(deal["fee"] - sign * give, -2))
        changed = (deal[mine_key], deal[their_key], deal["fee"]) != start
        return deal, ("what they would give" if changed else "they would take this, but give nothing for it")
    return deal, "they would take this as it stands"


# ── offers to a manager ──────────────────────────────────────────────────────
def offers(world) -> dict:
    return world.market.setdefault("trade_offers", {})


def offer_to_manager(world, deal: dict, ev) -> list:
    """An AI side's deal for a manager's team (deal["a"] the AI side asking, deal["b"] the manager's)."""
    C = config(world)
    now = abs_week(world.date.season, world.date.week)
    to, frm = deal["b"], deal["a"]
    mine = [o for o in offers(world).values() if o["status"] == "open" and o["b"] == to]
    if len(mine) >= C["max_offers"] or any(o["a"] == frm for o in mine):
        return []
    seq = world.market.get("trade_seq", 0) + 1
    world.market["trade_seq"] = seq
    oid = f"o{seq:05d}"
    offers(world)[oid] = dict(norm(deal), id=oid, created=now, expires=now + C["offer_weeks"], status="open")
    P = world.players
    return [ev("trade_offer", dict(id=oid, team=frm, name=world.teams[frm].name, to=to,
                                   want=[P[x].name for x in deal["b_gives"]], give=[P[x].name for x in deal["a_gives"]],
                                   fee=deal["fee"]), [to, frm])]


def reply(world, oid: str, answer: str, date, ev, manager_team: str) -> tuple[bool, str, list]:
    """A manager's answer to an offer: accept (if it still works for the other side and the players) or decline."""
    o = offers(world).get(oid)
    if o is None or o["status"] != "open" or o["b"] != manager_team:
        return False, "no such open offer", []
    if answer != "accept":
        o["status"] = "declined"
        return True, "declined", []
    deal = norm(o)
    V = valuer(world, scope(world, deal["a"]))
    e = evaluate(world, deal, manager_team, V)
    if not e["ok"]:
        o["status"] = "withdrawn"
        why = e["problems"] or [f"it no longer suits {world.teams[deal['a']].name}"]
        return False, why[0], []
    o["status"] = "accepted"
    return True, "done", execute(world, V, deal, date, ev, by="offer")


# ── the AI's week ────────────────────────────────────────────────────────────
def build(world, V: Valuer, a: str, b: str, want: list[str]) -> dict | None:
    """The deal side a would offer b for these players (None if no deal works for both): them alone;
    else with the squad player of a's that b likes best (one that also keeps both squads within the rules), then a fee
    for what is still missing."""
    C = V.C
    loans = world.market.get("loans", {})
    deal = dict(a=a, b=b, a_gives=[], b_gives=list(want), fee=0.0)
    sb = assess(world, V, b, deal)["score"]
    if sb < 0 or problems(world, V, deal):
        mine = V.squad(a)
        rest = after(V, deal, b)
        opts = sorted(((V.quick_gain(rest, q), q) for q in mine if q not in loans and not V.in_xi(mine, q)), reverse=True)
        best = None
        for _, q in opts[:C["ai_sweeteners"]]:
            d2 = dict(deal, a_gives=[q])
            k = (not problems(world, V, d2), assess(world, V, b, d2)["score"])
            if assess(world, V, a, d2)["score"] >= C["ai_margin"] and (best is None or k > best[0]):
                best = (k, d2)
        if best is not None and best[0] > (not problems(world, V, deal), sb):
            (_, sb), deal = best
    if sb < 0:
        deal["fee"] = fee_for(-sb + 1, V.rate / C["fee"])
        sb = assess(world, V, b, deal)["score"]
    if sb < 0 or assess(world, V, a, deal)["score"] < C["ai_margin"] or problems(world, V, deal):
        return None
    return deal


def find_deal(world, V: Valuer, tid: str, rng, only: str | None = None) -> dict | None:
    """The deal an AI side goes for this week, if any: the players elsewhere (at only, if given) it expects most from,
    by what each would add to its squad less what he adds to his own (ai_wants_out more for one who wants out); a few
    of the best tried."""
    C = V.C
    mine = V.squad(tid)
    loans = world.market.get("loans", {})
    cands = []
    for o in V.teams:
        if o == tid or (only is not None and o != only):
            continue
        marg = V.marginal(o)
        for pid in V.squad(o):
            if pid in loans:
                continue
            g = V.quick_gain(mine, pid)
            if g < C["ai_min_gain"]:
                continue
            surplus = g - marg.get(pid, 0.0) + (C["ai_wants_out"] * g if wants_out(world, pid, o) else 0.0)
            if surplus > 0:
                cands.append((round(surplus, 6), pid, o))
    cands.sort(key=lambda x: (-x[0], x[1]))
    pool = cands[:C["ai_targets"]]
    rng.shuffle(pool)
    for _, pid, o in pool[:C["ai_attempts"]]:
        d = build(world, V, tid, o, [pid])
        if d is not None:
            return d
    return None


def weekly(world, rng, events: list, ev) -> None:
    """Offers lapse, listings of players who have left their side are cleared, and AI sides in an open window look
    for deals."""
    if not world.orgs or "trades" not in world.org_config.get("market", {}):
        return
    C = config(world)
    now = abs_week(world.date.season, world.date.week)
    for o in offers(world).values():
        if o["status"] == "open" and now >= o["expires"]:
            o["status"] = "expired"
    for oid in [k for k, o in offers(world).items() if o["status"] != "open" and now - o["created"] > 52]:
        del offers(world)[oid]
    for pid in sorted(listed(world)):
        L = listed(world)[pid]
        r = next((x for x in world.registrations if x.player == pid and x.team == L["team"] and x.kind != "national"), None)
        if r is None:
            del listed(world)[pid]
    open_ = [sc for sc in scopes(world) if window(world, sc)["open"]]
    for sc in sorted(rng.sample(open_, min(len(open_), C["ai_scopes"]))):
        teams = teams_of(world, sc)
        ai = [t for t in teams if world.teams[t].manager == "ai" and recent(world, t, weeks=C["recent_weeks"]) < C["max_recent"]]
        if len(teams) < 2 or not ai:
            continue
        n = max(1, round(len(teams) * C["ai_try"])) if sc[0] == "league" else C["ai_clubs"]
        V, done = None, 0
        for tid in rng.sample(ai, min(n, len(ai))):
            if done >= C["ai_per_week"]:
                break
            V = V or valuer(world, sc)
            deal = find_deal(world, V, tid, rng)
            if deal is None:
                continue
            if world.teams[deal["b"]].manager != "ai":
                evs = offer_to_manager(world, deal, ev)
                events += evs
                done += bool(evs)
                continue
            events += execute(world, V, deal, world.date, ev)
            V, done = None, done + 1
    for sc in open_:                                     # a manager's side always has a few offers to look at
        for me in [t for t in teams_of(world, sc) if world.teams[t].manager != "ai"]:
            asked = {o["a"] for o in offers(world).values() if o["status"] == "open" and o["b"] == me}
            if len(asked) >= C["max_offers"]:
                continue
            V = valuer(world, sc)
            ai = [t for t in teams_of(world, sc) if world.teams[t].manager == "ai" and t not in asked]
            for tid in rng.sample(ai, min(len(ai), C["offer_tries"])):
                deal = find_deal(world, V, tid, rng, only=me)
                if deal is not None:
                    events += offer_to_manager(world, deal, ev)
                if sum(o["status"] == "open" and o["b"] == me for o in offers(world).values()) >= C["max_offers"]:
                    break


def best_offer(world, V: Valuer, o: str, tid: str, pid: str) -> tuple[dict, int] | None:
    """What side o would give tid for pid: him for nothing or for one of the ai_sweeteners players of o's that would
    add most to tid's squad, each topped up with cash up to what o would still gain beyond counter_keep (candidates also the players nearest his wage, so a deal fits under the cap), kept to
    the rules; of the deals o would make (ai_margin to spare), the one tid's analysts like best. -> (deal, their score
    of it to tid) or None."""
    C, loans = V.C, world.market.get("loans", {})
    base = dict(a=o, b=tid, a_gives=[], b_gives=[pid], fee=0.0)
    rest = after(V, base, tid)
    pool = [q for q in V.squad(o) if q not in loans]
    useful = sorted(pool, key=lambda q: (-V.quick_gain(rest, q), q))[:C["ai_sweeteners"]]
    wage = LMK.charge(V.reg(tid, pid)) if V.sc[0] == "league" else 0.0
    alike = sorted(pool, key=lambda q: (abs(LMK.charge(V.reg(o, q)) - wage), q))[:C["ai_sweeteners"]] if wage else []
    best = None
    for d in [base] + [dict(base, a_gives=[q]) for q in dict.fromkeys(useful + alike)]:
        s = assess(world, V, o, d)["score"]
        if s < C["ai_margin"] or problems(world, V, d):
            continue
        cash = min(fee_for(s - C["counter_keep"], V.rate / C["fee"]), max(0.0, world.orgs[o]["cash"]))
        cash -= cash % 100
        for fee in ([cash, 0.0] if cash > 0 else [0.0]):
            d2 = dict(d, fee=fee)
            if fee and (assess(world, V, o, d2)["score"] < C["ai_margin"] or problems(world, V, d2)):
                continue
            mine = assess(world, V, tid, d2, ai=False)["score"]
            if best is None or mine > best[1]:
                best = (d2, mine)
            break
    return best


def interest(world, V: Valuer, tid: str, pid: str) -> list[dict]:
    """The AI sides that would want a player tid puts on the block, most first: what he would add to each squad, how
    he would fit, and the best deal each would offer for him (best_offer; None when it cannot fit him in)."""
    rows = []
    for o in V.teams:
        if o == tid or world.teams[o].manager != "ai":
            continue
        g = V.quick_gain(V.squad(o), pid)
        if g * 10 >= 0.5:
            rows.append((g, o))
    rows.sort(key=lambda x: (-x[0], x[1]))
    out = []
    for g, o in rows[:V.C["interest_n"]]:
        b = best_offer(world, V, o, tid, pid)
        out.append(dict(team=o, pts=round(10 * g), fit=V.arrival(V.squad(o), pid)[1], deal=b and b[0], mine=b and b[1]))
    return out
