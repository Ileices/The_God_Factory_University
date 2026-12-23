"""Lectures: study one: read or watch it, practise, do its graded work, ask about it, keep notes."""

import json
import sys
import time
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from academics import load  # noqa: E402
from core import course_desk as desk  # noqa: E402
from core.database import get_all_courses, get_assignments, get_progress, set_progress  # noqa: E402
from media.output_paths import resolve_full_video_path  # noqa: E402
from ui.course_views import lectures_of, pick_lecture, render_queue, video_choice  # noqa: E402
from ui.study_views import data_of, graded_work, notes, practice, work_state  # noqa: E402
from ui.theme import gf_header, help_button, inject_theme, play_sfx  # noqa: E402
from ui.video_options import render_video_options, show_video  # noqa: E402

inject_theme()
gf_header("Lectures", "Read or watch, practise, then do the graded work.")
help_button("playing-lectures")

if not get_all_courses():
    st.info("No courses yet.")
    if st.button("Plan a course", type="primary"):
        st.switch_page("pages/22_Course_Studio.py")
    st.stop()

course, row = pick_lecture("study")
if row is None:
    st.info("This course has no lectures yet.")
    st.stop()
if st.session_state.get("study_said"):
    kind, text = st.session_state.pop("study_said")
    getattr(st, kind)(text)

lid = row["id"]
lec = {**json.loads(row["data"] or "{}"), "lecture_id": lid, "title": row["title"], "course_id": course["id"], "course_title": course["title"], "module_id": row["module_id"]}
status = (get_progress(lid) or {}).get("status", "not_started")
opened = st.session_state.setdefault(f"lecture_opened_{lid}", time.time())  # time on a lecture counts toward degree hours
size = load.measure_lecture(lec)
video = resolve_full_video_path(lec)
rows = get_assignments(course["id"])
every = [x["id"] for x in lectures_of(course["id"])]
mine = [a for a in rows if a.get("lecture_id") == lid or (a.get("lecture_id") not in every and lid == every[-1])]  # work that belongs to no lecture comes after the last

st.subheader(row["title"])
st.caption(" · ".join(x for x in (f"{size['reading_min']:.0f} min of reading" if size["reading_min"] >= 1 else "", f"{size['video_min']:.0f} min of video" if size["video_min"] >= 1 else "",
                                  f"{size['practice_min']:.0f} min of practice" if size["practice_min"] >= 1 else "", "✅ completed" if status == "completed" else "") if x))
todo = sum(work_state(a)[0] == "open" for a in mine)
tab_read, tab_do, tab_work, tab_ask, tab_notes, tab_video = st.tabs(["Lecture", "Practice", f"Graded work ({todo} open)" if todo else "Graded work", "Ask", "My notes", "Video"])

with tab_read:
    goals = lec.get("learning_objectives") or []
    if goals:
        st.markdown("**You will be able to**\n" + "\n".join(f"- {g}" for g in goals))
    if video.exists():
        show_video(video)
    text = load.reading(lec)
    if not text and lec.get("seed_file") and Path(lec["seed_file"]).is_file():
        text = Path(lec["seed_file"]).read_text(encoding="utf-8", errors="replace")
    if not text:
        text = "\n\n".join(str(s.get("narration_prompt") or "") for s in load.scenes_of(lec))
    if text.strip():
        st.markdown(text)
    else:
        st.info("This lecture is only an outline: nothing in it teaches yet.")
    if load.words(text) < 600:  # an imported course often says only what should be taught
        if st.button("Have this lecture written properly", key=f"write_{lid}", type="primary"):
            try:
                desk.ask(course["id"], "repair")
                st.session_state["study_said"] = ("success", "The Professor is writing what is missing in this course. Finished parts appear here one by one.")
            except desk.DeskError as e:
                st.session_state["study_said"] = ("warning", str(e))
            st.rerun()
    terms = [g for g in lec.get("glossary") or [] if isinstance(g, dict)]
    if terms:
        with st.expander(f"Terms ({len(terms)})"):
            st.markdown("\n".join(f"- **{g.get('term')}**: {g.get('meaning') or g.get('definition') or ''}" for g in terms))
    st.divider()
    a, b = st.columns(2)
    after = every[every.index(lid) + 1] if lid in every and every.index(lid) + 1 < len(every) else ""
    if status != "completed" and a.button("I have finished this lecture", type="primary", use_container_width=True):
        spent = max(0.0, min(time.time() - opened, float(row.get("duration_min") or 60) * 90))  # a forgotten open tab is not study time
        set_progress(lid, "completed", watch_time_s=spent)
        play_sfx("success")
        st.session_state["study_said"] = ("success", f"Finished. {round(spent / 60)} minutes of study recorded." + (" Its graded work is open under Graded work." if todo else ""))
        st.rerun()
    if after and b.button("Next lecture", use_container_width=True):
        st.session_state["go_study"] = (course["id"], after)
        st.rerun()

with tab_do:
    practice(lec)

with tab_work:
    graded_work(mine)

with tab_ask:
    q = st.text_area("Your question about this lecture", key=f"ask_{lid}", height=90, placeholder="For example: why does this step work? Can you show it with other numbers?")
    a, b = st.columns(2)
    if a.button("Ask the Professor", type="primary", disabled=not q.strip(), use_container_width=True, key=f"askgo_{lid}"):
        from llm.professor import Professor
        with st.spinner("The Professor is thinking..."):
            try:
                st.session_state[f"answer_{lid}"] = Professor(session_id=f"lecture-{lid}").about_lecture(lec, q)
            except Exception as e:  # noqa: BLE001
                st.session_state[f"answer_{lid}"] = f"The Professor cannot be reached: {e}"
    if b.button("Add this to the lecture", disabled=not q.strip(), use_container_width=True, key=f"askadd_{lid}", help="A new section that answers it is written into the lecture and its textbook chapter."):
        try:
            desk.ask(course["id"], "expand", lid, q, 1)
            st.session_state["study_said"] = ("success", "A section on it is being written into the lecture.")
        except desk.DeskError as e:
            st.session_state["study_said"] = ("warning", str(e))
        st.rerun()
    if st.session_state.get(f"answer_{lid}"):
        st.markdown(st.session_state[f"answer_{lid}"])

with tab_notes:
    notes(course, lid)

with tab_video:
    if video.exists():
        st.caption(f"{video.name}, {video.stat().st_size / 1e6:.1f} MB")
    video_choice(course["id"], lid)
    with st.expander("How videos look and sound"):
        render_video_options("ls")
