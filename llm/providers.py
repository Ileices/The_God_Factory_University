"""The models the University can use, all behind the same few functions.

Which services there are is written in llm/catalogue.py. All but Anthropic speak the OpenAI way; Ollama is also asked directly,
because only so an answer can be watched while it is written and be held to a schema.
"""

from __future__ import annotations

import json
import os
import random
import time
from dataclasses import dataclass, field, replace
from typing import Generator, Iterable

import requests

from llm.catalogue import (MOVED, PROVIDER_CAPABILITIES, PROVIDER_CATALOGUE, RETIRED, get_capability, is_paid_provider,  # noqa: F401
                           provider_needs_key)

_DEFAULT_TIMEOUT = 120  # seconds per LLM call for hosted providers (local models get far more: see timeout_for)
_LOCAL_TIMEOUT = 900  # a local model writes 8-40 tokens a second; a 4000-token answer needs minutes
_LOCAL_PROVIDERS = ("ollama", "lmstudio")
_MAX_RETRIES = 3
_RETRY_BASE_DELAY = 2.0  # base seconds for exponential backoff
_TRANSIENT_ERROR_TYPES = ("rate_limit", "timeout", "provider_down")

def is_llm_error(text) -> bool:
    """chat() reports failures as text (for the many callers that show it); this tells a failure from an answer."""
    return isinstance(text, str) and text.lstrip().startswith(("[LLM ERROR]", "[ERROR]"))


def ollama_host(base_url: str = "") -> str:
    """The Ollama server to use: the configured base URL (any computer of the network, e.g. a GPU PC), else this PC."""
    url = (base_url or os.environ.get("GFU_LLM_BASE_URL") or "").strip()
    if not url:
        try:
            from core.database import get_setting
            if (get_setting("llm_provider", "ollama") or "ollama") == "ollama":
                url = get_setting("llm_base_url", "") or ""
        except Exception:
            url = ""
    url = (url or "http://localhost:11434").rstrip("/")
    return url[:-3] if url.endswith("/v1") else url


def timeout_for(provider: str) -> int:
    try:
        from core.database import get_setting
        local = int(get_setting("llm_timeout_local", _LOCAL_TIMEOUT) or _LOCAL_TIMEOUT)
    except Exception:
        local = _LOCAL_TIMEOUT
    return local if provider in _LOCAL_PROVIDERS else _DEFAULT_TIMEOUT


def list_ollama_models(host: str = "") -> list[str]:
    try:
        r = requests.get(ollama_host(host) + "/api/tags", timeout=5)
        return [m["name"] for m in r.json().get("models", [])]
    except Exception:
        return []


# ─── LLM Client ───────────────────────────────────────────────────────────────

@dataclass
class LLMConfig:
    provider: str = "ollama"
    model: str = "llama3"
    api_key: str = ""
    base_url: str = ""
    temperature: float = 0.7
    max_tokens: int = 4096
    system_prompt: str = ""
    extra: dict = field(default_factory=dict)


def _resolve_config(cfg: LLMConfig) -> tuple[str, str, str]:
    """Returns (type, base_url, api_key)."""
    cat = PROVIDER_CATALOGUE.get(cfg.provider, {})
    ptype = cat.get("type", "openai_compat")
    base_url = cfg.base_url or cat.get("base_url", "")
    base_url = MOVED.get(base_url.rstrip("/"), base_url)
    api_key = cfg.api_key or cat.get("default_api_key") or ""
    return ptype, base_url, api_key


def classify_error(exc: Exception) -> tuple[str, str]:
    """Classify a provider exception into (error_type, user_message).
    Returns one of: auth_error, rate_limit, network, bad_model, timeout, provider_down, unknown.
    """
    msg = str(exc).lower()
    if any(k in msg for k in ("401", "unauthorized", "invalid.*key", "authentication", "api key")):
        return "auth_error", "Authentication failed. Check the key under AI model."
    if any(k in msg for k in ("429", "rate limit", "rate_limit", "too many requests", "quota")):
        return "rate_limit", "Rate limit reached. Wait a moment or switch to a different provider."
    if any(k in msg for k in ("timeout", "timed out", "read timeout")):
        return "timeout", "Request timed out. The provider may be slow or overloaded."
    if any(k in msg for k in ("connection", "connect", "network", "dns", "resolve", "unreachable")):
        return "network", "Network error. Check your internet connection and provider URL."
    if any(k in msg for k in ("model", "not found", "does not exist", "invalid model", "no such model")):
        return "bad_model", "Model not found. Choose one under AI model."
    if any(k in msg for k in ("500", "502", "503", "server error", "internal error")):
        return "provider_down", "Provider server error. Try again later or switch providers."
    return "unknown", f"LLM error: {exc}"


def chat(cfg: LLMConfig, messages: list[dict], stream: bool = False,
         timeout: int | None = None, retries: int = _MAX_RETRIES) -> str | Generator:
    """One model call. Failures come back as text starting with "[LLM ERROR]" (see is_llm_error), never raised."""
    if cfg.provider in RETIRED:
        return f"[LLM ERROR] (bad_model) {RETIRED[cfg.provider]}"
    ptype, base_url, api_key = _resolve_config(cfg)
    local = cfg.provider in _LOCAL_PROVIDERS
    timeout = max(int(timeout or 0), timeout_for(cfg.provider))
    last_error = ""
    for attempt in range(max(1, retries)):
        if ptype == "anthropic":
            result = _anthropic_chat(cfg, api_key, messages, stream, timeout=timeout)
        elif cfg.provider == "ollama":
            result = _ollama_chat(cfg, base_url, messages, stream, timeout=timeout)
        else:
            result = _compat_chat(cfg, base_url, api_key, messages, stream, timeout=timeout)
        # If streaming, return immediately (can't retry a generator)
        if stream and not isinstance(result, str):
            return result
        if isinstance(result, str) and result.startswith("[LLM ERROR]"):
            last_error = result
            # Check if error is transient (worth retrying)
            error_type = _extract_error_type(result)
            # a local model that timed out after many minutes will time out again: do not block the student for an hour
            if local and error_type == "timeout":
                return result
            if error_type in _TRANSIENT_ERROR_TYPES and attempt < retries - 1:
                delay = _RETRY_BASE_DELAY * (2 ** attempt) + random.uniform(0, 1)
                time.sleep(delay)
                continue
            return result
        return result
    return last_error


def _extract_error_type(error_str: str) -> str:
    """Extract the error type from an [LLM ERROR] string."""
    import re
    m = re.search(r'\(([^)]+)\)', error_str)
    return m.group(1) if m else "unknown"


def _compat_chat(cfg: LLMConfig, base_url: str, api_key: str, messages: list[dict],
                  stream: bool, timeout: int = _DEFAULT_TIMEOUT) -> str | Generator:
    try:
        from openai import OpenAI
    except ImportError:
        return "[ERROR] openai package not installed. Run: pip install openai"

    client = OpenAI(base_url=base_url, api_key=api_key or "none", timeout=timeout, max_retries=0)  # chat() retries
    full_messages = []
    if cfg.system_prompt:
        full_messages.append({"role": "system", "content": cfg.system_prompt})
    full_messages.extend(messages)

    try:
        resp = client.chat.completions.create(
            model=cfg.model,
            messages=full_messages,
            temperature=cfg.temperature,
            max_tokens=cfg.max_tokens,
            stream=stream,
        )
        if stream:
            def _gen():
                for chunk in resp:
                    delta = chunk.choices[0].delta.content or ""
                    yield delta
            return _gen()
        return resp.choices[0].message.content or ""
    except Exception as e:
        error_type, user_msg = classify_error(e)
        from core.logger import log_provider_call
        log_provider_call(cfg.provider, cfg.model, f"error:{error_type}")
        return f"[LLM ERROR] ({error_type}) {user_msg}"


def _anthropic_chat(cfg: LLMConfig, api_key: str, messages: list[dict], stream: bool,
                     timeout: int = _DEFAULT_TIMEOUT) -> str | Generator:
    try:
        import anthropic
    except ImportError:
        return "[ERROR] anthropic package not installed. Run: pip install anthropic"

    client = anthropic.Anthropic(api_key=api_key, timeout=timeout, max_retries=0)
    system = cfg.system_prompt or "You are a helpful professor."
    try:
        if stream:
            def _gen():  # the stream must stay open while it is read, so the generator owns it
                try:
                    with client.messages.stream(model=cfg.model, max_tokens=cfg.max_tokens, system=system,
                                                messages=messages) as stream_resp:
                        for text in stream_resp.text_stream:
                            yield text
                except Exception as e:  # noqa: BLE001
                    error_type, user_msg = classify_error(e)
                    yield f"[LLM ERROR] ({error_type}) {user_msg}"
            return _gen()
        resp = client.messages.create(
            model=cfg.model,
            max_tokens=cfg.max_tokens,
            system=system,
            messages=messages,
        )
        return resp.content[0].text
    except Exception as e:
        error_type, user_msg = classify_error(e)
        from core.logger import log_provider_call
        log_provider_call(cfg.provider, cfg.model, f"error:{error_type}")
        return f"[LLM ERROR] ({error_type}) {user_msg}"


def _ollama_chat(cfg: LLMConfig, base_url: str, messages: list[dict], stream: bool,
                 timeout: int = _LOCAL_TIMEOUT) -> str | Generator:
    """Ollama's own API: unlike its OpenAI-style /v1, it honours the context size, so long prompts are not cut off
    from the front (where the system prompt and the JSON schema are)."""
    try:
        from core.database import get_setting
        num_ctx = int(get_setting("llm_num_ctx", 16384) or 16384)
    except Exception:
        num_ctx = 16384
    full = ([{"role": "system", "content": cfg.system_prompt}] if cfg.system_prompt else []) + list(messages)
    body = {"model": cfg.model, "messages": full, "stream": bool(stream),
            "options": {"temperature": cfg.temperature, "num_predict": cfg.max_tokens, "num_ctx": num_ctx}}
    if cfg.extra.get("json_mode"):
        body["format"] = "json"
    url = ollama_host(base_url) + "/api/chat"
    try:
        r = requests.post(url, json=body, timeout=(10, timeout), stream=bool(stream))
        if r.status_code == 404:
            raise RuntimeError(f"model {cfg.model!r} not found on {ollama_host(base_url)} (404): pull it or pick an installed model")
        r.raise_for_status()
        if stream:
            def _gen():
                try:
                    for line in r.iter_lines():
                        if not line:
                            continue
                        d = json.loads(line)
                        if d.get("error"):
                            yield f"[LLM ERROR] (unknown) {d['error']}"
                            return
                        yield (d.get("message") or {}).get("content", "")
                except Exception as e:  # noqa: BLE001
                    error_type, user_msg = classify_error(e)
                    yield f"[LLM ERROR] ({error_type}) {user_msg}"
            return _gen()
        d = r.json()
        if d.get("error"):
            raise RuntimeError(d["error"])
        return (d.get("message") or {}).get("content", "") or ""
    except Exception as e:
        error_type, user_msg = classify_error(e)
        try:
            from core.logger import log_provider_call
            log_provider_call(cfg.provider, cfg.model, f"error:{error_type}")
        except Exception:
            pass
        return f"[LLM ERROR] ({error_type}) {user_msg}"


class ModelError(RuntimeError):
    """The model did not answer. fatal: asking again will not help (no connection, wrong key, no such model)."""

    def __init__(self, text: str):
        super().__init__(text.replace("[LLM ERROR]", "").strip() or "no answer")
        self.fatal = _extract_error_type(text) in ("auth_error", "network", "bad_model") or text.startswith("[ERROR]")


def quiet_thinking(model: str) -> dict:
    """Reasoning models spend their whole answer on thinking when they fill in a form: ask for little or none of it."""
    m = model.lower()
    if "gpt-oss" in m:
        return {"think": "low"}
    return {"think": False} if any(x in m for x in ("qwen3", "deepseek-r1", "deepseek-v3.1", "magistral")) else {}


def _looping(tail: str) -> bool:
    """The last words came again and again right before: the answer will not end by itself."""
    end = tail[-60:]
    return len(tail) > 900 and len(end.strip()) > 20 and tail[-900:].count(end) >= 5


def _ollama_stream(cfg: LLMConfig, base_url: str, messages: list[dict], schema: dict | None) -> str:
    """One answer, watched while it is written: small models that are held to a schema sometimes write blanks without
    end, and that is stopped at once instead of after minutes."""
    try:
        from core.database import get_setting
        num_ctx = int(get_setting("llm_num_ctx", 16384) or 16384)
    except Exception:
        num_ctx = 16384
    think = quiet_thinking(cfg.model)
    body = {"model": cfg.model, "messages": messages, "stream": True, **think,
            "options": {"temperature": cfg.temperature, "num_predict": cfg.max_tokens + (1500 if think.get("think") else 0), "num_ctx": num_ctx}}
    if schema:
        body["format"] = schema
    out, blanks = [], 0
    try:
        with requests.post(ollama_host(base_url) + "/api/chat", json=body, timeout=(10, timeout_for("ollama")), stream=True) as r:
            if r.status_code == 404:
                raise ModelError(f"[LLM ERROR] (bad_model) {cfg.model} is not installed on {ollama_host(base_url)}")
            r.raise_for_status()
            for line in r.iter_lines():
                d = json.loads(line) if line else {}
                if d.get("error"):
                    raise RuntimeError(d["error"])
                t = (d.get("message") or {}).get("content", "")
                out.append(t)
                blanks = 0 if t.strip() else blanks + len(t)
                if schema and blanks > 120:
                    raise ValueError("the model wrote only blanks")
                if len(out) % 64 == 0 and _looping("".join(out[-1200:])):
                    raise ValueError("the model repeated itself without end")
                if d.get("done"):
                    if d.get("done_reason") == "length" and schema:
                        raise ValueError("the answer was cut off")
                    break
    except (ModelError, ValueError):
        raise
    except Exception as e:  # noqa: BLE001
        kind, msg = classify_error(e)
        raise ModelError(f"[LLM ERROR] ({kind}) {msg}") from e
    return "".join(out)


def _compat_json(cfg: LLMConfig, base_url: str, api_key: str, messages: list[dict], schema: dict) -> str:
    """OpenAI-style services differ in what they accept: a schema, plain JSON mode, or neither."""
    from openai import BadRequestError, OpenAI, UnprocessableEntityError
    client = OpenAI(base_url=base_url, api_key=api_key or "none", timeout=timeout_for(cfg.provider), max_retries=2)
    for form in ({"type": "json_schema", "json_schema": {"name": "answer", "schema": schema}}, {"type": "json_object"}, None):
        try:
            r = client.chat.completions.create(model=cfg.model, messages=messages, temperature=cfg.temperature, max_tokens=cfg.max_tokens,
                                               **({"response_format": form} if form else {}))
            return r.choices[0].message.content or ""
        except (BadRequestError, UnprocessableEntityError) as e:
            if form is None:
                kind, msg = classify_error(e)
                raise ModelError(f"[LLM ERROR] ({kind}) {msg}") from e
        except Exception as e:  # noqa: BLE001
            kind, msg = classify_error(e)
            raise ModelError(f"[LLM ERROR] ({kind}) {msg}") from e
    return ""


def complete_text(cfg: LLMConfig, system: str, user: str, max_tokens: int, temperature: float = 0.6) -> str:
    """One answer as text. Raises ModelError when there is none."""
    c = replace(cfg, system_prompt=system, max_tokens=max_tokens, temperature=temperature)
    if c.provider == "ollama":
        return _ollama_stream(c, _resolve_config(c)[1], [{"role": "system", "content": system}, {"role": "user", "content": user}], None)
    r = chat(c, [{"role": "user", "content": user}])
    if is_llm_error(r):
        raise ModelError(str(r).strip())
    return str(r)


def complete_json(cfg: LLMConfig, system: str, user: str, schema: dict, max_tokens: int, temperature: float = 0.6) -> dict:
    """One answer that follows a JSON schema, as a dict. Services that cannot be held to a schema get it in the prompt."""
    if cfg.provider in RETIRED:
        raise ModelError(f"[LLM ERROR] (bad_model) {RETIRED[cfg.provider]}")
    c = replace(cfg, system_prompt=system, max_tokens=max_tokens, temperature=temperature)
    ptype, base_url, api_key = _resolve_config(c)
    if c.provider == "ollama":
        raw = _ollama_stream(c, base_url, [{"role": "system", "content": system}, {"role": "user", "content": user}], schema)
    else:
        user += "\n\nAnswer with one JSON object that follows this JSON schema, and nothing else:\n" + json.dumps(schema)
        if ptype == "anthropic":
            raw = chat(c, [{"role": "user", "content": user}])
            if is_llm_error(raw):
                raise ModelError(str(raw).strip())
        else:
            raw = _compat_json(c, base_url, api_key, [{"role": "system", "content": system}, {"role": "user", "content": user}], schema)
    try:
        out = json.loads(raw)
    except ValueError:
        from llm.professor_base import ProfessorBaseMixin
        fixed = ProfessorBaseMixin.repair_json(raw)
        if not fixed:
            raise ValueError("the model's answer was not valid JSON")
        out = json.loads(fixed)
    if not isinstance(out, dict):
        raise ValueError("the model's answer was not a JSON object")
    return out


def simple_complete(
    cfg: LLMConfig,
    prompt: str,
    timeout: int | None = None,
    retries: int = _MAX_RETRIES,
) -> str:
    return chat(
        cfg,
        [{"role": "user", "content": prompt}],
        timeout=timeout,
        retries=retries,
    )


def cfg_from_settings() -> LLMConfig:
    from core.database import get_setting
    return LLMConfig(
        provider=os.environ.get("GFU_LLM_PROVIDER") or get_setting("llm_provider", "ollama"),
        model=os.environ.get("GFU_LLM_MODEL") or get_setting("llm_model", "llama3"),
        api_key=os.environ.get("GFU_LLM_API_KEY") or get_setting("llm_api_key", ""),
        base_url=os.environ.get("GFU_LLM_BASE_URL") or get_setting("llm_base_url", ""),
    )


# ─── Fallback ─────────────────────────────────────────────────────────────────

def chat_with_fallback(
    configs: list[LLMConfig],
    messages: list[dict],
    stream: bool = False,
) -> tuple[str | Generator, LLMConfig | None, list[str]]:
    """Try each config in order. Returns (response, winning_config, error_log).

    If all fail, response is the last error string and winning_config is None.
    """
    errors: list[str] = []
    for cfg in configs:
        result = chat(cfg, messages, stream=stream)
        if is_llm_error(result):
            errors.append(f"{cfg.provider}/{cfg.model}: {result}")
            continue
        return result, cfg, errors
    return (errors[-1] if errors else "[LLM ERROR] No providers configured"), None, errors


# ─── Token estimation & cost telemetry ────────────────────────────────────────

def estimate_tokens(text: str) -> int:
    """Rough token count (~4 chars per token for English)."""
    return max(1, len(text) // 4)


def estimate_cost(provider: str, input_text: str, output_text: str) -> float:
    """Estimate cost in USD for an interaction."""
    caps = PROVIDER_CAPABILITIES.get(provider, {})
    in_cost = caps.get("cost_per_1k_input", 0.0)
    out_cost = caps.get("cost_per_1k_output", 0.0)
    in_tokens = estimate_tokens(input_text)
    out_tokens = estimate_tokens(output_text)
    return (in_tokens / 1000 * in_cost) + (out_tokens / 1000 * out_cost)
