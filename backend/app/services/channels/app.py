"""Mitteilungen an die eigene iPhone-App - ueber das Relay davor.

Apple nimmt Push nur vom Entwickler der App an. Dazwischen steht deshalb ein
Relay (``NEXVIEW_PUSH_RELAY``), und es soll nichts erfahren: Nexview kennt vom
Geraet nur ein **Ticket**, das allein das Relay oeffnen kann, und einen
oeffentlichen Schluessel. Der Inhalt wird fuer genau dieses Geraet versiegelt;
Relay und Apple sehen Zeichensalat.

⚠️ **Das Siegel ist eine Absprache mit der App, Byte fuer Byte.** X25519 mit
einem frischen Paar je Nachricht, HKDF-SHA256 ohne Salz mit ``INFO``,
ChaCha20-Poly1305 ohne Zusatzdaten; ``enc`` ist base64 aus oeffentlichem
Schluessel (32), Nonce (12) und Chiffrat. Wer hier etwas aendert, macht jede
schon installierte App blind: Sie zeigt dann nur "Neue Mitteilung".

⚠️ **Das Ticket kommt nie ins Protokoll.** Wer es hat, kann dem Geraet ueber das
Relay Mitteilungen schicken. Es liegt verschluesselt in der Tabelle, und keine
Fehlermeldung hier nennt es.

Welche Spalte was traegt, steht an ``ChannelTarget`` in ``models.py``; angemeldet
und ausgewaehlt wird in ``services/app_push.py``.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import hmac
import json
import os
from dataclasses import dataclass

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from ...config import get_settings
from ...models import ChannelKind
from .base import ChannelError, ChannelGone, Notice, lesbar

KIND = ChannelKind.app
LABEL = "iPhone app"

PARENT_FIELDS = ("password", "token", "language")
CHILD_FIELDS: tuple[str, ...] = ()
FIELDS = PARENT_FIELDS
SECRETS = ("password",)

# Kein Code: Ticket und Schluessel entstehen in genau der App, die die
# Mitteilungen bekommt, und kommen mit deren eigenem Schluessel hier an.
REQUIRES_CODE = False

INFO = b"nexview-push-v1"

#: Laenger nimmt das Relay ``enc`` nicht an.
ENC_GRENZE = 3000
#: Daraus: base64 macht aus 3 Byte 4 Zeichen, und 60 Byte gehen an Schluessel
#: (32), Nonce (12) und Pruefwert (16).
KLARTEXT_GRENZE = ENC_GRENZE // 4 * 3 - 60

TITEL_GRENZE = 120
TEXT_GRENZE = 400

#: Hoechstens so viele Sekunden fuer eine Mitteilung, alles zusammen.
FRIST = 5.0


@dataclass(frozen=True)
class AppConfig:
    #: Das Ticket fuer das Relay.
    password: str
    #: Der oeffentliche Schluessel des Geraets.
    token: str
    language: str
    relay: str


def build(werte: dict[str, str]) -> AppConfig | None:
    config = AppConfig(
        password=werte.get("password", ""),
        token=werte.get("token", ""),
        language=werte.get("language", ""),
        relay=get_settings().push_relay,
    )
    return config if config.password and config.token and config.relay else None


async def check(config: AppConfig) -> None:
    """Es gibt nichts zu pruefen, was nicht erst die Probemitteilung zeigte."""


def schluessel_brauchbar(wert: str) -> bool:
    """Laesst sich mit diesem oeffentlichen Schluessel etwas vereinbaren?

    Einmal wirklich gerechnet statt nur gezaehlt: Ein Punkt kleiner Ordnung hat
    32 Byte wie jeder andere und ergaebe immer dasselbe Geheimnis.
    """
    try:
        roh = base64.b64decode(wert, validate=True)
        X25519PrivateKey.generate().exchange(X25519PublicKey.from_public_bytes(roh))
    except (binascii.Error, ValueError):
        return False
    return True


def versiegeln(klartext: bytes, schluessel: str) -> str:
    """``enc`` fuer ein Geraet."""
    fluechtig = X25519PrivateKey.generate()
    geheimnis = fluechtig.exchange(X25519PublicKey.from_public_bytes(base64.b64decode(schluessel)))
    siegel = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=INFO).derive(geheimnis)
    nonce = os.urandom(12)
    oeffentlich = fluechtig.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    chiffrat = ChaCha20Poly1305(siegel).encrypt(nonce, klartext, None)
    return base64.b64encode(oeffentlich + nonce + chiffrat).decode()


def kurz(text: str, grenze: int) -> str:
    """Auf eine Laenge kuerzen, sichtbar mit Auslassungszeichen."""
    if len(text) <= grenze:
        return text
    return text[: grenze - 1].rstrip() + "…" if grenze > 0 else ""


def klartext(notice: Notice) -> bytes:
    """Was die App zu lesen bekommt: kompaktes JSON, ohne Markdown.

    Passt es nicht in ``enc``, wird der Text kuerzer. Titel und Untertitel sind
    so klein gedeckelt, dass sie immer passen.
    """
    text = kurz(notice.body.replace("**", "").strip(), TEXT_GRENZE)
    while True:
        roh = json.dumps(
            {
                "type": notice.event or "",
                "title": kurz(" ".join(notice.title.split()), TITEL_GRENZE),
                "subtitle": kurz(" ".join(notice.subtitle.split()), TITEL_GRENZE),
                "text": text,
                **(notice.ort or {"place": "app"}),
            },
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()
        zu_viel = len(roh) - KLARTEXT_GRENZE
        if zu_viel <= 0 or not text:
            return roh
        # Ein Zeichen kostet hoechstens sechs Byte (``\\u0007``); so wird nie mehr
        # weggenommen als noetig, und ein paar Runden reichen.
        text = kurz(text, len(text) - max(1, zu_viel // 6))


def sammelname(config: AppConfig, inhalt: bytes) -> str:
    """Dieselbe Mitteilung ersetzt sich selbst, statt sich danebenzustellen.

    Vor allem fuer die Wiederholung: Hat das Relay angenommen und nur die Antwort
    kam nicht durch, geht dasselbe noch einmal hinaus. Mit dem Schluessel des
    Geraets gerechnet, damit das Relay aus dem Wert nicht auf den Inhalt
    schliessen kann.
    """
    return hmac.new(config.token.encode(), inhalt, hashlib.sha256).hexdigest()


async def send(config: AppConfig, notice: Notice) -> None:
    ziel = config.relay.split("//", 1)[-1].split("/", 1)[0]
    inhalt = klartext(notice)
    try:
        rumpf = {
            "ticket": config.password,
            "enc": versiegeln(inhalt, config.token),
            "collapse": sammelname(config, inhalt),
        }
    except ValueError as fehler:
        raise ChannelError("Der Schlüssel des Geräts ist unbrauchbar.") from fehler

    try:
        # ``timeout`` am Client gilt je Abschnitt (verbinden, schreiben, lesen);
        # die Frist aussen herum gilt fuer alles zusammen. ``trust_env=False``:
        # nie ueber einen Proxy aus der Umgebung.
        async with (
            asyncio.timeout(FRIST),
            httpx.AsyncClient(timeout=FRIST, follow_redirects=False, trust_env=False) as client,
        ):
            antwort = await client.post(f"{config.relay}/v1/send", json=rumpf)
    except TimeoutError as fehler:
        raise ChannelError(f"{ziel} hat nicht rechtzeitig geantwortet.") from fehler
    except (httpx.HTTPError, httpx.InvalidURL) as fehler:
        raise ChannelError(lesbar(fehler, ziel)) from fehler

    if antwort.status_code == 410:
        raise ChannelGone("Das Relay kennt dieses Gerät nicht mehr (HTTP 410).")
    # ⚠️ Alles andere heisst "spaeter noch einmal", auch 403: Ein Fehler am
    # Relay darf nicht reihenweise Geraete abmelden.
    if not antwort.is_success:
        raise ChannelError(
            f"{ziel} antwortete mit HTTP {antwort.status_code}.", antwort.status_code
        )
