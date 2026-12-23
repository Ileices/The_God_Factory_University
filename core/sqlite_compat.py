"""SQLite compatibility helpers for THE GOD FACTORY UNIVERSITY."""
from __future__ import annotations

import os
import sqlite3
import time
from pathlib import Path


def connect_database(path: str | Path, **kwargs) -> sqlite3.Connection:
    connection = sqlite3.connect(str(path), **kwargs)
    connection.create_function("unixepoch", 0, lambda: int(time.time()))
    if os.environ.get("GFU_THROWAWAY"):  # tests, checks and renders in copies: nothing to lose when the power fails
        connection.execute("PRAGMA synchronous=OFF")
    else:  # with a write-ahead log this cannot damage the file, and closing the last connection brings everything to the disk
        connection.execute("PRAGMA synchronous=NORMAL")
    return connection
