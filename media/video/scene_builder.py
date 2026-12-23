"""One scene as data: what is said, when each word is spoken, what the slide shows; and the sound of the whole lecture.

Drawing and encoding are in segment.py, the order of work in encoder.py. A voice recording is kept under a name made from
its words and voice, so rendering again after a change of the slides asks the voice service for nothing.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from core.database import get_setting
from core.logger import log_error
from media.audio_engine import BINAURAL_PRESETS, SAMPLE_RATE, synth_tts
from media.captions import Cue, cues, timing_file, word_times
from media.output_paths import get_video_cache_dir
from media.video.segment import ffmpeg_exe, quiet
from media.video.look import on_screen

TAIL = 0.7        # quiet after the last word of a scene


# ─── Settings ─────────────────────────────────────────────────────────────────

def load_vfx_config() -> dict:
    """Video options from the settings.

    captions: "burned" (drawn on the video), "file" (only the .vtt/.srt next to it) or "off".
    ai_backgrounds: look for pictures for scenes that ask for one (the name is from when they were backgrounds)."""
    defaults = {"transitions": True, "captions": "burned", "ai_backgrounds": True, "watermark": True, "music": True}
    raw = get_setting("vfx_config", "")
    if raw:
        try:
            defaults.update(json.loads(raw))
        except (json.JSONDecodeError, ValueError):
            pass
    return defaults


# ─── Narration ────────────────────────────────────────────────────────────────

def _sanitize_for_tts(text: str) -> str:
    """Plain spoken text: Markdown, code fences and tags are not read aloud."""
    text = re.sub(r"```[\s\S]*?```", " ", str(text or ""))
    text = re.sub(r"^#{1,6}\s*", "", text, flags=re.MULTILINE)
    text = re.sub(r"\*{1,3}([^*]+)\*{1,3}", r"\1", text)
    text = re.sub(r"(?<!\w)_{1,3}([^_]+)_{1,3}(?!\w)", r"\1", text)  # emphasis, not snake_case names
    text = re.sub(r"!?\[([^\]]*)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"(?<![\w\])])\s*\[\d+\]", "", text)  # source markers like "true [2]"; names[0] stays
    text = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"</?[a-zA-Z][^>]*>", "", text)
    text = re.sub(r"\s+([.,;:!?])", r"\1", re.sub(r"\s+", " ", text))
    return text.strip()


def narration_of(scene: dict) -> str:
    """What is said: exactly what the scene says. (It used to be padded to a length with sentences that taught nothing.)"""
    return _sanitize_for_tts(scene.get("narration_prompt") or scene.get("narration") or "")


def scenes_from_text(lecture: dict, max_scenes: int = 12) -> list[dict]:
    """A lecture without a video script: one scene per section of its written text, else its objectives and terms."""
    text = ""
    src = lecture.get("seed_file")
    if src and Path(str(src)).is_file():
        text = Path(str(src)).read_text(encoding="utf-8", errors="replace")
    if not text and lecture.get("text"):
        text = str(lecture["text"])
    if not text:
        parts = []
        for s in lecture.get("generated_sections") or []:
            if isinstance(s, dict):
                body = s.get("content") or s.get("text") or s.get("content_sections") or ""
                parts.append(f"## {s.get('title', '')}\n{body if isinstance(body, str) else json.dumps(body)}")
        text = "\n\n".join(parts)
    scenes: list[dict] = []
    for block in re.split(r"(?m)^#{1,3}\s+", text)[: max_scenes + 1]:
        head, _, body = block.partition("\n")
        code = re.search(r"```\w*\n([\s\S]*?)```", body)
        said = _sanitize_for_tts(body)
        sentences, words = [], 0
        for s in re.split(r"(?<=[.!?])\s+", said):
            if words > 130:
                break
            sentences.append(s)
            words += len(s.split())
        if words < 12:
            continue
        scene = {"block_id": chr(65 + len(scenes)), "narration_prompt": " ".join(sentences), "visual_prompt": head.strip()}
        if code and len(code.group(1).splitlines()) <= 18:
            scene["on_screen"] = {"layout": "code", "heading": head.strip(), "code": code.group(1)}
        scenes.append(scene)
    if scenes:
        return scenes[:max_scenes]
    title = lecture.get("title", "this topic")
    goals = [str(o).rstrip(".") for o in lecture.get("learning_objectives") or []][:4]
    terms = [str(t) for t in lecture.get("core_terms") or []][:6]
    said = f"{title}." + (" In this lecture you will learn to " + "; ".join(g[:1].lower() + g[1:] for g in goals) + "." if goals else "") + \
        (" The key terms are " + ", ".join(terms) + "." if terms else "")
    return [{"block_id": "A", "narration_prompt": said, "visual_prompt": title}]


# ─── Voice ────────────────────────────────────────────────────────────────────

def pcm(path: Path) -> np.ndarray:
    """A sound file as stereo samples; empty when it cannot be read."""
    r = subprocess.run([ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-i", str(path), "-f", "s16le", "-ac", "2", "-ar", str(SAMPLE_RATE), "-"],
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=120, **quiet())
    return np.frombuffer(r.stdout[:len(r.stdout) // 4 * 4], np.int16).reshape(-1, 2)


def speak(text: str, tts: dict, make: bool = True) -> tuple[Path | None, np.ndarray]:
    """The recording of a text and its samples. With make=False only a recording that is already there."""
    voice = [str(tts.get(k, "")) for k in ("voice_id", "rate_str", "pitch_str")]
    name = hashlib.sha1("|".join([text, *voice, str(get_setting("tts_engine", ""))]).encode()).hexdigest()[:24]
    path = get_video_cache_dir() / "_voice" / f"{name}.mp3"
    path.parent.mkdir(parents=True, exist_ok=True)
    # a voice that reports its words is the good one; what a fallback engine made while it was away is not kept for long
    if path.is_file() and path.stat().st_size > 1024 and (timing_file(path).is_file() or time.time() - path.stat().st_mtime < 3600):
        for f in (path, timing_file(path)):
            if f.is_file() and timing_file(path).is_file():
                os.utime(f)
        return path, pcm(path)
    if not make:
        return None, np.zeros((0, 2), np.int16)
    work = path.with_name(f"{name}.{os.getpid()}.part.mp3")
    try:
        synth_tts(text, work, voice_id=voice[0], rate=voice[1], pitch=voice[2])
        if timing_file(work).is_file():
            os.replace(timing_file(work), timing_file(path))
        os.replace(work, path)
    finally:
        for f in (work, timing_file(work)):
            f.unlink(missing_ok=True)
    return path, pcm(path)


# ─── One scene ────────────────────────────────────────────────────────────────

@dataclass
class Scene:
    block_id: str
    frames: int
    fps: int
    spec: dict
    index: int
    total: int
    words: list
    cues: list[Cue]
    speech: np.ndarray
    voiced: bool
    image: str = ""
    lecture: dict = field(default_factory=dict)
    brand: str = ""
    burn: bool = True

    @property
    def duration(self) -> float:
        return self.frames / self.fps

    def look(self) -> dict:
        """What is needed to draw its slide."""
        return {"spec": self.spec, "lecture": self.lecture, "index": self.index, "total": self.total, "image": self.image, "brand": self.brand}

    def job(self, W: int, H: int, encoder: list[str], start: float = 0.0, full: float = 0.0, prev: "Scene | None" = None) -> dict:
        w = lambda x: [x.text, round(x.start, 3), round(x.end, 3)]  # noqa: E731
        return {**self.look(), "block_id": self.block_id, "W": W, "H": H, "fps": self.fps, "frames": self.frames, "dur": self.duration, "burn": self.burn,
                "start": round(start, 4), "full": round(full or self.duration, 4), "words": [w(x) for x in self.words],
                "cues": [[round(c.start, 3), round(c.end, 3), [w(x) for x in c.words], c.split] for c in self.cues],
                "prev": prev.look() if prev else None, "encoder": encoder}


def build_scene(lecture: dict, scene: dict, tts_settings: dict, index: int = 0, total: int = 1, fps: int = 24, output_mode: str = "full", vfx: dict | None = None,
                make_voice: bool = True) -> Scene:
    vfx = vfx or load_vfx_config()
    bid, said = str(scene.get("block_id", "A")), narration_of(scene)
    path, sound = None, np.zeros((0, 2), np.int16)
    if said and output_mode != "music_only":
        try:
            path, sound = speak(said, tts_settings, make_voice)
        except Exception as e:  # noqa: BLE001 - no voice is no reason to lose the scene: its captions carry the words
            log_error(f"TTS failed for scene {bid}: {e}", category="tts", error_id="TTS_FAIL")
    voiced = len(sound) >= 0.8 * SAMPLE_RATE
    spoken = len(sound) / SAMPLE_RATE if voiced else max(4.0, len(said.split()) / 2.5)
    # a scene lasts as long as what is said in it; a length set by hand in the Timeline Editor can only make it longer
    n = math.ceil(max(spoken + TAIL, float(scene.get("duration_override_s") or 0)) * fps)
    words = word_times(said, path if voiced else None, spoken)
    mode = str(vfx.get("captions", "burned"))
    small = {k: str(lecture.get(k) or "") for k in ("title", "module_title", "course_title")}
    return Scene(bid, n, fps, on_screen(lecture, scene, said, index, total), index, total, words, cues(words, n / fps) if mode != "off" else [], sound if voiced else sound[:0], voiced,
                 str(scene.get("image_file") or ""), small, "The God Factory University" if vfx.get("watermark", True) else "", mode == "burned")


# ─── The sound of a lecture ───────────────────────────────────────────────────

def _loop(parts: list[tuple[float, float]], seconds: int, waves: tuple[tuple[float, float], ...] = ()) -> np.ndarray:
    """Tones as a piece that repeats without a seam: every frequency fits a whole number of times."""
    t = np.arange(seconds * SAMPLE_RATE, dtype=np.float64) / SAMPLE_RATE
    out = sum(a * np.sin(2 * np.pi * f * t) for f, a in parts)
    for f, depth in waves:
        out *= 1 - depth + depth * np.sin(2 * np.pi * f * t)
    return out.astype(np.float32)


def soundtrack(scenes: list[Scene], binaural: str = "none", output_mode: str = "full", music: bool = True) -> np.ndarray:
    """Speech of all scenes with the quiet pad and the optional binaural layer under it, as one piece of sound."""
    n = round(sum(s.duration for s in scenes) * SAMPLE_RATE)
    out = np.zeros((n, 2), np.float32)
    fade = min(4 * SAMPLE_RATE, n // 4)
    edge = np.ones(n, np.float32)
    if fade:
        edge[:fade], edge[-fade:] = np.linspace(0, 1, fade), np.linspace(1, 0, fade)
    if output_mode in ("full", "music_only") and (music or output_mode == "music_only"):
        pad = _loop([(220, 0.10), (275, 0.05), (330, 0.033), (440, 0.025)], 50, ((0.08, 0.15), (0.3, 0.04))) * (0.30 * 32767)
        out += (np.resize(pad, n) * edge)[:, None]
        p = BINAURAL_PRESETS.get(binaural) or {}
        if p.get("base"):
            for ear, f in enumerate((p["base"], p["base"] + p["beat"])):
                out[:, ear] += np.resize(_loop([(f, 0.12), (2 * f, 0.036)], 10) * (0.18 * 32767), n) * edge
    if output_mode in ("full", "narration_only"):
        at = 0.0
        for s in scenes:
            i = round(at * SAMPLE_RATE)
            piece = s.speech[:n - i]
            out[i:i + len(piece)] += piece
            at += s.duration
    return np.clip(out, -32768, 32767).astype(np.int16)
