"""How long a batch still takes, from how long the finished ones took. No Streamlit in here: a render thread may use it."""
from __future__ import annotations

import time


class ETAProgressTracker:
    def __init__(self, total: int):
        self.total = max(total, 1)
        self.done = 0
        self._start = time.monotonic()

    def tick(self) -> None:
        self.done += 1

    @property
    def fraction(self) -> float:
        return min(1.0, self.done / self.total)

    def eta_seconds(self) -> float | None:
        if not self.done:
            return None
        return (time.monotonic() - self._start) / self.done * (self.total - self.done)

    def format_eta(self) -> str:
        eta = self.eta_seconds()
        if eta is None:
            return "the time left is known after the first one"
        m, s = divmod(int(eta), 60)
        h, m = divmod(m, 60)
        return "almost done" if eta < 5 else f"about {h} h {m} min left" if h else f"about {m} min {s} s left" if m else f"about {s} s left"

    def status_line(self) -> str:
        return f"{self.done} of {self.total} done, {self.format_eta()}"
