"""Choice questions for tests that are not part of a course: written by the model, checked, and solved a second time.

A test with a wrong answer key is worse than none. So every question is looked at by the same rules as the questions of a
course, and then the model has to solve it without seeing the key: a question it now answers differently is thrown away.
"""
from __future__ import annotations

import re
from typing import Any

from academics import audit, schemas as S, writing

_QUESTION = S.obj(["q", "work", "options", "answer", "explain"], q=S.text("a complete question", 1600), work=S.text("solve it here, step by step, before you write the options", 700),
                  options=S.arr(S.text("", 260), 3, 5), answer=S.text("the full text of the right option", 260), explain=S.text("two or three sentences: why it is right, and what is wrong with the most tempting other one", 450))
# a model that doubts its own key says so in the reason
_DOUBT = re.compile(r"\b(?:while (?:it is |it's )?unlikely|closest (?:option|answer|value)|none of the (?:options|answers|above)|re-?(?:evaluat|check|calculat|examin)|let me|let's (?:re|check)|wait[,.]|correction|there (?:is|was|seems to be) an? (?:error|mistake)|(?:question|options?) (?:is|are) flawed)", re.I)
_SOLVED = S.obj(["answers"], answers=S.arr(S.obj(["n", "work", "answer"], n={"type": "integer"}, work=S.text("the reasoning or the calculation, short", 600), answer=S.text("the letter of the right option", 3)), 1, 12))


def _solve_again(model: Any, qs: list[dict]) -> list[dict]:
    """The questions whose key the model finds again."""
    sheet = "\n\n".join(f"{i}. {q['q']}\n" + "\n".join(f"{chr(65 + k)}) {o}" for k, o in enumerate(q["options"])) for i, q in enumerate(qs, 1))
    try:
        said = model.json("You solve test questions with care.", f"Solve each question. First the reasoning, then the letter.\n\n{sheet}", _SOLVED, "solve", 200 + 260 * len(qs)).get("answers") or []
    except ValueError:
        return qs
    letter: dict[int, str] = {}
    for a in said:
        m = re.match(r"\W*([A-Ha-h])\b", str(a.get("answer") or ""))
        if m:
            letter[int(a.get("n") or 0)] = m.group(1).upper()
    return [q for i, q in enumerate(qs, 1) if letter.get(i) in (None, chr(65 + q["options"].index(q["answer"])))]


def write(about: str, n: int, choices: int = 4, avoid: list[str] | None = None, model: Any = None) -> list[dict]:
    """n questions [{q, options, answer, explain}], fewer if the model cannot do better. ValueError if hardly any is usable."""
    if model is None:
        from core.course_desk import Model
        model = Model()
    out: list[dict] = []
    for _ in range(3):
        left = n - len(out)
        if left <= 0:
            break
        had = [*(avoid or []), *(q["q"] for q in out)]
        ask = (f"{about}\n\nWrite {left} questions with {choices} options each, of which exactly one is right. The wrong ones are mistakes people really make. Everything needed to answer is in the question itself: "
               "its numbers, its text passage, its code. Solve each question yourself before you write its options: the right one is what you found."
               + ("\n\nThese have been asked already; ask something else:\n" + "\n".join(f"- {h[:140]}" for h in had[-24:]) if had else ""))
        try:
            d = model.json("You write examination questions.", ask, S.obj(["questions"], questions=S.arr(_QUESTION, left, left)), "questions", 500 + 600 * left)
        except ValueError:  # not JSON, or cut off; a missing model is another error and ends it
            continue
        good = []
        for q in d.get("questions") or []:
            q = writing.matched({**q, "type": "choice"}) if isinstance(q, dict) else {}
            if q.get("q") and not audit.question(q) and not _DOUBT.search(f"{q.get('explain')} {str(q.get('work'))[-200:]}"):
                q = writing.shuffled(q)
                if q["answer"] in q["options"] and q["q"] not in had:
                    good.append(q)
        out += _solve_again(model, good) if good else []
    if len(out) < max(1, n // 2):
        raise ValueError("The model could not write enough usable questions. A larger model does this better.")
    return [{"q": q["q"], "options": q["options"], "answer": q["answer"], "explain": q.get("explain", "")} for q in out[:n]]


def add_columns(con: Any, table: str, *names: str) -> None:
    """Text columns that older databases do not have yet."""
    have = {r["name"] for r in con.execute(f"PRAGMA table_info({table})")}
    for name in names:
        if name not in have:
            con.execute(f"ALTER TABLE {table} ADD COLUMN {name} TEXT")
