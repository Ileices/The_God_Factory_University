"""Course Studio: plan a course, approve its syllabus, follow the writing, and change or enlarge any part of it."""

import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import course_desk as desk  # noqa: E402
from ui.course_views import course_names, course_tools, following, syllabus_editor  # noqa: E402
from ui.theme import gf_header, help_button, inject_theme  # noqa: E402

inject_theme()
gf_header("Course Studio", "Say what you want to learn. You get a syllabus first; the course is written when you agree to it.")
help_button("course-studio")

if st.session_state.get("studio_said"):  # a message written before st.rerun() would be lost
    kind, text = st.session_state.pop("studio_said")
    getattr(st, kind)(text)
FORM = desk.form()


def say(text: str, kind: str = "success") -> None:
    st.session_state["studio_said"] = (kind, text)


def answers() -> dict:
    return {f["field"]: st.session_state.get(f"plan_{f['field']}") for f in FORM["fields"]}


def recommend() -> None:
    """Runs before the page is drawn again, so it may fill the fields."""
    try:
        r = desk.recommend({k: v for k, v in answers().items() if v not in (None, "")})
    except Exception as e:  # noqa: BLE001
        return say(str(e), "error")
    for f in FORM["fields"]:
        v = r["form"].get(f["field"])
        if v not in (None, ""):
            st.session_state[f"plan_{f['field']}"] = int(v) if f["kind"] == "number" else v
    st.session_state["plan_why"] = r["why"]


def field(f: dict) -> None:
    key, label, tip = f"plan_{f['field']}", f["label"], f.get("help")
    if f["kind"] == "choice":
        names = dict(f["options"])
        st.selectbox(label, list(names), index=None, format_func=names.get, key=key, help=tip, placeholder=f"Recommended: {names.get(FORM['defaults'][f['field']], '')}")
    elif f["kind"] == "number":
        st.number_input(label, 0, 60, value=None, key=key, help=tip, placeholder=f"Recommended: {FORM['defaults'][f['field']]}")
    elif f["kind"] == "long":
        st.text_area(label, key=key, help=tip, height=80)
    else:
        st.text_input(label, key=key, help=tip)
    why = (st.session_state.get("plan_why") or {}).get(f["field"])
    if why:
        st.caption(f"Why: {why}")


def sources() -> list[dict]:
    out = []
    for up in st.session_state.get("plan_files") or []:
        if up.name.lower().endswith(".pdf"):
            try:
                from pypdf import PdfReader
                text = "\n\n".join(p.extract_text() or "" for p in PdfReader(up).pages)
            except ImportError:
                st.warning(f"{up.name}: reading PDF files needs the package pypdf (pip install pypdf). It was left out.")
                continue
        else:
            text = up.getvalue().decode("utf-8", errors="replace")
        out.append({"title": up.name, "text": text[:400_000]})
    if str(st.session_state.get("plan_notes") or "").strip():
        out.append({"title": "My notes", "text": st.session_state["plan_notes"]})
    return out


def create(auto: bool) -> None:
    try:
        s = desk.plan_course(answers(), fill=True, auto=auto, videos=bool(st.session_state.get("plan_videos")), sources=sources())
    except desk.DeskError as e:
        return say(str(e), "warning")
    st.session_state["studio_course"] = s["course_id"]
    st.session_state.pop("plan_why", None)
    say("The course is being planned. Below you can watch it." if not auto else "The course is being planned and written. Finished lectures appear under Lectures one by one.")


tab_plan, tab_mine, tab_syllabi = st.tabs(["Plan a new course", "My courses", "My syllabi"])

with tab_plan:
    first, *rest = FORM["fields"]
    field(first)
    main, more = [f for f in rest if f["field"] in ("goal", "level", "size", "hours_per_week", "know", "approach")], [f for f in rest if f["field"] in ("interests", "must_include", "leave_out", "language")]
    left, right = st.columns(2)
    for i, f in enumerate(main):
        with (left, right)[i % 2]:
            field(f)
    with st.expander("More wishes, and your own material"):
        for f in more:
            field(f)
        st.file_uploader("Notes, assignments or a book chapter the course should be based on", type=["txt", "md", "csv", "pdf"], accept_multiple_files=True, key="plan_files")
        st.text_area("Or paste the material here", key="plan_notes", height=120)
    p = desk.estimate(answers())
    h = p["hours"]
    st.info(f"**{p['size_label']}**: {p['lectures']} lectures in {p['modules']} modules, about {h['total']:g} hours of study "
            f"({h['class']:g} in class, {h['reading']:g} reading, {h['homework']:g} homework, {h['project']:g} project, {h['exams']:g} exams), {p['weeks']} week{'s' if p['weeks'] != 1 else ''}. "
            + (f"Worth {p['credits']:g} credit{'s' if p['credits'] != 1 else ''} when everything is written. " if p["credits"] else "Too short for a full credit; it counts with what it is worth. ")
            + (f"Writing it takes {p['writing_time']} with your model." if p["writing_time"] else ""))
    st.checkbox("Also make the videos when the course is written", key="plan_videos")
    ready = bool(str(st.session_state.get("plan_topic") or "").strip())
    a, b, c = st.columns(3)
    a.button("Fill in the rest for me", on_click=recommend, disabled=not ready, use_container_width=True, help="The Professor recommends a value for everything you left empty. You can change it.")
    b.button("Plan it, I check the syllabus", on_click=create, args=(False,), disabled=not ready, use_container_width=True, type="primary")
    c.button("Skip the plan, just write it", on_click=create, args=(True,), disabled=not ready, use_container_width=True, help="What you left empty is decided for you and the course is written at once.")
    if not ready:
        st.caption("Only the first question needs an answer.")

with tab_mine:
    mine = desk.courses()
    if not mine:
        st.info("No courses yet. Plan one, or import one under All courses.")
    else:
        ids = [c["course_id"] for c in mine]
        by = {c["course_id"]: c for c in mine}
        titles = course_names(mine)
        if st.session_state.get("studio_course") not in ids:
            st.session_state["studio_course"] = next((c["course_id"] for c in mine if c["working"] or c["needs_approval"]), ids[0])
        cid = st.selectbox("Course", ids, key="studio_course", format_func=lambda i: f"{by[i]['subject']}: {titles[i]}" + ("  (being written)" if by[i]["working"] else "  (syllabus waits for you)" if by[i]["needs_approval"] else ""))
        following(cid)
        if by[cid]["needs_approval"]:
            syllabus_editor(cid, say)
        else:
            course_tools(cid, say)

with tab_syllabi:
    rows = desk.syllabi()
    st.caption("Your syllabi are files on this computer, in the folder data/syllabi, sorted by subject. index.html there lists them all.")
    subject = None
    for s in rows:
        if s["subject"] != subject:
            subject = s["subject"]
            st.subheader(subject)
        with st.expander(f"{s['title']} ({s['level']})"):
            f = Path(s["file"])
            st.markdown(f.with_suffix(".md").read_text(encoding="utf-8"))
            st.download_button("Download to print", f.read_bytes(), file_name=f.name, mime="text/html", key=f"syl_{s['course_id']}")
    if not rows:
        st.info("A syllabus appears here as soon as a course is planned.")
