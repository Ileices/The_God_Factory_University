# The God Factory University

A university on your own computer. Say what you want to learn: it plans a course with you, writes it with an AI model of your choice, speaks and draws the lectures as videos, gives you exercises and exams, marks them, and keeps your record. With a local model everything runs without an account and without internet.

It is a personal tool for learning. Its credits and degrees are a record for yourself, not an accredited qualification.

## Start

**Windows:** double-click `DOUBLE_CLICK_SETUP_AND_START.bat`.
**macOS, Linux:** `./setup.sh`, then `./start.sh`.

The setup looks for a fitting Python among all that are installed (3.10 to 3.14, 64 bit; 3.11 is tried first), makes its own environment in `.venv`, and installs the packages there. Nothing else on the computer is changed. If no Python fits, Windows is offered an installation of one, and only does it after you say yes. ffmpeg comes with the packages.

The app then opens at `http://localhost:8501`. Three steps lead to the first lecture:

1. **AI model** (under Setup): pick the model that writes. [Ollama](https://ollama.com) with `gemma3:12b` is a good start for a graphics card with 12 GB. The page also finds models on other computers in your home network.
2. **Course Studio**: answer one question or fill in the whole form. You get a syllabus, change it and approve it.
3. **Lectures**: the first one is ready after a few minutes, while the rest is still being written.

By hand, the same thing is:

```bash
python scripts/python_env.py find      # which Python would be used, and why the others are not
python scripts/python_env.py setup
python scripts/python_env.py start
```

## What it does

- **Courses that teach.** No model can write a course in one answer. A course is written in many small steps: outline, then for each lecture its text, its video, its exercises, then homework, exams, a project and a textbook. Every step is checked, and written again if it is only a title or a sum is wrong.
- **Honest credits.** One credit is 45 hours of study, as at a real university. The hours are measured from what the course contains, never taken from what the model claims.
- **Courses that grow.** Expand a section, a lecture, a module or the whole course; have a part written again the way you ask; check and repair it; get a course on its terms, a course on what you should know before, a module as a course of its own, or the next level.
- **Videos.** Slides whose parts appear as they are spoken, with diagrams, tables, code, formulas and charts, captions in a band of their own, and a photograph where there is something to see. All processor cores and the graphics card's video encoder are used. A storyboard shows all slides in seconds, before a video is made.
- **Studying.** Practice with solutions, graded quizzes and exams, flashcards, a study plan, a Professor to ask, transcripts, degree programs, placement test and test practice.
- **An agent** that does longer tasks with the same tools.

How each page is used is in [USAGE_GUIDE.md](USAGE_GUIDE.md), and in the app under Help.

## With other programs

Everything a page can do with a course is one function in `core/course_desk.py`; see [docs/api_reference.md](docs/api_reference.md). AIOS IO Seed uses these functions to plan and write courses from a chat and to share the work among several computers.

Courses can also come from any chatbot: [schemas/SCHEMA_GUIDE.md](schemas/SCHEMA_GUIDE.md) is the text to give to it.

## Where things are

```text
app.py              the menu around the pages
pages/              one file per page; they only show things
academics/          how a course is planned, written, checked, measured and read (plain Python, no database)
core/               course desk, database, grades, help, settings, model setup
llm/                the models, the Professor, the agent and its tools
media/              voices, captions, slides, pictures, video
ui/                 look and parts shared by pages
schemas/            what a course file looks like
data/curriculum/    ready-made courses
scripts/            finding Python, checks
tests/
```

Your courses, grades and settings are in one database file (`data/university.db`), and syllabi and textbooks are files next to it. Set `GFU_HOME` to keep them somewhere else. API keys are stored in that database on your computer: do not share the file.

## Development

```bash
python -m pytest tests/ -q
python scripts/check_loc.py
```

The rules of the project are in [DEVELOPMENT.md](DEVELOPMENT.md).

## License

This project is provided as it is, for educational purposes.
