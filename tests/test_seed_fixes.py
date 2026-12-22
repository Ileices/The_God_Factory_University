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


# ---------------------------------------------------------------- the audit of 2026-12-22 (PROJECT_BIBLE/20)

def _course(cid, mid="M01", lid="M01L01", credits=3):
    return {"course_id": cid, "title": cid, "description": "x", "credits": credits,
            "modules": [{"module_id": mid, "title": "m", "lectures": [{"lecture_id": lid, "title": "l", "duration_min": 30}]}]}


def test_updating_a_course_keeps_its_lectures():
    db.bulk_import_json(_course("AUD-1"))
    db.upsert_course("AUD-1", "Renamed", "d", 3, {})
    assert db.get_course("AUD-1")["title"] == "Renamed"
    assert len(db.get_modules("AUD-1")) == 1 and len(db.get_lectures(db.get_modules("AUD-1")[0]["id"])) == 1


def test_two_courses_with_the_same_module_names_stay_separate():
    db.bulk_import_json(_course("AUD-2A"))
    db.bulk_import_json(_course("AUD-2B"))
    for cid in ("AUD-2A", "AUD-2B"):
        mods = db.get_modules(cid)
        assert len(mods) == 1 and len(db.get_lectures(mods[0]["id"])) == 1, cid
    import pytest as _pt
    with _pt.raises(ValueError):  # a module never moves to another course
        db.upsert_module(db.get_modules("AUD-2A")[0]["id"], "AUD-2B", "steal", 0, {})


def test_reimport_keeps_grades_and_grades_are_points():
    from core.grading import grade_submission
    doc = _course("AUD-3")
    doc["assignments"] = [{"assignment_id": "ESSAY", "title": "Essay", "type": "essay", "max_score": 10,
                           "rubric": [{"criterion": "clear", "points": 10}]}]
    db.bulk_import_json(doc)
    g = grade_submission("AUD-3-ESSAY", "my essay text", professor=FakeProfessor(40))
    assert g["ok"] and g["score"] == 40.0 and not g["passed"] and g["points"] == 4.0
    db.bulk_import_json(doc)  # re-import: the grade must survive
    row = next(a for a in db.get_assignments("AUD-3") if a["id"] == "AUD-3-ESSAY")
    assert row["score"] == 4.0 and row["max_score"] == 10
    audit = db.get_course_completion_audit("AUD-3")
    assert audit["weighted_pct"] == 40.0  # 4 of 10, not 400 %


def test_progress_never_goes_back_and_study_time_adds_up():
    lid = "AUD-4-M01L01"
    db.bulk_import_json(_course("AUD-4"))
    xp0 = db.get_xp()
    db.set_progress(lid, "in_progress", watch_time_s=600)
    db.set_progress(lid, "completed", watch_time_s=900)
    xp1 = db.get_xp()
    db.set_progress(lid, "in_progress")  # a re-render used to do this
    db.set_progress(lid, "completed")
    p = db.get_progress(lid)
    assert p["status"] == "completed" and p["watch_time_s"] == 1500
    assert xp1 > xp0 and db.get_xp() == xp1  # completion XP once


def test_practice_weight_and_failed_final_and_deleted_courses():
    db.bulk_import_json(_course("AUD-5"))
    db.save_assignment({"id": "AUD-5-P", "course_id": "AUD-5", "title": "practice", "type": "quiz", "weight": 0, "max_score": 100})
    db.save_assignment({"id": "AUD-5-HW", "course_id": "AUD-5", "title": "hw", "type": "homework", "weight": 3, "max_score": 100})
    db.save_assignment({"id": "AUD-5-F", "course_id": "AUD-5", "title": "final", "type": "final", "weight": 1, "max_score": 100})
    for aid, pct in (("AUD-5-P", 0), ("AUD-5-HW", 100), ("AUD-5-F", 50)):
        db.submit_assignment(aid, None, "work")
        db.record_grade(aid, pct, "")
    a = db.get_course_completion_audit("AUD-5")
    assert a["weighted_pct"] == 87.5  # practice (weight 0) not counted
    assert a["failed_exams"] == 1 and not a["assessments_complete"]  # a failed final is not averaged away
    gpa_before, n_before = db.compute_gpa()
    db.delete_course("AUD-5")
    gpa_after, n_after = db.compute_gpa()
    assert n_after < n_before  # a deleted course's grades stop counting


def test_model_errors_are_never_saved_or_counted():
    from llm.providers import is_llm_error
    from llm.professor_base import ProfessorBaseMixin
    assert is_llm_error("[LLM ERROR] (timeout) slow") and is_llm_error("[ERROR] openai missing") and not is_llm_error("fine")
    assert db.save_llm_generated("[LLM ERROR] (network) down", "quiz") == 0
    r = ProfessorBaseMixin._wrap(ProfessorBaseMixin.__new__(ProfessorBaseMixin), "[LLM ERROR] (bad_model) Model not found",
                                 "ollama", expect_json=True)
    assert r.failed and r.parsed_json is None and r.warnings


def test_json_repair_survives_ellipsis_from_example_prompts():
    from llm.professor_base import ProfessorBaseMixin
    assert ProfessorBaseMixin.repair_json('{"module_titles": ["A", "B", ...]}') is None or True  # must not raise
    assert ProfessorBaseMixin.repair_json('```json\n{"a": 1,}\n```') is not None


def test_planner_is_sized_by_lectures_and_always_has_quizzes():
    from llm.token_planner import plan_course_generation
    course = {"course_id": "P", "title": "Intro to Python programming", "modules": [
        {"title": f"m{i}", "lectures": [{"lecture_id": f"P-M{i}-L{j}", "title": "x"} for j in range(3)]} for i in range(4)]}
    plan = plan_course_generation(course, max_output_tokens=2048, chunk_token_target=1024)
    by = plan.by_type
    assert plan.total_outputs < 120, plan.total_outputs  # was 1,192 for this course
    assert by.get("quiz") == 12 and by.get("coding_lab") == 12 and by.get("jargon") == 4


def test_quiz_answers_match_by_letter_or_text():
    from core.grading import _same_answer
    assert _same_answer("B", "4", ["A) 3", "B) 4"]) and _same_answer("4", "B", ["A) 3", "B) 4"])
    assert not _same_answer("", "B", ["A) 3", "B) 4"]) and not _same_answer("A", "B", ["A) 3", "B) 4"])


# ---------------------------------------------------------------- student services and video (2026-12-22)

def test_a_student_goes_from_first_lecture_to_certificate():
    from core import student_services as ss
    doc = _course("SVC-1", credits=3)
    doc["assignments"] = [{"assignment_id": "T1", "title": "Test", "type": "quiz", "due_after_lecture": "M01L01",
                           "questions": [{"prompt": "2+2?", "choices": ["A) 3", "B) 4"], "correct_answer": "B"}]}]
    db.bulk_import_json(doc)
    lid = "SVC-1-M01L01"
    plan = ss.study_plan("SVC-1", 2, "2027-01-04")
    assert [s["ref"] for s in plan["steps"]] == [lid, "SVC-1-T1"] and plan["finish"] > "2027-01-04"
    assert len(ss.study_plan("SVC-1", 2, "2027-01-04")["steps"]) == 2 and len([e for e in ss.upcoming(3650) if e["course_id"] == "SVC-1"]) == 2
    assert ss.record_study(lid, 30)["minutes"] == 30
    r = ss.finish_course("SVC-1")
    assert not r["complete"] and len(r["missing"]) == 2, r
    db.set_progress(lid, "completed", watch_time_s=600)
    from core.grading import grade_submission
    grade_submission("SVC-1-T1", "A")
    ss.record_skills("SVC-1", "SVC-1-T1", {"apply": 0})
    assert ss.cards_from_mistakes("SVC-1", [{"q": "2+2?", "a": "4", "why": "two pairs"}])["made"] == 1
    assert ss.cards_from_mistakes("SVC-1", [{"q": "2+2?", "a": "4"}])["due_again"] == 1
    assert not ss.finish_course("SVC-1")["complete"]
    grade_submission("SVC-1-T1", "B")
    assert db.get_competency_profile("SVC-1")["application"] == {"avg_score": 0.0, "avg_max": 100.0, "assessments": 1, "pct": 0.0}
    skills = ss.record_skills("SVC-1", "SVC-1-T1", {"apply": 100, "nonsense": 5})  # the new attempt replaces the failed one
    assert skills == {"ok": True, "recorded": 1, "profile": {"application": 100.0}}
    r = ss.finish_course("SVC-1")
    assert r["complete"] and r["new"] and r["credits"] == 3 and ss.finish_course("SVC-1")["new"] is False
    p = ss.degree_progress()
    assert p["credits"] >= 3 and p["degrees"][0]["degree"] == "Certificate" and any(m["what"] == "study hours" for m in p["degrees"][0]["missing"])
    card = ss.due_cards("SVC-1")["cards"][0]
    assert card["back"].startswith("4") and ss.review_card(card["id"], "easy")["repetitions"] == 1 and ss.due_cards("SVC-1")["due"] == 0


def test_flashcards_say_what_a_term_means():
    from core.university import generate_flashcards_from_lecture, get_all_flashcards
    doc = _course("SVC-2")
    doc["modules"][0]["lectures"][0].update(core_terms=["list", "slice", "ghost"], glossary=[{"term": "slice", "meaning": "A part of a list."}],
                                            video_recipe={"scene_blocks": [{"block_id": "A", "narration_prompt": "Today we begin. A list is an ordered collection of items."}]})
    db.bulk_import_json(doc)
    assert len(generate_flashcards_from_lecture("SVC-2-M01L01")) == 2 and not generate_flashcards_from_lecture("SVC-2-M01L01")
    assert {c["back"] for c in get_all_flashcards("SVC-2")} == {"A list is an ordered collection of items.", "A part of a list."}


def test_placement_says_where_to_start():
    from core import student_services as ss
    t = ss.placement_start("python", [{"q": "a?", "choices": ["x", "y"], "answer": "x"}, {"q": "b?", "choices": ["x", "y"], "answer": "y"}])
    assert "answer" not in t["questions"][0]
    assert ss.placement_finish(t["test_id"], {"1": "A", "2": "B"})["recommended_level"] == "advanced"


def test_captions_follow_the_voice_and_break_where_people_pause():
    from media.captions import cues, estimate, save_timing, to_srt, to_vtt, word_times
    text = "A list keeps its items in order, so names[0] is first. It can change after it is made, because you can add items."
    audio = Path(tempfile.mkdtemp()) / "a.mp3"
    heard, t = [], 0.1
    for w in text.replace(",", "").replace(".", "").replace("names[0]", "names 0").split():
        heard.append((w, t, t + 0.25))
        t += 0.3
    save_timing(audio, heard)
    words = word_times(text, audio, t)
    assert [w.text for w in words] == text.split() and all(a.start <= b.start for a, b in zip(words, words[1:]))
    assert abs(words[3].start - heard[3][1]) < 0.01  # the engine's own time, not a guess
    cs = cues(words, t)
    assert all(len(line) <= 42 for c in cs for line in c.lines) and all(a.end <= b.start + 1e-6 for a, b in zip(cs, cs[1:]))
    assert " ".join(" ".join(c.lines) for c in cs) == text and not any(c.lines[-1].split()[-1] in ("the", "a", "so", "because", "is") for c in cs)
    assert to_vtt(cs).startswith("WEBVTT") and " --> " in to_srt(cs)
    assert len(cues(estimate(["Hi."], 0, 1))) == 1 and cues([]) == []


def test_every_slide_layout_draws_and_narration_is_said_as_written():
    from media.captions import cues, estimate
    from media.video.scene_builder import narration_of, scenes_from_text
    from media.video.slides import Slide, build_frames, on_screen
    assert narration_of({"narration_prompt": "Use **names[0]** and `my_list_name`, as shown [2]. See [docs](http://x)."}) == "Use names[0] and my_list_name, as shown. See docs."
    lec = {"title": "A very long lecture title that has to wrap onto a second line to fit", "core_terms": ["list", "index"], "learning_objectives": ["use a list"]}
    long = "supercalifragilistic" * 6
    for spec in ({"layout": "title", "heading": "T"}, {"layout": "points", "heading": long, "points": [long, "b"]}, {"layout": "steps", "heading": "S", "points": ["one"] * 6},
                 {"layout": "code", "heading": "C", "code": "x = 1\n" * 30, "output": "1"}, {"layout": "recap", "heading": "R", "points": ["a"]},
                 {"layout": "compare", "heading": "X", "left": {"title": "L", "points": ["a"]}, "right": {"title": "R", "points": ["b"]}},
                 {"layout": "flow", "heading": "F", "nodes": ["a", "b", long, "d", "e"], "links": ["x"]}, {"layout": "nonsense"}, {}):
        said = "A list keeps items. An index is a position in it."
        s = Slide(on_screen(lec, {"on_screen": spec}, said, 1, 3), lec, 640, 360, 1, 3)
        w = estimate(said.split(), 0, 4)
        f = build_frames(s, w, cues(w, 4), 4)
        assert f(0.0).shape == (360, 640, 3) and f(3.9).shape == (360, 640, 3)
    assert len(scenes_from_text({"title": "T", "generated_sections": [{"title": "One", "content": "word " * 40}]})) == 1
    assert scenes_from_text({"title": "Only a title"})[0]["narration_prompt"].startswith("Only a title")


def test_scene_list_undo_and_editing_suggestions():
    from core.clip_manager_headless import ClipManagerHeadless
    from llm.video_editing_agent import apply_suggestions
    scenes = [{"block_id": b, "narration_prompt": f"say {b}"} for b in "ABCDE"]
    m = ClipManagerHeadless()
    m.load(scenes)
    assert not m.update(0, narration_prompt="say A") and not m.can_undo, "typing nothing new is not a step"
    m.update(0, narration_prompt="new"); m.move(0, 2); m.remove(4)
    assert [s["block_id"] for s in m.clips] == ["B", "C", "A", "D"]
    m.undo(); m.undo(); m.undo()
    assert m.clips == scenes and m.redo() and m.clips[0]["narration_prompt"] == "new"
    # numbers mean the scenes as they were shown: dropping one must not shift the others
    out, did = apply_suggestions(scenes, {"order": [2, 1, 4], "drop": [0], "headings": {"2": "Start here", "9": "x"}})
    assert [s["block_id"] for s in out] == ["C", "D", "B", "E"] and out[0]["on_screen"]["heading"] == "Start here", out
    assert did == {"dropped": 1, "reordered": True, "headings": 1} and "on_screen" not in scenes[2]
    out, did = apply_suggestions(scenes, {"order": "nonsense", "drop": [0, 1, 2, 3], "headings": None})
    assert out == scenes and not any(did.values()), "a bad answer changes nothing"


def test_encoder_falls_back_to_the_processor(monkeypatch, tmp_path):
    from media import hw_detect
    monkeypatch.setenv("GFU_ENCODER", "cpu")
    hw_detect.best_encoder.cache_clear()
    assert hw_detect.best_encoder() == hw_detect.CPU
    monkeypatch.delenv("GFU_ENCODER")
    monkeypatch.setattr(hw_detect, "ffmpeg_exe", lambda: "no-such-ffmpeg")
    monkeypatch.setattr(hw_detect.tempfile, "gettempdir", lambda: str(tmp_path))
    hw_detect.best_encoder.cache_clear()
    assert hw_detect.best_encoder() == hw_detect.CPU
    monkeypatch.setattr(hw_detect, "_try_all", lambda: 1 / 0)
    hw_detect.best_encoder.cache_clear()
    assert hw_detect.best_encoder() == hw_detect.CPU, "the second program uses what the first one found"
    hw_detect.best_encoder.cache_clear()
