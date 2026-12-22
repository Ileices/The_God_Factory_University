"""An ordered list of scenes with undo and redo (50 steps), for the Timeline Editor.

From The God Factory Video Editor's ClipManager (Ileices/The_God_Factory_Video_Editor), without its window toolkit.
A scene is the dict the renderer uses; every key it has is kept.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field


@dataclass
class ClipManagerHeadless:
    clips: list[dict] = field(default_factory=list)
    revision: int = 0  # changes when scenes move or come back: input fields named after it show the new state
    _undo_stack: list[list[dict]] = field(default_factory=list, repr=False)
    _redo_stack: list[list[dict]] = field(default_factory=list, repr=False)
    MAX_UNDO: int = 50

    def _snapshot(self) -> None:
        self._undo_stack.append(deepcopy(self.clips))
        del self._undo_stack[:-self.MAX_UNDO]
        self._redo_stack.clear()

    def _swap(self, source: list, target: list) -> bool:
        if not source:
            return False
        target.append(deepcopy(self.clips))
        self.clips = source.pop()
        self.revision += 1
        return True

    def undo(self) -> bool:
        return self._swap(self._undo_stack, self._redo_stack)

    def redo(self) -> bool:
        return self._swap(self._redo_stack, self._undo_stack)

    @property
    def can_undo(self) -> bool:
        return bool(self._undo_stack)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo_stack)

    def load(self, clips: list[dict]) -> None:
        """Start with these scenes; there is nothing to undo yet."""
        self.clips = deepcopy(clips)
        self._undo_stack.clear()
        self._redo_stack.clear()
        self.revision += 1

    def replace(self, clips: list[dict]) -> None:
        """Several changes at once, as one step to undo."""
        self._snapshot()
        self.clips = deepcopy(clips)
        self.revision += 1

    def update(self, index: int, **fields) -> bool:
        """Change fields of one scene. Nothing happens (and nothing to undo is made) when they already have these values."""
        if not 0 <= index < len(self.clips) or all(self.clips[index].get(k) == v for k, v in fields.items()):
            return False
        self._snapshot()
        self.clips[index].update(deepcopy(fields))
        return True

    def add(self, clip: dict, index: int | None = None) -> None:
        self._snapshot()
        self.clips.insert(len(self.clips) if index is None else index, deepcopy(clip))
        self.revision += 1

    def remove(self, index: int) -> dict | None:
        if not 0 <= index < len(self.clips):
            return None
        self._snapshot()
        self.revision += 1
        return self.clips.pop(index)

    def move(self, index: int, to: int) -> bool:
        if not (0 <= index < len(self.clips) and 0 <= to < len(self.clips)) or index == to:
            return False
        self._snapshot()
        self.clips.insert(to, self.clips.pop(index))
        self.revision += 1
        return True
