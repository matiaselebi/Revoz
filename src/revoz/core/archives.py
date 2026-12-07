"""Lector incluido para paquetes simples que guardan archivos comunes adentro:

- id Tech 3 y 4 (`.pk3`, `.pk4`: Quake 3, Doom 3, Call of Duty 1 y 2…): son archivos ZIP.
- Ren'Py (`.rpa`: novelas visuales): un índice comprimido y los archivos uno detrás de otro.
- Quake 1 y 2 (`.pak` con firma "PACK"): una tabla de nombres y los archivos.
- CRI AFS (`.afs`: juegos de Sega como Jet Set Radio): una tabla de posiciones y los archivos (Ogg, ADX, WAV…).
- GameMaker (`data.win`, `audiogroupN.dat`): bloques "FORM"; el audio está en el bloque "AUDO" y los nombres en "SOND".
- Bink (`.bik`, `.bk2`: videos de cinemáticas): solo se saca el audio (con FFmpeg), para traducir lo que se dice.
- Ubisoft `.forge` (Assassin's Creed 1): ver revoz.core.forge; se sacan las voces con vgmstream.
- Godot (`.pck`, o pegado al `.exe`): ver revoz.core.godot; se instala rearmando el `.pck`.
- Unreal 4 y 5 (`.pak`, IoStore `.utoc`): ver revoz.core.unreal; por ahora solo se extrae.
- CRI CPK (`.cpk`: juegos japoneses, Sega, Atlus…): tablas "@UTF" con los nombres; algunos archivos van
  comprimidos con CRILAYLA. Las tablas cifradas no se leen. Los ADX y HCA se pasan a WAV.

Los audios de adentro (.ogg, .wav, .mp3, .opus…) se sacan tal cual a <juego>/Revoz/<paquete>/<ruta interna>.

Para instalar la voz traducida no se toca el paquete original:
- Ren'Py usa primero un archivo suelto en la carpeta `game/` antes que el del paquete: la voz va ahí.
- id Tech carga los paquetes en orden alfabético y el último gana: la voz va en `zzz_revoz.pk3` (o `.pk4`).
- AFS: se vuelve a armar el paquete con los audios nuevos (con copia del original antes).
Quake 1 y 2 por ahora solo se extraen.
"""

from __future__ import annotations

import io
import json
import os
import pickle
import re
import struct
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path

from revoz.core import forge, godot, unreal, valve

AUDIO_EXT = (".ogg", ".wav", ".mp3", ".opus", ".flac", ".oga")
OVERRIDE_NAME = "zzz_revoz"  # paquete extra de id Tech: carga último, así gana sobre los originales
FORMATS = ("id Tech (.pk3)", "id Tech (.pk4)", "Ren'Py (.rpa)", "Quake (.pak)", "CRI (.afs)", "GameMaker", "Bink (video)", "Ubisoft (.forge)", "CRI (.cpk)", "Godot (.pck)", "Unreal (.pak)", "Unreal IoStore",
           "Unreal (.pak) con Oodle", "Unreal IoStore con Oodle")


@dataclass
class Item:
    path: Path  # el paquete
    fmt: str
    size: int


@dataclass
class AfsEntry:
    """Destino para instalar: un archivo dentro de un paquete AFS (por su número en la tabla)."""

    container: Path
    index: int


@dataclass
class ForgeEntry:
    """Destino para instalar: una voz dentro de un `.forge` de Assassin's Creed 1 (por su nombre)."""

    container: Path
    index: str


@dataclass
class GodotEntry:
    """Destino para instalar: un archivo dentro de un `.pck` de Godot (por su ruta en el paquete)."""

    container: Path
    index: str


@dataclass
class GmEntry:
    """Destino para instalar: un audio dentro de un audiogroupN.dat de GameMaker (por su número)."""

    container: Path
    index: int


@dataclass
class ZipEntry:
    """Destino para instalar: un archivo dentro del paquete extra de id Tech."""

    container: Path  # zzz_revoz.pk3 (puede no existir todavía)
    inner: str


def identify(path: Path, head: bytes) -> str | None:
    """Formato de un paquete según su firma (lo usa el escáner)."""
    suffix = path.suffix.lower()
    if head[:4] == b"PK\x03\x04" and suffix in (".pk3", ".pk4"):
        return f"id Tech ({suffix})"
    if head[:8] in (b"RPA-3.0 ", b"RPA-2.0 "):
        return "Ren'Py (.rpa)"
    if head[:4] == b"PACK" and suffix == ".pak":
        return "Quake (.pak)"
    if head[:4] == b"AFS\0":
        return "CRI (.afs)"
    if head[:4] == b"FORM" and (suffix == ".win" or (suffix == ".dat" and path.stem.lower().startswith("audiogroup"))):
        return "GameMaker"
    if head[:3] in (b"BIK", b"KB2") and suffix in (".bik", ".bk2"):
        return "Bink (video)"
    return None


# --- leer cada formato: lista de (ruta interna, posición, tamaño, prefijo) o miembros del ZIP ---


class _SafeUnpickler(pickle.Unpickler):
    """El índice de Ren'Py viene en formato pickle, que puede ejecutar código: solo se aceptan datos simples."""

    SAFE_TYPES = {"bytes": bytes, "bytearray": bytearray, "str": str, "unicode": str, "int": int, "long": int,
                  "list": list, "tuple": tuple, "dict": dict, "set": set, "frozenset": frozenset}  # fmt: skip

    def find_class(self, module, name):
        if (module, name) == ("_codecs", "encode"):  # así guarda Python 3 los bytes en pickles viejos
            import codecs

            return codecs.encode
        if module in ("builtins", "__builtin__") and name in self.SAFE_TYPES:  # tipos de datos: no ejecutan nada
            return self.SAFE_TYPES[name]
        raise pickle.UnpicklingError(f"El índice del paquete pide {module}.{name}: no se abre por seguridad")


def rpa_index(path: Path) -> dict[str, tuple[int, int, bytes]]:
    """{ruta interna: (posición, tamaño, prefijo)} de un .rpa."""
    with open(path, "rb") as f:
        header = f.readline(200).decode("latin-1").split()
        if not header or header[0] not in ("RPA-3.0", "RPA-2.0"):
            raise ValueError("No es un paquete de Ren'Py")
        offset = int(header[1], 16)
        key = int(header[2], 16) if header[0] == "RPA-3.0" and len(header) > 2 else 0
        f.seek(offset)
        raw = zlib.decompress(f.read())
    index = _SafeUnpickler(io.BytesIO(raw), encoding="bytes").load()
    out = {}
    for name, parts in index.items():
        name = name.decode("utf-8", "replace") if isinstance(name, bytes) else str(name)
        part = parts[0]
        pos, size = part[0] ^ key, part[1] ^ key
        prefix = part[2] if len(part) > 2 else b""
        prefix = prefix.encode("latin-1") if isinstance(prefix, str) else (prefix or b"")
        out[name.replace("\\", "/")] = (pos, size, prefix)
    return out


def pack_index(path: Path) -> dict[str, tuple[int, int, bytes]]:
    """{ruta interna: (posición, tamaño, b"")} de un .pak de Quake."""
    with open(path, "rb") as f:
        magic, offset, length = struct.unpack("<4sii", f.read(12))
        if magic != b"PACK":
            raise ValueError("No es un paquete de Quake")
        f.seek(offset)
        table = f.read(length)
    out = {}
    for i in range(0, len(table) - 63, 64):
        name = table[i : i + 56].split(b"\0", 1)[0].decode("latin-1")
        pos, size = struct.unpack_from("<ii", table, i + 56)
        out[name] = (pos, size, b"")
    return out


def _audio_ext(head: bytes) -> str | None:
    if head[:4] == b"OggS":
        return ".ogg"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return ".wav"
    if head[:2] == b"\x80\x00" and b"(c)CRI" in head[:64]:
        return ".adx"
    if head[:4] == b"HCA\0":
        return ".hca"
    return None


def afs_table(path: Path) -> list[tuple[int, int]]:
    """(posición, tamaño) de cada archivo de un .afs."""
    with open(path, "rb") as f:
        magic, count = struct.unpack("<4sI", f.read(8))
        if magic != b"AFS\0" or count > 1_000_000:
            raise ValueError("No es un paquete AFS")
        return [struct.unpack("<II", f.read(8)) for _ in range(count)]


def afs_index(path: Path) -> dict[str, tuple[int, int, bytes]]:
    """{nombre: (posición, tamaño, b"")} de los audios de un .afs. Los nombres son el número en la tabla
    (0001.ogg…), que es lo que usa el juego para encontrarlos."""
    out = {}
    with open(path, "rb") as f:
        for i, (pos, size) in enumerate(afs_table(path)):
            if not size:
                continue
            f.seek(pos)
            ext = _audio_ext(f.read(64))
            if ext:
                out[f"{i:04d}{ext}"] = (pos, size, b"")
    return out


def write_afs(path: Path, replace: dict[int, bytes]) -> bytes:
    """El .afs con algunos archivos cambiados: se vuelve a armar entero (alineado a 2 KB, como el original)."""
    data = path.read_bytes()
    table = afs_table(path)
    count = len(table)
    # tabla de nombres opcional: va después de la tabla de archivos y hay que conservarla
    names_pos, names_size = struct.unpack_from("<II", data, 8 + count * 8) if len(data) >= 16 + count * 8 else (0, 0)
    first = min((p for p, s in table if s), default=0x800)
    head_len = first  # todo lo que hay antes del primer archivo (cabecera y relleno)
    out = bytearray(data[:head_len])
    new_table = []
    for i, (pos, size) in enumerate(table):
        body = replace.get(i, data[pos : pos + size])
        if not size and i not in replace:
            new_table.append((0, 0))
            continue
        offset = len(out)
        out += body
        out += b"\0" * (-len(out) % 0x800)
        new_table.append((offset, len(body)))
    if names_pos and names_size:
        names = data[names_pos : names_pos + names_size]
        names_pos = len(out)
        out += names
        out += b"\0" * (-len(out) % 0x800)
    for i, (pos, size) in enumerate(new_table):
        struct.pack_into("<II", out, 8 + i * 8, pos, size)
    if names_pos and names_size:
        struct.pack_into("<II", out, 8 + count * 8, names_pos, names_size)
    return bytes(out)


# --- GameMaker ---


def _form_chunks(data: bytes) -> dict[bytes, tuple[int, int]]:
    """{nombre: (inicio de los datos, tamaño)} de los bloques de un archivo FORM de GameMaker."""
    out, pos = {}, 8
    while pos + 8 <= len(data):
        cid, size = data[pos : pos + 4], struct.unpack_from("<I", data, pos + 4)[0]
        out[cid] = (pos + 8, size)
        pos += 8 + size
    return out


def gm_audio(data: bytes) -> list[tuple[int, int]]:
    """(posición, tamaño) de cada audio del bloque AUDO (las posiciones son desde el principio del archivo)."""
    chunks = _form_chunks(data)
    if b"AUDO" not in chunks:
        return []
    start, _ = chunks[b"AUDO"]
    count = struct.unpack_from("<I", data, start)[0]
    out = []
    for k in range(count):
        ptr = struct.unpack_from("<I", data, start + 4 + k * 4)[0]
        size = struct.unpack_from("<I", data, ptr)[0]
        out.append((ptr + 4, size))
    return out


def _gm_string(data: bytes, ptr: int) -> str:
    if not 4 <= ptr < len(data):
        return ""
    size = struct.unpack_from("<I", data, ptr - 4)[0]
    return data[ptr : ptr + min(size, 200)].decode("utf-8", "replace")


def gm_names(data_win: bytes) -> dict[tuple[int, int], str]:
    """{(grupo de audio, número en AUDO): nombre del sonido} según el bloque SOND de data.win."""
    chunks = _form_chunks(data_win)
    if b"SOND" not in chunks:
        return {}
    start, _ = chunks[b"SOND"]
    count = struct.unpack_from("<I", data_win, start)[0]
    out = {}
    for k in range(count):
        ptr = struct.unpack_from("<I", data_win, start + 4 + k * 4)[0]
        try:
            name_ptr = struct.unpack_from("<I", data_win, ptr)[0]
            group, audio_id = struct.unpack_from("<ii", data_win, ptr + 28)
        except struct.error:
            continue
        if audio_id >= 0:
            out[(group, audio_id)] = _gm_string(data_win, name_ptr)
    return out


def gm_index(path: Path) -> dict[str, tuple[int, int, bytes]]:
    data = path.read_bytes()
    group = 0
    names: dict[tuple[int, int], str] = {}
    if path.suffix.lower() == ".win":
        names = gm_names(data)
    else:  # audiogroupN.dat: los nombres están en el data.win de al lado
        digits = "".join(c for c in path.stem if c.isdigit())
        group = int(digits) if digits else 0
        win = path.with_name("data.win")
        if win.is_file():
            names = gm_names(win.read_bytes())
    out = {}
    for k, (pos, size) in enumerate(gm_audio(data)):
        ext = _audio_ext(data[pos : pos + 64])
        if ext:
            name = re.sub(r"[^\w\-]+", "_", names.get((group, k), "")).strip("_")
            out[f"{k:04d}{'_' + name if name else ''}{ext}"] = (pos, size, b"")
    return out


def write_gm_group(path: Path, replace: dict[int, bytes]) -> bytes:
    """Un audiogroupN.dat con algunos audios cambiados (estos archivos solo tienen el bloque AUDO: se rearma entero)."""
    data = path.read_bytes()
    entries = [data[pos : pos + size] for pos, size in gm_audio(data)]
    for k, body in replace.items():
        entries[k] = body
    count = len(entries)
    out = bytearray(b"FORM\0\0\0\0AUDO\0\0\0\0" + struct.pack("<I", count) + b"\0" * 4 * count)
    for k, body in enumerate(entries):
        out += b"\0" * (-len(out) % 4)  # alineado a 4 bytes, como GameMaker
        struct.pack_into("<I", out, 20 + k * 4, len(out))
        out += struct.pack("<I", len(body)) + body
    out += b"\0" * (-len(out) % 4)
    struct.pack_into("<I", out, 12, len(out) - 16)  # tamaño del bloque AUDO
    struct.pack_into("<I", out, 4, len(out) - 8)  # tamaño del FORM
    return bytes(out)


# --- CRI CPK ---


def _utf(data: bytes, at: int) -> list[dict]:
    """Las filas de una tabla "@UTF" de CRI (todo en big-endian). Si no empieza con "@UTF" está cifrada: no se lee."""
    if data[at : at + 4] != b"@UTF":
        raise ValueError("La tabla del CPK está cifrada")
    rows_at = at + 8 + struct.unpack_from(">H", data, at + 0x0A)[0]
    strings_at = at + 8 + struct.unpack_from(">I", data, at + 0x0C)[0]
    blobs_at = at + 8 + struct.unpack_from(">I", data, at + 0x10)[0]
    columns, row_width, rows = struct.unpack_from(">HHI", data, at + 0x18)
    sizes = {0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i", 6: "Q", 7: "q", 8: "f", 9: "d", 0xA: "I", 0xB: "II"}

    def text(pos: int) -> str:
        return data[pos : data.index(b"\0", pos)].decode("utf-8", "replace")

    def value(kind: int, pos: int):
        if kind not in sizes:
            raise ValueError("Tabla del CPK con un tipo desconocido")
        got = struct.unpack_from(">" + sizes[kind], data, pos)
        if kind == 0xA:  # texto: posición en la zona de textos
            return text(strings_at + got[0])
        if kind == 0xB:  # datos: posición y tamaño
            return data[blobs_at + got[0] : blobs_at + got[0] + got[1]]
        return got[0]

    schema, pos = [], at + 0x20
    for _ in range(columns):
        flags, name_at = struct.unpack_from(">BI", data, pos)
        pos += 5
        kind, const = flags & 0x0F, None
        if flags & 0x20:  # valor fijo, guardado en el esquema
            const = value(kind, pos)
            pos += struct.calcsize(">" + sizes[kind])
        schema.append((text(strings_at + name_at), kind, const, bool(flags & 0x40)))
    out = []
    for r in range(rows):
        pos, row = rows_at + r * row_width, {}
        for name, kind, const, per_row in schema:
            if per_row:
                row[name] = value(kind, pos)
                pos += struct.calcsize(">" + sizes[kind])
            else:
                row[name] = const
        out.append(row)
    return out


def cpk_index(path: Path) -> dict[str, tuple[int, int, bytes]]:
    """{ruta: (posición, tamaño, b"")} de los archivos de un .cpk (los comprimidos se descomprimen al leerlos)."""
    with open(path, "rb") as f:
        head = f.read(0x800)
        info = _utf(head, 0x10)[0]
        toc = info.get("TocOffset")
        if not toc:
            raise ValueError("CPK sin nombres de archivo (solo números): todavía no se lee")
        f.seek(toc)
        size = struct.unpack_from("<Q", f.read(0x10), 8)[0]
        table = f.read(size)
    base = min(toc, info.get("ContentOffset") or toc)  # las posiciones son desde el índice o el contenido
    out = {}
    for row in _utf(table, 0):
        name = "/".join(p for p in (row.get("DirName") or "", row.get("FileName") or "") if p)
        if name:
            out[name] = (base + row["FileOffset"], row["FileSize"], b"")
    return out


def crilayla(data: bytes) -> bytes:
    """Descomprime CRILAYLA (la compresión de los CPK): se lee de atrás para adelante, bit por bit."""
    full, head_at = struct.unpack_from("<II", data, 8)
    head = data[0x10 + head_at : 0x10 + head_at + 0x100]  # los primeros 0x100 bytes van sin comprimir, al final
    out = bytearray(full)
    pos, pool, left = 0x10 + head_at - 1, 0, 0

    def bits(count: int) -> int:
        nonlocal pos, pool, left
        value = 0
        while count:
            if not left:
                pool, left, pos = data[pos], 8, pos - 1
            take = min(left, count)
            value = (value << take) | ((pool >> (left - take)) & ((1 << take) - 1))
            left -= take
            count -= take
        return value

    at = full - 1  # se llena desde el final
    while at >= 0:
        if not bits(1):
            out[at] = bits(8)
            at -= 1
            continue
        src = at + bits(13) + 3
        length = 3
        for width in (2, 3, 5, 8):
            got = bits(width)
            length += got
            if got != (1 << width) - 1:
                break
        else:
            while True:
                got = bits(8)
                length += got
                if got != 255:
                    break
        for _ in range(length):
            out[at] = out[src]
            at -= 1
            src -= 1
    return head + bytes(out)


def read_member(item: Item, inner: str) -> bytes:
    if item.fmt.startswith("id Tech"):
        with zipfile.ZipFile(item.path) as z:
            return z.read(inner)
    if item.fmt == "GameMaker":
        index = gm_index(item.path)
    elif item.fmt == "CRI (.cpk)":
        index = cpk_index(item.path)
    elif item.fmt.startswith("CRI"):
        index = afs_index(item.path)
    else:
        index = rpa_index(item.path) if item.fmt.startswith("Ren'Py") else pack_index(item.path)
    pos, size, prefix = index[inner]
    with open(item.path, "rb") as f:
        f.seek(pos)
        data = prefix + f.read(size - len(prefix))
    return crilayla(data) if item.fmt == "CRI (.cpk)" and data[:8] == b"CRILAYLA" else data


def members(item: Item) -> list[str]:
    """Audios dentro del paquete (rutas internas)."""
    if item.fmt.startswith("id Tech"):
        with zipfile.ZipFile(item.path) as z:
            names = [i.filename for i in z.infolist() if not i.is_dir()]
    elif item.fmt.startswith("Ren'Py"):
        names = list(rpa_index(item.path))
    elif item.fmt == "CRI (.cpk)":
        names = list(cpk_index(item.path))
    elif item.fmt.startswith("CRI"):
        names = list(afs_index(item.path))
    elif item.fmt == "GameMaker":
        names = list(gm_index(item.path))
    elif item.fmt == "Bink (video)":
        return ["audio.wav"]  # se saca con FFmpeg en extract()
    else:
        names = list(pack_index(item.path))
    return sorted(n for n in names if n.lower().endswith(AUDIO_EXT + (".adx", ".hca")))


def find(game_path: Path) -> list[Item]:
    from revoz.core import scan

    items = []
    for dirpath, dirs, names in os.walk(game_path, onerror=lambda e: None):
        if Path(dirpath) == game_path:
            dirs[:] = [d for d in dirs if d.lower() != valve.FOLDER.lower()]
        for n in names:
            p = Path(dirpath, n)
            if p.stem.lower() == OVERRIDE_NAME:
                continue  # el paquete que arma Revoz no se vuelve a extraer
            hit = scan.identify(p)
            if hit and hit[0] == "Ubisoft (.forge)" and not forge.is_streams(p):
                continue  # paquetes de zonas: de ahí solo se leen las cabeceras
            if hit and hit[0] in FORMATS:
                items.append(Item(p, hit[0], p.stat().st_size))
    return sorted(items, key=lambda i: str(i.path).lower())


def install_target(game_path: Path, item: Item, inner: str) -> dict:
    """Cómo se instala de vuelta un audio de este paquete."""
    if item.fmt.startswith("Ren'Py"):
        game_dir = item.path.parent  # los .rpa están en game/: un archivo suelto ahí gana sobre el del paquete
        return {"target": (game_dir / inner).relative_to(game_path).as_posix()}
    if item.fmt.startswith("id Tech"):
        override = item.path.with_name(OVERRIDE_NAME + item.path.suffix.lower())
        return {"target": "zip", "container": override.relative_to(game_path).as_posix(), "inner": inner}
    if item.fmt == "GameMaker":
        index = int(inner[:4])
        if item.path.suffix.lower() == ".dat":  # audiogroupN.dat: se puede rearmar entero
            return {"target": "gm", "container": item.path.relative_to(game_path).as_posix(), "index": index}
        if inner.endswith(".wav"):  # data.win: está todo enlazado por posición, solo se reemplaza con el mismo tamaño
            pos, size = gm_audio(item.path.read_bytes())[index]
            return {"target": "patch", "offset": pos, "size": size}
        return {"target": ""}
    if item.fmt == "CRI (.afs)" and not inner.endswith(".adx"):  # ADX: todavía no se sabe escribir
        return {"target": "afs", "container": item.path.relative_to(game_path).as_posix(), "index": int(inner[:4])}
    return {"target": ""}


def extract(game_path: Path, items: list[Item], out_dir: Path | None = None, progress=None) -> tuple[int, list[tuple[str, str]]]:
    """Saca los audios de cada paquete a <juego>/Revoz/<paquete>/<ruta interna>, tal cual están."""
    base = out_dir or valve.extract_dir(game_path)
    mapping = valve.load_map(base)
    done, failed = 0, []
    heads = starts = None
    try:
        for n, item in enumerate(items, 1):
            rel = item.path.relative_to(game_path)
            try:
                if item.fmt == "Ubisoft (.forge)":  # cada audio necesita su cabecera, que está en otros .forge
                    if heads is None:
                        langs = {forge.language(i.path) for i in items if i.fmt == "Ubisoft (.forge)"} - {None}
                        heads, starts = forge.headers(game_path, langs)
                    names, bad = forge.extract(item.path, heads, starts, base / rel)
                    for name, writable in names.items():
                        target = {"target": "forge", "container": rel.as_posix(), "index": name} if writable else {"target": ""}
                        mapping[(rel / f"{name}.wav").as_posix()] = {"source": rel.as_posix(), "inner": name} | target
                    done += len(names)
                    failed += [(f"{rel.as_posix()}: {name}", why) for name, why in bad]
                    if progress:
                        progress(n, len(items))
                    continue
                if item.fmt.startswith("Unreal"):  # Wwise, Ogg y WAV de adentro (lo de Oodle todavía no)
                    names, bad = unreal.extract(item.path, base / rel, game_path)
                    for name in names:
                        mapping[(rel / name).as_posix()] = {"source": rel.as_posix(), "inner": name, "target": ""}
                    done += len(names)
                    failed += [(f"{rel.as_posix()}: {inner}", why) for inner, why in bad]
                    if progress:
                        progress(n, len(items))
                    continue
                if item.fmt == "Godot (.pck)":  # los nombres y el formato salen del paquete y sus .import
                    got, bad = godot.extract(item.path, base / rel)
                    for name, (inner, writable) in got.items():
                        target = {"target": "godot", "container": rel.as_posix(), "index": inner} if writable else {"target": ""}
                        mapping[(rel / name).as_posix()] = {"source": rel.as_posix(), "inner": inner} | target
                    done += len(got)
                    failed += [(f"{rel.as_posix()}: {inner}", why) for inner, why in bad]
                    if progress:
                        progress(n, len(items))
                    continue
                for inner in members(item):
                    dst = base / rel / inner
                    try:
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        if item.fmt == "Bink (video)":  # el audio del video, con FFmpeg
                            from revoz.core import fit

                            try:
                                fit.process(item.path, dst)
                            except IndexError:  # video sin audio (ej. un logo)
                                failed.append((rel.as_posix(), "El video no tiene audio"))
                                continue
                            mapping[dst.relative_to(base).as_posix()] = {"source": rel.as_posix(), "inner": inner, "target": ""}
                            done += 1
                            continue
                        data = read_member(item, inner)
                        if inner.lower().endswith((".adx", ".hca")):  # audio de CRI: a WAV, para escucharlo y transcribirlo
                            from revoz.core import vgm

                            raw = dst.with_name(dst.stem + ".tmp" + dst.suffix)
                            raw.write_bytes(data)
                            dst = dst.with_suffix(".wav")
                            try:
                                if vgm._run("-o", str(dst), str(raw)).returncode or not dst.is_file():
                                    raise ValueError("vgmstream no pudo leerlo (puede estar cifrado)")
                            finally:
                                raw.unlink(missing_ok=True)
                        else:
                            dst.write_bytes(data)
                    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as e:
                        failed.append((f"{rel.as_posix()}: {inner}", str(e)))
                        continue
                    mapping[dst.relative_to(base).as_posix()] = {"source": rel.as_posix(), "inner": inner} | install_target(game_path, item, inner)
                    done += 1
            except (OSError, ValueError, zipfile.BadZipFile, pickle.UnpicklingError, zlib.error) as e:
                failed.append((rel.as_posix(), str(e)))
            if progress:
                progress(n, len(items))
    finally:
        base.mkdir(parents=True, exist_ok=True)
        (base / valve.MAP_FILE).write_text(json.dumps(mapping, ensure_ascii=False, indent=1), "utf-8")
    return done, failed


def write_override(container: Path, files: dict[str, bytes]) -> bytes:
    """El paquete extra (ZIP) con los audios nuevos, conservando los que ya había puesto Revoz."""
    old: dict[str, bytes] = {}
    if container.is_file():
        with zipfile.ZipFile(container) as z:
            old = {i.filename: z.read(i) for i in z.infolist() if not i.is_dir()}
    old.update(files)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(old):
            z.writestr(name, old[name])
    return buf.getvalue()
