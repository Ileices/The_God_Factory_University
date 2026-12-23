"""What the University says about itself: the page Help, the help buttons, the Professor's answers and USAGE_GUIDE.md come from
this file. After a change: python -m core.help_registry"""
from __future__ import annotations

from core.db_grades import DEGREE_TRACKS

_DEGREES = "\n".join(
    f"- **{name}**: {d['min_credits']} credits, grade average {d['min_gpa']}, {d['min_courses']} courses, {d['min_passed_assignments']} passed pieces of work, {d['min_verified_assessments']} tests without help"
    + (", a final project" if d["requires_capstone"] else "") + (", research work" if d["requires_research"] else "") for name, d in DEGREE_TRACKS.items())

# page or subject -> [(anchor, title, text)]
TOPICS: dict[str, list[tuple[str, str, str]]] = {
    "Begin here": [
        ("first-launch", "The first steps", "1. **AI model** (under Setup): choose the model that writes and teaches. Ollama is free and runs on your own computer.\n"
         "2. **Course Studio**: say what you want to learn. You get a syllabus, change what you like and approve it. The course is then written; its first lecture is ready after a few minutes.\n"
         "3. **Lectures**: read, watch, practise, do the graded work.\n4. **Home** always shows what comes next.\n\nReady-made courses can be added under All courses."),
        ("my-university", "Home", "Home shows the lecture to go on with, courses that are being written, what has to be handed in, the flashcards that are due, a study plan for your week, and how far your degree is."),
    ],
    "Courses": [
        ("course-studio", "Course Studio", "Here courses are planned, written, checked and enlarged.\n\n"
         "**Plan.** Only the first question needs an answer. *Fill in the rest for me* recommends a value for everything you left empty and says why. *Plan it* makes a syllabus that waits for your approval. *Skip the plan* decides everything for you.\n\n"
         "**The syllabus** is kept as a file on your computer, sorted by subject, and can be opened, printed or asked for at any time.\n\n"
         "**Check** measures what the course really holds and lists faults: a goal that is never taught, a wrong calculation, an exercise without its numbers. *Repair* mends what can be mended.\n\n"
         "**Expand or change** adds sections to a lecture, lectures to a module or modules to the course, writes a part again the way you ask, or enlarges the whole course.\n\n"
         "**Companion courses**: what you should know before and a short course for what is missing; a course on the terms of the subject; a module as a deeper course of its own; the next level.\n\n"
         "The writing goes on when you close the page, and continues after a restart."),
        ("credits", "What a credit is", "One credit is 45 hours of study: 15 hours of class and 30 hours of your own work. The University measures the hours from what a course contains: the spoken words, the text to read, the exercises, the homework. "
         "What a course file claims about itself does not count. That is why a single lecture is never worth 3 credits, and why a course gets more credits when it is enlarged."),
        ("browsing-courses", "All courses", "Every course by subject, with its modules and lectures, and how courses belong together (terms, preparation, deeper courses, next level). Under *Import and manage* you add ready-made courses, import files, export or delete a course."),
        ("importing-courses", "Importing a course", "A course can come from a JSON file or from the answers of any chatbot. Paste them as they are; sentences around the JSON do no harm. *Look at it first* shows the course as a page to read.\n\n"
         "Under *Let another AI write a course* is a guide to give to a chatbot. It writes the course piece by piece, because no model can write a whole course in one answer: the outline, then for each lecture its text, its video and its exercises, then the graded work. Import each answer; the pieces find each other by their ids."),
    ],
    "Studying": [
        ("playing-lectures", "Lectures", "**Lecture**: the text, the video if there is one, and the terms. **Practice**: questions and problems with solutions, not graded. **Graded work**: quizzes, homework, exams. **Ask**: a question about this lecture, or have a section on it written into the lecture. "
         "**My notes**: they count as evidence of your study. **Video**: make or renew the video."),
        ("assignment-submission", "Graded work", "Choice questions are marked at once. Open answers, homework and projects are marked by the Professor against the criteria you see. 70% is a pass. If you did not pass you can try again; right answers are shown when you have passed. "
         "Work done with much AI help can ask for a short test without it."),
        ("professor-chat", "Ask the Professor", "A conversation about anything you study. Several conversations can be kept side by side. For a question about one lecture use the tab Ask on that lecture: there the Professor has read it."),
        ("create-quiz", "Quiz me", "A quiz about a lecture of yours or any topic, at the level you choose. It is for practice and is not graded."),
        ("research-rabbit-hole", "Explore a topic", "Where a topic comes from, what it is connected with, what nobody knows yet, and what you can try yourself. A course can be planned from it. A language model writes this: check names and dates before you rely on them."),
        ("grade-work", "Judge my work", "Marks everything you have handed in that still waits, or gives an opinion on any text or program you paste."),
        ("placement-testing", "Placement test", "Up to eight questions on any subject. After a right answer comes a harder one, after a wrong one an easier one. At the end you see where to begin, and can plan a course from there. The AI model writes the questions and has to solve each one again without the key; a question it then answers differently is thrown away."),
        ("test-prep", "Test practice", "Timed practice for GED, SAT, ACT and GRE. The questions are written by your AI model in the style of the test, and checked; they are not real test questions, and the result is no forecast of your score. It shows which skills need work, and a short course on the weakest one can be planned from it."),
    ],
    "Videos": [
        ("batch-render", "Videos", "Choose lectures, a module or a course and how: a **storyboard** (all slides on one picture, in a second or two), a **draft** (small, to check it) or the **final video**. The queue works in the background, uses all processor cores, and goes on when you leave the page. Slides that did not change are not drawn again."),
        ("reordering-scenes", "Scene editor", "Change what is said and what stands on the slide, move, add or remove scenes. Save, then make the video again."),
        ("video-settings", "How videos look", "Size, captions (in their own band under the slide, or only as a subtitle file), dissolves, background sound and pictures. Pictures are only used where the scene is about something that can be seen; a picture that does not show it is thrown away."),
        ("voice-settings", "The voice", "**Kokoro** runs on your computer, is free and works without internet; it is installed under All courses, Pictures and voices. Without it the voices of Microsoft Edge are used, which need internet. Preview plays exactly the voice your videos will have."),
        ("binaural-beats", "Binaural sound", "Two slightly different tones, one for each ear, very quiet under the voice. Some people like it for concentrating; studies do not agree that it helps. It needs headphones."),
    ],
    "Your record": [
        ("gpa-calculation", "Grades", "Each graded piece of work has a percentage: A from 93, A- from 90, B+ from 87, B from 83, B- from 80, C+ from 77, C from 73, C- from 70, D from 60. The grade average (GPA, 0 to 4) counts each piece with its weight. Without a graded piece there is no average."),
        ("degree-eligibility", "Degrees", "What each degree asks for:\n\n" + _DEGREES + "\n\nThis is a personal record of what you have learned. It is not an accredited degree."),
        ("transcript-download", "Transcript", "Your courses, credits and grades as a file to keep or print."),
        ("programs-overview", "Degree programs", "Programs you can enroll in, and how many of their credits you have."),
        ("qualifications-dashboard", "Qualifications", "How your courses compare with the topics and hours of well-known programs, and what is still missing."),
        ("statistics-dashboard", "Statistics", "Hours, finished lectures, grades and activity over time."),
        ("achievement-system", "Achievements", "Marks for things you have done, such as the first lecture or a perfect score. Each gives points (XP)."),
        ("level-system", "Points and levels", "Studying, handing in work and helping yourself with tests give points. They only show how active you were: grades and credits do not depend on them."),
        ("quest-system", "Weekly quests", "Small goals for the week, with points as the reward."),
        ("student-profile", "Profile", "Your name, and what every new course should take into account: your usual level, the hours you have in a week, how you learn best."),
        ("study-streak", "Study streak", "Days in a row on which you studied. Each day adds 5% to the points you get, up to 50%."),
    ],
    "Agent": [
        ("agent-dashboard", "Agent", "Describe a task, for example \"check my networks course, repair it and make the videos\". The agent does it step by step with the same tools as the pages, in the background. You can stop it after any step and continue later. With *Ask me before it changes something important* such steps wait for your yes."),
        ("agent-tools", "Its tools", "Planning, writing, checking, repairing and enlarging courses; scenes and videos; quizzes, flashcards and grading; searching your courses."),
        ("agent-job-history", "Earlier tasks", "What it did, step by step. A task that was stopped or interrupted can be opened and continued."),
    ],
    "Setup": [
        ("llm-setup-wizard", "AI model", "The model writes the courses, answers and grades. A larger model teaches better; a small one is faster. For courses use at least a model of about 8 billion parameters. The page looks for models on this computer and in your network."),
        ("llm-local-setup", "A model on your own computer", "**Ollama** (ollama.com) or **LM Studio** (lmstudio.ai): free and private. As a rule a model needs as many gigabytes of graphics memory as its file is large, plus one or two. If it does not fit, it runs on the processor and is many times slower."),
        ("llm-cloud-setup", "A model in the cloud", "You need an account and a key from the provider. The page has the address where you get it, and shows the models the service has right now. Your questions and course texts are sent to that provider."),
        ("diagnostics-page", "Diagnostics", "What is installed, what works and what does not: packages, database, voice, video, model."),
        ("compile-check", "Program check", "Reads every program file of the University and reports damaged ones."),
        ("llm-test", "Test the model", "Asks the model two short questions, shows an answer and measures how fast it writes. From this the time for a course is estimated. It also tells when a model does not fit on the graphics card."),
        ("seed", "With Seed", "The assistant Seed can use the whole University: it plans courses with you, writes and checks them, spreads the work and the videos over all your computers, and gives you a syllabus whenever you ask."),
    ],
}

HELP_ENTRIES: dict[str, dict] = {a: {"title": t, "anchor": a, "text": x, "group": g} for g, rows in TOPICS.items() for a, t, x in rows}


def get_help(anchor: str) -> dict | None:
    """Return a help entry by anchor key, or None if not found."""
    return HELP_ENTRIES.get(anchor)


def get_all_help() -> dict[str, dict]:
    """Return all help entries."""
    return HELP_ENTRIES


def as_guide() -> str:
    """USAGE_GUIDE.md."""
    out = ["# How to use The God Factory University", "", "This is the text of the page Help. It is made from `core/help_registry.py`: change it there, then run `python -m core.help_registry`.", ""]
    for group, rows in TOPICS.items():
        out += [f"## {group}", ""]
        for _, title, text in rows:
            out += [f"### {title}", "", text, ""]
    return "\n".join(out)


if __name__ == "__main__":
    from pathlib import Path
    (Path(__file__).resolve().parent.parent / "USAGE_GUIDE.md").write_text(as_guide(), encoding="utf-8", newline="\n")
