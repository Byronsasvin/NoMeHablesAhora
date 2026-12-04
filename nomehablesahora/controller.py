from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait

from . import detector
from .config import ConfigStore, device_key, hex_to_rgb
from .govee import GoveeCloudStrip, GoveeStrip

REFRESH_LAN_SECONDS = 30  # reenvía el color por si alguien lo cambió desde la app Govee
REFRESH_CLOUD_SECONDS = 600  # la nube tiene límite diario de peticiones: reenviar poco
SIGNAL_TTL = 75  # la extensión late cada 30 s; sin latidos durante este tiempo se ignora
SEND_TIMEOUT = 20


def default_strip_factory(device: dict, api_key: str):
    if device["type"] == "lan":
        return GoveeStrip(device["ip"])
    return GoveeCloudStrip(api_key, device["sku"], device["device"])


class Controller:
    """Bucle principal: detecta reuniones y pinta todas las tiras."""

    def __init__(self, store: ConfigStore, detect=detector.detect, strip_factory=default_strip_factory):
        self.store = store
        self._detect = detect
        self._strip_factory = strip_factory
        self.mode = "auto"  # auto | busy | free | off
        self.in_meeting = False
        self.reason = ""
        self._free_since: float | None = None
        self._applied: dict[str, tuple] = {}  # clave de tira -> (estado deseado, instante)
        self._errors: dict[str, str] = {}
        self._meet_signal_at: float | None = None
        self._meet_signal_active = False
        self._pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="strip")
        self._stop = threading.Event()
        self._wake = threading.Event()

    # ----- estado para el panel -------------------------------------------------
    def record_meet_signal(self, active: bool, now: float | None = None) -> None:
        self._meet_signal_at = time.monotonic() if now is None else now
        self._meet_signal_active = bool(active)
        self._wake.set()

    def _extension_connected(self, now: float) -> bool:
        return self._meet_signal_at is not None and now - self._meet_signal_at < SIGNAL_TTL

    @property
    def last_error(self) -> str:
        return next(iter(self._errors.values()), "")

    def status(self) -> dict:
        cfg = self.store.get()
        devices = []
        for device in cfg["devices"]:
            error = self._errors.get(device_key(device), "")
            devices.append({"name": device["name"], "type": device["type"], "ok": not error, "error": error})
        error = "" if cfg["devices"] else "Agrega al menos una tira en Ajustes."
        if not error and self._errors:
            error = f"{len(self._errors)} tira(s) con error. Revisa la lista."
        return {
            "extension_connected": self._extension_connected(time.monotonic()),
            "in_meeting": self.in_meeting,
            "reason": self.reason,
            "mode": self.mode,
            "devices": devices,
            "error": error,
        }

    # ----- control --------------------------------------------------------------
    def set_mode(self, mode: str) -> None:
        if mode not in ("auto", "busy", "free", "off"):
            raise ValueError(mode)
        self.mode = mode
        self.poke()

    def poke(self) -> None:
        """Fuerza reaplicar y despierta el bucle (tras cambiar ajustes)."""
        self._applied.clear()
        self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _send(self, device: dict, api_key: str, desired: tuple) -> None:
        strip = self._strip_factory(device, api_key)
        if desired[0] == "off":
            strip.turn(False)
        else:
            strip.set_color(hex_to_rgb(desired[1]), desired[2])

    def tick(self, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        cfg = self.store.get()

        signals = {"meet_extension": self._extension_connected(now) and self._meet_signal_active}
        detected, reason = self._detect(cfg["apps"], cfg["methods"], signals)
        if detected:
            self._free_since = None
            self.in_meeting, self.reason = True, reason
        elif self.in_meeting:
            if self._free_since is None:
                self._free_since = now
            if now - self._free_since >= cfg["release_delay_seconds"]:
                self.in_meeting, self.reason, self._free_since = False, "", None

        busy = self.in_meeting if self.mode == "auto" else self.mode == "busy"
        if self.mode == "off":
            desired = ("off",)
        elif busy:
            desired = ("color", cfg["busy_color"], cfg["busy_brightness"])
        else:
            desired = ("color", cfg["free_color"], cfg["free_brightness"])

        current_keys = {device_key(d) for d in cfg["devices"]}
        for stale in set(self._applied) - current_keys:
            del self._applied[stale]
        for stale in set(self._errors) - current_keys:
            del self._errors[stale]

        pending = {}
        for device in cfg["devices"]:
            key = device_key(device)
            refresh = REFRESH_LAN_SECONDS if device["type"] == "lan" else REFRESH_CLOUD_SECONDS
            last = self._applied.get(key)
            if last and last[0] == desired and now - last[1] < refresh:
                continue
            pending[self._pool.submit(self._send, device, cfg["govee_api_key"], desired)] = key

        if not pending:
            return
        done, not_done = wait(pending, timeout=SEND_TIMEOUT)
        for future in done:
            key = pending[future]
            error = future.exception()
            if error is None:
                self._applied[key] = (desired, now)
                self._errors.pop(key, None)
            else:
                self._errors[key] = str(error) or error.__class__.__name__
        for future in not_done:
            self._errors[pending[future]] = "La tira no respondió a tiempo"

    def run(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception as exc:  # el bucle nunca debe morir
                self._errors["_loop"] = f"Error inesperado: {exc}"
            else:
                self._errors.pop("_loop", None)
            self._wake.wait(self.store.get()["poll_seconds"])
            self._wake.clear()
