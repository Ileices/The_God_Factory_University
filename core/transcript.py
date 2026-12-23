"""The student's record as one thing: what the page Grades shows, what is printed, and what Seed is told."""
from __future__ import annotations

import csv
import io
import time
from typing import Any

from core import database as db
from core.db_grades import DEGREE_TRACKS, score_to_grade


def record() -> dict[str, Any]:
    """{student, date, average (None without grades), credits, hours, courses: [...], degrees: [...]}. Courses nobody has begun are left out."""
    average, graded = db.compute_gpa()
    s = db.get_academic_progress_summary()
    level = {c["id"]: c["difficulty_level"] if "difficulty_level" in c.keys() else "" for c in map(dict, db.get_all_courses())}
    courses = []
    for a in s["course_audits"]:
        if not (a["completed_lectures"] or a["submitted_assignments"]):
            continue
        marked = a["weighted_pct"] > 0 or a["passed_assignments"] > 0 or a["failed_exams"] > 0
        missing = []
        if a["completed_lectures"] < a["total_lectures"]:
            missing.append(f"{a['total_lectures'] - a['completed_lectures']} lectures")
        if a["submitted_assignments"] < a["total_assignments"]:
            missing.append(f"{a['total_assignments'] - a['submitted_assignments']} pieces of work")
        if a["failed_exams"]:
            missing.append(f"{a['failed_exams']} failed exam" + ("s" if a["failed_exams"] > 1 else ""))
        if not missing and not a["verified_complete"]:
            missing.append("an average of 70%")
        courses.append({"course_id": a["course_id"], "title": a["title"], "level": level.get(a["course_id"]) or "", "worth": a["credits"], "earned": a["official_credits"], "complete": a["verified_complete"],
                        "percent": a["weighted_pct"] if marked else None, "grade": score_to_grade(a["weighted_pct"])[0] if marked else "", "missing": missing})
    return {"student": db.get_setting("student_name", "") or "Student", "date": time.strftime("%d %B %Y"), "since": db.get_enrollment_date(), "average": average if graded else None, "graded": graded,
            "credits": s["official_credits"], "hours": s["hours_logged"], "complete": s["completed_courses"], "tests": s["verified_assessments"], "courses": courses,
            "degrees": [_degree(name, track, s, average if graded else 0.0) for name, track in DEGREE_TRACKS.items()]}


def _degree(name: str, t: dict, s: dict, average: float) -> dict[str, Any]:
    """How far a degree is: the part of it that lags most behind sets the number."""
    need = [("credits", s["official_credits"], t["min_credits"]), ("hours of study", s["hours_logged"], t["min_hours"]), ("finished courses", s["completed_courses"], t["min_courses"]),
            ("passed pieces of work", s["passed_assignments"], t["min_passed_assignments"]), ("passed tests", s["verified_assessments"], t["min_verified_assessments"])]
    if t["requires_capstone"]:
        need.append(("final project", s["capstones"], 1))
    if t["requires_research"]:
        need.append(("research work", s["research_artifacts"], 1))
    open_ = [f"{what}: {have:g} of {of}" for what, have, of in need if have < of]
    if average < t["min_gpa"]:
        open_.append(f"grade average {t['min_gpa']}")
    return {"name": name, "reached": not open_, "share": min([1.0, *(have / of for _, have, of in need)]), "open": open_}


def as_csv(r: dict[str, Any]) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerows([["Student", r["student"]], ["Date", r["date"]], ["Grade average", "" if r["average"] is None else f"{r['average']:.2f}"], ["Credits", f"{r['credits']:g}"], [],
                 ["Course", "Level", "Credits", "Earned", "Percent", "Grade", "Finished"]])
    w.writerows([c["title"], c["level"], f"{c['worth']:g}", f"{c['earned']:g}", "" if c["percent"] is None else f"{c['percent']:g}", c["grade"], "yes" if c["complete"] else "no"] for c in r["courses"])
    return out.getvalue()


def as_html(r: dict[str, Any]) -> str:
    """One page to print."""
    from academics.reader import shell, table
    rows = [[c["title"], c["level"], f"{c['earned']:g} of {c['worth']:g}", c["grade"] or "", "finished" if c["complete"] else "open: " + ", ".join(c["missing"])] for c in r["courses"]]
    body = (f"<h1>Transcript</h1><p>{_e(r['student'])}<br>{_e(r['date'])}</p><p><strong>Grade average:</strong> {'none yet' if r['average'] is None else format(r['average'], '.2f') + ' of 4.0'}<br>"
            f"<strong>Credits:</strong> {r['credits']:g}<br><strong>Hours of study recorded:</strong> {r['hours']:g}</p>" + table(["Course", "Level", "Credits", "Grade", "State"], rows)
            + "<p>One credit stands for 45 hours of study. This is a personal record of learning, not a document of an accredited school.</p>")
    return shell(f"Transcript of {r['student']}", body)


def _e(text: Any) -> str:
    from html import escape
    return escape(str(text))
