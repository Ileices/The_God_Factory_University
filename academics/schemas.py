"""What a model fills in. Each piece is small enough to be done well in one answer; sizes come from load.plan().

Asked for a whole course in one JSON document, models wrote 1 to 2 minutes of speech and called it 3 credits (measured
2026-12-22 with four models). So no schema here has a place for credits or minutes, none shows "..." as an example, and
each says what the words are for: a student hears them or reads them and has nothing else.
"""
from __future__ import annotations

from typing import Any

SUBJECTS = ["Mathematics", "Computer Science", "Engineering", "Physics", "Chemistry", "Biology & Life Sciences", "Earth & Space", "Medicine & Health", "Psychology",
            "Economics", "Business", "Law & Government", "History", "Philosophy", "Social Sciences", "Language & Literature", "Foreign Languages", "Arts & Music",
            "Trades & Crafts", "Personal Skills"]
SKILLS = ["remember", "understand", "apply", "analyze", "evaluate", "create"]
LAYOUTS = ["title", "points", "steps", "definition", "code", "terminal", "equation", "table", "chart", "compare", "flow", "cycle", "tree", "timeline", "picture", "recap"]
PRACTICE_KINDS = ["choice", "short", "calculation", "code"]


def obj(req: list[str], **props: Any) -> dict:
    return {"type": "object", "required": req, "properties": props}


def arr(items: Any, lo: int = 0, hi: int = 0) -> dict:
    return {"type": "array", "items": items, **({"minItems": lo} if lo else {}), **({"maxItems": hi} if hi else {})}


def text(what: str = "", longest: int = 0) -> dict:
    """longest: letters after which a small model that has lost its way is stopped (a plan is short, a lecture is not limited)."""
    return {"type": "string", **({"description": what} if what else {}), **({"maxLength": longest} if longest else {})}


def one_of(xs: list[str]) -> dict:
    return {"type": "string", "enum": xs}


def outline(p: dict) -> dict:
    """The course as a whole. Module titles only: their lectures are planned one module at a time."""
    n = p["modules"]
    return obj(["title", "description", "subject", "outcomes", "prerequisites", "modules"], title=text("a course title of 2 to 8 words, without the words course or module"),
               description=text("3 to 5 sentences for the catalogue: what the student learns and what it is good for"), subject=one_of(SUBJECTS),
               outcomes=arr(obj(["text", "skill"], text=text("something the student can do and show at the end, starting with a verb"), skill=one_of(SKILLS)), 3, 8),
               prerequisites=arr(obj(["topic", "why", "check", "answer"], topic=text("what must be known before"), why=text("where this course uses it"),
                                     check=text("one question that shows whether a student knows it"), answer=text()), 0, 6),
               modules=arr(obj(["title", "goal"], title=text(), goal=text("one sentence: what the student can do after this module that they could not before")), n, n))


def module_plan(lectures: int) -> dict:
    return obj(["lectures"], lectures=arr(obj(["title", "objectives", "core_terms", "example"], title=text("the topic itself, 2 to 9 words", 110),
               objectives=arr(text("starts with a verb that can be checked: compute, explain, build, compare; never understand or learn about", 260), 2, 4),
               core_terms=arr(text("", 60), 2, 8), example=text("the concrete case this lecture works through, with real numbers, names or code", 700)), lectures, lectures))


def section_plan(n: int) -> dict:
    return obj(["sections"], sections=arr(obj(["heading", "teaches", "example"], heading=text("2 to 8 words", 90), teaches=text("the one idea of this section, as a full sentence that states it", 500),
                                              example=text("what is shown to make it concrete, in one or two sentences", 600)), n, n))


ON_SCREEN = obj(["layout", "heading"], layout=one_of(LAYOUTS), heading=text("at most 8 words"), points=arr(text("at most 9 words"), 0, 6),
                term=text(), meaning=text(), code=text("at most 14 lines that really run"), output=text(), equation=text("one line, plain text: v = d / t"),
                columns=arr(text(), 0, 5), rows=arr(arr(text(), 1, 5), 0, 7), values=arr(obj(["label", "value"], label=text(), value={"type": "number"}), 0, 8), unit=text(),
                nodes=arr(text("at most 4 words"), 0, 7), links=arr(text("at most 3 words"), 0, 6),
                left=obj(["title", "points"], title=text(), points=arr(text(), 1, 5)), right=obj(["title", "points"], title=text(), points=arr(text(), 1, 5)),
                picture=text("a real thing that can be photographed or painted, 2 to 6 words, for example: glacier valley in Norway"))
LAYOUT_NEEDS = {"points": ("points",), "steps": ("points",), "recap": ("points",), "definition": ("term", "meaning"), "code": ("code",), "terminal": ("code",),
                "equation": ("equation",), "table": ("columns", "rows"), "chart": ("values",), "compare": ("left", "right"), "flow": ("nodes",), "cycle": ("nodes",),
                "tree": ("nodes",), "timeline": ("rows",), "picture": ("picture",), "title": ()}
LAYOUT_GUIDE = """on_screen is the slide shown while the words are spoken. Choose the layout that shows THIS idea best, and fill the fields it needs:
- points {points}: 2-5 short phrases, in the order they are spoken    - steps {points}: a procedure in order
- definition {term, meaning}    - equation {equation, points: what each symbol means}
- code {code, output}: a short program that runs    - terminal {code: the commands, output}
- table {columns, rows}    - chart {values: label and number, unit}    - compare {left, right}: two things side by side
- flow {nodes, links}: a path from one to the next    - cycle {nodes}: a loop    - tree {nodes: the first is the parent of the others}
- timeline {rows: [when, what]}    - picture {picture, points}: only for a real, visible thing (an animal, a building, a machine), never for an idea
Never the same layout three times in a row. The slide shows what is being said at that moment, in the same words and numbers."""


def scenes(lo: int, hi: int) -> dict:
    return obj(["scenes"], scenes=arr(obj(["narration", "on_screen"], narration=text("the exact words the student hears"), on_screen=ON_SCREEN), lo, hi))


def question(kinds: list[str]) -> dict:
    return obj(["q", "type", "answer", "explain", "skill"], q=text("a complete question that can be answered from the lecture"), type=one_of(kinds),
               options=arr(text(), 0, 5), answer=text("for choice: the full text of the right option; else a model answer"), explain=text("why it is right, and why the likely mistake is wrong"),
               skill=one_of(SKILLS), lecture=text("the id of the lecture it is about"))


def practice(checks: int, problems: int) -> dict:
    return obj(["checks", "problems", "glossary"], checks=arr(question(["choice", "short"]), checks, checks),
               problems=arr(obj(["task", "hint", "solution", "minutes"], task=text("a complete problem with every number, text or file the student needs"), hint=text(),
                                solution=text("worked step by step"), minutes={"type": "integer"}), problems, problems),
               glossary=arr(obj(["term", "meaning"], term=text(), meaning=text("one plain sentence")), 1, 12))


def quiz(n: int) -> dict:
    return obj(["questions"], questions=arr(question(PRACTICE_KINDS), n, n))


# a field called "task" was filled with a title by small models ("Part 1: Device inventory"): what makes a task is asked for piece by piece
PART = obj(["title", "do", "with", "hand_in", "minutes"], title=text("2 to 6 words", 90), do=text("two to five full sentences to the student: what to do, step by step"),
           **{"with": text("the numbers, texts, files or names this part works with, written out here; for work with the student's own things, which ones and what to note about them")},
           hand_in=text("one sentence: what the result looks like when it is right"), minutes={"type": "integer"})
HOMEWORK = obj(["title", "task", "parts", "deliverables", "rubric"], title=text(), task=text("the situation and the goal, with everything the student needs to begin"),
               parts=arr(PART, 3, 8), deliverables=arr(text(), 1, 5),
               starter=text("starter code or data, if the subject needs it"), rubric=arr(obj(["criterion", "points"], criterion=text("what full marks look like"), points={"type": "integer"}), 3, 7))
PROJECT = obj(["title", "task", "milestones", "deliverables", "rubric"], title=text(), task=text("a real problem that needs several modules of the course, and why it matters"),
              milestones=arr(obj(["title", "do", "hand_in", "week"], title=text("2 to 6 words", 90), do=text("two to five full sentences: what the student makes in this stage and how"), hand_in=text("one sentence: how one sees that it works"), week={"type": "integer"}), 3, 6),
              deliverables=arr(text(), 1, 6), rubric=arr(obj(["criterion", "points"], criterion=text(), points={"type": "integer"}), 4, 8))
TERMS = obj(["terms"], terms=arr(obj(["term", "meaning", "origin", "example", "confused_with", "group"], term=text(), meaning=text("one or two plain sentences, without using the term itself"),
            origin=text("where the word comes from; empty when not known for certain"), example=text("a sentence as a professional would use it"),
            confused_with=text("a term people mix it up with, and the difference; empty if none"), group=text("the topic it belongs to, 1 to 3 words")), 1, 12))
PREREQS = obj(["prerequisites"], prerequisites=arr(obj(["topic", "why", "check", "answer", "needed"], topic=text(), why=text("which lecture uses it, and for what"),
              check=text("one question that shows whether a student knows it"), answer=text(), needed=one_of(["required", "helpful"])), 0, 8))
REVIEW = obj(["teaches", "problems"], teaches=arr(text(), 0, 8),
             problems=arr(obj(["what", "where", "kind"], what=text("what is wrong or missing, precisely"), where=text("the section heading"),
                              kind=one_of(["wrong", "missing objective", "unexplained term", "no example", "unclear", "off topic"])), 0, 6))
FORM_FILL = obj(["values"], values=arr(obj(["field", "value", "why"], field=text(), value=text(), why=text("one short sentence")), 1, 12))
