"""ComfyUI lifecycle manager — install, model download, launch, health check.

All operations are designed to be called from Streamlit UI so students
never need to touch the ComfyUI folder directly.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import urllib.error
import zipfile
from pathlib import Path

from core.paths import DATA

_ROOT = Path(__file__).resolve().parent.parent.parent
_COMFYUI_DIR = _ROOT / "ComfyUI-master" / "ComfyUI-master"
_COMFYUI_MAIN = _COMFYUI_DIR / "main.py"
_MODELS_DIR = _COMFYUI_DIR / "models" / "checkpoints"
_DOWNLOAD_DIR = DATA / "_downloads"

COMFYUI_HOST = "127.0.0.1"
COMFYUI_PORT = 8188
COMFYUI_URL = f"http://{COMFYUI_HOST}:{COMFYUI_PORT}"

COMFYUI_ZIP_URL = "https://github.com/comfyanonymous/ComfyUI/archive/refs/heads/master.zip"

# Models that come as one file, checked in December 2026 to be there. Photographic ones: a lecture needs a picture of a
# real thing. (FLUX, Qwen-Image and the like come in several files and need another workflow; SD 1.5 and 2.1 are outdated.)
MODEL_CATALOG = [
    {"name": "RealVisXL 5 Lightning", "filename": "RealVisXL_V5.0_Lightning_fp16.safetensors", "size_mb": 6938,
     "url": "https://huggingface.co/SG161222/RealVisXL_V5.0_Lightning/resolve/main/RealVisXL_V5.0_Lightning_fp16.safetensors",
     "description": "Photographs in 6 steps. The best choice for a card with 8 GB or more."},
    {"name": "RealVisXL 5", "filename": "RealVisXL_V5.0_fp16.safetensors", "size_mb": 6938,
     "url": "https://huggingface.co/SG161222/RealVisXL_V5.0/resolve/main/RealVisXL_V5.0_fp16.safetensors",
     "description": "The same model with 28 steps: finer, about four times slower."},
    {"name": "Juggernaut XL 9", "filename": "Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors", "size_mb": 7105,
     "url": "https://huggingface.co/RunDiffusion/Juggernaut-XL-v9/resolve/main/Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors",
     "description": "Photographs with strong light; good for places and machines."},
    {"name": "DreamShaper 8", "filename": "DreamShaper_8_pruned.safetensors", "size_mb": 2133,
     "url": "https://huggingface.co/Lykon/DreamShaper/resolve/main/DreamShaper_8_pruned.safetensors",
     "description": "Small and versatile, for cards with 4 to 6 GB."},
]


def is_installed() -> bool:
    """Check if ComfyUI is present."""
    return _COMFYUI_MAIN.exists()


def is_running() -> bool:
    """Check if ComfyUI server is responding."""
    try:
        req = urllib.request.Request(f"{COMFYUI_URL}/system_stats", method="GET")
        urllib.request.urlopen(req, timeout=3)
        return True
    except Exception:
        return False


def get_installed_models() -> list[dict]:
    """List checkpoint models present in ComfyUI models dir."""
    if not _MODELS_DIR.exists():
        return []
    models = []
    for f in _MODELS_DIR.iterdir():
        if f.suffix in (".safetensors", ".ckpt", ".pt"):
            models.append({
                "name": f.stem,
                "filename": f.name,
                "size_mb": round(f.stat().st_size / (1024 * 1024), 1),
                "path": str(f),
            })
    return models


def get_catalog_status() -> list[dict]:
    """Return model catalog with installed status."""
    installed_names = {m["filename"] for m in get_installed_models()}
    result = []
    for model in MODEL_CATALOG:
        result.append({
            **model,
            "installed": model["filename"] in installed_names,
        })
    return result


def install_comfyui(progress_callback=None) -> tuple[bool, str]:
    """Download and extract ComfyUI from GitHub."""
    try:
        _DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
        zip_path = _DOWNLOAD_DIR / "comfyui_master.zip"

        if progress_callback:
            progress_callback("Downloading ComfyUI...")

        req = urllib.request.Request(COMFYUI_ZIP_URL, method="GET")
        req.add_header("User-Agent", "GFU-App/1.0")
        resp = urllib.request.urlopen(req, timeout=300)
        zip_path.write_bytes(resp.read())

        if progress_callback:
            progress_callback("Extracting...")

        extract_to = _ROOT / "ComfyUI-master"
        extract_to.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(str(extract_to))

        # Rename extracted folder if needed (GitHub zips as ComfyUI-master/)
        extracted = extract_to / "ComfyUI-master"
        if not extracted.exists():
            # Find the extracted folder
            subs = [d for d in extract_to.iterdir() if d.is_dir()]
            if subs:
                subs[0].rename(extracted)

        if progress_callback:
            progress_callback("Installing Python dependencies...")

        # Install ComfyUI requirements
        runtime_python, why = ensure_runtime(progress_callback)
        if runtime_python is None:
            return False, f"ComfyUI dependencies: {why}"

        # Ensure models directory exists
        (_MODELS_DIR).mkdir(parents=True, exist_ok=True)

        # Clean up zip
        zip_path.unlink(missing_ok=True)

        if progress_callback:
            progress_callback("Done!")

        return True, "ComfyUI installed successfully."
    except Exception as e:
        return False, f"Installation failed: {e}"


def _download_range(url: str, start: int, end: int) -> tuple[bytes, int]:
    """Download one bounded range and return bytes plus the remote total size."""
    request = urllib.request.Request(
        url,
        headers={
            "Range": f"bytes={start}-{end}",
            "User-Agent": "GFU-App/1.0",
            "Accept-Encoding": "identity",
        },
        method="GET",
    )
    with urllib.request.urlopen(request, timeout=180) as response:
        data = response.read(end - start + 1)
        content_range = response.headers.get("Content-Range", "")
        if not content_range or "/" not in content_range:
            if start != 0:
                raise RuntimeError("Server did not honor byte-range resume")
            content_length = int(response.headers.get("Content-Length", "0") or 0)
            return data, content_length
        total = int(content_range.rsplit("/", 1)[1])
        return data, total


def download_model(model_entry: dict, progress_callback=None) -> tuple[bool, str]:
    """Download or resume a model checkpoint in bounded, retryable ranges."""
    if not is_installed():
        return False, "ComfyUI is not installed. Install it first."

    _MODELS_DIR.mkdir(parents=True, exist_ok=True)
    dest = _MODELS_DIR / model_entry["filename"]
    temp = dest.with_suffix(".tmp")

    if dest.exists():
        return True, "Model already downloaded."

    try:
        if progress_callback:
            progress_callback(f"Downloading {model_entry['name']} (~{model_entry['size_mb']} MB)...")

        block_size = 64 * 1024 * 1024
        downloaded = temp.stat().st_size if temp.exists() else 0
        _probe, total = _download_range(model_entry["url"], downloaded, downloaded)
        if not total:
            raise RuntimeError("Server did not report checkpoint size")
        with temp.open("ab") as output:
            while downloaded < total:
                end = min(downloaded + block_size, total) - 1
                data = b""
                for attempt in range(5):
                    try:
                        data, observed_total = _download_range(model_entry["url"], downloaded, end)
                        total = observed_total or total
                        if data:
                            break
                    except Exception:
                        if attempt == 4:
                            raise
                        time.sleep(2 ** attempt)
                expected = end - downloaded + 1
                if len(data) != expected:
                    raise RuntimeError(f"Incomplete range: expected {expected}, received {len(data)}")
                output.write(data)
                output.flush()
                downloaded += len(data)
                if progress_callback:
                    mb = downloaded / (1024 * 1024)
                    progress_callback(f"Downloading... {mb:.0f} / {total / (1024 * 1024):.0f} MB")

        if temp.stat().st_size != total:
            raise RuntimeError(f"Checkpoint size mismatch: {temp.stat().st_size} != {total}")
        temp.replace(dest)
        if progress_callback:
            progress_callback("Done!")
        return True, f"{model_entry['name']} downloaded successfully."
    except Exception as e:
        return False, f"Download failed and can resume from {temp.name}: {e}"


def _runtime_python() -> Path | None:
    """Return the dedicated ComfyUI interpreter when one is available."""
    override = os.environ.get("GFU_COMFY_PYTHON")
    candidates = [Path(override)] if override else []
    if os.name == "nt":
        candidates.append(Path.home() / ".aiosio_node" / "gfu_comfy_venv" / "Scripts" / "python.exe")
    else:
        candidates.append(Path.home() / ".aiosio_node" / "gfu_comfy_venv" / "bin" / "python")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    # never the app's own Python: installing ComfyUI there pulled CPU-only torch into the University's environment
    return None


def _venv_dir() -> Path:
    return Path.home() / ".aiosio_node" / "gfu_comfy_venv"


def ensure_runtime(progress_callback=None) -> tuple[Path | None, str]:
    """ComfyUI's own Python environment (created once): CUDA torch when this computer has an NVIDIA GPU, then
    ComfyUI's requirements. A marker records the requirements it was made for, so launches never reinstall."""
    py = _runtime_python()
    req_file = _COMFYUI_DIR / "requirements.txt"
    marker = _venv_dir() / ".gfu_requirements"
    want = req_file.read_text(encoding="utf-8", errors="replace") if req_file.exists() else ""
    if py is not None and marker.exists() and marker.read_text(encoding="utf-8", errors="replace") == want:
        return py, "ready"
    if sys.version_info < (3, 10):
        return None, "ComfyUI needs Python 3.10 or newer to create its environment."
    import shutil
    try:
        if py is None:
            if progress_callback:
                progress_callback("Creating ComfyUI's own Python environment...")
            r = subprocess.run([sys.executable, "-m", "venv", str(_venv_dir())], capture_output=True, text=True, timeout=600)
            if r.returncode != 0:
                return None, f"could not create the environment: {r.stderr[-800:]}"
            py = _runtime_python()
            if py is None:
                return None, "the environment was created but has no Python"
        if shutil.which("nvidia-smi"):
            if progress_callback:
                progress_callback("Installing PyTorch with CUDA (large download)...")
            r = subprocess.run([str(py), "-m", "pip", "install", "torch", "torchvision", "torchaudio",
                                "--index-url", "https://download.pytorch.org/whl/cu124"],
                               capture_output=True, text=True, timeout=3600)
            if r.returncode != 0:
                return None, f"PyTorch (CUDA) install failed: {r.stderr[-800:]}"
        if req_file.exists():
            if progress_callback:
                progress_callback("Installing ComfyUI requirements...")
            r = subprocess.run([str(py), "-m", "pip", "install", "-r", str(req_file)],
                               capture_output=True, text=True, timeout=3600)
            if r.returncode != 0:
                return None, f"ComfyUI requirements failed: {r.stderr[-800:]}"
        marker.write_text(want, encoding="utf-8")
        return py, "installed"
    except subprocess.TimeoutExpired:
        return None, "the install took too long (network?)"


def _detect_gpu_flags(runtime_python: Path) -> list[str]:
    """Select the highest-VRAM CUDA device exposed to the ComfyUI runtime."""
    probe = (
        "import json,torch; "
        "devices=[{'index':i,'vram_mb':int(torch.cuda.get_device_properties(i).total_memory/(1024*1024))} "
        "for i in range(torch.cuda.device_count())] if torch.cuda.is_available() else []; "
        "print(json.dumps(devices))"
    )
    try:
        result = subprocess.run(
            [str(runtime_python), "-c", probe],
            capture_output=True,
            text=True,
            timeout=30,
        )
        devices = json.loads(result.stdout.strip().splitlines()[-1]) if result.returncode == 0 else []
        if not devices:
            return ["--cpu"]
        selected = max(devices, key=lambda device: device["vram_mb"])
        flags = ["--cuda-device", str(selected["index"])]
        if selected["vram_mb"] < 6144:
            flags.append("--lowvram")
        return flags
    except Exception:
        return ["--cpu"]


def launch_server() -> tuple[bool, str]:
    """Start ComfyUI server as a background subprocess."""
    if is_running():
        return True, "ComfyUI is already running."
    if not is_installed():
        return False, "ComfyUI is not installed."
    # its own environment, installed once (not a 10-minute pip install at every launch)
    runtime_python, why = ensure_runtime()
    if runtime_python is None:
        return False, f"ComfyUI's environment is not ready: {why}"

    try:
        _log_dir = DATA / "logs"
        _log_dir.mkdir(parents=True, exist_ok=True)
        _log_path = _log_dir / "comfyui_server.log"
        _log_file = open(_log_path, "w", encoding="utf-8")

        gpu_flags = _detect_gpu_flags(runtime_python)
        environment = os.environ.copy()
        environment.pop("PYTHONHOME", None)
        environment.pop("VIRTUAL_ENV", None)
        environment["PYTHONUTF8"] = "1"

        global _SERVER_PROC
        _SERVER_PROC = subprocess.Popen(
            [str(runtime_python), str(_COMFYUI_MAIN),
             "--listen", COMFYUI_HOST,
             "--port", str(COMFYUI_PORT),
             "--preview-method", "none"] + gpu_flags,
            cwd=str(_COMFYUI_DIR),
            stdout=_log_file,
            stderr=subprocess.STDOUT,
            env=environment,
        )
        for _ in range(60):
            time.sleep(0.5)
            if is_running():
                return True, "ComfyUI server started."
        # Read log for diagnostics
        try:
            log_content = _log_path.read_text(encoding="utf-8")[-1500:]
        except Exception:
            log_content = "(no log output)"
        return False, f"Server started but not responding after 30s.\nLog:\n{log_content}"
    except Exception as e:
        return False, f"Launch failed: {e}"


_SERVER_PROC = None  # the ComfyUI server this app started, if any


def stop_server() -> tuple[bool, str]:
    """Stop the ComfyUI server: the one this app started, or the ComfyUI found listening on its port."""
    if not is_running():
        return True, "Server is not running."
    proc = _SERVER_PROC
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except Exception:
            proc.kill()
        return True, "ComfyUI stopped."
    try:
        import psutil
        for conn in psutil.net_connections(kind="tcp"):
            if conn.laddr and conn.laddr.port == COMFYUI_PORT and conn.status == psutil.CONN_LISTEN and conn.pid:
                p = psutil.Process(conn.pid)
                if any("comfyui" in part.lower() or part.endswith("main.py") for part in p.cmdline()):
                    p.terminate()
                    p.wait(timeout=15)
                    return True, "ComfyUI stopped."
    except Exception as e:
        return False, f"Could not stop ComfyUI: {e}"
    return False, "Something else is using the ComfyUI port; it was left running."


def get_status() -> dict:
    """Full status of the ComfyUI installation."""
    installed = is_installed()
    running = is_running() if installed else False
    models = get_installed_models() if installed else []
    has_model = len(models) > 0

    if not installed:
        health = "not_installed"
    elif not has_model:
        health = "no_models"
    elif running:
        health = "ready"
    else:
        health = "stopped"

    return {
        "installed": installed,
        "running": running,
        "health": health,
        "models": models,
        "model_count": len(models),
        "comfyui_path": str(_COMFYUI_DIR),
        "url": COMFYUI_URL if running else None,
    }
