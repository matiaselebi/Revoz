"""Carátulas para los juegos que no vienen de Steam (agregados a mano o de una carpeta de juegos).

Se busca el juego por nombre en la tienda de Steam (búsqueda pública, sin cuenta) y se baja su carátula vertical.
Si la tienda no lo encuentra (o ya no se vende), se busca en Wikidata, la base de datos libre de Wikipedia, que
guarda el número de Steam de cada juego; las imágenes de Steam siguen disponibles aunque el juego no se venda.
Solo se acepta si el nombre coincide bien, para no poner la carátula de otro juego. Queda guardada en la carpeta de
datos de Revoz y no se vuelve a pedir.
"""

from __future__ import annotations

import difflib
import re
import urllib.parse
import urllib.request
from pathlib import Path

from revoz.core.providers import get_json
from revoz.core.stores import group_key
from revoz.version import USER_AGENT

SEARCH = "https://store.steampowered.com/api/storesearch/?term={term}&l=english&cc=US"
WIKIDATA_SEARCH = "https://www.wikidata.org/w/api.php?action=wbsearchentities&format=json&language=en&type=item&limit=10&search={term}"
WIKIDATA_CLAIMS = "https://www.wikidata.org/w/api.php?action=wbgetentities&format=json&props=claims&ids={ids}"
STEAM_APP_ID = "P1733"  # propiedad de Wikidata: número de la aplicación en Steam
IMAGES = (  # vertical como la biblioteca de Steam; si no hay, la horizontal
    "https://shared.cloudflare.steamstatic.com/store_item_assets/steam/apps/{id}/library_600x900.jpg",
    "https://shared.cloudflare.steamstatic.com/store_item_assets/steam/apps/{id}/library_600x900_2x.jpg",
    "https://shared.cloudflare.steamstatic.com/store_item_assets/steam/apps/{id}/header.jpg",
)
MIN_MATCH = 0.9  # casi igual: mejor sin carátula que con la de otro juego
EDITION_WORDS = r"\b(director s cut|directors cut|definitive|complete|goty|game of the year|remastered|edition|enhanced|deluxe|gold)\b"


def file_for(folder: Path, appid: str) -> Path:
    return folder / (re.sub(r"[^\w.-]", "_", appid) + ".v3.jpg")  # v3: las de antes podían ser de otro juego o un ícono


def _core(name: str) -> str:
    """Nombre para comparar: sin signos ni palabras de edición ("Director's Cut", "GOTY"…)."""
    key = group_key(name.replace("'", ""))
    return " ".join(re.sub(EDITION_WORDS, " ", key).split())


NOT_A_GAME = re.compile(r"\b(soundtrack|ost|dlc|demo|artbook|season pass|playtest)\b", re.IGNORECASE)


_ROMAN = {"ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10}


def _numbers(name: str) -> set[int]:
    """Los números de la saga en un nombre: "assassins creed ii" -> {2}, "moving out 2" -> {2}."""
    out = set()
    for word in name.split():
        if word.isdigit() and len(word) <= 2:
            out.add(int(word))
        elif word in _ROMAN:
            out.add(_ROMAN[word])
    return out


def match(wanted: str, found: str) -> float:
    """Qué tan parecidos son los nombres (1 = iguales). También compara contra el título sin subtítulo:
    "RACCOIN" coincide con "RACCOIN: Coin Pusher Roguelike". Bandas sonoras, DLC y demos no cuentan."""
    if NOT_A_GAME.search(found):
        return 0.0
    a = _core(wanted)
    if _numbers(a) != _numbers(_core(found)):  # "Assassin's Creed II" no es "Assassin's Creed III" ni el 1
        return 0.0
    titles = {found, re.split(r"\s*[:–]\s*|\s+-\s+", found)[0]}
    best = 0.0
    for title in titles:
        b = _core(title)
        if a and b:
            best = max(best, 1.0 if a == b else difflib.SequenceMatcher(None, a, b).ratio())
    return best


def steam_id(name: str) -> str | None:
    """El id de Steam del juego con ese nombre, o None si no hay uno que coincida bien."""
    data = get_json(SEARCH.format(term=urllib.parse.quote(name)), {})
    best, score = None, 0.0
    for item in (data.get("items") or []) if isinstance(data, dict) else []:
        s = match(name, str(item.get("name", "")))
        if s > score:
            best, score = str(item.get("id")), s
    return best if score >= MIN_MATCH else _wikidata_id(name)


def _wikidata_id(name: str) -> str | None:
    """El número de Steam según Wikidata, para el juego cuyo nombre coincide."""
    found = get_json(WIKIDATA_SEARCH.format(term=urllib.parse.quote(name)), {"User-Agent": USER_AGENT})
    results = found.get("search", []) if isinstance(found, dict) else []
    good = [r["id"] for r in results if max(match(name, str(r.get("label", ""))), match(name, str(r.get("match", {}).get("text", "")))) >= MIN_MATCH]
    if not good:
        return None
    data = get_json(WIKIDATA_CLAIMS.format(ids="|".join(good[:5])), {"User-Agent": USER_AGENT})
    for qid in good[:5]:
        claims = (data.get("entities", {}).get(qid, {}) or {}).get("claims", {})
        for claim in claims.get(STEAM_APP_ID, []):
            value = claim.get("mainsnak", {}).get("datavalue", {}).get("value")
            if isinstance(value, str) and value.isdigit():
                return value
    return None


def fetch(name: str, dst: Path) -> bool:
    """Busca y guarda la carátula. Devuelve True si quedó guardada."""
    sid = steam_id(name)
    if not sid:
        return False
    for url in IMAGES:
        try:
            req = urllib.request.Request(url.format(id=sid), headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=15) as r:
                data = r.read(5_000_000)
        except OSError:
            continue
        if data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n":  # solo imágenes de verdad
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)
            return True
    return False
