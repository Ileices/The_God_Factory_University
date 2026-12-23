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
gf_header("Achievements", "What you have done here, and what it earned you.")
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
    text_colour = colour if unlocked else "#8b8b95"
    marker_bg = colour if is_current else ("#27272a" if unlocked else "#3f3f46")
    # built outside the f-string: quotes nested inside an f-string need Python 3.12+, and the University runs on 3.11
    current = ("<span style='background:#ffd700;color:#09090b;border-radius:9999px;padding:1px 8px;font-size:0.65rem;"
               "font-weight:700;margin-left:4px;'>CURRENT</span>") if is_current else ""
    weight = 600 if is_current else 400
    st.markdown(
        f"<div style='background:{bg};{border_style}border-radius:0.5rem;"
        f"padding:8px 14px;margin:3px 0;display:flex;align-items:center;gap:12px;'>"
        f"<span style='background:{marker_bg};border-radius:9999px;width:8px;height:8px;"
        f"display:inline-block;flex-shrink:0;'></span>"
        f"<span style='color:{text_colour};font-size:0.75rem;font-weight:600;width:32px;'>Lv {i}</span>"
        f"<span style='color:{text_colour};font-size:0.8rem;font-weight:{weight};flex:1;'>{name}</span>"
        f"<span style='color:#8b8b95;font-size:0.7rem;'>{xp_req:,} XP</span>"
        f"{current}"
        f"</div>",
        unsafe_allow_html=True,
    )

# ─── Achievement badges ───────────────────────────────────────────────────────
section_divider("Achievement Badges")
help_button("achievement-system")

badges = get_all_achievements()
earned = [b for b in badges if b["unlocked_at"]]
st.caption(f"{len(earned)} of {len(badges)} earned")
kind = st.selectbox("Show", ["All", "Earned", "Still to earn"])
shown = [b for b in badges if kind == "All" or bool(b["unlocked_at"]) == (kind == "Earned")]
cols = st.columns(3)
for i, badge in enumerate(sorted(shown, key=lambda b: not b["unlocked_at"])):
    with cols[i % 3]:
        achievement_card(badge)
if not shown:
    st.caption("None yet." if kind == "Earned" else "You have them all.")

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
            f"<span style='color:#8b8b95;font-size:0.75rem;white-space:nowrap;'>{ts}</span>"
            f"<span style='background:#78350f;color:#fbbf24;border-radius:9999px;"
            f"padding:2px 8px;font-size:0.7rem;font-weight:600;white-space:nowrap;'>"
            f"+{ev['xp_gained']} XP</span>"
            f"<span style='color:#a1a1aa;font-size:0.8rem;'>{ev['description']}</span>"
            f"</div>",
            unsafe_allow_html=True,
        )
else:
    st.info("No XP events recorded yet. Complete lectures to start earning XP.")
