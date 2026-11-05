@echo off
rem Acrescenta os 12 processos ficticios ao banco de TESTES deste computador. Nao use em producao.
chcp 65001 >nul
cd /d "%~dp0.."
set "PY=%LOCALAPPDATA%\seplan-contratos\venv\Scripts\python.exe"
"%PY%" manage.py migrate --noinput
"%PY%" manage.py carregar_exemplo --adicionar
pause
