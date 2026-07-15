"""Cofre criptografado local para mnemonics OpS Crypt."""

from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path

from cryptography.fernet import Fernet

APP_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "OpS-Crypt"
VAULT_FILE = APP_DIR / "vault.enc"


def _derive_key(password: str) -> bytes:
    digest = hashlib.sha256(password.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def save_vault(data: dict, password: str) -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    f = Fernet(_derive_key(password))
    payload = f.encrypt(json.dumps(data, ensure_ascii=False).encode("utf-8"))
    VAULT_FILE.write_bytes(payload)


def load_vault(password: str) -> dict | None:
    if not VAULT_FILE.exists():
        return None
    f = Fernet(_derive_key(password))
    raw = f.decrypt(VAULT_FILE.read_bytes())
    return json.loads(raw.decode("utf-8"))


def vault_exists() -> bool:
    return VAULT_FILE.exists()