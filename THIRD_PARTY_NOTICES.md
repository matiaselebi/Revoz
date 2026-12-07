# Third-party notices / Avisos de terceros

**[English](#english) · [Español](#español)**

Revoz's own source code is released under the [MIT License](LICENSE). The `Revoz.exe` published in GitHub Releases
also contains the third-party software listed below, each under its own license; because of it, the `.exe` as a whole
is distributed under the GPL-3.0 (details below). Revoz doesn't include any game files.

El código propio de Revoz se publica con la [licencia MIT](LICENSE). El `Revoz.exe` de las Releases de GitHub además
incluye el software de terceros de esta lista, cada uno con su propia licencia; por eso el `.exe` como conjunto se
distribuye bajo la GPL-3.0 (detalle más abajo). Revoz no incluye archivos de juegos.

---

## English

### Included in `Revoz.exe`

| Component | Used for | License | Source |
|---|---|---|---|
| Python | Runtime | PSF-2.0 | https://www.python.org |
| Qt / PySide6 / Shiboken6 6.12 | Interface | LGPL-3.0 | https://pyside.org · https://www.qt.io |
| faster-whisper 1.2 | Voice transcription | MIT | https://github.com/SYSTRAN/faster-whisper |
| CTranslate2 4.8 | Runs the Whisper model | MIT | https://github.com/OpenNMT/CTranslate2 |
| ONNX Runtime 1.31 | Voice activity detection | MIT | https://github.com/microsoft/onnxruntime |
| Silero VAD (inside faster-whisper) | Detects speech vs. silence | MIT | https://github.com/snakers4/silero-vad |
| tokenizers 0.23 | Whisper text tokens | Apache-2.0 | https://github.com/huggingface/tokenizers |
| huggingface-hub 2.2, hf-xet 1.7 | Downloading Whisper models | Apache-2.0 | https://github.com/huggingface/huggingface_hub |
| PyAV 19.0 | Audio decoding, fitting and writing | BSD-3-Clause | https://github.com/PyAV-Org/PyAV |
| FFmpeg 9.0 (inside PyAV) | Audio codecs and filters | LGPL-3.0-or-later (see note) | https://ffmpeg.org |
| x264, x265 (inside PyAV's FFmpeg) | Video encoders (not used by Revoz) | GPL-2.0-or-later | https://www.videolan.org/developers/x264.html · https://www.x265.org |
| libopus, libmp3lame, libvpx, libwebp, dav1d, SVT-AV1, libvmaf, zlib, libiconv (inside PyAV's FFmpeg) | Codecs | BSD / LGPL / zlib-style (see each project) | see https://github.com/PyAV-Org/pyav-ffmpeg |
| NumPy 2.5 | Audio data | BSD-3-Clause and others | https://numpy.org |
| keyring 25.7, pywin32-ctypes, jaraco.* | API keys in the Windows Credential Manager | MIT / BSD-3-Clause | https://github.com/jaraco/keyring |
| PyYAML, tqdm, filelock, fsspec, packaging, idna, protobuf, flatbuffers, more-itertools, typing_extensions | Dependencies of the above | MIT / BSD / Apache-2.0 / MPL-2.0 / PSF-2.0 | see each project on PyPI |
| **vgmstream r2168** | Reading Wwise, FMOD and CRI audio | ISC-style (full text below) | https://github.com/vgmstream/vgmstream |
| FFmpeg (vgmstream build: avcodec, avformat, avutil, swresample) | Codecs for vgmstream | LGPL-2.1-or-later | https://ffmpeg.org |
| libmpg123 (with vgmstream) | MP3 decoding | LGPL-2.1 | https://www.mpg123.de |
| libvorbis, libspeex, libcelt (with vgmstream) | Vorbis, Speex, CELT decoding | BSD-3-Clause | https://xiph.org |
| **UnityPy 1.25** | Reading and saving Unity files (AudioClips) | MIT | https://github.com/K0lb3/UnityPy |
| tpk_ar 0.2 | Unity type data for UnityPy | MIT | https://pypi.org/project/tpk-ar |
| lz4, Brotli | Unity bundle compression | BSD-3-Clause / MIT | https://github.com/python-lz4/python-lz4 · https://github.com/google/brotli |
| Pillow 13 | Required by UnityPy (images aren't used) | MIT-CMU | https://python-pillow.org |
| attrs | Required by UnityPy | MIT | https://www.attrs.org |

**License of `Revoz.exe` as a whole:** PyAV's FFmpeg 9.0.2 is built as LGPL-3.0-or-later and uses the x264 (core 165)
and x265 (4.3+1-e9b8812) libraries, which are GPL-2.0-or-later. Revoz never encodes video, but those libraries are
inside the `.exe`, so the `.exe` as a combined work is distributed under the **GNU General Public License, version 3**
(GPL-3.0-or-later). Revoz's own source code stays under the MIT license (which is GPL-compatible) and is public in this
repository. The license texts are in the [`licenses/`](licenses) folder, which is also inside the `.exe`: GPL-3.0,
GPL-2.0, LGPL-3.0 and LGPL-2.1.

**Source code (written offer):** the corresponding source of what's in the `.exe` is here:
- Revoz: this repository, at the tag of each release.
- PyAV 19.0.1: https://github.com/PyAV-Org/PyAV/tree/v19.0.1 · its FFmpeg build (FFmpeg 9.0.2, x264, x265 and the other
  codecs): https://github.com/PyAV-Org/pyav-ffmpeg · FFmpeg: https://ffmpeg.org/releases/ · x264:
  https://code.videolan.org/videolan/x264 · x265: https://bitbucket.org/multicoreware/x265_git
- vgmstream r2168: https://github.com/vgmstream/vgmstream/releases/tag/r2168
- Qt for Python (PySide6) 6.12: https://download.qt.io/official_releases/QtForPython/

For at least three years after each release, anyone who has the `.exe` can ask for a copy of that source by opening an
issue in this repository; it will be provided at no cost other than delivering it.

**Not included:** the FMOD engine (proprietary). UnityPy can use it, but Revoz installs UnityPy without it and reads
Unity audio with vgmstream instead.

**LGPL components (Qt, FFmpeg, mpg123):** they're used unmodified. You can rebuild `Revoz.exe` with different versions
of them from this repository's source with `build.bat`.

### Downloaded later, only if you choose to use them (not included in the `.exe`)

| Component | When | License |
|---|---|---|
| Whisper models (faster-whisper conversions) | First transcription | MIT |
| Piper (voices) and its voice models | Only if you pick a Piper voice, after asking | MIT (Piper); each voice has its own license; Piper's distribution includes espeak-ng (GPL-3.0) as a separate program |
| Ollama | You install it yourself | MIT |

### vgmstream license (COPYING)

```
Copyright (c) 2008-2025 Adam Gashlin, Fastelbja, Ronny Elfert, bnnm,
                        Christopher Snowhill, NicknineTheEagle, bxaimc,
                        Thealexbarney, CyberBotX, EdnessP, et al

Portions Copyright (c) 2004-2008, Marko Kreen
Portions Copyright 2001-2007  jagarl / Kazunori Ueno <jagarl@creator.club.ne.jp>
Portions Copyright (c) 1998, Justin Frankel/Nullsoft Inc.
Portions Copyright (C) 2006 Nullsoft, Inc.
Portions Copyright (c) 2005-2007 Paul Hsieh
Portions Copyright (C) 2000-2004 Leshade Entis, Entis-soft.
Portions Public Domain originating with Sun Microsystems

Permission to use, copy, modify, and distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
```

---

## Español

### Incluido en `Revoz.exe`

Lo mismo que la tabla en inglés de arriba (nombres, licencias y enlaces). En resumen:

- **Interfaz:** Qt / PySide6 (LGPL-3.0).
- **Transcripción:** faster-whisper, CTranslate2, ONNX Runtime y Silero VAD (MIT); tokenizers y huggingface-hub (Apache-2.0).
- **Audio:** PyAV (BSD-3-Clause) con FFmpeg (LGPL-3.0 o posterior) y sus códecs.
- **Formatos de juegos:** **vgmstream** (licencia tipo ISC, texto completo arriba), con su propio FFmpeg (LGPL-2.1), mpg123 (LGPL-2.1) y libvorbis, libspeex y libcelt (BSD).
- **Claves:** keyring (MIT), para guardar las API keys en el Administrador de credenciales de Windows.
- **Unity:** UnityPy y tpk_ar (MIT), lz4 (BSD-3-Clause), Brotli y attrs (MIT), Pillow (MIT-CMU).

**No incluido:** el motor FMOD (privativo). UnityPy lo puede usar, pero Revoz lo instala sin él y lee el audio de Unity
con vgmstream.

**Licencia del `Revoz.exe` completo:** el FFmpeg 9.0.2 de PyAV está armado como LGPL-3.0 o posterior y usa las
bibliotecas x264 (core 165) y x265 (4.3+1-e9b8812), que son GPL-2.0 o posterior. Revoz nunca codifica video, pero esas
bibliotecas están dentro del `.exe`, así que el `.exe` como conjunto se distribuye bajo la **Licencia Pública General de
GNU, versión 3** (GPL-3.0 o posterior). El código propio de Revoz sigue siendo MIT (compatible con la GPL) y está
publicado en este repositorio. Los textos de las licencias están en la carpeta [`licenses/`](licenses), que también va
dentro del `.exe`: GPL-3.0, GPL-2.0, LGPL-3.0 y LGPL-2.1.

**Código fuente (oferta escrita):** el código de lo que trae el `.exe` está acá:
- Revoz: este repositorio, en la etiqueta de cada release.
- PyAV 19.0.1: https://github.com/PyAV-Org/PyAV/tree/v19.0.1 · cómo arma su FFmpeg (FFmpeg 9.0.2, x264, x265 y los demás
  códecs): https://github.com/PyAV-Org/pyav-ffmpeg · FFmpeg: https://ffmpeg.org/releases/ · x264:
  https://code.videolan.org/videolan/x264 · x265: https://bitbucket.org/multicoreware/x265_git
- vgmstream r2168: https://github.com/vgmstream/vgmstream/releases/tag/r2168
- Qt para Python (PySide6) 6.12: https://download.qt.io/official_releases/QtForPython/

Durante al menos tres años después de cada release, cualquiera que tenga el `.exe` puede pedir una copia de ese código
abriendo un issue en este repositorio; se entrega sin otro costo que el de enviarlo.

**Componentes LGPL (Qt, FFmpeg, mpg123):** se usan sin modificar. Cualquiera puede volver a armar `Revoz.exe` con otras
versiones de ellos desde el código de este repositorio con `build.bat`.

### Se descargan después, solo si elegís usarlos (no vienen en el `.exe`)

- **Modelos de Whisper:** la primera vez que transcribís (MIT).
- **Piper y sus voces:** solo si elegís una voz de Piper, después de preguntarte (Piper es MIT; cada voz tiene su licencia; Piper trae espeak-ng, GPL-3.0, como programa aparte).
- **Ollama:** lo instalás vos (MIT).
