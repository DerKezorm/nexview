"""Benachrichtigungen anlegen - Glocke immer, Mail nur auf Wunsch.

Alle Stellen, die eine Benachrichtigung erzeugen, gehen durch ``create()``.
Vorher stand an vier Stellen im Code ein eigenes ``Notification(...)``; damit
haette jede neue Meldung wieder von Hand an den Mailversand angeschlossen
werden muessen - und genau das vergisst man.

Der Versand selbst passiert **nicht** hier, sondern spaeter im Hintergrund
(siehe ``mail_outbox``). Hier wird nur vermerkt, dass eine Mail rausgehen soll.
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import MediaRequest, MediaType, Notification, NotificationType, Role, Ticket, User
from . import channel_outbox

logger = logging.getLogger("nexview.notify")

# Welcher Schalter im Profil steuert welche Meldung?
#
# Bewusst grob gebuendelt: vier Schalter sind ueberschaubar, acht waeren eine
# Zumutung. "Freigegeben" und "abgelehnt" gehoeren fuer den Anfragenden
# ohnehin zusammen - beides ist schlicht "es wurde entschieden".
MAIL_SWITCH: dict[NotificationType, str] = {
    NotificationType.download_complete: "mail_download_complete",
    NotificationType.request_pending: "mail_request_pending",
    NotificationType.approved: "mail_request_decided",
    NotificationType.rejected: "mail_request_decided",
    NotificationType.cancelled: "mail_request_decided",
    NotificationType.feedback: "mail_feedback",
    NotificationType.feedback_poor: "mail_feedback",
    NotificationType.feedback_reply: "mail_feedback",
    # Neues Ticket und Antwort darauf teilen sich einen Schalter - siehe
    # die Begruendung oben.
    NotificationType.ticket_new: "mail_ticket",
    NotificationType.ticket_reply: "mail_ticket",
    NotificationType.user_imported: "mail_user_imported",
    NotificationType.mediaserver_reconnect: "mail_mediaserver_reconnect",
    # Alle drei Speicher-Meldungen an einem Schalter - siehe ``User.mail_storage``.
    NotificationType.storage_release_requested: "mail_storage",
    NotificationType.storage_released: "mail_storage",
    NotificationType.storage_kept: "mail_storage",
    NotificationType.storage_deleted: "mail_storage",
    NotificationType.storage_grew: "mail_storage",
    # Der Wunsch eines Kindes - an das Elternteil.
    NotificationType.child_wish: "mail_child_wish",
    # Vorgemerkte Titel: "ist da" und "neue Folgen" an einem Schalter. Wer sich
    # etwas vormerkt, will davon hoeren - die Unterscheidung ist keine, die
    # jemand getrennt abbestellen moechte.
    NotificationType.watch_ready: "mail_watch",
    NotificationType.watch_episodes: "mail_watch",
}


def wants_mail(user: User, kind: NotificationType) -> bool:
    """Moechte dieser Benutzer zu dieser Meldung eine Mail?

    Ohne bestaetigte Adresse wird grundsaetzlich nichts verschickt: an eine
    unbestaetigte Adresse zu senden hiesse, sie fuer echt zu halten, obwohl
    genau das nie geprueft wurde.
    """
    if not user.email or not user.email_verified or not user.is_active:
        return False
    schalter = MAIL_SWITCH.get(kind)
    return bool(schalter and getattr(user, schalter, False))


# Welcher Web-Push-Haken steuert welche Meldung?
#
# ⚠️ **Abgeleitet, nicht abgeschrieben.** Die Web-Push-Haken sind dieselben wie
# die Mail-Haken, nur ein zweites Mal - "genau wie bei den Mails" war die
# Vorgabe. Eine zweite Tabelle von Hand liefe bei der naechsten Meldungsart
# auseinander, und der Fehler saehe aus wie ein Haken, der nichts tut.
#
# Ohne den Monatsbericht: Der ist eine Tabelle in einer Mail, keine Meldung
# fuer den Sperrbildschirm - und er hat auch keinen ``NotificationType``.
PUSH_SWITCH: dict[NotificationType, str] = {
    kind: "push_" + schalter.removeprefix("mail_")
    for kind, schalter in MAIL_SWITCH.items()
    if schalter != "mail_cleanup"
}


def wants_push(user: User, kind: NotificationType) -> bool:
    """Moechte dieser Benutzer zu dieser Meldung eine Push-Nachricht?

    Ob er ueberhaupt ein Geraet angemeldet hat, ist hier keine Frage: Das
    weiss der Postausgang, der die Geraete kennt. Hier steht nur der Haken.
    """
    if not user.is_active:
        return False
    schalter = PUSH_SWITCH.get(kind)
    return bool(schalter and getattr(user, schalter, False))


def create(
    db: Session,
    *,
    user: User,
    kind: NotificationType,
    message_key: str,
    request: MediaRequest | None = None,
    ticket: Ticket | None = None,
    title: str | None = None,
    channel_title: str | None = None,
    broadcast: bool = True,
    bezug: tuple[MediaType, int] | None = None,
) -> Notification:
    """Eine Benachrichtigung anlegen. Kein ``commit`` - das macht der Aufrufer.

    ``request`` und ``ticket`` sind zwei moegliche Bezuege; die Glocke
    springt anhand davon an die richtige Stelle. Der ``message_title``
    kommt aus dem, was gesetzt ist - beim Ticket der Betreff.

    ``title`` ist fuer Meldungen ohne solchen Bezug. Ein neues Konto ueber den
    Media-Server haengt an nichts, was einen Titel mitbraechte - der Name muss
    trotzdem in der Glocke stehen, weil die Textbausteine bewusst keine
    Platzhalter enthalten.

    ``channel_title`` ersetzt ``title`` nur fuer die Kanaele (Telegram, ntfy,
    ...), wenn beide auseinanderlaufen sollen. Die Glocke uebersetzt ueber
    ``message_key`` im Browser; ein Kanal hat kein i18next dafuer und braucht
    stattdessen einen fertigen Text je Sprache des Ziels - siehe
    ``channel_outbox._notice`` fuer den Fall der nexcrate-Gesundheit.

    ``bezug`` nennt den Titel (Medienart und TMDB-Nummer), wo keine Anfrage
    dahintersteht - bei einer Vormerkung etwa. Nur die eigene App braucht ihn:
    Sie oeffnet beim Tippen auf die Mitteilung genau diesen Titel.

    ``broadcast`` steuert die serverseitigen Kanaele. Die haengen an einem
    *Ereignis*, nicht an einem Empfaenger - deshalb schalten die Sammelrufe
    weiter unten es hier ab und melden das Ereignis selbst genau einmal.
    Stuende es an, meldete eine wartende Anfrage bei drei Administratoren
    dreimal dasselbe im selben Topic.

    ⚠️ **Der persoenliche Rueckkanal haengt nicht an ``broadcast``**, und das
    ist genau andersherum gewollt als beim Hausfunk: Er hat einen Empfaenger,
    also soll ihn jeder Betroffene einzeln bekommen. Bei drei Administratoren
    klingeln drei Home Assistants, jedes bei seinem Menschen - das ist kein
    Dreifachversand, sondern sind drei verschiedene Nachrichten.
    """
    eintrag = Notification(
        user_id=user.id,
        request_id=request.id if request is not None else None,
        ticket_id=ticket.id if ticket is not None else None,
        type=kind,
        message_key=message_key,
        message_title=(
            title
            if title is not None
            else (
                request.title
                if request is not None
                else (ticket.subject if ticket is not None else None)
            )
        ),
        mail_pending=wants_mail(user, kind),
    )
    db.add(eintrag)
    kanal_titel = channel_title if channel_title is not None else title
    if broadcast:
        channel_outbox.enqueue(db, kind=kind, request=request, ticket=ticket, title=kanal_titel)
    # Die persoenlichen Ziele dieses Menschen, falls er welche hat. Der
    # HA-Rueckkanal bekommt alles ohne Filter: Dass die Meldung ihn angeht,
    # steht schon dadurch fest, dass sie hier entsteht. Seine Browser dagegen
    # nur, wenn der passende Haken gesetzt ist - ein Handy kann nicht wie eine
    # Automation filtern, deshalb entscheidet es hier der Haken.
    channel_outbox.enqueue_persoenlich(
        db,
        user_id=user.id,
        kind=kind,
        request=request,
        ticket=ticket,
        title=kanal_titel,
        web_push=wants_push(user, kind),
        bezug=bezug,
    )
    return eintrag


def create_for_approvers(
    db: Session,
    *,
    kind: NotificationType,
    message_key: str,
    request: MediaRequest | None = None,
    ticket: Ticket | None = None,
    ausser: int | None = None,
    title: str | None = None,
) -> list[Notification]:
    """Dasselbe fuer alle, die freigeben duerfen (Admins und Entscheider).

    ``ausser`` laesst eine Benutzerkennung aus - wer selbst etwas ausgeloest
    hat, braucht darueber keine Meldung von sich an sich.

    ``title`` ist fuer Meldungen ohne Bezug auf eine einzelne Anfrage - die
    Sammelmeldung der Merkliste etwa nennt darin Person und Anzahl.
    """
    empfaenger = db.scalars(
        select(User).where(User.role.in_((Role.admin, Role.approver)), User.is_active.is_(True))
    )
    meldungen = [
        create(
            db,
            user=user,
            kind=kind,
            message_key=message_key,
            request=request,
            ticket=ticket,
            title=title,
            broadcast=False,
        )
        for user in empfaenger
        if user.id != ausser
    ]
    # Einmal je Ereignis - auch dann, wenn gerade niemand in der Glocke
    # steht. Ein serverseitiger Kanal berichtet ueber das Geschehen, nicht
    # ueber die Empfaengerliste.
    channel_outbox.enqueue(db, kind=kind, request=request, ticket=ticket, title=title)
    return meldungen


def create_for_admins(
    db: Session,
    *,
    kind: NotificationType,
    message_key: str,
    request: MediaRequest | None = None,
    ticket: Ticket | None = None,
    ausser: int | None = None,
    title: str | None = None,
    channel_title: str | None = None,
) -> list[Notification]:
    """Nur Administratoren - fuer alles, was auch nur sie beantworten koennen.

    ``channel_title`` siehe ``create()`` - fuer Meldungen, deren Kanaltext
    vom Glockentitel abweicht.
    """
    empfaenger = db.scalars(
        select(User).where(User.role == Role.admin, User.is_active.is_(True))
    )
    meldungen = [
        create(
            db,
            user=user,
            kind=kind,
            message_key=message_key,
            request=request,
            ticket=ticket,
            title=title,
            channel_title=channel_title,
            broadcast=False,
        )
        for user in empfaenger
        if user.id != ausser
    ]
    channel_outbox.enqueue(
        db,
        kind=kind,
        request=request,
        ticket=ticket,
        title=channel_title if channel_title is not None else title,
    )
    return meldungen
