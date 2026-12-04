#!/bin/bash
# Doble clic para iniciar No Me Hables Ahora en macOS (instala lo necesario la primera vez).
cd "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null; then
  echo "Falta Python 3. Instalalo desde https://www.python.org/downloads/ y vuelve a abrir este archivo."
  read -r -p "Pulsa Enter para cerrar"; exit 1
fi
if [ ! -x .venv/bin/python ]; then
  echo "Preparando la primera vez, espera un momento..."
  python3 -m venv .venv && .venv/bin/python -m pip install -q -r requirements.txt || { read -r -p "Error. Pulsa Enter"; exit 1; }
fi
exec .venv/bin/python -m nomehablesahora
