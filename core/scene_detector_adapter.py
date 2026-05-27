"""
Scene detector adapter — wraps PySceneDetect for lecture video segmentation.

Ported from: Ileices/The_God_Factory_Video_Editor → god_factory_editor/core/scene_detector.py

Provides detect_lecture_scenes() which returns a list of scene dicts
compatible with the University's scene_blocks format:
    [{"start_sec": float, "end_sec": float, "duration_s": float, ...}, ...]

Requires: scenedetect[opencv]>=0.6.3  (add to requirements.txt)
"""

from __future__ import annotations

import logging
from pathlib import Path

log = logging.getLogger(__name__)


def detect_lecture_scenes(
    video_path: str | Path,
    threshold: float = 27.0,
    min_scene_len_sec: float = 2.0,
) -> list[dict]:
    """
    Detect scene boundaries in a lecture video using content-adaptive detection.

    Uses PySceneDetect's ContentDetector, which works well for slide-transition
    cuts common in screen-recorded lecture videos. For talking-head footage with
    few cuts, try a lower threshold (e.g. 15.0).

    Args:
        video_path:        Path to the video file.
        threshold:         Sensitivity for ContentDetector (lower = more cuts).
                           27.0 is the library default; 15–20 for lecture slides.
        min_scene_len_sec: Minimum scene length in seconds; shorter scenes are merged.

    Returns:
        List of scene dicts with keys:
            start_sec    (float) — scene start in seconds
            end_sec      (float) — scene end in seconds
            duration_s   (float) — scene duration in seconds
            frame_start  (int)   — start frame number
            frame_end    (int)   — end frame number
            block_id     (str)   — auto-generated e.g. "auto_scene_001"

    Raises:
        ImportError  if scenedetect is not installed
        FileNotFoundError if video_path does not exist
    """
    try:
        from scenedetect import open_video, SceneManager
        from scenedetect.detectors import ContentDetector
    except ImportError as exc:
        raise ImportError(
            "PySceneDetect is required for scene detection. "
            "Install it with: pip install scenedetect[opencv]"
        ) from exc

    video_path = Path(video_path)
    if not video_path.exists():
        raise FileNotFoundError(f"Video not found: {video_path}")

    log.info(f"Running scene detection on: {video_path.name} (threshold={threshold})")

    video = open_video(str(video_path))
    scene_manager = SceneManager()
    scene_manager.add_detector(
        ContentDetector(
            threshold=threshold,
            min_scene_len=max(1, int(min_scene_len_sec * _get_fps(video))),
        )
    )
    scene_manager.detect_scenes(video, show_progress=False)
    scene_list = scene_manager.get_scene_list()

    results: list[dict] = []
    for i, (start_tc, end_tc) in enumerate(scene_list):
        start_sec = start_tc.get_seconds()
        end_sec = end_tc.get_seconds()
        results.append({
            "block_id": f"auto_scene_{i + 1:03d}",
            "start_sec": round(start_sec, 3),
            "end_sec": round(end_sec, 3),
            "duration_s": round(end_sec - start_sec, 3),
            "duration_override_s": 0,
            "frame_start": start_tc.get_frames(),
            "frame_end": end_tc.get_frames(),
            "narration_script": "",
            "ambiance_prompt": f"Auto-detected scene {i + 1}",
        })

    log.info(f"Found {len(results)} scenes in {video_path.name}")
    return results


def _get_fps(video) -> float:
    """Extract FPS from a PySceneDetect video object, with fallback."""
    try:
        return video.frame_rate
    except AttributeError:
        return 30.0


def is_scenedetect_available() -> bool:
    """Return True if scenedetect package is importable."""
    try:
        import scenedetect  # noqa: F401
        return True
    except ImportError:
        return False
