"""The Professor outside of the course desk, the agent's tools, and importing a course piece by piece. No model is called."""
import json
import os
import re
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["GFU_DESK"] = "manual"

import core.course_desk as desk  # noqa: E402
import core.database as db  # noqa: E402
import llm.professor_content as content  # noqa: E402
from academics import prompts, sums  # noqa: E402
from llm.professor import Professor  # noqa: E402
from llm.tools import call_tool, list_tools  # noqa: E402
from tests.fake_model import FakeModel  # noqa: E402

db.init_db()
QUIZ = {"questions": [{"q": "What is 2 + 3?", "type": "choice", "options": ["4", "5", "6"], "answer": "5", "explain": "Count on from 2.", "skill": "understand"},
                      {"q": "Why does a router need two addresses?", "type": "short", "options": [], "answer": "One for each network.", "explain": "It stands in both.", "skill": "understand"},
                      {"q": "Broken", "type": "choice", "options": ["a", "b"], "answer": "z", "explain": "", "skill": "understand"}]}


def says(monkeypatch, *answers):
    left = list(answers)

    def fake(cfg, system, user, schema, max_tokens, temperature=0.5, **k):
        a = left.pop(0) if len(left) > 1 else left[0]
        if isinstance(a, Exception):
            raise a
        return json.loads(json.dumps(a))
    monkeypatch.setattr(content, "complete_json", fake)


@pytest.fixture(scope="module")
def course():
    c = desk.plan_course({"topic": "Packet switching", "size": "mini"}, fill=False)["course_id"]
    desk.work(c, FakeModel())
    desk.approve(c)
    desk.work(c, FakeModel())
    return c


def test_a_quiz_has_only_usable_questions(monkeypatch):
    says(monkeypatch, QUIZ)
    d = Professor("t").generate_quiz({"title": "Networks"}, 3).parsed_json
    assert [q["question"] for q in d["questions"]] == ["What is 2 + 3?", "Why does a router need two addresses?"]
    assert d["questions"][0]["answer"] in d["questions"][0]["choices"]


def test_what_the_model_cannot_do_is_said_and_not_invented(monkeypatch):
    says(monkeypatch, RuntimeError("no connection"))
    r = Professor("t").study_guide({"title": "Networks"})
    assert r.failed and r.parsed_json is None and "no connection" in str(r)


def test_a_grade_stays_between_0_and_100(monkeypatch):
    says(monkeypatch, {"strengths": [], "improvements": [], "feedback": "ok", "score": 100})
    d = Professor("t").grade_essay("My essay").parsed_json
    assert d["score"] == 100 and d["grade"] == "A"


def test_a_check_without_ai_becomes_graded_work(monkeypatch, course):
    a = next(x for x in db.get_assignments(course) if x["type"] == "homework")
    says(monkeypatch, QUIZ)
    assert Professor("t").generate_verification(a["id"]).parsed_json
    row = next(x for x in db.get_assignments(course) if x["id"] == f"{a['id']}-PROVE")
    assert row["type"] == "verification" and len(json.loads(row["data"])["questions"]) == 2


def test_every_tool_says_what_it_does_and_takes_what_it_names():
    import inspect
    for t in list_tools():
        assert len(t.description) > 15, t.name
        have = inspect.signature(t.handler).parameters
        free = any(p.kind is p.VAR_KEYWORD for p in have.values())
        assert not (set(t.parameters.get("properties", {})) - set(have)) or free, t.name
        assert not (set(t.parameters.get("required", [])) - set(t.parameters["properties"])), t.name


def test_tools_work_on_a_real_course(course):
    lid = next(x["lecture_id"] for m in desk.get(course)["modules"] for x in m["lectures"])
    assert call_tool("course_status", {})["ok"] and call_tool("audit_course", {"course_id": course})["ok"]
    scenes = call_tool("list_scenes", {"lecture_id": lid})["result"]["scenes"]
    n, last = len(scenes), scenes[-1]["block_id"]
    r = call_tool("reorder_scenes", {"lecture_id": lid, "scene_order": [last]})  # naming one scene used to delete all the others
    assert r["ok"] and r["result"]["scenes"] == n
    assert call_tool("list_scenes", {"lecture_id": lid})["result"]["scenes"][0]["block_id"] == last
    r = call_tool("add_scene", {"lecture_id": lid, "narration_prompt": "One more thing about it. " * 5, "on_screen": {"layout": "points", "heading": "More", "points": ["a", "b"]}})
    assert r["ok"] and r["result"]["scenes"] == n + 1
    assert not call_tool("edit_scene", {"lecture_id": lid, "block_id": "none"})["ok"]
    assert call_tool("render_lecture", {"lecture_id": lid, "quality": "storyboard"})["result"]["status"] == "queued"


def test_the_agent_can_be_stopped_and_does_not_call_unfinished_work_finished(monkeypatch):
    from llm import agent
    monkeypatch.setattr(agent, "chat", lambda cfg, messages: (time.sleep(0.05), "I am thinking about it.")[1])
    job = agent.create_job("Look at my courses", max_steps=3)
    job.config.rate_limit_delay = 0
    assert agent.run_agent(job).status == "paused" and "3 steps" in job.error
    job = agent.create_job("Look at my courses again", max_steps=500)
    job.config.rate_limit_delay = 0
    agent.save_job(job)
    assert agent.launch(job.job_id) and agent.running(job.job_id) and not agent.launch(job.job_id)
    time.sleep(0.3)
    agent.halt(job.job_id)
    for _ in range(60):
        if not agent.running(job.job_id):
            break
        time.sleep(0.05)
    assert not agent.running(job.job_id) and agent.load_job(job.job_id).status == "paused"


# ─── A course from another chatbot, piece by piece ────────────────────────────

def _credits(cid):
    return db.get_course(cid)["credits"]


def test_the_guide_is_one_text_and_its_examples_are_what_the_importer_takes():
    assert (ROOT / "schemas" / "SCHEMA_GUIDE.md").read_text(encoding="utf-8") == prompts.GUIDE
    blocks = [json.loads(b) for b in re.findall(r"```json\n(.*?)```", prompts.GUIDE, re.S)]
    assert len(blocks) == 5
    for b in blocks:
        n, errors = db.bulk_import_json(b)
        assert n == 1 and not errors, errors
    lec = json.loads(db.get_lecture("home-networks-M1L1")["data"])
    assert lec["text"] and lec["video_recipe"]["scene_blocks"][0]["on_screen"]["layout"] == "steps" and lec["checks"] and lec["problems"]


def test_pieces_pasted_together_with_talk_around_them_make_one_course():
    text = " ".join(f"Sentence {i} explains how the address of a network is found from the address of a machine." for i in range(110))
    outline = {"course_id": "piece", "title": "Pieces", "modules": [{"module_id": "M1", "title": "One", "lectures": [{"lecture_id": "L1", "title": "First"}, {"lecture_id": "L2", "title": "Second"}]}]}
    fence = lambda d: f"Here it is:\n```json\n{json.dumps(d, indent=1)}\n```\nSay next [when ready].\n"  # noqa: E731
    say = lambda i: {"narration": text[:700] + str(i), "on_screen": {"layout": "points", "heading": "H", "points": ["a", "b"]}}  # noqa: E731
    n, errors = db.bulk_import_json(fence(outline) + fence({"course_id": "piece", "lecture_id": "L1", "text": text}) + fence({"course_id": "piece", "lecture_id": "L1", "scenes": [say(1), say(2)]})
                                    + fence({"course_id": "piece", "lecture_id": "L1", "part": 2, "scenes": [say(3)]}))
    assert n == 4 and not errors, errors
    lec = json.loads(db.get_lecture("piece-L1")["data"])
    assert lec["title"] == "First" and lec["text"] == text and len(lec["video_recipe"]["scene_blocks"]) == 3
    db.bulk_import_json(outline)  # the outline once more: what was written stays
    assert json.loads(db.get_lecture("piece-L1")["data"])["text"] == text
    db.bulk_import_json({"course_id": "piece", "assignments": [{"assignment_id": "Q", "title": "Quiz", "type": "quiz", "due_after_lecture": "L2", "questions": [{"prompt": "x?", "choices": ["a", "b"], "correct_answer": "b"}]}]})
    assert next(a for a in db.get_assignments("piece"))["lecture_id"] == "piece-L2"
    assert _credits("piece") < 0.2  # one written lecture is not a 3-credit course


def test_a_broken_or_homeless_piece_is_named():
    n, errors = db.bulk_import_json('{"course_id": "x", "title": "cut off", "modules": [{"title": "a"')
    assert n == 0 and "cut off" in errors[0]
    n, errors = db.bulk_import_json({"course_id": "nowhere", "lecture_id": "L9", "text": "words"})
    assert n == 0 and "outline" in errors[0]


# ─── Calculations ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text", ["5 GB / 2.5 MB/s = 20 min", "3 x 4 = 13", "v = 120 km / 2 h = 70 km/h"])
def test_a_wrong_calculation_is_found(text):
    assert sums.wrong(text)


@pytest.mark.parametrize("text", ["5 GB / 2.5 MB/s = 2000 s", "10 / 3 = 3.33", "100 / 7 = 14", "1 GB = 1024 MB", "7 * 8 = 56", "v = 120 km / 2 h = 60 km/h", "x = 3", "In binary 1 + 1 = 10."])
def test_a_right_calculation_is_left_alone(text):
    assert not sums.wrong(text)
