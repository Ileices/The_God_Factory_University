"""The course desk: the one place where courses are planned, written, checked, expanded and rendered.

The pages, the Professor's tools and Seed all use these functions, so a course behaves the same wherever it was asked for.
A course is a document (academics.writing) kept in course_docs. Work on it is done by a program of its own
(python -m core.course_desk work <lane>), so it goes on when the browser is closed, and continues after a restart: what is
missing from the document is the work that is left. Each finished lecture goes to the campus at once and can be studied.

    lane = a course id: writes that course and does what was asked about it, in order
    lane = "render":    renders videos, one at a time (each uses every processor core)
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

from academics import audit as _audit, load as _load, reader as _reader, writing as _w
from core import paths
from core.database import get_setting, save_assignment, set_setting, tx, unlock_achievement, upsert_course, upsert_lecture, upsert_module

RENDER = "render"
STALE_S = 90  # a worker that has not reported for this long is gone
DO = ("expand", "rewrite", "grow", "repair", "jargon", "decompose", "bridge", "next", "prerequisites", "replan", "render")


class DeskError(ValueError):
    """Something the student can understand and change."""


# ─── Documents ────────────────────────────────────────────────────────────────

def _sha(x: Any) -> str:
    return hashlib.sha1(json.dumps(x, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _row(course_id: str) -> dict | None:
    with tx() as con:
        r = con.execute("SELECT * FROM course_docs WHERE course_id=?", (course_id,)).fetchone()
    return dict(r) if r else None


def _put(doc: dict, published: dict | None = None, score: int | None = None) -> None:
    now, kind = time.time(), doc.get("kind") or ("bridge" if doc.get("bridge_for") else "module" if doc.get("parent_module") else "course")
    title = doc.get("title") or (doc.get("form") or {}).get("topic", "")
    with tx() as con:
        con.execute("INSERT INTO course_docs (course_id,title,subject,kind,parent_id,status,doc,published,score,created,updated) VALUES (?,?,?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(course_id) DO UPDATE SET title=excluded.title, subject=excluded.subject, kind=excluded.kind, parent_id=excluded.parent_id, status=excluded.status, doc=excluded.doc, "
                    "published=COALESCE(excluded.published, published), score=COALESCE(excluded.score, score), updated=excluded.updated",
                    (doc["course_id"], title, doc.get("subject") or "", kind, doc.get("parent_course_id") or doc.get("bridge_for"), doc.get("status"), json.dumps(doc, ensure_ascii=False),
                     json.dumps(published) if published is not None else None, score, now, now))


def _campus(course_id: str) -> dict | None:
    """A course as the campus has it, put together from its rows."""
    with tx() as con:
        c = con.execute("SELECT * FROM courses WHERE id=?", (course_id,)).fetchone()
        if not c:
            return None
        mods = con.execute("SELECT * FROM modules WHERE course_id=? ORDER BY order_index", (course_id,)).fetchall()
        lecs = con.execute("SELECT * FROM lectures WHERE course_id=? ORDER BY order_index", (course_id,)).fetchall()
        work = con.execute("SELECT * FROM assignments WHERE course_id=?", (course_id,)).fetchall()

    def data(r) -> dict:
        try:
            d = json.loads(r["data"] or "{}")
        except (TypeError, ValueError):
            d = {}
        return d if isinstance(d, dict) else {}
    out = {**data(c), "course_id": course_id, "title": c["title"], "description": c["description"] or "", "credits": c["credits"], "parent_course_id": c["parent_course_id"]}
    out["modules"] = [{**data(m), "module_id": m["id"], "title": m["title"], "lectures": [{**data(x), "lecture_id": x["id"], "title": x["title"]} for x in lecs if x["module_id"] == m["id"]]} for m in mods]
    out["assignments"] = [{"assignment_id": a["id"], "title": a["title"], "type": a["type"], "description": a["description"], "due_after_lecture": a["lecture_id"], "weight": a["weight"], "max_score": a["max_score"],
                           "questions": data(a).get("questions") or [], "rubric": data(a).get("rubric") or []} for a in work]
    return out


def _adopt(old: dict) -> dict:
    """An imported course in the desk's shape. Its graded work stays what it is; only what is missing will be written."""
    c = {**_w.adopt(old), "adopted": True}
    for m in c["modules"]:
        ids = {x["lecture_id"] for x in m["lectures"]}
        for a in old["assignments"]:
            if a["due_after_lecture"] not in ids:
                continue
            if a["type"] in ("quiz", "exam") and a["questions"] and not m.get("quiz"):
                m["quiz"] = {"title": a["title"], "kept": True, "covers": sorted(ids), "questions": [_w.matched({"q": q.get("prompt") or q.get("question") or "", "type": "choice" if q.get("choices") else "short",
                             "options": q.get("choices") or [], "answer": str(q.get("correct_answer") or q.get("answer") or ""), "explain": q.get("explanation") or ""}) for q in a["questions"] if isinstance(q, dict)]}
            elif a["type"] in ("homework", "essay", "lab") and not m.get("homework"):
                m["homework"] = {"title": a["title"], "task": a["description"], "rubric": a["rubric"], "kept": True}
    return c


def get(course_id: str) -> dict:
    """The course document. A course that was imported or written by an earlier version is brought into the same shape;
    scenes changed in the Timeline Editor are taken over."""
    r = _row(course_id)
    if r is None:
        old = _campus(course_id)
        if old is None:
            raise DeskError(f"There is no course {course_id}.")
        return _adopt(old)
    doc, known = json.loads(r["doc"]), json.loads(r["published"] or "{}")
    if known:
        with tx() as con:
            rows = {x["id"]: x["data"] for x in con.execute("SELECT id, data FROM lectures WHERE course_id=?", (course_id,)).fetchall()}
        for lec in _w.lectures(doc):
            was = known.get(lec["lecture_id"])
            if was and lec["lecture_id"] in rows:
                recipe = (json.loads(rows[lec["lecture_id"]] or "{}") or {}).get("video_recipe")
                if recipe and _sha(recipe) != was.get("video") and _sha(lec.get("video_recipe")) == was.get("video"):
                    lec["video_recipe"] = recipe
    return doc


def _publish(doc: dict) -> dict:
    """Bring finished lectures and their graded work to the campus. What did not change is not written again, and what
    the student handed in is never touched."""
    r = _row(doc["course_id"])
    known: dict = json.loads((r or {}).get("published") or "{}")
    ready = [x for x in _w.lectures(doc) if (all(s.get("text") for s in x["sections"]) if x.get("sections") else _load.scenes_of(x))]
    if not ready:
        return known
    c = _w.to_campus(doc)
    ids, cid = {x["lecture_id"] for x in ready}, c["course_id"]
    top = {k: v for k, v in c.items() if k not in ("modules", "assignments", "research")}
    top["modules"] = [{"module_id": m["module_id"], "title": m["title"], "lectures": [{"lecture_id": x["lecture_id"], "title": x["title"]} for x in m["lectures"] if x["lecture_id"] in ids]} for m in c["modules"]]
    sig = _sha(top)
    if known.get("course") != sig:
        upsert_course(cid, c["title"], c.get("description", ""), c.get("credits") or 0, top, source="course_desk", parent_course_id=c.get("parent_course_id") or None, depth_level=int(c.get("depth_level") or 0),
                      depth_target=int(c.get("depth_target") or 0), is_jargon_course=1 if c.get("is_jargon_course") else 0, jargon=json.dumps(c["jargon"]) if c.get("jargon") else None)
        _set_subject(cid, c.get("subject") or "")
        known["course"] = sig
    for i, m in enumerate(c["modules"]):
        if not any(x["lecture_id"] in ids for x in m["lectures"]):
            continue
        head = {k: v for k, v in m.items() if k != "lectures"}
        if known.get(m["module_id"]) != _sha([i, head]):
            upsert_module(m["module_id"], cid, m["title"], i, head)
            known[m["module_id"]] = _sha([i, head])
        for j, lec in enumerate(m["lectures"]):
            if lec["lecture_id"] not in ids:
                continue
            now = {"all": _sha([j, lec]), "video": _sha(lec.get("video_recipe"))}
            if known.get(lec["lecture_id"]) != now:
                upsert_lecture(lec["lecture_id"], m["module_id"], cid, lec["title"], round(lec.get("duration_min") or 0) or 1, j, {**lec, "course_id": cid, "module_id": m["module_id"], "course_title": c["title"]})
                known[lec["lecture_id"]] = now
    for a in c.get("assignments") or []:
        if a.get("due_after_lecture") in ids and known.get(a["assignment_id"]) != _sha(a):
            save_assignment({"id": a["assignment_id"], "course_id": cid, "lecture_id": a["due_after_lecture"], "title": a["title"], "description": a.get("description", ""), "type": a["type"], "max_score": 100,
                             "weight": a.get("weight", 1.0), "data": {"rubric": a.get("rubric") or [], "questions": a.get("questions") or [], "time_limit_minutes": a.get("time_limit_minutes")}})
            known[a["assignment_id"]] = _sha(a)
    if doc.get("status") == "complete" and not doc.get("adopted"):
        unlock_achievement("first_curriculum")
    return known


def _set_subject(course_id: str, name: str) -> None:
    """Put the course under the subject of the University's own list that has this name, if there is one."""
    from core.database import get_all_subjects
    want = name.strip().lower()
    if not want:
        return
    rows = [(s["id"], str(s.get("name", "")).lower()) for s in get_all_subjects()]
    hit = next((i for i, n in rows if n == want), None) or next((i for i, n in rows if len(want) > 4 and len(n) > 4 and (want in n or n in want)), None)
    if hit:
        with tx() as con:
            con.execute("UPDATE courses SET subject_id=? WHERE id=? AND subject_id IS NULL", (hit, course_id))


def save(doc: dict) -> None:
    """Keep a document, bring what is finished to the campus and write its syllabus."""
    known = _publish(doc)
    done = doc.get("status") == "complete"
    _put(doc, known, _audit.course(doc)["score"] if done else None)
    if doc.get("modules") and (done or doc.get("status") == "planning"):
        write_syllabus(doc)


def put(doc: dict) -> dict:
    """For Seed, which can write courses with its own models: keep a whole document."""
    if live(doc["course_id"]):
        raise DeskError("The University is writing this course itself just now.")
    save(_w.finish(doc))
    return state(doc["course_id"])


def put_step(course_id: str, step: str, part: dict) -> dict:
    """The one part of a course that a step has written. Several computers can send theirs at the same time: each change
    is made on the newest document, and made again if another one was quicker."""
    if live(course_id):
        raise DeskError("The University is writing this course itself just now.")
    for attempt in range(200):
        r = _row(course_id)
        if r is None:
            raise DeskError(f"There is no course {course_id} at the desk.")
        doc = json.loads(r["doc"])
        _w.put_piece(doc, step, part)
        if doc.get("status") == "writing" and not _w.steps(doc):
            doc["status"] = "complete"
        _w.finish(doc)
        with tx() as con:
            ok = con.execute("UPDATE course_docs SET doc=?, title=?, subject=?, status=?, updated=? WHERE course_id=? AND updated=?",
                             (json.dumps(doc, ensure_ascii=False), doc.get("title") or r["title"], doc.get("subject") or "", doc.get("status"), max(time.time(), r["updated"] + 1e-3), course_id, r["updated"])).rowcount
        if ok:
            known = _publish(doc)
            with tx() as con:
                con.execute("UPDATE course_docs SET published=? WHERE course_id=?", (json.dumps(known), course_id))
            if doc.get("status") in ("planning", "complete") and doc.get("modules"):
                write_syllabus(doc)
            return state(course_id)
        time.sleep(0.01 * (attempt % 10 + 1))
    raise DeskError("The course is being changed by too many at once; send the step again.")


def _edit(course_id: str, change: Callable[[dict], None]) -> dict:
    if live(course_id):
        raise DeskError("This course is being written just now. Wait for it or stop it first.")
    doc = get(course_id)
    change(doc)
    save(doc)
    return doc


def forget(course_id: str) -> None:
    """After the student deleted a course: the desk no longer lists it, and its syllabus is put away."""
    r = _row(course_id)
    with tx() as con:
        con.execute("DELETE FROM course_docs WHERE course_id=?", (course_id,))
        con.execute("DELETE FROM course_asks WHERE course_id=? AND state='waiting'", (course_id,))
        con.execute("UPDATE course_work SET stop=1 WHERE lane=?", (course_id,))
    if r:
        for f in _syllabus_files(json.loads(r["doc"])).values():
            _put_away(f)
        _syllabus_index()


# ─── What a student does ──────────────────────────────────────────────────────

def _usual() -> dict[str, Any]:
    """What the student has said once for all courses, on the page Profile."""
    hours = get_setting("usual_hours", "")
    return {k: v for k, v in (("learner", get_setting("student_preferences", "")), ("level", get_setting("usual_level", "")), ("hours_per_week", int(hours) if hours.isdigit() else "")) if v != ""}


def form() -> dict[str, Any]:
    """The questions of a course plan, the recommended values and what each size really means."""
    usual = {**_w.DEFAULTS, **{k: v for k, v in _usual().items() if k != "learner"}}
    speed = float(get_setting("course_tokens_per_s", "0") or 0)
    sizes = []
    for k in _load.SIZES:
        p = _load.plan(k, usual["level"], usual["hours_per_week"])
        sizes.append({"size": k, "label": p["size_label"], "lectures": p["lectures"], "hours": p["hours"]["total"], "credits": p["credits"], "writing_time": _load.writing_time(p, speed)})
    return {"fields": _w.FORM, "defaults": usual, "sizes": sizes}


def estimate(answers: dict) -> dict[str, Any]:
    """The workload of a course before anything is written."""
    f = _w.clean_form({"topic": "course", **_usual(), **{k: v for k, v in answers.items() if v}})
    p = _load.plan(f["size"], f["level"], f["hours_per_week"])
    return {**p, "writing_time": _load.writing_time(p, float(get_setting("course_tokens_per_s", "0") or 0))}


def recommend(answers: dict, model: "Model | None" = None) -> dict[str, Any]:
    """Fill what the student left blank. Their own answers stay."""
    if not str(answers.get("topic") or "").strip():
        raise DeskError("Say what the course is about.")
    m = model or Model()
    f, why = _w.Writer(m.text, m.json).fill_form({**_usual(), **{k: v for k, v in answers.items() if v not in (None, "")}})
    return {"form": f, "why": why}


def plan_course(answers: dict, fill: bool = True, auto: bool = False, videos: bool = False, sources: list | None = None, begin: bool = True) -> dict[str, Any]:
    """Start a course from the form. It is planned first; then it waits for the student to approve the syllabus,
    unless auto is set. fill: blanks are answered by the model instead of the usual values."""
    if not str(answers.get("topic") or "").strip():
        raise DeskError("Say what the course is about.")
    answers = {**_usual(), **{k: v for k, v in answers.items() if v not in (None, "")}}
    doc = _w.new_course(answers)
    given = {k: v for k, v in answers.items() if v not in (None, "")}
    doc.update(auto=bool(auto), videos=bool(videos), fill=given if fill else None, research=[s for s in sources or [] if s])
    _put(doc)
    if begin:
        start(doc["course_id"])
    return state(doc["course_id"])


def approve(course_id: str, edits: dict | None = None) -> dict[str, Any]:
    """The student agrees to the syllabus, if they like with changes: {"title", "drop": [ids], "rename": {id: title},
    "add": what should be added}. Then the course is written."""
    e = edits or {}

    def change(doc: dict) -> None:
        if doc.get("status") != "planning":
            raise DeskError("This course is already approved.")
        if not doc.get("modules") or _w.steps(doc):
            raise DeskError("The plan is not finished yet.")
        doc["title"] = str(e.get("title") or doc["title"]).strip()[:200]
        for i, name in (e.get("rename") or {}).items():
            m, lec = _w.find(doc, i)
            if (lec or m) and str(name).strip():
                (lec or m)["title"] = str(name).strip()[:200]
        gone = set(e.get("drop") or [])
        for m in doc["modules"]:
            m["lectures"] = [x for x in m["lectures"] if x["lecture_id"] not in gone]
        doc["modules"] = [m for m in doc["modules"] if m["module_id"] not in gone and m["lectures"]]
        if not doc["modules"]:
            raise DeskError("At least one lecture has to stay.")
        for m in doc["modules"]:
            m["planned"] = len(m["lectures"])
        doc["load"].update(lectures=len(_w.lectures(doc)), modules=len(doc["modules"]))
        doc["status"] = "writing"
    _edit(course_id, change)
    if str(e.get("add") or "").strip():
        return ask(course_id, "expand", "course", str(e["add"]))
    start(course_id)
    return state(course_id)


def ask(course_id: str, do: str, target: str = "", request: str = "", amount: int = 0, size: str = "", **more: Any) -> dict[str, Any]:
    """Ask for something to be done with a course: see DO. It is done in the background, in the order it was asked."""
    if do not in DO:
        raise DeskError(f"The desk cannot do \"{do}\". It can do: {', '.join(DO)}.")
    doc = get(course_id)
    if target and target != "course" and _w.find(doc, target)[0] is None:
        raise DeskError(f"Nothing in \"{doc.get('title')}\" is called {target}.")
    if doc.get("status") == "planning" and do not in ("replan", "prerequisites", "expand"):
        raise DeskError("Approve the syllabus first.")
    if _row(course_id) is None:
        _put(doc, _seen(course_id))
    lane = RENDER if do == RENDER else course_id
    what = json.dumps({"do": do, "target": target, "request": request, "amount": int(amount or 0), "size": str(size or ""), **more}, sort_keys=True)
    with tx() as con:
        same = con.execute("SELECT id FROM course_asks WHERE lane=? AND course_id=? AND ask=? AND state='waiting'", (lane, course_id, what)).fetchone()
        n = same["id"] if same else con.execute("INSERT INTO course_asks (lane,course_id,ask,created) VALUES (?,?,?,?)", (lane, course_id, what, time.time())).lastrowid
    start(lane)
    return {**state(course_id), "ask": n}


def _seen(course_id: str) -> dict:
    """An adopted course starts with what the campus has, so that only real changes are written to it."""
    with tx() as con:
        rows = con.execute("SELECT id, data FROM lectures WHERE course_id=?", (course_id,)).fetchall()
    return {r["id"]: {"all": "", "video": _sha((json.loads(r["data"] or "{}") or {}).get("video_recipe"))} for r in rows}


def audit(course_id: str) -> dict[str, Any]:
    """What the course really contains, what is wrong with it, and which steps repair it."""
    doc = get(course_id)
    a = _audit.course(doc)
    with tx() as con:
        con.execute("UPDATE course_docs SET score=? WHERE course_id=?", (a["score"], course_id))
    return {"course_id": course_id, "title": doc.get("title"), **a}


def readiness(course_id: str) -> list[dict]:
    """What a course needs before its first lecture, and which of it the student's finished courses cover."""
    from core.database import course_completion_pct, get_all_courses
    known: list[str] = []
    for c in get_all_courses():
        if c["id"] != course_id and course_completion_pct(c["id"]) >= 80:
            d = get(c["id"])
            known += [str(d.get("title")), *map(str, d.get("learning_outcomes") or [])] + [t for x in _w.lectures(d) for t in [x["title"], *x.get("core_terms", []), *x.get("learning_objectives", [])]]
    return _w.readiness(get(course_id), known)


# ─── Looking ──────────────────────────────────────────────────────────────────

def state(course_id: str) -> dict[str, Any]:
    """Where a course stands, in numbers and in one sentence."""
    r = _row(course_id)
    d = json.loads(r["doc"]) if r else get(course_id)
    p = _w.progress(d)
    with tx() as con:
        w = con.execute("SELECT * FROM course_work WHERE lane=?", (course_id,)).fetchone()
        waiting = con.execute("SELECT COUNT(*) AS n FROM course_asks WHERE lane=? AND state='waiting'", (course_id,)).fetchone()["n"]
        last = con.execute("SELECT id, ask, state, result FROM course_asks WHERE course_id=? AND state!='waiting' ORDER BY id DESC LIMIT 1", (course_id,)).fetchone()
        campus = con.execute("SELECT COUNT(*) AS n FROM lectures WHERE course_id=?", (course_id,)).fetchone()["n"]
    working = bool(w) and _alive(dict(w))
    status = d.get("status")
    planned = status == "planning" and p["done"] >= p["total"]
    if working:
        text = w["note"] or "starting"
    elif w and w["error"]:
        text = w["error"]
    elif planned:
        text = "The syllabus is ready. Read it and approve it."
    elif r is None:
        text = "On campus. The desk has not worked on it yet."
    elif status == "complete" and not p["left"]:
        text = "Complete."
    elif d.get("trouble"):
        reasons = "; ".join(dict.fromkeys(str(x) for x in (d.get("trouble_why") or {}).values()))[:300]
        text = f"{len(d['trouble'])} steps could not be done" + (f" ({reasons})" if reasons else "") + ". Press Continue to try them again; a larger AI model often manages what a small one does not."
    else:
        text = f"Stopped with {len(p['left'])} steps left."
    return {"course_id": course_id, "title": d.get("title") or (d.get("form") or {}).get("topic", ""), "subject": d.get("subject") or "Other", "level": d.get("level"), "status": status if r else "imported",
            "done": p["done"], "total": p["total"], "working": working, "error": (w["error"] or "") if w and not working else "", "text": text, "waiting": waiting, "needs_approval": planned and not working,
            "lectures": len(_w.lectures(d)), "ready": campus, "on_campus": campus > 0, "credits": d.get("credits") if status == "complete" or not r else (d.get("load") or {}).get("credits"),
            "in_words": _load.in_words(d["measured"]) if d.get("measured") else "", "score": (r or {}).get("score"), "kind": (r or {}).get("kind") or "imported", "parent": d.get("parent_course_id") or d.get("bridge_for"),
            "last_ask": {**json.loads(last["ask"]), "state": last["state"], "result": last["result"]} if last else None}


def courses(subject: str = "") -> list[dict]:
    """Every course, the desk's and the imported ones, sorted by subject and title."""
    with tx() as con:
        ids = [r["course_id"] for r in con.execute("SELECT course_id FROM course_docs").fetchall()]
        ids += [r["id"] for r in con.execute("SELECT id FROM courses").fetchall() if r["id"] not in set(ids)]
    out = [c for c in map(state, ids) if subject.lower() in c["subject"].lower()]
    return sorted(out, key=lambda c: (c["subject"].lower(), str(c["title"]).lower()))


def renders() -> dict[str, Any]:
    """The video queue: what is being rendered, what waits, what was done last."""
    with tx() as con:
        w = con.execute("SELECT * FROM course_work WHERE lane=?", (RENDER,)).fetchone()
        rows = con.execute("SELECT * FROM course_asks WHERE lane=? ORDER BY id DESC LIMIT 60", (RENDER,)).fetchall()
    jobs = [{"id": r["id"], "course_id": r["course_id"], **json.loads(r["ask"]), "state": r["state"], "result": r["result"]} for r in rows]
    on = bool(w) and _alive(dict(w))
    return {"working": on, "note": w["note"] if on else "", "part": (w["part"] or 0.0) if on else 0.0, "waiting": [j for j in jobs if j["state"] == "waiting"][::-1], "last": [j for j in jobs if j["state"] in ("done", "failed")][:20]}


def page(course_id: str, answers: bool = False) -> str:
    """The whole course as a page to read."""
    return _reader.page(get(course_id), answers=answers)["html"]


def textbook(course_id: str, answers: bool = True) -> Path:
    """The course's text as one HTML book in the exports folder; a browser prints it to PDF."""
    doc = get(course_id)
    out = paths.EXPORTS / _w.slug(course_id, 80) / f"{_w.slug(doc.get('title') or 'textbook', 60)}-textbook.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(_reader.textbook(doc, answers), encoding="utf-8")
    return out


# ─── The syllabus, on the student's own disk ──────────────────────────────────

def _syllabus_dir() -> Path:
    return paths.DATA / "syllabi"


def _syllabus_files(doc: dict) -> dict[str, Path]:
    folder = _syllabus_dir() / (re.sub(r"[^\w &+-]+", "", str(doc.get("subject") or "")).strip(" _")[:60] or "Other")
    name = f"{_w.slug(doc.get('title') or 'course', 60)}-{_sha(doc['course_id'])[:6]}"
    return {k: folder / f"{name}.{k}" for k in ("html", "md", "json")}


def _put_away(f: Path) -> None:
    """A syllabus that is no longer current is kept, out of the way."""
    if f.is_file():
        old = _syllabus_dir() / "_old"
        old.mkdir(parents=True, exist_ok=True)
        f.replace(old / f.name)


def write_syllabus(doc: dict) -> dict[str, str]:
    s, files = _w.syllabus(doc), _syllabus_files(doc)
    for f in list(_syllabus_dir().glob(f"[!_]*/*-{_sha(doc['course_id'])[:6]}.*")):  # renamed, or moved to another subject
        if f not in files.values():
            _put_away(f)
    files["html"].parent.mkdir(parents=True, exist_ok=True)
    files["html"].write_text(_reader.syllabus_html(s), encoding="utf-8")
    files["md"].write_text(_reader.markdown(s), encoding="utf-8")
    files["json"].write_text(json.dumps(s, indent=1, ensure_ascii=False), encoding="utf-8")
    _syllabus_index()
    return {k: str(v) for k, v in files.items()}


def syllabi(subject: str = "") -> list[dict]:
    """Every syllabus on this computer, sorted by subject and title."""
    out = []
    for f in _syllabus_dir().glob("[!_]*/*.json"):
        try:
            s = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out.append({"course_id": s.get("course_id"), "title": s.get("title"), "subject": s.get("subject") or "Other", "level": s.get("level"), "credits": s.get("credits"), "weeks": s.get("weeks"), "status": s.get("status"), "file": str(f.with_suffix(".html"))})
    return sorted((x for x in out if subject.lower() in x["subject"].lower()), key=lambda x: (x["subject"].lower(), str(x["title"]).lower()))


def _syllabus_index() -> None:
    from html import escape
    by: dict[str, list[dict]] = {}
    for x in syllabi():
        by.setdefault(x["subject"], []).append(x)
    folder = _syllabus_dir()
    folder.mkdir(parents=True, exist_ok=True)
    body = "<h1>My syllabi</h1>" + "".join(f"<h2>{escape(s)}</h2><ul>" + "".join(f'<li><a href="{escape(Path(x["file"]).relative_to(folder).as_posix())}">{escape(str(x["title"]))}</a> ({escape(str(x["level"]))})</li>' for x in xs) + "</ul>" for s, xs in by.items())
    (folder / "index.html").write_text(_reader.shell("My syllabi", body), encoding="utf-8")


def syllabus(course_id: str) -> dict[str, Any]:
    """A course's syllabus: as data, as text to read, and where its files are."""
    doc = get(course_id)
    s = _w.syllabus(doc)
    return {"syllabus": s, "markdown": _reader.markdown(s), "html": _reader.syllabus_html(s), "files": write_syllabus(doc)}


# ─── The model ────────────────────────────────────────────────────────────────

class Model:
    """The configured model as the two functions the writer needs. It also learns how fast the model is."""

    def __init__(self) -> None:
        from llm import providers
        self.api, self.cfg = providers, providers.cfg_from_settings()
        self.name, self._chars, self._begun, self._told = f"{self.cfg.provider}/{self.cfg.model}", 0, time.time(), 0.0

    def _count(self, chars: int) -> None:
        self._chars += chars
        spent = time.time() - self._begun
        if spent > 60 and time.time() - self._told > 60:  # how long the next course will take is told from this
            self._told = time.time()
            set_setting("course_tokens_per_s", f"{self._chars / 4 / spent:.1f}")

    def text(self, system: str, user: str, purpose: str, max_tokens: int) -> str:
        r = self.api.complete_text(self.cfg, system, user, max_tokens)
        self._count(len(r))
        return r

    def json(self, system: str, user: str, schema: dict, purpose: str, max_tokens: int) -> dict:
        r = self.api.complete_json(self.cfg, system, user, schema, max_tokens)
        self._count(len(json.dumps(r)))
        return r


# ─── The worker ───────────────────────────────────────────────────────────────

def _alive(w: dict) -> bool:
    if w.get("state") != "running" or time.time() - (w.get("beat") or 0) > STALE_S:
        return False
    import psutil
    return psutil.pid_exists(int(w.get("pid") or 0))


def live(lane: str) -> bool:
    with tx() as con:
        w = con.execute("SELECT * FROM course_work WHERE lane=?", (lane,)).fetchone()
    return bool(w) and _alive(dict(w))


def start(lane: str) -> bool:
    """Start a worker program for a lane, unless one is at it. A running one sees new requests by itself."""
    with tx() as con:
        con.execute("UPDATE course_work SET stop=0, error='' WHERE lane=?", (lane,))
    if live(lane) or os.environ.get("GFU_DESK") == "manual":  # tests, and Seed when it does the work itself
        return False
    paths.LOGS.mkdir(parents=True, exist_ok=True)
    how: dict[str, Any] = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    with open(paths.LOGS / "course_desk.log", "a", encoding="utf-8") as log:
        subprocess.Popen([sys.executable, "-m", "core.course_desk", "work", lane], cwd=str(paths.ROOT), stdin=subprocess.DEVNULL, stdout=log, stderr=log, env={**os.environ, "PYTHONIOENCODING": "utf-8"}, **how)
    return True


def stop(lane: str) -> None:
    """Stop after the step that is being done. Everything written so far is kept."""
    with tx() as con:
        con.execute("UPDATE course_work SET stop=1, note='stopping after this step' WHERE lane=?", (lane,))


def resume_all() -> list[str]:
    """After the computer or the app was closed in the middle: go on with what was being done."""
    with tx() as con:
        lanes = {r["lane"] for r in con.execute("SELECT lane FROM course_work WHERE state='running' AND stop=0").fetchall()}
        lanes |= {r["lane"] for r in con.execute("SELECT DISTINCT lane FROM course_asks WHERE state IN ('waiting','working')").fetchall()}
        lanes -= {r["lane"] for r in con.execute("SELECT lane FROM course_work WHERE stop=1 OR error!=''").fetchall()}  # stopped on purpose, or waiting for the student
    return [x for x in sorted(lanes) if not live(x) and start(x)]


class _Lane:
    """The claim on a lane, kept alive by a heartbeat while the work goes on."""

    def __init__(self, lane: str):
        self.lane, self.pid, self._end, self._looked, self._stop, self._asked = lane, os.getpid(), threading.Event(), 0.0, False, False

    def claim(self) -> bool:
        now = time.time()
        with tx() as con:
            con.execute("BEGIN IMMEDIATE")
            w = con.execute("SELECT * FROM course_work WHERE lane=?", (self.lane,)).fetchone()
            if w and _alive(dict(w)):
                return False
            con.execute("INSERT OR REPLACE INTO course_work (lane,pid,state,step,note,part,beat,started,stop,error) VALUES (?,?,'running','','starting',0,?,?,0,'')", (self.lane, self.pid, now, now))
            con.execute("UPDATE course_asks SET state='waiting' WHERE lane=? AND state='working'", (self.lane,))  # the last worker died in the middle of it
        threading.Thread(target=self._beat, daemon=True).start()
        return True

    def _beat(self) -> None:
        while not self._end.wait(15):
            try:
                self.set()
            except Exception:  # noqa: BLE001  the database is busy: the next beat comes
                pass

    def set(self, **fields: Any) -> None:
        fields["beat"] = time.time()
        with tx() as con:
            con.execute(f"UPDATE course_work SET {', '.join(k + '=?' for k in fields)} WHERE lane=? AND pid=?", (*fields.values(), self.lane, self.pid))

    def pause(self) -> bool:
        """True when the writing should pause: it was stopped, or something new was asked."""
        if time.time() - self._looked > 2:
            with tx() as con:
                w = con.execute("SELECT stop FROM course_work WHERE lane=?", (self.lane,)).fetchone()
                n = con.execute("SELECT COUNT(*) AS n FROM course_asks WHERE lane=? AND state='waiting'", (self.lane,)).fetchone()["n"]
            self._stop, self._asked, self._looked = bool(w and w["stop"]), n > 0, time.time()
        return self._stop or self._asked

    def stopped(self) -> bool:
        self._looked = 0.0
        self.pause()
        return self._stop

    def next(self) -> dict | None:
        with tx() as con:
            con.execute("BEGIN IMMEDIATE")
            r = con.execute("SELECT * FROM course_asks WHERE lane=? AND state='waiting' ORDER BY id LIMIT 1", (self.lane,)).fetchone()
            if r:
                con.execute("UPDATE course_asks SET state='working' WHERE id=?", (r["id"],))
        self._looked = 0.0
        return dict(r) if r else None

    def done(self, ask_id: int, ok: bool, result: str) -> None:
        with tx() as con:
            con.execute("UPDATE course_asks SET state=?, result=?, done=? WHERE id=?", ("done" if ok else "failed", result[:2000], time.time(), ask_id))

    def end(self, error: str = "") -> None:
        self._end.set()
        self.set(state="idle", note="", error=error[:500])


def work(lane: str, model: Any = None) -> str:
    """Do everything a lane has to do; returns the error that ended it, if any."""
    me = _Lane(lane)
    if not me.claim():
        return ""
    error = ""
    try:
        error = _render_lane(me) if lane == RENDER else _course_lane(me, model or Model())
    except Exception as e:  # noqa: BLE001  whatever it was, the student has to see it
        error = f"{type(e).__name__}: {e}"
        from core.logger import log_error
        log_error(f"course desk {lane}: {error}", category="course", error_id="COURSE_DESK")
    finally:
        me.end(error)
    return error


def _course_lane(me: _Lane, model: Any) -> str:
    doc = get(me.lane)
    doc["model"] = getattr(model, "name", "") or doc.get("model", "")
    doc.pop("claimed_credits", None)  # from here on it says what it measures

    def keep(d: dict) -> None:
        save(d)
        p = _w.progress(d)
        me.set(step=str(len(p["left"])), part=round(p["done"] / max(p["total"], 1), 3))
    w = _w.Writer(model.text, model.json, save=keep, say=lambda t: me.set(note=t[:300]), stop=me.pause)
    while not me.stopped():
        a = me.next()
        if a:
            what = json.loads(a["ask"])
            me.set(note=f"{what['do']}: {what.get('request') or what.get('target') or doc.get('title')}"[:200])
            try:
                me.done(a["id"], True, _do(w, doc, what))
            except Exception as e:  # noqa: BLE001
                me.done(a["id"], False, str(e) or type(e).__name__)
                if getattr(e, "fatal", False):
                    return str(e)
            continue
        if doc.get("fill") is not None:
            me.set(note="filling in the rest of the form")
            try:
                f, why = w.fill_form(doc["fill"])
                fresh = _w.new_course(f, course_id=doc["course_id"])
                doc.update(form=fresh["form"], load=fresh["load"], level=fresh["level"], why=why)
            except Exception as e:  # noqa: BLE001  the usual values are there already
                if getattr(e, "fatal", False):
                    return str(e)
            doc["fill"] = None
            keep(doc)
        if _w.steps(doc):
            doc.pop("trouble", None)
            w.write(doc, workers=max(1, int(get_setting("course_workers", "2") or 2)))
            if w.fault:
                return w.fault
            if _w.steps(doc) and not doc.get("trouble"):
                continue  # stopped, or something was asked meanwhile
        if doc.get("status") == "planning" and doc.get("modules") and not _w.steps(doc):
            if doc.get("prerequisites") is None:
                me.set(note="what you should know before")
                try:
                    w.run(doc, "prerequisites:course")
                except Exception:  # noqa: BLE001  helpful, not necessary
                    doc["prerequisites"] = []
            if doc.get("auto"):
                doc["status"] = "writing"
                keep(doc)
                continue
        elif doc.get("status") == "writing" and not _w.steps(doc):
            doc["status"] = "complete"
        videos = doc.get("status") == "complete" and doc.pop("videos", False)
        keep(_w.finish(doc))
        if videos:
            ask(doc["course_id"], RENDER, "course")
        me.pause()
        if not me._asked:
            return ""
    return ""


def _do(w: _w.Writer, doc: dict, a: dict) -> str:
    do, target = a["do"], a.get("target") or "course"
    cid = doc["course_id"]
    if do == "expand":
        size = lambda: (len(_w.lectures(doc)), sum(len(x.get("sections") or []) for x in _w.lectures(doc)))  # noqa: E731
        before = size()
        w.expand(doc, target, a.get("request", ""), a.get("amount") or 0)
        after = size()
        return f"{after[0] - before[0]} new lectures planned" if after[0] > before[0] else f"{after[1] - before[1]} new sections planned"
    if do == "rewrite":
        return f"{len(w.rewrite(doc, target, a.get('request', ''), a.get('section', '')))} steps to do"
    if do == "grow":
        return f"{len(w.grow(doc, a.get('size') or '1'))} steps to do"
    if do == "repair":
        left = w.repair(doc, "" if target == "course" else target)
        return f"{len(left)} steps to do" if left else "Nothing that writing can repair was found."
    if do == "prerequisites":
        w.run(doc, "prerequisites:course")
        return f"{len(doc.get('prerequisites') or [])} found"
    if do == "replan":
        if any(s.get("text") for x in _w.lectures(doc) for s in x.get("sections") or []):
            raise DeskError("This course is written already. Expand it, or start a new one.")
        f = {**doc["form"], **{k: v for k, v in (a.get("form") or {}).items() if v not in (None, "")}}
        if a.get("request"):
            f["must_include"] = "; ".join(x for x in (f.get("must_include"), a["request"]) if x)
        fresh = _w.new_course(f, course_id=cid)
        doc.update({k: fresh[k] for k in ("form", "load", "level", "modules", "title", "description", "status", "prerequisites", "learning_outcomes")})
        w.save(doc)
        return "planned again"
    if do == "jargon":
        new = w.jargon(doc)
    elif do == "decompose":
        new = w.decompose(doc, target, a.get("size", ""))
    elif do == "bridge":
        topics = [t for t in re.split(r"\s*[;\n]\s*", a.get("request", "")) if t] or [p["topic"] for p in readiness(cid) if not p["covered"]]
        if not topics:
            raise DeskError("You already know what this course needs.")
        new = _w.bridge(doc, topics)
    elif do == "next":
        new = _w.sequel(doc)
    else:
        raise DeskError(f"The desk cannot do \"{do}\".")
    if do != "jargon" and _row(new["course_id"]):
        return f"{new['course_id']}: this course exists already"
    new.update(auto=do == "bridge", fill=None)
    if not new.get("subject"):
        new["subject"] = doc.get("subject", "")
    save(new)
    if new["status"] != "complete":
        start(new["course_id"])
    return f"{new['course_id']}: {new.get('title') or new['form']['topic']}"


def _render_lane(me: _Lane) -> str:
    from media.output_paths import EXPORTS_ROOT, get_full_video_path
    from media.video_engine import render_lecture, storyboard
    while not me.stopped():
        a = me.next()
        if not a:
            return ""
        what = json.loads(a["ask"])
        try:
            doc = get(a["course_id"])
            m, lec = _w.find(doc, what.get("target") or "course")
            todo = [(x, y) for x in doc["modules"] for y in x["lectures"] if (lec is None or y is lec) and (m is None or x is m) and _load.scenes_of(y)]
            if not todo:
                raise DeskError("There is nothing to render yet: the lecture's video is not written.")
            out: list[str] = []
            for i, (mod, x) in enumerate(todo):
                if me.stopped():
                    raise DeskError("stopped")
                data = {**x, "course_id": doc["course_id"], "module_id": mod["module_id"], "course_title": doc["title"], "module_title": mod["title"]}
                said = [0.0]

                def say(part: float, text: str, i=i, x=x, said=said) -> None:
                    if time.time() - said[0] > 1 or part >= 1:
                        said[0] = time.time()
                        me.set(note=f"{x['title']} ({i + 1} of {len(todo)}): {text}"[:300], part=round((i + part) / len(todo), 3))
                if what.get("quality") == "storyboard":
                    out.append(str(storyboard(data, get_full_video_path(data, EXPORTS_ROOT).with_name(f"{x['lecture_id']}_storyboard.png"))))
                else:
                    out += map(str, render_lecture(data, EXPORTS_ROOT, quality=str(what.get("quality") or ""), progress=say))
            me.done(a["id"], True, "\n".join(out))
        except Exception as e:  # noqa: BLE001  one lecture that fails must not stop the others
            me.done(a["id"], False, str(e) or type(e).__name__)
    return ""


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "work":
        print(time.strftime("%Y-%m-%d %H:%M:%S"), sys.argv[2], work(sys.argv[2]) or "done", flush=True)
    else:
        sys.exit("usage: python -m core.course_desk work <course id | render>")
