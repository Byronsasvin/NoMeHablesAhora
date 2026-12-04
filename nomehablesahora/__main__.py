import sys
import threading
import webbrowser

from .config import ConfigStore
from .controller import Controller
from .web import make_server


def main() -> None:
    store = ConfigStore()
    controller = Controller(store)
    port = store.get()["web_port"]
    url = f"http://127.0.0.1:{port}"
    try:
        server = make_server(store, controller, port)
    except OSError:
        # Ya hay una copia en marcha (por ejemplo, doble clic otra vez): abre su panel y sale.
        print(f"No Me Hables Ahora ya está abierto. Panel: {url}")
        webbrowser.open(url)
        return
    threading.Thread(target=controller.run, daemon=True).start()
    print(f"No Me Hables Ahora activo. Ajustes en {url}  (Ctrl+C para salir)")
    if getattr(sys, "frozen", False) or not store.get()["devices"]:
        webbrowser.open(url)  # app instalada o primera vez: muestra el panel
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        controller.stop()
        server.server_close()


if __name__ == "__main__":
    main()
