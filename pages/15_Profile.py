"""Profile: the student's name, and what every new course takes into account."""
from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from academics.load import LEVELS
from core.database import get_enrollment_date, get_level, get_setting, get_xp, set_setting
from ui.theme import gf_header, help_button, inject_theme, stat_card

inject_theme()
gf_header("Profile", "What you say here is used for every new course.")
help_button("student-profile")


def keep(key: str, value: object) -> None:
    if str(value) != get_setting(key, ""):
        set_setting(key, str(value))
        st.toast("Saved")


keep("student_name", st.text_input("Your name", get_setting("student_name", ""), max_chars=80, help="It stands on your transcript.").strip())
a, b = st.columns(2)
levels, now = ["", *LEVELS], get_setting("usual_level", "")
keep("usual_level", a.selectbox("Your usual level", levels, index=levels.index(now) if now in levels else 0, format_func=lambda k: LEVELS[k]["label"] if k else "Ask me for each course"))
hours = get_setting("usual_hours", "")
given = b.number_input("Hours a week you have for a course", 0, 60, int(hours) if hours.isdigit() else 0, help="0: ask me for each course")
keep("usual_hours", given or "")
keep("student_preferences", st.text_area("How you learn best", get_setting("student_preferences", ""), height=100, placeholder="For example: examples before theory, short sections, comparisons with cooking"))

st.subheader("So far")
xp, streak = get_xp(), int(get_setting("streak_days", "0") or 0)
c, d, e = st.columns(3)
with c:
    stat_card("Rank", get_level(xp)[1])
with d:
    stat_card("Studying since", str(get_enrollment_date()))
with e:
    stat_card("Days in a row", str(streak))
help_button("study-streak")
