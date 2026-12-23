"""Agent tools for whole courses. All of them talk to the course desk: a tool asks, the desk does the work in the background."""
from __future__ import annotations

from llm.tool_registry import register


def _p(required: list[str], **props: tuple[str, str]) -> dict:
    return {"type": "object", "properties": {k: {"type": t, "description": d} for k, (t, d) in props.items()}, "required": required}


COURSE = ("string", "ID of the course")
PLACE = ("string", "ID of a module or lecture; empty = the whole course")


def _ask(course_id: str, do: str, target: str = "", request: str = "", amount: int = 0, size: str = "", **more) -> dict:
    from core import course_desk as desk
    try:
        s = desk.ask(course_id, do, target, request, int(amount or 0), size, **more)
    except desk.DeskError as e:
        return {"status": "error", "message": str(e)}
    return {"status": "ok", "message": "It is being done in the background. course_status tells how far it is.", "course": _short(s)}


def _short(s: dict) -> dict:
    return {k: s.get(k) for k in ("course_id", "title", "subject", "status", "text", "done", "total", "ready", "lectures", "needs_approval", "working", "waiting", "error", "last_ask")}


@register(name="plan_course", category="course", description="Plan a new course: a syllabus is made first and waits for approval (approve_course), unless write_now is true. What the student did not say is left out: good values are recommended.",
          parameters=_p(["topic"], topic=("string", "What the student wants to learn, in their words"), goal=("string", "What it is for"), level=("string", "For example High school, Undergraduate, Graduate"),
                        size=("string", "mini (one evening), short, half, full (3 credits) or double"), hours_per_week=("number", "Hours a week the student has"), know=("string", "What the student knows already"),
                        must_include=("string", "Topics that must be in it"), leave_out=("string", "Topics to leave out"), write_now=("boolean", "Write it at once, without waiting for approval"), videos=("boolean", "Render the videos too")))
def plan_course(topic: str, write_now: bool = False, videos: bool = False, **form) -> dict:
    from core import course_desk as desk
    try:
        return {"status": "ok", "course": _short(desk.plan_course({"topic": topic, **form}, fill=True, auto=bool(write_now), videos=bool(videos)))}
    except (desk.DeskError, ValueError) as e:
        return {"status": "error", "message": str(e)}


@register(name="approve_course", category="course", description="The student agrees to a planned syllabus: the course is written. Changes can be given with it.",
          parameters=_p(["course_id"], course_id=COURSE, add=("string", "A topic that is missing: a module for it is added"), title=("string", "Another title")))
def approve_course(course_id: str, add: str = "", title: str = "") -> dict:
    from core import course_desk as desk
    try:
        return {"status": "ok", "course": _short(desk.approve(course_id, {"add": add, "title": title}))}
    except desk.DeskError as e:
        return {"status": "error", "message": str(e)}


@register(name="course_status", category="course", description="How far a course is, what it really contains and what is waiting. Without an ID: all courses, sorted by subject.", parameters=_p([], course_id=COURSE))
def course_status(course_id: str = "") -> dict:
    from core import course_desk as desk
    try:
        return {"status": "ok", "course": _short(desk.state(course_id))} if course_id else {"status": "ok", "courses": [_short(c) for c in desk.courses()][:80]}
    except desk.DeskError as e:
        return {"status": "error", "message": str(e)}


@register(name="get_syllabus", category="course", description="The syllabus of a course as text, and the files where it is kept on the student's computer. Without an ID: the list of all syllabi by subject.", parameters=_p([], course_id=COURSE))
def get_syllabus(course_id: str = "") -> dict:
    from core import course_desk as desk
    try:
        if not course_id:
            return {"status": "ok", "syllabi": desk.syllabi()}
        s = desk.syllabus(course_id)
        return {"status": "ok", "syllabus": s["markdown"], "files": s.get("files")}
    except desk.DeskError as e:
        return {"status": "error", "message": str(e)}


@register(name="audit_course", category="course", description="Measure what a course really contains (hours, credits, words, exercises) and list its faults. Changes nothing.", parameters=_p(["course_id"], course_id=COURSE))
def audit_course(course_id: str) -> dict:
    from core import course_desk as desk
    try:
        r = desk.audit(course_id)
    except desk.DeskError as e:
        return {"status": "error", "message": str(e)}
    return {"status": "ok", "score": r["score"], "contains": r["in_words"], "faults": len(r["problems"]), "first_faults": r["problems"][:15]}


@register(name="repair_course", category="course", description="Repair what audit_course found: missing text, exercises, quizzes, homework, exams and video scenes are written. What is good stays.", parameters=_p(["course_id"], course_id=COURSE))
def repair_course(course_id: str) -> dict:
    return _ask(course_id, "repair")


@register(name="expand_course", category="course", description="Add to a course: sections to a lecture, lectures to a module, modules to the course.",
          parameters=_p(["course_id", "request"], course_id=COURSE, target=PLACE, request=("string", "What should be added"), amount=("integer", "How many sections, lectures or modules (1 to 10)")))
def expand_course(course_id: str, request: str, target: str = "", amount: int = 1) -> dict:
    return _ask(course_id, "expand", target, request, amount or 1)


@register(name="rewrite_lecture", category="course", description="Write a lecture, or one section of it, again in another way.",
          parameters=_p(["course_id", "lecture_id", "request"], course_id=COURSE, lecture_id=("string", "ID of the lecture"), section=("string", "Heading of the section; empty = the whole lecture"), request=("string", "How it should be different")))
def rewrite_lecture(course_id: str, lecture_id: str, request: str, section: str = "") -> dict:
    return _ask(course_id, "rewrite", lecture_id, request, section=section)


@register(name="decompose_course", category="course", description="Make a module (or, without a target, every module) of a course a deeper course of its own. The new syllabus waits for approval.",
          parameters=_p(["course_id"], course_id=COURSE, target=("string", "ID of the module"), size=("string", "mini, short, half, full or double")))
def decompose_course(course_id: str, target: str = "", size: str = "half") -> dict:
    from core import course_desk as desk
    if target:
        return _ask(course_id, "decompose", target, size=size)
    try:
        mods = [m["module_id"] for m in desk.get(course_id)["modules"]]
    except desk.DeskError as e:
        return {"status": "error", "message": str(e)}
    out = [_ask(course_id, "decompose", m, size=size) for m in mods]
    return next((r for r in out if r["status"] != "ok"), out[-1] if out else {"status": "error", "message": "The course has no modules."})


@register(name="generate_jargon_course", category="course", description="Make the terminology course of a course: every term with its meaning, use, and what it is confused with, with quizzes.", parameters=_p(["course_id"], course_id=COURSE))
def generate_jargon_course(course_id: str) -> dict:
    return _ask(course_id, "jargon")


@register(name="course_prerequisites", category="course", description="What a course takes for granted, and which of it the student has not covered. With write_bridge a short preparatory course for the gaps is written.",
          parameters=_p(["course_id"], course_id=COURSE, write_bridge=("boolean", "Write the preparatory course for what is missing")))
def course_prerequisites(course_id: str, write_bridge: bool = False) -> dict:
    from core import course_desk as desk
    try:
        needs = desk.readiness(course_id)
    except desk.DeskError as e:
        return {"status": "error", "message": str(e)}
    if not needs:
        return _ask(course_id, "prerequisites")
    gaps = [p["topic"] for p in needs if not p["covered"]]
    if write_bridge and gaps:
        return _ask(course_id, "bridge", request="; ".join(gaps))
    return {"status": "ok", "needs": needs, "not_covered": gaps}


@register(name="enrich_course_narration", category="course", description="Write what is missing or thin in a course's lectures. The same as repair_course.", parameters=_p(["course_id"], course_id=COURSE))
def enrich_course_narration(course_id: str) -> dict:
    return _ask(course_id, "repair")


@register(name="advance_course_level", category="course", description="Plan the course that comes after this one: it starts where this one ends. Its syllabus waits for approval.", parameters=_p(["course_id"], course_id=COURSE))
def advance_course_level(course_id: str) -> dict:
    return _ask(course_id, "next")


@register(name="batch_render_course", category="video", description="Render the videos of a course, module or lecture in the background.",
          parameters=_p(["course_id"], course_id=COURSE, target=PLACE, quality=("string", "storyboard (one picture, seconds), draft (small) or empty for the final video")))
def batch_render_course(course_id: str, target: str = "", quality: str = "") -> dict:
    return _ask(course_id, "render", target, quality=quality)
