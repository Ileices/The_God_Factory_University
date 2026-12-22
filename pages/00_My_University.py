"""
My University: everything a student looks for, in one place.

Your courses (with progress), every assignment and test (open, waiting for grading, graded) and where to take it,
your credits and what each degree still needs, your textbooks, which model the Professor uses, and the built-in
course library (82 ready-made courses that were never offered in the app).
"""

import json
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.database import (  # noqa: E402
    DEGREE_TRACKS, bulk_import_json, compute_gpa, get_academic_progress_summary, get_all_courses, get_assignments,
    get_course_completion_audit, get_lectures, get_modules, get_progress, get_setting,
)
from ui.theme import gf_header, inject_theme, section_divider, stat_card  # noqa: E402

inject_theme()
gf_header("My University", "Your courses, work, credits and textbooks, all in one place.")

courses = get_all_courses()

# ─── Where things are ─────────────────────────────────────────────────────────
st.markdown(
    "**Where to go:** study a lecture and hand in work in **Lecture Studio** · ask questions in **Professor AI** · "
    "your transcript in **Grades** · pick the AI model in **LLM Setup** · make new courses in **Library** "
    "(or ask Seed's Professor AI in the Seed chat)."
)

# ─── Numbers that matter ──────────────────────────────────────────────────────
summary = get_academic_progress_summary()
gpa, graded = compute_gpa()
c1, c2, c3, c4 = st.columns(4)
with c1:
    stat_card("Courses", str(len(courses)), colour="#00d4ff")
with c2:
    stat_card("Official credits", f"{summary.get('official_credits', 0):g}", colour="#40dc80")
with c3:
    stat_card("GPA", f"{gpa:.2f}" if graded else "-", colour="#ffd700")
with c4:
    stat_card("Study hours", f"{summary.get('hours_logged', 0):g}", colour="#c080ff")

# ─── My courses ───────────────────────────────────────────────────────────────
section_divider("My Courses")
if not courses:
    st.info("No courses yet. Import the built-in library below, or ask the Professor (Seed chat or Professor AI) to "
            "write one for you.")
for c in courses:
    audit = get_course_completion_audit(c["id"])
    label = (f"{c['title']}  ·  {audit.get('completed_lectures', 0)}/{audit.get('total_lectures', 0)} lectures  ·  "
             f"{audit.get('submitted_assignments', 0)}/{audit.get('total_assignments', 0)} assignments  ·  "
             f"{'COMPLETE: ' + str(audit.get('official_credits', 0)) + ' credits' if audit.get('verified_complete') else str(c.get('credits') or 0) + ' credits when complete'}")
    with st.expander(label):
        for m in get_modules(c["id"]):
            st.markdown(f"**{m['title']}**")
            for lec in get_lectures(m["id"]):
                status = (get_progress(lec["id"]) or {}).get("status", "not_started")
                mark = {"completed": "✅", "in_progress": "▶️"}.get(status, "⬜")
                st.markdown(f"{mark} {lec['title']}")
        missing = []
        if audit.get("total_assignments", 0) == 0:
            missing.append("this course has no assignments or tests yet, so it cannot earn credit: ask the Professor to make them")
        if audit.get("failed_exams"):
            missing.append("an exam or final is below 70%: retake it to earn the credits")
        if audit.get("total_lectures") and audit.get("completed_lectures", 0) < audit.get("total_lectures", 0):
            missing.append("finish every lecture (Lecture Studio > Mark as Completed)")
        if missing:
            st.caption("To earn this course's credits: " + "; ".join(missing))
        tb = None
        try:
            data = json.loads(c.get("data") or "{}")
            tb = data.get("textbook_file") or data.get("seed_textbook")
        except (TypeError, ValueError):
            pass
        if tb and Path(tb).is_file():
            st.download_button("Download the textbook", Path(tb).read_bytes(), file_name=Path(tb).name, key=f"tb_{c['id']}")

# ─── Assignments & tests ──────────────────────────────────────────────────────
section_divider("Assignments & Tests")
rows = get_assignments(None)
course_titles = {c["id"]: c["title"] for c in courses}


def _state(a: dict) -> str:
    data = a.get("data") or {}
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError:
            data = {}
    if a.get("score") is not None:
        pct = 100.0 * float(a["score"]) / float(a.get("max_score") or 100)
        return f"graded {pct:.0f}%"
    if a.get("submitted_at") or data.get("grading_status") == "pending_review":
        return "waiting for grading (Professor AI > Grade, or 'Grade all pending')"
    return "open"


if not rows:
    st.info("No assignments yet.")
else:
    tabs = st.tabs(["Open", "Waiting for grading", "Graded"])
    groups = {"Open": [], "Waiting for grading": [], "Graded": []}
    for a in rows:
        s = _state(a)
        key = "Graded" if s.startswith("graded") else "Open" if s == "open" else "Waiting for grading"
        groups[key].append((a, s))
    for tab, name in zip(tabs, groups):
        with tab:
            if not groups[name]:
                st.caption("Nothing here.")
            for a, s in groups[name]:
                st.markdown(f"**{a['title']}** ({a.get('type', 'assignment')}) · {course_titles.get(a.get('course_id'), a.get('course_id'))} · {s}")
            if name == "Open" and groups[name]:
                st.caption("Take them in Lecture Studio: choose the course and the lecture; course-level work (finals, "
                           "projects) shows under every lecture of that course.")

# ─── Degrees ──────────────────────────────────────────────────────────────────
section_divider("Progress toward a degree")
earned = {
    "min_credits": summary.get("official_credits", 0), "min_gpa": gpa, "min_hours": summary.get("hours_logged", 0),
    "min_courses": summary.get("completed_courses", 0), "min_passed_assignments": summary.get("passed_assignments", 0),
    "min_verified_assessments": summary.get("verified_assessments", 0),
}
names = {"min_credits": "credits", "min_gpa": "GPA", "min_hours": "study hours", "min_courses": "completed courses",
         "min_passed_assignments": "passed assignments", "min_verified_assessments": "verified exams/projects"}
for degree, req in DEGREE_TRACKS.items():
    need = [f"{names[k]} {earned[k]:g}/{v:g}" for k, v in req.items() if k in names and earned[k] < v]
    st.markdown(f"**{degree}**: " + ("✅ requirements met" if not need else "still needs " + ", ".join(need)))
st.caption("Study hours come from the time you spend on lectures (counted when you mark one completed).")

# ─── The Professor's model ────────────────────────────────────────────────────
section_divider("The Professor's AI model")
st.markdown(f"Provider **{get_setting('llm_provider', 'ollama')}**, model **{get_setting('llm_model', '?')}**, at "
            f"**{get_setting('llm_base_url', '') or 'this computer'}**. Change it in **LLM Setup** (a stronger "
            "computer of your network can serve it: enter its address there).")

# ─── Built-in course library ──────────────────────────────────────────────────
section_divider("Built-in course library")
lib = ROOT / "data" / "curriculum"
files = sorted(lib.glob("*/*.json")) if lib.is_dir() else []
have = {c["id"] for c in courses}
fresh = []
for f in files:
    try:
        cid = json.loads(f.read_text(encoding="utf-8")).get("course_id")
    except (OSError, ValueError):
        continue
    if cid and cid not in have:
        fresh.append(f)
st.markdown(f"{len(files)} ready-made courses ship with the University (levels 1-12); {len(fresh)} are not in your "
            "library yet.")
if fresh and st.button(f"Add the {len(fresh)} built-in courses to my library", use_container_width=True):
    added, errs = 0, []
    for f in fresh:
        n, e = bulk_import_json(f.read_text(encoding="utf-8"))
        added += n
        errs += e[:1]
    st.success(f"Added {added} courses." + (f" Problems: {errs[:3]}" if errs else ""))
