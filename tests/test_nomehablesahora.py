import http.client
import http.server
import json
import os
import sys
import socket
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from nomehablesahora import detector, govee, secrets_store
from nomehablesahora.config import ConfigStore, sanitize
from nomehablesahora.controller import SIGNAL_TTL, Controller
from nomehablesahora.web import make_server, page_csp

os.environ["NOMEHABLESAHORA_NO_KEYRING"] = "1"

ALL_APPS = {"teams": True, "zoom": True, "webex": True, "meet": True}
ALL_METHODS = {"mic": True, "camera": True, "extension": True, "tabs": False}


class FakeStrip:
    """Receptor UDP local que hace de tira Govee (puerto 4003)."""

    def __init__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 4003))
        self.sock.settimeout(0.3)

    def messages(self):
        out = []
        try:
            while True:
                out.append(json.loads(self.sock.recvfrom(4096)[0])["msg"])
        except socket.timeout:
            return out

    def colors(self):
        return [m["data"]["color"] for m in self.messages() if m["cmd"] == "colorwc"]

    def close(self):
        self.sock.close()


class ConfigTests(unittest.TestCase):
    def test_invalid_values_fall_back_to_defaults(self):
        cfg = sanitize({"busy_color": "rojo", "free_color": "#abcdef", "busy_brightness": 500,
                        "devices": [{"type": "lan", "ip": "no-es-ip"}], "methods": {"tabs": "si", "mic": False}})
        self.assertEqual(cfg["busy_color"], "#FF0000")
        self.assertEqual(cfg["free_color"], "#ABCDEF")
        self.assertEqual(cfg["busy_brightness"], 100)
        self.assertEqual(cfg["devices"], [])
        self.assertFalse(cfg["methods"]["tabs"])
        self.assertFalse(cfg["methods"]["mic"])

    def test_update_persists_and_merges_groups(self):
        path = Path(tempfile.mkdtemp()) / "c.json"
        store = ConfigStore(path)
        store.update({"busy_color": "#0000ff", "apps": {"zoom": False}})
        again = ConfigStore(path).get()
        self.assertEqual(again["busy_color"], "#0000FF")
        self.assertFalse(again["apps"]["zoom"])
        self.assertTrue(again["apps"]["teams"])


class MultiDeviceConfigTests(unittest.TestCase):
    def test_more_than_three_devices_lan_and_cloud(self):
        devices = [{"type": "lan", "ip": f"192.168.1.{i}"} for i in range(10, 16)]
        devices += [{"type": "cloud", "sku": "H618A", "device": f"AA:BB:CC:DD:EE:FF:00:{i:02d}"} for i in range(4)]
        cfg = sanitize({"devices": devices})
        self.assertEqual(len(cfg["devices"]), 10)
        self.assertEqual([d["type"] for d in cfg["devices"]].count("cloud"), 4)
        self.assertEqual(cfg["devices"][0]["name"], "Tira 1")

    def test_duplicates_and_invalid_entries_are_dropped(self):
        cfg = sanitize({"devices": [
            {"type": "lan", "ip": "10.0.0.5"}, {"type": "lan", "ip": "10.0.0.5", "name": "otra"},
            {"type": "cloud", "sku": "", "device": "AA:BB"}, {"type": "otro"}, "texto", None]})
        self.assertEqual(len(cfg["devices"]), 1)

    def test_old_single_ip_config_is_migrated(self):
        cfg = sanitize({"device_ip": "192.168.1.50"})
        self.assertEqual(cfg["devices"], [{"name": "Tira 1", "type": "lan", "ip": "192.168.1.50"}])

    def test_api_key_is_stored_but_never_public(self):
        store = ConfigStore(Path(tempfile.mkdtemp()) / "c.json")
        public = store.update({"govee_api_key": "abcd1234-efgh-5678"})
        self.assertTrue(public["has_api_key"])
        self.assertNotIn("govee_api_key", public)
        self.assertNotIn("abcd1234", json.dumps(store.public()))
        self.assertEqual(store.api_key(), "abcd1234-efgh-5678")
        store.update({"busy_color": "#111111"})  # guardar otra cosa no borra la clave
        self.assertEqual(store.api_key(), "abcd1234-efgh-5678")
        store.update({"clear_api_key": True})
        self.assertEqual(store.api_key(), "")

    @unittest.skipIf(os.name == "nt", "permisos POSIX")
    def test_config_file_is_private(self):
        path = Path(tempfile.mkdtemp()) / "c.json"
        ConfigStore(path).update({"govee_api_key": "abcd1234-efgh-5678"})
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)


class FakeCloud(http.server.BaseHTTPRequestHandler):
    """Imita la API en la nube de Govee y guarda las peticiones recibidas."""
    calls: list = []

    def log_message(self, *a):
        pass

    def _reply(self, status, payload):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get("Govee-API-Key") != "clave-valida-123":
            return self._reply(401, {"message": "bad key"})
        self._reply(200, {"code": 200, "data": [
            {"sku": "H618A", "device": "AA:BB:CC:DD:EE:FF:00:01", "deviceName": "Pared"},
            {"sku": "H6199", "device": "AA:BB:CC:DD:EE:FF:00:02", "deviceName": "Techo"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeCloud.calls.append((self.headers.get("Govee-API-Key"), body["payload"]))
        self._reply(200, {"code": 200, "msg": "success"})


class CloudTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeCloud)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.patch = mock.patch.object(govee, "CLOUD_BASE", f"http://127.0.0.1:{cls.srv.server_address[1]}")
        cls.patch.start()

    @classmethod
    def tearDownClass(cls):
        cls.patch.stop()
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        FakeCloud.calls.clear()

    def test_list_devices(self):
        devices = govee.list_cloud_devices("clave-valida-123")
        self.assertEqual([d["name"] for d in devices], ["Pared", "Techo"])
        self.assertEqual(devices[0]["sku"], "H618A")

    def test_bad_key_and_missing_key_give_clear_errors(self):
        with self.assertRaisesRegex(govee.CloudError, "API key inválida"):
            govee.list_cloud_devices("clave-mala-12345")
        with self.assertRaisesRegex(govee.CloudError, "Falta la API key"):
            govee.list_cloud_devices("")

    def test_set_color_sends_power_brightness_and_rgb_integer(self):
        govee.GoveeCloudStrip("clave-valida-123", "H618A", "AA:BB:CC:DD:EE:FF:00:01").set_color((255, 0, 0), 80)
        caps = [c[1]["capability"] for c in FakeCloud.calls]
        self.assertEqual([c["instance"] for c in caps], ["powerSwitch", "brightness", "colorRgb"])
        self.assertEqual([c["value"] for c in caps], [1, 80, 0xFF0000])
        self.assertTrue(all(c[0] == "clave-valida-123" for c in FakeCloud.calls))
        self.assertEqual(FakeCloud.calls[0][1]["sku"], "H618A")


class MultiStripControllerTests(unittest.TestCase):
    def test_all_strips_get_color_and_a_failing_strip_does_not_block_others(self):
        sent = []

        class Strip:
            def __init__(self, device):
                self.device = device

            def set_color(self, rgb, brightness):
                if self.device["name"] == "Rota":
                    raise OSError("sin red")
                sent.append((self.device["name"], rgb, brightness))

        store = ConfigStore(Path(tempfile.mkdtemp()) / "c.json")
        store.update({"govee_api_key": "clave-valida-123", "devices": [
            {"name": "A", "type": "lan", "ip": "10.0.0.1"}, {"name": "B", "type": "lan", "ip": "10.0.0.2"},
            {"name": "Rota", "type": "lan", "ip": "10.0.0.3"},
            {"name": "C", "type": "cloud", "sku": "H618A", "device": "AA:BB:CC:DD:EE:FF:00:01"},
            {"name": "D", "type": "cloud", "sku": "H618A", "device": "AA:BB:CC:DD:EE:FF:00:02"}]})
        busy = {"on": True}
        c = Controller(store, detect=lambda a, m, s: (busy["on"], "Zoom"),
                       strip_factory=lambda device, key: Strip(device))
        c.tick(0)
        self.assertEqual(sorted(n for n, *_ in sent), ["A", "B", "C", "D"])
        self.assertTrue(all(rgb == (255, 0, 0) for _, rgb, _ in sent))
        status = c.status()
        self.assertEqual([d["ok"] for d in status["devices"]], [True, True, False, True, True])
        self.assertIn("sin red", status["devices"][2]["error"])

        sent.clear()
        c.tick(10)  # sin cambios: nada se reenvía salvo la tira rota que se reintenta
        self.assertEqual(sent, [])

    def test_cloud_refresh_is_slower_than_lan(self):
        from nomehablesahora.controller import REFRESH_CLOUD_SECONDS, REFRESH_LAN_SECONDS
        self.assertGreater(REFRESH_CLOUD_SECONDS, REFRESH_LAN_SECONDS)
        sent = []

        class Strip:
            def __init__(self, device):
                self.name = device["name"]

            def set_color(self, rgb, brightness):
                sent.append(self.name)

        store = ConfigStore(Path(tempfile.mkdtemp()) / "c.json")
        store.update({"govee_api_key": "clave-valida-123", "devices": [
            {"name": "lan", "type": "lan", "ip": "10.0.0.1"},
            {"name": "nube", "type": "cloud", "sku": "H618A", "device": "AA:BB:CC:DD:EE:FF:00:01"}]})
        c = Controller(store, detect=lambda a, m, s: (False, ""), strip_factory=lambda d, k: Strip(d))
        c.tick(0)
        sent.clear()
        c.tick(REFRESH_LAN_SECONDS + 1)
        self.assertEqual(sent, ["lan"])
        sent.clear()
        c.tick(REFRESH_CLOUD_SECONDS + 1)
        self.assertEqual(sorted(sent), ["lan", "nube"])


class FakeSecrets:
    """Llavero simulado."""

    def __init__(self, available=True):
        self.available, self.value = available, ""

    def get(self):
        return self.value if self.available else ""

    def set(self, value):
        if not self.available:
            return False
        self.value = value
        return True

    def delete(self):
        self.value = ""


class ConfigSecurityTests(unittest.TestCase):
    def test_only_local_network_ips_are_accepted_for_lan(self):
        good = ["192.168.1.5", "10.0.0.1", "172.16.0.2", "169.254.1.1", "127.0.0.1"]
        bad = ["8.8.8.8", "1.1.1.1", "0.0.0.0", "224.0.0.1", "255.255.255.255"]
        cfg = sanitize({"devices": [{"type": "lan", "ip": ip} for ip in good + bad]})
        self.assertEqual([d["ip"] for d in cfg["devices"]], good)

    def test_atomic_write_leaves_no_temp_file_and_valid_json(self):
        path = Path(tempfile.mkdtemp()) / "c.json"
        ConfigStore(path).update({"busy_color": "#123456"})
        self.assertEqual(json.loads(path.read_text())["busy_color"], "#123456")
        self.assertEqual([p.name for p in path.parent.iterdir()], ["c.json"])

    def test_api_key_goes_to_keychain_not_to_file(self):
        path, fake = Path(tempfile.mkdtemp()) / "c.json", FakeSecrets()
        ConfigStore(path, secrets=fake).update({"govee_api_key": "abcd1234-efgh-5678"})
        self.assertEqual(fake.value, "abcd1234-efgh-5678")
        self.assertNotIn("abcd1234", path.read_text())
        self.assertEqual(ConfigStore(path, secrets=fake).api_key(), "abcd1234-efgh-5678")

    def test_falls_back_to_file_when_keychain_unavailable(self):
        path, fake = Path(tempfile.mkdtemp()) / "c.json", FakeSecrets(available=False)
        ConfigStore(path, secrets=fake).update({"govee_api_key": "abcd1234-efgh-5678"})
        self.assertIn("abcd1234-efgh-5678", path.read_text())
        self.assertEqual(ConfigStore(path, secrets=fake).api_key(), "abcd1234-efgh-5678")

    def test_old_plaintext_key_is_migrated_to_keychain(self):
        path, fake = Path(tempfile.mkdtemp()) / "c.json", FakeSecrets()
        path.write_text(json.dumps({"govee_api_key": "abcd1234-efgh-5678"}))
        store = ConfigStore(path, secrets=fake)
        self.assertEqual(store.api_key(), "abcd1234-efgh-5678")
        self.assertEqual(fake.value, "abcd1234-efgh-5678")
        self.assertNotIn("abcd1234", path.read_text())

    def test_clearing_key_removes_it_from_keychain(self):
        path, fake = Path(tempfile.mkdtemp()) / "c.json", FakeSecrets()
        store = ConfigStore(path, secrets=fake)
        store.update({"govee_api_key": "abcd1234-efgh-5678"})
        store.update({"clear_api_key": True})
        self.assertEqual((fake.value, store.api_key()), ("", ""))
        self.assertEqual(ConfigStore(path, secrets=fake).api_key(), "")

    def test_keychain_disabled_by_environment(self):
        self.assertEqual(secrets_store.get(), "")
        self.assertFalse(secrets_store.set("abcd1234-efgh-5678"))


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.strip = FakeStrip()
        self.store = ConfigStore(Path(tempfile.mkdtemp()) / "c.json")
        self.store.update({"devices": [{"type": "lan", "ip": "127.0.0.1", "name": "Escritorio"}],
                           "release_delay_seconds": 5,
                           "busy_color": "#0000FF", "free_color": "#FFFF00"})
        self.detected = False
        self.seen_signals = None

        def fake_detect(apps, methods, signals):
            self.seen_signals = signals
            return self.detected, "Zoom" if self.detected else ""

        self.c = Controller(self.store, detect=fake_detect)

    def tearDown(self):
        self.strip.close()

    def test_free_busy_and_delayed_release_with_custom_colors(self):
        self.c.tick(0)
        self.assertEqual(self.strip.colors(), [{"r": 255, "g": 255, "b": 0}])
        self.detected = True
        self.c.tick(2)
        self.assertEqual(self.strip.colors(), [{"r": 0, "g": 0, "b": 255}])
        self.detected = False
        self.c.tick(4)
        self.assertEqual(self.strip.messages(), [])  # aún dentro de la espera
        self.c.tick(10)
        self.assertEqual(self.strip.colors(), [{"r": 255, "g": 255, "b": 0}])

    def test_no_resend_until_refresh_interval(self):
        self.c.tick(0)
        self.strip.messages()
        self.c.tick(5)
        self.assertEqual(self.strip.messages(), [])
        self.c.tick(31)
        self.assertEqual(len(self.strip.colors()), 1)

    def test_manual_modes(self):
        self.c.set_mode("busy")
        self.c.tick(0)
        self.assertEqual(self.strip.colors(), [{"r": 0, "g": 0, "b": 255}])
        self.c.set_mode("off")
        self.c.tick(1)
        self.assertIn({"cmd": "turn", "data": {"value": 0}}, self.strip.messages())
        with self.assertRaises(ValueError):
            self.c.set_mode("morado")

    def test_missing_ip_reports_error_and_sends_nothing(self):
        self.store.update({"devices": []})
        self.c.tick(0)
        self.assertIn("Agrega", self.c.status()["error"])
        self.assertEqual(self.strip.messages(), [])

    def test_extension_signal_flows_to_detector_and_expires(self):
        with mock.patch("nomehablesahora.controller.time.monotonic", return_value=100.0):
            self.c.record_meet_signal(True)
            self.c.tick(100.0)
            self.assertTrue(self.seen_signals["meet_extension"])
            self.assertTrue(self.c.status()["extension_connected"])
        with mock.patch("nomehablesahora.controller.time.monotonic", return_value=100.0 + SIGNAL_TTL + 1):
            self.c.tick(100.0 + SIGNAL_TTL + 1)
            self.assertFalse(self.seen_signals["meet_extension"])
            self.assertFalse(self.c.status()["extension_connected"])

    def test_extension_reporting_inactive(self):
        self.c.record_meet_signal(False)
        self.c.tick(self.c._meet_signal_at)
        self.assertFalse(self.seen_signals["meet_extension"])


class DetectorTests(unittest.TestCase):
    def run_detect(self, users=(), titles=(), methods=None, signals=None, tabs=False, zoom=False, apps=None):
        methods = methods or ALL_METHODS
        with mock.patch.object(detector, "_active_devices", return_value=list(users)), \
             mock.patch.object(detector, "_windows_window_titles", return_value=list(titles)), \
             mock.patch.object(detector, "_meet_in_browser_tabs", return_value=tabs), \
             mock.patch.object(detector, "_zoom_in_meeting", return_value=zoom), \
             mock.patch.object(detector.sys, "platform", "win32"):
            return detector.detect(apps or ALL_APPS, methods, signals)

    def test_idle(self):
        self.assertEqual(self.run_detect(), (False, ""))

    def test_zoom_process(self):
        self.assertEqual(self.run_detect(zoom=True), (True, "Zoom"))

    def test_native_apps_by_device_use(self):
        self.assertEqual(self.run_detect(users=["c:\\...\\ms-teams.exe"]), (True, "Teams"))
        self.assertEqual(self.run_detect(users=["cisco.webex_x"]), (True, "Webex"))

    def test_disabled_app_is_ignored(self):
        apps = dict(ALL_APPS, teams=False)
        self.assertEqual(self.run_detect(users=["ms-teams.exe"], apps=apps), (False, ""))

    def test_meet_by_extension_without_mic_or_camera(self):
        self.assertEqual(self.run_detect(signals={"meet_extension": True}),
                         (True, "Google Meet (extensión)"))

    def test_extension_ignored_when_method_off(self):
        methods = dict(ALL_METHODS, extension=False)
        self.assertEqual(self.run_detect(signals={"meet_extension": True}, methods=methods), (False, ""))

    def test_meet_by_browser_tabs(self):
        methods = dict(ALL_METHODS, tabs=True)
        self.assertEqual(self.run_detect(tabs=True, methods=methods), (True, "Google Meet (pestañas)"))
        self.assertEqual(self.run_detect(tabs=True), (False, ""))  # método desactivado

    def test_meet_by_device_needs_meet_window_title(self):
        self.assertEqual(self.run_detect(users=["chrome"], titles=["youtube - google chrome"]), (False, ""))
        self.assertEqual(self.run_detect(users=["chrome"], titles=["meet - abc-defg-hij - google chrome"]),
                         (True, "Google Meet (dispositivo en uso)"))

    def test_meet_tab_title_regex(self):
        self.assertTrue(detector.MEET_TAB_TITLE.search("Meet - abc-defg-hij"))
        self.assertTrue(detector.MEET_TAB_TITLE.search("Meet – abc-defg-hij - Cámara en uso"))
        self.assertFalse(detector.MEET_TAB_TITLE.search("Google Meet"))
        self.assertFalse(detector.MEET_TAB_TITLE.search("Videollamadas - Google Meet"))


class MacDetectorTests(unittest.TestCase):
    """macOS simulado: las llamadas a CoreAudio/CoreMediaIO/AppleScript se sustituyen."""

    def run_mac(self, mic=False, cam=False, procs=(), tabs=False, methods=None, signals=None):
        with mock.patch.object(detector, "_mac_mic_running", return_value=mic), \
             mock.patch.object(detector, "_mac_camera_running", return_value=cam), \
             mock.patch.object(detector, "_mac_app_processes", return_value=list(procs)), \
             mock.patch.object(detector, "_mac_meet_in_browser_tabs", return_value=tabs), \
             mock.patch.object(detector, "_zoom_in_meeting", return_value=False), \
             mock.patch.object(detector, "_tabs_cache", (0.0, False)), \
             mock.patch.object(detector.sys, "platform", "darwin"):
            return detector.detect(ALL_APPS, methods or ALL_METHODS, signals)

    def test_idle(self):
        self.assertEqual(self.run_mac(procs=["msteams"]), (False, ""))  # Teams abierto pero sin mic ni cámara

    def test_teams_with_mic_running(self):
        self.assertEqual(self.run_mac(mic=True, procs=["msteams"]), (True, "Teams"))

    def test_webex_with_camera_running(self):
        self.assertEqual(self.run_mac(cam=True, procs=["webex"]), (True, "Webex"))

    def test_zoom_with_mic_running(self):
        self.assertEqual(self.run_mac(mic=True, procs=["zoom.us"]), (True, "Zoom"))

    def test_mic_running_without_meeting_app_is_not_a_meeting(self):
        self.assertEqual(self.run_mac(mic=True, procs=[]), (False, ""))

    def test_camera_method_off(self):
        methods = dict(ALL_METHODS, camera=False)
        self.assertEqual(self.run_mac(cam=True, procs=["msteams"], methods=methods), (False, ""))

    def test_meet_via_applescript_tabs(self):
        methods = dict(ALL_METHODS, tabs=True)
        self.assertEqual(self.run_mac(tabs=True, methods=methods), (True, "Google Meet (pestañas)"))
        self.assertEqual(self.run_mac(tabs=True), (False, ""))  # método desactivado

    def test_meet_via_extension(self):
        self.assertEqual(self.run_mac(signals={"meet_extension": True}), (True, "Google Meet (extensión)"))

    def test_browser_alone_never_counts_as_meet_on_mac(self):
        self.assertEqual(self.run_mac(mic=True, procs=["google chrome"]), (False, ""))

    @unittest.skipIf(sys.platform == "darwin", "en un Mac real estas llamadas sí existen")
    def test_native_calls_fail_safe_off_mac(self):
        # En Linux/Windows los frameworks de Apple no existen: debe devolver False sin lanzar error
        self.assertFalse(detector._mac_mic_running())
        self.assertFalse(detector._mac_camera_running())

    def test_meet_url_regex(self):
        self.assertTrue(detector.MEET_URL.search('{"https://meet.google.com/abc-defg-hij?authuser=0"}'))
        self.assertFalse(detector.MEET_URL.search("https://meet.google.com/landing"))


class WebSecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store = ConfigStore(Path(tempfile.mkdtemp()) / "c.json")
        cls.ctrl = Controller(cls.store, detect=lambda a, m, s: (False, ""))
        cls.srv = make_server(cls.store, cls.ctrl, 0)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def call(self, method, path, host=None, origin=None, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {"Host": host or f"127.0.0.1:{self.port}"}
        if origin:
            headers["Origin"] = origin
        if body is not None:
            headers["Content-Type"] = "application/json"
        conn.request(method, path, json.dumps(body) if body is not None else None, headers)
        response = conn.getresponse()
        data = response.read()
        result = (response.status, data, dict(response.getheaders()))
        conn.close()
        return result

    # --- DNS rebinding: Host falso ---
    def test_foreign_host_is_rejected_on_get_and_post(self):
        for host in ("evil.example.com", f"evil.example.com:{self.port}", "127.0.0.1", "127.0.0.1:1", ""):
            self.assertEqual(self.call("GET", "/", host=host or "x")[0], 403, host)
            self.assertEqual(self.call("GET", "/api/config", host=host or "x")[0], 403, host)
            self.assertEqual(self.call("POST", "/api/config", host=host or "x", body={"busy_color": "#010101"})[0], 403, host)
        self.assertNotEqual(self.store.get()["busy_color"], "#010101")

    def test_rebinding_cannot_quit_the_program(self):
        status, _, _ = self.call("POST", "/api/quit", host="evil.example.com", body={})
        self.assertEqual(status, 403)
        self.assertFalse(self.ctrl._stop.is_set())

    def test_localhost_and_loopback_hosts_are_accepted(self):
        self.assertEqual(self.call("GET", "/api/status", host=f"localhost:{self.port}")[0], 200)
        self.assertEqual(self.call("GET", "/api/status", host=f"127.0.0.1:{self.port}")[0], 200)

    # --- Origin ---
    def test_foreign_origin_is_rejected(self):
        self.assertEqual(self.call("POST", "/api/config", origin="https://evil.example.com", body={})[0], 403)
        self.assertEqual(self.call("GET", "/api/config", origin="null")[0], 403)

    def test_own_origin_and_missing_origin_are_accepted(self):
        own = f"http://127.0.0.1:{self.port}"
        self.assertEqual(self.call("POST", "/api/config", origin=own, body={})[0], 200)
        self.assertEqual(self.call("POST", "/api/config", body={})[0], 200)

    def test_extension_origin_only_works_on_meet_signal(self):
        ext = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"
        self.assertEqual(self.call("POST", "/api/meet-signal", origin=ext, body={"active": True})[0], 200)
        self.assertEqual(self.call("POST", "/api/config", origin=ext, body={})[0], 403)
        self.assertEqual(self.call("POST", "/api/quit", origin=ext, body={})[0], 403)
        self.assertEqual(self.call("GET", "/api/config", origin=ext)[0], 403)

    # --- cabeceras ---
    def test_security_headers_on_page_and_json(self):
        for path in ("/", "/api/config", "/api/status", "/nada"):
            _, _, h = self.call("GET", path)
            self.assertEqual(h.get("X-Frame-Options"), "DENY", path)
            self.assertEqual(h.get("X-Content-Type-Options"), "nosniff", path)
            self.assertEqual(h.get("Referrer-Policy"), "no-referrer", path)
            self.assertIn("frame-ancestors 'none'", h.get("Content-Security-Policy", ""), path)

    def test_csp_nonce_is_fresh_and_matches_inline_tags(self):
        nonces = []
        for _ in range(2):
            status, body, headers = self.call("GET", "/")
            html = body.decode()
            csp = headers["Content-Security-Policy"]
            nonce = csp.split("script-src 'nonce-")[1].split("'")[0]
            nonces.append(nonce)
            self.assertEqual(status, 200)
            self.assertNotIn("{{NONCE}}", html)
            self.assertIn(f'<script nonce="{nonce}">', html)
            self.assertIn(f'<style nonce="{nonce}">', html)
            self.assertNotIn("unsafe-inline", csp.split("script-src")[1].split(";")[0])
            self.assertNotIn("unsafe-eval", csp)
        self.assertNotEqual(nonces[0], nonces[1])

    def test_page_has_no_inline_event_handlers(self):
        _, body, _ = self.call("GET", "/")
        import re
        self.assertEqual(re.findall(r"\son[a-z]+\s*=", body.decode()), [])

    def test_page_csp_helper(self):
        self.assertIn("'nonce-abc'", page_csp("abc"))


class WebQuitTests(unittest.TestCase):
    def test_quit_stops_server_and_controller(self):
        store = ConfigStore(Path(tempfile.mkdtemp()) / "c.json")
        ctrl = Controller(store, detect=lambda a, m, s: (False, ""))
        srv = make_server(store, ctrl, 0)
        thread = threading.Thread(target=srv.serve_forever)
        thread.start()
        port = srv.server_address[1]
        r = urllib.request.Request(f"http://127.0.0.1:{port}/api/quit", data=b"{}",
                                   headers={"Content-Type": "application/json"})
        self.assertEqual(urllib.request.urlopen(r).status, 200)
        thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        self.assertTrue(ctrl._stop.is_set())
        srv.server_close()


class WebTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store = ConfigStore(Path(tempfile.mkdtemp()) / "c.json")
        cls.ctrl = Controller(cls.store, detect=lambda a, m, s: (False, ""))
        cls.srv = make_server(cls.store, cls.ctrl, 0)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def req(self, path, body=None, ct="application/json"):
        headers = {"Content-Type": ct} if body is not None else {}
        data = None if body is None else json.dumps(body).encode()
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, headers=headers)
        try:
            with urllib.request.urlopen(r) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_index_has_settings_controls(self):
        status, body = self.req("/")
        html = body.decode()
        self.assertEqual(status, 200)
        for element in ("busy_color", "free_color", "m_mic", "m_camera", "m_extension", "m_tabs"):
            self.assertIn(f'id="{element}"', html)

    def test_config_roundtrip_and_validation(self):
        status, body = self.req("/api/config", {"busy_color": "#123456", "busy_brightness": 999,
                                                 "methods": {"tabs": True}})
        cfg = json.loads(body)
        self.assertEqual(status, 200)
        self.assertEqual(cfg["busy_color"], "#123456")
        self.assertEqual(cfg["busy_brightness"], 100)
        self.assertTrue(cfg["methods"]["tabs"])
        self.assertEqual(json.loads(self.req("/api/config")[1])["busy_color"], "#123456")

    def test_rejects_non_json_content_type(self):
        self.assertEqual(self.req("/api/config", {}, "text/plain")[0], 415)

    def test_meet_signal_endpoint_marks_extension_connected(self):
        self.assertEqual(self.req("/api/meet-signal", {"active": True})[0], 200)
        status = json.loads(self.req("/api/status")[1])
        self.assertTrue(status["extension_connected"])

    def test_api_key_never_returned_to_browser(self):
        self.req("/api/config", {"govee_api_key": "secreto-abc-12345"})
        for path in ("/api/config",):
            body = self.req(path)[1].decode()
            self.assertNotIn("secreto-abc", body)
            self.assertTrue(json.loads(body)["has_api_key"])
        _, posted = self.req("/api/config", {"busy_color": "#222222"})
        self.assertNotIn("secreto-abc", posted.decode())

    def test_devices_roundtrip_with_many_strips(self):
        devices = [{"name": f"T{i}", "type": "lan", "ip": f"192.168.0.{i}"} for i in range(1, 8)]
        _, body = self.req("/api/config", {"devices": devices})
        self.assertEqual(len(json.loads(body)["devices"]), 7)
        status = json.loads(self.req("/api/status")[1])
        self.assertEqual(len(status["devices"]), 7)

    def test_cloud_devices_endpoint_reports_errors(self):
        status, body = self.req("/api/cloud-devices", {"api_key": "clave-mala-12345"})
        self.assertEqual(status, 502)
        self.assertTrue(json.loads(body)["error"])

    def test_invalid_mode_and_unknown_path(self):
        self.assertEqual(self.req("/api/mode", {"mode": "morado"})[0], 400)
        self.assertEqual(self.req("/nada")[0], 404)


if __name__ == "__main__":
    unittest.main()
