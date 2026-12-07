@echo off
rem Genera dist\Revoz.exe (un solo archivo, no necesita Python instalado).
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
    python -m venv .venv || goto :error
)
.venv\Scripts\python -m pip install -q -e ".[dev]" pyinstaller || goto :error
rem UnityPy (lector de Unity) sin sus extras: FMOD es privativo y Revoz no lo usa (el audio lo lee vgmstream).
.venv\Scripts\python -m pip install -q --no-deps UnityPy==1.25.4 tpk_ar==0.2.4 || goto :error
.venv\Scripts\python -m pip install -q lz4==4.4.5 brotli==1.2.1 attrs==26.1.0 pillow==13.0.0 || goto :error

rem vgmstream (lector de Wwise, FMOD y CRI): se baja una vez, con la version y la huella fijas.
if not exist vendor\vgmstream\vgmstream-cli.exe (
    .venv\Scripts\python tools\get_vgmstream.py || goto :error
)

rem Los plugins pueden usar estos modulos de la libreria estandar aunque Revoz no los use.
rem ponytail: lista fija; si un plugin necesita otro modulo, agregarlo aca con --hidden-import.
.venv\Scripts\pyinstaller --noconfirm --clean --onefile --windowed --name Revoz ^
    --paths src ^
    --icon src\revoz\assets\revoz.ico ^
    --add-data "src\revoz\assets;revoz\assets" ^
    --add-binary "vendor\vgmstream\vgmstream-cli.exe;vgmstream" --add-binary "vendor\vgmstream\*.dll;vgmstream" ^
    --add-data "vendor\vgmstream\COPYING;vgmstream" --add-data "THIRD_PARTY_NOTICES.md;." --add-data "LICENSE;." --add-data "licenses;licenses" ^
    --hidden-import PySide6.QtMultimedia ^
    --collect-all UnityPy --collect-all tpk_ar ^
    --collect-all faster_whisper --collect-binaries ctranslate2 --collect-binaries onnxruntime --collect-binaries av ^
    --hidden-import wave --hidden-import csv --hidden-import gzip --hidden-import zlib ^
    --hidden-import subprocess --hidden-import sqlite3 --hidden-import base64 ^
    --hidden-import xml.etree.ElementTree --hidden-import concurrent.futures --hidden-import ctypes ^
    src\revoz\__main__.py || goto :error

echo.
echo Listo: dist\Revoz.exe
goto :eof

:error
echo.
echo Fallo la compilacion.
exit /b 1
