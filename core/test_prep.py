"""Practice for GED, SAT, ACT and GRE: questions of the kind each section asks, at the pace of the real test.

The questions are written by the student's own model; they are not the publishers' questions, and no score of the real test
or percentile is claimed from them. What a practice shows is which skills need work.
"""
from __future__ import annotations

import json
import time
import uuid
from typing import Any, Callable

# section: seconds the real test gives for a question, options of a question, the skills its questions are about
TESTS: dict[str, dict[str, dict[str, Any]]] = {
    "SAT": {
        "Reading and Writing": {"secs": 71, "options": 4, "skills": ["the main idea or a detail of a short passage (25 to 150 words, given in the question)", "what a word means in its passage", "evidence: which sentence or number supports a claim",
                                                                     "standard English: punctuation, agreement and sentence boundaries", "the fitting transition between two sentences"]},
        "Math": {"secs": 95, "options": 4, "skills": ["linear equations, inequalities and systems", "quadratic, exponential and other nonlinear functions", "ratios, percentages, probability and data", "geometry and trigonometry"]},
    },
    "ACT": {
        "English": {"secs": 42, "options": 4, "skills": ["punctuation", "sentence structure and verb forms", "conciseness and tone", "order and purpose of sentences in a paragraph (given in the question)"]},
        "Math": {"secs": 67, "options": 4, "skills": ["algebra and functions", "geometry", "numbers, rates, percentages", "statistics and probability"]},
        "Reading": {"secs": 67, "options": 4, "skills": ["the main idea of a passage (given in the question)", "a detail of a passage (given in the question)", "what follows from a passage (given in the question)", "comparing two short passages (given in the question)"]},
        "Science": {"secs": 60, "options": 4, "skills": ["reading a small table of measurements (given in the question)", "how an experiment (described in the question) is built: variables and controls", "comparing two explanations of the same observation"]},
    },
    "GRE": {
        "Verbal Reasoning": {"secs": 91, "options": 5, "skills": ["completing a sentence with the word that fits its logic", "what a short dense passage (given in the question) argues or assumes", "strengthening or weakening an argument"]},
        "Quantitative Reasoning": {"secs": 104, "options": 5, "skills": ["arithmetic and number properties", "algebra", "geometry", "data: mean, median, spread, probability"]},
    },
    "GED": {
        "Mathematical Reasoning": {"secs": 150, "options": 4, "skills": ["fractions, decimals, percentages and rates in everyday cases", "area, volume and perimeter", "expressions, equations and inequalities", "graphs and simple functions"]},
        "Reasoning Through Language Arts": {"secs": 120, "options": 4, "skills": ["the main idea of a passage (given in the question)", "whether an argument (given in the question) is supported", "correct English at work: commas, agreement, homophones"]},
        "Science": {"secs": 135, "options": 4, "skills": ["life science", "physical science: energy, motion, matter", "earth and space science", "reading a result or a table (given in the question)"]},
        "Social Studies": {"secs": 120, "options": 4, "skills": ["civics and government of the United States", "United States history", "economics", "reading a map, a graph or a source (described in the question)"]},
    },
}


def create_tables(tx_func) -> None:
    from core.question_bank import add_columns
    with tx_func() as con:
        con.executescript("""
            CREATE TABLE IF NOT EXISTS test_prep_sessions (
                id          TEXT PRIMARY KEY,
                test_name   TEXT NOT NULL,
                section     TEXT,
                score       REAL,
                max_score   REAL,
                time_taken_s REAL DEFAULT 0,
                taken_at    REAL DEFAULT (strftime('%s','now')),
                result_json TEXT
            );

            CREATE TABLE IF NOT EXISTS test_prep_questions (
                id          TEXT PRIMARY KEY,
                session_id  TEXT NOT NULL,
                test_name   TEXT NOT NULL,
                section     TEXT,
                question    TEXT NOT NULL,
                choices_json TEXT,
                correct_answer TEXT,
                difficulty  INTEGER DEFAULT 5,
                order_index INTEGER DEFAULT 0,
                FOREIGN KEY (session_id) REFERENCES test_prep_sessions(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS test_prep_answers (
                id          TEXT PRIMARY KEY,
                session_id  TEXT NOT NULL,
                question_id TEXT NOT NULL,
                answer      TEXT,
                correct     INTEGER DEFAULT 0,
                time_taken_s REAL DEFAULT 0,
                FOREIGN KEY (session_id) REFERENCES test_prep_sessions(id) ON DELETE CASCADE
            );
        """)
        add_columns(con, "test_prep_questions", "explain", "skill")


def prepare(test: str, section: str, n: int, tx_func, model: Any = None, tell: Callable[[float, str], None] = lambda far, what: None) -> str:
    """Write a practice of n questions, spread over the skills of the section. Nothing is kept if the model cannot do it."""
    from core.question_bank import write
    s = TESTS[test][section]
    share = [n // len(s["skills"]) + (i < n % len(s["skills"])) for i in range(len(s["skills"]))]
    made: list[tuple[str, dict]] = []
    for i, (skill, k) in enumerate(zip(s["skills"], share)):
        if k:
            tell(i / len(share), f"Writing questions on {skill.split(' (')[0]}")
            about = f"TEST: {test}, section {section}\nSKILL: {skill}\nThe questions have the form, the length and the difficulty of that test, from easy to hard."
            made += [(skill, q) for q in write(about, k, s["options"], model=model)]
    sid = f"tp_{uuid.uuid4().hex[:12]}"
    with tx_func() as con:
        con.execute("INSERT INTO test_prep_sessions (id, test_name, section, max_score) VALUES (?, ?, ?, ?)", (sid, test, section, len(made)))
        for i, (skill, q) in enumerate(made):
            con.execute("INSERT INTO test_prep_questions (id, session_id, test_name, section, question, choices_json, correct_answer, order_index, explain, skill) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (f"tq_{uuid.uuid4().hex[:12]}", sid, test, section, q["q"], json.dumps(q["options"]), q["answer"], i, q["explain"], skill.split(" (")[0]))
    return sid


def questions(session_id: str, tx_func) -> list[dict]:
    """Every question of a practice, with the answer that was given ("" if none)."""
    with tx_func() as con:
        rows = con.execute("SELECT q.*, a.answer, a.correct, a.id AS answered FROM test_prep_questions q LEFT JOIN test_prep_answers a ON a.question_id=q.id WHERE q.session_id=? ORDER BY q.order_index", (session_id,)).fetchall()
    return [{"id": r["id"], "q": r["question"], "options": json.loads(r["choices_json"] or "[]"), "answer": r["correct_answer"], "explain": r["explain"] or "", "skill": r["skill"] or "", "given": r["answer"] or "",
             "correct": bool(r["correct"]), "answered": bool(r["answered"]), "number": i} for i, r in enumerate(rows, 1)]


def record_answer(session_id: str, question_id: str, answer: str, correct: bool, time_taken_s: float, tx_func) -> None:
    with tx_func() as con:
        con.execute("INSERT INTO test_prep_answers (id, session_id, question_id, answer, correct, time_taken_s) VALUES (?, ?, ?, ?, ?, ?)",
                    (f"ta_{uuid.uuid4().hex[:12]}", session_id, question_id, answer, 1 if correct else 0, time_taken_s))


def finish_session(session_id: str, tx_func) -> dict:
    """What was right, over all and for each skill. A question that was not reached counts as wrong, as in the real test."""
    qs = questions(session_id, tx_func)
    with tx_func() as con:
        spent = con.execute("SELECT COALESCE(SUM(time_taken_s), 0) AS s FROM test_prep_answers WHERE session_id=?", (session_id,)).fetchone()["s"]
    skills: dict[str, list[int]] = {}
    for q in qs:
        skills.setdefault(q["skill"], []).append(int(q["correct"]))
    right, total = sum(q["correct"] for q in qs), len(qs)
    result = {"total": total, "correct": right, "answered": sum(q["answered"] for q in qs), "score_pct": round(right / total * 100, 1) if total else 0.0, "time_taken_s": round(spent, 1),
              "skills": {k: [sum(v), len(v)] for k, v in skills.items()}, "weakest": min(skills, key=lambda k: sum(skills[k]) / len(skills[k])) if right < total else ""}
    with tx_func() as con:
        con.execute("UPDATE test_prep_sessions SET score=?, time_taken_s=?, result_json=? WHERE id=?", (result["score_pct"], spent, json.dumps(result), session_id))
    return result


def get_session_history(test_name: str | None, tx_func) -> list[dict]:
    with tx_func() as con:
        rows = con.execute("SELECT * FROM test_prep_sessions WHERE result_json IS NOT NULL AND (? IS NULL OR test_name=?) ORDER BY taken_at DESC", (test_name, test_name)).fetchall()
    return [dict(r) for r in rows]
