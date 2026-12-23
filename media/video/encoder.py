"""From a lecture to its video: voice, slides, scenes on all processor cores, sound, and the finished files.

The scenes are drawn and encoded by programs of their own (segment.py), as many at once as the processor and the memory
allow, and then joined without encoding again. Voices and finished scenes are kept, so rendering a lecture again after a
change costs only what changed.

    render_lecture(data, folder)                        the video
    render_lecture(data, folder, quality="draft")       a small, quick one to check it; no voice is asked for
    storyboard(data, file)                              every slide on one page, in a second or two
"""
from __future__ import annotations

import hashlib
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from core.database import get_setting, unlock_achievement, add_xp
from core.logger import log_render, log_error
from core.tts_config import get_tts_settings
from media.captions import Cue, write_files
from media.output_paths import (
    get_full_video_path,
    get_scene_video_path,
    get_video_cache_dir,
    write_render_metadata,
)
from media.video import segment

ROOT = Path(__file__).resolve().parents[2]
VERSION = "2"      # part of every kept scene's name: raise it when the drawing changes
KEEP_DAYS = 14
PIECE_S = 10        # a scene longer than this is encoded in pieces, so a long one uses all cores too
Progress = Callable[[float, str], None]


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


# ─── The work, on all cores ───────────────────────────────────────────────────

def _encoder(draft: bool = False) -> tuple[str, list[str]]:
    """(name, ffmpeg options). Slides are flat colour with fine text: a quality target, not a bitrate."""
    from media.hw_detect import best_encoder
    cpu = ("libx264", ["-c:v", "libx264", "-preset", "ultrafast" if draft else "veryfast", "-crf", "28" if draft else "21",
                       *([] if draft else ["-tune", "animation"]),  # a tenth of the size of "stillimage", as sharp
                       "-threads", "2"])  # many encoders side by side: with threads for every core each, they were three times slower
    if draft or os.environ.get("GFU_ENCODER", "").lower() == "cpu" or (os.cpu_count() or 4) >= 24:
        return cpu  # many cores encode slides faster than the card, which takes only a few videos at a time
    codec, args = best_encoder()
    if codec == "libx264":
        return cpu
    return codec, ["-c:v", codec, *[x for x in args if x not in ("-movflags", "+faststart", "-pix_fmt", "yuv420p")]]


def _workers(n: int, W: int, H: int, codec: str) -> int:
    """How many scenes at once: what the processor and the free memory carry, and what a graphics card accepts."""
    cores = os.cpu_count() or 4
    fit = max(1, (cores - 1) // 3)  # one draws, two encode
    try:
        import psutil
        fit = min(fit, int(psutil.virtual_memory().available / 1e9 * 0.6 / (0.22 + W * H * 1.6e-7)))
    except Exception:
        fit = min(fit, 4)
    if codec != "libx264":
        fit = min(fit, 3)
    return max(1, min(n, fit, int(os.environ.get("GFU_RENDER_WORKERS") or 99)))


def _start_worker() -> subprocess.Popen:
    # lower priority: the computer stays usable while a course is rendered
    flags = {"creationflags": 0x08000000 | 0x00004000} if os.name == "nt" else {}
    return subprocess.Popen([sys.executable, "-m", "media.video.segment"], cwd=str(ROOT), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            text=True, encoding="utf-8", bufsize=1, **flags)


def _ask(pr: subprocess.Popen, name: Path) -> dict:
    try:
        pr.stdin.write(str(name) + "\n")
        pr.stdin.flush()
        return json.loads(pr.stdout.readline() or "{}")
    except (OSError, ValueError):
        return {}


def _run(jobs: list[dict], workers: int, temp: Path, done: Callable[[dict, dict], None]) -> list[dict]:
    """Every job done, by programs of their own; in this one if they cannot be started."""
    todo: queue.Queue = queue.Queue()
    for i, j in sorted(enumerate(jobs), key=lambda x: -x[1]["frames"]):  # the longest first, so none is left alone at the end
        f = temp / f"job_{i}.json"
        f.write_text(json.dumps(j), encoding="utf-8")
        todo.put((f, j))
    results: list[dict] = []
    lock = threading.Lock()

    def drive() -> None:
        pr: subprocess.Popen | None = None
        while True:
            try:
                f, j = todo.get_nowait()
            except queue.Empty:
                break
            res: dict = {}
            for _ in range(2):
                try:
                    if pr is None or pr.poll() is not None:
                        pr = _start_worker()
                    res = _ask(pr, f)
                except OSError:
                    res = {}
                if res.get("ok"):
                    break
                if not res and pr is not None:  # the worker is gone: a new one tries once more
                    pr.kill()
                    pr = None
            if not res:
                try:
                    res = segment.encode(j)
                except Exception as e:  # noqa: BLE001 - reported with the scene
                    res = {"ok": False, "error": f"{type(e).__name__}: {e}"[:300]}
            with lock:
                results.append(res)
                done(j, res)
        if pr is not None:
            try:
                pr.stdin.close()
                pr.wait(10)
            except (OSError, subprocess.TimeoutExpired):
                pr.kill()
    threads = [threading.Thread(target=drive, daemon=True) for _ in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


def _ffmpeg(*args: str, data: bytes = b"") -> None:
    r = subprocess.run([segment.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", *args], capture_output=True, input=data, timeout=1800, **segment.quiet())
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "replace").strip()[-400:] or f"ffmpeg ended with {r.returncode}")


def _finish(parts: list[Path], sound: Path, out: Path, fps: int, temp: Path) -> None:
    """Pieces one after the other, with the sound, as a file that starts playing before it is loaded."""
    whole = temp / f"{out.stem}.h264"
    with open(whole, "wb") as f:
        for p in parts:
            with open(p, "rb") as g:
                shutil.copyfileobj(g, f, 1 << 20)
    done = out.with_name(out.stem + ".part.mp4")
    _ffmpeg("-f", "h264", "-framerate", str(fps), "-i", str(whole), "-i", str(sound), "-map", "0:v", "-map", "1:a", "-c", "copy", "-movflags", "+faststart", str(done))
    os.replace(done, out)


def _sound(data, path: Path) -> Path:
    _ffmpeg("-f", "s16le", "-ac", "2", "-ar", "44100", "-i", "-", "-c:a", "aac", "-aac_coder", "fast", "-b:a", "160k", str(path), data=data.tobytes())
    return path


def _tidy_cache(folder: Path) -> None:
    """Voices and scenes this module kept and nobody used for two weeks are removed."""
    old = time.time() - KEEP_DAYS * 86400
    for sub, ends in (("_voice", (".mp3", ".json", ".part")), ("_scenes", (".h264", ".part"))):
        for f in (folder / sub).glob("*"):
            try:
                if f.is_file() and f.suffix in ends and f.stat().st_mtime < old:
                    f.unlink()
            except OSError:
                pass


# ─── A lecture ────────────────────────────────────────────────────────────────

def _size(quality: str, width: int | None, height: int | None, fps: int | None) -> tuple[int, int, int]:
    w, h, f = (640, 360, 12) if quality == "draft" else (get_setting("video_width", "1280"), get_setting("video_height", "720"), get_setting("video_fps", "24"))
    return int(width or w) // 2 * 2, int(height or h) // 2 * 2, int(float(fps or f))


def _scenes(lecture: dict, fps: int, output_mode: str, vfx: dict, make_voice: bool, say: Progress) -> tuple[list, list[str]]:
    from media.tts_providers import voices_at_once
    from media.video.scene_builder import build_scene, scenes_from_text
    blocks = [dict(s) for s in (lecture.get("video_recipe") or {}).get("scene_blocks") or [] if isinstance(s, dict)] or scenes_from_text(lecture)
    if vfx.get("ai_backgrounds", True):
        from media.pictures import add_pictures
        add_pictures(blocks, lecture, search=make_voice)
    tts, failed, n = get_tts_settings(), [], [0]

    def one(job: tuple[int, dict]):
        i, b = job
        try:
            return build_scene(lecture, b, tts, i, len(blocks), fps, output_mode, vfx, make_voice)
        except Exception as e:  # noqa: BLE001 - one bad scene must not cost the others
            log_error(f"Scene {b.get('block_id', i)} failed: {type(e).__name__}: {e}", category="render", error_id="SCENE_FAIL")
            failed.append(str(b.get("block_id", i)))
        finally:
            n[0] += 1
            say(0.25 * n[0] / len(blocks), f"voice {n[0]} of {len(blocks)}")
        return None
    with ThreadPoolExecutor(max_workers=voices_at_once()) as pool:
        return [s for s in pool.map(one, enumerate(blocks)) if s is not None], failed


def render_lecture(lecture_data: dict, output_dir: Path, chunk_by_scene: bool = False,
                   fps: int | None = None, width: int | None = None, height: int | None = None,
                   suffix: str = "", output_mode: str = "full", quality: str = "", progress: Progress | None = None) -> list[Path]:
    """Render a lecture to one (or, by scene, more) MP4 files. progress(part from 0 to 1, what is happening)."""
    from media.video.scene_builder import load_vfx_config, soundtrack
    t0 = time.time()
    say: Progress = progress or (lambda x, t: None)
    data, output_dir = _with_ids(lecture_data), Path(output_dir)
    lid = str(data.get("lecture_id", data.get("id", "lec")))
    draft = quality == "draft"
    suffix = suffix or ("_draft" if draft else "")
    W, H, fps = _size(quality, width, height, fps)
    vfx, binaural = load_vfx_config(), str(get_tts_settings().get("binaural") or "none")
    say(0.0, "voice")
    scenes, failed = _scenes(data, fps, output_mode, vfx, not draft, say)
    if not scenes:
        log_error(f"No valid clips for {lid} - nothing to render", category="render", error_id="NO_CLIPS")
        raise RuntimeError(f"no scene of lecture {lid} could be rendered ({len(failed)} failed); see logs/university.log")
    t_voice = time.time() - t0
    cache = get_video_cache_dir()
    kept = cache / "_scenes"
    kept.mkdir(parents=True, exist_ok=True)
    starts, at = [], 0.0
    for s in scenes:
        starts.append(at)
        at += s.duration
    fade = bool(vfx.get("transitions", True)) and not chunk_by_scene
    outputs: list[Path] = []
    with tempfile.TemporaryDirectory(prefix="gfu_render_", ignore_cleanup_errors=True) as work:
        temp = Path(work)
        with ThreadPoolExecutor(max_workers=2) as pool:
            music = bool(vfx.get("music", True))
            waiting = [pool.submit(lambda g=g, i=i: _sound(soundtrack(g, binaural, output_mode, music), temp / f"sound_{i}.m4a"))
                       for i, g in enumerate([[s] for s in scenes] if chunk_by_scene else [scenes])]
            codec, options = _encoder(draft)
            for _ in range(2):
                jobs = []
                for i, s in enumerate(scenes):
                    whole = s.job(W, H, options, *((0.0, 0.0) if chunk_by_scene else (starts[i], at)), prev=scenes[i - 1] if fade and i else None)
                    k = max(1, round(s.frames / (PIECE_S * fps)))
                    cuts = [s.frames * q // k for q in range(k + 1)]
                    for a, b in zip(cuts, cuts[1:]):
                        j = {**whole, "first": a, "frames": b - a, "scene": i}
                        j["out"] = str(kept / (hashlib.sha1((VERSION + json.dumps(j, sort_keys=True)).encode()).hexdigest()[:28] + ".h264"))
                        jobs.append(j)
                new = list({j["out"]: j for j in jobs if not Path(j["out"]).is_file()}.values())
                total, count = sum(j["frames"] for j in new) or 1, [0, 0]

                def done(j: dict, _r: dict) -> None:
                    count[0] += j["frames"]
                    count[1] += 1
                    say(0.25 + 0.7 * count[0] / total, f"pictures: piece {count[1]} of {len(new)}")
                workers = _workers(len(new), W, H, codec) if new else 0
                bad = [str(r.get("error")) for r in _run(new, workers, temp, done) if not r.get("ok")] if new else []
                if not bad or codec == "libx264":
                    break
                log_error(f"{lid}: {codec} did not work ({bad[0][:160]}); using the processor", category="render", error_id="GPU_ENCODER")
                os.environ["GFU_ENCODER"] = "cpu"
                codec, options = _encoder(draft)
            if bad:  # joined without them, sound and picture would drift apart
                raise RuntimeError(f"{len(bad)} of {len(jobs)} pieces could not be encoded: {bad[0]}")
            for j in jobs:
                os.utime(j["out"])  # used today: kept for another two weeks
            say(0.96, "putting it together")
            sounds = [f.result() for f in waiting]
        if chunk_by_scene:
            for i, (s, snd) in enumerate(zip(scenes, sounds)):
                out = get_scene_video_path(data, s.block_id, output_dir, suffix=suffix)
                out.parent.mkdir(parents=True, exist_ok=True)
                _finish([Path(j["out"]) for j in jobs if j["scene"] == i], snd, out, fps, temp)
                if s.cues:
                    write_files(out, s.cues)
                outputs.append(out)
        else:
            out = get_full_video_path(data, output_dir, suffix=suffix)
            out.parent.mkdir(parents=True, exist_ok=True)
            _finish([Path(j["out"]) for j in jobs], sounds[0], out, fps, temp)
            all_cues = [Cue(c.start + a, c.end + a, c.words, c.split) for s, a in zip(scenes, starts) for c in s.cues]
            if all_cues:
                write_files(out, all_cues, [(a, s.spec["heading"]) for s, a in zip(scenes, starts)])
            try:  # the picture shown before the video plays
                segment.Pictures({**jobs[0], "prev": None}).slide.stage(99).save(out.with_suffix(".jpg"), quality=88)
            except OSError:
                pass
            outputs.append(out)
    _tidy_cache(cache)
    if failed:
        log_error(f"{lid}: rendered without scene(s) {', '.join(failed)}", category="render", error_id="SCENES_MISSING")
    took = time.time() - t0
    if not draft:
        unlock_achievement("video_render")
        add_xp(100, f"Rendered lecture {lid}", "video")
    log_render(lid, "completed", duration_s=took, scenes=len(scenes), video_s=round(at, 1), voice_s=round(t_voice, 1), drawn=len(new), workers=workers, encoder=codec)
    write_render_metadata(data, outputs, output_dir, chunk_by_scene=chunk_by_scene, suffix=suffix, output_mode=output_mode, voiced=all(s.voiced for s in scenes), scenes=len(scenes), missing_scenes=failed,
                          encoder=codec, workers=workers, seconds=round(took, 1), voice_seconds=round(t_voice, 1), video_seconds=round(at, 1), size=[W, H], fps=fps)
    say(1.0, f"done in {took:.0f} s")
    return outputs


def storyboard(lecture_data: dict, out: Path) -> Path:
    """Every slide with its caption on one page: what a lecture will look like, without rendering it."""
    from media.video.scene_builder import load_vfx_config
    scenes, _ = _scenes(_with_ids(lecture_data), 12, "full", load_vfx_config(), False, lambda x, t: None)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    segment.sheet([s.job(960, 540, []) for s in scenes]).save(out)
    return out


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
            all_outputs.extend(render_lecture(lec_data, output_dir))
        except Exception as e:
            err_msg = f"{lec_data.get('lecture_id', '?')}: {e}"
            errors.append(err_msg)
            log_error(f"Batch render failed: {err_msg}", category="render", error_id="BATCH_RENDER_FAIL")
        if progress_callback:
            progress_callback(i + 1, total)

    if len(all_outputs) >= 5:
        unlock_achievement("batch_render")
    elapsed = time.time() - t0
    log_render("batch", "completed", duration_s=elapsed, total=total, succeeded=len(all_outputs), failed=len(errors))
    return {"outputs": all_outputs, "total": total, "succeeded": len(all_outputs), "failed": len(errors), "errors": errors, "elapsed_s": round(elapsed, 2)}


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
                scene["duration_override_s"] = duration_overrides[bid]
            reordered.append(scene)
    return render_lecture({**lecture_data, "video_recipe": {**(lecture_data.get("video_recipe") or {}), "scene_blocks": reordered}}, output_dir)[0]
