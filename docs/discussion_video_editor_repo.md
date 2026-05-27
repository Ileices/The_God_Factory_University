# 🎓 Synergy Opportunity: University Integration — Backend Components as AI-Driven Video Pipeline

> **Issue for:** `Ileices/The_God_Factory_Video_Editor`
> **Cross-repo counterpart:** `SSohumShah/The_God_Factory_University` (implementation plan)

---

## Overview

[The God Factory University](https://github.com/SSohumShah/The_God_Factory_University) is an AI-powered Streamlit application that generates animated lecture videos using MoviePy, edge-TTS audio synthesis, binaural beats, and a Professor AI agent. Its current video pipeline has performance and UX bottlenecks that several backend components in **this repository** (The God Factory Video Editor) are uniquely suited to solve.

This issue proposes a formal **synergy integration**: porting or adapting 8 specific backend components from this Video Editor into the University's pipeline — without requiring the Streamlit app to take on a Qt dependency.

---

## Current University Architecture (relevant components)

| File | Purpose |
|------|---------|
| `media/video_engine.py` | Orchestrates rendering (calls encoder, audio_engine) |
| `media/video/encoder.py` | MoviePy-based clip assembly and export |
| `media/audio_engine.py` | edge-TTS synthesis + binaural beat mixing |
| `pages/04_Timeline_Editor.py` | Streamlit scene reorder UI (no undo/redo) |
| `pages/05_Batch_Render.py` | Threading-based batch render with `st.progress()` |
| `llm/professor.py` | Professor AI agent (LLM-based content generation) |

---

## 8 Synergy Integration Opportunities

### 1. 🚀 FFmpeg Export Engine for Lecture Batch Render

**Problem:** `media/video/encoder.py` uses MoviePy, which decodes/re-encodes every frame in Python — extremely slow for lecture video assembly (5–60 min renders for multi-scene lectures).

**What this repo has:**
- `core/export_engine.py` — `ExportEngine` using FFmpeg subprocess with:
  - Per-clip progress signals
  - Cancel/abort support
  - Disk space pre-validation
  - `concat` demuxer mode (stream-copy, lossless, 50-100x faster for same-codec clips)
  - xfade GPU transitions
  - QThread isolation

**Proposed Port:**
Replace `QThread` with Python's `threading.Thread` + a `queue.Queue` for progress updates (Streamlit-compatible). The `ExportEngine` pattern maps directly:

```python
# University-side adapter (media/ffmpeg_export_engine.py)
import subprocess, threading, queue, shutil

class LectureExportEngine:
    """FFmpeg-based export engine for lecture batch render (no Qt dependency)."""

    def __init__(self, output_path: str, clips: list[dict], on_progress=None, on_done=None):
        self.output_path = output_path
        self.clips = clips          # [{"path": str, "trim_start": float, "trim_end": float}]
        self.on_progress = on_progress  # callback(percent: float, eta_seconds: float)
        self.on_done = on_done          # callback(success: bool, error: str | None)
        self._cancel_event = threading.Event()
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def cancel(self):
        self._cancel_event.set()

    def _validate_disk_space(self) -> bool:
        total_size = sum(os.path.getsize(c["path"]) for c in self.clips if os.path.exists(c["path"]))
        free = shutil.disk_usage(os.path.dirname(self.output_path)).free
        return free > total_size * 1.5  # 50% headroom

    def _run(self):
        if not self._validate_disk_space():
            self.on_done(False, "Insufficient disk space")
            return
        concat_list = self._write_concat_list()
        cmd = ["ffmpeg", "-y", "-f", "concat", "-safe", "0",
               "-i", concat_list, "-c", "copy", self.output_path]
        proc = subprocess.Popen(cmd, stderr=subprocess.PIPE, text=True)
        # parse ffmpeg stderr for progress ...
        proc.wait()
        self.on_done(proc.returncode == 0, None)
```

**Files to modify in University:**
- `media/video/encoder.py` — add `use_ffmpeg=True` flag, delegate to `LectureExportEngine`
- `pages/05_Batch_Render.py` — wire cancel button to `engine.cancel()`

---

### 2. ↩️ ClipManager → Timeline Editor Undo/Redo

**Problem:** `pages/04_Timeline_Editor.py` has no undo/redo for scene reordering. Students/instructors lose work when accidentally reordering scenes.

**What this repo has:**
- `core/clip_manager.py` — `ClipManager` with snapshot-based undo stack (50 steps), split/merge, signal-based updates

**Proposed Port:**
Strip the Qt signals and port as a pure-Python dataclass:

```python
# University-side port (core/clip_manager_headless.py)
from dataclasses import dataclass, field
from copy import deepcopy
from typing import Any

@dataclass
class ClipManagerHeadless:
    clips: list[dict] = field(default_factory=list)
    _undo_stack: list[list[dict]] = field(default_factory=list, repr=False)
    _redo_stack: list[list[dict]] = field(default_factory=list, repr=False)
    MAX_UNDO: int = 50

    def _snapshot(self):
        self._undo_stack.append(deepcopy(self.clips))
        if len(self._undo_stack) > self.MAX_UNDO:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    def reorder(self, from_idx: int, to_idx: int):
        self._snapshot()
        clip = self.clips.pop(from_idx)
        self.clips.insert(to_idx, clip)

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

    def split(self, idx: int, at_time: float) -> None:
        """Split clip at `at_time` seconds, producing two clips."""
        self._snapshot()
        clip = self.clips[idx]
        left = {**clip, "trim_end": clip.get("trim_start", 0) + at_time}
        right = {**clip, "trim_start": clip.get("trim_start", 0) + at_time}
        self.clips[idx:idx+1] = [left, right]
```

**Integration in University:**
```python
# pages/04_Timeline_Editor.py
import streamlit as st
from core.clip_manager_headless import ClipManagerHeadless

if "clip_manager" not in st.session_state:
    st.session_state.clip_manager = ClipManagerHeadless(clips=load_scenes())

col1, col2 = st.columns(2)
with col1:
    if st.button("↩ Undo") and st.session_state.clip_manager.undo():
        st.rerun()
with col2:
    if st.button("↪ Redo") and st.session_state.clip_manager.redo():
        st.rerun()
```

---

### 3. 🔍 Scene Auto-Detection → Lecture Segmentation

**Problem:** The University currently has no automated way to find scene boundaries in a rendered lecture video. Instructors must manually define scenes.

**What this repo has:**
- `core/scene_detector.py` — wraps PySceneDetect (`scenedetect` package) for content-adaptive scene boundary detection

**Proposed Port:**
Expose as a standalone function (no Qt) callable from the Timeline Editor:

```python
# University-side adapter (core/scene_detector_adapter.py)
from scenedetect import open_video, SceneManager
from scenedetect.detectors import ContentDetector, ThresholdDetector

def detect_lecture_scenes(video_path: str, threshold: float = 27.0) -> list[dict]:
    """
    Returns list of scenes: [{"start_sec": float, "end_sec": float, "frame_start": int}, ...]
    Uses ContentDetector — good for slide-change cuts in lectures.
    """
    video = open_video(video_path)
    scene_manager = SceneManager()
    scene_manager.add_detector(ContentDetector(threshold=threshold))
    scene_manager.detect_scenes(video)
    scene_list = scene_manager.get_scene_list()
    return [
        {
            "start_sec": s[0].get_seconds(),
            "end_sec": s[1].get_seconds(),
            "frame_start": s[0].get_frames(),
            "frame_end": s[1].get_frames(),
        }
        for s in scene_list
    ]
```

**Integration in University** (`pages/04_Timeline_Editor.py`):
```python
if st.button("🔍 Find Scene Cuts"):
    video_path = st.session_state.get("rendered_video_path")
    if video_path:
        with st.spinner("Detecting scenes..."):
            scenes = detect_lecture_scenes(video_path)
        st.session_state.clip_manager.clips = scenes
        st.success(f"Found {len(scenes)} scenes")
        st.rerun()
```

**Dependency to add to University's `requirements.txt`:**
```
scenedetect[opencv]>=0.6.3
```

---

### 4. 📝 Subtitle/Caption Export from Lecture Transcripts

**Problem:** The University synthesizes audio via edge-TTS in `media/audio_engine.py`, but there is no mechanism to export aligned subtitle files (`.vtt`, `.srt`) for accessibility or caption burn-in.

**What this repo has:**
- Subtitle import/alignment code for VTT/SRT/SBV formats aligned to clip timecodes

**Proposed Port:**
Write a `CaptionExporter` that consumes timing metadata from the edge-TTS synthesis step:

```python
# University-side new file (media/caption_exporter.py)
import datetime

class CaptionExporter:
    """Generates WebVTT / SRT caption files from lecture TTS timing data."""

    def __init__(self, segments: list[dict]):
        """
        segments: [{"text": str, "start": float, "end": float}, ...]
        Sourced from edge-TTS word boundary events in audio_engine.py
        """
        self.segments = segments

    def to_webvtt(self) -> str:
        lines = ["WEBVTT", ""]
        for i, seg in enumerate(self.segments, 1):
            lines.append(str(i))
            lines.append(f"{self._fmt(seg['start'])} --> {self._fmt(seg['end'])}")
            lines.append(seg["text"])
            lines.append("")
        return "\n".join(lines)

    def to_srt(self) -> str:
        lines = []
        for i, seg in enumerate(self.segments, 1):
            lines.append(str(i))
            lines.append(f"{self._fmt_srt(seg['start'])} --> {self._fmt_srt(seg['end'])}")
            lines.append(seg["text"])
            lines.append("")
        return "\n".join(lines)

    @staticmethod
    def _fmt(seconds: float) -> str:
        td = datetime.timedelta(seconds=seconds)
        total_ms = int(td.total_seconds() * 1000)
        h, rem = divmod(total_ms, 3_600_000)
        m, rem = divmod(rem, 60_000)
        s, ms = divmod(rem, 1000)
        return f"{h:02}:{m:02}:{s:02}.{ms:03}"

    @staticmethod
    def _fmt_srt(seconds: float) -> str:
        td = datetime.timedelta(seconds=seconds)
        total_ms = int(td.total_seconds() * 1000)
        h, rem = divmod(total_ms, 3_600_000)
        m, rem = divmod(rem, 60_000)
        s, ms = divmod(rem, 1000)
        return f"{h:02}:{m:02}:{s:02},{ms:03}"
```

**Required change in `media/audio_engine.py`:**
Capture `WordBoundary` events from edge-TTS and store as `{"text": word, "start": offset_sec, "end": offset_sec + duration_sec}` alongside each synthesized audio segment.

---

### 5. 🖥️ Proxy Preview for Timeline Editor

**Problem:** Loading full-resolution lecture videos (1080p+) for scrubbing/preview in the Streamlit Timeline Editor is slow and memory-intensive.

**What this repo has:**
- `core/proxy_manager.py` — generates 480p H.264 proxy files via FFmpeg for smooth preview playback

**Proposed Port:**
A lightweight `ProxyManager` (no Qt):

```python
# University-side adapter (core/proxy_manager_adapter.py)
import subprocess, os, hashlib

PROXY_DIR = ".proxy_cache"

def get_or_create_proxy(video_path: str, height: int = 480) -> str:
    """
    Returns path to a 480p proxy. Creates it if not cached.
    Cache key: MD5 of source path + mtime.
    """
    os.makedirs(PROXY_DIR, exist_ok=True)
    mtime = str(os.path.getmtime(video_path))
    cache_key = hashlib.md5(f"{video_path}{mtime}".encode()).hexdigest()[:12]
    proxy_path = os.path.join(PROXY_DIR, f"proxy_{cache_key}.mp4")
    if not os.path.exists(proxy_path):
        cmd = [
            "ffmpeg", "-y", "-i", video_path,
            "-vf", f"scale=-2:{height}",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
            "-c:a", "aac", "-b:a", "64k",
            proxy_path
        ]
        subprocess.run(cmd, check=True, capture_output=True)
    return proxy_path
```

**Integration:** In `pages/04_Timeline_Editor.py`, call `get_or_create_proxy(full_res_path)` before passing the video path to `st.video()`.

---

### 6. ⚡ GPU Acceleration for Video Render

**Problem:** `media/video/encoder.py` uses CPU-only MoviePy rendering. Lecture renders are slow on machines with capable GPUs.

**What this repo has:**
- GPU-aware codec fallback chain in the FFmpeg wrapper: tries NVENC → VAAPI → libx264

**Proposed Port:**
Add a `detect_hw_encoder()` utility and integrate into `media/video/encoder.py`:

```python
# media/hw_detect.py
import subprocess

def detect_hw_encoder() -> str:
    """Returns the best available H.264 encoder: h264_nvenc, h264_vaapi, or libx264."""
    for enc in ["h264_nvenc", "h264_vaapi"]:
        result = subprocess.run(
            ["ffmpeg", "-hide_banner", "-encoders"],
            capture_output=True, text=True
        )
        if enc in result.stdout:
            # Verify it actually works (driver may be absent)
            test = subprocess.run(
                ["ffmpeg", "-y", "-f", "lavfi", "-i", "nullsrc=s=64x64:d=1",
                 "-c:v", enc, "-f", "null", "-"],
                capture_output=True
            )
            if test.returncode == 0:
                return enc
    return "libx264"
```

**Integration in `media/video/encoder.py`:**
```python
from media.hw_detect import detect_hw_encoder

def render_video(scenes, output_path, use_gpu=True):
    encoder = detect_hw_encoder() if use_gpu else "libx264"
    # pass encoder to ffmpeg subprocess or MoviePy's ffmpeg_params
    ...
```

---

### 7. ⏱️ ETA Progress UX for Batch Render

**Problem:** `pages/05_Batch_Render.py` uses a plain `st.progress()` with no ETA or user guidance while long renders run.

**What this repo has:**
- Rotating help tips + ETA calculation tied to FFmpeg progress output (`out_time` field in `-progress pipe:1`)

**Proposed Port (pure Python, Streamlit-compatible):**

```python
# ui/progress_ux.py
import time, random

RENDER_TIPS = [
    "💡 Tip: Add binaural beats to improve focus during study sessions.",
    "💡 Tip: Use the Timeline Editor to reorder scenes without re-rendering.",
    "💡 Tip: Batch render processes all lectures overnight automatically.",
    "💡 Tip: GPU acceleration (NVENC) can speed up rendering 5-10x.",
    "💡 Tip: Export captions (.vtt) for accessibility compliance.",
]

class ETAProgressTracker:
    def __init__(self, total_clips: int):
        self.total = total_clips
        self.start_time = time.time()
        self.completed = 0

    def update(self, completed: int):
        self.completed = completed

    def eta_seconds(self) -> float | None:
        if self.completed == 0:
            return None
        elapsed = time.time() - self.start_time
        rate = self.completed / elapsed   # clips per second
        remaining = self.total - self.completed
        return remaining / rate if rate > 0 else None

    def tip(self) -> str:
        return random.choice(RENDER_TIPS)

    def format_eta(self) -> str:
        eta = self.eta_seconds()
        if eta is None:
            return "Calculating..."
        m, s = divmod(int(eta), 60)
        return f"~{m}m {s}s remaining"
```

**Integration in `pages/05_Batch_Render.py`:**
```python
from ui.progress_ux import ETAProgressTracker

tracker = ETAProgressTracker(total_clips=len(batch))
progress_bar = st.progress(0)
status_text = st.empty()
tip_text = st.info(tracker.tip())

for i, clip in enumerate(batch):
    render_clip(clip)
    tracker.update(i + 1)
    progress_bar.progress((i + 1) / len(batch))
    status_text.text(f"Rendered {i+1}/{len(batch)} — {tracker.format_eta()}")
    if (i + 1) % 3 == 0:
        tip_text.info(tracker.tip())
```

---

### 8. 🤖 Agent-Driven Video Editing via Professor AI

**Problem:** The University's Professor AI (`llm/professor.py`) currently only generates lecture content (text, slides). It is not connected to the video editing pipeline — all scene structuring is manual.

**What this Video Editor enables:**
The Video Editor's segment model (`core/clip_manager.py`) + scene detector (`core/scene_detector.py`) provide a structured representation of video clips that an LLM can reason over.

**Proposed Integration:**

```python
# llm/video_editing_agent.py
from llm.professor import Professor
from core.clip_manager_headless import ClipManagerHeadless
from core.scene_detector_adapter import detect_lecture_scenes

SYSTEM_PROMPT = """
You are a video editing AI for educational lectures.
Given a list of detected scenes (start_sec, end_sec, estimated topic),
you will:
1. Suggest which scenes to cut (too short < 3s, likely mistakes).
2. Suggest an optimal scene order for pedagogical flow.
3. Generate a title for each scene based on content context.
Output JSON: {"cuts": [scene_idx, ...], "order": [idx, ...], "titles": {idx: "title"}}
"""

class VideoEditingAgent:
    def __init__(self, professor: Professor):
        self.professor = professor

    def analyze_scenes(self, scenes: list[dict], lecture_topic: str) -> dict:
        scene_summary = "\n".join(
            f"Scene {i}: {s['start_sec']:.1f}s–{s['end_sec']:.1f}s"
            for i, s in enumerate(scenes)
        )
        prompt = f"Lecture topic: {lecture_topic}\n\nDetected scenes:\n{scene_summary}"
        response = self.professor.chat(prompt, system=SYSTEM_PROMPT)
        import json
        return json.loads(response)

    def apply_suggestions(self, manager: ClipManagerHeadless, suggestions: dict):
        # Remove suggested cuts (reverse order to preserve indices)
        for idx in sorted(suggestions.get("cuts", []), reverse=True):
            manager._snapshot()
            del manager.clips[idx]
        # Apply suggested order
        order = suggestions.get("order", list(range(len(manager.clips))))
        manager._snapshot()
        manager.clips = [manager.clips[i] for i in order]
```

---

## Dependency Matrix

| Synergy | New University Dep | New GFVE Dep | Effort |
|---------|-------------------|--------------|--------|
| 1. FFmpeg Export | `ffmpeg` binary | — | Medium |
| 2. ClipManager Undo | — | — | Low |
| 3. Scene Detect | `scenedetect[opencv]` | — | Low |
| 4. Caption Export | — | — | Low |
| 5. Proxy Preview | `ffmpeg` binary | — | Low |
| 6. GPU Acceleration | `ffmpeg` binary | — | Low |
| 7. ETA Progress UX | — | — | Low |
| 8. Agent Editing | — | — | Medium |

---

## Proposed Collaboration Workflow

1. **GFVE maintainers**: Tag components intended for headless re-use with a `# PORTABLE: no-qt` comment block so the University team knows what's safe to copy without Qt.
2. **University maintainers**: Create `core/` and `media/` adapters as thin wrappers that match GFVE's API surface but use stdlib threading instead of Qt signals.
3. **Shared test fixtures**: A small shared `tests/fixtures/sample_lecture.mp4` (synthetic, 10s) can validate both the GFVE pipeline and the University adapter in CI.
4. **Issue tracking**: Link this issue to the University counterpart issue for bidirectional reference.

---

## Related Issues / Cross-References

- University implementation plan: `SSohumShah/The_God_Factory_University` → *🎬 Implementation Plan: Video Editor Engine Integration for Lecture Pipeline*
- GFVE export engine: `core/export_engine.py`
- GFVE clip manager: `core/clip_manager.py`
- GFVE scene detector: `core/scene_detector.py`
- GFVE proxy manager: `core/proxy_manager.py`
- GFVE FFmpeg wrapper: `utils/ffmpeg_wrapper.py`

---

*This issue was auto-generated by the GitHub Copilot CLI as part of a cross-repo synergy analysis.*
