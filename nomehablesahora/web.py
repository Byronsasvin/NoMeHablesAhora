"""Panel de ajustes local (http://127.0.0.1:<puerto>).

Defensas, de fuera hacia dentro:
  * Sólo escucha en 127.0.0.1.
  * Host: se rechaza cualquier Host que no sea 127.0.0.1/localhost con el puerto real.
    Esto frena el "DNS rebinding", donde una web ajena resuelve su dominio a 127.0.0.1
    para que el navegador la trate como "mismo origen" que el panel.
  * Origin: si la petición trae Origin, debe ser el propio panel. La extensión de Meet
    (chrome-extension://...) sólo puede usar /api/meet-signal.
  * Content-Type: application/json obligatorio en POST (obliga a preflight CORS).
  * Cabeceras: CSP con nonce por respuesta, sin framing, sin sniffing, sin referrer.
"""
from __future__ import annotations

import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import govee
from .config import ConfigStore
from .controller import Controller

INDEX = Path(__file__).parent / "static" / "index.html"
MAX_BODY = 16 * 1024
EXTENSION_ENDPOINT = "/api/meet-signal"
EXTENSION_ORIGINS = ("chrome-extension://", "moz-extension://")

BASE_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cache-Control": "no-store",
}


def page_csp(nonce: str) -> str:
    return (
        "default-src 'none'; "
        f"script-src 'nonce-{nonce}'; "
        f"style-src 'nonce-{nonce}'; style-src-attr 'unsafe-inline'; "
        "connect-src 'self'; img-src 'self' data:; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    )


def make_server(store: ConfigStore, controller: Controller, port: int) -> ThreadingHTTPServer:
    allowed_hosts: set[str] = set()  # se completa con el puerto real tras crear el servidor

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # silencioso
            pass

        # ----- respuestas -----------------------------------------------------
        def _send(self, status: int, body: bytes, content_type: str, csp: str = "default-src 'none'; frame-ancestors 'none'"):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            for name, value in BASE_HEADERS.items():
                self.send_header(name, value)
            self.send_header("Content-Security-Policy", csp)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, payload, status=200):
            self._send(status, json.dumps(payload).encode(), "application/json; charset=utf-8")

        # ----- comprobaciones de origen --------------------------------------
        def _allowed(self) -> bool:
            if self.headers.get("Host", "").lower() not in allowed_hosts:
                return False
            origin = self.headers.get("Origin")
            if origin is None:
                return True
            if origin.lower() in {f"http://{h}" for h in allowed_hosts}:
                return True
            return self.path == EXTENSION_ENDPOINT and origin.startswith(EXTENSION_ORIGINS)

        def _read_json(self):
            # Exigir JSON evita que otra web abierta en tu navegador cambie tus ajustes
            # con un formulario cruzado (un POST JSON obliga a preflight CORS, que no damos).
            if not self.headers.get("Content-Type", "").startswith("application/json"):
                self._json({"error": "Content-Type debe ser application/json"}, 415)
                return None
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = 0
            if length > MAX_BODY:
                self._json({"error": "Cuerpo demasiado grande"}, 413)
                return None
            try:
                data = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                self._json({"error": "JSON inválido"}, 400)
                return None
            if not isinstance(data, dict):
                self._json({"error": "Se esperaba un objeto JSON"}, 400)
                return None
            return data

        # ----- rutas ------------------------------------------------------------
        def do_GET(self):
            if not self._allowed():
                return self._json({"error": "Solicitud no permitida"}, 403)
            if self.path in ("/", "/index.html"):
                nonce = secrets.token_urlsafe(16)
                body = INDEX.read_bytes().replace(b"{{NONCE}}", nonce.encode())
                self._send(200, body, "text/html; charset=utf-8", csp=page_csp(nonce))
            elif self.path == "/api/config":
                self._json(store.public())
            elif self.path == "/api/status":
                self._json(controller.status())
            else:
                self._json({"error": "No encontrado"}, 404)

        def do_POST(self):
            if not self._allowed():
                return self._json({"error": "Solicitud no permitida"}, 403)
            data = self._read_json()
            if data is None:
                return
            if self.path == "/api/config":
                cfg = store.update(data)
                controller.poke()
                self._json(cfg)
            elif self.path == "/api/cloud-devices":
                supplied = data.get("api_key")
                key = supplied.strip() if isinstance(supplied, str) and supplied.strip() else store.api_key()
                try:
                    self._json({"devices": govee.list_cloud_devices(key)})
                except OSError as exc:
                    self._json({"devices": [], "error": str(exc)}, 502)
            elif self.path == EXTENSION_ENDPOINT:
                controller.record_meet_signal(data.get("active") is True)
                self._json({"ok": True})
            elif self.path == "/api/quit":
                self._json({"ok": True})
                controller.stop()
                threading.Thread(target=server.shutdown, daemon=True).start()
            elif self.path == "/api/mode":
                try:
                    controller.set_mode(data.get("mode"))
                except ValueError:
                    return self._json({"error": "Modo inválido"}, 400)
                self._json(controller.status())
            elif self.path == "/api/discover":
                try:
                    self._json({"devices": govee.discover()})
                except OSError as exc:
                    self._json({"devices": [], "error": str(exc)})
            else:
                self._json({"error": "No encontrado"}, 404)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    real_port = server.server_address[1]
    allowed_hosts.update({f"127.0.0.1:{real_port}", f"localhost:{real_port}"})
    return server
