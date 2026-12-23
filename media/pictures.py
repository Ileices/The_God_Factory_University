"""Pictures that show what is being said, or none.

A scene asks for a picture by naming a real, visible thing (on_screen: {"layout": "picture", "picture": "glacier valley in
Norway"}). It is looked for in this order:
    1. a photograph from Wikimedia Commons whose own title or description names the thing; its author and licence are
       written under it
    2. a picture made by an image model (ComfyUI or another provider), but only when a vision model that looks at it
       says it shows the thing
Without either the slide shows words. Ideas ("trust", "recursion") are never illustrated: earlier versions put an AI
picture behind every slide, and none of them had to do with the lecture.
"""
from __future__ import annotations

import base64
import hashlib
import html
import io
import json
import re
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from core.database import get_setting
from core.logger import log_error
from media.output_paths import get_video_cache_dir

API = "https://commons.wikimedia.org/w/api.php"
AGENT = {"User-Agent": "lecture-renderer/1.0"}
RETRY_DAYS = 7
_SMALL = {"the", "a", "an", "of", "in", "on", "at", "and", "with", "for", "from", "to", "by", "its", "real", "photo", "picture", "view", "close", "up"}


def _stems(text: str) -> set[str]:
    return {w[:5] for w in re.findall(r"[a-z0-9]{3,}", text.lower())} - {s[:5] for s in _SMALL}


def _fits(want: str, said: str) -> float:
    w = _stems(want)
    return len(w & _stems(said)) / len(w) if w else 0.0


def _plain(x: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", str(x or "")))).strip()


def commons(what: str, limit: int = 12) -> list[dict]:
    """Free photographs that name the thing, the best fitting first."""
    q = {"action": "query", "format": "json", "generator": "search", "gsrnamespace": "6", "gsrsearch": f"filetype:bitmap {what}", "gsrlimit": str(limit),
         "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata", "iiurlwidth": "1280"}
    with urllib.request.urlopen(urllib.request.Request(f"{API}?{urllib.parse.urlencode(q)}", headers=AGENT), timeout=15) as r:
        pages = (json.loads(r.read()).get("query") or {}).get("pages") or {}
    out = []
    for p in sorted(pages.values(), key=lambda x: x.get("index", 99)):
        info = (p.get("imageinfo") or [{}])[0]
        meta = {k: _plain(v.get("value")) for k, v in (info.get("extmetadata") or {}).items() if isinstance(v, dict)}
        lic = meta.get("LicenseShortName", "")
        if info.get("mime") not in ("image/jpeg", "image/png") or min(info.get("width", 0), info.get("height", 0)) < 500 or not re.search(r"cc|public domain|pdm|no restrictions", lic, re.I):
            continue
        title = re.sub(r"^File:|\.\w{3,4}$", "", p.get("title", "")).replace("_", " ")
        fit = max(_fits(what, title), 0.9 * _fits(what, title + " " + meta.get("ImageDescription", "") + " " + meta.get("Categories", "")))
        if fit >= 0.6:
            who = meta.get("Artist", "")[:50] or "unknown author"
            out.append({"url": info.get("thumburl") or info.get("url"), "fit": fit - 0.01 * p.get("index", 0), "credit": f"{who}, {lic}, Wikimedia Commons", "page": info.get("descriptionurl", "")})
    return sorted(out, key=lambda x: -x["fit"])


# ─── A second pair of eyes ────────────────────────────────────────────────────

def _vision() -> tuple[str, str]:
    """(Ollama address, a model there that can see), or empty."""
    if get_setting("picture_check", "1") == "0":
        return "", ""
    url = (get_setting("vision_url", "") or (get_setting("llm_base_url", "") if str(get_setting("llm_provider", "ollama")).lower() == "ollama" else "") or "http://127.0.0.1:11434").rstrip("/")
    url = re.sub(r"/v1$", "", url)
    want = get_setting("vision_model", "")
    try:
        with urllib.request.urlopen(f"{url}/api/tags", timeout=4) as r:
            names = [m["name"] for m in json.loads(r.read()).get("models", [])]
    except (OSError, ValueError, KeyError):
        return "", ""
    if want in names:
        return url, want
    for part in ("gemma3:4b", "gemma3:12b", "gemma3", "qwen2.5vl", "qwen3-vl", "llama3.2-vision", "minicpm-v", "llava", "moondream"):
        hit = next((n for n in names if n.startswith(part)), "")
        if hit:
            return url, hit
    return "", ""


def shows(image: bytes, what: str, eyes: tuple[str, str]) -> bool | None:
    """Does the picture show the thing? None = nobody could look."""
    if not eyes[1]:
        return None
    body = {"model": eyes[1], "stream": False, "options": {"temperature": 0, "num_predict": 120},
            "format": {"type": "object", "required": ["shows", "fits"], "properties": {"shows": {"type": "string"}, "fits": {"type": "boolean"}}},
            "messages": [{"role": "user", "images": [base64.b64encode(image).decode()],
                          "content": f"A teacher wants a picture of: {what}. In \"shows\" say in a few words what this picture really shows. \"fits\" is true only if a student would clearly recognise {what} in it, "
                                     "it is not a chart, a document, a logo or a page of text, and nothing in it is garbled or deformed."}]}
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{eyes[0]}/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"}), timeout=90) as r:
            return bool(json.loads(json.loads(r.read())["message"]["content"])["fits"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _small(data: bytes) -> bytes:
    from PIL import Image
    im = Image.open(io.BytesIO(data)).convert("RGB")
    im.thumbnail((1280, 1280))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=88)
    return out.getvalue()


# ─── Finding one ──────────────────────────────────────────────────────────────

def find(what: str, course_id: str = "", lecture_id: str = "", search: bool = True) -> tuple[Path | None, str]:
    """(picture file, credit) for a real thing. Answers are kept, also that there is none (for a week)."""
    what = re.sub(r"\s+", " ", str(what or "")).strip(" .")[:120]
    if not _stems(what):
        return None, ""
    folder = get_video_cache_dir() / "_pictures"
    name = hashlib.sha1(what.lower().encode()).hexdigest()[:20]
    img, note = folder / f"{name}.jpg", folder / f"{name}.json"
    try:
        known = json.loads(note.read_text(encoding="utf-8"))
        if known.get("credit") and img.is_file():
            return img, known["credit"]
        if not known.get("credit") and time.time() - known.get("ts", 0) < RETRY_DAYS * 86400:
            return None, ""
    except (OSError, ValueError):
        pass
    if not search:
        return None, ""
    folder.mkdir(parents=True, exist_ok=True)
    eyes, data, credit, reached = _vision(), b"", "", False
    try:
        for c in commons(what)[:3]:
            reached = True
            with urllib.request.urlopen(urllib.request.Request(c["url"], headers=AGENT), timeout=30) as r:
                got = _small(r.read(20_000_000))
            ok = shows(got, what, eyes)
            if ok or (ok is None and c["fit"] >= 0.75):
                data, credit = got, c["credit"]
                break
        reached = True
    except Exception as e:  # noqa: BLE001 - no picture is a normal outcome
        log_error(f"picture search for \"{what}\": {type(e).__name__}: {e}", category="diffusion", error_id="PICTURE_SEARCH")
    if not data and eyes[1] and get_setting("ai_pictures", "1") != "0":
        try:
            from media.diffusion.free_tier_cycler import SERVICES, make_picture
            path, maker = make_picture(f"{what}, realistic photograph, natural light, sharp, one clear subject")
            if path and Path(path).is_file():
                got = _small(Path(path).read_bytes())
                if shows(got, what, eyes):
                    data, credit = got, f"Picture made with AI ({SERVICES[maker][0].split(' on ')[0]})"
        except Exception as e:  # noqa: BLE001
            log_error(f"AI picture of \"{what}\": {type(e).__name__}: {e}", category="diffusion", error_id="PICTURE_AI")
    if data:
        img.write_bytes(data)
    if data or reached:
        note.write_text(json.dumps({"what": what, "credit": credit, "ts": time.time()}), encoding="utf-8")
    return (img, credit) if data else (None, "")


def add_pictures(blocks: list[dict], lecture: dict, search: bool = True) -> int:
    """Gives every scene that asks for a picture its file ("image_file", "image_credit"); returns how many were found."""
    want = [b for b in blocks if isinstance(b.get("on_screen"), dict) and b["on_screen"].get("layout") == "picture" and b["on_screen"].get("picture") and not b.get("image_file")]

    def one(b: dict) -> int:
        path, credit = find(b["on_screen"]["picture"], str(lecture.get("course_id") or ""), str(lecture.get("lecture_id") or ""), search)
        if path:
            b.update(image_file=str(path), image_credit=credit)
        return bool(path)
    if not want:
        return 0
    with ThreadPoolExecutor(max_workers=3) as pool:
        return sum(pool.map(one, want))
