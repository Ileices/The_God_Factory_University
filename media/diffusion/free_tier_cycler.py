"""The services that can make a picture, and one call that asks them in order: make_picture().

ComfyUI (a graphics card of yours) is asked first when it runs, because it has no limit. The others are online services
with a key of your own; how often each was used today is counted, so that a free allowance is not overrun.
What comes back is only a suggestion: media/pictures.py looks at it with a vision model before a student sees it.
"""
from __future__ import annotations

import importlib
import sqlite3
import threading
from datetime import date
from pathlib import Path

from core.database import get_setting
from core.logger import log_error
from core.paths import DATA
from media.diffusion.provider_base import ImageProvider

# name: (label, module, class, setting of the key, pictures a day, where to get a key)
SERVICES: dict[str, tuple[str, str, str, str, int | None, str]] = {
    "comfyui": ("ComfyUI on your own graphics card", "comfyui_provider", "ComfyUIProvider", "", None, ""),
    "pollinations": ("Pollinations", "pollinations_provider", "PollinationsProvider", "pollinations_api_key", 50, "https://enter.pollinations.ai/"),
    "huggingface": ("Hugging Face", "huggingface_provider", "HuggingFaceProvider", "hf_api_token", 30, "https://huggingface.co/settings/tokens"),
    "leonardo": ("Leonardo.ai", "leonardo_provider", "LeonardoProvider", "leonardo_api_key", 30, "https://app.leonardo.ai/api"),
    "github_models": ("GitHub Models", "github_models_provider", "GitHubModelsProvider", "github_token", 15, "https://github.com/settings/tokens"),
    "limewire": ("LimeWire", "limewire_provider", "LimeWireProvider", "limewire_api_key", 10, "https://limewire.com/studio"),
    "stability": ("Stability AI", "stability_provider", "StabilityProvider", "stability_api_key", 10, "https://platform.stability.ai/account/keys"),
    "getimg": ("getimg.ai", "getimg_provider", "GetimgProvider", "getimg_api_key", 3, "https://getimg.ai/dashboard"),
    "deepai": ("DeepAI", "deepai_provider", "DeepAIProvider", "deepai_api_key", 5, "https://deepai.org/dashboard/profile"),
    "prodia": ("Prodia (paid per picture)", "prodia_provider", "ProdiaProvider", "prodia_api_key", 20, "https://app.prodia.com/api"),
}
WAIT_S = 45.0


def _count(name: str, add: int = 0) -> int:
    """How many pictures a service made today, after adding some."""
    DATA.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(DATA / "free_tier_usage.db"), timeout=10)
    try:
        con.execute("CREATE TABLE IF NOT EXISTS usage (provider TEXT NOT NULL, date TEXT NOT NULL, count INTEGER DEFAULT 0, PRIMARY KEY (provider, date))")
        today = date.today().isoformat()
        if add:
            con.execute("INSERT INTO usage (provider, date, count) VALUES (?, ?, ?) ON CONFLICT(provider, date) DO UPDATE SET count = count + excluded.count", (name, today, add))
            con.commit()
        row = con.execute("SELECT count FROM usage WHERE provider = ? AND date = ?", (name, today)).fetchone()
        return row[0] if row else 0
    finally:
        con.close()


def service(name: str) -> ImageProvider | None:
    try:
        _, module, cls, *_ = SERVICES[name]
        return getattr(importlib.import_module(f"media.diffusion.{module}"), cls)()
    except (KeyError, ImportError, AttributeError) as exc:
        log_error(f"picture service {name}: {exc}", category="diffusion", error_id="PROVIDER_LOAD")
        return None


def left_today(name: str) -> int | None:
    """Pictures left today; None = no limit (your own graphics card, or a paid plan)."""
    limit = SERVICES[name][4]
    return None if limit is None or get_setting(f"{name}_paid_tier", "") else max(0, limit - _count(name))


def usable() -> list[str]:
    """The services that could make a picture now, the one chosen in the settings first."""
    chosen = get_setting("image_provider", "")
    out = []
    for name in sorted(SERVICES, key=lambda n: n != chosen):
        key = SERVICES[name][3]
        if key and not get_setting(key, "") or left_today(name) == 0:
            continue
        s = service(name)
        if s and s.is_available():
            out.append(name)
    return out


def make_picture(prompt: str, width: int = 960, height: int = 640) -> tuple[Path | None, str]:
    """(file, service) from the first service that delivers, or (None, "")."""
    for name in usable():
        got: dict = {}

        def work(s=service(name)) -> None:
            try:
                got["file"] = s.generate_image(prompt, width, height)
            except Exception as exc:  # noqa: BLE001 - another service is asked
                got["error"] = f"{type(exc).__name__}: {exc}"
        t = threading.Thread(target=work, daemon=True)
        t.start()
        t.join(float(get_setting("comfyui_timeout_s", "300") or 300) if name == "comfyui" else WAIT_S)
        if got.get("file") and Path(got["file"]).is_file():
            _count(name, 1)
            return Path(got["file"]), name
        log_error(f"picture service {name}: {got.get('error') or ('no answer in time' if t.is_alive() else 'it sent no picture')}", category="diffusion", error_id="PROVIDER_FAILED")
    return None, ""
