"""Lector incluido para paquetes de Unreal Engine 4 y 5 sin cifrar: `.pak` y IoStore (`.utoc` + `.ucas`).

- `.pak`: al final, un pie con la firma 0x5A6F12E1, la versión y dónde está el índice. El índice tiene el punto de
  montaje y cada archivo (posición, tamaño, compresión). Desde la versión 10 las entradas van "codificadas"
  (un número con banderas) y los nombres en un índice de carpetas aparte.
- IoStore: el `.utoc` lista los pedazos (chunks) y en qué bloques del `.ucas` están; el índice de carpetas
  dice qué archivo es cada pedazo (`.uasset`, `.ubulk`…). Cada bloque dice con qué se comprimió.
- Se leen los bloques sin comprimir y los de zlib. Oodle es una biblioteca privada de Epic: Revoz no la trae, pero
  si en la PC hay una `oo2core_*_win64.dll` (en la carpeta del juego, en una instalación de Unreal Engine o en
  la carpeta `oodle` de los datos de Revoz) la usa para descomprimir. Es compresión, no cifrado. Los índices cifrados no se leen.
- Audio: archivos de Wwise (`.wem`), `.ogg`/`.wav`/`.mp3` sueltos y el audio de los SoundWave en `.ubulk`/`.uexp`
  cuando es Ogg, WAV o Wwise. Bink Audio de Unreal 5: el `.ubulk` (empieza con "SEEK") no trae cabecera; la cabecera
  "UEBA" (28 bytes: canales, frecuencia, muestras) está en el `.uasset` de al lado: se juntan y vgmstream lo lee.
  Por ahora solo se extrae.
"""

from __future__ import annotations

import ctypes
import os
import re
import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path

PAK_MAGIC = 0x5A6F12E1
TOC_MAGIC = b"-==--==--==--==-"
AUDIO = (".wem", ".ogg", ".wav", ".mp3", ".opus", ".flac")
BULK = (".ubulk", ".uexp", ".uptnl")  # datos de los assets: ahí puede estar el audio de un SoundWave
BINKA_HEAD = 28  # cabecera "UEBA" de Bink Audio en Unreal 5
OODLE = "Comprimido con Oodle: hace falta oo2core_*_win64.dll (viene con algunos juegos y con Unreal Engine)"
OODLE_METHODS = ("oodle", "kraken", "mermaid", "selkie", "leviathan")
_oodle = None  # la función de descompresión de la DLL, una vez encontrada


def oodle_places(near: Path | None = None) -> list[Path]:
    """Dónde buscar la DLL de Oodle: la carpeta del juego, la de datos de Revoz y las instalaciones de Unreal Engine."""
    places = []
    if near:
        places.append(near)
    if os.environ.get("APPDATA"):
        places.append(Path(os.environ["APPDATA"]) / "Revoz" / "oodle")
    for root in (os.environ.get("ProgramFiles", r"C:\Program Files"), r"C:\Program Files (x86)"):
        epic = Path(root) / "Epic Games"
        if epic.is_dir():
            places += [p / "Engine" / "Binaries" for p in epic.glob("UE_*")]
    return places


def find_oodle(near: Path | None = None) -> Path | None:
    """La oo2core_*_win64.dll más nueva que haya (oo2core_9 antes que oo2core_8…)."""
    found = []
    for place in oodle_places(near):
        if place.is_dir():
            found += [p for p in place.rglob("oo2core_*win64.dll") if p.is_file()]

    def version(p: Path) -> int:
        number = re.search(r"oo2core_(\d+)", p.name.lower())
        return int(number.group(1)) if number else 0

    return max(found, key=version, default=None)


def use_oodle(near: Path | None = None) -> bool:
    """Carga la DLL de Oodle si hay una (solo la primera vez). True si se puede descomprimir Oodle."""
    global _oodle
    if _oodle is None:
        dll = find_oodle(near)
        if dll is None:
            return False
        try:
            fn = ctypes.WinDLL(str(dll)).OodleLZ_Decompress
        except (OSError, AttributeError):
            return False
        fn.restype = ctypes.c_ssize_t
        fn.argtypes = [ctypes.c_char_p, ctypes.c_ssize_t, ctypes.c_char_p, ctypes.c_ssize_t, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                       ctypes.c_void_p, ctypes.c_ssize_t, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ssize_t, ctypes.c_int]  # fmt: skip

        def decompress(data: bytes, size: int) -> bytes:
            out = ctypes.create_string_buffer(size)
            # (origen, tamaño, destino, tamaño, sin riesgo con datos rotos, sin CRC, sin mensajes, …, fase: todas)
            got = fn(data, len(data), out, size, 1, 0, 0, None, 0, None, None, None, 0, 3)
            if got != size:
                raise ValueError("Bloque Oodle dañado")
            return out.raw

        _oodle = decompress
    return True


@dataclass
class Entry:
    path: str
    pos: int  # pak: dónde empieza la entrada; IoStore: posición dentro de los datos descomprimidos
    size: int  # tamaño descomprimido
    method: str = ""  # "", "zlib", "oodle"…
    blocks: list[tuple[int, int]] = field(default_factory=list)  # pak: (inicio, fin) de cada bloque comprimido
    block_size: int = 0
    encrypted: bool = False


@dataclass
class Container:
    path: Path
    kind: str  # "pak" o "iostore"
    entries: list[Entry]
    # IoStore: bloques (posición en .ucas, tamaño comprimido, tamaño, método) y el tamaño de bloque
    blocks: list[tuple[int, int, int, str]] = field(default_factory=list)
    block_size: int = 0


def _fstring(data: bytes, p: int) -> tuple[str, int]:
    n = struct.unpack_from("<i", data, p)[0]
    p += 4
    if n < 0:  # UTF-16
        return data[p : p - 2 * n].decode("utf-16-le", "replace").rstrip("\0"), p - 2 * n
    return data[p : p + n].decode("utf-8", "replace").rstrip("\0"), p + n


def _clean(mount: str, name: str) -> str:
    return (mount.replace("\\", "/").lstrip("./") + name).lstrip("/")


# --- .pak ---


def _pak_footer(f) -> tuple[int, int, int, bool, list[str]]:
    """(versión, posición del índice, tamaño del índice, índice cifrado, métodos de compresión)."""
    f.seek(0, os.SEEK_END)
    end = f.tell()
    f.seek(max(0, end - 512))
    tail = f.read()
    at = tail.rfind(struct.pack("<I", PAK_MAGIC))
    if at < 17:
        raise ValueError("No es un paquete de Unreal")
    version, index_at, index_size = struct.unpack_from("<IQQ", tail, at + 4)
    encrypted = tail[at - 1] == 1
    names = tail[at + 44 :]  # nombres de compresión: de a 32 bytes (versión 8 en adelante)
    methods = [names[k : k + 32].split(b"\0")[0].decode("latin-1").lower() for k in range(0, len(names) - 31, 32)]
    return version, index_at, index_size, encrypted, methods


def _pak_entry_header_size(version: int, compressed: bool, blocks: int) -> int:
    """Lo que ocupa la copia de la entrada que Unreal escribe antes de cada archivo."""
    size = 8 + 8 + 8 + 4 + 20  # posición, tamaños, compresión, hash
    if version == 8:
        size -= 3  # la versión 8 guardó la compresión en 1 byte
    if version < 2:
        size += 8  # fecha
    if version >= 3:
        size += 1 + 4 + (4 + 16 * blocks if compressed else 0)  # banderas, tamaño de bloque, bloques
    return size


def _decode_entry(data: bytes, p: int, version: int, methods: list[str], path: str) -> tuple[Entry, int]:
    """Entrada "codificada" (versión 10 en adelante)."""
    value = struct.unpack_from("<I", data, p)[0]
    p += 4
    if value & 0x3F == 0x3F:
        block_size = struct.unpack_from("<I", data, p)[0]
        p += 4
    else:
        block_size = (value & 0x3F) << 11
    method_index = (value >> 23) & 0x3F

    def read(small: bool) -> int:
        nonlocal p
        fmt = "<I" if small else "<Q"
        p += struct.calcsize(fmt)
        return struct.unpack_from(fmt, data, p - struct.calcsize(fmt))[0]

    pos = read(bool(value & (1 << 31)))
    size = read(bool(value & (1 << 30)))
    stored = read(bool(value & (1 << 29))) if method_index else size
    encrypted = bool(value & (1 << 22))
    count = (value >> 6) & 0xFFFF
    header = _pak_entry_header_size(version, method_index != 0, count)
    blocks = []
    if not method_index:  # sin comprimir: un solo tramo después de la copia de la entrada
        blocks = [(header, header + size)]
    elif count == 1 and not encrypted:
        blocks = [(header, header + stored)]
    else:
        start = header
        for _ in range(count):
            n = struct.unpack_from("<I", data, p)[0]
            p += 4
            blocks.append((start, start + n))
            start += n + (-n % 16 if encrypted else 0)
    method = methods[method_index - 1] if method_index and method_index - 1 < len(methods) else ""
    return Entry(path, pos, size, method, blocks, block_size, encrypted), p


def _legacy_entry(data: bytes, p: int, version: int, methods: list[str], path: str) -> tuple[Entry, int]:
    """Entrada completa (versiones 1 a 9, y las que no se pueden codificar)."""
    pos, stored, size = struct.unpack_from("<QQQ", data, p)
    p += 24
    if version == 8:
        method_index = data[p]
        p += 1
    else:
        method_index = struct.unpack_from("<I", data, p)[0]
        p += 4
    if version < 2:
        p += 8  # fecha
    p += 20  # hash
    blocks = []
    if method_index and version >= 3:
        count = struct.unpack_from("<I", data, p)[0]
        p += 4
        for _ in range(count):
            start, end = struct.unpack_from("<QQ", data, p)
            p += 16
            blocks.append((start - (0 if version >= 5 else pos), end - (0 if version >= 5 else pos)))
    encrypted, block_size = False, 0
    if version >= 3:
        encrypted = bool(data[p] & 1)
        block_size = struct.unpack_from("<I", data, p + 1)[0]
        p += 5
    if version < 8:  # antes la compresión era una bandera: 1 zlib, 2 gzip, 4 custom
        method = {0: "", 1: "zlib", 2: "gzip"}.get(method_index, "oodle")
    else:
        method = methods[method_index - 1] if method_index and method_index - 1 < len(methods) else ""
    if not method_index:
        header = _pak_entry_header_size(version, False, 0)
        blocks = [(header, header + stored)]
    return Entry(path, pos, size, method, blocks, block_size, encrypted), p


def read_pak(path: Path) -> Container:
    with open(path, "rb") as f:
        version, index_at, index_size, encrypted, methods = _pak_footer(f)
        if encrypted:
            raise ValueError("El índice del paquete de Unreal está cifrado")
        f.seek(index_at)
        index = f.read(index_size)
        mount, p = _fstring(index, 0)
        count = struct.unpack_from("<i", index, p)[0]
        p += 4
        entries = []
        if version < 10:
            for _ in range(count):
                name, p = _fstring(index, p)
                entry, p = _legacy_entry(index, p, version, methods, _clean(mount, name))
                entries.append(entry)
            return Container(path, "pak", entries)
        p += 8  # semilla del hash de rutas
        if struct.unpack_from("<i", index, p)[0]:
            p += 4 + 8 + 8 + 20  # índice por hash de rutas: no hace falta
        else:
            p += 4
        has_dir = struct.unpack_from("<i", index, p)[0]
        p += 4
        if not has_dir:
            raise ValueError("Paquete de Unreal sin nombres de archivo: todavía no se lee")
        dir_at, dir_size = struct.unpack_from("<QQ", index, p)
        p += 8 + 8 + 20
        encoded_size = struct.unpack_from("<i", index, p)[0]
        p += 4
        encoded = index[p : p + encoded_size]
        p += encoded_size
        plain = []
        for _ in range(struct.unpack_from("<i", index, p)[0]):
            entry, p = _legacy_entry(index, p, version, methods, "")
            plain.append(entry)
        f.seek(dir_at)
        folders = f.read(dir_size)
    q = 4
    for _ in range(struct.unpack_from("<i", folders, 0)[0]):
        folder, q = _fstring(folders, q)
        files = struct.unpack_from("<i", folders, q)[0]
        q += 4
        for _ in range(files):
            name, q = _fstring(folders, q)
            where = struct.unpack_from("<i", folders, q)[0]
            q += 4
            full = _clean(mount, folder + name)
            if where >= 0:
                entry, _ = _decode_entry(encoded, where, version, methods, full)
            elif -where - 1 < len(plain):
                entry = plain[-where - 1]
                entry.path = full
            else:
                continue
            entries.append(entry)
    return Container(path, "pak", entries)


def _inflate(method: str, data: bytes, size: int) -> bytes:
    """Un bloque descomprimido (size: lo que mide descomprimido)."""
    if method == "zlib":
        return zlib.decompress(data)
    if method == "gzip":
        return zlib.decompress(data, 16 + zlib.MAX_WBITS)
    if method in OODLE_METHODS:
        if _oodle is None:
            raise ValueError(OODLE)
        return _oodle(data, size)
    raise ValueError(f"Compresión de Unreal desconocida ({method})")


def read_pak_entry(c: Container, e: Entry) -> bytes:
    if e.encrypted:
        raise ValueError("Archivo cifrado dentro del paquete de Unreal")
    out = bytearray()
    with open(c.path, "rb") as f:
        for start, end in e.blocks:
            f.seek(e.pos + start)
            raw = f.read(end - start)
            full = min(e.block_size or e.size, e.size - len(out))  # el último bloque es más corto
            out += _inflate(e.method, raw, full) if e.method else raw
    return bytes(out[: e.size])


# --- IoStore (.utoc + .ucas) ---


def read_toc(path: Path) -> Container:
    data = path.read_bytes()
    if data[:16] != TOC_MAGIC:
        raise ValueError("No es un índice IoStore de Unreal")
    version = data[16]
    header, count, nblocks, _, nmethods, method_len, block_size, dir_size = struct.unpack_from("<8I", data, 20)
    flags = data[80]
    if flags & 2:
        raise ValueError("El paquete IoStore de Unreal está cifrado")
    seeds = struct.unpack_from("<I", data, 84)[0] if version >= 4 else 0
    loose = struct.unpack_from("<I", data, 96)[0] if version >= 5 else 0
    p = header + 12 * count
    spans = []
    for k in range(count):
        raw = data[p + 10 * k : p + 10 * k + 10]
        spans.append((int.from_bytes(raw[:5], "big"), int.from_bytes(raw[5:], "big")))
    p += 10 * count + 4 * seeds + 4 * loose
    raw_blocks = []
    for k in range(nblocks):
        raw = data[p + 12 * k : p + 12 * k + 12]
        raw_blocks.append((int.from_bytes(raw[:5], "little"), int.from_bytes(raw[5:8], "little"), int.from_bytes(raw[8:11], "little"), raw[11]))
    p += 12 * nblocks
    methods = [data[p + method_len * k : p + method_len * (k + 1)].split(b"\0")[0].decode("latin-1").lower() for k in range(nmethods)]
    p += method_len * nmethods
    if flags & 4:  # firmado: hash del índice, del .ucas y de cada bloque
        size = struct.unpack_from("<i", data, p)[0]
        p += 4 + 2 * size + 20 * nblocks
    blocks = [(at, stored, full, methods[m - 1] if m else "") for at, stored, full, m in raw_blocks]
    entries = []
    if flags & 8 and dir_size:  # índice de carpetas: qué archivo es cada pedazo
        d = data[p : p + dir_size]
        mount, q = _fstring(d, 0)
        n = struct.unpack_from("<i", d, q)[0]
        dirs = [struct.unpack_from("<4I", d, q + 4 + 16 * k) for k in range(n)]
        q += 4 + 16 * n
        n = struct.unpack_from("<i", d, q)[0]
        files = [struct.unpack_from("<3I", d, q + 4 + 12 * k) for k in range(n)]
        q += 4 + 12 * n
        strings = []
        n = struct.unpack_from("<i", d, q)[0]
        q += 4
        for _ in range(n):
            s, q = _fstring(d, q)
            strings.append(s)
        none = 0xFFFFFFFF
        todo = [(0, "")]
        while todo:
            index, prefix = todo.pop()
            name, child, _, first = dirs[index]
            here = prefix + (strings[name] + "/" if name != none else "")
            while first != none:
                fname, first, chunk = files[first]
                if chunk < len(spans):
                    pos, size = spans[chunk]
                    entries.append(Entry(_clean(mount, here + strings[fname]), pos, size))
            while child != none:
                todo.append((child, here))
                child = dirs[child][2]
    return Container(path, "iostore", entries, blocks, block_size)


def read_toc_entry(c: Container, e: Entry) -> bytes:
    if not c.block_size:
        return b""
    out = bytearray()
    first, last = e.pos // c.block_size, (e.pos + max(e.size, 1) - 1) // c.block_size
    with open(c.path.with_suffix(".ucas"), "rb") as f:
        for at, stored, full, method in c.blocks[first : last + 1]:
            f.seek(at)
            raw = f.read(stored)  # ponytail: los bloques cifrados se alinean a 16; acá no hay cifrado
            out += _inflate(method, raw, full)[:full] if method else raw[:full]
    skip = e.pos - first * c.block_size
    return bytes(out[skip : skip + e.size])


# --- lo que usa Revoz ---


def open_container(path: Path) -> Container:
    return read_toc(path) if path.suffix.lower() == ".utoc" else read_pak(path)


def read_entry(c: Container, e: Entry) -> bytes:
    return read_toc_entry(c, e) if c.kind == "iostore" else read_pak_entry(c, e)


def audio_kind(head: bytes) -> str:
    """".ogg", ".wav", ".wem", ".mp3" o "" según cómo empieza."""
    if head[:4] == b"OggS":
        return ".ogg"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        fmt = struct.unpack_from("<H", head, 20)[0] if len(head) >= 22 else 0
        return ".wem" if fmt in (0xFFFF, 0x3040, 0x3041) else ".wav"  # Vorbis u Opus de Wwise: con vgmstream
    if head[:3] == b"ID3":
        return ".mp3"
    return ""


def extract(path: Path, out_dir: Path, game_path: Path | None = None) -> tuple[list[str], list[tuple[str, str]]]:
    """Saca los audios a out_dir (Wwise .wem a WAV con vgmstream). Devuelve ([nombres], [(ruta, motivo)])."""
    from revoz.core import vgm

    c = open_container(path)
    use_oodle(game_path)  # si el juego trae la DLL de Oodle, suele estar en su carpeta
    done, failed = [], []
    by_path = {e.path: e for e in c.entries}
    for e in c.entries:
        low = e.path.lower()
        if not low.endswith(AUDIO + BULK):
            continue
        try:
            data = read_entry(c, e)
        except (ValueError, zlib.error, OSError) as err:
            if low.endswith(AUDIO) or "sound" in low or "audio" in low or "voice" in low:
                failed.append((e.path, str(err)))
            continue
        kind = Path(low).suffix if low.endswith(AUDIO) else audio_kind(data[:256])
        if not kind and low.endswith(".ubulk") and data[:4] == b"SEEK":  # Bink Audio de UE5: la cabecera está en el .uasset
            asset = by_path.get(e.path[: -len(".ubulk")] + ".uasset")
            try:
                head = read_entry(c, asset) if asset else b""
            except (ValueError, zlib.error, OSError) as err:
                failed.append((e.path, str(err)))
                continue
            at = head.find(b"ABEU")  # "UEBA" guardado como número
            if at < 0:
                continue
            data, kind = head[at : at + BINKA_HEAD] + data, ".binka"
        if not kind:
            continue
        name = str(Path(e.path).with_suffix(".wav" if kind in (".wem", ".binka") else kind).as_posix())
        dst = out_dir / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        if kind in (".wem", ".binka"):  # a WAV con vgmstream
            raw = dst.with_name(dst.stem + ".tmp" + kind)
            raw.write_bytes(data)
            try:
                ok = vgm._run("-o", str(dst), str(raw)).returncode == 0 and dst.is_file()
            finally:
                raw.unlink(missing_ok=True)
            if not ok:
                failed.append((e.path, "vgmstream no pudo leerlo"))
                continue
        else:
            dst.write_bytes(data)
        done.append(name)
    return done, failed
