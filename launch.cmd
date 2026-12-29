@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo Environnement introuvable. Ouvrez un terminal ici et lancez :
  echo     uv sync
  echo     powershell -ExecutionPolicy Bypass -File scripts\setup_ffmpeg.ps1
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" -m dispersion gui
