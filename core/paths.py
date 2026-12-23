"""Where the University keeps its files. GFU_HOME moves everything it writes (database, logs, caches, exports) to another
folder: a render on another computer, a check in a copy, or a second student each have their own."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOME = Path(os.environ["GFU_HOME"]).resolve() if os.environ.get("GFU_HOME") else ROOT
HOME.mkdir(parents=True, exist_ok=True)
DB_PATH = HOME / "university.db"
DATA = HOME / "data"
LOGS = HOME / "logs"
EXPORTS = HOME / "exports"
# kept voices, pictures and scenes, and downloaded voice models: several homes on one computer can share them
CACHE = Path(os.environ.get("GFU_CACHE") or EXPORTS / "_video_cache")
MODELS = Path(os.environ.get("GFU_MODELS") or DATA / "models")
