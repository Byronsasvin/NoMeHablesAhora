# Política de seguridad

## Cómo reportar una vulnerabilidad

Por favor **no abras un issue público**. Usa el reporte privado de GitHub:

1. Entra a la pestaña [**Security**](../../security) del repositorio.
2. Pulsa **Report a vulnerability**.
3. Describe qué encontraste, cómo reproducirlo y qué sistema usas (Windows, macOS o Linux).

Responderé en cuanto pueda. Es un proyecto personal, así que no hay un plazo garantizado.

## Versiones con soporte

Solo la última versión publicada en [Releases](../../releases).

## Cómo está protegido el programa

- El panel de ajustes escucha solo en `127.0.0.1` y rechaza peticiones con un `Host` u `Origin` distinto del suyo (protección contra DNS rebinding y CSRF).
- Los cambios exigen `Content-Type: application/json` y el panel envía una política CSP con nonce, sin `unsafe-inline` para scripts.
- La API key de Govee se guarda en el llavero del sistema (Credential Manager en Windows, Keychain en macOS). Si no está disponible, se guarda en `~/.nomehablesahora/config.json` con permisos privados. El navegador nunca la recibe de vuelta.
- Las tiras por red local solo aceptan IPs privadas.
- Los instaladores de cada versión incluyen sumas SHA-256 y una atestación de procedencia de GitHub.

## Verificar una descarga

```bash
# Suma SHA-256 (compárala con SHA256SUMS.txt del release)
shasum -a 256 NoMeHablesAhora-Mac.zip          # macOS
certutil -hashfile NoMeHablesAhora-Windows.zip SHA256   # Windows

# Procedencia: confirma que salió de este repositorio (requiere la CLI de GitHub)
gh attestation verify NoMeHablesAhora-Mac.zip -R Byronsasvin/NoMeHablesAhora
```

## Fuera de alcance

- Otros programas que ya se ejecutan con tu usuario en tu computadora pueden leer tu configuración y tu llavero. El programa no puede defenderse de eso.
- Los instaladores todavía no están firmados con un certificado de pago, por lo que Windows y macOS muestran un aviso la primera vez.
