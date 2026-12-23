"""Where pictures and voices come from: the order, the daily limits, and that nothing unseen reaches a slide."""
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from PIL import Image

import core.database as db
import media.pictures as pictures
from media.diffusion import comfyui_provider as comfy
from media.diffusion import free_tier_cycler as services


class Fake:
    def __init__(self, file=None):
        self.file, self.asked = file, []

    def is_available(self):
        return True

    def generate_image(self, prompt, w, h):
        self.asked.append(prompt)
        if self.file is None:
            raise RuntimeError("out of credit")
        return self.file


@pytest.fixture
def setup(tmp_path, monkeypatch):
    db.init_db()
    for name in services.SERVICES:
        key = services.SERVICES[name][3]
        if key:
            db.save_setting(key, "")
    db.save_setting("image_provider", "")
    img = tmp_path / "made.png"
    Image.new("RGB", (640, 480), "green").save(img)
    here = {"comfyui": Fake(None), "pollinations": Fake(img)}
    monkeypatch.setattr(services, "service", here.get)
    monkeypatch.setattr(services, "DATA", tmp_path)
    return here, img


def test_a_service_needs_a_key_and_the_next_one_is_asked(setup):
    here, img = setup
    assert services.usable() == ["comfyui"] and services.make_picture("a bridge") == (None, "")
    db.save_setting("pollinations_api_key", "k")
    assert services.make_picture("a bridge") == (img, "pollinations") and services.left_today("pollinations") == 49
    services._count("pollinations", 49)
    assert "pollinations" not in services.usable()
    db.save_setting("pollinations_paid_tier", "1")
    db.save_setting("image_provider", "pollinations")
    assert services.usable()[0] == "pollinations"
    db.save_setting("pollinations_paid_tier", "")


def test_a_made_picture_is_shown_only_when_somebody_recognised_it(setup, monkeypatch, tmp_path):
    db.save_setting("pollinations_api_key", "k")
    monkeypatch.setattr(pictures, "get_video_cache_dir", lambda: tmp_path)
    monkeypatch.setattr(pictures, "commons", lambda what, limit=12: [])
    monkeypatch.setattr(pictures, "_vision", lambda: ("http://x", "eyes"))
    monkeypatch.setattr(pictures, "shows", lambda *a: False)
    assert pictures.find("suspension bridge") == (None, "")
    monkeypatch.setattr(pictures, "shows", lambda *a: True)
    path, credit = pictures.find("stone bridge")
    assert path.is_file() and credit == "Picture made with AI (Pollinations)"


def test_a_model_gets_the_settings_it_was_made_for():
    assert comfy._size(960, 640, 1024) == (1280, 832) and comfy._size(960, 640, 512) == (640, 448)
    fast, full, small = (comfy._preset(n) for n in ("RealVisXL_V5.0_Lightning_fp16.safetensors", "Juggernaut-XL_v9.safetensors", "DreamShaper_8_pruned.safetensors"))
    assert fast["steps"] < 10 and fast["cfg"] < 2 and full["side"] == 1024 and small["side"] == 512
    flow = comfy._text_to_image_workflow("a stone bridge", 960, 640, "DreamShaper_8_pruned.safetensors")["prompt"]
    assert flow["6"]["inputs"]["text"] == "a stone bridge" and flow["5"]["inputs"]["width"] == 640


def test_elevenlabs_is_asked_through_its_address(tmp_path, monkeypatch):
    from media.tts_providers import ElevenLabsTTSProvider
    got = {}

    class Server(BaseHTTPRequestHandler):
        def do_POST(self):
            got.update(path=self.path, key=self.headers["xi-api-key"], body=json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200 if got["key"] == "right" else 401)
            self.end_headers()
            self.wfile.write(b"ID3" + b"\0" * 2000)

        def log_message(self, *a):
            pass
    srv = HTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        monkeypatch.setattr(ElevenLabsTTSProvider, "url", f"http://127.0.0.1:{srv.server_port}/v1/text-to-speech")
        db.init_db()
        voice = ElevenLabsTTSProvider()
        db.save_setting("elevenlabs_api_key", "wrong")
        assert voice.is_available() and not voice.synthesize("Hello.", tmp_path / "a.mp3")
        db.save_setting("elevenlabs_api_key", "right")
        assert voice.synthesize("Hello.", tmp_path / "a.mp3") and got["body"]["text"] == "Hello." and "output_format=mp3" in got["path"]
    finally:
        db.save_setting("elevenlabs_api_key", "")
        srv.shutdown()


def test_the_length_of_a_sound_file_is_read(tmp_path):
    import numpy as np
    import subprocess
    import imageio_ffmpeg
    from media.audio_engine import audio_duration, generate_binaural_wav
    wav, mp3 = tmp_path / "a.wav", tmp_path / "a.mp3"
    wav.write_bytes(generate_binaural_wav(2.0))
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(wav), str(mp3)], check=True)
    assert np.isclose(audio_duration(wav), 2.0, atol=0.02) and np.isclose(audio_duration(mp3), 2.0, atol=0.1)
    assert audio_duration(tmp_path / "none.wav") == 0.0 and io
