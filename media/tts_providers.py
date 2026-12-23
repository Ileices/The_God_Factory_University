"""The programs that can speak a text, asked in order until one delivers.

    kokoro      a natural voice on this computer (media/local_voice.py), without account or limit
    edge_tts    Microsoft's natural voices, over the internet
    elevenlabs  only when it is chosen: needs an account
    pyttsx3     the voice of the operating system, when nothing else works
"""
from __future__ import annotations

import abc
import importlib
import importlib.util
import logging
import subprocess
import sys
import threading
import time
from pathlib import Path

_log = logging.getLogger(__name__)
_EDGE = threading.Semaphore(3)


# ─── Dependency installer ────────────────────────────────────────────────────

def _pip_install(*packages: str, extra_args: list[str] | None = None) -> tuple[bool, str]:
    """Install packages via pip in the current Python environment.

    Returns (success, message).
    """
    cmd = [sys.executable, "-m", "pip", "install", "--quiet", *packages]
    if extra_args:
        cmd.extend(extra_args)
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=300,
        )
        if result.returncode == 0:
            # Force importlib to rediscover newly installed packages
            importlib.invalidate_caches()
            return True, f"Installed: {', '.join(packages)}"
        return False, result.stderr.strip()[-500:]
    except subprocess.TimeoutExpired:
        return False, "Install timed out after 5 minutes"
    except Exception as exc:
        return False, str(exc)


# ─── Abstract base ───────────────────────────────────────────────────────────

class TTSProvider(abc.ABC):
    name: str = "base"
    engine_type: str = "local"          # local | cloud | offline
    priority: int = 99
    pip_packages: list[str] = []        # Packages to auto-install

    @abc.abstractmethod
    def synthesize(self, text: str, out_path: Path, voice: str = "",
                   rate: str = "+0%", pitch: str = "+0Hz") -> bool:
        """Synthesize text to audio file. Returns True on success."""

    @abc.abstractmethod
    def is_available(self) -> bool:
        """Whether this engine is installed and ready."""

    def install_deps(self) -> tuple[bool, str]:
        """Auto-install this engine's pip dependencies. Returns (ok, msg)."""
        if not self.pip_packages:
            return True, "No dependencies needed"
        return _pip_install(*self.pip_packages)

    def voices(self) -> dict[str, str]:
        """Return {display_name: voice_id} dict. Override per engine."""
        return {}


# ─── Local engines ───────────────────────────────────────────────────────────

class KokoroTTSProvider(TTSProvider):
    """The natural voice on this computer (media/local_voice.py). The `kokoro` package itself needs PyTorch and spaCy,
    several gigabytes, and could not be installed next to the versions used here; this is the same voice without them."""
    name = "kokoro"
    engine_type = "local"
    priority = 1

    def install_deps(self) -> tuple[bool, str]:
        from media.local_voice import install
        return install()

    def is_available(self) -> bool:
        from media.local_voice import available
        return available()

    def synthesize(self, text: str, out_path: Path, voice: str = "",
                   rate: str = "+0%", pitch: str = "+0Hz") -> bool:
        from media.local_voice import say_to
        say_to(text, out_path, voice, rate)
        return out_path.exists() and out_path.stat().st_size > 500

    def voices(self) -> dict[str, str]:
        from media.local_voice import VOICES
        return VOICES


# ─── Cloud engines ───────────────────────────────────────────────────────────

class ElevenLabsTTSProvider(TTSProvider):
    """Through the web address of the service: its Python package changes its calls with every version."""
    name = "elevenlabs"
    engine_type = "cloud"
    priority = 20  # only when chosen: a free account carries 10,000 letters a month, less than one long lecture
    url = "https://api.elevenlabs.io/v1/text-to-speech"

    def is_available(self) -> bool:
        from core.database import get_setting
        return bool(get_setting("elevenlabs_api_key", ""))

    def synthesize(self, text: str, out_path: Path, voice: str = "",
                   rate: str = "+0%", pitch: str = "+0Hz") -> bool:
        import requests
        from core.database import get_setting
        r = requests.post(f"{self.url}/{voice or '21m00Tcm4TlvDq8ikWAM'}", params={"output_format": "mp3_44100_128"}, timeout=120,
                          headers={"xi-api-key": str(get_setting("elevenlabs_api_key", ""))}, json={"text": text, "model_id": "eleven_multilingual_v2"})
        if r.status_code != 200:
            _log.warning("elevenlabs: HTTP %s %s", r.status_code, r.text[:200])
            return False
        out_path.write_bytes(r.content)
        return out_path.stat().st_size > 500

    def voices(self) -> dict[str, str]:
        return {"Rachel (calm)": "21m00Tcm4TlvDq8ikWAM"}


class EdgeTTSProvider(TTSProvider):
    name = "edge_tts"
    engine_type = "cloud"
    priority = 10
    pip_packages = ["edge-tts"]

    def is_available(self) -> bool:
        return importlib.util.find_spec("edge_tts") is not None

    def synthesize(self, text: str, out_path: Path, voice: str = "",
                   rate: str = "+0%", pitch: str = "+0Hz") -> bool:
        """The service refuses a computer that asks too much at once: few requests side by side, and a pause before the
        next try, instead of falling to a robot voice in the middle of a lecture."""
        from media.audio_engine import _synth_edge_tts
        for wait in (0, 4, 15):
            time.sleep(wait)
            try:
                with _EDGE:
                    _synth_edge_tts(text, out_path, voice or "en-US-AriaNeural", rate, pitch)
                if out_path.exists() and out_path.stat().st_size > 1000:
                    return True
            except Exception as exc:  # noqa: BLE001 - tried again, then the next engine
                _log.warning("edge-tts: %s", exc)
        return False

    def voices(self) -> dict[str, str]:
        from media.audio_engine import VOICES
        return VOICES


class Pyttsx3Provider(TTSProvider):
    name = "pyttsx3"
    engine_type = "offline"
    priority = 99
    pip_packages = ["pyttsx3"]

    def is_available(self) -> bool:
        return importlib.util.find_spec("pyttsx3") is not None

    def synthesize(self, text: str, out_path: Path, voice: str = "",
                   rate: str = "+0%", pitch: str = "+0Hz") -> bool:
        try:
            import pyttsx3
            engine = pyttsx3.init()
            engine.setProperty("rate", 165)
            engine.save_to_file(text, str(out_path))
            engine.runAndWait()
            return out_path.exists() and out_path.stat().st_size > 100
        except Exception:
            pass
        return False


# ─── Central registry & cycling ──────────────────────────────────────────────

ALL_ENGINES: list[TTSProvider] = [
    KokoroTTSProvider(),
    ElevenLabsTTSProvider(),
    EdgeTTSProvider(),
    Pyttsx3Provider(),
]


def get_available_engines() -> list[TTSProvider]:
    """Return all engines that are installed and ready, sorted by priority."""
    return sorted(
        [e for e in ALL_ENGINES if e.is_available()],
        key=lambda e: e.priority,
    )


def get_all_engine_status() -> list[dict]:
    """Which engines there are and whether each is ready."""
    return [{"name": e.name, "type": e.engine_type, "available": e.is_available(), "priority": e.priority} for e in ALL_ENGINES]


def _engine_voice(engine_name: str) -> str:
    try:
        from core.database import get_setting
        return get_setting(f"tts_voice__{engine_name}", "") or ""
    except Exception:
        return ""


def synth_with_cycling(text: str, out_path: Path, voice: str = "",
                       rate: str = "+0%", pitch: str = "+0Hz",
                       preferred_engine: str = "") -> tuple[bool, str]:
    """Try all available TTS engines in priority order until one succeeds.

    If *preferred_engine* is set and available, try it first.
    Returns (success, engine_name_used).
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    engines = get_available_engines()
    if not engines:
        return False, "none"

    # Move preferred engine to front if specified
    if preferred_engine:
        engines = sorted(engines, key=lambda e: (0 if e.name == preferred_engine else 1, e.priority))

    for engine in engines:
        # the configured voice is an Edge voice id ("en-US-AriaNeural"): other engines read it as a model name or
        # path and failed; they get their own voice setting (tts_voice__<engine>) or their default
        # (kokoro picks the voice most like it)
        engine_voice = voice if engine.name == "edge_tts" else _engine_voice(engine.name) or (voice if engine.name == "kokoro" else "")
        try:
            ok = engine.synthesize(text, out_path, engine_voice, rate, pitch)
        except Exception as exc:  # noqa: BLE001 - try the next engine
            _log.warning("%s: %s", engine.name, exc)
            ok = False
        # an engine that "succeeds" with a header-only file (no audio) has failed
        if ok and out_path.exists() and out_path.stat().st_size > 1024:
            return True, engine.name
        try:
            out_path.unlink()
        except OSError:
            pass

    return False, "none"


def voices_at_once() -> int:
    """How many scenes to speak side by side: as many as the processor carries for the local voice, few for an online service."""
    from core.database import get_setting
    preferred = get_setting("tts_engine", "")
    names = [e.name for e in get_available_engines()]
    first = preferred if preferred in names else (names or [""])[0]
    if first == "kokoro":
        from media.local_voice import at_once
        return at_once()
    return 3 if first == "edge_tts" else 1


def auto_install(engine_name: str) -> tuple[bool, str]:
    """Install dependencies for a specific TTS engine by name.

    Returns (success, message). Called from the Media Setup UI.
    """
    for e in ALL_ENGINES:
        if e.name == engine_name:
            return e.install_deps()
    return False, f"Unknown engine: {engine_name}"
