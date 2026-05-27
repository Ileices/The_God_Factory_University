"""
FFmpeg-based lecture export engine for The God Factory University.

Replaces MoviePy for multi-scene lecture assembly. Uses the FFmpeg concat
demuxer (stream-copy mode) which is 50–100× faster than frame-level Python
re-encoding when the source clips already share a codec.

Falls back to full re-encode when sources differ in codec or when effects
require transcoding.

Ported from: Ileices/The_God_Factory_Video_Editor → god_factory_editor/core/export_engine.py
             QThread → threading.Thread (Streamlit-compatible, no Qt dependency)
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import threading
import time
import logging
from pathlib import Path
from typing import Callable

from media.hw_detect import detect_hw_encoder, is_ffmpeg_available

log = logging.getLogger(__name__)


class LectureExportEngine:
    """
    Assembles lecture video clips using FFmpeg.

    Modes:
        concat (default): Stream-copy all clips — lossless, near-instant.
                          All clips must share codec + resolution.
        reencode:         Re-encode with libx264 (or GPU encoder). Slower
                          but handles mixed codecs and applies filters.

    Usage:
        engine = LectureExportEngine(
            clips=[
                {"path": "scene_01.mp4", "trim_start": 0.0, "trim_end": 45.2},
                {"path": "scene_02.mp4", "trim_start": 0.0, "trim_end": 30.0},
            ],
            output_path="exports/lecture_01_final.mp4",
            on_progress=lambda pct, eta: print(f"{pct:.0%} done, ~{eta:.0f}s left"),
            on_done=lambda ok, err: print("Done!" if ok else f"Error: {err}"),
        )
        engine.start()
        # engine.cancel() to abort
    """

    def __init__(
        self,
        clips: list[dict],
        output_path: str | Path,
        mode: str = "concat",
        on_progress: Callable[[float, float | None], None] | None = None,
        on_done: Callable[[bool, str | None], None] | None = None,
        use_gpu: bool = True,
    ):
        """
        Args:
            clips:        List of dicts with keys:
                            path        (str)   — source video file
                            trim_start  (float) — start time in seconds (optional, default 0)
                            trim_end    (float) — end time in seconds (optional, default = full)
            output_path:  Where to write the assembled video.
            mode:         "concat" (stream-copy) or "reencode"
            on_progress:  Called with (fraction 0.0–1.0, eta_seconds | None)
            on_done:      Called with (success: bool, error_message: str | None)
            use_gpu:      Whether to probe for hardware encoders in reencode mode.
        """
        self.clips = clips
        self.output_path = Path(output_path)
        self.mode = mode
        self.on_progress = on_progress or (lambda *_: None)
        self.on_done = on_done or (lambda *_: None)
        self.use_gpu = use_gpu

        self._cancel_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._proc: subprocess.Popen | None = None

    # ── Public API ─────────────────────────────────────────────────────────────

    def start(self) -> None:
        """Start the export in a background thread."""
        if self._thread and self._thread.is_alive():
            return
        self._cancel_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def cancel(self) -> None:
        """Signal the engine to abort. Kills the running FFmpeg process."""
        self._cancel_event.set()
        if self._proc and self._proc.poll() is None:
            try:
                self._proc.kill()
            except OSError:
                pass

    def join(self, timeout: float | None = None) -> None:
        """Block until the export thread finishes."""
        if self._thread:
            self._thread.join(timeout=timeout)

    def validate(self) -> tuple[bool, str]:
        """
        Pre-flight check. Returns (ok, error_message).
        Call before start() to surface issues early.
        """
        if not is_ffmpeg_available():
            return False, "FFmpeg not found. Install FFmpeg and add it to PATH."
        if not self.clips:
            return False, "No clips provided for export."
        missing = [c["path"] for c in self.clips if not Path(c["path"]).exists()]
        if missing:
            return False, f"Source clips not found: {', '.join(missing[:3])}"
        if not self._check_disk_space():
            return False, "Insufficient disk space for export (need ~1.5× source size free)."
        return True, ""

    # ── Internal ───────────────────────────────────────────────────────────────

    def _run(self) -> None:
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            if self.mode == "concat":
                ok, err = self._run_concat()
            else:
                ok, err = self._run_reencode()
        except Exception as exc:
            log.exception("LectureExportEngine._run() raised unexpectedly")
            ok, err = False, str(exc)

        if self._cancel_event.is_set():
            ok, err = False, "Export cancelled."
            try:
                self.output_path.unlink(missing_ok=True)
            except OSError:
                pass

        self.on_done(ok, err)

    def _run_concat(self) -> tuple[bool, str | None]:
        """Stream-copy all clips using the FFmpeg concat demuxer."""
        tmp_list = Path(tempfile.mktemp(suffix=".txt"))
        try:
            with tmp_list.open("w", encoding="utf-8") as f:
                for clip in self.clips:
                    path = str(Path(clip["path"]).resolve()).replace("\\", "/")
                    f.write(f"file '{path}'\n")
                    trim_start = clip.get("trim_start")
                    trim_end = clip.get("trim_end")
                    if trim_start:
                        f.write(f"inpoint {trim_start}\n")
                    if trim_end:
                        f.write(f"outpoint {trim_end}\n")

            cmd = [
                "ffmpeg", "-y",
                "-f", "concat", "-safe", "0",
                "-i", str(tmp_list),
                "-c", "copy",
                "-movflags", "+faststart",
                str(self.output_path),
            ]
            return self._exec(cmd, total_duration=self._total_duration())
        finally:
            tmp_list.unlink(missing_ok=True)

    def _run_reencode(self) -> tuple[bool, str | None]:
        """Re-encode all clips with optional GPU acceleration."""
        encoder = detect_hw_encoder() if self.use_gpu else "libx264"

        # Trim individual clips to temp files, then concat
        tmp_dir = Path(tempfile.mkdtemp(prefix="gfu_export_"))
        segments: list[Path] = []
        try:
            for i, clip in enumerate(self.clips):
                if self._cancel_event.is_set():
                    return False, "Cancelled"
                seg_path = tmp_dir / f"seg_{i:04d}.mp4"
                cmd = ["ffmpeg", "-y"]
                trim_start = clip.get("trim_start")
                trim_end = clip.get("trim_end")
                if trim_start:
                    cmd += ["-ss", str(trim_start)]
                cmd += ["-i", str(clip["path"])]
                if trim_end and trim_start:
                    cmd += ["-t", str(trim_end - trim_start)]
                elif trim_end:
                    cmd += ["-t", str(trim_end)]
                cmd += [
                    "-c:v", encoder,
                    "-preset", "fast" if encoder == "libx264" else "p4",
                    "-crf", "18",
                    "-c:a", "aac", "-b:a", "128k",
                    str(seg_path),
                ]
                ok, err = self._exec(cmd)
                if not ok:
                    return False, err
                segments.append(seg_path)
                self.on_progress((i + 1) / (len(self.clips) + 1), None)

            # Concat the re-encoded segments
            tmp_list = tmp_dir / "concat.txt"
            with tmp_list.open("w") as f:
                for seg in segments:
                    f.write(f"file '{seg.resolve()}'\n")

            cmd = [
                "ffmpeg", "-y",
                "-f", "concat", "-safe", "0",
                "-i", str(tmp_list),
                "-c", "copy",
                "-movflags", "+faststart",
                str(self.output_path),
            ]
            return self._exec(cmd)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def _exec(
        self,
        cmd: list[str],
        total_duration: float | None = None,
    ) -> tuple[bool, str | None]:
        """Run an FFmpeg command, streaming stderr for progress updates."""
        log.debug(f"FFmpeg: {' '.join(cmd)}")
        try:
            self._proc = subprocess.Popen(
                cmd,
                stderr=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                text=True,
                bufsize=1,
            )
        except FileNotFoundError:
            return False, "FFmpeg executable not found."

        start_time = time.monotonic()
        last_time: float = 0.0

        for line in self._proc.stderr:  # type: ignore[union-attr]
            if self._cancel_event.is_set():
                self._proc.kill()
                return False, "Cancelled"
            # Parse out_time from FFmpeg progress output
            if line.startswith("out_time_ms="):
                try:
                    out_ms = int(line.split("=")[1].strip())
                    last_time = out_ms / 1_000_000.0
                    if total_duration and total_duration > 0:
                        fraction = min(last_time / total_duration, 1.0)
                        elapsed = time.monotonic() - start_time
                        eta = (elapsed / fraction - elapsed) if fraction > 0.01 else None
                        self.on_progress(fraction, eta)
                except (ValueError, ZeroDivisionError):
                    pass

        self._proc.wait()
        retcode = self._proc.returncode

        if retcode != 0:
            return False, f"FFmpeg exited with code {retcode}."
        self.on_progress(1.0, 0.0)
        return True, None

    def _total_duration(self) -> float:
        """Sum clip durations for progress calculation."""
        total = 0.0
        for clip in self.clips:
            start = clip.get("trim_start", 0.0) or 0.0
            end = clip.get("trim_end")
            if end and end > start:
                total += end - start
            else:
                # Try probing via ffprobe
                try:
                    probe = subprocess.run(
                        ["ffprobe", "-v", "error", "-show_entries",
                         "format=duration", "-of", "default=noprint_wrappers=1:nokey=1",
                         str(clip["path"])],
                        capture_output=True, text=True, timeout=10,
                    )
                    total += float(probe.stdout.strip())
                except Exception:
                    total += 60.0  # fallback estimate
        return total

    def _check_disk_space(self) -> bool:
        """Return True if there's enough free space (1.5× estimated output size)."""
        try:
            total_size = sum(
                Path(c["path"]).stat().st_size
                for c in self.clips
                if Path(c["path"]).exists()
            )
            free = shutil.disk_usage(str(self.output_path.parent)).free
            return free > total_size * 1.5
        except Exception:
            return True  # optimistic if we can't check
