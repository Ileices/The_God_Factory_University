"""The placement test, the test practice and the transcript."""
from __future__ import annotations

import pytest

from core import placement, question_bank, test_prep, transcript
from core.database import init_db, tx


class Model:
    """Writes sums; knows the answers, except for the questions in wrong_key, where the key it gave was wrong."""

    def __init__(self, wrong_key: int = 0, broken: bool = False) -> None:
        self.n, self.wrong, self.broken, self.asked = 0, wrong_key, broken, []

    def json(self, system, user, schema, purpose, max_tokens):
        if self.broken:
            raise ValueError("the model's answer was not valid JSON")
        if purpose == "solve":
            out = []
            for i, block in enumerate(user.split("\n\n")[1:], 1):
                a, b = block.split("What is ")[1].split("?")[0].split(" plus ")
                right = next(ln[0] for ln in block.splitlines()[1:] if ln[3:] == str(int(a) + int(b)))
                out.append({"n": i, "work": "", "answer": f"{right})"})
            return {"answers": out}
        self.asked.append(user)
        qs = []
        for _ in range(schema["properties"]["questions"]["minItems"]):
            self.n += 1
            a, b = 10 + self.n, 5
            key = a + b
            if self.wrong:
                self.wrong -= 1
                key += 1
            qs.append({"q": f"What is {a} plus {b}?", "type": "choice", "options": [str(a + b), str(a + b + 1), str(a + b + 2), str(a + b + 3)], "answer": str(key), "explain": "One adds them.", "skill": "apply"})
        return {"questions": qs}


@pytest.fixture(scope="module", autouse=True)
def database():
    init_db()


def test_a_question_with_a_wrong_key_is_thrown_away():
    m = Model(wrong_key=2)
    qs = question_bank.write("SUBJECT: sums", 4, model=m)
    assert len(qs) == 4 and len(m.asked) == 2, "the two that were lost are written anew"
    for q in qs:
        a, b = q["q"][8:-1].split(" plus ")
        assert q["answer"] == str(int(a) + int(b)) and q["answer"] in q["options"]


def test_a_question_that_doubts_its_own_answer_is_not_used():
    m, first = Model(), []
    real = m.json

    def json(system, user, schema, purpose, max_tokens):
        d = real(system, user, schema, purpose, max_tokens)
        if purpose == "questions" and not first:
            first.append(d["questions"][0]["q"])
            d["questions"][0]["explain"] = "While unlikely, it is possible that this is meant."
        return d
    m.json = json
    qs = question_bank.write("SUBJECT: sums", 3, model=m)
    assert len(qs) == 3 and first[0] not in [q["q"] for q in qs]


def test_without_a_working_model_there_is_no_test_at_all():
    """It used to show "Option A, Option B" with A always right, and gave points and the level advanced for it."""
    before = len(placement.get_all_tests(tx))
    with pytest.raises(ValueError):
        placement.prepare("sums", tx, model=Model(broken=True))
    assert len(placement.get_all_tests(tx)) == before


def sit(right) -> tuple[list[int], dict]:
    test = placement.prepare("sums", tx, model=Model())
    hard = {q["id"]: q["difficulty"] for q in placement.get_test_questions(test, tx)}
    path = []
    while (q := placement.next_question(test, tx)) is not None:
        path.append(hard[q["id"]])
        placement.record_answer(test, q["id"], "", right(hard[q["id"]]), 1.0, tx)
    return path, placement.finish_test(test, tx)


def test_the_questions_follow_the_student():
    path, r = sit(lambda d: True)
    assert path[:2] == [5, 8] and r["recommended_level"] == "advanced" and len(path) <= 5
    path, r = sit(lambda d: False)
    assert path[:2] == [5, 2] and r["recommended_level"] == "beginner" and len(path) <= 5
    path, r = sit(lambda d: d <= 5)
    assert r["recommended_level"] == "intermediate" and 8 in path and len(path) == placement.MOST


def test_practice_covers_every_skill_and_names_the_weakest():
    skills = test_prep.TESTS["SAT"]["Math"]["skills"]
    s = test_prep.prepare("SAT", "Math", 10, tx, model=Model())
    qs = test_prep.questions(s, tx)
    assert len(qs) == 10 and {q["skill"] for q in qs} == {k.split(" (")[0] for k in skills}
    weak = qs[0]["skill"]
    for q in qs[:-1]:
        test_prep.record_answer(s, q["id"], "x", q["skill"] != weak, 30, tx)
    r = test_prep.finish_session(s, tx)
    assert r["weakest"] == weak and r["answered"] == 9 and r["total"] == 10, "a question that was not reached counts"
    assert test_prep.get_session_history("SAT", tx)[0]["id"] == s


def test_the_transcript_shows_no_failure_where_there_is_no_grade(monkeypatch):
    monkeypatch.setattr(transcript.db, "compute_gpa", lambda: (0.0, 0))
    r = transcript.record()
    assert r["average"] is None and [d["name"] for d in r["degrees"]][0] == "Certificate"
    assert "none yet" in transcript.as_html(r) and "Grade average" in transcript.as_csv(r)
    assert not any(d["reached"] for d in r["degrees"]) and r["degrees"][0]["open"]
