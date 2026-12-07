"""Paquetes simples: id Tech (.pk3/.pk4), Ren'Py (.rpa) y Quake (.pak): detectar, extraer e instalar sin tocarlos."""

import io
import pickle
import struct
import wave
import zipfile
import zlib
from pathlib import Path

import pytest

from revoz.core import archives, audio, forge, install, scan, valve, vgm
from revoz.core import project as pj


def _wav(seconds: float, rate: int = 22050) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x01\x00" * int(rate * seconds))
    return out.getvalue()


def _rpa(path: Path, files: dict[str, bytes], key: int = 0x42424242) -> None:
    """Un .rpa como los de Ren'Py: cabecera, archivos y el índice (pickle comprimido) al final."""
    body, index, pos = b"", {}, 51
    for name, data in files.items():
        index[name] = [(pos ^ key, len(data) ^ key, b"")]
        body += data
        pos += len(data)
    raw = zlib.compress(pickle.dumps(index, protocol=2))
    header = f"RPA-3.0 {51 + len(body):016x} {key:08x}\n".encode()
    path.write_bytes(header.ljust(51, b"Z") + body + raw)


def _quake(path: Path, files: dict[str, bytes]) -> None:
    body, table, pos = b"", b"", 12
    for name, data in files.items():
        table += name.encode().ljust(56, b"\0") + struct.pack("<ii", pos, len(data))
        body += data
        pos += len(data)
    path.write_bytes(b"PACK" + struct.pack("<ii", 12 + len(body), len(table)) + body + table)


@pytest.fixture
def games(tmp_path):
    q3 = tmp_path / "Quake3"
    (q3 / "baseq3").mkdir(parents=True)
    with zipfile.ZipFile(q3 / "baseq3" / "pak0.pk3", "w") as z:
        z.writestr("sound/player/sarge/death1.wav", _wav(1.0))
        z.writestr("textures/wall.jpg", b"jpg")
    vn = tmp_path / "Novela"
    (vn / "game").mkdir(parents=True)
    _rpa(vn / "game" / "archive.rpa", {"voice/eileen_001.wav": _wav(0.8), "images/bg.png": b"png"})
    qk = tmp_path / "Quake"
    (qk / "id1").mkdir(parents=True)
    _quake(qk / "id1" / "pak0.pak", {"sound/doors/door1.wav": _wav(0.4), "maps/e1m1.bsp": b"bsp"})
    return q3, vn, qk


def test_detects_the_packages(games):
    q3, vn, qk = games
    assert scan.identify(q3 / "baseq3" / "pak0.pk3") == ("id Tech (.pk3)", scan.PACK)
    assert scan.identify(vn / "game" / "archive.rpa") == ("Ren'Py (.rpa)", scan.PACK)
    assert scan.identify(qk / "id1" / "pak0.pak") == ("Quake (.pak)", scan.PACK)
    for fmt in archives.FORMATS:  # Unreal con Oodle: se extrae solo una parte (sin la DLL de Oodle)
        assert scan.support(fmt, scan.PACK) == (scan.PARTIAL if fmt.endswith(scan.OODLE) else scan.EXTRACT)


@pytest.mark.parametrize("which, inner", [(0, "sound/player/sarge/death1.wav"), (1, "voice/eileen_001.wav"), (2, "sound/doors/door1.wav")])
def test_extracts_only_the_audio(games, which, inner):
    root = games[which]
    done, failed = archives.extract(root, archives.find(root))
    assert (done, failed) == (1, [])
    lines = pj.build_lines(root)
    assert len(lines) == 1 and lines[0].id.endswith(inner)


def test_renpy_installs_a_loose_file_in_game_folder(games, tmp_path):
    _, vn, _ = games
    archives.extract(vn, archives.find(vn))
    line = pj.build_lines(vn)[0]
    dub = tmp_path / "dub.wav"
    dub.write_bytes(_wav(0.5, 44100))
    line.dub_path = str(dub)
    before = (vn / "game" / "archive.rpa").read_bytes()
    result = install.install([line], vn, tmp_path / "bk", targets=valve.targets(vn))
    loose = vn / "game" / "voice" / "eileen_001.wav"
    assert result.done == 1 and loose.is_file()
    assert audio.duration(loose) == pytest.approx(0.5, abs=0.02)
    assert (vn / "game" / "archive.rpa").read_bytes() == before  # el paquete no se toca
    install.restore(vn, tmp_path / "bk")
    assert not loose.exists()


def test_id_tech_installs_into_an_extra_package(games, tmp_path):
    q3, _, _ = games
    archives.extract(q3, archives.find(q3))
    line = pj.build_lines(q3)[0]
    dub = tmp_path / "dub.wav"
    dub.write_bytes(_wav(0.3, 44100))
    line.dub_path = str(dub)
    before = (q3 / "baseq3" / "pak0.pk3").read_bytes()
    result = install.install([line], q3, tmp_path / "bk", targets=valve.targets(q3))
    extra = q3 / "baseq3" / "zzz_revoz.pk3"
    assert result.done == 1 and extra.is_file()
    with zipfile.ZipFile(extra) as z:
        assert z.namelist() == ["sound/player/sarge/death1.wav"]
        with wave.open(io.BytesIO(z.read("sound/player/sarge/death1.wav"))) as w:
            assert w.getframerate() == 22050  # mismo formato que el original
    assert (q3 / "baseq3" / "pak0.pk3").read_bytes() == before
    assert [i.path.name for i in archives.find(q3)] == ["pak0.pk3"]  # el paquete extra no se vuelve a extraer
    install.restore(q3, tmp_path / "bk")
    assert not extra.exists()


def test_malicious_renpy_index_is_not_executed(tmp_path):
    class Evil:
        def __reduce__(self):
            import os

            return (os.system, ("echo hackeado",))

    raw = zlib.compress(pickle.dumps({"x.wav": Evil()}, protocol=2))
    rpa = tmp_path / "malo.rpa"
    rpa.write_bytes(f"RPA-3.0 {51:016x} 00000000\n".encode().ljust(51, b"Z") + raw)
    with pytest.raises(pickle.UnpicklingError, match="seguridad"):
        archives.rpa_index(rpa)
    done, failed = archives.extract(tmp_path, archives.find(tmp_path))
    assert done == 0 and "seguridad" in failed[0][1]


def _afs(path: Path, entries: list[bytes]) -> None:
    """Un .afs: "AFS", cantidad, tabla (posición, tamaño) y los archivos alineados a 2 KB."""
    head = bytearray(b"AFS\0" + struct.pack("<I", len(entries)) + b"\0" * 8 * (len(entries) + 1))
    body, pos = bytearray(), 0x800
    for i, e in enumerate(entries):
        struct.pack_into("<II", head, 8 + i * 8, pos, len(e))
        body += e + b"\0" * (-len(e) % 0x800)
        pos += len(e) + (-len(e) % 0x800)
    path.write_bytes(bytes(head).ljust(0x800, b"\0") + bytes(body))


def test_afs_extract_and_install(tmp_path):
    game = tmp_path / "JSR"
    (game / "DATA").mkdir(parents=True)
    afs = game / "DATA" / "SND_DJTALK.AFS"
    _afs(afs, [b"GBIX textura", _wav(1.0), b"otra cosa", _wav(0.5)])
    assert scan.identify(afs) == ("CRI (.afs)", scan.PACK)
    done, failed = archives.extract(game, archives.find(game))
    assert (done, failed) == (2, [])  # solo los audios, con su número en la tabla
    lines = pj.build_lines(game)
    assert [line.id.rsplit("/", 1)[1] for line in lines] == ["0001.wav", "0003.wav"]
    before = afs.read_bytes()
    dub = tmp_path / "dub.wav"
    dub.write_bytes(_wav(2.0, 44100))  # más larga que el original: el paquete se rearma
    lines[0].dub_path = str(dub)
    result = install.install([lines[0]], game, tmp_path / "bk", targets=valve.targets(game))
    assert result.done == 1
    table = archives.afs_table(afs)
    data = afs.read_bytes()
    assert data[table[0][0] : table[0][0] + 12] == b"GBIX textura"  # lo demás sigue en su lugar
    new = tmp_path / "nuevo.wav"
    new.write_bytes(data[table[1][0] : table[1][0] + table[1][1]])
    assert audio.duration(new) == pytest.approx(2.0, abs=0.05)
    assert all(pos % 0x800 == 0 for pos, size in table if size)
    install.restore(game, tmp_path / "bk")
    assert afs.read_bytes() == before


def test_videos_are_not_voice_lines(tmp_path):
    (tmp_path / "intro.ogv").write_bytes(b"OggS" + b"\0" * 100)
    (tmp_path / "voz.ogg").write_bytes(b"OggS" + b"\0" * 100)
    assert scan.identify(tmp_path / "intro.ogv") is None
    assert scan.identify(tmp_path / "voz.ogg") == ("Ogg Vorbis", scan.EASY)


def _fev(snd: bytes | None) -> bytes:
    chunks = b"LIST" + struct.pack("<I", 12) + b"PROJ" + b"FMT " + struct.pack("<I", 0)
    if snd is not None:
        chunks += b"SND " + struct.pack("<I", len(snd)) + snd
    return b"RIFF" + struct.pack("<I", 4 + len(chunks)) + b"FEV " + chunks


def test_fmod_bank_encryption_is_detected(tmp_path):
    open_bank, locked, index = tmp_path / "VO.assets.bank", tmp_path / "Music.bank", tmp_path / "VO.bank"
    open_bank.write_bytes(_fev(b"\0" * 8 + b"FSB5" + b"\0" * 60))
    locked.write_bytes(_fev(b"\x9a\x13" * 40))
    index.write_bytes(_fev(None))
    assert scan.identify(open_bank) == ("FMOD (.bank)", scan.EASY)
    assert scan.identify(locked) == ("FMOD (.bank) cifrado", scan.LOCKED)
    assert scan.identify(index) is None  # solo índice, sin audio


def _gm_form(chunks: list[tuple[bytes, bytes]]) -> bytes:
    body = b"".join(cid + struct.pack("<I", len(data)) + data for cid, data in chunks)
    return b"FORM" + struct.pack("<I", len(body)) + body


def _gm_audo(entries: list[bytes], base: int) -> bytes:
    """Bloque AUDO: cantidad, punteros absolutos (desde el inicio del archivo) y cada audio con su largo."""
    head = struct.pack("<I", len(entries)) + b"\0" * 4 * len(entries)
    out = bytearray(head)
    for k, e in enumerate(entries):
        out += b"\0" * (-(base + len(out)) % 4)
        struct.pack_into("<I", out, 4 + k * 4, base + len(out))
        out += struct.pack("<I", len(e)) + e
    return bytes(out)


def test_gamemaker_audiogroup_extract_names_and_install(tmp_path):
    game = tmp_path / "Undertale"
    game.mkdir()
    # data.win: STRG con nombres y SOND que dice qué audio del grupo 1 es cada uno; AUDO vacío
    strg = bytearray(b"\0" * 4)
    ptrs = []
    for name in ("snd_hola", "mus_menu"):
        strg += struct.pack("<I", len(name))
        ptrs.append(len(strg))
        strg += name.encode() + b"\0"
    base_strg = 8 + 8  # FORM(8) + cabecera STRG(8)
    sond_entries = [(ptrs[0], 1, 0), (ptrs[1], 1, 1)]
    sond = bytearray(struct.pack("<I", len(sond_entries)) + b"\0" * 4 * len(sond_entries))
    base_sond = base_strg + len(strg) + 8
    for k, (name_ptr, group, audio_id) in enumerate(sond_entries):
        struct.pack_into("<I", sond, 4 + k * 4, base_sond + len(sond))
        sond += struct.pack("<IIIIIffii", base_strg + name_ptr, 0, 0, 0, 0, 1.0, 1.0, group, audio_id)
    (game / "data.win").write_bytes(_gm_form([(b"STRG", bytes(strg)), (b"SOND", bytes(sond))]))
    group = game / "audiogroup1.dat"
    group.write_bytes(_gm_form([(b"AUDO", _gm_audo([_wav(1.0), _wav(0.4)], 16))]))
    assert scan.identify(group) == ("GameMaker", scan.PACK) and scan.identify(game / "data.win") == ("GameMaker", scan.PACK)

    done, failed = archives.extract(game, archives.find(game))
    assert (done, failed) == (2, [])
    lines = pj.build_lines(game)
    assert [line.id.rsplit("/", 1)[1] for line in lines] == ["0000_snd_hola.wav", "0001_mus_menu.wav"]

    before = group.read_bytes()
    dub = tmp_path / "dub.wav"
    dub.write_bytes(_wav(2.0, 44100))
    lines[0].dub_path = str(dub)
    assert install.install([lines[0]], game, tmp_path / "bk", targets=valve.targets(game)).done == 1
    data = group.read_bytes()
    (pos, size), (pos2, size2) = archives.gm_audio(data)
    new = tmp_path / "nuevo.wav"
    new.write_bytes(data[pos : pos + size])
    assert audio.duration(new) == pytest.approx(2.0, abs=0.05)  # más largo: el grupo se rearmó
    assert data[pos2 : pos2 + size2] == _wav(0.4)  # el otro audio sigue igual
    install.restore(game, tmp_path / "bk")
    assert group.read_bytes() == before


def test_bink_videos_are_extractable_not_voice_lines(tmp_path):
    (tmp_path / "intro.bik").write_bytes(b"BIKi" + b"\0" * 100)
    assert scan.identify(tmp_path / "intro.bik") == ("Bink (video)", scan.PACK)
    assert scan.support("Bink (video)", scan.PACK) == scan.EXTRACT
    assert pj.build_lines(tmp_path) == []  # no aparece como línea suelta



# --- Ubisoft .forge (Assassin's Creed 1) ---


def _forge(path: Path, entries: list[tuple[str, bytes]]) -> None:
    """Un .forge mínimo: cabecera "scimitar", datos con la cantidad y la posición del índice, índice y entradas."""
    out = bytearray(b"scimitar\0" + struct.pack("<IQ", 25, 0x40)).ljust(0x40, b"\0")
    out += struct.pack("<I", len(entries)).ljust(0x30, b"\0") + struct.pack("<Q", 0x100)
    out = out.ljust(0x100, b"\0")
    table, body, pos = b"", b"", 0x100 + 16 * len(entries)
    for k, (name, data) in enumerate(entries):
        entry = (b"FILEDATA" + name.encode()).ljust(0x1B8, b"\0") + data
        table += struct.pack("<QII", pos, 0x1000 + k, len(data))
        body += entry
        pos += len(entry)
    path.write_bytes(bytes(out) + table + body)


def _lzo_literals(data: bytes) -> bytes:
    """LZO1X: los datos como literales, tres bytes iguales con una referencia hacia atrás, y el fin."""
    assert 4 <= len(data) <= 238
    return bytes([17 + len(data)]) + data + bytes([64, 0]) + b"\x11\0\0"


def _forge_block(chunks: list[tuple[bytes, bytes]]) -> bytes:
    """Bloque comprimido de un .forge: [(datos completos, datos guardados)]."""
    out = bytes.fromhex("33aafb5799fa0410") + struct.pack("<HBHHH", 1, 1, 0x8000, 0x8000, len(chunks))
    out += b"".join(struct.pack("<HH", len(full), len(packed)) for full, packed in chunks)
    return out + b"".join(b"\0\0\0\0" + packed for _, packed in chunks)


def test_lzo1x_literals_and_back_reference():
    assert forge.lzo1x_decompress(_lzo_literals(b"hola")) == b"holaaaa"


def test_forge_finds_headers_and_extracts_voices(tmp_path, monkeypatch):
    game = tmp_path / "Assassins Creed"
    game.mkdir()
    sid = 0x5363AF63
    head = bytearray(0xA8)
    head[0:4] = forge.BAO
    struct.pack_into("<I", head, 8, 0x80)  # tamaño del resto de la cabecera
    head[0x20:0x24] = b"\0\0\0\x20"  # cabecera de audio
    struct.pack_into("<I", head, 0x44, sid)
    for at in (0x30, 0x38, 0x7C):
        struct.pack_into("<I", head, at, 1043)  # tamaño del audio en inglés
    struct.pack_into("<I", head, 0x78, 2000)  # muestras
    name = b"BAO_0x20970425"
    sub = forge.BAO_TYPE + struct.pack("<II", 0, len(name)) + name + b"\0" * 9 + bytes(head)
    table = struct.pack("<HII", 1, 0x77, len(sub))
    packed = forge.lzo1x_decompress(_lzo_literals(sub[:-3]))  # termina con tres ceros: la referencia los repite
    assert packed == sub
    zone = _forge_block([(table, table)]) + _forge_block([(sub, _lzo_literals(sub[:-3]))])
    _forge(game / "DataPC_Acre.forge", [("Acre", zone), ("Cell_1", b"nada")])
    voice = forge.BAO + b"\0" * 996  # 1000 bytes: más corto que en inglés
    _forge(game / "DataPC_StreamedSoundsspa.forge", [(f"Spanish_BAO_0x{sid:08x}", voice), ("Spanish_BAO_0x5fffffff", voice)])

    heads, starts = forge.headers(game)
    assert heads == {sid: bytes(head)} and starts == {}
    assert archives.find(game) and [i.path.name for i in archives.find(game)] == ["DataPC_StreamedSoundsspa.forge"]
    fixed = forge.fit_header(heads[sid], len(voice))
    assert struct.unpack_from("<I", fixed, 0x30)[0] == 960 and struct.unpack_from("<I", fixed, 0x78)[0] == round(2000 * 917 / 1000)

    seen = {}

    def fake_run(*args, timeout=0, cwd=None):  # vgmstream: anota qué recibió y deja un WAV
        files = sorted(p.name for p in cwd.iterdir())
        seen["files"] = files
        seen["header"] = (cwd / f"Spanish_BAO_0x{sid:08x}.bao").read_bytes()
        (cwd / f"Spanish_BAO_0x{sid:08x}.bao.wav").write_bytes(_wav(0.1))
        return type("R", (), {"returncode": 0})()

    monkeypatch.setattr(vgm, "_run", fake_run)
    done, failed = archives.extract(game, archives.find(game))
    assert done == 1 and [why for _, why in failed] == ["No se encontró la cabecera del audio"]
    assert seen["files"] == [f"English_BAO_0x{sid:08x}", f"Spanish_BAO_0x{sid:08x}.bao"]
    assert seen["header"] == fixed
    assert (game / "Revoz" / "DataPC_StreamedSoundsspa.forge" / f"Spanish_BAO_0x{sid:08x}.wav").is_file()


# --- CRI CPK ---


def _cri_utf(columns: list[tuple[str, int, list]]) -> bytes:
    """Una tabla "@UTF" de CRI con un valor por fila en cada columna (tipos 4=u32, 6=u64, 0xA=texto)."""
    strings = bytearray(b"<NULL>\0")

    def text(value: str) -> int:

        at = len(strings)
        strings.extend(value.encode() + b"\0")
        return at

    fmt = {4: ">I", 6: ">Q", 0xA: ">I"}
    schema = b"".join(struct.pack(">BI", 0x50 | kind, text(name)) for name, kind, _ in columns)
    rows = len(columns[0][2])
    data = b"".join(
        struct.pack(fmt[kind], text(values[r]) if kind == 0xA else values[r]) for r in range(rows) for _, kind, values in columns
    )
    width = sum(struct.calcsize(fmt[kind]) for _, kind, _ in columns)
    rows_at = 0x18 + len(schema)
    strings_at = rows_at + len(data)
    head = struct.pack(">HHIIIHHI", 1, rows_at, strings_at, strings_at + len(strings), 0, len(columns), width, rows)
    body = head + schema + data + bytes(strings)
    return b"@UTF" + struct.pack(">I", len(body)) + body


def _layla(raw: bytes) -> bytes:
    """CRILAYLA de prueba: literales y, cuando se repiten tres bytes, una referencia hacia atrás."""
    head, body = raw[:0x100], raw[0x100:]
    bits: list[int] = []

    def put(value: int, count: int) -> None:
        bits.extend((value >> (count - 1 - k)) & 1 for k in range(count))

    at = len(body) - 1
    while at >= 0:
        if 2 <= at and at + 3 < len(body) and body[at - 2 : at + 1] == body[at + 1 : at + 4]:
            put(1, 1), put(0, 13), put(0, 2)  # copiar 3 bytes desde 3 más adelante
            at -= 3
        else:
            put(0, 1), put(body[at], 8)
            at -= 1
    bits += [0] * (-len(bits) % 8)
    stream = bytes(int("".join(map(str, bits[i : i + 8])), 2) for i in range(0, len(bits), 8))[::-1]
    return b"CRILAYLA" + struct.pack("<II", len(body), len(stream)) + stream + head


def test_crilayla_round_trip():
    raw = bytes(range(256)) + _wav(0.05) + b"xyz" * 40
    assert archives.crilayla(_layla(raw)) == raw


def test_cpk_extracts_plain_and_compressed_audio(tmp_path):
    game = tmp_path / "Sega"
    game.mkdir()
    plain, packed = _wav(0.2), _wav(0.3, 11025)
    stored = [plain, _layla(packed)]
    toc_at, content_at = 0x800, 0x1000
    offsets, pos = [], content_at
    for data in stored:
        offsets.append(pos - toc_at)  # desde el índice
        pos += len(data)
    toc = _cri_utf([
        ("DirName", 0xA, ["voice", "voice"]),
        ("FileName", 0xA, ["hola.wav", "chau.wav"]),
        ("FileSize", 4, [len(d) for d in stored]),
        ("ExtractSize", 4, [len(plain), len(packed)]),
        ("FileOffset", 6, offsets),
    ])  # fmt: skip
    info = _cri_utf([("TocOffset", 6, [toc_at]), ("ContentOffset", 6, [content_at])])
    out = (b"CPK " + struct.pack("<IQ", 0xFF, len(info)) + info).ljust(toc_at, b"\0")
    out += (b"TOC " + struct.pack("<IQ", 0xFF, len(toc)) + toc).ljust(content_at - toc_at, b"\0")
    (game / "data.cpk").write_bytes(out + b"".join(stored))

    assert scan.identify(game / "data.cpk") == ("CRI (.cpk)", scan.PACK) and scan.support("CRI (.cpk)", scan.PACK) == scan.EXTRACT
    done, failed = archives.extract(game, archives.find(game))
    assert (done, failed) == (2, [])
    base = game / "Revoz" / "data.cpk" / "voice"
    assert (base / "hola.wav").read_bytes() == plain and (base / "chau.wav").read_bytes() == packed


def test_cpk_with_scrambled_table_is_not_read(tmp_path):
    (tmp_path / "x.cpk").write_bytes(b"CPK " + b"\0" * 12 + b"\x1f\x9e\xf3\xf5" + b"\0" * 0x800)
    done, failed = archives.extract(tmp_path, archives.find(tmp_path))
    assert done == 0 and failed and "cifrada" in failed[0][1]


def test_edited_extracted_clip_is_installed_without_copy(tmp_path):
    import os

    game = tmp_path / "Novela"
    (game / "game").mkdir(parents=True)
    _rpa(game / "game" / "voices.rpa", {"voz/hola.wav": _wav(1.0)})
    assert archives.extract(game, archives.find(game)) == (1, [])
    lines = pj.build_lines(game)
    assert install.edited(lines, game) == []  # recién extraído: nada editado

    clip = Path(lines[0].path)
    clip.write_bytes(_wav(2.0))  # el usuario lo editó (ej. en Audacity) y lo guardó después de extraer
    later = (game / "Revoz" / valve.MAP_FILE).stat().st_mtime + 10
    os.utime(clip, (later, later))
    edited = install.edited(lines, game)
    assert [line.dub_path for line in edited] == [str(clip)] and lines[0].dub_path == ""  # no toca el proyecto

    result = install.install_without_copy(edited, game, targets=valve.targets(game))
    assert result.done == 1
    assert audio.duration(game / "game" / "voz" / "hola.wav") == pytest.approx(2.0, abs=0.05)  # Ren'Py: suelto en game/


def _sine(n: int, rate: int = 16000) -> list[int]:
    import math

    return [int(8000 * math.sin(2 * math.pi * 440 * k / rate)) for k in range(n)]


def test_ubisoft_ima_round_trip():
    import math

    template = b"\x05\x00\x6e\x00\xaf\x7a\x44\x47\x21\x00\x00\x00\x00\x00\x0a\x00".ljust(forge.IMA_HEAD, b"\0")
    src = _sine(8000)
    enc = forge.ima_encode(src, template)
    assert len(enc) == forge.IMA_HEAD + (8000 - 10) // 2 and enc[:16] == template[:16]
    dec = forge.ima_decode(enc)
    err = sum((a - b) ** 2 for a, b in zip(src, dec)) or 1
    assert len(dec) == 8000 and 10 * math.log10(sum(x * x for x in src) / err) > 25


def test_forge_voice_is_rewritten_in_place(tmp_path):
    template = b"\x05\x00\x6e\x00\xaf\x7a\x44\x47\x21\x00\x00\x00\x00\x00\x0a\x00".ljust(forge.IMA_HEAD, b"\0")
    voice = forge.BAO + b"\0" * 0x24 + forge.ima_encode(_sine(4000), template)
    other = forge.BAO + b"\0" * 0x24 + b"\x11" * 300
    path = tmp_path / "DataPC_StreamedSoundsspa.forge"
    _forge(path, [("Spanish_BAO_0x50000001", voice), ("Spanish_BAO_0x50000002", other)])
    data = bytearray(path.read_bytes())
    pos = struct.unpack_from("<Q", data, 0x100)[0]
    stamp = struct.pack("<I", len(voice)) + b"HASH1234"
    data[pos + 0x18B : pos + 0x197] = stamp  # copia del tamaño antes de los datos
    data[0x80:0x8C] = stamp  # y en la "tabla de nombres"
    path.write_bytes(bytes(data))

    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(struct.pack("<3000h", *_sine(3000)))  # más corta: entra
    new = forge.write_streams(path, {"Spanish_BAO_0x50000001": out.getvalue()})
    assert len(new) == len(data)
    size = 0x28 + forge.IMA_HEAD + (3000 - 10) // 2
    assert struct.unpack_from("<I", new, 0x100 + 12)[0] == size  # índice
    assert struct.unpack_from("<I", new, pos + 0x18B)[0] == size and struct.unpack_from("<I", new, 0x80)[0] == size
    assert len(forge.ima_decode(new[pos + 0x1B8 + 0x28 : pos + 0x1B8 + size])) == 3000
    second = struct.unpack_from("<Q", new, 0x110)[0]
    assert new[second:] == bytes(data[second:])  # la otra voz no se tocó


def test_project_adds_clips_extracted_later_without_touching_the_others(tmp_path):
    game = tmp_path / "Novela"
    (game / "game").mkdir(parents=True)
    _rpa(game / "game" / "voices.rpa", {"voz/hola.wav": _wav(0.5)})
    archives.extract(game, archives.find(game))
    project = pj.Project("x", "Novela", lines=pj.build_lines(game))
    project.lines[0].translation = "Hola traducido"
    assert pj.add_new_lines(project, game) == 0  # nada nuevo

    _rpa(game / "game" / "more.rpa", {"voz/chau.wav": _wav(0.7)})  # otro paquete, extraído después
    archives.extract(game, archives.find(game))
    assert pj.add_new_lines(project, game) == 1
    by_id = {line.id: line for line in project.lines}
    assert by_id["Revoz/game/voices.rpa/voz/hola.wav"].translation == "Hola traducido"
    assert by_id["Revoz/game/more.rpa/voz/chau.wav"].duration == pytest.approx(0.7, abs=0.02)
    assert pj.add_new_lines(project, game) == 0  # no se repite


def test_extract_to_another_folder_then_move_it(tmp_path, monkeypatch):
    import shutil

    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    game = tmp_path / "Novela"
    (game / "game").mkdir(parents=True)
    _rpa(game / "game" / "voices.rpa", {"voz/hola.wav": _wav(0.5)})
    other = tmp_path / "OtroDisco" / "Revoz - Novela"
    valve.set_extract_dir(game, other)
    assert valve.extract_dir(game) == other
    assert archives.extract(game, archives.find(game)) == (1, [])
    assert not (game / "Revoz").exists() and (other / "game" / "voices.rpa" / "voz" / "hola.wav").is_file()

    project = pj.Project("x", "Novela", lines=pj.build_lines(game))
    assert pj.add_new_lines(project, game) == 1  # los extraídos en otra carpeta también entran
    line = project.lines[0]
    assert line.id == "Revoz/game/voices.rpa/voz/hola.wav" and Path(line.path).is_file()
    line.translation = "Hola"

    moved = tmp_path / "TercerDisco" / "Revoz - Novela"  # el usuario la cambia de lugar
    shutil.move(str(other), str(moved))
    valve.set_extract_dir(game, moved)
    assert pj.add_new_lines(project, game) == 0 and Path(project.lines[0].path) == moved / "game/voices.rpa/voz/hola.wav"
    assert project.lines[0].translation == "Hola"

    dub = tmp_path / "dub.wav"
    dub.write_bytes(_wav(1.0))
    project.lines[0].dub_path = str(dub)
    assert install.install(project.lines, game, tmp_path / "bk", targets=valve.targets(game)).done == 1
    assert audio.duration(game / "game" / "voz" / "hola.wav") == pytest.approx(1.0, abs=0.05)  # Ren'Py: suelto en game/

    valve.set_extract_dir(game, None)  # volver a <juego>/Revoz
    assert valve.extract_dir(game) == game / "Revoz"
