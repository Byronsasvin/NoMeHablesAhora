"""Cliente mínimo de la API LAN de Govee (UDP, sin nube ni API key).

Requisito: activar "Control LAN" en la app Govee Home (dispositivo > ajustes).
Protocolo: scan por multicast 239.255.255.250:4001, respuestas en :4002,
comandos al puerto 4003 del dispositivo.
"""
from __future__ import annotations

import json
import socket
import struct
import time
import urllib.error
import urllib.request
import uuid

MCAST_GRP = "239.255.255.250"
SCAN_PORT = 4001
LISTEN_PORT = 4002
CONTROL_PORT = 4003


def discover(timeout: float = 3.0) -> list[dict]:
    """Busca dispositivos Govee con Control LAN activado en la red local."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    found: dict[str, dict] = {}
    try:
        sock.bind(("", LISTEN_PORT))  # nosec B104 - hace falta para recibir las respuestas multicast de las tiras
        mreq = struct.pack("4sl", socket.inet_aton(MCAST_GRP), socket.INADDR_ANY)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
        sock.settimeout(0.5)
        request = json.dumps({"msg": {"cmd": "scan", "data": {"account_topic": "reserve"}}})
        sock.sendto(request.encode(), (MCAST_GRP, SCAN_PORT))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                data, _ = sock.recvfrom(4096)
            except socket.timeout:
                continue
            try:
                info = json.loads(data)["msg"]["data"]
            except (ValueError, KeyError, TypeError):
                continue
            if isinstance(info, dict) and info.get("ip"):
                found[info["ip"]] = {"ip": info["ip"], "sku": info.get("sku", ""), "device": info.get("device", "")}
    finally:
        sock.close()
    return list(found.values())


class GoveeStrip:
    def __init__(self, ip: str):
        self.ip = ip

    def _send(self, cmd: str, data: dict) -> None:
        payload = json.dumps({"msg": {"cmd": cmd, "data": data}}).encode()
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.sendto(payload, (self.ip, CONTROL_PORT))
        finally:
            sock.close()

    def turn(self, on: bool) -> None:
        self._send("turn", {"value": 1 if on else 0})

    def set_color(self, rgb: tuple[int, int, int], brightness: int = 100) -> None:
        r, g, b = rgb
        self._send("turn", {"value": 1})
        self._send("brightness", {"value": max(1, min(100, int(brightness)))})
        self._send("colorwc", {"color": {"r": r, "g": g, "b": b}, "colorTemInKelvin": 0})


# ---------------------------------------------------------------------------
# API en la nube (https://developer.govee.com). Límite: ~10 000 peticiones/día
# por API key y ~10/min por dispositivo, así que sólo se envía al cambiar de estado.
# ---------------------------------------------------------------------------

CLOUD_BASE = "https://openapi.api.govee.com/router/api/v1"


class CloudError(OSError):
    pass


def _cloud_request(api_key: str, method: str, path: str, body: dict | None = None, timeout: float = 8.0) -> dict:
    if not api_key:
        raise CloudError("Falta la API key de Govee. Agrégala en Ajustes.")
    request = urllib.request.Request(
        CLOUD_BASE + path,
        data=None if body is None else json.dumps(body).encode(),
        method=method,
        headers={"Govee-API-Key": api_key, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # nosec B310 - URL fija https://openapi.api.govee.com
            payload = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        reasons = {401: "API key inválida", 429: "Límite de peticiones de Govee alcanzado"}
        raise CloudError(reasons.get(exc.code, f"Govee Cloud respondió {exc.code}")) from exc
    except (urllib.error.URLError, ValueError, TimeoutError) as exc:
        raise CloudError(f"No se pudo contactar a Govee Cloud: {exc}") from exc
    if isinstance(payload, dict) and payload.get("code") not in (200, None):
        raise CloudError(str(payload.get("message") or payload.get("msg") or "Error de Govee Cloud"))
    return payload


def list_cloud_devices(api_key: str) -> list[dict]:
    payload = _cloud_request(api_key, "GET", "/user/devices")
    devices = []
    for item in payload.get("data") or []:
        if isinstance(item, dict) and item.get("sku") and item.get("device"):
            devices.append({"name": item.get("deviceName") or item["sku"], "sku": item["sku"], "device": item["device"]})
    return devices


class GoveeCloudStrip:
    def __init__(self, api_key: str, sku: str, device: str):
        self.api_key, self.sku, self.device = api_key, sku, device

    def _control(self, capability_type: str, instance: str, value: int) -> None:
        body = {
            "requestId": str(uuid.uuid4()),
            "payload": {
                "sku": self.sku,
                "device": self.device,
                "capability": {"type": capability_type, "instance": instance, "value": value},
            },
        }
        _cloud_request(self.api_key, "POST", "/device/control", body)

    def turn(self, on: bool) -> None:
        self._control("devices.capabilities.on_off", "powerSwitch", 1 if on else 0)

    def set_color(self, rgb: tuple[int, int, int], brightness: int = 100) -> None:
        r, g, b = rgb
        self._control("devices.capabilities.on_off", "powerSwitch", 1)
        self._control("devices.capabilities.range", "brightness", max(1, min(100, int(brightness))))
        self._control("devices.capabilities.color_setting", "colorRgb", (r << 16) + (g << 8) + b)
