"""How THE GOD FACTORY UNIVERSITY designs, writes, measures and checks a course.

    load.py      how much work a course is: what 1 credit needs, what a real course contains, what it earns
    schemas.py   what the model fills in, one small piece at a time (never a whole course in one answer)
    audit.py     does it really teach: every problem found, where it is, and which step repairs it
    writing.py   the steps: plan form -> syllabus -> lectures -> practice -> exams -> project -> textbook -> checks,
                 and changes to a finished course: expand, terminology course, prerequisites, a module as its own course
    marking.py   how handed-in work is marked: exactly where that is possible, by a model where it has to be read
    bank.py      choice questions outside a course (placement, practice), solved a second time before they are used
    reader.py    a course, a syllabus or any JSON as a page people can read

It uses only Python's own library and knows nothing of the database, the pages or the model behind it, so the app and
AIOS IO Seed's Professor both use this same code: a course is the same course wherever it is written.
"""
from . import audit, bank, load, marking, reader, schemas, writing  # noqa: F401

VERSION = 1
