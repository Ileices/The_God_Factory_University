"""
Agent-driven video editing — uses Professor AI to analyze lecture scenes
and suggest editorial decisions (cuts, reorder, titles).

Ported from concept in: Ileices/The_God_Factory_Video_Editor synergy discussion.

This bridges the gap between the University's LLM pipeline and its video
editing tools, enabling automated curation of rendered lecture content.
"""

from __future__ import annotations

import json
import logging
from typing import Any

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """\
You are an expert educational video editor. Given a list of auto-detected scenes
from a lecture video, you will:

1. Identify scenes to CUT (too short < 3 seconds, likely glitches or silences).
2. Suggest an optimal pedagogical ORDER for the remaining scenes.
3. Generate a descriptive TITLE for each scene based on its position and the lecture topic.

Output ONLY valid JSON in this exact shape:
{
  "cuts": [0, 3],
  "order": [1, 2, 4, 5],
  "titles": {"1": "Introduction to the Topic", "2": "Core Concept Explained", ...},
  "reasoning": "Brief explanation of decisions"
}

Use zero-based scene indices that match the input list.
"""


class VideoEditingAgent:
    """
    Uses the Professor AI to make editorial decisions about lecture scenes.

    Usage:
        from llm.video_editing_agent import VideoEditingAgent

        agent = VideoEditingAgent(provider_cfg)
        suggestions = agent.analyze_scenes(scenes, lecture_title="Photosynthesis 101")
        agent.apply_suggestions(clip_manager, suggestions)
    """

    def __init__(self, provider_cfg: dict[str, Any]):
        """
        Args:
            provider_cfg: LLM provider config dict from cfg_from_settings()
                          (same format used by llm/providers.py simple_complete())
        """
        self.provider_cfg = provider_cfg

    def analyze_scenes(
        self,
        scenes: list[dict],
        lecture_title: str = "",
        course_title: str = "",
    ) -> dict:
        """
        Ask the LLM to analyze scenes and return editorial suggestions.

        Args:
            scenes:        List of scene dicts (from ClipManagerHeadless.clips or
                           detect_lecture_scenes()). Each must have at minimum:
                             block_id, start_sec, end_sec, duration_s
            lecture_title: Lecture name for context.
            course_title:  Course name for context.

        Returns:
            Dict with keys: cuts, order, titles, reasoning
            Returns a safe no-op suggestion if the LLM call fails.
        """
        if not scenes:
            return _noop_suggestions(scenes)

        scene_summary = self._format_scenes(scenes)
        prompt = (
            f"Lecture: {lecture_title or 'Untitled'}\n"
            f"Course: {course_title or 'Unknown'}\n\n"
            f"Detected scenes ({len(scenes)} total):\n{scene_summary}\n\n"
            "Provide your editorial suggestions as JSON."
        )

        try:
            from llm.providers import simple_complete
            raw = simple_complete(self.provider_cfg, prompt, system=SYSTEM_PROMPT)
            return self._parse_response(raw, scenes)
        except Exception as exc:
            log.warning(f"VideoEditingAgent LLM call failed: {exc}")
            return _noop_suggestions(scenes)

    def apply_suggestions(
        self,
        clip_manager,  # ClipManagerHeadless
        suggestions: dict,
    ) -> dict[str, int]:
        """
        Apply editorial suggestions to a ClipManagerHeadless instance.

        Args:
            clip_manager:  A ClipManagerHeadless instance (mutated in place).
            suggestions:   Dict from analyze_scenes() with cuts/order/titles keys.

        Returns:
            Summary dict: {"cuts_applied": N, "reordered": bool, "titles_set": N}
        """
        summary = {"cuts_applied": 0, "reordered": False, "titles_set": 0}

        # Remove suggested cuts (reverse order to preserve indices)
        cuts = sorted(suggestions.get("cuts", []), reverse=True)
        for idx in cuts:
            if 0 <= idx < len(clip_manager.clips):
                clip_manager._snapshot()
                clip_manager.clips.pop(idx)
                summary["cuts_applied"] += 1

        # Apply suggested order
        order = suggestions.get("order", [])
        n = len(clip_manager.clips)
        if order and sorted(order) == list(range(n)):
            if order != list(range(n)):
                clip_manager.apply_order(order)
                summary["reordered"] = True

        # Apply suggested titles
        titles: dict[str, str] = suggestions.get("titles", {})
        for idx_str, title in titles.items():
            try:
                idx = int(idx_str)
                if 0 <= idx < len(clip_manager.clips):
                    clip_manager.clips[idx]["block_id"] = title
                    clip_manager.clips[idx]["ambiance_prompt"] = title
                    summary["titles_set"] += 1
            except (ValueError, KeyError):
                pass

        return summary

    # ── Private helpers ────────────────────────────────────────────────────────

    @staticmethod
    def _format_scenes(scenes: list[dict]) -> str:
        lines = []
        for i, s in enumerate(scenes):
            dur = s.get("duration_s", s.get("end_sec", 0) - s.get("start_sec", 0))
            title = s.get("block_id") or s.get("ambiance_prompt") or f"Scene {i}"
            lines.append(f"  [{i}] {dur:.1f}s — {title}")
        return "\n".join(lines)

    @staticmethod
    def _parse_response(raw: str, scenes: list[dict]) -> dict:
        """Parse LLM JSON response; fall back to no-op on any parse error."""
        if not raw:
            return _noop_suggestions(scenes)
        # Strip potential markdown code fences
        text = raw.strip()
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
        try:
            parsed = json.loads(text)
            # Validate required shape
            n = len(scenes)
            parsed.setdefault("cuts", [])
            parsed.setdefault("order", list(range(n)))
            parsed.setdefault("titles", {})
            parsed.setdefault("reasoning", "")
            return parsed
        except (json.JSONDecodeError, ValueError) as exc:
            log.warning(f"VideoEditingAgent: failed to parse JSON response: {exc}")
            return _noop_suggestions(scenes)


def _noop_suggestions(scenes: list[dict]) -> dict:
    """Return a safe no-op suggestion set (no cuts, original order, no title changes)."""
    return {
        "cuts": [],
        "order": list(range(len(scenes))),
        "titles": {},
        "reasoning": "No changes suggested (agent unavailable or no issues found).",
    }
