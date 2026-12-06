@echo off
setlocal
cd /d "%~dp0"
title Instalacao - NFS-e Nacional
echo ============================================================
echo   Instalacao do sistema NFS-e Nacional
echo ============================================================
echo.

rem ---- 1) Localizar Python 3.10 ou superior ----
set "PY="
py -3 -c "import sys; sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>&1 && set "PY=py -3"
if not defined PY (
  python -c "import sys; sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>&1 && set "PY=python"
)
if not defined PY goto :sem_python

rem ---- 2) Ambiente isolado do sistema (.venv) ----
echo [1/3] Preparando o ambiente do sistema...
if not exist ".venv\Scripts\python.exe" %PY% -m venv .venv
if not exist ".venv\Scripts\python.exe" goto :erro

rem ---- 3) Componentes ----
echo [2/3] Instalando componentes. Pode levar alguns minutos...
".venv\Scripts\python.exe" -m pip install --upgrade pip --disable-pip-version-check -q
".venv\Scripts\python.exe" -m pip install -r requirements.txt --disable-pip-version-check
if errorlevel 1 goto :erro

rem ---- 4) Atalho na area de trabalho ----
echo [3/3] Criando o atalho "NFS-e Nacional" na area de trabalho...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$d=[Environment]::GetFolderPath('Desktop'); $s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'NFS-e Nacional.lnk')); $s.TargetPath='%~dp0iniciar.bat'; $s.WorkingDirectory='%~dp0'; $s.Description='Emissao de NFS-e Nacional'; $s.Save()"

echo.
echo ============================================================
echo   Instalacao concluida!
echo   Para usar, clique duas vezes em "NFS-e Nacional" na area
echo   de trabalho, ou no arquivo iniciar.bat desta pasta.
echo ============================================================
echo.
choice /c SN /m "Deseja abrir o sistema agora"
if errorlevel 2 exit /b 0
call "%~dp0iniciar.bat"
exit /b 0

:sem_python
echo Python 3.10 ou superior nao foi encontrado neste computador.
echo.
echo Tentando instalar o Python automaticamente...
winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
echo.
echo ------------------------------------------------------------
echo  Se a instalacao do Python terminou sem erro:
echo     FECHE esta janela e rode o instalar.bat novamente.
echo.
echo  Se deu erro, instale manualmente pelo site
echo     https://www.python.org/downloads/
echo  e MARQUE a opcao "Add python.exe to PATH" na primeira tela.
echo  Depois rode o instalar.bat novamente.
echo ------------------------------------------------------------
pause
exit /b 1

:erro
echo.
echo Ocorreu um erro na instalacao.
echo Verifique a conexao com a internet e rode o instalar.bat novamente.
echo Se o erro continuar, tire um print desta janela.
pause
exit /b 1
