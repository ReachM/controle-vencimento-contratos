@echo off
rem Inicia o sistema neste computador, para testes. Feche esta janela para parar.
chcp 65001 >nul
cd /d "%~dp0.."
set "PY=%LOCALAPPDATA%\seplan-contratos\venv\Scripts\python.exe"
"%PY%" manage.py migrate --noinput
start "" "http://127.0.0.1:8000/"
"%PY%" manage.py runserver 127.0.0.1:8000
pause
