"""One scene, or ten seconds of a long one, as a piece of video. Runs as a program of its own, so scenes are drawn on all processor cores at once.

    python -m media.video.segment        reads one job file name a line, answers one JSON line for each

A slide changes about 80 times in 40 seconds, but a video has 1000 pictures in that time. So every different picture is
drawn once, turned into the encoder's own colours once, and then only repeated; when just the spoken word moves on, only
the caption band is drawn again. All pieces are written with the same settings and without reordered frames, so they are
joined by putting them one after the other, without encoding again.

This file knows nothing of the database or the settings: a job has everything it needs.
"""
from __future__ import annotations

import bisect
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Iterator

import numpy as np
from PIL import Image, ImageDraw

from media.captions import Cue, Word
from media.video.look import CAPTION_TOP, INK, reveal_times
from media.video.slides import Slide, draw_caption

FADE, BLEND = 0.28, 0.35   # seconds: a new part appears; one slide becomes the next
STEPS = 6                  # pictures in a fade
# RGB to the colours of HD video (BT.709, limited range), as Pillow's 3x4 matrix
_YUV = (0.1826, 0.6142, 0.0620, 16.0, -0.1006, -0.3386, 0.4392, 128.0, 0.4392, -0.3989, -0.0403, 128.0)


def ffmpeg_exe() -> str:
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def quiet() -> dict[str, Any]:
    return {"creationflags": 0x08000000} if os.name == "nt" else {}


class Pictures:
    """A scene's pictures: which one is shown at a time, and drawing it."""

    def __init__(self, job: dict):
        self.j = job
        self.W, self.H, self.dur, self.burn = job["W"], job["H"], job["dur"], job.get("burn", True)
        self.slide = self._slide(job)
        self.words = [Word(*w) for w in job["words"]]
        self.cues = [Cue(c[0], c[1], [Word(*w) for w in c[2]], c[3]) for c in job["cues"]]
        self.starts = [c.start for c in self.cues]
        self.at = reveal_times(self.slide.parts, self.words, self.dur)
        if self.slide.layout in ("code", "terminal", "definition", "equation") and self.at:
            self.at[0] = 0.0
        self.band = int(self.H * CAPTION_TOP) // 2 * 2
        self.before = self._slide(job["prev"] | {"W": self.W, "H": self.H}).stage(99) if job.get("prev") else None
        self._mixed: tuple[Any, Image.Image] = (None, self.slide.base)

    @staticmethod
    def _slide(j: dict) -> Slide:
        im = None
        if j.get("image"):
            try:
                im = Image.open(j["image"])
                im.load()
            except OSError:
                im = None
        return Slide(j["spec"], j["lecture"], j["W"], j["H"], j["index"], j["total"], im, j.get("brand", ""))

    def key(self, t: float) -> tuple[int, int, int, int, int]:
        n = bisect.bisect_right(self.at, t)
        mix = min(STEPS, int((t - self.at[n - 1]) / FADE * STEPS) + 1) if n else STEPS
        old = min(STEPS, int(t / BLEND * STEPS) + 1) if self.before is not None else STEPS
        ci = bisect.bisect_right(self.starts, t) - 1 if self.burn else -1
        if ci < 0 or t > self.cues[ci].end:
            return n, mix, old, -1, 0
        return n, mix, old, ci, sum(1 for w in self.cues[ci].words if w.start <= t + 0.03) - 1

    def picture(self, n: int, mix: int, old: int) -> Image.Image:
        """The slide without its caption."""
        if self._mixed[0] != (n, mix, old):
            im = self.slide.stage(n)
            if mix < STEPS and n:
                im = Image.blend(self.slide.stage(n - 1), im, mix / STEPS)
            if old < STEPS and self.before is not None:
                im = Image.blend(self.before, im, old / STEPS)
            self._mixed = ((n, mix, old), im)
        return self._mixed[1]

    def caption(self, base: Image.Image, ci: int, wi: int) -> Image.Image:
        """The caption band of the picture, with the caption in it."""
        im = base.crop((0, self.band, self.W, self.H))
        if ci >= 0:
            draw_caption(im, self.cues[ci], wi, self.W, self.H, self.band)
        return im

    def still(self, t: float) -> Image.Image:
        """The whole picture at a time, for posters, storyboards and tests."""
        n, mix, old, ci, wi = self.key(t)
        im = self.picture(n, mix, old).copy()
        im.paste(self.caption(im, ci, wi), (0, self.band))
        return im


def _planes(im: Image.Image) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    y, u, v = im.convert("RGB", _YUV).split()
    return np.asarray(y), np.asarray(u.reduce(2)), np.asarray(v.reduce(2))


def frames(job: dict) -> Iterator[tuple[memoryview, bool]]:
    """Every frame of the job's part of the scene as yuv420p, and whether it is a new picture."""
    p = Pictures(job)
    W, H, fps = p.W, p.H, job["fps"]
    buf = np.zeros(W * H * 3 // 2, np.uint8)
    Y = buf[:W * H].reshape(H, W)
    U = buf[W * H:W * H * 5 // 4].reshape(H // 2, W // 2)
    V = buf[W * H * 5 // 4:].reshape(H // 2, W // 2)
    bar = (H - max(2, int(H * 0.009))) // 2 * 2
    ink = Image.new("RGB", (2, 2), INK["accent"][:3]).convert("RGB", _YUV).getpixel((0, 0))
    dim = Image.new("RGB", (2, 2), (28, 38, 68)).convert("RGB", _YUV).getpixel((0, 0))
    last: tuple | None = None
    a, full = job.get("start", 0.0), max(job.get("full") or p.dur, 0.1)
    for i in range(job.get("first", 0), job.get("first", 0) + job["frames"]):
        t = i / fps
        k = p.key(t)
        if k != last:
            im = p.picture(*k[:3])
            if last is None or k[:3] != last[:3]:
                Y[:], U[:], V[:] = _planes(im)
            y, u, v = _planes(p.caption(im, k[3], k[4]))
            Y[p.band:], U[p.band // 2:], V[p.band // 2:] = y, u, v
        x = int(W * min((a + t) / full, 1.0)) // 2 * 2
        for plane, c, q in ((Y, 0, 1), (U, 1, 2), (V, 2, 2)):
            plane[bar // q:, :x // q] = ink[c]
            plane[bar // q:, x // q:] = dim[c]
        yield memoryview(buf), k != last
        last = k


def encode(job: dict) -> dict[str, Any]:
    """Write one scene as a bare H.264 stream."""
    t0 = time.time()
    out = Path(job["out"])
    part = out.with_name(out.name + f".{os.getpid()}.part")
    cmd = [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{job['W']}x{job['H']}", "-r", str(job["fps"]),
           "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-i", "-", "-an", *job["encoder"], "-pix_fmt", "yuv420p", "-bf", "0", "-g", str(job["fps"] * 10),
           "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-f", "h264", str(part)]
    drawn = 0
    with tempfile.TemporaryFile() as err:
        pr = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err, bufsize=0, **quiet())
        try:
            for data, new in frames(job):
                drawn += new
                pr.stdin.write(data)
            pr.stdin.close()
        except OSError:  # the encoder ended early; its own words say why
            pass
        except BaseException:
            pr.kill()
            raise
        finally:
            code = pr.wait()
        if code != 0:
            err.seek(0)
            part.unlink(missing_ok=True)
            raise RuntimeError(f"encoder: {err.read().decode('utf-8', 'replace').strip()[-300:] or code}")
    os.replace(part, out)
    return {"ok": True, "frames": job["frames"], "pictures": drawn, "s": round(time.time() - t0, 2)}


def main() -> None:
    out = sys.stdout
    sys.stdout = sys.stderr  # nothing but answers goes to the caller
    for line in sys.stdin:
        name = line.strip()
        if not name:
            continue
        try:
            res = encode(json.loads(Path(name).read_text(encoding="utf-8")))
        except Exception as e:  # the caller tries again, or without this scene
            res = {"ok": False, "error": f"{type(e).__name__}: {e}"[:400]}
        out.write(json.dumps(res) + "\n")
        out.flush()


def sheet(jobs: list[dict], columns: int = 4) -> Image.Image:
    """All scenes on one page, each with everything it shows: to look a video over without rendering it."""
    w, h = 480, 270
    rows = (len(jobs) + columns - 1) // columns
    page = Image.new("RGB", (columns * (w + 12) + 12, rows * (h + 12) + 12), (32, 36, 44))
    for i, j in enumerate(jobs):
        p = Pictures({**j, "prev": None})
        cue = max(p.cues, key=lambda c: len(c.words), default=None)
        im = p.slide.stage(99).copy()
        if cue is not None and p.burn:
            im.paste(p.caption(im, p.cues.index(cue), len(cue.words) // 2), (0, p.band))
        x, y = 12 + (i % columns) * (w + 12), 12 + (i // columns) * (h + 12)
        page.paste(im.resize((w, h), Image.LANCZOS), (x, y))
        ImageDraw.Draw(page).text((x + 6, y + 4), str(j.get("block_id", i + 1)), fill=(255, 203, 92))
    return page


if __name__ == "__main__":
    main()
