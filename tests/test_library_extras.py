"""Biblioteca: nombres limpios de carpetas, carpetas comunes, juegos por .exe, carátulas y etiquetas."""

from pathlib import Path

import pytest

from revoz.core import covers, stores


@pytest.mark.parametrize(
    "folder, name",
    [
        ("Jet-Set-Radio-SteamRIP.com", "Jet Set Radio"),
        ("Hozy [FitGirl Repack]", "Hozy"),
        ("Red_Dead_Redemption", "Red Dead Redemption"),
        ("Assassins Creed II", "Assassins Creed II"),
        ("RACCOIN v1.2.3", "RACCOIN"),
        ("Moving Out 2", "Moving Out 2"),
    ],
)
def test_clean_folder_names(folder, name):
    assert stores.clean_name(folder) == name


def test_games_folder_lists_each_game_with_a_clean_name(tmp_path):
    for d in ("Jet-Set-Radio-SteamRIP.com", "Hozy [FitGirl Repack]", "SinJuego"):
        (tmp_path / d).mkdir()
    (tmp_path / "Jet-Set-Radio-SteamRIP.com" / "jsrf.exe").write_bytes(b"MZ")
    (tmp_path / "Hozy [FitGirl Repack]" / "bin").mkdir()
    (tmp_path / "Hozy [FitGirl Repack]" / "bin" / "Hozy.exe").write_bytes(b"MZ")
    names = sorted(g.name for g in stores.list_folder_games([tmp_path]))
    assert names == ["Hozy", "Jet Set Radio"]


def test_adding_by_exe_in_a_bin_folder_uses_the_game_folder(tmp_path):
    game = tmp_path / "Juego"
    exe = game / "Binaries" / "Win64" / "juego.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"MZ")
    added = stores.add_manual(tmp_path / "manual.json", exe)
    assert added.path == game.resolve()


def test_a_game_in_a_games_folder_is_not_repeated_as_manual(tmp_path, monkeypatch):
    monkeypatch.setattr(stores.steam, "find_steam", lambda: None)
    monkeypatch.setattr(stores, "list_epic", lambda: [])
    monkeypatch.setattr(stores, "list_gog", lambda: [])
    games_dir = tmp_path / "Games"
    (games_dir / "Assassins Creed").mkdir(parents=True)
    (games_dir / "Assassins Creed" / "AC.exe").write_bytes(b"MZ")
    stores.add_manual(tmp_path / "manual.json", games_dir / "Assassins Creed")
    found = stores.all_games(tmp_path / "manual.json", [games_dir])
    assert [(g.name, g.store) for g in found] == [("Assassins Creed", "Folder")]


@pytest.mark.parametrize(
    "wanted, found, ok",
    [
        ("Assassins Creed", "Assassin's Creed™: Director's Cut Edition", True),
        ("Assassins Creed II", "Assassin's Creed® II", True),
        ("Jet Set Radio", "Jet Set Radio", True),
        ("Assassins Creed II", "Assassin's Creed® Brotherhood", False),
        ("Hozy", "Cozy Grove", False),
        ("RACCOIN", "RACCOIN: Coin Pusher Roguelike", True),
        ("RACCOIN", "RACCOIN: Coin Pusher Roguelike Soundtrack", False),
        ("Assassins Creed", "Assassin's Creed® II", False),
        ("Assassins Creed II", "Assassin's Creed® III Remastered", False),
        ("Moving Out 2", "Moving Out 2", True),
        ("Moving Out 2", "Moving Out", False),
        ("Assassins Creed", "Assassin's Creed® Unity", False),
    ],
)
def test_cover_only_for_a_good_name_match(wanted, found, ok):
    assert (covers.match(wanted, found) >= covers.MIN_MATCH) is ok


def test_wikidata_finds_games_the_store_does_not(monkeypatch):
    def fake(url, headers):
        if "storesearch" in url:
            return {"items": []}  # ya no se vende
        if "wbsearchentities" in url:
            return {"search": [{"id": "Q1", "label": "Jet Set Radio Future"}, {"id": "Q2", "label": "Jet Set Radio"}]}
        return {"entities": {"Q2": {"claims": {"P1733": [{"mainsnak": {"datavalue": {"value": "205950"}}}]}}}}

    monkeypatch.setattr(covers, "get_json", fake)
    assert covers.steam_id("Jet Set Radio") == "205950"


def test_main_exe_prefers_the_one_named_like_the_game(tmp_path):
    game = tmp_path / "Assassins Creed"
    game.mkdir()
    (game / "AnimusReforged.Altair.exe").write_bytes(b"MZ" + b"\0" * 5000)  # un mod, más grande
    (game / "AssassinsCreed_Dx9.exe").write_bytes(b"MZ" + b"\0" * 100)
    (game / "unins000.exe").write_bytes(b"MZ" + b"\0" * 9000)
    assert stores.main_exe(game).name == "AssassinsCreed_Dx9.exe"


def test_cover_search_picks_the_matching_game(monkeypatch, tmp_path):
    monkeypatch.setattr(covers, "get_json", lambda url, h: {"items": [{"id": 1, "name": "Assassin's Creed® Brotherhood"}, {"id": 33230, "name": "Assassin's Creed® II"}]})
    assert covers.steam_id("Assassins Creed II") == "33230"
    monkeypatch.setattr(covers, "get_json", lambda url, h: {"items": [{"id": 5, "name": "Otro juego"}]})
    assert covers.steam_id("Hozy") is None
    assert covers.file_for(tmp_path, "manual:abc").name == "manual_abc.v3.jpg"
