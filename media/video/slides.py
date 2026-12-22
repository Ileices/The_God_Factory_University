"""What a lecture scene shows: a designed slide whose parts appear as they are spoken, and its captions.

A scene can say what is on screen (scene["on_screen"]):
    {"layout": "title" | "points" | "code" | "compare" | "steps" | "flow" | "recap", "heading": "...",
     "points": ["short phrase", ...],                      points, steps, recap, title
     "code": "...", "output": "...",                        code
     "left": {"title": "...", "points": [...]}, "right": {...},   compare
     "nodes": ["Client", "Server", ...], "links": ["request", ...]}   flow (each link joins two neighbours)
Scenes without it (older courses) get a layout made from their narration and the lecture's objectives and terms.

Drawing is split into layers so a frame costs little: the background and each stage of the slide are drawn once, and a
frame is only put together again when a part appears, the caption changes or the spoken word moves on.
"""
from __future__ import annotations

import re
from typing import Callable

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageFont

from media.captions import Cue, Word

INK = {"bg0": (9, 13, 27), "bg1": (17, 25, 50), "panel": (20, 30, 58), "line": (44, 60, 100), "text": (238, 242, 250), "soft": (158, 172, 204),
       "accent": (74, 200, 240), "gold": (255, 203, 92), "good": (110, 220, 160), "code_bg": (12, 17, 34)}
CODE = {"kw": (125, 170, 255), "str": (150, 220, 150), "num": (255, 190, 110), "com": (120, 134, 168), "fn": (120, 215, 240), "id": (228, 234, 246)}
_FONTS = {
    "regular": ("segoeui.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf", "arial.ttf"),
    "semibold": ("seguisb.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "arialbd.ttf"),
    "bold": ("segoeuib.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "arialbd.ttf"),
    "mono": ("CascadiaMono.ttf", "consola.ttf", "DejaVuSansMono.ttf", "LiberationMono-Regular.ttf"),
}
_KEYWORDS = set("def class return if elif else for while in not and or is import from as with try except finally raise lambda yield pass break continue "
                "None True False async await global nonlocal del assert match case function const let var new this null true false public private static void "
                "int float double string bool char struct enum switch do throw catch interface extends implements package func type fn pub mut use impl "
                "select from where insert into values update set delete create table join on group by order limit SELECT FROM WHERE INSERT INTO VALUES UPDATE "
                "SET DELETE CREATE TABLE JOIN ON GROUP BY ORDER LIMIT AND OR NOT NULL".split())
_TOKEN = re.compile(r"(#.*|//.*|--\s.*)|(\"\"\".*?\"\"\"|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*')|(\b\d+(?:\.\d+)?\b)|([A-Za-z_]\w*)|(\s+)|(.)")
_font_cache: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}


def font(kind: str, size: int):
    size = max(9, int(size))
    if (kind, size) not in _font_cache:
        for name in _FONTS[kind]:
            try:
                _font_cache[(kind, size)] = ImageFont.truetype(name, size)
                break
            except OSError:
                continue
        else:
            _font_cache[(kind, size)] = ImageFont.load_default(size)
    return _font_cache[(kind, size)]


def wrap(text: str, f, width: float) -> list[str]:
    """Lines that really fit, measured in the font (counting characters guessed, and text ran off the picture)."""
    lines: list[str] = []
    cur = ""
    for w in str(text).split():
        t = f"{cur} {w}".strip()
        if f.getlength(t) <= width:
            cur = t
            continue
        if cur:
            lines.append(cur)
        while f.getlength(w) > width and len(w) > 4:  # one very long word (a path, a URL)
            k = max(3, int(len(w) * width / f.getlength(w)) - 1)
            lines.append(w[:k])
            w = w[k:]
        cur = w
    return lines + [cur] if cur else lines


# ─── What to show ─────────────────────────────────────────────────────────────

def _short(s: str, words: int = 11) -> str:
    s = re.sub(r"^(so|now|well|and|but|then|also|first|second|third|finally|next|in this (?:lecture|lesson|video)),?\s+", "", s.strip(), flags=re.I)
    s = re.split(r"[;:]|, (?:which|and|but|so|because|where|while|when)\b", s)[0].strip(" .,!?")
    t = s.split()
    if len(t) > words:
        cut = next((i for i in range(words, 4, -1) if t[i - 1].lower() not in ("a", "an", "the", "of", "to", "and", "or", "in", "is", "are", "with", "for", "that")), words)
        t = t[:cut]
    s = " ".join(t)
    return s[:1].upper() + s[1:] if s else ""


def on_screen(lecture: dict, scene: dict, narration: str, index: int, total: int) -> dict:
    """The scene's own slide, checked; or one made from what the scene has."""
    o = scene.get("on_screen")
    title = str(lecture.get("title") or "Lecture")
    clean = lambda xs, n, w: [str(x).strip()[:w] for x in (xs or []) if str(x).strip()][:n]  # noqa: E731
    if isinstance(o, dict) and o.get("layout"):
        d = {"layout": str(o["layout"]).lower(), "heading": str(o.get("heading") or title).strip()[:90], "points": clean(o.get("points"), 6, 140),
             "code": str(o.get("code") or "").strip("\n")[:1600], "output": str(o.get("output") or "").strip("\n")[:300],
             "nodes": clean(o.get("nodes"), 5, 40), "links": clean(o.get("links"), 4, 30)}
        for side in ("left", "right"):
            s = o.get(side) if isinstance(o.get(side), dict) else {}
            d[side] = {"title": str(s.get("title") or "")[:40], "points": clean(s.get("points"), 5, 90)}
        usable = {"code": d["code"], "compare": d["left"]["points"] and d["right"]["points"], "flow": len(d["nodes"]) > 1,
                  "points": d["points"], "steps": d["points"], "recap": d["points"], "title": True}
        if usable.get(d["layout"]):
            return d
    objectives = clean(lecture.get("learning_objectives"), 4, 120)
    terms = clean(lecture.get("core_terms"), 6, 60)
    if index == 0 and total > 1:
        return {"layout": "title", "heading": title, "points": objectives}
    if index == total - 1 and total > 2 and (terms or objectives):
        return {"layout": "recap", "heading": "What to remember", "points": terms or objectives}
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", narration) if 4 <= len(s.split()) <= 40 and not s.rstrip().endswith("?")]
    ranked = sorted(range(len(sentences)), key=lambda i: (-sum(t.lower() in sentences[i].lower() for t in terms), i))[:4]
    pts = list(dict.fromkeys(p for p in (_short(sentences[i]) for i in sorted(ranked)) if len(p.split()) > 2))
    head = next((t for t in terms if t.lower() in narration.lower()), "") or title
    return {"layout": "points" if pts else "title", "heading": head[:1].upper() + head[1:], "points": pts}


def reveal_times(parts: list[str], words: list[Word], duration: float) -> list[float]:
    """When each part is talked about: the moment most of its words have been said, in order; else spread evenly."""
    stop = {"the", "a", "an", "of", "to", "and", "or", "in", "is", "are", "for", "with", "on", "it", "that", "this", "you", "your", "be", "as", "by"}
    said = [(re.sub(r"\W", "", w.text.lower()), w.start) for w in words]
    out: list[float] = []
    after = 0
    for n, part in enumerate(parts):
        want = {re.sub(r"\W", "", x) for x in part.lower().split()} - stop - {""}
        best, at = 0.0, -1
        for i in range(after, len(said)):
            window = {w for w, _ in said[i:i + 14]}
            score = len(want & window) / max(len(want), 1) - 0.004 * (i - after)
            if said[i][0] in want and score > best:
                best, at = score, i
        even = duration * (0.06 + 0.78 * n / max(len(parts), 1))
        t = max(0.0, said[at][1] - 0.25) if best >= 0.45 and at >= 0 else max(even, (out[-1] + 0.8) if out else 0.0)
        if at >= 0 and best >= 0.45:
            after = at + 1
        out.append(min(max(t, (out[-1] + 0.35) if out else 0.0), max(duration - 0.8, 0.0)))
    if out:
        out[0] = min(out[0], 1.2)  # never an empty slide for long
    return out


# ─── Drawing ──────────────────────────────────────────────────────────────────

def _background(W: int, H: int, image: Image.Image | None) -> Image.Image:
    if image is not None:  # a picture: cropped to fill, softened and darkened so text stays readable
        im = image.convert("RGB")
        k = max(W / im.width, H / im.height)
        im = im.resize((max(W, int(im.width * k) + 1), max(H, int(im.height * k) + 1)), Image.LANCZOS)
        x, y = (im.width - W) // 2, (im.height - H) // 2
        im = im.crop((x, y, x + W, y + H)).filter(ImageFilter.GaussianBlur(H / 220))
        return Image.blend(im, Image.new("RGB", (W, H), INK["bg0"]), 0.62)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    g = np.clip(yy / H * 0.7 + xx / W * 0.3, 0, 1)[..., None]
    a = np.array(INK["bg0"], np.float32) * (1 - g) + np.array(INK["bg1"], np.float32) * g
    glow = np.exp(-(((xx - W * 0.85) / (W * 0.45)) ** 2 + ((yy - H * 0.05) / (H * 0.6)) ** 2))[..., None]
    a += glow * np.array([10, 26, 44], np.float32)
    a += np.random.default_rng(7).uniform(-0.8, 0.8, (H, W, 1)).astype(np.float32)  # hides banding in the gradient
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


class Slide:
    """Draws one scene. stage n = the first n parts are visible."""

    def __init__(self, spec: dict, lecture: dict, W: int, H: int, index: int, total: int, image: Image.Image | None = None, brand: str = ""):
        self.s, self.W, self.H, self.u = spec, W, H, H / 100.0
        self.layout = spec["layout"]
        self.index, self.total, self.brand = index, total, brand
        self.module = str(lecture.get("module_title") or lecture.get("course_title") or "")
        self.lecture = str(lecture.get("title") or "")
        self.base = _background(W, H, image)
        self.left, self.right = int(W * 0.07), int(W * 0.93)
        self.top, self.bottom = int(H * 0.115), int(H * 0.77)  # the captions own what is below
        self._chrome(self.base)
        self._stages: dict[int, Image.Image] = {}

    @property
    def parts(self) -> list[str]:
        s = self.s
        if self.layout == "code":
            return [s["heading"], "output " + s["output"]] if s.get("output") else []
        if self.layout == "compare":
            l, r = s["left"], s["right"]
            return [l["title"] + " " + " ".join(l["points"]), r["title"] + " " + " ".join(r["points"])]
        if self.layout == "flow":
            return list(s["nodes"])
        return list(s.get("points") or [])

    def _chrome(self, im: Image.Image) -> None:
        d, u = ImageDraw.Draw(im), self.u
        f = font("regular", u * 2.5)
        y = int(u * 4.2)
        left = "  /  ".join(x for x in (self.module, self.lecture if self.layout != "title" else "") if x)
        while left and f.getlength(left) > self.W * 0.7:
            left = left[:-4].rstrip() + "\u2026"
        d.text((self.left, y), left, font=f, fill=INK["soft"])
        if self.brand:
            d.text((self.right, y), self.brand, font=f, fill=INK["soft"], anchor="ra")

    def stage(self, n: int) -> Image.Image:
        n = max(0, min(n, len(self.parts)))
        if n not in self._stages:
            im = self.base.copy()
            getattr(self, "_draw_" + self.layout, self._draw_points)(im, ImageDraw.Draw(im), n)
            self._stages[n] = im
        return self._stages[n]

    def _heading(self, d: ImageDraw.ImageDraw, text: str, y: float) -> float:
        f = font("bold", self.u * 6.0)
        lines = wrap(text, f, self.right - self.left)[:2]
        d.rectangle([self.left, y + self.u * 1.2, self.left + self.u * 0.7, y + len(lines) * self.u * 7.2 - self.u * 0.4], fill=INK["accent"])
        for ln in lines:
            d.text((self.left + self.u * 2.4, y), ln, font=f, fill=INK["text"])
            y += self.u * 7.2
        return y + self.u * 4.0

    def _fit(self, items: list[str], width: float, height: float, big: float, small: float, gap: float) -> tuple[float, list[list[str]], float]:
        """The largest text size at which every item fits the space."""
        size = big
        while True:
            f = font("regular", self.u * size)
            rows = [wrap(t, f, width) for t in items]
            need = sum(len(r) * self.u * size * 1.32 + self.u * gap for r in rows)
            if need <= height or size <= small:
                return size, rows, need
            size -= 0.25

    def _list(self, d, items: list[str], n: int, x: float, y: float, width: float, height: float, mark: str = "dot", big: float = 5.6) -> None:
        if not items:
            return
        gap = 4.6 if len(items) < 4 else 3.0 if len(items) < 5 else 1.8
        size, rows, need = self._fit(items, width - self.u * 6, height, big, 2.8, gap)
        y += max(0.0, min((height - need) * 0.4, self.u * 9))
        f, lh = font("regular", self.u * size), self.u * size * 1.32
        for i, r in enumerate(rows[:n]):  # what has not been said yet is simply not there
            newest = i == n - 1 and n < len(items) + 1
            cy = y + lh * 0.52
            rad = self.u * (0.75 if mark == "dot" else 2.3)
            cx = x + self.u * 2.3
            if mark == "number":
                d.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=INK["accent"])
                d.text((cx, cy), str(i + 1), font=font("bold", self.u * 2.9), fill=INK["bg0"], anchor="mm")
            elif mark == "check":
                d.line([(cx - self.u * 1.2, cy), (cx - self.u * 0.2, cy + self.u * 1.1), (cx + self.u * 1.6, cy - self.u * 1.3)], fill=INK["good"], width=max(2, int(self.u * 0.55)), joint="curve")
            else:
                d.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=INK["gold"] if newest else INK["accent"])
            for ln in r:
                d.text((x + self.u * 6, y), ln, font=f, fill=INK["text"])
                y += lh
            y += self.u * gap

    def _draw_points(self, im, d, n: int) -> None:
        y = self._heading(d, self.s["heading"], self.top)
        self._list(d, self.s.get("points") or [], n, self.left, y, self.right - self.left, self.bottom - y)

    def _draw_steps(self, im, d, n: int) -> None:
        y = self._heading(d, self.s["heading"], self.top)
        self._list(d, self.s["points"], n, self.left, y, self.right - self.left, self.bottom - y, "number")

    def _draw_recap(self, im, d, n: int) -> None:
        y = self._heading(d, self.s["heading"], self.top)
        self._list(d, self.s["points"], n, self.left, y, self.right - self.left, self.bottom - y, "check")

    def _draw_title(self, im, d, n: int) -> None:
        f = font("bold", self.u * 9.0)
        lines = wrap(self.s["heading"], f, (self.right - self.left) * 0.95)
        if len(lines) > 2:
            f = font("bold", self.u * 6.8)
            lines = wrap(self.s["heading"], f, (self.right - self.left) * 0.95)[:3]
        lh = f.size * 1.18
        pts = self.s.get("points") or []
        y = self.top + (self.u * 5 if pts else self.u * 18)
        d.rectangle([self.left, y - self.u * 3.2, self.left + self.u * 12, y - self.u * 2.5], fill=INK["gold"])
        for ln in lines:
            d.text((self.left, y), ln, font=f, fill=INK["text"])
            y += lh
        if pts:
            y += self.u * 3
            d.text((self.left, y), "You will be able to", font=font("semibold", self.u * 3.3), fill=INK["accent"])
            y += self.u * 5.4
            self._list(d, pts, n, self.left - self.u * 1.2, y, self.right - self.left, self.bottom - y, "dot", 4.6)

    def _draw_code(self, im, d, n: int) -> None:
        y = self._heading(d, self.s["heading"], self.top)
        code = [ln.replace("\t", "    ").rstrip() for ln in self.s["code"].split("\n")][:22]
        out = self.s.get("output") or ""
        out_lines = out.split("\n")[:4] if out else []
        room = self.bottom - y - (len(out_lines) * self.u * 4.9 + self.u * 7 if out_lines else 0)
        size = 4.4
        while size > 2.0 and (len(code) * self.u * size * 1.42 > room - self.u * 5
                              or max(font("mono", self.u * size).getlength(c or " ") for c in code) > self.right - self.left - self.u * 11):
            size -= 0.1
        f, lh = font("mono", self.u * size), self.u * size * 1.42
        box = [self.left, y, self.right, y + len(code) * lh + self.u * 5]
        d.rounded_rectangle(box, self.u * 1.4, fill=INK["code_bg"], outline=INK["line"], width=max(1, int(self.u * 0.2)))
        cy = y + self.u * 2.5
        for i, ln in enumerate(code, 1):
            d.text((self.left + self.u * 5, cy), str(i), font=f, fill=(74, 88, 124), anchor="ra")
            x = self.left + self.u * 7.5
            for m in _TOKEN.finditer(ln):
                com, s, num, name, space, other = m.groups()
                after = ln[m.end():m.end() + 1]
                col = CODE["com"] if com else CODE["str"] if s else CODE["num"] if num else \
                    (CODE["kw"] if name in _KEYWORDS else CODE["fn"] if after == "(" else CODE["id"]) if name else INK["soft"]
                if not space:
                    d.text((x, cy), m.group(0), font=f, fill=col)
                x += f.getlength(m.group(0))
            cy += lh
        if out_lines and n >= 2:
            y = box[3] + self.u * 2
            d.text((self.left, y), "Output", font=font("semibold", self.u * 2.8), fill=INK["good"])
            y += self.u * 4.2
            for ln in out_lines:
                d.text((self.left + self.u * 1.5, y), ln[:110], font=font("mono", self.u * 3.7), fill=INK["text"])
                y += self.u * 4.9

    def _draw_compare(self, im, d, n: int) -> None:
        y = self._heading(d, self.s["heading"], self.top)
        gap = self.u * 4
        w = (self.right - self.left - gap) / 2
        for i, side in enumerate(("left", "right")):
            x, b = self.left + i * (w + gap), self.s[side]
            on = n > i
            d.rounded_rectangle([x, y, x + w, self.bottom], self.u * 1.6, fill=INK["panel"], outline=(INK["accent"], INK["gold"])[i] if on else INK["line"],
                                width=max(1, int(self.u * 0.3)))
            d.text((x + self.u * 3, y + self.u * 2.4), wrap(b["title"], font("semibold", self.u * 4.4), w - self.u * 6)[0] if b["title"] else "",
                   font=font("semibold", self.u * 4.4), fill=(INK["accent"], INK["gold"])[i] if on else INK["soft"])
            if on:
                self._list(d, b["points"], len(b["points"]) + 1, x + self.u * 1.5, y + self.u * 10, w - self.u * 4.5, self.bottom - y - self.u * 12, "dot", 4.4)

    def _draw_flow(self, im, d, n: int) -> None:
        y = self._heading(d, self.s["heading"], self.top)
        nodes, links = self.s["nodes"], self.s["links"]
        k = len(nodes)
        gap = self.u * (13 if k < 5 else 9)
        w = min(self.u * 38, (self.right - self.left - gap * (k - 1)) / k)
        h = self.u * 17
        x0 = self.left + (self.right - self.left - w * k - gap * (k - 1)) / 2
        cy = y + (self.bottom - y) * 0.45
        for i, name in enumerate(nodes):
            x, on = x0 + i * (w + gap), n > i
            if i:
                col = INK["accent"] if on else INK["line"]
                a, b = x - gap + self.u * 1.2, x - self.u * 1.2
                d.line([(a, cy), (b, cy)], fill=col, width=max(2, int(self.u * 0.5)))
                d.polygon([(b, cy), (b - self.u * 2, cy - self.u * 1.2), (b - self.u * 2, cy + self.u * 1.2)], fill=col)
                if on and i - 1 < len(links):
                    lf = font("regular", self.u * 2.5)
                    for q, ln in enumerate(reversed(wrap(links[i - 1], lf, gap + w * 0.5)[:2])):
                        d.text(((a + b) / 2, cy - h / 2 - self.u * (2.4 + 3.2 * q)), ln, font=lf, fill=INK["soft"], anchor="mm")
            newest = i == n - 1
            d.rounded_rectangle([x, cy - h / 2, x + w, cy + h / 2], self.u * 1.8, fill=INK["panel"], outline=(INK["gold"] if newest else INK["accent"]) if on else INK["line"],
                                width=max(1, int(self.u * (0.45 if on else 0.25))))
            size = 4.2
            while size > 2.4 and (len(wrap(name, font("semibold", self.u * size), w - self.u * 3)) > 3):
                size -= 0.2
            f = font("semibold", self.u * size)
            rows = wrap(name, f, w - self.u * 3)[:3]
            for q, ln in enumerate(rows):
                d.text((x + w / 2, cy + (q - (len(rows) - 1) / 2) * self.u * size * 1.25), ln, font=f, fill=INK["text"] if on else (84, 98, 134), anchor="mm")


def draw_caption(im: Image.Image, cue: Cue, spoken: int, W: int, H: int) -> None:
    """One or two lines on a dark panel in the lower part; words already said are bright, the current one is marked."""
    u = H / 100.0
    f = font("semibold", u * 4.3)
    d = ImageDraw.Draw(im, "RGBA")
    rows = [cue.words[: cue.split], cue.words[cue.split:]] if cue.split else [cue.words]
    sp = f.getlength(" ")
    widths = [sum(f.getlength(w.text) for w in r) + sp * (len(r) - 1) for r in rows]
    lh = u * 5.9
    bw, bh = max(widths) + u * 5, lh * len(rows) + u * 2.2
    y0 = H - u * 5.2 - bh
    d.rounded_rectangle([(W - bw) / 2, y0, (W + bw) / 2, y0 + bh], u * 1.3, fill=(5, 8, 18, 205))
    k = 0
    for r, w in zip(rows, widths):
        x, y = (W - w) / 2, y0 + u * 1.0
        for word in r:
            col = INK["gold"] if k == spoken else (255, 255, 255) if k < spoken else (196, 206, 228)
            d.text((x, y), word.text, font=f, fill=col + (255,))
            x += f.getlength(word.text) + sp
            k += 1
        y0 += lh


def build_frames(slide: Slide, words: list[Word], cues: list[Cue], duration: float, burn: bool = True,
                 scene_starts: tuple[float, float, float] | None = None) -> Callable[[float], np.ndarray]:
    """make_frame(t) for MoviePy. scene_starts = (this scene's start, its end, the whole length), for the progress line."""
    W, H, u = slide.W, slide.H, slide.u
    at = reveal_times(slide.parts, words, duration)
    if slide.layout == "code" and at:
        at[0] = 0.0
    fade = 0.28
    cache: dict = {"key": None, "frame": None}
    bar = int(H - u * 0.9)  # the progress line is painted on a copy of the finished picture: most frames differ in nothing else
    starts = [c.start for c in cues]
    a, b, full = scene_starts or (0.0, duration, duration)

    def caption_at(t: float) -> tuple[int, int]:
        i = int(np.searchsorted(starts, t, side="right")) - 1
        if i < 0 or t > cues[i].end:
            return -1, 0
        return i, sum(1 for w in cues[i].words if w.start <= t + 0.03) - 1

    def make_frame(t: float) -> np.ndarray:
        n = sum(1 for x in at if x <= t)
        mix = min(1.0, (t - at[n - 1]) / fade) if n else 1.0
        mix = round(mix * 6) / 6
        ci, wi = caption_at(t) if burn else (-1, 0)
        px = int(W * min((a + t) / max(full, 0.1), 1.0))
        key = (n, mix, ci, wi)
        if key != cache["key"]:
            cache.update(key=key, frame=_picture(n, mix, ci, wi))
        frame = cache["frame"].copy()
        frame[bar:, :px] = accent
        return frame

    accent = np.array(ImageColor.getrgb(INK["accent"]) if isinstance(INK["accent"], str) else INK["accent"][:3], np.uint8)

    def _picture(n: int, mix: float, ci: int, wi: int) -> np.ndarray:
        im = slide.stage(n) if mix >= 1.0 else Image.blend(slide.stage(n - 1), slide.stage(n), mix)
        im = im.copy()
        if ci >= 0:
            draw_caption(im, cues[ci], wi, W, H)
        ImageDraw.Draw(im).rectangle([0, bar, W, H], fill=(28, 38, 68))
        return np.asarray(im)

    return make_frame
