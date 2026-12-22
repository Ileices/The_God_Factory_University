"""The video options every page shares (Lecture Studio, Batch Render), and the transcript shown under a video."""
from __future__ import annotations

import json
import re
from pathlib import Path

import streamlit as st

from core.database import get_setting, save_setting

AUTO = "Auto (priority order)"
CAPTIONS = {"burned": "On the video", "file": "As a separate file only", "off": "No captions"}
SIZES = {"854x480": "480p, fastest", "1280x720": "720p", "1920x1080": "1080p, slowest"}


def render_video_options(key: str) -> dict:
    """Show the options and save them when they change. Every option here changes the video."""
    try:
        cur = json.loads(get_setting("vfx_config", "{}")) or {}
    except (TypeError, ValueError):
        cur = {}
    a, b = st.columns(2)
    with a:
        modes = list(CAPTIONS)
        captions = st.selectbox("Captions", modes, index=modes.index(cur.get("captions", "burned")) if cur.get("captions") in modes else 0,
                                format_func=CAPTIONS.get, key=f"{key}_captions",
                                help="Captions follow the voice word by word. Subtitle files (.vtt and .srt) are saved next to the video as well.")
        size = f"{get_setting('video_width', '1280')}x{get_setting('video_height', '720')}"
        sizes = list(SIZES) + ([size] if size not in SIZES else [])
        new_size = st.selectbox("Video size", sizes, index=sizes.index(size), format_func=lambda s: SIZES.get(s, s), key=f"{key}_size")
        music = st.toggle("Quiet background sound", value=bool(cur.get("music", True)), key=f"{key}_music")
    with b:
        transitions = st.toggle("Dissolve between slides", value=bool(cur.get("transitions", True)), key=f"{key}_transitions")
        brand = st.toggle("Show the University's name", value=bool(cur.get("watermark", True)), key=f"{key}_brand")
        pictures = st.toggle("AI pictures behind the slides", value=bool(cur.get("ai_backgrounds", True)), key=f"{key}_ai",
                             help="Asks an image service (or ComfyUI) for a picture per scene. Slides with code, comparisons or diagrams stay plain, so they are readable.")
        provider = cur.get("preferred_image_provider", AUTO)
        if pictures:
            names = [AUTO]
            try:
                from media.diffusion.free_tier_cycler import get_all_providers
                names += [p["name"] for p in get_all_providers()]
            except Exception:  # noqa: BLE001 - the option list is a help, not a need
                pass
            provider = st.selectbox("Picture service", names, index=names.index(provider) if provider in names else 0, key=f"{key}_provider")
    new = {"captions": captions, "transitions": transitions, "watermark": brand, "music": music, "ai_backgrounds": pictures, "preferred_image_provider": provider}
    if any(cur.get(k) != v for k, v in new.items()):
        save_setting("vfx_config", json.dumps({**cur, **new}))
    if new_size != size:
        w, h = new_size.split("x")
        save_setting("video_width", w)
        save_setting("video_height", h)
    return new


def transcript_of(video: Path) -> str:
    """The words of a video, from its subtitle file, as paragraphs."""
    f = Path(video).with_suffix(".vtt")
    if not f.is_file():
        return ""
    lines = [ln for ln in f.read_text(encoding="utf-8").splitlines()
             if ln.strip() and "-->" not in ln and not ln.startswith(("WEBVTT", "NOTE"))]
    return re.sub(r"((?:[^.!?]+[.!?]\s+){4})", r"\1\n\n", " ".join(lines))


def show_video(video: Path) -> None:
    """The video with its transcript and subtitle download under it."""
    st.video(str(video))
    text = transcript_of(video)
    if text:
        with st.expander("Transcript"):
            st.markdown(text)
            st.download_button("Download subtitles (.srt)", Path(video).with_suffix(".srt").read_text(encoding="utf-8"),
                               file_name=Path(video).with_suffix(".srt").name, key=f"srt_{video}")
