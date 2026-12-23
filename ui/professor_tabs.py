"""The parts of the "Ask the Professor" page. Courses are made in the Course Studio; here one asks, practises and has work graded."""
from __future__ import annotations

import json
import time

import streamlit as st

from academics.reader import data_html
from core import course_desk as desk
from core.chat_store import label_session, list_sessions, load_session
from core.database import (
    add_xp, create_course_audit_job, fail_audit_job, get_all_courses, get_audit_job, get_audit_packets, get_chat_history, get_lecture,
    get_next_pending_packet, list_audit_jobs, list_remediation_backlog, log_activity, mark_audit_job_started, record_audit_packet_review,
)
from ui.study_views import data_of, practice
from ui.theme import help_button, play_sfx, sanitize_llm_output

LECTURE_FREE = "A topic of my own"


def professor(session_id: str = "main"):
    from llm.professor import Professor
    return Professor(session_id=session_id)


def _made(call, wait: str) -> dict | None:
    """Run one request to the Professor; what goes wrong is said on the page."""
    with st.spinner(wait):
        try:
            r = call()
        except Exception as e:  # noqa: BLE001  shown to the student
            st.error(f"The Professor cannot be reached: {e}. Look under AI model whether it is on.")
            return None
    if not r.parsed_json:
        st.error(str(r).replace("[LLM ERROR]", "The Professor could not do it:")[:500])
        return None
    return r.parsed_json


def _points(title: str, xs: list | None) -> None:
    if xs:
        st.markdown(f"**{title}**\n\n" + "\n".join(f"- {x}" for x in xs))


# ─── Talk ─────────────────────────────────────────────────────────────────────

def chat_tab() -> None:
    help_button("professor-chat")
    now = st.session_state.setdefault("chat_session_id", "main")
    known = {s["session_id"]: s.get("label") or s["session_id"] for s in list_sessions()}
    known.setdefault(now, "New conversation" if now != "main" else "Main conversation")
    a, b = st.columns([4, 1])
    if st.session_state.get("chat_pick") != now:
        st.session_state["chat_pick"] = now
    pick = a.selectbox("Conversation", list(known), format_func=known.get, key="chat_pick", label_visibility="collapsed")
    if pick != now:
        st.session_state["chat_session_id"] = pick
        st.rerun()
    if b.button("New conversation", use_container_width=True):
        st.session_state["chat_session_id"] = f"chat-{int(time.time())}"
        st.rerun()
    box = st.container()
    with box:
        for m in get_chat_history(now)[-40:]:
            with st.chat_message(m["role"]):
                st.markdown(sanitize_llm_output(m["content"]))
    said = st.chat_input("Ask the Professor anything")
    if not said:
        return
    with box:  # the Professor itself keeps the conversation
        with st.chat_message("user"):
            st.markdown(said)
        with st.chat_message("assistant"):
            place, full = st.empty(), ""
            try:
                for chunk in professor(now).stream(said):
                    full += chunk
                    place.markdown(sanitize_llm_output(full) + " ▌")
                place.markdown(sanitize_llm_output(full))
                add_xp(5, "Consulted the Professor", "professor_chat")
                log_activity("professor_chat", metadata={"session_id": now})
            except Exception as e:  # noqa: BLE001
                place.error(f"The Professor could not answer: {e}. Look under AI model whether it is on, then ask again.")
                return  # a rerun would wipe the message
    st.rerun()


# ─── Practise ─────────────────────────────────────────────────────────────────

def _lectures() -> dict[str, str]:
    from ui.course_views import lectures_of
    return {x["id"]: f"{c['title']}: {x['title']}" for c in get_all_courses() for x in lectures_of(c["id"])}


def quiz_tab() -> None:
    help_button("create-quiz")
    st.caption("A quiz to practise with. It is not graded. The graded quizzes of your courses are under Lectures.")
    rows = _lectures()
    a, b = st.columns(2)
    about = a.selectbox("About", ["", *rows], format_func=lambda i: rows.get(i, LECTURE_FREE), key="quiz_about")
    topic = b.text_input("Topic", key="quiz_topic", disabled=bool(about), placeholder="For example: fractions, or the French Revolution")
    a, b, c = st.columns(3)
    n = a.slider("Questions", 3, 20, 5)
    level = b.selectbox("Level", ["easy", "medium", "hard", "expert"], index=1)
    kinds = c.selectbox("Kind", ["mixed", "multiple choice", "short answers"])
    if st.button("Make the quiz", type="primary", disabled=not (about or topic.strip())):
        lec = {**data_of(get_lecture(about) or {}), "title": rows[about]} if about else {"title": topic.strip()}
        d = _made(lambda: professor("quiz").generate_quiz(lec, n, level, "" if kinds == "mixed" else kinds), "The Professor is writing the questions...")
        if d:
            st.session_state["quiz_now"] = {"lecture_id": f"free{int(time.time())}", "title": d["title"], "checks": d["questions"]}
            play_sfx("collect")
    if st.session_state.get("quiz_now"):
        st.subheader(st.session_state["quiz_now"]["title"])
        practice(st.session_state["quiz_now"])


def explore_tab() -> None:
    help_button("research-rabbit-hole")
    st.caption("Where a topic comes from, what it is connected with, what is not known yet, and what you can try yourself.")
    a, b = st.columns([3, 1])
    term = a.text_input("Topic", key="explore_term", placeholder="For example: black holes, sourdough, public-key cryptography")
    depth = b.selectbox("How deep", ["for a beginner", "for somebody who knows the basics", "for an expert"], index=1)
    if st.button("Explore it", type="primary", disabled=not term.strip()):
        d = _made(lambda: professor("explore").research_rabbit_hole(term.strip(), depth), "The Professor is looking into it...")
        if d:
            st.session_state["explored"] = d
            add_xp(20, f"Explored: {term}", "rabbit_hole")
            log_activity("professor_research", metadata={"term": term})
    d = st.session_state.get("explored")
    if not d:
        return
    st.subheader(d["term"])
    st.markdown(d.get("overview") or "")
    if d.get("history"):
        st.markdown(f"**How it came about**\n\n{d['history']}")
    _points("Connected with", [f"**{x['field']}**: {x['how']}" for x in d.get("connections") or []])
    _points("Not known or not solved", d.get("open_problems"))
    _points("Try it yourself", d.get("hands_on"))
    _points("Look for", d.get("look_for"))
    st.caption("A language model wrote this. Check names, dates and titles before you rely on them.")
    if st.button("Make a course of it"):
        st.session_state["plan_topic"] = d["term"]
        st.switch_page("pages/22_Course_Studio.py")


# ─── Grading ──────────────────────────────────────────────────────────────────

def grade_tab() -> None:
    help_button("grade-work")
    if st.button("Grade everything I have handed in that still waits", use_container_width=True):
        from core.grading import grade_pending
        with st.spinner("Grading..."):
            graded = grade_pending(professor=professor("grading"))
        if not graded:
            st.info("Nothing waits for a grade.")
        for g in graded:
            (st.success if g.get("ok") else st.warning)(f"{g['id']}: " + (f"{g['score']:g} of 100" if g.get("ok") else str(g.get("error"))))
    st.markdown("**An opinion on any text or program.** It does not count for a course.")
    kind = st.radio("What is it?", ["A text", "A program"], horizontal=True)
    task = st.text_input("What was the task, or what matters?", placeholder="For example: argue for or against; 500 words; with two sources")
    work = st.text_area("Your work", height=220)
    if st.button("Judge it", type="primary", disabled=not work.strip()):
        p = professor("grade-work")
        d = _made(lambda: (p.grade_essay if kind == "A text" else p.grade_code)(work, task), "The Professor is reading it...")
        if d:
            st.session_state["judged"] = d
            add_xp(10, "Submitted work for grading", "work_graded")
            log_activity("professor_grade", metadata={"work_type": kind})
    d = st.session_state.get("judged")
    if d:
        st.metric("Score", f"{d['score']} of 100", d.get("grade"), delta_color="off")
        st.markdown(d.get("feedback") or "")
        _points("Good", d.get("strengths"))
        _points("Change this", d.get("improvements"))


# ─── Evidence review ──────────────────────────────────────────────────────────

def _review(job_id: str, limit: int, passes: int) -> str:
    """Judge the next pieces of evidence; returns what went wrong."""
    mark_audit_job_started(job_id)
    prof, bar = professor("audit-workbench"), st.progress(0.0)
    for i in range(limit):
        packet = get_next_pending_packet(job_id)
        if not packet:
            return ""
        bar.progress(i / limit, text=packet.get("title") or "")
        r = prof.audit_packet(packet, total_passes=passes)
        if not r.parsed_json:
            fail_audit_job(job_id, str(r)[:300])
            return str(r)[:300]
        record_audit_packet_review(packet["id"], r.parsed_json)
    log_activity("audit_packets_reviewed", metadata={"job_id": job_id, "count": limit})
    return ""


def review_tab() -> None:
    from core.database import get_setting
    from llm.model_profiles import resolve_audit_profile
    st.caption("Before a course counts, the Professor can look at everything you did in it, piece by piece: finished lectures, graded work, exams. What is weak goes on a list, and a course on it can be made.")
    from ui.course_views import course_names
    courses = course_names(get_all_courses())
    if not courses:
        st.info("There is no course yet.")
        return
    who = get_setting("llm_provider", "ollama"), get_setting("llm_model", "")
    profile = resolve_audit_profile(*who)
    a, b = st.columns([3, 1], vertical_alignment="bottom")
    cid = a.selectbox("Course", list(courses), format_func=courses.get, key="review_course")
    if b.button("Collect the evidence", use_container_width=True):
        try:
            st.session_state["active_audit_job_id"] = create_course_audit_job(cid, *who, profile.to_dict())
        except Exception as e:  # noqa: BLE001
            st.error(f"It could not be collected: {e}")
    jobs = {j["id"]: j for j in list_audit_jobs(limit=20)}
    if jobs:
        if st.session_state.get("active_audit_job_id") not in jobs:
            st.session_state["active_audit_job_id"] = next(iter(jobs))
        jid = st.selectbox("Review", list(jobs), key="active_audit_job_id", format_func=lambda i: f"{courses.get(jobs[i].get('course_id'), jobs[i].get('course_id') or i)} ({time.strftime('%d %b %H:%M', time.localtime(jobs[i].get('created_at') or 0))})")
        job, packets = get_audit_job(jid), get_audit_packets(jid)
        left = sum(p.get("status") == "pending" for p in packets)
        st.progress(1 - left / max(len(packets), 1), text=f"{len(packets) - left} of {len(packets)} pieces looked at")
        a, b = st.columns(2)
        n = 1 if a.button("Look at the next one", disabled=not left, use_container_width=True) else left if b.button(f"Look at all {left}", disabled=not left, use_container_width=True) else 0
        if n:
            wrong = _review(jid, n, job.get("total_passes") or profile.recommended_passes)
            if wrong:
                st.error(wrong)
            else:
                st.rerun()
        for p in packets:
            score = p.get("llm_score")
            with st.expander(f"{p.get('title', 'Evidence')}" + (f": {score:.0f} of 100" if isinstance(score, (int, float)) else "")):
                if p.get("llm_feedback"):
                    st.markdown(p["llm_feedback"])
                _points("Weak", json.loads(p.get("weaknesses_json") or "[]"))
                st.html(data_html(json.loads(p.get("payload_json") or "{}")))
    weak = list(dict.fromkeys(x["weakness"] for x in list_remediation_backlog(limit=40) if x.get("weakness")))
    if weak:
        st.markdown("**What you should work on**")
        pick = st.multiselect("Make a course on", weak, default=weak[:3], key="review_weak")
        if st.button("Plan this course", type="primary", disabled=not pick):
            s = desk.plan_course({"topic": f"Repairing weak points in {courses[cid]}", "goal": "Do these things right without help: " + "; ".join(pick), "must_include": "; ".join(pick), "size": "mini", "approach": "hands-on"})
            st.session_state["studio_course"] = s["course_id"]
            log_activity("remediation_course_created", metadata={"weakness_count": len(pick)})
            st.switch_page("pages/22_Course_Studio.py")


# ─── Earlier conversations, and help with the app ─────────────────────────────

def history_tab() -> None:
    rows = {s["session_id"]: s for s in list_sessions()}
    if not rows:
        st.info("No conversations yet.")
        return
    sid = st.selectbox("Conversation", list(rows), format_func=lambda i: f"{rows[i].get('label') or i} ({rows[i].get('message_count', 0)} messages)", key="hist_pick")
    name = st.text_input("Its name", rows[sid].get("label") or sid, key=f"lbl_{sid}")
    if name.strip() and name != (rows[sid].get("label") or sid):
        label_session(sid, name.strip())
        st.rerun()
    a, b = st.columns(2)
    if a.button("Go on with it", use_container_width=True):
        st.session_state["chat_session_id"] = sid
        st.toast("Opened under Talk.")
    b.download_button("Save it as text", "\n\n".join(f"{str(m.get('role', '')).upper()}:\n{m.get('content', '')}" for m in load_session(sid)), file_name=f"{sid}.txt", mime="text/plain", use_container_width=True)
    for m in load_session(sid)[-60:]:
        with st.chat_message("user" if m.get("role") == "user" else "assistant"):
            st.markdown(sanitize_llm_output(m.get("content") or ""))


APP_QUESTIONS = ("How do I make a course?", "How do I change or enlarge a course?", "How does grading work?", "What is a credit here?", "How do I make a video?", "Which AI models can I use?", "How do degrees work?", "How do I set up Ollama?")


def app_tab() -> None:
    st.caption("How the University itself is used. The Professor answers from its documentation.")
    pick = st.pills("Often asked", APP_QUESTIONS, key="app_pick")
    own = st.text_input("Or your own question", key="app_own")
    if st.button("Ask", type="primary", disabled=not (own.strip() or pick)):
        with st.spinner("Looking it up..."):
            try:
                st.session_state["app_answer"] = str(professor("app-guide").explain_app(own.strip() or pick))
            except Exception as e:  # noqa: BLE001
                st.session_state["app_answer"] = f"The Professor cannot be reached: {e}. The page Help works without it."
    if st.session_state.get("app_answer"):
        st.markdown(sanitize_llm_output(st.session_state["app_answer"]))
