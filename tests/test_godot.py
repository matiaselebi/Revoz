"""Godot (.pck): leer el paquete (Godot 3 y 4), sacar audios sueltos e importados e instalar rearmando el paquete."""

import hashlib
import io
import struct
import wave
from pathlib import Path

import pytest

from revoz.core import archives, audio, fit, godot, install, scan, valve
from revoz.core import project as pj

HASH = "0123456789abcdef0123456789abcdef"


def _wav(seconds: float, rate: int = 22050, channels: int = 1) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x10\x00" * int(rate * seconds) * channels)
    return out.getvalue()


def _pck(path: Path, files: dict[str, bytes], version: int = 1, exe: bytes = b"") -> None:
    """Un .pck como los de Godot (versión 1: Godot 3, 2: Godot 4, 3: Godot 4.4). Con exe, pegado al final."""
    head = godot.MAGIC + struct.pack("<4I", version, 4 if version > 1 else 3, 2, 0)
    entries = [(f"res://{name}".encode(), data) for name, data in files.items()]

    def directory(offsets):
        out = struct.pack("<I", len(entries))
        for (raw, data), at in zip(entries, offsets):
            raw += b"\0" * (-len(raw) % 4)
            out += struct.pack("<I", len(raw)) + raw + struct.pack("<QQ", at, len(data)) + hashlib.md5(data).digest()
            out += struct.pack("<I", 0) if version >= 2 else b""
        return out

    body = b"".join(data for _, data in entries)
    rel = [sum(len(d) for _, d in entries[:k]) for k in range(len(entries))]
    if version == 3:
        base = len(head) + 4 + 8 + 8 + 64
        pck = head + struct.pack("<IQQ", godot.REL_FILEBASE, base, base + len(body)) + b"\0" * 64 + body + directory(rel)
    else:
        size = len(head) + (12 if version == 2 else 0) + 64 + len(directory(rel))
        start = len(exe)
        offsets = [start + size + r for r in rel] if version == 1 else rel
        fields = struct.pack("<IQ", 0, start + size) if version == 2 else b""
        pck = head + fields + b"\0" * 64 + directory(offsets) + body
    path.write_bytes(exe + pck + (struct.pack("<Q", len(pck)) + godot.MAGIC if exe else b""))


def _s(text: str) -> bytes:
    raw = text.encode() + b"\0"
    return struct.pack("<I", len(raw)) + raw


def _rsrc(rtype: str, props: list[tuple[str, bytes]], major: int = 3) -> bytes:
    """Un recurso binario de Godot con un solo recurso interno (props: nombre y valor ya codificado)."""
    head = b"RSRC" + struct.pack("<5I", 0, 0, major, 1, 3) + _s(rtype) + struct.pack("<Q", 0)
    head += struct.pack("<IQ", 0, 0) + b"\0" * 44 if major >= 4 else b"\0" * 56
    head += struct.pack("<I", len(props)) + b"".join(_s(n) for n, _ in props) + struct.pack("<I", 0)
    start = len(head) + 4 + len(_s("local://1")) + 8
    res = _s(rtype) + struct.pack("<I", len(props)) + b"".join(struct.pack("<I", i) + v for i, (_, v) in enumerate(props))
    return head + struct.pack("<I", 1) + _s("local://1") + struct.pack("<Q", start) + res


def _raw(data: bytes) -> bytes:
    return struct.pack("<II", godot.RAW_ARRAY, len(data)) + data + b"\0" * (-len(data) % 4)


def _int(value: int, kind: int = godot.INT) -> bytes:
    return struct.pack("<Ii", kind, value)


def _ogg(tmp_path: Path, seconds: float) -> bytes:
    src = tmp_path / "src.wav"
    src.write_bytes(_wav(seconds))
    dst = tmp_path / "src.ogg"
    fit._transcode(src, dst, "ogg", "vorbis", 22050, "stereo", "fltp")
    return dst.read_bytes()


def _ogg_pages(data: bytes) -> tuple[list[list[bytes]], list[int]]:
    """Paquetes de cada página (los que terminan en ella) y su granule, como los guarda Godot 4."""
    pages, granules, pending, p = [], [], b"", 0
    while p < len(data):
        n = data[p + 26]
        lacing = data[p + 27 : p + 27 + n]
        body = p + 27 + n
        packets = []
        for size in lacing:
            pending += data[body : body + size]
            body += size
            if size < 255:
                packets.append(pending)
                pending = b""
        pages.append(packets)
        granules.append(struct.unpack_from("<q", data, p + 6)[0])
        p = body
    return pages, granules


def _import(source: str, dest: str) -> bytes:
    return f'[remap]\n\nimporter="ogg_vorbis"\ntype="AudioStreamOGGVorbis"\npath="res://{dest}"\n\n[deps]\n\nsource_file="res://{source}"\n'.encode()


def test_godot3_pack_extract_names_and_install(tmp_path):
    game = tmp_path / "Juego"
    game.mkdir()
    ogg = _ogg(tmp_path, 1.0)
    pcm = _wav(0.5)
    with wave.open(io.BytesIO(pcm)) as w:
        frames = w.readframes(w.getnframes())
    oggstr = _rsrc("AudioStreamOGGVorbis", [("data", _raw(ogg)), ("loop", _int(0, godot.BOOL))])
    sample = _rsrc("AudioStreamSample", [("data", _raw(frames)), ("format", _int(1)), ("mix_rate", _int(22050)), ("stereo", _int(0, godot.BOOL))])
    _pck(game / "Juego.pck", {
        "voces/hola.wav": _wav(0.3),
        "voces/npc1.ogg.import": _import("voces/npc1.ogg", f".import/npc1.ogg-{HASH}.oggstr"),
        f".import/npc1.ogg-{HASH}.oggstr": oggstr,
        f".import/grito.wav-{HASH}.sample": sample,
        "icon.png": b"\x89PNG",
    })  # fmt: skip
    assert scan.identify(game / "Juego.pck") == ("Godot (.pck)", scan.PACK) and scan.support("Godot (.pck)", scan.PACK) == scan.EXTRACT
    before = (game / "Juego.pck").read_bytes()

    done, failed = archives.extract(game, archives.find(game))
    assert (done, failed) == (3, [])
    out = game / "Revoz" / "Juego.pck"
    assert (out / "voces" / "hola.wav").read_bytes() == _wav(0.3)
    assert (out / "voces" / "npc1.ogg").read_bytes() == ogg  # nombre original, sacado del .import
    assert audio.duration(out / "grito.wav") == pytest.approx(0.5, abs=0.01)

    lines = {Path(line.path).name: line for line in pj.build_lines(game)}
    targets = valve.targets(game)
    assert {type(targets[line.id]).__name__ for line in lines.values()} == {"GodotEntry"}
    for name, seconds in (("npc1.ogg", 2.0), ("grito.wav", 1.5), ("hola.wav", 0.8)):
        dub = tmp_path / f"dub_{name}.wav"
        dub.write_bytes(_wav(seconds))
        lines[name].dub_path = str(dub)
    assert install.install(list(lines.values()), game, tmp_path / "bk", targets=targets).done == 3

    pack = godot.read_pack(game / "Juego.pck")
    got = {e.path: godot.read(game / "Juego.pck", e) for e in pack.entries}
    assert got["icon.png"] == b"\x89PNG" and all(hashlib.md5(d).digest() == e.md5 for e, d in zip(pack.entries, got.values()))
    for inner, name, seconds in ((f".import/npc1.ogg-{HASH}.oggstr", "a.ogg", 2.0), (f".import/grito.wav-{HASH}.sample", "b.wav", 1.5), ("voces/hola.wav", "c.wav", 0.8)):
        (tmp_path / name).write_bytes(godot.to_audio(inner, got[inner]))
        assert audio.duration(tmp_path / name) == pytest.approx(seconds, abs=0.05)
    install.restore(game, tmp_path / "bk")
    assert (game / "Juego.pck").read_bytes() == before


def test_godot4_ogg_vorbis_is_rebuilt_from_packets(tmp_path):
    ogg = _ogg(tmp_path, 1.5)
    pages, granules = _ogg_pages(ogg)
    packet_data = struct.pack("<II", godot.ARRAY, len(pages)) + b"".join(
        struct.pack("<II", godot.ARRAY, len(packets)) + b"".join(_raw(p) for p in packets) for packets in pages
    )
    positions = struct.pack("<II", godot.INT64_ARRAY, len(granules)) + struct.pack(f"<{len(granules)}q", *granules)
    res = _rsrc("OggPacketSequence", [("packet_data", packet_data), ("granule_positions", positions), ("sampling_rate", struct.pack("<If", godot.FLOAT, 22050.0))], major=4)
    for version in (2, 3):
        game = tmp_path / f"v{version}"
        game.mkdir()
        _pck(game / "game.pck", {f".godot/imported/musica.ogg-{HASH}.oggvorbisstr": res, "voz.wav": _wav(0.2)}, version=version)
        done, failed = archives.extract(game, archives.find(game))
        assert (done, failed) == (2, [])
        rebuilt = game / "Revoz" / "game.pck" / "musica.ogg"
        assert audio.duration(rebuilt) == pytest.approx(1.5, abs=0.05)
        assert valve.targets(game)["Revoz/game.pck/musica.ogg"] is None  # todavía no se instala
        assert (game / "Revoz" / "game.pck" / "voz.wav").read_bytes() == _wav(0.2)


def test_godot_pack_inside_exe_is_extracted_not_installed(tmp_path):
    _pck(tmp_path / "Juego.exe", {"voz.wav": _wav(0.2)}, exe=b"MZ" + b"\0" * 1000)
    items = archives.find(tmp_path)
    assert [(i.path.name, i.fmt) for i in items] == [("Juego.exe", "Godot (.pck)")]
    assert archives.extract(tmp_path, items) == (1, [])
    assert (tmp_path / "Revoz" / "Juego.exe" / "voz.wav").read_bytes() == _wav(0.2)
    assert valve.targets(tmp_path)["Revoz/Juego.exe/voz.wav"] is None


def test_godot_encrypted_directory_is_not_read(tmp_path):
    head = godot.MAGIC + struct.pack("<4I", 2, 4, 2, 0) + struct.pack("<IQ", godot.DIR_ENCRYPTED, 0) + b"\0" * 64
    (tmp_path / "x.pck").write_bytes(head + b"\0" * 64)
    done, failed = archives.extract(tmp_path, archives.find(tmp_path))
    assert done == 0 and "cifrada" in failed[0][1]
