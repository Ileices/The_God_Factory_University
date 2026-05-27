"""
ETA Progress UX for Batch Render — ported from The God Factory Video Editor.

Provides:
  - ETAProgressTracker: tracks clip render timing and estimates time remaining
  - RENDER_TIPS: rotating educational tips shown during long renders

Ported from: Ileices/The_God_Factory_Video_Editor progress dialog pattern
"""

from __future__ import annotations

import random
import time

RENDER_TIPS = [
    "💡 Tip: Add binaural beats in Settings to improve focus during study sessions.",
    "💡 Tip: Use the Timeline Editor to reorder scenes without re-rendering the whole lecture.",
    "💡 Tip: Batch render processes all lectures sequentially — schedule it overnight.",
    "💡 Tip: GPU acceleration (NVENC) can speed up rendering 5–10× on supported hardware.",
    "💡 Tip: Export caption files (.vtt) from the Timeline Editor for accessibility compliance.",
    "💡 Tip: The Professor AI can enrich narration before rendering for better educational content.",
    "💡 Tip: Use 960×540 resolution for faster renders; upgrade to 1280×720 for final release.",
    "💡 Tip: Proxy preview mode in the Timeline Editor lets you scrub without loading full-res video.",
    "💡 Tip: Scene auto-detection in the Timeline Editor finds cut points automatically.",
    "💡 Tip: The concat demuxer exports clips 50–100× faster when the codec matches the source.",
    "💡 Tip: Gamma 40Hz binaural beats are the most researched for peak cognitive performance.",
    "💡 Tip: You can run multiple Streamlit instances simultaneously on different ports.",
]


class ETAProgressTracker:
    """
    Tracks rendering progress and estimates time remaining.

    Usage in Streamlit batch render:

        tracker = ETAProgressTracker(total=len(queue))
        progress_bar = st.progress(0)
        status = st.empty()
        tip_box = st.info(tracker.tip())

        for i, lecture in enumerate(queue):
            render(lecture)
            tracker.tick()
            progress_bar.progress(tracker.fraction)
            status.text(f"Rendered {tracker.done}/{tracker.total} — {tracker.format_eta()}")
            if tracker.done % 3 == 0:
                tip_box.info(tracker.tip())
    """

    def __init__(self, total: int):
        self.total = max(total, 1)
        self.done = 0
        self._start = time.monotonic()
        self._lap_times: list[float] = []

    def tick(self) -> None:
        """Call after each item completes."""
        self._lap_times.append(time.monotonic())
        self.done += 1

    @property
    def fraction(self) -> float:
        """Progress as 0.0–1.0."""
        return self.done / self.total

    @property
    def percent(self) -> int:
        return int(self.fraction * 100)

    def eta_seconds(self) -> float | None:
        """Estimated seconds remaining, or None if insufficient data."""
        if self.done == 0:
            return None
        elapsed = time.monotonic() - self._start
        rate = self.done / elapsed  # items per second
        remaining = self.total - self.done
        return remaining / rate if rate > 0 else None

    def format_eta(self) -> str:
        """Human-readable ETA string."""
        eta = self.eta_seconds()
        if eta is None:
            return "Calculating…"
        if eta < 5:
            return "Almost done…"
        m, s = divmod(int(eta), 60)
        h, m = divmod(m, 60)
        if h > 0:
            return f"~{h}h {m}m remaining"
        if m > 0:
            return f"~{m}m {s}s remaining"
        return f"~{s}s remaining"

    def elapsed_str(self) -> str:
        """Human-readable elapsed time string."""
        elapsed = int(time.monotonic() - self._start)
        m, s = divmod(elapsed, 60)
        return f"{m}m {s}s elapsed" if m else f"{s}s elapsed"

    def tip(self) -> str:
        """Return a random rotating tip (changes each call)."""
        return random.choice(RENDER_TIPS)

    def status_line(self) -> str:
        """One-liner for display: 'Rendered 3/10 (30%) — ~4m 15s remaining'"""
        return f"Rendered {self.done}/{self.total} ({self.percent}%) — {self.format_eta()}"
