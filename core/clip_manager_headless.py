"""
Headless ClipManager — pure-Python port of the Video Editor's ClipManager.

Provides snapshot-based undo/redo (50 steps), reorder, split, merge, and
CRUD on a list of scene-clip dicts. No Qt dependency — stores state in
Streamlit session_state via the caller.

Ported from: Ileices/The_God_Factory_Video_Editor → god_factory_editor/core/clip_manager.py
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class ClipManagerHeadless:
    """
    Manages an ordered list of scene-clip dicts with undo/redo.

    Each clip dict is expected to have at minimum:
        block_id       (str)  — unique scene identifier
        narration_script (str) — text for this scene
        duration_s     (float) — base duration in seconds
        duration_override_s (float) — user override (0 = use base)

    Additional keys are preserved transparently.
    """

    clips: list[dict] = field(default_factory=list)
    _undo_stack: list[list[dict]] = field(default_factory=list, repr=False)
    _redo_stack: list[list[dict]] = field(default_factory=list, repr=False)
    MAX_UNDO: int = 50

    # ── Snapshot ──────────────────────────────────────────────────────────────

    def _snapshot(self) -> None:
        self._undo_stack.append(deepcopy(self.clips))
        if len(self._undo_stack) > self.MAX_UNDO:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    # ── Undo / Redo ───────────────────────────────────────────────────────────

    def undo(self) -> bool:
        """Revert to previous state. Returns True if undo was possible."""
        if not self._undo_stack:
            return False
        self._redo_stack.append(deepcopy(self.clips))
        self.clips = self._undo_stack.pop()
        return True

    def redo(self) -> bool:
        """Re-apply undone state. Returns True if redo was possible."""
        if not self._redo_stack:
            return False
        self._undo_stack.append(deepcopy(self.clips))
        self.clips = self._redo_stack.pop()
        return True

    @property
    def can_undo(self) -> bool:
        return bool(self._undo_stack)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo_stack)

    # ── CRUD ──────────────────────────────────────────────────────────────────

    def add(self, clip: dict, index: Optional[int] = None) -> None:
        """Insert a clip at position `index` (default: append)."""
        self._snapshot()
        if index is None or index >= len(self.clips):
            self.clips.append(deepcopy(clip))
        else:
            self.clips.insert(index, deepcopy(clip))

    def remove(self, index: int) -> Optional[dict]:
        """Remove clip at `index`. Returns removed clip or None."""
        if not (0 <= index < len(self.clips)):
            return None
        self._snapshot()
        return self.clips.pop(index)

    def update(self, index: int, **kwargs) -> bool:
        """Update fields on clip at `index`. Returns False if index invalid."""
        if not (0 <= index < len(self.clips)):
            return False
        self._snapshot()
        self.clips[index].update(kwargs)
        return True

    # ── Reorder ───────────────────────────────────────────────────────────────

    def move_up(self, index: int) -> bool:
        """Move clip at `index` one position earlier."""
        if index <= 0 or index >= len(self.clips):
            return False
        self._snapshot()
        self.clips[index], self.clips[index - 1] = self.clips[index - 1], self.clips[index]
        return True

    def move_down(self, index: int) -> bool:
        """Move clip at `index` one position later."""
        if index < 0 or index >= len(self.clips) - 1:
            return False
        self._snapshot()
        self.clips[index], self.clips[index + 1] = self.clips[index + 1], self.clips[index]
        return True

    def reorder(self, from_idx: int, to_idx: int) -> bool:
        """Move clip from `from_idx` to `to_idx`."""
        n = len(self.clips)
        if not (0 <= from_idx < n and 0 <= to_idx < n):
            return False
        self._snapshot()
        clip = self.clips.pop(from_idx)
        self.clips.insert(to_idx, clip)
        return True

    def apply_order(self, new_order: list[int]) -> bool:
        """Reorder clips according to a list of indices. E.g. [2, 0, 1]."""
        if sorted(new_order) != list(range(len(self.clips))):
            return False
        self._snapshot()
        self.clips = [self.clips[i] for i in new_order]
        return True

    # ── Split / Merge ─────────────────────────────────────────────────────────

    def split(self, index: int, at_seconds: float) -> bool:
        """
        Split clip at `index` at `at_seconds` into two clips.
        The left clip ends at `at_seconds`; right clip starts at `at_seconds`.
        """
        if not (0 <= index < len(self.clips)):
            return False
        clip = self.clips[index]
        base_start = clip.get("trim_start", 0.0)
        base_end = clip.get("trim_end", clip.get("duration_s", 60.0))
        if not (base_start < at_seconds < base_end):
            return False
        self._snapshot()
        left = deepcopy(clip)
        right = deepcopy(clip)
        left["trim_end"] = at_seconds
        left["duration_s"] = at_seconds - base_start
        right["trim_start"] = at_seconds
        right["duration_s"] = base_end - at_seconds
        right["block_id"] = clip.get("block_id", f"scene_{index}") + "_b"
        self.clips[index : index + 1] = [left, right]
        return True

    def merge(self, start_idx: int, end_idx: int) -> bool:
        """
        Merge clips from `start_idx` to `end_idx` (inclusive) into one clip
        using the first clip's metadata and combined duration.
        """
        if not (0 <= start_idx <= end_idx < len(self.clips)):
            return False
        if start_idx == end_idx:
            return False
        self._snapshot()
        merged = deepcopy(self.clips[start_idx])
        total_dur = sum(
            c.get("duration_s", 0) for c in self.clips[start_idx : end_idx + 1]
        )
        merged["duration_s"] = total_dur
        merged["duration_override_s"] = 0
        narrations = [
            c.get("narration_script", "") for c in self.clips[start_idx : end_idx + 1]
            if c.get("narration_script")
        ]
        if narrations:
            merged["narration_script"] = " ".join(narrations)
        self.clips[start_idx : end_idx + 1] = [merged]
        return True

    # ── Bulk load ─────────────────────────────────────────────────────────────

    def load(self, clips: list[dict]) -> None:
        """Replace all clips without creating an undo snapshot (initial load)."""
        self.clips = deepcopy(clips)
        self._undo_stack.clear()
        self._redo_stack.clear()
