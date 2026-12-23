"""Grades and transcript."""
from __future__ import annotations

import sys
import time
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import transcript
from core.database import get_assignments, get_setting, score_to_grade, time_to_degree_estimate
from ui.theme import gf_header, help_button, inject_theme, stat_card

inject_theme()
gf_header("Grades and transcript", "What you have finished, how well, and how far a degree is.")
help_button("gpa-calculation")
r = transcript.record()

a, b, c, d = st.columns(4)
with a:
    stat_card("Grade average", "No grades yet" if r["average"] is None else f"{r['average']:.2f} of 4.0")
with b:
    stat_card("Credits", f"{r['credits']:g}")
with c:
    stat_card("Finished courses", str(r["complete"]))
with d:
    stat_card("Hours of study", f"{r['hours']:.1f}")

st.subheader("Courses")
if not r["courses"]:
    st.info("Nothing here yet. A course appears when you have finished its first lecture or handed in its first piece of work.")
dated = get_setting("deadlines_enabled", "0") == "1"
for c in r["courses"]:
    head = f"{c['title']}: {c['grade']} ({c['percent']:g}%)" if c["percent"] is not None else c["title"]
    with st.expander(head + (", finished" if c["complete"] else ""), icon=":material/check:" if c["complete"] else None):
        st.markdown(f"**{c['earned']:g} of {c['worth']:g} credits.** " + ("Finished." if c["complete"] else f"Still open: {', '.join(c['missing'])}. The credits count when the whole course is passed."))
        rows = []
        for w in get_assignments(c["course_id"]):
            score, most, due = w.get("score"), w.get("max_score") or 100.0, w.get("due_at")
            late = dated and due and not w.get("submitted_at") and time.time() > due
            rows.append({"Work": w["title"], "Kind": w["type"], "Points": "" if score is None else f"{score:g} of {most:g}", "Grade": "" if score is None else score_to_grade(score / most * 100)[0],
                         "State": "graded" if score is not None else "waits for its grade" if w.get("submitted_at") else "late" if late else "open", **({"Due": time.strftime("%d %b", time.localtime(due)) if due else ""} if dated else {})})
        if rows:
            st.dataframe(rows, hide_index=True, use_container_width=True)

st.subheader("Transcript")
help_button("transcript-download")
name = "transcript_" + "".join(ch if ch.isalnum() else "_" for ch in r["student"])
a, b = st.columns(2)
a.download_button("To print", transcript.as_html(r), f"{name}.html", "text/html", use_container_width=True)
b.download_button("As a table (CSV)", transcript.as_csv(r), f"{name}.csv", "text/csv", use_container_width=True)

st.subheader("Degrees")
help_button("degree-eligibility")
for g in r["degrees"]:
    st.progress(g["share"], text=f"**{g['name']}**: " + ("reached" if g["reached"] else f"{g['share']:.0%}"))
names = [g["name"] for g in r["degrees"]]
target = st.selectbox("What is still missing for", names, index=next((i for i, g in enumerate(r["degrees"]) if not g["reached"]), len(names) - 1))
g = r["degrees"][names.index(target)]
st.markdown("Nothing: you have reached it." if g["reached"] else "\n".join(f"- {x}" for x in g["open"]))
pace = time_to_degree_estimate(target)
if pace and pace["est_days_remaining"] > 0:
    st.caption(f"At your pace so far that takes about {pace['est_days_remaining'] / 30:.0f} months." if pace["est_days_remaining"] > 60 else f"At your pace so far that takes about {pace['est_days_remaining']:.0f} days.")
