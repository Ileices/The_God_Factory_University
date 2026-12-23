"""The look of the slides (colours, letters, how lines break) and what a scene puts on its slide; slides.py draws it."""
from __future__ import annotations

import re

from PIL import ImageFont

from media.captions import Word

INK = {"bg0": (9, 13, 27), "bg1": (17, 25, 50), "panel": (20, 30, 58), "line": (44, 60, 100), "text": (238, 242, 250), "soft": (158, 172, 204),
       "accent": (74, 200, 240), "gold": (255, 203, 92), "good": (110, 220, 160), "code_bg": (12, 17, 34)}
CAPTION_TOP = 0.785   # below this line only captions are drawn
SERIES = ((74, 200, 240), (255, 203, 92), (110, 220, 160), (240, 140, 170), (170, 150, 250), (250, 160, 100), (130, 200, 255), (210, 220, 120))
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


def _number(x) -> bool:
    try:
        return abs(float(x)) < 1e15
    except (TypeError, ValueError):
        return False


def on_screen(lecture: dict, scene: dict, narration: str, index: int, total: int) -> dict:
    """The scene's own slide, checked; or one made from what the scene has."""
    o = scene.get("on_screen")
    title = str(lecture.get("title") or "Lecture")
    clean = lambda xs, n, w: [str(x).strip()[:w] for x in (xs or []) if str(x).strip()][:n]  # noqa: E731
    if isinstance(o, dict) and o.get("layout"):
        d = {"layout": str(o["layout"]).lower(), "heading": str(o.get("heading") or o.get("term") or title).strip()[:90], "points": clean(o.get("points"), 6, 140),
             "code": str(o.get("code") or "").strip("\n")[:1600], "output": str(o.get("output") or "").strip("\n")[:400], "nodes": clean(o.get("nodes"), 7, 48), "links": clean(o.get("links"), 6, 30),
             "term": str(o.get("term") or "").strip()[:60], "meaning": str(o.get("meaning") or "").strip()[:320], "equation": str(o.get("equation") or "").strip()[:140], "unit": str(o.get("unit") or "")[:30],
             "columns": clean(o.get("columns"), 5, 40), "rows": [[str(c)[:80] for c in r][:5] for r in o.get("rows") or [] if isinstance(r, list) and r][:7], "picture": str(o.get("picture") or "").strip()[:120], "credit": str(scene.get("image_credit") or "")[:120],
             "values": [(str(v.get("label") or "")[:26], float(v["value"])) for v in o.get("values") or [] if isinstance(v, dict) and _number(v.get("value"))][:8]}
        for side in ("left", "right"):
            s = o.get(side) if isinstance(o.get(side), dict) else {}
            d[side] = {"title": str(s.get("title") or "")[:40], "points": clean(s.get("points"), 5, 90)}
        if d["layout"] == "flow" and len(d["nodes"]) > 5:  # a long path does not fit in one row at a readable size
            d.update(layout="steps", points=d["nodes"])
        if d["layout"] == "picture" and not scene.get("image_file"):  # no true picture was found: the words, not a wrong picture
            d["layout"] = "points"
            d["points"] = d["points"] or [p for p in (_short(x) for x in re.split(r"(?<=[.!?])\s+", narration)[:4]) if len(p.split()) > 2]
        usable = {"code": d["code"], "terminal": d["code"], "compare": d["left"]["points"] and d["right"]["points"], "flow": len(d["nodes"]) > 1, "cycle": len(d["nodes"]) > 1, "tree": len(d["nodes"]) > 1,
                  "points": d["points"], "steps": d["points"], "recap": d["points"], "title": True, "definition": d["term"] and d["meaning"], "equation": d["equation"], "table": d["rows"],
                  "timeline": [r for r in d["rows"] if len(r) > 1], "chart": len(d["values"]) > 1 and any(v for _, v in d["values"]), "picture": True}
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
