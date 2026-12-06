"""API key disimpan di Keychain (macOS) / Credential Manager (Windows) via keyring.
Mode web: disimpan di file JSON pada volume data (/data/api-keys.json, izin 0600)
supaya tidak hilang saat container dimulai ulang."""
import json
import os

import keyring

from config import WEB

SERVICE = "Klipku"
_web_keys = {}
_web_loaded = False
_KEYS_FILE = os.path.join(os.environ.get("KLIPKU_DATA") or "/data", "api-keys.json")


def _load_web_keys():
    """Muat key web dari file JSON, sekali saja. File tidak ada/rusak: mulai kosong."""
    global _web_loaded
    if _web_loaded:
        return
    _web_loaded = True
    try:
        with open(_KEYS_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:  # noqa: BLE001
        return
    if isinstance(data, dict):
        for k, v in data.items():
            if isinstance(k, str) and isinstance(v, str) and v:
                _web_keys[k] = v


def _save_web_keys():
    """Tulis _web_keys ke file JSON secara atomik (file sementara + rename), izin 0600."""
    tmp = _KEYS_FILE + ".tmp"
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(_web_keys, f)
        os.replace(tmp, _KEYS_FILE)
        os.chmod(_KEYS_FILE, 0o600)
    except Exception:  # noqa: BLE001 — gagal simpan tidak boleh menjatuhkan request
        try:
            os.unlink(tmp)
        except OSError:
            pass


def get(provider: str):
    if WEB:
        _load_web_keys()
        return _web_keys.get(provider) or os.environ.get(f"KLIPKU_{provider.upper()}_API_KEY")
    try:
        return keyring.get_password(SERVICE, provider)
    except Exception:  # noqa: BLE001
        return None


def set_(provider: str, key: str):
    key = (key or "").strip()
    if WEB:
        _load_web_keys()
        if key:
            _web_keys[provider] = key
        else:
            _web_keys.pop(provider, None)
        _save_web_keys()
        return
    if key:
        keyring.set_password(SERVICE, provider, key)
    else:
        try:
            keyring.delete_password(SERVICE, provider)
        except Exception:  # noqa: BLE001
            pass


def status(providers) -> dict:
    return {p: bool(get(p)) for p in providers}
