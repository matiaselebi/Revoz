import json
import sys
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from revoz.version import VERSION
from revoz.ui import wheel
from revoz.ui.main_window import RESTART_FLAG, MainWindow

def _icon_path() -> Path:
    """revoz/assets/revoz.png: junto al código, o dentro del .exe (donde __main__ no está en la carpeta revoz)."""
    places = [Path(__file__).parent / "assets"]
    if getattr(sys, "_MEIPASS", None):
        places.insert(0, Path(sys._MEIPASS) / "revoz" / "assets")
    return next((p / "revoz.png" for p in places if (p / "revoz.png").is_file()), places[-1] / "revoz.png")


ICON = _icon_path()


def selftest(out: Path, audio: str = "") -> None:
    """Revoz.exe --selftest archivo.json [audio]: comprueba que el .exe trae todo lo necesario (sin abrir la ventana)."""
    result = {}
    for name in ("faster_whisper", "ctranslate2", "av", "onnxruntime", "PySide6.QtMultimedia", "keyring", "UnityPy"):
        try:
            __import__(name)
            result[name] = "ok"
        except Exception as e:  # se informa cualquier falla de empaquetado
            result[name] = f"{type(e).__name__}: {e}"
    try:
        import faster_whisper

        vad = Path(faster_whisper.__file__).parent / "assets"
        result["vad_assets"] = sorted(p.name for p in vad.glob("*")) or "faltan"
    except Exception as e:
        result["vad_assets"] = str(e)
    try:  # vgmstream (Wwise, FMOD, CRI) tiene que venir adentro del .exe
        from revoz.core import vgm

        result["vgmstream"] = json.loads(vgm._run("-V").stdout)["version"] if vgm.available() else "falta"
    except Exception as e:
        result["vgmstream"] = f"{type(e).__name__}: {e}"
    if audio:  # opcional: transcribir un archivo de verdad con el modelo tiny
        try:
            from revoz.core import transcribe
            from revoz.ui.main_window import MODELS_DIR

            t = transcribe.Whisper("tiny", MODELS_DIR).transcribe(Path(audio))
            result["transcript"] = t.text
        except Exception as e:
            result["transcript"] = f"{type(e).__name__}: {e}"
    out.write_text(json.dumps(result, indent=1, ensure_ascii=False), "utf-8")


def _setup_log() -> None:
    """Los errores van a %APPDATA%\\Revoz\\revoz.log (el .exe no tiene consola donde verlos)."""
    import logging
    import threading

    from revoz.ui.main_window import LOG_FILE

    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        if LOG_FILE.is_file() and LOG_FILE.stat().st_size > 1_000_000:  # que no crezca para siempre
            LOG_FILE.unlink()
        handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
    except OSError:
        return
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.getLogger().addHandler(handler)
    logging.getLogger().setLevel(logging.WARNING)
    if sys.stderr is None:  # .exe sin consola: algunas librerías escriben acá y fallarían
        sys.stderr = open(LOG_FILE, "a", encoding="utf-8")  # noqa: SIM115
    if sys.stdout is None:
        sys.stdout = sys.stderr
    log = logging.getLogger("revoz")
    sys.excepthook = lambda *exc: log.error("Error sin atrapar", exc_info=exc)
    threading.excepthook = lambda a: log.error("Error en un hilo", exc_info=(a.exc_type, a.exc_value, a.exc_traceback))


def main() -> None:
    _setup_log()
    if "--selftest" in sys.argv:
        args = sys.argv[sys.argv.index("--selftest") + 1 :]
        selftest(Path(args[0]), args[1] if len(args) > 1 else "")
        return
    app = QApplication(sys.argv)
    app.setApplicationName("Revoz")
    app.setApplicationVersion(VERSION)
    app.setWindowIcon(QIcon(str(ICON)))
    wheel.install(app)  # la rueda del mouse no cambia desplegables sin querer
    win = MainWindow(section=2 if RESTART_FLAG in sys.argv else 0)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
