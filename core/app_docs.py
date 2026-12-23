"""The University's help, as the Professor reads it to explain the app."""
from __future__ import annotations

import re

from core.help_registry import HELP_ENTRIES, TOPICS

_SMALL = set("a an and are at can do does for from how i in is it me my of on or the this to use what when where which with work works you your".split())


def _words(text: str) -> set[str]:
    return {w[:-1] if w.endswith("s") and len(w) > 3 else w for w in re.findall(r"[a-z]{3,}", text.lower())} - _SMALL


def get_topic_list() -> list[str]:
    return [e["title"] for e in HELP_ENTRIES.values()]


def get_app_docs(topic: str = "", most: int = 6) -> str:
    """The help entries that fit a question best, after a short overview; without a question the overview alone."""
    out = ["THE GOD FACTORY UNIVERSITY. Its pages and what they are for:"] + [f"- {g}: " + ", ".join(t for _, t, _ in rows) for g, rows in TOPICS.items()]
    want = _words(topic)
    hits = sorted(((3 * len(want & _words(e["title"])) + len(want & _words(e["text"])), i, e) for i, e in enumerate(HELP_ENTRIES.values())), key=lambda x: (-x[0], x[1]))
    out += [f"\n{e['title'].upper()}\n{e['text']}" for n, _, e in hits[:most] if n]
    return "\n".join(out)


def explain_for_professor(topic: str) -> str:
    return "The documentation of the app The God Factory University. Answer the student's question from it.\n\n" + get_app_docs(topic)
