"""Scene assembly: narration, speech, captions, the slide, and the sound mix of one scene."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np

from core.database import get_setting
from core.logger import log_error
from media.audio_engine import audio_duration, generate_ambient, generate_binaural, synth_tts, write_wav_stereo
from media.captions import Cue, cues, timing_file, word_times
from media.video.slides import Slide, build_frames, on_screen

# ─── Configure moviepy to use bundled ffmpeg ──────────────────────────────────
try:
    import imageio_ffmpeg
    from moviepy.config import change_settings
    change_settings({"FFMPEG_BINARY": imageio_ffmpeg.get_ffmpeg_exe()})
except Exception:
    pass

from moviepy.editor import AudioFileClip, CompositeAudioClip, VideoClip, concatenate_audioclips

TAIL = 0.7        # quiet after the last word of a scene
BLEND = 0.35      # one slide dissolves into the next


# ─── Settings ─────────────────────────────────────────────────────────────────

def load_vfx_config() -> dict:
    """Video options from the settings.

    captions: "burned" (drawn on the video), "file" (only the .vtt/.srt next to it) or "off"."""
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


# ─── One scene ────────────────────────────────────────────────────────────────

@dataclass
class Scene:
    block_id: str
    duration: float
    slide: Slide
    words: list
    cues: list[Cue]
    audio: object
    heading: str
    voiced: bool
    burn: bool = True

    def frames(self, start: float = 0.0, full: float | None = None) -> Callable[[float], np.ndarray]:
        return build_frames(self.slide, self.words, self.cues, self.duration, self.burn, (start, start + self.duration, full or self.duration))

    def clip(self, fps: int) -> VideoClip:
        return VideoClip(self.frames(), duration=self.duration).set_fps(fps).set_audio(self.audio)


def _mix(speech: Path | None, dur: float, temp: Path, binaural: str, output_mode: str, music: bool):
    layers = []
    if output_mode in ("full", "music_only") and (music or output_mode == "music_only"):
        amb, bin_ = temp.with_name(temp.name + "_amb.wav"), temp.with_name(temp.name + "_bin.wav")
        write_wav_stereo(amb, generate_ambient(dur, volume=0.10))
        layers.append(AudioFileClip(str(amb)).volumex(0.30))
        if binaural and binaural != "none":
            write_wav_stereo(bin_, generate_binaural(dur, preset=binaural, volume=0.12))
            layers.append(AudioFileClip(str(bin_)).volumex(0.18))
    if speech is not None and output_mode in ("full", "narration_only"):
        layers.append(AudioFileClip(str(speech)))
    if not layers:  # no voice engine worked and no music: silence keeps the file playable
        quiet = temp.with_name(temp.name + "_quiet.wav")
        write_wav_stereo(quiet, np.zeros((int(dur * 44100) + 1, 2), np.int16))
        layers.append(AudioFileClip(str(quiet)))
    return CompositeAudioClip(layers).set_duration(dur)


def build_scene(lecture: dict, scene: dict, temp_dir: Path, tts_settings: dict, output_mode: str = "full", bg_image=None,
                scene_index: int = 0, total_scenes: int = 1, width: int | None = None, height: int | None = None, vfx: dict | None = None) -> Scene:
    vfx = vfx or load_vfx_config()
    bid = str(scene.get("block_id", "A"))
    lid = re.sub(r"[^\w\-]+", "_", str(lecture.get("lecture_id", "lec")))
    W = int(width or get_setting("video_width", "1280")) // 2 * 2
    H = int(height or get_setting("video_height", "720")) // 2 * 2
    said = narration_of(scene)

    speech: Path | None = temp_dir / f"{lid}_{bid}_tts.mp3"
    spoken = 0.0
    if said and output_mode != "music_only":
        timing_file(speech).unlink(missing_ok=True)
        try:
            synth_tts(said, speech, voice_id=str(tts_settings["voice_id"]), rate=str(tts_settings["rate_str"]), pitch=str(tts_settings["pitch_str"]))
            spoken = audio_duration(speech)
        except Exception as e:  # noqa: BLE001 - no voice is no reason to lose the scene: its captions carry the words
            log_error(f"TTS failed for scene {bid}: {e}", category="tts", error_id="TTS_FAIL")
    voiced = spoken >= 0.8 and speech.exists() and speech.stat().st_size > 1024
    if not voiced:
        speech, spoken = None, max(4.0, len(said.split()) / 2.5)
    # a scene lasts as long as what is said in it; a length set by hand in the Timeline Editor can only make it longer
    dur = max(spoken + TAIL, float(scene.get("duration_override_s") or 0))
    words = word_times(said, speech, spoken)
    spec = on_screen(lecture, scene, said, scene_index, total_scenes)
    slide = Slide(spec, lecture, W, H, scene_index, total_scenes, bg_image, "The God Factory University" if vfx.get("watermark", True) else "")
    audio = _mix(speech, dur, temp_dir / f"{lid}_{bid}", str(tts_settings.get("binaural") or "none"), output_mode, bool(vfx.get("music", True)))
    mode = str(vfx.get("captions", "burned"))
    return Scene(bid, dur, slide, words, cues(words, dur) if mode != "off" else [], audio, spec["heading"], voiced, mode == "burned")


def build_scene_clip(lecture: dict, scene: dict, temp_dir: Path, tts_settings: dict, output_mode: str = "full", bg_image=None,
                     scene_index: int = 0, total_scenes: int = 1) -> VideoClip:
    """One scene as a clip of its own."""
    return build_scene(lecture, scene, temp_dir, tts_settings, output_mode, bg_image, scene_index, total_scenes).clip(int(get_setting("video_fps", "24")))


def assemble(scenes: list[Scene], fps: int, transitions: bool = True) -> tuple[VideoClip, list[Cue], list[tuple[float, str]]]:
    """All scenes as one clip, with the captions and chapters on the clip's own clock. Slides dissolve into each other
    without overlapping, so speech and captions never run into the next scene."""
    starts, t = [], 0.0
    for s in scenes:
        starts.append(t)
        t += s.duration
    full = t
    makers = [s.frames(a, full) for s, a in zip(scenes, starts)]
    ends: dict[int, np.ndarray] = {}

    def make_frame(t: float) -> np.ndarray:
        i = max(0, int(np.searchsorted(starts, t, side="right")) - 1)
        local = min(t - starts[i], scenes[i].duration - 1e-3)
        frame = makers[i](local)
        if transitions and i and local < BLEND:
            if i - 1 not in ends:
                ends.clear()
                ends[i - 1] = makers[i - 1](scenes[i - 1].duration - 1e-3)
            k = local / BLEND
            return (ends[i - 1] * (1 - k) + frame * k).astype(np.uint8)
        return frame

    all_cues = [Cue(c.start + a, c.end + a, c.words, c.split) for s, a in zip(scenes, starts) for c in s.cues]
    video = VideoClip(make_frame, duration=full).set_fps(fps).set_audio(concatenate_audioclips([s.audio for s in scenes]))
    return video, all_cues, [(a, s.heading) for s, a in zip(scenes, starts)]
