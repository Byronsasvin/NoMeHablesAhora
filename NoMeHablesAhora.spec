# -*- mode: python ; coding: utf-8 -*-
# Construir con:  pyinstaller --noconfirm --clean NoMeHablesAhora.spec
#   Windows -> dist/NoMeHablesAhora.exe
#   macOS   -> dist/No Me Hables Ahora.app
import sys

from PyInstaller.utils.hooks import collect_submodules

hidden = ["uiautomation"] if sys.platform == "win32" else []
# keyring elige su backend (Windows Credential Manager / macOS Keychain) al ejecutarse
hidden += collect_submodules("keyring.backends") if sys.platform != "linux" else []

a = Analysis(
    ["run_app.py"],
    datas=[("nomehablesahora/static", "nomehablesahora/static")],
    hiddenimports=hidden,
)
pyz = PYZ(a.pure)

if sys.platform == "darwin":
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="NoMeHablesAhora", console=False)
    coll = COLLECT(exe, a.binaries, a.datas, name="NoMeHablesAhora")
    app = BUNDLE(
        coll,
        name="No Me Hables Ahora.app",
        bundle_identifier="com.nomehablesahora.app",
        info_plist={
            "CFBundleDisplayName": "No Me Hables Ahora",
            "CFBundleShortVersionString": "1.0.0",
            # Texto del permiso que macOS muestra al leer las pestañas de Chrome, Edge, Brave o Safari
            "NSAppleEventsUsageDescription": "No Me Hables Ahora busca pestañas de Google Meet para encender la luz roja.",
        },
    )
else:
    # Windows (y Linux): un solo archivo, sin ventana de consola
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="NoMeHablesAhora", console=False)
