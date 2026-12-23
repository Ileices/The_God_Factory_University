"""The course writer: a course is planned to a real size, written piece by piece, measured, audited, repaired and enlarged."""
import copy
import json

import pytest

from academics import audit, load, reader, schemas, writing
from tests.fake_model import FakeModel


def make(size="mini", spoil=None, **form):
    fake, saved = FakeModel(spoil), []
    w = writing.Writer(fake.text, fake.json, lambda c: saved.append(json.dumps(c)))
    return w, writing.new_course({"topic": "Home networks", "size": size, **form}), fake, saved


@pytest.fixture(scope="module")
def written():
    w, c, fake, saved = make("short")
    w.write(c, workers=3)
    assert c["status"] == "planning" and not writing.steps(c)  # the syllabus waits for the student
    c["status"] = "writing"
    w.write(c, workers=4)
    return w, c, fake, saved


@pytest.fixture()
def course(written):
    return written[0], copy.deepcopy(written[1])


def test_credits_follow_the_carnegie_unit():
    p = load.plan("3", "Undergraduate")
    assert p["lectures"] == 45 and 130 <= p["hours"]["total"] <= 140 and sum(p["weights"].values()) == 100 and p["hours"]["class"] == 45
    assert load.plan("lesson")["credits"] == 0 and load.plan("short", hours_per_week=100)["weeks"] == 1
    # one JSON answer of the old kind: it said 3 credits
    old = {"title": "All of it", "credits": 3, "modules": [{"module_id": "M1", "title": "M", "lectures": [
        {"lecture_id": "L1", "title": "One", "duration_min": 60, "learning_objectives": ["Understand it"], "assessment": {"quiz_questions": 5}, "video_recipe": {"scene_blocks": [{"block_id": "A", "narration_prompt": "Explain networks..."}]}}]}]}
    a = audit.course(old)
    assert load.measure(old)["credits"] == 0 and a["score"] <= 40
    said = " ".join(p["what"] for p in a["problems"])
    assert "it says 3 credits" in said and "none is written" in said


def test_a_course_is_written_completely_and_saved_after_every_step(written):
    _, c, fake, saved = written
    assert c["status"] == "complete" and not c["trouble"] and not writing.steps(c)
    assert len(writing.lectures(c)) == 9 and len({x["lecture_id"] for x in writing.lectures(c)}) == 9 and len(saved) > 60
    for lec in writing.lectures(c):
        p = c["load"]["lecture"]
        assert len(lec["sections"]) == p["sections"] and lec["checks"] and lec["problems"] and lec["glossary"]
        assert all(q["answer"] in q["options"] for q in lec["checks"] if q.get("type") == "choice")
        blocks = lec["video_recipe"]["scene_blocks"]
        assert [b["block_id"] for b in blocks] == [f"{i + 1:02d}" for i in range(len(blocks))] and blocks[-1]["on_screen"]["layout"] == "recap"
    assert all(len(m["quiz"]["questions"]) >= 5 and sum(r["points"] for r in m["homework"]["rubric"]) == 100 for m in c["modules"])
    assert {e["kind"] for e in c["exams"]} == {"final"} and c["project"]["milestones"]
    assert c["credits"] == load.measure(c)["credits"] and writing.progress(c)["phase"] == "complete"


def test_faults_are_asked_for_again_and_a_dead_step_does_not_end_the_course():
    w, c, fake, _ = make("lesson", {"outline", "section", "scenes", "practice"})
    w.write(c)
    c["status"] = "writing"
    w.write(c)
    assert c["status"] == "complete" and "In this lecture we will" not in c["modules"][0]["lectures"][0]["text"]

    def dead(system, user, schema, purpose, n):
        if purpose == "practice":
            raise RuntimeError("model unloaded")
        return fake.json(system, user, schema, purpose, n)
    w, c, *_ = make("lesson")
    w._ask_json = dead
    w.write(c)
    c["status"] = "writing"
    w.write(c)
    assert c["trouble"] == [f"practice:{c['modules'][0]['lectures'][0]['lecture_id']}"] and c["status"] == "writing" and c["modules"][0]["lectures"][0]["text"]


@pytest.mark.parametrize("stubborn", [False, True])
def test_a_module_close_to_an_earlier_one_does_not_end_the_course(stubborn):
    """The model proposes the lectures of an earlier module again. It is told which titles are taken; if it repeats them all the same, the module's name tells them apart."""
    w, c, fake, _saved = make("short")
    plain, asked = fake.json, []

    def json_(system, user, schema, purpose, max_tokens):
        r = plain(system, user, schema, purpose, max_tokens)
        if purpose == "plan":
            asked.append(user)
            if stubborn or "cannot be used again" not in user:
                for i, x in enumerate(r["lectures"]):
                    x["title"] = f"The same lecture {i}"
        return r
    w._ask_json = json_
    w.write(c, workers=1)
    titles = [x["title"] for x in writing.lectures(c)]
    assert c["status"] == "planning" and not c["trouble"] and len(c["modules"]) >= 2 and all(m["lectures"] for m in c["modules"])
    assert len(titles) == len(set(titles))
    told = [q for q in asked if "cannot be used again" in q]
    assert told and "The same lecture 0" in told[0]
    assert stubborn == any(t.startswith(c["modules"][1]["title"] + ": ") for t in titles)


def test_expand_adds_and_keeps_what_is_there(course):
    w, c = course
    lec = c["modules"][0]["lectures"][0]
    before, scenes = lec["text"], len(load.scenes_of(lec))
    left = w.expand(c, lec["lecture_id"], "more about wireless interference", 2)
    assert left and all(lec["lecture_id"] in s for s in left) and c["status"] == "writing"
    w.write(c, workers=2)
    assert c["status"] == "complete" and before[:400] in lec["text"] and len(load.scenes_of(lec)) > scenes and lec["sections"][-1]["request"].startswith("more about")
    n, m = len(writing.lectures(c)), c["modules"][1]
    w.expand(c, m["module_id"], "", 1)
    w.expand(c, "course", "security", 1)
    w.write(c, workers=2)
    assert c["status"] == "complete" and len(writing.lectures(c)) == n + 1 + 3 and set(m["quiz"]["covers"]) == {x["lecture_id"] for x in m["lectures"]}
    with pytest.raises(ValueError):
        w.expand(c, "nothing-here", "x")


def test_grow_makes_a_short_course_a_credit_course(course):
    w, c = course
    first = writing.lectures(c)[0]["text"]
    w.grow(c, "1")
    w.write(c, workers=4)
    assert len(writing.lectures(c)) >= 15 and c["status"] == "complete" and writing.lectures(c)[0]["text"] == first
    assert {e["kind"] for e in c["exams"]} == {"midterm", "final"}
    with pytest.raises(ValueError):
        w.grow(c, "mini")


def test_audit_finds_damage_and_repair_puts_it_right(course):
    w, c = course
    a = audit.course(c)
    assert not [p for p in a["problems"] if p["severity"] == "stop"]
    one, two = writing.lectures(c)[:2]
    one["video_recipe"] = {"scene_blocks": [{"block_id": "01", "narration_prompt": "Explain what a router is..."}]}
    two["checks"] = [{"q": "Which of these is it?", "type": "choice", "options": ["a", "b", "c"], "answer": "z"}]
    b = audit.course(c)
    assert b["score"] < a["score"] and {f"video:{one['lecture_id']}", f"practice:{two['lecture_id']}"} <= set(b["steps"])
    w.repair(c)
    w.write(c, workers=2)
    after = audit.course(c)
    assert c["status"] == "complete" and not {f"video:{one['lecture_id']}", f"practice:{two['lecture_id']}"} & set(after["steps"])


def test_terms_course_prerequisites_and_decompose(course):
    w, c = course
    j = w.jargon(c)
    assert j["parent_course_id"] == c["course_id"] and j["is_jargon_course"] and j["status"] == "complete" and not writing.steps(j)
    terms = j["jargon"]["terms"]
    assert len(terms) >= 8 and all(q["answer"] in q["options"] for q in j["modules"][0]["quiz"]["questions"])
    w.run(c, "prerequisites:course")
    ready = writing.readiness(c, [c["prerequisites"][0]["topic"]])
    assert ready[0]["covered"]
    b = writing.bridge(c, ["Binary numbers"])
    assert b["bridge_for"] == c["course_id"] and b["load"]["lectures"] == 1
    d1, d2 = (w.decompose(c, m["module_id"]) for m in c["modules"][:2])
    assert d1["course_id"] != d2["course_id"] and d1["parent_module"] == c["modules"][0]["module_id"] and d1["depth_level"] == 1
    w.write(d1)
    assert d1["modules"] and d1["title"]


def test_older_courses_are_adopted_with_their_words():
    old = {"id": "OLD-1", "title": "Python", "credits": 3, "difficulty_level": "Freshman", "modules": [{"id": "M1", "title": "Start", "lectures": [
        {"id": "L1", "title": "Names", "duration_min": 60, "learning_objectives": ["Use a name"], "generated_sections": [{"title": "Names", "content": "## Names\nA name refers to a value. " + "It can be used again. " * 30}]},
        {"id": "L2", "title": "Loops", "video_recipe": {"scene_blocks": [{"block_id": "A", "narration_prompt": "A loop repeats its body."}]}}]}]}
    c = writing.adopt(old)
    assert "credits" in old and "sections" not in old["modules"][0]["lectures"][0]  # the original is not touched
    assert c["level"] == "Undergraduate" and "A name refers to a value." in c["modules"][0]["lectures"][0]["text"] and c["load"]["lectures"] == 2
    w, _, fake, _ = make()
    w.repair(c)
    w.write(c, workers=2)
    assert not c["trouble"] and c["status"] == "complete" and c["credits"] < 1
    assert any("Keep what is right in it" in q and "A name refers to a value." in q for q in fake.asked)  # rewritten from its own words


def test_pieces_travel_between_computers(written):
    w, c = written[0], writing.new_course({"topic": "Home networks", "size": "mini"})
    w.write(c)
    c["status"] = "writing"
    for _ in range(100):
        todo = writing.steps(c)
        if not todo:
            break
        away = json.loads(json.dumps(c))  # another computer works on its own copy and sends back only its part
        w.run(away, todo[0])
        writing.put_piece(c, todo[0], json.loads(json.dumps(writing.piece(away, todo[0]))))
    assert not writing.steps(c) and all(m.get("homework") and m.get("quiz") for m in c["modules"])


def test_form_is_filled_but_answers_are_kept():
    w, *_ = make()
    f, _ = w.fill_form({"topic": "  Bread   baking ", "level": "Professional"})
    assert f["topic"] == "Bread baking" and f["level"] == "Professional" and f["size"] in load.SIZES
    with pytest.raises(ValueError):
        writing.clean_form({"topic": " "})
    assert writing.clean_form({"topic": "x", "hours_per_week": "many", "size": "huge"})["hours_per_week"] == 6.0


def test_syllabus_and_pages_can_be_read(written):
    c = written[1]
    s = writing.syllabus(c)
    assert len(s["schedule"]) == s["weeks"] and sum(len(r["lectures"]) for r in s["schedule"]) == 9 and sum(g["percent"] for g in s["grading"]) == 100
    md = reader.markdown(s)
    assert "## " in md and "{" not in md
    for data in (c, s, c["modules"][0], writing.lectures(c)[0], {"anything": [1, {"nested": "<b>x</b>"}]}):
        p = reader.page(data)
        assert p["html"] and "<b>x</b>" not in p["html"]
    assert "correct_answer" not in reader.page(writing.to_campus(c))["html"]
    assert len(reader.textbook(c)) > 20000
    book = reader.textbook_html(c)  # a page, not Markdown in a file called .html
    assert book.startswith("<!DOCTYPE html>") and "\n## " not in book and book.count('href="#c') == len(c["modules"]) + len(writing.lectures(c)) + 2 == book.count(' id="c')


@pytest.mark.parametrize("bad", ["[image of Ethernet frame with labeled fields]", "diagram of a router", "structure of an atom"])
def test_a_drawing_is_not_asked_for_as_a_photo(bad):
    s = {"heading": "Frames"}
    assert writing.clean_screen({"layout": "picture", "heading": "x", "picture": bad}, s, "A frame has a header. It names the sender and the receiver.")["layout"] == "points"
    assert writing.clean_screen({"layout": "picture", "heading": "x", "picture": "glacier valley in Norway"}, s, "x")["layout"] == "picture"


def test_answers_are_matched_to_their_options():
    q = {"q": "Which device forwards packets?", "type": "choice", "options": ["A) a switch", "B) a router", "C) a cable"], "answer": "B"}
    assert writing.shuffled(writing.matched(q))["answer"] == "a router"
    assert writing.matched({**q, "answer": "a router, since it reads the address"})["answer"] == "B) a router"
    assert audit.question(writing.matched({**q, "answer": "none"}))


def test_repair_replaces_thin_homework_and_broken_quiz_questions(course):
    """The old homework stays until a better one is accepted; right quiz questions stay, the others are written again."""
    w, c = course
    m = c["modules"][0]
    m["homework"]["parts"] = [{"title": "Part 1", "task": "Part 1: Baseline (20 minutes)"}, {"title": "Part 2", "task": "Part 2: Report"}]
    m["quiz"]["questions"][0] = {"q": "Which of these is it?", "type": "choice", "options": ["a", "b", "c"], "answer": "z"}
    right = [q["q"] for q in m["quiz"]["questions"][1:]]
    mid = m["module_id"]
    assert {f"homework:{mid}", f"quiz:{mid}"} <= set(audit.course(c)["steps"])
    left = w.repair(c)
    assert {f"homework:{mid}", f"quiz:{mid}"} <= set(left) and m["homework"]["parts"][1]["task"] == "Part 2: Report"
    w.write(c, workers=2)
    assert not {f"homework:{mid}", f"quiz:{mid}"} & set(audit.course(c)["steps"]) and "redo" not in m["homework"]
    assert set(right) <= {q["q"] for q in m["quiz"]["questions"]}


def test_a_terms_course_is_judged_by_its_own_length(course):
    w, c = course
    words = [{"term": f"term{i}", "meaning": f"the meaning number {i} is a thing that one can point at in a home network, with a name of its own", "example": f"She restarted term{i} because the light was red, and the page loaded.",
              "from": f"Lecture {i // 5}"} for i in range(15)]
    j = writing.build_jargon(c, words)
    assert [len(x["glossary"]) for x in writing.lectures(j)] == [7, 8]
    assert not [p for p in audit.course(j)["problems"] if "words of about" in p["what"] or "would last" in p["what"]]


def test_one_number_written_two_ways_is_one_option():
    from academics.audit import question
    ask = {"type": "choice", "q": "Solve for x: 3(2x - 1) + 5 = 16", "answer": "x = 7/3"}
    assert question({**ask, "options": ["x = 2.33", "x = 7/3", "x = 3"]})
    assert not question({**ask, "options": ["x = 2", "x = 7/3", "x = 3"]})


def test_a_field_at_its_limit_ends_with_a_whole_sentence():
    sc = schemas.obj([], goal=schemas.text("", 60), code=schemas.text("", 30), points=schemas.arr(schemas.text("", 20)), free=schemas.text())
    long = "The student can bake a loaf at home. After that they learn mo"[:60]
    r = writing.ended({"goal": long, "code": "print(1)\nprint(2)\nprint(33333", "points": ["a list of many wor", "short"], "free": long}, sc)
    assert r == {"goal": "The student can bake a loaf at home.", "code": "print(1)\nprint(2)", "points": ["a list of many", "short"], "free": long}
    assert writing.ended({"goal": "x" * 59 + "."}, sc)["goal"].endswith("x.")

    def limits(x, path=""):
        if x.get("type") == "string" and "enum" not in x and "maxLength" not in x:
            yield path
        for k, v in (x.get("properties") or {}).items():
            yield from limits(v, f"{path}.{k}")
        if x.get("items"):
            yield from limits(x["items"], path)
    free = {p.split(".")[-1] for sc in (schemas.scenes(2, 3), schemas.outline({"modules": 2}), schemas.practice(2, 1), schemas.quiz(3), schemas.HOMEWORK, schemas.TERMS, schemas.FORM_FILL) for p in limits(sc)}
    assert free == {"task", "solution", "do", "with", "starter"}, free  # only what a student reads at length may be long


def test_a_complaint_changes_only_the_section_it_is_about():
    from academics.writing import Writer
    lec = {"sections": [{"heading": "Introduction", "teaches": "why decisions matter", "text": "We decide every day."},
                        {"heading": "The if statement", "teaches": "if runs a block when a condition is true", "text": "The condition number > 10 is true for 15."},
                        {"heading": "References", "teaches": "", "text": "Some books."}]}
    assert Writer._where(lec, "the if statement", "wrong") == 1
    assert Writer._where(lec, "", "It says \"number > 10 is true for 15\" but shows 5") == 1
    assert Writer._where(lec, "", "The reference to specific books at the end of the lecture is not necessary") == 2
    assert Writer._where(lec, "", "Thermodynamics of ovens remains entirely unexplored here") is None  # nothing is spoiled for it
    assert Writer._where(lec, "", "Thermodynamics of ovens", sure=True) in (0, 1, 2)  # the student's own wish always finds a place
