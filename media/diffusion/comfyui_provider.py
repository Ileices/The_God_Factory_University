"""ComfyUI provider: Stable Diffusion through a ComfyUI server on this computer or another one of the network."""
from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from core.paths import DATA

from media.diffusion.provider_base import ImageProvider

# Default ComfyUI installation path (relative to project root)
_ROOT = Path(__file__).resolve().parent.parent.parent
_COMFYUI_DIR = _ROOT / "ComfyUI-master" / "ComfyUI-master"
_COMFYUI_MAIN = _COMFYUI_DIR / "main.py"
_OUTPUT_DIR = DATA / "diffusion_output"

COMFYUI_HOST = "127.0.0.1"
COMFYUI_PORT = 8188
COMFYUI_URL = f"http://{COMFYUI_HOST}:{COMFYUI_PORT}"  # this computer; the setting comfyui_url can name another


def _setting(key: str, default: str = "") -> str:
    try:
        from core.database import get_setting
        return str(get_setting(key, default) or default)
    except Exception:
        return default


def comfy_url() -> str:
    """The ComfyUI server to use: setting comfyui_url (a GPU computer of the network, e.g. http://192.168.1.50:8188),
    else this computer."""
    return (_setting("comfyui_url", "") or COMFYUI_URL).rstrip("/")


def _is_local(url: str) -> bool:
    return any(h in url for h in ("127.0.0.1", "localhost", "0.0.0.0"))


def _get_json(url: str, timeout: float = 10.0):
    with urllib.request.urlopen(urllib.request.Request(url, method="GET"), timeout=timeout) as r:
        return json.loads(r.read())


def available_checkpoints(url: str | None = None) -> list[str]:
    """The checkpoints the server really has (asking it beats assuming sd_turbo is installed)."""
    try:
        info = _get_json(f"{url or comfy_url()}/object_info/CheckpointLoaderSimple")
        names = info["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"][0]
        return [str(n) for n in names]
    except Exception:
        return []


def _preset(ckpt: str) -> dict:
    """The settings a model was made for. Turbo and Lightning models want few steps and almost no guidance (25 steps at
    guidance 7 burn them), and every model draws doubled limbs and heads far from the size it was trained at."""
    low = ckpt.lower()
    side = 1024 if "xl" in low else 512
    if "lightning" in low:
        return {"steps": 6, "cfg": 1.5, "sampler_name": "dpmpp_sde", "scheduler": "karras", "side": side}
    if "turbo" in low or "lcm" in low:
        return {"steps": 4, "cfg": 1.0, "sampler_name": "euler_ancestral", "scheduler": "normal", "side": 512}
    if side == 1024:
        return {"steps": 28, "cfg": 5.0, "sampler_name": "dpmpp_2m", "scheduler": "karras", "side": side}
    return {"steps": 28, "cfg": 7.0, "sampler_name": "dpmpp_2m", "scheduler": "karras", "side": side}


def _size(width: int, height: int, side: int) -> tuple[int, int]:
    """The shape that was asked for, at as many pixels as the model was trained with, in steps of 64."""
    f = (side * side / max(1, width * height)) ** 0.5
    return max(256, round(width * f / 64) * 64), max(256, round(height * f / 64) * 64)


def _pick_checkpoint(names: list[str]) -> str:
    want = _setting("comfyui_checkpoint", "")
    if want and want in names:
        return want
    for pref in ("realvis", "juggernaut", "lightning", "dreamshaper", "sdxl", "xl", "realistic", "turbo", ""):
        for n in names:
            if pref in n.lower():
                return n
    return names[0] if names else ""


def _text_to_image_workflow(prompt: str, width: int, height: int, ckpt: str = "sd_turbo.safetensors") -> dict:
    """Build a minimal text-to-image workflow for ComfyUI queue API."""
    p = _preset(ckpt)
    w, h = _size(int(width), int(height), p["side"])
    return {
        "prompt": {
            "3": {
                "class_type": "KSampler",
                "inputs": {
                    "seed": int(time.time()) % 2**32,
                    "steps": p["steps"],
                    "cfg": p["cfg"],
                    "sampler_name": p["sampler_name"],
                    "scheduler": p["scheduler"],
                    "denoise": 1.0,
                    "model": ["4", 0],
                    "positive": ["6", 0],
                    "negative": ["7", 0],
                    "latent_image": ["5", 0],
                },
            },
            "4": {
                "class_type": "CheckpointLoaderSimple",
                "inputs": {"ckpt_name": ckpt},
            },
            "5": {
                "class_type": "EmptyLatentImage",
                "inputs": {"width": w, "height": h, "batch_size": 1},
            },
            "6": {
                "class_type": "CLIPTextEncode",
                "inputs": {
                    "text": prompt,
                    "clip": ["4", 1],
                },
            },
            "7": {
                "class_type": "CLIPTextEncode",
                "inputs": {
                    "text": "text, letters, logo, watermark, deformed, blurry, collage, nude",
                    "clip": ["4", 1],
                },
            },
            "8": {
                "class_type": "VAEDecode",
                "inputs": {"samples": ["3", 0], "vae": ["4", 2]},
            },
            "9": {
                "class_type": "SaveImage",
                "inputs": {"filename_prefix": "gfu_gen", "images": ["8", 0]},
            },
        }
    }


def _log(msg: str) -> None:
    try:
        from core.logger import log_error
        log_error(msg, category="diffusion", error_id="COMFYUI")
    except Exception:
        pass


class ComfyUIProvider(ImageProvider):
    """Stable Diffusion through a ComfyUI server (this computer or another one of the network) via its REST API."""

    name = "comfyui"
    daily_limit = None  # unlimited locally

    def __init__(self) -> None:
        self._process: subprocess.Popen | None = None

    def is_available(self) -> bool:
        url = comfy_url()
        try:
            _get_json(f"{url}/system_stats", timeout=3)
            return True
        except Exception:
            pass
        # Not running: only a local install that the owner allowed to start on demand counts as available
        return _is_local(url) and _COMFYUI_MAIN.exists() and _setting("comfyui_autostart", "0") == "1"

    def _ensure_running(self) -> bool:
        """Use the running server; start a local one only when the setting comfyui_autostart is on (a weak
        computer should not start diffusion by itself)."""
        url = comfy_url()
        try:
            _get_json(f"{url}/system_stats", timeout=3)
            return True
        except Exception:
            pass
        if not (_is_local(url) and _COMFYUI_MAIN.exists() and _setting("comfyui_autostart", "0") == "1"):
            return False
        try:
            from media.diffusion.comfyui_manager import launch_server, is_running
            ok, _msg = launch_server()
            return ok and is_running()
        except Exception:
            pass
        return False

    def generate_image(self, prompt: str, width: int = 960, height: int = 540) -> Path | None:
        if not self._ensure_running():
            return None
        url = comfy_url()
        names = available_checkpoints(url)
        ckpt = _pick_checkpoint(names)
        if not ckpt:
            _log(f"ComfyUI at {url} has no checkpoint installed (models/checkpoints)")
            return None

        _OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        workflow = _text_to_image_workflow(prompt, width, height, ckpt)

        try:
            data = json.dumps(workflow).encode("utf-8")
            req = urllib.request.Request(
                f"{url}/prompt",
                data=data,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            resp = urllib.request.urlopen(req, timeout=120)
            result = json.loads(resp.read())
            prompt_id = result.get("prompt_id", "")
            if result.get("node_errors"):
                _log(f"ComfyUI rejected the workflow: {json.dumps(result['node_errors'])[:400]}")
        except urllib.error.HTTPError as e:
            _log(f"ComfyUI rejected the workflow (HTTP {e.code}): {e.read()[:400]!r}")
            return None
        except Exception as e:
            _log(f"ComfyUI at {url} did not take the job: {e}")
            return None
        if not prompt_id:
            return None

        try:
            limit = float(_setting("comfyui_timeout_s", "300"))
        except ValueError:
            limit = 300.0
        deadline = time.time() + limit
        while time.time() < deadline:
            time.sleep(1.0)
            try:
                history = _get_json(f"{url}/history/{prompt_id}", timeout=10)
                if prompt_id in history:
                    entry = history[prompt_id]
                    status = entry.get("status") or {}
                    if status.get("status_str") == "error":
                        _log(f"ComfyUI job failed: {json.dumps(status.get('messages', []))[:400]}")
                        return None
                    for node_id, node_out in entry.get("outputs", {}).items():
                        images = node_out.get("images", [])
                        if images:
                            filename = images[0].get("filename", "")
                            subfolder = images[0].get("subfolder", "")
                            q = urllib.parse.urlencode({"filename": filename, "subfolder": subfolder, "type": "output"})
                            with urllib.request.urlopen(f"{url}/view?{q}", timeout=60) as img_resp:
                                out_path = _OUTPUT_DIR / filename
                                out_path.write_bytes(img_resp.read())
                            return out_path
            except Exception:
                continue
        _log(f"ComfyUI job {prompt_id} did not finish in {int(limit)} s")
        return None

    def remaining_quota(self) -> int | None:
        return None  # unlimited local
