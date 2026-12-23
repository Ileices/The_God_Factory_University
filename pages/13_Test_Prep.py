"""Test practice: GED, SAT, ACT and GRE, at the pace of the real test."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import test_prep
from core.database import add_xp, tx
from ui import sitting
from ui.theme import gf_header, help_button, inject_theme

inject_theme()
gf_header("Test practice", "Questions of the kind the test asks, at its pace, with the reasons afterwards.")
help_button("test-prep")


def finish(session: str, test: str) -> None:
    st.session_state["prep_result"] = test_prep.finish_session(session, tx)
    add_xp(30, f"Completed {test} practice", "test_prep")
    st.rerun()


@st.fragment(run_every=1)
def clock(until: float) -> None:
    left = max(0, int(until - time.time()))
    st.markdown(f"**{left // 60}:{left % 60:02d}** left")
    if not left:
        st.rerun(scope="app")


def choose() -> None:
    a, b, c = st.columns([1, 2, 1])
    test = a.selectbox("Test", list(test_prep.TESTS))
    section = b.selectbox("Section", list(test_prep.TESTS[test]))
    n = c.selectbox("Questions", [5, 10, 20], index=1)
    secs = test_prep.TESTS[test][section]["secs"]
    timed = st.checkbox(f"With a clock: {max(1, round(n * secs / 60))} minutes, as in the real test", value=True)
    st.caption("Your AI model writes the questions in the style of the test. They are not the real ones, and the result is no forecast of your score.")
    if section in ("Verbal Reasoning", "Reasoning Through Language Arts"):
        st.caption("This test also has an essay. Write one and have it judged under Ask the Professor, Judge my work.")
    if st.button("Write the practice", type="primary"):
        session = sitting.write_questions(lambda tell: test_prep.prepare(test, section, n, tx, tell=tell))
        if session:
            st.session_state["prep"] = {"id": session, "test": test, "section": section, "until": time.time() + secs * len(test_prep.questions(session, tx)) if timed else 0}
            st.rerun()
    past = test_prep.get_session_history(test, tx)
    if past:
        st.subheader("Earlier practice")
        for s in past[:10]:
            r = json.loads(s["result_json"])
            st.markdown(f"- {s['section']}: {r.get('correct', 0)} of {r.get('total', 0)} right ({time.strftime('%d %B %Y', time.localtime(s['taken_at']))})")


def result(now: dict, r: dict) -> None:
    st.success(f"**{now['test']}, {now['section']}**: {r['correct']} of {r['total']} right in {int(r['time_taken_s'] // 60)} min {int(r['time_taken_s'] % 60)} s."
               + (f" {r['total'] - r['answered']} were not reached." if r["answered"] < r["total"] else ""))
    for skill, (right, of) in r["skills"].items():
        st.progress(right / of, text=f"{skill[:1].upper()}{skill[1:]}: {right} of {of}")
    a, b = st.columns(2)
    if r["weakest"] and a.button(f"Plan a short course on {r['weakest'][:60]}", type="primary", use_container_width=True):
        st.session_state["plan_topic"] = f"{r['weakest'][:1].upper()}{r['weakest'][1:]}, for the {now['test']}"
        st.session_state["plan_approach"], st.session_state["plan_level"] = "exam", "Undergraduate" if now["test"] == "GRE" else "9-12"
        st.switch_page("pages/22_Course_Studio.py")
    if b.button("Another practice", use_container_width=True):
        for k in ("prep", "prep_result"):
            st.session_state.pop(k, None)
        st.rerun()
    sitting.look_back(test_prep.questions(now["id"], tx))


if "prep" not in st.session_state:
    choose()
elif "prep_result" in st.session_state:
    result(st.session_state["prep"], st.session_state["prep_result"])
else:
    now = st.session_state["prep"]
    qs = test_prep.questions(now["id"], tx)
    left = [q for q in qs if not q["answered"]]
    if not left or (now["until"] and time.time() >= now["until"]):
        finish(now["id"], now["test"])
    st.subheader(f"{now['test']}, {now['section']}")
    if now["until"]:
        clock(now["until"])
    given = sitting.ask(left[0], f" of {len(qs)}", last=len(left) == 1)
    if given:
        test_prep.record_answer(now["id"], left[0]["id"], given[0], given[0] == left[0]["answer"], given[1], tx)
        st.rerun()
