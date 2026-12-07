"""Lector de Unity: detección, banco FSB5 PCM que arma Revoz, instalación con copia del original."""

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

from revoz.core import install, scan, unity, valve, vgm
from revoz.core import project as pj


def test_detects_unity_files(tmp_path):
    data = tmp_path / "Juego_Data"
    data.mkdir()
    (data / "sharedassets0.assets").write_bytes(b"\0" * 64)
    (tmp_path / "audio_narration.abundle").write_bytes(b"UnityFS\0" + b"\0" * 64)
    assert scan.identify(data / "sharedassets0.assets") == ("Unity (.assets)", scan.PACK)
    assert scan.support("Unity bundle", scan.PACK) == scan.EXTRACT
    assert {i.path.name for i in unity.find(tmp_path)} == {"sharedassets0.assets", "audio_narration.abundle"}
    assert unity.is_voice("StreamingAssets/audio_narration.abundle/intro_1.wav")
    assert not unity.is_voice("StreamingAssets/audio_sfx.abundle/swish.wav")


@pytest.mark.parametrize("rate, channels", [(44100, 2), (22050, 1), (12345, 1)])  # 12345 no está en la tabla de FMOD
def test_fsb5_pcm16_is_read_back(rate, channels):
    samples = 1000
    pcm = (np.arange(samples * channels) % 200).astype(np.int16).tobytes()
    bank = unity.fsb5_pcm16(pcm, channels, rate, samples)
    mode, found = vgm.fsb5_samples(bank)
    assert mode == vgm.FSB_PCM16
    assert (found[0]["channels"], found[0]["rate"], found[0]["samples"]) == (channels, rate, samples)
    assert bank[found[0]["offset"] : found[0]["offset"] + len(pcm)] == pcm


@pytest.mark.skipif(not vgm.available(), reason="vgmstream no está en vendor/")
def test_vgmstream_reads_the_bank_revoz_builds(tmp_path):
    pcm = (np.sin(np.arange(22050) / 5) * 5000).astype(np.int16).tobytes()
    fsb = tmp_path / "x.fsb"
    fsb.write_bytes(unity.fsb5_pcm16(pcm, 1, 22050, 22050))
    info = vgm.info(fsb)
    assert (info["sampleRate"], info["channels"], info["numberOfSamples"]) == (22050, 1, 22050)


def test_install_rewrites_the_unity_file_and_restore_brings_it_back(tmp_path, monkeypatch):
    game = tmp_path / "Juego"
    (game / "data").mkdir(parents=True)
    bundle = game / "data" / "audio_narration.abundle"
    bundle.write_bytes(b"UnityFS original" * 100)
    before = hashlib.sha256(bundle.read_bytes()).hexdigest()
    revoz = game / valve.FOLDER
    (revoz / "data" / "audio_narration.abundle").mkdir(parents=True)
    wav = revoz / "data" / "audio_narration.abundle" / "intro_1.wav"
    wav.write_bytes(b"RIFF")
    (revoz / valve.MAP_FILE).write_text(json.dumps({
        "data/audio_narration.abundle/intro_1.wav": {"source": "data/audio_narration.abundle", "path_id": 42, "target": "unity"},
    }), "utf-8")  # fmt: skip
    calls = []
    monkeypatch.setattr(unity, "replace_clips", lambda container, voices: calls.append((container, voices)) or b"UnityFS cambiado")
    targets = valve.targets(game)
    clip = targets["Revoz/data/audio_narration.abundle/intro_1.wav"]
    assert isinstance(clip, unity.Clip) and clip.path_id == 42
    line = pj.Line("Revoz/data/audio_narration.abundle/intro_1.wav", path=str(wav), dub_path=str(wav))
    result = install.install([line], game, tmp_path / "bk", targets=targets)
    assert result.done == 1 and bundle.read_bytes() == b"UnityFS cambiado"
    assert calls[0][0] == bundle and list(calls[0][1]) == [42]
    assert install.restore(game, tmp_path / "bk").done == 1
    assert hashlib.sha256(bundle.read_bytes()).hexdigest() == before


def test_unitypy_failure_leaves_the_original(tmp_path, monkeypatch):
    game = tmp_path / "Juego"
    game.mkdir()
    bundle = game / "a.abundle"
    bundle.write_bytes(b"UnityFS original")
    wav = tmp_path / "v.wav"
    wav.write_bytes(b"RIFF")

    def boom(container, voices):
        raise ValueError("versión de Unity rara")

    monkeypatch.setattr(unity, "replace_clips", boom)
    line = pj.Line("Revoz/a/x.wav", path=str(wav), dub_path=str(wav))
    result = install.install([line], game, tmp_path / "bk", targets={line.id: unity.Clip(bundle, 7)})
    assert result.done == 0 and "versión de Unity rara" in result.skipped[0][1]
    assert bundle.read_bytes() == b"UnityFS original" and install.installed(tmp_path / "bk") == 0
