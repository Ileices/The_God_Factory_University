"""Which of a student's own courses count for a requirement.

Qualifications and programs were defined with course ids ("freshman_cs101") that no course in any library ever has, so
none could be earned. A requirement is met by a course that
  * has that id, or
  * says so itself (its data has "equivalent_to": ["freshman_cs101"]), or
  * teaches that subject, by its title, description and subject.
"""
from __future__ import annotations

import json
import re

CS = ("computer science", "programming", "python", "java", "javascript", "coding", "software", "algorithm", "data structure", "web development", "database",
      "operating system", "machine learning", "artificial intelligence", "computer", "networking", "cybersecurity", "cs ")
MATH = ("math", "algebra", "calculus", "geometry", "statistics", "probability", "trigonometry", "number theory", "discrete")
ENGLISH = ("english", "literature", "writing", "composition", "grammar", "reading", "rhetoric", "poetry")

# id -> (what it is, words a course that teaches it uses; all words of one group must be there)
REQUIREMENTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "freshman_cs101": ("an introductory programming or computing course", ("intro.*(program|comput|python|cod)", "(program|python|coding|computer science).*(basic|beginner|introduc|elementary|fundamental|101)",
                                                                             "(basic|beginner|elementary|fundamental).*(program|python|coding|comput)", "computer science a", "learn(ing)? python")),
    "sophomore_cs201": ("a data structures course", ("data structure", "intermediate (python|programming|java)")),
    "junior_cs301": ("an algorithms course", ("algorithm",)),
    "senior_cs450": ("a machine learning course", ("machine learning", "neural network")),
    "doctoral_cs600": ("a theory of computation course", ("theory of comput", "automata", "computational complexity", "computability")),
    "doctoral_cs610": ("a deep learning course", ("deep learning", "advanced machine learning", "deep neural")),
}

# program -> areas: (name, credits, words that count; None = any subject)
PROGRAM_AREAS: dict[str, list[tuple[str, int, tuple[str, ...] | None]]] = {
    "cert_cs": [("Computer science", 12, CS), ("Any subject", 3, None)],
    "cert_math": [("Mathematics", 12, MATH), ("Any subject", 3, None)],
    "assoc_gen": [("Mathematics", 6, MATH), ("English and writing", 6, ENGLISH), ("Any subject", 48, None)],
    "bach_cs": [("Computer science", 60, CS), ("Mathematics", 15, MATH), ("English and writing", 6, ENGLISH), ("Any subject", 39, None)],
    "bach_eng": [("English and writing", 60, ENGLISH), ("Any subject", 60, None)],
    "mast_cs": [("Computer science", 90, CS), ("Mathematics", 18, MATH), ("Any subject", 42, None)],
    "doct_cs": [("Computer science", 120, CS), ("Mathematics", 21, MATH), ("Any subject", 39, None)],
}


def _text(row: dict) -> str:
    return " ".join(str(row.get(k) or "") for k in ("title", "subject_id", "description")).lower() + " "


def _data(row: dict) -> dict:
    try:
        return json.loads(row.get("data") or "{}") or {}
    except (TypeError, ValueError):
        return {}


def courses_for(requirement: str, tx_func) -> list[str]:
    """The student's courses that can meet a requirement, an exact match first. The id itself when there is none."""
    with tx_func() as con:
        rows = [dict(r) for r in con.execute("SELECT id, title, description, subject_id, data FROM courses").fetchall()]
    if any(r["id"] == requirement for r in rows):
        return [requirement]
    named = [r["id"] for r in rows if requirement in (_data(r).get("equivalent_to") or [])]
    words = REQUIREMENTS.get(requirement, ("", ()))[1]
    # the title decides: a description that mentions algorithms does not make an algorithms course
    taught = [r["id"] for r in rows if any(re.search(w, str(r["title"]).lower()) for w in words)]
    return list(dict.fromkeys(named + taught)) or [requirement]


def label(requirement: str) -> str:
    return REQUIREMENTS.get(requirement, (requirement, ()))[0]


def program_progress(program_id: str, tx_func, audits: list[dict]) -> dict:
    """Credits earned in every area of a program. A course counts once, in the first area it fits that still needs it."""
    areas = PROGRAM_AREAS.get(program_id) or []
    with tx_func() as con:
        rows = {r["id"]: dict(r) for r in con.execute("SELECT id, title, description, subject_id FROM courses").fetchall()}
    earned = [(a["course_id"], float(a["official_credits"])) for a in audits if a.get("verified_complete") and a["course_id"] in rows]
    out = [{"area": n, "need": c, "have": 0.0, "courses": []} for n, c, _ in areas]
    for cid, credits in earned:
        text = _text(rows[cid])
        fits = [i for i, (_, _, words) in enumerate(areas) if words is None or any(w in text for w in words)]
        spot = next((i for i in fits if out[i]["have"] < out[i]["need"]), None)
        if spot is not None:
            out[spot]["have"] += credits
            out[spot]["courses"].append(rows[cid]["title"])
    need = sum(a["need"] for a in out)
    return {"areas": out, "have": round(sum(min(a["have"], a["need"]) for a in out), 2), "need": need, "complete": bool(out) and all(a["have"] >= a["need"] for a in out)}
