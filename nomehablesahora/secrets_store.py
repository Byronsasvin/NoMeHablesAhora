"""Guarda la API key de Govee en el llavero del sistema (Windows Credential Manager,
macOS Keychain) cuando está disponible. Si no lo está, ConfigStore la guarda en el
archivo de configuración con permisos privados.

Desactivar con la variable de entorno NOMEHABLESAHORA_NO_KEYRING=1.
"""
from __future__ import annotations

import os

SERVICE = "NoMeHablesAhora"
ACCOUNT = "govee_api_key"


def _keyring():
    if os.environ.get("NOMEHABLESAHORA_NO_KEYRING"):
        return None
    try:
        import keyring

        return keyring
    except Exception:  # no instalado o sin backend utilizable
        return None


def get() -> str:
    kr = _keyring()
    if kr is None:
        return ""
    try:
        return kr.get_password(SERVICE, ACCOUNT) or ""
    except Exception:
        return ""


def set(value: str) -> bool:  # noqa: A001 - nombre simétrico a get/delete
    """True si quedó guardada en el llavero."""
    kr = _keyring()
    if kr is None:
        return False
    try:
        kr.set_password(SERVICE, ACCOUNT, value)
        return True
    except Exception:
        return False


def delete() -> None:
    kr = _keyring()
    if kr is None:
        return
    try:
        kr.delete_password(SERVICE, ACCOUNT)
    except Exception:
        pass
