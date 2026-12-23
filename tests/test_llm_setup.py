"""Choosing a model, against a small stand-in for Ollama."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from core import llm_setup as ls
from core.database import get_setting, set_setting


class _Ollama(BaseHTTPRequestHandler):
    share = 1.0

    def log_message(self, *_):
        pass

    def _say(self, *lines: dict) -> None:
        self.send_response(200)
        self.end_headers()
        for d in lines:
            self.wfile.write(json.dumps(d).encode() + b"\n")

    def do_GET(self):
        if self.path == "/api/tags":
            self._say({"models": [{"name": n, "size": int(gb * 1e9)} for n, gb in (("big:70b", 40), ("small:4b", 3.0), ("coder:4b", 3.2), ("nomic-embed-text", 0.3))]})
        else:
            self._say({"models": [{"name": "small:4b", "size": 100, "size_vram": int(100 * self.share)}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/pull":
            if body["name"] == "nothing":
                return self._say({"error": "pull model manifest: file does not exist"})
            return self._say({"status": "pulling", "completed": 1e9, "total": 4e9}, {"status": "success"})
        self._say({"message": {"content": "The sky is blue because short waves are scattered most. "}}, {"done": True})


@pytest.fixture
def ollama():
    before = {k: get_setting(k, "") for k in ("llm_provider", "llm_model", "llm_api_key", "llm_base_url", "course_tokens_per_s")}
    srv = HTTPServer(("127.0.0.1", 0), _Ollama)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()
    for k, v in before.items():
        set_setting(k, v)


def test_addresses_as_people_type_them():
    assert ls.address("ollama", "192.168.1.50") == "http://192.168.1.50:11434"
    assert ls.address("lmstudio", "http://192.168.1.50:1234/v1/") == "http://192.168.1.50:1234"
    assert ls.address("ollama") == "http://localhost:11434"


def test_models_that_cannot_talk_are_left_out(ollama):
    have, wrong = ls.models("ollama", url=ollama)
    assert [m["name"] for m in have] == ["big:70b", "coder:4b", "small:4b"] and not wrong
    assert ls.models("ollama", url="http://127.0.0.1:9")[1].startswith("Nothing answers")


def test_a_key_stays_with_its_own_service(ollama):
    ls.use("groq", "one", "key-of-groq")
    ls.use("mistral", "two", "key-of-mistral")
    assert get_setting("llm_api_key") == "key-of-mistral" and get_setting("llm_base_url") == ""
    ls.use("ollama", "small:4b", url=ollama)
    assert "key-of" not in get_setting("llm_api_key") and get_setting("llm_base_url") == ollama + "/v1"
    ls.use("groq", "one")
    assert get_setting("llm_api_key") == "key-of-groq"
    ls.forget_key("groq")
    assert ls.stored("groq")["key"] == "" and ls.stored("mistral")["key"] == "key-of-mistral"
    with pytest.raises(ValueError, match="shut down"):
        ls.use("github", "gpt-4.1")


def test_a_new_installation_takes_a_model_that_fits(ollama, monkeypatch):
    monkeypatch.setattr(ls, "hardware", lambda: {"room_gb": 8.0})
    set_setting("llm_provider", "ollama"), set_setting("llm_model", "llama3"), set_setting("llm_base_url", ollama)
    assert ls.first_choice() == "small:4b" == get_setting("llm_model")
    assert ls.first_choice() == "", "a choice is never changed afterwards"


def test_the_test_tells_speed_and_a_model_that_does_not_fit(ollama, monkeypatch):
    ls.use("ollama", "small:4b", url=ollama)
    r = ls.measure()
    assert r["ok"] and r["on_card"] == 1.0 and float(get_setting("course_tokens_per_s")) == r["tokens_per_s"] > 0
    monkeypatch.setattr(_Ollama, "share", 0.4)
    assert "40%" in ls.measure()["note"]
    ls.use("ollama", "small:4b", url="http://127.0.0.1:9")
    assert not ls.measure()["ok"]


def test_loading_a_model_tells_progress_and_failure(ollama):
    assert ("1.0 of 4.0 GB", 0.25) in list(ls.pull("small:4b", ollama))
    with pytest.raises(RuntimeError, match="does not exist"):
        list(ls.pull("nothing", ollama))


def test_hardware_names_a_model_that_fits(monkeypatch):
    for gb, model in ((24.0, "gemma3:27b"), (12.0, "gemma3:12b"), (6.0, "gemma3:4b")):
        monkeypatch.setattr(ls, "_cards_nvidia", lambda gb=gb: [{"name": "card", "gb": gb}, {"name": "weak", "gb": 2.0}])
        assert ls.hardware()["model"] == model
