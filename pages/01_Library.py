"""All courses: find one, see how they belong together, import, manage, and set up pictures and voices."""
from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.database import get_all_courses
from pages.library.build import render_build_tab
from pages.library.explore import render_explore_tab
from pages.library.map_view import render_course_map
from pages.library.media_setup import render_media_sources_tab
from pages.library.services import course_index, split_root_courses
from ui.theme import gf_header, help_button, inject_theme

inject_theme()
gf_header("All courses", "Find a course, import one, or see how courses build on each other.")
help_button("browsing-courses")
for key in ("home_said", "library_said"):
    if st.session_state.get(key):
        st.success(st.session_state.pop(key))

roots, children = split_root_courses(get_all_courses())
tab_find, tab_map, tab_import, tab_media = st.tabs(["Courses", "How they belong together", "Import and manage", "Pictures and voices"])
with tab_find:
    render_explore_tab(roots, children)
with tab_map:
    render_course_map(roots, children)
with tab_import:
    render_build_tab(course_index(roots, children))
with tab_media:
    render_media_sources_tab()
