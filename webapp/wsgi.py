"""
The hosted web version's entry point (Render: gunicorn, one process, many threads, see render.yaml): daily
challenges only (webapp/app.py WEB). Every match lives in this process's memory, so it must run as a single worker.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("CRICKET_WEB", "1")
os.environ.setdefault("CRICKET_SAVES", str(Path(os.environ.get("TMPDIR", "/tmp")) / "cricket_web"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import app as _app  # noqa: E402

app = _app.app
_app.CHL.catalog()                       # the challenges, read once before the first player arrives
print(f"The World of Cricket {_app.VERSION}: web challenges, {len(_app.CHL.catalog())} challenges", flush=True)
