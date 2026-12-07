"""Escáner de audio. Lee solo cabeceras (primeros/últimos bytes); nunca escribe en el juego.

Clasifica cada archivo en:
  EASY   - audio legible directo (vgmstream lo abre): fácil de traducir.
  PACK   - contenedor sin cifrar: hace falta un plugin que extraiga el audio.
  LOCKED - contenedor o audio cifrado: hace falta un plugin con la clave.
"""

from __future__ import annotations

import json
import os
import re
import struct
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

EASY, PACK, LOCKED = "easy", "pack", "locked"

# ponytail: umbral fijo para no marcar verde por unos pocos sonidos sueltos (ej. mods); un plugin por juego lo reemplaza.

_MAGIC = [
    (b"OggS", "Ogg Vorbis", EASY),
    (b"fLaC", "FLAC", EASY),
    (b"ID3", "MP3", EASY),
    (b"FSB5", "FMOD (.fsb)", EASY),
    (b"FSB4", "FMOD (.fsb)", EASY),
    (b"BKHD", "Wwise (.bnk)", EASY),
    (b"AKPK", "Wwise (.pck)", EASY),
    (b"UnityFS", "Unity bundle", PACK),
    (b"UnityWeb", "Unity bundle", PACK),
    (b"UnityRaw", "Unity bundle", PACK),
    (b"GDPC", "Godot (.pck)", PACK),
    (b"\x34\x12\xaa\x55", "Valve (.vpk)", PACK),
    (b"CPK ", "CRI (.cpk)", PACK),
    (b"@UTF", "CRI (.acb)", PACK),
    (b"AFS2", "CRI (.awb)", PACK),
    (b"HCA\0", "CRI HCA", EASY),
    (b"scimitar\0", "Ubisoft (.forge)", PACK),
    (b"WBND", "XACT (.xwb)", EASY),
    (b"DNBW", "XACT (.xwb)", EASY),
]
_RIFF = {b"WAVE": "WAV", b"FEV ": "FMOD (.bank)"}
# Extensiones de audio: si la firma no coincide, el archivo está cifrado u ofuscado.
_AUDIO_EXT = {".wav", ".wem", ".ogg", ".mp3", ".flac", ".fsb", ".bank", ".bnk"}
_PAK_MAGIC = b"\xe1\x12\x6f\x5a"
_UTOC_MAGIC = b"-==--==--==--==-"


@dataclass
class ScanResult:
    status: str  # "green" | "yellow" | "locked" | "red"
    counts: dict[str, int]  # formato -> cantidad de archivos
    files: int
    bytes_by_kind: dict[str, int] = field(default_factory=dict)
    # formato -> {"kind", "exts": [extensiones], "folder": carpeta con más de ese formato, "bytes"}
    formats: dict[str, dict] = field(default_factory=dict)
    # idiomas de voces que ya trae el juego, según el nombre de sus archivos de audio: código -> un archivo de ejemplo
    languages: dict[str, str] = field(default_factory=dict)
    version: int = 0  # SCAN_VERSION con que se hizo (si cambia, se vuelve a analizar)


# Marcas de idioma en nombres de archivos de audio ("sounds_spa.pck", "StreamedSoundsspa.forge", "m01_dialogue_spa.rpe")
_LANG_MARKS = {
    "es": ("spa", "esp", "spanish", "espanol", "español", "es", "sp", "castellano", "latam", "mx"),
    "en": ("eng", "english", "en", "us", "uk"),
    "fr": ("fra", "fre", "french", "fr"),
    "de": ("ger", "deu", "german", "de"),
    "it": ("ita", "italian", "it"),
    "pt": ("por", "ptb", "portuguese", "pt", "br"),
    "ru": ("rus", "russian", "ru"),
    "pl": ("pol", "polish", "pl"),
    "ja": ("jpn", "japanese", "ja", "jp"),
    "zh": ("chi", "chn", "chinese", "zh", "cn"),
    "ko": ("kor", "korean", "ko", "kr"),
}


def language_templates(rel: str) -> list[tuple[str, str]]:
    """(plantilla, idioma) por cada marca de idioma en la ruta: "SoundData/pc/sounds_spa.pck" ->
    ("sounddata/pc/sounds_{}.pck", "es"). También pegada a "sounds"/"dialogue"/"voice" ("StreamedSoundsspa")."""
    low = rel.lower().replace("\\", "/")
    out = []
    for code, marks in _LANG_MARKS.items():
        for m in marks:
            for found in re.finditer(rf"(?<![a-zñ]){re.escape(m)}(?![a-zñ])", low):
                out.append((low[: found.start()] + "{}" + low[found.end() :], code))
            if len(m) >= 3:
                for found in re.finditer(rf"(?<=sounds|dialog|speech|voices){re.escape(m)}(?![a-zñ])|(?<=sound|voice){re.escape(m)}(?![a-zñ])", low):
                    out.append((low[: found.start()] + "{}" + low[found.end() :], code))
    return out


def languages_of(paths: list[str]) -> dict[str, str]:
    """Idiomas de voces que trae el juego: solo cuenta si el mismo archivo existe en dos idiomas o más
    (sounds_eng + sounds_spa). Así "de_dust.wav" o "pl_die1.wav" no se confunden con alemán o polaco."""
    by_template: dict[str, dict[str, str]] = {}
    for rel in paths:
        for template, code in language_templates(rel):
            by_template.setdefault(template, {}).setdefault(code, rel)
    out: dict[str, str] = {}
    for template, codes in by_template.items():
        stem = template.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        if stem == "{}":  # "vox/it.wav", "vox/us.wav": palabras sueltas, no idiomas
            continue
        if len(codes) >= 2:
            for code, rel in codes.items():
                out.setdefault(code, rel)
    return out


# Lo que Revoz ya sabe leer solo (audios sueltos: una línea por archivo)
READABLE = {"WAV", "Ogg Vorbis", "MP3", "FLAC"}
# Lo que Revoz extrae solo con un lector incluido (botón Extraer)
EXTRACTABLE = {
    "Valve (.vpk)",
    # con vgmstream (revoz.core.vgm)
    "Wwise (.wem)", "Wwise (.bnk)", "Wwise (.pck)", "FMOD (.fsb)", "FMOD (.bank)",
    "CRI (.acb)", "CRI (.awb)", "CRI HCA", "CRI ADX",
    # con UnityPy (revoz.core.unity)
    "Unity bundle", "Unity (.assets)",
    # paquetes simples (revoz.core.archives) y XACT (vgmstream)
    "id Tech (.pk3)", "id Tech (.pk4)", "Ren'Py (.rpa)", "Quake (.pak)", "XACT (.xwb)", "CRI (.afs)",
    "GameMaker", "Bink (video)", "Ubisoft (.forge)", "CRI (.cpk)", "Godot (.pck)", "Unreal (.pak)", "Unreal IoStore",
}
SCAN_VERSION = 2  # subir cuando cambie lo que se detecta
READ, EXTRACT, PARTIAL, PLUGIN, ENCRYPTED = "read", "extract", "partial", "plugin", "encrypted"
OODLE = " con Oodle"  # Unreal comprimido con Oodle: se extrae solo lo que no usa Oodle (o todo, si hay oo2core_*.dll)
EMBEDDED = "WAV empaquetados"  # paquete desconocido con WAV comunes adentro (revoz.core.embedded)


def support(fmt: str, kind: str) -> str:
    """Qué puede hacer Revoz con ese formato hoy: leerlo, extraerlo, necesita un plugin, o está cifrado."""
    if kind == LOCKED:
        return ENCRYPTED
    if fmt in READABLE:
        return READ
    if fmt.endswith(OODLE):
        return PARTIAL
    return EXTRACT if fmt in EXTRACTABLE or fmt.startswith(EMBEDDED) else PLUGIN


# Lo que no hace falta para traducir diálogos: videos, música, el motor del juego, instaladores…
SECONDARY_FORMATS = {"Bink (video)"}
SECONDARY_FOLDERS = {
    "music", "musica", "música", "soundtrack", "ost", "bgm", "engine", "redist", "commonredist", "directx",
    "support", "manual", "crashreportclient", "video", "videos", "movie", "movies", "trailer", "trailers",
}  # fmt: skip
MIN_SHARE = 0.03  # un formato con menos del 3 % del audio del juego no decide nada (sonidos sueltos, menús…)


def is_secondary(fmt: str, info: dict, total: int) -> bool:
    if fmt in SECONDARY_FORMATS:
        return True
    parts = {p.strip("_- ").lower() for p in str(info.get("folder", "")).replace("\\", "/").split("/")}
    return bool(parts & SECONDARY_FOLDERS) or (total > 0 and info.get("bytes", 0) < total * MIN_SHARE)


def essentials(formats: dict[str, dict]) -> set[str]:
    """Los formatos imprescindibles (donde están los diálogos). Si todos parecen secundarios, el que más pesa."""
    total = sum(info.get("bytes", 0) for info in formats.values())
    out = {fmt for fmt, info in formats.items() if not is_secondary(fmt, info, total)}
    if not out and formats:
        out = {max(formats, key=lambda f: formats[f].get("bytes", 0))}
    return out


ROW_STATUS = {READ: "green", EXTRACT: "green", PARTIAL: "yellow", PLUGIN: "needs_plugin", ENCRYPTED: "locked"}
GAME_RANK = ["green", "yellow", "needs_plugin", "locked"]  # de mejor a peor


def status_of(formats: dict[str, dict]) -> str:
    """Estado del juego: el peor de sus formatos imprescindibles. green = se lee o se extrae todo lo importante,
    yellow = una parte no, needs_plugin / locked = algo importante necesita un plugin o está cifrado, red = sin audio."""
    if not formats:
        return "red"
    states = [ROW_STATUS[support(fmt, formats[fmt]["kind"])] for fmt in essentials(formats)]
    return max(states, key=GAME_RANK.index)


def dialogue_formats(result: ScanResult, limit: int = 6) -> list[tuple[str, dict]]:
    """Los formatos de audio del juego, primero los que más pesan (ahí suelen estar los diálogos)."""
    return sorted(result.formats.items(), key=lambda kv: -kv[1]["bytes"])[:limit]


def _rpf(head: bytes) -> tuple[str, str]:
    name = f"RAGE ({head[:4].decode()})"
    if head[3:4] == b"7":  # GTA V: campo de cifrado en offset 12, "OPEN" = sin cifrar
        locked = head[12:16] != b"OPEN"
    else:  # RPF2/3/4 (GTA IV, Max Payne 3): flag en offset 16
        locked = len(head) >= 20 and struct.unpack_from("<I", head, 16)[0] != 0
    return (name + " cifrado", LOCKED) if locked else (name, PACK)


def _pak(path: Path) -> tuple[str, str]:
    # ponytail: busca el footer de Unreal en los últimos 512 bytes; paks muy viejos o modificados caen en "desconocido".
    with open(path, "rb") as f:
        f.seek(max(0, path.stat().st_size - 512))
        tail = f.read()
    i = tail.rfind(_PAK_MAGIC)
    if i < 1:
        return "Paquete .pak (formato desconocido)", PACK
    if tail[i - 1] == 1:
        return "Unreal (.pak) cifrado", LOCKED
    return ("Unreal (.pak)" + (OODLE if b"oodle" in tail[i:].lower() else ""), PACK)


def _utoc_oodle(path: Path) -> bool:
    """¿El IoStore usa Oodle? Los nombres de compresión están después de la lista de pedazos y de bloques."""
    try:
        with open(path, "rb") as f:
            head = f.read(144)
            version = head[16]
            size, count, blocks, _, methods, name_len = struct.unpack_from("<6I", head, 20)
            seeds = struct.unpack_from("<I", head, 84)[0] if version >= 4 else 0
            loose = struct.unpack_from("<I", head, 96)[0] if version >= 5 else 0
            f.seek(size + 22 * count + 4 * (seeds + loose) + 12 * blocks)
            return b"oodle" in f.read(methods * name_len).lower()
    except (OSError, struct.error, IndexError):
        return False


def _fmod_bank(path: Path) -> tuple[str, str] | None:
    """Banco de FMOD Studio (RIFF "FEV "): el audio está en el bloque "SND " como un FSB5. Si la firma FSB5 no se ve,
    el juego lo cifró con su propia clave. Sin bloque SND es solo un índice (no tiene audio)."""
    try:
        with open(path, "rb") as f:
            f.seek(12)
            while True:
                head = f.read(8)
                if len(head) < 8:
                    return None  # sin audio adentro
                cid, size = head[:4], struct.unpack("<I", head[4:])[0]
                if cid == b"SND ":
                    data = f.read(min(size, 64))
                    return ("FMOD (.bank)", EASY) if b"FSB5" in data else ("FMOD (.bank) cifrado", LOCKED)
                if cid == b"LIST":
                    f.seek(4, 1)  # entrar en la lista: sus bloques siguen acá
                    continue
                f.seek(size + (size & 1), 1)
    except OSError:
        return None


SAMPLE_FROM = 64  # desde cuántos archivos de una misma extensión se mira una muestra en vez de todos
# Extensiones que nunca son audio ni paquetes de audio: no se abren (el análisis de la biblioteca va mucho más rápido)
SKIP_EXT = {
    ".png", ".jpg", ".jpeg", ".dds", ".tga", ".bmp", ".gif", ".ico", ".psd", ".tif", ".tiff", ".webp", ".ktx", ".svg",
    ".txt", ".ini", ".cfg", ".xml", ".json", ".yaml", ".yml", ".csv", ".log", ".html", ".htm", ".css", ".js", ".md",
    ".pdf", ".rtf", ".doc", ".docx", ".xls", ".php", ".lua", ".py", ".pyc", ".pyd", ".cs", ".h", ".c", ".cpp", ".bat",
    ".cmd", ".sh", ".url", ".lnk", ".manifest", ".dll", ".so", ".pdb", ".lib", ".ttf", ".otf", ".fon", ".fnt",
    ".shader", ".hlsl", ".glsl", ".fx", ".cso", ".bsp", ".mdl", ".vtf", ".vmt", ".spr", ".nav", ".vcs", ".vtx", ".vvd",
    ".phy", ".ani", ".res", ".vdf", ".acf", ".sig", ".cat", ".inf", ".msi", ".cab",
}  # fmt: skip


def identify(path: Path, size: int | None = None, probe: bool = True) -> tuple[str, str] | None:
    """Devuelve (formato, tipo) o None si no es audio ni contenedor conocido. size: tamaño, si ya se sabe.
    probe=False: no busca WAV escondidos en archivos desconocidos (lo más lento)."""
    suffix = path.suffix.lower()
    if suffix in SKIP_EXT:
        return None
    if suffix == ".exe":  # solo interesa si trae un paquete de Godot pegado al final ("GDPC" en los últimos bytes)
        try:
            with open(path, "rb") as f:
                f.seek(-4, os.SEEK_END)
                return ("Godot (.pck)", PACK) if f.read(4) == b"GDPC" else None
        except OSError:
            return None
    if suffix == ".assets" and path.parent.name.lower().endswith("_data"):  # Unity: sharedassets0.assets, resources.assets
        return "Unity (.assets)", PACK
    if suffix == ".vpk" and not path.name.lower().endswith("_dir.vpk"):
        return None  # datos de un VPK (pak01_000.vpk…): se cuentan con su índice, aunque empiecen como un WAV
    try:
        if suffix in (".pak", ".pk3", ".pk4", ".rpa", ".afs", ".win", ".dat", ".bik", ".bk2"):
            from revoz.core import archives

            with open(path, "rb") as f:
                fmt = archives.identify(path, f.read(16))
            if fmt:  # id Tech, Ren'Py o Quake: paquetes simples que Revoz abre solo
                return fmt, PACK
        if suffix == ".pak":
            return _pak(path)
        with open(path, "rb") as f:
            head = f.read(96)
            if suffix == ".mp3" and not head.strip(b"\0"):  # MP3 con relleno de ceros al inicio
                head = f.read(4096).lstrip(b"\0")
    except OSError:
        return None
    if head[:4] == b"RIFF" and head[8:12] == b"FEV ":
        return _fmod_bank(path)
    if head[:4] in (b"RIFF", b"RIFX") and head[8:12] in _RIFF:
        if head[8:12] == b"WAVE":  # Wwise usa la misma cabecera que WAV, con extensión .wem
            return ("Wwise (.wem)" if suffix == ".wem" else "WAV"), EASY
        return _RIFF[head[8:12]], EASY
    if head[:3] == b"RPF":
        return _rpf(head)
    if head[:16] == _UTOC_MAGIC:  # Unreal IoStore: flags del contenedor en offset 80, bit 2 = cifrado
        if len(head) > 80 and head[80] & 2:
            return "Unreal IoStore cifrado", LOCKED
        return "Unreal IoStore" + (OODLE if _utoc_oodle(path) else ""), PACK
    if suffix in (".ogv", ".ogm", ".webm", ".mkv", ".mp4", ".usm"):
        return None  # videos (cinemáticas): no son líneas de voz sueltas; instalar ahí rompería el video
    for magic, name, kind in _MAGIC:
        if head.startswith(magic):
            return name, kind
    if suffix == ".mp3" and len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0:  # MP3 sin ID3: frame sync
        return "MP3", EASY
    if head[:2] == b"\x80\x00" and b"(c)CRI" in head:  # ADX: la cabecera trae el copyright de CRI
        return "CRI ADX", EASY
    if suffix in _AUDIO_EXT:
        return f"Audio cifrado/ofuscado ({suffix})", LOCKED
    if not probe:
        return None
    from revoz.core import embedded

    if embedded.count_in(path, size):  # un paquete propio del juego con WAV adentro (ej. .rpe)
        return f"{EMBEDDED} ({suffix or 'sin extensión'})", PACK
    return None


def _weight(path: Path, size: int | None = None) -> int:
    # El .utoc es solo el índice; los datos están en el .ucas de al lado.
    p = path.with_suffix(".ucas") if path.suffix.lower() == ".utoc" else path
    if size is not None and p is path and not path.name.lower().endswith("_dir.vpk"):
        return size
    try:
        if path.name.lower().endswith("_dir.vpk"):  # el índice de un VPK pesa poco: sumar sus archivos de datos
            stem = path.name[: -len("dir.vpk")]
            return p.stat().st_size + sum(f.stat().st_size for f in path.parent.glob(stem + "[0-9][0-9][0-9].vpk"))
        return p.stat().st_size
    except OSError:
        return 0


def _main_folder(sizes: Counter[str]) -> str:
    """La carpeta más profunda que tiene la mayor parte (60 %) de ese formato. Ej.: si los audios están repartidos en
    sound/barney, sound/gman… devuelve "sound" en vez de una sola de las subcarpetas."""
    total = sum(sizes.values())
    by_folder: Counter[str] = Counter()
    for folder, size in sizes.items():
        parts = [] if folder == "." else folder.split("/")
        for depth in range(len(parts) + 1):
            by_folder["/".join(parts[:depth]) or "."] += size
    covering = [f for f, size in by_folder.items() if size >= 0.6 * total]
    return max(covering, key=lambda f: (0 if f == "." else f.count("/") + 1, by_folder[f]))


def _all_files(root: Path) -> list[tuple[Path, int]]:
    """(archivo, tamaño) de toda la carpeta. Con scandir el tamaño viene en la lista (en Windows no hay que pedirlo
    archivo por archivo). No sigue accesos directos ni symlinks: no salimos de la carpeta del juego."""
    out, todo = [], [root]
    while todo:
        try:
            entries = os.scandir(todo.pop())
        except OSError:
            continue
        with entries:
            for e in entries:
                try:
                    if e.is_dir(follow_symlinks=False):
                        todo.append(Path(e.path))
                    elif e.is_file(follow_symlinks=False):
                        out.append((Path(e.path), e.stat(follow_symlinks=False).st_size))
                except OSError:
                    continue
    return out


def scan_dir(root: Path) -> ScanResult:
    from concurrent.futures import ThreadPoolExecutor

    counts: Counter[str] = Counter()
    by_kind: Counter[str] = Counter()
    formats: dict[str, dict] = {}
    folders: dict[str, Counter[str]] = {}
    audio_paths: list[str] = []
    files = _all_files(root)
    from revoz.core import embedded

    # abrir archivos espera al disco: varios a la vez es mucho más rápido
    with ThreadPoolExecutor(8) as pool:
        hits: list = [None] * len(files)
        by_ext: dict[str, list[int]] = {}
        for k, (path, _) in enumerate(files):
            by_ext.setdefault(path.suffix.lower(), []).append(k)
        for ks in by_ext.values():
            # muchos archivos con la misma extensión (ej. 19.000 .wav, 9.600 .st): se abren 32 repartidos; si todos
            # dan lo mismo, el resto también (no se abre cada uno). Si alguno da distinto, se abren todos.
            sample = ks[:: max(1, len(ks) // 32)] if len(ks) > SAMPLE_FROM else ks
            got = dict(zip(sample, pool.map(lambda k: identify(*files[k], probe=False), sample)))
            if len(ks) > SAMPLE_FROM and len(set(got.values())) == 1:
                same = next(iter(got.values()))
                for k in ks:
                    hits[k] = same
                continue
            rest = [k for k in ks if k not in got]
            got.update(zip(rest, pool.map(lambda k: identify(*files[k], probe=False), rest)))
            for k in ks:
                hits[k] = got[k]
        # WAV escondidos en paquetes propios (lo más lento): por extensión se prueban unos pocos; si ninguno trae,
        # esa extensión no se sigue mirando (ej. 9.600 .st de texturas); si alguno trae, se miran todos (ej. .rpe)
        unknown: dict[str, list[int]] = {}
        for k, ((path, size), hit) in enumerate(zip(files, hits)):
            if hit is None and size >= embedded.MIN_SIZE and path.suffix.lower() not in SKIP_EXT | {".exe"}:
                unknown.setdefault(path.suffix.lower(), []).append(k)
        for ks in unknown.values():
            sample = ks[:16]
            found = list(pool.map(lambda k: identify(*files[k]), sample))
            if any(found):
                found += list(pool.map(lambda k: identify(*files[k]), ks[16:]))
            for k, hit in zip(ks, found):
                hits[k] = hit
    for (path, file_size), hit in zip(files, hits):
        if not hit:
            continue
        size = _weight(path, file_size)
        counts[hit[0]] += 1
        by_kind[hit[1]] += size
        info = formats.setdefault(hit[0], {"kind": hit[1], "exts": [], "folder": "", "bytes": 0})
        info["bytes"] += size
        if path.suffix.lower() not in info["exts"]:
            info["exts"].append(path.suffix.lower())
        folders.setdefault(hit[0], Counter())[path.parent.relative_to(root).as_posix()] += size
        audio_paths.append(path.relative_to(root).as_posix())
    for fmt, info in formats.items():
        info["folder"] = _main_folder(folders[fmt])
    return ScanResult(status_of(formats), dict(counts), len(files), dict(by_kind), formats, languages_of(audio_paths), SCAN_VERSION)


def load_cache(path: Path) -> dict:
    try:
        return json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def save_cache(path: Path, cache: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cache, indent=1), "utf-8")


def to_dict(r: ScanResult) -> dict:
    return asdict(r)
