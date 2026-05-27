"""
Caption exporter — generates WebVTT and SRT files from TTS timing data.

Ported from: Ileices/The_God_Factory_Video_Editor subtitle alignment logic.

Usage:
    from media.caption_exporter import CaptionExporter

    # segments come from synth_tts_with_timing() in audio_engine.py
    exporter = CaptionExporter(segments)
    Path("lecture.vtt").write_text(exporter.to_webvtt())
    Path("lecture.srt").write_text(exporter.to_srt())
"""

from __future__ import annotations

import datetime
from pathlib import Path


class CaptionExporter:
    """
    Generates WebVTT and SRT caption files from a list of timed text segments.

    Each segment dict must contain:
        text   (str)   — the spoken text for this segment
        start  (float) — start time in seconds
        end    (float) — end time in seconds

    Segments are typically produced by synth_tts_with_timing() in audio_engine.py,
    which captures edge-TTS WordBoundary events.
    """

    def __init__(self, segments: list[dict]):
        """
        Args:
            segments: list of {"text": str, "start": float, "end": float}
        """
        self.segments = [s for s in segments if s.get("text", "").strip()]

    # ── Output formats ────────────────────────────────────────────────────────

    def to_webvtt(self) -> str:
        """Generate a WebVTT caption string."""
        lines = ["WEBVTT", ""]
        for i, seg in enumerate(self.segments, 1):
            lines.append(str(i))
            lines.append(f"{self._fmt_vtt(seg['start'])} --> {self._fmt_vtt(seg['end'])}")
            lines.append(seg["text"].strip())
            lines.append("")
        return "\n".join(lines)

    def to_srt(self) -> str:
        """Generate an SRT caption string."""
        lines = []
        for i, seg in enumerate(self.segments, 1):
            lines.append(str(i))
            lines.append(f"{self._fmt_srt(seg['start'])} --> {self._fmt_srt(seg['end'])}")
            lines.append(seg["text"].strip())
            lines.append("")
        return "\n".join(lines)

    def save(self, base_path: str | Path, formats: tuple[str, ...] = ("vtt", "srt")) -> dict[str, Path]:
        """
        Write caption files to disk.

        Args:
            base_path: Path without extension, e.g. "exports/lecture_01"
            formats:   Which formats to write: "vtt", "srt", or both

        Returns:
            dict mapping format name to written Path
        """
        base = Path(base_path)
        written: dict[str, Path] = {}
        if "vtt" in formats:
            vtt_path = base.with_suffix(".vtt")
            vtt_path.parent.mkdir(parents=True, exist_ok=True)
            vtt_path.write_text(self.to_webvtt(), encoding="utf-8")
            written["vtt"] = vtt_path
        if "srt" in formats:
            srt_path = base.with_suffix(".srt")
            srt_path.parent.mkdir(parents=True, exist_ok=True)
            srt_path.write_text(self.to_srt(), encoding="utf-8")
            written["srt"] = srt_path
        return written

    # ── Merge helpers ─────────────────────────────────────────────────────────

    @classmethod
    def from_word_boundaries(
        cls,
        boundaries: list[dict],
        words_per_segment: int = 8,
    ) -> "CaptionExporter":
        """
        Build a CaptionExporter from raw edge-TTS WordBoundary events,
        grouping words into readable caption lines.

        Args:
            boundaries:      List of {"word": str, "offset_ms": int, "duration_ms": int}
                             as returned by synth_tts_with_timing().
            words_per_segment: How many words to group per caption cue.

        Returns:
            CaptionExporter with grouped segments.
        """
        if not boundaries:
            return cls([])

        segments: list[dict] = []
        chunk: list[dict] = []

        for wb in boundaries:
            chunk.append(wb)
            if len(chunk) >= words_per_segment:
                segments.append(_chunk_to_segment(chunk))
                chunk = []

        if chunk:
            segments.append(_chunk_to_segment(chunk))

        return cls(segments)

    # ── Private time formatters ───────────────────────────────────────────────

    @staticmethod
    def _fmt_vtt(seconds: float) -> str:
        """Format seconds as WebVTT timestamp: HH:MM:SS.mmm"""
        total_ms = int(seconds * 1000)
        h, rem = divmod(total_ms, 3_600_000)
        m, rem = divmod(rem, 60_000)
        s, ms = divmod(rem, 1_000)
        return f"{h:02}:{m:02}:{s:02}.{ms:03}"

    @staticmethod
    def _fmt_srt(seconds: float) -> str:
        """Format seconds as SRT timestamp: HH:MM:SS,mmm"""
        total_ms = int(seconds * 1000)
        h, rem = divmod(total_ms, 3_600_000)
        m, rem = divmod(rem, 60_000)
        s, ms = divmod(rem, 1_000)
        return f"{h:02}:{m:02}:{s:02},{ms:03}"


def _chunk_to_segment(chunk: list[dict]) -> dict:
    """Convert a list of word-boundary events into a single caption segment."""
    start_ms = chunk[0]["offset_ms"]
    last = chunk[-1]
    end_ms = last["offset_ms"] + last.get("duration_ms", 500)
    text = " ".join(wb["word"] for wb in chunk)
    return {
        "text": text,
        "start": start_ms / 1000.0,
        "end": end_ms / 1000.0,
    }
