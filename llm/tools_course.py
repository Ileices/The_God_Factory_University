"""Course-building tool definitions for the agent tool registry."""
from __future__ import annotations

import json

from llm.tool_registry import register


@register(
    name="create_course_outline",
    description="Create an empty course by hand: title, description and module titles. To have a course planned and written, use plan_course instead.",
    parameters={
        "type": "object",
        "properties": {
            "course_id": {"type": "string", "description": "Unique course ID (e.g. CS101)"},
            "title": {"type": "string", "description": "Course title"},
            "description": {"type": "string", "description": "Course description"},
            "module_titles": {
                "type": "array",
                "items": {"type": "string"},
                "description": "List of module titles for the course",
            },
        },
        "required": ["course_id", "title", "description", "module_titles"],
    },
    category="course",
)
def create_course_outline(course_id: str, title: str, description: str,
                          module_titles: list[str]) -> dict:
    from core.database import upsert_course, upsert_module

    data = {
        "course_id": course_id,
        "title": title,
        "description": description,
        "difficulty_level": "Undergraduate",
        "modules": [],
    }
    upsert_course(course_id, title, description, 0, data)  # worth nothing before something is in it
    modules = []
    for i, module_title in enumerate(module_titles):
        module_id = f"{course_id}-M{i+1}"
        upsert_module(module_id, course_id, module_title, i, {"module_id": module_id, "title": module_title})
        modules.append({"module_id": module_id, "title": module_title})
    data["modules"] = modules
    upsert_course(course_id, title, description, 0, data)
    return {"course_id": course_id, "modules_created": len(modules)}


@register(
    name="add_module",
    description="Add a new module to an existing course.",
    parameters={
        "type": "object",
        "properties": {
            "course_id": {"type": "string"},
            "module_id": {"type": "string"},
            "title": {"type": "string"},
            "order_index": {"type": "integer"},
        },
        "required": ["course_id", "module_id", "title"],
    },
    category="course",
)
def add_module(course_id: str, module_id: str, title: str, order_index: int = 0) -> dict:
    from core.database import upsert_module

    upsert_module(module_id, course_id, title, order_index, {"module_id": module_id, "title": title})
    return {"module_id": module_id, "status": "created"}


@register(
    name="add_lecture",
    description="Add a lecture you have written completely (text and scenes) to a module. To have it written, use expand_course.",
    parameters={
        "type": "object",
        "properties": {
            "module_id": {"type": "string"},
            "course_id": {"type": "string"},
            "lecture_id": {"type": "string"},
            "title": {"type": "string"},
            "text": {"type": "string", "description": "The lecture as a textbook chapter in Markdown, 1500 words or more"},
            "learning_objectives": {"type": "array", "items": {"type": "string"}},
            "core_terms": {"type": "array", "items": {"type": "string"}},
            "scene_blocks": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "block_id": {"type": "string"},
                        "narration_prompt": {"type": "string", "description": "The exact words the student hears, 60 to 130"},
                        "on_screen": {"type": "object", "description": "The slide: layout (points, steps, table, code, compare, flow, definition ...), heading, and the fields of that layout"},
                    },
                },
            },
        },
        "required": ["module_id", "course_id", "lecture_id", "title"],
    },
    category="course",
)
def add_lecture(module_id: str, course_id: str, lecture_id: str, title: str,
                text: str = "", learning_objectives: list[str] | None = None,
                core_terms: list[str] | None = None,
                scene_blocks: list[dict] | None = None, order_index: int = 0) -> dict:
    from core.database import upsert_lecture

    data = {
        "lecture_id": lecture_id,
        "title": title,
        "text": text,
        "learning_objectives": learning_objectives or [],
        "core_terms": core_terms or [],
        "video_recipe": {"scene_blocks": scene_blocks or []},
    }
    from academics import load

    upsert_lecture(lecture_id, module_id, course_id, title, max(1, round(load.measure_lecture(data)["video_min"])), order_index, data)
    return {"lecture_id": lecture_id, "status": "created"}


@register(
    name="add_assignment",
    description="Add a quiz or homework assignment to a lecture or course.",
    parameters={
        "type": "object",
        "properties": {
            "assignment_id": {"type": "string"},
            "title": {"type": "string"},
            "lecture_id": {"type": "string"},
            "course_id": {"type": "string"},
            "type": {"type": "string", "enum": ["quiz", "homework", "essay", "code"]},
            "questions": {"type": "array", "items": {"type": "object"}},
            "max_score": {"type": "number"},
        },
        "required": ["assignment_id", "title", "type"],
    },
    category="course",
)
def add_assignment(assignment_id: str, title: str, type: str = "quiz",
                   lecture_id: str = "", course_id: str = "",
                   questions: list[dict] | None = None,
                   max_score: float = 100) -> dict:
    from core.database import save_assignment

    save_assignment({
        "id": assignment_id,
        "title": title,
        "type": type,
        "lecture_id": lecture_id,
        "course_id": course_id,
        "max_score": max_score,
        "data": {"questions": questions or []},
    })
    return {"assignment_id": assignment_id, "status": "created"}


@register(
    name="get_course_manifest",
    description="Get a compact manifest of a course (modules and lectures).",
    parameters={
        "type": "object",
        "properties": {
            "course_id": {"type": "string", "description": "The course ID to look up"},
        },
        "required": ["course_id"],
    },
    category="course",
)
def get_course_manifest(course_id: str) -> dict:
    from core.database import get_all_courses, get_modules, get_lectures

    courses = get_all_courses()
    course = next((c for c in courses if c.get("id") == course_id), None)
    if not course:
        return {"error": f"Course {course_id} not found"}
    modules = get_modules(course_id)
    result = {
        "course_id": course_id,
        "title": course.get("title", ""),
        "credits": course.get("credits") or 0,
        "modules": [],
    }
    for module in modules:
        lectures = get_lectures(module["id"])
        result["modules"].append({
            "module_id": module["id"],
            "title": module["title"],
            "lectures": [{"lecture_id": lecture["id"], "title": lecture["title"]} for lecture in lectures],
        })
    return result


@register(
    name="get_all_courses_summary",
    description="Get a summary list of all courses in the university.",
    parameters={"type": "object", "properties": {}},
    category="course",
)
def get_all_courses_summary() -> dict:
    from core.database import get_all_courses, get_modules

    courses = get_all_courses()
    result = []
    for course in courses:
        modules = get_modules(course["id"])
        result.append({
            "course_id": course["id"],
            "title": course.get("title", ""),
            "credits": course.get("credits") or 0,
            "module_count": len(modules),
        })
    return {"courses": result, "total": len(result)}


@register(
    name="validate_and_import",
    description="Validate a course JSON object against the schema and import it to the database.",
    parameters={
        "type": "object",
        "properties": {
            "course_json": {"type": "object", "description": "Full course JSON to validate and import"},
        },
        "required": ["course_json"],
    },
    category="course",
    requires_review=True,
)
def validate_and_import(course_json: dict) -> dict:
    from core.database import bulk_import_json

    raw = json.dumps(course_json)
    imported, errors = bulk_import_json(raw)
    return {"imported": imported, "errors": errors}


@register(
    name="search_courses",
    description="Search courses by keyword in title or description.",
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Search keyword"},
        },
        "required": ["query"],
    },
    category="course",
)
def search_courses(query: str) -> dict:
    from core.database import get_all_courses

    q = query.lower()
    courses = get_all_courses()
    matches = [
        {"course_id": course["id"], "title": course.get("title", "")}
        for course in courses
        if q in course.get("title", "").lower() or q in (course.get("description") or "").lower()
    ]
    return {"matches": matches, "count": len(matches)}


@register(
    name="generate_quiz_for_lecture",
    description="Generate a quiz for a specific lecture using the LLM.",
    parameters={
        "type": "object",
        "properties": {
            "lecture_id": {"type": "string"},
            "num_questions": {"type": "integer", "description": "Number of quiz questions (default 5)"},
        },
        "required": ["lecture_id"],
    },
    category="course",
)
def generate_quiz_for_lecture(lecture_id: str, num_questions: int = 5) -> dict:
    from core.database import get_lecture
    from llm.professor import Professor

    lecture = get_lecture(lecture_id)
    if not lecture:
        return {"error": f"Lecture {lecture_id} not found"}
    data = json.loads(lecture.get("data") or "{}")
    data["title"] = lecture.get("title", data.get("title", ""))
    prof = Professor()
    response = prof.generate_quiz(data, num_questions)
    if response.parsed_json:
        quiz = response.parsed_json
        saved = save_quiz_as_assignment(lecture, quiz)
        return {"status": "generated", "quiz": quiz, "assignment_id": saved}
    return {"status": "generated", "raw": response.raw_text[:500]}


def save_quiz_as_assignment(lecture: dict, quiz: dict) -> str:
    """A generated quiz becomes a real, gradable assignment of its lecture (before, it was only shown and then lost)."""
    import time as _time
    from core.database import save_assignment

    questions = []
    for q in (quiz.get("questions") or []) if isinstance(quiz, dict) else []:
        if not isinstance(q, dict):
            continue
        questions.append({"prompt": q.get("question") or q.get("prompt", ""), "choices": q.get("choices", []),
                          "correct_answer": str(q.get("answer") or q.get("correct_answer") or "").strip()[:1].upper()
                          if q.get("choices") else str(q.get("answer") or q.get("correct_answer") or ""),
                          "explanation": q.get("explanation", "")})
    aid = f"{lecture['id']}-QUIZ-{int(_time.time())}"
    save_assignment({"id": aid, "lecture_id": lecture["id"], "course_id": lecture.get("course_id"),
                     "title": quiz.get("title") or f"Quiz: {lecture.get('title', '')}", "type": "quiz", "max_score": 100,
                     "data": {"questions": questions, "answer_format": "one answer per line (a letter for choice questions)"}})
    return aid
