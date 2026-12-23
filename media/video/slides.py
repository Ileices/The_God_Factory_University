"""What a lecture scene shows: a designed slide whose parts appear as they are spoken, and its captions.

A scene says what is on screen (scene["on_screen"]); which fields a layout needs is written in academics/schemas.py:
    title, points, steps, recap          "points"
    definition                           "term", "meaning", "points"
    code, terminal                       "code", "output"
    equation                             "equation", "points" (what each symbol means)
    table, timeline                      "columns", "rows"
    chart                                "values": [{"label", "value"}], "unit"
    compare                              "left"/"right": {"title", "points"}
    flow, cycle, tree                    "nodes", "links"
    picture                              "picture", "points", and an image file found for it
Scenes without it (older courses) get a layout made from their narration and the lecture's objectives and terms.

Two rules keep every slide readable: nothing but the designed background is ever behind words (a picture has its own
frame), and the captions have a band of their own at the bottom that no slide draws in.
"""
from __future__ import annotations

import re

import numpy as np
from PIL import Image, ImageDraw, ImageOps

from media.captions import Cue
from media.video.look import INK, CODE, _KEYWORDS, _TOKEN, font, wrap

# ─── Drawing ──────────────────────────────────────────────────────────────────

def _background(W: int, H: int) -> Image.Image:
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
        self.image = image
        self.base = _background(W, H)
        self.left, self.right = int(W * 0.07), int(W * 0.93)
        self.top, self.bottom = int(H * 0.115), int(H * 0.765)  # the captions own what is below
        self._chrome(self.base)
        self._stages: dict[int, Image.Image] = {}

    @property
    def parts(self) -> list[str]:
        s = self.s
        if self.layout in ("code", "terminal"):
            return [s["heading"], "output " + s["output"]] if s.get("output") else []
        if self.layout == "definition":
            return [s["term"], s["meaning"], *s["points"]]
        if self.layout == "equation":
            return [s["equation"], *s["points"]]
        if self.layout in ("table", "timeline"):
            return [" ".join(r) for r in s["rows"]]
        if self.layout == "chart":
            return [f"{k} {v:g}" for k, v in s["values"]]
        if self.layout == "compare":
            l, r = s["left"], s["right"]
            return [l["title"] + " " + " ".join(l["points"]), r["title"] + " " + " ".join(r["points"])]
        if self.layout in ("flow", "cycle", "tree"):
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


    def _panel(self, d, box, color=None, fill=None) -> None:
        d.rounded_rectangle(box, self.u * 1.6, fill=fill or INK["panel"], outline=color or INK["line"], width=max(1, int(self.u * 0.3)))

    def _label(self, d, text: str, box, color, big: float = 4.2, small: float = 2.3, kind: str = "semibold", rows: int = 3) -> None:
        """Text in the middle of a box, as large as fits."""
        x0, y0, x1, y1 = box
        size = big
        while True:
            f = font(kind, self.u * size)
            ls = wrap(text, f, x1 - x0 - self.u * 2.4)
            if (len(ls) <= rows and len(ls) * self.u * size * 1.25 <= y1 - y0 - self.u) or size <= small:
                break
            size -= 0.2
        ls = ls[:rows]
        for q, ln in enumerate(ls):
            d.text(((x0 + x1) / 2, (y0 + y1) / 2 + (q - (len(ls) - 1) / 2) * self.u * size * 1.25), ln, font=f, fill=color, anchor="mm")

    def _node(self, d, name: str, box, on: bool, newest: bool) -> None:
        self._panel(d, box, (INK["gold"] if newest else INK["accent"]) if on else INK["line"])
        self._label(d, name, box, INK["text"] if on else (84, 98, 134))

    def _draw_terminal(self, im, d, n: int) -> None:
        y = self._heading(d, self.s["heading"], self.top)
        cmds = [re.sub(r"^\s*(?:\$|>|PS[^>]*>)\s*", "", c.rstrip()) for c in self.s["code"].split("\n") if c.strip()][:8]
        out = [c.rstrip() for c in (self.s.get("output") or "").split("\n")][:9] if self.s.get("output") else []
        lines = [("$ " + c, INK["text"]) for c in cmds] + ([(c, (170, 205, 180)) for c in out] if n >= 2 else [])
        total = len(cmds) + len(out)
        size = 4.2
        while size > 2.0 and (total * self.u * size * 1.5 > self.bottom - y - self.u * 10 or max(font("mono", self.u * size).getlength(c) for c in ["$ " + c for c in cmds] + out) > self.right - self.left - self.u * 7):
            size -= 0.1
        lh, f = self.u * size * 1.5, font("mono", self.u * size)
        box = [self.left, y, self.right, y + total * lh + self.u * 9.5]
        self._panel(d, box, fill=(6, 9, 18))
        for i, c in enumerate(((240, 110, 100), (255, 203, 92), (110, 220, 160))):
            d.ellipse([self.left + self.u * (2.4 + 2.6 * i), y + self.u * 2, self.left + self.u * (3.9 + 2.6 * i), y + self.u * 3.5], fill=c)
        cy = y + self.u * 6.2
        for text, col in lines:
            d.text((self.left + self.u * 3, cy), text, font=f, fill=col)
            cy += lh

    def _draw_definition(self, im, d, n: int) -> None:
        s, u = self.s, self.u
        y = self.top + u * 5
        f = font("bold", u * 9)
        while f.getlength(s["term"]) > self.right - self.left and f.size > u * 5:
            f = font("bold", f.size - u * 0.4)
        d.text((self.left, y), s["term"], font=f, fill=INK["accent"])
        y += f.size * 1.5
        d.rectangle([self.left, y, self.left + u * 12, y + u * 0.6], fill=INK["gold"])
        y += u * 4.5
        room = self.bottom - y - (u * 13 if s["points"] else 0)
        size, rows, _ = self._fit([s["meaning"]], self.right - self.left, room, 5.6, 3.2, 0)
        if n >= 2:
            for ln in rows[0]:
                d.text((self.left, y), ln, font=font("regular", u * size), fill=INK["text"])
                y += u * size * 1.36
        else:
            y += len(rows[0]) * u * size * 1.36
        if s["points"] and n > 2:
            y += u * 2.5
            self._list(d, s["points"][:2], n - 2, self.left - u * 1.2, y, self.right - self.left, self.bottom - y, "dot", 3.9)

    def _draw_equation(self, im, d, n: int) -> None:
        y = self._heading(d, self.s["heading"], self.top)
        pts = self.s["points"]
        h = self.u * (22 if pts else 34)
        self._panel(d, [self.left, y, self.right, y + h], INK["accent"])
        self._label(d, self.s["equation"], [self.left, y, self.right, y + h], INK["text"], 9.0, 3.2, "semibold", 2)
        if pts:
            y += h + self.u * 3.5
            self._list(d, pts, n - 1, self.left, y, self.right - self.left, self.bottom - y, "dot", 4.6)

    def _draw_table(self, im, d, n: int) -> None:
        y = self._heading(d, self.s["heading"], self.top)
        rows, head = self.s["rows"], self.s["columns"]
        k = max(len(r) for r in [*rows, head or [""]])
        rows, head = [r + [""] * (k - len(r)) for r in rows], (head + [""] * (k - len(head))) if head else []
        need = [max(font("regular", self.u * 3.8).getlength(r[c]) for r in [*rows, head or [""] * k]) + self.u * 4 for c in range(k)]
        room = self.right - self.left
        cap = room / k * 1.6
        need = [min(max(w, self.u * 9), cap) for w in need]
        ws = [w * room / sum(need) for w in need]
        size = 4.4
        while True:
            f, fb = font("regular", self.u * size), font("semibold", self.u * size)
            cells = [[wrap(c, fb if q == 0 and head else f, w - self.u * 3.5) for c, w in zip(r, ws)] for q, r in enumerate([*([head] if head else []), *rows])]
            hs = [max(1, max(len(c) for c in r)) * self.u * size * 1.25 + self.u * 2.0 for r in cells]
            if sum(hs) <= self.bottom - y or size <= 2.2:
                break
            size -= 0.15
        for q, (r, h) in enumerate(zip(cells, hs)):
            top, body = bool(head) and q == 0, q - (1 if head else 0)
            if top:
                d.rounded_rectangle([self.left, y, self.right, y + h], self.u * 0.8, fill=INK["panel"])
            shown = top or body < n
            x = self.left
            for c, w in zip(r, ws):
                for i, ln in enumerate(c if shown else []):
                    d.text((x + self.u * 1.6, y + self.u * 0.9 + i * self.u * size * 1.25), ln, font=fb if top else f, fill=INK["accent"] if top else INK["gold"] if body == n - 1 and x == self.left else INK["text"])
                x += w
            y += h
            d.line([(self.left, y), (self.right, y)], fill=INK["line"], width=max(1, int(self.u * 0.15)))

    def _draw_timeline(self, im, d, n: int) -> None:
        y = self._heading(d, self.s["heading"], self.top)
        rows = [r for r in self.s["rows"] if len(r) > 1]
        fw = font("bold", self.u * 4)
        wx = self.left + min(max(fw.getlength(r[0]) for r in rows), (self.right - self.left) * 0.28) + self.u * 3
        size, texts, need = self._fit([" ".join(r[1:]) for r in rows], self.right - wx - self.u * 5, self.bottom - y, 4.6, 2.6, 2.4)
        lh, gap = self.u * size * 1.32, self.u * 2.4 + max(0.0, (self.bottom - y - need) / max(len(rows), 1) * 0.6)
        ys, yy = [], y
        for t in texts:
            ys.append(yy)
            yy += len(t) * lh + gap
        d.line([(wx, ys[0] + lh / 2), (wx, ys[-1] + lh / 2)], fill=INK["line"], width=max(2, int(self.u * 0.4)))
        for i, (r, t) in enumerate(zip(rows, texts)):
            on, rad = i < n, self.u * 1.1
            d.ellipse([wx - rad, ys[i] + lh / 2 - rad, wx + rad, ys[i] + lh / 2 + rad], fill=(INK["gold"] if i == n - 1 else INK["accent"]) if on else INK["line"])
            if on:
                w = r[0]
                while fw.getlength(w) > wx - self.left - self.u * 2 and len(w) > 4:
                    w = w[:-2] + "\u2026"
                d.text((wx - self.u * 2.6, ys[i] + lh / 2), w, font=fw, fill=INK["accent"], anchor="rm")
                for q, ln in enumerate(t):
                    d.text((wx + self.u * 3, ys[i] + q * lh), ln, font=font("regular", self.u * size), fill=INK["text"])

    def _draw_chart(self, im, d, n: int) -> None:
        """Bars from a common zero line; the numbers are written on them, so nobody has to guess from an axis."""
        y = self._heading(d, self.s["heading"], self.top)
        vals, unit = self.s["values"], self.s["unit"]
        fl = font("regular", self.u * 3.7)
        lab = min(max(fl.getlength(k) for k, _ in vals), (self.right - self.left) * 0.32) + self.u * 2
        lo, hi = min(0.0, min(v for _, v in vals)), max(0.0, max(v for _, v in vals))
        text = [f"{v:,.6g}" + (f" {unit}" if unit and len(unit) < 12 else "") for _, v in vals]
        fv = font("semibold", self.u * 3.5)
        room = self.right - self.left - lab - max(fv.getlength(t) for t in text) - self.u * 3
        zero = self.left + lab + (0 - lo) / max(hi - lo, 1e-9) * room
        step = min((self.bottom - y) / len(vals), self.u * 11)
        h = step * 0.62
        for i, ((k, v), t) in enumerate(zip(vals, text)):
            cy = y + step * (i + 0.5)
            name = k
            while fl.getlength(name) > lab - self.u * 1.5 and len(name) > 4:
                name = name[:-2] + "\u2026"
            d.text((self.left + lab - self.u * 2, cy), name, font=fl, fill=INK["text"] if i < n else INK["soft"], anchor="rm")
            if i < n:
                x = zero + v / max(hi - lo, 1e-9) * room
                d.rounded_rectangle([min(zero, x), cy - h / 2, max(zero, x, min(zero, x) + self.u * 0.4), cy + h / 2], self.u * 0.6, fill=INK["gold"] if i == n - 1 and n < len(vals) else INK["accent"])
                d.text((max(zero, x) + self.u * 1.2, cy), t, font=fv, fill=INK["text"], anchor="lm")
        d.line([(zero, y), (zero, y + step * len(vals))], fill=INK["soft"], width=max(1, int(self.u * 0.2)))
        if unit and len(unit) >= 12:
            d.text((self.right, self.bottom), unit, font=font("regular", self.u * 2.8), fill=INK["soft"], anchor="rb")

    def _draw_cycle(self, im, d, n: int) -> None:
        import math
        y = self._heading(d, self.s["heading"], self.top) - self.u * 2
        nodes, k = self.s["nodes"], len(self.s["nodes"])
        w, h = self.u * 34, self.u * (11 if k < 6 else 9)
        cx, cy = self.W / 2, (y + self.bottom) / 2
        rx, ry = (self.right - self.left - w) / 2 * (0.72 if k < 5 else 0.9), (self.bottom - y - h) / 2
        at = [(cx + rx * math.sin(2 * math.pi * i / k), cy - ry * math.cos(2 * math.pi * i / k)) for i in range(k)]
        for i in range(k):
            on = n > i + 1 or n >= k
            pts = [(cx + rx * math.sin(2 * math.pi * (i + q / 24) / k), cy - ry * math.cos(2 * math.pi * (i + q / 24) / k)) for q in range(25)]
            b = at[(i + 1) % k]
            out = [q for q in pts if abs(q[0] - b[0]) > w / 2 + self.u or abs(q[1] - b[1]) > h / 2 + self.u]
            if len(out) < 2:
                continue
            col = INK["accent"] if on else INK["line"]
            d.line(out, fill=col, width=max(2, int(self.u * 0.5)), joint="curve")
            (x0, y0), (x1, y1) = out[-2], out[-1]
            a = math.atan2(y1 - y0, x1 - x0)
            d.polygon([(x1 + self.u * 1.6 * math.cos(a), y1 + self.u * 1.6 * math.sin(a)), (x1 + self.u * 1.2 * math.cos(a + 2.3), y1 + self.u * 1.2 * math.sin(a + 2.3)),
                       (x1 + self.u * 1.2 * math.cos(a - 2.3), y1 + self.u * 1.2 * math.sin(a - 2.3))], fill=col)
        for i, (x, yy) in enumerate(at):
            self._node(d, nodes[i], [x - w / 2, yy - h / 2, x + w / 2, yy + h / 2], n > i, i == n - 1 and n < k)

    def _draw_tree(self, im, d, n: int) -> None:
        y = self._heading(d, self.s["heading"], self.top)
        root, kids = self.s["nodes"][0], self.s["nodes"][1:]
        h, W = self.u * 12, self.right - self.left
        rw = min(self.u * 50, W * 0.6)
        x0 = (self.left + self.right - rw) / 2
        per = len(kids) if len(kids) <= 4 else (len(kids) + 1) // 2
        rows = [kids[i:i + per] for i in range(0, len(kids), per)]
        gap = self.u * 3
        bus = y + h + self.u * 4
        for q, r in enumerate(rows):
            w = min(self.u * 40, (W - gap * (per - 1)) / per)
            sx = self.left + (W - w * len(r) - gap * (len(r) - 1)) / 2
            top = bus + self.u * 4 + q * (h + self.u * 3)
            for i, name in enumerate(r):
                j = q * per + i + 1
                x, on = sx + i * (w + gap), n > j
                if q == 0:
                    col = INK["accent"] if on else INK["line"]
                    lw = max(2, int(self.u * 0.4))
                    d.line([(x + w / 2, top), (x + w / 2, bus)], fill=col, width=lw)
                    d.line([(x + w / 2, bus), ((self.left + self.right) / 2, bus)], fill=col, width=lw)
                self._node(d, name, [x, top, x + w, top + h], on, j == n - 1)
        d.line([((self.left + self.right) / 2, y + h), ((self.left + self.right) / 2, bus)], fill=INK["accent"], width=max(2, int(self.u * 0.4)))
        self._node(d, root, [x0, y, x0 + rw, y + h], n > 0, n == 1)

    def _draw_picture(self, im, d, n: int) -> None:
        y = self._heading(d, self.s["heading"], self.top)
        pts, pic = self.s["points"], self.image
        if pic is None:
            return self._draw_points(im, d, n)
        room_w, room_h = (self.right - self.left) * (0.52 if pts else 1.0), self.bottom - y - self.u * 3.5
        fit = ImageOps.contain(pic.convert("RGB"), (int(room_w - self.u * 1.2), int(room_h - self.u * 1.2)), Image.LANCZOS)
        x = self.right - fit.width - self.u * 0.6 if pts else (self.left + self.right - fit.width) / 2
        d.rounded_rectangle([x - self.u * 0.6, y, x + fit.width + self.u * 0.6, y + fit.height + self.u * 1.2], self.u * 0.6, fill=(238, 242, 250))
        im.paste(fit, (int(x), int(y + self.u * 0.6)))
        credit = str(self.s.get("credit") or "")[:90]
        if credit:
            d.text((x + fit.width, y + fit.height + self.u * 1.7), credit, font=font("regular", self.u * 2.1), fill=INK["soft"], anchor="ra")
        if pts:
            self._list(d, pts, n, self.left, y, x - self.left - self.u * 4, self.bottom - y, "dot", 5.0)


def draw_caption(im: Image.Image, cue: Cue, spoken: int, W: int, H: int, dy: int = 0) -> None:
    """One or two lines on a dark panel in the lower part; words already said are bright, the current one is marked."""
    u = H / 100.0
    f = font("semibold", u * 4.3)
    d = ImageDraw.Draw(im, "RGBA")
    rows = [cue.words[: cue.split], cue.words[cue.split:]] if cue.split else [cue.words]
    sp = f.getlength(" ")
    widths = [sum(f.getlength(w.text) for w in r) + sp * (len(r) - 1) for r in rows]
    lh = u * 5.9
    bw, bh = max(widths) + u * 5, lh * len(rows) + u * 2.2
    y0 = H - u * 3.6 - bh - dy  # dy: im may be only the caption band, cut from the picture
    d.rounded_rectangle([(W - bw) / 2, y0, (W + bw) / 2, y0 + bh], u * 1.3, fill=(4, 6, 14, 255), outline=(44, 60, 100, 255), width=max(1, int(u * 0.15)))
    k = 0
    for r, w in zip(rows, widths):
        x, y = (W - w) / 2, y0 + u * 1.0
        for word in r:
            col = INK["gold"] if k == spoken else (255, 255, 255) if k < spoken else (196, 206, 228)
            d.text((x, y), word.text, font=f, fill=col + (255,))
            x += f.getlength(word.text) + sp
            k += 1
        y0 += lh
