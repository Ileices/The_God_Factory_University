"""Placement test: where to begin in a subject."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import placement
from core.database import add_xp, tx
from ui import sitting
from ui.theme import gf_header, help_button, inject_theme

inject_theme()
gf_header("Placement test", "Up to eight questions that become harder or easier with your answers. It takes about ten minutes.")
help_button("placement-testing")

KNOWN = {"beginner": "", "intermediate": "The basics are known: a placement test showed it. Begin with using them.",
         "advanced": "The basics and their usual application are known: a placement test showed it. Begin where a first course ends."}


def result(topic: str, r: dict) -> None:
    st.success(f"**{topic}**: begin at the level **{r['recommended_level']}**. You had {r['correct']} of {r['total']} right; the questions adapt, so this share alone says little.")
    a, b = st.columns(2)
    if a.button("Plan a course from here", type="primary", use_container_width=True):
        st.session_state["plan_topic"], st.session_state["plan_know"] = topic, KNOWN[r["recommended_level"]]
        st.switch_page("pages/22_Course_Studio.py")
    if b.button("Another test", use_container_width=True):
        for k in ("placement", "placement_result"):
            st.session_state.pop(k, None)
        st.rerun()
    sitting.look_back([{**x, "q": x["question"], "given": x["answer"], "answer": x["correct_answer"]} for x in placement.get_test_results(st.session_state["placement"][0], tx)])


if "placement" not in st.session_state:
    topic = st.text_input("Subject", placeholder="For example: algebra, computer networks, Spanish", max_chars=120).strip()
    if st.button("Write the test", type="primary", disabled=not topic):
        test = sitting.write_questions(lambda tell: placement.prepare(topic, tx, tell=tell))
        if test:
            st.session_state["placement"] = (test, topic)
            st.rerun()
    past = [t for t in placement.get_all_tests(tx) if t.get("result_json")]
    if past:
        st.subheader("Earlier tests")
        for t in past[:10]:
            st.markdown(f"- {t['subject_id']}: **{json.loads(t['result_json']).get('recommended_level', '')}** ({time.strftime('%d %B %Y', time.localtime(t['finished_at'] or t['started_at']))})")
elif "placement_result" in st.session_state:
    result(st.session_state["placement"][1], st.session_state["placement_result"])
else:
    test, topic = st.session_state["placement"]
    st.subheader(topic)
    q = placement.next_question(test, tx)
    if q is None:
        st.session_state["placement_result"] = placement.finish_test(test, tx)
        add_xp(50, "Completed placement exam", "placement")
        st.rerun()
    given = sitting.ask(q, f" of at most {placement.MOST}")
    if given:
        placement.record_answer(test, q["id"], given[0], given[0] == q["answer"], given[1], tx)
        st.rerun()
    st.caption("Do not guess: a lucky answer only leads to a course that is too hard.")
