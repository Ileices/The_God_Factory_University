"""A natural voice on this computer: Kokoro (82M parameters, Apache-2.0) through ONNX Runtime.

No account, no internet after the first download, no limit on how much is said, and as many sentences at once as the
processor carries. A lecture is spoken sentence by sentence, so the captions know when each sentence starts and ends.

    python -m media.local_voice install      the packages and the voice (about 350 MB, once)
    python -m media.local_voice say "Hello"  a test, written to local_voice.mp3
"""
from __future__ import annotations

import importlib
import importlib.util
import os
import re
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path
from typing import Callable

from core.paths import MODELS

SOURCE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
FILES = {"kokoro-v1.0.onnx": 325_000_000, "voices-v1.0.bin": 28_000_000}  # and about how big each is
FOLDER = MODELS / "kokoro"
PACKAGES = ["onnxruntime", "espeakng-loader", "phonemizer-fork"]
ALONE = ["kokoro-onnx==0.6.1"]  # without what it asks for: it wants NumPy 2, and works with the 1.26 used here
VOICES = {
    "Michael (US, calm)": "am_michael", "Fenrir (US, lively)": "am_fenrir", "Puck (US, light)": "am_puck",
    "Heart (US, warm)": "af_heart", "Bella (US, expressive)": "af_bella", "Nicole (US, quiet)": "af_nicole",
    "Emma (UK, clear)": "bf_emma", "George (UK, calm)": "bm_george",
}
# the voice chosen for the online service, and the one here that is closest to it
_LIKE = {"guy": "am_michael", "davis": "am_puck", "brian": "am_michael", "andrew": "am_fenrir", "ryan": "bm_george", "william": "bm_george",
         "sonia": "bf_emma", "natasha": "bf_emma", "libby": "bf_emma", "jenny": "af_bella", "emma": "af_bella"}
THREADS = 4  # one sentence gains little from more. Measured with 32 cores: 10 times real time with 16 texts at once; other splits are slower, memory is the limit
_make, _phonemes = threading.Lock(), threading.Lock()
_engine = None


def files_ready() -> bool:
    return all((FOLDER / n).is_file() and (FOLDER / n).stat().st_size > size * 0.9 for n, size in FILES.items())


def available() -> bool:
    return files_ready() and all(importlib.util.find_spec(m) for m in ("kokoro_onnx", "onnxruntime", "phonemizer", "espeakng_loader"))


def at_once() -> int:
    """How many texts to speak side by side."""
    return max(1, min(16, (os.cpu_count() or 4) // THREADS))


def download(say: Callable[[str], None] = lambda t: None) -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    for name, size in FILES.items():
        out = FOLDER / name
        if out.is_file() and out.stat().st_size > size * 0.9:
            continue
        part = out.with_name(f"{name}.{os.getpid()}.part")
        with urllib.request.urlopen(urllib.request.Request(SOURCE + name, headers={"User-Agent": "lecture-renderer/1.0"}), timeout=60) as r, open(part, "wb") as f:
            total, got, told = int(r.headers.get("Content-Length") or 0), 0, 0
            while chunk := r.read(1 << 20):
                f.write(chunk)
                got += len(chunk)
                if got - told > 5e7:
                    told = got
                    say(f"{name}: {got // 1_000_000} of {total // 1_000_000} MB")
        if got < size * 0.9 or (total and got != total):
            part.unlink(missing_ok=True)
            raise RuntimeError(f"{name} did not arrive completely")
        os.replace(part, out)


def install(say: Callable[[str], None] = lambda t: None) -> tuple[bool, str]:
    """Packages into the Python that runs this, the voice into the models folder. Safe to call again."""
    try:
        for args in ([*PACKAGES, "numpy<2"], ["--no-deps", *ALONE]):
            r = subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", *args], capture_output=True, text=True, timeout=900)
            if r.returncode:
                return False, r.stderr.strip()[-500:]
        importlib.invalidate_caches()
        say("downloading the voice (about 350 MB, once)")
        download(say)
    except Exception as exc:  # noqa: BLE001 - told to whoever asked for it
        return False, f"{type(exc).__name__}: {exc}"
    return (True, "The local voice is ready") if available() else (False, "installed, but Python does not find it")


def _load():
    global _engine
    with _make:
        if _engine is None:
            import onnxruntime as rt
            from kokoro_onnx import Kokoro
            o = rt.SessionOptions()
            o.intra_op_num_threads = THREADS
            o.log_severity_level = 3
            _engine = Kokoro.from_session(rt.InferenceSession(str(FOLDER / "kokoro-v1.0.onnx"), o, providers=["CPUExecutionProvider"]), str(FOLDER / "voices-v1.0.bin"))
        return _engine


def voice_for(name: str) -> str:
    if re.fullmatch(r"[a-z]{2}_[a-z]+", name or ""):
        return name
    m = re.match(r"\w+-\w+-(\w+?)(?:Multilingual)?Neural$", name or "")
    return _LIKE.get(m.group(1).lower() if m else "", "af_heart")


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+(?=[\"'(\[]?[A-Z0-9])", " ".join(text.split())) if s]


def say_to(text: str, out: Path, voice: str = "", rate: str = "+0%") -> None:
    """Speak a text into a sound file, with the time of every word next to it."""
    import numpy as np
    from media.captions import estimate, save_timing
    from media.video.segment import ffmpeg_exe, quiet
    k, who = _load(), voice_for(voice)
    m = re.match(r"([+-]?\d+)%", rate or "")
    speed = min(1.6, max(0.6, 1 + (int(m.group(1)) if m else 0) / 100))
    lang = "en-gb" if who.startswith("b") else "en-us"
    parts, words, at = [], [], 0.0
    for s in sentences(text):
        with _phonemes:  # espeak keeps its state in one place
            ph = k.tokenizer.phonemize(s, lang)
        if not ph.strip():
            continue
        sound, sr = k.create(ph, voice=who, speed=speed, lang=lang, is_phonemes=True)
        pause = 0.38 if s.endswith("?") else 0.28
        n = len(sound) / sr
        words += [(w.text, w.start, w.end) for w in estimate(s.split(), at + 0.03, at + n + 0.12)]
        parts += [sound, np.zeros(int(pause * sr), np.float32)]
        at += n + int(pause * sr) / sr
    if not parts:
        raise RuntimeError("nothing to say")
    pcm = (np.clip(np.concatenate(parts), -1, 1) * 32767).astype(np.int16).tobytes()
    r = subprocess.run([ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", "-f", "s16le", "-ac", "1", "-ar", "24000", "-i", "-", "-b:a", "96k", "-f", "mp3", str(out)],
                       input=pcm, capture_output=True, timeout=300, **quiet())
    if r.returncode:
        raise RuntimeError(r.stderr.decode("utf-8", "replace")[-300:])
    save_timing(out, words)


if __name__ == "__main__":
    if sys.argv[1:2] == ["install"]:
        ok, msg = install(lambda t: print(t, flush=True))
        print(msg)
        sys.exit(0 if ok else 1)
    if sys.argv[1:2] == ["say"]:
        say_to(" ".join(sys.argv[2:]) or "Hello.", Path("local_voice.mp3"))
        print("local_voice.mp3")
    else:
        print(__doc__)
