"""Unreal 4 y 5: `.pak` (versión 11) e IoStore (`.utoc` + `.ucas`) sin cifrar; lo de Oodle no se lee."""

import io
import struct
import wave
import zlib
from pathlib import Path

from revoz.core import archives, scan, unreal, valve, vgm

NONE = 0xFFFFFFFF


def _wav(seconds: float, rate: int = 22050) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x01\x00" * int(rate * seconds))
    return out.getvalue()


def _wem(data: bytes) -> bytes:
    """Un .wem de Wwise (formato 0xFFFF: Vorbis de Wwise) mínimo."""
    fmt = struct.pack("<HHIIHH", 0xFFFF, 1, 48000, 0, 0, 0) + b"vorb" + b"\0" * 20
    body = b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt + b"data" + struct.pack("<I", len(data)) + data
    return b"RIFF" + struct.pack("<I", len(body)) + body


def _fs(text: str) -> bytes:
    raw = text.encode() + b"\0"
    return struct.pack("<i", len(raw)) + raw


def _pak(path: Path, files: dict[str, tuple[bytes, str]]) -> None:
    """Un .pak versión 11: {ruta: (datos, "" | "zlib" | "oodle")}, todos en la carpeta Game/Audio/."""
    methods = ["zlib", "oodle"]
    body, encoded, names = bytearray(), bytearray(), []
    for name, (data, method) in files.items():
        stored = zlib.compress(data) if method == "zlib" else data
        index = methods.index(method) + 1 if method else 0
        header = 53 + (4 + 16 if index else 0)
        names.append((name, len(encoded)))
        value = 32 | (1 << 31) | (1 << 30) | (1 << 29) | (index << 23) | ((1 if index else 0) << 6)
        encoded += struct.pack("<III", value, len(body), len(data)) + (struct.pack("<I", len(stored)) if index else b"")
        body += b"\0" * header + stored
    folders = struct.pack("<i", 1) + _fs("Game/Audio/") + struct.pack("<i", len(names))
    folders += b"".join(_fs(n) + struct.pack("<i", at) for n, at in names)
    dir_at = len(body)
    body += folders
    index = _fs("../../../") + struct.pack("<iQi", len(files), 0, 0) + struct.pack("<iQQ", 1, dir_at, len(folders)) + b"\0" * 20
    index += struct.pack("<i", len(encoded)) + bytes(encoded) + struct.pack("<i", 0)
    index_at = len(body)
    footer = b"\0" * 16 + b"\0" + struct.pack("<IIQQ", unreal.PAK_MAGIC, 11, index_at, len(index)) + b"\0" * 20
    footer += b"".join(m.capitalize().encode().ljust(32, b"\0") for m in methods) + b"\0" * 32 * 3
    path.write_bytes(bytes(body) + index + footer)


def _iostore(path: Path, files: dict[str, tuple[bytes, str]], block: int = 0x10000) -> None:
    """Un .utoc + .ucas: cada archivo en su propio bloque ("" sin comprimir, "zlib" u "oodle"), en Game/Audio/."""
    methods = ["zlib", "oodle"]
    ucas, spans, blocks = bytearray(), [], []
    for k, (data, method) in enumerate(files.values()):
        stored = zlib.compress(data) if method == "zlib" else data
        blocks.append((len(ucas), len(stored), len(data), methods.index(method) + 1 if method else 0))
        spans.append((k * block, len(data)))
        ucas += stored
    strings = ["Game", "Audio", *files]
    dirs = [(NONE, 1, NONE, NONE), (0, 2, NONE, NONE), (1, NONE, NONE, 0)]
    entries = [(2 + k, k + 1 if k + 1 < len(files) else NONE, k) for k in range(len(files))]
    d = _fs("../../../") + struct.pack("<i", len(dirs)) + b"".join(struct.pack("<4I", *x) for x in dirs)
    d += struct.pack("<i", len(entries)) + b"".join(struct.pack("<3I", *x) for x in entries)
    d += struct.pack("<i", len(strings)) + b"".join(_fs(s) for s in strings)
    head = bytearray(unreal.TOC_MAGIC + bytes([8, 0, 0, 0]))
    head += struct.pack("<8I", 144, len(files), len(blocks), 12, len(methods), 32, block, len(d))
    head = head.ljust(144, b"\0")
    head[80] = 1 | 8  # comprimido e indexado
    toc = bytes(head) + b"\0" * 12 * len(files)
    toc += b"".join(pos.to_bytes(5, "big") + size.to_bytes(5, "big") for pos, size in spans)
    toc += b"".join(at.to_bytes(5, "little") + s.to_bytes(3, "little") + f.to_bytes(3, "little") + bytes([m]) for at, s, f, m in blocks)
    toc += b"".join(m.capitalize().encode().ljust(32, b"\0") for m in methods) + d
    path.write_bytes(toc)
    path.with_suffix(".ucas").write_bytes(bytes(ucas))


def _fake_vgmstream(monkeypatch):
    def run(*args, timeout=0, cwd=None):  # "-o", destino, origen: deja un WAV donde lo piden
        Path(args[1]).write_bytes(_wav(0.1))
        return type("R", (), {"returncode": 0})()

    monkeypatch.setattr(vgm, "_run", run)
    monkeypatch.setenv("APPDATA", "")  # que no use una DLL de Oodle que haya en esta PC
    monkeypatch.setenv("ProgramFiles", "")


def test_pak_v11_reads_plain_and_zlib_and_reports_oodle(tmp_path, monkeypatch):
    _fake_vgmstream(monkeypatch)
    game = tmp_path / "Juego"
    (game / "Content" / "Paks").mkdir(parents=True)
    pak = game / "Content" / "Paks" / "Juego-Windows.pak"
    voice, music = _wav(0.5), _wav(1.0)
    _pak(pak, {"hola.wav": (voice, ""), "musica.ogg": (b"OggS" + music, "zlib"), "grito.wem": (_wem(b"x" * 100), ""), "chau.wav": (voice, "oodle"), "config.ini": (b"[x]", "")})
    # el paquete tiene archivos con Oodle: se puede extraer en parte
    assert scan.identify(pak) == ("Unreal (.pak) con Oodle", scan.PACK) and scan.support("Unreal (.pak) con Oodle", scan.PACK) == scan.PARTIAL
    c = unreal.read_pak(pak)
    assert sorted(e.path for e in c.entries) == ["Game/Audio/chau.wav", "Game/Audio/config.ini", "Game/Audio/grito.wem", "Game/Audio/hola.wav", "Game/Audio/musica.ogg"]

    done, failed = archives.extract(game, archives.find(game))
    assert done == 3 and [why for _, why in failed] == [unreal.OODLE]
    out = game / "Revoz" / "Content" / "Paks" / "Juego-Windows.pak" / "Game" / "Audio"
    assert (out / "hola.wav").read_bytes() == voice and (out / "musica.ogg").read_bytes() == b"OggS" + music
    assert (out / "grito.wav").is_file()  # el .wem pasó a WAV con vgmstream
    assert valve.targets(game)["Revoz/Content/Paks/Juego-Windows.pak/Game/Audio/hola.wav"] is None  # todavía no se instala


def test_iostore_reads_names_and_audio_from_bulk_data(tmp_path, monkeypatch):
    _fake_vgmstream(monkeypatch)
    game = tmp_path / "Juego5"
    game.mkdir()
    voice = _wav(0.4)
    _iostore(game / "Juego-Windows.utoc", {
        "voz.ubulk": (voice, ""),
        "musica.ubulk": (_wem(b"y" * 300), "zlib"),
        "efecto.ubulk": (voice, "oodle"),
        "malla.uasset": (b"\0" * 64, ""),
    })  # fmt: skip
    assert scan.identify(game / "Juego-Windows.utoc") == ("Unreal IoStore con Oodle", scan.PACK)  # uno de sus bloques usa Oodle
    c = unreal.read_toc(game / "Juego-Windows.utoc")
    assert [e.path for e in c.entries] == ["Game/Audio/voz.ubulk", "Game/Audio/musica.ubulk", "Game/Audio/efecto.ubulk", "Game/Audio/malla.uasset"]
    assert unreal.read_entry(c, c.entries[1]) == _wem(b"y" * 300)

    done, failed = archives.extract(game, archives.find(game))
    assert done == 2 and [why for _, why in failed] == [unreal.OODLE]
    out = game / "Revoz" / "Juego-Windows.utoc" / "Game" / "Audio"
    assert (out / "voz.wav").read_bytes() == voice and (out / "musica.wav").is_file()


def test_encrypted_unreal_index_is_not_read(tmp_path):
    footer = b"\0" * 16 + b"\x01" + struct.pack("<IIQQ", unreal.PAK_MAGIC, 11, 0, 10) + b"\0" * 20 + b"\0" * 160
    (tmp_path / "x.pak").write_bytes(b"\0" * 64 + footer)
    assert scan.identify(tmp_path / "x.pak")[1] == scan.LOCKED
    try:
        unreal.read_pak(tmp_path / "x.pak")
    except ValueError as e:
        assert "cifrado" in str(e)
    else:
        raise AssertionError("tenía que avisar que está cifrado")


def test_finds_newest_oodle_dll_in_game_or_revoz_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "pf"))
    game = tmp_path / "Juego"
    (game / "Engine" / "Binaries").mkdir(parents=True)
    assert unreal.find_oodle(game) is None
    (game / "Engine" / "Binaries" / "oo2core_7_win64.dll").write_bytes(b"MZ")
    (tmp_path / "appdata" / "Revoz" / "oodle").mkdir(parents=True)
    (tmp_path / "appdata" / "Revoz" / "oodle" / "oo2core_9_win64.dll").write_bytes(b"MZ")
    assert unreal.find_oodle(game).name == "oo2core_9_win64.dll"  # la más nueva
    assert unreal.find_oodle(None).name == "oo2core_9_win64.dll"


def test_oodle_blocks_are_read_when_the_dll_is_there(tmp_path, monkeypatch):
    _fake_vgmstream(monkeypatch)
    sizes = []
    monkeypatch.setattr(unreal, "_oodle", lambda data, size: sizes.append(size) or data[:size])  # "Oodle" falso: copia
    voice = _wav(0.3)
    game = tmp_path / "Juego"
    game.mkdir()
    _pak(game / "a.pak", {"voz.wav": (voice, "oodle")})
    _iostore(game / "b.utoc", {"voz.ubulk": (voice, "oodle")})
    done, failed = archives.extract(game, archives.find(game))
    assert (done, failed) == (2, []) and sizes == [len(voice), len(voice)]
    assert (game / "Revoz" / "a.pak" / "Game" / "Audio" / "voz.wav").read_bytes() == voice
    assert (game / "Revoz" / "b.utoc" / "Game" / "Audio" / "voz.wav").read_bytes() == voice


def test_ue5_bink_audio_joins_header_from_uasset_and_data_from_ubulk(tmp_path, monkeypatch):
    seen = []

    def run(*args, timeout=0, cwd=None):  # vgmstream falso: guarda lo que recibió y deja un WAV
        seen.append(Path(args[2]).read_bytes())
        Path(args[1]).write_bytes(_wav(0.1))
        return type("R", (), {"returncode": 0})()

    monkeypatch.setattr(vgm, "_run", run)
    monkeypatch.setenv("APPDATA", "")
    monkeypatch.setenv("ProgramFiles", "")
    head = b"ABEU" + bytes([1, 2, 0, 0]) + struct.pack("<II", 44100, 11026) + b"\x7c\x04\x01\x00" + b"\0" * 8
    asset = b"\0" * 300 + head + b"\x1c\0\0\0" * 4  # resumen del paquete, la cabecera y lo que sigue
    bulk = b"SEEK" + b"\x00\x80\x07\x00" + b"z" * 500
    game = tmp_path / "Juego5"
    game.mkdir()
    _iostore(game / "j.utoc", {"golpe.uasset": (asset, ""), "golpe.ubulk": (bulk, "")})
    done, failed = archives.extract(game, archives.find(game))
    assert (done, failed) == (1, [])
    assert seen == [head + bulk]  # 28 bytes de cabecera + el .ubulk entero
    assert (game / "Revoz" / "j.utoc" / "Game" / "Audio" / "golpe.wav").is_file()
