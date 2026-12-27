"""Mitteilungen an die iPhone-App - was hier still falsch sein kann.

⚠️ **Nichts davon scheitert laut.** Ein falsches Siegel nimmt das Relay an, und
auf dem Telefon steht nur "Neue Mitteilung". Ein Geraet, dessen Schluessel
widerrufen wurde, klingelt weiter. Eine Art, die nur Entscheider angeht, landet
bei jemandem, der die Anfrage gar nicht kennen soll.

Deshalb oeffnet der Doppelgaenger des Geraets jede Mitteilung mit seinem privaten
Schluessel und liest nach, und deshalb wird jede Regel zweimal geprueft: beim
Vormerken und noch einmal beim Verschicken.
"""

from __future__ import annotations

import asyncio
import base64
import http.server
import json
import logging
import re
import socket
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

import httpx
import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateTable

from app.config import Settings, get_settings
from app.crypto import decrypt
from app.db import SessionLocal
from app.models import (
    ApiKey,
    Base,
    ChannelKind,
    ChannelMessage,
    ChannelTarget,
    MediaRequest,
    MediaType,
    NotificationType,
    Role,
    Ticket,
    TitleRating,
    TitleWatch,
    User,
    utcnow,
)
from app.services import app_push, channel_outbox, notify, watch, webpush
from app.services.channels import app as kanal
from app.services.channels import base
from app.services.settings_service import load_settings

from .conftest import ADMIN, create_user

RELAY = "https://relay.example.com"
IPHONE = "11111111-aaaa-4bbb-8ccc-000000000001"
IPAD = "22222222-aaaa-4bbb-8ccc-000000000002"


# --------------------------------------------------------------------------- #
# Ein Geraet, das seine Mitteilungen wirklich oeffnet - und ein Relay davor
# --------------------------------------------------------------------------- #


class Geraet:
    """Ein iPhone: eigene Kennung, eigenes Ticket, eigener privater Schluessel."""

    def __init__(self, device: str = IPHONE, ticket: str | None = None) -> None:
        self.device = device
        self.ticket = ticket or f"1.geheimes-ticket-{device}"
        self._privat = X25519PrivateKey.generate()

    @property
    def key(self) -> str:
        roh = self._privat.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
        return base64.b64encode(roh).decode()

    def oeffnen(self, enc: str, info: bytes = b"nexview-push-v1") -> dict:
        """Aus der Beschreibung nachgebaut, nicht aus ``channels/app.py`` geholt."""
        roh = base64.b64decode(enc, validate=True)
        geheimnis = self._privat.exchange(X25519PublicKey.from_public_bytes(roh[:32]))
        siegel = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(geheimnis)
        return json.loads(ChaCha20Poly1305(siegel).decrypt(roh[32:44], roh[44:], None))

    def anmelden(self, client: TestClient, kopf: dict[str, str], **extra: str) -> dict:
        antwort = client.put(
            f"/api/app/1/push/{self.device}",
            json={
                "ticket": self.ticket,
                "key": self.key,
                "language": "de",
                "name": "iPhone von Kim",
                **extra,
            },
            headers=kopf,
        )
        assert antwort.status_code == 200, antwort.text
        return antwort.json()


class Relay:
    """Faengt ab, was ``send`` hinausschicken will."""

    def __init__(self) -> None:
        self.status = 200
        self.fehler: Exception | None = None
        self.sendungen: list[tuple[str, dict]] = []
        self.clients: list[dict] = []
        #: Wird bei jeder Sendung gerufen, bevor das Relay antwortet.
        self.dabei: Callable[[], None] | None = None

    def __call__(self, **einstellungen):
        self.clients.append(einstellungen)
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_a):
        return False

    async def post(self, url, json=None):
        self.sendungen.append((url, json))
        if self.dabei is not None:
            self.dabei()
        if self.fehler is not None:
            raise self.fehler
        return httpx.Response(self.status, request=httpx.Request("POST", url))

    def an(self, geraet: Geraet) -> list[dict]:
        return [geraet.oeffnen(r["enc"]) for _, r in self.sendungen if r["ticket"] == geraet.ticket]


@pytest.fixture
def relay(monkeypatch: pytest.MonkeyPatch) -> Relay:
    doppel = Relay()
    monkeypatch.setattr(kanal.httpx, "AsyncClient", doppel)
    monkeypatch.setattr(get_settings(), "push_relay", RELAY)
    return doppel


def _kopf(username: str = ADMIN["username"], **extra: object) -> dict[str, str]:
    """Ein API-Schluessel, wie ihn die gekoppelte App hat."""
    from app.services import api_schluessel

    with SessionLocal() as db:
        user = db.scalars(select(User).where(User.username == username)).one()
        _, klartext = api_schluessel.anlegen(db, user, name="iPhone", **extra)
    return {"Authorization": f"Bearer {klartext}"}


def _person(client: TestClient, username: str, **extra: object) -> dict[str, str]:
    create_user(client, username, **extra)
    return _kopf(username)


def _user_id(username: str) -> int:
    with SessionLocal() as db:
        return db.scalars(select(User.id).where(User.username == username)).one()


def _aendern(username: str, **werte: object) -> None:
    with SessionLocal() as db:
        user = db.scalars(select(User).where(User.username == username)).one()
        for feld, wert in werte.items():
            setattr(user, feld, wert)
        db.commit()


def _melden(
    kind: NotificationType = NotificationType.download_complete,
    username: str = ADMIN["username"],
    titel: str | None = "Dune",
    **extra: object,
) -> None:
    """Eine Glockenmeldung fuer diesen Menschen, wie die Anwendung sie anlegt."""
    with SessionLocal() as db:
        user = db.scalars(select(User).where(User.username == username)).one()
        notify.create(db, user=user, kind=kind, message_key="test", title=titel, **extra)
        db.commit()


def _anfrage(username: str, **werte: object) -> int:
    with SessionLocal() as db:
        anfrage = MediaRequest(
            user_id=_user_id(username),
            **{
                "media_type": MediaType.movie,
                "tmdb_id": 438631,
                "title": "Dune",
                "release_date": "2021-09-15",
                "fassung_kennung": "standard",
                **werte,
            },
        )
        db.add(anfrage)
        db.commit()
        return anfrage.id


def _zur_anfrage(kind: NotificationType, username: str, anfrage_id: int) -> None:
    with SessionLocal() as db:
        notify.create(
            db,
            user=db.scalars(select(User).where(User.username == username)).one(),
            kind=kind,
            message_key="test",
            request=db.get(MediaRequest, anfrage_id),
        )
        db.commit()


def _verschicken() -> int:
    with SessionLocal() as db:
        return asyncio.run(channel_outbox.process(db, load_settings(db)))


def _zeilen(username: str | None = None) -> list[ChannelTarget]:
    with SessionLocal() as db:
        abfrage = select(ChannelTarget).where(ChannelTarget.channel == ChannelKind.app)
        if username is not None:
            abfrage = abfrage.where(ChannelTarget.user_id == _user_id(username))
        return list(db.scalars(abfrage.order_by(ChannelTarget.id)))


def _wartend() -> int:
    with SessionLocal() as db:
        return len(channel_outbox._offen(db))


def _arten(stand: dict) -> dict[str, bool]:
    return {art["id"]: art["on"] for gruppe in stand["groups"] for art in gruppe["kinds"]}


def _stand(client: TestClient, kopf: dict[str, str], device: str = IPHONE, sprache: str = "de") -> dict:
    antwort = client.get(f"/api/app/1/push/{device}?language={sprache}", headers=kopf)
    assert antwort.status_code == 200, antwort.text
    return antwort.json()


def _waehlen(
    client: TestClient, kopf: dict[str, str], arten: dict[str, bool], device: str = IPHONE
) -> httpx.Response:
    return client.put(f"/api/app/1/push/{device}/kinds", json={"kinds": arten}, headers=kopf)


# --------------------------------------------------------------------------- #
# Die Startfrage und das Relay
# --------------------------------------------------------------------------- #


def test_die_startfrage_sagt_ob_der_server_es_kann(
    admin_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "push_relay", RELAY)
    assert admin_client.get("/api/app/1/me").json()["push"] is True
    monkeypatch.setattr(get_settings(), "push_relay", "")
    assert admin_client.get("/api/app/1/me").json()["push"] is False


@pytest.mark.parametrize(
    ("eingetragen", "gilt"),
    [
        ("https://relay.example.com/", "https://relay.example.com"),
        ("  http://relay.example.com:8080 ", "http://relay.example.com:8080"),
        ("", ""),
        ("   ", ""),
        ("relay.example.com", ""),
        ("ftp://relay.example.com", ""),
        ("https://[relay", ""),
    ],
)
def test_die_adresse_des_relays(eingetragen: str, gilt: str) -> None:
    assert Settings(push_relay=eingetragen).push_relay == gilt


def test_die_testreihe_kennt_das_echte_relay_nicht() -> None:
    assert Settings().push_relay == "http://127.0.0.1:9"


def test_ohne_relay_geht_nichts_hinaus(
    admin_client: TestClient, relay: Relay, monkeypatch: pytest.MonkeyPatch
) -> None:
    kopf, iphone = _kopf(), Geraet()
    assert iphone.anmelden(admin_client, kopf)["on"] is True
    _melden()

    monkeypatch.setattr(get_settings(), "push_relay", "")
    # Was schon wartete, geht auch nicht mehr, und Neues kommt nicht dazu.
    assert _verschicken() == 0
    _melden()
    assert _wartend() == 0
    assert _stand(admin_client, kopf)["on"] is False
    assert iphone.anmelden(admin_client, kopf)["on"] is False
    antwort = admin_client.post(f"/api/app/1/push/{IPHONE}/test", headers=kopf)
    assert (antwort.status_code, antwort.json()["detail"]["code"]) == (502, "push_relay_failed")
    assert relay.sendungen == []


def test_ohne_geraet_keine_verbindung(admin_client: TestClient, relay: Relay) -> None:
    kopf = _kopf()
    _stand(admin_client, kopf)
    _melden()
    assert _verschicken() == 0
    assert relay.clients == []


# --------------------------------------------------------------------------- #
# Anmelden und erneuern
# --------------------------------------------------------------------------- #


def test_ein_unbekanntes_geraet_zeigt_die_vorgaben(admin_client: TestClient) -> None:
    kopf = _person(admin_client, "kim")
    deutsch = _stand(admin_client, kopf)
    assert deutsch["on"] is False
    assert all(_arten(deutsch).values()) and _arten(deutsch)
    assert deutsch["groups"][0]["title"] == "Anfragen und Titel"
    # Fragen legt nichts an.
    assert _zeilen() == []

    # Was der Server nicht spricht, ist Englisch.
    franzoesisch = _stand(admin_client, kopf, sprache="fr")
    assert franzoesisch == _stand(admin_client, kopf, sprache="en")
    assert franzoesisch["groups"][0]["title"] == "Requests and titles"


def test_anmelden_legt_genau_eine_zeile_an(admin_client: TestClient, relay: Relay) -> None:
    kopf, iphone = _person(admin_client, "kim"), Geraet()
    stand = iphone.anmelden(admin_client, kopf)
    assert stand == {**_stand(admin_client, kopf), "on": True}

    zeile, *weitere = _zeilen()
    assert weitere == []
    assert zeile.user_id == _user_id("kim")
    assert zeile.api_key_id is not None
    assert zeile.name == "iPhone von Kim"
    # Das Ticket ist ein Zugang zum Geraet und liegt da wie jedes Passwort.
    assert iphone.ticket not in zeile.password
    assert decrypt(zeile.password) == iphone.ticket
    # Anmelden allein spricht das Relay nicht an.
    assert relay.clients == []


def test_erneuern_behaelt_die_auswahl_und_das_wartende(
    admin_client: TestClient, relay: Relay
) -> None:
    kopf, iphone = _person(admin_client, "kim"), Geraet()
    iphone.anmelden(admin_client, kopf)
    assert _waehlen(admin_client, kopf, {"watch": False}).status_code == 200
    vorher = _zeilen()[0]
    _melden(username="kim")

    iphone.ticket = "1.frisches-ticket"
    stand = iphone.anmelden(admin_client, kopf, language="en")
    assert _arten(stand)["watch"] is False
    assert _arten(stand)["download_complete"] is True
    assert stand["groups"][0]["title"] == "Requests and titles"

    nachher, *weitere = _zeilen()
    assert weitere == []
    assert nachher.id == vorher.id
    assert nachher.created_at > vorher.created_at
    # Ein Start der App ist kein Abmelden: Was wartete, kommt mit dem neuen Ticket.
    assert _verschicken() == 1
    assert len(relay.an(iphone)) == 1


def test_der_name_ist_eine_kurze_zeile(admin_client: TestClient) -> None:
    kopf = _kopf()
    Geraet().anmelden(admin_client, kopf, name="  Kims\n\x1b[31m iPad " + "x" * 200)
    name = _zeilen()[0].name
    assert name.startswith("Kims [31m iPad xxx") and len(name) == 80
    Geraet().anmelden(admin_client, kopf, name=" ")
    assert _zeilen()[0].name == "iPhone"


def test_ohne_api_schluessel_kein_geraet(admin_client: TestClient) -> None:
    """Aus einer Browser-Sitzung: Es gaebe nichts, was man widerrufen koennte."""
    antwort = admin_client.put(
        f"/api/app/1/push/{IPHONE}", json={"ticket": "1.x", "key": Geraet().key}
    )
    assert (antwort.status_code, antwort.json()["detail"]["code"]) == (403, "push_braucht_schluessel")
    assert _zeilen() == []


def test_ein_nur_lesen_schluessel_meldet_nichts_an(admin_client: TestClient) -> None:
    kopf = _kopf(nur_lesen=True)
    antwort = admin_client.put(f"/api/app/1/push/{IPHONE}", json={}, headers=kopf)
    assert (antwort.status_code, antwort.json()["detail"]["code"]) == (403, "apikey_read_only")


@pytest.mark.parametrize(
    "falsch",
    [
        {"ticket": ""},
        {"ticket": "   "},
        {"ticket": "x" * 2001},
        {"key": ""},
        {"key": "kein base64!"},
        {"key": "schlüssel"},
        {"key": base64.b64encode(b"zu kurz").decode()},
        {"key": base64.b64encode(b"x" * 33).decode()},
        # 32 Byte, aber ein Punkt kleiner Ordnung: Das Geheimnis waere immer dasselbe.
        {"key": base64.b64encode(bytes(32)).decode()},
        {"key": base64.b64encode(b"\x01" + bytes(31)).decode()},
    ],
)
def test_unbrauchbares_wird_abgelehnt(admin_client: TestClient, falsch: dict[str, str]) -> None:
    kopf, iphone = _kopf(), Geraet()
    antwort = admin_client.put(
        f"/api/app/1/push/{IPHONE}",
        json={"ticket": iphone.ticket, "key": iphone.key, **falsch},
        headers=kopf,
    )
    assert (antwort.status_code, antwort.json()["detail"]["code"]) == (422, "push_ticket_invalid")
    assert _zeilen() == []


def test_das_laengste_ticket_passt(admin_client: TestClient, relay: Relay) -> None:
    kopf, iphone = _kopf(), Geraet(ticket="x" * 2000)
    iphone.anmelden(admin_client, kopf)
    assert admin_client.post(f"/api/app/1/push/{IPHONE}/test", headers=kopf).status_code == 204
    assert relay.sendungen[0][1]["ticket"] == iphone.ticket


@pytest.mark.parametrize("device", ["zu-kurz", "a" * 65, "mit_unterstrich_0000", "mit%20leerzeichen-0000"])
def test_die_kennung_hat_eine_form(admin_client: TestClient, device: str) -> None:
    kopf = _kopf()
    pfad = f"/api/app/1/push/{device}"
    assert admin_client.get(pfad, headers=kopf).status_code == 422
    assert admin_client.delete(pfad, headers=kopf).status_code == 422
    assert _zeilen() == []


# --------------------------------------------------------------------------- #
# Mehrere Geraete, mehrere Konten
# --------------------------------------------------------------------------- #


def test_zwei_geraete_mit_demselben_schluessel_waehlen_getrennt(
    admin_client: TestClient, relay: Relay
) -> None:
    """iPhone und iPad teilen sich ueber iCloud den API-Schluessel."""
    kopf = _person(admin_client, "kim")
    iphone, ipad = Geraet(IPHONE), Geraet(IPAD)
    iphone.anmelden(admin_client, kopf)
    ipad.anmelden(admin_client, kopf, language="en")
    assert _waehlen(admin_client, kopf, {"download_complete": False}, IPAD).status_code == 200

    assert _arten(_stand(admin_client, kopf, IPHONE))["download_complete"] is True
    assert _arten(_stand(admin_client, kopf, IPAD))["download_complete"] is False

    _melden(NotificationType.download_complete, "kim")
    _melden(NotificationType.approved, "kim")
    assert _verschicken() == 3
    assert [m["type"] for m in relay.an(iphone)] == ["download_complete", "request_decided"]
    # Jedes in seiner Sprache.
    assert [m["title"] for m in relay.an(ipad)] == ["Your request was approved"]
    assert relay.an(iphone)[1]["title"] == "Deine Anfrage wurde freigegeben"


def test_dasselbe_ticket_gehoert_nur_einem_geraet(admin_client: TestClient, relay: Relay) -> None:
    kopf = _person(admin_client, "kim")
    alt, neu = Geraet(IPHONE, "1.dasselbe"), Geraet(IPAD, "1.dasselbe")
    alt.anmelden(admin_client, kopf)
    neu.anmelden(admin_client, kopf)

    assert _stand(admin_client, kopf, IPHONE)["on"] is False
    assert _stand(admin_client, kopf, IPAD)["on"] is True
    _melden(username="kim")
    assert _verschicken() == 1


def test_ein_geraet_gehoert_dem_konto_das_es_zuletzt_anmeldete(
    admin_client: TestClient, relay: Relay
) -> None:
    kim, robin = _person(admin_client, "kim"), _person(admin_client, "robin")
    iphone = Geraet()
    iphone.anmelden(admin_client, kim)
    _waehlen(admin_client, kim, {"watch": False})
    _melden(username="kim")

    iphone.ticket = "1.nach-dem-wechsel"
    assert _arten(iphone.anmelden(admin_client, robin))["watch"] is True
    # Was fuer Kim noch wartete, liest Robin nicht mit.
    assert _verschicken() == 0
    _melden(username="kim")
    _melden(username="robin")
    assert _verschicken() == 1
    assert len(relay.sendungen) == 1

    stand = _stand(admin_client, kim)
    assert (stand["on"], _arten(stand)["watch"]) == (False, False)
    # Kim kann es sich nicht von aussen zurueckholen, nur am Geraet selbst.
    assert _waehlen(admin_client, kim, {"watch": True}).status_code == 404
    assert admin_client.post(f"/api/app/1/push/{IPHONE}/test", headers=kim).status_code == 404
    admin_client.delete(f"/api/app/1/push/{IPHONE}", headers=kim)
    assert _stand(admin_client, robin)["on"] is True


def test_hoechstens_zwanzig_geraete_je_konto(admin_client: TestClient, relay: Relay) -> None:
    kim, robin = _person(admin_client, "kim"), _person(admin_client, "robin")
    Geraet("fremdes-geraet-00000", "1.fremd").anmelden(admin_client, robin)
    geraete = [Geraet(f"geraet-nummer-{nummer:04d}") for nummer in range(20)]
    for geraet in geraete:
        geraet.anmelden(admin_client, kim)
    # Das aelteste meldet sich noch einmal; das zweite ist damit am laengsten still.
    geraete[0].anmelden(admin_client, kim)
    Geraet("geraet-nummer-9999").anmelden(admin_client, kim)

    da = {zeile.topic for zeile in _zeilen("kim")}
    assert len(da) == 20
    assert geraete[1].device not in da
    assert {geraete[0].device, geraete[2].device, "geraet-nummer-9999"} <= da
    assert len(_zeilen("robin")) == 1


# --------------------------------------------------------------------------- #
# Die Arten
# --------------------------------------------------------------------------- #


def test_die_arten_sind_die_des_browsers() -> None:
    """Keine fehlt, keine ist doppelt, und jede hat eine Vorgabe und ein Ziel."""
    typen = [typ for art in app_push.ARTEN.values() for typ in art.typen]
    assert sorted(typen) == sorted(notify.PUSH_SWITCH)
    assert set(app_push.ORTE) == set(notify.PUSH_SWITCH)
    kennungen = [art.id for gruppe in app_push.GRUPPEN for art in gruppe.arten]
    assert len(kennungen) == len(set(kennungen)) == len(app_push.ARTEN)
    for art in app_push.ARTEN.values():
        assert {notify.PUSH_SWITCH[typ] for typ in art.typen} == {art.haken}
        assert re.fullmatch(r"[a-z_]+", art.id)
    for stelle in [*app_push.GRUPPEN, *app_push.ARTEN.values()]:
        assert set(stelle.titel) == {"de", "en"} and all(stelle.titel.values())
    assert all(set(a.hinweis) == {"de", "en"} for a in app_push.ARTEN.values())


EIGENE = {"download_complete", "request_decided", "watch", "feedback_reply", "ticket_reply", "storage"}
ENTSCHEIDER = EIGENE | {"request_pending", "feedback"}
BETRIEB = ENTSCHEIDER | {"storage_release", "ticket_new", "user_imported"}


@pytest.mark.parametrize(
    ("rolle", "erwartet"),
    [(Role.user, EIGENE), (Role.approver, ENTSCHEIDER), (Role.admin, BETRIEB)],
)
def test_jede_rolle_sieht_nur_ihre_arten(
    admin_client: TestClient, rolle: Role, erwartet: set[str]
) -> None:
    kopf = _person(admin_client, "kim", role=rolle)
    stand = _stand(admin_client, kopf)
    assert set(_arten(stand)) == erwartet
    # Eine Gruppe ohne Arten waere eine Ueberschrift ueber nichts.
    assert all(gruppe["kinds"] for gruppe in stand["groups"])


def test_kinder_und_medienserver_nur_wer_sie_hat(admin_client: TestClient) -> None:
    kopf = _person(admin_client, "kim")
    create_user(admin_client, "mio", role=Role.child, parent_id=_user_id("kim"), email=None)
    assert set(_arten(_stand(admin_client, kopf))) == EIGENE | {"child_wish"}
    _aendern("mio", is_active=False)
    assert set(_arten(_stand(admin_client, kopf))) == EIGENE

    kopf = _person(
        admin_client, "robin", mediaserver_provider="plex", mediaserver_account_id="4711"
    )
    assert set(_arten(_stand(admin_client, kopf))) == EIGENE | {"mediaserver_reconnect"}


def test_die_vorgabe_folgt_den_haken_und_laesst_sie_stehen(admin_client: TestClient) -> None:
    """Dieselbe Regel wie beim ersten Browser, nur ohne sie am Konto zu setzen."""
    kopf = _person(admin_client, "kim", push_watch=True)
    Geraet().anmelden(admin_client, kopf)
    assert {art for art, an in _arten(_stand(admin_client, kopf)).items() if an} == {"watch"}

    kopf = _person(admin_client, "robin")
    Geraet(IPAD).anmelden(admin_client, kopf)
    assert all(_arten(_stand(admin_client, kopf, IPAD)).values())
    # Die Haken gehoeren den Browsern: Der erste dort soll noch vorbelegt werden.
    with SessionLocal() as db:
        robin = db.get(User, _user_id("robin"))
        assert not any(getattr(robin, feld) for feld in webpush.HAKEN)


def test_die_auswahl_ist_unabhaengig_von_den_haken(admin_client: TestClient, relay: Relay) -> None:
    kopf = _person(admin_client, "kim")
    Geraet().anmelden(admin_client, kopf)
    _waehlen(admin_client, kopf, {"download_complete": False})
    # Haken an, Geraet aus: nichts. Haken aus, Geraet an: doch.
    _aendern("kim", push_download_complete=True, push_watch=False)
    _melden(NotificationType.download_complete, "kim")
    _melden(NotificationType.watch_ready, "kim")
    assert _verschicken() == 1
    with SessionLocal() as db:
        kim = db.get(User, _user_id("kim"))
        assert (kim.push_download_complete, kim.push_watch) == (True, False)


def test_waehlen_aendert_nur_das_genannte(admin_client: TestClient) -> None:
    kopf = _person(admin_client, "kim")
    vorher = _arten(Geraet().anmelden(admin_client, kopf))
    antwort = _waehlen(admin_client, kopf, {"watch": False})
    assert antwort.status_code == 200
    assert _arten(antwort.json()) == {**vorher, "watch": False}
    antwort = _waehlen(admin_client, kopf, {"storage": False, "watch": True})
    assert _arten(antwort.json()) == {**vorher, "storage": False}
    assert _arten(_stand(admin_client, kopf)) == {**vorher, "storage": False}


def test_zwei_schalter_zugleich(admin_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Kurz nacheinander getippt sind es zwei Anfragen; keine nimmt die andere zurueck."""
    kopf = _person(admin_client, "kim")
    Geraet().anmelden(admin_client, kopf)
    echt = app_push.auswahl

    def langsam(*args: object) -> dict[str, bool]:
        gelesen = echt(*args)
        time.sleep(0.1)
        return gelesen

    monkeypatch.setattr(app_push, "auswahl", langsam)

    def tippen(art: str) -> None:
        with SessionLocal() as db:
            app_push.waehlen(db, db.get(User, _user_id("kim")), IPHONE, {art: False})

    faeden = [threading.Thread(target=tippen, args=(art,)) for art in ("watch", "storage")]
    for faden in faeden:
        faden.start()
    for faden in faeden:
        faden.join()
    monkeypatch.setattr(app_push, "auswahl", echt)
    aus = {art for art, an in _arten(_stand(admin_client, kopf)).items() if not an}
    assert aus == {"watch", "storage"}


@pytest.mark.parametrize("fremd", ["gibt_es_nicht", "request_pending", "user_imported"])
def test_eine_unbekannte_oder_fremde_art_aendert_nichts(
    admin_client: TestClient, fremd: str
) -> None:
    kopf = _person(admin_client, "kim")
    vorher = Geraet().anmelden(admin_client, kopf)
    antwort = _waehlen(admin_client, kopf, {"watch": False, fremd: True})
    assert (antwort.status_code, antwort.json()["detail"]["code"]) == (422, "push_kind_unknown")
    assert _stand(admin_client, kopf) == vorher


def test_waehlen_ohne_angemeldetes_geraet(admin_client: TestClient) -> None:
    kopf = _person(admin_client, "kim")
    antwort = _waehlen(admin_client, kopf, {"watch": False})
    assert (antwort.status_code, antwort.json()["detail"]["code"]) == (404, "push_device_unknown")
    Geraet().anmelden(admin_client, kopf)
    admin_client.delete(f"/api/app/1/push/{IPHONE}", headers=kopf)
    assert _waehlen(admin_client, kopf, {"watch": False}).status_code == 404
    assert _arten(_stand(admin_client, kopf))["watch"] is True


def test_eine_art_nur_fuer_entscheider_erreicht_sonst_niemanden(
    admin_client: TestClient, relay: Relay
) -> None:
    kopf, iphone = _person(admin_client, "kim", role=Role.approver), Geraet()
    iphone.anmelden(admin_client, kopf)
    _melden(NotificationType.request_pending, "kim")
    assert _verschicken() == 1

    # Zwischen Vormerken und Verschicken wird ihm das Freigeben genommen ...
    _melden(NotificationType.request_pending, "kim")
    _aendern("kim", role=Role.user)
    assert _verschicken() == 0
    # ... und danach wird gar nicht erst vorgemerkt, obwohl die Auswahl noch steht.
    _melden(NotificationType.request_pending, "kim")
    assert _wartend() == 0
    assert _zeilen()[0].events["request_pending"] is True
    assert "request_pending" not in _arten(_stand(admin_client, kopf))


def test_abgeschaltet_waehrend_es_wartet(admin_client: TestClient, relay: Relay) -> None:
    kopf = _person(admin_client, "kim")
    Geraet().anmelden(admin_client, kopf)
    _melden(username="kim")
    _waehlen(admin_client, kopf, {"download_complete": False})
    assert _verschicken() == 0
    assert relay.sendungen == []


# --------------------------------------------------------------------------- #
# Wer nichts (mehr) bekommt
# --------------------------------------------------------------------------- #


def test_ein_gesperrtes_konto_bekommt_nichts(admin_client: TestClient, relay: Relay) -> None:
    kopf = _person(admin_client, "kim")
    Geraet().anmelden(admin_client, kopf)
    _melden(username="kim")
    _aendern("kim", is_active=False)
    # Das Wartende nicht, und Neues kommt nicht dazu.
    assert _verschicken() == 0
    _melden(username="kim")
    assert _wartend() == 0
    assert relay.sendungen == []

    # Die Sperre nimmt nichts weg: Wieder freigegeben, klingelt es wieder.
    _aendern("kim", is_active=True)
    _melden(username="kim")
    assert _verschicken() == 1


@pytest.mark.parametrize(
    ("methode", "ende", "rumpf"),
    [
        ("GET", "", None),
        ("PUT", "", {}),
        ("PUT", "/kinds", {"kinds": {}}),
        ("POST", "/test", None),
        ("DELETE", "", None),
    ],
)
def test_kinderkonten_haben_hier_nichts(
    admin_client: TestClient, methode: str, ende: str, rumpf: dict | None
) -> None:
    kopf = _person(admin_client, "mio", email=None)
    _aendern("mio", role=Role.child, parent_id=_user_id(ADMIN["username"]))
    antwort = admin_client.request(
        methode, f"/api/app/1/push/{IPHONE}{ende}", json=rumpf, headers=kopf
    )
    assert (antwort.status_code, antwort.json()["detail"]["code"]) == (403, "not_for_children")


def test_mit_dem_schluessel_geht_das_geraet(admin_client: TestClient, relay: Relay) -> None:
    kopf = _person(admin_client, "kim")
    Geraet().anmelden(admin_client, kopf)
    _waehlen(admin_client, kopf, {"watch": False})
    _melden(username="kim")
    nummer = _zeilen()[0].api_key_id

    assert admin_client.delete(f"/api/auth/me/schluessel/{nummer}", headers=kopf).status_code == 204
    assert _zeilen() == []
    assert _verschicken() == 0
    _melden(username="kim")
    assert _verschicken() == 0
    assert relay.sendungen == []
    # Ganz weg heisst auch die Auswahl.
    assert _arten(_stand(admin_client, _kopf("kim")))["watch"] is True


def test_ein_abgelaufener_schluessel_traegt_kein_geraet(
    admin_client: TestClient, relay: Relay
) -> None:
    kopf = _person(admin_client, "kim")
    Geraet().anmelden(admin_client, kopf)
    _melden(username="kim")
    with SessionLocal() as db:
        db.get(ApiKey, _zeilen()[0].api_key_id).expires_at = utcnow() - timedelta(minutes=1)
        db.commit()
    assert _verschicken() == 0
    _melden(username="kim")
    assert _wartend() == 0
    assert _stand(admin_client, _kopf("kim"))["on"] is False


def test_mit_dem_konto_geht_das_geraet(admin_client: TestClient) -> None:
    kopf = _person(admin_client, "kim")
    Geraet().anmelden(admin_client, kopf)
    antwort = admin_client.delete(f"/api/users/{_user_id('kim')}")
    assert antwort.status_code in (200, 204), antwort.text
    assert _zeilen() == []


@pytest.fixture
def gewachsen() -> Iterator[Session]:
    """Eine Datenbank, deren ``channel_targets`` aelter ist als ihre Besitzer-Spalten.

    Dort fehlt das ``ON DELETE CASCADE``: Die Spalten kamen per ``ALTER TABLE``.
    """
    engine = create_engine("sqlite://")
    event.listen(engine, "connect", lambda v, _: v.execute("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(engine)
    anlegen = str(CreateTable(ChannelTarget.__table__).compile(engine))
    ohne = re.sub(r",\s*FOREIGN KEY\((user_id|api_key_id)\)[^,)]*\([^)]*\)[^,)]*", "", anlegen)
    assert ohne.count("FOREIGN KEY") == anlegen.count("FOREIGN KEY") - 2
    with engine.begin() as verbindung:
        verbindung.exec_driver_sql("DROP TABLE channel_targets")
        verbindung.exec_driver_sql(ohne)
    with Session(engine) as db:
        yield db
    engine.dispose()


@pytest.mark.parametrize("weg", ["schluessel", "konto"])
def test_auch_in_einer_gewachsenen_datenbank(gewachsen: Session, weg: str) -> None:
    user = User(username="kim", password_hash="x")
    gewachsen.add(user)
    gewachsen.flush()
    schluessel = ApiKey(user_id=user.id, name="iPhone", token_hash="x")
    anderer = ApiKey(user_id=user.id, name="iPad", token_hash="y")
    gewachsen.add_all([schluessel, anderer])
    gewachsen.flush()
    for nummer, traeger in enumerate((schluessel, anderer)):
        gewachsen.add(
            ChannelTarget(
                channel=ChannelKind.app,
                name=traeger.name,
                topic=f"geraet-{nummer}",
                user_id=user.id,
                api_key_id=traeger.id,
            )
        )
    gewachsen.commit()

    gewachsen.delete(schluessel if weg == "schluessel" else user)
    gewachsen.commit()
    uebrig = gewachsen.scalars(select(ChannelTarget.name)).all()
    assert uebrig == (["iPad"] if weg == "schluessel" else [])


# --------------------------------------------------------------------------- #
# Abmelden, 410 und andere Fehler
# --------------------------------------------------------------------------- #


def test_abmelden_behaelt_nur_die_auswahl(admin_client: TestClient, relay: Relay) -> None:
    kopf, iphone = _person(admin_client, "kim"), Geraet()
    pfad = f"/api/app/1/push/{IPHONE}"
    assert admin_client.delete(pfad, headers=kopf).status_code == 204
    iphone.anmelden(admin_client, kopf)
    _waehlen(admin_client, kopf, {"watch": False})
    _melden(username="kim")

    assert admin_client.delete(pfad, headers=kopf).status_code == 204
    assert admin_client.delete(pfad, headers=kopf).status_code == 204
    zeile = _zeilen()[0]
    assert (zeile.password, zeile.address, zeile.token, zeile.verified) == ("", "", "", False)
    stand = _stand(admin_client, kopf)
    assert (stand["on"], _arten(stand)["watch"]) == (False, False)
    _melden(username="kim")
    assert _verschicken() == 0

    # Wieder da: mit der alten Auswahl, aber ohne die alten Mitteilungen.
    stand = iphone.anmelden(admin_client, kopf)
    assert (stand["on"], _arten(stand)["watch"]) == (True, False)
    assert _verschicken() == 0
    assert relay.sendungen == []
    _melden(username="kim")
    assert _verschicken() == 1


def test_410_meldet_ab_und_behaelt_die_auswahl(admin_client: TestClient, relay: Relay) -> None:
    kopf, iphone = _person(admin_client, "kim"), Geraet()
    iphone.anmelden(admin_client, kopf)
    _waehlen(admin_client, kopf, {"watch": False})
    _melden(NotificationType.download_complete, "kim")
    _melden(NotificationType.approved, "kim")

    relay.status = 410
    assert _verschicken() == 0
    # Einmal gefragt, dann Schluss - auch mit dem Rest des Stapels.
    assert len(relay.sendungen) == 1
    assert _wartend() == 0
    stand = _stand(admin_client, kopf)
    assert (stand["on"], _arten(stand)["watch"]) == (False, False)

    relay.status = 200
    iphone.ticket = "1.frisches-ticket"
    assert _arten(iphone.anmelden(admin_client, kopf))["watch"] is False
    assert _verschicken() == 0
    _melden(username="kim")
    assert _verschicken() == 1


def test_410_fuer_ein_altes_ticket_meldet_das_neue_nicht_ab(
    admin_client: TestClient, relay: Relay
) -> None:
    kopf, iphone = _person(admin_client, "kim"), Geraet()
    iphone.anmelden(admin_client, kopf)
    _melden(username="kim")

    def app_startet_gerade() -> None:
        iphone.ticket = "1.frisches-ticket"
        iphone.anmelden(admin_client, kopf)

    relay.status, relay.dabei = 410, app_startet_gerade
    _verschicken()
    assert _stand(admin_client, kopf)["on"] is True


@pytest.mark.parametrize("fehler", [400, 403, 404, 429, 500, 502, 302, "Netz"])
def test_andere_fehler_werden_wiederholt(
    admin_client: TestClient, relay: Relay, fehler: int | str
) -> None:
    kopf, iphone = _person(admin_client, "kim"), Geraet()
    iphone.anmelden(admin_client, kopf)
    _melden(username="kim")
    if fehler == "Netz":
        relay.fehler = httpx.ConnectError("no route")
    else:
        relay.status = fehler
    assert _verschicken() == 0
    assert _wartend() == 1
    assert _stand(admin_client, kopf)["on"] is True

    relay.status, relay.fehler = 200, None
    assert _verschicken() == 1
    # Dieselbe Mitteilung unter demselben Namen: Kam die erste doch an, ersetzt
    # die zweite sie, statt sich danebenzustellen.
    erste, zweite = (rumpf["collapse"] for _, rumpf in relay.sendungen)
    assert erste == zweite and len(erste) <= 64
    assert relay.sendungen[0][1]["enc"] != relay.sendungen[1][1]["enc"]


def test_nach_drei_versuchen_ist_schluss(admin_client: TestClient, relay: Relay) -> None:
    kopf = _person(admin_client, "kim")
    Geraet().anmelden(admin_client, kopf)
    _melden(username="kim")
    relay.status = 502
    for _ in range(5):
        _verschicken()
    assert len(relay.sendungen) == channel_outbox.MAX_ATTEMPTS
    assert _stand(admin_client, kopf)["on"] is True


def test_abgemeldet_waehrend_der_postausgang_laeuft(admin_client: TestClient, relay: Relay) -> None:
    """Der Rest des Stapels klingelt nicht mehr bei einem, der gerade abschaltet."""
    kopf = _person(admin_client, "kim")
    Geraet().anmelden(admin_client, kopf)
    _melden(NotificationType.download_complete, "kim")
    _melden(NotificationType.approved, "kim")
    relay.dabei = lambda: admin_client.delete(f"/api/app/1/push/{IPHONE}", headers=kopf)
    _verschicken()
    assert len(relay.sendungen) == 1
    assert _wartend() == 0


def test_wieder_angemeldet_waehrend_der_postausgang_laeuft(
    admin_client: TestClient, relay: Relay
) -> None:
    """Aus und gleich wieder an: Das Geraet ist da, das Wartende trotzdem weg."""
    kopf, iphone = _person(admin_client, "kim"), Geraet()
    iphone.anmelden(admin_client, kopf)
    _melden(NotificationType.download_complete, "kim")
    _melden(NotificationType.approved, "kim")

    def aus_und_an() -> None:
        relay.dabei = None
        admin_client.delete(f"/api/app/1/push/{IPHONE}", headers=kopf)
        iphone.anmelden(admin_client, kopf)

    relay.dabei = aus_und_an
    _verschicken()
    assert len(relay.sendungen) == 1
    assert _wartend() == 0
    assert _stand(admin_client, kopf)["on"] is True


def test_ein_scheitern_holt_verworfenes_nicht_zurueck(
    admin_client: TestClient, relay: Relay
) -> None:
    """Aus und wieder an, waehrend genau diese Mitteilung unterwegs ist."""
    kopf, iphone = _person(admin_client, "kim"), Geraet()
    iphone.anmelden(admin_client, kopf)
    _melden(username="kim")

    def aus_und_an() -> None:
        relay.dabei = None
        admin_client.delete(f"/api/app/1/push/{IPHONE}", headers=kopf)
        iphone.anmelden(admin_client, kopf)

    relay.status, relay.dabei = 502, aus_und_an
    _verschicken()
    relay.status = 200
    assert _wartend() == 0
    assert _verschicken() == 0
    assert len(relay.sendungen) == 1


@pytest.mark.parametrize("status", [200, 502, 410])
@pytest.mark.parametrize("bei_sendung", [1, 2])
def test_ein_widerruf_verdoppelt_nichts(
    admin_client: TestClient, relay: Relay, status: int, bei_sendung: int
) -> None:
    """Die Zeile ist weg, waehrend der Postausgang sie noch in der Hand haelt.

    Einmal unterwegs, einmal gerade zugestellt und noch nicht abgehakt. Beides
    darf nicht den Abschluss kosten: Sonst gaelte der ganze Stapel als offen und
    kaeme zehn Sekunden spaeter noch einmal.
    """
    kim, robin = _person(admin_client, "kim"), _person(admin_client, "robin")
    ipad = Geraet(IPAD)
    Geraet().anmelden(admin_client, kim)
    ipad.anmelden(admin_client, robin)
    nummer = _zeilen("kim")[0].api_key_id
    _melden(username="kim")
    _melden(username="robin")

    def widerrufen() -> None:
        relay.status = 200
        if len(relay.sendungen) == bei_sendung:
            relay.status = status if bei_sendung == 1 else 200
            admin_client.delete(f"/api/auth/me/schluessel/{nummer}", headers=kim)

    relay.dabei = widerrufen
    _verschicken()
    assert len(relay.sendungen) == 2
    assert _verschicken() == 0
    assert len(relay.an(ipad)) == 1


def test_gesperrt_waehrend_der_postausgang_laeuft(
    admin_client: TestClient, relay: Relay, monkeypatch: pytest.MonkeyPatch
) -> None:
    kopf = _person(admin_client, "kim")
    Geraet().anmelden(admin_client, kopf)
    _melden(NotificationType.download_complete, "kim")
    _melden(NotificationType.approved, "kim")
    # Haelt irgendwer in der Sitzung das Konto fest, liefert sie den alten Stand.
    gehalten: list[User | None] = []
    echt = channel_outbox._offen

    def offen(db: Session) -> list[ChannelMessage]:
        gehalten.append(db.get(User, _user_id("kim")))
        return echt(db)

    monkeypatch.setattr(channel_outbox, "_offen", offen)
    relay.dabei = lambda: _aendern("kim", is_active=False)
    assert _verschicken() == 1
    assert len(relay.sendungen) == 1


def test_widerrufen_waehrend_der_postausgang_laeuft(admin_client: TestClient, relay: Relay) -> None:
    kim, robin = _person(admin_client, "kim"), _person(admin_client, "robin")
    Geraet().anmelden(admin_client, kim)
    Geraet(IPAD).anmelden(admin_client, robin)
    nummer = _zeilen("robin")[0].api_key_id
    _melden(username="kim")
    _melden(username="robin")

    def widerrufen() -> None:
        relay.dabei = None
        assert (
            admin_client.delete(f"/api/auth/me/schluessel/{nummer}", headers=robin).status_code == 204
        )

    relay.dabei = widerrufen
    # Kims Mitteilung ist zugestellt und bleibt es: Dass Robins Auftrag unter der
    # Hand verschwindet, darf den Abschluss nicht scheitern lassen.
    assert _verschicken() == 1
    assert _verschicken() == 0
    assert len(relay.sendungen) == 1


# --------------------------------------------------------------------------- #
# Die Probemitteilung
# --------------------------------------------------------------------------- #


def test_die_probe(admin_client: TestClient, relay: Relay) -> None:
    kopf, iphone = _person(admin_client, "kim"), Geraet()
    pfad = f"/api/app/1/push/{IPHONE}/test"
    antwort = admin_client.post(pfad, headers=kopf)
    assert (antwort.status_code, antwort.json()["detail"]["code"]) == (404, "push_device_unknown")

    iphone.anmelden(admin_client, kopf)
    antwort = admin_client.post(pfad, headers=kopf)
    assert (antwort.status_code, antwort.content) == (204, b"")
    assert relay.an(iphone) == [
        {
            "type": "test",
            "title": "Probemeldung",
            "subtitle": "",
            "text": "Wenn du das liest, kommt auf diesem Gerät alles an.",
            "place": "app",
        }
    ]
    adresse, rumpf = relay.sendungen[0]
    assert adresse == f"{RELAY}/v1/send"
    assert set(rumpf) == {"ticket", "enc", "collapse"}

    relay.status = 500
    antwort = admin_client.post(pfad, headers=kopf)
    assert (antwort.status_code, antwort.json()["detail"]["code"]) == (502, "push_relay_failed")
    assert _stand(admin_client, kopf)["on"] is True

    relay.status = 410
    antwort = admin_client.post(pfad, headers=kopf)
    assert (antwort.status_code, antwort.json()["detail"]["code"]) == (404, "push_device_unknown")
    assert _stand(admin_client, kopf)["on"] is False


# --------------------------------------------------------------------------- #
# Was darin steht
# --------------------------------------------------------------------------- #


def test_nur_das_geraet_kann_sie_oeffnen(admin_client: TestClient, relay: Relay) -> None:
    kopf, iphone = _person(admin_client, "kim"), Geraet()
    iphone.anmelden(admin_client, kopf)
    _zur_anfrage(NotificationType.download_complete, "kim", _anfrage("kim"))
    _verschicken()
    rumpf = relay.sendungen[0][1]
    assert iphone.oeffnen(rumpf["enc"]) == {
        "type": "download_complete",
        "title": "Dein Titel ist da",
        "subtitle": "Dune (2021)",
        "text": "",
        "place": "title",
        "media_type": "movie",
        "tmdb_id": 438631,
    }
    with pytest.raises(InvalidTag):
        Geraet().oeffnen(rumpf["enc"])
    with pytest.raises(InvalidTag):
        iphone.oeffnen(rumpf["enc"], info=b"nexcrate-push-v1")
    # Das Relay sieht nichts davon.
    assert "Dune" not in json.dumps(rumpf)


def test_staffel_und_folgen_stehen_dabei(admin_client: TestClient, relay: Relay) -> None:
    kopf, iphone = _person(admin_client, "kim"), Geraet()
    iphone.anmelden(admin_client, kopf)
    anfrage = _anfrage(
        "kim",
        media_type=MediaType.tv,
        tmdb_id=83867,
        title="Andor",
        release_date="2022-09-21",
        season=2,
        episodes=[3, 7],
    )
    _zur_anfrage(NotificationType.approved, "kim", anfrage)
    _verschicken()
    mitteilung = relay.an(iphone)[0]
    assert mitteilung["subtitle"] == "Andor (2022) · Staffel 2 · Folge 3, 7"
    assert (mitteilung["place"], mitteilung["media_type"], mitteilung["tmdb_id"]) == ("title", "tv", 83867)


def test_wer_freigibt_erfaehrt_fuer_wen(admin_client: TestClient, relay: Relay) -> None:
    kopf, iphone = _person(admin_client, "kim", role=Role.approver), Geraet()
    create_user(admin_client, "robin", display_name="Robin")
    iphone.anmelden(admin_client, kopf)
    _zur_anfrage(NotificationType.request_pending, "kim", _anfrage("robin"))
    _verschicken()
    assert relay.an(iphone)[0] == {
        "type": "request_pending",
        "title": "Neue Freigabeanfrage",
        "subtitle": "Dune (2021)",
        "text": "Angefragt von: Robin",
        "place": "approvals",
    }


@pytest.mark.parametrize(
    ("kind", "ort"),
    [
        (NotificationType.download_complete, {"place": "requests"}),
        (NotificationType.request_pending, {"place": "approvals"}),
        (NotificationType.child_wish, {"place": "wishes"}),
        (NotificationType.feedback, {"place": "ratings"}),
        (NotificationType.feedback_poor, {"place": "ratings"}),
        (NotificationType.storage_release_requested, {"place": "releases"}),
        (NotificationType.storage_released, {"place": "storage"}),
        (NotificationType.storage_kept, {"place": "storage"}),
        (NotificationType.storage_deleted, {"place": "storage"}),
        (NotificationType.storage_grew, {"place": "storage"}),
        (NotificationType.user_imported, {"place": "users"}),
        (NotificationType.mediaserver_reconnect, {"place": "app"}),
    ],
)
def test_wohin_ein_tippen_fuehrt(
    admin_client: TestClient, relay: Relay, kind: NotificationType, ort: dict
) -> None:
    kopf, iphone = _kopf(), Geraet()
    iphone.anmelden(admin_client, kopf)
    _melden(kind, titel="Etwas | mit Strich")
    assert _verschicken() == 1
    mitteilung = relay.an(iphone)[0]
    assert mitteilung["subtitle"] == "Etwas | mit Strich"
    assert {k: v for k, v in mitteilung.items() if k not in ("type", "title", "subtitle", "text")} == ort


@pytest.mark.anyio
async def test_eine_vormerkung_oeffnet_ihren_titel(admin_client: TestClient, relay: Relay) -> None:
    """Ohne Anfrage dahinter - der Titel kommt aus der Vormerkung selbst."""
    from .test_watch import _serie_pruefen

    kopf, iphone = _person(admin_client, "kim"), Geraet()
    iphone.anmelden(admin_client, kopf)
    admin_client.put("/api/watch/tv/201", json={"title": "Andor"}, headers=kopf)
    with SessionLocal() as db:
        await _serie_pruefen(db, {1: {1}})
        await _serie_pruefen(db, {1: {1, 2, 3}})
        await channel_outbox.process(db, load_settings(db))
    mitteilung = relay.an(iphone)[0]
    assert (mitteilung["type"], mitteilung["subtitle"]) == ("watch", "Andor - S1: 2-3")
    assert (mitteilung["place"], mitteilung["media_type"], mitteilung["tmdb_id"]) == ("title", "tv", 201)


@pytest.mark.anyio
async def test_ein_vorgemerkter_film_oeffnet_seinen_titel(
    admin_client: TestClient, relay: Relay, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Bestand:
        async def bestand_filme(self, **_kw: object) -> dict[int, object]:
            return {603: SimpleNamespace(has_file=True, title="Matrix")}

    monkeypatch.setattr(watch, "get_beschaffung", lambda _settings: Bestand())
    kopf, iphone = _person(admin_client, "kim"), Geraet()
    iphone.anmelden(admin_client, kopf)
    with SessionLocal() as db:
        db.add(
            TitleWatch(
                user_id=_user_id("kim"), media_type=MediaType.movie, tmdb_id=603, title="Matrix"
            )
        )
        db.commit()
        mit_radarr = replace(
            load_settings(db), radarr_url="http://radarr.invalid", radarr_api_key="x"
        )
        assert await watch.pruefen(db, mit_radarr) == 1
        await channel_outbox.process(db, load_settings(db))
    mitteilung = relay.an(iphone)[0]
    assert (mitteilung["type"], mitteilung["subtitle"]) == ("watch", "Matrix")
    assert (mitteilung["place"], mitteilung["media_type"], mitteilung["tmdb_id"]) == ("title", "movie", 603)


def test_eine_antwort_auf_die_bewertung_oeffnet_den_titel(
    admin_client: TestClient, relay: Relay
) -> None:
    kopf, iphone = _person(admin_client, "kim"), Geraet()
    iphone.anmelden(admin_client, kopf)
    with SessionLocal() as db:
        bewertung = TitleRating(
            user_id=_user_id("kim"), media_type=MediaType.movie, tmdb_id=603, title="Matrix", rating=2
        )
        db.add(bewertung)
        db.commit()
        nummer = bewertung.id
    antwort = admin_client.post(f"/api/feedback/{nummer}/reply", json={"reply": "Wird neu geladen."})
    assert antwort.status_code == 200, antwort.text
    _verschicken()
    mitteilung = relay.an(iphone)[0]
    assert (mitteilung["type"], mitteilung["subtitle"]) == ("feedback_reply", "Matrix")
    assert (mitteilung["place"], mitteilung["media_type"], mitteilung["tmdb_id"]) == ("title", "movie", 603)


def test_tickets_oeffnen_das_ticket(admin_client: TestClient, relay: Relay) -> None:
    kopf, iphone = _person(admin_client, "kim"), Geraet()
    verwaltung, ipad = _kopf(), Geraet(IPAD)
    iphone.anmelden(admin_client, kopf)
    ipad.anmelden(admin_client, verwaltung)

    antwort = admin_client.post(
        "/api/tickets", json={"subject": "Ton fehlt", "body": "Bei Dune."}, headers=kopf
    )
    assert antwort.status_code in (200, 201), antwort.text
    nummer = antwort.json()["id"]
    admin_client.post(f"/api/tickets/{nummer}/messages", json={"body": "Ich schaue nach."})
    _verschicken()
    assert relay.an(ipad) == [
        {
            "type": "ticket_new",
            "title": "Neues Ticket",
            "subtitle": "Ton fehlt",
            "text": "",
            "place": "ticket",
            "ticket_id": nummer,
        }
    ]
    assert [(m["type"], m["place"], m["ticket_id"]) for m in relay.an(iphone)] == [
        ("ticket_reply", "ticket", nummer)
    ]


def test_ein_ticket_das_mir_jemand_eroeffnet_kommt_an(admin_client: TestClient, relay: Relay) -> None:
    """Dieselbe Meldungsart wie ein neues Anliegen, aber Post an mich."""
    kopf, iphone = _person(admin_client, "kim"), Geraet()
    iphone.anmelden(admin_client, kopf)
    with SessionLocal() as db:
        ticket = Ticket(user_id=_user_id("kim"), subject="Dein Zugang")
        fremdes = Ticket(user_id=_user_id(ADMIN["username"]), subject="Nicht deins")
        db.add_all([ticket, fremdes])
        db.flush()
        for eines in (ticket, fremdes):
            notify.create(
                db,
                user=db.get(User, _user_id("kim")),
                kind=NotificationType.ticket_new,
                message_key="test",
                ticket=eines,
            )
        db.commit()
    assert _verschicken() == 1
    assert (relay.an(iphone)[0]["type"], relay.an(iphone)[0]["subtitle"]) == ("ticket_reply", "Dein Zugang")


def test_lange_texte_passen_immer() -> None:
    iphone = Geraet()
    for zeichen in ("a", "ü", "🎬", "\x07", '"'):
        notiz = base.Notice(
            title=zeichen * 500,
            subtitle=zeichen * 500,
            body=zeichen * 5000,
            event="request_pending",
            ort={"place": "title", "media_type": "movie", "tmdb_id": 2**31},
        )
        klar = kanal.klartext(notiz)
        enc = kanal.versiegeln(klar, iphone.key)
        assert len(enc) <= 3000
        gelesen = iphone.oeffnen(enc)
        assert len(gelesen["title"]) == len(gelesen["subtitle"]) == 120
        assert gelesen["title"].endswith("…")
        assert 0 < len(gelesen["text"]) <= 400
        assert gelesen["place"] == "title"
    # Und was passt, bleibt ganz.
    kurz = base.Notice(title="**nicht fett**", body="**Dune**\nVon: Kim")
    assert json.loads(kanal.klartext(kurz))["text"] == "Dune\nVon: Kim"
    assert b", " not in kanal.klartext(kurz)


def test_ein_langer_name_verdraengt_die_staffel_nicht(admin_client: TestClient, relay: Relay) -> None:
    kopf, iphone = _person(admin_client, "kim"), Geraet()
    iphone.anmelden(admin_client, kopf)
    anfrage = _anfrage("kim", media_type=MediaType.tv, title="Lang " * 50, season=3)
    _zur_anfrage(NotificationType.approved, "kim", anfrage)
    _verschicken()
    zeile = relay.an(iphone)[0]["subtitle"]
    assert len(zeile) <= 120
    assert zeile.endswith("… (2021) · Staffel 3")


# --------------------------------------------------------------------------- #
# Der Weg zum Relay
# --------------------------------------------------------------------------- #


class _Empfaenger(http.server.BaseHTTPRequestHandler):
    empfangen: list[tuple[str, dict]]

    def do_POST(self) -> None:  # noqa: N802 - so heisst es dort
        rumpf = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.empfangen.append((self.path, rumpf))
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *_a: object) -> None:
        pass


def test_nie_ueber_den_proxy_der_umgebung(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mit echtem ``httpx`` gegen einen echten Empfaenger auf diesem Rechner."""
    empfaenger = type("Empfaenger", (_Empfaenger,), {"empfangen": []})
    server = http.server.HTTPServer(("127.0.0.1", 0), empfaenger)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    iphone = Geraet()
    config = kanal.AppConfig(
        password=iphone.ticket,
        token=iphone.key,
        language="de",
        relay=f"http://127.0.0.1:{server.server_port}",
    )
    try:
        asyncio.run(kanal.send(config, base.Notice(title="Hallo", body="")))
    finally:
        server.shutdown()
        server.server_close()
    [(pfad, rumpf)] = empfaenger.empfangen
    assert pfad == "/v1/send"
    assert iphone.oeffnen(rumpf["enc"])["title"] == "Hallo"


def test_die_frist_gilt_fuer_alles_zusammen(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ein Relay, das tropfenweise antwortet, haelt den Postausgang nicht auf.

    Die Frist am Client gilt je Lesevorgang; jeder Tropfen setzte sie zurueck.
    """
    monkeypatch.setattr(kanal, "FRIST", 0.5)
    lauscher = socket.create_server(("127.0.0.1", 0))

    def tropfen() -> None:
        verbindung, _ = lauscher.accept()
        with verbindung:
            for zeichen in b"HTTP/1.1 200 OK\r\nX-Lang: " + b"x" * 40:
                try:
                    verbindung.sendall(bytes([zeichen]))
                except OSError:
                    return
                time.sleep(0.1)

    threading.Thread(target=tropfen, daemon=True).start()
    iphone = Geraet()
    config = kanal.AppConfig(
        password=iphone.ticket,
        token=iphone.key,
        language="de",
        relay=f"http://127.0.0.1:{lauscher.getsockname()[1]}",
    )
    beginn = time.monotonic()
    with pytest.raises(base.ChannelError, match="nicht rechtzeitig"):
        asyncio.run(kanal.send(config, base.Notice(title="Hallo", body="")))
    assert time.monotonic() - beginn < 2
    lauscher.close()


def test_die_frist_ist_fuenf_sekunden() -> None:
    assert kanal.FRIST == 5.0


# --------------------------------------------------------------------------- #
# Das Ticket bleibt geheim
# --------------------------------------------------------------------------- #


def test_das_ticket_steht_nirgends(
    admin_client: TestClient, relay: Relay, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    kopf, iphone = _person(admin_client, "kim"), Geraet()
    pfad = f"/api/app/1/push/{IPHONE}"
    antworten = [json.dumps(iphone.anmelden(admin_client, kopf))]
    gemerkt: list[str | None] = []
    # Auch nicht in der Antwort auf eine halbe Anmeldung.
    for halb in ({"ticket": iphone.ticket}, {"ticket": iphone.ticket, "key": iphone.key, "name": None}):
        antworten.append(admin_client.put(pfad, json=halb, headers=kopf).text)
    for status, fehler in ((500, None), (200, httpx.ReadTimeout("slow")), (410, None)):
        iphone.anmelden(admin_client, kopf)
        relay.status, relay.fehler = status, fehler
        _melden(username="kim")
        antworten.append(admin_client.post(f"{pfad}/test", headers=kopf).text)
        iphone.anmelden(admin_client, kopf)
        _melden(username="kim")
        _verschicken()
        with SessionLocal() as db:
            gemerkt += db.scalars(select(ChannelMessage.last_error)).all()
    antworten.append(admin_client.get(pfad, headers=kopf).text)
    antworten.append(admin_client.get("/api/settings/channels/rueckkanaele").text)

    assert "target is gone" in caplog.text and "attempt 1 of 3" in caplog.text
    # Woran die Probe scheiterte, steht da - auf Englisch wie das ganze Protokoll.
    assert "Test notification to iPhone von Kim failed: ChannelError (no code, HTTP 500)" in caplog.text
    assert "Test notification to iPhone von Kim failed: ReadTimeout" in caplog.text
    assert iphone.ticket not in caplog.text
    assert not any(iphone.ticket in antwort for antwort in antworten)
    assert any(gemerkt) and not any(iphone.ticket in (fehler or "") for fehler in gemerkt)


# --------------------------------------------------------------------------- #
# Die Nachbarn
# --------------------------------------------------------------------------- #


def test_der_rueckkanal_am_selben_schluessel_bleibt_getrennt(
    admin_client: TestClient, relay: Relay
) -> None:
    """An einem Schluessel haengen ein Home Assistant **und** die App."""
    kopf = _kopf()
    Geraet().anmelden(admin_client, kopf)
    assert admin_client.get("/api/v1/me/push", headers=kopf).json()["eingerichtet"] is False
    schluessel = admin_client.get("/api/auth/me/schluessel").json()
    assert [eintrag["rueckkanal"] for eintrag in schluessel] == [None]

    nummer = _zeilen()[0].api_key_id
    with SessionLocal() as db:
        db.add(
            ChannelTarget(
                channel=ChannelKind.webhook,
                name="Home Assistant",
                url="http://192.0.2.5/api/webhook/x",
                user_id=_user_id(ADMIN["username"]),
                api_key_id=nummer,
                verified=True,
            )
        )
        db.commit()
        assert channel_outbox.ziel_von(db, _user_id(ADMIN["username"])).name == "Home Assistant"
    assert admin_client.get("/api/v1/me/push", headers=kopf).json()["name"] == "Home Assistant"
    assert admin_client.delete(f"/api/auth/me/schluessel/{nummer}/rueckkanal").status_code == 204
    assert _stand(admin_client, kopf)["on"] is True
    assert admin_client.get("/api/v1/me/push", headers=kopf).json()["eingerichtet"] is False


def test_der_betreiber_sieht_das_geraet_und_kann_es_trennen(
    admin_client: TestClient, relay: Relay
) -> None:
    kopf = _person(admin_client, "kim")
    Geraet().anmelden(admin_client, kopf)
    _waehlen(admin_client, kopf, {"watch": False})
    [zeile] = admin_client.get("/api/settings/channels/rueckkanaele").json()
    assert (zeile["kanal"], zeile["name"], zeile["schluessel"]) == ("app", "iPhone von Kim", "iPhone")
    assert (zeile["url"], zeile["person"], zeile["bestaetigt"]) == ("relay.example.com", "kim", True)

    pfad = f"/api/settings/channels/rueckkanaele/{zeile['id']}"
    assert admin_client.delete(pfad).status_code == 204
    # Dorthin geht nichts mehr, also steht es nicht mehr da. Die Auswahl bleibt.
    assert admin_client.get("/api/settings/channels/rueckkanaele").json() == []
    stand = _stand(admin_client, kopf)
    assert (stand["on"], _arten(stand)["watch"]) == (False, False)


def test_die_kanalverwaltung_kennt_die_app_nicht(admin_client: TestClient) -> None:
    assert admin_client.get("/api/settings/channels/app/targets").status_code == 422


def test_der_versand_haelt_keine_schreibsperre(admin_client: TestClient, relay: Relay) -> None:
    """Antwortet das Relay nicht, sind es fuenf Sekunden je Mitteilung.

    Laege in der Zeit die Schreibsperre auf der Datenbank, stuende die ganze
    Anwendung, bis der Stapel durch ist.
    """
    kopf = _person(admin_client, "kim")
    Geraet().anmelden(admin_client, kopf)
    anfrage = _anfrage("kim")
    for kind in (NotificationType.download_complete, NotificationType.approved):
        _zur_anfrage(kind, "kim", anfrage)
        _melden(kind, "kim")
    gesperrt: list[int] = []

    def schreiben() -> None:
        with SessionLocal() as db:
            db.connection().exec_driver_sql("PRAGMA busy_timeout = 0")
            try:
                db.connection().exec_driver_sql("UPDATE users SET display_name = 'Kim'")
                db.commit()
            except OperationalError:
                gesperrt.append(len(relay.sendungen))
            finally:
                db.rollback()
                db.connection().invalidate()

    relay.status, relay.dabei = 502, schreiben
    _verschicken()
    assert len(relay.sendungen) == 4
    assert gesperrt == []
