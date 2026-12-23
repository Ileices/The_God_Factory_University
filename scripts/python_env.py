"""Find a Python that can run the University, and build its environment with it.

Computers often have several Pythons: a too new one, a too old one, a 32-bit one, a free-threaded one, somebody else's
virtual environment that happens to be first on the PATH. This looks at all of them, asks each what it is, and takes
the best that fits. It needs nothing but a Python 3.8 or later to run, imports nothing of the University, and works
alone when it is copied to another computer.

    python scripts/python_env.py find      which Pythons are here and which one is used (add --json for programs)
    python scripts/python_env.py setup     make .venv, install requirements.txt, check that everything imports
    python scripts/python_env.py start     set up what is missing, then open the University
"""
from __future__ import annotations

import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WANTED = ((3, 11), (3, 12), (3, 13), (3, 10), (3, 14))  # the best first; the tests run on the first one
MUST_IMPORT = ("streamlit", "imageio_ffmpeg", "PIL", "numpy", "edge_tts", "aiohttp", "pyarrow", "jsonschema", "requests")
NO_PYTHON = 3  # exit code: nothing here fits, one has to be installed
WINDOWS = os.name == "nt"
_ASK = ("import json,sys,sysconfig,platform,struct,importlib.util as u;"
        "print('PY='+json.dumps({'version':list(sys.version_info[:3]),'exe':sys.executable,'base':getattr(sys,'_base_executable','') or sys.executable,"
        "'venv':sys.prefix!=sys.base_prefix,'bits':struct.calcsize('P')*8,'free_threaded':bool(sysconfig.get_config_var('Py_GIL_DISABLED')),"
        "'kind':platform.python_implementation(),'machine':platform.machine(),'can_make_env':all(u.find_spec(m) for m in ('venv','ensurepip'))}))")


def _run(cmd: list[str], limit: float = 20) -> str:
    try:
        flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if WINDOWS else {}
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=limit, stdin=subprocess.DEVNULL, **flags)
        return r.stdout + "\n" + r.stderr
    except (OSError, subprocess.SubprocessError):
        return ""


def _registry() -> list[str]:
    if not WINDOWS:
        return []
    import winreg
    out = []
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, r"Software\Python\PythonCore") as top:
                for i in range(winreg.QueryInfoKey(top)[0]):
                    try:
                        with winreg.OpenKey(top, winreg.EnumKey(top, i) + r"\InstallPath") as k:
                            out.append(os.path.join(winreg.QueryValue(k, None), "python.exe"))
                    except OSError:
                        continue
        except OSError:
            continue
    return out


def places() -> list[str]:
    """Every file that may be a Python on this computer. Looking is cheap; probe() finds out what each one is."""
    env, home = os.environ, str(Path.home())
    out = [sys.executable, getattr(sys, "_base_executable", "") or ""]
    if WINDOWS:
        if shutil.which("py"):
            out += re.findall(r"([A-Za-z]:\\[^\r\n]*?python[\w.]*\.exe)", _run(["py", "-0p"]))
        out += _registry()
        roots = [env.get("LOCALAPPDATA", "") + r"\Programs\Python\Python3*", env.get("LOCALAPPDATA", "") + r"\Python\pythoncore-3*", env.get("ProgramFiles", "") + r"\Python3*",
                 env.get("SystemDrive", "C:") + r"\Python3*", home + r"\miniconda3", home + r"\anaconda3", home + r"\miniforge3", home + r"\.pyenv\pyenv-win\versions\3*",
                 env.get("APPDATA", "") + r"\uv\python\cpython-3*"]
        for r in roots:
            out += glob.glob(r + r"\python.exe")
        names = ["python.exe", "python3.exe"]
    else:
        names = ["python3", "python"] + [f"python{a}.{b}" for a, b in WANTED]
        for r in ("/usr/bin", "/usr/local/bin", "/opt/homebrew/bin", "/opt/local/bin", "/Library/Frameworks/Python.framework/Versions/3*/bin", home + "/.pyenv/versions/3*/bin",
                  home + "/miniconda3/bin", home + "/anaconda3/bin", home + "/miniforge3/bin", home + "/.local/share/uv/python/cpython-3*/bin"):
            for n in names:
                out += glob.glob(f"{r}/{n}")
    for folder in env.get("PATH", "").split(os.pathsep):
        out += [os.path.join(folder.strip('"'), n) for n in names if folder and os.path.isfile(os.path.join(folder.strip('"'), n))]
    seen: dict[str, str] = {}
    for p in out:
        if p and os.path.exists(p):
            seen.setdefault(os.path.normcase(os.path.realpath(p)) if not WINDOWS else os.path.normcase(os.path.abspath(p)), os.path.abspath(p))
    return list(seen.values())


def probe(exe: str) -> dict | None:
    """What a Python says about itself; None if it does not start (an alias of the Windows Store, a broken install)."""
    hit = re.search(r"^PY=(\{.*\})", _run([exe, "-I", "-c", _ASK]), re.M)
    if not hit:
        return None
    x = json.loads(hit.group(1))
    x["asked"] = exe
    return x


def why_not(x: dict) -> str:
    """Why a Python cannot carry the University; empty if it can."""
    v = tuple(x["version"][:2])
    if x["kind"] != "CPython":
        return f"it is {x['kind']}"
    if x["bits"] != 64:
        return "it is a 32-bit Python, and the packages exist for 64 bits only"
    if x["free_threaded"]:
        return "it is the free-threaded variant, for which most packages do not exist"
    if v not in WANTED:
        return f"Python {v[0]}.{v[1]} is too {'old' if v < min(WANTED) else 'new'} for the packages"
    if not x["can_make_env"]:
        return "it cannot make environments" + ("" if WINDOWS else " (on Debian and Ubuntu: sudo apt install python3-venv)")
    return ""


def survey() -> list[dict]:
    """All Pythons here, the best first. A virtual environment stands for the Python it was made from."""
    with ThreadPoolExecutor(max_workers=6) as pool:
        first = [x for x in pool.map(probe, places()) if x]
        have = {os.path.normcase(x["exe"]) for x in first if not x["venv"]}
        bases = {x["base"] for x in first if x["venv"] and os.path.normcase(x["base"]) not in have and os.path.exists(x["base"])}
        first += [x for x in pool.map(probe, bases) if x]
    out: dict[str, dict] = {}
    for x in first:
        if not x["venv"]:
            out.setdefault(os.path.normcase(x["exe"]), {**x, "why_not": why_not(x)})
    order = {v: i for i, v in enumerate(WANTED)}
    return sorted(out.values(), key=lambda x: (bool(x["why_not"]), order.get(tuple(x["version"][:2]), 99), [-n for n in x["version"]]))


def best() -> dict | None:
    return next((x for x in survey() if not x["why_not"]), None)


# ─── The environment ──────────────────────────────────────────────────────────

def env_python(root: Path = ROOT) -> Path:
    return root / ".venv" / ("Scripts/python.exe" if WINDOWS else "bin/python")


def _stamp(root: Path) -> str:
    """Of which requirements an environment was made: they decide whether it is up to date."""
    lines = [ln.split("#")[0].strip() for ln in (root / "requirements.txt").read_text(encoding="utf-8").splitlines()]
    return hashlib.sha256("\n".join(sorted(ln for ln in lines if ln)).encode()).hexdigest()[:16]


def _missing(py: Path) -> list[str]:
    said = _run([str(py), "-c", "import importlib\nfor m in %r:\n try: importlib.import_module(m)\n except Exception as e: print('NO='+m+': '+str(e)[:120])\nprint('ASKED')" % (MUST_IMPORT,)], 120)
    return re.findall(r"^NO=(.*)$", said, re.M) if "ASKED" in said else ["Python itself does not start"]


def state(root: Path = ROOT) -> dict:
    """Is there an environment that works? {"ok", "why", "python"}"""
    py = env_python(root)
    if not py.exists():
        return {"ok": False, "why": "there is no environment yet", "python": "", "rebuild": True}
    x = probe(str(py))
    if x is None:
        return {"ok": False, "why": "the environment's Python was removed from this computer", "python": "", "rebuild": True}
    bad = why_not({**x, "can_make_env": True})
    if bad:
        return {"ok": False, "why": f"the environment cannot be used: {bad}", "python": "", "rebuild": True}
    try:
        made = (root / ".venv" / "requirements.stamp").read_text(encoding="utf-8").strip()
    except OSError:
        made = ""
    if made != _stamp(root):
        return {"ok": False, "why": "the requirements have changed" if made else "the packages were not checked yet", "python": str(py), "rebuild": False}
    return {"ok": True, "why": "", "python": str(py), "rebuild": False}


def setup(root: Path = ROOT, say=print) -> tuple[int, str]:
    """(0, its Python) when the environment is ready; else (exit code, what to tell the user). Safe to call again."""
    s = state(root)
    if s["ok"]:
        return 0, s["python"]
    say(f"[SETUP] {s['why'][0].upper()}{s['why'][1:]}.")
    py = env_python(root)
    if s["rebuild"]:
        base = best()
        if not base:
            found = "; ".join(f"{'.'.join(map(str, x['version']))} at {x['exe']}: {x['why_not']}" for x in survey())
            return NO_PYTHON, "No Python here can run the University. " + (f"Found: {found}." if found else "None was found.")
        say(f"[SETUP] Using Python {'.'.join(map(str, base['version']))} at {base['exe']}")
        # --clear empties an environment that no longer works, and nothing outside it
        said = _run([base["exe"], "-m", "venv", "--clear", str(root / ".venv")], 300)
        if not py.exists():
            return 1, "The environment could not be made. Close the University if it is open, and try again. " + said.strip()[-400:]
    say("[SETUP] Installing the packages. The first time this takes a few minutes.")
    pip = [str(py), "-m", "pip", "--disable-pip-version-check", "install", "--prefer-binary", "-r", str(root / "requirements.txt")]
    for attempt in range(3):
        if subprocess.call(pip, cwd=str(root)) == 0:
            break
        if attempt < 2:
            say("[SETUP] That did not work; trying again in a few seconds.")
            time.sleep(5)
    else:
        return 1, "The packages could not be installed. The lines above say why; most often it is the internet connection."
    missing = _missing(py)
    if missing:
        return 1, "Installed, but this does not load: " + "; ".join(missing)
    (root / ".venv" / "requirements.stamp").write_text(_stamp(root), encoding="utf-8")
    return 0, str(py)


def main(args: list[str]) -> int:
    what = args[0] if args else "find"
    if what == "find":
        all_ = survey()
        if "--json" in args:
            print(json.dumps({"best": next((x["exe"] for x in all_ if not x["why_not"]), ""), "all": all_, "env": state()}))
        else:
            for x in all_:
                print(f"{'.'.join(map(str, x['version'])):8} {x['exe']}  {x['why_not'] or 'fits'}")
        return 0 if any(not x["why_not"] for x in all_) else NO_PYTHON
    if what in ("setup", "start"):
        code, said = setup()
        if code:
            print(f"[SETUP] {said}")
            return code
        if what == "setup":
            made = subprocess.call([said, "-c", "from core.database import init_db; init_db()"], cwd=str(ROOT))
            print("[SETUP] Ready." if not made else "[SETUP] The packages are ready, but the database could not be opened.")
            return made
        print("[START] Opening the University in your browser. Closing this window ends it.")
        try:
            return subprocess.call([said, "-m", "streamlit", "run", "app.py", "--server.headless", "false", "--browser.gatherUsageStats", "false", *args[1:]], cwd=str(ROOT))
        except KeyboardInterrupt:
            return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
