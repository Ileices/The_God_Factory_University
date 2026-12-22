"""Which video encoder this computer has: the graphics card's when it works, else libx264.

The idea is from The God Factory Video Editor (utils/ffmpeg_wrapper.py). Every encoder is tried with the very options it is
used with, because each has its own words for "quality", and a driver can be there without the card.
"""
from __future__ import annotations

import os
import subprocess
from functools import lru_cache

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
