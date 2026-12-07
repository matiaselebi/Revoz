"""Paquetes propios de un juego con WAV adentro (como los .rpe de Getting Up): detectar, extraer, instalar en el lugar."""

import hashlib
import io
import struct
import wave
from pathlib import Path

import numpy as np
import pytest

from revoz.core import audio, embedded, install, scan, valve
from revoz.core import project as pj


def _pcm_wav(seconds: float, rate: int = 22050, freq: float = 300) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        t = np.arange(int(rate * seconds)) / rate
        w.writeframes((np.sin(2 * np.pi * freq * t) * 8000).astype(np.int16).tobytes())
    return out.getvalue()


def _ima_wav(seconds: float, rate: int = 22050, block: int = 512) -> bytes:
    """Un WAV IMA ADPCM como los de Getting Up (cabecera fmt de 20 bytes + fact)."""
    per_block = (block - 4) * 2 + 1
    total = int(rate * seconds) // per_block * per_block
    pcm = (np.sin(np.arange(total) / 7) * 6000).astype(np.int16)
    data = embedded._adpcm(pcm, "adpcm_ima_wav", rate, "mono", block, per_block, 1)
    fmt = struct.pack("<HHIIHHHH", 0x11, 1, rate, rate * block // per_block, block, 4, 2, per_block)
    body = b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt + b"fact" + struct.pack("<II", 4, total)
    body += b"data" + struct.pack("<I", len(data)) + data
    return b"RIFF" + struct.pack("<I", len(body)) + body


def _pack(wavs: list[tuple[str, bytes]]) -> bytes:
    """Paquete parecido a un .rpe: tabla (nombre + basura + posición + tamaño) y los WAV alineados a 2 KB."""
    entry, start = 44, 2048
    offsets, pos = [], start
    for _, w in wavs:
        offsets.append(pos)
        pos += (len(w) + 2047) // 2048 * 2048
    table = struct.pack("<II", 1, len(wavs)) + b"\0" * 24
    for (name, w), off in zip(wavs, offsets):
        junk = b"\x20\xf4\xba\x43" if table else b""
        table = table[:-4] + junk if len(table) > 32 else table
        table += name.encode().ljust(8, b"\0") + b"\x24\xf2\x43\x00" * 6 + struct.pack("<II", off, len(w)) + b"\x20\xf4\xba\x43"
    data = bytearray(table.ljust(start, b"\0"))
    for (_, w), off in zip(wavs, offsets):
        data = data.ljust(off, b"\0") + w
    return bytes(data.ljust((len(data) + 2047) // 2048 * 2048, b"\0")) + b"\0" * 300_000  # más de 256 KB


@pytest.fixture
def game(tmp_path):
    root = tmp_path / "Juego"
    (root / "engine" / "Dialogue").mkdir(parents=True)
    wavs = [("trn064", _ima_wav(1.0)), ("trn078", _ima_wav(0.6)), ("vl2001", _pcm_wav(0.5)), ("bf1002", _ima_wav(0.8))]
    pack = root / "engine" / "Dialogue" / "m01_dialogue.rpe"
    pack.write_bytes(_pack(wavs))
    return root, pack


def test_detects_and_names_the_wavs(game):
    root, pack = game
    assert scan.identify(pack) == ("WAV empaquetados (.rpe)", scan.PACK)
    assert scan.support("WAV empaquetados (.rpe)", scan.PACK) == scan.EXTRACT
    data = pack.read_bytes()
    found = embedded.riffs(data)
    assert len(found) == 4
    assert list(embedded.names(data, found).values()) == ["trn064", "trn078", "vl2001", "bf1002"]


def test_extract_groups_by_character(game):
    root, pack = game
    done, failed = embedded.extract(root, embedded.find(root))
    assert (done, failed) == (4, [])
    lines = {line.id: line for line in pj.build_lines(root)}
    trn = lines["Revoz/engine/Dialogue/m01_dialogue.rpe/trn/0001_trn064.wav"]
    assert trn.character == "trn" and trn.duration == pytest.approx(1.0, abs=0.05)


@pytest.mark.parametrize("which", [0, 2])  # IMA ADPCM y PCM
def test_same_size_keeps_header_and_length(game, tmp_path, which):
    _, pack = game
    data = pack.read_bytes()
    offset, size = embedded.riffs(data)[which]
    original = data[offset : offset + size]
    voice = tmp_path / "voz.wav"
    voice.write_bytes(_pcm_wav(2.0, rate=44100, freq=500))  # más larga y en otra frecuencia: se adapta y se corta
    new = embedded.same_size(original, voice)
    header = embedded._chunks(original)[b"data"][0]  # hasta donde empiezan los datos de audio
    assert len(new) == len(original) and new[:header] == original[:header] and new != original


def test_install_inside_the_pack_and_restore(game, tmp_path):
    root, pack = game
    before = hashlib.sha256(pack.read_bytes()).hexdigest()
    size_before = pack.stat().st_size
    embedded.extract(root, embedded.find(root))
    lines = pj.build_lines(root)
    voice = tmp_path / "voz.wav"
    voice.write_bytes(_pcm_wav(0.3, freq=700))
    for line in lines[:2]:
        line.dub_path = str(voice)
    targets = valve.targets(root)
    result = install.install(lines[:2], root, tmp_path / "bk", targets=targets)
    assert result.done == 2 and pack.stat().st_size == size_before
    assert hashlib.sha256(pack.read_bytes()).hexdigest() != before
    # lo instalado se lee como un WAV válido con la duración original
    p = targets[lines[0].id]
    check = tmp_path / "check.wav"
    check.write_bytes(pack.read_bytes()[p.offset : p.offset + p.size])
    assert audio.duration(check) == pytest.approx(lines[0].duration, abs=0.06)
    assert install.changed(root, tmp_path / "bk") == []
    assert install.restore(root, tmp_path / "bk").done == 1  # un solo paquete
    assert hashlib.sha256(pack.read_bytes()).hexdigest() == before


def test_unknown_codec_is_skipped_not_broken(tmp_path):
    riff = b"RIFF" + struct.pack("<I", 40) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 0x1234, 1, 22050, 0, 0, 0) + b"data" + struct.pack("<I", 4) + b"\0" * 4
    voice = tmp_path / "v.wav"
    voice.write_bytes(_pcm_wav(0.1))
    with pytest.raises(ValueError):
        embedded.same_size(riff, voice)
