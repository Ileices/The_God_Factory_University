"""Professor mixin: decomposition, jargon, verification, and chunked curriculum workflows."""
from __future__ import annotations

import json
import time

from llm.providers import is_llm_error, simple_complete
from core.database import (
    add_xp,
    get_course,
    get_course_depth,
    get_modules,
    save_llm_generated,
    upsert_course,
    upsert_lecture,
    upsert_module,
)
from core.course_tree import (
    build_decomposition_prompt,
    build_jargon_prompt,
    build_verification_prompt,
    get_pacing_for_course,
    register_sub_courses,
)


class ProfessorWorkflowMixin:
    """Curriculum and academic workflow operations."""

    def chunked_curriculum(
        self,
        topics: str,
        level: str = "undergraduate",
        lectures_per_module: int = 3,
        progress_callback=None,
        module_limit: int | None = 4,
        request_timeout_s: int = 60,
        request_retries: int = 1,
    ):
        """Generate a bounded curriculum: outline -> modules -> lectures."""
        cfg = self._cfg()
        cfg.temperature = min(cfg.temperature, 0.2)
        cfg.max_tokens = min(cfg.max_tokens, max(900, lectures_per_module * 650))
        small = self._is_small_context()

        if progress_callback:
            progress_callback("Generating course outline...")
        outline_prompt = f"""Create a course outline for: {topics}
Level: {level}
Output JSON: {{"course_id": "PREFIX-101", "title": "...", "description": "...", "credits": 3, "module_titles": ["First module title", "Second module title"]}}
Generate {max(2, lectures_per_module)} to 8 module titles. Output ONLY valid JSON."""
        outline_raw = simple_complete(
            cfg, outline_prompt, timeout=request_timeout_s, retries=request_retries
        )
        outline_resp = self._wrap(outline_raw, cfg.provider, expect_json=True)
        if not outline_resp.parsed_json:
            return outline_resp

        outline = outline_resp.parsed_json
        course_id = outline.get("course_id", "COURSE-101")
        modules = []
        skipped: list[str] = []

        module_titles = outline.get("module_titles", outline.get("modules", []))
        if isinstance(module_titles, list) and module_titles:
            if isinstance(module_titles[0], dict):
                module_titles = [item.get("title", f"Module {idx + 1}") for idx, item in enumerate(module_titles)]
        if module_limit is not None:
            module_titles = module_titles[:max(1, int(module_limit))]
        if not module_titles:
            outline_resp.warnings.insert(0, "Course outline did not contain any module titles; generation stopped.")
            return outline_resp

        for idx, module_title in enumerate(module_titles):
            if progress_callback:
                progress_callback(f"Generating module {idx + 1}/{len(module_titles)}: {module_title}")
            module_id = f"{course_id}-M{idx + 1}"
            mod_prompt = f"""Generate {lectures_per_module} lectures for module "{module_title}" in course "{outline.get('title', '')}".
Module ID: {module_id}
Output JSON: {{"module_id": "{module_id}", "title": "{module_title}", "lectures": [
  {{"lecture_id": "{module_id}-L1", "title": "...", "duration_min": 60, "learning_objectives": ["..."], "core_terms": ["..."],
    "assessment": {{"questions": [{{"prompt": "a question", "choices": ["A) one", "B) two", "C) three", "D) four"], "correct_answer": "B", "points": 1}}]}},
    "coding_lab": {{"language": "python", "task": "a short hands-on exercise (only for technical subjects)", "deliverable": "file or output"}},
    "video_recipe": {{"scene_blocks": [{{"block_id": "A", "duration_s": 90, "narration_prompt": "what the narrator says", "visual_prompt": "what is on screen"}}]}}
  }}
]}}
Give every lecture 3-5 quiz questions with the correct answer letter. Output ONLY valid JSON (no comments, no "..." placeholders)."""
            lectures, module_data, mod_resp = None, None, None
            for _attempt in range(2):  # one more try before giving up on this module
                mod_raw = simple_complete(
                    cfg, mod_prompt, timeout=request_timeout_s, retries=request_retries
                )
                mod_resp = self._wrap(mod_raw, cfg.provider, expect_json=True)
                module_data = mod_resp.parsed_json
                lectures = module_data.get("lectures") if isinstance(module_data, dict) else None
                if isinstance(lectures, list) and lectures:
                    break
                if mod_resp.failed:  # the model is down or missing: another try will not help
                    break
            if not isinstance(lectures, list) or not lectures:
                skipped.append(f"Module {idx + 1} ({module_title}): " + (mod_resp.warnings[0] if mod_resp and mod_resp.warnings else "no usable lectures"))
                if mod_resp is not None and mod_resp.failed and not modules:
                    mod_resp.warnings.insert(0, f"Module {idx + 1}/{len(module_titles)} failed and nothing was made yet; generation stopped.")
                    return mod_resp
                continue  # keep what was made; the missing module is reported
            modules.append(module_data)
            if small:
                time.sleep(0.5)

        full_course = {
            "course_id": course_id,
            "title": outline.get("title", topics[:60]),
            "description": outline.get("description", ""),
            "credits": outline.get("credits", 3),
            "modules": modules,
        }
        raw_json = json.dumps(full_course, indent=2)
        if not modules:
            resp = self._wrap(raw_json, cfg.provider, expect_json=True)
            resp.parsed_json = None
            resp.warnings = ["No module could be generated."] + skipped
            return resp
        save_llm_generated(raw_json, "curriculum")
        add_xp(100, "Generated curriculum (chunked)", "llm_generate")

        if progress_callback:
            progress_callback("Course generation complete!" + (f" {len(skipped)} module(s) could not be made." if skipped else ""))

        resp = self._wrap(raw_json, cfg.provider, expect_json=True)
        resp.warnings = skipped + resp.warnings
        return resp

    def decompose_course(self, course_id: str, depth: int | None = None, pacing: str | None = None, progress_callback=None):
        """Decompose a course into sub-courses based on its modules."""
        from core.database import tx

        course = get_course(course_id)
        if not course:
            return self._wrap("", expect_json=False, provider="")

        modules = get_modules(course_id)
        if not modules:
            return self._wrap("", expect_json=False, provider="")

        current_depth = get_course_depth(course_id)
        target_depth = depth if depth is not None else current_depth + 1
        effective_pacing = pacing or get_pacing_for_course(course_id, tx)

        depth_target = course.get("depth_target") or 0
        if depth_target and target_depth > depth_target:
            return self._wrap(
                "",
                provider="",
                expect_json=False,
            )

        if progress_callback:
            progress_callback(f"Decomposing {course['title']} to depth {target_depth}...")

        prompt = build_decomposition_prompt(course, modules, target_depth, effective_pacing)

        cfg = self._cfg()
        cfg.max_tokens = 8192
        raw = simple_complete(cfg, prompt)
        resp = self._wrap(raw, cfg.provider, expect_json=True)

        if not resp.parsed_json:
            return resp

        parsed = resp.parsed_json
        sub_courses = parsed if isinstance(parsed, list) else [parsed]

        if progress_callback:
            progress_callback(f"Registering {len(sub_courses)} sub-courses...")

        created_ids = register_sub_courses(
            parent_id=course_id,
            sub_courses=sub_courses,
            depth=target_depth,
            pacing=effective_pacing,
            tx_func=tx,
            upsert_course_func=upsert_course,
            upsert_module_func=upsert_module,
            upsert_lecture_func=upsert_lecture,
        )

        save_llm_generated(raw, "decomposition")
        add_xp(150, f"Decomposed {course['title']}", "decompose")

        result = {
            "parent_course_id": course_id,
            "depth": target_depth,
            "pacing": effective_pacing,
            "sub_courses_created": len(created_ids),
            "sub_course_ids": created_ids,
        }

        if progress_callback:
            progress_callback(f"Created {len(created_ids)} sub-courses!")

        return self._wrap(json.dumps(result, indent=2), cfg.provider, expect_json=True)

    def generate_jargon_course(self, course_id: str, progress_callback=None):
        """Generate a jargon/terminology sub-course for a parent course."""
        from core.database import tx

        course = get_course(course_id)
        if not course:
            return self._wrap("", provider="", expect_json=False)

        modules = get_modules(course_id)
        if not modules:
            return self._wrap("", provider="", expect_json=False)

        if progress_callback:
            progress_callback(f"Extracting terminology from {course['title']}...")

        prompt = build_jargon_prompt(course, modules)
        cfg = self._cfg()
        raw = simple_complete(cfg, prompt)
        resp = self._wrap(raw, cfg.provider, expect_json=True)

        if not resp.parsed_json:
            return resp

        jargon_course = resp.parsed_json
        jargon_course["is_jargon_course"] = True
        jargon_course["credits"] = 1

        created_ids = register_sub_courses(
            parent_id=course_id,
            sub_courses=[jargon_course],
            depth=(course.get("depth_level") or 0) + 1,
            pacing=get_pacing_for_course(course_id, tx),
            tx_func=tx,
            upsert_course_func=upsert_course,
            upsert_module_func=upsert_module,
            upsert_lecture_func=upsert_lecture,
        )

        save_llm_generated(raw, "jargon_course")
        add_xp(75, f"Generated jargon course for {course['title']}", "jargon_gen")

        if progress_callback:
            progress_callback("Jargon course created!")

        result = {
            "parent_course_id": course_id,
            "jargon_course_id": created_ids[0] if created_ids else None,
            "terms_count": len((jargon_course.get("jargon") or {}).get("terms", [])),
        }

        return self._wrap(json.dumps(result, indent=2), cfg.provider, expect_json=True)

    def generate_verification(self, assignment_id: str):
        """Generate a prove-it verification assignment for AI-assisted work."""
        from core.database import get_lecture, tx

        with tx() as con:
            row = con.execute("SELECT * FROM assignments WHERE id = ?", (assignment_id,)).fetchone()
        if not row:
            return self._wrap("", provider="", expect_json=False)

        assignment = dict(row)
        lecture_title = ""
        if assignment.get("lecture_id"):
            lecture = get_lecture(assignment["lecture_id"])
            if lecture:
                lecture_title = lecture.get("title", "")

        prompt = build_verification_prompt(assignment, lecture_title)
        cfg = self._cfg()
        raw = simple_complete(cfg, prompt)
        resp = self._wrap(raw, cfg.provider, expect_json=True)

        if resp.parsed_json:
            save_llm_generated(raw, "verification_assignment")

        return resp

    # ── Plan-aware generation (Phase 3) ──────────────────────────────────────

    @staticmethod
    def _store_plan_outputs(course: dict, results, base_id) -> dict:
        """Keep what the queue generated: quizzes, labs and assignments become gradable assignments; lecture
        content is added to its lecture; every raw output is kept in llm_generated."""
        from core.database import get_lecture, save_assignment, upsert_lecture

        course_id = str(course.get("course_id") or course.get("id") or "")
        stored = {"assignments": 0, "lecture_sections": 0, "raw": 0}
        for r in results:
            if not getattr(r, "success", False) or not getattr(r, "output", ""):
                continue
            task = r.task
            save_llm_generated(r.output, f"plan_{task.task_type}")
            stored["raw"] += 1
            try:
                data = json.loads(r.output)
            except (ValueError, TypeError):
                data = {"text": r.output}
            lid = base_id(str(task.target_id))
            if task.task_type in ("quiz", "coding_lab", "assignment"):
                save_assignment({
                    "id": str(task.target_id), "course_id": course_id,
                    "lecture_id": lid if task.task_type != "assignment" else None,
                    "title": data.get("title") if isinstance(data, dict) and data.get("title") else f"{task.task_type.replace('_', ' ').title()} {lid}",
                    "description": data.get("description", "") if isinstance(data, dict) else "",
                    "type": "quiz" if task.task_type == "quiz" else ("lab" if task.task_type == "coding_lab" else "assignment"),
                    "max_score": 100, "data": data if isinstance(data, dict) else {"content": data},
                })
                stored["assignments"] += 1
            elif task.task_type == "lecture":
                row = get_lecture(lid)
                if row:
                    ldata = json.loads(row.get("data") or "{}")
                    ldata.setdefault("generated_sections", []).append(data)
                    upsert_lecture(lid, row["module_id"], row["course_id"], row["title"], row.get("duration_min") or 60,
                                   row.get("order_index") or 0, ldata)
                    stored["lecture_sections"] += 1
        return stored

    def plan_and_generate_course(self, course: dict, progress_callback=None, tokens_per_lecture: int | None = None,
                                 include_labs: bool | None = None):
        """Generate full course content using adaptive token-budget planner.

        Uses token_planner to compute exact outputs needed, then feeds them
        through generation_queue for sequential execution with retry.
        """
        from llm.model_profiles import resolve_audit_profile, estimate_audit_seconds
        from llm.token_planner import plan_course_generation, estimate_generation_time
        from llm.generation_queue import GenerationQueue

        cfg = self._cfg()
        profile = resolve_audit_profile(cfg.provider, cfg.model)

        plan = plan_course_generation(
            course=course,
            max_output_tokens=profile.max_packet_tokens,
            chunk_token_target=profile.chunk_token_target,
            overhead_tokens=500,
            model_family=profile.family,
            tokens_per_lecture=tokens_per_lecture,
            include_labs=include_labs,
        )

        if progress_callback:
            est = estimate_generation_time(plan, profile.estimated_tokens_per_second)
            progress_callback(
                f"Plan: {est['total_outputs']} outputs, "
                f"~{est['estimated_minutes']} min. Starting generation..."
            )

        def llm_call(task_type: str, prompt: str) -> str:
            out = simple_complete(cfg, prompt)
            if is_llm_error(out):  # a failure must count as a failure, never be stored as content
                raise RuntimeError(out.strip()[:300])
            if not str(out).strip():
                raise RuntimeError("the model returned nothing")
            if self.repair_json(str(out)) is None:
                raise RuntimeError("the model's answer was not valid JSON")
            return out

        lectures = {}
        for m in course.get("modules", []) or []:
            for lec in m.get("lectures", []) or []:
                lid = lec.get("lecture_id") or lec.get("id")
                if lid:
                    lectures[str(lid)] = lec

        def base_id(target: str) -> str:
            for suffix in ("-QUIZ", "-LAB"):
                if target.endswith(suffix):
                    return target[: -len(suffix)]
            return target.split("-chunk")[0]

        def context_for(task) -> str:
            lec = lectures.get(base_id(str(task.target_id)), {})
            parts = [f"COURSE: {course.get('title', '')}"]
            if lec:
                parts.append(f"LECTURE: {lec.get('title', '')}")
                objectives = lec.get("learning_objectives") or lec.get("objectives") or []
                if objectives:
                    parts.append("OBJECTIVES: " + "; ".join(str(o) for o in objectives))
            return "\n".join(parts)

        queue = GenerationQueue(plan=plan, llm_call=llm_call, context_for=context_for)

        def queue_progress(p):
            if progress_callback:
                progress_callback(f"[{p.completed}/{p.total}] {p.current_task}")

        results = queue.execute(progress_callback=queue_progress)
        stored = self._store_plan_outputs(course, results, base_id)

        save_llm_generated(
            json.dumps({**queue.summary(), "stored": stored}, indent=2),
            "plan_generation",
        )
        if queue.success_count:
            add_xp(200, f"Plan-generated {course.get('title', '?')}", "plan_gen")

        if progress_callback:
            progress_callback(
                f"Done! {queue.success_count} succeeded, {queue.failure_count} failed."
            )

        return self._wrap(
            json.dumps(queue.summary(), indent=2),
            cfg.provider,
            expect_json=True,
        )
