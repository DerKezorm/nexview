"""Mitteilungen an die eigene iPhone-App: Geraete, Auswahl und was darin steht.

Ein Geraet ist eine Zeile in ``channel_targets`` mit Besitzer
(``ChannelKind.app``), damit der Postausgang es bedient wie jedes andere
persoenliche Ziel: Wiederholungen, letzter Fehler, ein gesperrtes Konto bekommt
nichts. Verschickt wird in ``channels/app.py``; hier steht, wer was bekommt.

⚠️ **Die Auswahl haengt am Geraet, nicht am Konto.** Bei den Browsern gelten die
``push_*``-Haken fuer alle zugleich. Hier waehlt jedes Geraet fuer sich: am
Telefon "Titel fertig", am iPad in der Kueche gar nichts. Die Haken bleiben
davon unberuehrt; sie geben nur die Vorgabe beim ersten Anmelden
(``vorgaben``), nach derselben Regel wie beim ersten Browser.

⚠️ **Ein Geraet ist nicht ein Schluessel.** iPhone und iPad teilen sich ueber
iCloud denselben API-Schluessel. Deshalb nennt die App je Geraet eine eigene
Kennung, und deshalb raeumt das Abmelden eines Geraets nicht den Schluessel ab.

⚠️ **Abmelden nimmt nur Ticket und Schluessel, die Zeile bleibt.** An ihr haengt
die Auswahl. Wer Mitteilungen aus- und wieder einschaltet, faengt nicht von
vorn an, und ein Ticket, das Apple verworfen hat (410), kostet niemanden seine
Einstellungen. Ganz weg geht die Zeile mit dem Schluessel oder dem Konto.
"""

from __future__ import annotations

import hashlib
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..config import get_settings
from ..crypto import encrypt
from ..models import (
    ApiKey,
    ChannelKind,
    ChannelMessage,
    ChannelTarget,
    MediaRequest,
    MediaType,
    NotificationType,
    Role,
    Ticket,
    User,
    utcnow,
)
from . import api_schluessel, channel_outbox, channel_targets, channels, logs, notify, webpush
from .channels import app as kanal

logger = logging.getLogger("nexview.app_push")

#: So viele Geraete je Konto. Eine neu aufgesetzte App bringt eine neue Kennung
#: mit; ohne Grenze wuechse die Liste mit jeder Neuinstallation.
HOECHSTENS = 20

#: Laenger ist kein Ticket. Das Relay gibt deutlich kuerzere aus.
TICKET_GRENZE = 2000

SPRACHEN = ("de", "en")

Worte = dict[str, str]
Bezug = tuple[MediaType, int]

_schloss = threading.Lock()


class UnbrauchbaresTicket(ValueError):
    """Ticket oder Schluessel des Geraets taugen nicht."""


class GeraetUnbekannt(LookupError):
    """Dieses Geraet ist an diesem Konto gerade nicht angemeldet."""


class ArtUnbekannt(ValueError):
    """Diese Art gibt es nicht - oder nicht fuer dieses Konto."""


class RelayFehler(RuntimeError):
    """Das Relay hat die Mitteilung nicht angenommen."""


# --------------------------------------------------------------------------- #
# Welche Arten es gibt
# --------------------------------------------------------------------------- #


def _alle(_user: User) -> bool:
    return True


def _entscheider(user: User) -> bool:
    return user.can_approve


def _betrieb(user: User) -> bool:
    return user.is_admin


def _immer(_db: Session, _user: User) -> bool:
    return True


def _mit_medienserver(_db: Session, user: User) -> bool:
    return user.mediaserver_linked


def _mit_kindern(db: Session, user: User) -> bool:
    return (
        db.scalar(
            select(User.id)
            .where(User.parent_id == user.id, User.role == Role.child, User.is_active.is_(True))
            .limit(1)
        )
        is not None
    )


@dataclass(frozen=True)
class Art:
    """Ein Schalter in der App."""

    id: str
    typen: tuple[NotificationType, ...]
    titel: Worte
    hinweis: Worte
    #: ⚠️ Wer sie bekommen darf. Gilt fuers Anbieten, fuers Waehlen **und** fuers
    #: Verschicken: Wem das Freigeben genommen wurde, bekommt ab da nichts mehr
    #: darueber, auch wenn sein Geraet es noch ausgewaehlt hat.
    darf: Callable[[User], bool] = _alle
    #: Ob der Schalter etwas ausrichten kann. Nur fuers Anbieten: Ohne Kinder gibt
    #: es keine Kinderwuensche, und ein Schalter ohne moegliche Mitteilung
    #: verwirrt nur.
    sinnvoll: Callable[[Session, User], bool] = _immer

    @property
    def haken(self) -> str:
        """Der ``push_*``-Haken am Konto, der die Vorgabe liefert."""
        return notify.PUSH_SWITCH[self.typen[0]]


@dataclass(frozen=True)
class Gruppe:
    id: str
    titel: Worte
    arten: tuple[Art, ...]


# ⚠️ **Dieselben Meldungen wie beim Browser** (``notify.PUSH_SWITCH``), nur feiner
# geschnitten: Ein Haken im Profil traegt teils zwei Rollen ("Neue Bewertung oder
# Antwort"), hier steht jede Art einmal und nur fuer die, die sie betrifft.
# ``test_app_push.py`` besteht darauf, dass keine fehlt und keine doppelt ist.
#
# ⚠️ **Die Kennungen sind ein Versprechen an die App**, wie die Adressen: Sie
# stehen in gespeicherten Auswahlen. Eine umzubenennen hiesse, sie bei allen auf
# die Vorgabe zurueckzusetzen.
GRUPPEN: tuple[Gruppe, ...] = (
    Gruppe(
        id="requests",
        titel={"de": "Anfragen und Titel", "en": "Requests and titles"},
        arten=(
            Art(
                id="download_complete",
                typen=(NotificationType.download_complete,),
                titel={"de": "Titel ist fertig geladen", "en": "Title has finished downloading"},
                hinweis={
                    "de": "Sobald ein von dir angefragter Film oder eine Serie in der Bibliothek liegt.",
                    "en": "As soon as a film or series you requested is in the library.",
                },
            ),
            Art(
                id="request_decided",
                typen=(
                    NotificationType.approved,
                    NotificationType.rejected,
                    NotificationType.cancelled,
                ),
                titel={"de": "Entscheidung über meine Anfrage", "en": "Decision on my request"},
                hinweis={
                    "de": "Wenn deine Anfrage freigegeben, abgelehnt oder storniert wurde.",
                    "en": "When your request is approved, declined or cancelled.",
                },
            ),
            Art(
                id="watch",
                typen=(NotificationType.watch_ready, NotificationType.watch_episodes),
                titel={"de": "Vorgemerkte Titel", "en": "Titles you are waiting for"},
                hinweis={
                    "de": "Wenn ein vorgemerkter Film da ist oder eine verfolgte Serie neue Folgen "
                    "bekommt. Ein Staffelpaket ist eine Mitteilung, nicht acht.",
                    "en": "When a title you marked arrives, or a series you follow gets new "
                    "episodes. A season pack is one notification, not eight.",
                },
            ),
            Art(
                id="feedback_reply",
                typen=(NotificationType.feedback_reply,),
                titel={"de": "Antwort auf meine Bewertung", "en": "Reply to my rating"},
                hinweis={
                    "de": "Wenn dir jemand auf die Bewertung eines Titels antwortet.",
                    "en": "When someone replies to your rating of a title.",
                },
            ),
        ),
    ),
    Gruppe(
        id="decide",
        titel={"de": "Wartet auf dich", "en": "Waiting for you"},
        arten=(
            Art(
                id="request_pending",
                typen=(NotificationType.request_pending,),
                titel={"de": "Anfrage wartet auf Freigabe", "en": "Request waiting for approval"},
                hinweis={
                    "de": "Wenn jemand etwas anfragt, das du freigeben musst.",
                    "en": "When someone requests something you need to approve.",
                },
                darf=_entscheider,
            ),
            Art(
                id="child_wish",
                typen=(NotificationType.child_wish,),
                titel={"de": "Wünsche deiner Kinder", "en": "Your children’s wishes"},
                hinweis={
                    "de": "Sobald sich eines deiner Kinder etwas wünscht und auf deine Entscheidung wartet.",
                    "en": "As soon as one of your children wishes for something and is waiting "
                    "for your decision.",
                },
                sinnvoll=_mit_kindern,
            ),
            Art(
                id="storage_release",
                typen=(NotificationType.storage_release_requested,),
                titel={"de": "Titel abgegeben", "en": "Title handed back"},
                hinweis={
                    "de": "Wenn jemand einen Titel abgibt und du entscheidest, was damit geschieht.",
                    "en": "When someone hands a title back and you decide what happens to it.",
                },
                darf=_betrieb,
            ),
        ),
    ),
    Gruppe(
        id="account",
        titel={"de": "Mein Konto", "en": "My account"},
        arten=(
            Art(
                id="ticket_reply",
                typen=(NotificationType.ticket_reply,),
                titel={"de": "Antwort auf ein Ticket", "en": "Reply to a ticket"},
                hinweis={
                    "de": "Wenn dir in einem Ticket jemand antwortet oder sich sein Zustand ändert.",
                    "en": "When someone answers you in a ticket or its state changes.",
                },
            ),
            Art(
                id="storage",
                typen=(
                    NotificationType.storage_released,
                    NotificationType.storage_kept,
                    NotificationType.storage_deleted,
                    NotificationType.storage_grew,
                ),
                titel={"de": "Mein Speicher", "en": "My storage"},
                hinweis={
                    "de": "Wenn über eine Abgabe entschieden wurde oder ein Titel von selbst mehr Platz belegt.",
                    "en": "When a hand-back has been decided or a title starts taking up more "
                    "space on its own.",
                },
            ),
            Art(
                id="mediaserver_reconnect",
                typen=(NotificationType.mediaserver_reconnect,),
                titel={"de": "Medienserver-Zugang abgelaufen", "en": "Media server access expired"},
                hinweis={
                    "de": "Wenn ein Medienserver deinen hinterlegten Zugang nicht mehr annimmt.",
                    "en": "When a media server no longer accepts your stored access.",
                },
                sinnvoll=_mit_medienserver,
            ),
        ),
    ),
    Gruppe(
        id="admin",
        titel={"de": "Verwaltung", "en": "Administration"},
        arten=(
            Art(
                id="feedback",
                typen=(NotificationType.feedback, NotificationType.feedback_poor),
                titel={"de": "Neue Bewertung", "en": "New rating"},
                hinweis={
                    "de": "Wenn jemand die Qualität eines Titels bewertet.",
                    "en": "When someone rates the quality of a title.",
                },
                darf=_entscheider,
            ),
            Art(
                id="ticket_new",
                typen=(NotificationType.ticket_new,),
                titel={"de": "Neues Ticket", "en": "New ticket"},
                hinweis={
                    "de": "Wenn jemand ein neues Anliegen meldet.",
                    "en": "When someone opens a new ticket.",
                },
                darf=_betrieb,
            ),
            Art(
                id="user_imported",
                typen=(NotificationType.user_imported,),
                titel={"de": "Neues Konto", "en": "New account"},
                hinweis={
                    "de": "Wenn sich jemand zum ersten Mal mit einem Medienserver-Konto anmeldet "
                    "und dabei ein nexview-Konto bekommt.",
                    "en": "When someone signs in with a media server account for the first time "
                    "and gets a nexview account.",
                },
                darf=_betrieb,
            ),
        ),
    ),
)

ARTEN: dict[str, Art] = {art.id: art for gruppe in GRUPPEN for art in gruppe.arten}
_ART_ZU: dict[NotificationType, Art] = {typ: art for art in ARTEN.values() for typ in art.typen}

# Wohin ein Tippen fuehrt. Die Seiten der App, nicht die der Oberflaeche - die
# stehen in ``meldungsziele.py``. ``title`` und ``ticket`` bekommen noch gesagt,
# welcher; ``app`` oeffnet nur die App.
ORTE: dict[NotificationType, str] = {
    NotificationType.download_complete: "title",
    NotificationType.approved: "title",
    NotificationType.rejected: "title",
    NotificationType.cancelled: "title",
    NotificationType.watch_ready: "title",
    NotificationType.watch_episodes: "title",
    NotificationType.feedback_reply: "title",
    NotificationType.request_pending: "approvals",
    NotificationType.child_wish: "wishes",
    NotificationType.feedback: "ratings",
    NotificationType.feedback_poor: "ratings",
    NotificationType.storage_release_requested: "releases",
    NotificationType.storage_released: "storage",
    NotificationType.storage_kept: "storage",
    NotificationType.storage_deleted: "storage",
    NotificationType.storage_grew: "storage",
    NotificationType.ticket_new: "ticket",
    NotificationType.ticket_reply: "ticket",
    NotificationType.user_imported: "users",
    # Neu angemeldet wird im Browser; in der App gibt es dafuer keine Seite.
    NotificationType.mediaserver_reconnect: "app",
}


def eingeschaltet() -> bool:
    """Kann diese Installation der App ueberhaupt etwas schicken?"""
    return bool(get_settings().push_relay)


def _sprache(wert: str | None) -> str:
    return wert if wert in SPRACHEN else "en"


# --------------------------------------------------------------------------- #
# Die Auswahl
# --------------------------------------------------------------------------- #


def vorgaben(user: User) -> dict[str, bool]:
    """Was ein Geraet beim ersten Anmelden bekommt.

    Dieselbe Regel wie beim ersten Browser (``webpush.vorbelegen``): Wer noch
    keinen ``push_*``-Haken gesetzt hat, bekommt alles - er hat gerade
    ausdruecklich "ja, hierher" gesagt. Wer schon gewaehlt hat, dessen Wahl gilt.
    Nur die Haken selbst bleiben, wie sie sind: Sie gehoeren den Browsern.
    """
    noch_nie = not any(getattr(user, feld) for feld in webpush.HAKEN)
    return {art.id: noch_nie or bool(getattr(user, art.haken)) for art in ARTEN.values()}


def auswahl(ziel: ChannelTarget | None, user: User) -> dict[str, bool]:
    """Die Auswahl dieses Geraets, vollstaendig.

    Eine Art, die es beim Anmelden noch nicht gab, steht nicht in der Zeile und
    folgt der Vorgabe.
    """
    gemerkt = (ziel.events if ziel is not None else None) or {}
    return {**vorgaben(user), **{art: bool(an) for art, an in gemerkt.items() if art in ARTEN}}


def stand(
    db: Session, user: User, ziel: ChannelTarget | None, sprache: str | None
) -> dict[str, object]:
    """Was die App in ihren Einstellungen zeigt."""
    worte = _sprache(sprache)
    gewaehlt = auswahl(ziel, user)
    gruppen = []
    for gruppe in GRUPPEN:
        arten = [
            {
                "id": art.id,
                "title": art.titel[worte],
                "hint": art.hinweis[worte],
                "on": gewaehlt[art.id],
            }
            for art in gruppe.arten
            if art.darf(user) and art.sinnvoll(db, user)
        ]
        if arten:
            gruppen.append({"id": gruppe.id, "title": gruppe.titel[worte], "kinds": arten})
    return {"on": ziel is not None and _kommt_an(db, ziel), "groups": gruppen}


# --------------------------------------------------------------------------- #
# Die Geraete
# --------------------------------------------------------------------------- #


def _einzeilig(name: str) -> str:
    """Der Name kommt vom Geraet und steht im Protokoll: ohne Steuerzeichen."""
    return " ".join("".join(z if z.isprintable() else " " for z in name).split())


def _pruefsumme(ticket: str) -> str:
    return hashlib.sha256(ticket.encode()).hexdigest()


def _schluessel_gilt(db: Session, ziel: ChannelTarget) -> bool:
    """Gibt es den Schluessel noch, mit dem sich das Geraet angemeldet hat?

    ⚠️ **Nicht auf die Datenbank verlassen.** Ihr ``ON DELETE CASCADE`` an
    ``api_key_id`` fehlt in jeder Installation, deren ``channel_targets`` aelter
    ist als diese Spalte: SQLite kann ihn nicht nachruesten. Weggeraeumt wird
    die Zeile dort in ``models._ziele_mitnehmen``; das hier ist der zweite Riegel.
    """
    schluessel = db.get(ApiKey, ziel.api_key_id) if ziel.api_key_id else None
    return (
        schluessel is not None
        and schluessel.user_id == ziel.user_id
        and not api_schluessel.abgelaufen(schluessel)
    )


def _kommt_an(db: Session, ziel: ChannelTarget) -> bool:
    """Ist das Geraet angemeldet, und kaeme eine Mitteilung auch hinaus?"""
    return (
        ziel.verified
        and _schluessel_gilt(db, ziel)
        # Ohne Relay oder mit einem Ticket, das sich nach einem Schluesselwechsel
        # nicht mehr entschluesseln laesst, gibt es keinen Zugang.
        and channel_targets.config(ziel) is not None
    )


def _zeilen(db: Session, user: User) -> list[ChannelTarget]:
    """Die Geraete dieses Kontos, das zuletzt gemeldete zuerst."""
    return list(
        db.scalars(
            select(ChannelTarget)
            .where(ChannelTarget.channel == ChannelKind.app, ChannelTarget.user_id == user.id)
            .order_by(ChannelTarget.created_at.desc(), ChannelTarget.id.desc())
        )
    )


def geraet(db: Session, user: User, device: str) -> ChannelTarget | None:
    """Dieses Geraet an diesem Konto - auch, wenn es gerade abgemeldet ist."""
    return next((ziel for ziel in _zeilen(db, user) if ziel.topic == device), None)


def _angemeldet(db: Session, user: User, device: str) -> ChannelTarget:
    ziel = geraet(db, user, device)
    if ziel is None or not ziel.verified:
        raise GeraetUnbekannt(device)
    return ziel


def _wartendes_verwerfen(db: Session, ziel: ChannelTarget) -> None:
    """Was fuer dieses Geraet noch im Postausgang liegt, geht nicht mehr hinaus.

    Abgehakt statt geloescht: Der Postausgang kann die Zeile gerade in der Hand
    haben, und eine Zeile, die es nicht mehr gibt, liesse seinen Abschluss
    scheitern - samt allem, was er in dem Durchgang schon zugestellt hat.
    """
    db.execute(
        update(ChannelMessage)
        .where(
            ChannelMessage.target_id == ziel.id,
            ChannelMessage.sent_at.is_(None),
            ChannelMessage.attempts < channel_outbox.MAX_ATTEMPTS,
        )
        .values(attempts=channel_outbox.MAX_ATTEMPTS, last_error=None)
    )


def abklemmen(db: Session, ziel: ChannelTarget) -> None:
    """Ticket und Schluessel nehmen, die Auswahl lassen. Kein ``commit``."""
    ziel.password = ""
    ziel.address = ""
    ziel.token = ""
    ziel.verified = False
    db.flush()
    _wartendes_verwerfen(db, ziel)


def anmelden(
    db: Session,
    user: User,
    schluessel: ApiKey,
    *,
    device: str,
    ticket: str,
    key: str,
    language: str,
    name: str,
) -> ChannelTarget:
    """Dieses Geraet nimmt ab jetzt Mitteilungen an - oder tut es weiterhin.

    Die App ruft das bei jedem Start. Die Auswahl von vorher bleibt.

    ⚠️ **Ein Geraet und ein Ticket gehoeren je nur einmal.** Meldet sich am selben
    iPhone ein anderer Mensch an, verliert der Vorgaenger es sofort; sonst
    bekaeme er dort weiter seine Mitteilungen, und der Neue laese mit.
    """
    ticket = ticket.strip()
    if not ticket or len(ticket) > TICKET_GRENZE or not kanal.schluessel_brauchbar(key):
        raise UnbrauchbaresTicket(device)

    abdruck = _pruefsumme(ticket)
    # Zwei Anmeldungen zugleich legten sonst zwei Zeilen fuer dasselbe Geraet an.
    with _schloss:
        ziel = geraet(db, user, device)
        for anderes in db.scalars(
            select(ChannelTarget).where(
                ChannelTarget.channel == ChannelKind.app,
                (ChannelTarget.topic == device) | (ChannelTarget.address == abdruck),
            )
        ).all():
            if anderes is not ziel:
                abklemmen(db, anderes)

        if ziel is None:
            ziel = ChannelTarget(
                channel=ChannelKind.app, topic=device, user_id=user.id, events=vorgaben(user)
            )
            db.add(ziel)
        elif not ziel.verified:
            # Wieder da: Was vorher liegen blieb, ist Vergangenheit.
            _wartendes_verwerfen(db, ziel)
        ziel.api_key_id = schluessel.id
        ziel.password = encrypt(ticket)
        ziel.address = abdruck
        ziel.token = key
        ziel.language = _sprache(language)
        ziel.name = _einzeilig(name)[:80] or "iPhone"
        ziel.verified = True
        ziel.enabled = True
        ziel.created_at = utcnow()
        db.flush()

        for zu_viel in _zeilen(db, user)[HOECHSTENS:]:
            db.delete(zu_viel)
        db.commit()
    return ziel


def waehlen(db: Session, user: User, device: str, arten: dict[str, bool]) -> ChannelTarget:
    """Arten an- oder abschalten. Was nicht genannt ist, bleibt.

    Eine unbekannte darunter, und es aendert sich nichts.
    """
    # Lesen, aendern, schreiben: Zwei Schalter kurz nacheinander kommen als zwei
    # Anfragen, und ohne Schloss naehme die zweite die erste wieder zurueck.
    with _schloss:
        ziel = _angemeldet(db, user, device)
        for kennung in arten:
            art = ARTEN.get(kennung)
            if art is None or not art.darf(user):
                raise ArtUnbekannt(kennung)
        ziel.events = {**auswahl(ziel, user), **arten}
        db.commit()
    return ziel


def abmelden(db: Session, user: User, device: str) -> None:
    """Dieses Geraet bekommt nichts mehr. Kennt niemand es, ist nichts zu tun."""
    with _schloss:
        ziel = geraet(db, user, device)
        if ziel is not None:
            abklemmen(db, ziel)
            db.commit()


def erloschen(db: Session, ziel_id: int, ticket: str) -> None:
    """Das Relay kennt dieses Ticket nicht mehr (410). Mit ``commit``.

    ⚠️ **Nur, wenn es noch das gespeicherte ist.** Zwischen Abschicken und Antwort
    kann sich die App mit einem frischen gemeldet haben, und das naehme man ihr
    sonst gleich wieder weg.
    """
    with _schloss:
        ziel = db.get(ChannelTarget, ziel_id, populate_existing=True)
        if ziel is not None and ziel.address == _pruefsumme(ticket):
            abklemmen(db, ziel)
        db.commit()


async def probe(db: Session, user: User, device: str) -> None:
    """Eine Probemitteilung, sofort und nicht ueber den Postausgang."""
    ziel = _angemeldet(db, user, device)
    if not eingeschaltet():
        raise RelayFehler("NEXVIEW_PUSH_RELAY is empty")
    config = channel_targets.config(ziel)
    if config is None:
        raise GeraetUnbekannt(device)
    titel, text = webpush.PROBE[_sprache(ziel.language)]
    try:
        await channels.send(
            ChannelKind.app,
            config,
            channels.Notice(title=titel, body=text, event="test", ort={"place": "app"}),
        )
    except channels.ChannelGone as weg:
        erloschen(db, ziel.id, config.password)
        raise GeraetUnbekannt(device) from weg
    except channels.ChannelError as fehler:
        # Die Ursache sagt mehr als unser eigener Satz, und der ist deutsch.
        ursache = logs.kennung(fehler.__cause__ or fehler)
        logger.warning("Test notification to %s failed: %s", ziel.name, ursache)
        raise RelayFehler(fehler.message) from fehler


# --------------------------------------------------------------------------- #
# Was an ein Geraet geht
# --------------------------------------------------------------------------- #


def _art_fuer(typ: NotificationType, user: User, ticket: Ticket | None) -> Art | None:
    """Unter welchem Schalter dieser Mensch diese Meldung findet.

    ⚠️ **Ein neues Ticket ist zweierlei.** Fuer die Verwaltung ein neues Anliegen,
    fuer den, dem ein Administrator eines eroeffnet, Post an ihn. Nur nach der
    Meldungsart entschieden bekaeme er sie nie.
    """
    if typ is NotificationType.ticket_new and ticket is not None and ticket.user_id == user.id:
        return ARTEN["ticket_reply"]
    return _ART_ZU.get(typ)


def bekommt(
    db: Session, ziel: ChannelTarget, typ: NotificationType, ticket: Ticket | None
) -> Art | None:
    """Der Schalter, ueber den dieses Geraet die Meldung bekommt - oder ``None``.

    Gefragt wird zweimal, beim Vormerken und beim Verschicken: Dazwischen kann
    jemand die Art abgeschaltet, das Konto gesperrt oder den Schluessel
    widerrufen haben.
    """
    user = db.get(User, ziel.user_id) if ziel.user_id else None
    # Kinderkonten: wie beim Browser, die Meldungen gehen an die Eltern.
    if user is None or not user.is_active or user.is_child:
        return None
    if not eingeschaltet() or not ziel.verified or not _schluessel_gilt(db, ziel):
        return None
    art = _art_fuer(typ, user, ticket)
    if art is None or not art.darf(user) or not auswahl(ziel, user)[art.id]:
        return None
    return art


def einpacken(titel: str | None, bezug: Bezug | None) -> str:
    """Titel samt Bezug fuer ``ChannelMessage.title``: ``movie:438631|Dune``."""
    vorn = f"{bezug[0].value}:{bezug[1]}" if bezug is not None else ""
    return f"{vorn}|{titel or ''}"[:300]


def _auspacken(wert: str | None) -> tuple[str, Bezug | None]:
    vorn, _, titel = (wert or "").partition("|")
    art, _, nummer = vorn.partition(":")
    return titel, (MediaType(art), int(nummer)) if nummer else None


def _ort(
    typ: NotificationType, eintrag: ChannelMessage, bezug: Bezug | None
) -> dict[str, str | int]:
    ort = ORTE[typ]
    if ort == "title":
        if bezug is None:
            # Ohne Titel bleibt die Liste der eigenen Anfragen.
            return {"place": "requests"}
        return {"place": ort, "media_type": bezug[0].value, "tmdb_id": bezug[1]}
    if ort == "ticket":
        if eintrag.ticket_id is None:
            return {"place": "app"}
        return {"place": ort, "ticket_id": eintrag.ticket_id}
    return {"place": ort}


def nachricht(db: Session, eintrag: ChannelMessage, ziel: ChannelTarget) -> channels.Notice | None:
    """Die fertige Mitteilung - oder ``None``, wenn dieses Geraet sie nicht will."""
    ticket = db.get(Ticket, eintrag.ticket_id) if eintrag.ticket_id else None
    art = bekommt(db, ziel, eintrag.type, ticket)
    if art is None:
        return None

    worte = _sprache(ziel.language)
    bausteine = channel_outbox.PERSOENLICH[worte][eintrag.type]
    titel, bezug = _auspacken(eintrag.title)
    zusatz = ""
    text = ""
    anfrage = db.get(MediaRequest, eintrag.request_id) if eintrag.request_id else None
    if anfrage is not None:
        titel = titel or anfrage.title
        bezug = (anfrage.media_type, anfrage.tmdb_id)
        jahr = (anfrage.release_date or "")[:4]
        if jahr.isdigit():
            zusatz = f" ({jahr})"
        if anfrage.season is not None:
            zusatz += f" · {channel_outbox.STAFFEL[worte]} {anfrage.season}"
            zusatz += channel_outbox.folgen_zusatz(anfrage, worte)
        if "by" in bausteine:
            person = db.get(User, anfrage.user_id)
            if person is not None:
                text = f"{bausteine['by']}: {person.display_name or person.username}"

    # Bei einem langen Namen wird der Name kuerzer, nicht die Staffel dahinter:
    # Ohne sie sehen fuenf Mitteilungen zur selben Serie gleich aus.
    zusatz = kanal.kurz(zusatz, kanal.TITEL_GRENZE // 2)
    return channels.Notice(
        title=bausteine["title"],
        subtitle=kanal.kurz(titel, kanal.TITEL_GRENZE - len(zusatz)) + zusatz,
        body=text,
        event=art.id,
        ort=_ort(eintrag.type, eintrag, bezug),
    )
