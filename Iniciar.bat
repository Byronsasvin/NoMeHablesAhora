@echo off
rem Doble clic para iniciar No Me Hables Ahora en Windows (instala lo necesario la primera vez).
cd /d "%~dp0"
where py >nul 2>nul || (echo Falta Python 3. Instalalo desde https://www.python.org/downloads/ y marca "Add python.exe to PATH". & pause & exit /b 1)
if not exist .venv\Scripts\python.exe (
  echo Preparando la primera vez, espera un momento...
  py -m venv .venv || (pause & exit /b 1)
  .venv\Scripts\python -m pip install -q -r requirements.txt || (pause & exit /b 1)
)
.venv\Scripts\python -m nomehablesahora
if errorlevel 1 pause
