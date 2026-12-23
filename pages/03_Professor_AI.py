"""Ask the Professor: talk, practise, explore a topic, have work judged, have a course reviewed."""

import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.database import get_setting
from ui import professor_tabs as tabs
from ui.theme import gf_header, inject_theme

inject_theme()
gf_header("Ask the Professor", "Ileices: blunt, exact, and on your side.")
st.caption(f"Answers come from {get_setting('llm_model', '') or 'no model yet'}. Another one can be chosen under AI model. Whole courses are made in the Course Studio.")

PARTS = {"Talk": tabs.chat_tab, "Quiz me": tabs.quiz_tab, "Explore a topic": tabs.explore_tab, "Judge my work": tabs.grade_tab,
         "Review a course": tabs.review_tab, "Earlier conversations": tabs.history_tab, "How does the app work?": tabs.app_tab}
for tab, draw in zip(st.tabs(list(PARTS)), PARTS.values()):
    with tab:
        draw()
