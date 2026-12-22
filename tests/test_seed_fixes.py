"""Regression tests for the fixes made with AIOS IO Seed (2026-12-20): import of parsed JSON, embedded assignments,
grading that records scores, Plan & Generate keeping its outputs, quizzes saved as assignments, and API keys never
stored in plain text. Uses a temporary database; the real university.db is not touched."""
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import core.database as db  # noqa: E402

_tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp.close()
db.DB_PATH = Path(_tmp.name)
db.init_db()


@pytest.fixture(autouse=True)
def _own_database():
    """Other test modules point DB_PATH at their own file and delete it when they finish: use ours for every test here."""
    db.DB_PATH = Path(_tmp.name)
    db.init_db()
    yield

COURSE = {
    "id": "SEED-T1", "title": "Fix Check", "description": "x", "credits": 3,
    "assignments": [{"assignment_id": "SEED-T1-FINAL", "title": "Final project", "type": "project",
                     "rubric": [{"criterion": "works", "points": 100}]}],
    "modules": [{"id": "SEED-T1-M1", "title": "M1", "lectures": [
        {"id": "SEED-T1-L1", "title": "L1", "duration_min": 30,
         "assignments": [{"title": "Lecture quiz", "type": "quiz",
                          "questions": [{"prompt": "2+2?", "choices": ["A) 3", "B) 4"], "correct_answer": "B"}]}]}]}],
}


class FakeProfessor:
    def __init__(self, score):
        self.score = score

    def _resp(self):
        return SimpleNamespace(parsed_json={"score": self.score, "max_score": 100, "feedback": "ok", "strengths": ["s"],
                                            "improvements": ["i"]}, raw_text="")

    def grade_essay(self, text, rubric=""):
        return self._resp()

    def grade_code(self, text, task=""):
        return self._resp()


def test_import_accepts_parsed_json_and_stores_embedded_assignments():
    imported, errors = db.bulk_import_json(COURSE)  # a dict, as four pages pass it
    assert imported == 1 and not errors, errors
    ids = {a["id"] for a in db.get_assignments("SEED-T1")}
    assert "SEED-T1-FINAL" in ids and "SEED-T1-L1-A00" in ids


def test_quiz_is_graded_by_its_keys_and_recorded():
    from core.grading import grade_submission
    g = grade_submission("SEED-T1-L1-A00", "B")
    assert g["ok"] and g["score"] == 100.0 and g["passed"]
    row = next(a for a in db.get_assignments("SEED-T1") if a["id"] == "SEED-T1-L1-A00")
    assert row["score"] == 100.0


def test_pending_work_is_graded_by_the_professor():
    from core.grading import grade_pending
    db.submit_assignment("SEED-T1-FINAL", None, "def main():\n    return 1\n")
    out = grade_pending(professor=FakeProfessor(82))
    assert out and out[0]["ok"] and out[0]["score"] == 82.0
    row = next(a for a in db.get_assignments("SEED-T1") if a["id"] == "SEED-T1-FINAL")
    assert row["score"] == 82.0


def test_plan_outputs_are_kept():
    from llm.professor_workflows import ProfessorWorkflowMixin as WorkflowsMixin
    task = lambda t, tid: SimpleNamespace(task_type=t, target_id=tid)  # noqa: E731
    results = [SimpleNamespace(success=True, task=task("quiz", "SEED-T1-L1-QUIZ"), output=json.dumps({"title": "Q", "questions": []})),
               SimpleNamespace(success=True, task=task("lecture", "SEED-T1-L1-chunk1"), output=json.dumps({"title": "part"})),
               SimpleNamespace(success=False, task=task("lecture", "SEED-T1-L1-chunk2"), output="")]
    stored = WorkflowsMixin._store_plan_outputs(COURSE, results, lambda t: t.split("-chunk")[0].replace("-QUIZ", ""))
    assert stored == {"assignments": 1, "lecture_sections": 1, "raw": 2}
    lec = json.loads(db.get_lecture("SEED-T1-L1")["data"])
    assert lec["generated_sections"] == [{"title": "part"}]


def test_generated_quiz_becomes_an_assignment():
    from llm.tools_course import save_quiz_as_assignment
    aid = save_quiz_as_assignment(db.get_lecture("SEED-T1-L1"),
                                  {"title": "Q", "questions": [{"question": "x?", "choices": ["A) a", "B) b"], "answer": "A"}]})
    row = next(a for a in db.get_assignments("SEED-T1") if a["id"] == aid)
    assert json.loads(row["data"])["questions"][0]["correct_answer"] == "A"


def test_api_keys_never_stored_in_plain_text_with_the_vault():
    import core.secrets as s
    saved = (s._HAS_AIOSIO_VAULT, s.set_secret, s.get_secret)
    store = {}
    try:
        s._HAS_AIOSIO_VAULT = True
        s.set_secret = lambda n, v, **k: store.__setitem__(n, v)
        s.get_secret = lambda n, d=None: store.get(n, d)
        enc = s.encrypt("sk-secret-value")
        assert "sk-secret" not in enc and s.decrypt(enc) == "sk-secret-value"
    finally:
        s._HAS_AIOSIO_VAULT, s.set_secret, s.get_secret = saved
