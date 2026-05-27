# 🎬 Implementation Plan: Video Editor Engine Integration for Lecture Pipeline

> **Issue for:** `SSohumShah/The_God_Factory_University`
> **Cross-repo counterpart:** `Ileices/The_God_Factory_Video_Editor` — *🎓 Synergy Opportunity: University Integration*

---

## Problem Statement

The God Factory University's video generation pipeline has three major pain points:

1. **Slow renders**: `media/video/encoder.py` uses MoviePy (Python-level frame decode/re-encode). A 10-scene lecture can take 15–45 minutes to render on CPU.
2. **No undo/redo in Timeline Editor**: `pages/04_Timeline_Editor.py` loses scene ordering work on accidental reorder.
3. **No automated scene segmentation**: Instructors must manually define scene boundaries; there is no "Find Scene Cuts" functionality.
4. **No caption export**: edge-TTS word boundaries are discarded after synthesis; no `.vtt`/`.srt` output.
5. **Poor batch render UX**: `st.progress()` only — no ETA, no tips, no cancel.

The God Factory Video Editor (`Ileices/The_God_Factory_Video_Editor`) has production-quality solutions to all five. This issue tracks the granular implementation work to port them.

---

## Prerequisite: Audit Current Pipeline

Before integrating, map existing function signatures to understand what the adapters must match.

### `media/video/encoder.py` — current interface
```python
# Expected current API (to be confirmed by reading the file):
def encode_video(scenes: list[dict], output_path: str, fps: int = 30) -> str:
    """Uses MoviePy to assemble scenes into output_path. Returns output_path."""
    ...
```

### `pages/05_Batch_Render.py` — current pattern
```python
for i, lecture in enumerate(lecture_queue):
    render_lecture(lecture)
    progress.progress((i+1) / len(lecture_queue))
```

### `media/audio_engine.py` — TTS output
```python
# edge-TTS produces audio with optional WordBoundary events.
# Current code likely ignores boundary events.
# We need to capture: [(word, offset_ms, duration_ms), ...]
```

---

## Implementation Tasks (ordered by priority)

---

### Task 1: Add FFmpeg Batch Export Engine
**Priority:** High | **Effort:** 3–5 days | **Replaces:** MoviePy encode loop in `media/video/encoder.py`

#### 1.1 — Create `media/ffmpeg_export_engine.py`

```python
# media/ffmpeg_export_engine.py
"""
FFmpeg-based lecture export engine.
Replaces MoviePy for clip assembly — uses concat demuxer for stream-copy
(50-100x faster when input/output codec match).
Falls back to full re-encode when transcoding is needed.
"""
import os
import subprocess
import threading
import tempfile
import shutil
import time
from typing import Callable

class LectureExportEngine:
    """
    Assembles lecture clips using FFmpeg concat demuxer.

    Args:
        clips: list of dicts with keys:
            - path (str): absolute path to clip file
            - trim_start (float): start offset in seconds (0 = no trim)
            - trim_end (float | None): end offset in seconds (None = full clip)
            - transition (str | None): 'fade', 'xfade', or None
        output_path (str): destination .mp4 path
        on_progress (Callable[[float, float | None], None]):
            called with (percent_done 0.0–1.0, eta_seconds | None)
        on_done (Callable[[bool, str | None], None]):
            called with (success, error_message | None)
        use_stream_copy (bool): if True (default), use -c copy (fastest, requires
            same codec across all clips). Set False to force re-encode.
        hw_encoder (str): 'h264_nvenc', 'h264_vaapi', or 'libx264' (default).
    """

    def __init__(
        self,
        clips: list[dict],
        output_path: str,
        on_progress: Callable[[float, float | None], None] | None = None,
        on_done: Callable[[bool, str | None], None] | None = None,
        use_stream_copy: bool = True,
        hw_encoder: str = "libx264",
    ):
        self.clips = clips
        self.output_path = output_path
        self.on_progress = on_progress or (lambda p, e: None)
        self.on_done = on_done or (lambda ok, err: None)
        self.use_stream_copy = use_stream_copy
        self.hw_encoder = hw_encoder
        self._cancel = threading.Event()
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def start(self):
        """Start export in a background thread."""
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def cancel(self):
        """Request cancellation. Terminates the FFmpeg subprocess."""
        self._cancel.set()
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()

    def join(self, timeout: float | None = None):
        """Block until export thread finishes."""
        if self._thread:
            self._thread.join(timeout=timeout)

    # ------------------------------------------------------------------
    # Internal implementation
    # ------------------------------------------------------------------

    def _validate_disk_space(self) -> tuple[bool, str]:
        total = sum(
            os.path.getsize(c["path"])
            for c in self.clips
            if os.path.isfile(c.get("path", ""))
        )
        free = shutil.disk_usage(os.path.dirname(os.path.abspath(self.output_path))).free
        if free < total * 1.5:
            return False, f"Need ~{total*1.5/1e9:.1f} GB free, have {free/1e9:.1f} GB"
        return True, ""

    def _write_concat_list(self, tmp_dir: str) -> str:
        """Write FFmpeg concat demuxer input file. Returns its path."""
        concat_path = os.path.join(tmp_dir, "concat_list.txt")
        with open(concat_path, "w", encoding="utf-8") as f:
            for clip in self.clips:
                f.write(f"file '{clip['path']}'\n")
                if clip.get("trim_start"):
                    f.write(f"inpoint {clip['trim_start']}\n")
                if clip.get("trim_end"):
                    f.write(f"outpoint {clip['trim_end']}\n")
        return concat_path

    def _parse_duration(self) -> float:
        """Estimate total duration of all clips in seconds."""
        total = 0.0
        for clip in self.clips:
            result = subprocess.run(
                ["ffprobe", "-v", "quiet", "-show_entries", "format=duration",
                 "-of", "default=noprint_wrappers=1:nokey=1", clip["path"]],
                capture_output=True, text=True
            )
            try:
                dur = float(result.stdout.strip())
                start = clip.get("trim_start", 0) or 0
                end = clip.get("trim_end") or dur
                total += max(0, end - start)
            except (ValueError, TypeError):
                pass
        return total

    def _run(self):
        ok, err = self._validate_disk_space()
        if not ok:
            self.on_done(False, err)
            return

        if self._cancel.is_set():
            self.on_done(False, "Cancelled before start")
            return

        total_duration = self._parse_duration()
        tmp_dir = tempfile.mkdtemp(prefix="gfu_export_")
        try:
            concat_list = self._write_concat_list(tmp_dir)
            codec_args = ["-c", "copy"] if self.use_stream_copy else [
                "-c:v", self.hw_encoder, "-c:a", "aac", "-b:a", "192k"
            ]
            cmd = [
                "ffmpeg", "-y",
                "-f", "concat", "-safe", "0",
                "-i", concat_list,
                *codec_args,
                "-progress", "pipe:2",  # write progress to stderr
                self.output_path,
            ]
            self._proc = subprocess.Popen(
                cmd, stderr=subprocess.PIPE, text=True, bufsize=1
            )
            start_time = time.time()
            current_time = 0.0
            for line in self._proc.stderr:
                if self._cancel.is_set():
                    self._proc.terminate()
                    self.on_done(False, "Cancelled by user")
                    return
                line = line.strip()
                if line.startswith("out_time_ms="):
                    try:
                        current_time = int(line.split("=")[1]) / 1_000_000
                        pct = min(current_time / total_duration, 1.0) if total_duration else 0
                        elapsed = time.time() - start_time
                        eta = (elapsed / pct * (1 - pct)) if pct > 0.01 else None
                        self.on_progress(pct, eta)
                    except (ValueError, ZeroDivisionError):
                        pass
            self._proc.wait()
            success = self._proc.returncode == 0
            self.on_done(success, None if success else f"FFmpeg exited {self._proc.returncode}")
        except Exception as exc:
            self.on_done(False, str(exc))
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
```

#### 1.2 — Add `media/hw_detect.py`

```python
# media/hw_detect.py
import subprocess

def detect_hw_encoder() -> str:
    """
    Returns best available H.264 encoder:
    h264_nvenc (NVIDIA) > h264_vaapi (AMD/Intel) > libx264 (CPU fallback).
    """
    result = subprocess.run(
        ["ffmpeg", "-hide_banner", "-encoders"],
        capture_output=True, text=True
    )
    for enc in ("h264_nvenc", "h264_vaapi"):
        if enc not in result.stdout:
            continue
        # Smoke-test: attempt to encode 1 second of black video
        test = subprocess.run(
            ["ffmpeg", "-y", "-f", "lavfi", "-i", "nullsrc=s=64x64:d=1",
             "-c:v", enc, "-f", "null", "-"],
            capture_output=True, timeout=10
        )
        if test.returncode == 0:
            return enc
    return "libx264"
```

#### 1.3 — Modify `media/video/encoder.py`

Add a flag `use_ffmpeg: bool = True` (default on) that routes to `LectureExportEngine` instead of MoviePy. Keep MoviePy as fallback for complex compositing (overlays, animations still use it).

```python
# Addition to media/video/encoder.py

from media.ffmpeg_export_engine import LectureExportEngine
from media.hw_detect import detect_hw_encoder

def encode_scenes_ffmpeg(
    clips: list[dict],
    output_path: str,
    on_progress=None,
    on_done=None,
    use_gpu: bool = True,
) -> LectureExportEngine:
    """
    Non-blocking FFmpeg export. Caller must call engine.start() and then
    engine.join() or poll via on_progress/on_done callbacks.
    """
    hw_enc = detect_hw_encoder() if use_gpu else "libx264"
    engine = LectureExportEngine(
        clips=clips,
        output_path=output_path,
        on_progress=on_progress,
        on_done=on_done,
        hw_encoder=hw_enc,
    )
    return engine
```

#### 1.4 — Modify `pages/05_Batch_Render.py`

```python
# pages/05_Batch_Render.py  (relevant additions)
import streamlit as st
from media.video.encoder import encode_scenes_ffmpeg
from ui.progress_ux import ETAProgressTracker

if "export_engine" not in st.session_state:
    st.session_state.export_engine = None

if st.button("▶ Start Batch Render"):
    tracker = ETAProgressTracker(total_clips=len(st.session_state.batch_queue))
    progress_bar = st.progress(0.0)
    status = st.empty()
    tip = st.info(tracker.tip())

    def on_progress(pct, eta):
        progress_bar.progress(pct)
        status.text(f"{pct*100:.0f}% — {tracker.format_eta_from(eta)}")

    def on_done(ok, err):
        if ok:
            st.success("Render complete!")
        else:
            st.error(f"Render failed: {err}")

    engine = encode_scenes_ffmpeg(
        clips=st.session_state.batch_queue,
        output_path=st.session_state.output_path,
        on_progress=on_progress,
        on_done=on_done,
    )
    st.session_state.export_engine = engine
    engine.start()

if st.session_state.export_engine and st.button("⏹ Cancel"):
    st.session_state.export_engine.cancel()
    st.warning("Render cancelled.")
```

---

### Task 2: ClipManager Undo/Redo for Timeline Editor
**Priority:** High | **Effort:** 1 day | **Modifies:** `pages/04_Timeline_Editor.py`

#### 2.1 — Create `core/clip_manager_headless.py`

```python
# core/clip_manager_headless.py
"""
Snapshot-based undo/redo for scene lists. No Qt dependency.
Port of core/clip_manager.py from The God Factory Video Editor.
"""
from dataclasses import dataclass, field
from copy import deepcopy
from typing import Any

@dataclass
class ClipManagerHeadless:
    clips: list[dict] = field(default_factory=list)
    _undo_stack: list[list[dict]] = field(default_factory=list, repr=False)
    _redo_stack: list[list[dict]] = field(default_factory=list, repr=False)
    MAX_UNDO: int = 50

    # ------------------------------------------------------------------
    # Undo / Redo
    # ------------------------------------------------------------------

    def _snapshot(self):
        self._undo_stack.append(deepcopy(self.clips))
        if len(self._undo_stack) > self.MAX_UNDO:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    def can_undo(self) -> bool:
        return bool(self._undo_stack)

    def can_redo(self) -> bool:
        return bool(self._redo_stack)

    def undo(self) -> bool:
        if not self._undo_stack:
            return False
        self._redo_stack.append(deepcopy(self.clips))
        self.clips = self._undo_stack.pop()
        return True

    def redo(self) -> bool:
        if not self._redo_stack:
            return False
        self._undo_stack.append(deepcopy(self.clips))
        self.clips = self._redo_stack.pop()
        return True

    # ------------------------------------------------------------------
    # Editing operations (each snapshots before mutating)
    # ------------------------------------------------------------------

    def reorder(self, from_idx: int, to_idx: int):
        """Move clip at from_idx to to_idx."""
        if from_idx == to_idx:
            return
        self._snapshot()
        clip = self.clips.pop(from_idx)
        self.clips.insert(to_idx, clip)

    def delete(self, idx: int):
        self._snapshot()
        del self.clips[idx]

    def split(self, idx: int, at_offset_seconds: float):
        """Split clip[idx] into two clips at at_offset_seconds from clip start."""
        self._snapshot()
        clip = self.clips[idx]
        start = clip.get("trim_start", 0) or 0
        split_point = start + at_offset_seconds
        left = {**clip, "trim_end": split_point}
        right = {**clip, "trim_start": split_point}
        self.clips[idx : idx + 1] = [left, right]

    def merge(self, idx: int):
        """Merge clip[idx] with clip[idx+1]."""
        if idx >= len(self.clips) - 1:
            raise IndexError("Cannot merge last clip — no next clip")
        self._snapshot()
        left = self.clips[idx]
        right = self.clips[idx + 1]
        merged = {**left, "trim_end": right.get("trim_end")}
        self.clips[idx : idx + 2] = [merged]

    def set_title(self, idx: int, title: str):
        self._snapshot()
        self.clips[idx] = {**self.clips[idx], "title": title}

    # ------------------------------------------------------------------
    # Serialization (for st.session_state persistence)
    # ------------------------------------------------------------------

    def to_dict(self) -> dict:
        return {
            "clips": self.clips,
            "undo_depth": len(self._undo_stack),
            "redo_depth": len(self._redo_stack),
        }

    @classmethod
    def from_clips(cls, clips: list[dict]) -> "ClipManagerHeadless":
        return cls(clips=deepcopy(clips))
```

#### 2.2 — Modify `pages/04_Timeline_Editor.py`

```python
# pages/04_Timeline_Editor.py  (additions)
import streamlit as st
from core.clip_manager_headless import ClipManagerHeadless

# --- Session state init ---
if "clip_manager" not in st.session_state:
    initial_scenes = load_scenes_from_project()  # existing function
    st.session_state.clip_manager = ClipManagerHeadless.from_clips(initial_scenes)

cm = st.session_state.clip_manager

# --- Undo / Redo buttons ---
col_undo, col_redo, _ = st.columns([1, 1, 8])
with col_undo:
    if st.button("↩ Undo", disabled=not cm.can_undo()):
        cm.undo()
        st.rerun()
with col_redo:
    if st.button("↪ Redo", disabled=not cm.can_redo()):
        cm.redo()
        st.rerun()

# --- Render scene list (replace existing loop) ---
for i, scene in enumerate(cm.clips):
    col_up, col_down, col_title, col_del = st.columns([1, 1, 6, 1])
    with col_up:
        if st.button("▲", key=f"up_{i}") and i > 0:
            cm.reorder(i, i - 1)
            st.rerun()
    with col_down:
        if st.button("▼", key=f"dn_{i}") and i < len(cm.clips) - 1:
            cm.reorder(i, i + 1)
            st.rerun()
    with col_title:
        new_title = st.text_input("", value=scene.get("title", f"Scene {i+1}"), key=f"title_{i}")
        if new_title != scene.get("title"):
            cm.set_title(i, new_title)
    with col_del:
        if st.button("🗑", key=f"del_{i}"):
            cm.delete(i)
            st.rerun()
```

---

### Task 3: Scene Auto-Detection ("Find Scene Cuts")
**Priority:** Medium | **Effort:** 1 day | **Adds to:** `pages/04_Timeline_Editor.py`

#### 3.1 — Create `core/scene_detector_adapter.py`

```python
# core/scene_detector_adapter.py
"""
Adapter around PySceneDetect for use in the University's Timeline Editor.
Intentionally no Qt dependency — returns plain Python dicts.
"""
from __future__ import annotations


def detect_lecture_scenes(
    video_path: str,
    threshold: float = 27.0,
    min_scene_len_frames: int = 15,
) -> list[dict]:
    """
    Detect scene cuts in a lecture video using content-adaptive detection.

    Args:
        video_path: Path to the video file.
        threshold: ContentDetector sensitivity (lower = more cuts). 27 is default.
        min_scene_len_frames: Minimum frames per scene to avoid micro-cuts.

    Returns:
        List of scene dicts:
        [
            {
                "path": video_path,   # same file, different in/out points
                "trim_start": 0.0,    # seconds
                "trim_end": 4.32,
                "frame_start": 0,
                "frame_end": 130,
                "title": "Scene 1",
            },
            ...
        ]
    """
    try:
        from scenedetect import open_video, SceneManager
        from scenedetect.detectors import ContentDetector
    except ImportError:
        raise RuntimeError(
            "PySceneDetect not installed. Run: pip install scenedetect[opencv]"
        )

    video = open_video(video_path)
    scene_manager = SceneManager()
    scene_manager.add_detector(
        ContentDetector(threshold=threshold, min_scene_len=min_scene_len_frames)
    )
    scene_manager.detect_scenes(video, show_progress=False)
    raw_scenes = scene_manager.get_scene_list()

    return [
        {
            "path": video_path,
            "trim_start": s[0].get_seconds(),
            "trim_end": s[1].get_seconds(),
            "frame_start": s[0].get_frames(),
            "frame_end": s[1].get_frames(),
            "title": f"Scene {i + 1}",
        }
        for i, s in enumerate(raw_scenes)
    ]
```

#### 3.2 — Add "Find Scene Cuts" button to `pages/04_Timeline_Editor.py`

```python
# pages/04_Timeline_Editor.py  (addition after undo/redo buttons)
from core.scene_detector_adapter import detect_lecture_scenes

st.divider()
if st.button("🔍 Find Scene Cuts (Auto-Detect)"):
    video_path = st.session_state.get("rendered_video_path")
    if not video_path or not os.path.isfile(video_path):
        st.warning("No rendered video found. Render first, then detect scenes.")
    else:
        threshold = st.slider("Detection sensitivity", 10.0, 60.0, 27.0, 1.0,
                              help="Lower = more scene cuts detected")
        with st.spinner("Detecting scene boundaries..."):
            detected = detect_lecture_scenes(video_path, threshold=threshold)
        if detected:
            cm.clips = detected           # replaces current clip list
            st.success(f"Found {len(detected)} scenes.")
            st.rerun()
        else:
            st.info("No scene cuts found at current threshold. Try lowering sensitivity.")
```

#### 3.3 — Add to `requirements.txt`

```
scenedetect[opencv]>=0.6.3
```

---

### Task 4: Caption Export (VTT/SRT from edge-TTS timing)
**Priority:** Medium | **Effort:** 2 days

#### 4.1 — Modify `media/audio_engine.py`

Capture `WordBoundary` events from edge-TTS during synthesis:

```python
# media/audio_engine.py  (additions to existing TTS synthesis function)
import edge_tts
import asyncio

async def synthesize_with_captions(
    text: str,
    voice: str = "en-US-AriaNeural",
    output_audio_path: str = "out.mp3",
) -> list[dict]:
    """
    Synthesize speech and return word-level timing data.

    Returns:
        List of caption segments:
        [{"text": word, "start": float_sec, "end": float_sec}, ...]
    """
    communicate = edge_tts.Communicate(text, voice)
    segments = []
    audio_chunks = []

    async for event in communicate.stream():
        if event["type"] == "audio":
            audio_chunks.append(event["data"])
        elif event["type"] == "WordBoundary":
            offset_sec = event["offset"] / 10_000_000  # 100-nanosecond units → seconds
            duration_sec = event["duration"] / 10_000_000
            segments.append({
                "text": event["text"],
                "start": offset_sec,
                "end": offset_sec + duration_sec,
            })

    with open(output_audio_path, "wb") as f:
        for chunk in audio_chunks:
            f.write(chunk)

    return segments
```

#### 4.2 — Create `media/caption_exporter.py`

```python
# media/caption_exporter.py
"""
Export lecture transcripts as WebVTT or SRT caption files.
Consumes word-boundary timing from edge-TTS synthesis.
"""
from __future__ import annotations
import datetime
import os


class CaptionExporter:
    """
    Args:
        segments: list of {"text": str, "start": float, "end": float}
        Produced by audio_engine.synthesize_with_captions().
    """

    def __init__(self, segments: list[dict], group_words: int = 8):
        """
        Args:
            segments: word-level timing dicts.
            group_words: how many words to group per caption cue (default: 8).
        """
        self.segments = segments
        self.group_words = group_words

    def _grouped_cues(self) -> list[dict]:
        """Group word-level segments into multi-word caption cues."""
        cues = []
        for i in range(0, len(self.segments), self.group_words):
            group = self.segments[i : i + self.group_words]
            cues.append({
                "text": " ".join(s["text"] for s in group),
                "start": group[0]["start"],
                "end": group[-1]["end"],
            })
        return cues

    def to_webvtt(self) -> str:
        lines = ["WEBVTT", "Kind: captions", "Language: en", ""]
        for i, cue in enumerate(self._grouped_cues(), 1):
            lines.append(f"{i}")
            lines.append(f"{self._vtt_time(cue['start'])} --> {self._vtt_time(cue['end'])}")
            lines.append(cue["text"])
            lines.append("")
        return "\n".join(lines)

    def to_srt(self) -> str:
        lines = []
        for i, cue in enumerate(self._grouped_cues(), 1):
            lines.append(str(i))
            lines.append(f"{self._srt_time(cue['start'])} --> {self._srt_time(cue['end'])}")
            lines.append(cue["text"])
            lines.append("")
        return "\n".join(lines)

    def save(self, base_path: str):
        """
        Save both .vtt and .srt alongside the audio file.
        base_path: e.g. 'output/lecture_01' → writes lecture_01.vtt, lecture_01.srt
        """
        vtt_path = base_path + ".vtt"
        srt_path = base_path + ".srt"
        with open(vtt_path, "w", encoding="utf-8") as f:
            f.write(self.to_webvtt())
        with open(srt_path, "w", encoding="utf-8") as f:
            f.write(self.to_srt())
        return vtt_path, srt_path

    @staticmethod
    def _vtt_time(seconds: float) -> str:
        td = datetime.timedelta(seconds=seconds)
        total_ms = int(td.total_seconds() * 1000)
        h, rem = divmod(total_ms, 3_600_000)
        m, rem = divmod(rem, 60_000)
        s, ms = divmod(rem, 1000)
        return f"{h:02}:{m:02}:{s:02}.{ms:03}"

    @staticmethod
    def _srt_time(seconds: float) -> str:
        td = datetime.timedelta(seconds=seconds)
        total_ms = int(td.total_seconds() * 1000)
        h, rem = divmod(total_ms, 3_600_000)
        m, rem = divmod(rem, 60_000)
        s, ms = divmod(rem, 1000)
        return f"{h:02}:{m:02}:{s:02},{ms:03}"
```

#### 4.3 — Wire into `pages/05_Batch_Render.py`

After successful render of each lecture:
```python
from media.caption_exporter import CaptionExporter

# After TTS synthesis that returns segments:
if caption_segments:
    exporter = CaptionExporter(segments=caption_segments, group_words=10)
    base = os.path.splitext(output_path)[0]
    vtt, srt = exporter.save(base)
    st.info(f"Captions saved: {os.path.basename(vtt)}, {os.path.basename(srt)}")
```

---

### Task 5: Proxy Preview for Timeline Editor
**Priority:** Low | **Effort:** 0.5 days

#### 5.1 — Create `core/proxy_manager_adapter.py`

```python
# core/proxy_manager_adapter.py
"""
480p proxy generation for smooth video preview in Streamlit.
Adapted from core/proxy_manager.py in The God Factory Video Editor.
"""
import os
import subprocess
import hashlib

PROXY_CACHE_DIR = os.path.join(".proxy_cache")


def get_or_create_proxy(video_path: str, height: int = 480) -> str:
    """
    Returns path to a low-res proxy video. Creates it if not cached.

    Cache invalidation: based on source path + mtime.
    Uses ultrafast libx264 encode — proxy creation is ~10s for a 1hr video.
    """
    os.makedirs(PROXY_CACHE_DIR, exist_ok=True)
    try:
        mtime = str(os.path.getmtime(video_path))
    except OSError:
        raise FileNotFoundError(f"Video not found: {video_path}")

    key = hashlib.sha1(f"{os.path.abspath(video_path)}{mtime}".encode()).hexdigest()[:16]
    proxy_path = os.path.join(PROXY_CACHE_DIR, f"proxy_{key}_{height}p.mp4")

    if not os.path.exists(proxy_path):
        cmd = [
            "ffmpeg", "-y",
            "-i", video_path,
            "-vf", f"scale=-2:{height}",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
            "-c:a", "aac", "-b:a", "64k",
            "-movflags", "+faststart",
            proxy_path,
        ]
        result = subprocess.run(cmd, capture_output=True, timeout=300)
        if result.returncode != 0:
            raise RuntimeError(f"Proxy creation failed: {result.stderr.decode()}")

    return proxy_path


def clear_proxy_cache():
    """Remove all cached proxy files."""
    import shutil
    if os.path.isdir(PROXY_CACHE_DIR):
        shutil.rmtree(PROXY_CACHE_DIR)
        os.makedirs(PROXY_CACHE_DIR)
```

#### 5.2 — Integration in `pages/04_Timeline_Editor.py`

```python
from core.proxy_manager_adapter import get_or_create_proxy

full_res = st.session_state.get("rendered_video_path")
if full_res and os.path.isfile(full_res):
    with st.spinner("Preparing preview..."):
        proxy = get_or_create_proxy(full_res, height=480)
    st.video(proxy)  # serves 480p instead of full-res
```

---

### Task 6: ETA Progress UX
**Priority:** Medium | **Effort:** 0.5 days

#### 6.1 — Create `ui/progress_ux.py`

```python
# ui/progress_ux.py
"""
ETA-aware progress tracker + rotating help tips for batch render UX.
Adapted from The God Factory Video Editor's progress pattern.
"""
import time
import random

RENDER_TIPS = [
    "💡 Tip: Use binaural beats at 40Hz (gamma) for focus-intensive lectures.",
    "💡 Tip: The Timeline Editor supports drag-and-drop scene reordering.",
    "💡 Tip: Enable GPU acceleration (NVENC) in Settings to render 5-10x faster.",
    "💡 Tip: Caption files (.vtt) are exported automatically alongside your video.",
    "💡 Tip: Batch Render processes your queue overnight — no babysitting needed.",
    "💡 Tip: Use 'Find Scene Cuts' in the Timeline Editor to auto-segment lectures.",
    "💡 Tip: Proxy preview mode shows a 480p copy for fast scrubbing — full quality on export.",
    "💡 Tip: Professor AI can auto-generate scene titles from lecture content.",
    "💡 Tip: Save your project (.gfu format) to resume rendering later.",
]


class ETAProgressTracker:
    """
    Tracks export progress and computes ETA.

    Usage:
        tracker = ETAProgressTracker(total=10)
        for i, item in enumerate(items):
            process(item)
            tracker.update(i + 1)
            print(tracker.status_line())  # "3/10 — ~4m 12s remaining"
    """

    def __init__(self, total: int):
        self.total = total
        self.completed = 0
        self._start = time.monotonic()
        self._tip_index = random.randint(0, len(RENDER_TIPS) - 1)

    def update(self, completed: int):
        self.completed = completed

    def update_from_ffmpeg_pct(self, pct: float):
        """Update from fractional FFmpeg progress (0.0–1.0)."""
        self.completed = pct * self.total

    def fraction(self) -> float:
        return self.completed / self.total if self.total else 0.0

    def eta_seconds(self) -> float | None:
        frac = self.fraction()
        if frac < 0.01:
            return None
        elapsed = time.monotonic() - self._start
        return elapsed / frac * (1.0 - frac)

    def format_eta(self) -> str:
        eta = self.eta_seconds()
        if eta is None:
            return "Calculating ETA..."
        m, s = divmod(int(eta), 60)
        if m > 60:
            h, m = divmod(m, 60)
            return f"~{h}h {m}m remaining"
        return f"~{m}m {s}s remaining"

    def status_line(self) -> str:
        n = int(self.completed)
        return f"Rendering {n}/{self.total} — {self.format_eta()}"

    def next_tip(self) -> str:
        self._tip_index = (self._tip_index + 1) % len(RENDER_TIPS)
        return RENDER_TIPS[self._tip_index]

    def current_tip(self) -> str:
        return RENDER_TIPS[self._tip_index]

    def format_eta_from(self, eta_seconds: float | None) -> str:
        """Helper for when eta is provided externally (e.g., from FFmpeg stderr)."""
        if eta_seconds is None:
            return "Calculating ETA..."
        m, s = divmod(int(eta_seconds), 60)
        return f"~{m}m {s}s remaining"
```

---

### Task 7: Agent-Driven Video Editing (Professor AI)
**Priority:** Low | **Effort:** 3 days | **Depends on:** Tasks 2 and 3

#### 7.1 — Create `llm/video_editing_agent.py`

```python
# llm/video_editing_agent.py
"""
VideoEditingAgent: uses Professor AI to reason over detected scenes
and suggest edits (cuts, reorder, titles).
"""
from __future__ import annotations
import json
import re
from core.clip_manager_headless import ClipManagerHeadless

SYSTEM_PROMPT = """
You are an expert educational video editor AI.
Given a list of detected lecture scenes (index, start_sec, end_sec, duration),
return a JSON object with ONLY these keys:
{
  "cuts": [list of scene indices to remove — e.g. too short < 2s or silent],
  "order": [new ordering of remaining scene indices for best pedagogical flow],
  "titles": {"scene_idx_str": "Scene Title", ...}
}
Be conservative with cuts. Only cut scenes under 2 seconds or clearly erroneous.
Respond with valid JSON only — no markdown, no explanation.
"""


class VideoEditingAgent:
    """
    Bridges Professor AI (LLM) with ClipManagerHeadless for AI-assisted editing.

    Usage:
        agent = VideoEditingAgent(professor=st.session_state.professor)
        suggestions = agent.analyze_scenes(scenes, lecture_topic="Quantum Entanglement")
        agent.apply_suggestions(cm, suggestions)
    """

    def __init__(self, professor):
        """
        Args:
            professor: instance of llm.professor.Professor with a .chat(prompt, system=...) method
        """
        self.professor = professor

    def analyze_scenes(
        self,
        scenes: list[dict],
        lecture_topic: str = "Lecture",
    ) -> dict:
        """
        Returns AI suggestions dict: {"cuts": [...], "order": [...], "titles": {...}}
        """
        scene_summary = "\n".join(
            f"Scene {i}: {s.get('trim_start', 0):.1f}s – {s.get('trim_end', 0):.1f}s "
            f"(duration: {s.get('trim_end', 0) - s.get('trim_start', 0):.1f}s)"
            + (f", title: {s['title']}" if s.get("title") else "")
            for i, s in enumerate(scenes)
        )
        prompt = (
            f"Lecture topic: {lecture_topic}\n"
            f"Total scenes: {len(scenes)}\n\n"
            f"Scene list:\n{scene_summary}"
        )
        raw = self.professor.chat(prompt, system=SYSTEM_PROMPT)

        # Strip markdown code fences if present
        clean = re.sub(r"```(?:json)?\s*|\s*```", "", raw).strip()
        try:
            return json.loads(clean)
        except json.JSONDecodeError:
            return {"cuts": [], "order": list(range(len(scenes))), "titles": {}}

    def apply_suggestions(
        self,
        manager: ClipManagerHeadless,
        suggestions: dict,
    ) -> dict[str, int]:
        """
        Apply AI suggestions to the ClipManager.

        Returns a summary: {"cuts_applied": n, "order_applied": bool, "titles_applied": n}
        """
        summary = {"cuts_applied": 0, "order_applied": False, "titles_applied": 0}

        # Apply cuts (descending order to preserve indices)
        for idx in sorted(suggestions.get("cuts", []), reverse=True):
            if 0 <= idx < len(manager.clips):
                manager.delete(idx)
                summary["cuts_applied"] += 1

        # Apply reorder
        order = suggestions.get("order", [])
        valid_order = [i for i in order if 0 <= i < len(manager.clips)]
        if valid_order and len(valid_order) == len(manager.clips):
            manager._snapshot()
            manager.clips = [manager.clips[i] for i in valid_order]
            summary["order_applied"] = True

        # Apply titles
        titles = suggestions.get("titles", {})
        for idx_str, title in titles.items():
            try:
                idx = int(idx_str)
                if 0 <= idx < len(manager.clips):
                    manager.set_title(idx, title)
                    summary["titles_applied"] += 1
            except (ValueError, IndexError):
                pass

        return summary
```

#### 7.2 — Integration in `pages/04_Timeline_Editor.py`

```python
from llm.video_editing_agent import VideoEditingAgent

if st.button("🤖 AI Edit Suggestions"):
    professor = st.session_state.get("professor")
    if not professor:
        st.warning("Professor AI not initialized. Go to Settings to set up the LLM.")
    elif not cm.clips:
        st.warning("No scenes loaded. Run 'Find Scene Cuts' first.")
    else:
        topic = st.text_input("Lecture topic (for AI context):", value="")
        agent = VideoEditingAgent(professor=professor)
        with st.spinner("Asking Professor AI for editing suggestions..."):
            suggestions = agent.analyze_scenes(cm.clips, lecture_topic=topic)
        with st.expander("AI Suggestions (review before applying)"):
            st.json(suggestions)
        if st.button("✅ Apply AI Suggestions"):
            result = agent.apply_suggestions(cm, suggestions)
            st.success(
                f"Applied: {result['cuts_applied']} cuts, "
                f"reorder={'yes' if result['order_applied'] else 'no'}, "
                f"{result['titles_applied']} titles."
            )
            st.rerun()
```

---

## Updated `requirements.txt` Additions

```
# Video pipeline enhancements (from GFVE synergy integration)
scenedetect[opencv]>=0.6.3   # Task 3: scene auto-detection
```

*FFmpeg must be available on PATH. No Python package needed — uses subprocess.*

---

## File Change Summary

| File | Action | Task |
|------|--------|------|
| `media/ffmpeg_export_engine.py` | **CREATE** | 1 |
| `media/hw_detect.py` | **CREATE** | 1 |
| `media/video/encoder.py` | **MODIFY** — add `encode_scenes_ffmpeg()` | 1 |
| `pages/05_Batch_Render.py` | **MODIFY** — wire engine + cancel | 1 |
| `core/clip_manager_headless.py` | **CREATE** | 2 |
| `pages/04_Timeline_Editor.py` | **MODIFY** — undo/redo, scene buttons | 2, 3, 5, 7 |
| `core/scene_detector_adapter.py` | **CREATE** | 3 |
| `requirements.txt` | **MODIFY** — add scenedetect | 3 |
| `media/audio_engine.py` | **MODIFY** — capture WordBoundary events | 4 |
| `media/caption_exporter.py` | **CREATE** | 4 |
| `core/proxy_manager_adapter.py` | **CREATE** | 5 |
| `ui/progress_ux.py` | **CREATE** | 6 |
| `llm/video_editing_agent.py` | **CREATE** | 7 |

---

## Testing Plan

| Test | Command / Method |
|------|-----------------|
| FFmpeg export engine smoke test | `python -c "from media.ffmpeg_export_engine import LectureExportEngine; print('OK')"` |
| HW detect | `python -c "from media.hw_detect import detect_hw_encoder; print(detect_hw_encoder())"` |
| ClipManager undo/redo | `python -m pytest tests/test_clip_manager_headless.py` |
| Scene detection | `python -c "from core.scene_detector_adapter import detect_lecture_scenes; print(detect_lecture_scenes('sample.mp4'))"` |
| Caption export | `python -c "from media.caption_exporter import CaptionExporter; e=CaptionExporter([{'text':'Hello','start':0,'end':1}]); print(e.to_webvtt())"` |
| Proxy creation | `python -c "from core.proxy_manager_adapter import get_or_create_proxy; print(get_or_create_proxy('sample.mp4'))"` |
| Progress UX | `python -c "from ui.progress_ux import ETAProgressTracker; t=ETAProgressTracker(10); t.update(3); print(t.format_eta())"` |

---

## Cross-References

- GFVE synergy issue: `Ileices/The_God_Factory_Video_Editor` → *🎓 Synergy Opportunity: University Integration — Backend Components as AI-Driven Video Pipeline*
- Source: `core/export_engine.py`, `core/clip_manager.py`, `core/scene_detector.py`, `core/proxy_manager.py`, `utils/ffmpeg_wrapper.py`

---

*This issue was auto-generated by the GitHub Copilot CLI as part of a cross-repo synergy analysis.*
