@echo off
cd /d "%~dp0"
title Backup - NFS-e Nacional
if not exist ".venv\Scripts\python.exe" (
  echo O sistema ainda nao foi instalado.
  pause
  exit /b 1
)
rem Para gravar tambem uma copia em outra pasta, edite a linha abaixo, por exemplo:
rem ".venv\Scripts\python.exe" backup.py --pasta "D:\Backup NFSe"
".venv\Scripts\python.exe" backup.py %*
pause
