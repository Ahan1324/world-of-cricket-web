"""
Save slots: one game per slot, saves/<slot>.json.gz, with side files <slot>.edits.json (the manager's edits since the
last full save), <slot>.live.json (a captain's match in progress) and <slot>.meta.json (team and date, for the list).
last.json names the slot played last.

The folder: CRICKET_SAVES, else the folder of CRICKET_SAVE (the old single-save override, which also fixes the
slot), else saves/ in the source tree, or the user's local app data when packaged.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from engine.paths import FROZEN, GAME


def _dir() -> Path:
    if os.environ.get("CRICKET_SAVES"):
        return Path(os.environ["CRICKET_SAVES"])
    if os.environ.get("CRICKET_SAVE"):
        return Path(os.environ["CRICKET_SAVE"]).parent
    if FROZEN:                                   # the bundle's own folder is not writable
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
        return Path(base) / "CricketManager" / "saves"
    return GAME / "saves"


SAVES = _dir()
SIDES = ("edits", "live", "meta")
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(10)), *(f"lpt{i}" for i in range(10))}


def env_slot() -> str | None:
    """The slot CRICKET_SAVE fixes, if set."""
    f = os.environ.get("CRICKET_SAVE")
    return Path(f).name.split(".")[0] if f else None


def save_file(slot: str) -> Path:
    return SAVES / f"{slot}.json.gz"


def side_file(slot: str, kind: str) -> Path:
    return SAVES / f"{slot}.{kind}.json"


def clean(name: str) -> str:
    """A slot name that is safe as a file name on every system."""
    s = re.sub(r"[^\w \-()&']+", "", name, flags=re.UNICODE).strip(" .")[:60] or "Game"
    return f"{s} game" if s.lower() in _RESERVED else s


def new_slot(name: str) -> str:
    """A free slot for this name ("India", "India (2)" ...)."""
    base = clean(name)
    slot, n = base, 1
    taken = {p.name.lower() for p in SAVES.glob("*")} if SAVES.exists() else set()
    while f"{slot}.json.gz".lower() in taken or any(f"{slot}.{k}.json".lower() in taken for k in SIDES):
        n += 1
        slot = f"{base} ({n})"
    return slot


def write_meta(slot: str, meta: dict) -> None:
    try:
        side_file(slot, "meta").write_text(json.dumps(dict(meta, saved=time.time())), encoding="utf-8")
    except OSError:
        pass


def listing() -> list[dict]:
    """Every slot, the latest saved first: its team and game date (from the meta file; older saves have none)."""
    out = []
    if not SAVES.exists():
        return out
    for f in SAVES.glob("*.json.gz"):
        slot = f.name[:-len(".json.gz")]
        try:
            st = f.stat()
            meta = json.loads(side_file(slot, "meta").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = {}
        out.append(dict(slot=slot, modified=st.st_mtime, size=st.st_size, team=meta.get("team"),
                        team_name=meta.get("team_name"), kind=meta.get("kind"), date=meta.get("date"),
                        live=side_file(slot, "live").exists()))
    return sorted(out, key=lambda r: -r["modified"])


def delete(slot: str) -> None:
    for f in [save_file(slot)] + [side_file(slot, k) for k in SIDES]:
        try:
            f.unlink()
        except OSError:
            pass


def remember(slot: str) -> None:
    try:
        SAVES.mkdir(parents=True, exist_ok=True)
        (SAVES / "last.json").write_text(json.dumps(dict(slot=slot)), encoding="utf-8")
    except OSError:
        pass


def last() -> str | None:
    """The slot played last, if it is still there (else the latest saved)."""
    try:
        s = json.loads((SAVES / "last.json").read_text(encoding="utf-8")).get("slot")
    except (OSError, ValueError):
        s = None
    if s and save_file(s).exists():
        return s
    rows = listing()
    return rows[0]["slot"] if rows else None
