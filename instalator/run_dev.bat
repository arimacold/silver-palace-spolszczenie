@echo off
rem Uruchomienie instalatora ze zrodel (bez budowania EXE) - do testow.
cd /d "%~dp0"
if not exist .venv-build\Scripts\python.exe (python -m venv .venv-build && .venv-build\Scripts\python -m pip install -r requirements.txt)
.venv-build\Scripts\python main.py
