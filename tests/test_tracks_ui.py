"""Pantalla de pistas: elegir líneas con la casilla, Seleccionar todo, Desde/Hasta."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from revoz.core import project as pj
from revoz.ui import translation_page as tp

app = QApplication.instance() or QApplication([])


@pytest.fixture
def page(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: None))
    lines = [pj.Line(f"sound/{who}/{n}.wav", duration=5.0) for n, who in enumerate(["barney", "barney", "barney", "scientist"])]
    project = pj.Project("1", "Juego", lines=lines)
    return tp.TranslationPage(project, tmp_path / "p.json", {}, lambda: None, lambda: None)


def _selected(page):
    return [line.selected for line in page.project.lines]


def test_select_all_toggles_like_described(page):
    page._toggle_all()  # nada elegido -> elige todas
    assert _selected(page) == [True, True, True, True]
    assert page.select_all.text() == "Quitar selección"
    page._toggle_all()  # todas elegidas -> las quita
    assert _selected(page) == [False] * 4
    page._toggle_all()
    page.model.setData(page.model.index(1, tp.CHECK), Qt.Unchecked.value, Qt.CheckStateRole)  # quito una a mano
    assert page.select_all.text() == "Seleccionar todo"
    page._toggle_all()  # faltaba una -> vuelve a elegir todas
    assert _selected(page) == [True] * 4


def test_select_all_works_on_what_the_filter_shows(page):
    page.search.setText("barney")
    page._toggle_all()
    assert _selected(page) == [True, True, True, False]
    assert page._chosen_rows() == [0, 1, 2]


def test_chosen_rows_fall_back_to_visible(page):
    assert page._chosen_rows() is None  # sin casillas: la traducción usa lo que muestra la tabla


def test_typing_from_to(page):
    model = page.model
    assert model.setData(model.index(0, tp.FROM), "1:00.5"[2:], Qt.EditRole)  # "00.5"
    assert model.setData(model.index(0, tp.TO), "2.5", Qt.EditRole)
    line = page.project.lines[0]
    assert (line.clip_start, line.clip_end) == (0.5, 2.5)
    assert model.data(model.index(0, tp.FROM)) == "0:00.5"
    assert not model.setData(model.index(0, tp.TO), "0.2", Qt.EditRole)  # Hasta antes que Desde: no se acepta
    assert not model.setData(model.index(0, tp.FROM), "abc", Qt.EditRole)
    assert model.setData(model.index(0, tp.TO), "", Qt.EditRole)  # vacío = hasta el final
    assert line.clip_end is None


def test_changing_from_to_asks_before_erasing_text(page, monkeypatch):
    line = page.project.lines[0]
    line.original, line.translation = "Okay, let's go", "Okay, vamos"
    answers = []
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: answers.pop(0)))
    model = page.model
    answers.append(QMessageBox.No)
    assert not model.setData(model.index(0, tp.FROM), "0.7", Qt.EditRole)
    assert (line.clip_start, line.translation) == (None, "Okay, vamos")  # dijo que no: no se borra nada
    answers.append(QMessageBox.Yes)
    assert model.setData(model.index(0, tp.FROM), "0.7", Qt.EditRole)
    assert (line.clip_start, line.translation) == (0.7, "")


def test_instructions_apply_to_the_playing_or_checked_tracks(page, monkeypatch):
    started = []
    monkeypatch.setattr(page, "_start_auto", lambda: started.append(True))
    lines = page.project.lines
    for line in lines:
        line.original, line.translation = "Hello", "Hola"
    page.model.playing = 1
    page.instructions.setText("con acento cordobés")
    page._apply_instructions()
    assert lines[1].instructions == "con acento cordobés" and lines[1].translation == "" and lines[1].selected
    assert lines[0].instructions == "" and lines[0].translation == "Hola" and started == [True]
    page.model.set_checked([0, 2], True)
    page.model.set_checked([1], False)
    page.instructions.setText("que suene enojado")
    page._apply_instructions()
    assert [line.instructions for line in lines[:3]] == ["que suene enojado", "con acento cordobés", "que suene enojado"]


@pytest.mark.parametrize("choice", ["Guardar copia (recomendado)", "Guardar copia en…", "No guardar copia", "Cancelar"])
def test_repack_asks_where_to_keep_the_originals(page, tmp_path, monkeypatch, choice):
    from PySide6.QtWidgets import QFileDialog

    page.backup_dir = tmp_path / "copias"
    page.project.game = 'Juego: "Edición"'

    def exec_(box):  # el usuario toca el botón de choice
        box._picked = next(b for b in box.buttons() if b.text() == choice)

    monkeypatch.setattr(QMessageBox, "exec", exec_)
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda box: box._picked)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a: str(tmp_path / "elegida")))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: QMessageBox.Yes))
    got = page._ask_backup("texto")
    expected = {
        "Guardar copia (recomendado)": tmp_path / "copias",
        "Guardar copia en…": tmp_path / "elegida" / "Revoz - originales de Juego_ _Edición_",
        "No guardar copia": None,
        "Cancelar": False,
    }[choice]
    assert got == expected
    assert page._backups() == (expected if choice == "Guardar copia en…" else tmp_path / "copias")


def test_choose_another_extract_folder_moves_what_was_extracted(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    from revoz.core import providers, scan, valve
    from revoz.core.steam import Game
    from revoz.ui.main_window import GamePage

    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    game_dir = tmp_path / "Juego"
    (game_dir / "Revoz" / "sub").mkdir(parents=True)
    (game_dir / "Revoz" / "sub" / "a.wav").write_bytes(b"RIFF")
    g = Game("folder:x", "Juego: Edición", game_dir, "", None, "Folder")
    page = GamePage(g, scan.ScanResult("green", {}, 0), None, list(providers.BUILTIN), lambda: None, lambda z: None, [g],
                    lambda a: None, lambda: None, lambda *a: None, {"language": "es-419"}, lambda *a: None)  # fmt: skip
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a: str(tmp_path / "Otro")))
    assert page._choose_extract_dir(game_dir / "Revoz")
    new = tmp_path / "Otro" / "Revoz - Juego_ Edición"
    assert valve.extract_dir(game_dir) == new and (new / "sub" / "a.wav").is_file() and not (game_dir / "Revoz").exists()
    # elegir la carpeta del juego vuelve a <juego>/Revoz (y se mueve de vuelta)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a: str(game_dir)))
    assert page._choose_extract_dir(new)
    assert valve.extract_dir(game_dir) == game_dir / "Revoz" and (game_dir / "Revoz" / "sub" / "a.wav").is_file()
