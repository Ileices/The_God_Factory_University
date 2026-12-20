"""
20_Wizards.py -- God Factory University: Wizards Hub
Guided course creation wizards. One-click workflow for common course types.

Wizards:
  1. Quick Course Wizard      -- topic + difficulty -> course in 3 steps
  2. Textbook Wizard          -- generate linear textbook from course tree
  3. Exam Prep Wizard         -- build full exam prep package
  4. AIOSIO Training Wizard   -- generate nano training data from any topic
"""

import sys
import os
import streamlit as st

# Add parent directories to path
PAGES_DIR  = os.path.dirname(os.path.abspath(__file__))
UNIV_DIR   = os.path.dirname(PAGES_DIR)
AIOSIO_DIR = os.path.dirname(os.path.dirname(UNIV_DIR))
for p in [UNIV_DIR, AIOSIO_DIR]:
    if p not in sys.path:
        sys.path.insert(0, p)

st.set_page_config(page_title="Wizards Hub", page_icon="🧙", layout="wide")

st.title("🧙 Wizards Hub")
st.markdown(
    "Guided workflows for common tasks. Each wizard walks you step-by-step — "
    "no configuration required."
)


# ── Wizard 1: Quick Course ────────────────────────────────────────────────────

with st.expander("📚 Quick Course Wizard", expanded=True):
    st.markdown("Generate a complete course on any topic in 3 clicks.")

    col1, col2 = st.columns(2)
    with col1:
        topic = st.text_input("Topic", placeholder="e.g. Quantum Computing Basics",
                               key="wizard_topic")
        difficulty = st.selectbox("Level", ["beginner", "undergraduate", "graduate"],
                                   key="wizard_diff")
    with col2:
        do_quiz  = st.checkbox("Generate quiz questions", value=True)
        do_flash = st.checkbox("Generate flashcards",     value=True)
        do_onnx  = st.checkbox("Export as AIOSIO training data", value=False)

    if st.button("🚀 Generate Course", type="primary", key="wizard_gen",
                 disabled=not topic.strip()):
        with st.spinner(f"Generating course: {topic}..."):
            try:
                from core.auto_pipeline import PipelineConfig, run_pipeline, PRESET_CUSTOM
                cfg = PipelineConfig(
                    preset=PRESET_CUSTOM,
                    topic=topic,
                    difficulty=difficulty,
                    do_generate=True,
                    do_enrich=False,
                    do_quiz=do_quiz,
                    do_flashcards=do_flash,
                    do_render=False,
                    do_decompose=False,
                    do_jargon=False,
                )
                result = run_pipeline(cfg)
                if result.error:
                    st.error(result.error)
                else:
                    st.success(f"Course created: {', '.join(result.created_course_ids)}")
                    st.json({
                        "course_ids": result.created_course_ids,
                        "steps": result.total_steps,
                        "log": result.log,
                    })
            except ImportError:
                st.warning("University pipeline unavailable. Generating via AIOSIO bridge...")
                try:
                    from university_bridge import UniversityBridge
                    ub   = UniversityBridge()
                    text = ub.generate_course_summary(topic)
                    st.markdown(text)
                except Exception as exc:
                    st.error(f"Error: {exc}")

            if do_onnx:
                st.info("AIOSIO training data export: go to the Training page in the AIOSIO dashboard.")


# ── Wizard 2: Textbook Wizard ─────────────────────────────────────────────────

with st.expander("📖 Textbook Wizard"):
    st.markdown("Convert any course into a linear textbook document.")
    course_id = st.text_input("Course ID (from Library)", key="tb_course_id")
    fmt       = st.selectbox("Format", ["Markdown", "HTML", "Plain text"], key="tb_fmt")

    if st.button("📖 Generate Textbook", key="tb_gen", disabled=not course_id.strip()):
        with st.spinner("Generating textbook..."):
            try:
                from university_bridge import UniversityBridge
                ub   = UniversityBridge()
                text = ub.explain_file(course_id) if os.path.isfile(course_id) else \
                       ub.generate_course_summary(f"Course {course_id}")
                st.download_button("Download Textbook", text, f"textbook_{course_id}.md",
                                    mime="text/markdown")
                st.markdown(text[:2000] + ("..." if len(text) > 2000 else ""))
            except Exception as exc:
                st.error(f"Error: {exc}")


# ── Wizard 3: Exam Prep Wizard ────────────────────────────────────────────────

with st.expander("📝 Exam Prep Wizard"):
    st.markdown("Build a complete exam prep package: questions, answers, study guide.")
    exam_topic = st.text_input("Exam topic or subject", key="exam_topic")
    n_q        = st.slider("Number of practice questions", 5, 50, 15, key="exam_nq")

    if st.button("📝 Build Exam Prep", key="exam_gen", disabled=not exam_topic.strip()):
        with st.spinner("Building exam prep..."):
            try:
                from university_bridge import UniversityBridge
                ub    = UniversityBridge()
                quiz  = ub.generate_quiz(exam_topic, n_q)
                flash = ub.get_flashcards(exam_topic)
                st.subheader("Practice Questions")
                st.markdown(quiz)
                st.subheader("Flashcards")
                st.markdown(flash[:1000])
            except Exception as exc:
                st.error(f"Error: {exc}")


# ── Wizard 4: AIOSIO Training Data Wizard ─────────────────────────────────────

with st.expander("🧠 AIOSIO Training Data Wizard"):
    st.markdown(
        "Generate training data for AIOSIO's nano sea from any educational topic. "
        "The data goes directly into the refinery pipeline."
    )
    train_topic = st.text_input("Topic for training data", key="train_topic",
                                 placeholder="e.g. Python async programming")

    if st.button("🧠 Generate Training Data", key="train_gen",
                  disabled=not train_topic.strip()):
        with st.spinner("Generating training data..."):
            try:
                from university_bridge import UniversityBridge
                ub   = UniversityBridge()
                rows = ub.generate_course_as_training_data(train_topic)
                st.success(f"Generated {len(rows)} training rows for '{train_topic}'")
                st.info("Data saved to corpus/university_content/ and will be ingested "
                        "on the next refinery run.")
                if rows:
                    st.json(rows[0])
            except Exception as exc:
                st.error(f"Error: {exc}")
