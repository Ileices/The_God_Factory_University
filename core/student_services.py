"""What a student needs beyond lectures and grades, each as one call that uses the University's own records.

The University had the parts (flashcards, calendar, certificates, skill scores, placement) but nothing joined them, so
no page and no assistant could use them. The pages and AIOS IO Seed's Professor both call these:

    degree_progress()                      what every degree still needs, and what earns credits now
    study_plan(course, hours_per_week)     dated steps through a course, written to the academic calendar
    finish_course(course)                  certificate when the course is really complete, or exactly what is missing
    record_skills(course, test, {skill: %})   how well each kind of thinking was shown; the latest attempt counts
    cards_from_mistakes(course, [...])     missed test questions become flashcards with their real answer
    due_cards / review_card                spaced repetition, a few cards at a time
    placement_start / placement_finish     a short test that says where to start
    record_study(lecture, minutes)         real study time, which degrees require
"""
from __future__ import annotations

import json
import time
from datetime import date, timedelta

# what a question asks for -> the University's name for that level (an unknown name is silently not recorded by it)
SKILLS = {"remember": "recall", "understand": "understanding", "apply": "application", "analyze": "analysis", "create": "synthesis",
          "evaluate": "evaluation"}
SKILLS.update({v: v for v in list(SKILLS.values())})
NEEDS = {"min_credits": "credits", "min_gpa": "GPA", "min_hours": "study hours", "min_courses": "completed courses",
         "min_passed_assignments": "passed assignments", "min_verified_assessments": "passed tests, exams or projects"}


def _db():
    import core.database as db
    return db


def _data(row: dict) -> dict:
    d = row.get("data")
    if isinstance(d, dict):
        return d
    try:
        return json.loads(d or "{}") or {}
    except (TypeError, ValueError):
        return {}


# ─── Credits and degrees ──────────────────────────────────────────────────────

def degree_progress() -> dict:
    """Credits, GPA and hours, what every degree still needs, and the courses closest to earning credit."""
    db = _db()
    s = db.get_academic_progress_summary()
    gpa, graded = db.compute_gpa()
    have = {"min_credits": s["official_credits"], "min_gpa": gpa, "min_hours": s["hours_logged"], "min_courses": s["completed_courses"],
            "min_passed_assignments": s["passed_assignments"], "min_verified_assessments": s["verified_assessments"]}
    degrees = []
    for name, req in db.DEGREE_TRACKS.items():
        missing = [{"what": NEEDS[k], "have": round(have[k], 2), "need": v} for k, v in req.items() if k in NEEDS and have[k] < v]
        if req.get("requires_capstone") and not s["capstones"]:
            missing.append({"what": "a passed project or final (capstone)", "have": 0, "need": 1})
        if req.get("requires_research") and not s["research_artifacts"]:
            missing.append({"what": "a research piece", "have": 0, "need": 1})
        degrees.append({"degree": name, "earned": not missing, "missing": missing})
    open_courses = []
    for a in s["course_audits"]:
        if a.get("verified_complete") or not a.get("total_lectures"):
            continue
        open_courses.append({"course_id": a["course_id"], "title": a["title"], "credits": a["credits"], "missing": course_missing(a)})
    open_courses.sort(key=lambda c: len(c["missing"]))
    return {"credits": s["official_credits"], "gpa": gpa if graded else None, "study_hours": s["hours_logged"],
            "completed_courses": s["completed_courses"], "degrees": degrees, "courses_in_progress": open_courses[:10]}


def course_missing(audit: dict) -> list[str]:
    """In plain words, why a course does not count yet."""
    out = []
    left = audit["total_lectures"] - audit["completed_lectures"]
    if left:
        out.append(f"{left} lecture{'s' if left > 1 else ''} to finish")
    if not audit["total_assignments"]:
        out.append("it has no assignments or tests, and only graded work earns credits")
    elif audit["submitted_assignments"] < audit["total_assignments"]:
        out.append(f"{audit['total_assignments'] - audit['submitted_assignments']} assignments or tests to hand in")
    elif audit.get("failed_exams"):
        out.append("an exam or final below 70%: take it again")
    elif not audit.get("assessments_complete"):
        out.append(f"the average is {audit['weighted_pct']:.0f}% and 70% is needed: redo the weakest piece")
    elif not audit.get("verified_complete") and not left:
        out.append("one kind of skill is below 70% in the tests: practise it and take that test again")
    return out


def finish_course(course_id: str) -> dict:
    """The certificate of a completed course (made once), or what is still missing."""
    db = _db()
    from core.university import generate_certificate, get_certificates
    a = db.get_course_completion_audit(course_id)
    if not a.get("verified_complete"):
        return {"complete": False, "missing": course_missing(a) if a.get("total_lectures") else ["the course was not found, or has no lectures"]}
    old = next((c for c in get_certificates() if c["course_id"] == course_id), None)
    if old:
        return {"complete": True, "new": False, "credits": a["official_credits"], "certificate": _data(old)}
    letter, _ = db.score_to_grade(a["weighted_pct"])
    cert = generate_certificate(course_id, letter, db.compute_gpa()[0])
    return {"complete": True, "new": True, "credits": a["official_credits"], "certificate": cert}


# ─── Studying ─────────────────────────────────────────────────────────────────

def record_study(lecture_id: str, minutes: float) -> dict:
    """Add real study time to a lecture (a session left open counts for 90 minutes at most)."""
    db = _db()
    if not db.get_lecture(lecture_id):
        return {"ok": False, "error": f"no lecture {lecture_id}"}
    db.set_progress(lecture_id, "in_progress", watch_time_s=max(0.0, min(float(minutes), 90.0)) * 60)
    return {"ok": True, "minutes": round(float(db.get_progress(lecture_id)["watch_time_s"]) / 60, 1)}


def study_plan(course_id: str, hours_per_week: float = 5.0, start: str = "") -> dict:
    """Dated steps through everything that is left of a course, saved in the academic calendar (an earlier plan of the
    same course is replaced). A lecture counts its length and half again for exercises, an assignment 90 minutes, a test 40."""
    db = _db()
    from core.university import add_calendar_event
    course = db.get_course(course_id)
    if not course:
        return {"ok": False, "error": f"no course {course_id}"}
    per_week = max(0.5, float(hours_per_week)) * 60
    by_lecture: dict = {}
    for a in db.get_assignments(course_id):
        by_lecture.setdefault(a.get("lecture_id"), []).append(a)
    steps, seen = [], set()

    def work(items: list) -> None:
        for a in items:
            seen.add(a["id"])
            if a.get("score") is None:
                steps.append((("Test: " if a["type"] in ("quiz", "exam", "midterm", "final") else "Assignment: ") + a["title"],
                              40 if a["type"] in ("quiz", "exam", "midterm") else 90, a["id"]))
    for m in db.get_modules(course_id):
        for lec in db.get_lectures(m["id"]):
            if db.get_progress(lec["id"]).get("status") != "completed":
                steps.append((lec["title"], max(20, int((lec.get("duration_min") or 30) * 1.5)), lec["id"]))
            work(by_lecture.get(lec["id"], []))
    work([a for items in by_lecture.values() for a in items if a["id"] not in seen])
    day0 = date.fromisoformat(start) if start else date.today()
    with db.tx() as con:
        con.execute("DELETE FROM academic_calendar WHERE course_id=? AND event_type='study_plan'", (course_id,))
    plan, used = [], 0.0
    for title, minutes, ref in steps:
        used += minutes
        due = (day0 + timedelta(days=max(0, int(used / per_week * 7 + 0.999) - 1))).isoformat()
        add_calendar_event("study_plan", title, due, "", course_id, {"minutes": minutes, "ref": ref})
        plan.append({"by": due, "do": title, "minutes": minutes, "ref": ref})
    return {"ok": True, "course": course["title"], "hours_per_week": per_week / 60, "steps": plan,
            "finish": plan[-1]["by"] if plan else None, "total_hours": round(used / 60, 1)}


def upcoming(days: int = 14) -> list[dict]:
    """Planned steps due in the next days, late ones first, without what is already done."""
    db = _db()
    from core.university import get_calendar_events
    until, out = (date.today() + timedelta(days=int(days))).isoformat(), []
    scored = {a["id"] for a in db.get_assignments(None) if a.get("score") is not None}
    for e in get_calendar_events():
        ref = _data(e).get("ref")
        if e["start_date"] > until or ref in scored or (ref and db.get_progress(ref).get("status") == "completed"):
            continue
        out.append({"by": e["start_date"], "do": e["title"], "course_id": e["course_id"], "late": e["start_date"] < date.today().isoformat(), "ref": ref})
    return out[:30]


# ─── Skills ───────────────────────────────────────────────────────────────────

def record_skills(course_id: str, assessment_id: str, percents: dict) -> dict:
    """How well each kind of thinking was shown in one test. A new attempt replaces the old one."""
    db = _db()
    n = 0
    for skill, pct in (percents or {}).items():
        if str(skill).lower() in SKILLS:
            db.record_competency_score(course_id, SKILLS[str(skill).lower()], max(0.0, min(100.0, float(pct))), 100, assessment_id)
            n += 1
    return {"ok": True, "recorded": n, "profile": {k: v["pct"] for k, v in db.get_competency_profile(course_id).items() if v["assessments"]}}


# ─── Flashcards ───────────────────────────────────────────────────────────────

def cards_from_mistakes(course_id: str, items: list, lecture_id: str = "") -> dict:
    """Missed questions become cards: [{"q": ..., "a": ..., "why": ...}]. A question already on a card is due again now."""
    db = _db()
    from core.university import create_flashcard
    made = again = 0
    for it in items or []:
        q, a = str(it.get("q") or "").strip(), str(it.get("a") or "").strip()
        if not q or not a:
            continue
        with db.tx() as con:
            row = con.execute("SELECT id FROM flashcards WHERE course_id=? AND front=?", (course_id, q)).fetchone()
            if row:
                con.execute("UPDATE flashcards SET next_review=?, repetitions=0 WHERE id=?", (time.time(), row["id"]))
        if row:
            again += 1
        else:
            create_flashcard(q, a + (f"\n\n{it['why']}" if it.get("why") else ""), lecture_id, course_id)
            made += 1
    return {"ok": True, "made": made, "due_again": again}


def due_cards(course_id: str = "", limit: int = 10) -> dict:
    from core.university import get_all_flashcards, get_due_flashcards
    due = get_due_flashcards(limit, course_id)
    return {"cards": [{"id": c["id"], "front": c["front"], "back": c["back"]} for c in due], "due": len(get_due_flashcards(100000, course_id)),
            "total": len(get_all_flashcards(course_id))}


def review_card(card_id: int, remembered: str) -> dict:
    """remembered: no | hard | good | easy."""
    from core.university import review_flashcard
    return review_flashcard(int(card_id), {"no": 1, "hard": 3, "good": 4, "easy": 5}.get(str(remembered).lower(), 4))


# ─── Placement ────────────────────────────────────────────────────────────────

def placement_start(subject: str, questions: list) -> dict:
    """Store a placement test: [{"q", "choices", "answer", "difficulty" 1-10}]; returns it without the answers."""
    from core import placement
    db = _db()
    test = placement.start_test(subject, db.tx)
    out = []
    for i, q in enumerate(questions or []):
        qid = placement.add_question(test, str(q["q"]), list(q.get("choices") or []), str(q.get("answer") or ""), int(q.get("difficulty") or 5), i, db.tx)
        out.append({"id": qid, "q": q["q"], "choices": list(q.get("choices") or [])})
    return {"test_id": test, "questions": out}


def placement_finish(test_id: str, answers: dict) -> dict:
    """Grade the answers ({question id or number: answer}) and say where to start."""
    from core import placement
    from academics.marking import same_answer
    db = _db()
    qs = placement.get_test_questions(test_id, db.tx)
    if not qs:
        return {"error": f"no placement test {test_id}"}
    done = {r["question_id"] for r in placement.get_test_results(test_id, db.tx)}
    for i, q in enumerate(qs, 1):
        given = str(answers.get(q["id"], answers.get(str(i), answers.get(i, ""))) or "")
        if q["id"] not in done:
            placement.record_answer(test_id, q["id"], given, same_answer(given, q["correct_answer"], json.loads(q["choices_json"] or "[]")), 0, db.tx)
    return placement.finish_test(test_id, db.tx)
