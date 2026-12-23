"""Scene editor: what is said and shown in a lecture's video, scene by scene, with undo."""

import json
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from academics import load, reader
from core.clip_manager_headless import ClipManagerHeadless
from core.database import get_all_courses, update_lecture_data
from ui.course_views import pick_lecture, video_choice
from ui.study_views import data_of
from ui.theme import gf_header, help_button, inject_theme

inject_theme()
gf_header("Scene editor", "Change what is said and shown in a video, then make it again. Only the changed scenes are drawn anew.")
help_button("reordering-scenes")

if not get_all_courses():
    st.info("There is no course yet. Make one in the Course Studio or add one under All courses.")
    st.stop()
course, row = pick_lecture("edit")
if not row:
    st.info("This course has no lectures yet.")
    st.stop()
lec = data_of(row)
saved = load.scenes_of(lec)
if not saved:
    st.info("This lecture has no video scenes yet. The Course Studio writes them.")
    st.stop()

key = f"scenes_{row['id']}"
if key not in st.session_state or st.session_state.get(key + "_from") != json.dumps(saved):  # changed elsewhere, for example by the Course Studio
    st.session_state[key] = ClipManagerHeadless()
    st.session_state[key].load(saved)
    st.session_state[key + "_from"] = json.dumps(saved)
mgr: ClipManagerHeadless = st.session_state[key]

a, b, c, d = st.columns(4)
if a.button("Undo", disabled=not mgr.can_undo, use_container_width=True):
    mgr.undo()
    st.rerun()
if b.button("Redo", disabled=not mgr.can_redo, use_container_width=True):
    mgr.redo()
    st.rerun()
if c.button("Back to the saved scenes", disabled=mgr.clips == saved, use_container_width=True):
    mgr.replace(saved)
    st.rerun()
if d.button("Let the Professor improve it", use_container_width=True, help="Suggests an order, headings and scenes to drop. You can undo it."):
    try:
        from llm.providers import cfg_from_settings
        from llm.video_editing_agent import VideoEditingAgent, apply_suggestions
        with st.spinner("The Professor reads the scenes..."):
            idea = VideoEditingAgent(cfg_from_settings()).analyze_scenes(mgr.clips, row["title"], course["title"])
        changed, did = apply_suggestions(mgr.clips, idea)
        if any(did.values()):
            mgr.replace(changed)
        st.session_state[key + "_note"] = f"{did['headings']} headings, {did['dropped']} scenes dropped, order {'changed' if did['reordered'] else 'kept'}. {idea.get('reasoning') or ''}"
        st.rerun()
    except Exception as e:  # noqa: BLE001  shown to the student
        st.error(f"The Professor could not edit this: {e}")
if st.session_state.get(key + "_note"):
    st.info(st.session_state.pop(key + "_note"))

n = len(mgr.clips)
page_size = 8
pages = (n + page_size - 1) // page_size
at = st.selectbox("Scenes", range(pages), format_func=lambda p: f"{p * page_size + 1} to {min(n, (p + 1) * page_size)} of {n}", key=f"{key}_page") if pages > 1 else 0


def to_text(screen: dict) -> str:
    return "\n".join(map(str, screen.get("points") or []))


for i in range(at * page_size, min(n, (at + 1) * page_size)):
    scene = mgr.clips[i]
    k = f"{row['id']}_{mgr.revision}_{i}"
    screen = scene.get("on_screen") if isinstance(scene.get("on_screen"), dict) else {}
    with st.container(border=True):
        left, right = st.columns([3, 2])
        with left:
            say = st.text_area(f"Scene {i + 1}: what is said", scene.get("narration_prompt", ""), height=150, key=f"say_{k}")
            if say != scene.get("narration_prompt", ""):
                mgr.update(i, narration_prompt=say)
            st.caption(f"about {load.words(say) / 2.5:.0f} seconds")
        with right:
            head = st.text_input("Heading on the slide", screen.get("heading", ""), key=f"head_{k}", placeholder="made from the words when empty")
            new = {**screen, "heading": head}
            if (screen.get("layout") or "points") in ("points", "steps", "recap"):
                pts = st.text_area("Points on the slide, one per line", to_text(screen), height=90, key=f"pts_{k}")
                if pts != to_text(screen):
                    new["points"] = [p.strip() for p in pts.splitlines() if p.strip()]
            else:
                st.html(reader.screen_html(screen))
            if new != {**screen, "heading": screen.get("heading", "")}:
                mgr.update(i, on_screen={"layout": "points", **new})
            hold = st.number_input("Show it at least (seconds, 0 = as long as the words)", 0, 600, int(scene.get("duration_override_s") or 0), key=f"dur_{k}")
            if hold != int(scene.get("duration_override_s") or 0):
                mgr.update(i, duration_override_s=hold)
        a, b, c, d = st.columns(4)
        if a.button("Up", key=f"up_{k}", disabled=i == 0, use_container_width=True):
            mgr.move(i, i - 1)
            st.rerun()
        if b.button("Down", key=f"dn_{k}", disabled=i == n - 1, use_container_width=True):
            mgr.move(i, i + 1)
            st.rerun()
        if c.button("Add one after it", key=f"add_{k}", use_container_width=True):
            used = {str(s.get("block_id")) for s in mgr.clips}
            mgr.add({"block_id": next(x for x in (f"N{j}" for j in range(1, 9999)) if x not in used), "narration_prompt": "", "on_screen": {"layout": "points", "heading": "", "points": []}}, i + 1)
            st.rerun()
        if d.button("Remove", key=f"del_{k}", disabled=n < 2, use_container_width=True):
            mgr.remove(i)
            st.rerun()

changed = [s for s in mgr.clips if str(s.get("narration_prompt") or "").strip()]  # a new scene without words says nothing yet
a, b = st.columns(2)
if a.button("Save", type="primary", use_container_width=True, disabled=changed == saved):
    update_lecture_data(row["id"], {**lec, "video_recipe": {**(lec.get("video_recipe") or {}), "scene_blocks": changed}})
    st.session_state[key + "_note"] = "Saved. The next video of this lecture uses these scenes."
    st.rerun()
b.download_button("Download the lecture (JSON)", json.dumps({**lec, "video_recipe": {**(lec.get("video_recipe") or {}), "scene_blocks": changed}}, indent=2, ensure_ascii=False), file_name=f"{row['id']}.json", mime="application/json", use_container_width=True)

st.subheader("Make the video")
if changed != saved:
    st.warning("Save first: the video is made from the saved scenes.")
video_choice(course["id"], row["id"])
