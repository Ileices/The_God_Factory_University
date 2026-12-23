"""Which course belongs to which: modules made into courses, terminology, preparation, next level."""
from __future__ import annotations

import streamlit as st

from core import course_desk as desk
from pages.library.services import course_index, progress_of_all

KINDS = {"jargon": "terms", "module": "a module in depth", "bridge": "preparation", "sequel": "next level"}


def render_course_map(roots: list[dict], children: dict[str, list[dict]]) -> None:
    families = [r for r in roots if children.get(r["id"])]
    if not families:
        st.info("No course has companions yet. In the Course Studio, under Companion courses, a module can become a course of its own, and a course can get its terminology, its preparation and its next level.")
        return
    have, kind = progress_of_all(), {c["course_id"]: KINDS.get(c["kind"], "") for c in desk.courses()}
    lines = []
    for item in course_index(families, children):
        c, p = item["course"], have.get(item["course"]["id"], {"lectures": 0, "done": 0})
        what = kind.get(c["id"], "") if item["depth"] else ""
        lines.append(f"{'    ' * item['depth']}- {'**' + c['title'] + '**' if not item['depth'] else c['title']}" + (f" ({what})" if what else "") + f": {p['done']} of {p['lectures']} lectures, {c.get('credits') or 0:g} credits")
    st.markdown("\n".join(lines))
