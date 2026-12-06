@echo off
cd /d "%~dp0"
title NFS-e Nacional - NAO FECHE esta janela enquanto usa o sistema
if not exist ".venv\Scripts\python.exe" (
  echo O sistema ainda nao foi instalado. Rode primeiro o instalar.bat.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" iniciar.py
if errorlevel 1 pause
