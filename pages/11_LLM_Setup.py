"""AI model: which model writes the courses, answers and grades."""
from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import llm_setup as ls
from core.database import get_setting
from llm.catalogue import PROVIDER_CATALOGUE, RETIRED
from ui.theme import gf_header, help_button, inject_theme, sanitize_llm_output

inject_theme()
gf_header("AI model", "It writes the courses, answers your questions and grades. A larger one teaches better, a smaller one is faster.")
help_button("llm-setup-wizard")

service, model = get_setting("llm_provider", "ollama"), get_setting("llm_model", "")


def name_of(kind: str) -> str:
    return PROVIDER_CATALOGUE.get(kind, {}).get("label", kind).split(",")[0]


def show(r: dict) -> None:
    if not r["ok"]:
        st.error(r["error"])
        return
    from core import course_desk as desk
    size = desk.form()["sizes"][0]
    st.success(f"It works and writes about {r['tokens_per_s']:.0f} tokens a second. The smallest course ({size['lectures']} lectures) takes it {size['writing_time']}.")
    if r["note"]:
        st.warning(r["note"])
    with st.expander("Its answer"):
        st.markdown(sanitize_llm_output(r["answer"]))


def choose(kind: str, name: str, key: str = "", url: str = "") -> None:
    ls.use(kind, name, key, url)
    with st.spinner(f"Trying {name}. The first answer takes longer because the model is loaded."):
        st.session_state["model_test"] = ls.measure()
    st.rerun()


def load_another(url: str, empty: bool) -> None:
    """Load a model with Ollama, on the computer at this address."""
    with st.expander("Load another model", expanded=empty):
        suits = ""
        if "localhost" in url or "127.0.0.1" in url:
            hw = ls.hardware()
            suits = hw["model"]
            cards = ", ".join(f"{c['name']} with {c['gb']:.0f} GB" for c in hw["cards"]) or "no graphics card of its own"
            st.markdown(f"This computer has {hw['ram_gb']:.0f} GB of memory and {cards}. " + (f"**{suits}** {hw['why']}." if suits else "It is too small for a model of its own."))
        names = [m for m, _, _ in ls.SUGGESTED]
        notes = {m: f"{m}, {gb:.1f} GB. {why}" for m, gb, why in ls.SUGGESTED}
        new = st.radio("Model to load", [*names, ""], index=names.index(suits) if suits else 1, format_func=lambda m: notes.get(m, "Another one"))
        if not new:
            new = st.text_input("Its name", placeholder="as on ollama.com/library, for example gemma3:12b").strip()
        if st.button("Load it", disabled=not new):
            bar = st.progress(0.0, text="Starting")
            try:
                for said, far in ls.pull(new, url):
                    bar.progress(min(1.0, far), text=said)
            except RuntimeError as err:
                st.error(str(err))
            else:
                choose("ollama", new, url=url)


def own_computer() -> None:
    kind = st.selectbox("Program", ls.LOCAL, index=1 if service == "lmstudio" else 0, format_func=name_of)
    if st.button("Look for models in my home network"):
        with st.spinner("Asking the computers of your home network..."):
            st.session_state["found_models"] = ls.find_in_network()
    found = st.session_state.get("found_models")
    if found == []:
        st.info("No computer answered. On the other computer Ollama must be allowed to answer the network: set OLLAMA_HOST to 0.0.0.0 there and restart it.")
    for i, f in enumerate(found or []):
        a, b = st.columns([4, 1], vertical_alignment="center")
        a.markdown(f"**{f['url'].split('://')[1]}** has {', '.join(m['name'] for m in f['models'][:8])}" + (" and more" if len(f["models"]) > 8 else ""))
        if b.button("Use this one", key=f"found_{i}", use_container_width=True):
            st.session_state["model_at_" + f["service"]] = f["url"]
            st.rerun()
    st.session_state.setdefault("model_at_" + kind, ls.address(kind, ls.stored(kind)["url"]))
    url = st.text_input("Address", key="model_at_" + kind, help="This computer is localhost. For another one its address, for example 192.168.1.50")
    have, wrong = ls.models(kind, url=url)
    if wrong:
        st.warning(f"{wrong} {PROVIDER_CATALOGUE[kind]['setup_hint']}")
        st.link_button("Get " + name_of(kind), PROVIDER_CATALOGUE[kind]["signup_url"])
        return
    if have:
        sizes = {m["name"]: m["gb"] for m in have}
        pick = st.selectbox("Model", list(sizes), index=list(sizes).index(model) if model in sizes else 0, format_func=lambda m: f"{m} ({sizes[m]:.1f} GB)" if sizes[m] else m)
        if st.button("Use this model", type="primary"):
            choose(kind, pick, url=url)
    else:
        st.info("The program runs, but it has no model yet.")
    if kind == "ollama":
        load_another(url, not have)


def internet() -> None:
    names = [k for k in PROVIDER_CATALOGUE if k not in ls.LOCAL]
    kind = st.selectbox("Service", names, index=names.index(service) if service in names else 0, format_func=name_of)
    info, kept = PROVIDER_CATALOGUE[kind], ls.stored(kind)
    st.markdown(f"{info['setup_hint']} [Get a key]({info['signup_url']})" + (" · **a key is stored**" if kept["key"] else ""))
    key = st.text_input("Key", type="password", key=f"key_{kind}", placeholder="paste a new key to replace the stored one" if kept["key"] else "paste the key").strip()
    if kept["key"] and st.button("Forget this key"):
        ls.forget_key(kind)
        st.rerun()
    if not (key or kept["key"]):
        return
    have, wrong = ls.models(kind, key)
    if wrong:
        st.error(wrong)
    offered = [m["name"] for m in have]
    if offered:
        pick = st.selectbox("Model", offered, index=offered.index(kept["model"]) if kept["model"] in offered else 0, help="The list comes from the service itself.")
        if st.button("Use this model", type="primary"):
            choose(kind, pick, key)


st.subheader("In use now")
if service in RETIRED:
    st.error(RETIRED[service])
else:
    a, b = st.columns([4, 1], vertical_alignment="center")
    where = get_setting("llm_base_url", "").removesuffix("/v1") if service in ls.LOCAL else ""
    a.markdown(f"**{model or 'No model yet'}** · {name_of(service)}" + (f" at {where}" if where else ""))
    if b.button("Test it", use_container_width=True, disabled=not model):
        with st.spinner("Asking it two questions..."):
            st.session_state["model_test"] = ls.measure()
if "model_test" in st.session_state:
    show(st.session_state.pop("model_test"))

st.subheader("Choose a model")
places = {"On a computer of mine": "Free and private. Needs a graphics card with 12 GB or more to write good courses quickly.",
          "On a service on the internet": "Needs an account and a key. Your questions and course texts are sent there."}
mine = st.radio("Where should it run?", list(places), index=0 if service in ls.LOCAL or service in RETIRED else 1, captions=list(places.values()))
if mine == "On a computer of mine":
    help_button("llm-local-setup")
    own_computer()
else:
    help_button("llm-cloud-setup")
    internet()
