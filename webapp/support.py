"""
Support for the released game: its log file, bug reports, the update notice and the app's settings
(data/app/app.json: where reports go, the update feed, credits).

The log: everything the server prints (and every error behind a failed request) also goes to saves/logs/game.log,
started afresh each run once it passes LOG_MAX (the last run's is kept as game.1.log). Request lines are left out.

A bug report is a zip in saves/bug_reports/: report.json (what the player wrote, the game's version and system,
the screen he was on, the page's recent errors, the save's team and date), the log's tail, the captain's match or
challenge he was in (its seed and every call he made: enough to play it again ball for ball), his challenge history
and, if he chose, his save. Nothing leaves the computer: he sends the file himself (the settings' email address or
issues page). The home folder in paths is written as ~.

The update notice: app.json `updates.url` names a small JSON file ({"version", "url", "notes"}); when its version
differs from the game's the launcher says so. With no url the game never goes online.
"""
from __future__ import annotations

import json
import logging
import os
import platform
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

from engine.paths import DATA, FROZEN

import saves as SAVES

LOG_DIR = SAVES.SAVES / "logs"
LOG = LOG_DIR / "game.log"
LOG_MAX = 2_000_000
REPORTS = SAVES.SAVES / "bug_reports"
CONFIG = DATA / "app" / "app.json"
HOME = str(Path.home())
_UPDATE: dict = {"at": 0.0, "info": None}


def config() -> dict:
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def scrub(text: str) -> str:
    """Paths with the user's home folder, written as ~."""
    return text.replace(HOME, "~").replace(HOME.replace("\\", "/"), "~").replace(HOME.replace("\\", "\\\\"), "~")


class _Tee:
    """A stream that also writes to the log file."""

    def __init__(self, stream, fh, lock):
        self.stream, self.fh, self.lock = stream, fh, lock

    def write(self, s):
        if self.stream is not None:
            try:
                self.stream.write(s)
            except (OSError, ValueError):
                pass
        with self.lock:
            try:
                self.fh.write(s)
                self.fh.flush()
            except (OSError, ValueError):
                pass
        return len(s)

    def flush(self):
        if self.stream is not None:
            try:
                self.stream.flush()
            except (OSError, ValueError):
                pass

    def isatty(self):
        return False

    def __getattr__(self, k):
        return getattr(self.stream, k)


def start_log(version: str) -> None:
    """Sends what the server prints to the log file as well, and quietens the per-request lines."""
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        if LOG.exists() and LOG.stat().st_size > LOG_MAX:
            LOG.replace(LOG_DIR / "game.1.log")
        fh = open(LOG, "a", encoding="utf-8")
    except OSError:
        return
    lock = threading.Lock()
    sys.stdout = _Tee(sys.stdout, fh, lock)
    sys.stderr = _Tee(sys.stderr, fh, lock)
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    print(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} · {version} · {platform.platform()} · Python {platform.python_version()}"
          f"{' · packaged' if FROZEN else ''}", flush=True)


def log_tail(lines: int = 3000) -> str:
    out = ""
    for f in (LOG_DIR / "game.1.log", LOG):
        try:
            out += f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
    return scrub("\n".join(out.splitlines()[-lines:]))


def system() -> dict:
    return dict(platform=platform.platform(), python=platform.python_version(), packaged=FROZEN)


def make_report(report: dict, live: dict | None, save_files: list[Path], history: list | None) -> Path:
    """Writes the bug report zip. -> its path."""
    REPORTS.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = REPORTS / f"report-{stamp}.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("report.json", scrub(json.dumps(report, indent=1, ensure_ascii=False, default=str)))
        z.writestr("game.log", log_tail())
        if live:
            z.writestr("match.json", json.dumps(live, ensure_ascii=False, default=str))
        if history:
            z.writestr("challenge_history.json", json.dumps(history[-20:], ensure_ascii=False, default=str))
        for f in save_files:
            if f.exists():
                z.write(f, f"save/{f.name}")
    return path


def open_folder(path: Path) -> None:
    """Shows the reports folder (the file selected where the system can) in the system's file browser."""
    if sys.platform.startswith("win"):
        subprocess.Popen(["explorer", "/select,", str(path)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path.parent)])


def update(version: str) -> dict | None:
    """The newer release, if app.json names an update feed and its version is not this one (checked at most hourly).
    -> {version, url, notes} or None."""
    url = (config().get("updates") or {}).get("url")
    if not url:
        return None
    if time.time() - _UPDATE["at"] < 3600:
        return _UPDATE["info"]
    info = None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "WorldOfCricket-update-check"})
        with urllib.request.urlopen(req, timeout=4) as r:
            d = json.loads(r.read().decode("utf-8"))
        if d.get("version") and d["version"] != version:
            info = dict(version=d["version"], url=d.get("url"), notes=d.get("notes"))
    except (OSError, ValueError):
        info = None
    _UPDATE.update(at=time.time(), info=info)
    return info
