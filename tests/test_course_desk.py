"""The course desk: from the form to a course on campus, with everything a student can ask for in between."""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

import pytest

import core.course_desk as desk
import core.database as db
from academics import writing as w
from core import paths
from tests.fake_model import FakeModel


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "u.db")
    monkeypatch.setattr(paths, "DATA", tmp_path / "data")
    monkeypatch.setattr(paths, "EXPORTS", tmp_path / "exports")
    monkeypatch.setattr(paths, "LOGS", tmp_path / "logs")
    monkeypatch.setenv("GFU_DESK", "manual")  # no worker programs: the tests do the work
    db.init_db()
    return tmp_path


def planned(size="mini", **more) -> str:
    cid = desk.plan_course({"topic": "Packet switching", "size": size, **more}, fill=False)["course_id"]
    assert desk.work(cid, FakeModel()) == ""
    return cid


def written(size="mini") -> str:
    cid = planned(size)
    desk.approve(cid)
    assert desk.work(cid, FakeModel()) == ""
    return cid


def rows(sql: str, *a) -> list[dict]:
    with db.tx() as con:
        return [dict(r) for r in con.execute(sql, a).fetchall()]


def test_plan_waits_for_the_student_then_becomes_a_course(home):
    cid = planned()
    s = desk.state(cid)
    assert s["needs_approval"] and not s["on_campus"] and s["lectures"] == 4
    assert desk.get(cid)["prerequisites"] is not None  # a student sees what they need before they agree
    first = desk.syllabi()
    assert [x["course_id"] for x in first] == [cid] and Path(first[0]["file"]).is_file()
    assert (home / "data" / "syllabi" / "index.html").is_file()
    lec = w.lectures(desk.get(cid))
    desk.approve(cid, {"title": "Packets by hand", "drop": [lec[-1]["lecture_id"]], "rename": {lec[0]["lecture_id"]: "Why packets"}})
    assert desk.work(cid, FakeModel()) == ""
    s = desk.state(cid)
    assert s["status"] == "complete" and s["ready"] == 3 and s["score"] is not None
    assert next(a for a in db.get_all_achievements() if a["id"] == "first_curriculum")["unlocked_at"]
    c = db.get_course(cid)
    assert c["title"] == "Packets by hand" and 0 < c["credits"] < 1  # what three lectures are worth, not 3
    assert rows("SELECT title FROM lectures WHERE id=?", lec[0]["lecture_id"])[0]["title"] == "Why packets"
    kinds = [a["type"] for a in db.get_assignments(cid)]
    assert kinds.count("quiz") == 2 and kinds.count("homework") == 2
    assert Path(desk.syllabi()[0]["file"]).read_text(encoding="utf-8").startswith("<!DOCTYPE html>")
    assert len(desk.syllabi()) == 1 and (home / "data" / "syllabi" / "_old").is_dir()  # renamed: the first version is kept, out of the way
    assert "Why packets" in desk.syllabus(cid)["markdown"] and "Why packets" in desk.page(cid)
    assert desk.textbook(cid).is_file()


def test_blanks_are_filled_and_auto_needs_no_approval():
    cid = desk.plan_course({"topic": "Bridges", "size": "lesson"}, fill=True, auto=True)["course_id"]
    m = FakeModel()
    assert desk.work(cid, m) == "" and "form" in m.calls
    assert desk.state(cid)["status"] == "complete" and desk.get(cid)["form"]["size"] == "lesson"


def test_what_a_student_asks_for_is_done_and_grades_survive():
    cid = written()
    quiz = next(a["id"] for a in db.get_assignments(cid) if a["type"] == "quiz")
    db.submit_assignment(quiz, 90, "good")
    doc = desk.get(cid)
    m1, lec = doc["modules"][0], doc["modules"][0]["lectures"][0]
    desk.ask(cid, "expand", lec["lecture_id"], "more about queues", 1)
    desk.ask(cid, "expand", m1["module_id"], "wireless links", 1)
    desk.ask(cid, "expand", m1["module_id"], "wireless links", 1)  # pressed twice: done once
    desk.ask(cid, "rewrite", lec["lecture_id"], "with a story", section=lec["sections"][0]["heading"])
    assert desk.state(cid)["waiting"] == 3
    old = lec["sections"][0]["text"]
    assert desk.work(cid, FakeModel()) == ""
    now = desk.get(cid)
    l2 = w.find(now, lec["lecture_id"])[1]
    assert len(l2["sections"]) == len(lec["sections"]) + 1 and l2["sections"][0]["text"] != old
    assert len(now["modules"][0]["lectures"]) == len(m1["lectures"]) + 1 and desk.state(cid)["status"] == "complete"
    assert next(a for a in db.get_assignments(cid) if a["id"] == quiz)["score"] == 90
    assert json.loads(db.get_lecture(lec["lecture_id"])["data"])["sections"][0]["text"] == l2["sections"][0]["text"]
    assert [r["state"] for r in rows("SELECT state FROM course_asks")] == ["done"] * 3


def test_companion_courses_are_courses_of_their_own():
    cid = written()
    mid = desk.get(cid)["modules"][0]["module_id"]
    desk.ask(cid, "jargon")
    desk.ask(cid, "decompose", mid, size="lesson")
    desk.ask(cid, "bridge", request="binary numbers; units")
    desk.work(cid, FakeModel())
    by = {c["kind"]: c for c in desk.courses() if c["course_id"] != cid}
    assert set(by) == {"jargon", "module", "bridge"}, by
    assert by["jargon"]["status"] == "complete" and by["jargon"]["on_campus"] and db.get_course(by["jargon"]["course_id"])["is_jargon_course"] == 1
    assert by["module"]["status"] == "planning"  # its syllabus waits for the student
    for k in ("module", "bridge"):
        desk.work(by[k]["course_id"], FakeModel())
    assert desk.state(by["bridge"]["course_id"])["status"] == "complete" and desk.state(by["module"]["course_id"])["needs_approval"]
    assert len(rows("SELECT id FROM lectures WHERE course_id=?", cid)) == 4  # nothing of the first course was overwritten


def test_an_imported_course_is_adopted_audited_and_repaired():
    old = {"course_id": "OLD1", "title": "Old networks", "description": "d", "credits": 3, "modules": [{"module_id": "M1", "title": "Links", "lectures": [
        {"lecture_id": "L1", "title": "Cables", "duration_min": 60, "learning_objectives": ["Explain cables"], "video_recipe": {"scene_blocks": [{"block_id": "A", "narration_prompt": "Cables carry signals.", "duration_s": 60}]}}]}]}
    n, errors = db.bulk_import_json(json.dumps(old))
    assert n == 1, errors
    a = desk.audit("OLD1")
    assert a["score"] <= 40 and any("credits" in p["what"] for p in a["problems"])
    assert desk.state("OLD1")["status"] == "imported" and not rows("SELECT * FROM course_docs")  # looking changes nothing
    desk.ask("OLD1", "repair")
    assert desk.work("OLD1", FakeModel()) == ""
    b = desk.audit("OLD1")
    assert b["score"] > a["score"] and desk.state("OLD1")["status"] == "complete"
    assert db.get_course("OLD1")["credits"] < 1 and len(rows("SELECT id FROM lectures WHERE course_id='OLD1'")) == 1


def test_an_imported_course_is_changed_only_where_it_was_asked():
    lec = lambda i: {"lecture_id": f"P{i}", "title": f"Part {i}", "learning_objectives": [f"Explain part {i}"], "core_terms": ["cable", "socket", "relay", "signal"],  # noqa: E731
                     "video_recipe": {"scene_blocks": [{"block_id": "A", "narration_prompt": "Cables carry signals.", "duration_s": 60}]}}
    assert db.bulk_import_json(json.dumps({"course_id": "OLD2", "title": "Parts", "credits": 3, "modules": [{"module_id": "PM1", "title": "One", "lectures": [lec(1), lec(2)]}]}))[0] == 1
    desk.ask("OLD2", "jargon")
    m = FakeModel()
    assert desk.work("OLD2", m) == "" and set(m.calls) == {"terms"}
    desk.ask("OLD2", "expand", "P1", "show how a cable is made")
    assert desk.work("OLD2", FakeModel()) == ""
    one, two = desk.get("OLD2")["modules"][0]["lectures"]
    assert one["text"] and one["checks"] and not two.get("text") and not desk.get("OLD2")["modules"][0].get("quiz")
    desk.ask("OLD2", "repair")  # the whole course: then all of it
    assert desk.work("OLD2", FakeModel()) == "" and desk.get("OLD2")["modules"][0]["lectures"][1]["text"]


def test_scenes_changed_in_the_editor_are_kept():
    cid = written("lesson")
    lec = w.lectures(desk.get(cid))[0]
    row = db.get_lecture(lec["lecture_id"])
    data = json.loads(row["data"])
    data["video_recipe"]["scene_blocks"][0]["narration_prompt"] = "My own words for this scene."
    db.upsert_lecture(row["id"], row["module_id"], cid, row["title"], row["duration_min"], 0, data)
    assert w.lectures(desk.get(cid))[0]["video_recipe"]["scene_blocks"][0]["narration_prompt"] == "My own words for this scene."
    desk.ask(cid, "expand", lec["lecture_id"], "more", 1)
    desk.work(cid, FakeModel())
    assert "My own words for this scene." in db.get_lecture(lec["lecture_id"])["data"]


def test_a_model_that_cannot_be_reached_stops_the_work_and_says_so():
    from llm.providers import ModelError

    class Down(FakeModel):
        def json(self, *a):
            self.calls.append("x")
            raise ModelError("[LLM ERROR] (network) Network error. Check your internet connection.")
    cid, m = desk.plan_course({"topic": "x y", "size": "mini"}, fill=False)["course_id"], Down()
    assert "Network error" in desk.work(cid, m) and len(m.calls) == 1
    assert "Network error" in desk.state(cid)["text"]
    assert desk.work(cid, FakeModel()) == "" and desk.state(cid)["needs_approval"]


def test_one_worker_a_lane_and_a_dead_one_is_replaced():
    cid = planned()
    me = desk._Lane(cid)
    assert me.claim() and desk.live(cid)
    assert not desk._Lane(cid).claim()
    with pytest.raises(desk.DeskError):
        desk.approve(cid)
    with db.tx() as con:
        con.execute("UPDATE course_work SET beat=? WHERE lane=?", (time.time() - 500, cid))
    assert not desk.live(cid) and desk._Lane(cid).claim()
    me._end.set()


def test_stop_keeps_what_is_written_and_continue_goes_on():
    cid = planned()
    desk.approve(cid)

    class Stops(FakeModel):
        def text(self, *a):
            if self.calls.count("section") == 2:
                desk.stop(cid)
            return super().text(*a)
    m = Stops()
    desk.work(cid, m)
    s = desk.state(cid)
    assert s["status"] == "writing" and not s["working"] and 0 < s["done"] < s["total"] and "left" in s["text"]
    assert desk.resume_all() == []  # stopped on purpose: it does not start by itself
    desk.start(cid)
    desk.work(cid, FakeModel())
    assert desk.state(cid)["status"] == "complete"


def test_steps_from_several_computers_arrive_at_the_same_time():
    cid = planned()
    desk.approve(cid)
    base = desk.get(cid)
    todo = [s for s in w.steps(base) if s.startswith("text:")]
    parts = []
    for s in todo:
        c = json.loads(json.dumps(base))
        w.Writer(FakeModel().text, FakeModel().json).run(c, s)
        parts.append((s, w.piece(c, s)))
    errors: list[Exception] = []

    def send(s, p):
        try:
            desk.put_step(cid, s, p)
        except Exception as e:  # noqa: BLE001
            errors.append(e)
    ts = [threading.Thread(target=send, args=x) for x in parts]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors, errors
    assert all(x.get("text") for x in w.lectures(desk.get(cid))) and desk.state(cid)["ready"] == 4


def test_deleting_a_course_leaves_nothing_at_the_desk(home):
    cid = written("lesson")
    db.delete_course(cid)
    assert desk.courses() == [] and desk.syllabi() == []
    assert list((home / "data" / "syllabi" / "_old").glob("*.html"))


def test_videos_wait_in_one_queue(monkeypatch):
    cid = written("lesson")
    lid = w.lectures(desk.get(cid))[0]["lecture_id"]
    import media.video_engine as ve
    seen = []
    monkeypatch.setattr(ve, "render_lecture", lambda data, out, quality="", progress=None: (progress(0.5, "voice"), seen.append((data["lecture_id"], quality)), [Path("a.mp4")])[-1])
    desk.ask(cid, "render", lid, quality="draft")
    desk.ask(cid, "render")
    assert len(desk.renders()["waiting"]) == 2 and desk.state(cid)["waiting"] == 0
    desk.work(desk.RENDER)
    assert seen == [(lid, "draft"), (lid, "")] and [j["state"] for j in desk.renders()["last"]] == ["done", "done"]


def test_answers_in_own_words_are_read_and_a_rubric_is_added_up():
    from core.grading import grade_submission
    db.save_assignment({"id": "Q1", "title": "Quiz", "type": "quiz", "data": {"questions": [
        {"prompt": "Pick", "choices": ["one", "two"], "correct_answer": "two", "points": 1}, {"prompt": "How long?", "correct_answer": "3.33 s", "points": 1},
        {"prompt": "Why packets?", "correct_answer": "Many senders can share a link", "points": 2}]}})
    asked = []

    def ask(user, schema, n):
        asked.append(user)
        return {"answers": [{"number": 3, "percent": 50, "comment": "Half of it."}]}
    g = grade_submission("Q1", "B\n3.3\nbecause of sharing", ask=ask)
    assert g["ok"] and g["score"] == 75.0 and "Half of it" in g["feedback"]
    assert "Pick" not in asked[0] and "How long" not in asked[0]  # only what needs reading is sent
    db.save_assignment({"id": "H1", "title": "Homework", "type": "homework", "description": "Draw a network", "data": {"rubric": [{"criterion": "Right", "points": 60}, {"criterion": "Clear", "points": 40}]}})
    g = grade_submission("H1", "my work", ask=lambda *a: {"criteria": [{"criterion": "Right", "reason": "r", "percent": 50}, {"criterion": "Clear", "reason": "c", "percent": 100}], "feedback": "Good start."})
    assert g["score"] == 70.0 and g["passed"] and g["feedback"].startswith("Good start.")

    def down(*a):
        raise RuntimeError("no model")
    db.save_assignment({"id": "H2", "title": "Homework 2", "type": "homework", "data": {}})
    db.submit_assignment("H2", None, "text")
    g = grade_submission("H2", ask=down)
    assert not g["ok"] and next(a for a in db.get_assignments() if a["id"] == "H2")["score"] is None


def test_videos_rendered_on_another_computer_are_taken_over(tmp_path, monkeypatch):
    import media.output_paths as op
    monkeypatch.setattr(op, "EXPORTS_ROOT", tmp_path / "exports")
    doc = w.new_course({"topic": "Links", "size": "lesson"})
    m = {"module_id": doc["course_id"] + "-M01", "title": "One", "planned": 1, "lectures": [{"lecture_id": doc["course_id"] + "-M01-L01", "title": "A", "sections": [{"id": "S1", "heading": "h", "text": "Some text."}]}]}
    doc.update(title="Links", modules=[m], status="writing")
    desk.put(doc)
    lid = m["lectures"][0]["lecture_id"]
    assert desk.videos(doc["course_id"]) == {}
    (tmp_path / "x.mp4").write_bytes(b"film")
    (tmp_path / "x.vtt").write_text("WEBVTT")
    assert desk.take_videos(doc["course_id"], {lid: str(tmp_path / "x.mp4"), "nobody": str(tmp_path / "x.mp4")}) == 1
    f = Path(desk.videos(doc["course_id"])[lid])
    assert f.read_bytes() == b"film" and f.with_suffix(".vtt").is_file()
    (tmp_path / "y.mp4").write_bytes(b"new film")
    assert desk.take_videos(doc["course_id"], {lid: str(tmp_path / "y.mp4")}) == 1 and f.read_bytes() == b"new film" and (tmp_path / "x.mp4").read_bytes() == b"film"
