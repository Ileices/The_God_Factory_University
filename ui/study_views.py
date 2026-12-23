"""The parts of the Lectures page: practice, graded work and the student's own notes."""
from __future__ import annotations

import json
import re
import time

import streamlit as st

from academics import load, writing
from core.database import add_xp, flag_prove_it, get_assignment_ai_policy, get_setting, score_to_grade, start_assignment, submit_assignment, unlock_achievement

AI_RULES = {"unrestricted": "You may use AI freely.", "assisted": "You may use AI to understand the task, not to write the answer.",
            "supervised": "You may use AI only for the parts the task names.", "prohibited": "Without AI: it measures what you can do yourself."}


def data_of(row: dict) -> dict:
    d = row.get("data") or {}
    if isinstance(d, str):
        try:
            d = json.loads(d)
        except ValueError:
            d = {}
    return d if isinstance(d, dict) else {}


def work_state(a: dict) -> tuple[str, str]:
    """("open" | "waiting" | "graded", what to say about it)."""
    if a.get("score") is not None:
        pct = 100.0 * float(a["score"]) / float(a.get("max_score") or 100)
        return "graded", f"{pct:.0f}%, {score_to_grade(pct)[0]}"
    if a.get("submitted_at") or data_of(a).get("grading_status") == "pending_review":
        return "waiting", "handed in, waits for its grade"
    return "open", "open"


# ─── Practice (not graded) ────────────────────────────────────────────────────

def practice(lec: dict) -> None:
    lid = lec["lecture_id"]
    checks = [writing.matched({"q": q.get("q") or q.get("question") or q.get("prompt") or "", "type": q.get("type") or ("choice" if q.get("options") or q.get("choices") else "short"),
                               "options": q.get("options") or q.get("choices") or [], "answer": str(q.get("answer") or q.get("correct_answer") or ""), "explain": q.get("explain") or q.get("explanation") or ""})
              for q in load.questions_of(lec.get("checks")) + load.questions_of(lec.get("assessment"))]
    problems = [p for p in lec.get("problems") or [] if isinstance(p, dict) and p.get("task")]
    lab = lec.get("coding_lab")
    if isinstance(lab, dict) and lab.get("task"):
        problems.append(lab)
    if not checks and not problems:
        st.caption("This lecture has no exercises yet. In the Course Studio, under Check, they can be added.")
        return
    if checks:
        st.markdown("**Check yourself.** Not graded. Answer before you look.")
    for i, q in enumerate(checks, 1):
        key = f"chk_{lid}_{i}"
        if q["options"]:
            pick = st.radio(f"{i}. {q['q']}", q["options"], index=None, key=key)
            if pick is None:
                continue
            (st.success if pick == q["answer"] else st.warning)(("Right. " if pick == q["answer"] else f"Not quite. It is: {q['answer']}. ") + str(q["explain"] or ""))
        else:
            st.text_area(f"{i}. {q['q']}", key=key, height=70)
            with st.expander("Compare with the answer"):
                st.markdown(f"{q['answer']}\n\n{q['explain'] or ''}")
    if problems:
        st.markdown("**Problems.** Work them out on paper or in an editor first.")
    for i, p in enumerate(problems, 1):
        with st.container(border=True):
            st.markdown(f"**{i}.** {p['task']}")
            if p.get("hint") and st.toggle("Hint", key=f"hint_{lid}_{i}"):
                st.info(p["hint"])
            if p.get("solution") and st.toggle("Solution", key=f"sol_{lid}_{i}"):
                st.markdown(p["solution"])


# ─── Graded work ──────────────────────────────────────────────────────────────

def _answers(a: dict, questions: list[dict]) -> str:
    """The form's fields; returns the answers one per line in the order of the questions, as the grading reads them."""
    if not questions:
        return st.text_area("Your work", height=260, key=f"ans_{a['id']}", help="Text, code or a table. Say where files are if the work is larger.")
    lines = []
    for i, q in enumerate(questions, 1):
        prompt, choices, key = q.get("prompt") or q.get("question") or q.get("q") or f"Question {i}", q.get("choices") or q.get("options") or [], f"q_{a['id']}_{i}"
        if choices:
            pick = st.radio(f"{i}. {prompt}", choices, index=None, key=key)
            letter = re.match(r"^\s*([A-Ja-j])[).:]", pick or "")
            lines.append(letter.group(1).upper() if letter else (pick or ""))
        else:
            lines.append(st.text_area(f"{i}. {prompt}", key=key, height=70))
    return "\n".join(str(x or "").replace("\n", " ") for x in lines)


def _result(a: dict, data: dict, questions: list[dict]) -> bool:
    """The grade and what was said about it; True when the student wants to try again."""
    state, words = work_state(a)
    if state == "waiting":
        st.info("Handed in. It has no grade yet: the Professor could not be reached or has not looked at it.")
        with st.expander("What you handed in"):
            st.text(data.get("student_submission") or "")
        if st.button("Grade it now", key=f"grade_{a['id']}"):
            _grade(a["id"])
        return False
    pct = 100.0 * float(a["score"]) / float(a.get("max_score") or 100)
    passed = pct >= 70
    (st.success if passed else st.warning)(f"{words}. " + ("" if passed else "70% is needed. You can try again."))
    said = str(a.get("feedback") or "")
    if questions and not passed:  # with the answers on the screen a second try would show nothing
        wrong = [int(m.group(1)) for m in re.finditer(r"^(\d+): (?!correct)", said, re.M)]
        st.markdown("Look again at the lecture for question" + ("s " if len(wrong) != 1 else " ") + ", ".join(map(str, wrong)) + ". The right answers are shown when you have passed.")
    elif said:
        with st.expander("What the Professor says", expanded=True):
            st.markdown(said.replace("\n", "  \n"))
    proof = flag_prove_it(a["id"])
    if proof:
        st.warning(proof["message"])
    return not passed and st.toggle("Try again", key=f"again_{a['id']}")


def _grade(assignment_id: str) -> None:
    from core.grading import grade_submission
    with st.spinner("The Professor is grading..."):
        try:
            g = grade_submission(assignment_id)
        except Exception as e:  # noqa: BLE001  it stays handed in and can be graded later
            g = {"ok": False, "error": str(e)}
    st.session_state["study_said"] = ("success", f"Graded: {g['score']:g}%.") if g.get("ok") else ("info", f"Handed in. The grade comes later: {str(g.get('error', ''))[:200]}")
    st.rerun()


def graded_work(rows: list[dict]) -> None:
    if not rows:
        st.caption("No quiz, homework or exam belongs to this lecture. A module's work comes after its last lecture.")
    for a in rows:
        data = data_of(a)
        questions = [q for q in data.get("questions") or [] if isinstance(q, dict)]
        state, words = work_state(a)
        with st.expander(f"{a['title']} ({words})", expanded=len(rows) == 1):
            limit = data.get("time_limit_minutes")
            facts = [AI_RULES.get(get_assignment_ai_policy(a).get("level", "assisted"), "")] + ([f"Time: {limit} minutes."] if limit else []) + ([f"{len(questions)} questions."] if questions else [])
            if get_setting("deadlines_enabled", "0") == "1" and a.get("due_at"):
                left = (a["due_at"] - time.time()) / 3600
                facts.append(f"Due in {left / 24:.0f} days." if left > 48 else f"Due in {left:.0f} hours." if left > 0 else f"{-left / 24:.1f} days late: 10% less per day.")
            st.caption(" ".join(f for f in facts if f))
            if not questions or state != "open":
                st.markdown(a.get("description") or "")
            rubric = data.get("rubric")
            if isinstance(rubric, list) and rubric:
                st.markdown("**How it is graded**\n" + "\n".join(f"- {r.get('criterion')} ({r.get('points', '?')} points)" if isinstance(r, dict) else f"- {r}" for r in rubric))
            if state != "open" and not _result(a, data, questions):
                continue
            began = st.session_state.get(f"began_{a['id']}")
            if limit and not began:  # the time runs from here, not from the moment the page was opened
                if st.button("Begin", key=f"begin_{a['id']}", type="primary"):
                    start_assignment(a["id"])
                    st.session_state[f"began_{a['id']}"] = time.time()
                    st.rerun()
                continue
            if not limit:
                start_assignment(a["id"])
            else:
                st.caption(f"Begun at {time.strftime('%H:%M', time.localtime(began))}.")
            with st.form(key=f"submit_{a['id']}"):
                answer = _answers(a, questions)
                if st.form_submit_button("Hand in", type="primary"):
                    if not answer.strip():
                        st.warning("There is nothing in it yet.")
                    else:
                        over = (time.time() - began) / 60 - limit if limit and began else 0
                        submit_assignment(a["id"], None, answer + (f"\n\n[Handed in {over:.0f} minutes over the time.]" if over > 1 and not questions else ""))
                        st.session_state.pop(f"began_{a['id']}", None)
                        _grade(a["id"])


# ─── The student's own notes ("scribe") ───────────────────────────────────────

def notes(course: dict, lecture_id: str) -> None:
    from core.db_scribe import SCRIBE_MIN_WORDS, generate_scribe_quiz, get_scribe_status_for_level, get_scribes, save_scribe, verify_scribe_originality
    depth = course.get("depth_level") or 0
    have = get_scribe_status_for_level(course["id"], depth)
    st.caption(f"Write what you understood in your own words, or notes from a talk you attended. They help more than reading twice. Voluntary: they are not needed for the course's credits. "
               f"{have['words_submitted']:,} of {SCRIBE_MIN_WORDS:,} words for the Scribe award.")
    text = st.text_area("Notes", height=220, key=f"scribe_{lecture_id}", label_visibility="collapsed")
    a, b = st.columns(2)
    if a.button("Keep them", key=f"scribe_go_{lecture_id}", type="primary", use_container_width=True, disabled=not text.strip()):
        if len(text.split()) < 20:
            st.warning("Write at least a few sentences.")
        else:
            looks = verify_scribe_originality(text.strip()) if len(text.split()) >= 100 else {"passed": True}
            r = save_scribe(course["id"], lecture_id, text.strip(), depth_level=depth)
            add_xp(50 if r["complete"] and not have["complete"] else 10, "Notes", "scribe")
            if r["complete"] and not have["complete"]:
                unlock_achievement("scribe_complete")
            st.session_state["study_said"] = ("success", f"{len(text.split())} words kept." + ("" if looks["passed"] else f" They look copied: {looks['reason']}"))
            st.rerun()
    if b.button("Ask me questions about them", key=f"scribe_quiz_{lecture_id}", use_container_width=True, disabled=len(text.split()) < 50, help="Needs at least 50 words."):
        from llm.providers import cfg_from_settings, complete_text
        with st.spinner("The Professor reads your notes..."):
            try:
                st.info(complete_text(cfg_from_settings(), "You are a tutor who tests understanding.", generate_scribe_quiz(course["title"], text.strip()), 500, 0.4))
            except Exception as e:  # noqa: BLE001
                st.error(str(e))
    old = get_scribes(course["id"])
    if old:
        with st.expander(f"Earlier notes ({len(old)})"):
            for s in old:
                st.markdown(f"- {s['word_count']:,} words: {s.get('text_snippet', '')[:120]}…")
