"""The God Factory University: the frame around every page (one menu, the student's level). Home is pages/00_My_University.py."""

import sys
from pathlib import Path

# Streamlit's file watcher looks at every module's __path__, and torch.classes answers that with an error, a thousand times
try:
    import torch  # noqa: F401
    _tc = getattr(torch, "classes", None)
    if _tc is not None and not hasattr(_tc, "__path__"):
        _tc.__path__ = []
except Exception:
    pass

import streamlit as st

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

st.set_page_config(page_title="The God Factory University", page_icon=":material/school:", layout="wide", initial_sidebar_state="expanded")

from core.database import get_level, get_setting, set_setting  # noqa: E402
from ui.theme import inject_theme, level_badge, xp_bar  # noqa: E402

# every page once, under what a student wants to do; the address of a page is its file name without the number
MENU = {
    "Study": [
        ("00_My_University", "Home", "home"), ("02_Lecture_Studio", "Lectures", "play_circle"), ("03_Professor_AI", "Ask the Professor", "forum"), ("01_Library", "All courses", "menu_book")],
    "Create": [
        ("22_Course_Studio", "Course Studio", "add_circle"), ("04_Timeline_Editor", "Scene editor", "movie_edit"), ("05_Batch_Render", "Videos", "video_library"), ("17_Agent", "Agent", "smart_toy")],
    "My record": [
        ("06_Grades", "Grades and transcript", "grade"), ("14_Programs", "Degree programs", "account_balance"), ("18_Qualifications", "Qualifications", "workspace_premium"),
        ("12_Placement", "Placement test", "quiz"), ("13_Test_Prep", "Test practice", "fact_check"), ("16_Statistics", "Statistics", "monitoring"),
        ("07_Achievements", "Achievements", "trophy"), ("21_Quests", "Weekly quests", "flag"), ("15_Profile", "Profile", "person")],
    "Setup": [
        ("11_LLM_Setup", "AI model", "psychology"), ("08_Settings", "Settings", "settings"), ("09_Diagnostics", "Diagnostics", "troubleshoot"), ("10_Help", "Help", "help")],
}


@st.cache_resource
def _go_on() -> list[str]:
    """Once when the app starts: a new installation takes a model that is already there, and courses and videos that were being
    made when it was closed go on."""
    from core.course_desk import resume_all
    from core.llm_setup import first_choice
    first_choice()
    return resume_all()


page = st.navigation({group: [st.Page(f"pages/{f}.py", title=title, icon=f":material/{icon}:", default=f.startswith("00_")) for f, title, icon in items] for group, items in MENU.items()}, expanded=True)
inject_theme()
_go_on()
with st.sidebar:
    rank, name, have, need = get_level()
    level_badge(rank, name)
    xp_bar(have, max(need, 1), "XP")
_new_level = get_setting("_pending_level_up")
if _new_level:
    set_setting("_pending_level_up", "")
    st.balloons()
    st.success(f"New level: **{_new_level}**")
page.run()
