"""Die Personenseite mit einem Bestand dahinter - in beiden Betriebsarten.

Filmografie-Eintraege (``PersonCredit``) laufen durch denselben Abgleich wie
Kacheln (``MediaItem``), kennen aber weder ``path`` noch ``seasons`` noch
``tvdb_id``. Wer dort eines davon ungeschuetzt **liest**, bekommt einen
``AttributeError`` - in der Zusatzachse als 500, in der Hauptachse still: Der
Titel stand dann als "nicht angefragt" da, obwohl er vorliegt (Issue #19).

``test_person_detail.test_personenseite_kennt_jedes_status_feld`` bewacht nur,
was **gesetzt** wird. Hier laeuft deshalb der ganze Weg, mit Treffern im
Bestand - ohne Treffer ist keiner dieser Faelle zu sehen.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.models import FassungRecht, User
from app.routers import details
from app.services.beschaffung import NEX
from app.services.beschaffung.arr import library
from app.services.beschaffung.arr.radarr import LibraryEntry as FilmEintrag
from app.services.beschaffung.arr.sonarr import LibraryEntry as SerienEintrag
from app.services.beschaffung.nex import bestand as nex_bestand
from app.services.beschaffung.nex import client as nex_client
from app.services.beschaffung.nex import fassungen as nex_fassungen
from app.services.beschaffung.nex import system
from app.services.settings_service import save_settings

from .beschaffung.fake_nexcrate import FILM_HD, FILM_UHD, KEY, URL, FakeNexcrate
from .conftest import auth_headers, create_user

PFAD = "/api/person/77"

FILME = (100, 101)
SERIE = 300

UHD = {
    "radarr_uhd_url": "http://127.0.0.1:10",
    "radarr_uhd_api_key": "test-radarr-uhd-key",
    "sonarr_uhd_url": "http://127.0.0.1:11",
    "sonarr_uhd_api_key": "test-sonarr-uhd-key",
}

ROLLEN = pytest.mark.parametrize("rolle", ["admin", "kim"])
#: Wo der Titel liegt: nur Hauptfassung, nur 4K, beides.
LAGEN = pytest.mark.parametrize(
    ("hd", "uhd"), [(True, False), (False, True), (True, True)]
)


class _Tmdb:
    """Eine Person mit zwei Filmen und einer Serie.

    Zwei Filme, weil der stille Fehler erst ab dem zweiten Titel zu sehen war.
    """

    async def person(self, person_id: int) -> dict[str, Any]:
        filme = [
            {"id": kennung, "media_type": "movie", "character": "Rolle",
             "title": f"Film {kennung}", "release_date": "2020-01-01", "popularity": kennung}
            for kennung in FILME
        ]
        serie = {"id": SERIE, "media_type": "tv", "character": "Rolle",
                 "name": "Example Show", "first_air_date": "2011-01-01", "popularity": 5}
        return {
            "id": person_id,
            "name": "Example Person",
            "known_for_department": "Acting",
            "combined_credits": {"cast": [*filme, serie], "crew": []},
        }


@pytest.fixture(autouse=True)
def tmdb(admin_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    with SessionLocal() as db:
        save_settings(db, {"tmdb_api_key": "test-schluessel"})
    monkeypatch.setattr(details.media, "_client", lambda settings, region=None: _Tmdb())


@pytest.fixture
def nexcrate(admin_client: TestClient) -> Iterator[FakeNexcrate]:
    attrappe = FakeNexcrate()
    nex_client.use_transport(attrappe.transport())
    system.merken(attrappe._system())
    nex_bestand.verwerfen()
    nex_fassungen.vergessen()
    with SessionLocal() as db:
        save_settings(db, {"beschaffung": NEX, "nexcrate_url": URL, "nexcrate_api_key": KEY})
        nex_fassungen.schreiben(db, attrappe.versions)
        db.commit()
    try:
        yield attrappe
    finally:
        nex_client.use_transport(None)
        system.vergessen()
        nex_bestand.verwerfen()
        nex_fassungen.vergessen()


def _kopf(client: TestClient, rolle: str, *fassungen: str) -> dict[str, str] | None:
    """Der Administrator ist schon angemeldet; "kim" bekommt das 4K-Recht."""
    if rolle == "admin":
        return None
    create_user(client, "kim")
    with SessionLocal() as db:
        kim = db.query(User).filter(User.username == "kim").one()
        for kennung in fassungen:
            kim.fassung_rechte.append(
                FassungRecht(fassung_kennung=kennung, anfragen=True, auto_freigabe=False)
            )
        db.commit()
    return auth_headers(client, "kim", "passwort-1234")


def _titel(client: TestClient, kopf: dict[str, str] | None) -> dict[int, dict[str, Any]]:
    antwort = client.get(PFAD, headers=kopf)
    assert antwort.status_code == 200
    return {titel["tmdb_id"]: titel for titel in antwort.json()["credits"]}


def _wort(da: bool) -> str:
    return "downloaded" if da else "not_requested"


@ROLLEN
@LAGEN
def test_filme_aus_nexcrate(
    admin_client: TestClient, nexcrate: FakeNexcrate, rolle: str, hd: bool, uhd: bool
) -> None:
    """Der gemeldete Fall: Administrator, Titel in einer Zusatzfassung."""
    lage = [kennung for kennung, da in ((FILM_HD, hd), (FILM_UHD, uhd)) if da]
    for film in FILME:
        nexcrate.film(
            film,
            versionen=[
                nexcrate.fassung(kennung, "available", size_bytes=8_000_000_000)
                for kennung in lage
            ],
        )

    titel = _titel(admin_client, _kopf(admin_client, rolle, FILM_UHD))

    for film in FILME:
        assert titel[film]["status"] == _wort(hd)
        assert titel[film]["status_uhd"] == _wort(uhd)
        assert "path" not in titel[film]


@ROLLEN
@LAGEN
def test_filme_aus_radarr(
    arr_client: TestClient, monkeypatch: pytest.MonkeyPatch, rolle: str, hd: bool, uhd: bool
) -> None:
    bestand = {
        film: FilmEintrag(arr_id=film, has_file=True, monitored=True, path=f"/filme/{film}")
        for film in FILME
    }

    async def bibliothek(_settings: object, tier: str = "standard") -> dict:
        return bestand if (uhd if tier == "uhd" else hd) else {}

    monkeypatch.setattr(library, "movie_library", bibliothek)
    with SessionLocal() as db:
        save_settings(db, UHD)

    titel = _titel(arr_client, _kopf(arr_client, rolle, "radarr-uhd"))

    for film in FILME:
        assert titel[film]["status"] == _wort(hd)
        assert titel[film]["status_uhd"] == _wort(uhd)
        # Der Ablageort gehoert nicht in die Filmografie, auch nicht fuer
        # Administratoren.
        assert "path" not in titel[film]


@ROLLEN
@LAGEN
def test_serien_aus_sonarr(
    arr_client: TestClient, monkeypatch: pytest.MonkeyPatch, rolle: str, hd: bool, uhd: bool
) -> None:
    """Eine Filmografie nennt keine TVDB-Id - gefunden wird ueber den Titel."""
    eintrag = SerienEintrag(
        arr_id=1,
        has_file=True,
        monitored=True,
        episode_file_count=5,
        episode_count=5,
        title_key="exampleshow",
    )

    async def bibliothek(_settings: object, tier: str = "standard") -> tuple[dict, dict]:
        return {}, {"da": eintrag} if (uhd if tier == "uhd" else hd) else {}

    monkeypatch.setattr(library, "series_library", bibliothek)
    monkeypatch.setattr(
        library, "treffer_nach_titel", lambda nach_titel, *_: nach_titel.get("da")
    )
    with SessionLocal() as db:
        save_settings(db, UHD)

    titel = _titel(arr_client, _kopf(arr_client, rolle, "sonarr-uhd"))

    assert titel[SERIE]["status"] == _wort(hd)
    assert titel[SERIE]["status_uhd"] == _wort(uhd)
