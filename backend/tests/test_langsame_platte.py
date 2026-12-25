"""Eine langsame Platte unter der Datenbank darf niemanden aussperren.

Auf einem NAS mit schlafenden oder ausgelasteten Platten dauert "auf die
Platte zwingen" (fsync) Sekunden. Zwei Dinge halten das von den anderen
Schreibern fern, und beide sind leise zu verlieren: ``synchronous=NORMAL``
(sonst wartet jedes ``commit`` mit der Schreibsperre in der Hand) und ein
Vorrat, der auch im Leerlauf eine Verbindung offen haelt (sonst entsteht das
Schreibprotokoll bei jedem Schreiber neu). Dazu "zuletzt benutzt" am
Zugriffs-Schluessel: Es ist ein Vermerk und darf das Lesen nicht aufhalten.
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text, update
from sqlalchemy.exc import IntegrityError, OperationalError

import app.db as db_modul
from app.config import get_settings
from app.db import SessionLocal, engine, vermerken
from app.main import app
from app.models import ApiKey, User

#: Deutlich unter ``WARTEN_MS``, mit Luft fuer einen ausgelasteten Rechner.
GLEICH = 3.0


@contextmanager
def gesperrt() -> Iterator[None]:
    """Ein anderer Schreiber haelt die Sperre, wie einer, der auf die Platte wartet."""
    anderer = sqlite3.connect(get_settings().db_path, isolation_level=None)
    try:
        anderer.execute("BEGIN IMMEDIATE")
        yield
    finally:
        anderer.execute("ROLLBACK")
        anderer.close()


def _wartezeit(db) -> int:
    return db.execute(text("PRAGMA busy_timeout")).scalar_one()


def _schluessel(client: TestClient) -> dict[str, str]:
    antwort = client.post("/api/auth/me/schluessel", json={"name": "Kachel"})
    assert antwort.status_code == 201, antwort.text
    return {"Authorization": f"Bearer {antwort.json()['schluessel']}"}


def _zuletzt() -> object:
    with SessionLocal() as db:
        return db.query(ApiKey).one().last_used_at


def test_jede_verbindung_zwingt_nur_beim_zurueckschreiben_auf_die_platte() -> None:
    # Mehrere zugleich, damit auch frische Verbindungen darunter sind.
    sitzungen = [SessionLocal() for _ in range(db_modul.VORRAT_PLAETZE + 2)]
    try:
        for db in sitzungen:
            assert db.execute(text("PRAGMA journal_mode")).scalar_one() == "wal"
            assert db.execute(text("PRAGMA synchronous")).scalar_one() == 1, "1 ist NORMAL"
    finally:
        for db in sitzungen:
            db.close()


def _protokoll() -> Path:
    pfad = get_settings().db_path
    return pfad.with_name(pfad.name + "-wal")


def test_das_schreibprotokoll_bleibt_im_leerlauf_liegen() -> None:
    """Der Vorrat haelt eine Verbindung offen, auch wenn niemand etwas will."""
    engine.dispose()
    with TestClient(app):
        assert engine.pool.checkedout() == 0, "gerade benutzt niemand die Datenbank"
        assert engine.pool.checkedin() >= 1, "und trotzdem ist eine Verbindung offen"
        nummer = _protokoll().stat().st_ino
        for _ in range(3):
            with SessionLocal() as db:
                db.execute(text("CREATE TABLE IF NOT EXISTS probe_langsam (x INTEGER)"))
                db.execute(text("INSERT INTO probe_langsam VALUES (1)"))
                db.commit()
            assert engine.pool.checkedin() >= 1
            assert _protokoll().stat().st_ino == nummer, "alle schreiben in dasselbe Protokoll"
    with SessionLocal() as db:
        db.execute(text("DROP TABLE probe_langsam"))
        db.commit()


def test_ein_schluessel_liest_waehrend_ein_anderer_schreibt(admin_client: TestClient) -> None:
    kopf = _schluessel(admin_client)
    with gesperrt():
        beginn = time.perf_counter()
        antwort = admin_client.get("/api/auth/me", headers=kopf)
        dauer = time.perf_counter() - beginn
    assert antwort.status_code == 200, antwort.text
    assert dauer < GLEICH
    assert _zuletzt() is None
    # Die naechste Anfrage holt den Vermerk nach.
    assert admin_client.get("/api/auth/me", headers=kopf).status_code == 200
    assert _zuletzt() is not None


def test_die_schluesselregeln_gelten_auch_ohne_vermerk(admin_client: TestClient) -> None:
    """Nach dem Zurueckrollen wird der Eintrag neu gelesen, nicht vergessen."""
    antwort = admin_client.post("/api/auth/me/schluessel", json={"name": "Kachel", "nur_lesen": True})
    assert antwort.status_code == 201, antwort.text
    kopf = {"Authorization": f"Bearer {antwort.json()['schluessel']}"}
    with gesperrt():
        verboten = admin_client.post("/api/auth/me/schluessel", json={"name": "x"}, headers=kopf)
    assert verboten.status_code == 403
    assert verboten.json()["detail"]["code"] == "apikey_read_only"


def _wartezeiten_im_vorrat() -> set[int]:
    """Was jede aufgehobene Verbindung an Wartezeit mitbringt, wenn sie wieder entnommen wird."""
    sitzungen = [SessionLocal() for _ in range(db_modul.VORRAT_PLAETZE)]
    try:
        return {_wartezeit(db) for db in sitzungen}
    finally:
        for db in sitzungen:
            db.close()


def test_ein_vermerk_wartet_kurz_und_der_naechste_schreiber_wieder_lang(admin_client: TestClient) -> None:
    # ⚠️ Nach jedem Ausgang einzeln nachsehen: Die Verbindung geht zurueck in
    # den Vorrat, und ein spaeterer Vermerk stellte sie sonst nebenbei richtig.
    gesehen: list[int] = []
    with SessionLocal() as db:
        assert vermerken(db, lambda: gesehen.append(_wartezeit(db))) is True
    assert gesehen == [db_modul.VERMERK_WARTEN_MS]
    assert _wartezeiten_im_vorrat() == {db_modul.WARTEN_MS}, "nach einem gelungenen Vermerk"

    with SessionLocal() as db, gesperrt():
        assert vermerken(db, lambda: db.execute(update(User).values(username="x"))) is False
        assert db.query(User).filter(User.username == "x").count() == 0
    assert _wartezeiten_im_vorrat() == {db_modul.WARTEN_MS}, "nach einem entfallenen"

    with SessionLocal() as db, pytest.raises(OperationalError, match="no such table"):
        vermerken(db, lambda: db.execute(text("UPDATE gibt_es_nicht SET x = 1")))
    assert _wartezeiten_im_vorrat() == {db_modul.WARTEN_MS}, "nach einem echten Fehler"

    # Was kein Datenbankfehler ist, und einer, der nicht von einer Sperre kommt:
    # Beides soll beim Aufrufer ankommen, und nichts davon soll stehen bleiben.
    def scheitern() -> None:
        db.execute(update(User).values(username="x"))
        raise ValueError("mit Absicht")

    with SessionLocal() as db:
        with pytest.raises(ValueError, match="mit Absicht"):
            vermerken(db, scheitern)
        assert db.query(User).filter(User.username == "x").count() == 0, "zurueckgerollt"
    assert _wartezeiten_im_vorrat() == {db_modul.WARTEN_MS}, "nach einem Fehler im Aufruf"

    # Hier scheitert erst das ``flush`` in ``vermerken``, nicht der Aufruf selbst.
    def ohne_namen() -> None:
        db.query(User).first().username = None

    with SessionLocal() as db, pytest.raises(IntegrityError):
        vermerken(db, ohne_namen)
    assert _wartezeiten_im_vorrat() == {db_modul.WARTEN_MS}, "nach einer verletzten Regel"
