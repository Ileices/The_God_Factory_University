"""Which video encoder this computer has: the graphics card's when it works, else libx264.

The idea is from The God Factory Video Editor (utils/ffmpeg_wrapper.py). Every encoder is tried with the very options it is
used with, because each has its own words for "quality", and a driver can be there without the card.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from functools import lru_cache
from pathlib import Path

COMMON = ["-pix_fmt", "yuv420p", "-movflags", "+faststart"]
CPU = ("libx264", ["-preset", "veryfast", "-crf", "20", *COMMON])
CANDIDATES = [
    ("h264_nvenc", ["-preset", "p5", "-rc", "vbr", "-cq", "23", "-b:v", "0", *COMMON]),        # NVIDIA
    ("h264_qsv", ["-preset", "medium", "-global_quality", "22", *COMMON]),                      # Intel
    ("h264_amf", ["-quality", "quality", "-rc", "cqp", "-qp_i", "21", "-qp_p", "21", *COMMON]),  # AMD on Windows
    ("h264_videotoolbox", ["-q:v", "65", *COMMON]),                                              # Apple
]


def ffmpeg_exe() -> str:
    """The ffmpeg that comes with the University's packages (there is often none on the PATH)."""
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


@lru_cache(maxsize=1)
def best_encoder() -> tuple[str, list[str]]:
    """(codec, its options). GFU_ENCODER=cpu turns the graphics card off."""
    if os.environ.get("GFU_ENCODER", "").lower() == "cpu":
        return CPU
    # trying them takes seconds, and every render is a program of its own: the answer is kept for a day, for this ffmpeg
    memo = Path(tempfile.gettempdir()) / "gfu_video_encoder.json"
    try:
        known = json.loads(memo.read_text(encoding="utf-8"))
        if known["ffmpeg"] == ffmpeg_exe() and 0 <= time.time() - known["ts"] < 86400:
            return next((c for c in CANDIDATES if c[0] == known["codec"]), CPU)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        pass
    found = _try_all()
    try:
        memo.write_text(json.dumps({"ffmpeg": ffmpeg_exe(), "ts": time.time(), "codec": found[0]}), encoding="utf-8")
    except (OSError, RuntimeError):
        pass
    return found


def _try_all() -> tuple[str, list[str]]:
    flags = {"creationflags": 0x08000000} if os.name == "nt" else {}
    for codec, args in CANDIDATES:
        try:
            r = subprocess.run([ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:d=0.5:r=24",
                                "-vcodec", codec, "-preset", "medium", *args, "-f", "null", "-"], capture_output=True, stdin=subprocess.DEVNULL, timeout=20, **flags)
            if r.returncode == 0:
                return codec, args
        except (OSError, subprocess.TimeoutExpired, RuntimeError):
            continue
    return CPU
