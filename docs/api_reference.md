# Using the University from other programs

Everything that can be done with a course is a function of `core/course_desk.py`. The pages, the Professor, the agent and AIOS IO Seed use these same functions, so a course behaves the same wherever it was asked for. Run your program from the University's folder with its own Python (`.venv`), and set `GFU_HOME` if your data is somewhere else.

```python
from core import course_desk as desk

desk.form()                                  # the questions of a plan, recommended values, what each size means
c = desk.plan_course({"topic": "Computer networks for home users", "size": "short"})
# written in the background; then it waits:
desk.state(c["course_id"])["needs_approval"] # True as soon as the syllabus is ready
desk.syllabus(c["course_id"])                # as data, as text, and where its files are
desk.approve(c["course_id"], {"rename": {}, "drop": [], "add": "more about wireless networks"})
desk.state(c["course_id"])                   # where it stands, in numbers and in one sentence
```

`plan_course(..., auto=True)` does not wait for an approval. Only `topic` is needed; what is left empty is recommended by the model, or takes the usual values with `fill=False`.

## Asking for changes

`desk.ask(course_id, do, target="", request="", amount=0, size="")` puts something in the queue of a course. `target` is the id of a module, a lecture or a section of one; empty is the whole course. `request` is what the student said, in their words.

| do | what happens |
|---|---|
| `expand` | more sections in a lecture, more lectures in a module, more modules in the course |
| `rewrite` | a part is written again the way it was asked for |
| `grow` | the whole course becomes one size larger |
| `repair` | the faults the check has found are mended |
| `replan` | a new syllabus, before the course is written |
| `prerequisites` | what a student should know before |
| `bridge` | a short course on what is missing of it |
| `jargon` | a course on the terms of the subject |
| `decompose` | a module as a course of its own |
| `next` | the next level |
| `render` | the videos |

## Looking

| function | what it gives |
|---|---|
| `courses(subject)` | every course, by subject |
| `syllabi(subject)`, `syllabus(course_id)` | every syllabus on this computer, or one |
| `audit(course_id)` | measured hours and credits, every fault, where it is and which step repairs it |
| `readiness(course_id)` | what the course needs before it, and which of that is covered by finished courses |
| `page(course_id)` | the course as Markdown to read |
| `textbook(course_id)` | the course as one HTML book |
| `renders()` | the video queue |

## Writing on several computers

`get(course_id)` gives the course document; what is missing in it is the work that is left. `academics/writing.py` says which steps can be done now and how. A computer that has done one sends it with `put_step(course_id, step, part)`: each change is made on the newest document, so several can send at the same time.

## Reading any course file

`academics/reader.py` turns a course, a syllabus or any other JSON into a page for people. `academics/` needs nothing but Python itself and can be copied into another program.
