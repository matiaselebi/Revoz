"""Lector de Wwise, FMOD y CRI con vgmstream (simulado, para no depender del programa en los tests)."""

import io
import json
import struct
import wave
from pathlib import Path

import pytest

from revoz.core import project as pj
from revoz.core import embedded, install, scan, valve, vgm


def _fsb5(payload: bytes) -> bytes:
    """Un banco FSB5 mínimo: cabecera v1 (0x3C bytes) sin muestras ni nombres, más los datos."""
    return b"FSB5" + struct.pack("<IIIII", 1, 1, 0, 0, len(payload)) + b"\0" * (0x3C - 24) + payload


def test_scanner_and_reader_agree_on_formats():
    assert set(vgm.FORMATS) <= scan.EXTRACTABLE
    for fmt in vgm.FORMATS:
        assert scan.support(fmt, scan.EASY) == scan.EXTRACT


def test_splits_fmod_banks_glued_together():
    a, b = _fsb5(b"A" * 100), _fsb5(b"B" * 50)
    assert vgm.split_fsb5(b"basura" + a + b + b"cola") == [a, b]
    assert vgm.split_fsb5(b"sin bancos") == []


def test_find_skips_revoz_folder_and_awb_with_its_acb(tmp_path):
    (tmp_path / "audio").mkdir()
    (tmp_path / "audio" / "vo_barney.wem").write_bytes(b"RIFF\0\0\0\0WAVEfmt " + b"\0" * 64)
    (tmp_path / "audio" / "voice.acb").write_bytes(b"@UTF" + b"\0" * 64)
    (tmp_path / "audio" / "voice.awb").write_bytes(b"AFS2" + b"\0" * 64)
    (tmp_path / "Revoz").mkdir()
    (tmp_path / "Revoz" / "x.wem").write_bytes(b"RIFF\0\0\0\0WAVEfmt " + b"\0" * 64)
    found = {(i.path.name, i.fmt) for i in vgm.find(tmp_path)}
    assert found == {("vo_barney.wem", "Wwise (.wem)"), ("voice.acb", "CRI (.acb)")}


class FakeVgmstream:
    """Hace de vgmstream: los .bnk tienen 2 audios con nombre, el resto 1; -o escribe un WAV de 0.5 s."""

    def __init__(self):
        self.calls = []

    def __call__(self, *args, timeout=300):
        self.calls.append(args)
        src = Path(args[-1])
        total = 2 if src.suffix == ".bnk" else 1
        if "-m" in args:
            s = int(args[args.index("-s") + 1]) if "-s" in args else 1
            info = {"streamInfo": {"index": s - 1, "total": total, "name": f"line{s}" if total > 1 else None}}
            return type("R", (), {"stdout": json.dumps(info), "returncode": 0})()
        if src.suffix == ".hca":  # como un HCA cifrado: vgmstream falla
            return type("R", (), {"stdout": "", "returncode": 1})()
        out = io.BytesIO()
        with wave.open(out, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(22050)
            w.writeframes(b"\0\0" * 11025)
        Path(args[args.index("-o") + 1]).write_bytes(out.getvalue())
        return type("R", (), {"stdout": "", "returncode": 0})()


def test_extract_names_files_and_lines_appear_in_the_project(tmp_path, monkeypatch):
    fake = FakeVgmstream()
    monkeypatch.setattr(vgm, "_run", fake)
    game = tmp_path / "Juego"
    (game / "sound" / "english").mkdir(parents=True)
    (game / "sound" / "english" / "barney_hi.wem").write_bytes(b"RIFF\0\0\0\0WAVEfmt " + b"\0" * 64)
    (game / "sound" / "english" / "vo.bnk").write_bytes(b"BKHD" + b"\0" * 64)
    (game / "sound" / "packed.resource").write_bytes(_fsb5(b"A" * 10) + _fsb5(b"B" * 10))  # FMOD dentro de Unity
    (game / "sound" / "secret.hca").write_bytes(b"HCA\0" + b"\0" * 64)
    items = vgm.find(game)
    done, failed = vgm.extract(game, items)
    assert done == 5 and [f for f, _ in failed] == ["sound/secret.hca"]
    lines = sorted(line.id for line in pj.build_lines(game))
    assert lines == [
        "Revoz/sound/english/barney_hi.wav",
        "Revoz/sound/english/vo.bnk/0001_line1.wav",
        "Revoz/sound/english/vo.bnk/0002_line2.wav",
        "Revoz/sound/packed.resource/01_0001.wav",
        "Revoz/sound/packed.resource/02_0001.wav",
    ]
    assert all("-i" in c for c in fake.calls if "-o" in c)  # sin repetir los loops
    targets = valve.targets(game)
    # un .wem suelto se reemplaza en el lugar; un banco FMOD comprimido todavía no se puede instalar
    wem = targets["Revoz/sound/english/barney_hi.wav"]
    assert isinstance(wem, embedded.Patch) and wem.container.name == "barney_hi.wem" and wem.offset == 0
    assert targets["Revoz/sound/packed.resource/01_0001.wav"] is None
    line = pj.Line("Revoz/sound/packed.resource/01_0001.wav", path=str(game / "Revoz/sound/packed.resource/01_0001.wav"))
    line.dub_path = line.path
    assert install.install([line], game, tmp_path / "bk", targets=targets).skipped[0][1] == install.NOT_YET


def test_missing_vgmstream_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(vgm, "exe", lambda: None)
    (tmp_path / "a.wem").write_bytes(b"RIFF\0\0\0\0WAVEfmt " + b"\0" * 64)
    done, failed = vgm.extract(tmp_path, vgm.find(tmp_path))
    assert done == 0 and "Falta vgmstream" in failed[0][1]


@pytest.mark.skipif(not vgm.available(), reason="vgmstream no está en vendor/")
def test_real_vgmstream_runs():
    assert json.loads(vgm._run("-V").stdout)["version"]  # -V termina con código 1 pero imprime su versión


def _fsb5_pcm16(samples: list[int], rate_index: int = 8, stereo: bool = True) -> bytes:
    """Banco FSB5 sin comprimir (modo 2 = PCM 16 bits) con varias muestras, como los de Unity."""
    channels = 2 if stereo else 1
    datas = [b"\x11\x11" * n * channels for n in samples]
    headers, offset = b"", 0
    for n, d in zip(samples, datas):
        raw = (rate_index << 1) | ((1 if stereo else 0) << 5) | ((offset // 32) << 7) | (n << 34)
        headers += struct.pack("<Q", raw)
        offset += (len(d) + 31) // 32 * 32
    body = b"".join(d.ljust((len(d) + 31) // 32 * 32, b"\0") for d in datas)
    head = b"FSB5" + struct.pack("<IIIIII", 1, len(samples), len(headers), 0, len(body), vgm.FSB_PCM16)
    return head.ljust(0x3C, b"\0") + headers + body


def test_fmod_pcm16_samples_are_located():
    bank = _fsb5_pcm16([1000, 500])
    mode, samples = vgm.fsb5_samples(bank)
    assert mode == vgm.FSB_PCM16
    assert [(s["channels"], s["rate"]) for s in samples] == [(2, 44100), (2, 44100)]
    assert bank[samples[0]["offset"] : samples[0]["offset"] + 4000] == b"\x11\x11" * 2000
    assert samples[0]["size"] == 4000 and samples[1]["size"] == 2000


def test_fmod_pcm16_inside_unity_file_installs_in_place(tmp_path):
    game = tmp_path / "Juego"
    game.mkdir()
    res = game / "sharedassets0.resource"
    res.write_bytes(b"cabecera" + _fsb5_pcm16([1000]) + _fsb5_pcm16([700]))
    item = vgm.Item(res, "FMOD (.fsb)", res.stat().st_size)
    target = vgm._target(item, part=1, subsong=1, total=1)
    assert target["target"] == "patch-pcm16" and target["size"] == 2800
    voice = tmp_path / "voz.wav"
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        w.writeframes(b"\x00\x10" * 22050)
    voice.write_bytes(out.getvalue())
    before = res.read_bytes()
    patch = embedded.Patch(res, target["offset"], target["size"], "pcm16", target["channels"], target["rate"])
    line = pj.Line("Revoz/x.wav", path=str(voice), dub_path=str(voice))
    result = install.install([line], game, tmp_path / "bk", targets={"Revoz/x.wav": patch})
    after = res.read_bytes()
    assert result.done == 1 and len(after) == len(before)
    changed = [i for i in range(len(before)) if before[i] != after[i]]
    assert changed and min(changed) >= target["offset"] and max(changed) < target["offset"] + target["size"]
    assert install.restore(game, tmp_path / "bk").done == 1 and res.read_bytes() == before


def test_compressed_wwise_says_it_needs_the_wwise_tool(tmp_path):
    fmt = struct.pack("<HHIIHH", 0xFFFF, 1, 48000, 0, 0, 0)
    riff = b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt + b"data" + struct.pack("<I", 8) + b"\0" * 8
    riff = b"RIFF" + struct.pack("<I", len(riff)) + riff
    voice = tmp_path / "v.wav"
    with wave.open(str(voice), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        w.writeframes(b"\0\0" * 100)
    with pytest.raises(ValueError, match="programa de Wwise"):
        embedded.same_size(riff, voice)
