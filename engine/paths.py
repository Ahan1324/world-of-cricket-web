"""Where the game's files are: the source tree, or the unpacked bundle when it runs as a packaged app (PyInstaller)."""
from __future__ import annotations

import sys
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))
GAME = Path(sys._MEIPASS) if FROZEN else Path(__file__).resolve().parents[1]     # noqa: SLF001
DATA = GAME / "data"
