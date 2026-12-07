"""Lector incluido para los paquetes `.pck` de Godot 3 y 4 (también el que viene pegado al final del `.exe`).

Cómo están armados:
- Cabecera "GDPC", versión del paquete (1: Godot 3, 2: Godot 4, 3: Godot 4.4+), versión del motor, banderas
  (directorio cifrado, posiciones relativas) y dónde empiezan los datos. Después, la lista: ruta (`res://…`),
  posición, tamaño, MD5 y banderas de cada archivo. Los cifrados no se leen (la clave está en el juego).
- Los audios que el juego importó no están como .ogg/.wav sino como recursos de Godot ("RSRC"):
  `.oggstr` (Godot 3: el .ogg entero adentro), `.oggvorbisstr` (Godot 4: los paquetes Vorbis sueltos, se vuelve
  a armar el .ogg), `.mp3str` (el .mp3 entero) y `.sample` (PCM: se arma un .wav). El nombre original sale del
  archivo `.import` que acompaña a cada uno (`source_file="res://voces/npc1.ogg"`).

Para instalar se vuelve a armar el `.pck` con los audios nuevos (con copia del original antes). Los que vienen
pegados al `.exe` y los `.oggvorbisstr` por ahora solo se extraen.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import struct
import wave
from dataclasses import dataclass
from pathlib import Path

MAGIC = b"GDPC"
DIR_ENCRYPTED, REL_FILEBASE, SPARSE = 1, 2, 4
FILE_ENCRYPTED = 1
AUDIO = (".ogg", ".wav", ".mp3", ".opus", ".flac")
IMPORTED = {".oggstr": ".ogg", ".oggvorbisstr": ".ogg", ".mp3str": ".mp3", ".sample": ".wav"}
WRITABLE = AUDIO + (".oggstr", ".mp3str", ".sample")  # lo que se sabe volver a escribir


@dataclass
class Entry:
    raw_path: bytes  # tal cual está en el paquete (con relleno de ceros)
    path: str  # sin "res://"
    pos: int  # posición absoluta en el archivo
    size: int
    md5: bytes
    flags: int


@dataclass
class Pack:
    start: int  # dónde empieza el paquete (0, o más adelante si está pegado a un .exe)
    version: int
    engine: tuple[int, int, int]
    flags: int
    entries: list[Entry]


def pack_start(path: Path) -> int | None:
    """Dónde empieza el paquete: al principio de un .pck, o al final de un .exe ("GDPC" al final y su tamaño)."""
    with open(path, "rb") as f:
        if f.read(4) == MAGIC:
            return 0
        f.seek(0, os.SEEK_END)
        end = f.tell()
        if end < 16:
            return None
        f.seek(end - 12)
        size, magic = struct.unpack("<Q4s", f.read(12))
        start = end - 12 - size
        if magic != MAGIC or start < 0:
            return None
        f.seek(start)
        return start if f.read(4) == MAGIC else None


def read_pack(path: Path) -> Pack:
    start = pack_start(path)
    if start is None:
        raise ValueError("No es un paquete de Godot")
    with open(path, "rb") as f:
        f.seek(start + 4)
        version, major, minor, patch = struct.unpack("<4I", f.read(16))
        flags, base = 0, start
        if version >= 2:
            flags, base = struct.unpack("<IQ", f.read(12))
            if version >= 3 or flags & REL_FILEBASE:
                base += start
        if version >= 3:
            f.seek(struct.unpack("<Q", f.read(8))[0] + start)  # el directorio puede estar al final
        elif version in (1, 2):
            f.read(64)  # reservado
        else:
            raise ValueError("Versión de paquete de Godot desconocida")
        if flags & DIR_ENCRYPTED:
            raise ValueError("La lista del paquete de Godot está cifrada")
        if flags & SPARSE:
            raise ValueError("Paquete de Godot con los archivos afuera: todavía no se lee")
        entries = []
        for _ in range(struct.unpack("<I", f.read(4))[0]):
            raw = f.read(struct.unpack("<I", f.read(4))[0])
            pos, size = struct.unpack("<QQ", f.read(16))
            md5 = f.read(16)
            file_flags = struct.unpack("<I", f.read(4))[0] if version >= 2 else 0
            name = raw.rstrip(b"\0").decode("utf-8", "replace").removeprefix("res://")
            # Godot 3 guarda posiciones absolutas (al pegarlo al .exe las corrige); Godot 4, desde la base
            entries.append(Entry(raw, name, pos + (0 if version == 1 else base), size, md5, file_flags))
    return Pack(start, version, (major, minor, patch), flags, entries)


def read(path: Path, entry: Entry) -> bytes:
    if entry.flags & FILE_ENCRYPTED:
        raise ValueError("Archivo cifrado dentro del paquete de Godot")
    with open(path, "rb") as f:
        f.seek(entry.pos)
        return f.read(entry.size)


def sources(path: Path, pack: Pack) -> dict[str, str]:
    """{recurso importado: archivo original}, de los `.import` (`source_file="res://voces/npc1.ogg"`)."""
    out = {}
    for e in pack.entries:
        if not e.path.endswith(".import") or e.size > 65536:
            continue
        text = read(path, e).decode("utf-8", "replace")
        source = re.search(r'^source_file="res://([^"]+)"', text, re.M)
        original = source.group(1) if source else e.path[: -len(".import")]
        for dest in re.findall(r'^path(?:\.\w+)?="res://([^"]+)"', text, re.M):
            out[dest] = original
    return out


def members_of(pack: Pack, names: dict[str, str]) -> dict[str, str]:
    """{nombre al extraer: ruta en el paquete} de los audios: sueltos con su ruta, importados con la del original."""
    out = {}
    for e in pack.entries:
        low = e.path.lower()
        ext = next((new for old, new in IMPORTED.items() if low.endswith(old)), None)
        if ext:
            original = names.get(e.path) or re.sub(r"-[0-9a-f]{32}$", "", Path(e.path).stem)
            out[str(Path(original).with_suffix(ext).as_posix())] = e.path
        elif low.endswith(AUDIO):
            out[e.path] = e.path
    return out


# --- recursos binarios de Godot ("RSRC") ---

NIL, BOOL, INT, FLOAT, STRING = 1, 2, 3, 4, 5
OBJECT, DICTIONARY, ARRAY, RAW_ARRAY, INT_ARRAY, REAL_ARRAY = 24, 26, 30, 31, 32, 33
INT64, DOUBLE, STRING_NAME, INT64_ARRAY, FLOAT64_ARRAY = 40, 41, 44, 48, 49


@dataclass
class Prop:
    value: object
    start: int  # dónde empieza el valor (después de su tipo)
    end: int


class _Reader:
    def __init__(self, data: bytes) -> None:
        if data[:4] != b"RSRC":
            raise ValueError("Recurso de Godot comprimido o desconocido: todavía no se lee")
        self.d = data
        big, self.real64, self.major = struct.unpack_from("<3I", data, 4)
        if big:
            raise ValueError("Recurso de Godot de consola (big-endian): todavía no se lee")
        self.p = 24
        self.type = self.string()
        self.p += 8  # metadatos de importación
        flags = 0
        if self.major >= 4:  # banderas, uid, clase de script (si hay) y 11 reservados
            flags = self.u32()
            self.p += 8
            if flags & 8:
                self.string()
            self.p += 44
        else:  # 14 reservados
            self.p += 56
        self.names = [self.string() for _ in range(self.u32())]
        for _ in range(self.u32()):  # recursos externos
            self.string(), self.string()
            if flags & 2:
                self.p += 8
        self.offsets = []
        for _ in range(self.u32()):
            self.string()
            self.offsets.append(struct.unpack_from("<Q", data, self.p)[0])
            self.p += 8

    def u32(self) -> int:
        self.p += 4
        return struct.unpack_from("<I", self.d, self.p - 4)[0]

    def string(self) -> str:
        n = self.u32()
        self.p += n
        return self.d[self.p - n : self.p].rstrip(b"\0").decode("utf-8", "replace")

    def name(self) -> str:
        n = self.u32()
        if n & 0x80000000:
            self.p += n & 0x7FFFFFFF
            return self.d[self.p - (n & 0x7FFFFFFF) : self.p].rstrip(b"\0").decode("utf-8", "replace")
        return self.names[n]

    def value(self):
        kind = self.u32()
        real = 8 if self.real64 else 4
        fixed = {NIL: 0, BOOL: 4, INT: 4, FLOAT: real, INT64: 8, DOUBLE: 8, 10: 2 * real, 12: 3 * real, 20: 16}
        if kind in fixed:
            raw = self.d[self.p : self.p + fixed[kind]]
            self.p += fixed[kind]
            if kind in (BOOL, INT):
                return struct.unpack("<i", raw)[0]
            if kind == INT64:
                return struct.unpack("<q", raw)[0]
            if kind in (FLOAT, DOUBLE):
                return struct.unpack("<d" if len(raw) == 8 else "<f", raw)[0]
            return raw
        if kind in (STRING, STRING_NAME):
            return self.string()
        if kind == OBJECT:
            sub = self.u32()
            if sub == 1:
                return (self.string(), self.string())
            return ("int", self.u32()) if sub in (2, 3) else None
        if kind in (ARRAY, DICTIONARY):
            n = (self.u32() & 0x7FFFFFFF) * (2 if kind == DICTIONARY else 1)
            return [self.value() for _ in range(n)]
        sizes = {RAW_ARRAY: 1, INT_ARRAY: 4, REAL_ARRAY: real, INT64_ARRAY: 8, FLOAT64_ARRAY: 8}
        if kind in sizes:
            n = self.u32() * sizes[kind]
            raw = self.d[self.p : self.p + n]
            self.p += n + (-n % 4 if kind == RAW_ARRAY else 0)
            return raw if kind == RAW_ARRAY else [x[0] for x in struct.iter_unpack("<q" if sizes[kind] == 8 else "<i", raw)]
        raise ValueError(f"Recurso de Godot con un tipo de dato que todavía no se lee ({kind})")

    def resources(self) -> list[tuple[str, dict[str, Prop]]]:
        out = []
        for offset in self.offsets:
            self.p = offset
            rtype, props = self.string(), {}
            for _ in range(self.u32()):
                name = self.name()
                start = self.p
                props[name] = Prop(self.value(), start, self.p)
            out.append((rtype, props))
        return out


def _props(data: bytes, wanted: str) -> dict[str, Prop]:
    """Las propiedades del recurso que tiene `wanted` (ej. "data", "packet_data")."""
    for _, props in _Reader(data).resources():
        if wanted in props:
            return props
    raise ValueError("El recurso de Godot no trae el audio")


def _ogg_end(data: bytes, start: int) -> int:
    """Dónde termina el .ogg que empieza en start (recorre las páginas hasta la última)."""
    p = start
    while data[p : p + 4] == b"OggS":
        segments = data[p + 26]
        last = data[p + 5] & 4
        p += 27 + segments + sum(data[p + 27 : p + 27 + segments])
        if last:
            break
    return p


_CRC = []
for _i in range(256):
    _r = _i << 24
    for _ in range(8):
        _r = ((_r << 1) ^ 0x04C11DB7) if _r & 0x80000000 else _r << 1
    _CRC.append(_r & 0xFFFFFFFF)


def _crc(data: bytes) -> int:
    crc = 0
    for b in data:
        crc = ((crc << 8) & 0xFFFFFFFF) ^ _CRC[((crc >> 24) ^ b) & 0xFF]
    return crc


def ogg_from_pages(pages: list[list[bytes]], granules: list[int]) -> bytes:
    """Un .ogg con los paquetes Vorbis de cada página (así los guarda Godot 4)."""
    out = bytearray()
    for k, packets in enumerate(pages):
        lacing = bytearray()
        for packet in packets:
            lacing += b"\xff" * (len(packet) // 255) + bytes([len(packet) % 255])
        if len(lacing) > 255:  # ponytail: Godot no arma páginas tan grandes; partirlas si aparece alguna
            raise ValueError("Página Ogg demasiado grande")
        kind = (2 if k == 0 else 0) | (4 if k == len(pages) - 1 else 0)
        page = bytearray(b"OggS\0" + bytes([kind]) + struct.pack("<qIII", granules[k], 0x52564F5A, k, 0))
        page += bytes([len(lacing)]) + lacing + b"".join(packets)
        struct.pack_into("<I", page, 22, _crc(page))
        out += page
    return bytes(out)


def to_audio(inner: str, data: bytes) -> bytes:
    """El audio listo para escuchar (.ogg, .mp3 o .wav) de un archivo del paquete."""
    low = inner.lower()
    if low.endswith(AUDIO):
        return data
    if low.endswith(".oggvorbisstr"):  # Godot 4: paquetes por página, se vuelve a armar el .ogg
        props = _props(data, "packet_data")
        return ogg_from_pages(props["packet_data"].value, props["granule_positions"].value)
    props = _props(data, "data")
    audio = props["data"].value
    if low.endswith((".oggstr", ".mp3str")):
        return audio[: _ogg_end(audio, 0)] if audio[:4] == b"OggS" else audio
    fmt = props["format"].value if "format" in props else 0
    if fmt not in (0, 1):
        raise ValueError("Audio de Godot comprimido (IMA ADPCM o QOA): todavía no se lee")
    if fmt == 0:  # Godot guarda 8 bits con signo; WAV, sin signo
        audio = bytes(b ^ 0x80 for b in audio)
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(2 if props.get("stereo") and props["stereo"].value else 1)
        w.setsampwidth(1 if fmt == 0 else 2)
        w.setframerate(props["mix_rate"].value if "mix_rate" in props else 44100)
        w.writeframes(audio)
    return out.getvalue()


def from_audio(inner: str, original: bytes, new: bytes) -> bytes:
    """El archivo del paquete con el audio nuevo (new ya viene en el mismo formato que el extraído)."""
    low = inner.lower()
    if low.endswith(AUDIO):
        return new
    if not low.endswith(WRITABLE):
        raise ValueError("Este audio de Godot todavía no se puede instalar")
    prop = _props(original, "data")["data"]
    if low.endswith(".sample"):
        with wave.open(io.BytesIO(new)) as w:
            new = w.readframes(w.getnframes())
            if w.getsampwidth() == 1:
                new = bytes(b ^ 0x80 for b in new)
    body = struct.pack("<I", len(new)) + new + b"\0" * (-len(new) % 4)
    return original[: prop.start + 4] + body + original[prop.end :]  # +4: el tipo del valor queda igual


def extract(path: Path, out_dir: Path) -> tuple[dict[str, tuple[str, bool]], list[tuple[str, str]]]:
    """Saca los audios a out_dir. Devuelve ({nombre extraído: (ruta en el paquete, se puede instalar)}, [(ruta, motivo)]).
    Se instala rearmando el .pck: no los pegados al .exe ni los `.oggvorbisstr` (todavía)."""
    pack = read_pack(path)
    names = sources(path, pack)
    by_path = {e.path: e for e in pack.entries}
    done, failed = {}, []
    for name, inner in members_of(pack, names).items():
        try:
            audio = to_audio(inner, read(path, by_path[inner]))
        except (ValueError, IndexError, KeyError, struct.error, wave.Error) as e:
            failed.append((inner, str(e)))
            continue
        dst = out_dir / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(audio)
        done[name] = (inner, pack.start == 0 and inner.lower().endswith(WRITABLE))
    return done, failed


def write_pack(path: Path, replace: dict[str, bytes]) -> bytes:
    """El .pck entero con algunos archivos cambiados ({ruta en el paquete: audio nuevo, como el extraído})."""
    pack = read_pack(path)
    if pack.start:
        raise ValueError("El paquete está pegado al .exe: todavía no se puede instalar")
    blobs = []
    for e in pack.entries:
        data = read(path, e)
        if e.path in replace:
            data = from_audio(e.path, data, replace[e.path])
            e.md5 = hashlib.md5(data).digest()
        blobs.append(data)

    def directory(offsets: list[int]) -> bytes:
        out = struct.pack("<I", len(pack.entries))
        for e, data, at in zip(pack.entries, blobs, offsets):
            raw = e.raw_path.rstrip(b"\0")
            raw += b"\0" * (-len(raw) % 4)
            out += struct.pack("<I", len(raw)) + raw + struct.pack("<QQ", at, len(data)) + e.md5
            if pack.version >= 2:
                out += struct.pack("<I", e.flags)
        return out

    def layout(base: int) -> list[int]:  # posición de cada archivo desde base, alineados a 16
        out, at = [], base
        for data in blobs:
            at += -at % 16
            out.append(at)
            at += len(data)
        return out

    head = MAGIC + struct.pack("<4I", pack.version, *pack.engine)
    if pack.version >= 3:  # directorio al final
        base = len(head) + 4 + 8 + 8 + 64
        base += -base % 16
        offsets = [at - base for at in layout(base)]
        body = _join(blobs, layout(base), base)
        head += struct.pack("<IQQ", pack.flags | REL_FILEBASE, base, base + len(body)) + b"\0" * 64
        return head.ljust(base, b"\0") + body + directory(offsets)
    size = len(head) + (12 if pack.version >= 2 else 0) + 64 + len(directory([0] * len(blobs)))
    base = size + (-size % 16)
    absolute = layout(base)
    offsets = absolute if pack.version == 1 else [at - base for at in absolute]
    if pack.version >= 2:
        head += struct.pack("<IQ", pack.flags & ~REL_FILEBASE, base)
    head += b"\0" * 64 + directory(offsets)
    return head.ljust(base, b"\0") + _join(blobs, absolute, base)


def _join(blobs: list[bytes], absolute: list[int], base: int) -> bytes:
    out = bytearray()
    for data, at in zip(blobs, absolute):
        out += b"\0" * (at - base - len(out))
        out += data
    return bytes(out)
