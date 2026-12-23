"""Library, "Pictures and voices": which program speaks the lectures, and where pictures come from."""
from __future__ import annotations

import tempfile
from pathlib import Path

import streamlit as st

from core.database import get_setting, save_setting

VOICES = {
    "kokoro": ("Natural voice on this computer", "Kokoro. No account and no limit, works without internet after one download of about 350 MB. Recommended."),
    "edge_tts": ("Natural voice from the internet", "Microsoft Edge voices. Free, many languages, but slow for many lectures: the service answers only a few requests at a time."),
    "elevenlabs": ("ElevenLabs", "The most expressive voices. Needs an account; the free one carries about two short lectures a month."),
    "pyttsx3": ("The voice of your operating system", "Always there, sounds like a robot. Used only if nothing else works."),
}


def _key(label: str, setting: str, url: str) -> None:
    """One field for a key. A stored key is never shown again, not even in part."""
    have = bool(get_setting(setting, ""))
    st.markdown(f"[Get a key]({url})" + (" · **a key is stored**" if have else ""))
    a, b = st.columns([4, 1], vertical_alignment="bottom")
    new = a.text_input(f"Key for {label}", type="password", key=f"key_{setting}", placeholder="paste a new key to replace the stored one" if have else "paste the key")
    if b.button("Save", key=f"save_{setting}", use_container_width=True, disabled=not new):
        save_setting(setting, new.strip())
        st.rerun()
    if have and st.button("Forget this key", key=f"forget_{setting}"):
        save_setting(setting, "")
        st.rerun()


def _voices() -> None:
    from media.tts_providers import auto_install, get_all_engine_status, synth_with_cycling
    ready = {s["name"]: s["available"] for s in get_all_engine_status()}
    names = ["", *VOICES]
    now = get_setting("tts_engine", "")
    pick = st.radio("Who speaks the lectures?", names, index=names.index(now) if now in names else 0,
                    format_func=lambda n: "Choose for me: the best one that is ready" if not n else VOICES[n][0] + ("" if ready.get(n) else " (not set up yet)"),
                    captions=["", *[VOICES[n][1] for n in VOICES]])
    if pick != now:
        save_setting("tts_engine", pick)
        st.rerun()
    if not ready.get("kokoro") and st.button("Set up the natural voice on this computer", type="primary"):
        with st.spinner("Installing the voice. About 350 MB are downloaded, once."):
            ok, said = auto_install("kokoro")
        if ok:
            st.rerun()
        st.error(said)
    if pick == "elevenlabs":
        _key("ElevenLabs", "elevenlabs_api_key", "https://elevenlabs.io/app/settings/api-keys")
    if st.button("Listen"):
        from core.tts_config import get_tts_settings
        with st.spinner("Speaking..."), tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            out = Path(d) / "voice.mp3"
            ok, who = synth_with_cycling("This is how your lectures will sound. Three plus four is seven.", out, str(get_tts_settings()["voice_id"]), preferred_engine=pick)
            if ok:
                st.audio(out.read_bytes())
                st.caption(f"Spoken by: {VOICES.get(who, (who,))[0]}")
            else:
                st.error("No voice worked. Set up the natural voice on this computer above.")
    st.caption("The voice itself, its speed and its pitch are chosen in Settings.")


def _comfyui() -> None:
    from media.diffusion import comfyui_manager as cm
    from media.diffusion.comfyui_provider import available_checkpoints, comfy_url
    st.markdown("**ComfyUI** runs image models on a graphics card with 6 GB or more. It is worth the effort only if you want pictures of things no free photograph exists of.")
    url = st.text_input("Address of ComfyUI", value=get_setting("comfyui_url", ""), placeholder="empty = this computer; for another one, e.g. http://192.168.1.50:8188")
    if url.strip() != get_setting("comfyui_url", ""):
        save_setting("comfyui_url", url.strip())
        st.rerun()
    models = available_checkpoints()
    if models:
        now = get_setting("comfyui_checkpoint", "")
        pick = st.selectbox("Model", ["", *models], index=models.index(now) + 1 if now in models else 0, format_func=lambda m: m or "Choose for me")
        if pick != now:
            save_setting("comfyui_checkpoint", pick)
        st.success(f"ComfyUI is running at {comfy_url()} with {len(models)} model{'s' if len(models) > 1 else ''}.")
    if url.strip():
        if not models:
            st.warning("Nothing answers at this address, or it has no model.")
        return
    s = cm.get_status()
    if not s["installed"]:
        if st.button("Install ComfyUI on this computer"):
            note = st.empty()
            ok, said = cm.install_comfyui(progress_callback=note.caption)
            st.success(said) if ok else st.error(said)
        return
    for m in cm.get_catalog_status():
        a, b = st.columns([4, 1], vertical_alignment="center")
        a.markdown(f"**{m['name']}**, {m['size_mb'] / 1000:.1f} GB. {m['description']}")
        if m["installed"]:
            b.caption("Installed")
        elif b.button("Download", key=f"dl_{m['filename']}", use_container_width=True):
            note = st.empty()
            ok, said = cm.download_model(m, progress_callback=note.caption)
            st.success(said) if ok else st.error(said)
    if s["running"]:
        if st.button("Stop ComfyUI"):
            st.info(cm.stop_server()[1])
    elif s["models"] and st.button("Start ComfyUI", type="primary"):
        with st.spinner("Starting. The first start takes longer."):
            ok, said = cm.launch_server()
        st.success(said) if ok else st.error(said)
    auto = st.toggle("Start it by itself when a lecture needs a picture", value=get_setting("comfyui_autostart", "0") == "1")
    save_setting("comfyui_autostart", "1" if auto else "0")


def _pictures() -> None:
    st.markdown("A slide shows a picture only when the lecture talks about something one can see. It is looked for in this order:\n\n"
                "1. a photograph from **Wikimedia Commons** whose title or description names the thing, with its author on the slide\n"
                "2. if there is none, a picture made by an **image model**, if one is set up below\n\n"
                "A vision model looks at every picture and turns away what does not show the thing. Everything else on the slides (diagrams, tables, code, formulas) is drawn by the University itself.")
    want = st.text_input("Try it: a picture of", placeholder="for example: network switch")
    if st.button("Look for it", disabled=not want.strip()):
        from media.pictures import find
        with st.spinner("Looking..."):
            path, credit = find(want)
        if path:
            st.image(str(path), caption=credit, width=520)
        else:
            st.info("Nothing fitting was found: the slide would show words instead.")
    if not st.toggle("Set up an image model", value=False, help="Not needed for most courses."):
        return
    from media.diffusion.free_tier_cycler import SERVICES, left_today
    ai = st.toggle("Ask the image model when there is no photograph", value=get_setting("ai_pictures", "1") != "0")
    save_setting("ai_pictures", "1" if ai else "0")
    names, now = list(SERVICES), get_setting("image_provider", "")
    pick = st.selectbox("Image model", names, index=names.index(now) if now in names else 0, format_func=lambda n: SERVICES[n][0])
    if pick != now:
        save_setting("image_provider", pick)
    if pick == "comfyui":
        _comfyui()
        return
    label, _, _, setting, limit, url = SERVICES[pick]
    _key(label, setting, url)
    paid = st.checkbox("I have a paid plan there (no daily limit)", value=bool(get_setting(f"{pick}_paid_tier", "")), key=f"paid_{pick}")
    save_setting(f"{pick}_paid_tier", "1" if paid else "")
    if get_setting(setting, "") and not paid:
        st.caption(f"{left_today(pick)} of {limit} pictures left today.")


def render_media_sources_tab() -> None:
    st.subheader("Voices")
    _voices()
    st.divider()
    st.subheader("Pictures")
    _pictures()
