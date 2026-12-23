"""Agent: give the University a task in words; it works on it step by step with the University's own tools."""

import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from academics.reader import data_html
from core.database import get_setting
from llm import agent
from llm.tools import list_tools
from ui.theme import gf_header, help_button, inject_theme, section_divider

inject_theme()
gf_header("Agent", "Give the University a task in your own words. It uses the same tools as the pages.")
help_button("agent-dashboard")

STATE = {"completed": "finished", "failed": "failed", "running": "was interrupted", "paused": "stopped", "pending": "not started"}
ACTION = {"think": "thought", "tool_call": "used", "tool_result": "result of", "error": "error", "done": "finished"}
tools = list_tools()

with st.form("agent_new"):
    task = st.text_area("Task", height=100, placeholder="For example: look at my course on networks, repair what the audit finds, add two sections on subnets with worked examples, then make the videos.")
    with st.expander("How it works"):
        steps = st.slider("Stop after this many steps", 5, 200, 30)
        careful = st.toggle("Ask me before it changes something important", value=False)
        kinds = st.multiselect("Tools it may use", sorted({t.category for t in tools}), default=sorted({t.category for t in tools}))
        st.caption(f"Model: {get_setting('llm_model', '')} ({get_setting('llm_provider', 'ollama')}). Change it under AI model.")
    if st.form_submit_button("Start", type="primary", use_container_width=True):
        if not task.strip() or not kinds:
            st.warning("Write a task and leave it at least one kind of tool.")
        else:
            job = agent.create_job(task.strip(), max_steps=steps, review="review" if careful else "auto", categories=kinds)
            agent.launch(job.job_id)
            st.session_state["agent_job"] = job.job_id


def step_line(s) -> str:
    first = next((ln.strip() for ln in str(s.content).splitlines() if ln.strip()), "")
    return f"{s.step_num + 1}. {ACTION.get(s.action, s.action)} {s.tool_name}".rstrip() + (f": {first[:160]}" if s.action in ("think", "error", "done") else "")


@st.fragment(run_every=2)
def follow(job_id: str) -> None:
    job, on = agent.load_job(job_id), agent.running(job_id)
    if not job:
        return
    if st.session_state.get("agent_on") and not on:
        st.session_state["agent_on"] = False
        st.rerun(scope="app")
    st.session_state["agent_on"] = on
    st.markdown(f"**{job.config.task_description}**")
    a, b = st.columns([4, 1])
    a.caption(("Working on it. " if on else f"It {STATE.get(job.status, job.status)}. ".replace("It finished", "Finished").replace("It failed", "Failed").replace("It stopped", "Stopped")) + f"{len(job.steps)} steps.")
    if on and b.button("Stop", key="agent_stop", use_container_width=True, help="Stops after the step it is doing."):
        agent.halt(job_id)
    if not on and job.status != "completed" and b.button("Continue", key="agent_more", use_container_width=True):
        agent.launch(job_id)
        st.rerun(scope="fragment")
    if job.error and not on:
        (st.info if job.status == "paused" else st.error)(job.error.splitlines()[0][:400])
    for s in job.steps[-12:]:
        st.caption(step_line(s))


current = st.session_state.get("agent_job")
if current:
    section_divider("This task")
    follow(current)
    job = agent.load_job(current)
    for i, d in enumerate(job.draft_queue if job else []):
        with st.container(border=True):
            st.markdown(f"**It wants to use {d.get('tool')}**")
            st.html(data_html(d.get("args") or {}))
            a, b = st.columns(2)
            if a.button("Yes, do it", key=f"yes_{current}_{i}", use_container_width=True):
                agent.decide(current, i, True)
                st.rerun()
            if b.button("No", key=f"no_{current}_{i}", use_container_width=True):
                agent.decide(current, i, False)
                st.rerun()

section_divider("Earlier tasks")
help_button("agent-job-history")
jobs = {j["job_id"]: j for j in agent.list_jobs()}
if not jobs:
    st.caption("None yet.")
else:
    pick = st.selectbox("Task", list(jobs), format_func=lambda i: f"{jobs[i].get('task', '')[:90]} ({'working' if agent.running(i) else STATE.get(jobs[i]['status'], jobs[i]['status'])}, {jobs[i].get('steps', 0)} steps)")
    a, b = st.columns(2)
    if a.button("Open it", use_container_width=True, disabled=pick == current):
        st.session_state["agent_job"] = pick
        st.rerun()
    if b.button("Remove it from the list", use_container_width=True, disabled=agent.running(pick)):
        agent.delete_job(pick)
        if pick == current:
            st.session_state.pop("agent_job")
        st.rerun()
    full = agent.load_job(pick)
    with st.expander("Everything it did"):
        for s in full.steps if full else []:
            st.markdown(f"**{step_line(s)}**")
            if s.tool_args:
                st.html(data_html(s.tool_args))
            if s.action == "tool_result":
                st.html(data_html(s.tool_result))

section_divider("What it can use")
help_button("agent-tools")
for kind in sorted({t.category for t in tools}):
    with st.expander(kind.title()):
        st.markdown("\n".join(f"- **{t.name}**: {t.description}" for t in tools if t.category == kind))
