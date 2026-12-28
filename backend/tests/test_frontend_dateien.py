"""Der Auffangweg der Oberflaeche gibt nur Dateien des Frontends heraus.

⚠️ Bis 1.12.0 las er jede Datei, die der Dienst lesen darf, und zwar ohne
Anmeldung: die Datenbank und ``secret.key`` eingeschlossen (gemeldet in #20).
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import main

START = "<!doctype html><title>Oberflaeche</title>"
GEHEIM = "nicht-fuer-draussen"


@pytest.fixture
def ordner(tmp_path: Path) -> Path:
    frontend = tmp_path / "static"
    (frontend / "assets").mkdir(parents=True)
    (frontend / "index.html").write_text(START, encoding="utf-8")
    (frontend / "logo.svg").write_text("<svg/>", encoding="utf-8")
    (frontend / "assets" / "app.js").write_text("1", encoding="utf-8")
    (tmp_path / "secret.key").write_text(GEHEIM, encoding="utf-8")
    # Ein Nachbar, dessen Name mit dem des Frontends anfaengt.
    (tmp_path / "static-alt").mkdir()
    (tmp_path / "static-alt" / "secret.key").write_text(GEHEIM, encoding="utf-8")
    return frontend


@pytest.fixture
def browser(ordner: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    # Eine eigene Anwendung: die gemeinsame hat in Tests kein Frontend.
    monkeypatch.setattr(main, "app", FastAPI())
    main._mount_frontend(ordner, None)
    return TestClient(main.app)


def _versuche(ordner: Path) -> list[str]:
    geheim = str(ordner.parent / "secret.key")
    return [
        "/..%2fsecret.key",
        "/%2e%2e%2fsecret.key",
        "/assets%2f..%2f..%2fsecret.key",
        "/gibtsnicht%2f..%2f..%2fsecret.key",
        "/..%2fstatic-alt%2fsecret.key",
        "/" + quote(geheim, safe=""),
        "/" + geheim,
        "/%2f" + quote(geheim, safe=""),
    ]


def test_nichts_ausserhalb_des_frontends(browser: TestClient, ordner: Path) -> None:
    for adresse in _versuche(ordner):
        # Die Adresse unveraendert, wie sie ein Angreifer schickt.
        antwort = browser.get("http://testserver" + adresse)
        assert GEHEIM not in antwort.text, adresse
        assert antwort.text == START, adresse


def test_auch_kein_verweis_fuehrt_hinaus(browser: TestClient, ordner: Path) -> None:
    (ordner / "verweis.txt").symlink_to(ordner.parent / "secret.key")
    assert browser.get("/verweis.txt").text == START


def test_was_zum_frontend_gehoert_kommt_weiter(browser: TestClient) -> None:
    logo = browser.get("/logo.svg")
    assert logo.text == "<svg/>"
    assert logo.headers["cache-control"] == "no-cache"
    assert browser.get("/assets/app.js").text == "1"
    assert browser.get("/login").text == START
    assert browser.get("/").text == START
    assert browser.get("/api/gibtsnicht").status_code == 404


@pytest.mark.parametrize("adresse", ["/a%00b", "/" + "x" * 5000], ids=["nullzeichen", "ueberlang"])
def test_unmoegliche_namen_sind_kein_serverfehler(browser: TestClient, adresse: str) -> None:
    antwort = browser.get(adresse)
    assert antwort.status_code == 200
    assert antwort.text == START
