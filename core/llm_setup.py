"""Choosing the model that writes and teaches: what this computer can run, where models are, and whether one works.

    hardware()            memory and graphics cards of this computer, and the model that suits them
    find_in_network()     computers of the home network on which Ollama or LM Studio answers
    models(service, ...)  the models a service has right now
    use(service, ...)     choose one; every service keeps its own key, model and address
    measure()             ask it something, and learn how fast it writes and whether it runs on the graphics card
    pull(model, ...)      load a model with Ollama, telling the progress
"""
from __future__ import annotations

import json
import os
import platform
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Iterator

import requests

from core.database import get_setting, set_setting
from llm.catalogue import PROVIDER_CATALOGUE, RETIRED

LOCAL = ("ollama", "lmstudio")
PORTS = {11434: "ollama", 1234: "lmstudio"}

# name for Ollama, gigabytes of its file, what to expect
SUGGESTED = [
    ("gemma3:27b", 17.4, "Writes the best courses of these."),
    ("gemma3:12b", 8.1, "Good courses at a good speed. Recommended if it fits."),
    ("gemma3:4b", 3.4, "For small computers. Good for questions and quizzes; its courses are thin."),
]


# ─── This computer ────────────────────────────────────────────────────────────

def _run(cmd: list[str]) -> str:
    flags: dict[str, Any] = {"creationflags": 0x08000000} if os.name == "nt" else {}
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=8, stdin=subprocess.DEVNULL, **flags).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _cards_nvidia() -> list[dict]:
    out = []
    for line in _run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"]).splitlines():
        name, _, mb = line.rpartition(",")
        if name and mb.strip().isdigit():
            out.append({"name": name.strip(), "gb": round(int(mb) / 1024, 1)})
    return out


def _cards_windows() -> list[dict]:
    """Every maker's cards, from the registry entries of the display drivers."""
    import winreg
    out, root = [], r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    for i in range(16):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"{root}\{i:04d}") as k:
                size = winreg.QueryValueEx(k, "HardwareInformation.qwMemorySize")[0]
                name = winreg.QueryValueEx(k, "DriverDesc")[0]
        except OSError:
            continue
        if isinstance(size, int) and size > 0:
            out.append({"name": str(name), "gb": round(size / 1024 ** 3, 1)})
    return out


def _cards_linux() -> list[dict]:
    out = []
    for f in Path("/sys/class/drm").glob("card*/device/mem_info_vram_total"):  # AMD
        try:
            out.append({"name": "AMD graphics card", "gb": round(int(f.read_text()) / 1024 ** 3, 1)})
        except (OSError, ValueError):
            pass
    return out


def hardware() -> dict[str, Any]:
    """{ram_gb, cards: [{name, gb}], room_gb, model, why}: the largest suggested model that fits with room for its context."""
    import psutil
    ram = round(psutil.virtual_memory().total / 1024 ** 3, 1)
    cards = _cards_nvidia()
    if not cards and os.name == "nt":
        cards = _cards_windows()
    elif not cards and sys.platform.startswith("linux"):
        cards = _cards_linux()
    apple = sys.platform == "darwin" and platform.machine() == "arm64"
    room = ram * 0.7 if apple else max((c["gb"] for c in cards), default=0.0)
    fits = [m for m in SUGGESTED if m[1] * 1.2 + 0.8 <= room]
    if fits:
        return {"ram_gb": ram, "cards": cards, "room_gb": room, "model": fits[0][0], "why": "fits into the memory of the graphics card"}
    return {"ram_gb": ram, "cards": cards, "room_gb": room, "model": SUGGESTED[-1][0] if ram >= 7 else "",
            "why": "has to run on the processor here, which is slow. A stronger computer of yours or a service on the internet writes courses much faster"}


# ─── Where models are ─────────────────────────────────────────────────────────

def _own_address() -> str:
    """This computer's address in the home network ("" without one). Nothing is sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
        except OSError:
            return ""


def find_in_network(wait: float = 0.6) -> list[dict]:
    """[{service, url, models}] for this computer and its neighbours (the last number of the address varied, home networks only)."""
    import ipaddress
    own, hosts = _own_address(), ["localhost"]
    if own and ipaddress.ip_address(own).is_private and not own.startswith("127."):
        near = own.rsplit(".", 1)[0]
        hosts += [f"{near}.{i}" for i in range(1, 255) if f"{near}.{i}" != own]

    def look(at: tuple[str, int]) -> dict | None:
        try:
            socket.create_connection(at, timeout=wait).close()
        except OSError:
            return None
        url, service = f"http://{at[0]}:{at[1]}", PORTS[at[1]]
        have, _ = models(service, url=url)
        return {"service": service, "url": url, "models": have} if have else None

    with ThreadPoolExecutor(64) as pool:
        return [f for f in pool.map(look, [(h, p) for h in hosts for p in PORTS]) if f]


def address(service: str, url: str = "") -> str:
    """What a person typed as an address, made whole: "192.168.1.50" is http://192.168.1.50:11434 for Ollama."""
    url = url.strip().rstrip("/")
    if not url:
        base = PROVIDER_CATALOGUE[service]["base_url"]
        return base.removesuffix("/v1") if service in LOCAL else base
    if service in LOCAL:
        url = url.removesuffix("/v1")
        url = url if "://" in url else "http://" + url
        if ":" not in url.split("://", 1)[1]:
            url += f":{next(p for p, s in PORTS.items() if s == service)}"
    return url


def models(service: str, key: str = "", url: str = "") -> tuple[list[dict], str]:
    """([{name, gb}], what went wrong) for the models a service has now. Models that cannot hold a conversation are left out."""
    base = address(service, url)
    try:
        if service == "ollama":
            r = requests.get(base + "/api/tags", timeout=6)
            r.raise_for_status()
            have = [{"name": m["name"], "gb": round(m.get("size", 0) / 1e9, 1)} for m in r.json().get("models", [])]
        else:
            key = key or stored(service)["key"]
            head = {"x-api-key": key, "anthropic-version": "2023-06-01"} if service == "anthropic" else {"Authorization": f"Bearer {key or 'none'}"}
            r = requests.get(base + ("/v1" if service in (*LOCAL, "anthropic") else "") + "/models", headers=head, timeout=12)
            if r.status_code in (401, 403):
                return [], "The service does not accept this key."
            r.raise_for_status()
            d = r.json()
            have = [{"name": str(m.get("id")), "gb": 0.0} for m in (d.get("data", []) if isinstance(d, dict) else d) if m.get("id")]
    except (requests.RequestException, ValueError, KeyError, AttributeError, TypeError):
        return [], f"Nothing answers at {base}."
    no = ("embed", "whisper", "tts", "guard", "moderation", "dall-e", "image", "transcribe", "realtime", "rerank", "bge-", "sora")
    return sorted((m for m in have if not any(n in m["name"].lower() for n in no)), key=lambda m: m["name"].lower()), ""


# ─── Choosing ─────────────────────────────────────────────────────────────────

def stored(service: str) -> dict[str, str]:
    """What is remembered for a service: {key, model, url}."""
    now = get_setting("llm_provider", "ollama") == service
    return {k: get_setting(f"llm_{n}" if now else f"llm_{n}__{service}", "") for k, n in (("key", "api_key"), ("model", "model"), ("url", "base_url"))}


def use(service: str, model: str, key: str = "", url: str = "") -> None:
    """Work with this model from now on. The one used until now is remembered with its own key and address, so that a key is
    never sent to another service."""
    if service not in PROVIDER_CATALOGUE:
        raise ValueError(RETIRED.get(service, f"there is no service called {service}"))
    before = get_setting("llm_provider", "ollama")
    if not key and service not in LOCAL:
        key = stored(service)["key"]
    if before != service:
        for name in ("api_key", "model", "base_url"):
            set_setting(f"llm_{name}__{before}", get_setting(f"llm_{name}", ""))
    set_setting("llm_provider", service)
    set_setting("llm_model", model)
    set_setting("llm_api_key", key or PROVIDER_CATALOGUE[service]["default_api_key"] or "")
    set_setting("llm_base_url", address(service, url) + "/v1" if service in LOCAL else "")
    set_setting("course_tokens_per_s", "0")  # the speed of the old one says nothing about this one


def forget_key(service: str) -> None:
    set_setting(f"llm_api_key__{service}", "")
    if get_setting("llm_provider", "ollama") == service:
        set_setting("llm_api_key", "")


def first_choice() -> str:
    """On a new installation: take a model that is already there, so that everything works without a visit to this page.
    Only while nobody has chosen; the first settings name a model that is hardly ever installed."""
    if get_setting("llm_provider", "ollama") != "ollama" or get_setting("llm_model", "") not in ("", "llama3"):
        return ""
    url = get_setting("llm_base_url", "")
    have, _ = models("ollama", url=url)
    if not have or any(m["name"].split(":")[0] == "llama3" for m in have):
        return ""
    room = hardware()["room_gb"]
    fits = [m for m in have if m["gb"] * 1.2 + 0.8 <= room and "cod" not in m["name"]]
    best = max(fits, key=lambda m: m["gb"]) if fits else min(have, key=lambda m: m["gb"])
    use("ollama", best["name"], url=url)
    return best["name"]


# ─── Does it work, and how fast ───────────────────────────────────────────────

def placement(url: str, model: str) -> float | None:
    """How much of a loaded Ollama model lies in the memory of the graphics card: 1.0 is all of it."""
    try:
        for m in requests.get(address("ollama", url) + "/api/ps", timeout=5).json().get("models", []):
            if m.get("name") in (model, f"{model}:latest"):
                return round(m.get("size_vram", 0) / max(1, m.get("size", 1)), 2)
    except (requests.RequestException, ValueError, AttributeError):
        pass
    return None


def measure() -> dict[str, Any]:
    """{ok, answer, tokens_per_s, on_card, note} or {ok: False, error} for the chosen model."""
    from llm.providers import ModelError, cfg_from_settings, complete_text
    cfg = cfg_from_settings()
    try:
        complete_text(cfg, "You are a teacher.", "Say hello in one short sentence.", 40)  # loads the model: that is not its speed
        t = time.time()
        text = complete_text(cfg, "You are a teacher.", "Explain in about 120 words why the sky is blue.", 400).strip()
        spent = max(0.05, time.time() - t)
    except (ModelError, ValueError) as err:
        said = str(err)
        return {"ok": False, "error": said.split(") ", 1)[-1] if said.startswith("(") else said}
    if not text:
        return {"ok": False, "error": "The model answered with nothing."}
    speed = round(len(text) / 4 / spent, 1)
    set_setting("course_tokens_per_s", str(speed))
    share, note = placement(cfg.base_url, cfg.model) if cfg.provider == "ollama" else None, ""
    if share is not None and share < 0.95:
        note = (f"Only {share:.0%} of the model fits on the graphics card, the rest runs on the processor. A smaller model would be much faster."
                if share > 0.02 else "The model runs on the processor. A smaller model, or a computer with a graphics card, would be much faster.")
    elif share and speed < 12:
        note = "Slow for a model that is on a graphics card. If the computer has two cards, Ollama may have taken the weaker one: restarting Ollama there usually helps."
    return {"ok": True, "answer": text, "tokens_per_s": speed, "on_card": share, "note": note}


def pull(model: str, url: str = "") -> Iterator[tuple[str, float]]:
    """Load a model with Ollama: (what is happening, how far 0..1). Raises RuntimeError when it fails."""
    last = ""
    try:
        with requests.post(address("ollama", url) + "/api/pull", json={"name": model}, timeout=(10, 600), stream=True) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                d = json.loads(line) if line else {}
                if d.get("error"):
                    raise RuntimeError(d["error"])
                last = d.get("status", last)
                done, total = d.get("completed", 0), d.get("total", 0)
                yield (f"{done / 1e9:.1f} of {total / 1e9:.1f} GB" if total else last), (done / total if total else 0.0)
    except (requests.RequestException, ValueError) as err:
        raise RuntimeError(f"The download stopped ({type(err).__name__}). Starting it again continues where it was.") from err
    if last != "success":
        raise RuntimeError("The download stopped before it was finished. Starting it again continues where it was.")
