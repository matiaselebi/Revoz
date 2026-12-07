"""Lector incluido para juegos de Unity (bundles y archivos .assets), con UnityPy.

Unity guarda cada audio como un "AudioClip" con nombre; el sonido en sí es un banco FMOD (FSB5) dentro de un archivo
.resource. Revoz lee los AudioClips con UnityPy (licencia MIT), saca los bytes FSB5 y los convierte a WAV con vgmstream.
No usa el motor de FMOD (es privativo y no viene con Revoz).

Para instalar la voz traducida: arma un FSB5 PCM 16 bits con la voz nueva, lo agrega al final del .resource, apunta el
AudioClip ahí (formato PCM, nuevo tamaño) y vuelve a guardar el bundle con UnityPy. Antes se guarda una copia del bundle.
"""

from __future__ import annotations

import json
import os
import re
import struct
import tempfile
from dataclasses import dataclass
from pathlib import Path

from revoz.core import valve

VOICE_HINTS = valve.VOICE_HINTS + ("narrat", "_vo_", "vo_", "dialog", "voice")
UNITY_FORMATS = ("Unity bundle", "Unity (.assets)")


@dataclass
class Item:
    path: Path  # el bundle o el .assets
    size: int


@dataclass
class Clip:
    """Destino para instalar: un AudioClip dentro de un archivo de Unity."""

    container: Path
    path_id: int


def available() -> bool:
    try:
        import UnityPy  # noqa: F401
    except Exception:
        return False
    return True


def is_voice(rel: str) -> bool:
    low = "/" + rel.lower().replace("\\", "/")
    return any(h in low for h in VOICE_HINTS)


def find(game_path: Path) -> list[Item]:
    from revoz.core import scan

    items = []
    for dirpath, dirs, names in os.walk(game_path, onerror=lambda e: None):
        if Path(dirpath) == game_path:
            dirs[:] = [d for d in dirs if d.lower() != valve.FOLDER.lower()]
        for n in names:
            p = Path(dirpath, n)
            hit = scan.identify(p)
            if hit and hit[0] in UNITY_FORMATS:
                items.append(Item(p, p.stat().st_size))
    return sorted(items, key=lambda i: str(i.path).lower())


def _audio_bytes(obj, clip) -> bytes:
    """Los bytes del sonido de un AudioClip (un FSB5 en Unity 5 o posterior)."""
    from UnityPy.helpers.ResourceReader import get_resource_data

    res = getattr(clip, "m_Resource", None)
    if res is not None and res.m_Source:
        return bytes(get_resource_data(res.m_Source, obj.assets_file, res.m_Offset, res.m_Size))
    data = getattr(clip, "m_AudioData", None)  # Unity 4 y anteriores: dentro del objeto
    return bytes(data) if data else b""


def _safe(name: str) -> str:
    return re.sub(r"[^\w.\-]+", "_", name).strip("._")[:80] or "audio"


def clips(path: Path):
    """(path_id, nombre, objeto, clip) de cada AudioClip del archivo."""
    import UnityPy

    env = UnityPy.load(str(path))
    for obj in env.objects:
        if obj.type.name == "AudioClip":
            clip = obj.read()
            yield obj.path_id, clip.m_Name, obj, clip


def extract(game_path: Path, items: list[Item], out_dir: Path | None = None, progress=None) -> tuple[int, list[tuple[str, str]]]:
    """Saca cada AudioClip a <juego>/Revoz/<archivo>/<nombre>.wav y anota de dónde salió."""
    from revoz.core import vgm

    base = out_dir or valve.extract_dir(game_path)
    mapping = valve.load_map(base)
    done, failed = 0, []
    try:
        with tempfile.TemporaryDirectory(prefix="revoz_unity_") as tmp_name:
            tmp = Path(tmp_name)
            for n, item in enumerate(items, 1):
                rel = item.path.relative_to(game_path)
                used: set[str] = set()
                try:
                    for path_id, name, obj, clip in clips(item.path):
                        label = _safe(name)
                        if label in used:  # dos audios con el mismo nombre
                            label = f"{label}_{path_id}"
                        used.add(label)
                        try:
                            data = _audio_bytes(obj, clip)
                            if not data:
                                raise ValueError("No se encontró audio adentro")
                            ext = ".fsb" if data[:4] == b"FSB5" else ".ogg" if data[:4] == b"OggS" else ".wav"
                            src = tmp / f"clip{ext}"
                            src.write_bytes(data)
                            dst = base / rel / f"{label}.wav"
                            dst.parent.mkdir(parents=True, exist_ok=True)
                            r = vgm._run("-i", "-o", str(dst), str(src))
                            if r.returncode != 0 or not dst.is_file():
                                raise ValueError("vgmstream no pudo leerlo (puede estar cifrado o en una variante desconocida)")
                            mapping[dst.relative_to(base).as_posix()] = {"source": rel.as_posix(), "path_id": path_id, "target": "unity"}
                            done += 1
                        except (OSError, ValueError) as e:
                            failed.append((f"{rel.as_posix()}: {name}", str(e)))
                except Exception as e:  # archivo de Unity que UnityPy no pudo abrir
                    failed.append((rel.as_posix(), f"No se pudo abrir: {type(e).__name__}"))
                if progress:
                    progress(n, len(items))
    finally:
        base.mkdir(parents=True, exist_ok=True)
        (base / valve.MAP_FILE).write_text(json.dumps(mapping, ensure_ascii=False, indent=1), "utf-8")
    return done, failed


# --- instalar ---

_FSB_RATES = (4000, 8000, 11000, 11025, 16000, 22050, 24000, 32000, 44100, 48000, 96000)


def fsb5_pcm16(pcm: bytes, channels: int, rate: int, samples: int) -> bytes:
    """Un banco FSB5 con un solo sonido PCM de 16 bits (el formato que usa Unity para audio sin comprimir)."""
    if channels not in (1, 2):
        raise ValueError("Audio con más de 2 canales: todavía no se puede reemplazar")
    data = pcm.ljust((len(pcm) + 31) // 32 * 32, b"\0")
    extra = rate not in _FSB_RATES
    raw = (int(extra)) | ((_FSB_RATES.index(rate) if not extra else 8) << 1) | ((channels - 1) << 5) | (samples << 34)
    sample_header = struct.pack("<Q", raw)
    if extra:  # frecuencia que no está en la tabla: va en un bloque extra (tipo 2)
        sample_header += struct.pack("<II", (4 << 1) | (2 << 25), rate)
    head = b"FSB5" + struct.pack("<IIIIII", 1, 1, len(sample_header), 0, len(data), 2)
    return head.ljust(0x3C, b"\0") + sample_header + data


def replace_clips(container: Path, voices: dict[int, Path]) -> bytes:
    """El archivo de Unity con esos AudioClips cambiados por las voces nuevas (en PCM). Devuelve los bytes nuevos."""
    import UnityPy
    from UnityPy.streams import EndianBinaryReader

    from revoz.core import embedded

    env = UnityPy.load(str(container))
    resources: dict[str, bytearray] = {}
    holder = env.file
    for obj in env.objects:
        if obj.type.name != "AudioClip" or obj.path_id not in voices:
            continue
        clip = obj.read()
        res = clip.m_Resource
        name = res.m_Source.split("/")[-1] if res.m_Source else ""
        files = getattr(holder, "files", {})
        if name not in files:
            raise ValueError("Este AudioClip no guarda el sonido en un .resource: todavía no se puede reemplazar")
        buf = resources.setdefault(name, bytearray(files[name].bytes))
        channels, rate = int(clip.m_Channels or 1), int(clip.m_Frequency or 44100)
        samples = max(1, round(float(clip.m_Length or 0) * rate))
        pcm = embedded._pcm16(voices[obj.path_id], rate, channels, samples).tobytes()
        bank = fsb5_pcm16(pcm, channels, rate, samples)
        offset = (len(buf) + 15) // 16 * 16
        buf.extend(b"\0" * (offset - len(buf)))
        buf.extend(bank)
        res.m_Offset, res.m_Size = offset, len(bank)
        clip.m_CompressionFormat = 0  # PCM
        clip.m_BitsPerSample = 16
        clip.save()
    for name, buf in resources.items():
        old = holder.files[name]
        new = EndianBinaryReader(bytes(buf))
        new.flags = getattr(old, "flags", 0)
        holder.files[name] = new
    holder.mark_changed()
    return holder.save(packer="original") if hasattr(holder, "dataflags") else holder.save()
