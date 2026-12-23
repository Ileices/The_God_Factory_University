"""The services that can run the University's model: where they are, what they need, what they can do.

There are no lists of models for the services on the internet on purpose: they retire models every few months, and each one
tells which models it has (core/llm_setup.py asks it). Checked in December 2026.
"""
from __future__ import annotations

PROVIDER_CATALOGUE: dict[str, dict] = {
    "ollama": {
        "label": "Ollama, on this computer or another one of yours", "type": "openai_compat", "base_url": "http://localhost:11434/v1",
        "default_api_key": "ollama", "needs_key": False, "signup_url": "https://ollama.com/download",
        "setup_hint": "Install Ollama from ollama.com. It starts by itself.",
    },
    "lmstudio": {
        "label": "LM Studio, on this computer or another one of yours", "type": "openai_compat", "base_url": "http://localhost:1234/v1",
        "default_api_key": "lm-studio", "needs_key": False, "signup_url": "https://lmstudio.ai",
        "setup_hint": "Install LM Studio, load a model there and start its local server.",
    },
    "groq": {
        "label": "Groq", "type": "openai_compat", "base_url": "https://api.groq.com/openai/v1", "default_api_key": None, "needs_key": True,
        "signup_url": "https://console.groq.com/keys",
        "setup_hint": "Very fast, with a free plan. Its limit per minute is soon reached when a whole course is written.",
    },
    "mistral": {
        "label": "Mistral", "type": "openai_compat", "base_url": "https://api.mistral.ai/v1", "default_api_key": None, "needs_key": True,
        "signup_url": "https://console.mistral.ai/api-keys", "setup_hint": "Has a free plan for trying it out.",
    },
    "openai": {
        "label": "OpenAI", "type": "openai_compat", "base_url": "https://api.openai.com/v1", "default_api_key": None, "needs_key": True,
        "signup_url": "https://platform.openai.com/api-keys", "setup_hint": "Paid by use. A payment method has to be added before the key works.",
    },
    "anthropic": {
        "label": "Anthropic Claude", "type": "anthropic", "base_url": "https://api.anthropic.com", "default_api_key": None, "needs_key": True,
        "signup_url": "https://console.anthropic.com/settings/keys", "setup_hint": "Paid by use. Credit has to be bought before the key works.",
    },
    "together": {
        "label": "Together AI", "type": "openai_compat", "base_url": "https://api.together.xyz/v1", "default_api_key": None, "needs_key": True,
        "signup_url": "https://api.together.xyz/settings/api-keys", "setup_hint": "Many open models, paid by use.",
    },
    "huggingface": {
        "label": "Hugging Face", "type": "openai_compat", "base_url": "https://router.huggingface.co/v1", "default_api_key": None, "needs_key": True,
        "signup_url": "https://huggingface.co/settings/tokens", "setup_hint": "Many open models. The token needs the right to call Inference Providers.",
    },
}

# services that no longer exist: a stored setting for one of them gets a clear answer instead of a connection error
RETIRED = {"github": "GitHub Models was shut down on 30 July 2026. Choose another service under AI model."}

# addresses that services have given up: old settings still name them
MOVED = {"https://api-inference.huggingface.co/v1": "https://router.huggingface.co/v1"}

PROVIDER_CAPABILITIES: dict[str, dict] = {
    "ollama":      {"streaming": True, "context_window": 8192,   "json_mode": True,  "cost_per_1k_input": 0.0,    "cost_per_1k_output": 0.0},
    "lmstudio":    {"streaming": True, "context_window": 8192,   "json_mode": True,  "cost_per_1k_input": 0.0,    "cost_per_1k_output": 0.0},
    "openai":      {"streaming": True, "context_window": 128000, "json_mode": True,  "cost_per_1k_input": 0.005,  "cost_per_1k_output": 0.015},
    "anthropic":   {"streaming": True, "context_window": 200000, "json_mode": False, "cost_per_1k_input": 0.003,  "cost_per_1k_output": 0.015},
    "groq":        {"streaming": True, "context_window": 32768,  "json_mode": True,  "cost_per_1k_input": 0.0,    "cost_per_1k_output": 0.0},
    "mistral":     {"streaming": True, "context_window": 32768,  "json_mode": True,  "cost_per_1k_input": 0.002,  "cost_per_1k_output": 0.006},
    "together":    {"streaming": True, "context_window": 32768,  "json_mode": True,  "cost_per_1k_input": 0.0008, "cost_per_1k_output": 0.0008},
    "huggingface": {"streaming": True, "context_window": 8192,   "json_mode": False, "cost_per_1k_input": 0.0,    "cost_per_1k_output": 0.0},
}


def get_capability(provider: str, key: str, default=None):
    """Look up a single capability for a provider."""
    return PROVIDER_CAPABILITIES.get(provider, {}).get(key, default)


def is_paid_provider(provider: str) -> bool:
    """Return True if the provider has non-zero cost."""
    caps = PROVIDER_CAPABILITIES.get(provider, {})
    return caps.get("cost_per_1k_input", 0) > 0 or caps.get("cost_per_1k_output", 0) > 0


def provider_needs_key(provider: str) -> bool:
    """Return True if the provider requires an API key."""
    return bool(PROVIDER_CATALOGUE.get(provider, {}).get("needs_key", True))
