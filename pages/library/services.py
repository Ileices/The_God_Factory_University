"""Data helpers of the All courses page."""
from __future__ import annotations

from typing import Any

from core.database import tx


def split_root_courses(courses: list[dict]) -> tuple[list[dict], dict[str, list[dict]]]:
    """Courses that stand alone, and the courses that belong to another one. A child whose parent is gone stands alone."""
    ids = {c["id"] for c in courses}
    roots, sub = [], {}
    for c in courses:
        parent = c.get("parent_course_id")
        if parent in ids and parent != c["id"]:
            sub.setdefault(parent, []).append(c)
        else:
            roots.append(c)
    return roots, sub


def progress_of_all() -> dict[str, dict[str, int]]:
    """How many lectures every course has and how many are finished, in one query."""
    with tx() as con:
        rows = con.execute("SELECT l.course_id AS c, COUNT(*) AS n, SUM(CASE WHEN p.status='completed' THEN 1 ELSE 0 END) AS done "
                           "FROM lectures l LEFT JOIN progress p ON p.lecture_id=l.id GROUP BY l.course_id").fetchall()
    return {r["c"]: {"lectures": r["n"], "done": r["done"] or 0} for r in rows}


def course_index(roots: list[dict], sub: dict[str, list[dict]]) -> list[dict[str, Any]]:
    """Every course with its level in the family, parents before children."""
    out: list[dict[str, Any]] = []

    def walk(c: dict, depth: int) -> None:
        out.append({"course": c, "depth": depth, "children": sub.get(c["id"], [])})
        for k in sub.get(c["id"], []):
            walk(k, depth + 1)
    for c in roots:
        walk(c, 0)
    return out


def matches_query(course: dict, query: str) -> bool:
    q = query.strip().lower()
    return not q or q in f"{course['title']} {course['id']} {course.get('description') or ''}".lower()
