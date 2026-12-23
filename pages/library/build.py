"""Importing courses from JSON, and what can be done with a course as a whole."""
from __future__ import annotations

import streamlit as st

from core.database import BLOOMS_LEVELS, bulk_import_json, course_credit_hours, delete_course, get_assessment_hours, get_competency_profile
from ui.course_views import builtin_library, course_names


def _import() -> None:
    st.markdown("**Import a course.** From a JSON file or text: one course, a list, or one object per line.")
    up = st.file_uploader("JSON files", type=["json", "jsonl", "txt"], accept_multiple_files=True, key="imp_files")
    raw = st.text_area("or paste it", height=140, key="imp_text", placeholder='{"course_id": "...", "title": "...", "modules": [...]}')
    texts = [(f.name, f.getvalue().decode("utf-8-sig", errors="replace")) for f in up or []] + ([("the pasted text", raw)] if raw.strip() else [])
    a, b, c = st.columns(3)
    look = a.button("Look at it first", use_container_width=True, disabled=not texts)
    check = b.button("Check only", use_container_width=True, disabled=not texts)
    go = c.button("Import", type="primary", use_container_width=True, disabled=not texts)
    if look:
        from academics import reader
        for name, t in texts:
            try:
                with st.expander(name, expanded=True):
                    st.components.v1.html(reader.page(t, name)["html"], height=600, scrolling=True)
            except ValueError as e:
                st.error(f"{name} is not valid JSON: {e}")
    if check or go:
        for name, t in texts:
            n, errors = bulk_import_json(t.strip(), validate_only=check)
            if n:
                st.success(f"{name}: {n} {'would be' if check else 'were'} imported.")
            for e in errors[:12]:
                st.error(f"{name}: {e}")
            if not n and not errors:
                st.warning(f"{name}: nothing in it looks like a course.")
        if go:
            st.caption("Credits and lengths are measured from what a course contains, not taken from what the file claims. The Course Studio can write what is missing.")
    with st.expander("Let another AI write a course for the import"):
        st.markdown("Give the text below to any chatbot. It asks for one step at a time, because no model can write a whole course in one answer. For a course written by this University's own model use the Course Studio.")
        from academics import prompts
        st.code(prompts.GUIDE, language="markdown")
        st.download_button("Download it", prompts.GUIDE, file_name="course-writing-guide.md", mime="text/markdown")


def _manage(index: list[dict]) -> None:
    titles = course_names([i["course"] for i in index])
    names = {i["course"]["id"]: "    " * i["depth"] + titles[i["course"]["id"]] for i in index}
    if not names:
        return
    cid = st.selectbox("Course", list(names), format_func=names.get, key="manage_course")
    study, tests = course_credit_hours(cid), get_assessment_hours(cid)
    st.caption(f"You have studied {study:.1f} hours for it and spent {tests:.1f} hours on its tests and homework.")
    a, b, c = st.columns(3)
    if a.button("Open in the Course Studio", use_container_width=True, key="manage_open"):
        st.session_state["studio_course"] = cid
        st.switch_page("pages/22_Course_Studio.py")
    from core import course_desk as desk
    from academics import writing
    b.download_button("Export as JSON", writing.dumps(desk.get(cid)), file_name=f"{writing.slug(names[cid].strip(), 60)}.json", mime="application/json", use_container_width=True, key="manage_export")
    if c.button("Delete this course", use_container_width=True, key="manage_del"):
        st.session_state["confirm_delete_course"] = cid
    if st.session_state.get("confirm_delete_course") == cid:
        st.warning(f"Delete \"{names[cid].strip()}\" with its lectures and your grades in it?")
        if st.button("Yes, delete it", key="manage_del_yes"):
            delete_course(cid)
            st.session_state.pop("confirm_delete_course", None)
            st.session_state["library_said"] = "Deleted."
            st.rerun()
    profile = get_competency_profile(cid)
    if any(profile[x]["assessments"] for x in BLOOMS_LEVELS):
        st.markdown("**What your tests in it show**")
        for x in BLOOMS_LEVELS:
            if profile[x]["assessments"]:
                st.progress(min(1.0, profile[x]["pct"] / 100), text=f"{x}: {profile[x]['pct']:.0f}% in {profile[x]['assessments']} tests")


def render_build_tab(index: list[dict]) -> None:
    _import()
    st.divider()
    builtin_library()
    st.divider()
    _manage(index)
