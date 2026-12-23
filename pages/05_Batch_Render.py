"""Videos: make them for a lecture, a module or a course, watch the queue, and find the finished ones."""

import json
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import course_desk as desk
from core.database import get_all_courses, get_modules
from core.paths import EXPORTS
from ui.course_views import course_names, lectures_of, render_queue
from ui.theme import gf_header, help_button, inject_theme, section_divider
from ui.video_options import render_video_options, show_video

inject_theme()
gf_header("Videos", "Make the videos of your lectures. The queue goes on when you leave this page.")
help_button("batch-render")

courses = {c["id"]: c for c in get_all_courses()}
if not courses:
    st.info("There is no course yet. Make one in the Course Studio or add one under All courses.")
    st.stop()

KINDS = {"storyboard": "Storyboard: all slides of a lecture on one picture. Takes a second or two; look at it first.",
         "draft": "Draft: a small video, to hear and see it quickly.",
         "": "Final video: full size, with the good voice."}
titles = course_names(list(courses.values()))
cid = st.selectbox("Course", list(courses), format_func=titles.get, key="vid_course")
rows = lectures_of(cid)
made = {x["id"]: next(iter((EXPORTS / cid).glob(f"*/{x['id']}_full.mp4")), None) for x in rows}
parts = {"course": f"The whole course ({len(rows)} lectures)", "missing": f"Only the lectures without a video ({sum(v is None for v in made.values())})"}
parts.update({m["id"]: f"Module: {m['title']}" for m in get_modules(cid)})
parts["some"] = "Lectures I choose"
what = st.selectbox("What", list(parts), format_func=parts.get, key="vid_what")
chosen = st.multiselect("Which lectures", [x["id"] for x in rows], format_func={x["id"]: x["title"] for x in rows}.get, key="vid_some") if what == "some" else []
kind = st.radio("How", list(KINDS), format_func=KINDS.get, key="vid_kind")

with st.expander("How videos look and sound"):
    render_video_options("videos")

targets = chosen if what == "some" else [i for i, v in made.items() if v is None] if what == "missing" else [what]
if st.button("Make them", type="primary", use_container_width=True, disabled=not targets):
    try:
        for t in targets:
            desk.ask(cid, "render", t, quality=kind)
    except desk.DeskError as e:
        st.warning(str(e))

section_divider("Queue")
render_queue()

section_divider("Finished videos")
files = sorted(EXPORTS.glob("*/*/*_full.mp4"), key=lambda f: -f.stat().st_mtime)
if not files:
    st.caption("None yet.")
else:
    def name(f: Path) -> str:
        try:
            title = json.loads(f.with_name(f.name.replace("_full.mp4", "_render.json")).read_text(encoding="utf-8")).get("title")
        except (OSError, ValueError):
            title = ""
        return f"{courses.get(f.parent.parent.name, {}).get('title', f.parent.parent.name)}: {title or f.stem} ({f.stat().st_size / 1e6:.0f} MB)"
    names = {str(f): name(f) for f in files[:200]}
    pick = st.selectbox(f"{len(files)} videos, newest first", list(names), format_func=names.get, key="vid_pick")
    show_video(Path(pick))
    st.caption(f"The file: {pick}")
