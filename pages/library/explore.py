"""Finding a course."""
from __future__ import annotations

import streamlit as st

from pages.library.services import course_index, matches_query, progress_of_all
from ui.course_views import builtin_library, go_study

AT_ONCE = 25


def render_explore_tab(roots: list[dict], children: dict[str, list[dict]]) -> None:
    every = [i["course"] for i in course_index(roots, children)]
    if not every:
        st.info("No courses yet.")
        if st.button("Plan a course", type="primary"):
            st.switch_page("pages/22_Course_Studio.py")
        builtin_library()
        return
    have = progress_of_all()
    a, b = st.columns([3, 1])
    query = a.text_input("Find", placeholder="title, code or topic", key="lib_find")
    want = b.selectbox("Show", ["All", "Not begun", "Begun", "Finished"], key="lib_show")

    def state(c: dict) -> str:
        p = have.get(c["id"], {"lectures": 0, "done": 0})
        return "Finished" if p["lectures"] and p["done"] >= p["lectures"] else "Begun" if p["done"] else "Not begun"
    hits = [c for c in every if matches_query(c, query) and (want == "All" or state(c) == want)]
    st.caption(f"{len(hits)} of {len(every)} courses")
    n = st.session_state.get("lib_more", AT_ONCE)
    for c in hits[:n]:
        p = have.get(c["id"], {"lectures": 0, "done": 0})
        with st.container(border=True):
            x, y, z = st.columns([5, 1, 1], vertical_alignment="center")
            x.markdown(f"**{c['title']}**  \n{p['done']} of {p['lectures']} lectures, {c.get('credits') or 0:g} credits")
            if c.get("description"):
                x.caption(str(c["description"])[:260])
            if y.button("Study", key=f"lib_study_{c['id']}", use_container_width=True, type="primary", disabled=not p["lectures"]):
                go_study(c["id"])
            if z.button("Open", key=f"lib_open_{c['id']}", use_container_width=True, help="Read, check, expand, companion courses, videos"):
                st.session_state["studio_course"] = c["id"]
                st.switch_page("pages/22_Course_Studio.py")
    if len(hits) > n and st.button("Show more"):
        st.session_state["lib_more"] = n + AT_ONCE
        st.rerun()
