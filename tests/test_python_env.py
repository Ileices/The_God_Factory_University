"""Finding a Python on computers that have several."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("python_env", ROOT / "scripts" / "python_env.py")
env = importlib.util.module_from_spec(spec)
spec.loader.exec_module(env)

GOOD = {"version": [3, 11, 9], "exe": "a", "base": "a", "venv": False, "bits": 64, "free_threaded": False, "kind": "CPython", "machine": "AMD64", "can_make_env": True}


def test_what_does_not_fit_is_named():
    assert env.why_not(GOOD) == ""
    for change, word in (({"version": [3, 9, 1]}, "old"), ({"version": [3, 19, 0]}, "new"), ({"bits": 32}, "32-bit"), ({"free_threaded": True}, "free-threaded"), ({"kind": "PyPy"}, "PyPy"), ({"can_make_env": False}, "environments")):
        assert word in env.why_not({**GOOD, **change})


def test_the_best_of_several_is_taken(monkeypatch):
    here = {"new": {**GOOD, "version": [3, 14, 1], "exe": "new"}, "old": {**GOOD, "version": [3, 8, 1], "exe": "old"}, "free": {**GOOD, "exe": "free", "free_threaded": True},
            "somebody's env": {**GOOD, "exe": "somebody's env", "base": sys.executable, "venv": True}, "broken": None, sys.executable: {**GOOD, "exe": sys.executable, "version": [3, 12, 3]}}
    monkeypatch.setattr(env, "places", lambda: [k for k in here if k != sys.executable])
    monkeypatch.setattr(env, "probe", here.get)
    assert [x["exe"] for x in env.survey()] == [sys.executable, "new", "free", "old"]  # the environment stands for the Python it was made from
    assert env.best()["exe"] == sys.executable
    del here["somebody's env"], here["new"]
    assert env.best() is None


def test_this_python_is_found_and_asked():
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "python_env.py"), "find", "--json"], capture_output=True, text=True, timeout=60)
    said = json.loads(r.stdout.splitlines()[-1])
    assert said["best"] and Path(said["best"]).exists() and all(x["why_not"] for x in said["all"] if x["free_threaded"])


def test_an_environment_is_checked_against_the_requirements(tmp_path):
    (tmp_path / "requirements.txt").write_text("a==1  # why\n\nb\n")
    assert env.state(tmp_path)["rebuild"]
    one = env._stamp(tmp_path)
    (tmp_path / "requirements.txt").write_text("b\n# a comment\na==1\n")
    assert env._stamp(tmp_path) == one
    (tmp_path / "requirements.txt").write_text("b\na==2\n")
    assert env._stamp(tmp_path) != one


def test_the_scripts_name_their_neighbours_in_full():
    """`call other.bat` fails where Windows is told not to look in the current folder."""
    for f in ROOT.glob("*.bat"):
        for ln in f.read_text(encoding="ascii").splitlines():
            assert not ln.strip().lower().startswith("call ") or '"%~dp0' in ln, (f.name, ln)
