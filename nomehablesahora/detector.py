"""Detecta si estás en una reunión de Teams, Zoom, Webex o Google Meet.

Métodos (se activan en Ajustes):
  mic        Windows: apps que usan el micrófono ahora mismo (registro de privacidad).
             macOS: CoreAudio indica si el micrófono predeterminado está en uso y se
             comprueba que Teams/Zoom/Webex estén abiertos. Linux: `pactl`.
  camera     Windows: igual que mic pero con la cámara. macOS: CoreMediaIO.
  extension  Extensión de Chrome/Edge que avisa cuando hay una pestaña de Meet con
             código de reunión (funciona con micrófono y cámara apagados).
  tabs       Experimental. Windows: nombres de pestañas con UI Automation (requiere
             `pip install uiautomation`). macOS: URLs de pestañas de Chrome, Edge, Brave
             y Safari con AppleScript (macOS pide permiso de Automatización una vez).
Además, Zoom se detecta siempre por su proceso auxiliar CptHost.
"""
from __future__ import annotations

import re
import subprocess
import sys
import time

try:
    import psutil
except ImportError:  # opcional; sin él se pierde la señal de CptHost
    psutil = None

APP_KEYWORDS = {
    "teams": ("teams",),
    "zoom": ("zoom",),
    "webex": ("webex", "ciscocollabhost", "atmgr"),
}
BROWSER_KEYWORDS = ("chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "chromium")
ZOOM_MEETING_PROCESSES = ("cpthost", "cpthost.exe")
# Pestañas de Meet con código de reunión: "Meet - abc-defg-hij"
MEET_TAB_TITLE = re.compile(r"\bmeet\b.*\b[a-z]{3}-[a-z]{4}-[a-z]{3}\b", re.IGNORECASE)
TABS_SCAN_INTERVAL = 10.0
_tabs_cache = (0.0, False)


def _windows_capability_users(capability: str) -> list[str]:
    """Apps que usan ahora mismo 'microphone' o 'webcam' según el registro de Windows."""
    import winreg

    base = rf"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\{capability}"
    users: list[str] = []
    for suffix in ("", r"\NonPackaged"):
        try:
            root = winreg.OpenKey(winreg.HKEY_CURRENT_USER, base + suffix)
        except OSError:
            continue
        with root:
            index = 0
            while True:
                try:
                    name = winreg.EnumKey(root, index)
                except OSError:
                    break
                index += 1
                if name == "NonPackaged":
                    continue
                try:
                    with winreg.OpenKey(root, name) as sub:
                        start, _ = winreg.QueryValueEx(sub, "LastUsedTimeStart")
                        stop, _ = winreg.QueryValueEx(sub, "LastUsedTimeStop")
                except OSError:
                    continue
                if start > 0 and stop == 0:
                    users.append(name.replace("#", "\\").lower())
    return users


def _windows_window_titles() -> list[str]:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    titles: list[str] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                titles.append(buf.value.lower())
        return True

    user32.EnumWindows(callback, 0)
    return titles


def _windows_browser_tab_names() -> list[str]:
    """Nombres de TODAS las pestañas de Chrome/Edge (no sólo la activa)."""
    try:
        import uiautomation as auto
    except ImportError:
        return []
    names: list[str] = []
    for win in auto.GetRootControl().GetChildren():
        if win.ClassName != "Chrome_WidgetWin_1":  # Chrome, Edge, Brave y otros Chromium
            continue
        for control, _depth in auto.WalkControl(win, includeTop=False, maxDepth=12):
            if control.ControlTypeName == "TabItemControl":
                names.append(control.Name or "")
    return names


def _meet_in_browser_tabs() -> bool:
    """Escaneo con caché: UI Automation es lento, no se ejecuta en cada revisión."""
    global _tabs_cache
    now = time.monotonic()
    if now - _tabs_cache[0] < TABS_SCAN_INTERVAL:
        return _tabs_cache[1]
    try:
        if sys.platform == "darwin":
            found = _mac_meet_in_browser_tabs()
        else:
            found = any(MEET_TAB_TITLE.search(n) for n in _windows_browser_tab_names())
    except Exception:
        found = False
    _tabs_cache = (now, found)
    return found


def _fourcc(code: str) -> int:
    return int.from_bytes(code.encode("ascii"), "big")


def _mac_running_somewhere(framework: str, object_id: int, selector: str) -> bool:
    """Lee la propiedad 'IsRunningSomewhere' ('gone') de un dispositivo CoreAudio/CoreMediaIO."""
    import ctypes

    class Address(ctypes.Structure):
        _fields_ = [("selector", ctypes.c_uint32), ("scope", ctypes.c_uint32), ("element", ctypes.c_uint32)]

    lib = ctypes.CDLL(f"/System/Library/Frameworks/{framework}.framework/{framework}")
    get = getattr(lib, selector)
    get.restype = ctypes.c_int32
    value, size = ctypes.c_uint32(0), ctypes.c_uint32(4)
    addr = Address(_fourcc("gone"), _fourcc("glob"), 0)
    if framework == "CoreAudio":
        get.argtypes = [ctypes.c_uint32, ctypes.POINTER(Address), ctypes.c_uint32, ctypes.c_void_p,
                        ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p]
        status = get(object_id, ctypes.byref(addr), 0, None, ctypes.byref(size), ctypes.byref(value))
    else:  # CoreMediaIO tiene un parámetro más (bytes usados)
        used = ctypes.c_uint32(0)
        get.argtypes = [ctypes.c_uint32, ctypes.POINTER(Address), ctypes.c_uint32, ctypes.c_void_p,
                        ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p]
        status = get(object_id, ctypes.byref(addr), 0, None, 4, ctypes.byref(used), ctypes.byref(value))
    return status == 0 and value.value != 0


def _mac_mic_running() -> bool:
    """True si el micrófono predeterminado está siendo capturado por alguna app."""
    import ctypes

    try:
        lib = ctypes.CDLL("/System/Library/Frameworks/CoreAudio.framework/CoreAudio")

        class Address(ctypes.Structure):
            _fields_ = [("selector", ctypes.c_uint32), ("scope", ctypes.c_uint32), ("element", ctypes.c_uint32)]

        get = lib.AudioObjectGetPropertyData
        get.restype = ctypes.c_int32
        get.argtypes = [ctypes.c_uint32, ctypes.POINTER(Address), ctypes.c_uint32, ctypes.c_void_p,
                        ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p]
        device, size = ctypes.c_uint32(0), ctypes.c_uint32(4)
        addr = Address(_fourcc("dIn "), _fourcc("glob"), 0)  # kAudioHardwarePropertyDefaultInputDevice
        if get(1, ctypes.byref(addr), 0, None, ctypes.byref(size), ctypes.byref(device)) != 0 or not device.value:
            return False
        return _mac_running_somewhere("CoreAudio", device.value, "AudioObjectGetPropertyData")
    except (OSError, AttributeError):
        return False


def _mac_camera_running() -> bool:
    """True si alguna cámara está siendo usada (CoreMediaIO)."""
    import ctypes

    try:
        lib = ctypes.CDLL("/System/Library/Frameworks/CoreMediaIO.framework/CoreMediaIO")

        class Address(ctypes.Structure):
            _fields_ = [("selector", ctypes.c_uint32), ("scope", ctypes.c_uint32), ("element", ctypes.c_uint32)]

        get_size = lib.CMIOObjectGetPropertyDataSize
        get_size.restype = ctypes.c_int32
        get_size.argtypes = [ctypes.c_uint32, ctypes.POINTER(Address), ctypes.c_uint32, ctypes.c_void_p,
                             ctypes.POINTER(ctypes.c_uint32)]
        get = lib.CMIOObjectGetPropertyData
        get.restype = ctypes.c_int32
        get.argtypes = [ctypes.c_uint32, ctypes.POINTER(Address), ctypes.c_uint32, ctypes.c_void_p,
                        ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p]
        addr = Address(_fourcc("dev#"), _fourcc("glob"), 0)  # kCMIOHardwarePropertyDevices
        size = ctypes.c_uint32(0)
        if get_size(1, ctypes.byref(addr), 0, None, ctypes.byref(size)) != 0 or size.value == 0:
            return False
        count = size.value // 4
        devices = (ctypes.c_uint32 * count)()
        used = ctypes.c_uint32(0)
        if get(1, ctypes.byref(addr), 0, None, size.value, ctypes.byref(used), devices) != 0:
            return False
        return any(_mac_running_somewhere("CoreMediaIO", d, "CMIOObjectGetPropertyData") for d in devices)
    except (OSError, AttributeError):
        return False


def _mac_app_processes() -> list[str]:
    """Nombres (en minúsculas) de procesos abiertos de Teams, Zoom y Webex."""
    if psutil is None:
        return []
    keywords = tuple(k for words in APP_KEYWORDS.values() for k in words)
    names = []
    for proc in psutil.process_iter(["name"]):
        name = (proc.info.get("name") or "").lower()
        if any(k in name for k in keywords):
            names.append(name)
    return names


MAC_BROWSERS = ("Google Chrome", "Microsoft Edge", "Brave Browser", "Safari")
MEET_URL = re.compile(r"meet\.google\.com/[a-z]{3}-[a-z]{4}-[a-z]{3}", re.IGNORECASE)


def _mac_meet_in_browser_tabs() -> bool:
    """Busca pestañas de Meet con AppleScript, sólo en navegadores ya abiertos."""
    if psutil is None:
        return False
    running = {(p.info.get("name") or "") for p in psutil.process_iter(["name"])}
    for app in MAC_BROWSERS:
        if app not in running:  # `tell application` abriría el navegador si estuviera cerrado
            continue
        script = f'tell application "{app}" to get URL of every tab of every window'
        try:
            out = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        if MEET_URL.search(out):
            return True
    return False


def _linux_mic_users() -> list[str]:
    try:
        out = subprocess.run(["pactl", "list", "source-outputs"], capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    users = []
    for line in out.splitlines():
        line = line.strip()
        if line.startswith(("application.name", "application.process.binary")):
            users.append(line.split("=", 1)[-1].strip().strip('"').lower())
    return users


def _zoom_in_meeting() -> bool:
    if psutil is None:
        return False
    for proc in psutil.process_iter(["name"]):
        if (proc.info.get("name") or "").lower() in ZOOM_MEETING_PROCESSES:
            return True
    return False


def _match(users: list[str], keywords: tuple[str, ...]) -> bool:
    return any(k in u for u in users for k in keywords)


def _active_devices(methods: dict) -> list[str]:
    users: list[str] = []
    if sys.platform == "win32":
        if methods.get("mic"):
            users += _windows_capability_users("microphone")
        if methods.get("camera"):
            users += _windows_capability_users("webcam")
    elif sys.platform == "darwin":
        in_use = (methods.get("mic") and _mac_mic_running()) or (methods.get("camera") and _mac_camera_running())
        if in_use:
            users += _mac_app_processes()
    elif sys.platform.startswith("linux") and methods.get("mic"):
        users += _linux_mic_users()
    return users


def detect(apps: dict, methods: dict, signals: dict | None = None) -> tuple[bool, str]:
    """Devuelve (en_reunion, motivo). `signals["meet_extension"]` lo aporta el servidor web."""
    signals = signals or {}

    if apps.get("zoom") and _zoom_in_meeting():
        return True, "Zoom"

    users = _active_devices(methods)
    for app, keywords in APP_KEYWORDS.items():
        if apps.get(app) and _match(users, keywords):
            return True, app.capitalize()

    if apps.get("meet"):
        if methods.get("extension") and signals.get("meet_extension"):
            return True, "Google Meet (extensión)"
        if methods.get("tabs") and sys.platform in ("win32", "darwin") and _meet_in_browser_tabs():
            return True, "Google Meet (pestañas)"
        if sys.platform == "win32" and _match(users, BROWSER_KEYWORDS):
            if any(MEET_TAB_TITLE.search(t) or "meet.google" in t for t in _windows_window_titles()):
                return True, "Google Meet (dispositivo en uso)"
        elif sys.platform.startswith("linux") and _match(users, BROWSER_KEYWORDS):
            return True, "Navegador (Meet)"
    return False, ""
