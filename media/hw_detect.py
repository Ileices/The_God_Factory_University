"""
GPU hardware encoder detection — ported from The God Factory Video Editor.

Probes available FFmpeg encoders and verifies they actually work
(driver may be installed but GPU absent). Falls back gracefully.

Ported from: Ileices/The_God_Factory_Video_Editor → god_factory_editor/utils/ffmpeg_wrapper.py
"""

from __future__ import annotations

import subprocess
import logging

log = logging.getLogger(__name__)

_CACHED_ENCODER: str | None = None

# Preference order: NVIDIA → AMD/Intel (VAAPI on Linux) → Apple VT → CPU
_HW_CANDIDATES = [
    "h264_nvenc",    # NVIDIA
    "h264_amf",      # AMD (Windows)
    "h264_videotoolbox",  # Apple Silicon / macOS
    "h264_vaapi",    # AMD/Intel (Linux)
    "h264_qsv",      # Intel Quick Sync
]


def detect_hw_encoder(force_refresh: bool = False) -> str:
    """
    Return the best available H.264 encoder for this machine.

    Tries hardware encoders in preference order; verifies each works
    by running a 1-second null encode. Falls back to ``libx264`` if
    nothing hardware-accelerated is available.

    Results are cached after the first successful detection.
    """
    global _CACHED_ENCODER
    if _CACHED_ENCODER is not None and not force_refresh:
        return _CACHED_ENCODER

    # Get the list of encoders FFmpeg was compiled with
    try:
        result = subprocess.run(
            ["ffmpeg", "-hide_banner", "-encoders"],
            capture_output=True, text=True, timeout=10,
        )
        available_encoders = result.stdout
    except (FileNotFoundError, subprocess.TimeoutExpired):
        log.warning("FFmpeg not found — defaulting to libx264")
        _CACHED_ENCODER = "libx264"
        return _CACHED_ENCODER

    for enc in _HW_CANDIDATES:
        if enc not in available_encoders:
            continue
        # Encoder is compiled in — verify it actually works
        try:
            test = subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error",
                    "-y", "-f", "lavfi", "-i", "nullsrc=s=128x128:d=1",
                    "-c:v", enc, "-f", "null", "-",
                ],
                capture_output=True, timeout=15,
            )
            if test.returncode == 0:
                log.info(f"Hardware encoder selected: {enc}")
                _CACHED_ENCODER = enc
                return enc
        except subprocess.TimeoutExpired:
            log.warning(f"Encoder test timed out for {enc}, skipping")

    log.info("No hardware encoder available — using libx264")
    _CACHED_ENCODER = "libx264"
    return _CACHED_ENCODER


def is_ffmpeg_available() -> bool:
    """Return True if FFmpeg binary is on PATH."""
    try:
        subprocess.run(
            ["ffmpeg", "-version"],
            capture_output=True, timeout=5,
        )
        return True
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False
