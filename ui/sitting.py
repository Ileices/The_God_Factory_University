"""One question at a time, and the look back at the end: used by the placement test and the test practice."""
from __future__ import annotations

import time
from typing import Any, Callable

import streamlit as st


def write_questions(make: Callable[[Callable[[float, str], None]], str]) -> str:
    """Run something that writes questions, with its progress; "" and a message if the model could not do it."""
    bar = st.progress(0.0, text="Starting")
    try:
        return make(lambda far, what: bar.progress(min(1.0, far), text=what))
    except (ValueError, RuntimeError) as err:
        bar.empty()
        st.error(f"The questions could not be written: {err}")
        return ""


def ask(q: dict[str, Any], of: str, last: bool = False) -> tuple[str, float] | None:
    """Show a question; (the answer, the seconds it took) once it is given."""
    began = st.session_state.setdefault(f"began_{q['id']}", time.time())
    st.markdown(f"**Question {q['number']}{of}**")
    st.markdown(q["q"])
    pick = st.radio("Your answer", q["options"], index=None, key=f"pick_{q['id']}", label_visibility="collapsed")
    if st.button("Finish" if last else "Next", type="primary", disabled=pick is None, key=f"send_{q['id']}"):
        return str(pick), time.time() - began
    return None


def look_back(rows: list[dict[str, Any]]) -> None:
    """rows: {q, given, answer, correct, explain}. What was wrong comes with the reason, open; the rest can be opened."""
    st.subheader("Look back")
    for i, r in enumerate(rows, 1):
        title = str(r["q"]).replace("\n", " ")
        with st.expander(f"{i}. {'Right' if r['correct'] else 'Wrong'}: {title[:90]}{'...' if len(title) > 90 else ''}", expanded=not r["correct"], icon=":material/check:" if r["correct"] else ":material/close:"):
            st.markdown(r["q"])
            if not r["correct"]:
                st.markdown(f"Your answer: {r['given'] or 'none'}")
            st.markdown(f"**{r['answer']}**\n\n{r['explain'] or ''}")
