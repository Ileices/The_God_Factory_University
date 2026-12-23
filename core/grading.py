"""Grading submitted assignments with the Professor, and recording the grade.

Before this, a submission stayed "pending_review" with no score forever, so official credits (which need graded,
passing assignments) could never be earned. grade_submission() grades one submission: code against its task, text
against its rubric, quiz answers against their keys where the assignment has them, and records the score with
submit_assignment(), which is what credits, GPA and degree checks count.
"""
from __future__ import annotations

import json
import re

from academics import marking
from core.database import get_assignments, record_grade, submit_assignment, tx

PASS_MARK = 70.0


def _assignment(assignment_id: str) -> dict | None:
    with tx() as con:
        row = con.execute("SELECT * FROM assignments WHERE id=?", (assignment_id,)).fetchone()
    return dict(row) if row else None


def _ask(user: str, schema: dict, max_tokens: int) -> dict:
    from llm.providers import cfg_from_settings, complete_json
    return complete_json(cfg_from_settings(), marking.GRADER, user, schema, max_tokens, temperature=0.1)


def _score_quiz(questions: list, answer_text: str, ask=None) -> tuple[float, str] | None:
    """The questions that have a key. The form sends one answer per line, for every question, keyed or not."""
    keyed = [(pos, q) for pos, q in enumerate(x for x in questions if isinstance(x, dict))
             if str(q.get("correct_answer", "")).strip()]
    if not keyed:
        return None
    given = [ln.strip() for ln in (answer_text or "").splitlines()]
    r = marking.quiz([q for _, q in keyed], [re.sub(r"^\s*\d+[).:]\s+", "", given[pos]) if pos < len(given) else "" for pos, _ in keyed], ask or _ask)
    return r["score"], r["feedback"]


def grade_submission(assignment_id: str, answer_text: str | None = None, professor=None, ask=None) -> dict:
    """Grade one assignment. answer_text defaults to what the student already submitted."""
    a = _assignment(assignment_id)
    if not a:
        return {"ok": False, "error": f"no assignment {assignment_id}"}
    data = json.loads(a.get("data") or "{}")
    text = answer_text if answer_text is not None else str(data.get("student_submission") or "")
    if not text.strip():
        return {"ok": False, "error": "nothing has been submitted for this assignment yet"}
    try:
        quiz = _score_quiz(data.get("questions") or [], text, ask)
        if quiz is not None:
            score, feedback = quiz
        elif professor is None:
            rubric = data.get("rubric") or []
            score, feedback = marking.work(str(a.get("title") or ""), str(a.get("description") or ""), rubric if isinstance(rubric, list) else [rubric], text, ask or _ask)
        else:
            score, feedback = _by_professor(professor, a, data, text)
    except Exception as e:  # noqa: BLE001  no grade is given for a model's failure: the work stays handed in
        return {"ok": False, "error": f"the Professor did not return a grade; try again ({e})"}
    # the submission is recorded once (with its time); the grade is then recorded on its own, in the assignment's points
    if answer_text is not None:
        submit_assignment(assignment_id, None, text)
    points = record_grade(assignment_id, score, feedback)
    return {"ok": True, "score": round(score, 1), "points": points, "max_score": float(a.get("max_score") or 100),
            "passed": score >= PASS_MARK, "feedback": feedback}


def _by_professor(professor, a: dict, data: dict, text: str) -> tuple[float, str]:
    """A professor object of the caller's own (Seed, tests) grades the work."""
    rubric = data.get("rubric") or []
    rubric_text = "; ".join(f"{r.get('criterion', r)} ({r.get('points', '')} pts)" if isinstance(r, dict) else str(r)
                            for r in rubric) if isinstance(rubric, list) else str(rubric)
    is_code = a.get("type") in ("lab", "code", "coding_lab") or bool(re.search(r"^\s*(def |class |import |#include|function |public )", text, re.M))
    resp = (professor.grade_code(text, f"{a.get('title', '')}: {a.get('description', '')}") if is_code
            else professor.grade_essay(text, rubric_text or a.get("description", "")))
    g = resp.parsed_json if getattr(resp, "parsed_json", None) else {}
    if not isinstance(g, dict) or "score" not in g:
        raise ValueError("no score")
    max_score = float(g.get("max_score") or 100) or 100.0
    parts = [str(g.get("feedback") or "")] + [f"{k.title()}: " + "; ".join(str(x) for x in g[k]) for k in ("strengths", "improvements") if g.get(k)]
    return max(0.0, min(100.0, 100.0 * float(g["score"]) / max_score)), "\n".join(p for p in parts if p)


def grade_pending(professor=None, course_id: str | None = None) -> list[dict]:
    """Grade every submission still waiting for review."""
    out = []
    for a in get_assignments(course_id):
        data = json.loads(a.get("data") or "{}") if isinstance(a.get("data"), str) else (a.get("data") or {})
        if data.get("grading_status") == "pending_review" and a.get("score") is None:
            out.append({"id": a["id"], **grade_submission(a["id"], professor=professor)})
    return out
