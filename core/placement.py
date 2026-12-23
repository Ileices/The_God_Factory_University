"""The placement test: up to eight questions that really become harder or easier, and where to begin in a subject.

    test = prepare("networks", tx)             twelve questions in three steps of difficulty are written and kept
    q = next_question(test, tx)                the next one, chosen from the answers so far; None at the end
    record_answer(test, q["id"], ...)
    finish_test(test, tx)                      {"recommended_level": "beginner" | "intermediate" | "advanced", ...}

Seed brings its own questions (start_test, add_question) and hands in all the answers at once.
"""
from __future__ import annotations

import json
import time
import uuid
from typing import Any, Callable

STEPS = [  # difficulty, what it asks for
    (2, "beginner", "what somebody learns in the first weeks: the basic terms and the simplest use of them"),
    (5, "intermediate", "what somebody can do after a first course: apply the ideas to a case, calculate, compare"),
    (8, "advanced", "what somebody can do after years: judge between solutions, find the fault, combine ideas that look unrelated"),
]
MOST = 8      # questions one student gets
EACH = 4      # questions kept for a step


def create_tables(tx_func) -> None:
    from core.question_bank import add_columns
    with tx_func() as con:
        con.executescript("""
            CREATE TABLE IF NOT EXISTS placement_tests (
                id          TEXT PRIMARY KEY,
                subject_id  TEXT,
                grade_level TEXT,
                started_at  REAL,
                finished_at REAL,
                status      TEXT DEFAULT 'in_progress',
                result_json TEXT
            );

            CREATE TABLE IF NOT EXISTS placement_questions (
                id           TEXT PRIMARY KEY,
                test_id      TEXT NOT NULL,
                question     TEXT NOT NULL,
                choices_json TEXT,
                correct_answer TEXT,
                difficulty   INTEGER DEFAULT 5,
                order_index  INTEGER DEFAULT 0,
                FOREIGN KEY (test_id) REFERENCES placement_tests(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS placement_results (
                id          TEXT PRIMARY KEY,
                test_id     TEXT NOT NULL,
                question_id TEXT NOT NULL,
                answer      TEXT,
                correct     INTEGER DEFAULT 0,
                time_taken_s REAL DEFAULT 0,
                FOREIGN KEY (test_id) REFERENCES placement_tests(id) ON DELETE CASCADE
            );
        """)
        add_columns(con, "placement_questions", "explain")


def start_test(subject_id: str, tx_func) -> str:
    """Create a new placement test and return its ID."""
    test_id = f"pt_{uuid.uuid4().hex[:12]}"
    with tx_func() as con:
        con.execute("INSERT INTO placement_tests (id, subject_id, started_at) VALUES (?, ?, ?)", (test_id, subject_id, time.time()))
    return test_id


def add_question(test_id: str, question: str, choices: list[str], correct_answer: str, difficulty: int, order_index: int, tx_func, explain: str = "") -> str:
    qid = f"pq_{uuid.uuid4().hex[:12]}"
    with tx_func() as con:
        con.execute("INSERT INTO placement_questions (id, test_id, question, choices_json, correct_answer, difficulty, order_index, explain) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (qid, test_id, question, json.dumps(choices), correct_answer, difficulty, order_index, explain))
    return qid


def prepare(subject: str, tx_func, model: Any = None, tell: Callable[[float, str], None] = lambda far, what: None) -> str:
    """Write the questions of a test. Nothing is kept if the model cannot do it (ValueError or its own error)."""
    from core.question_bank import write
    bank: list[tuple[int, dict]] = []
    for i, (difficulty, name, what) in enumerate(STEPS):
        tell(i / len(STEPS), f"Writing the {name} questions")
        about = f"SUBJECT: {subject}\nThese questions belong to a placement test. They show whether somebody has reached this step: {what}."
        bank += [(difficulty, q) for q in write(about, EACH, avoid=[q["q"] for _, q in bank], model=model)]
    test = start_test(subject, tx_func)
    for i, (difficulty, q) in enumerate(bank):
        add_question(test, q["q"], q["options"], q["answer"], difficulty, i, tx_func, q["explain"])
    return test


def record_answer(test_id: str, question_id: str, answer: str, correct: bool, time_taken_s: float, tx_func) -> str:
    rid = f"pr_{uuid.uuid4().hex[:12]}"
    with tx_func() as con:
        con.execute("INSERT INTO placement_results (id, test_id, question_id, answer, correct, time_taken_s) VALUES (?, ?, ?, ?, ?, ?)",
                    (rid, test_id, question_id, answer, 1 if correct else 0, time_taken_s))
    return rid


def get_test_questions(test_id: str, tx_func) -> list[dict]:
    with tx_func() as con:
        return [dict(r) for r in con.execute("SELECT * FROM placement_questions WHERE test_id=? ORDER BY order_index", (test_id,)).fetchall()]


def get_test_results(test_id: str, tx_func) -> list[dict]:
    """The answers in the order they were given, each with its question."""
    with tx_func() as con:
        rows = con.execute("SELECT r.*, q.question, q.correct_answer, q.explain, q.difficulty FROM placement_results r JOIN placement_questions q ON q.id=r.question_id WHERE r.test_id=? ORDER BY r.rowid", (test_id,)).fetchall()
    return [dict(r) for r in rows]


def _step(difficulty: int) -> int:
    return 0 if difficulty <= 3 else 1 if difficulty <= 6 else 2


def next_question(test_id: str, tx_func) -> dict | None:
    """One step up after a right answer, one down after a wrong one; the test ends early when the case is clear."""
    done = get_test_results(test_id, tx_func)
    asked = {r["question_id"] for r in done}
    left: dict[int, list[dict]] = {0: [], 1: [], 2: []}
    for q in get_test_questions(test_id, tx_func):
        if q["id"] not in asked:
            left[_step(q["difficulty"])].append(q)
    at = 1
    for r in done:
        at = max(0, min(2, at + (1 if r["correct"] else -1)))
    last = [r for r in done if _step(r["difficulty"]) in (0, 2)][-3:]
    clear = len(last) == 3 and len({(_step(r["difficulty"]), r["correct"]) for r in last}) == 1 and bool(last[0]["correct"]) == (_step(last[0]["difficulty"]) == 2)
    if len(done) >= MOST or clear:
        return None
    for step in sorted(left, key=lambda s: abs(s - at)):
        if left[step]:
            q = left[step][0]
            return {"id": q["id"], "q": q["question"], "options": json.loads(q["choices_json"] or "[]"), "answer": q["correct_answer"], "explain": q["explain"] or "", "number": len(done) + 1}
    return None


def finish_test(test_id: str, tx_func) -> dict:
    """The highest step at which more than half was right (guessing alone gives a quarter)."""
    results = get_test_results(test_id, tx_func)
    total, right = len(results), sum(1 for r in results if r["correct"])
    pct = right / total * 100 if total else 0.0
    by: dict[int, list[int]] = {}
    for r in results:
        by.setdefault(_step(r["difficulty"]), []).append(int(r["correct"]))
    if len(by) < 2:  # all of one difficulty: only the share tells something
        level = "advanced" if pct >= 80 else "intermediate" if pct >= 50 else "beginner"
    else:
        passed = [s for s, marks in by.items() if sum(marks) / len(marks) >= 0.6 and (len(marks) > 1 or s == 0)]
        level = STEPS[max(passed)][1] if passed else "beginner"
    result = {"total": total, "correct": right, "score_pct": round(pct, 1), "recommended_level": level}
    with tx_func() as con:
        con.execute("UPDATE placement_tests SET finished_at=?, status='completed', result_json=? WHERE id=?", (time.time(), json.dumps(result), test_id))
    return result


def get_all_tests(tx_func) -> list[dict]:
    with tx_func() as con:
        return [dict(r) for r in con.execute("SELECT * FROM placement_tests ORDER BY started_at DESC").fetchall()]
