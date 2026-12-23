"""How much work a course is.

A model asked for "a course" writes 60 for the minutes and 3 for the credits and is done after 300 words. So numbers about
size never come from a model: before writing they are planned here, and afterwards they are measured from what is there.

The standard is the Carnegie unit, as American colleges use it: 1 credit = 15 class hours (of 50 minutes) and 30 hours of
the student's own work. A class hour here is a lecture video plus guided practice; own work is reading, homework, a
project and preparing for exams. Credit is given for the smaller of the two, in tenths, and rounded down.
"""
from __future__ import annotations

import math
import re
from typing import Any

CLASS_HOUR_MIN = 50
CLASS_HOURS_PER_CREDIT = 15
HOURS_PER_CREDIT = 45
SPEAK_WPM = 150          # narration at a clear pace
STUDY_READ_WPM = 120     # reading to learn, with notes: not the 230 of a novel
EXAM_PREP = 3            # hours of preparing for each hour of exam

# minutes a question or task is worth at most, whatever a model claims
QUESTION_MIN = {"choice": 2, "true_false": 1, "short": 5, "calculation": 8, "code": 15, "essay": 30}
TASK_CAP_MIN = {"problem": 30, "homework": 240, "lab": 240, "project": 1800}

LEVELS: dict[str, dict[str, Any]] = {
    # class_min: one lesson; video: the part of it that is a lecture video; read: words of text for one lesson
    "K-5": {"label": "Elementary school (K-5)", "class_min": 25, "video": 8, "read": 700, "wpm": 125,
            "voice": "Short sentences. Everyday words; every new word is explained with something a child knows. Stories, pictures, counting real things."},
    "6-8": {"label": "Middle school (6-8)", "class_min": 35, "video": 12, "read": 1200, "wpm": 135,
            "voice": "Plain language, concrete examples first, then the general rule. New terms are defined the first time."},
    "9-12": {"label": "High school (9-12)", "class_min": 45, "video": 16, "read": 2000, "wpm": 145,
             "voice": "Clear and direct. Examples first, then the principle, then why it is true. Introduces the subject's real notation."},
    "Undergraduate": {"label": "College, bachelor level", "class_min": 50, "video": 20, "read": 3200, "wpm": 150,
                      "voice": "Precise. Motivate, define, derive or explain why, work a full example, show the limits. Uses the field's own terms and notation."},
    "Graduate": {"label": "College, master or doctoral level", "class_min": 50, "video": 22, "read": 4200, "wpm": 150,
                 "voice": "Rigorous. Assumptions stated, results derived, trade-offs and open questions discussed, primary sources named."},
    "Professional": {"label": "Job skill or hobby (no school level)", "class_min": 45, "video": 18, "read": 2400, "wpm": 150,
                     "voice": "Practical. What it is for, how it is done step by step, what goes wrong and how to notice, what professionals do."},
}
_ALIASES = {"freshman": "Undergraduate", "sophomore": "Undergraduate", "junior": "Undergraduate", "senior": "Undergraduate", "college": "Undergraduate",
            "bachelor": "Undergraduate", "masters": "Graduate", "master": "Graduate", "doctoral": "Graduate", "phd": "Graduate", "postdoctoral": "Graduate",
            "elementary": "K-5", "kindergarten": "K-5", "middle": "6-8", "high": "9-12", "beginner": "Professional", "intermediate": "Professional",
            "advanced": "Undergraduate", "professional": "Professional", "hobby": "Professional", "grade": "6-8"}

# what a student can ask for: how many lessons, and what comes with them
SIZES: dict[str, dict[str, Any]] = {
    "lesson": {"label": "One lesson (about an hour or two)", "lectures": 1, "modules": 1, "weeks": 1},
    "mini": {"label": "Mini course (a weekend)", "lectures": 4, "modules": 2, "weeks": 1},
    "short": {"label": "Short course (about 2 to 4 weeks)", "lectures": 9, "modules": 3, "weeks": 3},
    "1": {"label": "1-credit course", "lectures": 15, "modules": 5, "weeks": 5},
    "2": {"label": "2-credit course", "lectures": 30, "modules": 10, "weeks": 10},
    "3": {"label": "3-credit course (a full semester)", "lectures": 45, "modules": 15, "weeks": 15},
    "4": {"label": "4-credit course (a semester with labs)", "lectures": 60, "modules": 15, "weeks": 15},
}


def level_key(level: Any) -> str:
    s = str(level or "").strip()
    if s in LEVELS:
        return s
    low = s.lower()
    m = re.search(r"\bgrades?\s*(\d+)|\b(\d+)(?:st|nd|rd|th)\s*grade", low)
    if m:
        g = int(m.group(1) or m.group(2))
        return "K-5" if g <= 5 else "6-8" if g <= 8 else "9-12"
    for k in LEVELS:
        if k.lower() in low:
            return k
    return next((v for k, v in _ALIASES.items() if k in low), "Undergraduate")


def size_key(size: Any) -> str:
    s = str(size if size is not None else "").strip().lower()
    if s in SIZES:
        return s
    m = re.search(r"(\d+(?:\.\d+)?)\s*-?\s*(?:credit|cr\b)", s) or re.fullmatch(r"(\d+(?:\.\d+)?)", s)
    if m:
        return str(min(4, max(1, round(float(m.group(1))))))
    return next((k for k in ("lesson", "mini", "short") if k in s), "short")


def plan(size: Any = "short", level: Any = "Undergraduate", hours_per_week: float = 0.0) -> dict[str, Any]:
    """What a course of this size really contains. Every number a writer needs, and how long the student will take."""
    sk, lk = size_key(size), level_key(level)
    z, v = SIZES[sk], LEVELS[lk]
    lectures, modules = z["lectures"], z["modules"]
    credits = float(sk) if sk.isdigit() else 0.0
    practice = v["class_min"] - v["video"]
    checks = max(3, round(practice * 0.35 / QUESTION_MIN["choice"]))
    problems = max(1, round(practice * 0.65 / 10))
    lec = {"class_min": v["class_min"], "video_min": v["video"], "practice_min": practice, "narration_words": v["video"] * v["wpm"], "reading_words": v["read"],
           "sections": max(3, round(v["read"] / 550)), "scenes": max(4, round(v["video"] * v["wpm"] / 115)), "checks": checks, "problems": problems}
    class_hours = lectures * v["class_min"] / CLASS_HOUR_MIN
    reading = lectures * v["read"] / STUDY_READ_WPM / 60
    exams = {"midterm_min": 0, "final_min": 0, "midterm_questions": 0, "final_questions": 0}
    if sk == "short":
        exams.update(final_min=60, final_questions=20)
    elif credits:
        exams.update(midterm_min=60 if credits < 3 else 75, final_min=90 if credits < 3 else 120, midterm_questions=20, final_questions=30)
    exam_prep = (exams["midterm_min"] + exams["final_min"]) / 60 * (1 + EXAM_PREP)
    own = credits * (HOURS_PER_CREDIT - CLASS_HOURS_PER_CREDIT) if credits else class_hours * 2
    rest = max(own - reading - exam_prep, 0.0)
    project_h = round(rest * 0.3) if lectures >= 9 else 0
    homework_h = max(rest - project_h, 0.0)
    homework = modules if lectures > 1 else 0
    total = class_hours + (reading + exam_prep + project_h + homework_h)
    weeks = z["weeks"]
    if hours_per_week and hours_per_week > 0:
        weeks = max(1, math.ceil(total / hours_per_week))
    weights = {"practice": 0, "quizzes": 20, "homework": 30, "midterm": 15, "project": 15, "final": 20}
    if not exams["midterm_min"]:
        weights["midterm"] = 0
    if not exams["final_min"]:
        weights["final"] = 0
    if not project_h:
        weights["project"] = 0
    if not homework:
        weights["homework"] = 0
    s = sum(weights.values()) or 1
    weights = {k: round(100 * x / s) for k, x in weights.items()}
    first = next(k for k in ("homework", "quizzes") if weights[k])
    weights[first] += 100 - sum(weights.values())
    words = lectures * (lec["narration_words"] + v["read"])
    return {"size": sk, "size_label": z["label"], "level": lk, "level_label": v["label"], "voice": v["voice"], "wpm": v["wpm"], "credits": credits,
            "weeks": weeks, "modules": modules, "lectures": lectures, "lectures_per_module": [lectures // modules + (1 if i < lectures % modules else 0) for i in range(modules)],
            "lecture": lec, "quizzes": modules, "quiz_questions": 5 if lk == "K-5" else 8 if lk in ("6-8", "9-12") else 10,
            "homework": homework, "homework_min": round(homework_h * 60 / homework) if homework else 0, "project_hours": project_h, **exams, "weights": weights,
            "hours": {"class": round(class_hours, 1), "reading": round(reading, 1), "homework": round(homework_h, 1), "project": round(project_h, 1),
                      "exams": round(exam_prep, 1), "total": round(total, 1)},
            "hours_per_week": round(total / weeks, 1), "words": words, "tokens": round(words * 1.35 * 1.35)}


def writing_time(p: dict[str, Any], tokens_per_s: float = 0.0) -> str:
    """How long writing it takes at a model's speed, in words a person uses."""
    if tokens_per_s <= 0:
        return ""
    m = p["tokens"] / tokens_per_s / 60
    return f"about {max(1, round(m))} minutes" if m < 90 else f"about {m / 60:.1f} hours"


# ─── Measuring what is really there ───────────────────────────────────────────

def words(text: Any) -> int:
    return len(re.findall(r"\b[\w'’-]+\b", str(text or "")))


def scenes_of(lec: dict) -> list[dict]:
    r = lec.get("video_recipe")
    return [s for s in ((r or {}).get("scene_blocks") if isinstance(r, dict) else None) or [] if isinstance(s, dict)]


def spoken(lec: dict) -> str:
    return " ".join(str(s.get("narration_prompt") or s.get("narration") or "") for s in scenes_of(lec))


def reading(lec: dict) -> str:
    """The lecture's text to read: a new course keeps it in "text"; older ones in sections made later."""
    if lec.get("text"):
        return str(lec["text"])
    out = []
    for s in lec.get("generated_sections") or []:
        b = s.get("content") or s.get("text") if isinstance(s, dict) else s
        if isinstance(b, str):
            out.append(b)
    return "\n\n".join(out)


def questions_of(x: Any) -> list[dict]:
    """Real questions (with words in them); a number like "quiz_questions": 5 is none."""
    if isinstance(x, dict):
        x = x.get("questions")
    return [q for q in x or [] if isinstance(q, dict) and str(q.get("q") or q.get("prompt") or q.get("question") or "").strip()] if isinstance(x, list) else []


def question_minutes(q: dict) -> float:
    t = str(q.get("type") or ("choice" if q.get("options") or q.get("choices") else "short")).lower()
    t = {"multiple_choice": "choice", "short_answer": "short", "fill_blank": "short", "coding": "code"}.get(t, t)
    return QUESTION_MIN.get(t, 5)


def task_minutes(t: dict, kind: str) -> float:
    """Minutes for a problem, homework or project: the plan's number, but only as far as the text carries it. Four words
    ("Write a scheduler.") are not four hours of homework."""
    text = " ".join(str(t.get(k) or "") for k in ("task", "description", "deliverable", "solution")) + " " + " ".join(
        str(p.get("task") or p.get("instructions") or p) if isinstance(p, dict) else str(p) for k in ("parts", "milestones", "deliverables") for p in t.get(k) or [])
    steps = len(t.get("parts") or []) + len(t.get("milestones") or [])
    evidence = {"problem": 5 + words(text) * 0.25, "homework": 10 + words(text) * 0.6 + steps * 20, "lab": 10 + words(text) * 0.6 + steps * 20,
                "project": 60 + words(text) * 2.0 + steps * 120}[kind]
    claimed = float(t.get("minutes") or 0) or float(t.get("hours") or 0) * 60 or evidence
    return round(min(claimed, evidence, TASK_CAP_MIN[kind]), 1)


def measure_lecture(lec: dict, wpm: int = SPEAK_WPM) -> dict[str, Any]:
    n = words(spoken(lec))
    video = n / max(wpm, 60) + 0.012 * len(scenes_of(lec))
    checks = sum(question_minutes(q) for q in questions_of(lec.get("checks")) + questions_of(lec.get("assessment")))
    probs = sum(task_minutes(p, "problem") for p in lec.get("problems") or [] if isinstance(p, dict))
    lab = lec.get("coding_lab")
    if isinstance(lab, dict) and lab.get("task"):
        probs += task_minutes(lab, "problem")
    r = words(reading(lec))
    return {"video_min": round(video, 1), "practice_min": round(checks + probs, 1), "class_min": round(video + checks + probs, 1), "narration_words": n,
            "reading_words": r, "reading_min": round(r / STUDY_READ_WPM, 1)}


def measure(course: dict) -> dict[str, Any]:
    """What a course really holds, in hours, and the credit that is worth. claimed = what the document says about itself."""
    lk = level_key(course.get("level") or course.get("difficulty_level") or (course.get("load") or {}).get("level"))
    wpm = LEVELS[lk]["wpm"]
    cls = read = own = claimed = 0.0
    lectures = []
    for m in course.get("modules") or []:
        for lec in m.get("lectures") or []:
            x = measure_lecture(lec, wpm)
            lectures.append({"id": lec.get("lecture_id") or lec.get("id"), **x})
            cls += x["class_min"]
            read += x["reading_min"]
            claimed += float(lec.get("duration_min") or 0)
        own += sum(question_minutes(q) for q in questions_of(m.get("quiz"))) * 2  # taking it, and going over it
        if isinstance(m.get("homework"), dict):
            own += task_minutes(m["homework"], "homework")
    seen_exam = 0.0
    for e in course.get("exams") or []:
        mins = min(sum(question_minutes(q) for q in questions_of(e)), float(e.get("minutes") or 180), 180)
        seen_exam += mins * (1 + EXAM_PREP)
    if isinstance(course.get("project"), dict):
        own += task_minutes(course["project"], "project")
    for a in course.get("assignments") or []:  # older courses list their graded work here
        if isinstance(a, dict) and not a.get("made_from"):
            qs = questions_of(a)
            own += sum(question_minutes(q) for q in qs) * 2 if qs else task_minutes(a, "homework")
    class_h, own_h = cls / CLASS_HOUR_MIN, (read + own + seen_exam) / 60
    credits = min(class_h / CLASS_HOURS_PER_CREDIT, (class_h + own_h) / HOURS_PER_CREDIT)
    return {"class_hours": round(class_h, 1), "own_hours": round(own_h, 1), "hours": round(class_h + own_h, 1), "credits": math.floor(credits * 10 + 1e-6) / 10,
            "video_min": round(sum(x["video_min"] for x in lectures), 1), "lectures": lectures, "claimed_min": round(claimed), "claimed_credits": course.get("claimed_credits", course.get("credits"))}


def in_words(m: dict[str, Any]) -> str:
    """The measurement as a sentence for a student."""
    c = m["credits"]
    worth = f"worth {c:g} credit{'' if c == 1 else 's'}" if c >= 0.1 else "a lesson, too short to earn credit"
    return f"{m['hours']:g} hours of study ({m['video_min']:g} minutes of video, {m['class_hours']:g} class hours, {m['own_hours']:g} hours of own work): {worth}"
