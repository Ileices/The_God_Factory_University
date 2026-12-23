"""Help: everything the University says about itself, from core/help_registry.py."""

import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.help_registry import TOPICS, get_help
from ui.theme import gf_header, inject_theme

inject_theme()
gf_header("Help", "What every page is for. The Professor answers questions about the app too, under Ask the Professor.")

asked = get_help(st.query_params.get("topic", ""))
if asked:
    st.subheader(asked["title"])
    st.markdown(asked["text"])
    st.divider()

find = st.text_input("Search", placeholder="For example: credit, voice, syllabus").strip().lower()
hits = 0
for group, rows in TOPICS.items():
    rows = [r for r in rows if find in f"{r[1]} {r[2]}".lower()]
    if not rows:
        continue
    st.subheader(group)
    for anchor, title, text in rows:
        hits += 1
        with st.expander(title, expanded=bool(find) and len(rows) < 4 or anchor == "first-launch" and not asked and not find):
            st.markdown(text)
if not hits:
    st.caption("Nothing found. Ask the Professor under \"How does the app work?\".")
