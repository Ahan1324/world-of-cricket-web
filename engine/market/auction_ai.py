"""
How AI franchises bid in an auction (league_market runs the room; this decides what each team does). Settings in
data/org/market.json "auction_ai" (world.org_config["market"]["auction_ai"]).

Squad worth (`Side`): the best XI from the squad in points above a floor player (z - floor_z, z as the selectors judge
him: selection.judged): batting by slot weight (selection.SLOT_WEIGHT, best batter first), the five best bowling
options (each weighted by his bowler tier, selection.TIER_WEIGHT) and a sixth at sixth_bowler, less pace_short per
quick short of pace_min and spin_short per spinner short of spin_min among the five and no_keeper without a keeper,
with at most overseas_xi overseas players; plus impact x the best Impact Player substitute where the league plays the
rule, and cover: the best bench keeper, batters, quicks and spinners at the cover weights. Every squad also holds
replacement-level stand-ins (`ghosts`, ids ~...: the repl_rank x teams-th best batter, keeper, quick and spinner among
the players still to come, falling to nothing as the pool runs out), so a player's gain to a team (its squad's worth
with him less without him) is what he adds above what it can always get near the floor, never above an empty place;
a stand-in left in the XI is a gap.

Plan (`Room.replan`): the room as every team can forecast it (squads and purses are public). The players still to
come (none below replacement level; the best plan_depth x the open places, at most plan_max) go, best first, to the
team that would pay most for him (its rate x his gain to it), at the second-highest such price, at least his base:
the forecast price. A team's rate (money per point) then becomes what it can spend (purse less the floor for each
place it must still fill to squad_min) over the gains its plan brings, so that buying its plan would use its purse:
plan_iters rounds at the start, then one round from the last rates every plan_every players sold, every tenth of
the sets and every new round. Rates are capped at the room's median rate at the start x (rate_cap + rate_late x
(share of the sets gone)^2): early on a team with money and little to want does not pay any price; by the end money
left over is worth nothing.

Limit (`Room.limit`): what a team will pay: its rate x his gain, less the surplus buying him loses it on its best
planned alternative (rate x gain - forecast price; buying both may still pay, if its squad and overseas places allow
both), times a scouting draw (scout_sd), at most its max bid; above half of max_share of the league's purse it rises
ever more slowly toward max_share. An overseas place is scarce: one of a team's last k goes only to a player whose
gain is at least slot_bar x the k-th best among the next os_look overseas players.

Bidding (`Room.tape`): an English auction on the league's ladder, played out as a tape of bids. The team just outbid
answers with probability duel; otherwise any team still under its limit comes in, those with more headroom more
likely. A team may push a rival's price (with probability push_chance per lot against a team with more to spend than
itself, half that otherwise): it bids on while the price is below push_margin of its estimate of the leader's limit
(within est_sd) and at most push_tol above its own limit, so it may be left holding him. In a mega auction a former
team with a right-to-match card sits out a player it means to match.

Right to match (`Room.card_ok`, `Room.final_raise`): the former team matches when its limit covers the final bid and
the player is worth a card (his surplus is at least card_keep of what its cards would bring on its other released
players still to come); first the winner raises once: just above its estimate of the holder's limit when it can
afford that (the holder should let him go), otherwise to its own limit (the holder pays more for him).

Accelerated rounds (`Room.nominations`): each team names the unsold players it would still buy at their base, best
surplus first, up to its open places.
"""
from __future__ import annotations

import math
import random
from bisect import insort
from statistics import NormalDist

NEG = -1e9
_ND = NormalDist()


def config(world) -> dict:
    return world.org_config["market"]["auction_ai"]


def _z(j) -> float | None:
    """z of a judged (rating, z) pair: the z, else the rating's percentile as a z."""
    if not j:
        return None
    if j[1] is not None:
        return j[1]
    return _ND.inv_cdf(min(0.995, max(0.005, j[0] / 100.0)))


def feat(world, lg: str | None, p, C: dict, fmt: str = "t20", home: str | None = None) -> tuple:
    """(bat points, bowl points, keeper, 'pace' / 'spin' / None, overseas) as the selectors see him in a format (T20
    unless given); overseas against the league's country, or home (a domestic game's) when given."""
    from ..bowler_tiers import tier
    from ..fixtures import league_country
    from ..selection import TIER_WEIGHT, is_bowler, judged
    z0 = C["floor_z"]
    zb = _z(judged(p, fmt, "ability"))
    bat = max(0.0, (zb if zb is not None else z0) - z0)
    bowl, kind = 0.0, None
    if is_bowler(p):
        zs = [z for z in (_z(judged(p, fmt, "attack")), _z(judged(p, fmt, "control"))) if z is not None]
        w = TIER_WEIGHT[tier(world, p, fmt)]
        if zs and w > 0:
            bowl, kind = w * max(0.0, sum(zs) / len(zs) - z0), p.bowl_type
    return (round(bat, 4), round(bowl, 4), bool(p.keeper), kind, p.nationality != (home or league_country(world, lg)))


def quality(f: tuple) -> float:
    """A player's standing in the pool whoever buys him: his better suit, some of the other, the gloves."""
    return max(f[0], f[1]) + 0.5 * min(f[0], f[1]) + (0.5 if f[2] else 0.0)


# ── what a squad is worth ────────────────────────────────────────────────────
def _score(bats: list, bowls: list, keepers: int, n_os: int, S: dict) -> float:
    """An XI's points from its batting points and (points, is pace) bowling options, both sorted ascending (fewer
    than 11: the places left count nothing)."""
    if n_os > S["cap"]:
        return NEG
    bw, ow = S["bw"], S["ow"]
    n, m = len(bats), len(bowls)
    s = 0.0
    for k in range(min(n, len(bw))):
        s += bw[k] * bats[n - 1 - k]
    npace = 0
    for k in range(min(m, len(ow))):
        v, pace = bowls[m - 1 - k]
        s += ow[k] * v
        if k < 5 and pace:
            npace += 1
    s -= S["pace_short"] * max(0, S["pace_min"] - npace) + S["spin_short"] * max(0, S["spin_min"] - (min(m, 5) - npace))
    if not keepers:
        s -= S["no_keeper"]
    return s


def _bowl(f: tuple):
    return (f[1], f[3] == "pace") if f[1] > 0 else None


def xi_score(fs: list, S: dict) -> float:
    return _score(sorted(f[0] for f in fs), sorted(b for f in fs if (b := _bowl(f))),
                  sum(f[2] for f in fs), sum(f[4] for f in fs), S)


def _wsum(w: list, top: list, v: float | None = None) -> float:
    """Weighted sum of a short descending list (with v inserted, if given), weights w over its first len(w)."""
    out, k, n = 0.0, 0, len(w)
    for x in top:
        if v is not None and v > x:
            if k < n:
                out += w[k] * v
                k += 1
            v = None
        if k < n:
            out += w[k] * x
            k += 1
    if v is not None and k < n:
        out += w[k] * v
    return out


class Bench:
    """The bench as cover and as Impact Player substitutes: the best few per role, the best batter and bowler."""
    __slots__ = ("cv", "kp", "bt", "pc", "sp", "bl", "ba", "ol", "oa", "cover")

    def __init__(self, fs: list, S: dict):
        cv = self.cv = S["cover"]
        self.kp = sorted((f[0] for f in fs if f[2]), reverse=True)[:len(cv["keeper"])]
        self.bt = sorted((f[0] for f in fs), reverse=True)[:len(cv["bat"])]
        self.pc = sorted((f[1] for f in fs if f[3] == "pace"), reverse=True)[:len(cv["pace"])]
        self.sp = sorted((f[1] for f in fs if f[3] == "spin"), reverse=True)[:len(cv["spin"])]
        self.bl = max((f[0] for f in fs if not f[4]), default=0.0)
        self.ba = max((f[0] for f in fs), default=0.0)
        self.ol = max((f[1] for f in fs if not f[4]), default=0.0)
        self.oa = max((f[1] for f in fs), default=0.0)
        self.cover = (_wsum(cv["keeper"], self.kp) + _wsum(cv["bat"], self.bt) + _wsum(cv["pace"], self.pc)
                      + _wsum(cv["spin"], self.sp))

    def value(self, f: tuple | None, S: dict, b7: float, o5: float, os_room: bool) -> float:
        """Cover plus the Impact Player, with one more player f on the bench (b7 / o5: the XI's 7th batter and 5th
        bowler; os_room: an overseas substitute may come in)."""
        cv, s = self.cv, self.cover
        ba, oa, bl, ol = self.ba, self.oa, self.bl, self.ol
        if f is not None:
            if f[2]:
                s += _wsum(cv["keeper"], self.kp, f[0]) - _wsum(cv["keeper"], self.kp)
            s += _wsum(cv["bat"], self.bt, f[0]) - _wsum(cv["bat"], self.bt)
            if f[3] == "pace":
                s += _wsum(cv["pace"], self.pc, f[1]) - _wsum(cv["pace"], self.pc)
            elif f[3] == "spin":
                s += _wsum(cv["spin"], self.sp, f[1]) - _wsum(cv["spin"], self.sp)
            ba, oa = max(ba, f[0]), max(oa, f[1])
            if not f[4]:
                bl, ol = max(bl, f[0]), max(ol, f[1])
        imp = S["impact"]
        if imp:
            best = max(S["bw"][6] * ((ba if os_room else bl) - b7), (oa if os_room else ol) - o5)
            if best > 0:
                s += imp * best
        return s


def _b7(bats: list) -> float:
    return bats[-7] if len(bats) >= 7 else 0.0


def _o5(bowls: list) -> float:
    return bowls[-5][0] if len(bowls) >= 5 else 0.0


class Side:
    """A squad as the auction sees it: its players' features, its best XI and what it is worth."""
    __slots__ = ("S", "fs", "xi", "total", "_xs", "_bats", "_bowls", "_kp", "_os", "_bench", "_score")

    def __init__(self, S: dict, fs: dict, xi: list | None = None):
        self.S, self.fs = S, fs
        self.xi = best_xi(fs, S) if xi is None else xi
        self._prep()

    def _prep(self) -> None:
        S, fs = self.S, self.fs
        xs = [fs[x] for x in self.xi]
        ids = set(self.xi)
        self._xs = xs
        self._bats = sorted(f[0] for f in xs)
        self._bowls = sorted(b for f in xs if (b := _bowl(f)))
        self._kp, self._os = sum(f[2] for f in xs), sum(f[4] for f in xs)
        self._bench = Bench([g for k, g in fs.items() if k not in ids], S)
        self._score = _score(self._bats, self._bowls, self._kp, self._os, S)
        self.total = self._score + self._bench.value(None, S, _b7(self._bats), _o5(self._bowls), self._os < S["cap"])

    def _with(self, f: tuple) -> tuple[float, list, int]:
        """Best worth with a new player f: (worth, the XI's ids with None for him, the place he takes or -1)."""
        S, xs, a, o = self.S, self._xs, self._bats, self._bowls
        cap, fb = S["cap"], _bowl(f)
        best = (self._score + self._bench.value(f, S, _b7(a), _o5(o), self._os < cap), self.xi, -1)
        if len(xs) < 11:
            a2, o2 = a.copy(), o.copy()
            insort(a2, f[0])
            if fb:
                insort(o2, fb)
            n_os = self._os + f[4]
            sc = _score(a2, o2, self._kp + f[2], n_os, S)
            if sc > NEG / 2:
                v = sc + self._bench.value(None, S, _b7(a2), _o5(o2), n_os < cap)
                if v > best[0] + 1e-12:
                    best = (v, self.xi + [None], len(xs))
            return best
        tried = set()
        for i, x in enumerate(xs):
            n_os = self._os - x[4] + f[4]
            if n_os > cap or x in tried or (f[0] <= x[0] and f[1] <= x[1] and f[2] <= x[2] and f[4] >= x[4]):
                continue                                  # over the limit, the same as one tried, or no better than x
            tried.add(x)
            a2 = a.copy()
            a2.remove(x[0])
            insort(a2, f[0])
            o2 = o.copy()
            xb = _bowl(x)
            if xb:
                o2.remove(xb)
            if fb:
                insort(o2, fb)
            sc = _score(a2, o2, self._kp - x[2] + f[2], n_os, S)
            v = sc + self._bench.value(x, S, _b7(a2), _o5(o2), n_os < cap)
            if v > best[0] + 1e-12:
                best = (v, self.xi[:i] + [None] + self.xi[i + 1:], i)
        return best

    def gain(self, f: tuple) -> float:
        return max(0.0, self._with(f)[0] - self.total)

    def plus(self, pid: str, f: tuple, refine: bool = False) -> "Side":
        _, xi, _ = self._with(f)
        fs = dict(self.fs)
        fs[pid] = f
        xi = [pid if x is None else x for x in xi]
        return Side(self.S, fs, improve(fs, xi, self.S) if refine else xi)


def best_xi(fs: dict, S: dict) -> list:
    """Greedy, then single swaps until none helps."""
    ids = sorted(fs)
    xi: list = []
    while len(xi) < 11:
        cur = [fs[x] for x in xi]
        best, bv, tried = None, NEG, set()
        for pid in ids:
            if pid not in xi and fs[pid] not in tried:
                tried.add(fs[pid])
                v = xi_score(cur + [fs[pid]], S)
                if v > bv + 1e-12:
                    best, bv = pid, v
        if best is None or bv <= NEG / 2:
            break
        xi.append(best)
    return improve(fs, xi, S)


def improve(fs: dict, xi: list, S: dict) -> list:
    """Single swaps (a bench player for one in the XI) while one adds to the squad's worth."""
    for _ in range(4):
        better, tried = False, set()
        for pid in sorted(fs):
            if pid in xi or fs[pid] in tried:
                continue
            tried.add(fs[pid])
            sub = Side(S, {k: v for k, v in fs.items() if k != pid}, list(xi))
            v, nxi, at = sub._with(fs[pid])
            if at >= 0 and v > _worth_benched(sub, fs[pid]) + 1e-9:
                xi = [pid if x is None else x for x in nxi]
                better = True
        if not better:
            break
    return xi


def _worth_benched(side: Side, f: tuple) -> float:
    S = side.S
    return side._score + side._bench.value(f, S, _b7(side._bats), _o5(side._bowls), side._os < S["cap"])


def ghosts(repl: dict) -> dict:
    """Replacement-level stand-ins (ids start with ~) in every squad, so a player's gain is above what a team can
    always get, never above an empty place: enough for an XI and its cover."""
    out = {}
    for k, n in (("bat", 6), ("keeper", 2), ("pace", 5), ("spin", 3)):
        for i in range(n):
            if k == "bat":
                f = (repl["bat"], 0.0, False, None, False)
            elif k == "keeper":
                f = (repl["keeper"], 0.0, True, None, False)
            else:
                f = (0.0, repl[k], False, k, False)
            out[f"~{k}{i}"] = f
    return out


def gap_kinds(s: Side) -> dict:
    """What each stand-in in the XI stands in for: bat / keeper / pace / spin. Only the XI's first keeper keeps
    wicket; another keeper stand-in fills a batting place."""
    out, kept = {}, any(s.fs[x][2] for x in s.xi if not x.startswith("~"))
    for x in s.xi:
        if x.startswith("~"):
            k = x[1:].rstrip("0123456789")
            if k == "keeper":
                k, kept = ("bat" if kept else "keeper"), True
            out[x] = k
    return out


# ── the room as the AI sees it ───────────────────────────────────────────────
class Room:
    """The AI's view of one live auction room (a league_market room dict): features, squads, the plan."""

    def __init__(self, world, room: dict):
        from .. import match_rules
        from . import league_market as LMK
        self.w, self.room, self.LMK = world, room, LMK
        lg = room["league"]
        self.lg, self.R, self.C = lg, LMK.rules(world, lg), config(world)
        C = self.C
        from ..selection import SLOT_WEIGHT
        self.S = dict(cap=self.R["overseas_xi"], bw=SLOT_WEIGHT["t20"], ow=[1, 1, 1, 1, 1, C["sixth_bowler"]],
                      pace_min=C["pace_min"], pace_short=C["pace_short"], spin_min=C["spin_min"], spin_short=C["spin_short"],
                      no_keeper=C["no_keeper"], cover=C["cover"],
                      impact=C["impact"] if match_rules.rules_of(world).get(lg, {}).get("impact_player") else 0.0)
        self._f: dict = {}
        self._sides: dict = {}
        self._bars: dict = {}
        self._come = None
        self.ghosts = ghosts((room.get("plan") or {}).get("repl") or self.replacement())

    # features and squads
    def f(self, pid: str) -> tuple:
        if pid not in self._f:
            self._f[pid] = feat(self.w, self.lg, self.w.players[pid], self.C)
        return self._f[pid]

    def replacement(self) -> dict:
        """The level of the marginal squad player still to come, per role: what a team can always get near the floor.
        The repl_rank-th best batter, keeper, quick and spinner per team with places left among the players still to
        come (nothing when there are not that many: it falls to nothing as the pool runs out). Keepers are counted among
        home players only: a stand-in takes no overseas place, and home keepers are scarce."""
        fs = [self.f(pid) for pid, _ in self.to_come()]
        R = self.R
        n = sum(1 for b in self.room["books"].values() if b["count"] < R["squad_max"])
        rk = self.C["repl_rank"]
        out = {}
        for k, vals in (("bat", [f[0] for f in fs]), ("keeper", [f[0] for f in fs if f[2] and not f[4]]),
                        ("pace", [f[1] for f in fs if f[3] == "pace"]), ("spin", [f[1] for f in fs if f[3] == "spin"])):
            vals.sort(reverse=True)
            i = int(rk[k] * n)
            out[k] = round(vals[i], 3) if i < len(vals) else 0.0
        return out

    def side(self, tid: str) -> Side:
        ids = tuple(self.room["books"][tid]["ids"])
        key = (ids, id(self.ghosts))
        s = self._sides.get(tid)
        if s is None or s[0] != key:
            fs = dict(self.ghosts)
            fs.update({x: self.f(x) for x in ids if x in self.w.players})
            s = (key, Side(self.S, fs))
            self._sides[tid] = s
        return s[1]

    def bought(self, tid: str, pid: str) -> None:
        """The book already holds him: move the squad on without searching it again."""
        s = self._sides.get(tid)
        if s is not None and pid not in s[1].fs:
            self._sides[tid] = ((tuple(self.room["books"][tid]["ids"]), id(self.ghosts)), s[1].plus(pid, self.f(pid), refine=True))

    def teams(self) -> list[str]:
        return sorted(self.room["books"])

    def spend(self, tid: str, extra: int = 0) -> float:
        b = self.room["books"][tid]
        return max(0.0, b["purse"] - self.R["floor"] * max(0, self.R["squad_min"] - b["count"] - extra))

    def to_come(self) -> list[list]:
        """[pid, base] of the players still to be auctioned, then (while rounds remain) those unsold so far."""
        r = self.room
        sold = {x[0] for x in r["results"]}
        out, seen = [], set()
        for l in r["lots"][r["i"]:]:
            if l[0] not in sold and l[0] not in seen:
                seen.add(l[0])
                out.append([l[0], l[1]])
        if r.get("round", 0) < self.LMK.extra_rounds(self.w, self.lg):
            for l in r["lots"][:r["i"]]:
                if l[0] not in sold and l[0] not in seen:
                    seen.add(l[0])
                    out.append([l[0], l[1]])
        return out

    # the plan
    def progress(self) -> float:
        """How far through the auction: the share of the sets' lots gone, 1 in the rounds after them."""
        r = self.room
        if r.get("round", 0) > 0:
            return 1.0
        n = sum(1 for l in r["lots"] if len(l) < 3 or not str(l[2]).startswith(("ACC", "R2")))
        return min(1.0, r["i"] / max(1, n))

    def below(self, f: tuple, repl: dict | None = None) -> bool:
        """No better than the replacement level at anything (his gain to any squad is nothing)."""
        r = repl or (self.room.get("plan") or {}).get("repl")
        if not r:
            return False
        return (f[0] <= r["bat"] and (not f[2] or f[0] <= r["keeper"])
                and (f[3] is None or f[1] <= r[f[3]]))

    def plan(self) -> dict:
        P = self.room.get("plan")
        sold = len(self.room["results"])
        if (P is None or sold - P["sold"] >= self.C["plan_every"] or P.get("round") != self.room.get("round", 0)
                or self.progress() - P.get("prog", 0.0) >= 0.1):
            P = self.replan(P)
        return P

    def replan(self, old: dict | None) -> dict:
        C, R, teams = self.C, self.R, self.teams()
        repl = self.replacement()
        self.ghosts = ghosts(repl)
        self._bars.clear()
        cands = self.to_come()
        open_slots = sum(max(0, R["squad_max"] - self.room["books"][t]["count"]) for t in teams)
        cands = [x for x in cands if not self.below(self.f(x[0]), repl)]
        cands.sort(key=lambda x: (-quality(self.f(x[0])), x[0]))
        cands = cands[:min(C["plan_max"], max(20, int(C["plan_depth"] * open_slots)))]
        iters = C["plan_iters"] if old is None else 1
        prog = self.progress()
        if old is None:                     # first plan: from a rough guess, the rates settle uncapped; the room's
            kappa = {}                      # median then anchors the cap
            for t in teams:
                s = self.side(t)
                gs = sorted((s.gain(self.f(pid)) for pid, _ in cands[:60]), reverse=True)
                k = max(1, R["squad_min"] - self.room["books"][t]["count"])
                kappa[t] = self.spend(t) / max(0.05, sum(gs[:k]))
            self._settle_rates(cands, kappa, iters, math.inf)
            base_k = sorted(kappa.values())[len(kappa) // 2] if kappa else 1.0
            iters = 1
        else:
            kappa, base_k = dict(old["kappa"]), old["base"]
        cap = base_k * (C["rate_cap"] + C["rate_late"] * prog ** 2)    # money left at the end is worth nothing
        for t in teams:
            kappa[t] = min(cap, kappa.get(t, base_k))
        alloc, price = self._settle_rates(cands, kappa, iters, cap)
        P = dict(sold=len(self.room["results"]), round=self.room.get("round", 0), prog=round(prog, 3), base=base_k, repl=repl,
                 kappa={t: round(v, 4) for t, v in kappa.items()}, price={k: round(v, 2) for k, v in price.items()},
                 alloc=alloc)
        self.room["plan"] = P
        return P

    def _settle_rates(self, cands: list, kappa: dict, iters: int, cap: float):
        """Plans from these rates, each time moving each team's rate (halfway on a log scale) to what would spend
        its money on its plan. Moves kappa in place. -> the last plan's (allocation, prices)."""
        alloc, price = {}, {}
        for _ in range(iters):
            alloc, price, gains = self._allocate(cands, kappa)
            for t in kappa:
                sp = self.spend(t, len(alloc[t]))
                new = sp / gains[t] if gains[t] > 1e-6 else kappa[t] * 2
                kappa[t] = min(cap, math.sqrt(max(1e-9, kappa[t]) * max(1e-9, new)))
        return alloc, price

    def _allocate(self, cands: list, kappa: dict):
        R, teams = self.R, self.teams()
        sim = {}
        for t in teams:
            b = self.room["books"][t]
            sim[t] = [self.side(t), b["purse"], b["count"], b["overseas"]]
        alloc, price, gains = {t: [] for t in teams}, {}, {t: 0.0 for t in teams}
        for pid, base in cands:
            f = self.f(pid)
            bids = []
            for t in teams:
                s, purse, n, os_ = sim[t]
                if n >= R["squad_max"] or (f[4] and os_ >= R["overseas_squad"]):
                    continue
                g = s.gain(f)
                if g <= 0:
                    continue
                v = min(kappa[t] * g, purse - R["floor"] * max(0, R["squad_min"] - n - 1))
                if v >= base:
                    bids.append((v, t, g))
            if not bids:
                continue
            bids.sort(key=lambda x: (-x[0], x[1]))
            v, t, g = bids[0]
            pi = min(v, max(base, bids[1][0])) if len(bids) > 1 else base
            s, purse, n, os_ = sim[t]
            sim[t] = [s.plus(pid, f), purse - pi, n + 1, os_ + f[4]]
            alloc[t].append(pid)
            price[pid] = pi
            gains[t] += g
        return alloc, price, gains

    # what a team will pay
    def _draw(self, *key) -> random.Random:
        return random.Random("|".join(str(k) for k in (self.w.seed, "auction", self.room["id"]) + key))

    def limit(self, tid: str, pid: str, base: float) -> float | None:
        """Most this team pays for him (None: it cannot take him at the base)."""
        LMK, b = self.LMK, self.room["books"][tid]
        p = self.w.players[pid]
        if not LMK.can_take(self.w, self.lg, b, p, base):
            return None
        P = self.plan()
        k, s, f = P["kappa"].get(tid, P["base"]), self.side(tid), self.f(pid)
        if self.below(f):
            return 0.0
        g = s.gain(f)
        if f[4] and g < self.os_bar(tid, pid):
            return 0.0
        v = k * g
        if v > 0:
            sold = {x[0] for x in self.room["results"]}
            alts = [q for q in P["alloc"].get(tid, []) if q != pid and q not in sold][:4]
            best = None
            for q in alts:
                sq = k * s.gain(self.f(q)) - P["price"].get(q, 0.0)
                if sq > 0 and (best is None or sq > best[1]):
                    best = (q, sq)
            if best:
                q, sq = best
                fq = self.f(q)
                fits = (self.R["squad_max"] - b["count"] >= 2
                        and b["overseas"] + f[4] + fq[4] <= self.R["overseas_squad"])
                both = g + s.plus(pid, f).gain(fq) if fits else 0.0     # an overseas place can go only once
                v = max(v, k * both - P["price"].get(q, 0.0)) - sq
        v *= max(0.5, self._draw("scout", tid, pid).gauss(1.0, self.C["scout_sd"]))
        h = 0.5 * self.C["max_share"] * self.LMK.purse(self.w, self.lg, self.room["season"])
        if v > h:                                         # toward the ceiling ever more slowly
            v = h + h * math.tanh((v - h) / h)
        return max(0.0, min(v, LMK.max_bid(self.w, self.lg, b)))

    def os_bar(self, tid: str, pid: str) -> float:
        """The least gain worth one of the team's last k overseas places: slot_bar x the k-th best gain among the
        overseas players still to come (the best os_look of them by standing; p himself left out)."""
        b = self.room["books"][tid]
        k = self.R["overseas_squad"] - b["overseas"]
        if k <= 0:
            return math.inf
        key = (tid, tuple(b["ids"]), id(self.ghosts))
        if key not in self._bars:
            come = sorted((q for q, _ in self.to_come() if self.f(q)[4] and not self.below(self.f(q))),
                          key=lambda q: (-quality(self.f(q)), q))
            s = self.side(tid)
            self._bars[key] = sorted(((s.gain(self.f(q)), q) for q in come[:self.C["os_look"]]), reverse=True)
        if self._come is None or self._come[0] != self.room["i"]:
            self._come = (self.room["i"], {q for q, _ in self.to_come()})
        rest = [g for g, q in self._bars[key] if q != pid and q in self._come[1]]
        return self.C["slot_bar"] * rest[k - 1] if len(rest) >= k else 0.0

    def estimate(self, who: str, of: str, pid: str, lim: float) -> float:
        """What team `who` reckons team `of` would pay (its true limit lim, seen through est_sd)."""
        return lim * max(0.3, self._draw("est", who, of, pid).gauss(1.0, self.C["est_sd"]))

    # the bidding
    def lot_limits(self, pid: str, base: float) -> dict:
        """{team: limit} for every team in the room (the manager's: what his scouts would pay, for the AI's estimates)."""
        return {t: v for t in self.teams() if (v := self.limit(t, pid, base)) is not None}

    def abstains(self, pid: str, lims: dict) -> str | None:
        """The former team that sits out to match at the end (mega auctions)."""
        r = self.room
        h = r.get("released_by", {}).get(pid) if r.get("mega") else None
        if h is None or h == r.get("team") or h not in lims or r["books"].get(h, {}).get("rtm", 0) <= 0:
            return None
        guess = self.plan()["price"].get(pid, lims[h])
        return h if lims[h] >= guess and self.card_ok(h, pid, guess, lims[h]) else None

    def tape(self, cur: dict, lims: dict, me: str | None) -> list[list]:
        """The bids from here as the AI teams (and the manager's auto-bid, if he set one) would make them:
        [[team, price, kind], ...] with kind bid / push / auto."""
        LMK, C, lg = self.LMK, self.C, self.lg
        pid, base = cur["player"], cur["base"]
        p = self.w.players[pid]
        price, leader = cur["price"], cur["leader"]
        prev = cur["bids"][-2][0] if len(cur["bids"]) > 1 else None
        rng = self._draw("tape", self.room["i"], len(cur["bids"]))
        sit = self.abstains(pid, lims)
        ai = [t for t in sorted(lims) if t != me and t != sit]
        spend = {t: self.spend(t) for t in self.teams()}
        books = self.room["books"]
        # a team pushes in this lot with push_chance against a rival with more to spend, half that otherwise
        draw = {t: self._draw("push", self.room["i"], t).random() for t in ai}
        pushes: dict = {}
        out = []

        def push_cap(t):
            if leader not in pushes.setdefault(t, {}):
                chance = C["push_chance"] * (1.0 if spend.get(leader, 0) > spend[t] else 0.5)
                other = lims.get(leader, 0.0)
                pushes[t][leader] = (min(C["push_margin"] * self.estimate(t, leader, pid, other), lims[t] * (1 + C["push_tol"]),
                                         LMK.max_bid(self.w, lg, books[t])) if draw[t] < chance else 0.0)
            return pushes[t][leader]

        def cap_for(t, nxt):
            lim = lims[t]
            if not LMK.can_take(self.w, lg, books[t], p, nxt):
                return -1.0
            if leader is None or leader == t or lim <= 0:
                return lim
            return max(lim, push_cap(t))

        auto = cur.get("auto")
        for _ in range(400):
            nxt = base if leader is None else LMK.bid_after(self.w, lg, price)
            if me and auto is not None and leader != me and nxt <= auto + 1e-6 and LMK.can_take(self.w, lg, books[me], p, nxt):
                who, kind = me, "auto"
            else:
                cands = [(t, c) for t in ai if t != leader and (c := cap_for(t, nxt)) >= nxt - 1e-6]
                if not cands:
                    break
                if prev in [t for t, _ in cands] and prev != me and rng.random() < C["duel"]:
                    who = prev
                else:
                    wts = [math.sqrt(max(0.0, c - nxt) + 0.05 * nxt + 1e-9) for _, c in cands]
                    x, acc = rng.random() * sum(wts), 0.0
                    who = cands[-1][0]
                    for (t, _), wt in zip(cands, wts):
                        acc += wt
                        if x <= acc:
                            who = t
                            break
                kind = "bid" if nxt <= lims[who] + 1e-6 else "push"
            out.append([who, nxt, kind])
            prev, leader, price = leader, who, nxt
        return out

    # right to match
    def card_ok(self, h: str, pid: str, price: float, lim: float) -> bool:
        if lim < price:
            return False
        r, P = self.room, self.plan()
        cards = r["books"][h].get("rtm", 0)
        if cards <= 0:
            return False
        k, s = P["kappa"].get(h, P["base"]), self.side(h)
        rb = r.get("released_by", {})
        others = sorted((k * s.gain(self.f(q)) - P["price"].get(q, 0.0) for q, _ in self.to_come()
                         if q != pid and rb.get(q) == h), reverse=True)
        others = [x for x in others if x > 0]
        if len(others) < cards:
            return True
        return lim - price >= self.C["card_keep"] * others[cards - 1]

    def final_raise(self, w: str, h: str, pid: str, price: float, lim_w: float, lim_h: float) -> float:
        """The winner's one raise against a right-to-match card."""
        LMK, lg = self.LMK, self.lg
        first = LMK.bid_after(self.w, lg, price)
        if first > lim_w + 1e-6:
            return price
        est = self.estimate(w, h, pid, lim_h)
        target = LMK.bid_after(self.w, lg, LMK.snap_bid(self.w, lg, est, price)) if est < lim_w else lim_w
        return LMK.snap_bid(self.w, lg, min(max(target, first), lim_w), first)

    def nominations(self, tid: str, unsold: list[list]) -> list[str]:
        """The unsold players this team would still buy at their base (best surplus first, up to its open places)."""
        b = self.room["books"][tid]
        room = max(0, self.R["squad_max"] - b["count"])
        out = []
        for pid, base in unsold:
            lim = self.limit(tid, pid, base)
            if lim is not None and lim >= base:
                out.append((lim - base, pid))
        out.sort(key=lambda x: (-x[0], x[1]))
        return [pid for _, pid in out[:room]]

    # what the screens show
    def summary(self, tid: str) -> dict:
        """The squad's best XI in points (its gaps filled at replacement level, so sides compare), the XI with None
        for each gap, and what the gaps are."""
        s = self.side(tid)
        need = {"bat": "batter", "keeper": "keeper", "pace": "quick", "spin": "spinner"}
        kinds = gap_kinds(s)
        gaps = [need[kinds[x]] for x in s.xi if x in kinds]
        lacks = [f"{gaps.count(g)} {g}{'s' if gaps.count(g) > 1 else ''}" if gaps.count(g) > 1 else g
                 for g in dict.fromkeys(gaps)]
        return dict(score=round(s._score, 2), worth=round(s.total, 2), lacks=lacks,
                    xi=[None if x.startswith("~") else x for x in s.xi])
