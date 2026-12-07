"""Lector incluido para los `.forge` de Ubisoft (Assassin's Creed 1). No hay nada cifrado: solo comprimido con LZO.

Cómo están armados:
- Cabecera "scimitar\\0"; en el byte 13 un u64 con la posición de la cabecera de datos: cantidad de entradas
  y, 0x30 más adelante, la posición del índice (16 bytes por entrada: u64 posición, u32 id, u32 tamaño).
- Cada entrada empieza con "FILEDATA" + su nombre. Los datos pueden estar en bloques comprimidos
  (firma 33 AA FB 57 99 FA 04 10): el primero lista los subarchivos (id, tamaño) y el segundo los trae pegados.
- Las voces están en `DataPC_StreamedSounds<idioma>.forge`, una por entrada (`Spanish_BAO_0x5363af63`), sin comprimir.
  Solas no se pueden escuchar: la cabecera de cada audio (formato, frecuencia, tamaño) es un BAO "0x2…"
  que está dentro de los paquetes de cada zona (Acre, Damasco…). Las cabeceras son las mismas para todos
  los idiomas y traen el tamaño del inglés: para otro idioma se ajusta el tamaño antes de pasárselo a vgmstream.
- Muchas voces tienen el principio (~1 s) guardado aparte, en un BAO "0x3…" del paquete de la zona, con los
  5 idiomas uno detrás del otro (inglés, francés, español, alemán, italiano). Cada pedazo empieza con una
  cabecera IMA de Ubisoft (o una página "OggS" inicial, en las voces en Ogg): se toma el del idioma del `.forge`
  de voces y se le pasa solo ese a vgmstream.
"""

from __future__ import annotations

import bisect
import re
import struct
import tempfile
from pathlib import Path

MAGIC = b"scimitar\0"
BLOCK = bytes.fromhex("33aafb5799fa0410")  # bloque comprimido
BAO = b"\x01\x1b\x01\x00"  # BAO de Assassin's Creed 1 (versión 0x1B0100)
BAO_TYPE = b"\xcb\x5d\x29\xd8"  # tipo de subarchivo "BAO"
STREAM = re.compile(r"^([A-Za-z]+)_BAO_0x([0-9a-f]{8})$")
# donde empieza cada pedazo: cabecera IMA de Ubisoft, o la primera página de un Ogg
PIECE = re.compile(rb"\x05\x00.\x00..\x44\x47.\x00\x00\x00\x00\x00\x0a\x00|OggS\x00\x02", re.S)
PREFETCH_SIZE = 0x9C  # en la cabecera del audio: cuánto mide el principio guardado aparte
LANGUAGES = {"eng": 0, "fre": 1, "fra": 1, "spa": 2, "ger": 3, "deu": 3, "ita": 4}  # orden de los principios


def is_streams(path: Path) -> bool:
    """Los `.forge` con audios sueltos (los demás son de zonas del juego: ahí están las cabeceras)."""
    return "streamedsounds" in path.name.lower()


def is_voice(path: Path) -> bool:
    """`DataPC_StreamedSoundsspa.forge` (con idioma) son voces; `DataPC_StreamedSounds.forge` es música y efectos."""
    low = path.stem.lower()
    return is_streams(path) and not low.endswith("streamedsounds")


def entries(path: Path) -> list[tuple[str, int, int, int]]:
    """[(nombre, posición, fin, tamaño)] de cada entrada. El fin es donde empieza la siguiente."""
    with open(path, "rb") as f:
        head = f.read(64)
        if not head.startswith(MAGIC):
            raise ValueError("No es un .forge")
        f.seek(struct.unpack_from("<Q", head, 13)[0])
        info = f.read(0x40)
        count = struct.unpack_from("<I", info, 0)[0]
        f.seek(struct.unpack_from("<Q", info, 0x30)[0])
        table = f.read(count * 16)
        rows = [struct.unpack_from("<QII", table, k * 16) for k in range(count)]
        ends = sorted(r[0] for r in rows) + [path.stat().st_size]
        out = []
        for pos, _, size in rows:
            f.seek(pos)
            name = f.read(0x48)[8:].split(b"\0")[0].decode("latin-1")
            out.append((name, pos, ends[bisect.bisect_right(ends, pos)], size))
        return out


def lzo1x_decompress(src: bytes) -> bytes:
    """LZO1X (como lzo1x_decompress_safe de la biblioteca original)."""
    out = bytearray()
    ip = 0

    def run(base: int) -> int:  # largo extendido: ceros (de a 255) y un byte final
        nonlocal ip
        zeros = 0
        while src[ip] == 0:
            zeros += 1
            ip += 1
        ip += 1
        return zeros * 255 + base + src[ip - 1]

    def copy(dist: int, length: int) -> None:
        start = len(out) - dist
        if start < 0:
            raise ValueError("Bloque LZO dañado")
        if dist >= length:
            out.extend(out[start : start + length])
        else:  # se pisa a sí mismo: de a un byte
            for k in range(length):
                out.append(out[start + k])

    state = 0
    if src[0] > 17:
        t = src[0] - 17
        out += src[1 : 1 + t]
        ip = 1 + t
        state = t if t < 4 else 4
    while True:
        t = src[ip]
        ip += 1
        if t < 16:
            if state == 0:  # literales
                t = (run(15) if t == 0 else t) + 3
                out += src[ip : ip + t]
                ip += t
                state = 4
                continue
            dist = (t >> 2) + (src[ip] << 2) + 1
            ip += 1
            if state == 4:
                copy(dist + 0x800, 3)
            else:
                copy(dist, 2)
            nxt = t & 3
        elif t >= 64:
            copy(((t >> 2) & 7) + (src[ip] << 3) + 1, (t >> 5) + 1)
            ip += 1
            nxt = t & 3
        elif t >= 32:
            length = ((t & 31) or run(31)) + 2
            v = src[ip] | src[ip + 1] << 8
            ip += 2
            copy((v >> 2) + 1, length)
            nxt = v & 3
        else:
            length = ((t & 7) or run(7)) + 2
            v = src[ip] | src[ip + 1] << 8
            ip += 2
            dist = ((t & 8) << 11) + (v >> 2)
            if dist == 0:  # fin
                return bytes(out)
            copy(dist + 0x4000, length)
            nxt = v & 3
        state = nxt
        out += src[ip : ip + nxt]
        ip += nxt


def _blocks(data: bytes) -> list[bytes]:
    out = []
    pos = data.find(BLOCK)
    while pos >= 0 and data[pos : pos + 8] == BLOCK:
        count = struct.unpack_from("<H", data, pos + 15)[0]
        sizes = [struct.unpack_from("<HH", data, pos + 17 + 4 * k) for k in range(count)]
        pos += 17 + 4 * count
        block = bytearray()
        for full, packed in sizes:
            chunk = data[pos + 4 : pos + 4 + packed]  # 4 bytes de suma de control, después los datos
            pos += 4 + packed
            block += chunk if full == packed else lzo1x_decompress(chunk)
        out.append(bytes(block))
    return out


def subfiles(data: bytes) -> list[bytes]:
    """Los subarchivos de una entrada comprimida."""
    blocks = _blocks(data)
    if len(blocks) < 2:
        return []
    table, body = blocks[0], blocks[1]
    out, pos = [], 0
    for k in range(struct.unpack_from("<H", table)[0]):
        size = struct.unpack_from("<I", table, 2 + 8 * k + 4)[0]
        out.append(body[pos : pos + size])
        pos += size
    return out


def language(path: Path) -> int | None:
    """En qué lugar están los principios de este idioma (`DataPC_StreamedSoundsspa.forge` -> 2)."""
    return LANGUAGES.get(path.stem.lower().rsplit("streamedsounds", 1)[-1])


def _pieces(res: bytes) -> list[bytes]:
    """Los principios de cada idioma, en orden, de un BAO que los trae todos juntos."""
    starts = [m.start() for m in PIECE.finditer(res, 0x28)]
    return [res[s:e] for s, e in zip(starts, starts[1:] + [len(res)])] if len(starts) > 1 else []


def headers(game_path: Path, langs: set[int] = frozenset()) -> tuple[dict[int, bytes], dict[int, tuple[bytes, dict[int, bytes]]]]:
    """De todos los paquetes de zonas del juego: ({id del audio: su cabecera BAO},
    {id del audio: (cabecera del BAO con los principios, {idioma: principio})}, solo de los idiomas pedidos)."""
    # ponytail: lee ~3,5 GB en AC1 (2-3 minutos); guardarlo en un archivo si hay que extraer seguido
    out: dict[int, bytes] = {}
    starts: dict[int, tuple[bytes, dict[int, bytes]]] = {}
    for path in sorted(game_path.glob("*.forge")):
        if is_streams(path):
            continue
        try:
            rows = entries(path)
        except (OSError, ValueError, struct.error):
            continue
        with open(path, "rb") as f:
            for name, pos, end, _ in rows:
                if name.startswith("Cell") or name == "GlobalMetaFile":  # celdas del mapa: modelos y texturas
                    continue
                f.seek(pos)
                data = f.read(end - pos)
                if BLOCK not in data[:0x400]:
                    continue
                try:
                    subs = subfiles(data)
                except (ValueError, IndexError, struct.error):
                    continue
                for sub in subs:
                    if sub[:4] != BAO_TYPE:
                        continue
                    name_size = struct.unpack_from("<I", sub, 8)[0]
                    i = sub.find(BAO, 12, 12 + name_size + 64)
                    if i >= 0 and langs and sub[i + 0x20 : i + 0x24] == b"\0\0\0\x30":  # datos: ¿principios de voces?
                        pieces = {k: p for k, p in enumerate(_pieces(sub[i:])) if k in langs}
                        sub_name = sub[12 : 12 + name_size].decode("latin-1")
                        if pieces and sub_name.startswith("BAO_0x"):
                            starts.setdefault(int(sub_name[6:], 16) ^ 0x60000000, (sub[i : i + 0x28], pieces))
                    if i < 0 or sub[i + 0x20 : i + 0x24] != b"\0\0\0\x20":  # 0x20000000: cabecera de audio
                        continue
                    head = sub[i : i + 0x28 + struct.unpack_from("<I", sub, i + 8)[0]]
                    if len(head) < 0x80:  # otros tipos de cabecera (no de un audio suelto)
                        continue
                    out.setdefault(struct.unpack_from("<I", head, 0x44)[0], head)
    return out, starts


def streams(path: Path) -> dict[str, tuple[int, int]]:
    """{nombre: (posición, tamaño)} de cada audio de un `DataPC_StreamedSounds….forge`."""
    out = {}
    with open(path, "rb") as f:
        for name, pos, end, size in entries(path):
            if not STREAM.match(name):
                continue
            f.seek(pos)
            i = f.read(min(end - pos, 0x400)).find(BAO, 0x180)
            if i >= 0:
                out[name] = (pos + i, size)
    return out


def fit_header(head: bytes, stream_size: int) -> bytes:
    """La cabecera con el tamaño de este audio (las cabeceras traen el del inglés).
    Algunas son más cortas que 0xA8 bytes: se completan con ceros porque vgmstream lee hasta ahí."""
    new = stream_size - 0x28
    old = struct.unpack_from("<I", head, 0x30)[0]
    out = bytearray(head.ljust(0xA8, bytes(1)))
    if old != new and old == struct.unpack_from("<I", head, 0x38)[0] == struct.unpack_from("<I", head, 0x7C)[0]:
        for at in (0x30, 0x38, 0x7C):
            struct.pack_into("<I", out, at, new)
        samples = struct.unpack_from("<I", head, 0x78)[0]  # 43 bytes de los datos no son audio
        struct.pack_into("<I", out, 0x78, max(1, round(samples * (new - 43) / max(1, old - 43))))
    return bytes(out)


def extract(path: Path, heads: dict[int, bytes], starts: dict, out_dir: Path, progress=None) -> tuple[dict[str, bool], list[tuple[str, str]]]:
    """Convierte cada audio del `.forge` a WAV en out_dir (heads y starts salen de headers()).
    Devuelve ({nombre extraído: se puede instalar}, [(nombre, motivo)])."""
    from revoz.core import vgm

    found = streams(path)
    lang = language(path)
    done, failed, writable = {}, [], set()
    names = sorted(found)
    with tempfile.TemporaryDirectory(prefix="revoz_forge_") as tmp_name, open(path, "rb") as f:
        tmp = Path(tmp_name)
        for start in range(0, len(names), 200):  # vgmstream de a muchos por vez (es mucho más rápido)
            batch = []
            for name in names[start : start + 200]:
                sid = int(STREAM.match(name).group(2), 16)
                if sid not in heads:
                    failed.append((name, "No se encontró la cabecera del audio"))
                    continue
                head = heads[sid]
                pos, size = found[name]
                f.seek(pos)
                data = f.read(size)
                total = len(data)
                if is_writable(data, head):
                    writable.add(name)
                if head[0x54] == 1:  # el principio está aparte: se arma el BAO solo con el de este idioma
                    res_head, pieces = starts.get(sid, (b"", {}))
                    if lang not in pieces:
                        failed.append((name, "No se encontró el principio del audio"))
                        continue
                    (tmp / f"BAO_0x{sid ^ 0x60000000:08x}").write_bytes(res_head + pieces[lang])
                    # el tamaño del principio está en la cabecera; las cortas no lo traen: el pedazo menos su cabecera IMA
                    full = len(head) >= PREFETCH_SIZE + 4
                    total += struct.unpack_from("<I", head, PREFETCH_SIZE)[0] if full else len(pieces[lang]) - 48
                # vgmstream busca el audio con el nombre que le da el juego; el idioma da igual
                (tmp / f"English_BAO_0x{sid:08x}").write_bytes(data)
                (tmp / f"{name}.bao").write_bytes(fit_header(head, total))
                batch.append(name)
            if batch:
                out_dir.mkdir(parents=True, exist_ok=True)
                # ?f es el nombre de entrada tal cual: se corre dentro de la carpeta temporal y después se mueve
                vgm._run("-o", "?f.wav", *(f"{n}.bao" for n in batch), timeout=600, cwd=tmp)
                for name in batch:
                    wav = tmp / f"{name}.bao.wav"
                    if wav.is_file():
                        wav.replace(out_dir / f"{name}.wav")
                        done[name] = name in writable
                    else:
                        failed.append((name, "vgmstream no pudo leerlo"))
            for p in tmp.iterdir():
                p.unlink()
            if progress:
                progress(min(start + 200, len(names)), len(names))
    return done, failed

# --- IMA ADPCM de Ubisoft (el audio de las voces) ---
# Cada voz: cabecera de 48 bytes (versión 5; en 0x10 el valor y el paso con que arranca; en 0x1C, 10 muestras PCM)
# y después 4 bits por muestra, el nibble alto primero. Comprobado contra vgmstream muestra por muestra.

IMA_STEPS = [
    7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97, 107,
    118, 130, 143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796, 876, 963,
    1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871, 5358, 5894,
    6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623, 27086, 29794, 32767,
]  # fmt: skip
IMA_INDEX = [-1, -1, -1, -1, 2, 4, 6, 8]
IMA_HEAD = 0x30


def _ima_step(hist: int, step: int, nib: int) -> tuple[int, int]:
    delta = ((nib & 7) * 2 + 1) * IMA_STEPS[step] >> 3
    hist = max(-32768, min(32767, hist - delta if nib & 8 else hist + delta))
    return hist, max(0, min(88, step + IMA_INDEX[nib & 7]))


def ima_decode(data: bytes) -> list[int]:
    """Las muestras de una voz (sin la cabecera BAO de 0x28 bytes)."""
    hist, step = struct.unpack_from("<hh", data, 0x10)
    out = list(struct.unpack_from("<10h", data, 0x1C))
    for b in data[IMA_HEAD:]:
        for nib in (b >> 4, b & 15):
            hist, step = _ima_step(hist, step, nib)
            out.append(hist)
    return out


def ima_encode(samples: list[int], template: bytes) -> bytes:
    """Una voz en el IMA de Ubisoft. template: la cabecera de 48 bytes de la original (se cambian valor, paso y PCM)."""
    samples = list(samples) + [0] * max(0, 10 - len(samples))
    head = bytearray(template[:IMA_HEAD])
    hist, step = samples[9], 0
    struct.pack_into("<hh", head, 0x10, hist, step)
    struct.pack_into("<10h", head, 0x1C, *samples[:10])
    rest = samples[10:]
    if len(rest) % 2:
        rest.append(rest[-1])
    out = bytearray()
    for k in range(0, len(rest), 2):
        byte = 0
        for x in rest[k : k + 2]:
            diff = x - hist
            nib = 8 if diff < 0 else 0
            code = min(7, abs(diff) * 4 // IMA_STEPS[step])
            # el código siguiente a veces queda más cerca (por el redondeo)
            options = [nib | c for c in {code, min(7, code + 1)}]
            nib = min(options, key=lambda n: abs(_ima_step(hist, step, n)[0] - x))
            hist, step = _ima_step(hist, step, nib)
            byte = byte << 4 | nib
        out.append(byte)
    return bytes(head) + bytes(out)


def is_writable(stream: bytes, head: bytes) -> bool:
    """Se puede instalar si está entera en el .forge de voces (sin principio aparte) y es IMA (no Ogg)."""
    return head[0x54] != 1 and stream[0x28] == 5 and bool(PIECE.match(stream[0x28:0x38]))


def write_streams(path: Path, replace: dict[str, bytes]) -> bytes:
    """El `.forge` de voces con algunas cambiadas ({nombre: WAV mono de 16 bits, como el extraído}).
    Cada voz va en su mismo lugar: si la nueva es más larga que el espacio que tenía, se corta el final."""
    import io
    import wave

    data = bytearray(path.read_bytes())
    head_at = struct.unpack_from("<Q", data, 13)[0]
    table = struct.unpack_from("<Q", data, head_at + 0x30)[0]
    rows = entries(path)
    first = min(r[1] for r in rows)
    for k, (name, pos, end, size) in enumerate(rows):
        if name not in replace:
            continue
        i = bytes(data[pos : min(end, pos + 0x400)]).find(BAO, 0x180)
        if i < 0:
            raise ValueError(f"{name}: no se encontró el audio en el .forge")
        old = bytes(data[pos + i : pos + i + size])
        with wave.open(io.BytesIO(replace[name])) as w:
            if w.getnchannels() != 1 or w.getsampwidth() != 2:
                raise ValueError(f"{name}: la voz tiene que ser mono de 16 bits")
            pcm = list(struct.unpack(f"<{w.getnframes()}h", w.readframes(w.getnframes())))
        new = old[:0x28] + ima_encode(pcm, old[0x28 : 0x28 + IMA_HEAD])
        new = new[: end - pos - i]  # ponytail: se corta lo que no entra; rearmar el .forge si hiciera falta más lugar
        data[pos + i : pos + i + max(size, len(new))] = new + bytes(max(0, size - len(new)))
        # el tamaño está en tres lugares: el índice, la tabla de nombres y la copia antes de los datos
        row = table + 16 * k
        if struct.unpack_from("<I", data, row + 12)[0] != size:
            raise ValueError(f"{name}: el índice del .forge no coincide")
        struct.pack_into("<I", data, row + 12, len(new))
        stamp = bytes(data[pos + 0x18B : pos + 0x197])  # tamaño + valor de 8 bytes que lo acompaña
        if struct.unpack_from("<I", stamp)[0] == size:  # solo si de verdad es la copia del tamaño
            at = bytes(data[head_at:first]).find(stamp)
            if at >= 0:
                struct.pack_into("<I", data, head_at + at, len(new))
            struct.pack_into("<I", data, pos + 0x18B, len(new))
    return bytes(data)
