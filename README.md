<p align="center">
  <img src="assets/banner.svg" alt="No Me Hables Ahora" width="100%">
</p>

<p align="center">
  <img alt="Windows" src="https://img.shields.io/badge/Windows-0078D6?logo=windows&logoColor=white">
  <img alt="macOS" src="https://img.shields.io/badge/macOS-000000?logo=apple&logoColor=white">
  <img alt="Python 3.10+" src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white">
  <img alt="Govee" src="https://img.shields.io/badge/Govee-LAN%20%2B%20Cloud-FF4D4D">
  <img alt="Sin nube obligatoria" src="https://img.shields.io/badge/100%25-local-2dff6e">
  <img alt="Licencia MIT" src="https://img.shields.io/badge/licencia-MIT-blue">
</p>

<h3 align="center">🔴 En reunión &nbsp;→&nbsp; 🟢 Libre</h3>

<p align="center">
  <a href="https://byronsasvin.github.io/NoMeHablesAhora/"><b>🌐 Sitio web, casos de uso y manual de usuario</b></a>
</p>

<p align="center">
  Un semáforo de reuniones para tus tiras LED <b>Govee</b>.<br>
  Entras a Teams, Zoom, Webex o Google Meet y la luz se pone <b>roja</b> sola.<br>
  Sales de la llamada y vuelve a <b>verde</b>. Nadie te interrumpe a medias.
</p>

---

## ✨ ¿Qué hace?

| Situación | Tu tira |
|---|---|
| Estás en una videollamada | 🔴 **Roja** (o el color que elijas) |
| No estás en ninguna | 🟢 **Verde** (o el color que elijas) |
| Terminó la reunión | 🟢 Vuelve a verde tras unos segundos, sin parpadeos |

- 🎨 **Colores y brillo personalizables** para cada estado.
- 💡 **Todas las tiras que quieras** (hasta 30), por **red local** o por la **API de Govee**.
- 🖥️ **Windows y macOS**.
- 🔒 **Todo pasa en tu computadora.** No hay cuentas ni servidores nuestros. La nube de Govee solo se usa si tú la activas.
- 🧰 **Panel de ajustes** en el navegador. Sin editar archivos.

## 🧠 ¿Cómo funciona?

```mermaid
flowchart LR
    subgraph Detección["🔎 Detecta la reunión"]
        M["🎤 Micrófono en uso"]
        C["📷 Cámara en uso"]
        X["🧩 Extensión de Chrome/Edge<br/>(Google Meet)"]
        T["🗂️ Pestañas del navegador<br/>(experimental)"]
        Z["🔵 Zoom: proceso CptHost"]
    end

    M & C & X & T & Z --> D{{"¿Estás en<br/>una reunión?"}}

    D -- "Sí" --> R["🔴 Color de reunión"]
    D -- "No, tras unos segundos" --> G["🟢 Color de libre"]

    R & G --> L["📡 Red local<br/>(UDP, sin internet)"]
    R & G --> N["☁️ API de Govee<br/>(opcional)"]

    L --> S1["💡 Tira 1"]
    L --> S2["💡 Tira 2"]
    N --> S3["💡 Tira 3 … 30"]
```

1. **Mira** cada pocos segundos si alguna app de videollamadas está usando tu micrófono o tu cámara. Para Google Meet, además, una extensión avisa cuando hay una sala abierta, incluso con el micrófono apagado.
2. **Decide** si estás en reunión. Al salir espera unos segundos antes de volver a verde, para que un corte breve no haga parpadear la luz.
3. **Pinta** todas tus tiras a la vez. Si una falla, las demás siguen funcionando y el panel te dice cuál.

### Qué detecta en cada sistema

| Método | Windows | macOS |
|---|---|---|
| 🎤 Micrófono en uso | Registro de privacidad de Windows: indica qué app lo usa | CoreAudio: micrófono en uso, con Teams, Zoom o Webex abiertos |
| 📷 Cámara en uso | Mismo registro, para la cámara | CoreMediaIO: cámara en uso, con Teams, Zoom o Webex abiertos |
| 🧩 Extensión para Meet | Chrome y Edge | Chrome y Edge |
| 🗂️ Leer pestañas (experimental) | UI Automation (Chrome, Edge, Brave y otros Chromium) | AppleScript (Chrome, Edge, Brave, Safari) |
| 🔵 Zoom | Proceso `CptHost`, que solo existe durante una reunión | Igual |

Cada método se activa o desactiva en **Ajustes > Cómo detectar reuniones**, y se pueden combinar. Si cualquiera detecta una reunión, la luz se pone roja.

## 🚀 Instalación

### Opción 1: app lista para usar (la más fácil)

Descarga el `.zip` de tu sistema desde [**Releases**](../../releases):

| Sistema | Archivo | Pasos |
|---|---|---|
| 🪟 Windows | `NoMeHablesAhora-Windows.zip` | Descomprime y haz doble clic en `NoMeHablesAhora.exe`. Si SmartScreen avisa: **Más información > Ejecutar de todas formas**. |
| 🍎 macOS | `NoMeHablesAhora-Mac.zip` | Descomprime, arrastra la app a **Aplicaciones** y ábrela con clic derecho > **Abrir** la primera vez. |

No necesitas instalar Python. Los avisos de seguridad aparecen porque las apps todavía no están firmadas con un certificado de pago.

### Opción 2: doble clic con Python

Instala [Python 3.10+](https://www.python.org/downloads/) (en Windows marca *Add python.exe to PATH*) y abre:

- 🪟 `Iniciar.bat`
- 🍎 `Iniciar.command` (la primera vez, clic derecho > Abrir)

La primera vez prepara todo solo y después abre el panel.

### Opción 3: terminal

```bash
git clone https://github.com/Byronsasvin/NoMeHablesAhora.git
cd NoMeHablesAhora
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m nomehablesahora
```

## 💡 Primeros pasos

1. **Activa el Control LAN** en la app *Govee Home*: tu tira > ajustes (engranaje) > *Control LAN*. La computadora y la tira deben estar en la misma red Wi-Fi.
2. Abre No Me Hables Ahora. Se abre el panel en `http://127.0.0.1:8765`.
3. Pulsa **Buscar en la red local**, elige tus tiras y pulsa **Guardar**.
4. Usa los botones **Forzar rojo** y **Forzar verde** para comprobar que responden.

Si abres el programa otra vez mientras ya está corriendo, solo vuelve a abrir el panel. Para detenerlo, usa **Cerrar el programa** en el panel o `Ctrl+C` en la terminal.

### Agregar tiras

| Cómo | Para qué sirve |
|---|---|
| **Buscar en la red local** | Encuentra todas las tiras con Control LAN activado |
| **Agregar por IP** | Si la búsqueda no las encuentra, por ejemplo en otra subred |
| **API de Govee (nube)** | Tiras sin Control LAN o en otra red. Pega tu API key y pulsa **Importar tiras desde la nube** |

Para pedir la API key: *Govee Home > Perfil > Ajustes > Solicitar API Key*. Llega por correo.

> Govee limita la nube a unas 10 000 peticiones al día. Por eso a las tiras de la nube solo se les envía el color cuando cambia el estado y se repite cada 10 minutos. A las de red local, cada 30 segundos.

### 🧩 Extensión para Google Meet (opcional, recomendada)

Detecta Meet aunque entres con el micrófono y la cámara apagados.

1. Abre `chrome://extensions` (o `edge://extensions`) y activa **Modo de desarrollador**.
2. Pulsa **Cargar descomprimida** y elige la carpeta [`extension/`](extension).
3. En Ajustes debe aparecer **Extensión conectada ✓**.

La extensión solo envía "hay reunión o no" a `127.0.0.1`. No lee el contenido de tus llamadas. Si cambias el puerto en la config, edita también `ENDPOINT` en `extension/background.js`.

### 🗂️ Leer pestañas del navegador (experimental)

Actívalo en Ajustes. Revisa cada 10 segundos.

- **Windows:** usa el paquete `uiautomation`, que `requirements.txt` instala solo en Windows.
- **macOS:** la primera vez, macOS pregunta si la app puede controlar el navegador. Hay que aceptar (*Ajustes del Sistema > Privacidad y seguridad > Automatización*). Solo consulta navegadores que ya están abiertos.

## ⚙️ Ajustes

| Ajuste | Qué hace |
|---|---|
| 🎨 Colores y brillo | Color y brillo en reunión y libre |
| 📱 Apps a vigilar | Activa o desactiva Teams, Zoom, Webex y Meet |
| 🔎 Cómo detectar reuniones | Micrófono, cámara, extensión, pestañas |
| 💡 Tus tiras | Lista, nombres, agregar y quitar |
| ⏱️ Tiempos | Segundos entre revisiones y espera antes de volver a verde |
| 🧪 Probar | Fuerza rojo, verde o apagado |

La config se guarda en `~/.nomehablesahora/config.json`. Se puede cambiar la ruta con la variable de entorno `NOMEHABLESAHORA_CONFIG`.

## 🔐 Privacidad y seguridad

- El panel solo escucha en `127.0.0.1` y rechaza peticiones con un `Host` u `Origin` ajeno, así que otra web abierta en tu navegador no puede cambiar tus ajustes ni cerrar el programa.
- La API key de Govee se guarda en el **llavero del sistema** (Credential Manager en Windows, Keychain en macOS). Si no está disponible, va en tu config con permisos privados. El navegador nunca la recibe de vuelta.
- Las tiras por red local solo aceptan IPs privadas.
- No se envía nada a servidores propios. La única conexión a internet es la API de Govee, y solo si la activas.
- Cada release trae sumas SHA-256 y una **atestación de procedencia** de GitHub. Detalles y cómo verificarlas en [`SECURITY.md`](SECURITY.md).

Para reportar una vulnerabilidad, usa el [reporte privado](../../security) y no un issue público.

## ⚠️ Limitaciones conocidas

- La detección por micrófono o cámara requiere que la app los esté usando. Para Meet sin micrófono, usa la extensión.
- **macOS:** el micrófono predeterminado cuenta como "en uso" también cuando suena audio por un dispositivo que es micrófono y altavoz a la vez, como AirPods. Por eso solo se marca reunión si además hay Teams, Zoom o Webex abiertos.
- Los métodos de Windows (registro y pestañas) y los de macOS (CoreAudio, CoreMediaIO y AppleScript) se probaron solo con datos simulados, no en equipos reales.
- Los instaladores `.exe` y `.app`, la API en la nube y el control de tiras reales no se han probado todavía. La nube se probó con un servidor simulado.

Si algo no funciona en tu equipo, abre un [issue](../../issues) con tu sistema operativo y la app de videollamadas que usas.

## 🛠️ Para desarrolladores

```bash
python -m unittest discover -s tests -t . -v     # 64 pruebas
```

Cada pull request ejecuta las pruebas en Windows, macOS y Linux (`ci.yml`), CodeQL, `bandit`, `pip-audit` y la revisión de dependencias. Dependabot propone actualizaciones cada semana.

Los instaladores se construyen con PyInstaller. [`build.yml`](.github/workflows/build.yml) lo hace en GitHub para Windows y macOS:

1. Crea una etiqueta de versión: `git tag v1.0.0 && git push --tags`.
2. GitHub Actions construye `NoMeHablesAhora-Windows.zip` y `NoMeHablesAhora-Mac.zip`.
3. Quedan publicados en **Releases**.

También se puede lanzar a mano desde la pestaña **Actions** (*Run workflow*), o construir en local con `pip install pyinstaller` y `pyinstaller --noconfirm --clean NoMeHablesAhora.spec`.

```
nomehablesahora/
├── detector.py     # ¿estás en reunión? (Windows, macOS, Linux)
├── controller.py   # decide el color y lo envía a todas las tiras en paralelo
├── govee.py        # clientes de red local (UDP) y de la API en la nube
├── config.py       # ajustes, validación y migración de configs antiguas
├── web.py          # panel de ajustes en 127.0.0.1
└── static/         # interfaz del panel
extension/          # extensión de Chrome/Edge para Google Meet
tests/              # pruebas automáticas
```

---

<p align="center"><b>🔴 Reunión en curso. Vuelvo en un rato. 🟢</b></p>
