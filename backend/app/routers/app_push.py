"""Mitteilungen an die iPhone-App - die Adressen unter ``/api/app/1/push``.

Die App meldet ihr Geraet an, fragt den Stand ab, waehlt Arten, laesst sich eine
Probemitteilung schicken und meldet sich wieder ab. Vertrag fuer die App:
``docs/app-notifications.md``; Regeln und Texte: ``services/app_push.py``.

Steht unter der Zusage von ``/api/app/1`` (``app1.ZUGESAGT``) und haengt wie Web
Push mit ``NUR_ERWACHSENE``: Die Meldungen eines Kindes gehen an seine Eltern.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, Query, Request, status
from pydantic import BaseModel

from .. import meldungen
from ..deps import CurrentUser, DbSession
from ..services import app_push
from .v1 import _push_schluessel

router = APIRouter(prefix="/api/app/1/push", tags=["app"])

#: Die Kennung, die sich das Geraet selbst gibt - zufaellig, nichts vom Geraet.
Kennung = Annotated[
    str,
    Path(min_length=16, max_length=64, pattern=r"^[A-Za-z0-9-]+$", description="The device's own random id."),
]


class Anmeldung(BaseModel):
    """Was die App beim Anmelden mitschickt.

    ⚠️ **Alles mit Vorgabe, auch das Noetige.** Fehlte ein Pflichtfeld, schickte
    FastAPI in seiner Fehlermeldung den ganzen Rumpf zurueck, samt Ticket.
    Geprueft wird in ``app_push.anmelden``.
    """

    #: Vom Relay versiegelt, fuer Nexview nur Zeichen. Hoechstens 2000.
    ticket: str = ""
    #: Der oeffentliche X25519-Schluessel des Geraets, base64.
    key: str = ""
    language: str = "en"
    #: "iPhone von Kim" - steht nur in der Liste des Betreibers.
    name: str = ""


class Auswahl(BaseModel):
    kinds: dict[str, bool]


class ArtStand(BaseModel):
    id: str
    title: str
    hint: str
    on: bool


class GruppeStand(BaseModel):
    id: str
    title: str
    kinds: list[ArtStand]


class PushGeraetStand(BaseModel):
    #: Kommen Mitteilungen an dieses Geraet gerade an?
    on: bool
    groups: list[GruppeStand]


def _unbekannt() -> Exception:
    return meldungen.fehler(
        "push_device_unknown",
        "Dieses Gerät ist nicht angemeldet.",
        status.HTTP_404_NOT_FOUND,
    )


@router.get(
    "/{device}",
    response_model=PushGeraetStand,
    summary="Notifications on this device",
    description=(
        "Whether this device is signed on, and which kinds of notification it gets. A device "
        "nobody knows yet answers `on: false` with the defaults. Titles and hints come in "
        "`language` (`de`, anything else is English), so a new kind needs no new app. "
        "See `docs/app-notifications.md`."
    ),
)
def push_stand(
    device: Kennung,
    user: CurrentUser,
    db: DbSession,
    language: Annotated[str | None, Query()] = None,
) -> dict[str, object]:
    ziel = app_push.geraet(db, user, device)
    return app_push.stand(
        db, user, ziel, language or (ziel.language if ziel is not None else None)
    )


@router.put(
    "/{device}",
    response_model=PushGeraetStand,
    summary="Sign this device on, or renew it",
    description=(
        "The app calls this at every start. An earlier choice of kinds stays. A device and a "
        "ticket belong to one account only: whoever signs them on last has them. Needs an API "
        "key, because the device goes when its key is revoked. `422 push_ticket_invalid` for a "
        "ticket or key that cannot be used."
    ),
)
def push_anmelden(
    device: Kennung, payload: Anmeldung, request: Request, user: CurrentUser, db: DbSession
) -> dict[str, object]:
    schluessel = _push_schluessel(request)
    try:
        ziel = app_push.anmelden(
            db,
            user,
            schluessel,
            device=device,
            ticket=payload.ticket,
            key=payload.key,
            language=payload.language,
            name=payload.name,
        )
    except app_push.UnbrauchbaresTicket as fehler:
        raise meldungen.fehler(
            "push_ticket_invalid",
            "Mit dieser Anmeldung ließ sich nichts anfangen.",
            status.HTTP_422_UNPROCESSABLE_CONTENT,
        ) from fehler
    return app_push.stand(db, user, ziel, ziel.language)


@router.put(
    "/{device}/kinds",
    response_model=PushGeraetStand,
    summary="Choose what this device gets",
    description=(
        "Only the kinds named change. `422 push_kind_unknown` if one of them does not exist or "
        "is not for this account; then nothing changes."
    ),
)
def push_waehlen(
    device: Kennung, payload: Auswahl, user: CurrentUser, db: DbSession
) -> dict[str, object]:
    try:
        ziel = app_push.waehlen(db, user, device, payload.kinds)
    except app_push.GeraetUnbekannt as fehler:
        raise _unbekannt() from fehler
    except app_push.ArtUnbekannt as fehler:
        raise meldungen.fehler(
            "push_kind_unknown",
            "Diese Art von Mitteilung gibt es nicht.",
            status.HTTP_422_UNPROCESSABLE_CONTENT,
        ) from fehler
    return app_push.stand(db, user, ziel, ziel.language)


@router.post(
    "/{device}/test",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Send a test notification",
    description=(
        "Goes out at once. `204` when the relay took it, `502 push_relay_failed` when it did "
        "not, `404 push_device_unknown` when the device is not signed on, also when the relay "
        "just said that it is gone."
    ),
)
async def push_probe(device: Kennung, user: CurrentUser, db: DbSession) -> None:
    try:
        await app_push.probe(db, user, device)
    except app_push.GeraetUnbekannt as fehler:
        raise _unbekannt() from fehler
    except app_push.RelayFehler as fehler:
        raise meldungen.fehler(
            "push_relay_failed",
            "Die Mitteilung kam nicht hinaus. Versuch es später noch einmal.",
            status.HTTP_502_BAD_GATEWAY,
        ) from fehler


@router.delete(
    "/{device}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Sign this device off",
    description=(
        "It gets nothing more, and what was still waiting is dropped. The choice of kinds is "
        "remembered for the next time. Also `204` for a device nobody knows."
    ),
)
def push_abmelden(device: Kennung, user: CurrentUser, db: DbSession) -> None:
    app_push.abmelden(db, user, device)
