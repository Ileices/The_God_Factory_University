"""Grading submitted assignments with the Professor, and recording the grade.

Before this, a submission stayed "pending_review" with no score forever, so official credits (which need graded,
passing assignments) could never be earned. grade_submission() grades one submission: code against its task, text
against its rubric, quiz answers against their keys where the assignment has them, and records the score with
submit_assignment(), which is what credits, GPA and degree checks count.
"""
from __future__ import annotations

import json
import re

from core.database import get_assignments, record_grade, submit_assignment, tx

PASS_MARK = 70.0


def _assignment(assignment_id: str) -> dict | None:
    with tx() as con:
        row = con.execute("SELECT * FROM assignments WHERE id=?", (assignment_id,)).fetchone()
    return dict(row) if row else None


def _same_answer(given: str, key: str, choices: list) -> bool:
    """A choice matches by its letter (A, B, ...) or its text, whichever form the key or the student used."""
    def text_of(x: str) -> str:
        x = str(x).strip()
        if len(x) == 1 and x.upper() in "ABCDEFGHIJ" and ord(x.upper()) - 65 < len(choices):
            x = str(choices[ord(x.upper()) - 65])
        return re.sub(r"^[A-Ja-j][).:]\s*", "", x).strip().lower()
    return bool(str(given).strip()) and text_of(given) == text_of(key)


def _score_quiz(questions: list, answer_text: str) -> tuple[float, str] | None:
    """Questions with correct answers in the assignment: score the student's lines (one answer per line) exactly."""
    # answers are one per line in question order (the form sends every question, keyed or not)
    keyed = [(pos, q) for pos, q in enumerate(x for x in questions if isinstance(x, dict))
             if str(q.get("correct_answer", "")).strip()]
    if not keyed:
        return None
    given = [ln.strip() for ln in (answer_text or "").splitlines()]
    right, notes = 0, []
    for i, (pos, q) in enumerate(keyed):
        mine = re.sub(r"^\s*\d+[).:]\s*", "", given[pos]) if pos < len(given) else ""
        ok = _same_answer(mine, str(q["correct_answer"]), q.get("choices") or q.get("options") or [])
        right += 1 if ok else 0
        notes.append(f"{i + 1}: {'correct' if ok else 'expected ' + str(q['correct_answer'])}")
    return 100.0 * right / len(keyed), "\n".join(notes)


def grade_submission(assignment_id: str, answer_text: str | None = None, professor=None) -> dict:
    """Grade one assignment. answer_text defaults to what the student already submitted."""
    a = _assignment(assignment_id)
    if not a:
        return {"ok": False, "error": f"no assignment {assignment_id}"}
    data = json.loads(a.get("data") or "{}")
    text = answer_text if answer_text is not None else str(data.get("student_submission") or "")
    if not text.strip():
        return {"ok": False, "error": "nothing has been submitted for this assignment yet"}
    quiz = _score_quiz(data.get("questions") or [], text)
    if quiz is not None:
        score, feedback = quiz
    else:
        if professor is None:
            from llm.professor import Professor
            professor = Professor()
        rubric = data.get("rubric") or []
        rubric_text = "; ".join(f"{r.get('criterion', r)} ({r.get('points', '')} pts)" if isinstance(r, dict) else str(r)
                                for r in rubric) if isinstance(rubric, list) else str(rubric)
        is_code = a.get("type") in ("lab", "code", "coding_lab") or bool(re.search(r"^\s*(def |class |import |#include|function |public )", text, re.M))
        resp = (professor.grade_code(text, f"{a.get('title', '')}: {a.get('description', '')}") if is_code
                else professor.grade_essay(text, rubric_text or a.get("description", "")))
        g = resp.parsed_json if getattr(resp, "parsed_json", None) else {}
        if not isinstance(g, dict) or "score" not in g:
            return {"ok": False, "error": "the Professor did not return a grade; try again"}
        max_score = float(g.get("max_score") or 100) or 100.0
        score = max(0.0, min(100.0, 100.0 * float(g["score"]) / max_score))
        parts = [str(g.get("feedback") or "")]
        for k in ("strengths", "improvements"):
            if g.get(k):
                parts.append(f"{k.title()}: " + "; ".join(str(x) for x in g[k]))
        feedback = "\n".join(p for p in parts if p)
    # the submission is recorded once (with its time); the grade is then recorded on its own, in the assignment's points
    if answer_text is not None:
        submit_assignment(assignment_id, None, text)
    points = record_grade(assignment_id, score, feedback)
    return {"ok": True, "score": round(score, 1), "points": points, "max_score": float(a.get("max_score") or 100),
            "passed": score >= PASS_MARK, "feedback": feedback}


def grade_pending(professor=None, course_id: str | None = None) -> list[dict]:
    """Grade every submission still waiting for review."""
    out = []
    for a in get_assignments(course_id):
        data = json.loads(a.get("data") or "{}") if isinstance(a.get("data"), str) else (a.get("data") or {})
        if data.get("grading_status") == "pending_review" and a.get("score") is None:
            out.append({"id": a["id"], **grade_submission(a["id"], professor=professor)})
    return out
