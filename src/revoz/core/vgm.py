"""Lector incluido para Wwise, FMOD y CRI (sin cifrar), usando vgmstream.

vgmstream (https://github.com/vgmstream/vgmstream, licencia ISC) viene dentro del .exe de Revoz.
Revoz lo llama por detrás para convertir cada audio a WAV y guardarlo en la carpeta Revoz del juego,
con la misma lógica que el lector de Valve: después se traduce como cualquier audio suelto.
Instalar de vuelta en estos formatos todavía no está hecho (los extraídos quedan con destino vacío).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from revoz.core import scan, valve

# Formato que detecta el escáner -> extensión con la que vgmstream lo reconoce
FORMATS = {
    "Wwise (.wem)": ".wem",
    "Wwise (.bnk)": ".bnk",
    "Wwise (.pck)": ".pck",
    "FMOD (.fsb)": ".fsb",
    "FMOD (.bank)": ".bank",
    "CRI (.acb)": ".acb",
    "CRI (.awb)": ".awb",
    "CRI HCA": ".hca",
    "CRI ADX": ".adx",
    "XACT (.xwb)": ".xwb",
}
VOICE_HINTS = valve.VOICE_HINTS + ("english", "/en/", "/es/", "/fr/", "/de/", "/ja/")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass
class Item:
    path: Path
    fmt: str
    size: int


def exe() -> Path | None:
    """vgmstream-cli.exe: dentro del .exe (al compilar) o en vendor/vgmstream (al correr desde el código)."""
    bundled = getattr(sys, "_MEIPASS", None)
    places = [Path(bundled) / "vgmstream"] if bundled else []
    places.append(Path(__file__).resolve().parents[3] / "vendor" / "vgmstream")
    return next((p / "vgmstream-cli.exe" for p in places if (p / "vgmstream-cli.exe").is_file()), None)


def available() -> bool:
    return exe() is not None


def is_voice(rel: str) -> bool:
    low = "/" + rel.lower().replace("\\", "/")
    return any(h in low for h in VOICE_HINTS)


def find(game_path: Path) -> list[Item]:
    """Los archivos de Wwise, FMOD y CRI del juego (sin la carpeta Revoz)."""
    items = []
    for dirpath, dirs, names in os.walk(game_path, onerror=lambda e: None):
        dirs[:] = [d for d in dirs if d.lower() != valve.FOLDER.lower()] if Path(dirpath) == game_path else dirs
        for n in names:
            p = Path(dirpath, n)
            hit = scan.identify(p)
            if hit and hit[0] in FORMATS:
                if hit[0] == "CRI (.awb)" and p.with_suffix(".acb").is_file():
                    continue  # el .acb ya lee su .awb
                items.append(Item(p, hit[0], p.stat().st_size))
    return sorted(items, key=lambda i: str(i.path).lower())


def _run(*args: str, timeout: float = 300, cwd: Path | None = None) -> subprocess.CompletedProcess:
    tool = exe()
    if tool is None:
        raise OSError("Falta vgmstream: esta copia de Revoz no lo trae")
    return subprocess.run(
        [str(tool), *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout, creationflags=NO_WINDOW, cwd=cwd,
    )  # fmt: skip


def info(path: Path) -> dict:
    r = _run("-m", "-I", str(path), timeout=60)
    try:
        return json.loads(r.stdout)
    except ValueError:
        raise ValueError("vgmstream no pudo leerlo (puede estar cifrado o en una variante desconocida)") from None


def split_fsb5(data: bytes) -> list[bytes]:
    """Algunos juegos (Unity) pegan varios bancos FMOD en un solo archivo: los separa."""
    return [part for _, part in fsb5_parts(data)]


def fsb5_parts(data: bytes) -> list[tuple[int, bytes]]:
    """(posición, bytes) de cada banco FSB5 dentro de un archivo."""
    parts, pos = [], 0
    while (i := data.find(b"FSB5", pos)) >= 0:
        try:
            version, _, shdr, names, size = struct.unpack_from("<IIIII", data, i + 4)
        except struct.error:
            break
        total = (0x3C if version == 1 else 0x40) + shdr + names + size
        if total <= 0 or i + total > len(data):
            break
        parts.append((i, data[i : i + total]))
        pos = i + total
    return parts


FSB_PCM16 = 2
_FSB_RATES = (4000, 8000, 11000, 11025, 16000, 22050, 24000, 32000, 44100, 48000, 96000)


def fsb5_samples(bank: bytes) -> tuple[int, list[dict]]:
    """Formato del banco (2 = PCM 16 bits) y, por cada audio: dónde empiezan sus datos (desde el inicio del banco),
    cuánto ocupan, canales y frecuencia."""
    version, count, shdr, names, size, mode = struct.unpack_from("<IIIIII", bank, 4)
    header = 0x3C if version == 1 else 0x40
    data_start = header + shdr + names
    pos, out = header, []
    for _ in range(count):
        raw = struct.unpack_from("<Q", bank, pos)[0]
        pos += 8
        rate = _FSB_RATES[(raw >> 1) & 0xF] if ((raw >> 1) & 0xF) < len(_FSB_RATES) else 44100
        channels = (1, 2, 6, 8)[(raw >> 5) & 3]
        offset = ((raw >> 7) & 0x07FFFFFF) * 32
        more = raw & 1
        while more:  # bloques extra: 1 = canales, 2 = frecuencia
            chunk = struct.unpack_from("<I", bank, pos)[0]
            more, csize, ctype = chunk & 1, (chunk >> 1) & 0xFFFFFF, chunk >> 25
            if ctype == 1:
                channels = bank[pos + 4]
            elif ctype == 2:
                rate = struct.unpack_from("<I", bank, pos + 4)[0]
            pos += 4 + csize
        out.append({"offset": data_start + offset, "channels": channels, "rate": rate, "samples": (raw >> 34) & 0x3FFFFFFF})
    for k, s in enumerate(out):
        end = out[k + 1]["offset"] if k + 1 < len(out) else data_start + size
        s["size"] = end - s["offset"]  # con el relleno de alineación
        if mode == FSB_PCM16 and s["samples"]:
            s["size"] = min(s["size"], s["samples"] * s["channels"] * 2)  # en PCM: justo las muestras
    return mode, out


def _target(item: Item, part: int, subsong: int, total: int) -> dict:
    """Cómo se instala de vuelta cada audio extraído (en el mismo lugar del archivo del juego).
    Sin forma conocida de hacerlo, el destino queda vacío y Revoz avisa que todavía no se puede."""
    want = FORMATS[item.fmt]
    if want == ".wem" and total == 1:  # .wem suelto: el archivo entero es un WAV (PCM o comprimido)
        return {"target": "patch", "offset": 0, "size": item.size}
    if want == ".fsb":
        try:
            parts = fsb5_parts(item.path.read_bytes())
            base, bank = parts[part]
            mode, samples = fsb5_samples(bank)
        except (OSError, IndexError, struct.error):
            return {"target": ""}
        if mode == FSB_PCM16 and subsong - 1 < len(samples):
            s = samples[subsong - 1]
            return {"target": "patch-pcm16", "offset": base + s["offset"], "size": s["size"], "channels": s["channels"], "rate": s["rate"]}
    return {"target": ""}


def _inputs(item: Item, tmp: Path) -> list[Path]:
    """Los archivos que se le pasan a vgmstream: el original, o copias con la extensión que espera."""
    want = FORMATS[item.fmt]
    if want == ".fsb":
        parts = split_fsb5(item.path.read_bytes())
        if len(parts) == 1 and item.path.suffix.lower() == ".fsb":
            return [item.path]
        out = []
        for k, part in enumerate(parts):
            dst = tmp / f"{item.path.stem}_{k}.fsb"
            dst.write_bytes(part)
            out.append(dst)
        return out
    if item.path.suffix.lower() == want:
        return [item.path]
    dst = tmp / (item.path.stem + want)  # misma carpeta temporal: si es .acb, su .awb se copia al lado
    shutil.copyfile(item.path, dst)
    if want == ".acb" and item.path.with_suffix(".awb").is_file():
        shutil.copyfile(item.path.with_suffix(".awb"), dst.with_suffix(".awb"))
    return [dst]


def _safe(name: str) -> str:
    return re.sub(r"[^\w.\-]+", "_", name).strip("._")[:60]


def _outputs(base: Path, rel: Path, src: Path, part: int, parts: int) -> list[tuple[int, Path]]:
    """Dónde va cada audio de un archivo. Uno solo: misma ruta que en el juego, con .wav.
    Varios (un banco): una carpeta con el nombre del archivo y adentro 0001_<nombre>.wav, 0002_…"""
    total = int((info(src).get("streamInfo") or {}).get("total") or 1)
    if total == 1 and parts == 1:
        return [(1, base / rel.with_suffix(".wav"))]
    folder = base / rel
    prefix = f"{part + 1:02d}_" if parts > 1 else ""
    out = []
    for s in range(1, total + 1):
        name = _safe((info_subsong(src, s).get("streamInfo") or {}).get("name") or "") if total > 1 else ""
        out.append((s, folder / f"{prefix}{s:04d}{'_' + name if name else ''}.wav"))
    return out


def info_subsong(path: Path, s: int) -> dict:
    try:
        return json.loads(_run("-m", "-I", "-s", str(s), str(path), timeout=60).stdout)
    except ValueError:
        return {}


def extract(game_path: Path, items: list[Item], out_dir: Path | None = None, progress=None) -> tuple[int, list[tuple[str, str]]]:
    """Convierte cada audio a WAV en <juego>/Revoz/<ruta del archivo>/... y anota de dónde salió.
    Devuelve (audios extraídos, [(archivo, motivo del error)])."""
    base = out_dir or valve.extract_dir(game_path)
    mapping = valve.load_map(base)
    done, failed = 0, []
    try:
        with tempfile.TemporaryDirectory(prefix="revoz_vgm_") as tmp_name:
            tmp = Path(tmp_name)
            for n, item in enumerate(items, 1):
                rel = item.path.relative_to(game_path)
                try:
                    inputs = _inputs(item, tmp)
                    if not inputs:
                        raise ValueError("No se encontró audio adentro")
                    for k, src in enumerate(inputs):
                        outputs = _outputs(base, rel, src, k, len(inputs))
                        for s, dst in outputs:
                            dst.parent.mkdir(parents=True, exist_ok=True)
                            r = _run("-i", "-s", str(s), "-o", str(dst), str(src))
                            if r.returncode != 0 or not dst.is_file():
                                raise ValueError("vgmstream no pudo leerlo (puede estar cifrado o en una variante desconocida)")
                            entry = {"source": rel.as_posix(), "part": k, "subsong": s}
                            mapping[dst.relative_to(base).as_posix()] = entry | _target(item, k, s, len(outputs))
                            done += 1
                except (OSError, ValueError, subprocess.TimeoutExpired) as e:
                    failed.append((rel.as_posix(), str(e)))
                finally:
                    for f in tmp.iterdir():
                        f.unlink(missing_ok=True)
                if progress:
                    progress(n, len(items))  # puede lanzar una excepción para cancelar
    finally:
        base.mkdir(parents=True, exist_ok=True)
        (base / valve.MAP_FILE).write_text(json.dumps(mapping, ensure_ascii=False, indent=1), "utf-8")
    return done, failed
