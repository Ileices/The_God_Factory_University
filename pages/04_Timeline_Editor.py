"""
Timeline Editor — edit, order, add and remove scenes, with undo; suggestions from the Professor; render.
"""

import json
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.clip_manager_headless import ClipManagerHeadless
from core.database import get_all_courses, get_modules, get_lectures
from core.ui_mode import require_ui_mode
from media.output_paths import resolve_full_video_path
from ui.theme import inject_theme, gf_header, section_divider, play_sfx, help_button

inject_theme()
require_ui_mode(("builder", "operator"), "Timeline Editor")
gf_header("Timeline Editor", "Reorder and tune scenes before rendering.")
help_button("reordering-scenes")

EXPORT_DIR = ROOT / "exports"

courses = get_all_courses()
if not courses:
    st.warning("No courses loaded.")
    st.stop()

course_map = {f"{c['id']} — {c['title']}": c for c in courses}
selected_course = st.selectbox("Course", list(course_map.keys()))
course = course_map[selected_course]

modules = get_modules(course["id"])
if not modules:
    st.warning("No modules.")
    st.stop()

module_map = {f"{m['order_index']+1}. {m['title']}": m for m in modules}
selected_module = st.selectbox("Module", list(module_map.keys()))
module = module_map[selected_module]

lectures = get_lectures(module["id"])
if not lectures:
    st.warning("No lectures.")
    st.stop()

lec_map = {f"{l['order_index']+1}. {l['title']}": l for l in lectures}
selected_lec = st.selectbox("Lecture", list(lec_map.keys()))
lec_row = lec_map[selected_lec]
lec_data = json.loads(lec_row["data"] or "{}")
lec_data.setdefault("lecture_id", lec_row["id"])
lec_data.setdefault("title", lec_row["title"])
lec_data.setdefault("course_id", course["id"])
lec_data.setdefault("course_title", course["title"])
lec_data.setdefault("module_id", module["id"])
lec_data.setdefault("module_title", module["title"])

scenes = lec_data.get("video_recipe", {}).get("scene_blocks", [])
if not scenes:
    st.info("This lecture has no scene blocks defined.")
    st.stop()

section_divider("Scene Blocks")
help_button("reordering-scenes")
st.markdown(
    "<span style='color:#a0a0c0;font-family:monospace;font-size:0.82rem;'>"
    "Change what is said and the heading on screen, reorder scenes with the arrows, and save. "
    "A scene lasts as long as its narration; set a minimum length only to hold a slide longer (0 = automatic).</span>",
    unsafe_allow_html=True,
)

# Session state for editable scene list
state_key = f"scenes_{lec_row['id']}"
if state_key not in st.session_state:
    st.session_state[state_key] = ClipManagerHeadless()
    st.session_state[state_key].load(scenes)
mgr: ClipManagerHeadless = st.session_state[state_key]

b0, b1, b2, b3 = st.columns([1, 1, 1.4, 2])
if b0.button("Undo", disabled=not mgr.can_undo, use_container_width=True):
    mgr.undo()
    st.rerun()
if b1.button("Redo", disabled=not mgr.can_redo, use_container_width=True):
    mgr.redo()
    st.rerun()
if b2.button("Reset to original", use_container_width=True):
    mgr.replace(scenes)
    st.rerun()
if b3.button("Ask the Professor to edit", use_container_width=True, help="Suggests an order, headings and scenes to drop. You can undo it."):
    try:
        from llm.providers import cfg_from_settings
        from llm.video_editing_agent import VideoEditingAgent, apply_suggestions
        with st.spinner("The Professor reads the scenes..."):
            idea = VideoEditingAgent(cfg_from_settings()).analyze_scenes(mgr.clips, lec_data["title"], lec_data["course_title"])
        changed, did = apply_suggestions(mgr.clips, idea)
        if any(did.values()):
            mgr.replace(changed)
        st.session_state[state_key + "_note"] = (f"{did['headings']} headings, {did['dropped']} scenes dropped, order {'changed' if did['reordered'] else 'kept'}. "
                                                 + str(idea.get("reasoning") or ""))
        st.rerun()
    except Exception as e:  # noqa: BLE001 - shown to the user
        st.error(f"The Professor could not edit this: {e}")
if st.session_state.get(state_key + "_note"):
    st.info(st.session_state.pop(state_key + "_note"))

editable = mgr.clips
n = len(editable)

for i, scene in enumerate(editable):
    with st.container():
        c0, c1, c2, c3 = st.columns([0.5, 4, 2, 0.5])
        with c0:
            st.markdown(f"<span style='color:#00d4ff;font-family:monospace;font-weight:bold;font-size:1.1rem;'>{i+1}</span>", unsafe_allow_html=True)
        with c1:
            _bid = scene.get("block_id", i)
            _key = f"{lec_row['id']}_{mgr.revision}_{i}"
            _screen = scene.get("on_screen") if isinstance(scene.get("on_screen"), dict) else {}
            _head = st.text_input(f"Heading, scene {_bid}", _screen.get("heading", ""), key=f"head_{_key}",
                                  placeholder="made from the narration when empty", label_visibility="collapsed")
            if _head != _screen.get("heading", ""):
                mgr.update(i, on_screen={"layout": "points", **_screen, "heading": _head})
            _say = st.text_area(f"Narration, scene {_bid}", scene.get("narration_prompt", ""), height=90,
                                                            key=f"say_{_key}", label_visibility="collapsed")
            if _say != scene.get("narration_prompt", ""):
                mgr.update(i, narration_prompt=_say)
        with c2:
            new_dur = st.number_input(
                f"Minimum length in seconds, scene {_bid}",
                min_value=0,
                max_value=600,
                value=int(scene.get("duration_override_s") or 0),
                key=f"dur_{_key}",
                label_visibility="collapsed",
            )
            if new_dur != int(scene.get("duration_override_s") or 0):
                mgr.update(i, duration_override_s=new_dur)
            a0, a1 = st.columns(2)
            if a0.button("Add below", key=f"add_{_key}", use_container_width=True):
                used = {str(s.get("block_id")) for s in editable}
                mgr.add({"block_id": next(b for b in (f"N{k}" for k in range(1, 999)) if b not in used), "narration_prompt": "", "duration_s": 0}, i + 1)
                st.rerun()
            if a1.button("Remove", key=f"del_{_key}", disabled=n < 2, use_container_width=True):
                mgr.remove(i)
                st.rerun()
        with c3:
            btn_col = st.container()
            if i > 0:
                if btn_col.button("^", key=f"up_{_key}", help="Move up"):
                    mgr.move(i, i - 1)
                    st.rerun()
            if i < n-1:
                if btn_col.button("v", key=f"dn_{_key}", help="Move down"):
                    mgr.move(i, i + 1)
                    st.rerun()

editable = [s for s in mgr.clips if str(s.get("narration_prompt") or "").strip()]  # an empty new scene says nothing yet
if st.button("Save these scenes to the lecture", use_container_width=True, type="primary"):
    from core.database import update_lecture_data
    _saved = json.loads(lec_row.get("data") or "{}")
    _saved.setdefault("video_recipe", {})["scene_blocks"] = editable
    update_lecture_data(lec_row["id"], _saved)
    st.success("Saved. Every later render of this lecture uses these scenes.")

section_divider("Render with Edits")
help_button("exporting-timeline")
rd1, rd2 = st.columns(2)
with rd1:
    if st.button("Render Edited Timeline", use_container_width=True):
        modified_lec = dict(lec_data)
        modified_lec["video_recipe"] = dict(lec_data.get("video_recipe", {}))
        modified_lec["video_recipe"]["scene_blocks"] = editable

        with st.spinner("Rendering edited timeline..."):
            try:
                from media.video_engine import render_lecture
                outs = render_lecture(modified_lec, EXPORT_DIR, chunk_by_scene=False, suffix="_edited")
                play_sfx("success")
                st.success(f"Rendered: {outs[0].name}")
                from ui.video_options import show_video
                show_video(outs[0])
            except Exception as e:
                st.error(f"Render failed: {e}")

with rd2:
    export_btn = st.button("Export Modified JSON", use_container_width=True)
    if export_btn:
        modified_lec = dict(lec_data)
        modified_lec["video_recipe"] = dict(lec_data.get("video_recipe", {}))
        modified_lec["video_recipe"]["scene_blocks"] = editable
        raw = json.dumps(modified_lec, indent=2)
        st.download_button(
            "Download Modified Lecture JSON",
            raw,
            file_name=f"{lec_row['id']}_edited.json",
            mime="application/json",
            use_container_width=True,
        )
