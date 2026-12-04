"""Panel de ajustes local (http://127.0.0.1:<puerto>)."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import govee
from .config import ConfigStore
from .controller import Controller

INDEX = Path(__file__).parent / "static" / "index.html"
MAX_BODY = 16 * 1024


def make_server(store: ConfigStore, controller: Controller, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # silencioso
            pass

        def _json(self, payload, status=200):
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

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

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                body = INDEX.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/api/config":
                self._json(store.public())
            elif self.path == "/api/status":
                self._json(controller.status())
            else:
                self._json({"error": "No encontrado"}, 404)

        def do_POST(self):
            data = self._read_json()
            if data is None:
                return
            if self.path == "/api/config":
                cfg = store.update(data)
                controller.poke()
                self._json(cfg)
            elif self.path == "/api/cloud-devices":
                key = data.get("api_key") if isinstance(data.get("api_key"), str) and data.get("api_key").strip() \
                    else store.api_key()
                try:
                    self._json({"devices": govee.list_cloud_devices(key.strip())})
                except OSError as exc:
                    self._json({"devices": [], "error": str(exc)}, 502)
            elif self.path == "/api/quit":
                self._json({"ok": True})
                controller.stop()
                threading.Thread(target=server.shutdown, daemon=True).start()
            elif self.path == "/api/meet-signal":
                controller.record_meet_signal(data.get("active") is True)
                self._json({"ok": True})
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
    return server
