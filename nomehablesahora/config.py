from __future__ import annotations

import copy
import ipaddress
import json
import os
import re
import threading
from pathlib import Path

from . import secrets_store

CONFIG_PATH = Path(os.environ.get("NOMEHABLESAHORA_CONFIG", Path.home() / ".nomehablesahora" / "config.json"))

MAX_DEVICES = 30

DEFAULTS = {
    "devices": [],
    "govee_api_key": "",
    "busy_color": "#FF0000",
    "free_color": "#00FF00",
    "busy_brightness": 100,
    "free_brightness": 60,
    "poll_seconds": 2,
    "release_delay_seconds": 6,
    "apps": {"teams": True, "zoom": True, "webex": True, "meet": True},
    "methods": {"mic": True, "camera": True, "extension": True, "tabs": False},
    "web_port": 8765,
}

_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
_SKU = re.compile(r"^[A-Za-z0-9]{3,20}$")
_DEVICE_ID = re.compile(r"^[A-Za-z0-9:_-]{4,64}$")
_KEY = re.compile(r"^[A-Za-z0-9_-]{8,200}$")


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    return int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16)


def device_key(device: dict) -> str:
    """Identificador estable de una tira (para recordar su último estado)."""
    return f"lan:{device['ip']}" if device["type"] == "lan" else f"cloud:{device['device']}"


def _clamp(value, low, high, default):
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return default


def _clean_device(raw, index: int) -> dict | None:
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name") or f"Tira {index + 1}").strip()[:40] or f"Tira {index + 1}"
    kind = raw.get("type")
    if kind == "lan":
        try:
            ip = ipaddress.ip_address(str(raw.get("ip", "")).strip())
        except ValueError:
            return None
        # Control LAN es sólo para la red local: se rechazan IPs públicas, multicast, reservadas (incl. 255.255.255.255) y 0.0.0.0
        if ip.is_unspecified or ip.is_multicast or ip.is_reserved or not (ip.is_private or ip.is_link_local):
            return None
        return {"name": name, "type": "lan", "ip": str(ip)}
    if kind == "cloud":
        sku, dev = str(raw.get("sku", "")).strip(), str(raw.get("device", "")).strip()
        if _SKU.match(sku) and _DEVICE_ID.match(dev):
            return {"name": name, "type": "cloud", "sku": sku, "device": dev}
    return None


def _clean_devices(raw) -> list[dict]:
    devices: list[dict] = []
    seen: set[str] = set()
    for item in raw if isinstance(raw, list) else []:
        device = _clean_device(item, len(devices))
        if device is None:
            continue
        key = device_key(device)
        if key in seen:
            continue
        seen.add(key)
        devices.append(device)
        if len(devices) >= MAX_DEVICES:
            break
    return devices


def sanitize(raw: dict) -> dict:
    """Devuelve una config válida mezclando `raw` sobre los valores por defecto."""
    cfg = copy.deepcopy(DEFAULTS)
    if not isinstance(raw, dict):
        return cfg
    for key in ("busy_color", "free_color"):
        if isinstance(raw.get(key), str) and _HEX.match(raw[key]):
            cfg[key] = raw[key].upper()

    cfg["devices"] = _clean_devices(raw.get("devices"))
    # Migración de configs antiguas con una sola tira: {"device_ip": "192.168.1.50"}
    if not cfg["devices"] and isinstance(raw.get("device_ip"), str) and raw["device_ip"].strip():
        cfg["devices"] = _clean_devices([{"type": "lan", "ip": raw["device_ip"], "name": "Tira 1"}])

    api_key = raw.get("govee_api_key")
    if isinstance(api_key, str) and _KEY.match(api_key.strip()):
        cfg["govee_api_key"] = api_key.strip()

    cfg["busy_brightness"] = _clamp(raw.get("busy_brightness"), 1, 100, cfg["busy_brightness"])
    cfg["free_brightness"] = _clamp(raw.get("free_brightness"), 1, 100, cfg["free_brightness"])
    cfg["poll_seconds"] = _clamp(raw.get("poll_seconds"), 1, 60, cfg["poll_seconds"])
    cfg["release_delay_seconds"] = _clamp(raw.get("release_delay_seconds"), 0, 300, cfg["release_delay_seconds"])
    cfg["web_port"] = _clamp(raw.get("web_port"), 1024, 65535, cfg["web_port"])
    for group in ("apps", "methods"):
        values = raw.get(group)
        if isinstance(values, dict):
            for name in cfg[group]:
                if isinstance(values.get(name), bool):
                    cfg[group][name] = values[name]
    return cfg


class ConfigStore:
    def __init__(self, path: Path = CONFIG_PATH, secrets=secrets_store):
        self.path = path
        self._secrets = secrets
        self._lock = threading.Lock()
        self._cfg = self._load()

    def _load(self) -> dict:
        try:
            cfg = sanitize(json.loads(self.path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            cfg = sanitize({})
        if cfg["govee_api_key"]:
            # Config antigua con la clave en el archivo: pasarla al llavero si se puede
            if self._secrets.set(cfg["govee_api_key"]):
                self._write(cfg)
        else:
            key = self._secrets.get()
            if _KEY.match(key or ""):
                cfg["govee_api_key"] = key
        return cfg

    def _write(self, cfg: dict) -> None:
        """Escritura atómica y privada. La clave va al llavero si está disponible."""
        data = copy.deepcopy(cfg)
        if data["govee_api_key"] and self._secrets.set(data["govee_api_key"]):
            data["govee_api_key"] = ""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(data, indent=2))
        os.replace(tmp, self.path)

    def get(self) -> dict:
        """Config completa (incluye la API key). Sólo para uso interno."""
        with self._lock:
            return copy.deepcopy(self._cfg)

    def public(self) -> dict:
        """Config para el navegador: la API key nunca sale del programa."""
        cfg = self.get()
        cfg["has_api_key"] = bool(cfg.pop("govee_api_key"))
        return cfg

    def api_key(self) -> str:
        return self.get()["govee_api_key"]

    def update(self, raw: dict) -> dict:
        with self._lock:
            merged = copy.deepcopy(self._cfg)
            skip = {"apps", "methods", "govee_api_key", "devices"}
            merged.update({k: v for k, v in raw.items() if k not in skip})
            for group in ("apps", "methods"):
                if isinstance(raw.get(group), dict):
                    merged[group].update(raw[group])
            if "devices" in raw:
                merged["devices"] = raw["devices"]
            if raw.get("clear_api_key") is True:
                merged["govee_api_key"] = ""
                self._secrets.delete()
            elif isinstance(raw.get("govee_api_key"), str) and raw["govee_api_key"].strip():
                merged["govee_api_key"] = raw["govee_api_key"].strip()
            self._cfg = sanitize(merged)
            self._write(self._cfg)
        return self.public()
