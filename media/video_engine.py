"""Backward-compatible shim: the renderer is in media.video."""
from media.video.encoder import render_lecture, batch_render_all, reorder_and_render, storyboard

__all__ = ["render_lecture", "batch_render_all", "reorder_and_render", "storyboard"]
