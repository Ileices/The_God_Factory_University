"""The parts of the Course Studio that look at one course: its progress, its syllabus and everything that can be asked for."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

import streamlit as st

from academics import load, writing
from core import course_desk as desk
from core.database import bulk_import_json, get_all_courses, get_lectures, get_modules, get_progress
from ui.study_views import work_state  # noqa: F401  the home page takes it from here

LIBRARY = Path(__file__).resolve().parent.parent / "data" / "curriculum"

Say = Callable[..., None]


# ─── Finding a lecture ────────────────────────────────────────────────────────

def course_names(rows: list[dict]) -> dict[str, str]:
    """{id: title}; courses with the same title get a number, so that a list never shows two equal entries."""
    out, seen = {}, {}
    for c in rows:
        i = c.get("id") or c["course_id"]
        t = str(c.get("title") or i)
        seen[t] = seen.get(t, 0) + 1
        out[i] = t if seen[t] == 1 else f"{t} ({seen[t]})"
    return out


def lectures_of(course_id: str) -> list[dict]:
    return [x for m in get_modules(course_id) for x in get_lectures(m["id"])]


def go_study(course_id: str, lecture_id: str | None = None) -> None:
    """Open the Lectures page at a course (and lecture)."""
    st.session_state["go_study"] = (course_id, lecture_id)
    st.switch_page("pages/02_Lecture_Studio.py")


def next_lecture(courses: list[dict]) -> dict | None:
    """The lecture to go on with: the first unfinished one of the course that was studied last, else of any course."""
    from core.database import tx
    with tx() as con:
        rows = con.execute("SELECT l.id, l.title, l.course_id, p.status, p.completed_at, l.rowid AS n FROM lectures l LEFT JOIN progress p ON p.lecture_id=l.id "
                           "JOIN modules m ON m.id=l.module_id ORDER BY m.order_index, l.order_index").fetchall()
    known, by = {c["id"] for c in courses}, {}
    for r in rows:
        if r["course_id"] in known:
            by.setdefault(r["course_id"], []).append(dict(r))
    last = {c: max((x["completed_at"] or (1.0 if x["status"] == "in_progress" else 0.0) for x in xs), default=0.0) for c, xs in by.items()}
    for c in sorted(by, key=lambda c: -last[c]):
        for x in by[c]:
            if x["status"] != "completed":
                return {**x, "started": last[c] > 0}
    return None


def pick_lecture(key: str) -> tuple[dict, dict | None]:
    """Two fields, course and lecture, that remember their choice and can be set from another page (go_study)."""
    courses = {c["id"]: c for c in get_all_courses()}
    ck, lk, go = f"{key}_course", f"{key}_lecture", st.session_state.pop("go_study", None)
    if go and go[0] in courses:
        st.session_state[ck], st.session_state[lk] = go[0], go[1]
    if st.session_state.get(ck) not in courses:
        first = next_lecture(list(courses.values()))
        st.session_state[ck] = first["course_id"] if first else next(iter(courses))
    a, b = st.columns(2)
    titles = course_names(list(courses.values()))
    cid = a.selectbox("Course", list(courses), format_func=titles.get, key=ck)
    names, rows, done = {}, {}, {}
    for i, m in enumerate(get_modules(cid), 1):
        for j, x in enumerate(get_lectures(m["id"]), 1):
            done[x["id"]] = (get_progress(x["id"]) or {}).get("status") == "completed"
            names[x["id"]], rows[x["id"]] = f"{'✓ ' if done[x['id']] else ''}{i}.{j} {x['title']}", {**x, "module_title": m["title"]}
    if not rows:
        return courses[cid], None
    if st.session_state.get(lk) not in rows:
        st.session_state[lk] = next((i for i in rows if not done[i]), next(iter(rows)))
    return courses[cid], rows[b.selectbox("Lecture", list(rows), format_func=names.get, key=lk)]


def builtin_library() -> None:
    """The courses that come with the University and are not in the student's list yet."""
    have, fresh = {c["id"] for c in get_all_courses()}, []
    for f in sorted(LIBRARY.glob("*/*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if d.get("course_id") and d["course_id"] not in have:
            fresh.append((f, d.get("title") or f.stem))
    if not fresh:
        st.caption("All ready-made courses are in your list.")
        return
    st.markdown(f"**{len(fresh)} ready-made courses** come with the University. Most are outlines with short lectures; the Course Studio can write them out in full.")
    names = {str(f): t for f, t in fresh}
    pick = st.multiselect("Which?", list(names), format_func=names.get, placeholder="all of them", key="builtin_pick")
    if st.button(f"Add {len(pick) or 'all'} to my courses", key="builtin_go"):
        added, errs = 0, []
        for f in pick or names:
            n, e = bulk_import_json(Path(f).read_text(encoding="utf-8"))
            added, errs = added + n, errs + e[:1]
        st.session_state["home_said"] = f"{added} courses added." + (f" Problems: {errs[:3]}" if errs else "")
        st.rerun()


# ─── One course ───────────────────────────────────────────────────────────────


@st.fragment(run_every=4)
def following(course_id: str, controls: bool = True) -> None:
    """Where the course stands. Looks again every few seconds; when the work ends the whole page is drawn again."""
    s = desk.state(course_id)
    key = f"was_working_{course_id}"
    if st.session_state.get(key) and not s["working"]:
        st.session_state[key] = False
        st.rerun(scope="app")
    st.session_state[key] = s["working"]
    if s["status"] != "imported":
        st.progress(min(1.0, s["done"] / max(s["total"], 1)), text=f"{s['done']} of {s['total']} steps. {s['text']}")
    if s["error"]:
        st.error(s["error"])
    a, b = st.columns([3, 1])
    a.caption(f"{s['ready']} of {s['lectures']} lectures can be studied now." + (f" The course holds {s['in_words']}." if s["in_words"] and s["status"] == "complete" else "") + (f" {s['waiting']} requests are waiting." if s["waiting"] else ""))
    if not controls:
        return
    if s["working"]:
        if b.button("Stop", key=f"stop_{course_id}", use_container_width=True, help="Stops after the step that is being written. Nothing is lost."):
            desk.stop(course_id)
    elif s["status"] in ("writing", "planning") and not s["needs_approval"]:
        if b.button("Continue", key=f"go_{course_id}", use_container_width=True, type="primary"):
            desk.start(course_id)
            st.rerun(scope="fragment")
    last = s["last_ask"]
    if last and last["result"]:
        (st.warning if last["state"] == "failed" else st.caption)(f"Last request ({last['do']}): {last['result']}")


def syllabus_editor(course_id: str, say: Say) -> None:
    """Read the plan, change it, agree to it."""
    s = desk.syllabus(course_id)
    doc = desk.get(course_id)
    st.markdown(s["markdown"])
    with st.form(f"approve_{course_id}"):
        st.markdown("**Change what you like, then approve**")
        title = st.text_input("Title", doc["title"])
        keep, names = {}, {}
        for m in doc["modules"]:
            st.markdown(f"**{m['title']}**")
            for x in m["lectures"]:
                a, b = st.columns([1, 9])
                keep[x["lecture_id"]] = a.checkbox("keep", True, key=f"keep_{x['lecture_id']}", label_visibility="collapsed")
                names[x["lecture_id"]] = b.text_input("title", x["title"], key=f"name_{x['lecture_id']}", label_visibility="collapsed")
        more = st.text_area("Something is missing? Say what, and a module for it is added.", height=70)
        a, b = st.columns(2)
        yes = a.form_submit_button("Approve and write the course", type="primary", use_container_width=True)
        again = b.form_submit_button("Plan it again with this wish", use_container_width=True)
    try:
        if yes:
            old = {x["lecture_id"]: x["title"] for x in writing.lectures(doc)}
            desk.approve(course_id, {"title": title, "drop": [i for i, k in keep.items() if not k], "rename": {i: n for i, n in names.items() if n != old[i]}, "add": more})
            say("Approved. The course is being written; finished lectures can be studied at once.")
            st.rerun()
        if again:
            desk.ask(course_id, "replan", request=more)
            say("It is being planned again.")
            st.rerun()
    except desk.DeskError as e:
        st.warning(str(e))


def _places(doc: dict, whole: str = "The whole course") -> dict[str, str]:
    out = {"course": whole}
    for i, m in enumerate(doc["modules"], 1):
        out[m["module_id"]] = f"Module {i}: {m['title']}"
        for j, x in enumerate(m["lectures"], 1):
            out[x["lecture_id"]] = f"    {i}.{j} {x['title']}"
    return out


def course_tools(course_id: str, say: Say) -> None:
    doc = desk.get(course_id)
    places = _places(doc)

    def ask(text: str, *a, **k) -> None:
        try:
            desk.ask(course_id, *a, **k)
            say(text)
        except desk.DeskError as e:
            say(str(e), "warning")
        st.rerun()

    read, check, change, more, video = st.tabs(["Read", "Check", "Expand or change", "Companion courses", "Videos"])
    with read:
        a, b, c = st.columns(3)
        name = writing.slug(doc["title"], 60)
        a.download_button("Textbook", _book(course_id, _stamp(course_id)), file_name=f"{name}-textbook.html", mime="text/html", use_container_width=True)
        b.download_button("Syllabus", desk.syllabus(course_id)["html"].encode(), file_name=f"{name}-syllabus.html", mime="text/html", use_container_width=True)
        if c.button("Study it", key=f"study_{course_id}", type="primary", use_container_width=True, disabled=not any(x["id"] == course_id for x in get_all_courses())):
            go_study(course_id)
        lecs = {x["lecture_id"]: places[x["lecture_id"]].strip() for x in writing.lectures(doc) if load.reading(x)}
        if lecs:
            pick = st.selectbox("Lecture", list(lecs), format_func=lecs.get, key=f"read_{course_id}")
            st.markdown(writing.find(doc, pick)[1]["text"])
        else:
            st.caption("Nothing to read yet.")
    with check:
        r = desk.audit(course_id)
        a, b = st.columns([1, 3])
        a.metric("Quality", f"{r['score']} of 100")
        b.markdown(f"Measured, not claimed: {r['in_words']}.")
        for p in r["problems"][:40]:
            st.markdown({"stop": ":red[**must be fixed**]", "bad": ":orange[**fault**]", "weak": ":gray[weak]"}[p["severity"]] + f" · {p['where']}: {p['what']}")
        if len(r["problems"]) > 40:
            st.caption(f"and {len(r['problems']) - 40} more")
        if not r["problems"]:
            st.success("No faults found.")
        elif st.button("Repair everything that can be repaired", type="primary", key=f"repair_{course_id}"):
            ask("The repair has begun. What is good stays.", "repair")
    with change:
        with st.form(f"expand_{course_id}"):
            st.markdown("**Add more**: sections to a lecture, lectures to a module, modules to the course")
            where = st.selectbox("Where", list(places), format_func=places.get)
            want = st.text_input("What should be added?", placeholder="For example: a longer example with real numbers, or how this is done on Linux")
            n = st.number_input("How many sections, lectures or modules", 1, 10, 2)
            if st.form_submit_button("Add it", type="primary"):
                ask("It is being added.", "expand", where, want, int(n))
        lecs = {x["lecture_id"]: places[x["lecture_id"]].strip() for x in writing.lectures(doc)}
        if lecs:
            which = st.selectbox("Write again: lecture", list(lecs), format_func=lecs.get, key=f"rew_{course_id}")
            secs = ["the whole lecture", *[s["heading"] for s in writing.find(doc, which)[1].get("sections") or []]]
            part = st.selectbox("Part", secs, key=f"rewpart_{course_id}")
            how = st.text_input("How should it be different?", placeholder="simpler words, another example, more detail ...", key=f"rewhow_{course_id}")
            if st.button("Write it again", key=f"rewgo_{course_id}", disabled=not how.strip()):
                ask("It is being written again. What was right in it is kept.", "rewrite", which, how, section="" if part == secs[0] else part)
        have = len(lecs)
        bigger = {k: f"{v['label']}: {v['lectures']} lectures" for k, v in load.SIZES.items() if v["lectures"] > have}
        if bigger:
            size = st.selectbox(f"Make it a larger course (it has {have} lectures)", list(bigger), format_func=bigger.get, key=f"grow_{course_id}")
            if st.button("Enlarge it", key=f"growgo_{course_id}"):
                ask("The course is being enlarged. Everything in it stays.", "grow", size=size)
    with more:
        needs = desk.readiness(course_id)
        st.markdown("**What you should know before**")
        for p in needs:
            st.markdown(("✅ " if p["covered"] else "⬜ ") + f"{p['topic']}" + (f" · test yourself: *{p['check']}*" if p.get("check") else ""))
        a, b = st.columns(2)
        if not needs and a.button("Find out what it needs", key=f"pre_{course_id}", use_container_width=True):
            ask("The course is being read for what it takes for granted.", "prerequisites")
        gaps = [p["topic"] for p in needs if not p["covered"]]
        if gaps and a.button("Write a short course for what I am missing", key=f"bridge_{course_id}", use_container_width=True):
            ask("The preparatory course is being written.", "bridge", request="; ".join(gaps))
        if b.button("Course on the words of this subject", key=f"jargon_{course_id}", use_container_width=True, help="Every term of the course: what it means, how it is used, what it is confused with; with quizzes."):
            ask("The terminology course is being made.", "jargon")
        mods = {k: v for k, v in places.items() if v.startswith("Module")}
        pick = st.selectbox("Make a module a course of its own", list(mods), format_func=mods.get, key=f"dec_{course_id}")
        size = st.selectbox("Size", list(load.SIZES), index=2, format_func=lambda k: load.SIZES[k]["label"], key=f"decsize_{course_id}")
        a, b = st.columns(2)
        if a.button("Plan it", key=f"decgo_{course_id}", use_container_width=True):
            ask("The new course is being planned; its syllabus then waits for you under My courses.", "decompose", pick, size=size)
        if b.button("What comes after this course?", key=f"next_{course_id}", use_container_width=True, help="Plans the next level: it starts where this one ends."):
            ask("The next level is being planned.", "next")
        kids = [c for c in desk.courses() if c["parent"] == course_id]
        for c in kids:
            st.caption(f"{ {'jargon': 'Terms', 'module': 'Module course', 'bridge': 'Preparation', 'sequel': 'Next level'}.get(c['kind'], 'Course')}: {c['title']} · {c['text']}")
    with video:
        video_tools(course_id, places)


def video_tools(course_id: str, places: dict[str, str]) -> None:
    video_choice(course_id, st.selectbox("What", list(places), format_func=places.get, key=f"vid_{course_id}"))


def video_choice(course_id: str, target: str) -> None:
    """Storyboard, draft or final video of a course, module or lecture, and the queue."""
    kinds = {"storyboard": "Storyboard: every slide on one picture, in seconds", "draft": "Draft: small and without a new voice, to check it", "": "Final video"}
    kind = st.radio("How", list(kinds), format_func=kinds.get, key=f"vidkind_{course_id}")
    if st.button("Make it", key=f"vidgo_{course_id}", type="primary"):
        try:
            desk.ask(course_id, "render", target, quality=kind)
        except desk.DeskError as e:
            st.warning(str(e))
    render_queue(course_id)


@st.fragment(run_every=3)
def render_queue(course_id: str = "") -> None:
    """The video queue; with a course id only what belongs to it is listed."""
    q = desk.renders()
    if q["working"]:
        st.progress(min(1.0, q["part"]), text=q["note"] or "starting")
        if st.button("Stop after this video", key=f"rstop_{course_id}"):
            desk.stop(desk.RENDER)
    waiting = len(q["waiting"])
    if waiting:
        st.caption(f"{waiting} waiting.")
        if not q["working"] and st.button("Continue", key=f"rgo_{course_id}"):
            desk.start(desk.RENDER)
    for j in [x for x in q["last"] if not course_id or x["course_id"] == course_id][:5]:
        if j["state"] == "failed":
            st.warning(f"{j['target'] or 'course'}: {j['result']}")
            continue
        for f in map(Path, str(j["result"] or "").splitlines()):
            if f.suffix == ".png" and f.is_file():
                st.image(str(f), caption=f.stem)
            elif f.is_file():
                st.caption(f"{f.name} ({f.stat().st_size / 1e6:.1f} MB): {f}")


def _stamp(course_id: str) -> float:
    r = desk._row(course_id)
    return float(r["updated"]) if r else 0.0


@st.cache_data(max_entries=4, show_spinner=False)
def _book(course_id: str, stamp: float) -> bytes:
    return desk.textbook(course_id).read_bytes()
