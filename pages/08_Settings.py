"""Settings: your name, how you learn, the voice, how videos look. The AI model has its own page."""

import sys
import tempfile
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.database import get_setting, save_setting
from core.tts_config import format_rate, get_tts_settings, save_binaural_setting, save_tts_settings
from ui.theme import gf_header, help_button, inject_theme
from ui.video_options import render_video_options

inject_theme()
gf_header("Settings", "Everything here is used; what you change is saved at once.")


def keep(key: str, value: str) -> None:
    if value != get_setting(key, ""):
        save_setting(key, value)


st.subheader("You")
keep("student_name", st.text_input("Your name", get_setting("student_name", "Scholar")).strip() or "Scholar")
keep("student_preferences", st.text_area("How you learn best", get_setting("student_preferences", ""), height=80, placeholder="For example: examples before theory, short sentences, things I can try at home",
                                         help="Every new course is written with this in mind, and the Professor knows it.").strip())
keep("deadlines_enabled", "1" if st.toggle("Dates for graded work", get_setting("deadlines_enabled", "0") == "1", help="Work with a date shows how much time is left; late work loses points.") else "0")

st.subheader("Voice")
help_button("voice-settings")
VOICES = {"en-US-AriaNeural": "Aria (American, female)", "en-US-JennyNeural": "Jenny (American, female)", "en-US-EmmaNeural": "Emma (American, female)", "en-US-GuyNeural": "Guy (American, male)",
          "en-US-BrianNeural": "Brian (American, male, deep)", "en-US-AndrewNeural": "Andrew (American, male)", "en-GB-SoniaNeural": "Sonia (British, female)", "en-GB-RyanNeural": "Ryan (British, male)",
          "en-AU-NatashaNeural": "Natasha (Australian, female)", "en-AU-WilliamNeural": "William (Australian, male)", "en-CA-ClaraNeural": "Clara (Canadian, female)"}
tts = get_tts_settings()
VOICES.setdefault(str(tts["voice_id"]), str(tts["voice_id"]))
a, b, c = st.columns(3)
voice = a.selectbox("Voice", list(VOICES), index=list(VOICES).index(str(tts["voice_id"])), format_func=VOICES.get, help="The voice on your own computer uses the one of its voices that is closest.")
rate = b.slider("Speed", -50, 50, int(tts["rate"]), step=5, format="%d%%")
pitch = c.slider("Pitch", -50, 50, int(tts["pitch"]), step=5, help="Only for the voices from the internet.")
if (voice, rate, pitch) != (tts["voice_id"], tts["rate"], tts["pitch"]):
    save_tts_settings(voice, rate, pitch)
a, b = st.columns(2)
if a.button("Listen to it", use_container_width=True):
    from media.tts_providers import synth_with_cycling
    with st.spinner("Speaking..."), tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        try:
            out = Path(d) / "preview.wav"
            synth_with_cycling("The square of the hypotenuse is the sum of the squares of the other two sides. This is the voice of your lectures.", out, voice, format_rate(rate))
            made = next((f for f in Path(d).iterdir() if f.stat().st_size), None)
            st.audio(made.read_bytes(), format="audio/mp3" if made.read_bytes()[:3] in (b"ID3", b"\xff\xf3\x44") or made.suffix == ".mp3" else "audio/wav") if made else st.error("No voice works here. Install one under All courses, Pictures and voices.")
        except Exception as e:  # noqa: BLE001  shown to the student
            st.error(f"The voice does not work: {e}")
if b.button("Install or change the speaking program", use_container_width=True):
    st.switch_page("pages/01_Library.py")
BEATS = {"none": "None", "gamma_40hz": "40 Hz (gamma)", "beta_18hz": "18 Hz (beta)", "alpha_10hz": "10 Hz (alpha)", "theta_6hz": "6 Hz (theta)"}
beat = st.selectbox("Binaural sound under the voice", list(BEATS), index=list(BEATS).index(tts["binaural"]) if tts["binaural"] in BEATS else 0, format_func=BEATS.get)
help_button("binaural-beats")
if beat != tts["binaural"]:
    save_binaural_setting(beat)

st.subheader("Videos")
help_button("video-settings")
render_video_options("set")
rates = ["12", "15", "24", "30"]
now = get_setting("video_fps", "24")
keep("video_fps", st.select_slider("Pictures per second", rates, value=now if now in rates else "24", help="Slides look the same at 12 and 30; only the dissolves are smoother."))

st.subheader("More")
a, b = st.columns(2)
if a.button("AI model", use_container_width=True):
    st.switch_page("pages/11_LLM_Setup.py")
if b.button("Pictures and voices", use_container_width=True):
    st.switch_page("pages/01_Library.py")
