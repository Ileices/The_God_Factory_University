"""
Achievements — badge gallery, XP history, level progression.
"""

import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.database import get_all_achievements, get_xp_history, get_total_xp, get_level
from ui.theme import (
    inject_theme, gf_header, section_divider,
    achievement_card, xp_bar, level_badge, stat_card, help_button,
)

inject_theme()
gf_header("Achievements", "Your record of conquest at The God Factory.")
help_button("achievement-system")

total_xp = get_total_xp()
level, level_name, xp_in_level, xp_for_next = get_level(total_xp)

lb1, lb2, lb3 = st.columns(3)
with lb1:
    level_badge(level, level_name)
with lb2:
    stat_card("Total XP", str(total_xp), colour="#ffd700")
with lb3:
    stat_card("Next Level in", f"{xp_for_next - xp_in_level} XP", colour="#00d4ff")

xp_bar(xp_in_level, xp_for_next)

# ─── Level progression ────────────────────────────────────────────────────────
section_divider("Level Progression")
help_button("level-system")

LEVELS = [
    (0,     "Seeker",      "#808080"),
    (100,   "Initiate",    "#40dc80"),
    (300,   "Scholar",     "#00d4ff"),
    (700,   "Adept",       "#8080ff"),
    (1500,  "Expert",      "#c060ff"),
    (3000,  "Sage",        "#ffd700"),
    (6000,  "Transcendent",      "#ff8040"),
    (10000, "Grandmaster", "#ff4040"),
    (20000, "Luminary",    "#ff40c0"),
    (50000, "Archon",      "#ffffff"),
]

for i, (xp_req, name, colour) in enumerate(LEVELS):
    unlocked = total_xp >= xp_req
    is_current = level == i
    bg = "#18181b" if is_current else "transparent"
    border_style = f"border-left:3px solid {colour};" if is_current else "border-left:3px solid #27272a;"
    text_colour = colour if unlocked else "#3f3f46"
    marker_bg = colour if is_current else ("#27272a" if unlocked else "#1c1c1e")
    st.markdown(
        f"<div style='background:{bg};{border_style}border-radius:0.5rem;"
        f"padding:8px 14px;margin:3px 0;display:flex;align-items:center;gap:12px;'>"
        f"<span style='background:{marker_bg};border-radius:9999px;width:8px;height:8px;"
        f"display:inline-block;flex-shrink:0;'></span>"
        f"<span style='color:{text_colour};font-size:0.75rem;font-weight:600;width:32px;'>Lv {i}</span>"
        f"<span style='color:{text_colour};font-size:0.8rem;font-weight:{'600' if is_current else '400'};flex:1;'>{name}</span>"
        f"<span style='color:#52525b;font-size:0.7rem;'>{xp_req:,} XP</span>"
        f"{'<span style=\"background:#ffd700;color:#09090b;border-radius:9999px;padding:1px 8px;font-size:0.65rem;font-weight:700;margin-left:4px;\">CURRENT</span>' if is_current else ''}"
        f"</div>",
        unsafe_allow_html=True,
    )

# ─── Achievement badges ───────────────────────────────────────────────────────
section_divider("Achievement Badges")
help_button("achievement-system")

ALL_BADGES = [
    {"id": "first_lecture",    "title": "First Steps",        "desc": "Complete your first lecture.",           "category": "progress"},
    {"id": "first_curriculum", "title": "Architect",          "desc": "Generate your first AI curriculum.",     "category": "creation"},
    {"id": "scholar",          "title": "Scholar",            "desc": "Complete 10 lectures.",                  "category": "progress"},
    {"id": "sage",             "title": "Sage",               "desc": "Complete 25 lectures.",                  "category": "progress"},
    {"id": "grandmaster",      "title": "Grandmaster",        "desc": "Complete 50 lectures.",                  "category": "progress"},
    {"id": "perfect_score",    "title": "Perfect Score",      "desc": "Achieve 100% on any assignment.",        "category": "grades"},
    {"id": "gpa_honor",        "title": "Honor Roll",         "desc": "Maintain GPA above 3.5.",                "category": "grades"},
    {"id": "night_owl",        "title": "Night Owl",          "desc": "Study after midnight.",                  "category": "habits"},
    {"id": "rabbit_hole",      "title": "Deep Diver",         "desc": "Use Research Rabbit Hole 5 times.",      "category": "exploration"},
    {"id": "batch_render",     "title": "Auteur",             "desc": "Complete a batch render.",               "category": "creation"},
    {"id": "certificate",      "title": "Certified",          "desc": "Earn Certificate eligibility.",          "category": "degree"},
    {"id": "associate",        "title": "Associate",          "desc": "Earn Associate degree eligibility.",     "category": "degree"},
    {"id": "bachelor",         "title": "Bachelor",           "desc": "Earn Bachelor degree eligibility.",      "category": "degree"},
    {"id": "master",           "title": "Master",             "desc": "Earn Master degree eligibility.",        "category": "degree"},
    {"id": "doctorate",        "title": "Doctor",             "desc": "Earn Doctorate eligibility.",            "category": "degree"},
    {"id": "first_quiz",       "title": "Quiz Taker",         "desc": "Take your first generated quiz.",        "category": "assessment"},
    {"id": "streak_7",         "title": "Relentless",         "desc": "Study 7 days in a row.",                 "category": "habits"},
    {"id": "xp_1000",          "title": "Thousand Points",    "desc": "Earn 1,000 XP total.",                   "category": "xp"},
    {"id": "xp_10000",         "title": "Ten Thousand",       "desc": "Earn 10,000 XP total.",                  "category": "xp"},
    {"id": "all_courses",      "title": "Completionist",      "desc": "Finish every lecture in every course.",  "category": "progress"},
]

unlocked_ids = {a["id"] for a in get_all_achievements()}
categories = sorted(set(b["category"] for b in ALL_BADGES))
selected_cat = st.selectbox("Filter by category", ["all"] + categories)

filtered = ALL_BADGES if selected_cat == "all" else [b for b in ALL_BADGES if b["category"] == selected_cat]
cols = st.columns(3)
for i, badge in enumerate(filtered):
    unlocked = badge["id"] in unlocked_ids
    with cols[i % 3]:
        achievement_card(badge["title"], badge["desc"], badge["category"], unlocked)

# ─── XP event history ─────────────────────────────────────────────────────────
section_divider("XP History")
history = get_xp_history(50)
if history:
    import datetime
    for ev in history:
        ts = datetime.datetime.fromtimestamp(ev["occurred_at"]).strftime("%Y-%m-%d %H:%M")
        st.markdown(
            f"<div style='display:flex;align-items:center;gap:12px;padding:6px 0;"
            f"border-bottom:1px solid #27272a;'>"
            f"<span style='color:#52525b;font-size:0.75rem;white-space:nowrap;'>{ts}</span>"
            f"<span style='background:#78350f;color:#fbbf24;border-radius:9999px;"
            f"padding:2px 8px;font-size:0.7rem;font-weight:600;white-space:nowrap;'>"
            f"+{ev['xp_gained']} XP</span>"
            f"<span style='color:#a1a1aa;font-size:0.8rem;'>{ev['description']}</span>"
            f"</div>",
            unsafe_allow_html=True,
        )
else:
    st.info("No XP events recorded yet. Complete lectures to start earning XP.")
