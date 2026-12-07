"""Instalar la voz traducida en el juego y volver al original con un clic.

Antes de reemplazar un audio se guarda una copia del original en la carpeta de backups de Revoz
(nunca dentro del juego). Un manifiesto anota, por archivo, el hash del original y el del instalado:
- Restaurar solo pisa los archivos que siguen siendo los que puso Revoz.
- Si la tienda actualizó el juego y cambió un audio, se nota (el hash ya no coincide) y no se pisa a ciegas.
- Si algo falla a mitad de la instalación, lo que se instaló en esa pasada vuelve al original solo.

Audios extraídos de un paquete (por ejemplo un VPK de Valve): no se reemplaza la copia extraída sino el archivo
"destino" que indica el lector (ej. `hl2/custom/revoz/sound/...`). Si ese archivo no existía, restaurar lo borra.
"""

from __future__ import annotations

import json
import os
import shutil
import struct
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from revoz.core import embedded, fit
from revoz.core.cache import file_hash

MANIFEST = "manifest.json"


@dataclass
class Result:
    done: int = 0  # archivos instalados o restaurados
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (archivo, motivo)
    changed: list[str] = field(default_factory=list)  # archivos que el juego cambió por su cuenta (actualización)


def _load(backup_dir: Path) -> dict:
    try:
        return json.loads((backup_dir / MANIFEST).read_text("utf-8"))
    except (OSError, ValueError):
        return {"files": {}}


def _save(backup_dir: Path, manifest: dict) -> None:
    backup_dir.mkdir(parents=True, exist_ok=True)
    tmp = backup_dir / (MANIFEST + ".tmp")
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), "utf-8")
    os.replace(tmp, backup_dir / MANIFEST)


def _relative(path: Path, game_path: Path) -> str | None:
    """Ruta dentro del juego ("valve/sound/x.wav"), o None si el archivo no está adentro (nunca se toca nada afuera)."""
    try:
        return path.resolve().relative_to(game_path.resolve()).as_posix()
    except ValueError:
        return None


def installed(backup_dir: Path) -> int:
    return len(_load(backup_dir)["files"])


def changed(game_path: Path, backup_dir: Path) -> list[str]:
    """Archivos instalados que ya no son los de Revoz: los reemplazó una actualización del juego."""
    out = []
    for rel, info in _load(backup_dir)["files"].items():
        current = game_path / rel
        if not current.is_file() or file_hash(current) != info["installed"]:
            out.append(rel)
    return out


NOT_YET = "Este formato se extrajo para traducirlo, pero instalarlo en el juego todavía no se puede"


def edited(lines, game_path: Path) -> list:
    """Audios extraídos a <juego>/Revoz que se editaron después de extraerlos y no tienen voz traducida:
    se instalan tal cual (como si fueran su propia voz traducida)."""
    from dataclasses import replace

    from revoz.core import valve

    stamp = valve.extract_dir(game_path) / valve.MAP_FILE
    if not stamp.is_file():
        return []
    # ponytail: "editado" = guardado después de la última extracción; guardar un hash por audio si esto confunde
    since = stamp.stat().st_mtime + 1
    base = valve.extract_dir(game_path).resolve()
    out = []
    for line in lines:
        path = Path(line.path)
        if line.dub_path and Path(line.dub_path).is_file():
            continue
        try:
            if base in path.resolve().parents and path.stat().st_mtime > since:
                out.append(replace(line, dub_path=str(path)))
        except OSError:
            continue
    return out


def install_without_copy(lines, game_path: Path, progress=None, targets: dict | None = None) -> Result:
    """Instala pisando los originales: las copias se usan solo mientras dura (si algo falla, vuelve todo atrás)
    y después se borran."""
    import tempfile

    with tempfile.TemporaryDirectory(prefix="revoz_sin_copia_") as tmp:
        return install(lines, game_path, Path(tmp), progress, targets)


def install(lines, game_path: Path, backup_dir: Path, progress=None, targets: dict | None = None) -> Result:
    """Reemplaza los audios del juego por la voz traducida (en el mismo formato que el original).
    lines: líneas del proyecto; se instalan las que tienen voz generada. progress(hechos, total).
    targets: {id de línea: archivo destino, o None si no se puede instalar} para audios extraídos de paquetes."""
    targets = targets or {}
    patches = [line for line in lines if isinstance(targets.get(line.id), embedded.Patch) and line.dub_path and Path(line.dub_path).is_file()]
    clips = [line for line in lines if type(targets.get(line.id)).__name__ == "Clip" and line.dub_path and Path(line.dub_path).is_file()]
    zipped = [line for line in lines if type(targets.get(line.id)).__name__ == "ZipEntry" and line.dub_path and Path(line.dub_path).is_file()]
    afs = [line for line in lines if type(targets.get(line.id)).__name__ in ("AfsEntry", "GmEntry", "GodotEntry", "ForgeEntry") and line.dub_path and Path(line.dub_path).is_file()]
    lines = [line for line in lines if line not in patches and line not in clips and line not in zipped and line not in afs]
    manifest = _load(backup_dir)
    manifest["game_path"] = str(game_path)
    files = manifest["files"]
    result = Result()
    todo = [line for line in lines if line.dub_path and Path(line.dub_path).is_file()]
    this_run: list[str] = []
    try:
        for n, line in enumerate(todo, 1):
            extracted = line.id in targets
            if extracted and targets[line.id] is None:
                result.skipped.append((line.id, NOT_YET))
                continue
            target = Path(targets[line.id]) if extracted else Path(line.path)
            rel = _relative(target, game_path)
            if rel is None or (not extracted and not target.is_file()):
                result.skipped.append((line.id, "El audio no está suelto en la carpeta del juego"))
                continue
            backup = backup_dir / "files" / rel
            if rel not in files or not target.is_file() or file_hash(target) != files[rel]["installed"]:
                if target.is_file():
                    # Primera vez, o el juego trajo un audio nuevo en una actualización: ese es el original ahora
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(target, backup)
                    files[rel] = {"original": file_hash(backup), "installed": ""}
                else:  # archivo nuevo (ej. en la carpeta custom de Valve): restaurar = borrarlo
                    files[rel] = {"original": "", "installed": ""}
            reference = Path(line.path) if extracted else backup  # de dónde sale el formato del original
            try:
                fit.encode_like(Path(line.dub_path), reference, target)
            except ValueError as e:  # formato que no se sabe escribir: el original queda intacto
                result.skipped.append((line.id, str(e)))
                if not files[rel]["installed"]:
                    del files[rel]
                    backup.unlink(missing_ok=True)
                continue
            except BaseException:
                if not files[rel]["installed"]:
                    del files[rel]  # no llegó a instalarse: no queda anotado
                raise
            files[rel]["installed"] = file_hash(target)
            this_run.append(rel)
            result.done += 1
            _save(backup_dir, manifest)
            if progress:
                progress(n, len(todo))
    except BaseException:
        if this_run:
            restore(game_path, backup_dir, only=set(this_run))  # vuelta atrás automática
        raise
    try:
        _install_patches(patches, targets, game_path, backup_dir, manifest, result, this_run)
        _install_unity(clips, targets, game_path, backup_dir, manifest, result, this_run)
        _install_zip(zipped, targets, game_path, backup_dir, manifest, result, this_run)
        _install_afs(afs, targets, game_path, backup_dir, manifest, result, this_run)
    except BaseException:
        if this_run:
            restore(game_path, backup_dir, only=set(this_run))
        raise
    manifest["date"] = datetime.now().isoformat(timespec="seconds")
    _save(backup_dir, manifest)
    return result


def _install_patches(lines, targets, game_path: Path, backup_dir: Path, manifest: dict, result: Result, this_run: list) -> None:
    """Audios dentro de un paquete del juego: se reemplazan en el mismo lugar con el mismo tamaño.
    Se guarda una copia del paquete entero antes del primer cambio; restaurar vuelve a poner esa copia."""
    files = manifest["files"]
    by_container: dict[Path, list] = {}
    for line in lines:
        by_container.setdefault(targets[line.id].container, []).append(line)
    for container, group in by_container.items():
        rel = _relative(container, game_path)
        if rel is None or not container.is_file():
            result.skipped += [(line.id, "El paquete no está en la carpeta del juego") for line in group]
            continue
        backup = backup_dir / "files" / rel
        if rel not in files or file_hash(container) != files[rel]["installed"]:
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(container, backup)
            files[rel] = {"original": file_hash(backup), "installed": ""}
        original = backup.read_bytes()
        changed = 0
        with open(container, "r+b") as f:
            for line in group:
                patch = targets[line.id]
                try:
                    if patch.kind == "pcm16":
                        data = embedded.raw_pcm16(Path(line.dub_path), patch.size, patch.channels, patch.rate)
                    else:
                        data = embedded.same_size(original[patch.offset : patch.offset + patch.size], Path(line.dub_path))
                except (ValueError, OSError) as e:
                    result.skipped.append((line.id, str(e)))
                    continue
                if rel not in this_run:
                    this_run.append(rel)
                f.seek(patch.offset)
                f.write(data)
                changed += 1
        if changed:
            files[rel]["installed"] = file_hash(container)
            result.done += changed
            _save(backup_dir, manifest)
        elif not files[rel]["installed"]:
            del files[rel]
            backup.unlink(missing_ok=True)


def _install_unity(lines, targets, game_path: Path, backup_dir: Path, manifest: dict, result: Result, this_run: list) -> None:
    """AudioClips de Unity: se vuelve a guardar el archivo con las voces nuevas (con copia del original antes)."""
    from revoz.core import unity

    files = manifest["files"]
    by_container: dict[Path, list] = {}
    for line in lines:
        by_container.setdefault(targets[line.id].container, []).append(line)
    for container, group in by_container.items():
        rel = _relative(container, game_path)
        if rel is None or not container.is_file():
            result.skipped += [(line.id, "El archivo de Unity no está en la carpeta del juego") for line in group]
            continue
        backup = backup_dir / "files" / rel
        if rel not in files or file_hash(container) != files[rel]["installed"]:
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(container, backup)
            files[rel] = {"original": file_hash(backup), "installed": ""}
        try:
            data = unity.replace_clips(container, {targets[line.id].path_id: Path(line.dub_path) for line in group})
        except Exception as e:  # UnityPy no pudo con este archivo: el original queda como estaba
            result.skipped += [(line.id, f"No se pudo guardar el archivo de Unity: {e}") for line in group]
            if not files[rel]["installed"]:
                del files[rel]
                backup.unlink(missing_ok=True)
            continue
        if rel not in this_run:
            this_run.append(rel)
        tmp = container.with_name(container.name + ".revoz-tmp")
        tmp.write_bytes(data)
        os.replace(tmp, container)
        files[rel]["installed"] = file_hash(container)
        result.done += len(group)
        _save(backup_dir, manifest)


def _install_zip(lines, targets, game_path: Path, backup_dir: Path, manifest: dict, result: Result, this_run: list) -> None:
    """id Tech: las voces van a un paquete extra (zzz_revoz.pk3) que el motor carga último. Los originales no se tocan;
    restaurar borra ese paquete."""
    import tempfile

    from revoz.core import archives

    files = manifest["files"]
    by_container: dict[Path, list] = {}
    for line in lines:
        by_container.setdefault(targets[line.id].container, []).append(line)
    for container, group in by_container.items():
        rel = _relative(container, game_path)
        if rel is None:
            result.skipped += [(line.id, "El paquete no está en la carpeta del juego") for line in group]
            continue
        if rel not in files:
            if container.is_file():  # ya había uno con ese nombre que no es de Revoz: se guarda igual
                backup = backup_dir / "files" / rel
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(container, backup)
                files[rel] = {"original": file_hash(backup), "installed": ""}
            else:
                files[rel] = {"original": "", "installed": ""}
        new_files = {}
        with tempfile.TemporaryDirectory(prefix="revoz_zip_") as tmp_name:
            for line in group:
                entry = targets[line.id]
                tmp = Path(tmp_name) / Path(entry.inner).name
                try:
                    fit.encode_like(Path(line.dub_path), Path(line.path), tmp)  # mismo formato que el original
                except (ValueError, OSError) as e:
                    result.skipped.append((line.id, str(e)))
                    continue
                new_files[entry.inner] = tmp.read_bytes()
        if not new_files:
            if not files[rel]["installed"]:
                del files[rel]
            continue
        data = archives.write_override(container, new_files)
        if rel not in this_run:
            this_run.append(rel)
        container.parent.mkdir(parents=True, exist_ok=True)
        tmp = container.with_name(container.name + ".revoz-tmp")
        tmp.write_bytes(data)
        os.replace(tmp, container)
        files[rel]["installed"] = file_hash(container)
        result.done += len(new_files)
        _save(backup_dir, manifest)


def _install_afs(lines, targets, game_path: Path, backup_dir: Path, manifest: dict, result: Result, this_run: list) -> None:
    """Paquetes AFS de CRI: se vuelven a armar con los audios nuevos (con copia del original antes)."""
    import tempfile

    from revoz.core import archives

    files = manifest["files"]
    by_container: dict[Path, list] = {}
    for line in lines:
        by_container.setdefault(targets[line.id].container, []).append(line)
    for container, group in by_container.items():
        rel = _relative(container, game_path)
        if rel is None or not container.is_file():
            result.skipped += [(line.id, "El paquete no está en la carpeta del juego") for line in group]
            continue
        backup = backup_dir / "files" / rel
        if rel not in files or file_hash(container) != files[rel]["installed"]:
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(container, backup)
            files[rel] = {"original": file_hash(backup), "installed": ""}
        replace = {}
        with tempfile.TemporaryDirectory(prefix="revoz_afs_") as tmp_name:
            for line in group:
                tmp = Path(tmp_name) / Path(line.path).name
                try:
                    fit.encode_like(Path(line.dub_path), Path(line.path), tmp)  # mismo formato que el original
                except (ValueError, OSError) as e:
                    result.skipped.append((line.id, str(e)))
                    continue
                replace[targets[line.id].index] = tmp.read_bytes()
        if not replace:
            if not files[rel]["installed"]:
                del files[rel]
                backup.unlink(missing_ok=True)
            continue
        kind = type(targets[group[0].id]).__name__
        try:
            if kind == "GodotEntry":
                from revoz.core import godot

                data = godot.write_pack(container, replace)
            elif kind == "ForgeEntry":
                from revoz.core import forge

                data = forge.write_streams(container, replace)
            else:
                data = archives.write_gm_group(container, replace) if kind == "GmEntry" else archives.write_afs(container, replace)
        except (ValueError, struct.error) as e:
            result.skipped += [(line.id, str(e)) for line in group]
            if not files[rel]["installed"]:  # no se tocó nada: la copia no hace falta
                del files[rel]
                backup.unlink(missing_ok=True)
            continue
        if rel not in this_run:
            this_run.append(rel)
        tmp = container.with_name(container.name + ".revoz-tmp")
        tmp.write_bytes(data)
        os.replace(tmp, container)
        files[rel]["installed"] = file_hash(container)
        result.done += len(replace)
        _save(backup_dir, manifest)


def restore(game_path: Path, backup_dir: Path, only: set[str] | None = None) -> Result:
    """Vuelve a poner los audios originales. Si el juego cambió un archivo por su cuenta, no lo pisa."""
    manifest = _load(backup_dir)
    files = manifest["files"]
    result = Result()
    for rel in [r for r in files if only is None or r in only]:
        target, backup = game_path / rel, backup_dir / "files" / rel
        if target.is_file() and file_hash(target) != files[rel]["installed"]:
            result.changed.append(rel)  # lo actualizó la tienda: ese ya es el original nuevo
        elif not files[rel]["original"]:  # lo creó Revoz: volver al original es borrarlo
            target.unlink(missing_ok=True)
            result.done += 1
        elif backup.is_file():
            tmp = target.with_name(target.name + ".revoz-tmp")
            shutil.copy2(backup, tmp)
            os.replace(tmp, target)
            result.done += 1
        else:
            result.skipped.append((rel, "Falta la copia del original"))
            continue
        backup.unlink(missing_ok=True)
        del files[rel]
    if files:
        _save(backup_dir, manifest)
    else:
        shutil.rmtree(backup_dir, ignore_errors=True)
    return result
