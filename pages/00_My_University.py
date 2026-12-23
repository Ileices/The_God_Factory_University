"""Home: go on studying, what is due, how far each course and degree is, flashcards."""

import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import course_desk as desk  # noqa: E402
from core.database import compute_gpa, get_academic_progress_summary, get_all_courses, get_assignments, get_course_completion_audit, get_lectures, get_modules, get_progress  # noqa: E402
from core.student_services import course_missing, degree_progress, due_cards, review_card, study_plan, upcoming  # noqa: E402
from core.university import generate_flashcards_from_lecture  # noqa: E402
from ui.course_views import builtin_library, course_names, following, go_study, next_lecture, work_state  # noqa: E402
from ui.theme import gf_header, help_button, inject_theme, stat_card  # noqa: E402

inject_theme()
gf_header("My University", "Go on where you stopped, and see what is left.")
help_button("my-university")
if st.session_state.get("home_said"):
    st.success(st.session_state.pop("home_said"))

courses = get_all_courses()
titles = course_names(courses)

if not courses:
    st.info("Nothing to study yet. Plan a course of your own, or take ready-made ones.")
    if st.button("Plan my first course", type="primary"):
        st.switch_page("pages/22_Course_Studio.py")
    builtin_library()
else:
    nxt = next_lecture(courses)
    if nxt:
        with st.container(border=True):
            a, b = st.columns([4, 1], vertical_alignment="center")
            a.markdown(f"**{nxt['title']}**  \n{titles[nxt['course_id']]}")
            if b.button("Continue" if nxt["started"] else "Start", type="primary", use_container_width=True):
                go_study(nxt["course_id"], nxt["id"])

being_made = [c for c in desk.courses() if c["working"] or c["needs_approval"]]
for c in being_made[:4]:
    with st.container(border=True):
        a, b = st.columns([4, 1], vertical_alignment="center")
        a.markdown(f"**{c['title']}** " + ("is planned. Read its syllabus and approve it." if c["needs_approval"] and not c["working"] else "is being made."))
        if b.button("Open", key=f"open_{c['course_id']}", use_container_width=True):
            st.session_state["studio_course"] = c["course_id"]
            st.switch_page("pages/22_Course_Studio.py")
        following(c["course_id"], controls=False)

if not courses:
    st.stop()

summary = get_academic_progress_summary()
gpa, graded = compute_gpa()
for col, (name, value, colour) in zip(st.columns(4), (("Courses", str(len(courses)), "#00d4ff"), ("Credits earned", f"{summary.get('official_credits', 0):g}", "#40dc80"),
                                                      ("GPA", f"{gpa:.2f}" if graded else "none yet", "#ffd700"), ("Hours studied", f"{summary.get('hours_logged', 0):g}", "#c080ff"))):
    with col:
        stat_card(name, value, colour=colour)

tab_work, tab_courses, tab_cards, tab_plan, tab_degree = st.tabs(["To hand in", "My courses", "Flashcards", "Study plan", "Degree"])

with tab_work:
    groups: dict[str, list] = {"open": [], "waiting": [], "graded": []}
    for a in get_assignments(None):
        groups[work_state(a)[0]].append(a)
    show = st.radio("Show", ["open", "waiting", "graded"], horizontal=True, label_visibility="collapsed",
                    format_func=lambda k: {"open": f"Open ({len(groups['open'])})", "waiting": f"Waiting for a grade ({len(groups['waiting'])})", "graded": f"Graded ({len(groups['graded'])})"}[k])
    if show == "waiting" and groups["waiting"] and st.button("Grade them now", type="primary"):
        from core.grading import grade_pending
        with st.spinner("The Professor is grading..."):
            done = grade_pending()
        bad = [g for g in done if not g.get("ok")]
        st.session_state["home_said"] = f"{len(done) - len(bad)} graded." + (f" {len(bad)} could not be graded: {bad[0].get('error')}" if bad else "")
        st.rerun()
    for a in groups[show][:60]:
        x, y = st.columns([5, 1], vertical_alignment="center")
        x.markdown(f"**{a['title']}** · {titles.get(a.get('course_id'), '')}" + (f" · {work_state(a)[1]}" if show != "open" else ""))
        if y.button("Open", key=f"work_{a['id']}", use_container_width=True):
            go_study(a["course_id"], a.get("lecture_id"))
    if not groups[show]:
        st.caption("Nothing here.")

with tab_courses:
    find = st.text_input("Find a course", placeholder="title or subject", label_visibility="collapsed") if len(courses) > 12 else ""
    hits = [c for c in courses if find.lower() in f"{c['title']} {c.get('description') or ''}".lower()]
    for c in hits[:40]:
        audit = get_course_completion_audit(c["id"])
        n, have = audit.get("total_lectures", 0), audit.get("completed_lectures", 0)
        with st.container(border=True):
            a, b = st.columns([5, 1], vertical_alignment="center")
            a.markdown(f"**{c['title']}**  \n" + (f"Finished: {audit.get('official_credits', 0):g} credits earned" if audit.get("verified_complete") else
                       f"{have} of {n} lectures, {audit.get('submitted_assignments', 0)} of {audit.get('total_assignments', 0)} pieces of work, {c.get('credits') or 0:g} credits when complete"))
            if b.button("Study", key=f"study_{c['id']}", use_container_width=True):
                go_study(c["id"])
            left = course_missing(audit)
            if have and left:
                a.caption("Still needed for the credits: " + "; ".join(left))
    if len(hits) > 40:
        st.caption(f"and {len(hits) - 40} more: type a part of the title")

with tab_cards:
    deck = due_cards("", 1)
    st.caption(f"{deck['due']} due now, {deck['total']} in all. They come from the terms of your lectures and from questions you got wrong.")
    for card in deck["cards"]:
        st.markdown(f"#### {card['front']}")
        if st.toggle("Show the answer", key=f"show_{card['id']}"):
            st.markdown(card["back"])
            for col, (word, label) in zip(st.columns(4), (("no", "Forgot"), ("hard", "Hard"), ("good", "Good"), ("easy", "Easy"))):
                if col.button(label, key=f"r_{card['id']}_{word}", use_container_width=True):
                    review_card(card["id"], word)
                    st.rerun()
    if st.button("Make cards from the lectures I have studied"):
        seen = [x["id"] for c in courses for m in get_modules(c["id"]) for x in get_lectures(m["id"]) if (get_progress(x["id"]) or {}).get("status") in ("completed", "in_progress")]
        n = sum(len(generate_flashcards_from_lecture(i)) for i in seen)
        st.session_state["home_said"] = f"{n} new cards." if seen else "You have not studied a lecture yet."
        st.rerun()

with tab_plan:
    for e in upcoming(14):
        st.markdown(f"{'🔴 late' if e['late'] else '📅 ' + e['by']} · {e['do']} · {titles.get(e['course_id'], '')}")
    a, b, c = st.columns([3, 1, 1], vertical_alignment="bottom")
    pick = a.selectbox("Give a course dates", list(titles), format_func=titles.get)
    hours = b.number_input("Hours a week", 1, 60, 5)
    if c.button("Make the plan", use_container_width=True):
        plan = study_plan(pick, hours)
        st.session_state["home_said"] = (f"{len(plan['steps'])} steps, {plan['total_hours']} hours in all, finished by {plan['finish']}." if plan.get("steps") else "Nothing is left to do in that course.")
        st.rerun()

with tab_degree:
    for d in degree_progress()["degrees"]:
        st.markdown(f"**{d['degree']}**: " + ("✅ requirements met" if d["earned"] else "still needs " + ", ".join(f"{m['what']} ({m['have']:g} of {m['need']:g})" for m in d["missing"])))
    st.caption("These degrees belong to this University and are not accredited. The hours are the ones you really spent.")
