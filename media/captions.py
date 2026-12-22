"""Captions: when each word is spoken, how words become readable two-line captions, and the subtitle files.

Timing comes from the voice engine when it reports it (edge-tts: every word with its start and length). Engines that do
not report it get an estimate over the real length of the audio: longer words take longer, and punctuation pauses.

A caption is one or two balanced lines that end where a reader would pause (a sentence, a clause, before "and" or
"because"), stays long enough to read, and never leaves one word alone. The same captions are drawn on the video and
written next to it as .vtt and .srt, so players, search and screen readers can use them.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

MAX_CHARS = 42          # per line: the usual limit for subtitles
MAX_LINES = 2
MIN_SECONDS = 1.0
MAX_SECONDS = 6.5
_SENTENCE = re.compile(r"[.!?]['\")\]]?$")
_CLAUSE = re.compile(r"[,;:\u2013\u2014]['\")\]]?$")
_JOINERS = {"and", "but", "or", "so", "because", "which", "that", "when", "while", "where", "if", "then", "until", "unless", "although"}
# words that belong to what follows: a line or caption never ends on one, and none starts with a lone preposition by choice
_LEANING = _JOINERS | {"a", "an", "the", "of", "to", "in", "on", "at", "by", "for", "from", "with", "into", "as", "is", "are", "was", "were", "be", "can",
                       "will", "your", "its", "this", "these", "their", "my", "our", "not", "no", "than", "before", "after", "between", "about"}
_NOT_END = {"e.g.", "i.e.", "etc.", "vs.", "dr.", "mr.", "mrs.", "ms.", "fig.", "no.", "approx."}


@dataclass
class Word:
    text: str
    start: float
    end: float


@dataclass
class Cue:
    start: float
    end: float
    words: list[Word] = field(default_factory=list)
    split: int = 0  # how many words are on the first line (0 = all of them)

    @property
    def lines(self) -> list[str]:
        t = [w.text for w in self.words]
        return [" ".join(t[: self.split]), " ".join(t[self.split:])] if self.split else [" ".join(t)]

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


# ─── Word timing ──────────────────────────────────────────────────────────────

def timing_file(audio: Path) -> Path:
    return Path(str(audio) + ".words.json")


def save_timing(audio: Path, items: list[tuple[str, float, float]]) -> None:
    timing_file(audio).write_text(json.dumps([[t, round(s, 3), round(e, 3)] for t, s, e in items]), encoding="utf-8")


def _weight(token: str) -> float:
    w = 1.0 + 0.32 * len(re.sub(r"[^\w]", "", token))
    if _SENTENCE.search(token):
        w += 2.2
    elif _CLAUSE.search(token):
        w += 1.0
    return w


def estimate(tokens: list[str], start: float, end: float) -> list[Word]:
    """Words spread over a span by how long each takes to say (a pause after punctuation belongs to nobody)."""
    weights = [_weight(t) for t in tokens]
    unit = (end - start) / max(sum(weights), 0.001)
    out, t = [], start
    for tok, w in zip(tokens, weights):
        spoken = (1.0 + 0.32 * len(re.sub(r"[^\w]", "", tok))) * unit
        out.append(Word(tok, t, t + spoken))
        t += w * unit
    return out


def word_times(text: str, audio: Path | None, duration: float) -> list[Word]:
    """Every word of the narration with its start and end. The engine's own words are matched to the written text, so
    captions keep its punctuation and spelling; words the engine did not report are placed between their neighbours."""
    tokens = text.split()
    if not tokens:
        return []
    heard: list[list] = []
    try:
        heard = json.loads(timing_file(audio).read_text(encoding="utf-8")) if audio else []
    except (OSError, ValueError):
        heard = []
    if not heard:
        return estimate(tokens, 0.05, max(duration - 0.15, 0.5))
    # position of every token in the text, then walk both in step
    spans, pos = [], 0
    for tok in tokens:
        i = text.index(tok, pos)
        spans.append((i, i + len(tok)))
        pos = i + len(tok)
    times: list[list[float] | None] = [None] * len(tokens)
    low, cur, ti = text.lower(), 0, 0
    for word, s, e in heard:
        i = low.find(str(word).lower(), cur)
        if i < 0 or i - cur > 60:
            continue
        cur = i + len(str(word))
        while ti < len(spans) - 1 and spans[ti][1] <= i:
            ti += 1
        if times[ti] is None:
            times[ti] = [float(s), float(e)]
        else:
            times[ti][1] = float(e)  # one written token can be several spoken words ("x[0]")
    out: list[Word] = []
    i = 0
    while i < len(tokens):
        if times[i] is not None:
            out.append(Word(tokens[i], times[i][0], max(times[i][1], times[i][0] + 0.05)))
            i += 1
            continue
        j = i
        while j < len(tokens) and times[j] is None:
            j += 1
        a = out[-1].end if out else 0.05
        b = times[j][0] if j < len(tokens) else max(duration - 0.1, a + 0.1)
        out += estimate(tokens[i:j], a, max(b, a + 0.05 * (j - i)))
        i = j
    return out


# ─── Words to captions ────────────────────────────────────────────────────────

def _length(words: list[Word]) -> int:
    return sum(len(w.text) for w in words) + max(0, len(words) - 1)


def _ends_sentence(w: Word) -> bool:
    return bool(_SENTENCE.search(w.text)) and w.text.lower() not in _NOT_END


def _best_split(words: list[Word]) -> int:
    """Where the second line starts: near the middle, after punctuation or before a joining word, first line not longer
    than it may be."""
    if _length(words) <= MAX_CHARS:
        return 0
    best, score = 0, 1e9
    for k in range(1, len(words)):
        a, b = _length(words[:k]), _length(words[k:])
        if a > MAX_CHARS or b > MAX_CHARS:
            continue
        s = abs(a - b) * 1.0
        if _CLAUSE.search(words[k - 1].text) or _ends_sentence(words[k - 1]):
            s -= 14
        elif words[k].text.lower() in _JOINERS:
            s -= 7
        elif words[k].text.lower() in ("in", "on", "up", "out", "off", "of"):
            s += 6  # "put / in" splits a verb from its word
        if words[k - 1].text.lower() in _LEANING:
            s += 12  # never leave "the" hanging at the end of a line
        if s < score:
            best, score = k, s
    return best


def _fits(words: list[Word]) -> bool:
    return _length(words) <= MAX_CHARS or _best_split(words) > 0


def cues(words: list[Word], end: float | None = None) -> list[Cue]:
    out: list[list[Word]] = []
    i = 0
    while i < len(words):
        # the longest run that fits, then back up to the best place to pause
        j = i + 1
        while j < len(words) and _fits(words[i:j + 1]) and words[j].end - words[i].start <= MAX_SECONDS and not _ends_sentence(words[j - 1]):
            j += 1
        if j < len(words) and not _ends_sentence(words[j - 1]):
            best, score = j, -1e9
            for k in range(j, i + 1, -1):
                used = _length(words[i:k]) / (2 * MAX_CHARS)
                s = used * 10
                if _CLAUSE.search(words[k - 1].text):
                    s += 6
                elif words[k].text.lower() in _JOINERS:
                    s += 3
                elif words[k].text.lower() in _LEANING - _JOINERS:
                    s -= 3
                if words[k - 1].text.lower() in _LEANING:
                    s -= 6
                rest = next((n for n in range(k, len(words)) if _ends_sentence(words[n])), len(words) - 1) - k + 1
                if rest <= 2:
                    s -= 8  # do not leave the last word or two of a sentence for a caption of their own
                elif _fits(words[k:k + rest]):
                    s += 2.5  # the rest of the sentence is then one whole caption
                if s > score:
                    best, score = k, s
            j = best
        out.append(words[i:j])
        i = j
    # a very short caption joins its neighbour when both fit
    merged: list[list[Word]] = []
    for g in out:
        if merged and (g[-1].end - g[0].start < MIN_SECONDS or len(g) == 1 or merged[-1][-1].end - merged[-1][0].start < 0.7) \
                and _fits(merged[-1] + g) and g[-1].end - merged[-1][0].start <= MAX_SECONDS:
            merged[-1] = merged[-1] + g
        else:
            merged.append(g)
    res = [Cue(g[0].start, g[-1].end, g, _best_split(g)) for g in merged]
    for a, b in zip(res, res[1:]):  # stay on screen through a short pause; never overlap
        a.end = b.start if b.start - a.end < 0.5 else min(b.start, max(a.end + 0.35, a.start + MIN_SECONDS))
    if res:
        last = res[-1]
        last.end = min(end, max(last.end + 0.6, last.start + MIN_SECONDS)) if end else last.end + 0.6
    return res


# ─── Subtitle files ───────────────────────────────────────────────────────────

def _stamp(t: float, sep: str) -> str:
    ms = max(0, int(round(t * 1000)))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}{sep}{ms % 1000:03d}"


def to_vtt(items: list[Cue], chapters: list[tuple[float, str]] | None = None) -> str:
    out = ["WEBVTT", ""]
    for n, title in chapters or []:
        out += [f"NOTE {_stamp(n, '.')} {title}", ""]
    for c in items:
        out += [f"{_stamp(c.start, '.')} --> {_stamp(c.end, '.')}", c.text.replace("-->", "->"), ""]
    return "\n".join(out)


def to_srt(items: list[Cue]) -> str:
    return "\n".join(f"{i}\n{_stamp(c.start, ',')} --> {_stamp(c.end, ',')}\n{c.text}\n" for i, c in enumerate(items, 1))


def write_files(video: Path, items: list[Cue], chapters: list[tuple[float, str]] | None = None) -> list[Path]:
    vtt, srt = video.with_suffix(".vtt"), video.with_suffix(".srt")
    vtt.write_text(to_vtt(items, chapters), encoding="utf-8")
    srt.write_text(to_srt(items), encoding="utf-8")
    return [vtt, srt]
