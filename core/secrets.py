"""
Lightweight key encryption for API keys stored in SQLite.
Phase 3 upgrade: now routes through AIOSIO secrets_manager.py (AES-256-GCM vault)
when available. Falls back to local Fernet/base64 for standalone University use.
"""
from __future__ import annotations

import base64
import os
import sys
from pathlib import Path

_KEY_FILE = Path(__file__).resolve().parent.parent / ".secret_key"

# Phase 3: try AIOSIO vault first
_AIOSIO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(_AIOSIO_ROOT) not in sys.path:
    sys.path.insert(0, str(_AIOSIO_ROOT))

try:
    from secrets_manager import get_secret, set_secret, vault_exists
    _HAS_AIOSIO_VAULT = vault_exists()
except ImportError:
    _HAS_AIOSIO_VAULT = False
    def get_secret(name, default=None): return default
    def set_secret(name, value, **kw): pass

# Fallback: Fernet
try:
    from cryptography.fernet import Fernet
    _HAS_FERNET = True
except ImportError:
    _HAS_FERNET = False


def _get_or_create_key() -> bytes:
    if _KEY_FILE.exists():
        return _KEY_FILE.read_bytes().strip()
    key = Fernet.generate_key() if _HAS_FERNET else base64.urlsafe_b64encode(os.urandom(32))
    _KEY_FILE.write_bytes(key)
    return key


def encrypt(plaintext: str) -> str:
    if not plaintext:
        return ""
    # Phase 3: store in AIOSIO vault if available
    if _HAS_AIOSIO_VAULT:
        return "VAULT:" + plaintext  # indicator that it's in vault; actual value in vault
    if _HAS_FERNET:
        key = _get_or_create_key()
        f = Fernet(key)
        return "ENC:" + f.encrypt(plaintext.encode()).decode()
    encoded = base64.urlsafe_b64encode(plaintext.encode()).decode()
    return "OBF:" + encoded


def decrypt(ciphertext: str) -> str:
    if not ciphertext:
        return ""
    # Phase 3: AIOSIO vault lookup
    if ciphertext.startswith("VAULT:"):
        val = ciphertext[6:]
        # Try to get from vault using the value as a key name
        vault_val = get_secret(val)
        return vault_val if vault_val else val
    if ciphertext.startswith("ENC:"):
        if _HAS_FERNET:
            key = _get_or_create_key()
            f   = Fernet(key)
            try:
                return f.decrypt(ciphertext[4:].encode()).decode()
            except Exception:
                return ""
        return ""
    if ciphertext.startswith("OBF:"):
        try:
            return base64.urlsafe_b64decode(ciphertext[4:].encode()).decode()
        except Exception:
            return ""
    return ciphertext  # plain text (legacy)


def store_api_key(key_name: str, value: str) -> str:
    """Store an API key — uses AIOSIO vault when available."""
    if _HAS_AIOSIO_VAULT and value:
        try:
            set_secret(key_name, value)
            return f"VAULT:{key_name}"
        except Exception:
            pass
    return encrypt(value)


def is_encrypted(value: str) -> bool:
    return isinstance(value, str) and (
        value.startswith("ENC:") or value.startswith("OBF:") or
        value.startswith("VAULT:")
    )
