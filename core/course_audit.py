"""Is a course ready to be taught and to count? In short form, from the one audit the University has (academics/audit.py)."""
from __future__ import annotations


def get_course_readiness_audit(course_id: str) -> dict:
    from core import course_desk as desk
    try:
        doc, a = desk.get(course_id), desk.audit(course_id)
    except desk.DeskError:
        return {"course_id": course_id, "exists": False, "ai_ready": False, "required_missing": ["course_missing"]}
    must = [p for p in a["problems"] if p["severity"] in ("stop", "bad")]
    return {"course_id": course_id, "exists": True, "ai_ready": not must, "completeness_pct": float(a["score"]), "module_count": len(doc["modules"]), "lecture_count": sum(len(m["lectures"]) for m in doc["modules"]),
            "holds": a["in_words"], "required_missing": [f"{p['where']}: {p['what']}" for p in must][:60], "recommended_missing": [f"{p['where']}: {p['what']}" for p in a["problems"] if p not in must][:60]}
