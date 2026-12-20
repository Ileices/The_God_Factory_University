"""SQLite compatibility helpers for THE GOD FACTORY UNIVERSITY."""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path


def connect_database(path: str | Path, **kwargs) -> sqlite3.Connection:
    connection = sqlite3.connect(str(path), **kwargs)
    connection.create_function("unixepoch", 0, lambda: int(time.time()))
    return connection
