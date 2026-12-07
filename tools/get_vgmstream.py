"""Baja vgmstream (lector de formatos de audio de juegos) a vendor/vgmstream, para incluirlo en el .exe.

Versión fija y comprobada por su huella SHA-256: si el archivo no coincide, no se usa.
vgmstream: https://github.com/vgmstream/vgmstream (licencia ISC, ver vendor/vgmstream/COPYING).
"""

from __future__ import annotations

import hashlib
import io
import sys
import urllib.request
import zipfile
from pathlib import Path

VERSION = "r2168"
URL = f"https://github.com/vgmstream/vgmstream/releases/download/{VERSION}/vgmstream-win64.zip"
SHA256 = "692d45070852a35c1fa42726aa3c9de528e44eec925d37d99b1074256b99a229"
DEST = Path(__file__).resolve().parents[1] / "vendor" / "vgmstream"


def main() -> int:
    if (DEST / "vgmstream-cli.exe").is_file():
        print("vgmstream ya está en", DEST)
        return 0
    print("Bajando", URL)
    data = urllib.request.urlopen(urllib.request.Request(URL, headers={"User-Agent": "Revoz-build"}), timeout=120).read()
    digest = hashlib.sha256(data).hexdigest()
    if digest != SHA256:
        print(f"La huella no coincide ({digest}): no se usa el archivo.")
        return 1
    DEST.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            name = Path(info.filename).name  # sin carpetas: nada se escribe fuera de DEST
            if name and not info.is_dir():
                (DEST / name).write_bytes(z.read(info))
    print("Listo:", DEST)
    return 0


if __name__ == "__main__":
    sys.exit(main())
