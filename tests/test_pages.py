"""Every page is drawn in Streamlit's own test runner, with an empty University and with courses in it: no exception, no HTML shown as text."""
import json
import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["GFU_DESK"] = "manual"  # no worker programs

testing = pytest.importorskip("streamlit.testing.v1")
import streamlit as st  # noqa: E402

import core.course_desk as desk  # noqa: E402
import core.database as db  # noqa: E402
from tests.fake_model import FakeModel  # noqa: E402

PAGES = sorted(p.name for p in (ROOT / "pages").glob("*.py"))
TAG = re.compile(r"</?(div|span|br|b|p|table|h\d)\b")


@pytest.fixture(scope="module")
def filled():
    db.init_db()
    c = desk.plan_course({"topic": "Packet switching", "size": "mini"}, fill=False)["course_id"]
    desk.work(c, FakeModel())
    desk.approve(c)
    desk.work(c, FakeModel())
    waits = desk.plan_course({"topic": "Rock formation", "size": "mini"}, fill=False)["course_id"]
    desk.work(waits, FakeModel())
    return c, waits


def _all(block):
    for c in block.children.values():
        if hasattr(c, "children"):
            yield from _all(c)
        yield c


def draw(name: str, monkeypatch, **state):
    monkeypatch.setattr(st, "page_link", lambda *a, **k: None)  # needs the real menu
    at = testing.AppTest.from_file(str(ROOT / "pages" / name), default_timeout=60)
    for k, v in state.items():
        at.session_state[k] = v
    at.run()
    look(at)
    return at


def look(at) -> None:
    assert not at.exception, [(e.message, e.stack_trace[-3:]) for e in at.exception]
    for zone in (at.main, at.sidebar):
        for e in _all(zone):
            p = getattr(e, "proto", None)
            for field in ("body", "label", "help", "caption", "text"):
                v = getattr(p, field, "") if p is not None else ""
                if isinstance(v, str) and TAG.search(v):
                    assert getattr(p, "allow_html", False), f"HTML shown as text: {v[:120]!r}"
                    assert not re.search(r"(^|\n[ \t]*\n)( {4,}|\t)</?\w", v), f"Markdown makes a code block of this HTML: {v[:120]!r}"
    assert all(b.label for b in at.button), "a button without a name"


@pytest.mark.parametrize("name", PAGES)
def test_page_with_courses(name, filled, monkeypatch):
    draw(name, monkeypatch)


def test_studio_shows_a_syllabus_to_approve_and_a_finished_course(filled, monkeypatch):
    done, waits = filled
    at = draw("22_Course_Studio.py", monkeypatch, studio_course=waits)
    assert any("Approve" in b.label for b in at.button)
    at = draw("22_Course_Studio.py", monkeypatch, studio_course=done)
    assert any("Study it" == b.label for b in at.button)


def test_a_lecture_can_be_finished_and_the_next_one_opened(filled, monkeypatch):
    from ui.course_views import lectures_of
    first, second, *_ = [x["id"] for x in lectures_of(filled[0])]
    at = draw("02_Lecture_Studio.py", monkeypatch, go_study=(filled[0], first))
    next(b for b in at.button if b.label == "I have finished this lecture").click().run()
    look(at)
    assert db.get_progress(first)["status"] == "completed"
    next(b for b in at.button if b.label == "Next lecture").click().run()
    look(at)
    assert second in [s.value for s in at.selectbox]


def test_the_scene_editor_changes_what_is_said(filled, monkeypatch):
    from ui.course_views import lectures_of
    lid = lectures_of(filled[0])[1]["id"]
    at = draw("04_Timeline_Editor.py", monkeypatch, go_study=(filled[0], lid))
    said = "These are the new words of the first scene, and they are long enough to be a sentence."
    at.text_area[0].set_value(said).run()
    look(at)
    next(b for b in at.button if b.label == "Save").click().run()
    look(at)
    assert json.loads(db.get_lecture(lid)["data"])["video_recipe"]["scene_blocks"][0]["narration_prompt"] == said
    course = desk.get(filled[0])  # the Course Studio takes the change over
    assert next(x for m in course["modules"] for x in m["lectures"] if x["lecture_id"] == lid)["video_recipe"]["scene_blocks"][0]["narration_prompt"] == said


def test_videos_are_put_in_the_queue(filled, monkeypatch):
    at = draw("05_Batch_Render.py", monkeypatch, vid_course=filled[0], vid_what="missing", vid_kind="storyboard")
    before = len(desk.renders()["waiting"])
    next(b for b in at.button if b.label == "Make them").click().run()
    look(at)
    assert len(desk.renders()["waiting"]) > before


def test_nothing_builds_html_over_several_indented_lines():
    """That is what showed </div> on every card: an empty line in the HTML ends it for Markdown, and what follows is code."""
    bad = []
    for f in [ROOT / "app.py", *(ROOT / "ui").glob("*.py"), *(ROOT / "pages").rglob("*.py")]:
        for m in re.finditer(r'st\.(?:markdown|write|caption)\(\s*[rf]*("""|\'\'\')(.*?)\1', f.read_text(encoding="utf-8"), re.S):
            if re.search(r"^[ \t]{4,}</?(div|span)", m.group(2), re.M):
                bad.append(f"{f.name}: {m.group(2)[:60]!r}")
    assert not bad, bad


def _bank(about, n, choices=4, avoid=None, model=None):
    _bank.n = getattr(_bank, "n", 0)
    out = []
    for _ in range(n):
        _bank.n += 1
        out.append({"q": f"Question {_bank.n}?", "options": ["yes", "no", "maybe"], "answer": "yes", "explain": "Because."})
    return out


def _sit(at, answer: str) -> None:
    for _ in range(25):
        if not at.radio:
            return
        at.radio[0].set_value(answer).run()
        look(at)
        next(b for b in at.button if b.label in ("Next", "Finish")).click().run()
        look(at)


def test_a_placement_test_from_the_subject_to_a_course(filled, monkeypatch):
    monkeypatch.setattr("core.question_bank.write", _bank)
    at = draw("12_Placement.py", monkeypatch)
    at.text_input[0].set_value("Networks").run()
    next(b for b in at.button if b.label == "Write the test").click().run()
    look(at)
    _sit(at, "yes")
    assert "advanced" in at.success[0].value and any(b.label == "Plan a course from here" for b in at.button)


def test_a_practice_ends_with_the_weakest_skill(filled, monkeypatch):
    monkeypatch.setattr("core.question_bank.write", _bank)
    at = draw("13_Test_Prep.py", monkeypatch)
    at.selectbox[2].set_value(5).run()
    next(b for b in at.button if b.label == "Write the practice").click().run()
    look(at)
    _sit(at, "no")
    assert "0 of 5 right" in at.success[0].value and any(b.label.startswith("Plan a short course on") for b in at.button)


def test_what_the_profile_says_is_used_for_courses(filled, monkeypatch):
    at = draw("15_Profile.py", monkeypatch)
    at.selectbox[0].set_value("9-12").run()
    look(at)
    try:
        assert desk.form()["defaults"]["level"] == "9-12"
        c = desk.plan_course({"topic": "Tides", "level": None}, fill=False, begin=False)["course_id"]
        assert desk.get(c)["form"]["level"] == "9-12"
        desk.forget(c)
    finally:
        db.set_setting("usual_level", "")
