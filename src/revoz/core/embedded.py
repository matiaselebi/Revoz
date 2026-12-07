"""WAV metidos dentro de paquetes que Revoz no conoce (ej. los .rpe de Marc Ecko's Getting Up).

Muchos juegos guardan sus diálogos como archivos WAV comunes, uno detrás de otro, dentro de un paquete propio.
Sin saber nada del paquete se pueden encontrar (cada uno empieza con "RIFF....WAVE") y sacar.

Para instalar la voz traducida de vuelta se reemplaza cada WAV **en el mismo lugar y con el mismo tamaño exacto**:
misma cabecera, misma cantidad de muestras, mismo formato (PCM o IMA/MS ADPCM). Así el índice del paquete sigue
siendo válido sin tocarlo. Si la voz nueva es más corta se completa con silencio; si es más larga, se corta.
"""

from __future__ import annotations

import json
import os
import re
import struct
from dataclasses import dataclass
from pathlib import Path

from revoz.core import valve

PROBE_BYTES = 1 << 20  # para detectar el paquete alcanza con mirar el primer MB
MIN_SIZE = 256 * 1024
PCM, MS_ADPCM, IMA_ADPCM, EXTENSIBLE = 0x0001, 0x0002, 0x0011, 0xFFFE
WWISE_COMPRESSED = {0xFFFF: "Vorbis", 0x3040: "Opus", 0x3041: "Opus"}


@dataclass
class Item:
    path: Path  # el paquete
    count: int  # WAV encontrados en el primer MB (aproximado, para mostrar)
    size: int


@dataclass
class Patch:
    """Dónde va un audio dentro de un paquete del juego (para instalar en el lugar)."""

    container: Path
    offset: int
    size: int
    kind: str = "riff"  # "riff": un WAV completo; "pcm16": muestras sueltas (ej. dentro de un banco FMOD)
    channels: int = 1
    rate: int = 44100


def riffs(data: bytes, base: int = 0) -> list[tuple[int, int]]:
    """(posición, tamaño) de cada WAV completo dentro de los bytes."""
    out, pos = [], 0
    while (i := data.find(b"RIFF", pos)) >= 0:
        if data[i + 8 : i + 12] == b"WAVE":
            size = struct.unpack_from("<I", data, i + 4)[0] + 8
            if 44 <= size and i + size <= len(data):
                out.append((base + i, size))
                pos = i + size
                continue
        pos = i + 4
    return out


def names(data: bytes, found: list[tuple[int, int]]) -> dict[int, str]:
    """Nombre de cada WAV según la tabla del paquete, si la tiene: busca dónde está anotada su posición
    y toma el texto que hay antes (ej. "an1100"). Sin tabla reconocible, devuelve {}."""
    if not found:
        return {}
    table = data[: found[0][0]]  # la tabla suele estar antes del primer audio
    # Para cada audio: los textos que hay en los 64 bytes antes de donde está anotada su posición, con su distancia.
    candidates: dict[int, dict[int, str]] = {}
    where: dict[int, int] = {}  # offset del audio -> dónde está anotado en la tabla
    for offset, _ in found:
        k = table.find(struct.pack("<I", offset))
        if k < 0:
            continue
        where[offset] = k
        start = max(0, k - 64)
        for m in re.finditer(rb"[A-Za-z][A-Za-z0-9_\-]{2,31}(?=\0)", table[start:k]):
            word = m.group().decode("ascii")
            for j in range(len(word) - 2):  # el texto puede venir pegado a bytes del registro anterior
                if word[j].isalpha():
                    candidates.setdefault(offset, {})[k - (start + m.start() + j)] = word[j:]
    # El nombre está siempre a la misma distancia (la que aparece en casi todos los audios)
    # y cambia de un audio a otro (la basura se repite igual).
    scores = {}
    for dist in {d for c in candidates.values() for d in c}:
        values = [c[dist] for c in candidates.values() if dist in c]
        aligned = sum((where[o] - dist) % 4 == 0 for o, c in candidates.items() if dist in c)  # los campos van de a 4 bytes
        scores[dist] = (len(values), len(set(values)), aligned)
    if not scores:
        return {}
    top = max(s[0] for s in scores.values())
    near = [d for d, s in scores.items() if s[0] >= top * 0.97]  # casi todos los audios lo tienen
    # el que cambia de un audio a otro (la basura se repite), empieza alineado y, a igualdad, el más largo
    best = max(near, key=lambda d: (scores[d][1] >= top * 0.9, scores[d][2], d))
    best_score = scores[best][1]
    if best is None or best_score < max(2, len(found) // 4):
        return {}
    return {offset: c[best] for offset, c in candidates.items() if best in c}


def _group(name: str) -> str:
    """Las letras del principio del nombre ("an1100" -> "an"): suelen indicar el personaje."""
    import re

    m = re.match(r"[A-Za-z]+", name)
    return m.group(0).lower() if m else ""


def count_in(path: Path, size: int | None = None) -> int:
    """Cuántos WAV hay en el primer MB de un archivo (0 si no parece un paquete con WAV adentro).
    Para ir rápido mira primero 256 KB (en los paquetes reales el primer WAV aparece antes) y sigue solo si hay uno."""
    try:
        if (path.stat().st_size if size is None else size) < MIN_SIZE:
            return 0
        with open(path, "rb") as f:
            head = f.read(PROBE_BYTES // 4)
            if head[:4] == b"RIFF" or head.count(b"RIFF") != 1:
                pass  # un WAV común, ninguno o ya varios: alcanza con esto
            else:
                head += f.read(PROBE_BYTES - len(head))
    except OSError:
        return 0
    if head[:4] == b"RIFF":  # un WAV común, no un paquete
        return 0
    n, pos = 0, 0
    while (i := head.find(b"RIFF", pos)) >= 0:
        n += head[i + 8 : i + 12] == b"WAVE"
        pos = i + 4
    return n if n >= 2 else 0


def find(game_path: Path) -> list[Item]:
    from revoz.core import scan

    items = []
    for dirpath, dirs, names in os.walk(game_path, onerror=lambda e: None):
        if Path(dirpath) == game_path:
            dirs[:] = [d for d in dirs if d.lower() != valve.FOLDER.lower()]
        for n in names:
            p = Path(dirpath, n)
            hit = scan.identify(p)
            if hit and hit[0].startswith(scan.EMBEDDED):
                items.append(Item(p, count_in(p), p.stat().st_size))
    return sorted(items, key=lambda i: str(i.path).lower())


def extract(game_path: Path, items: list[Item], out_dir: Path | None = None, progress=None) -> tuple[int, list[tuple[str, str]]]:
    """Saca cada WAV a <juego>/Revoz/<paquete>/0001.wav… (convertido a PCM para escucharlo y transcribirlo)."""
    import tempfile

    from revoz.core import fit

    base = out_dir or valve.extract_dir(game_path)
    mapping = valve.load_map(base)
    done, failed = 0, []
    try:
        with tempfile.TemporaryDirectory(prefix="revoz_wav_") as tmp_name:
            tmp = Path(tmp_name) / "x.wav"
            for n, item in enumerate(items, 1):
                rel = item.path.relative_to(game_path)
                try:
                    data = item.path.read_bytes()
                    found = riffs(data)
                    if not found:
                        raise ValueError("No se encontró audio adentro")
                    named = names(data, found)
                    for k, (offset, size) in enumerate(found, 1):
                        name = named.get(offset, "")
                        group = _group(name)  # una carpeta por personaje, si el paquete trae nombres
                        dst = base / rel / group / (f"{k:04d}_{name}.wav" if name else f"{k:04d}.wav")
                        tmp.write_bytes(data[offset : offset + size])
                        try:
                            fit.process(tmp, dst)  # a PCM 16 bits: lo lee cualquier reproductor y Whisper
                        except Exception:
                            failed.append((f"{rel.as_posix()} #{k}", "Formato de WAV que no se pudo leer"))
                            continue
                        mapping[dst.relative_to(base).as_posix()] = {
                            "source": rel.as_posix(), "offset": offset, "size": size, "target": "patch",
                        }  # fmt: skip
                        done += 1
                except (OSError, ValueError) as e:
                    failed.append((rel.as_posix(), str(e)))
                if progress:
                    progress(n, len(items))
    finally:
        base.mkdir(parents=True, exist_ok=True)
        (base / valve.MAP_FILE).write_text(json.dumps(mapping, ensure_ascii=False, indent=1), "utf-8")
    return done, failed


# --- reemplazo con el mismo tamaño ---


def _chunks(riff: bytes) -> dict[bytes, tuple[int, int]]:
    """{id: (inicio de los datos, largo)} de los bloques del WAV."""
    out, pos = {}, 12
    while pos + 8 <= len(riff):
        cid, size = riff[pos : pos + 4], struct.unpack_from("<I", riff, pos + 4)[0]
        out.setdefault(cid, (pos + 8, size))
        pos += 8 + size + (size & 1)
    return out


def same_size(original: bytes, voice: Path) -> bytes:
    """Un WAV con la voz nueva idéntico en tamaño y cabecera al original (para reemplazarlo dentro del paquete)."""
    import av
    import numpy as np

    chunks = _chunks(original)
    if b"fmt " not in chunks or b"data" not in chunks:
        raise ValueError("WAV sin cabecera reconocible")
    f0, _ = chunks[b"fmt "]
    tag, channels, rate = struct.unpack_from("<HHI", original, f0)
    block_align, bits = struct.unpack_from("<HH", original, f0 + 12)
    d0, dlen = chunks[b"data"]
    dlen = min(dlen, len(original) - d0)
    if tag == EXTENSIBLE and struct.unpack_from("<H", original, f0 + 24)[0] == PCM:  # PCM con cabecera extendida
        tag = PCM
    if tag in WWISE_COMPRESSED:
        raise ValueError(f"Audio Wwise {WWISE_COMPRESSED[tag]}: para reemplazarlo hace falta el programa de Wwise (todavía no se puede)")
    if tag == PCM and bits in (8, 16):
        width = bits // 8
        total = dlen // (channels * width)
    elif tag in (IMA_ADPCM, MS_ADPCM):
        if tag == IMA_ADPCM:
            per_block = (block_align - 4 * channels) * 8 // (4 * channels) + 1
        else:
            per_block = (block_align - 7 * channels) * 8 // (4 * channels) + 2
        total = (dlen // block_align) * per_block
    else:
        raise ValueError(f"Formato de audio 0x{tag:04x}: todavía no se puede reemplazar")

    layout = "mono" if channels == 1 else "stereo"
    pcm = _pcm16(voice, rate, channels, total)

    if tag == PCM:
        data = (pcm.astype(np.int16).tobytes() if bits == 16 else ((pcm.astype(np.int32) >> 8) + 128).astype(np.uint8).tobytes())
    else:
        data = _adpcm(pcm.astype(np.int16), "adpcm_ima_wav" if tag == IMA_ADPCM else "adpcm_ms", rate, layout, block_align, per_block, channels)
    data = data[:dlen].ljust(dlen, b"\0")
    return original[:d0] + data + original[d0 + dlen :]


def _pcm16(voice: Path, rate: int, channels: int, total: int):
    """La voz nueva en la frecuencia y canales pedidos, como enteros de 16 bits, con exactamente `total` muestras
    por canal (se completa con silencio o se corta)."""
    import av
    import numpy as np

    if channels > 2:
        raise ValueError("Audio con más de 2 canales: todavía no se puede reemplazar")
    layout = "mono" if channels == 1 else "stereo"
    pieces = []
    with av.open(str(voice)) as c:
        resampler = av.AudioResampler(format="s16", layout=layout, rate=rate)
        for frame in c.decode(c.streams.audio[0]):
            for out in resampler.resample(frame):
                pieces.append(out.to_ndarray().reshape(-1))
        for out in resampler.resample(None):
            pieces.append(out.to_ndarray().reshape(-1))
    pcm = np.concatenate(pieces) if pieces else np.zeros(0, np.int16)
    return np.pad(pcm[: total * channels], (0, max(0, total * channels - len(pcm)))).astype(np.int16)


def raw_pcm16(voice: Path, size: int, channels: int, rate: int) -> bytes:
    """Muestras PCM de 16 bits que ocupan exactamente `size` bytes (para bancos FMOD sin comprimir)."""
    total = size // (2 * channels)
    return _pcm16(voice, rate, channels, total).tobytes().ljust(size, b"\0")


def _adpcm(pcm, codec: str, rate: int, layout: str, block_align: int, per_block: int, channels: int) -> bytes:
    import av

    ctx = av.CodecContext.create(codec, "w")
    ctx.sample_rate, ctx.layout, ctx.format = rate, layout, "s16"
    ctx.options = {"block_size": str(block_align)}
    ctx.open()
    if ctx.frame_size != per_block:
        raise ValueError("No se pudo armar el ADPCM con el mismo tamaño de bloque")
    out = bytearray()
    step = per_block * channels
    for i in range(0, len(pcm), step):
        chunk = pcm[i : i + step]
        if len(chunk) < step:
            chunk = __import__("numpy").pad(chunk, (0, step - len(chunk)))
        frame = av.AudioFrame.from_ndarray(chunk.reshape(1, -1), format="s16", layout=layout)
        frame.sample_rate = rate
        for p in ctx.encode(frame):
            out += bytes(p)
    for p in ctx.encode(None):
        out += bytes(p)
    return bytes(out)
