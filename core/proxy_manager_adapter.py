"""
Proxy manager adapter — generates low-res proxy videos for smooth scrubbing.

Ported from: Ileices/The_God_Factory_Video_Editor → god_factory_editor/core/proxy_manager.py

Creates a 480p (or configurable height) H.264 proxy using FFmpeg ultrafast
preset. Cache key is MD5(source_path + mtime) so stale proxies are
automatically invalidated when the source changes.

Usage:
    from core.proxy_manager_adapter import get_or_create_proxy, ProxyManager

    proxy_path = get_or_create_proxy("exports/lecture_01.mp4")
    st.video(proxy_path)
"""

from __future__ import annotations

import hashlib
import logging
import os
import subprocess
from pathlib import Path

log = logging.getLogger(__name__)

_DEFAULT_PROXY_DIR = Path(".proxy_cache")
_DEFAULT_HEIGHT = 480


def get_or_create_proxy(
    video_path: str | Path,
    height: int = _DEFAULT_HEIGHT,
    proxy_dir: str | Path | None = None,
) -> str:
    """
    Return path to a low-resolution proxy. Creates it if not cached.

    Args:
        video_path:  Source video file path.
        height:      Target height in pixels (width scales proportionally).
        proxy_dir:   Directory for proxy files. Defaults to .proxy_cache/ next to source.

    Returns:
        String path to the proxy file.

    Raises:
        FileNotFoundError if source video does not exist.
        RuntimeError if FFmpeg fails to create the proxy.
    """
    video_path = Path(video_path)
    if not video_path.exists():
        raise FileNotFoundError(f"Source video not found: {video_path}")

    if proxy_dir is None:
        proxy_dir = video_path.parent / ".proxy_cache"
    proxy_dir = Path(proxy_dir)
    proxy_dir.mkdir(parents=True, exist_ok=True)

    cache_key = _cache_key(video_path)
    proxy_path = proxy_dir / f"proxy_{cache_key}_{height}p.mp4"

    if proxy_path.exists() and proxy_path.stat().st_size > 0:
        log.debug(f"Proxy cache hit: {proxy_path.name}")
        return str(proxy_path)

    log.info(f"Generating {height}p proxy for: {video_path.name}")
    _generate_proxy(video_path, proxy_path, height)
    return str(proxy_path)


def _generate_proxy(source: Path, dest: Path, height: int) -> None:
    """Run FFmpeg to create the proxy."""
    cmd = [
        "ffmpeg", "-y",
        "-i", str(source),
        "-vf", f"scale=-2:{height}",
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-crf", "28",
        "-c:a", "aac",
        "-b:a", "64k",
        "-movflags", "+faststart",
        str(dest),
    ]
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            timeout=300,  # 5 min max for proxy gen
        )
        if result.returncode != 0:
            stderr = result.stderr.decode(errors="replace")[-500:]
            raise RuntimeError(f"FFmpeg proxy generation failed:\n{stderr}")
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("FFmpeg proxy generation timed out after 5 minutes.") from exc
    except FileNotFoundError as exc:
        raise RuntimeError(
            "FFmpeg not found. Install FFmpeg and ensure it is on PATH."
        ) from exc


def _cache_key(path: Path) -> str:
    """Generate a 12-char hex cache key from path + modification time."""
    mtime = str(path.stat().st_mtime)
    raw = f"{path.resolve()}{mtime}".encode()
    return hashlib.md5(raw).hexdigest()[:12]


def clear_proxy_cache(proxy_dir: str | Path | None = None) -> int:
    """
    Delete all proxy files in `proxy_dir`.

    Returns:
        Number of files deleted.
    """
    if proxy_dir is None:
        proxy_dir = _DEFAULT_PROXY_DIR
    proxy_dir = Path(proxy_dir)
    if not proxy_dir.exists():
        return 0
    count = 0
    for f in proxy_dir.glob("proxy_*.mp4"):
        try:
            f.unlink()
            count += 1
        except OSError:
            pass
    log.info(f"Cleared {count} proxy files from {proxy_dir}")
    return count


class ProxyManager:
    """
    Stateful proxy manager for managing multiple source videos.

    Useful when the Timeline Editor has multiple lecture videos open.
    """

    def __init__(self, proxy_dir: str | Path | None = None, height: int = _DEFAULT_HEIGHT):
        self.proxy_dir = Path(proxy_dir) if proxy_dir else _DEFAULT_PROXY_DIR
        self.height = height
        self._cache: dict[str, str] = {}

    def get(self, video_path: str | Path) -> str:
        """Return proxy path, creating if necessary. Caches result in-memory."""
        key = str(Path(video_path).resolve())
        if key not in self._cache:
            self._cache[key] = get_or_create_proxy(video_path, self.height, self.proxy_dir)
        return self._cache[key]

    def clear(self) -> int:
        self._cache.clear()
        return clear_proxy_cache(self.proxy_dir)
