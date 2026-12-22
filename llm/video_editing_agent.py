"""The Professor as a video editor: looks at the scenes of a lecture and suggests an order, headings and scenes to drop.

Its answer is checked before anything changes, and the Timeline Editor applies it as one step that can be undone.
"""
from __future__ import annotations

import json
from copy import deepcopy

SYSTEM_PROMPT = """\
You edit the script of a short teaching video. You get its scenes, numbered from 0, with what is said in each.
- order: every scene you keep, by its number, in the order that teaches best. Move a scene only when it uses something explained later.
- drop: only scenes that say nothing or repeat another one.
- headings: a clear heading of at most 7 words for each scene you keep, by its number.
- reasoning: two sentences on what you changed and why. Changing nothing is a good answer when the script is good.
Answer with JSON only: {"order": [0, 1, 2], "drop": [], "headings": {"0": "..."}, "reasoning": "..."}"""


class VideoEditingAgent:
    def __init__(self, provider_cfg):
        self.provider_cfg = provider_cfg  # from llm.providers.cfg_from_settings()

    def analyze_scenes(self, scenes: list[dict], lecture_title: str = "", course_title: str = "") -> dict:
        """Suggestions for these scenes: {"order", "drop", "headings", "reasoning"}. Raises ValueError when the model gave none."""
        from llm.professor_base import ProfessorBaseMixin
        from llm.providers import chat, is_llm_error
        shown = "\n".join(f"[{i}] {_heading(s) or '(no heading)'}: {str(s.get('narration_prompt') or '')[:600]}" for i, s in enumerate(scenes))
        raw = chat(self.provider_cfg, [{"role": "system", "content": SYSTEM_PROMPT},
                                       {"role": "user", "content": f"Course: {course_title}\nLecture: {lecture_title}\n\nScenes:\n{shown}"}])
        if not raw or is_llm_error(raw):
            raise ValueError("the model did not answer: " + str(raw or "")[:200])
        text = ProfessorBaseMixin.repair_json(raw)
        parsed = json.loads(text) if text else None
        if not isinstance(parsed, dict):
            raise ValueError("the model's answer was not a list of suggestions")
        return parsed


def _heading(scene: dict) -> str:
    screen = scene.get("on_screen")
    return str(screen.get("heading") or "") if isinstance(screen, dict) else ""


def apply_suggestions(scenes: list[dict], suggestions: dict) -> tuple[list[dict], dict]:
    """The scenes after the suggestions, and what changed. Numbers always mean the scenes as they were shown to the model.
    A scene the model forgot stays where it was; at least half of the scenes always stay."""
    n = len(scenes)

    def _nums(v) -> list[int]:
        out = [int(x) for x in v or [] if str(x).lstrip("-").isdigit()] if isinstance(v, (list, tuple)) else []
        return [x for x in dict.fromkeys(out) if 0 <= x < n]
    drop = set(_nums(suggestions.get("drop")))
    if len(drop) > n // 2:
        drop = set()
    order = [i for i in _nums(suggestions.get("order")) if i not in drop]
    for i in range(n):  # forgotten ones: after the scene they followed
        if i not in order and i not in drop:
            before = next((order.index(j) + 1 for j in range(i - 1, -1, -1) if j in order), 0)
            order.insert(before, i)
    out = deepcopy([scenes[i] for i in order])
    heads = suggestions.get("headings") if isinstance(suggestions.get("headings"), dict) else {}
    named = 0
    for new, i in zip(out, order):
        h = str(heads.get(str(i)) or "").strip()[:80]
        if h and h != _heading(new):
            screen = new.get("on_screen") if isinstance(new.get("on_screen"), dict) else {"layout": "points"}
            new["on_screen"] = {**screen, "heading": h}
            named += 1
    return out, {"dropped": len(drop), "reordered": order != sorted(order), "headings": named}
