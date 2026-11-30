"""
The prebuilt starting world, so a new game does not build one from the seed (minutes).

data/start/world_<seed>.json.gz is new_world_from_seed(seed) as a save; data/start/teams.json is the start screen's
team catalogue; data/start/stamp.json the data each was built from (sizes and times of the data folders,
starting_rosters/ and upcoming_games.json). After a data change it is rebuilt on first use (in the source tree; a
packaged app trusts its own). Engine changes do not count: the world loads through load_world's migrations like any
save, and a change to how worlds are set up needs `python tools/make_start_world.py --force` (tools/build_app.py
always rebuilds). The start screen warms one world in memory, so the pick only waits for the first week's setup.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from pathlib import Path

from engine.model import World
from engine.paths import DATA, FROZEN, GAME
from engine.store import encode_world, load_world, new_world_from_seed, write_save

SEED_FILE = DATA / "seed" / "world_seed.json.gz"
START = DATA / "start"
STAMP = START / "stamp.json"
CATALOG = START / "teams.json"
DEFAULT_SEED = 1


def world_file(seed: int) -> Path:
    return START / f"world_{seed}.json.gz"


DATA_DIRS = ("ftp", "lifecycle", "manual", "org", "rules", "seed", "venues")   # what a world is built from (not commentary)


def fingerprint() -> str:
    """The data a starting world is built from: the game's data folders, the rosters and the real calendar."""
    h = hashlib.sha256()
    roots = [(DATA / d, "*") for d in DATA_DIRS] + [(GAME / "starting_rosters", "*")]
    files = [GAME / "upcoming_games.json"]
    for root, pat in roots:
        files += [f for f in root.rglob(pat) if f.is_file() and f.suffix != ".log"]
    for f in sorted(files):
        try:
            st = f.stat()
        except OSError:
            continue
        h.update(f"{f.relative_to(GAME).as_posix()}|{st.st_size}|{st.st_mtime_ns}\n".encode())
    return h.hexdigest()[:20]


def _stamps() -> dict:
    try:
        return json.loads(STAMP.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def is_fresh(seed: int) -> bool:
    if not world_file(seed).exists():
        return False
    return FROZEN or _stamps().get(str(seed)) == fingerprint()


def team_catalog(w: World) -> list[dict]:
    """The start screen's teams: category (international / franchise / domestic), group within it, and the team."""
    boards = (w.ftp_config or {}).get("boards", {})
    dom = (w.lifecycle_config or {}).get("domestic", {})
    out = []
    for t in w.teams.values():
        if t.kind == "national":
            cat, grp = "international", "Associate nations" if boards.get(t.id, {}).get("associate") else "Full members"
        elif t.kind == "franchise":
            c = t.competitions[0]
            cat, grp = "franchise", w.competitions[c].name if c in w.competitions else c
        else:
            b = next((b for b in dom if t.id.startswith(f"dom-{b}-")), None)
            cat, grp = "domestic", w.teams[b].name if b in w.teams else "Other"
        out.append(dict(id=t.id, name=t.name, kind=t.kind, category=cat, group=grp))
    return sorted(out, key=lambda x: (x["category"], x["group"], x["name"]))


def build(seed: int) -> World:
    """A starting world from the seed, written to data/start for next time."""
    fp = fingerprint()
    w = new_world_from_seed(SEED_FILE, seed)
    write_save(encode_world(w), world_file(seed))
    START.mkdir(parents=True, exist_ok=True)
    CATALOG.write_text(json.dumps(team_catalog(w), separators=(",", ":")), encoding="utf-8")
    st = _stamps()
    st[str(seed)] = fp
    STAMP.write_text(json.dumps(st, indent=1), encoding="utf-8")
    return w


def load(seed: int) -> World:
    """The starting world for this seed: the prebuilt one when it is up to date, else built now (and kept)."""
    if is_fresh(seed):
        return load_world(world_file(seed))
    if FROZEN:                                   # a packaged app cannot write beside itself: build without keeping it
        return new_world_from_seed(SEED_FILE, seed)
    return build(seed)


def catalog() -> list[dict] | None:
    try:
        return json.loads(CATALOG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


_POOL: dict = {"seed": None, "world": None, "busy": None, "thread": None}
_LOCK = threading.Lock()


def status(seed: int = DEFAULT_SEED) -> str:
    """ready (in memory), loading, building (inputs changed since the last build), or idle."""
    if _POOL["busy"]:
        return _POOL["busy"]
    return "ready" if _POOL["seed"] == seed and _POOL["world"] is not None else "idle"


def warm(seed: int = DEFAULT_SEED) -> None:
    """Loads (or builds) the starting world in the background, for the start screen's pick."""
    with _LOCK:
        if (_POOL["thread"] and _POOL["thread"].is_alive()) or (_POOL["seed"] == seed and _POOL["world"] is not None):
            return
        _POOL.update(seed=seed, world=None, busy="loading" if FROZEN or is_fresh(seed) else "building")

        def run():
            try:
                w = load(seed)
                with _LOCK:
                    if _POOL["seed"] == seed:
                        _POOL["world"] = w
            finally:
                _POOL["busy"] = None
        _POOL["thread"] = threading.Thread(target=run, daemon=True)
        _POOL["thread"].start()


def take(seed: int = DEFAULT_SEED) -> World:
    """A starting world of its own for a new game (the warmed one if it is this seed's, waiting for it if it is
    still loading)."""
    t = _POOL["thread"]
    if t is not None and _POOL["seed"] == seed:
        t.join()
    with _LOCK:
        if _POOL["seed"] == seed and _POOL["world"] is not None:
            w = _POOL["world"]
            _POOL.update(seed=None, world=None)
            return w
    return load(seed)


def drop() -> None:
    """Frees the warmed world (a save was loaded instead)."""
    with _LOCK:
        _POOL.update(seed=None, world=None)


def _main():
    import argparse
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED)
    ap.add_argument("--force", action="store_true", help="rebuild even if up to date")
    a = ap.parse_args()
    if not a.force and is_fresh(a.seed):
        print(f"{world_file(a.seed)} is up to date.")
        return
    build(a.seed)
    print(f"wrote {world_file(a.seed)} ({os.path.getsize(world_file(a.seed)) / 1e6:.1f} MB) and {CATALOG}")


if __name__ == "__main__":
    _main()
