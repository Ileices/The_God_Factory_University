"""Does this course teach? Every check names the place, says what is wrong in plain words, and the step that repairs it.

These checks need no model, so they run on every piece the moment it is written (writing.py sends a piece back with the
complaints), on a whole course at any time, and on courses that came from elsewhere.
"""
from __future__ import annotations

import re
from typing import Any

from . import load, sums
from .schemas import LAYOUT_NEEDS

# what models write instead of teaching: instructions to a narrator, promises, and announcements
_DIRECTION = re.compile(r"^\s*(?:\[|\()?(?:begin|start|open|introduce|explain|describe|discuss|show|present|walk (?:the )?(?:students?|viewers?|through)|ask|highlight|cover|demonstrate|"
                        r"provide|summari[sz]e|recap|conclude|emphasi[sz]e|transition|narrator|voice ?over|scene|the (?:narrator|instructor|video|scene)|end with|close with)\b(?!\s+(?:with me|your|a new|the (?:file|terminal|editor|program|app)))", re.I)
_PLACEHOLDER = re.compile(r"\.\.\.\s*$|^\s*(?:\.\.\.|…|tbd|todo|n/?a|string|text|title)\s*$|\b(?:lorem ipsum|insert (?:here|your|example)|placeholder|REQUIRED_)|<[a-z _]+here>|\[(?:your|insert|topic)[^\]]*\]", re.I)
_ANNOUNCE = re.compile(r"\b(?:in this (?:lecture|section|module|video|lesson)|we (?:will|are going to|shall)|you will learn|let'?s (?:dive|explore|take a look)|as (?:an ai|we (?:will|shall) see))\b", re.I)
_VAGUE_GOAL = re.compile(r"^\s*(?:students? (?:will|can|should)(?: be able to)?\s+)?(?:understand|learn|know|be familiar|appreciate|become|gain|grasp|explore)\b", re.I)
_EXAMPLE = re.compile(r"\bfor (?:example|instance)\b|\bexample\b|\bsuppose\b|\bimagine\b|\bconsider\b|\bsay (?:you|we|a)\b|```|\be\.g\.|\bcase\b|=\s*-?\d|\d+\s*[+\-*/×÷]\s*\d", re.I)
# asked for as a photo, these come back as nonsense: they have to be drawn with one of the other layouts
_NOT_A_PHOTO = re.compile(r"[\[\]{}<>]|\b(?:diagrams?|charts?|graphs?|schematics?|illustrations?|infographics?|icons?|symbols?|screenshots?|labell?ed|labels?|concepts?|abstract|equations?|formulas?|flow|"
                          r"visuali[sz]ation|animation|representation|metaphor|cross[- ]section|structure of|comparison)\b", re.I)
SEVERITY = {"stop": 3, "bad": 2, "weak": 1}


def _sentences(t: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", t.strip()) if s]


def _content(t: str) -> set[str]:
    stop = {"about", "their", "there", "which", "these", "those", "using", "between", "different", "explain", "describe", "compute", "calculate", "build", "write", "identify",
            "compare", "apply", "create", "analyze", "evaluate", "given", "simple", "basic", "students", "student", "able", "will", "with", "from", "that", "this", "into", "each", "when",
            "what", "your", "they", "have", "more", "than", "such", "how", "why", "and", "the", "for", "are", "can"}
    return {w[:6] for w in re.findall(r"[a-z][a-z\-]{2,}", t.lower())} - {s[:6] for s in stop}


def coverage(goal: str, body: str) -> float:
    """How much of an objective's own words the text uses (0 to 1); by word stems."""
    want = _content(goal)
    return len(want & _content(body)) / len(want) if want else 1.0


# ─── Pieces, as they are written ──────────────────────────────────────────────

def narration(text: str, lo: int = 40, hi: int = 190) -> list[str]:
    n, out = load.words(text), []
    if _PLACEHOLDER.search(text) or not text.strip():
        return ["the narration is empty or a placeholder"]
    if _DIRECTION.match(text) and not re.match(r"\s*(?:start|open|begin|ask|show)\b.{0,80}\byou(?:r|'ll)?\b", text, re.I):
        out.append(f"\"{text.strip()[:60]}\" tells a narrator what to talk about; write the sentences the student hears")
    if n < lo:
        out.append(f"only {n} words: {lo} to {hi} are needed to explain one idea")
    if n > hi * 1.35:
        out.append(f"{n} words are too many for one slide: at most {hi}")
    s = _sentences(text)
    if s and sum(bool(_ANNOUNCE.search(x)) for x in s) > max(1, len(s) * 0.4):
        out.append("most of it announces what will be taught; teach it instead")
    if re.search(r"```|^\s*[-*#]\s", text, re.M):
        out.append("it contains Markdown or code, which a voice cannot say")
    return out


def screen(o: Any) -> list[str]:
    if not isinstance(o, dict) or o.get("layout") not in LAYOUT_NEEDS:
        return ["no slide layout"]
    miss = [f for f in LAYOUT_NEEDS[o["layout"]] if not o.get(f)]
    if o["layout"] in ("flow", "cycle", "tree") and len(o.get("nodes") or []) < 2:
        miss.append("at least two nodes")
    if o["layout"] == "timeline" and any(not isinstance(r, list) or len(r) < 2 for r in o.get("rows") or [[]]):
        miss.append("rows of [when, what]")
    if o["layout"] == "picture" and o.get("picture") and (_NOT_A_PHOTO.search(str(o["picture"])) or len(str(o["picture"]).split()) > 9):
        miss.append("the name of a real thing a camera can see (a diagram is drawn with flow, tree, table or compare)")
    return [f"layout {o['layout']} needs {', '.join(miss)}"] if miss else []


def section(text: str, target: int) -> list[str]:
    n, out = load.words(text), []
    if n < target * 0.6:
        out.append(f"only {n} words where about {target} are needed: explain more, with the reasoning and an example worked to the end")
    if not _EXAMPLE.search(text):
        out.append("there is no worked example")
    lines = [ln for ln in re.sub(r"```.*?```", "", text, flags=re.S).splitlines() if ln.strip()]
    if len(lines) > 5 and sum(bool(re.match(r"\s*(?:[-*•]|\d+[.)])\s", ln)) for ln in lines) > len(lines) * 0.6:
        out.append("it is mostly a list; write explanations in sentences")
    if _PLACEHOLDER.search(text.strip()[-40:]):
        out.append("it ends in the middle or with a placeholder")
    out += [f"the calculation {w}" for w in sums.wrong(text)[:4]]
    return out


def _value(x: str) -> float | None:
    """The number an option stands for ("x = 7/3", "50%", "$1,200"), or None when it is not just a number."""
    m = re.fullmatch(r"(?:[a-z]\s*=\s*)?[$€£]?\s*(-?\d[\d,]*(?:\.\d+)?|-?\.\d+)\s*(?:/\s*(\d+(?:\.\d+)?))?\s*(%?)", x.strip().lower().replace("−", "-"))
    if not m or (m.group(2) and float(m.group(2)) == 0):
        return None
    return float(m.group(1).replace(",", "")) / float(m.group(2) or 1) / (100 if m.group(3) else 1)


def _same_value(opts: list[str]) -> bool:
    """Two different spellings of one number, exact or rounded: 7/3 and 2.33, 0.5 and 1/2."""
    v = [(o, _value(o)) for o in opts]
    def places(o: str) -> int:
        return len(m.group(1)) if (m := re.search(r"\.(\d+)", o)) else 0
    for i, (a, x) in enumerate(v):
        for b, y in v[i + 1:]:
            if x is None or y is None:
                continue
            if x == y or ("/" in a) != ("/" in b) and "%" not in a + b and (n := places(a) or places(b)) and round(x, n) == round(y, n):
                return True
    return False


def question(q: dict) -> list[str]:
    out, t = [], str(q.get("type") or "")
    ask, ans = str(q.get("q") or q.get("prompt") or "").strip(), str(q.get("answer") or q.get("correct_answer") or "").strip()
    if len(ask) < 12 or _PLACEHOLDER.search(ask):
        out.append("the question is empty or a placeholder")
    if not ans:
        out.append("it has no answer key")
    opts = [str(x).strip() for x in q.get("options") or q.get("choices") or []]
    if t == "choice" or opts:
        plain = lambda x: re.sub(r"^[A-Ja-j][).:]\s*", "", x).strip().lower()  # noqa: E731
        if len(opts) < 3:
            out.append("a choice question needs at least 3 options")
        elif len({plain(x) for x in opts}) < len(opts) or _same_value([plain(x) for x in opts]):
            out.append("two options are the same")
        elif not (plain(ans) in {plain(x) for x in opts} or re.fullmatch(r"[A-Ja-j]", ans) and ord(ans.upper()) - 65 < len(opts)):
            out.append("the answer is not one of the options")
    out += [f"the calculation {w}" for w in sums.wrong(f"{q.get('explain') or q.get('explanation') or ''}\n{ans}")[:1]]
    return out


def graded(t: Any, what: str) -> list[str]:
    if not isinstance(t, dict) or load.words(t.get("task")) < 25:
        return [f"the {what} does not say enough to begin: give the situation, the data and the goal"]
    parts = [str(p.get("task") or "") for p in t.get("parts") or t.get("milestones") or [] if isinstance(p, dict)]
    empty = [p for p in parts if load.words(p) < 12]
    if len(empty) > len(parts) / 3:
        return [f"\"{empty[0][:60]}\" is only a title: every part says what the student does, with which data, and what the result looks like"]
    pts = sum(float(r.get("points") or 0) for r in t.get("rubric") or [] if isinstance(r, dict))
    return [] if 95 <= pts <= 105 else [f"the rubric adds up to {pts:g} points, not 100"]


# ─── A whole course ───────────────────────────────────────────────────────────

def course(c: dict) -> dict[str, Any]:
    """Every problem of a course, the worst first: {where, what, severity, fix}. fix is a step writing.py can do."""
    out: list[dict[str, Any]] = []
    if c.get("status") == "planning":  # nothing is missing: it has not been asked for yet
        m = load.measure(c)
        return {"score": None, "measured": {k: v for k, v in m.items() if k != "lectures"}, "in_words": "a syllabus; nothing is written yet", "problems": [], "steps": []}

    def add(where: str, what: str, severity: str, fix: str = "") -> None:
        out.append({"where": where, "what": what, "severity": severity, "fix": fix})
    m = load.measure(c)
    lk = load.level_key(c.get("level") or c.get("difficulty_level") or (c.get("load") or {}).get("level"))
    want = (c.get("load") or {}).get("lecture") or load.plan("1", lk)["lecture"]
    by_id = {x["id"]: x for x in m["lectures"]}
    says = float(c.get("claimed_credits") or c.get("credits") or 0)
    if says > m["credits"] + 0.05:
        add("course", f"it says {says:g} credits, but its content is {load.in_words(m)}", "stop" if m["credits"] < says * 0.5 else "bad", "expand:course")
    if m["claimed_min"] > 2 * max(m["class_hours"] * load.CLASS_HOUR_MIN, 1):
        add("course", f"the lectures say {m['claimed_min']} minutes; there are {m['video_min']:g} minutes of speech", "bad", "expand:course")
    seen: dict[str, str] = {}
    ids = {str(l.get("lecture_id") or l.get("id")) for x in c.get("modules") or [] for l in x.get("lectures") or []}
    for mi, mod in enumerate(c.get("modules") or [], 1):
        mid = str(mod.get("module_id") or mod.get("id") or f"M{mi}")
        lecs = mod.get("lectures") or []
        if not lecs:
            add(mid, f"module \"{mod.get('title')}\" has no lectures", "stop", f"plan:{mid}")
        for li, lec in enumerate(lecs, 1):
            lid = str(lec.get("lecture_id") or lec.get("id") or f"{mid}-L{li}")
            x, sc, body, said = by_id.get(lec.get("lecture_id") or lec.get("id")) or load.measure_lecture(lec), load.scenes_of(lec), load.reading(lec), load.spoken(lec)
            name = f"{lid} {lec.get('title', '')}".strip()
            if x["reading_words"] < want["reading_words"] * 0.5:
                add(name, "there is no text to read" if not x["reading_words"] else f"the text has {x['reading_words']} words of about {want['reading_words']}",
                    "stop" if not x["reading_words"] and not said else "bad", f"text:{lid}")
            if x["narration_words"] < want["narration_words"] * 0.5:
                add(name, f"the video would last {x['video_min']:g} minutes of about {want['video_min']}", "bad", f"video:{lid}")
            bad = [p for s in sc for p in narration(str(s.get("narration_prompt") or ""), 25)]
            if bad:
                add(name, f"{len(bad)} narration problem{'s' if len(bad) > 1 else ''}, for example: {bad[0]}", "bad" if len(bad) > len(sc) / 3 else "weak", f"video:{lid}")
            if sc and sum(not screen(s.get("on_screen")) for s in sc) < len(sc) / 2:
                add(name, "most scenes do not say what the slide shows, so the picture cannot follow the words", "weak", f"video:{lid}")
            qs = load.questions_of(lec.get("checks")) + load.questions_of(lec.get("assessment"))
            if not qs:
                n = (lec.get("assessment") or {}).get("quiz_questions") if isinstance(lec.get("assessment"), dict) else None
                add(name, f"it says {n} quiz questions but none is written" if isinstance(n, int) else "nothing for the student to practise or check", "bad", f"practice:{lid}")
            sums_off = sums.wrong(body)
            if sums_off:
                add(name, f"a calculation is wrong: {sums_off[0]}" + (f" and {len(sums_off) - 1} more" if len(sums_off) > 1 else ""), "bad", f"text:{lid}")
            broken = [p for q in qs for p in question(q)] + [f"the calculation {w}" for q in lec.get("problems") or [] if isinstance(q, dict) for w in sums.wrong(q.get("solution"))]
            if broken:
                add(name, f"{len(broken)} question problem{'s' if len(broken) > 1 else ''}, for example: {broken[0]}", "bad", f"practice:{lid}")
            goals = [str(o) for o in lec.get("learning_objectives") or lec.get("objectives") or []]
            if not goals:
                add(name, "no objectives", "weak", f"plan:{mid}")
            vague = [g for g in goals if _VAGUE_GOAL.match(g)]
            if vague:
                add(name, f"an objective nobody can check: \"{vague[0][:70]}\"", "weak", f"goals:{lid}")
            if body or said:
                thin = [g for g in goals if coverage(g, body + " " + said) < 0.5]
                if thin:
                    add(name, f"not taught: \"{thin[0][:90]}\"" + (f" and {len(thin) - 1} more" if len(thin) > 1 else ""), "bad", f"text:{lid}")
                if not _EXAMPLE.search(body + " " + said):
                    add(name, "no worked example", "bad", f"text:{lid}")
                known = {str(g.get("term", "")).lower() for g in lec.get("glossary") or [] if isinstance(g, dict)}
                lost = [t for t in map(str, lec.get("core_terms") or []) if t.lower() not in known and coverage(t, body + " " + said) < 0.5]
                if lost:
                    add(name, f"a key term is never explained: {', '.join(lost[:4])}", "weak", f"text:{lid}")
            key = re.sub(r"\W+", " ", str(lec.get("title", "")).lower()).strip()
            if key and key in seen:
                add(name, f"the same title as {seen[key]}", "weak", f"plan:{mid}")
            seen.setdefault(key, lid)
            for pre in lec.get("prerequisites") or []:
                if isinstance(pre, str) and re.fullmatch(r"[\w\-]*[ML]\d+[\w\-]*", pre) and not any(i == pre or i.endswith("-" + pre) for i in ids):
                    add(name, f"it builds on {pre}, which is not in this course", "weak", "prerequisites:course")
        if len(ids) > 1:
            if not load.questions_of(mod.get("quiz")) and not any(isinstance(a, dict) and a.get("type") in ("quiz", "exam") for a in c.get("assignments") or []):
                add(f"{mid} {mod.get('title', '')}", "no module quiz", "bad", f"quiz:{mid}")
            off = [p for q in load.questions_of(mod.get("quiz")) for p in question(q)]
            if off:
                add(f"{mid} {mod.get('title', '')}", f"{len(off)} problem{'s' if len(off) > 1 else ''} in the module quiz, for example: {off[0]}", "bad", f"quiz:{mid}")
            if isinstance(mod.get("homework"), dict) and not mod["homework"].get("kept") and graded(mod["homework"], "homework"):
                add(f"{mid} {mod.get('title', '')}", graded(mod["homework"], "homework")[0], "bad", f"homework:{mid}")
            if not mod.get("homework") and not any(isinstance(a, dict) and a.get("type") in ("homework", "assignment", "project", "essay", "lab") for a in c.get("assignments") or []):
                add(f"{mid} {mod.get('title', '')}", "no homework", "bad", f"homework:{mid}")
    plan = c.get("load") or load.plan(load.size_key(says) if says else "short", lk)
    have = {str(e.get("kind")) for e in c.get("exams") or [] if load.questions_of(e)} | {a.get("type") for a in c.get("assignments") or [] if isinstance(a, dict)}
    for kind in ("midterm", "final"):
        if plan.get(f"{kind}_min") and kind not in have:
            add("course", f"no {kind} exam", "bad", f"{kind}:course")
    for e in c.get("exams") or []:
        off = [p for q in load.questions_of(e) for p in question(q)] if isinstance(e, dict) else []
        if off:
            add("course", f"{len(off)} problem{'s' if len(off) > 1 else ''} in the {e.get('kind')} exam, for example: {off[0]}", "bad", f"{e.get('kind')}:course")
    if plan.get("project_hours") and not c.get("project") and "project" not in have:
        add("course", "no project", "bad", "project:course")
    elif isinstance(c.get("project"), dict) and not c["project"].get("kept") and graded(c["project"], "project"):
        add("course", graded(c["project"], "project")[0], "bad", "project:course")
    out.sort(key=lambda p: -SEVERITY[p["severity"]])
    score = max(0, 100 - sum({"stop": 12, "bad": 5, "weak": 1.5}[p["severity"]] for p in out) * 6 / max(len(ids), 6))
    if any(p["severity"] == "stop" for p in out):
        score = min(score, 40)
    return {"score": round(score), "measured": {k: v for k, v in m.items() if k != "lectures"}, "in_words": load.in_words(m), "problems": out,
            "steps": list(dict.fromkeys(p["fix"] for p in out if p["fix"]))}
