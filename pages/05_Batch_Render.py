"""
Batch Render — queue and render all lectures with progress bar.
Filter/sort by course, difficulty, date. Visual effects applied automatically.
"""

import json
import sys
import threading
import time
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.database import get_all_courses, get_modules, get_lectures, get_setting, save_setting
from core.ui_mode import require_ui_mode
from ui.progress_ux import ETAProgressTracker
from ui.theme import inject_theme, gf_header, section_divider, play_sfx, help_button

inject_theme()
require_ui_mode(("builder", "operator"), "Batch Render")
gf_header("Batch Render", "Queue lectures for rendering with visual effects applied automatically.")
help_button("batch-render")

EXPORT_DIR = ROOT / "exports"

# ─── Collect all lectures ─────────────────────────────────────────────────────
courses = get_all_courses()
if not courses:
    st.warning("No courses loaded.")
    st.stop()

all_lectures = []
course_map: dict[str, str] = {}  # course_id -> title
for course in courses:
    course_map[str(course["id"])] = course["title"]
    for module in get_modules(course["id"]):
        for lec in get_lectures(module["id"]):
            lec_data = json.loads(lec.get("data") or "{}")
            all_lectures.append({
                "course_id": str(course["id"]),
                "course_title": course["title"],
                "module_id": str(module["id"]),
                "module_title": module["title"],
                "difficulty": lec_data.get("difficulty_level", ""),
                "created_at": lec.get("created_at", ""),
                "lecture": lec,
            })

if not all_lectures:
    st.info("No lectures found.")
    st.stop()

# ─── Filter & Sort Controls ──────────────────────────────────────────────────
section_divider("Filter & Sort")
f1, f2, f3 = st.columns(3)
with f1:
    course_options = ["All Courses"] + sorted(set(course_map.values()))
    filter_course = st.selectbox("Course", course_options)
with f2:
    diff_options = ["All Levels", "K-5", "6-8", "9-12", "Freshman", "Sophomore",
                    "Junior", "Senior", "Masters", "Doctoral"]
    filter_diff = st.selectbox("Difficulty", diff_options)
with f3:
    sort_by = st.selectbox("Sort by", ["Course → Module → Lecture", "Newest First", "Oldest First"])

# Apply filters
filtered = all_lectures[:]
if filter_course != "All Courses":
    filtered = [l for l in filtered if l["course_title"] == filter_course]
if filter_diff != "All Levels":
    filtered = [l for l in filtered if l["difficulty"] == filter_diff]

# Apply sort
if sort_by == "Newest First":
    filtered.sort(key=lambda x: x.get("created_at", ""), reverse=True)
elif sort_by == "Oldest First":
    filtered.sort(key=lambda x: x.get("created_at", ""))

section_divider("Select Lectures to Render")
st.markdown(
    f"<span style='color:#a0a0c0;font-family:monospace;font-size:0.82rem;'>"
    f"{len(filtered)} lectures match filters ({len(all_lectures)} total). "
    f"Select those to render, then start the queue.</span>",
    unsafe_allow_html=True,
)

select_all = st.checkbox("Select all lectures", value=True)
selected_ids = set()
for item in filtered:
    lec = item["lecture"]
    label = f"{item['course_title']} / {item['module_title']} / {lec['title']}"
    checked = st.checkbox(label, value=select_all, key=f"sel_{lec['id']}")
    if checked:
        selected_ids.add(lec["id"])

section_divider("Render Queue")
help_button("batch-render")
render_provider = get_setting("render_provider", "local")
provider_labels = {
    "local": "Built-in PIL Renderer",
    "comfyui": "ComfyUI (Local Diffusion)",
    "free_cloud_mix": "Free Cloud Mix (auto-cycle)",
    "custom_api": "Custom API",
}
st.markdown(
    f"<span style='font-family:monospace;color:#606080;font-size:0.8rem;'>"
    f"Render backend: {provider_labels.get(render_provider, render_provider)}</span>",
    unsafe_allow_html=True,
)

# Show diffusion provider status for AI backgrounds — always
try:
    from media.diffusion.free_tier_cycler import get_all_providers
    active_providers = get_all_providers()
    available = [p for p in active_providers if p["available"]]
    total_remaining = sum(
        (p["remaining"] or 0) for p in available if p["remaining"] is not None
    )
    unlimited = any(p["remaining"] is None and p["available"] for p in active_providers)

    if not available:
        st.markdown(
            "<div style='font-family:monospace;font-size:0.82rem;padding:4px 10px;"
            "border-left:3px solid #e04040;color:#e04040;'>AI Backgrounds: "
            "No providers available — videos will use gradient backgrounds. "
            "Set up free providers in Library > Media Sources.</div>",
            unsafe_allow_html=True,
        )
    elif unlimited:
        st.markdown(
            f"<div style='font-family:monospace;font-size:0.82rem;padding:4px 10px;"
            f"border-left:3px solid #40dc80;color:#40dc80;'>AI Backgrounds: "
            f"{len(available)} providers active (includes unlimited local)</div>",
            unsafe_allow_html=True,
        )
    else:
        color = "#40dc80" if total_remaining > 10 else "#ff8c00"
        st.markdown(
            f"<div style='font-family:monospace;font-size:0.82rem;padding:4px 10px;"
            f"border-left:3px solid {color};color:{color};'>AI Backgrounds: "
            f"{len(available)} providers, ~{total_remaining} images remaining today</div>",
            unsafe_allow_html=True,
        )

    # Show per-provider breakdown
    with st.expander("Provider Details", expanded=False):
        for p in active_providers:
            status_icon = "✅" if p["available"] else "❌"
            remaining_str = f"{p['remaining']}" if p["remaining"] is not None else "unlimited"
            st.caption(f"{status_icon} {p['name']}: {p['used_today']} used / {remaining_str} remaining")
except Exception:
    pass

queue = [item for item in filtered if item["lecture"]["id"] in selected_ids]

# ─── LLM Enrichment option ────────────────────────────────────────────────────
enrich_before = st.checkbox(
    "Enrich narration with LLM before rendering (recommended for first render)",
    value=False,
    help="Uses the configured LLM to rewrite generic narration into real educational scripts before rendering.",
)

# size and frame rate are the University's video options (below); this page used to render everything at 960x540, 15 frames
fps = int(get_setting("video_fps", "24"))
res_w, res_h = int(get_setting("video_width", "1280")), int(get_setting("video_height", "720"))
st.caption(f"Videos are made at {res_w}x{res_h}, {fps} frames a second. Change this under Visual Effects below.")

START_KEY = "batch_start"

# Thread-safe shared state for the background render thread.
# st.session_state is NOT safe to write from non-main threads.
if "_render_shared" not in st.session_state:
    st.session_state["_render_shared"] = {"progress": 0, "log": [], "state": "idle", "abort": False}
_shared = st.session_state["_render_shared"]

def do_batch_render(queue_snapshot, fps, res_w, res_h, do_enrich=False):
    from media.video.encoder import render_lecture
    log = []
    tracker = ETAProgressTracker(len(queue_snapshot))

    for idx, item in enumerate(queue_snapshot):
        # Check abort flag
        if _shared.get("abort"):
            log.append("[ABORT] Render aborted by user.")
            break

        lec_row = item["lecture"]
        lec_data = json.loads(lec_row["data"] or "{}")
        lec_data.setdefault("lecture_id", lec_row["id"])
        lec_data.setdefault("title", lec_row["title"])
        lec_data.setdefault("course_id", item["course_id"])
        lec_data.setdefault("course_title", item["course_title"])
        lec_data.setdefault("module_id", item["module_id"])
        lec_data.setdefault("module_title", item["module_title"])

        # LLM enrichment pass
        if do_enrich:
            try:
                from llm.providers import simple_complete, cfg_from_settings

                cfg = cfg_from_settings()
                recipe = lec_data.get("video_recipe", {})
                scenes = recipe.get("scene_blocks", [])
                for si, scene in enumerate(scenes):
                    dur = scene.get("duration_s", 60)
                    word_target = int(dur * 2.5)
                    prompt = (
                        f"Write a {word_target}-word narration script for an educational video.\n"
                        f"Course: {item['course_title']}\nLecture: {lec_row['title']}\n"
                        f"Scene {si+1}/{len(scenes)}\nDuration: {dur}s\n"
                        f"Topic context: {scene.get('narration_prompt', '')}\n"
                        f"Learning objectives: {', '.join(lec_data.get('learning_objectives', []))}\n"
                        f"Core terms: {', '.join(lec_data.get('core_terms', []))}\n\n"
                        f"ACTUALLY TEACH the subject. Give examples, define terms, explain step by step. "
                        f"Do NOT use markdown, bullet points, headers, bold, or any formatting. "
                        f"Do NOT include praise like 'good job' or 'well done'. "
                        f"Output ONLY plain narration text."
                    )
                    result = simple_complete(cfg, prompt)
                    if result and len(result.split()) > 20:
                        scene["narration_prompt"] = result.strip()
                lec_data["video_recipe"]["scene_blocks"] = scenes
                from core.database import update_lecture_data
                update_lecture_data(lec_row["id"], lec_data)
                log.append(f"[LLM] {lec_row['title']}: narration enriched")
            except Exception as e:
                log.append(f"[LLM-ERR] {lec_row['title']}: {e}")

        try:
            render_lecture(lec_data, EXPORT_DIR, fps=fps, width=res_w, height=res_h)
            log.append(f"[OK]  {lec_row['title']}")
        except Exception as e:
            log.append(f"[ERR] {lec_row['title']}: {e}")
        tracker.tick()
        _shared["progress"] = tracker.fraction
        _shared["eta"] = tracker.status_line()
        _shared["log"] = log[:]
    _shared["state"] = "done"
    _shared["log"] = log

if _shared["state"] == "idle":
    if st.button(f"Start Batch Render ({len(queue)} lectures)", use_container_width=True, type="primary"):
        if not queue:
            st.warning("Select at least one lecture.")
        else:
            _shared["state"] = "running"
            _shared["log"] = []
            _shared["progress"] = 0
            _shared["eta"] = ""
            _shared["abort"] = False
            t = threading.Thread(target=do_batch_render, args=(queue, fps, res_w, res_h, enrich_before), daemon=True)
            t.start()
            play_sfx("collect")
            st.rerun()

if _shared["state"] == "running":
    prog = _shared["progress"]
    st.progress(prog, text=f"Rendering: {_shared.get('eta') or 'the first lecture'}")
    log_text = "\n".join(_shared["log"][-20:])
    if log_text:
        st.code(log_text, language="bash")
    if _shared.get("abort"):
        st.caption("Stopping after the lecture that is being made now.")
    elif st.button("Stop after this lecture", type="secondary"):
        _shared["abort"] = True  # the thread ends by itself: starting a second one meanwhile would render the same files twice
        st.rerun()
    time.sleep(1)
    st.rerun()

if _shared["state"] == "done":
    play_sfx("level_up")
    st.success("Batch render complete.")
    log_text = "\n".join(_shared["log"])
    st.code(log_text, language="bash")
    if st.button("Reset", use_container_width=True):
        _shared["state"] = "idle"
        _shared["log"] = []
        _shared["progress"] = 0
        _shared["abort"] = False
        st.rerun()

# ─── Visual Effects (applied automatically) ──────────────────────────────────
section_divider("Visual Effects (Auto-Applied)")
st.markdown(
    "<span style='color:#a0a0c0;font-family:monospace;font-size:0.82rem;'>"
    "These effects are applied automatically during rendering. No extra export step needed.</span>",
    unsafe_allow_html=True,
)

from ui.video_options import render_video_options

render_video_options("batch")


# ─── 24/7 Continuous Enrichment ───────────────────────────────────────────────
section_divider("24/7 Continuous Enrichment")
help_button("continuous-enrichment")
st.markdown(
    "<span style='color:#a0a0c0;font-family:monospace;font-size:0.82rem;'>"
    "Automatically enriches lectures, decomposes courses, generates jargon courses, "
    "and advances education levels in a continuous loop.</span>",
    unsafe_allow_html=True,
)

if "ce_running" not in st.session_state:
    st.session_state["ce_running"] = False
    st.session_state["ce_progress"] = None

# Course selector
ce_course_opts = {"All Courses": []}
for c in courses:
    ce_course_opts[c["title"]] = [str(c["id"])]
ce_selected_label = st.selectbox("Target Course", list(ce_course_opts.keys()), key="ce_course")
ce_target_ids = ce_course_opts[ce_selected_label]

# Settings
ce_c1, ce_c2 = st.columns(2)
with ce_c1:
    ce_enrich_before_decompose = st.number_input("Enrichments before decompose", 1, 20, 3, key="ce_ebd")
    ce_jargon_per_cycle = st.number_input("Jargon courses per cycle", 0, 5, 1, key="ce_jpc")
with ce_c2:
    ce_decomp_before_level = st.number_input("Decompositions before level advance", 1, 10, 2, key="ce_dbl")
    ce_rate_limit = st.number_input("Seconds between LLM calls", 1.0, 30.0, 2.0, step=1.0, key="ce_rl")
ce_auto_render = st.checkbox("Auto-render after each cycle", value=False, key="ce_ar")

def _ce_stop_flag():
    return not st.session_state.get("ce_running", False)

def _ce_progress_cb(progress):
    st.session_state["ce_progress"] = progress

def _ce_thread(config):
    from core.continuous_engine import run_continuous
    run_continuous(config, _ce_stop_flag, _ce_progress_cb)

if not st.session_state["ce_running"]:
    if st.button("Start Continuous Enrichment", type="primary", use_container_width=True, key="ce_start"):
        from core.continuous_engine import ContinuousConfig
        cfg = ContinuousConfig(
            jargon_per_cycle=ce_jargon_per_cycle,
            enrichments_before_decompose=ce_enrich_before_decompose,
            decompositions_before_level_advance=ce_decomp_before_level,
            auto_render=ce_auto_render,
            rate_limit_s=ce_rate_limit,
            target_course_ids=ce_target_ids,
        )
        st.session_state["ce_running"] = True
        st.session_state["ce_progress"] = None
        t = threading.Thread(target=_ce_thread, args=(cfg,), daemon=True)
        t.start()
        play_sfx("collect")
        st.rerun()
else:
    if st.button("Stop Continuous Enrichment", type="secondary", use_container_width=True, key="ce_stop"):
        st.session_state["ce_running"] = False
        st.rerun()

# Show live progress
_cep = st.session_state.get("ce_progress")
if _cep:
    st.markdown(
        f"<div style='font-family:monospace;font-size:0.82rem;padding:6px 10px;"
        f"border-left:3px solid #40dc80;color:#b0b0d0;'>"
        f"Cycle {_cep.cycle} | {_cep.current_action}<br>"
        f"Enrichments: {_cep.total_enrichments} | Decompositions: {_cep.total_decompositions} | "
        f"Jargon: {_cep.total_jargon} | Level Advances: {_cep.level_advances}</div>",
        unsafe_allow_html=True,
    )
    if _cep.errors:
        with st.expander(f"Errors ({len(_cep.errors)})", expanded=False):
            st.code("\n".join(_cep.errors[-20:]), language="bash")
    if st.session_state["ce_running"]:
        time.sleep(2)
        st.rerun()

# ─── Already rendered files ───────────────────────────────────────────────────
section_divider("Rendered Files")
video_files = sorted(EXPORT_DIR.glob("*.mp4"))
if video_files:
    for vf in video_files[-30:]:
        size_mb = vf.stat().st_size / (1024 * 1024)
        st.markdown(
            f"<span style='font-family:monospace;color:#606080;font-size:0.82rem;'>"
            f"  {vf.name}  —  {size_mb:.1f} MB</span>",
            unsafe_allow_html=True,
        )
else:
    st.info("No videos rendered yet.")

# ─── Professor AI (inline) ───────────────────────────────────────────────────
section_divider("Professor AI")
st.caption("Ask the Professor about rendering, enrichment, or course content before starting a batch.")
_br_prof_q = st.text_input(
    "Question for Professor", key="br_prof_q",
    placeholder="E.g. 'Should I enrich narration before rendering?' or 'What resolution is best?'",
)
if _br_prof_q and st.button("Ask Professor", key="br_prof_go"):
    from llm.providers import simple_complete, cfg_from_settings

    _br_cfg = cfg_from_settings()
    _br_prompt = (
        f"You are a university professor helping a student with batch video rendering.\n"
        f"The student has {len(all_lectures)} lectures queued. They asked:\n{_br_prof_q}\n\n"
        f"Answer concisely. Do NOT use markdown formatting."
    )
    try:
        with st.spinner("Professor is thinking..."):
            _br_answer = simple_complete(_br_cfg, _br_prompt)
        st.info(_br_answer)
    except Exception as _br_exc:
        st.error(f"Professor offline: {_br_exc}")
