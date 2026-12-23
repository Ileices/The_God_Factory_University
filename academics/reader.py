"""Course data as a page people read, instead of JSON.

page(data) looks at what a JSON document is (course, lecture, syllabus, assignments, or anything else) and returns
{"kind", "title", "html"}: the html is a complete, self-contained document without scripts, so Seed's preview, the
University app and a browser can all show it. markdown(syllabus) writes the syllabus file kept on the student's computer.
"""
from __future__ import annotations

import html
import json
import re
from typing import Any

from . import load, writing

CSS = """:root{--bg:#fff;--ink:#1c2330;--soft:#5a6475;--line:#dfe3ea;--card:#f6f7fa;--accent:#24599e;--good:#1d6b45;--mark:#fff6da}
@media (prefers-color-scheme:dark){:root{--bg:#14181f;--ink:#e8ebf0;--soft:#a3adbd;--line:#2d3542;--card:#1c222c;--accent:#8ab8f5;--good:#7fd1a5;--mark:#3a3318}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.65 Georgia,'Times New Roman',serif;overflow-wrap:break-word}
main{max-width:46rem;margin:0 auto;padding:2rem 1.25rem 5rem}h1,h2,h3,h4,.meta,table,summary,.tag,nav{font-family:'Segoe UI',system-ui,sans-serif}
h1{font-size:1.9rem;line-height:1.2;margin:0 0 .4rem;text-wrap:balance}h2{font-size:1.35rem;margin:2.4rem 0 .5rem;padding-top:1rem;border-top:1px solid var(--line)}h3{font-size:1.12rem;margin:1.6rem 0 .3rem}h4{font-size:1rem;margin:1.1rem 0 .2rem}
p{margin:.55rem 0}ul,ol{padding-left:1.4rem;margin:.4rem 0}li{margin:.2rem 0}.meta{color:var(--soft);font-size:.92rem}a{color:var(--accent)}
pre{background:var(--card);border:1px solid var(--line);border-radius:6px;padding:.8rem;overflow-x:auto;font:.86rem/1.5 Consolas,monospace}code{font-family:Consolas,monospace;font-size:.9em}
table{border-collapse:collapse;width:100%;font-size:.92rem;margin:.6rem 0}th,td{border-bottom:1px solid var(--line);padding:.4rem .6rem .4rem 0;text-align:left;vertical-align:top}th{color:var(--soft);font-weight:600}
details{border:1px solid var(--line);border-radius:6px;margin:.5rem 0;padding:.45rem .8rem;background:var(--card)}summary{cursor:pointer;font-weight:600}details details{background:var(--bg)}
.note{background:var(--mark);border-radius:6px;padding:.6rem .8rem}.right{color:var(--good);font-weight:600}nav{font-size:.92rem;columns:2;margin:1rem 0}nav a{display:block;margin:.15rem 0}
@media(max-width:560px){nav{columns:1}main{padding:1.2rem 1rem 4rem}}"""


def e(x: Any) -> str:
    return html.escape(str(x if x is not None else ""), quote=True)


def md(text: Any) -> str:
    """Markdown as models write it, as safe HTML: everything is escaped first."""
    out: list[str] = []
    for i, block in enumerate(re.split(r"```[^\n]*\n(.*?)(?:```|\Z)", str(text or ""), flags=re.S)):
        if i % 2:
            out.append(f"<pre>{e(block.rstrip())}</pre>")
            continue
        for para in re.split(r"\n\s*\n", block):
            lines = [ln for ln in para.strip().splitlines() if ln.strip()]
            while lines:
                h = re.match(r"(#{1,6})\s+(.*)", lines[0])
                if h:
                    out.append(f"<h{min(6, len(h.group(1)) + 1)}>{_inline(h.group(2))}</h{min(6, len(h.group(1)) + 1)}>")
                    lines = lines[1:]
                    continue
                if len(lines) > 1 and "|" in lines[0] and re.fullmatch(r"[\s|:\-]+", lines[1]):
                    n = next((k for k, ln in enumerate(lines) if "|" not in ln), len(lines))
                    cells = [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in [lines[0], *lines[2:n]]]
                    out.append(table(cells[0], cells[1:], True))
                    lines = lines[n:]
                    continue
                item = re.compile(r"\s*(?:([-*•])|(\d+)[.)])\s+(.*)")
                first = item.match(lines[0])
                if first:
                    tag, items, k = ("ul" if first.group(1) else "ol"), [], 0
                    while k < len(lines):
                        m = item.match(lines[k])
                        if m:
                            items.append(m.group(3))
                        else:
                            items[-1] += " " + lines[k].strip()
                        k += 1
                    start = f" start=\"{first.group(2)}\"" if first.group(2) and first.group(2) != "1" else ""
                    out.append(f"<{tag}{start}>" + "".join(f"<li>{_inline(x)}</li>" for x in items) + f"</{tag}>")
                    lines = []
                    continue
                n = next((k for k, ln in enumerate(lines) if k and (item.match(ln) or re.match(r"#{1,6}\s", ln))), len(lines))
                out.append(f"<p>{_inline(' '.join(ln.strip() for ln in lines[:n]))}</p>")
                lines = lines[n:]
    return "\n".join(out)


def _inline(t: str) -> str:
    parts = re.split(r"(`[^`]+`)", t)
    out = []
    for p in parts:
        if p.startswith("`") and p.endswith("`") and len(p) > 2:
            out.append(f"<code>{e(p[1:-1])}</code>")
            continue
        x = e(p)
        x = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", x)
        x = re.sub(r"(?<![\w*])\*([^*\s][^*]*?)\*(?![\w*])", r"<em>\1</em>", x)
        x = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2" rel="noopener noreferrer" target="_blank">\1</a>', x)
        out.append(x)
    return "".join(out)


def table(head: list, rows: list[list], inline: bool = False) -> str:
    f = _inline if inline else e
    return "<table>" + (("<tr>" + "".join(f"<th>{f(str(c))}</th>" for c in head) + "</tr>") if head else "") + "".join("<tr>" + "".join(f"<td>{f(str(c))}</td>" for c in r) + "</tr>" for r in rows) + "</table>"


def bullets(xs: Any, tag: str = "ul") -> str:
    xs = [x for x in xs or [] if str(x).strip()]
    return f"<{tag}>" + "".join(f"<li>{_inline(str(x))}</li>" for x in xs) + f"</{tag}>" if xs else ""


def shell(title: str, body: str) -> str:
    return f"<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>{e(title)}</title><style>{CSS}</style></head><body><main>{body}</main></body></html>"


def minutes(m: float) -> str:
    return f"{m:.0f} min" if m < 90 else f"{m / 60:.1f} h"


# ─── Pieces ───────────────────────────────────────────────────────────────────

def screen_html(o: Any) -> str:
    """What a scene's slide shows, in words."""
    if not isinstance(o, dict):
        return e(o)
    out = f"<strong>{e(o.get('heading') or o.get('term') or '')}</strong>"
    if o.get("term"):
        out += f"<p>{e(o['term'])}: {e(o.get('meaning'))}</p>"
    out += bullets(o.get("points"))
    for k in ("code", "output"):
        if o.get(k):
            out += f"<pre>{e(o[k])}</pre>"
    if o.get("equation"):
        out += f"<p><code>{e(o['equation'])}</code></p>"
    if o.get("rows"):
        out += table(o.get("columns") or [], [r if isinstance(r, list) else [r] for r in o["rows"]])
    if o.get("values"):
        out += table(["", o.get("unit") or ""], [[v.get("label"), v.get("value")] for v in o["values"] if isinstance(v, dict)])
    if o.get("nodes"):
        out += "<p>" + " → ".join(e(n) for n in o["nodes"]) + "</p>"
    for k in ("left", "right"):
        if isinstance(o.get(k), dict):
            out += f"<p>{e(o[k].get('title'))}</p>" + bullets(o[k].get("points"))
    if o.get("picture"):
        out += f"<p class=\"meta\">Picture: {e(o['picture'])}</p>"
    return out


def questions_html(qs: list[dict], answers: bool = True) -> str:
    out = []
    for q in qs:
        opts = q.get("options") or q.get("choices") or []
        a = str(q.get("answer") or q.get("correct_answer") or "")
        out.append("<li>" + _inline(str(q.get("q") or q.get("prompt") or q.get("question") or "")) + ("<ol type=\"A\">" + "".join(f"<li>{_inline(str(o))}</li>" for o in opts) + "</ol>" if opts else "")
                   + (f"<details><summary>Answer</summary><p class=\"right\">{_inline(a)}</p>{md(q.get('explain') or q.get('explanation') or '')}</details>" if answers and a else "") + "</li>")
    return "<ol>" + "".join(out) + "</ol>" if out else ""


def work_html(t: dict, answers: bool = True) -> str:
    out = md(writing.work_text(t) if t.get("task") else t.get("description") or "")
    if t.get("rubric"):
        rows = [[r.get("criterion", ""), r.get("points", "")] if isinstance(r, dict) else [r, ""] for r in (t["rubric"] if isinstance(t["rubric"], list) else [t["rubric"]])]
        out += table(["How it is graded", "Points"], rows)
    return out + (questions_html(load.questions_of(t), answers) if load.questions_of(t) else "")


def lecture_html(lec: dict, heading: str = "h2", answers: bool = True, teacher: bool = True) -> str:
    x = load.measure_lecture(lec)
    lid = str(lec.get("lecture_id") or lec.get("id") or "")
    out = [f"<{heading} id=\"{e(lid)}\">{e(lec.get('title') or lid)}</{heading}>",
           f"<p class=\"meta\">{minutes(x['video_min'])} of video, {minutes(x['practice_min'])} of practice, {minutes(x['reading_min'])} of reading</p>"]
    goals = lec.get("learning_objectives") or lec.get("objectives")
    if goals:
        out.append("<h4>You will be able to</h4>" + bullets(goals))
    body = load.reading(lec)
    if body:
        out.append(md(re.sub(r"^## ", "### ", body, flags=re.M)))
    if lec.get("glossary"):
        out.append("<h4>Terms</h4>" + table([], [[g.get("term", ""), g.get("meaning") or g.get("definition") or ""] for g in lec["glossary"] if isinstance(g, dict)]))
    elif lec.get("core_terms"):
        out.append(f"<p class=\"meta\">Terms: {e(', '.join(map(str, lec['core_terms'])))}</p>")
    probs = [p for p in lec.get("problems") or [] if isinstance(p, dict)]
    lab = lec.get("coding_lab")
    if isinstance(lab, dict) and lab.get("task"):
        probs.append({"task": lab["task"], "hint": lab.get("hint", ""), "solution": lab.get("solution", "")})
    if probs:
        out.append("<h4>Problems</h4>" + "".join(f"<div>{md(p.get('task'))}" + (f"<details><summary>Hint</summary>{md(p['hint'])}</details>" if p.get("hint") else "")
                   + (f"<details><summary>Solution</summary>{md(p['solution'])}</details>" if answers and p.get("solution") else "") + "</div>" for p in probs))
    qs = load.questions_of(lec.get("checks")) + load.questions_of(lec.get("assessment"))
    if qs:
        out.append("<h4>Check yourself</h4>" + questions_html(qs, answers))
    sc = load.scenes_of(lec)
    if sc and (teacher or not body):
        rows = "".join(f"<details><summary>{i}. {e((s.get('on_screen') or {}).get('heading') if isinstance(s.get('on_screen'), dict) else str(s.get('visual_prompt') or 'Scene')[:70])}</summary>"
                       f"<p>{e(s.get('narration_prompt') or s.get('narration'))}</p><div class=\"meta\">On the slide: {screen_html(s.get('on_screen') or s.get('visual_prompt'))}</div></details>" for i, s in enumerate(sc, 1))
        out.append(f"<details{'' if body else ' open'}><summary>What the video says and shows ({len(sc)} scenes)</summary>{rows}</details>")
    return "\n".join(out)


def course_html(c: dict, answers: bool = True, teacher: bool = True) -> str:
    m = load.measure(c)
    mods = [x for x in c.get("modules") or [] if isinstance(x, dict)]
    out = [f"<h1>{e(c.get('title') or 'Course')}</h1>", f"<p class=\"meta\">{e(c.get('subject') or '')}{' · ' if c.get('subject') else ''}{e((c.get('load') or {}).get('level_label') or c.get('level') or c.get('difficulty_level') or '')}</p>",
           md(c.get("description")), f"<p class=\"note\">What is really in it: {e(load.in_words(m))}.</p>"]
    if c.get("learning_outcomes"):
        out.append("<h3>After this course you can</h3>" + bullets(c["learning_outcomes"]))
    pre = [p for p in c.get("prerequisites") or [] if isinstance(p, dict)]
    if pre:
        out.append("<h3>What you need before</h3>" + bullets([f"**{p.get('topic')}**: {p.get('why', '')}" for p in pre]))
    out.append("<nav>" + "".join(f"<a href=\"#{e(x.get('module_id') or i)}\">{i}. {e(x.get('title'))}</a>" for i, x in enumerate(mods, 1)) + "</nav>")
    for i, x in enumerate(mods, 1):
        out.append(f"<h2 id=\"{e(x.get('module_id') or i)}\">Module {i}: {e(x.get('title'))}</h2>" + (f"<p>{e(x['goal'])}</p>" if x.get("goal") else ""))
        for lec in x.get("lectures") or []:
            if isinstance(lec, dict):
                has = load.reading(lec) or load.scenes_of(lec)
                if has:
                    out.append(f"<details><summary>{e(lec.get('title'))}</summary>{lecture_html(lec, 'h3', answers, teacher)}</details>")
                else:
                    out.append(f"<h4>{e(lec.get('title'))}</h4>" + bullets(lec.get("learning_objectives")))
        for k, name in (("quiz", "Quiz"), ("homework", "Homework")):
            if isinstance(x.get(k), dict):
                out.append(f"<details><summary>{e(x[k].get('title') or name) if k == 'quiz' else 'Homework: ' + e(x[k].get('title'))}</summary>{work_html(x[k], answers)}</details>")
    for x in c.get("exams") or []:
        out.append(f"<details><summary>{e(x.get('title') or x.get('kind'))} ({e(x.get('minutes'))} minutes)</summary>{work_html(x, answers)}</details>")
    if isinstance(c.get("project"), dict):
        out.append(f"<h2>Project: {e(c['project'].get('title'))}</h2>{work_html(c['project'], answers)}")
    rest = [a for a in c.get("assignments") or [] if isinstance(a, dict)]
    if rest and not c.get("exams") and not any(x.get("quiz") for x in mods):
        out.append("<h2>Assignments</h2>" + "".join(f"<details><summary>{e(a.get('title'))}</summary>{work_html(a, answers)}</details>" for a in rest))
    return "\n".join(out)


def syllabus_html(s: dict) -> str:
    h = s.get("hours") or {}
    out = [f"<h1>{e(s.get('title'))}</h1>", f"<p class=\"meta\">Syllabus · {e(s.get('subject'))} · {e(s.get('level'))}</p>", md(s.get("description")), f"<p class=\"note\">{e(str(s.get('credits_note') or '')[:1].upper() + str(s.get('credits_note') or '')[1:])}.</p>"]
    if h:
        out.append("<h3>Your time</h3>" + f"<p>{e(h.get('total'))} hours in {e(s.get('weeks'))} week{'s' if s.get('weeks') != 1 else ''}, about {e(s.get('hours_per_week'))} hours a week.</p>"
                   + table(["Part", "Hours"], [[k.capitalize() if k != "class" else "Lectures and exercises", v] for k, v in h.items() if k != "total" and v]))
    if s.get("outcomes"):
        out.append("<h3>After this course you can</h3>" + bullets(s["outcomes"]))
    if s.get("prerequisites"):
        out.append("<h3>What you need before</h3>" + bullets([f"**{p.get('topic')}**: {p.get('why', '')}" if isinstance(p, dict) else p for p in s["prerequisites"]]))
    out.append("<h2>Modules</h2>" + "".join(f"<h4>{i}. {e(m['title'])}</h4><p>{e(m.get('goal'))}</p>{bullets(m.get('lectures'))}" for i, m in enumerate(s.get("modules") or [], 1)))
    if s.get("schedule"):
        out.append("<h2>Week by week</h2>" + table(["Week", "Lectures", "Hand in"], [[w["week"], "; ".join(x["title"] for x in w["lectures"]), "; ".join(w["due"])] for w in s["schedule"]]))
    if s.get("grading"):
        out.append("<h2>Grade</h2>" + table(["Part", "Share"], [[g["part"], f"{g['percent']}%"] for g in s["grading"]]) + f"<p class=\"meta\">{e(s.get('grade_scale'))}</p>")
    out.append("<h2>Rules</h2>" + bullets(s.get("policies")))
    return "\n".join(out)


def markdown(s: dict) -> str:
    """The syllabus as a Markdown file."""
    cell = lambda x: str(x).replace("|", "/").replace("\n", " ")  # noqa: E731
    h = s.get("hours") or {}
    out = [f"# {s.get('title')}", f"Syllabus. {s.get('subject')}. {s.get('level')}.", s.get("description") or "", f"Credit: {s.get('credits_note')}."]
    if h:
        out.append(f"Time: {h.get('total')} hours in {s.get('weeks')} weeks, about {s.get('hours_per_week')} hours a week.")
    if s.get("outcomes"):
        out += ["## After this course you can", "\n".join(f"- {x}" for x in s["outcomes"])]
    if s.get("prerequisites"):
        out += ["## What you need before", "\n".join(f"- {p.get('topic')}: {p.get('why', '')}" if isinstance(p, dict) else f"- {p}" for p in s["prerequisites"])]
    out.append("## Modules")
    for i, m in enumerate(s.get("modules") or [], 1):
        out += [f"### {i}. {m['title']}", m.get("goal") or "", "\n".join(f"- {x}" for x in m.get("lectures") or [])]
    if s.get("schedule"):
        out += ["## Week by week", "| Week | Lectures | Hand in |\n|---|---|---|\n" + "\n".join(f"| {w['week']} | {cell('; '.join(x['title'] for x in w['lectures']))} | {cell('; '.join(w['due']))} |" for w in s["schedule"])]
    if s.get("grading"):
        out += ["## Grade", "\n".join(f"- {g['part']}: {g['percent']}%" for g in s["grading"]), s.get("grade_scale") or ""]
    out += ["## Rules", "\n".join(f"- {x}" for x in s.get("policies") or [])]
    return "\n\n".join(x for x in out if str(x).strip()) + "\n"


def textbook(c: dict, answers: bool = True) -> str:
    """The course's text as one book in Markdown: chapters, terms, problems, and all solutions at the end."""
    out, sol = [f"# {c.get('title')}", c.get("description") or ""], []
    for i, m in enumerate(c.get("modules") or [], 1):
        out += [f"# {i}. {m.get('title')}", m.get("goal") or ""]
        for j, lec in enumerate(m.get("lectures") or [], 1):
            if not load.reading(lec):
                continue
            out += [f"## {i}.{j} {lec.get('title')}", re.sub(r"^(#{2,4}) ", r"#\1 ", load.reading(lec), flags=re.M)]
            probs = [p for p in lec.get("problems") or [] if isinstance(p, dict)]
            if probs:
                out += ["### Problems", *[f"**{i}.{j}.{k}** {p.get('task')}" for k, p in enumerate(probs, 1)]]
                sol += [f"**{i}.{j}.{k}** {p.get('solution')}" for k, p in enumerate(probs, 1) if p.get("solution")]
    terms = {str(g["term"]): g.get("meaning", "") for lec in writing.lectures(c) for g in lec.get("glossary") or [] if isinstance(g, dict) and g.get("term")}
    if terms:
        out += ["# Terms", "\n".join(f"- **{k}**: {v}" for k, v in sorted(terms.items(), key=lambda x: x[0].lower()))]
    if answers and sol:
        out += ["# Solutions", *sol]
    return "\n\n".join(x for x in out if str(x).strip()) + "\n"


def textbook_html(c: dict, answers: bool = True) -> str:
    """The same book as a page with a table of contents; a browser prints it to PDF."""
    toc: list[str] = []

    def mark(h: re.Match) -> str:
        toc.append(f"<a href=\"#c{len(toc)}\">{'&emsp;' if h.group(1) == '3' else ''}{h.group(2)}</a>")
        return f"<h{h.group(1)} id=\"c{len(toc) - 1}\">{h.group(2)}</h{h.group(1)}>"
    head, _, rest = textbook(c, answers).partition("\n")
    body = re.sub(r"<h([23])>((?:\d+\.(?:\d+)? |Terms|Solutions).*?)</h\1>", mark, md(rest))
    return shell(str(c.get("title") or "Textbook"), f"<h1>{e(head.lstrip('# '))}</h1><nav>{''.join(toc)}</nav>{body}")


# ─── Any JSON ─────────────────────────────────────────────────────────────────

def kind_of(d: Any) -> str:
    if isinstance(d, dict):
        if isinstance(d.get("modules"), list) and "schedule" in d:
            return "syllabus"
        if isinstance(d.get("modules"), list) and any(isinstance(m, dict) for m in d["modules"]):
            return "course"
        if isinstance(d.get("lectures"), list) and d.get("title"):
            return "module"
        if isinstance(d.get("video_recipe"), dict) or ("lecture_id" in d and "title" in d):
            return "lecture"
        if isinstance(d.get("assignments"), list) and d["assignments"]:
            return "assignments"
        if load.questions_of(d) and set(d) - {"questions"}:
            return "questions"
    if isinstance(d, list) and d and all(isinstance(x, dict) and isinstance(x.get("modules"), list) for x in d):
        return "courses"
    return "data"


def _label(k: Any) -> str:
    s = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(k)).replace("_", " ").strip()
    return s[:1].upper() + s[1:]


def data_html(d: Any, depth: int = 0, budget: list[int] | None = None) -> str:
    """Any JSON as headings, lists and tables. budget keeps a huge file from freezing the page."""
    budget = budget if budget is not None else [4000]
    budget[0] -= 1
    if budget[0] < 0:
        return "<span class=\"meta\">…</span>"
    if d is None or d == "" or d == [] or d == {}:
        return "<span class=\"meta\">empty</span>"
    if isinstance(d, bool):
        return "yes" if d else "no"
    if isinstance(d, (int, float)):
        return e(d)
    if isinstance(d, str):
        return md(d) if "\n" in d or len(d) > 120 else _inline(d)
    simple = lambda v: v is None or isinstance(v, (str, int, float, bool)) and len(str(v)) < 160  # noqa: E731
    if isinstance(d, list):
        if all(simple(x) for x in d):
            return "<ul>" + "".join(f"<li>{data_html(x, depth + 1, budget)}</li>" for x in d[:300]) + "</ul>" + (f"<p class=\"meta\">and {len(d) - 300} more</p>" if len(d) > 300 else "")
        keys = list(dict.fromkeys(k for x in d[:50] if isinstance(x, dict) for k in x))
        if all(isinstance(x, dict) and all(simple(v) for v in x.values()) for x in d) and 0 < len(keys) <= 7:
            return table([_label(k) for k in keys], [[x.get(k, "") if x.get(k) is not None else "" for k in keys] for x in d[:300]]) + (f"<p class=\"meta\">and {len(d) - 300} more</p>" if len(d) > 300 else "")
        out = []
        for i, x in enumerate(d[:200], 1):
            name = next((str(x[k]) for k in ("title", "name", "label", "id", "heading", "q") if isinstance(x, dict) and isinstance(x.get(k), (str, int)) and str(x[k]).strip()), f"Item {i}") if isinstance(x, dict) else f"Item {i}"
            out.append(f"<details{' open' if len(d) == 1 else ''}><summary>{e(name[:120])}</summary>{data_html(x, depth + 1, budget)}</details>")
        return "".join(out) + (f"<p class=\"meta\">and {len(d) - 200} more</p>" if len(d) > 200 else "")
    small = [(k, v) for k, v in d.items() if simple(v)]
    large = [(k, v) for k, v in d.items() if not simple(v)]
    out = ("<table>" + "".join(f"<tr><th>{e(_label(k))}</th><td>{data_html(v, depth + 1, budget)}</td></tr>" for k, v in small) + "</table>") if small else ""
    for k, v in large:
        body = data_html(v, depth + 1, budget)
        out += f"<h{min(6, depth + 3)}>{e(_label(k))}</h{min(6, depth + 3)}>{body}" if depth < 2 else f"<details><summary>{e(_label(k))}</summary>{body}</details>"
    return out


def page(d: Any, name: str = "", answers: bool = True) -> dict[str, str]:
    """Any JSON document (text or already read) as {"kind", "title", "html"}. Raises ValueError when it is not JSON."""
    if isinstance(d, (str, bytes)):
        raw = d.decode("utf-8-sig", "replace") if isinstance(d, bytes) else d.lstrip("\ufeff")
        try:
            d = json.loads(raw)
        except ValueError:
            rows = []
            for ln in raw.splitlines():  # one object a line
                if ln.strip():
                    rows.append(json.loads(ln))
            if not rows:
                raise ValueError("the file is empty") from None
            d = rows
    k = kind_of(d)
    title = str((d.get("title") or d.get("name")) if isinstance(d, dict) and (d.get("title") or d.get("name")) else name or "Data")
    if k == "syllabus":
        body = syllabus_html(d)
    elif k == "course":
        body = course_html(d, answers)
    elif k == "courses":
        body = "".join(course_html(x, answers) for x in d)
    elif k == "module":
        body = course_html({"title": title, "description": d.get("goal") or d.get("description"), "level": d.get("level"), "modules": [d]}, answers)
    elif k == "lecture":
        body = lecture_html(d, "h1", answers)
    elif k == "assignments":
        body = f"<h1>{e(title)}</h1>" + "".join(f"<h2>{e(a.get('title'))}</h2>{work_html(a, answers)}" for a in d["assignments"] if isinstance(a, dict))
    elif k == "questions":
        body = f"<h1>{e(title)}</h1>{work_html(d, answers)}"
    else:
        body = f"<h1>{e(title)}</h1>{data_html(d)}"
    return {"kind": k, "title": title, "html": shell(title, body)}
