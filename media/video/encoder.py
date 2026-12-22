"""Encoder — final rendering, batch export, timeline support."""
from __future__ import annotations

import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from core.database import get_setting, unlock_achievement, add_xp
from core.logger import log_render, log_error
from core.tts_config import get_tts_settings
from media.output_paths import (
    get_full_video_path,
    get_scene_video_path,
    get_video_cache_dir,
    write_render_metadata,
)

CACHE_DIR = get_video_cache_dir()


def _slug(text: str) -> str:
    text = text.lower().strip()
    text = re.sub(r"[^a-z0-9]+", "_", text)
    return re.sub(r"_+", "_", text).strip("_")


def _with_ids(lecture_data: dict) -> dict:
    """Lecture data as stored has no course/module ids: renders started by tools and pipelines went to
    unknown_course/unknown_module, where Lecture Studio never looks. Fill them from the database."""
    data = dict(lecture_data)

    def _fill(d: dict, k: str, v) -> None:
        if not d.get(k) and v:
            d[k] = v
    lid = data.get("lecture_id") or data.get("id")
    if not lid or (data.get("course_id") and data.get("module_id") and data.get("module_title")):
        return data
    try:
        from core.database import get_course, get_lecture, tx
        row = get_lecture(lid)
        if not row:
            return data
        _fill(data, "lecture_id", lid)
        _fill(data, "title", row.get("title"))
        _fill(data, "course_id", row.get("course_id"))
        _fill(data, "module_id", row.get("module_id"))
        course = get_course(row.get("course_id")) or {}
        _fill(data, "course_title", course.get("title", ""))
        with tx() as con:
            m = con.execute("SELECT title FROM modules WHERE id=?", (row.get("module_id"),)).fetchone()
        if m:
            _fill(data, "module_title", m["title"])
    except Exception:
        pass
    return data


def render_lecture(lecture_data: dict, output_dir: Path, chunk_by_scene: bool = False,
                   fps: int | None = None, width: int | None = None, height: int | None = None,
                   suffix: str = "", output_mode: str = "full") -> list[Path]:
    """Render a lecture to one (or more) MP4 files."""
    from media.captions import write_files
    from media.video.scene_builder import assemble, build_scene, load_vfx_config, scenes_from_text

    lecture_data = _with_ids(lecture_data)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    _render_t0 = time.time()
    lid = lecture_data.get("lecture_id", lecture_data.get("id", "lec"))
    temp_dir = CACHE_DIR / f"{lid}_{_slug(lecture_data.get('title', 'lecture'))}"
    temp_dir.mkdir(parents=True, exist_ok=True)

    tts_settings = get_tts_settings()
    scenes = lecture_data.get("video_recipe", {}).get("scene_blocks", [])

    if not scenes:  # no video script: the lecture's own text becomes the scenes
        scenes = scenes_from_text(lecture_data)

    # ── Try to get AI-generated background for scenes with visual_prompt ─────
    bg_images: dict[str, "Image.Image | None"] = {}
    try:
        from media.video.scene_builder import load_vfx_config as _load_vfx
        _vfx_cfg = _load_vfx()
        _ai_bg_enabled = _vfx_cfg.get("ai_backgrounds", True)
    except Exception:
        _ai_bg_enabled = True

    if _ai_bg_enabled:
        try:
            from media.diffusion.free_tier_cycler import generate_image_with_fallback
            gen_count = 0
            _preferred_prov = (
                os.environ.get("GFU_IMAGE_PROVIDER", "")
                or _vfx_cfg.get("preferred_image_provider", "")
                or get_setting("image_provider", "Auto (priority order)")
            ) if _ai_bg_enabled else ""
            # Build context prefix so diffusion images match the lecture subject
            _ctx_title = lecture_data.get("title", "")
            _ctx_course = lecture_data.get("course_title", "")
            _ctx_prefix = ""
            if _ctx_course and _ctx_title:
                _ctx_prefix = f"{_ctx_course}: {_ctx_title} — "
            elif _ctx_title:
                _ctx_prefix = f"{_ctx_title} — "
            for i, scene in enumerate(scenes):
                visual = scene.get("visual_prompt", "")
                bid = scene.get("block_id", "?")
                layout = str((scene.get("on_screen") or {}).get("layout") or "")
                if visual and "title card" not in visual.lower() and layout not in ("code", "compare", "flow"):
                    try:
                        img_path, prov_name = generate_image_with_fallback(
                            _ctx_prefix + visual, 960, 540,
                            course_id=lecture_data.get("course_id", ""),
                            lecture_id=lid,
                            preferred_provider=_preferred_prov if _preferred_prov != "Auto (priority order)" else "",
                        )
                        if img_path and img_path.exists():
                            from PIL import Image
                            bg_images[bid] = Image.open(img_path).convert("RGB")
                            gen_count += 1
                            log_render(lid, "img_gen_ok", scene=bid, provider=prov_name)
                        else:
                            log_render(lid, "img_gen_miss", scene=bid,
                                       reason="all_providers_returned_none")
                    except Exception as img_err:
                        log_error(f"Image gen failed for scene {bid}: {img_err}",
                                  category="diffusion", error_id="IMG_GEN_FAIL")
            log_render(lid, "img_gen_done", generated=gen_count, total=len(scenes))
        except ImportError:
            log_render(lid, "img_gen_skip", reason="diffusion_not_installed")
    else:
        log_render(lid, "img_gen_skip", reason="ai_backgrounds_disabled")

    vfx = load_vfx_config()
    actual_fps = int(fps or get_setting("video_fps", "24"))
    failed_scenes: list[str] = []

    def _one(job: tuple[int, dict]):
        i, scene = job
        bid = str(scene.get("block_id", "?"))
        for attempt in range(2):
            try:
                return build_scene(lecture_data, scene, temp_dir, tts_settings, output_mode=output_mode, bg_image=bg_images.get(bid),
                                   scene_index=i, total_scenes=len(scenes), width=width, height=height, vfx=vfx)
            except Exception as e:
                log_error(f"Scene {bid} {'attempt 1 failed' if attempt == 0 else 'failed after retry'}: {e}",
                          category="render", error_id="SCENE_RETRY" if attempt == 0 else "SCENE_FAIL")
        failed_scenes.append(bid)
        return None

    # speech is made for several scenes at once: it is a wait for the voice service, not work for this computer
    with ThreadPoolExecutor(max_workers=4) as pool:
        built = [b for b in pool.map(_one, enumerate(scenes)) if b is not None]

    if not built:
        log_error(f"No valid clips for {lid} — nothing to render",
                  category="render", error_id="NO_CLIPS")
        # an empty result used to be reported as a success by every caller (or crash them on outs[0])
        raise RuntimeError(f"no scene of lecture {lid} could be rendered ({len(failed_scenes)} failed); see logs/university.log")

    outputs: list[Path] = []
    # slides are flat colour with fine text: a quality target instead of a bitrate, and colours every player shows right
    from media.hw_detect import CPU, best_encoder

    def _write(clip, out: Path) -> str:
        """The graphics card's encoder when it works; the processor's when the card refuses (busy, too many videos at once)."""
        for codec, params in dict.fromkeys((c, tuple(p)) for c, p in (best_encoder(), CPU)):
            try:
                clip.write_videofile(str(out), fps=actual_fps, temp_audiofile=str(temp_dir / f"{out.stem}_TEMP_audio.m4a"), codec=codec, ffmpeg_params=list(params),
                                     audio_codec="aac", audio_bitrate="160k", verbose=False, logger=None, threads=os.cpu_count() or 4)
                return codec
            except (OSError, ValueError) as e:
                if codec == CPU[0]:
                    raise
                log_error(f"{lid}: {codec} did not work ({str(e)[:160]}); using the processor", category="render", error_id="GPU_ENCODER")
        return ""
    encoder = CPU[0]
    if chunk_by_scene:
        for scene in built:
            out = get_scene_video_path(lecture_data, scene.block_id, output_dir, suffix=suffix)
            out.parent.mkdir(parents=True, exist_ok=True)
            clip = scene.clip(actual_fps)
            encoder = _write(clip, out)
            clip.close()
            if scene.cues:
                write_files(out, scene.cues)
            outputs.append(out)
    else:
        final, all_cues, chapters = assemble(built, actual_fps, bool(vfx.get("transitions", True)))
        out = get_full_video_path(lecture_data, output_dir, suffix=suffix)
        out.parent.mkdir(parents=True, exist_ok=True)
        encoder = _write(final, out)
        final.close()
        if all_cues:
            write_files(out, all_cues, chapters)
        try:  # the picture shown before the video plays
            built[0].slide.stage(99).save(out.with_suffix(".jpg"), quality=88)
        except OSError:
            pass
        outputs.append(out)
    for scene in built:
        try:
            scene.audio.close()
        except Exception:
            pass
    if failed_scenes:
        log_error(f"{lid}: rendered without scene(s) {', '.join(failed_scenes)}", category="render", error_id="SCENES_MISSING")

    unlock_achievement("video_render")
    add_xp(100, f"Rendered lecture {lid}", "video")
    log_render(lid, "completed", duration_s=time.time() - _render_t0, scenes=len(scenes))
    write_render_metadata(lecture_data, outputs, output_dir, chunk_by_scene=chunk_by_scene, suffix=suffix, output_mode=output_mode,
                          voiced=all(b.voiced for b in built), scenes=len(built), missing_scenes=failed_scenes, encoder=encoder)
    return outputs


def batch_render_all(output_dir: Path, progress_callback: Callable | None = None) -> dict:
    """Render every lecture in the database as full MP4s."""
    from core.database import get_all_courses, get_modules, get_lectures

    all_outputs: list[Path] = []
    jobs: list[dict] = []
    errors: list[str] = []
    t0 = time.time()

    for course in get_all_courses():
        for module in get_modules(course["id"]):
            for lec in get_lectures(module["id"]):
                try:
                    data = json.loads(lec["data"]) if lec.get("data") else {}
                    data.setdefault("lecture_id", lec["id"])
                    data.setdefault("title", lec["title"])
                    jobs.append(data)
                except Exception:
                    pass

    total = len(jobs)
    for i, lec_data in enumerate(jobs):
        try:
            outs = render_lecture(lec_data, output_dir)
            all_outputs.extend(outs)
        except Exception as e:
            err_msg = f"{lec_data.get('lecture_id', '?')}: {e}"
            errors.append(err_msg)
            log_error(f"Batch render failed: {err_msg}",
                      category="render", error_id="BATCH_RENDER_FAIL")
        if progress_callback:
            progress_callback(i + 1, total)

    if len(all_outputs) >= 5:
        unlock_achievement("batch_render")

    elapsed = time.time() - t0
    log_render("batch", "completed", duration_s=elapsed,
               total=total, succeeded=len(all_outputs), failed=len(errors))

    return {
        "outputs": all_outputs,
        "total": total,
        "succeeded": len(all_outputs),
        "failed": len(errors),
        "errors": errors,
        "elapsed_s": round(elapsed, 2),
    }


def reorder_and_render(lecture_data: dict, scene_order: list[str],
                       duration_overrides: dict[str, int],
                       output_dir: Path) -> Path:
    """Re-render a lecture with scenes in a custom order and optional duration overrides."""
    original_scenes = {s["block_id"]: s for s in lecture_data.get("video_recipe", {}).get("scene_blocks", [])}
    reordered = []
    for bid in scene_order:
        if bid in original_scenes:
            scene = original_scenes[bid].copy()
            if bid in duration_overrides:
                scene["duration_s"] = duration_overrides[bid]
            reordered.append(scene)

    modified = {**lecture_data}
    modified.setdefault("video_recipe", {})["scene_blocks"] = reordered
    return render_lecture(modified, output_dir, chunk_by_scene=False)[0]
