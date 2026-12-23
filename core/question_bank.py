"""Questions for placement tests and test practice: academics/bank.py with the University's own model, and their tables."""
from __future__ import annotations

from typing import Any

from academics import bank


def write(about: str, n: int, choices: int = 4, avoid: list[str] | None = None, model: Any = None) -> list[dict]:
    if model is None:
        from core.course_desk import Model
        model = Model()
    return bank.write(about, n, choices, avoid, model=model)


def add_columns(con: Any, table: str, *names: str) -> None:
    """Text columns that older databases do not have yet."""
    have = {r["name"] for r in con.execute(f"PRAGMA table_info({table})")}
    for name in names:
        if name not in have:
            con.execute(f"ALTER TABLE {table} ADD COLUMN {name} TEXT")
