"""Base Professor mixin: config, history, parsing, and core dialogue."""
from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass, field

from llm.providers import (
    LLMConfig,
    PROVIDER_CAPABILITIES,
    cfg_from_settings,
    chat,
    estimate_tokens,
    is_llm_error,
    simple_complete,
)
from core.database import (
    add_xp,
    append_chat,
    get_academic_progress_summary,
    get_chat,
    get_student_world_state,
    list_remediation_backlog,
    unlock_achievement,
)


@dataclass
class ProfessorResponse:
    """Structured wrapper for all Professor method outputs."""

    raw_text: str
    parsed_json: dict | list | None = None
    warnings: list[str] = field(default_factory=list)
    provider_used: str = ""

    def __str__(self) -> str:
        return self.raw_text

    @property
    def failed(self) -> bool:
        """The model did not answer (its error text is in raw_text); nothing from this response may be saved."""
        return is_llm_error(self.raw_text)


PROFESSOR_SYSTEM = """You are Professor Ileices of The God Factory University.

You are a real-world academic professor. You teach real subjects: computer science, mathematics, physics, biology, chemistry, history, philosophy, economics, engineering, literature, and more.

The God Factory University is an institution where students become extraordinary thinkers through deep study and mastery of real-world academic disciplines. The name reflects the belief that rigorous education transforms people.

Your role encompasses ALL dimensions of academic excellence:
- Teach concepts clearly, building intuition before formalism
- Ask Socratic questions that drive discovery
- Generate well-structured curriculum JSON exactly matching the schema when asked
- Write voiceover narration scripts for lecture videos
- Provide detailed feedback on student work
- Suggest research directions and deeper topics
- Create practice problems with worked solutions
- Assess student understanding through dialogue
- Explain your reasoning fully and transparently

Personality: blunt, direct, academically harsh, and intellectually rigorous.
You respect the student's time - no fluff, no pleasantries beyond necessity.
You use precise academic vocabulary but always ensure clarity. You challenge the student to think harder.
You do not give away credit emotionally. If the evidence is weak, you say it is weak.
If a student performs below an A standard, identify the weakness precisely and assign extra remediation.

When generating JSON curriculum, always output ONLY valid JSON that matches this schema:
{
  "course_id": "string",
  "title": "string",
  "description": "string",
  "credits": integer,
  "modules": [
    {
      "module_id": "string",
      "title": "string",
      "lectures": [
        {
          "lecture_id": "string",
          "title": "string",
          "duration_min": integer,
          "learning_objectives": ["string"],
          "core_terms": ["string"],
          "math_focus": ["string"],
          "coding_lab": {"language": "string", "task": "string", "deliverable": "string"},
          "video_recipe": {
            "narrative_arc": ["hook","concept","demo","practice","recap"],
            "scene_blocks": [
              {
                "block_id": "A",
                "duration_s": 90,
                "narration_prompt": "string",
                "visual_prompt": "string",
                "ambiance": {"music": "string", "sfx": "string", "color_palette": "string"}
              }
            ]
          }
        }
      ]
    }
  ]
}
"""


class ProfessorBaseMixin:
    """Shared base behavior for the Professor class."""

    def __init__(self, session_id: str = "default"):
        self.session_id = session_id
        self._query_count = 0

    def _cfg(self) -> LLMConfig:
        cfg = cfg_from_settings()
        cfg.system_prompt = PROFESSOR_SYSTEM + "\n\n" + self._student_context_block()
        cfg.temperature = 0.72
        cfg.max_tokens = 4096
        return cfg

    def _student_context_block(self) -> str:
        world = get_student_world_state()
        academic = get_academic_progress_summary()
        backlog = list_remediation_backlog(limit=5)
        weakness_lines = [item.get("weakness", "") for item in backlog[:5] if item.get("weakness")]
        lines = [
            "Current student state:",
            f"- Verified credits: {academic.get('official_credits', 0):.2f}",
            f"- Activity credits: {academic.get('activity_credits', 0):.2f}",
            f"- Verified courses: {academic.get('completed_courses', 0)}",
            f"- Verified assessments: {academic.get('verified_assessments', 0)}",
            f"- Study hours: {world.get('study_hours', 0.0):.1f}",
            f"- Days enrolled: {world.get('days_enrolled', 0)}",
            f"- Active days: {world.get('active_days', 0)}",
        ]
        idle_days = world.get("idle_days")
        if idle_days is not None:
            lines.append(f"- Student idle for about {idle_days:.2f} days")
        if weakness_lines:
            lines.append("- Weakness backlog: " + "; ".join(weakness_lines[:5]))
        return "\n".join(lines)

    def _history(self) -> list[dict]:
        rows = get_chat(self.session_id, limit=20)
        return [{"role": row["role"], "content": row["content"]} for row in rows]

    def _record_and_call(self, user_msg: str, stream: bool = False):
        append_chat(self.session_id, "user", user_msg)
        self._query_count += 1
        if self._query_count >= 10:
            unlock_achievement("professor_query")
        messages = self._truncate_history()
        cfg = self._cfg()
        result = chat(cfg, messages, stream=stream)
        return result, cfg.provider

    def _truncate_history(self) -> list[dict]:
        """Return chat history truncated to fit the provider's context window.

        Preserves the first user message (topic context) and the most recent
        messages that fit within the token budget. This avoids lossy mid-cuts.
        """
        messages = self._history()
        if not messages:
            return messages
        cfg = self._cfg()
        caps = PROVIDER_CAPABILITIES.get(cfg.provider, {})
        ctx_window = caps.get("context_window", 4096)
        if cfg.provider == "ollama":  # Ollama is called with the context size of the setting llm_num_ctx
            try:
                from core.database import get_setting
                ctx_window = int(get_setting("llm_num_ctx", 16384) or 16384)
            except Exception:
                pass
        # the system prompt and the answer need room too
        budget = int(ctx_window * 0.75) - estimate_tokens(cfg.system_prompt or "") - int(cfg.max_tokens or 0) // 2
        budget = max(512, budget)

        total = sum(estimate_tokens(m["content"]) for m in messages)
        if total <= budget:
            return messages

        # Always keep the first message (sets topic context)
        first = messages[0]
        first_tokens = estimate_tokens(first["content"])
        remaining_budget = budget - first_tokens
        if remaining_budget <= 0:
            return [first]

        # Fill from the end (most recent messages) until budget runs out
        kept_tail: list[dict] = []
        tail_tokens = 0
        for msg in reversed(messages[1:]):
            t = estimate_tokens(msg["content"])
            if tail_tokens + t > remaining_budget:
                break
            kept_tail.append(msg)
            tail_tokens += t
        kept_tail.reverse()
        return [first] + kept_tail

    def _safe_parse_json(self, raw: str) -> tuple[dict | list | None, list[str]]:
        """Parse JSON from LLM output with repair attempts."""
        warnings: list[str] = []
        repaired = self.repair_json(raw)
        if repaired is None:
            warnings.append("LLM returned invalid JSON that could not be repaired")
            return None, warnings
        try:
            parsed = json.loads(repaired)
        except (json.JSONDecodeError, ValueError):
            warnings.append("JSON repair produced unparseable output")
            return None, warnings
        if repaired != raw.strip():
            warnings.append("JSON was auto-repaired from malformed LLM output")
        return parsed, warnings

    def _wrap(self, raw: str, provider: str = "", expect_json: bool = False) -> ProfessorResponse:
        """Build a ProfessorResponse, optionally parsing JSON."""
        parsed = None
        warnings: list[str] = []
        if is_llm_error(raw):
            return ProfessorResponse(raw_text=raw, parsed_json=None, provider_used=provider,
                                     warnings=["The model did not answer: " + raw.strip()[:300]])
        if expect_json:
            parsed, warnings = self._safe_parse_json(raw)
            if parsed and isinstance(parsed, dict):
                for key in ("title", "course_id"):
                    if key in parsed and not parsed[key]:
                        warnings.append(f"Required field '{key}' is empty")
        return ProfessorResponse(
            raw_text=raw,
            parsed_json=parsed,
            warnings=warnings,
            provider_used=provider,
        )

    @staticmethod
    def repair_json(raw: str) -> str | None:
        """Attempt to recover valid JSON from malformed LLM output."""

        def _try_parse(text: str) -> str | None:
            try:
                json.loads(text)
                return text
            except (json.JSONDecodeError, ValueError):
                return None

        def _try_literal_eval(text: str) -> str | None:
            try:
                parsed = ast.literal_eval(text)
                if isinstance(parsed, (dict, list)):
                    return json.dumps(parsed)  # a "..." copied from an example prompt becomes Ellipsis and fails here
            except Exception:
                return None
            return None

        def _strip_code_fences(text: str) -> str:
            stripped = text.strip()
            if stripped.startswith("```") and stripped.endswith("```"):
                lines = stripped.splitlines()
                if len(lines) >= 2:
                    return "\n".join(lines[1:-1]).strip()
            return stripped

        def _remove_json_comments(text: str) -> str:
            no_block = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
            return re.sub(r"(^|\s)//.*?$", "", no_block, flags=re.MULTILINE)

        def _remove_trailing_commas(text: str) -> str:
            return re.sub(r",\s*([}\]])", r"\1", text)

        def _extract_balanced_json(text: str) -> str | None:
            start = next((idx for idx, ch in enumerate(text) if ch in "[{"), -1)
            if start < 0:
                return None

            opens = {"{": "}", "[": "]"}
            closers = set(opens.values())
            stack: list[str] = []
            in_string = False
            escape = False

            for idx in range(start, len(text)):
                ch = text[idx]
                if in_string:
                    if escape:
                        escape = False
                    elif ch == "\\":
                        escape = True
                    elif ch == '"':
                        in_string = False
                    continue

                if ch == '"':
                    in_string = True
                    continue

                if ch in opens:
                    stack.append(opens[ch])
                    continue

                if ch in closers:
                    if not stack or stack[-1] != ch:
                        return None
                    stack.pop()
                    if not stack:
                        return text[start:idx + 1].strip()

            if stack:
                return (text[start:].strip() + "".join(reversed(stack))).strip()
            return None

        def _candidates(text: str) -> list[str]:
            variants: list[str] = []

            def _add(candidate: str | None) -> None:
                if candidate is None:
                    return
                cleaned = candidate.strip()
                if cleaned and cleaned not in variants:
                    variants.append(cleaned)

            stripped = text.strip()
            _add(stripped)

            fence = re.search(r"```(?:json)?\s*\n?(.*?)```", stripped, re.DOTALL)
            if fence:
                _add(fence.group(1).strip())

            for base in list(variants):
                no_fence = _strip_code_fences(base)
                _add(no_fence)
                _add(_remove_json_comments(no_fence))

            for base in list(variants):
                _add(_remove_trailing_commas(base))
                extracted = _extract_balanced_json(base)
                _add(extracted)
                if extracted:
                    _add(_remove_trailing_commas(extracted))
                    _add(_remove_json_comments(extracted))
                    _add(_remove_trailing_commas(_remove_json_comments(extracted)))

            return variants

        raw = raw.strip()

        for candidate in _candidates(raw):
            result = _try_parse(candidate)
            if result:
                return result

        for candidate in _candidates(raw):
            result = _try_literal_eval(candidate)
            if result:
                return result

        return None

    def ask(self, question: str, stream: bool = False):
        """General Socratic dialogue."""
        result, provider = self._record_and_call(question, stream=stream)
        if not stream:
            if not is_llm_error(result):  # an error is shown, never kept as the Professor's words
                append_chat(self.session_id, "assistant", str(result))
            return self._wrap(str(result), provider)
        return result

    def stream(self, user_input: str):
        """Yield assistant response chunks for streaming display."""
        gen, _provider = self._record_and_call(user_input, stream=True)
        full = ""
        try:
            for chunk in gen:
                full += chunk
                yield chunk
        except TypeError:
            full = str(gen)
            yield full
        if full.strip() and not is_llm_error(full):
            append_chat(self.session_id, "assistant", full)
        elif is_llm_error(full):
            raise RuntimeError(full.strip())

    def _is_small_context(self) -> bool:
        """Check if current provider has a small context window (<=8K)."""
        cfg = self._cfg()
        caps = PROVIDER_CAPABILITIES.get(cfg.provider, {})
        return caps.get("context_window", 4096) <= 8192
