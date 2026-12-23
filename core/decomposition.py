"""
The pace of a course, inherited from its parent course. Deeper courses are planned and written by core/course_desk.py.
"""
from __future__ import annotations


# ─── Pacing Templates ─────────────────────────────────────────────────────────

PACING_TEMPLATES: dict[str, dict] = {
    "fast": {
        "concepts_per_lecture": 3,
        "lectures_per_module": 2,
        "instruction": (
            "Present 2-3 concepts per lecture. Move quickly. "
            "Assume prerequisite knowledge. Minimal repetition. "
            "Focus on core principles and skip introductory material."
        ),
    },
    "standard": {
        "concepts_per_lecture": 1,
        "lectures_per_module": 3,
        "instruction": (
            "Present 1 concept per lecture. Balanced mix of theory and practice. "
            "Include examples, brief review, and a practice problem."
        ),
    },
    "slow": {
        "concepts_per_lecture": 1,
        "lectures_per_module": 4,
        "instruction": (
            "Spread 1 concept across multiple lectures: introduction, "
            "detailed walkthrough, edge cases and common mistakes, "
            "then guided practice. Repeat key ideas. Build confidence."
        ),
    },
}


def get_pacing_for_course(course_id: str, tx_func) -> str:
    """Get effective pacing for a course, inheriting from parent if unset."""
    with tx_func() as con:
        row = con.execute(
            "SELECT pacing, parent_course_id FROM courses WHERE id = ?",
            (course_id,),
        ).fetchone()
    if not row:
        return "standard"
    pacing = row["pacing"]
    if pacing and pacing != "standard":
        return pacing
    if row["parent_course_id"]:
        return get_pacing_for_course(row["parent_course_id"], tx_func)
    return pacing or "standard"
