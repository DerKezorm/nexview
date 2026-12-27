"""Datenbank-Tabellen von Nexview."""

from __future__ import annotations

import enum
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    delete,
    event,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from .config import get_settings


def enum_column(enum_class: type[enum.Enum]) -> Enum:
    """Aufzaehlung als Text speichern - und beim Lesen zurueckverwandeln.

    Ohne das liefert SQLAlchemy beim Laden eine reine Zeichenkette. Vergleiche
    funktionieren dann zwar noch (die Klassen erben von ``str``), aber ``.value``
    schlaegt fehl - ein Fehler, der erst spaet auffaellt.
    """
    return Enum(
        enum_class,
        native_enum=False,
        values_callable=lambda members: [member.value for member in members],
        validate_strings=True,
    )


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class Role(str, enum.Enum):
    admin = "admin"
    # Darf Anfragen freigeben, ablehnen und abbrechen - sonst nichts.
    approver = "approver"
    user = "user"
    # Ein Kinderkonto: gehoert zu genau einem erwachsenen Konto
    # (``User.parent_id``) und ist ihm untergeordnet.
    #
    # Bewusst eine eigene Rolle und nicht bloss "hat ein Elternteil": Die Frage
    # "was ist dieses Konto" muss an einer Stelle beantwortbar sein - naemlich
    # dort, wo auch die Rechte haengen. Ein Kennzeichen neben der Rolle waere
    # eine zweite Wahrheit, und die erste vergessene Abfrage liesse ein Kind an
    # eine Erwachsenenfunktion.
    #
    # Kinderkonten entstehen und vergehen **ausschliesslich** ueber
    # ``/api/children``; weder eine Einladung noch der Media-Server-Import noch
    # ``update_user`` duerfen diese Rolle vergeben - sonst gaebe es ein Kind
    # ohne Elternteil.
    child = "child"


class MediaType(str, enum.Enum):
    movie = "movie"
    tv = "tv"


#: Die beiden 4K-Fassungen des ARR-Betriebs. Stehen hier und nicht nur in
#: ``services/fassungen``, weil die alten 4K-Haken an ``User`` und
#: ``AuthToken`` sie brauchen und das Modell keinen Dienst importiert.
#: ``tests/test_fassungen.py`` haelt beide Stellen gleich.
UHD_FILME = "radarr-uhd"
UHD_SERIEN = "sonarr-uhd"


class RequestStatus(str, enum.Enum):
    """Lebenslauf einer Anfrage.

    pending_approval -> approved -> searching -> downloaded
    Seitenwege: rejected (Admin lehnt ab), failed (Radarr/Sonarr-Fehler).
    """

    pending_approval = "pending_approval"
    approved = "approved"
    searching = "searching"
    downloaded = "downloaded"
    rejected = "rejected"
    failed = "failed"
    # Vom Anfragenden oder einem Entscheider abgebrochen - zaehlt nicht
    # mehr gegen das Kontingent.
    cancelled = "cancelled"
    # War fertig geladen, aber die Datei ist inzwischen aus der Bibliothek
    # verschwunden - aus Radarr/Sonarr entfernt und auch im Media-Server nicht
    # mehr zu finden. "downloaded" waere ab da eine falsche Behauptung, und der
    # Titel liesse sich nie wieder anfragen. Gesetzt vom Status-Abgleich.
    deleted = "deleted"
    # Zurueckgestellt: "Ja im Prinzip, nur nicht jetzt."
    #
    # Entsteht, wenn ein Konto beim Freigeben schon ueberzogen ist und der
    # Entscheider die Anfrage weder durchwinken noch ablehnen will.
    #
    # ⚠️ **Ausdruecklich kein aktiver Zustand.** Genau darin liegt der Sinn:
    # Eine wartende Anfrage reserviert den Titel fuer alle anderen mit
    # (``find_active``), und der Grund fuers Zurueckstellen liegt **an der
    # Person**, nicht am Titel. Jemand anders darf ihn also holen - dann ist er
    # da, und die zurueckgestellte Anfrage hat sich erledigt.
    #
    # Zaehlt aus demselben Grund weder gegen das Stueck-Kontingent
    # (``quota.COUNTED_STATUSES``) noch bekommt sie einen Speicher-Posten
    # zugerechnet (``storage.ZURECHENBAR``) - es liegt ja keine Datei.
    deferred = "deferred"


class WishState(str, enum.Enum):
    """Lebenslauf eines Kinderwunsches.

    open -> released (daraus wurde eine Anfrage des Elternteils)
         -> declined (das Elternteil hat nein gesagt)
         -> obsolete (jemand anders hat den Titel geholt, der Wunsch hat sich
            erledigt - ausdruecklich **kein** "abgelehnt", sonst laese das Kind
            eine Absage, wo in Wahrheit ein Erfolg steht)
    """

    open = "open"
    released = "released"
    declined = "declined"
    obsolete = "obsolete"


class QuotaPeriod(str, enum.Enum):
    day = "day"
    week = "week"
    month = "month"


class NotificationType(str, enum.Enum):
    download_complete = "download_complete"
    approved = "approved"
    rejected = "rejected"
    cancelled = "cancelled"
    request_pending = "request_pending"
    # Rueckmeldung zur Qualitaet - geht an die Entscheider.
    feedback = "feedback"
    feedback_poor = "feedback_poor"
    # Antwort des Administrators auf eine Rueckmeldung.
    feedback_reply = "feedback_reply"
    # --- Ticketcenter ------------------------------------------------------
    # Neues Ticket bzw. neue Nachricht des Benutzers - geht an die Admins.
    ticket_new = "ticket_new"
    # Antwort des Admins oder Zustandswechsel - geht an den Eigentuemer.
    ticket_reply = "ticket_reply"
    # --- Media-Server ------------------------------------------------------
    # Jemand hat sich zum ersten Mal ueber den Media-Server angemeldet und
    # dabei ein Konto bekommen - geht an die Admins. Ohne diesen Hinweis
    # taeten neue Konten das lautlos.
    user_imported = "user_imported"
    # Der hinterlegte persoenliche Zugang wird vom Media-Server nicht mehr
    # angenommen - geht an die betroffene Person, denn nur sie kann sich neu
    # anmelden. Ohne den Hinweis blieben Merkliste und Gesehen-Stand einfach
    # stehen, und niemand wuesste warum.
    mediaserver_reconnect = "mediaserver_reconnect"
    # --- Speicher ----------------------------------------------------------
    # Ein Administrator hat einen Titel in den Hausbestand uebernommen -
    # geht an denjenigen, dessen Kontingent dadurch frei wird. Ohne den
    # Hinweis saenke die Zahl grundlos, und niemand wuesste warum.
    storage_released = "storage_released"
    # Die Entscheidung "behalten, aber nicht mehr folgen" ist gefallen.
    storage_kept = "storage_kept"
    # Der Administrator hat einen abgegebenen Titel wirklich geloescht.
    # Bewusst getrennt von ``storage_released``: Dort bleibt die Datei liegen,
    # hier ist sie weg. Dieselbe Meldung fuer beides waere die eine
    # Verwechslung, die man bei einer Loeschung nicht haben darf.
    storage_deleted = "storage_deleted"
    # Jemand hat einen Titel abgegeben und wartet auf die Entscheidung.
    # Geht **nur an Administratoren** - Entscheider duerfen hier nicht
    # entscheiden (siehe ``routers/storage.in_den_hausbestand``), also waere
    # eine Meldung an sie nur eine Aufforderung zu etwas, das sie nicht duerfen.
    storage_release_requested = "storage_release_requested"
    # Eine bereits geladene Datei ist gewachsen - Radarr oder Sonarr haben ein
    # besseres Release nachgeschoben. Der belegte Platz steigt dadurch, **ohne
    # dass jemand etwas getan hat**. Ohne Hinweis faende der Betroffene eine
    # still gestiegene Zahl vor und suchte den Fehler bei sich.
    storage_grew = "storage_grew"
    # Ein Titel ist zum Loeschen vorgemerkt und verschwindet nach Ablauf der
    # Schonfrist. Geht an **alle mit Bezug zum Titel** - wer ihn angefragt,
    # bewertet, mit dem Herz markiert oder gesehen hat.
    #
    # ⚠️ Ausdruecklich nicht ueber "Sag mir Bescheid" (``TitleWatch``): Das ist
    # die Warteliste fuer Titel, die es **noch nicht gibt**, und bei Filmen
    # faellt die Zeile weg, sobald gemeldet wurde. Fuer einen vorhandenen Titel
    # steht dort praktisch nie jemand - die Nachricht ginge ins Leere.
    storage_scheduled = "storage_scheduled"
    # Die Vormerkung ist wieder weg - entweder hat der Administrator sie
    # zurueckgenommen, oder jemand hat den Titel in der Frist angesehen.
    storage_unscheduled = "storage_unscheduled"
    # Die eigene Anfrage wurde zurueckgestellt: nicht abgelehnt, nur vertagt.
    # Ohne Hinweis wechselte sie stillschweigend den Zustand, und das sieht wie
    # ein Fehler aus.
    request_deferred = "request_deferred"
    # --- Kinderkonten ------------------------------------------------------
    # Ein Kind wuenscht sich einen Titel - geht an sein Elternteil.
    #
    # Per Mail und Push nur auf Wunsch (``mail_child_wish``, ``push_child_wish``,
    # beide Standard aus): Die Glocke sieht nur, wer die App gerade offen hat.
    # Hier stand bis zum 12.09.2026, der Typ habe bewusst keinen Mail-Schalter;
    # das war laengst ueberholt. ⚠️ Eine Mail braucht **drei** Teile: Eintrag in
    # ``MAIL_SWITCH``, Vorlage in ``mail_templates`` und einen ``case`` in
    # ``mail_outbox._nachricht``. Fehlt einer, wird der Auftrag lautlos verworfen.
    child_wish = "child_wish"
    # --- "Sag mir Bescheid" -------------------------------------------------
    # Ein vorgemerkter **Film** ist da. Bewusst getrennt von
    # ``download_complete``: Das ist die Meldung an den, der ihn angefragt hat.
    # Hier wartet jemand, der nichts angefragt hat - ihm "deine Anfrage ist
    # fertig" zu schreiben, waere schlicht falsch.
    watch_ready = "watch_ready"
    # Zu einer vorgemerkten **Serie** sind neue Folgen dazugekommen. Immer
    # gebuendelt: Laedt ein Staffelpaket durch, ist das *eine* Meldung ueber
    # acht Folgen und nicht acht Meldungen.
    watch_episodes = "watch_episodes"
    # --- Instanz-Gesundheit -------------------------------------------------
    # Radarr/Sonarr melden ein eigenes Problem (Download-Client tot, Indexer
    # weg) - geht an die Administratoren. Der haeufigste stille Totalausfall:
    # Ohne diese Meldung haengen alle Anfragen auf "wird gesucht", und
    # niemand merkt es. Einmal je Problem, nicht je Durchgang - das Entprellen
    # macht ``services/instanz_gesundheit``.
    instanz_gesundheit = "instance_health"
    # Ein bewerteter Titel wurde in besserer Fassung nachgeladen.
    #
    # Radarr und Sonarr laden weiter, bis das Qualitaetsprofil erreicht ist.
    # Eine Bewertung galt aber der Datei, die damals dalag - danach steht ein
    # "war schlecht" an etwas, das es so nicht mehr gibt. Fuer den Betreiber
    # ist das die schlechteste Sorte Rueckmeldung: eine ueber einen Zustand,
    # den er nicht mehr nachpruefen kann.
    rating_outdated = "rating_outdated"
    # Ein zurueckgestellter Titel ist jetzt da - jemand anders hat ihn geholt.
    # Bewusst ein eigener Typ und nicht ``cancelled``: Der wuerde eine Mail
    # "Deine Anfrage wurde abgelehnt" ausloesen, und das waere das Gegenteil
    # der Wahrheit.
    request_fulfilled = "request_fulfilled"
    # --- Einladungen --------------------------------------------------------
    # Jemand hat seine Einladung eingeloest - geht an die Administratoren. Was
    # dabei nicht mehr ging (``AuthToken.invite_dropped``), steht in der
    # Einladungsliste; die Meldung sagt nur, dass es so etwas gibt.
    invitation_redeemed = "invitation_redeemed"
    # Eine Einladung haengt: Das Konto, das die Person beim Medienserver
    # verknuepfen wollte, gehoert schon zu einem Nexview-Konto. Eigener Typ, weil
    # ``invitation_redeemed`` in den Kanaelen "eingeloest" meldet, und das
    # stimmt hier gerade nicht.
    invitation_on_hold = "invitation_on_hold"
    # --- Downloads -----------------------------------------------------------
    # Ein Titel haengt immer wieder beim Import, oder die Automatik hat bei ihm
    # aufgegeben - geht an die Administratoren. Nicht fuer jeden einzelnen
    # haengenden Download: Die stehen im Dashboard und auf der Seite Downloads,
    # und eine Meldung je Sample waere genau der Laerm, den man wegklickt.
    download_stuck = "download_stuck"


class User(Base):
    __tablename__ = "users"
    # Ein Media-Server-Konto gehoert zu genau einem Nexview-Konto.
    #
    # Bewusst ein eindeutiger **Index** und kein ``UniqueConstraint``: SQLite
    # kann einer bestehenden Tabelle keine Constraints nachtragen, einen Index
    # dagegen schon. Auf einer aktualisierten Datenbank waere die Regel sonst
    # stillschweigend wirkungslos - und genau das faellt niemandem auf, weil
    # die Tests immer auf frischen Tabellen laufen.
    #
    # Der Index faengt nebenbei ab, dass jemand zweimal gleichzeitig auf
    # "Anmelden" drueckt: der zweite Versuch laeuft in einen IntegrityError und
    # verknuepft, statt ein zweites Konto anzulegen.
    __table_args__ = (
        Index(
            "ix_users_mediaserver_konto",
            "mediaserver_provider",
            "mediaserver_account_id",
            unique=True,
        ),
        Index("ix_users_parent", "parent_id"),
        # ⚠️ **"Nie zwei Betreiber" erzwingt die Datenbank selbst**, nicht der
        # Code. Auch wenn sich zwei Vorgaenge in derselben Tausendstelsekunde
        # beide den Haken geben wollen, kommt genau einer durch - der andere
        # laeuft in einen IntegrityError. Eine Pruefung im Code haette dieses
        # Fenster nicht schliessen koennen.
        #
        # **Teil-eindeutig** (``WHERE is_betreiber = 1``): Ein gewoehnlicher
        # eindeutiger Index liesse nur *einen* Nichtbetreiber zu, denn auch die
        # vielen Nullen waeren dann Doppelte.
        #
        # ⚠️ Und die Grenze, die man kennen muss: Das erzwingt "hoechstens
        # einer", **nicht** "mindestens einer". Eine Datenbank kann verlangen,
        # dass etwas nicht doppelt vorkommt; dass es ueberhaupt vorkommt, kann
        # sie nicht. Das ist hier auch richtig so - der Zustand "noch nicht
        # vergeben" ist ausdruecklich vorgesehen (frische Installation vor der
        # Einrichtung, oder ein Update ohne aktiven Administrator). Dass
        # jemand ihn traegt, halten ``betreiber.py`` und die Oberflaeche.
        Index(
            "ix_users_betreiber",
            "is_betreiber",
            unique=True,
            sqlite_where=text("is_betreiber = 1"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    # Immer klein geschrieben gespeichert - so ist die Eindeutigkeit unabhaengig
    # davon, wie jemand seine Adresse tippt. NULL nur bei Konten aus der Zeit
    # vor der Mailpflicht; die tragen sie beim naechsten Anmelden nach.
    email: Mapped[str | None] = mapped_column(String(255), unique=True, index=True)
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Woher die Adresse kommt, solange niemand sie in Nexview bestaetigt hat.
    # ``""``: vom Betreiber gesetzt, bei der Einrichtung, aus einer Einladung
    # oder per Link aus der Mail bestaetigt. ``"oidc"``: vom Anmelde-Anbieter
    # uebernommen (nie ueber die Mailadresse zuordnen).
    # ``"self"``: im Profil selbst eingetragen, noch nicht bestaetigt.
    #
    # ⚠️ **Nur mit ``""`` darf die Adresse ein Konto finden**
    # (``mediaserver_accounts.resolve``, gleiche Adresse heisst verknuepfen).
    # Sonst traegt jemand eine fremde Adresse beim Anbieter oder im Profil ein,
    # und die erste Medienserver-Anmeldung des Opfers landet in seinem Konto.
    # ``server_default``: Eine aeltere Fassung legt auf dieser Datenbank
    # weiter Konten an.
    email_origin: Mapped[str] = mapped_column(
        String(8), default="", server_default="", nullable=False
    )
    role: Mapped[Role] = mapped_column(enum_column(Role), default=Role.user, nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(120))
    language: Mapped[str] = mapped_column(String(5), default="de", nullable=False)
    # Helle oder dunkle Darstellung. Gehoert zum Konto, nicht zum Browser:
    # so findet jeder seine Einstellung auf jedem Geraet wieder.
    theme: Mapped[str] = mapped_column(String(5), default="dark", nullable=False)
    # Welche weiteren Fassungen auf Kacheln und Listenzeilen ein eigenes
    # Abzeichen bekommen, als Liste von Kennungen. NULL und ``[]`` heissen
    # keine: ab Werk zeigt eine Kachel nur den Zustand der Hauptfassung
    # (Issue #13). Vorher trug jede Kachel ein Abzeichen je
    # eingerichteter Fassung, auch "noch nicht angefragt" - bei vier Fassungen
    # drei Abzeichen auf jedem Poster. Titelseite und Detailfenster zeigen
    # weiter alle.
    #
    # ⚠️ **Nur als Ganzes zuweisen**, wie jede JSON-Spalte hier.
    card_versions: Mapped[list | None] = mapped_column(JSON)
    # Auch "noch nicht angefragt" zeigen? Ab Werk nur, was angefragt ist oder
    # vorliegt.
    card_versions_always: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0", nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # --- Der Betreiber -----------------------------------------------------
    # Wem die Installation gehoert. **Ein Haken am Konto, keine vierte Rolle.**
    #
    # ⚠️ **Er gibt kein einziges Recht dazu.** Der Betreiber darf nicht mehr
    # als jeder andere Administrator - keine automatische Freigabe, kein
    # Kontingent-Freifahrtschein, keine Macht ueber fremde Schluessel. Der
    # Haken sagt ausschliesslich, was **andere** mit ihm nicht tun duerfen:
    # deaktivieren, loeschen, herabstufen, umkonfigurieren, sein Passwort
    # setzen. Wer daraus eine Rolle macht, hat ihn missverstanden - dann
    # gehoerte er nach ``Role``, und dort steht er bewusst nicht.
    #
    # Der Grund, warum es ihn gibt: Bis 0.25 waren alle Administratoren
    # gleich. Wer einen zweiten ernannte, gab ihm damit die Macht, den ersten
    # hinauszuwerfen. Die einzige Bremse dagegen griff zu spaet - sie schuetzt
    # nur den *letzten* aktiven Administrator (``update_user``,
    # ``delete_user``). Solange noch ein zweiter da war, durfte jeder jeden.
    #
    # Weitergeben kann ihn **nur der Traeger selbst** (``uebergeben``), und er
    # kann ihn sich danach nicht zurueckholen. Sperrt der Traeger sich aus,
    # ist ``NEXVIEW_BETREIBER`` der Weg zurueck - siehe ``betreiber.py``.
    is_betreiber: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # Freigabe- und Kontingent-Regeln (vom Admin pro Benutzer einstellbar)
    # Auto-Freigabe je Medienart - wie die Kontingente, die schon lange
    # getrennt sind. Noetig, seit die Zielordner-Regel je Dienst gilt: Steht
    # sie bei Filmen auf "der Entscheider waehlt", kann es dort keine
    # Auto-Freigabe geben, bei Serien aber sehr wohl.
    #
    # ``None`` heisst "nicht eigens gesetzt" - dann gilt der alte gemeinsame
    # Haken darunter. Nur so behaelt ein bestehendes Konto sein Verhalten:
    # Eine neue Spalte bekaeme sonst ``false``, und alle bisher automatisch
    # freigegebenen Benutzer muessten ploetzlich warten, ohne dass es jemand
    # angeordnet haette.
    auto_approve_movies: Mapped[bool | None] = mapped_column(Boolean)
    auto_approve_series: Mapped[bool | None] = mapped_column(Boolean)
    # Der alte gemeinsame Haken - bleibt als Rueckfallwert stehen.
    auto_approve: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Die Grenzen am Konto - **dreiwertig**, siehe ``quota.UNBEGRENZT``:
    # NULL = es gilt der Standardwert des Hauses, -1 = ausdruecklich ohne
    # Grenze, 0 und groesser = genau diese Zahl (die 0 heisst "darf nichts").
    quota_movies_limit: Mapped[int | None] = mapped_column(Integer)
    quota_series_limit: Mapped[int | None] = mapped_column(Integer)
    # ⚠️ **Wird seit 0.20 nicht mehr gelesen.** Der Zeitraum gilt haus-weit und
    # steht in den Einstellungen (``AppSettings.quota_period``). Die Spalte
    # bleibt stehen, weil SQLite zum Loeschen die ganze Tabelle neu bauen
    # muesste - und solange sie niemanden stoert, ist der stille Rueckweg mehr
    # wert als die aufgeraeumte Spalte.
    quota_period: Mapped[QuotaPeriod] = mapped_column(
        enum_column(QuotaPeriod), default=QuotaPeriod.week, nullable=False
    )
    # Setzt der Admin das Kontingent zurueck, zaehlt ab diesem Zeitpunkt neu.
    # Die Anfragen selbst bleiben erhalten - nur der Verbrauch beginnt von vorn.
    quota_reset_at: Mapped[datetime | None] = mapped_column(DateTime)

    # Speicher-Kontingent in GB.
    #
    # ⚠️ **NULL heisst hier "Vorgabe des Hauses", nicht "unbegrenzt".** Das
    # weicht bewusst von den beiden Zeilen darueber ab, wo NULL = unbegrenzt
    # bedeutet - und genau deshalb muss die Oberflaeche es beschriften.
    # Unbegrenzt fuer einen einzelnen Nutzer ist die **0**.
    #
    # Der Grund fuer den Unterschied: Beim Speicher gibt es eine sinnvolle
    # Hausvorgabe ("jeder darf 300 GB"), bei Stueckzahlen nicht. Ohne diese
    # Bedeutung muesste der Admin die Zahl an jedem Konto einzeln eintragen -
    # und wer sie vergisst, haette einen unbegrenzten Nutzer.
    storage_limit_gb: Mapped[int | None] = mapped_column(Integer)
    # Bis zu welcher Nexview-Fassung dieser Administrator den "Alles, was
    # neu ist"-Hinweis quittiert hat. NULL = noch nie - der Balken erscheint
    # dann, und nach jedem Update wieder, bis er erneut quittiert wird.
    changelog_gesehen: Mapped[str | None] = mapped_column(String(20))
    # Welche Fassung der Hausordnung dieses Konto quittiert hat. NULL = noch
    # nie - dann traegt der Knopf unten rechts einen Punkt. Ist die Zahl
    # kleiner als ``Hausordnung.fassung``, gibt es eine neue Fassung zu lesen.
    #
    # Dasselbe Muster wie ``changelog_gesehen`` daneben, und aus demselben
    # Grund keine eigene Tabelle: Es gibt genau eine Hausordnung und je Konto
    # genau einen Stand.
    hausordnung_gelesen: Mapped[int | None] = mapped_column(Integer)
    # Wann entschieden wurde. Steht in der Nutzerverwaltung und in der
    # Uebersicht - der Betreiber soll sehen, wen er noch erinnern muss.
    hausordnung_gelesen_am: Mapped[datetime | None] = mapped_column(DateTime)
    # Wie entschieden wurde: ``True`` akzeptiert, ``False`` abgelehnt,
    # ``None`` noch gar nicht.
    #
    # ⚠️ **Ablehnen hat ausdruecklich keine technische Folge.** Wer ablehnt,
    # darf weiter anfragen; der Betreiber sieht es und entscheidet selbst, ob
    # er nachfragt oder das Konto stilllegt. Ein Automatismus haette hier den
    # falschen Preis: Ein versehentlicher Klick sperrte jemanden aus, und
    # gemerkt haette es niemand.
    hausordnung_akzeptiert: Mapped[bool | None] = mapped_column(Boolean)

    # Erlaubte Qualitaetsprofile als Komma-Liste von Radarr-/Sonarr-Kennungen.
    # Leer bedeutet: keine Einschraenkung.
    blocked_movie_profiles: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    blocked_series_profiles: Mapped[str] = mapped_column(String(255), default="", nullable=False)

    # --- 4K ---------------------------------------------------------------
    # Die Rechte je Fassung stehen seit dem Fassungsmodell in ``fassung_rechte``
    # (``FassungRecht``); die drei alten Haken sind Sichten darauf, siehe
    # ``can_request_uhd_movies`` weiter unten.
    #
    # Eigene Sperrlisten, weil die Profil-Kennungen der beiden Instanzen
    # kollidieren: Profil 1 in der 1080p-Instanz ist ein voellig anderes als
    # Profil 1 in der 4K-Instanz.
    blocked_movie_uhd_profiles: Mapped[str] = mapped_column(
        String(255), default="", nullable=False
    )
    blocked_series_uhd_profiles: Mapped[str] = mapped_column(
        String(255), default="", nullable=False
    )

    avatar_path: Mapped[str | None] = mapped_column(String(255))

    # --- Verknuepfung mit dem Media-Server ---------------------------------
    # Wer sein Konto verbunden hat, meldet sich wahlweise damit oder weiter
    # mit Passwort an - es bleibt dasselbe Nexview-Konto.
    #
    # Bewusst **nicht** ``plex_...`` benannt: Jellyfin und Emby benutzen
    # dieselben Spalten.
    #
    # ⚠️ Hier stand bis 0.18.0: "Anbieter sind Alternativen, keine parallelen
    # Identitaeten - eine Person hat genau eine davon, deshalb reicht ein Satz
    # Spalten statt einer eigenen Tabelle." Das war die Annahme, und sie ist
    # gefallen. Wer im Parallelbetrieb Jellyfin verband, waehrend sein Konto an
    # Plex hing, ueberschrieb damit die Plex-Verknuepfung - Kontoname, Adresse
    # und persoenliches Token weg, ohne Nachfrage.
    #
    # Alle Verknuepfungen stehen deshalb in ``user_media_server_accounts``.
    # Diese Spalten fuehren die **zuletzt** verknuepfte davon und bleiben, weil
    # vieles nur eine braucht: die Anzeige im Profil, die Anmeldung, der
    # Abgleich beim Wiedererkennen. Geschrieben werden sie ausschliesslich von
    # ``mediaserver_accounts.link`` - wer sie von Hand setzt, laesst Tabelle und
    # Spalten auseinanderlaufen.
    #
    # Verglichen wird immer die Kennung, nie Name oder Adresse - beide kann man
    # beim Anbieter jederzeit aendern.
    mediaserver_provider: Mapped[str | None] = mapped_column(String(20))
    mediaserver_account_id: Mapped[str | None] = mapped_column(String(64))
    mediaserver_username: Mapped[str | None] = mapped_column(String(120))
    mediaserver_email: Mapped[str | None] = mapped_column(String(255))
    mediaserver_thumb: Mapped[str | None] = mapped_column(String(500))
    mediaserver_linked_at: Mapped[datetime | None] = mapped_column(DateTime)

    # --- Merkliste ---------------------------------------------------------
    # Das persoenliche Token beim Anbieter - **verschluesselt**, wie jedes
    # andere Geheimnis auch.
    #
    # Es ist die einzige Stelle, an der Nexview dauerhaft ein fremdes
    # Anbieter-Token haelt. Bei der Anmeldung und beim Verknuepfen wird das
    # Token bewusst weggeworfen; hier geht das nicht, denn eine Merkliste
    # laesst sich ausschliesslich mit dem Token ihres Eigentuemers lesen - der
    # Zugang des Administrators sieht sie nicht. Entsteht nur, wenn jemand den
    # Haken setzt.
    #
    # Geloescht wird es beim Trennen des Media-Server-Kontos und mit dem
    # Konto selbst.
    watchlist_token: Mapped[str | None] = mapped_column(Text)
    watchlist_connected_at: Mapped[datetime | None] = mapped_column(DateTime)
    # Wann der Anbieter das Token zuletzt abgelehnt hat (401).
    #
    # **Warum eine eigene Spalte und nicht einfach das Token loeschen:**
    # Geloescht saehe der Zustand aus wie "nie verbunden", und die Oberflaeche
    # koennte nicht zwischen "muss sich neu anmelden" und "will die Merkliste
    # gar nicht" unterscheiden. Nur wer schon einmal verbunden war, soll den
    # roten Hinweis sehen.
    #
    # Und **nicht** aus der ungelesenen Benachrichtigung abgeleitet: Der
    # Hinweis verschwaende, sobald jemand die Glocke leert - ohne dass das
    # Problem behoben waere.
    watchlist_token_invalid_at: Mapped[datetime | None] = mapped_column(DateTime)

    # --- Benachrichtigungen per Mail --------------------------------------
    # Bewusst alle auf "aus": ungefragt Mails zu verschicken ist der sicherste
    # Weg, jemandem die Anwendung zu verleiden. Die Glocke in der App ist davon
    # unberuehrt und bleibt immer an.
    mail_download_complete: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    # Nur fuer Admins und Entscheider von Belang - alle anderen sehen den
    # Schalter gar nicht erst.
    mail_request_pending: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    mail_request_decided: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    mail_feedback: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Tickets: neue Anliegen (fuer Admins) und Antworten darauf (fuer den
    # Eigentuemer) haengen bewusst am selben Schalter - vier Schalter sind
    # ueberschaubar, sechs waeren eine Zumutung.
    mail_ticket: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Vorgemerkte Titel ("Sag mir Bescheid"). Film und Serie an einem
    # Schalter: Wer sich etwas vormerkt, will davon hoeren - die Unterscheidung
    # zwischen "ist da" und "neue Folgen" ist keine, die jemand getrennt
    # abbestellen moechte.
    mail_watch: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Neues Konto ueber den Media-Server - nur fuer Admins von Belang.
    mail_user_imported: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Der eigene Media-Server-Zugang ist abgelaufen und braucht eine neue
    # Anmeldung - nur fuer verknuepfte Konten von Belang.
    # Ein Schalter fuer das ganze Speicher-Thema: abgegeben, entschieden,
    # gewachsen. Getrennte Haken waeren drei Zeilen fuer einen Vorgang - und
    # wer das eine wissen will, will auch das andere.
    mail_storage: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    mail_mediaserver_reconnect: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    # Wuenscht sich ein Kind etwas, wartet die Entscheidung auf das Elternteil.
    # Die Glocke sieht es nur, wer die App gerade offen hat - deshalb dieser
    # Schalter. Standard aus, wie alle Mail-Schalter.
    mail_child_wish: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # --- Benachrichtigungen per Web Push -----------------------------------
    # Dieselben Haken wie bei der Mail, ein zweites Mal: *Wobei* gemeldet wird,
    # gehoert dem Konto und gilt damit auf allen Geraeten gleich. *Ob* ein
    # Geraet ueberhaupt Meldungen bekommt, entscheidet der Browser dort, und
    # das steht als Zeile in ``channel_targets`` (``ChannelKind.webpush``).
    #
    # ⚠️ **Auch hier alles auf "aus", mit einer Ausnahme:** Meldet jemand sein
    # erstes Geraet an und hat noch keinen Haken, setzt ``webpush.vorbelegen``
    # alle. Sonst erlaubt jemand Meldungen, und es kommt nie eine - und der
    # Fehler wird bei Nexview gesucht, nicht bei den Haken.
    #
    # Kein Gegenstueck zu ``mail_cleanup``: Der Monatsbericht ist eine Tabelle
    # in einer Mail, keine Meldung fuer den Sperrbildschirm.
    push_download_complete: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    push_request_pending: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    push_request_decided: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    push_feedback: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    push_ticket: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    push_watch: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    push_user_imported: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    push_mediaserver_reconnect: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    push_storage: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    push_child_wish: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # Der monatliche Aufraeum-Bericht am 1.: Was liegt herum und belegt Platz?
    #
    # ⚠️ **Anders als alle anderen Mail-Schalter kein Ereignis, sondern ein
    # Termin.** Deshalb ist er auch fuer sich zu haben: Wer keine
    # Einzelmeldungen will, moechte vielleicht trotzdem einmal im Monat
    # aufraeumen - und umgekehrt.
    #
    # Der Administrator bekommt die ganze Bibliothek samt Hausbestand, alle
    # anderen nur, was ihnen zugerechnet ist.
    mail_cleanup: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Wann der Bericht zuletzt hinausging.
    #
    # ⚠️ **Ohne diesen Stempel schickt ein Container, der am 1. fuenfmal neu
    # startet, fuenf Berichte.** Das ist der klassische Fehler bei genau dieser
    # Sorte Funktion, und er faellt erst beim Empfaenger auf. Verglichen wird
    # der **Monat**, nicht der Tag: Stand der Server am 1. still, geht der
    # Bericht am 2. hinaus - spaeter ist besser als gar nicht.
    cleanup_mail_at: Mapped[datetime | None] = mapped_column(DateTime)

    # --- Vorbelegung der Filterleiste beim Entdecken ----------------------
    # NULL heisst "nichts Eigenes eingestellt", dann gilt die Vorgabe des
    # Admins.
    #
    # Eine Vorbelegung der *Originalsprache* gab es hier kurzzeitig auch. Sie
    # ist wieder entfallen: als Dauereinstellung war sie eine Falle. "Deutsch"
    # bedeutet "auf Deutsch gedreht", und solche Titel sind so selten, dass die
    # Entdecken-Seite praktisch leer blieb - gemessen 23 Titel gegen 0. Die
    # Filterleiste bietet den Filter weiterhin an; dort sieht man ihn und hat
    # ihn gerade selbst gesetzt.
    discover_region: Mapped[str | None] = mapped_column(String(2))

    # --- Altersbeschraenkung ----------------------------------------------
    # Das Alter des Benutzers in Jahren. NULL heisst "nicht altersbeschraenkt"
    # und ist der Normalfall - erwachsene Mitbenutzer bekommen hier nie etwas
    # eingetragen.
    #
    # Gezeigt wird, was hoechstens ab diesem Alter freigegeben ist: bei 12 also
    # FSK 0, 6 und 12; alles darueber verschwindet vollstaendig. Ein freies
    # Alter statt einer Auswahl der FSK-Stufen, weil "wie alt ist das Kind" die
    # Frage ist, die der Admin beantworten kann - ein 14-Jaehriger sieht damit
    # bis FSK 12 und nicht bis 16.
    #
    # ⚠️ **Nur ein Elternteil setzt das, und nur an seinem Kind.** Das Feld
    # steht in ``ChildCreate``/``ChildUpdate`` - in ``UserUpdate`` und
    # ``ProfileUpdate`` steht es **nicht**. Ein Administrator kann an einem
    # gewoehnlichen Konto also gar kein Alter eintragen; wer ein volles Konto
    # hat, gilt als erwachsen.
    #
    # Dass es nicht in ``ProfileUpdate`` steht, ist der eigentliche Riegel:
    # haette es dort Platz, koennte der Beschraenkte die Sperre mit einem
    # einzigen Aufruf von PATCH /api/auth/me selbst aufheben.
    #
    # Bis 0.16 gab es eine Altersbeschraenkung je Benutzerkonto, und dieser
    # Kommentar beschrieb sie ("stehen ausschliesslich in ``UserUpdate``").
    # Sie ist mit den Kinderkonten weggefallen; die Spalte blieb, weil ein
    # Kinderkonto selbst eine ``User``-Zeile ist.
    age: Mapped[int | None] = mapped_column(Integer)

    # Was mit Titeln geschieht, die nirgends eingestuft sind. Standard ist
    # verbergen - "kein Nachweis, kein Zutritt". Abschaltbar, weil neue Titel
    # meist noch keine Einstufung haben: gemessen schrumpfte die
    # Entdecken-Seite dadurch von 20 auf 2 Eintraege. Wirkt nur zusammen mit
    # einer gesetzten Altersbeschraenkung.
    #
    # ⚠️ **Steht in keinem Schema.** Gesetzt wird es genau einmal, fest auf
    # ``True``, wenn ein Kinderkonto entsteht (``children.anlegen``) - danach
    # aendert es niemand mehr. Nicht zu verwechseln mit
    # ``AppSettings.hide_unrated`` (haus-weit) und dem gleichnamigen
    # Abfrageparameter der Entdecken-Seite; das sind drei verschiedene Dinge
    # mit demselben Namen.
    hide_unrated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # Nach welchem Land geurteilt wird. NULL = die Vorgabe des Admins.
    #
    # Bewusst getrennt von ``discover_region``: die darf der Benutzer selbst
    # aendern. Wer die Sperre an ihr messen wuerde, muesste nur sein Land auf
    # eines umstellen, in dem der Titel nicht eingestuft ist - und waere
    # vorbei. Pro Benutzer und nicht global, weil ein geteilter Zugang
    # (Plex-Runde) durchaus ueber Laender verteilt sein kann.
    rating_region: Mapped[str | None] = mapped_column(String(2))

    # --- Kinderkonten -------------------------------------------------------
    # Darf dieses Konto Kinderkonten anlegen?
    #
    # Standard **aus**: Ein Kinderkonto ist ein echtes Konto auf dieser
    # Installation, und wer welche anlegen darf, entscheidet der Betreiber -
    # nicht jeder Mitbenutzer fuer sich. Administratoren duerfen es immer, wie
    # ueberall sonst auch (sie koennten sich den Haken ohnehin selbst setzen).
    can_manage_children: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )

    # Darf dieses **Kind** Trailer ansehen?
    #
    # Standard **an** - der Trailer ist das, woran ein Kind erkennt, ob es den
    # Film ueberhaupt will; ein Poster sagt ihm wenig. Abschaltbar, weil das
    # Video bei YouTube liegt: Wer eingebettete Videos grundsaetzlich nicht
    # will, dreht es hier ab, und der Knopf verschwindet vollstaendig.
    child_trailers: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # Welche Rubriken dieses **Kind** zu sehen bekommt - Komma-Liste der
    # Schluessel aus ``services/children.RUBRIKEN``.
    #
    # Leer heisst "alle Rubriken". Das ist die Vorgabe fuer Konten, die vor
    # dieser Einstellung entstanden sind; ueber die Oberflaeche laesst sich
    # nicht alles abwaehlen, denn ein Kind ohne Rubrik saehe gar nichts.
    child_genres: Mapped[str] = mapped_column(String(255), default="", nullable=False)

    # Zu welchem erwachsenen Konto dieses Kind gehoert. NULL bei allen anderen.
    #
    # ⚠️ **Ohne ``ON DELETE CASCADE``, und das ist Absicht.** Die Spalte wird
    # auf bestehenden Datenbanken per ``ALTER TABLE ADD COLUMN`` nachgetragen,
    # und SQLite kann einer vorhandenen Tabelle keine Fremdschluessel-Regel
    # nachreichen. Eine Kaskade waere also auf jeder *aktualisierten*
    # Installation stillschweigend wirkungslos - und keiner der Tests koennte
    # es merken, weil die immer auf frischen Tabellen laufen. Kinder werden
    # deshalb ausdruecklich im Dienst geloescht (``services/children.py``),
    # genau wie ``tickets.loeschen`` seine Benachrichtigungen loescht.
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    password_changed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    #: Ab wann Sitzungen dieses Kontos gelten - unabhaengig vom Passwort.
    #:
    #: ⚠️ **Eigenes Feld, weil ``password_changed_at`` sonst luegen wuerde.**
    #: Gebraucht wird es beim Wiederherstellen: Danach darf niemand mehr
    #: angemeldet sein. Dafuer einfach den Passwort-Zeitpunkt hochzusetzen
    #: waere bequem, wuerde aber behaupten, jemand haette sein Passwort
    #: geaendert - und irgendwann verlaesst sich etwas darauf.
    #:
    #: ``NULL`` heisst: keine zusaetzliche Grenze.
    sessions_valid_from: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime)

    def blocked_profiles(self, media_type: MediaType, stufe: str = "standard") -> list[int]:
        """Gesperrte Profil-Kennungen; leere Liste = nichts gesperrt.

        Bewusst als Sperrliste: so bedeutet jeder Haken genau eine Sperre.
        Als Erlaubnisliste haette der erste Haken alle anderen Profile auf
        einen Schlag verboten - ein ueberraschender Nebeneffekt.

        Je Instanz getrennt (``stufe`` ist die der ARR-Instanz, ``standard``
        oder ``uhd``), weil die Kennungen der beiden Instanzen kollidieren.
        Bestandswerte gehoeren zur Standard-Instanz - genau richtig, sie wurden
        ja fuer die einzige bisher vorhandene Instanz vergeben. Sperrlisten
        sind ARR-Sache (Bauplan NEX-Modus, Tabelle 2.2).
        """
        if stufe == "uhd":
            raw = (
                self.blocked_movie_uhd_profiles
                if media_type == MediaType.movie
                else self.blocked_series_uhd_profiles
            )
        else:
            raw = (
                self.blocked_movie_profiles
                if media_type == MediaType.movie
                else self.blocked_series_profiles
            )
        return [int(part) for part in raw.split(",") if part.strip().isdigit()]

    def fassung_recht(self, kennung: str) -> FassungRecht | None:
        """Das Recht dieses Kontos an einer nicht offenen Fassung, falls es eins gibt."""
        for recht in self.fassung_rechte:
            if recht.fassung_kennung == kennung:
                return recht
        return None

    def fassung_recht_setzen(
        self, kennung: str, *, anfragen: bool | None = None, auto_freigabe: bool | None = None
    ) -> None:
        """Ein Recht an einer Fassung setzen - ``None`` laesst es, wie es ist.

        Der Weg fuer den Kontodialog (``PATCH /api/users/{id}``). Der Schutz
        des Betreiber-Kontos sitzt dort, nicht hier
        (``tests/test_betreiber_waechter.py``).
        """
        if anfragen is not None:
            self._recht_setzen(kennung, "anfragen", anfragen)
        if auto_freigabe is not None:
            self._recht_setzen(kennung, "auto_freigabe", auto_freigabe)

    def _recht_setzen(self, kennung: str, feld: str, wert: bool) -> None:
        recht = self.fassung_recht(kennung)
        if recht is None:
            if not wert:
                # Keine Zeile heisst "kein Recht"; eine Zeile voller Nein
                # waere dieselbe Aussage mit mehr Pflege.
                return
            recht = FassungRecht(fassung_kennung=kennung, anfragen=False, auto_freigabe=False)
            self.fassung_rechte.append(recht)
        setattr(recht, feld, bool(wert))
        if not recht.anfragen and not recht.auto_freigabe:
            self.fassung_rechte.remove(recht)

    # --- Die alten 4K-Haken als Sicht auf die Rechte je Fassung ----------
    #
    # ⚠️ **Keine Spalten mehr, sondern Sichten.** Bis zum Fassungsmodell
    # standen hier drei Spalten; die Wanderung ``_fassungen_einfuehren`` hat
    # sie nach ``fassung_rechte`` getragen und entfernt. Oberflaeche,
    # Kontodialog und Einladungen sprechen bis zum Umbau der Oberflaeche noch
    # die alten Namen - diese Sichten uebersetzen, ohne eine zweite Wahrheit
    # zu fuehren. ``auto_approve_uhd`` war **ein** Haken fuer beide
    # Medienarten und schreibt deshalb beide Fassungen.

    @property
    def can_request_uhd_movies(self) -> bool:
        recht = self.fassung_recht(UHD_FILME)
        return recht is not None and recht.anfragen

    @can_request_uhd_movies.setter
    def can_request_uhd_movies(self, wert: bool) -> None:
        self._recht_setzen(UHD_FILME, "anfragen", wert)

    @property
    def can_request_uhd_series(self) -> bool:
        recht = self.fassung_recht(UHD_SERIEN)
        return recht is not None and recht.anfragen

    @can_request_uhd_series.setter
    def can_request_uhd_series(self, wert: bool) -> None:
        self._recht_setzen(UHD_SERIEN, "anfragen", wert)

    @property
    def auto_approve_uhd(self) -> bool:
        return any(
            recht.auto_freigabe
            for recht in self.fassung_rechte
            if recht.fassung_kennung in (UHD_FILME, UHD_SERIEN)
        )

    @auto_approve_uhd.setter
    def auto_approve_uhd(self, wert: bool) -> None:
        for kennung in (UHD_FILME, UHD_SERIEN):
            self._recht_setzen(kennung, "auto_freigabe", wert)

    def auto_approve_offen(self, media_type: MediaType) -> bool:
        """Die Haken am Konto, die fuer offene Fassungen gelten (bisher: Standard)."""
        eigen = (
            self.auto_approve_movies
            if media_type == MediaType.movie
            else self.auto_approve_series
        )
        return self.auto_approve if eigen is None else eigen

    def auto_approve_for(self, media_type: MediaType) -> bool:
        """Gilt eine Anfrage auf eine offene Fassung sofort als freigegeben?

        Wer selbst freigeben darf, gibt sich nicht erst selbst frei - sonst
        waere die Trennung eine Zwischenstufe ohne Entscheider. Fuer Fassungen,
        die nicht offen sind, gilt das Recht je Fassung
        (``services/fassungen.auto_freigabe``).
        """
        if self.can_approve:
            return True
        return self.auto_approve_offen(media_type)

    #: Rechte an Fassungen, die nicht offen fuer alle sind.
    #:
    #: ⚠️ **Erst beim Lesen geladen, nicht mit jedem Konto.** Das Konto wird bei
    #: jeder Anfrage fuer die Anmeldung geholt; mitgeladen kostete das jede
    #: Adresse eine Abfrage mehr (``test_abfragezahl`` schlug an der Kachel an).
    #: Wer viele Konten mit ihren Rechten ausgibt, laedt sie per
    #: ``selectinload`` mit - siehe die Benutzerliste.
    fassung_rechte: Mapped[list[FassungRecht]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )

    requests: Mapped[list[MediaRequest]] = relationship(
        back_populates="user",
        foreign_keys="MediaRequest.user_id",
        cascade="all, delete-orphan",
    )
    mediaserver_accounts: Mapped[list[UserMediaServerAccount]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        # Wird fast immer mitgebraucht, sobald ein Benutzer geladen wird -
        # einzeln nachzuladen ergaebe eine Abfrage je Benutzer in jeder Liste.
        lazy="selectin",
    )
    oidc_links: Mapped[list[OidcLink]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        # Wie bei den Medienserver-Konten: Das Profil und die Anmeldewege
        # brauchen die Liste ohnehin, sobald der Benutzer geladen ist.
        lazy="selectin",
    )

    notifications: Mapped[list[Notification]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )

    @property
    def is_admin(self) -> bool:
        return self.role == Role.admin

    @property
    def is_child(self) -> bool:
        """Ein Kinderkonto - untergeordnet, ohne eigene Mailadresse."""
        return self.role == Role.child

    @property
    def can_approve(self) -> bool:
        """Darf ueber fremde Anfragen entscheiden."""
        return self.role in (Role.admin, Role.approver)

    @property
    def effective_auto_approve(self) -> bool:
        """Gilt die Anfrage sofort als freigegeben?

        Wer selbst freigeben darf - Administratoren und Entscheider -, gibt
        sich nicht erst selbst frei. Das waere eine sinnlose Zwischenstufe, und
        der Haken laesst sich fuer sie deshalb gar nicht abschalten.
        """
        return self.can_approve or self.auto_approve

    @property
    def effective_auto_approve_movies(self) -> bool:
        return self.auto_approve_for(MediaType.movie)

    @property
    def effective_auto_approve_series(self) -> bool:
        return self.auto_approve_for(MediaType.tv)

    @property
    def effective_auto_approve_uhd(self) -> bool:
        """Dasselbe fuer 4K-Anfragen.

        ``effective_auto_approve`` bleibt bewusst unveraendert und meint weiter
        die Standard-Stufe: es steckt in der Benutzerliste und im Kontingent,
        eine Bedeutungsaenderung dort waere eine stille Verhaltensaenderung.
        """
        if self.can_approve:
            return True
        recht = self.fassung_recht(UHD_FILME)
        return recht is not None and recht.auto_freigabe

    @property
    def avatar_url(self) -> str | None:
        """Adresse des Profilbilds fuer die Oberflaeche.

        Mit dem Unterpfad vorneweg, falls einer gesetzt ist: Die Adresse geht
        als fertiger ``<img src>`` an den Browser, und der fragt sonst an der
        Wurzel der Domain - dort, wohin der Reverse Proxy gar nicht zeigt.
        """
        if not self.avatar_path:
            return None
        return f"{get_settings().url_base}/api/users/avatar/{self.avatar_path}"

    @property
    def mediaserver_linked(self) -> bool:
        return bool(self.mediaserver_provider and self.mediaserver_account_id)

    @property
    def watchlist_connected(self) -> bool:
        """Liegt ueberhaupt ein persoenliches Token vor?

        Nach aussen gibt es nur diese Ja/Nein-Auskunft - das Token selbst
        verlaesst den Server nie.

        ⚠️ Ueber **alle** Verknuepfungen, nicht ueber die Spalte. Die fuehrt nur
        die zuletzt hinzugekommene; wer Plex und Jellyfin hat, haette damit
        gemeldet bekommen, was zufaellig zuletzt verbunden wurde.
        """
        return any(zeile.token for zeile in self.mediaserver_accounts)

    @property
    def watchlist_token_invalid(self) -> bool:
        """Hat ein Anbieter das persoenliche Token abgelehnt?

        Nur wahr, wenn es ueberhaupt eines gibt: Wer nie verbunden war, soll
        keinen Hinweis auf ein abgelaufenes Token bekommen.

        ⚠️ **Hier hing der rote Balken fest.** Vorher stand die Antwort in der
        Spalte ``watchlist_token_invalid_at``. Der stuendliche Abgleich setzte
        sie, wenn *irgendein* Anbieter das Token ablehnte - aufgeraeumt wurde
        beim erneuten Anmelden aber nur die Zeile des betroffenen Anbieters.
        Die Spalte blieb stehen, und mit ihr der Balken: "Dein Zugang ist
        abgelaufen", obwohl beide Verknuepfungen in Ordnung waren. Genau so
        gemeldet.
        """
        return any(
            zeile.token and zeile.token_invalid_at is not None
            for zeile in self.mediaserver_accounts
        )

    @property
    def has_password(self) -> bool:
        """Kann sich dieses Konto auch mit Passwort anmelden?

        Wer ueber den Media-Server angelegt wurde, hat zunaechst keines. Ohne
        diese Auskunft wuerde das Profil ihm anbieten, die Verknuepfung zu
        loesen - und er kaeme nicht mehr herein.
        """
        # Der Import steht hier, weil ``security`` seinerseits die Modelle
        # nicht braucht - oben waere es ein Ringschluss.
        from .security import has_usable_password

        return has_usable_password(self.password_hash)


class TokenPurpose(str, enum.Enum):
    """Wofuer ein Einmal-Link gilt."""

    invitation = "invitation"
    email_verification = "email_verification"
    password_reset = "password_reset"
    # Ein angefangener Anmeldevorgang beim Media-Server. Kein Link zum
    # Anklicken, sondern der Merkzettel dazu: Der Browser bekommt nur diese
    # Kennung und schickt sie beim Nachfragen zurueck. Die PIN von Plex bleibt
    # dadurch im Backend - sonst koennte jemand, der sie mitliest, eine fremde
    # Anmeldung zu Ende fuehren.
    mediaserver_login = "mediaserver_login"


class ApiKey(Base):
    """Ein persoenlicher Zugriffs-Schluessel fuer die HTTP-Schnittstelle.

    ⚠️ **Der Schluessel gehoert einem Konto und erbt dessen Rechte** - nicht
    mehr, nicht weniger. Das ist die wichtigste Entscheidung an dieser Tabelle,
    und sie ist bewusst anders als bei Seerr: Dort gibt es **einen** globalen
    Schluessel, der fest am Eigentuemerkonto haengt. Wer ihn hat, handelt als
    Eigentuemer - jede Anfrage darueber ist damit automatisch genehmigt, auch
    wenn man eigentlich ein eingeschraenktes Dienstkonto wollte. Das ist dort
    seit Jahren als Mangel offen (Overseerr-Issue #4070).

    Hier erbt der Schluessel die Rechte seines Besitzers, und damit greifen
    Rolle, Kontingent, Freigabe und Sperrliste ohne Zutun. Es entsteht keine
    zweite Rechtewelt, die man bei jeder neuen Funktion mitpflegen muesste.
    Wer ein Dienstkonto mit wenig Rechten braucht, legt einen **Benutzer** dafuer
    an und gibt dem einen Schluessel.

    ⚠️ **Gespeichert wird nur die Pruefsumme.** Der Klartext wird genau einmal
    gezeigt und ist danach fort - wie beim Passwort eines Sicherungs-Archivs.

    Warum SHA-256 und nicht bcrypt, obwohl es sonst ueberall bcrypt ist: Ein
    Passwort ist kurz und von Menschen gewaehlt, deshalb muss das Pruefen
    absichtlich langsam sein. Ein Schluessel ist 40 Zeichen Zufall - da gibt es
    nichts zu erraten, und langsam waere hier nur langsam: Die Pruefung laeuft
    bei **jeder** Anfrage.
    """

    __tablename__ = "api_keys"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: Wofuer der Schluessel da ist - "Homepage-Kachel", "Sicherungs-Skript".
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    #: Die ersten Zeichen im Klartext, damit man ihn in der Liste wiedererkennt.
    #: Verraet nichts: Der Rest ist der Schluessel.
    vorschau: Mapped[str] = mapped_column(String(16), nullable=False, default="")

    #: ⚠️ Die einzige Abstufung - und mit Absicht die einzige.
    #:
    #: Sie deckt den Fall ab, um den es wirklich geht: Dashboards und
    #: Ueberwachung, die nur zusehen sollen. Feiner abzustufen ("darf anfragen,
    #: aber keine Einstellungen lesen") waere genau die zweite Rechtewelt, die
    #: oben vermieden wird.
    #:
    #: Durchgesetzt wird sie an der HTTP-Methode: Alles ausser GET und HEAD
    #: wird abgelehnt. Das ist bei Nexview zulaessig, weil **kein einziger** der
    #: 89 GET-Pfade etwas veraendert - nachgemessen, nicht angenommen.
    nur_lesen: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    #: ``None`` = gilt bis zum Widerruf.
    expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    #: Damit ein Schluessel, den seit Monaten niemand benutzt, sichtbar tot ist.
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime)

    user: Mapped[User] = relationship("User")


class AppKopplung(Base):
    """Eine vorbereitete Kopplung fuer die iPhone-App: der QR-Code im Profil.

    Ein angemeldeter Mensch legt sie im Browser an, Kennung und Geheimnis reisen
    im QR-Code zur App, und die App holt damit **einmal** ihren Schluessel ab
    (``services/app_kopplung.py``). Vorbild ist nexcrates Kopplung (S1).

    ⚠️ **Der Schluessel entsteht erst beim Abholen.** Ein Code, den niemand
    scannt, hinterlaesst nichts - keinen Schluessel, der irgendwo herumliegt.
    Gespeichert wird nur die Pruefsumme des Geheimnisses, wie bei ``ApiKey``.

    ``user_id`` ist das Konto, dem der Schluessel gehoeren wird; ``angelegt_von``
    das, das den Code erzeugt hat. Bei Erwachsenen ist das dasselbe, beim
    Kinderkonto ist es das Elternteil.
    """

    __tablename__ = "app_kopplungen"

    kennung: Mapped[str] = mapped_column(String(32), primary_key=True)
    geheimnis_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    angelegt_von: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: ``bereit`` bis zum Abholen, dann ``abgeholt``.
    stand: Mapped[str] = mapped_column(String(16), nullable=False, default="bereit")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    #: Nach dem Abholen: welcher Schluessel daraus wurde.
    api_key_id: Mapped[int | None] = mapped_column(
        ForeignKey("api_keys.id", ondelete="SET NULL")
    )


class GeraeteCode(Base):
    """Ein Fernseher, der gekoppelt werden will: der Code auf dem Bildschirm.

    Umgekehrt zur ``AppKopplung``: Dort zeigt der Browser den QR-Code und die
    App scannt ihn. Ein Apple TV kann nicht scannen, also zeigt **das Geraet**
    einen kurzen Code, und ein angemeldeter Mensch bestaetigt ihn im Browser
    (``services/geraete_code.py``, Muster: OAuth Device Authorization Grant).

    ⚠️ **Der Schluessel entsteht erst, wenn das Geraet nach der Bestaetigung
    nachfragt**, wie bei der ``AppKopplung``. Gespeichert wird vom geheimen
    Geraete-Code nur die Pruefsumme; sie ist zugleich der Schluessel der Zeile.

    ``user_id`` ist leer, bis jemand bestaetigt; dann das Konto, dem der
    Schluessel gehoeren wird (beim Kindergeraet das Kind). ``bestaetigt_von``
    ist, wer bestaetigt hat (beim Kindergeraet das Elternteil).
    """

    __tablename__ = "geraete_codes"

    geraet_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    #: Der Code zum Abtippen, ohne Bindestrich, nur aus ``geraete_code.ZEICHEN``.
    benutzer_code: Mapped[str] = mapped_column(String(8), nullable=False, unique=True)
    #: Der Name, den das Geraet beim Start nennt.
    geraet: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    #: Welche App fragt, zum Beispiel "nexcinema". Nur zur Anzeige.
    app: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    #: ``wartet``, ``bestaetigt``, ``abgelehnt``, ``abholend``, ``abgeholt``.
    stand: Mapped[str] = mapped_column(String(16), nullable=False, default="wartet")
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    bestaetigt_von: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    api_key_id: Mapped[int | None] = mapped_column(
        ForeignKey("api_keys.id", ondelete="SET NULL")
    )


class BeendeteSitzung(Base):
    """Eine Sitzung, die mit "Abmelden" beendet wurde - die Merkliste dazu.

    ⚠️ **Warum es diese Tabelle gibt.** Zugangs- und Erneuerungs-Token sind
    reine JWT ohne Eintrag in der Datenbank. Abmelden nahm deshalb nur das
    Cookie aus *diesem* Browser; eine vorher gezogene Kopie davon holte sich
    ueber ``/api/auth/refresh`` weiter frische Zugangs-Token, bis zu dreissig
    Tage lang. Jedes Token traegt seitdem
    die Kennung seiner Sitzung (``sid``), die beim Erneuern mitwandert; steht
    sie hier, gilt keines der Token dieser Sitzung mehr - weder die Kopie des
    Cookies noch das laufende Zugangs-Token. Die anderen Geraete desselben
    Kontos bleiben angemeldet, dafuer gibt es "ueberall abmelden".

    Die Kennung ist kein Geheimnis: Sie steht lesbar in jedem Token und nuetzt
    ohne dessen Unterschrift nichts. Sie liegt deshalb im Klartext hier.

    Eine Zeile wird nach ``bis`` nicht mehr gebraucht - danach ist jedes Token
    dieser Sitzung ohnehin abgelaufen. ``sitzung.beenden`` raeumt sie beim
    naechsten Abmelden mit ab.
    """

    __tablename__ = "beendete_sitzungen"

    sitzung: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    beendet_am: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    #: Ab hier kann kein Token dieser Sitzung mehr gelten.
    bis: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)


class AuthToken(Base):
    """Einmal-Links fuer Einladung, Adressbestaetigung und Passwort-Reset.

    Gespeichert wird nur die Pruefsumme des Links, nie der Link selbst: wer die
    Datenbank in die Haende bekommt, kann damit kein Konto uebernehmen.
    """

    __tablename__ = "auth_tokens"
    __table_args__ = (Index("ix_auth_tokens_purpose_email", "purpose", "email"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    purpose: Mapped[TokenPurpose] = mapped_column(enum_column(TokenPurpose), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)

    # Bei Einladungen gibt es noch kein Konto - dann bleibt user_id leer.
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    email: Mapped[str] = mapped_column(String(255), nullable=False)

    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    # Nur bei Einladungen: was fuer das neue Konto voreingestellt sein soll.
    # Den Benutzernamen waehlt der Eingeladene selbst.
    invite_role: Mapped[Role | None] = mapped_column(enum_column(Role))
    invite_quota_movies: Mapped[int | None] = mapped_column(Integer)
    invite_quota_series: Mapped[int | None] = mapped_column(Integer)
    # ⚠️ Wird seit 0.20 nicht mehr gefuellt und nicht mehr gelesen - der
    # Zeitraum gilt haus-weit. Bleibt stehen wie ``User.quota_period``.
    invite_quota_period: Mapped[QuotaPeriod | None] = mapped_column(enum_column(QuotaPeriod))
    invite_blocked_movie_profiles: Mapped[str] = mapped_column(
        String(255), default="", nullable=False
    )
    invite_blocked_series_profiles: Mapped[str] = mapped_column(
        String(255), default="", nullable=False
    )
    # Was die Einladung darueber hinaus mitbringt (Einladungsassistent). Beim
    # Anlegen steht hier nur, was nach ``services/kontorechte`` frei war; beim
    # Einloesen wird noch einmal gegen die dann gueltige Einrichtung geprueft.
    #
    # ⚠️ **Jede Spalte hat eine Vorgabe oder darf leer sein.** Bestehende
    # Installationen bekommen sie per ``ALTER TABLE`` nachgetragen, und eine
    # Pflichtspalte ohne ``default`` liesse den Start dort abbrechen. Die Tests
    # merkten davon nichts: Dort entsteht die Tabelle immer frisch.
    invite_storage_limit_gb: Mapped[int | None] = mapped_column(Integer)
    invite_auto_approve_movies: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    invite_auto_approve_series: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    #: Rechte je Fassung fuer das neue Konto: ``[{"kennung", "anfragen",
    #: "auto_freigabe"}]``, nur fuer Fassungen, die nicht offen fuer alle sind.
    #: Die alten 4K-Haken (``invite_can_request_uhd_movies`` ...) sind Sichten
    #: darauf, wie am Konto.
    #:
    #: ⚠️ **Nur als Ganzes zuweisen.** Eine JSON-Spalte merkt nicht, wenn man
    #: die Liste an Ort und Stelle aendert; ``_invite_recht_setzen`` baut
    #: deshalb jedes Mal eine neue.
    invite_fassung_rechte: Mapped[list | None] = mapped_column(JSON)
    invite_hausordnung: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Welches Konto aus der Einladung wurde. ``used_at`` allein sagt das nicht:
    # Auch eine Einladung, die von einer neueren ersetzt wurde, gilt als verbraucht.
    redeemed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # Was beim Einloesen nicht mehr ging, als Komma-Liste der Schalter
    # (``kontorechte.SCHALTER`` und ``hausordnung``). Leer, sobald der
    # Administrator es gesehen hat.
    invite_dropped: Mapped[str] = mapped_column(String(255), default="", nullable=False)

    # Nur bei ``mediaserver_login``: Anbieter, PIN-Nummer und Code als JSON -
    # bei der Ersteinrichtung zusaetzlich das bereits geholte Token des
    # Anbieters, damit es fuer die Server-Auswahl nicht durch den Browser
    # laufen muss. Es liegt dort verschluesselt und nur fuer wenige Minuten.
    mediaserver_ref: Mapped[str | None] = mapped_column(Text)

    def invite_fassung_recht(self, kennung: str) -> dict | None:
        for eintrag in self.invite_fassung_rechte or []:
            if eintrag.get("kennung") == kennung:
                return eintrag
        return None

    def _invite_recht_setzen(self, kennung: str, feld: str, wert: bool) -> None:
        # Eine neue Liste aus neuen Eintraegen - siehe ``invite_fassung_rechte``.
        rechte = [dict(eintrag) for eintrag in self.invite_fassung_rechte or []]
        eintrag = next((e for e in rechte if e.get("kennung") == kennung), None)
        if eintrag is None:
            if not wert:
                return
            eintrag = {"kennung": kennung, "anfragen": False, "auto_freigabe": False}
            rechte.append(eintrag)
        eintrag[feld] = bool(wert)
        self.invite_fassung_rechte = [
            e for e in rechte if e.get("anfragen") or e.get("auto_freigabe")
        ]

    # Die alten 4K-Haken der Einladung als Sicht, wie ``User.can_request_uhd_movies``.
    # ``tokens.create`` schreibt ueber ``invite_<name>`` aus ``kontorechte.SCHALTER``.

    @property
    def invite_can_request_uhd_movies(self) -> bool:
        return bool((self.invite_fassung_recht(UHD_FILME) or {}).get("anfragen"))

    @invite_can_request_uhd_movies.setter
    def invite_can_request_uhd_movies(self, wert: bool) -> None:
        self._invite_recht_setzen(UHD_FILME, "anfragen", wert)

    @property
    def invite_can_request_uhd_series(self) -> bool:
        return bool((self.invite_fassung_recht(UHD_SERIEN) or {}).get("anfragen"))

    @invite_can_request_uhd_series.setter
    def invite_can_request_uhd_series(self, wert: bool) -> None:
        self._invite_recht_setzen(UHD_SERIEN, "anfragen", wert)

    @property
    def invite_auto_approve_uhd(self) -> bool:
        return any(
            (self.invite_fassung_recht(kennung) or {}).get("auto_freigabe")
            for kennung in (UHD_FILME, UHD_SERIEN)
        )

    @invite_auto_approve_uhd.setter
    def invite_auto_approve_uhd(self, wert: bool) -> None:
        for kennung in (UHD_FILME, UHD_SERIEN):
            self._invite_recht_setzen(kennung, "auto_freigabe", wert)

    user: Mapped[User | None] = relationship(foreign_keys=[user_id])
    # Nur bei Einladungen: auf welchen Medienservern die Person Zugang bekommt.
    server: Mapped[list[EinladungsServer]] = relationship(
        back_populates="einladung",
        cascade="all, delete-orphan",
        order_by="EinladungsServer.id",
    )

    @property
    def expired(self) -> bool:
        return utcnow().replace(tzinfo=None) > self.expires_at

    @property
    def open(self) -> bool:
        """Noch einloesbar - weder verbraucht noch abgelaufen."""
        return self.used_at is None and not self.expired


class EinladungsServer(Base):
    """Ein Medienserver, auf dem eine Einladung Zugang verschafft.

    Je Einladung und Anbieter eine Zeile. Auf Jellyfin und Emby legt Nexview
    beim Einloesen ein Konto an, auf Plex gibt es dem Plex-Konto der Person
    Bibliotheken frei (``services/einladung_server``).

    ⚠️ **Die Zeile merkt sich, was auf dem Server schon steht.** Scheitert das
    Einloesen halb, legt der naechste Versuch kein zweites Konto an, und der
    Administrator sieht in der Einladungsliste, was fehlt. Geloescht wird auf
    dem Server nie etwas.
    """

    __tablename__ = "einladungs_server"
    __table_args__ = (UniqueConstraint("token_id", "provider", name="uq_einladungs_server"),)

    OFFEN = "offen"
    FERTIG = "fertig"
    # Entfallen oder gescheitert. Die Einladungsliste zeigt es dem Administrator.
    FEHLT = "fehlt"
    # Der Administrator hat den Hinweis weggenommen, ohne nachzuholen.
    GESEHEN = "gesehen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_id: Mapped[int] = mapped_column(
        ForeignKey("auth_tokens.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    # Der Server beim Einladen. Ist beim Einloesen ein anderer verbunden, gehoeren
    # die Bibliotheken nicht mehr dazu.
    machine_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    # JSON-Liste aus ``{"kennung": ..., "name": ...}``. Freigegeben wird nach der
    # Kennung; der Name steht nur zur Anzeige dabei.
    bibliotheken: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    # "offen", "fertig", "fehlt" oder "gesehen" (``services/einladung_server``).
    zustand: Mapped[str] = mapped_column(String(10), default="offen", nullable=False)
    # Das Konto auf dem Server: bei Jellyfin und Emby das angelegte, bei Plex das
    # der Person bei plex.tv. Steht es bei "offen", ist es angefangen.
    konto: Mapped[str | None] = mapped_column(String(64))
    konto_name: Mapped[str | None] = mapped_column(String(120))
    # Nur bei Plex: die Adresse des Plex-Kontos, an die die Freigabe geht.
    konto_email: Mapped[str | None] = mapped_column(String(255))
    # Nur bei Plex und nur bis zum Einloesen: das Token der Person,
    # verschluesselt. Danach liegt es an ihrer Verknuepfung.
    token: Mapped[str | None] = mapped_column(Text)
    # Was zuletzt schiefging, als JSON aus Kennung und Werten.
    fehler: Mapped[str | None] = mapped_column(Text)
    erledigt_am: Mapped[datetime | None] = mapped_column(DateTime)

    einladung: Mapped[AuthToken] = relationship(back_populates="server")


class MediaServerBlock(Base):
    """Media-Server-Konten, die sich nicht mehr selbst anlegen duerfen.

    Ohne diese Liste waere das Loeschen eines Benutzers wirkungslos: Wer
    Zugriff auf die Bibliothek hat, meldet sich einfach neu an und bekommt
    sofort wieder ein Konto. Der Eintrag ueberlebt den Benutzer deshalb
    absichtlich - der Administrator kann ihn jederzeit wieder aufheben.

    ``provider`` haelt die Liste offen fuer Jellyfin und Emby; die Kennung
    allein waere nicht eindeutig, wenn zwei Anbieter im Spiel sind.
    """

    __tablename__ = "media_server_blocks"
    __table_args__ = (
        UniqueConstraint("provider", "account_id", name="uq_media_server_blocks_konto"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    account_id: Mapped[str] = mapped_column(String(64), nullable=False)
    # Nur zur Anzeige - damit in der Liste nicht bloss Nummern stehen.
    username: Mapped[str | None] = mapped_column(String(120))
    blocked_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    # Die Sperre ueberlebt das Konto, das sie gesetzt hat.
    blocked_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class MediaServerConnection(Base):
    """Ein verbundener Medienserver.

    Bis hierher lag genau **eine** Verbindung in flachen Einstellungswerten -
    ``mediaserver_url``, ``mediaserver_token`` und drei weitere. Das ging,
    solange es nur einen geben konnte. Fuer den Parallelbetrieb wird daraus
    eine Zeile je Server.

    ⚠️ **Die Client-Kennung gehoert bewusst nicht hierher.** Sie wird einmal
    je *Installation* erzeugt, nicht je Server: Plex fuehrt angemeldete Geraete
    darueber, und Nexview ist ein Geraet - egal, mit wie vielen Servern es
    spricht. Sie bleibt deshalb eine Einstellung.

    ``machine_id`` ist die dauerhafte Kennung beim Anbieter. Nach ihr wird der
    Zugriff geprueft, ausdruecklich nicht nach der Adresse: Dieselbe
    Installation ist mal ueber die lokale IP und mal ueber eine Fremdadresse
    erreichbar. Sie ist zusammen mit dem Anbieter eindeutig - denselben Server
    zweimal zu verbinden ergaebe zwei Stimmen fuer dieselbe Bibliothek.
    """

    __tablename__ = "media_server_connections"
    __table_args__ = (
        UniqueConstraint("provider", "machine_id", name="uq_media_server_connection"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    machine_id: Mapped[str] = mapped_column(String(64), nullable=False)
    # Nur zur Anzeige - "Wohnzimmer" liest sich besser als eine Kennung.
    name: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    # Verschluesselt, wie alle Zugaenge. Steht als Text da, weil die
    # Verschluesselung in ``crypto`` sitzt und nicht im Modell.
    token: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # Zu welchem *Konto* auf dem Server das Token gehoert.
    #
    # Die Anmeldung nennt sie und Nexview warf sie bisher weg, weil Jellyfin
    # und Plex jederzeit "wer bin ich" beantworten. Emby nicht: Dort gibt es
    # ``/Users/Me`` schlicht nicht (gemessen an 4.9.5.0, HTTP 500), und ohne
    # die Nummer laesst sich weder die Bibliothek lesen noch ein Konto
    # verknuepfen. Sie hier zu merken beantwortet die Frage fuer alle Anbieter
    # und spart nebenbei einen Aufruf je Abgleich.
    account_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    connected_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    # Der API-Schluessel dieses Servers - **nicht** derselbe wie ``token``.
    #
    # ⚠️ Zwei verschiedene Dinge, und die Verwechslung waere teuer: ``token``
    # ist der Sitzungs-Token, mit dem *Nexview* spricht. Bei Jellyfin und Emby
    # entsteht er aus Benutzer und Passwort und endet mit der Sitzung. Radarr
    # und Sonarr brauchen dagegen einen **API-Schluessel** aus dem Dashboard
    # des Medienservers, der dauerhaft gilt. Wer den Sitzungs-Token dort
    # eintraegt, baut eine Verbindung, die eines Tages stillschweigend
    # aufhoert zu arbeiten.
    #
    # Bei Plex bleibt das Feld leer: Dort ist der Plex-Token schon das
    # Richtige, und Nexview hat ihn ohnehin.
    #
    # ⚠️ **``server_default`` ist hier Pflicht, nicht Geschmack.** ``default=""``
    # kennt nur SQLAlchemy; eine Zeile, die per rohem ``INSERT`` entsteht -
    # etwa beim Uebernehmen einer alten Verbindung in ``db.py`` - nennt diese
    # Spalte nicht und liefe gegen ``NOT NULL``. Getroffen haette das **jede
    # bestehende Installation beim Update**, nicht nur die Tests.
    arr_api_key: Mapped[str] = mapped_column(
        Text, default="", server_default="", nullable=False
    )


class UserMediaServerAccount(Base):
    """Ein Medienserver-Konto eines Benutzers - eines je Anbieter.

    Der Gegenpol zu ``MediaServerConnection``: Dort steht, welche *Server*
    Nexview kennt, hier, welche *Identitaeten* ein Mensch dort hat.

    ⚠️ **Warum es diese Tabelle gibt.** Bis 0.18.0 lagen diese Angaben als
    einzelne Spalten am Benutzer (``mediaserver_provider`` und die vier
    daneben), mit der ausdruecklichen Begruendung: "Anbieter sind Alternativen,
    keine parallelen Identitaeten - eine Person hat genau eine davon." Im
    Parallelbetrieb stimmt das nicht mehr, und die Folge war kein theoretisches
    Problem: Wer Jellyfin verband, waehrend sein Konto an Plex hing, verlor die
    Plex-Verknuepfung samt persoenlichem Token - stillschweigend, mitten im
    Verbinden. Genau so passiert.

    Die Spalten am Benutzer bleiben trotzdem: Sie fuehren die **zuletzt**
    verknuepfte Identitaet und halten damit alles am Laufen, was nur eine
    braucht (Anzeige im Profil, Anmeldung). Dieselbe Aufteilung wie zwischen
    ``AppSettings`` und seinen Einzelwerten - eine Liste, und daneben die
    erste als bequemer Sonderfall.

    Das Token liegt **hier** und nicht mehr am Benutzer, denn es gehoert zur
    einzelnen Verknuepfung: Ein Plex-Token taugt nicht fuer Jellyfin, und wer
    beide verbindet, hat zwei.
    """

    __tablename__ = "user_media_server_accounts"
    __table_args__ = (
        # Eine fremde Identitaet gehoert genau einem Nexview-Konto. Ohne diese
        # Bedingung koennten sich zwei Menschen dasselbe Plex-Konto teilen -
        # und jeder saehe die Anfragen des anderen.
        UniqueConstraint("provider", "account_id", name="uq_user_ms_identitaet"),
        # Und ein Benutzer hat je Anbieter hoechstens ein Konto. Ein zweites
        # waere nicht "auch noch verbunden", sondern eine zweite Stimme
        # derselben Person beim selben Server.
        UniqueConstraint("user_id", "provider", name="uq_user_ms_anbieter"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    account_id: Mapped[str] = mapped_column(String(64), nullable=False)
    username: Mapped[str | None] = mapped_column(String(120))
    # Jellyfin kennt zu einem Konto **keine** Adresse - das Feld bleibt dort
    # leer. Es hat Folgen: Ohne Adresse greift "Passwort vergessen" nicht.
    email: Mapped[str | None] = mapped_column(String(255))
    thumb: Mapped[str | None] = mapped_column(String(500))
    linked_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    # Das persoenliche Token beim Anbieter - verschluesselt, wie jedes andere
    # Geheimnis. Entsteht beim Verknuepfen und beim Anmelden.
    token: Mapped[str | None] = mapped_column(Text)
    token_connected_at: Mapped[datetime | None] = mapped_column(DateTime)
    # Wann der Anbieter das Token zuletzt abgelehnt hat (401).
    token_invalid_at: Mapped[datetime | None] = mapped_column(DateTime)

    user: Mapped[User] = relationship(back_populates="mediaserver_accounts")

    @property
    def token_abgelehnt(self) -> bool:
        """Muss sich die Person bei **diesem** Anbieter neu anmelden?

        Je Verknuepfung, nicht am Benutzer: Der rote Balken sagte bis 0.34.0 nur
        "dein Zugang ist abgelaufen" und bot immer die Plex-Anmeldung an - auch
        wenn es Emby war, das den Zugang abgelehnt hatte. Genau so passiert.
        """
        return bool(self.token) and self.token_invalid_at is not None


class MediaServerLibraryItem(Base):
    """Abbild der Media-Server-Bibliothek.

    Dient dem einen Zweck, Titel zu erkennen, die **nicht** ueber Radarr/Sonarr
    kamen - von Hand kopierte Dateien, oder alles aus der Zeit vor dem
    *arr-Aufbau. Ohne diese Liste zeigt Nexview sie als anfragbar an, und
    jemand laedt sie ein zweites Mal herunter.

    Warum drei Kennungen und dazu der Titel: Welche davon Plex liefert, haengt
    am verwendeten Agenten. Der neue Film-Agent gibt alle drei heraus, aeltere
    Sammlungen oft nur eine einzige - und manche gar keine. Der normalisierte
    Titel ist der letzte Ausweg, genauso wie beim Sonarr-Abgleich.
    """

    __tablename__ = "media_server_library"
    __table_args__ = (
        UniqueConstraint("provider", "guid", name="uq_media_server_library_werk"),
        Index("ix_media_server_library_tmdb", "media_type", "tmdb_id"),
        Index("ix_media_server_library_tvdb", "media_type", "tvdb_id"),
        Index("ix_media_server_library_titel", "media_type", "title_key"),
        Index("ix_media_server_library_ratingkey", "provider", "rating_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    media_type: Mapped[MediaType] = mapped_column(enum_column(MediaType), nullable=False)
    # Dauerhafte Kennung des Titels beim Anbieter - macht den Eintrag eindeutig.
    guid: Mapped[str] = mapped_column(String(255), nullable=False)
    # Die *interne* Nummer beim Anbieter. Sieht ueberfluessig neben ``guid`` aus,
    # ist es aber nicht: Der Wiedergabe-Verlauf von Plex nennt ausschliesslich
    # diese Nummer - ohne sie liesse sich "schon gesehen" keinem Titel zuordnen.
    rating_key: Mapped[str | None] = mapped_column(String(40))
    # Hat der Eigentuemer des hinterlegten Zugangs den Titel gesehen? Faellt
    # beim Einlesen der Bibliothek kostenlos ab und ist die weit vollstaendigere
    # Quelle als der Wiedergabe-Verlauf, den Plex nur begrenzt aufbewahrt.
    owner_watched: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # In welcher Stufe liegt der Titel hier?
    #
    # Ohne diese beiden Angaben laesst sich eine Kopie im Media-Server keiner
    # Instanz zuordnen: Wer einen Film nach Erreichen der Wunschqualitaet aus
    # Radarr entfernt, hat ihn weiterhin in Plex - und Nexview konnte bisher
    # nicht sagen, ob das die 1080p- oder die 4K-Fassung ist.
    #
    # ``has_standard`` ist voreingestellt **wahr**, damit Bestandszeilen und
    # Anbieter ohne Aufloesungs-Angabe sich verhalten wie bisher.
    has_standard: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    has_uhd: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Belegter Platz in Bytes, je Stufe getrennt. Null heisst "unbekannt":
    # Bei Serien haengen die Dateien an den Folgen, der Serien-Eintrag traegt
    # keine Groesse.
    #
    # Gebraucht fuer den Fall, dass ein Titel Radarr/Sonarr verlaesst und nur
    # noch hier liegt - dann ist das die einzige Stelle, die seine Groesse
    # ueberhaupt noch kennt.
    size_standard: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    size_uhd: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    # Seit wann die Datei hier liegt - siehe ``LibraryItem.added_at``. Fuer
    # Titel, die Radarr nicht mehr fuehrt, ist das die einzige Quelle.
    added_at: Mapped[datetime | None] = mapped_column(DateTime)
    tmdb_id: Mapped[int | None] = mapped_column(Integer)
    tvdb_id: Mapped[int | None] = mapped_column(Integer)
    imdb_id: Mapped[str | None] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    # Kleingeschrieben und ohne Sonderzeichen - siehe sonarr.normalize_title.
    title_key: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    year: Mapped[int | None] = mapped_column(Integer)
    # Dateien (Filme) oder Ordner (Serien) auf dem Server, eine je Zeile.
    # Fuer den Server-Vergleich: Ohne Pfad laesst sich ein Titel wie "2BA"
    # auf dem Datentraeger nicht wiederfinden.
    file_paths: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class StorageState(str, enum.Enum):
    """Wem gehoert ein belegter Posten gerade?"""

    owned = "owned"  # einem Nutzer zugerechnet
    pending = "pending"  # abgegeben, wartet auf die Entscheidung des Admins
    house = "house"  # Hausbestand - zaehlt bei niemandem


class StorageWish(str, enum.Enum):
    """Was sich der Abgebende wuenscht - der Admin entscheidet, ob es passiert.

    Nur bei Serien-Staffeln gibt es eine Wahl: ``keep`` heisst "die Folgen
    behalten, aber keine neuen mehr laden" - der Posten bleibt dann belastet,
    er waechst nur nicht weiter. Bei Filmen ist ``delete`` der einzige Wunsch,
    den es geben kann: Ein Film waechst nicht, "behalten und nicht mehr folgen"
    waere dort dasselbe wie gar nichts.
    """

    delete = "delete"  # Datei(en) loeschen, Konto frei
    keep = "keep"  # behalten, Ueberwachung aus - bleibt belastet


class StorageEntry(Base):
    """Ein belegter Posten: ein Titel, eine Stufe, eine Staffel.

    **Warum eine eigene Tabelle und keine Spalten an der Anfrage:**

    1. Eine Serie mit zehn Staffeln braucht zehn Zeilen. Als Spalte geht das nicht.
    2. Der Hausbestand hat oft **gar keine** Anfrage - alles, was schon vor
       Nexview da war oder von Hand kopiert wurde.
    3. Abgeben wechselt den Eigentuemer. Die Anfrage ist ein *historischer*
       Beleg und darf ihren Nutzer nie aendern.
    4. Wird eine Anfrage zurueckgezogen, darf der Posten nicht mitgehen,
       solange die Datei liegt.

    **Der Kontostand** ist die Summe der Posten mit ``owned`` und ``pending``.
    Abgegebenes zaehlt weiter, bis entschieden ist - sonst waere Abgeben ein
    Freifahrtschein.
    """

    __tablename__ = "storage_entries"
    __table_args__ = (
        # Ein Posten je Datei-Gruppe, siehe ``key``.
        #
        # Bewusst als Index und nicht als UniqueConstraint: SQLite kann einer
        # bestehenden Tabelle keine Constraints nachtragen, Indizes dagegen
        # schon. Als Constraint waere die Regel auf jeder *aktualisierten*
        # Installation stillschweigend wirkungslos - und kein Test faende das,
        # weil Tests immer auf frischen Tabellen laufen.
        Index("ix_storage_schluessel", "key", unique=True),
        Index("ix_storage_nutzer", "user_id", "state"),
        Index("ix_storage_tmdb", "media_type", "tmdb_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Was diesen Posten eindeutig macht - eine Zeichenkette statt mehrerer
    # Spalten, und zwar aus einem konkreten Grund:
    #
    # Radarr kennt Filme ueber die TMDB-Nummer, Sonarr Serien **nur** ueber die
    # TVDB-Nummer. Ein zusammengesetzter Index ueber beide Nummern haette bei
    # Serien ein NULL in der TMDB-Spalte - und SQLite haelt zwei NULL fuer
    # verschieden. Die Eindeutigkeit waere damit genau dort wirkungslos, wo sie
    # gebraucht wird.
    #
    # Aufbau (siehe services/storage.schluessel), zweites Glied ist die
    # Kennung der Fassung:
    #   Film    "movie:radarr-standard:tmdb:603"
    #   Staffel "tv:sonarr-uhd:tvdb:81189:s3"
    # Bis zum Fassungsmodell stand dort die Stufe ("movie:standard:..."); die
    # Wanderung ``_fassungen_einfuehren`` hat die Schluessel umgeschrieben.
    key: Mapped[str] = mapped_column(String(80), nullable=False)
    # NULL = Hausbestand. Wird ein Nutzer geloescht, faellt sein Posten
    # automatisch ans Haus - die Datei bleibt ja liegen.
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    media_type: Mapped[MediaType] = mapped_column(enum_column(MediaType), nullable=False)
    # Je Fassung ein eigener Posten: 4K und 1080p sind zwei Dateien und
    # werden getrennt verbucht. Leer nur in einer Datenbank, die noch vor der
    # Wanderung steht.
    fassung_kennung: Mapped[str | None] = mapped_column(String(32))
    # Beide nur zur Anzeige und zum Verknuepfen mit einer Anfrage - eindeutig
    # macht den Posten allein ``key``. Bei Serien fehlt die TMDB-Nummer oft.
    tmdb_id: Mapped[int | None] = mapped_column(Integer)
    tvdb_id: Mapped[int | None] = mapped_column(Integer)
    # NULL = ein Film. Sonst die Staffel: Das ist die feinste Koernung, die
    # Sonarr ohne zusaetzliche Abfrage hergibt (siehe sonarr._staffel_groessen).
    season: Mapped[int | None] = mapped_column(Integer)
    # Mitgefuehrt, damit ein Posten anzeigbar bleibt, wenn der Titel aus
    # Radarr/Sonarr verschwindet und nur noch im Media-Server liegt.
    title: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    # Wo es liegt. Bei Filmen samt Dateiname, bei Staffeln nur der Ordner der
    # Serie - eine Staffel ist keine Datei, sondern zwanzig.
    #
    # ⚠️ **Wird nur an Administratoren ausgeliefert.** Ein gewoehnlicher
    # Benutzer hat mit Serverpfaden nichts zu schaffen, und die Ordnerstruktur
    # ist nichts, was er wissen muss.
    path: Mapped[str] = mapped_column(String(1000), nullable=False, default="")
    # ⚠️ Fuehrt Radarr bzw. Sonarr diesen Titel noch?
    #
    # ``False`` heisst: Nur der Media-Server meldet ihn. Das entsteht bei
    # einem verbreiteten Ablauf - laden bis die Qualitaet stimmt, dann den
    # Eintrag aus Radarr werfen und die Datei behalten. Der Posten zaehlt
    # weiter (die Bytes liegen ja auf der Platte), ist aber **nicht mehr
    # loeschbar**: Nexview loescht ausschliesslich ueber Radarr/Sonarr.
    #
    # Steht hier und wird nicht beim Anzeigen ermittelt: Der Abgleich weiss es
    # ohnehin (``_aus_media_server``), und die Liste bliebe sonst auf eine
    # Netzabfrage angewiesen, nur um ein Zeichen zu setzen.
    arr_managed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    measured_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    # ⚠️ **Seit wann die Datei da liegt - nicht, seit wann Nexview sie kennt.**
    #
    # Der Unterschied ist der ganze Punkt. ``measured_at`` faellt bei jedem
    # stuendlichen Abgleich neu an und heisst "zuletzt nachgesehen"; als Alter
    # taugt es nicht. Wer damit rechnete, haette auf einer zehn Jahre alten
    # Bibliothek lauter brandneue Dateien vor sich.
    #
    # Hier steht deshalb das Datum, das die **Quelle** fuehrt: bei Filmen
    # ``movieFile.dateAdded`` aus Radarr (steht ohnehin in der Antwort), bei
    # Staffeln das aelteste ``dateAdded`` ihrer Folgendateien.
    #
    # ``None`` heisst "noch nicht ermittelt" und ist ein ehrlicher Zustand:
    # Direkt nach einem Update steht das bei allem, bis der naechste Abgleich
    # es nachtraegt. Der Aufraeum-Vorschlag laesst solche Posten dann aus,
    # statt ihr Alter zu raten.
    added_at: Mapped[datetime | None] = mapped_column(DateTime)
    # ⚠️ **Zum Loeschen vorgemerkt - ab wann.** ``None`` heisst: nicht
    # vorgemerkt, der Normalfall.
    #
    # Bewusst ein Zeitpunkt und kein Ja/Nein-Schalter: Die Schonfrist ist der
    # eigentliche Sinn der Sache. Wer loeschen will, kuendigt es an, und der
    # Haushalt hat bis dahin Gelegenheit zu widersprechen - oder den Titel
    # schlicht noch einmal anzusehen, was die Vormerkung von selbst aufhebt.
    #
    # Bewusst **kein** eigener ``StorageState``: Der sagt, **wem** ein Posten
    # gehoert (Nutzer, abgegeben, Haus). "Wird bald geloescht" ist eine andere
    # Achse und gilt unabhaengig davon - auch der Hausbestand kann vorgemerkt
    # sein, und der hat gar keinen Eigentuemer.
    delete_after: Mapped[datetime | None] = mapped_column(DateTime)
    # Wann die Vormerkung gesetzt wurde. Gebraucht fuer genau eine Regel:
    # Wer den Titel **danach** ansieht, hebt sie auf. Ohne diesen Zeitpunkt
    # muesste man den Beginn der Frist aus ihrer Laenge zurueckrechnen - und
    # die ist einstellbar, also waere es geraten. Ein alter Seh-Eintrag
    # widerlegt nichts; er ist ja gerade der Grund, warum vorgemerkt wurde.
    delete_marked_at: Mapped[datetime | None] = mapped_column(DateTime)
    state: Mapped[StorageState] = mapped_column(
        enum_column(StorageState), default=StorageState.house, nullable=False
    )
    # Wann der Nutzer den Posten abgegeben hat. NULL, solange er ihn behaelt.
    #
    # Gebraucht fuer die Reihenfolge der Warteschlange - wer zuerst abgegeben
    # hat, wartet am laengsten - und fuer die Anzeige "wartet seit". Eine
    # Warteschlange ohne Alter laesst nicht erkennen, ob sie stockt.
    released_at: Mapped[datetime | None] = mapped_column(DateTime)
    # Der Wunsch des Abgebenden - NULL, solange nichts abgegeben ist.
    release_wish: Mapped[StorageWish | None] = mapped_column(enum_column(StorageWish))
    # Woher der Posten kam. NULL beim Altbestand, der nie angefragt wurde.
    request_id: Mapped[int | None] = mapped_column(
        ForeignKey("media_requests.id", ondelete="SET NULL")
    )

    @property
    def tier(self) -> str:
        """Die Stufe (``standard``/``uhd``) als Ableitung aus der Fassung.

        Nur fuer den ARR-Weg hinter der Grenze, der in Instanzen denkt;
        geschrieben wird sie nicht.
        """
        return _stufe_der_fassung(self.fassung_kennung)


def _stufe_der_fassung(kennung: str | None) -> str:
    # Spaet importiert: ``services/fassungen`` braucht dieses Modul.
    from .services.fassungen import stufe

    return stufe(kennung)


class Fassung(Base):
    """Eine Art, in der ein Titel vorliegen kann (Bauplan NEX-Modus, Abschnitt 2).

    Im ARR-Betrieb eine der vier Instanzen, im NEX-Betrieb eine Fassung aus
    nexcrate. Die Zeilen entstehen aus der Quelle (``fassungen.abgleichen``);
    verschwindet eine Fassung dort, bleibt ihre Zeile mit ``aktiv=False``,
    damit Anfragen, Posten und Statistik weiter ihren Namen zeigen.

    ⚠️ **Kein Fremdschluessel zeigt hierher.** Anfragen und Posten tragen die
    Kennung als Text. Eine Fassung verschwindet an der Quelle, ohne zu fragen;
    ein Fremdschluessel liesse dann entweder den Abgleich scheitern oder
    nahme Anfragen mit.
    """

    __tablename__ = "fassungen"

    #: ``radarr-standard`` ... im ARR-Betrieb, nexcrates ``version_id`` im NEX-Betrieb.
    kennung: Mapped[str] = mapped_column(String(32), primary_key=True)
    #: ``movie`` | ``tv`` (spaeter ``album``). Bewusst Text und nicht das Enum
    #: ``MediaType``: Musik kommt dazu, ohne dass das Enum mitwachsen muss.
    media_type: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    #: ``sd`` | ``hd`` | ``uhd`` oder leer. Die Klasse, nicht die Fassung.
    klasse: Mapped[str | None] = mapped_column(String(8))
    reihenfolge: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    bereit: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    #: Warum nicht bereit, als Kennungen (``unreachable``, ``no_profile`` ...).
    gruende: Mapped[list | None] = mapped_column(JSON)
    #: ``arr`` | ``nex``.
    quelle: Mapped[str] = mapped_column(String(8), nullable=False)
    aktiv: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    #: Darf jeder sie anfragen? Standard ja, 4K nein; eine neue Fassung aus
    #: nexcrate bleibt gesperrt, bis der Betreiber sie freigibt.
    offen_fuer_alle: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    gesehen_am: Mapped[datetime | None] = mapped_column(DateTime)
    verschwunden_am: Mapped[datetime | None] = mapped_column(DateTime)


class FassungRecht(Base):
    """Was ein Konto an einer Fassung darf, die nicht offen fuer alle ist.

    Keine Zeile heisst: nichts. Fuer offene Fassungen gibt es keine Zeilen,
    dort gelten die Haken am Konto.
    """

    __tablename__ = "fassung_rechte"
    __table_args__ = (
        Index("ix_fassung_rechte_paar", "user_id", "fassung_kennung", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    fassung_kennung: Mapped[str] = mapped_column(String(32), nullable=False)
    anfragen: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    auto_freigabe: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    user: Mapped[User] = relationship(back_populates="fassung_rechte")


class UserWatched(Base):
    """Was hat wer schon gesehen - laut Media-Server.

    Eine eigene Tabelle und **kein** weiterer Zustand am Titel: "gesehen" ist
    eine andere Achse als "vorhanden" oder "angefragt". Als Zustandswert wuerde
    es "bereits geladen" oder "gesperrt" verdecken, und es gilt ja auch nicht
    fuer alle gleich, sondern je Person.

    Bei Serien zaehlt die Serie, nicht die Folge: Fuer ein Abzeichen an der
    Kachel ist "davon schon etwas gesehen" die brauchbare Auskunft.
    """

    __tablename__ = "user_watched"
    __table_args__ = (
        UniqueConstraint("user_id", "media_type", "tmdb_id", name="uq_user_watched"),
        Index("ix_user_watched_lookup", "user_id", "media_type"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    media_type: Mapped[MediaType] = mapped_column(enum_column(MediaType), nullable=False)
    tmdb_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # Wann zuletzt gesehen - fuer "zuletzt geschaut" und den fortlaufenden Abgleich.
    watched_at: Mapped[datetime | None] = mapped_column(DateTime)
    # Welche Medienserver diesen Titel als gesehen fuehren - Kommaliste.
    #
    # ⚠️ **Bewusst eine Eigenschaft der Zeile und kein Teil ihrer Identitaet.**
    # Die Eindeutigkeit oben ist ein echter ``UniqueConstraint``, und den kann
    # SQLite nachtraeglich weder erweitern noch ersetzen - dieselbe Falle, an
    # der schon ``UserWatchedSeason`` als eigene Tabelle endete. Den Anbieter
    # in den Schluessel zu nehmen wuerde also auf jeder bestehenden
    # Installation scheitern.
    #
    # Es ist ausserdem das richtige Modell: "Gesehen" ist eine Aussage ueber
    # Mensch und Titel, nicht ueber einen Server. Laufen zwei Server, sagen
    # vielleicht beide ja, vielleicht nur einer - **die Zeile bleibt eine.**
    # Alle Leser fragen weiterhin nur, ob sie existiert.
    #
    # Leer heisst "Herkunft unbekannt" (Zeilen aus der Zeit vor dieser Spalte,
    # bis ``init_db`` sie nachtraegt).
    providers: Mapped[str] = mapped_column(String(60), default="", nullable=False)

    @property
    def provider_list(self) -> list[str]:
        """Wer sagt "gesehen" - in stabiler Reihenfolge fuer die Anzeige."""
        return sorted({teil.strip() for teil in self.providers.split(",") if teil.strip()})


class UserWatchedSeason(Base):
    """Vollstaendig gesehene **Staffeln** - je Person, laut Media-Server.

    Eine eigene Tabelle neben ``user_watched``, aus einem SQLite-Grund: Die
    dortige Eindeutigkeit ist ein echter ``UniqueConstraint``, und den kann
    SQLite nachtraeglich weder erweitern noch ersetzen. Staffelzeilen in
    derselben Tabelle wuerden auf jeder bestehenden Installation an ihm
    zerschellen.

    **Nur vollstaendig gesehene Staffeln stehen hier** - eine Zeile heisst
    "alle Folgen dieser Staffel gesehen". Halbgesehenes fehlt bewusst: Fuer
    die Frage "kann das weg?" zaehlt nur ganz oder gar nicht, und der Abgleich
    kann eine Zeile wieder entfernen, wenn neue Folgen erscheinen und die
    Staffel damit nicht mehr vollstaendig ist.
    """

    __tablename__ = "user_watched_seasons"
    __table_args__ = (
        # Als Index, nicht als Constraint - siehe die Begruendung oben.
        Index(
            "ix_user_watched_season",
            "user_id",
            "tmdb_id",
            "season",
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    tmdb_id: Mapped[int] = mapped_column(Integer, nullable=False)
    season: Mapped[int] = mapped_column(Integer, nullable=False)
    watched_at: Mapped[datetime | None] = mapped_column(DateTime)
    # Wie bei ``UserWatched.providers`` - siehe die Begruendung dort.
    providers: Mapped[str] = mapped_column(String(60), default="", nullable=False)

    @property
    def provider_list(self) -> list[str]:
        return sorted({teil.strip() for teil in self.providers.split(",") if teil.strip()})


class WatchlistLookup(Base):
    """Zwischenspeicher: welche TMDB-Nummer steckt hinter einer Plex-Kennung?

    **Kein Gedaechtnis, sondern eine Abkuerzung.** Hier steht nichts darueber,
    was jemand entschieden hat - nur, was ein Titel *ist*. Deshalb gilt die
    Zeile fuer alle Benutzer gemeinsam: Dieselbe Plex-Kennung meint fuer jeden
    denselben Film.

    Ohne diesen Zwischenspeicher kostet jedes Oeffnen der Merklisten-Seite eine
    Abfrage **je Titel** - Plex nennt in der Liste selbst keine fremden
    Kennungen. Bei hundert Eintraegen ist das der Unterschied zwischen "sofort
    da" und "spuerbar warten", und zwar jedes Mal.
    """

    __tablename__ = "watchlist_lookup"
    __table_args__ = (
        Index("ix_watchlist_lookup_guid", "provider", "guid", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    guid: Mapped[str] = mapped_column(String(255), nullable=False)
    media_type: Mapped[MediaType] = mapped_column(enum_column(MediaType), nullable=False)
    # Leer heisst "nachgeschlagen, aber der Anbieter kennt keine" - auch das
    # ist eine Auskunft und wird gemerkt, damit sie nicht staendig neu
    # eingeholt wird.
    tmdb_id: Mapped[int | None] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    year: Mapped[int | None] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )


class Setting(Base):
    """Konfiguration als Schluessel/Wert-Paare (TMDB-, Radarr-, Sonarr-Zugang)."""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str | None] = mapped_column(Text)
    is_secret: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class ArrWebhook(Base):
    """Der Rueckkanal-Zustand je Radarr-/Sonarr-Instanz.

    ⚠️ **Je Instanz-Kennung, nicht in vier festen Feldern** - die Kennung
    kommt aus ``settings_service.arr_instanzen()`` (``"radarr-standard"``,
    ``"sonarr-uhd"`` ...). Kommt spaeter der Umbau auf beliebig viele
    Instanzen, wird sie zur Instanz-Nummer, und diese Tabelle bleibt stehen.
    """

    __tablename__ = "arr_webhooks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kennung: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    # Verschluesselt wie die API-Keys in ``settings`` (crypto.encrypt). Der
    # Klartext steht nur in Radarr/Sonarr selbst - dort traegt ihn die Pflege
    # als Anruf-Passwort ein.
    geheimnis: Mapped[str] = mapped_column(Text, nullable=False)
    erzeugt_am: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    # Wann zuletzt ein Test-Ereignis ankam - der Beweis, dass die Strecke
    # Radarr/Sonarr → Nexview wirklich funktioniert. None heisst: nie bewiesen.
    bewiesen_am: Mapped[datetime | None] = mapped_column(DateTime)
    # Wann zuletzt irgendein Anruf mit gueltigem Geheimnis ankam ("zuletzt
    # angerufen am ..." auf der Diensteseite).
    zuletzt_angerufen_am: Mapped[datetime | None] = mapped_column(DateTime)
    # Das eventType des letzten Anrufs - reine Anzeige. Mehr wird vom Inhalt
    # eines Anrufs grundsaetzlich nicht gespeichert: Er ist nicht die Wahrheit.
    letztes_ereignis: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    # Der Haken "Webhook fuer Rueckkanal nutzen" - je Instanz, Vorgabe an.
    # Wer ihn abwaehlt, dessen Nexview-Eintrag wird in Radarr/Sonarr
    # rueckstandsfrei entfernt (webhook_pflege).
    aktiv: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Die Nummer unseres Eintrags in Radarr/Sonarr. ⚠️ Allein beweist sie
    # nichts: Eine andere Nexview an derselben Instanz kann den Eintrag unter
    # dieser Nummer beschrieben haben. Unser ist er nur, solange er
    # unsere heutige Adresse traegt (``webhook_pflege.unser_eintrag``).
    eintrag_id: Mapped[int | None] = mapped_column(Integer)
    # Die Anruf-Adresse, die wir zuletzt in den Eintrag geschrieben haben.
    eintrag_url: Mapped[str | None] = mapped_column(Text)
    # Ein frueherer eigener Eintrag mit einer anderen Adresse (unsere hat sich
    # geaendert, oder diese Datenbank ist die Kopie einer anderen Nexview). Er
    # wird nie umgeschrieben und nur entfernt, wenn dort nachweislich keine
    # Nexview mehr antwortet; bis dahin nennt ihn die Diensteseite.
    alter_eintrag_id: Mapped[int | None] = mapped_column(Integer)
    alter_eintrag_url: Mapped[str | None] = mapped_column(Text)
    # Seit wann die Adresse des frueheren Eintrags als tot gilt (erster Befund).
    # Geloescht wird erst beim zweiten mit genug Abstand; jede andere Antwort
    # setzt das zurueck.
    alte_adresse_tot_seit: Mapped[datetime | None] = mapped_column(DateTime)
    eingetragen_am: Mapped[datetime | None] = mapped_column(DateTime)
    # Wann die Pflege zuletzt nach dem Eintrag gesehen hat.
    geprueft_am: Mapped[datetime | None] = mapped_column(DateTime)
    # Warum es gerade nicht laeuft - als Kennung, uebersetzt im Frontend
    # ("no_address", "too_old", "proof_failed", "unreachable", ""). Dazu ein
    # freier Zusatz (etwa die gefundene Version), der nicht uebersetzt wird.
    fehler: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    fehler_info: Mapped[str] = mapped_column(String(200), default="", nullable=False)


class ArrGesundheit(Base):
    """Der zuletzt gesehene Gesundheits-Stand je Instanz.

    Nur das Gedaechtnis fuers Entprellen ("einmal je Problem melden, nicht
    stuendlich wieder") und fuer die Anzeige auf der Diensteseite. Die
    Wahrheit ist immer die frische Antwort der Instanz - der Rundgang holt
    sie sich jede Runde selbst (``services/instanz_gesundheit``).
    """

    __tablename__ = "arr_gesundheit"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kennung: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    # Die aktuellen Probleme: [{"schluessel": "...", "typ": "error",
    # "text": "..."}]. Der Text kommt roh von der Instanz (englisch) und wird
    # bewusst nicht uebersetzt - er ist ihre Aussage, nicht unsere.
    stand: Mapped[list | None] = mapped_column(JSON(none_as_null=True))
    aktualisiert_am: Mapped[datetime | None] = mapped_column(DateTime)


class InstanzStand(Base):
    """Was beim letzten Rundgang an einer Instanz gemessen wurde.

    ⚠️ **Bewusst getrennt von ``ArrGesundheit``, obwohl beide je Kennung
    einmal existieren.** Jene Tabelle ist ein *Gedaechtnis* mit einer
    empfindlichen Regel ("einmal je Problem melden, nicht jede Runde
    wieder"); ein Schnappschuss alle 120 Sekunden haette dort nichts zu
    suchen und wuerde die Entprellung schwer lesbar machen.

    Warum ueberhaupt gespeichert wird, statt beim Anzeigen zu fragen: Ein
    Befund darf nicht nach draussen rechnen. Sonst kostet jeder Aufruf des
    Dashboards zwanzig Radarr-Anfragen - bei jedem Neuladen, fuer jeden
    Administrator.

    Und ein zweiter Grund, der erst beim Bauen auffiel: **"Seit wann ist die
    Instanz weg" laesst sich gar nicht live beantworten.** Die Diensteseite
    fragt jede Instanz beim Aufschlagen kurz an und weiss danach nur
    "erreichbar ja/nein". Erst ein gemerkter Zeitpunkt macht daraus "seit
    zwei Stunden stumm" - und das ist der Unterschied zwischen einem
    Neustart und einem Ausfall.
    """

    __tablename__ = "instanz_stand"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kennung: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    # Hat die Instanz beim letzten Rundgang geantwortet?
    erreichbar: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Seit wann sie im aktuellen Zustand ist - **nicht** wann zuletzt gemessen
    # wurde. Wechselt nur beim Uebergang, sonst waere es immer "seit gerade
    # eben" und die Angabe wertlos.
    erreichbar_seit: Mapped[datetime | None] = mapped_column(DateTime)
    version: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    # Alles Gemessene in einem JSON-Feld statt in zehn Spalten: Was gemessen
    # wird, waechst noch (Datentraeger, Warteschlange, Aktualisierung ...),
    # und jede neue Zahl waere sonst eine Wanderung. Gelesen wird es nur von
    # ``services/befunde.py``, und zwar nachsichtig - ein fehlender Schluessel
    # heisst "noch nicht gemessen", nicht "null".
    messwerte: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    gemessen_am: Mapped[datetime | None] = mapped_column(DateTime)


class DownloadHaenger(Base):
    """Ein Download, der in Radarr oder Sonarr nicht weitergeht.

    ⚠️ **Einer je Download, nicht je Zeile der Warteschlange.** Sonarr fuehrt
    ein Staffelpaket als eine Zeile je Folge; zwanzig Befunde fuer eine Datei
    waeren falsch gezaehlt. Zusammengehalten wird ueber ``downloadId``.

    ⚠️ **Hier steht, was gestoert ist - schon bevor es als haengend gilt.** Ob
    etwas haengt, entscheidet die Zeit (``haengt_seit``): Ein Import braucht
    normal Sekunden, ein Torrent findet manchmal nach Minuten doch noch eine
    Gegenstelle. Wer sofort meldet, meldet vor allem den Normalbetrieb. Dafuer
    braucht es ein Gedaechtnis ueber die Runden, und das ist diese Tabelle.

    Laeuft ein Download wieder oder ist er weg, verschwindet die Zeile. Was
    geschah, steht in ``DownloadVerlauf``.
    """

    __tablename__ = "download_haenger"
    __table_args__ = (
        Index("ux_download_haenger_download", "kennung", "download_id", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    #: Die Instanz (``settings_service.arr_instanzen``).
    kennung: Mapped[str] = mapped_column(String(32), nullable=False)
    #: ``downloadId`` der Instanz. Fehlt sie, ``zeile-<nummer>``.
    download_id: Mapped[str] = mapped_column(String(200), nullable=False)
    #: Die Nummern der Warteschlangenzeilen - die braucht jedes Entfernen.
    zeilen: Mapped[list | None] = mapped_column(JSON(none_as_null=True))
    media_type: Mapped[str] = mapped_column(String(8), nullable=False)
    #: movieId bzw. seriesId. ``None`` bei einem Download ohne Zuordnung.
    arr_id: Mapped[int | None] = mapped_column(Integer)
    #: Sonarrs Episoden-Nummern - fuer das gezielte Neusuchen.
    folgen_ids: Mapped[list | None] = mapped_column(JSON(none_as_null=True))
    #: ``[[Staffel, Folge], ...]`` fuer die Anzeige und die Zuordnung zur Anfrage.
    folgen: Mapped[list | None] = mapped_column(JSON(none_as_null=True))
    #: Der Name des Release, wie das Download-Programm ihn fuehrt.
    release: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    #: Film- bzw. Serientitel, wie Radarr/Sonarr ihn kennen.
    titel: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    jahr: Mapped[int | None] = mapped_column(Integer)
    grund: Mapped[str] = mapped_column(String(40), nullable=False)
    #: Die Gruende im Wortlaut der Instanz - englisch, und das bleibt so.
    wortlaut: Mapped[list | None] = mapped_column(JSON(none_as_null=True))
    zustand: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    meldestufe: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    programmstand: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    protokoll: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    programm: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    groesse: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    rest: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    #: Was sich an diesem Download tun laesst und was davon eine Automatik darf -
    #: ``{"erlaubt": [...], "automatisch": [...]}``.
    #:
    #: ⚠️ **Nur im NEX-Betrieb gefuellt.** nexcrate nennt die erlaubten
    #: Aktionen je Problem selbst (N27), und sie sind dort die **einzige**
    #: Erlaubnis (Bauplan 6.6). Im ARR-Betrieb bleibt die Spalte leer; dort
    #: entscheidet Nexviews eigene Tabelle ``download_gruende``, weil Radarr
    #: und Sonarr nichts dergleichen sagen.
    aktionen: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    #: Woran eine Veraenderung erkannt wird: Zustand, Grund, Wortlaut, Rest.
    fingerabdruck: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    erstmals_gesehen: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    veraendert_am: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    zuletzt_gesehen: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    #: Seit wann er als haengend gilt. ``None`` heisst: wird noch beobachtet.
    haengt_seit: Mapped[datetime | None] = mapped_column(DateTime)


class DownloadVerlauf(Base):
    """Was mit haengenden Downloads geschah - erkannt, behoben, gemeldet.

    ⚠️ **Die Automatik sieht hier nach, bevor sie handelt.** Ohne Gedaechtnis
    entfernt sie denselben Film jede Runde, sucht neu, bekommt das naechste
    Sample und entfernt wieder - eine Schleife, die niemand bemerkt, bis der
    Indexer sperrt. Die Obergrenze je Film bzw. Folge zaehlt diese Zeilen.

    Bleibt stehen, wenn Anfrage oder Konto geloescht werden: Es ist ein
    Protokoll des Betriebs, keine Eigenschaft einer Person.
    """

    __tablename__ = "download_verlauf"
    __table_args__ = (Index("ix_download_verlauf_titel", "kennung", "arr_id", "am"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kennung: Mapped[str] = mapped_column(String(32), nullable=False)
    download_id: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    media_type: Mapped[str] = mapped_column(String(8), default="", nullable=False)
    arr_id: Mapped[int | None] = mapped_column(Integer)
    #: Sonarrs Episoden-Nummern. Daran erkennt die Automatik dieselbe Folge:
    #: Drei Folgen einer Serie, die zugleich haengen, sind kein Titel, der
    #: immer wieder haengt (``download_automatik._dieselbe_folge``).
    folgen_ids: Mapped[list | None] = mapped_column(JSON(none_as_null=True))
    titel: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    release: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    grund: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    #: ``erkannt``, ``gemeldet`` oder eine ``download_gruende.Aktion``.
    was: Mapped[str] = mapped_column(String(40), nullable=False)
    automatisch: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    #: Wer es von Hand ausgeloest hat. SET NULL: Der Eintrag bleibt, auch wenn
    #: das Konto geht.
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    #: Leer heisst: hat geklappt. Sonst die Fehler-Kennung.
    ergebnis: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    am: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class SpeicherVerlauf(Base):
    """Ein Messpunkt je Tag: wieviel belegt, wieviel frei.

    ⚠️ **Warum ueberhaupt ein Verlauf.** "Die Platte ist zu 91 Prozent voll"
    sagt einem Betreiber, dass er bald etwas tun muss - aber nicht, ob "bald"
    naechste Woche oder naechstes Jahr heisst. Genau diese Frage entscheidet,
    ob er heute Abend Platten bestellt oder es notiert. Zwei Punkte im Abstand
    von Wochen beantworten sie; ein Momentwert nie.

    **Ein Punkt je Tag, mehr nicht.** Feiner gaebe es nichts her: Ein Download
    von 60 GB ist auf einer 80-TB-Platte ein Ausschlag von 0,07 Prozent, und
    stuendliche Punkte waeren fast nur Rauschen. Grob gerechnet wird ohnehin
    ueber Wochen.

    Der Tag steht als Text (``2026-08-30``) und ist eindeutig - so kann ein
    Container, der fuenfmal am Tag neu startet, keine fuenf Punkte erzeugen.
    """

    __tablename__ = "speicher_verlauf"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tag: Mapped[str] = mapped_column(String(10), unique=True, nullable=False)
    belegt_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    frei_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    gemessen_am: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class WiedergabeSpitze(Base):
    """Wie viele Wiedergaben gleichzeitig liefen - je Viertelstunde die Spitze.

    ⚠️ **Die Spitze, nicht der Durchschnitt.** Die Frage dahinter ist "reicht
    meine Anlage", und die entscheidet sich am schlimmsten Moment: Wenn abends
    um acht vier Leute gleichzeitig schauen und drei davon umgerechnet werden,
    nuetzt es nichts, dass der Tagesdurchschnitt bei 0,3 liegt.

    ⚠️ **Je Viertelstunde, nicht je Messung.** Der Rundgang laeuft alle zwei
    Minuten; jede Messung zu speichern gaebe 720 Zeilen am Tag und 260.000 im
    Jahr - fuer eine Kurve, die man in Tagen liest. Eine Viertelstunde ergibt
    96 Zeilen am Tag und verliert nichts, was in dieser Frage zaehlt: Eine
    Spitze, die keine fuenfzehn Minuten dauert, ist keine Last, sondern ein
    Ausschlag.

    Der Zeitpunkt ist der **Beginn** des Abschnitts und eindeutig - so kann ein
    Container, der fuenfmal neu startet, keine fuenf Zeilen erzeugen.
    """

    __tablename__ = "wiedergabe_spitzen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    #: Beginn der Viertelstunde, als "2026-08-30 20:15".
    abschnitt: Mapped[str] = mapped_column(String(16), unique=True, nullable=False)
    gleichzeitig: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    #: Davon solche, die das **Bild** neu berechnen - die teuren.
    bild_umrechnungen: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    #: Summe der gemeldeten Bandbreiten in kBit/s, soweit die Anbieter sie nennen.
    bandbreite_kbit: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    gemessen_am: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, nullable=False
    )


class Qualitaetsprofil(Base):
    """Ein Profil, wie es in **Nexview** liegt - nicht in Radarr.

    ⚠️ **Der Unterschied traegt das ganze Modell.** Was hier steht, ist das
    Rezept: die Antworten aus dem Assistenten. Was in Radarr steht, ist eine
    *Kopie* davon auf einer Instanz - siehe ``QualitaetsprofilInstallation``.
    Deshalb kann dasselbe Profil auf mehreren Instanzen liegen und dort einen
    unterschiedlichen Stand haben, und deshalb ueberlebt es, wenn man es von
    einer Instanz wieder herunternimmt.
    """

    __tablename__ = "qualitaetsprofile"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    # "radarr" oder "sonarr" - ein Profil gehoert zu genau einem Dienst, weil
    # die Bausteine der beiden nichts gemeinsam haben (getrennte Kennungen).
    dienst: Mapped[str] = mapped_column(String(16), nullable=False)
    # Die Antworten des Assistenten. Bewusst als Ganzes: Aus ihnen laesst sich
    # das Profil jederzeit neu bauen, auch wenn sich die Uebersetzung aendert.
    rezept: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    erzeugt_am: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, nullable=False
    )
    aktualisiert_am: Mapped[datetime | None] = mapped_column(DateTime)

    installationen: Mapped[list[QualitaetsprofilInstallation]] = relationship(
        back_populates="profil", cascade="all, delete-orphan"
    )


class QualitaetsprofilInstallation(Base):
    """Eine Kopie eines Profils auf einer Instanz.

    ``profil_id_extern`` ist die Nummer, unter der es *drueben* liegt - ohne
    sie liesse sich spaeter nicht sagen, welches Profil in Radarr unseres ist.
    ``fingerabdruck`` haelt fest, was wir zuletzt geschrieben haben; daraus
    ergibt sich, ob jemand dort von Hand nachgebessert hat.
    """

    __tablename__ = "qualitaetsprofil_installationen"
    __table_args__ = (
        Index(
            "ix_qprofil_inst_eindeutig", "profil_id", "kennung", unique=True
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    profil_id: Mapped[int] = mapped_column(
        ForeignKey("qualitaetsprofile.id", ondelete="CASCADE"), nullable=False
    )
    kennung: Mapped[str] = mapped_column(String(32), nullable=False)
    profil_id_extern: Mapped[int | None] = mapped_column(Integer)
    fingerabdruck: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    # Welcher TRaSH-Stand beim Schreiben galt - fuer die Frage, ob es Neues gibt.
    trash_stand: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    geschrieben_am: Mapped[datetime | None] = mapped_column(DateTime)

    profil: Mapped[Qualitaetsprofil] = relationship(back_populates="installationen")


class Umbenennlauf(Base):
    """Ein Umbenennungslauf ueber den Bestand - so, dass er einen Abbruch ueberlebt.

    ⚠️ **Warum das in der Datenbank steht und nicht im Arbeitsspeicher.** Ein
    Lauf ueber mehrere tausend Titel dauert Minuten bis Stunden. Ein
    Container-Neustart, ein zugeklappter Deckel oder ein Absturz mittendrin
    hinterliesse sonst eine **halb umbenannte Bibliothek** - teils altes, teils
    neues Schema, und nirgends stuende, wo die Grenze verlaeuft. Genau das
    macht den Unterschied zwischen einem Werkzeug, das man auf 4000 Filme
    loslassen kann, und einem, das man besser nicht anfasst.

    ⚠️ **Warum das ueberhaupt geht: Umbenennen ist wiederholbar.** Ein Auftrag
    fuer eine Datei, die schon richtig heisst, tut nichts. Ein abgebrochenes
    Haeppchen darf deshalb einfach noch einmal laufen - es muss nicht auf den
    einzelnen Titel genau festgehalten werden, was schon erledigt ist.
    """

    __tablename__ = "umbenennlaeufe"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    #: Welche Instanz - zugleich der Schluessel, es gibt je Instanz hoechstens einen.
    kennung: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    #: "pruefen" | "umbenennen" | "fertig" | "fehler"
    schritt: Mapped[str] = mapped_column(String(16), default="pruefen", nullable=False)
    #: "radarr" | "sonarr" - beim Fortsetzen ist die Instanz nicht mehr zur Hand.
    dienst: Mapped[str] = mapped_column(String(16), default="radarr", nullable=False)
    #: Der Anzeigename ("Radarr FHD"). Ohne ihn stuende nach einem Neustart die
    #: Kennung im Fortschrittsbalken - technisch richtig, aber nicht der Name,
    #: den der Betreiber der Instanz gegeben hat.
    instanz: Mapped[str] = mapped_column(String(120), default="", server_default="", nullable=False)
    gesamt: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    erledigt: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    betroffen: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    #: Die Titelnummern, die noch drankommen. Leer heisst: nichts mehr offen.
    offen: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    beispiele: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    #: Wurde dieser Lauf nach einem Abbruch wieder aufgenommen? Gehoert in die
    #: Oberflaeche - sonst wirkt ein Lauf, der ploetzlich weiterlaeuft, wie ein
    #: Fehler.
    fortgesetzt: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    begonnen_am: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    beruehrt_am: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class MediaRequest(Base):
    __tablename__ = "media_requests"
    __table_args__ = (
        Index("ix_media_requests_user", "user_id"),
        Index("ix_media_requests_lookup", "media_type", "tmdb_id"),
        Index("ix_media_requests_status", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )

    media_type: Mapped[MediaType] = mapped_column(enum_column(MediaType), nullable=False)
    # In welcher Fassung ist der Titel gewuenscht? Die Kennung aus
    # ``fassungen`` (``radarr-standard``, spaeter nexcrates ``v_...``). Bis zum
    # Fassungsmodell stand hier die Stufe; ``tier`` ist jetzt eine Ableitung.
    # Leer nur in einer Datenbank, die noch vor der Wanderung steht.
    fassung_kennung: Mapped[str | None] = mapped_column(String(32), index=True)
    # Unter welchem Betrieb die Anfrage entstand (``arr``/``nex``). Aendert
    # sich nie, auch nicht beim Umschalten: Es ist ihre Herkunft.
    beschaffung: Mapped[str] = mapped_column(String(8), default="arr", nullable=False)
    tmdb_id: Mapped[int] = mapped_column(Integer, nullable=False)
    tvdb_id: Mapped[int | None] = mapped_column(Integer)  # nur Serien, fuer Sonarr

    # Nur bei Serien: die angefragte Staffel. NULL bedeutet "ganze Serie" - so
    # bleiben alle bisherigen Anfragen unveraendert gueltig.
    season: Mapped[int | None] = mapped_column(Integer)
    # Nur zusammen mit ``season``: die angefragten Folgen als sortierte Liste
    # von Folgennummern ("Folgen-Paket"). NULL bedeutet "die ganze Staffel" -
    # alle bisherigen Anfragen bleiben unveraendert gueltig, und die Spalte
    # wandert als leere-erlaubte Spalte von selbst ein.
    #
    # ⚠️ Ein Paket ist eine **feste Liste**: Es folgt keinem Nachschub, und
    # ``monitor_future`` ist fuer Pakete immer aus. Je Folge gibt es hoechstens
    # einen laufenden Besitzer je Stufe - dafuer sorgt ``find_active``. Nur so
    # bleibt beim Loeschen und beim Speicher-Zurechnen eindeutig, wem eine
    # Datei gehoert.
    #
    # ``none_as_null``: Ein ausdrueckliches ``None`` soll SQL-``NULL`` sein,
    # nicht der JSON-Text "null" - sonst greift ``episodes IS NULL`` in den
    # Abfragen nicht, und eine Staffel-Anfrage saehe aus wie ein Paket.
    episodes: Mapped[list | None] = mapped_column(JSON(none_as_null=True))

    title: Mapped[str] = mapped_column(String(300), nullable=False)
    # Trotz des Namens die **fertige Adresse**, nicht der Pfad-Teil von
    # TMDB: gespeichert wird ``item.poster_url``. Wer hier noch ein
    # ``image_url()`` herumlegt, bekommt das Praefix zweimal - genau das
    # ist zweimal passiert.
    poster_path: Mapped[str | None] = mapped_column(String(255))
    release_date: Mapped[str | None] = mapped_column(String(10))

    status: Mapped[RequestStatus] = mapped_column(
        enum_column(RequestStatus), default=RequestStatus.pending_approval, nullable=False
    )

    quality_profile_id: Mapped[int | None] = mapped_column(Integer)
    quality_profile_name: Mapped[str | None] = mapped_column(String(120))
    # Ein Qualitaetsprofil kann 2160p zulassen, auch innerhalb einer
    # Standard-Instanz - die Fassung (``fassung_kennung``, ``tier``) sagt das
    # nicht. Ohne dieses eigene Feld saehe eine solche Anfrage in jeder Liste
    # wie eine gewoehnliche Standard-Anfrage aus.
    #
    # ⚠️ **``server_default`` ist hier Pflicht, nicht Geschmack** (wie bei
    # ``MediaServerConnection.arr_api_key``). ``default=False`` kennt nur
    # SQLAlchemy; ein rohes ``INSERT``, das diese Spalte nicht nennt - etwa
    # ein alter Wanderungsschritt, der eine Zeile im Stil einer aelteren
    # Nexview-Version schreibt -, liefe sonst gegen ``NOT NULL``.
    quality_profile_uhd: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("0"), nullable=False
    )
    root_folder_path: Mapped[str | None] = mapped_column(String(500))
    arr_id: Mapped[int | None] = mapped_column(Integer)  # ID in Radarr/Sonarr

    @property
    def arr_linked(self) -> bool:
        """Haengt an dieser Anfrage wirklich ein Eintrag in Radarr/Sonarr?

        ⚠️ **Die Frage entscheidet, was "Abbrechen" anrichtet.** Ohne
        ``arr_id`` ueberspringt ``requests_service.cancel`` Radarr und Sonarr
        ganz - es wird nichts entfernt und keine Datei geloescht. Der
        Rueckfrage-Dialog drohte trotzdem mit beidem, und zwar immer. Siehe
        ``schemas_requests.RequestPublic.arr_linked``.
        """
        return self.arr_id is not None

    @property
    def fassung(self) -> str:
        """Die Kennung der Fassung unter dem Namen, den die Antwort traegt.

        Gespeichert wird sie als ``fassung_kennung``; ``RequestPublic.fassung``
        und jede Stelle, die Felder ueber ihren Namen holt, findet sie so.
        """
        return self.fassung_kennung

    @property
    def tier(self) -> str:
        """Die Stufe (``standard``/``uhd``) als Ableitung aus der Fassung.

        Bleibt fuer ``/api/v1`` (``RequestPublic.tier`` ist zugesagt, Bauplan
        Abschnitt 12) und den ARR-Weg hinter der Grenze; geschrieben wird sie
        nicht.
        """
        return _stufe_der_fassung(self.fassung_kennung)

    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime)
    rejection_reason: Mapped[str | None] = mapped_column(Text)

    # Welche Regel hat ueber diese Anfrage entschieden? ``None`` heisst: keine
    # hat gegriffen, es galt die Einstellung am Konto.
    #
    # ⚠️ **SET NULL, nicht CASCADE.** Wird eine Regel geloescht, bleibt die
    # Anfrage stehen - sie ist ein Vorgang und keine Eigenschaft der Regel. Der
    # Grund im Text bleibt ebenfalls lesbar; nur der Verweis faellt weg.
    regel_id: Mapped[int | None] = mapped_column(
        ForeignKey("regeln.id", ondelete="SET NULL")
    )

    #: Geht dieser Titel auf den Hausbestand, statt dem Anfragenden zugerechnet
    #: zu werden?
    #:
    #: ⚠️ **Der Merker steht hier und nicht an der Regel.** Wer ihn an der
    #: Regel naehme, wuerde die Zurechnung rueckwirkend verschieben, sobald
    #: jemand die Regel aendert: Titel, die vor Monaten bewusst aufs Haus
    #: gingen, laegen ploetzlich bei ihren Anfragenden. Eine Entscheidung, die
    #: einmal gefallen ist, gehoert an den Vorgang.
    hausbestand: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    #: Kam diese Anfrage ueber "trotzdem fragen" zurueck, nachdem eine Regel
    #: sie abgelehnt hatte?
    #:
    #: ⚠️ **Der Entscheider muss das sehen.** Sonst liegt vor ihm eine ganz
    #: gewoehnliche wartende Anfrage, und dass das Haus dagegen eine Regel hat,
    #: erfaehrt er nicht. Er soll nicht gehindert werden - er soll es wissen.
    #:
    #: Ein eigener Merker und keine Ableitung aus ``regel_id``: Eine Regel
    #: laesst sich von "ablehnen" auf "freigeben" umstellen, und dann saehe
    #: jede von ihr freigegebene Anfrage rueckwirkend so aus, als waere sie
    #: erzwungen worden.
    trotzdem_gefragt: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # Kam diese Anfrage von der Merkliste statt von einem Klick? Der
    # Entscheider soll das sehen: Niemand hat sich diesen Titel im Einzelnen
    # ueberlegt, und das aendert, wie genau man hinschaut.
    from_watchlist: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Hat ein Elternteil diese Anfrage fuer eines seiner Kinder gestellt?
    #
    # Reine Auskunft fuer die Anzeige ("Jonas (fuer Lena)") - an den Rechten
    # aendert sie nichts. Die Anfrage gehoert dem Elternteil, mit seinem
    # Kontingent und seinem Freigabeweg; das ist der ganze Sinn des Aufbaus.
    #
    # ``SET NULL``: Wird das Kinderkonto geloescht, bleibt die Anfrage stehen -
    # die Datei liegt ja weiter beim Elternteil.
    for_child_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    # Sollen kuenftige Staffeln automatisch mitkommen?
    #
    # Muss die Freigabe ueberleben: Die Uebergabe an Sonarr passiert erst dort,
    # unter Umstaenden Tage spaeter. Staende der Wunsch nur in der Maske, waere
    # er bis dahin verloren.
    #
    # ⚠️ Standard **false**. Frueher steckte "auch kuenftige" stillschweigend in
    # jeder Anfrage ueber die ganze Serie (Sonarr: ``monitor: "all"``) - ein
    # Blankoscheck ueber Speicher, den zum Zeitpunkt der Anfrage niemand
    # beziffern kann.
    monitor_future: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    requested_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime)
    # --- "Laedt gerade" -----------------------------------------------------
    # Reine Anzeige aus der Warteschlange von Radarr/Sonarr: Prozent (0-100),
    # solange etwas vom Angefragten dort liegt, sonst None. Gesetzt und
    # geloescht vom Rundgang. ⚠️ Bewusst KEIN eigener RequestStatus: Der
    # Download kann jederzeit scheitern und neu anlaufen - ein Status, der
    # zwischen "searching" und "laedt" hin- und herspraenge, wuerde Verlauf
    # und Meldungen fluten. Das Wort auf der Pille wechselt, der Zustand nicht.
    laedt_fortschritt: Mapped[int | None] = mapped_column(Integer)
    laedt_seit: Mapped[datetime | None] = mapped_column(DateTime)
    # "Import haengt": der Grund als Kennung (``services/download_gruende``),
    # solange ein Download zu dieser Anfrage in Radarr/Sonarr festsitzt. Gesetzt
    # und geloescht vom Rundgang, genau wie ``laedt_fortschritt`` daneben.
    # ⚠️ Nur in der Liste der Entscheider (``RequestWithUser``), nicht in
    # ``RequestPublic``: Das ist auch die Antwort von ``/api/v1``, und deren
    # Form ist zugesagt (``test_v1_zusage``).
    import_haengt: Mapped[str | None] = mapped_column(String(40))
    error_message: Mapped[str | None] = mapped_column(Text)
    # ⚠️ **Derselbe Inhalt noch einmal - als Kennung statt als Satz.**
    #
    # ``error_message`` ist ein fertiger **deutscher** Satz. Er steht Wochen
    # spaeter im Verlauf, lange nachdem die Antwort weg ist, die ihn erzeugt
    # hat - und stand dort auch dann auf Deutsch, wenn die Oberflaeche auf
    # Englisch lief. Alle anderen Meldungen nehmen den Weg ueber ``meldungen``
    # und werden vorn gebaut; diese eine nicht, weil sie gespeichert wird.
    #
    # Hier liegt deshalb dieselbe Form wie in einer Fehlerantwort:
    # ``{"code": ..., "message": ..., ...Werte}``. Das Frontend baut den Satz
    # damit in der eingestellten Sprache - und faellt auf ``message`` zurueck,
    # solange eine Uebersetzung fehlt oder die Anfrage aelter ist als diese
    # Spalte. ``error_message`` bleibt genau dafuer stehen.
    error_detail: Mapped[dict | None] = mapped_column(JSON)

    # Rueckmeldung des Anfragenden zur Qualitaet des Downloads (0-5 Sterne).
    # Administratoren bewerten nicht - sie antworten nur darauf.
    rating: Mapped[int | None] = mapped_column(Integer)
    feedback: Mapped[str | None] = mapped_column(Text)
    rated_at: Mapped[datetime | None] = mapped_column(DateTime)
    # Gilt die Bewertung noch der Datei, die jetzt dort liegt?
    #
    # Wird gesetzt, wenn Radarr oder Sonarr ein besseres Release nachschieben.
    # Die Bewertung bleibt bewusst **stehen** - sie zu loeschen verloere die
    # Information. Sie zaehlt nur nicht mehr in der Auswertung mit und traegt
    # in der Liste einen Hinweis.
    rating_outdated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Wie gross die Datei beim letzten Nachsehen war.
    #
    # Daran erkennt der Status-Poller eine Aufwertung: Radarr und Sonarr laden
    # weiter, bis das Qualitaetsprofil erreicht ist, und aus 5 GB werden 50.
    # Bewusst **hier** und nicht in der Speichermessung - die ist abschaltbar,
    # und eine Bewertung veraltet auch dann, wenn niemand Kontingente fuehrt.
    # Kostet keinen zusaetzlichen Aufruf: Der Poller fragt Radarr ohnehin, und
    # die Groesse steht in derselben Antwort.
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)

    feedback_reply: Mapped[str | None] = mapped_column(Text)
    replied_at: Mapped[datetime | None] = mapped_column(DateTime)
    replied_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    user: Mapped[User] = relationship(back_populates="requests", foreign_keys=[user_id])
    approver: Mapped[User | None] = relationship(foreign_keys=[approved_by])
    #: Das Kind, dessen Wunsch dahintersteckt - falls es noch existiert.
    #: ``SET NULL`` beim Loeschen, deshalb ist ``None`` ein normaler Zustand
    #: und kein Fehler.
    for_child: Mapped[User | None] = relationship(foreign_keys=[for_child_id])

    #: Die Regel, die entschieden hat - falls es sie noch gibt.
    regel: Mapped[Regel | None] = relationship(foreign_keys=[regel_id])

    @property
    def regel_name(self) -> str | None:
        """Welche Regel entschieden hat - als Name, nicht als Nummer.

        ⚠️ **Damit niemand die Leiter im Kopf haben muss.** Bei einer Anfrage,
        die von selbst freigegeben oder abgelehnt wurde, ist die naechste Frage
        immer "warum?". Ohne diesen Namen ist sie nicht zu beantworten: Regeln
        lassen sich aendern und loeschen, die Anfrage bleibt.

        ``None`` heisst "keine Regel" - entweder hat keine gepasst, oder die,
        die es tat, ist geloescht. Beides ist eine Aussage und keine Luecke.
        """
        return self.regel.name if self.regel is not None else None

    @property
    def darf_trotzdem_fragen(self) -> bool:
        """Darf der Anfragende diese Ablehnung an den Entscheider weiterreichen?

        Nur bei einer Ablehnung **durch eine Regel**, nur wenn die Regel den
        Haken traegt, und **nur einmal**. Eine Ablehnung von Hand bleibt eine
        Ablehnung: Da hat ein Mensch entschieden, den man ohnehin ansprechen
        kann.

        ⚠️ **Genau einmal, und das ist der Kern.** Beim Ausprobieren kam eine
        Anfrage ueber "trotzdem" beim Entscheider an, der lehnte sie von Hand
        ab - und der Knopf stand wieder da. ``regel_id`` bleibt ja am Vorgang,
        und der Zustand war wieder ``rejected``. Damit haette derselbe Mensch
        beliebig oft nachfassen koennen, gegen die ausdrueckliche Entscheidung
        eines anderen. Ein Nein von Hand steht ueber der Einladung der Regel.
        """
        return (
            self.status == RequestStatus.rejected
            and not self.trotzdem_gefragt
            and self.regel is not None
            and self.regel.trotzdem_fragen
        )

    @property
    def approved_by_name(self) -> str | None:
        """Wer freigegeben hat - als Name, nicht als Nummer.

        Fuer den Verlauf an der eigenen Anfrage. Der Anfragende darf die
        Benutzerliste nicht abrufen, koennte eine Kennung also nicht
        aufloesen; deshalb loest der Server sie auf.

        ``None`` heisst "niemand von Hand" - bei automatischer Freigabe gibt
        es keinen Entscheider, und das ist eine Aussage, keine Luecke.
        """
        if self.approver is None:
            return None
        return self.approver.display_name or self.approver.username


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notifications_user_unread", "user_id", "is_read"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    request_id: Mapped[int | None] = mapped_column(
        ForeignKey("media_requests.id", ondelete="CASCADE")
    )
    # Damit die Glocke direkt ins Ticket fuehrt statt nur auf die Liste.
    ticket_id: Mapped[int | None] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE")
    )
    type: Mapped[NotificationType] = mapped_column(enum_column(NotificationType), nullable=False)
    # Uebersetzungsschluessel + Titel, damit die Meldung in DE/EN dargestellt werden kann
    message_key: Mapped[str] = mapped_column(String(64), nullable=False)
    message_title: Mapped[str | None] = mapped_column(String(300))
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    # --- Postausgang -------------------------------------------------------
    # Ob eine Mail rausgehen soll, entscheidet sich beim Anlegen; verschickt
    # wird sie erst danach im Hintergrund. Zwei Gruende: ein Mailserver kann
    # Sekunden brauchen oder gar nicht antworten - daran darf kein Klick
    # haengen. Und ein Neustart mitten im Versand verliert nichts, weil der
    # Auftrag in der Datenbank steht.
    mail_pending: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    mail_sent_at: Mapped[datetime | None] = mapped_column(DateTime)
    mail_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    user: Mapped[User] = relationship(back_populates="notifications")
    # ⚠️ Nur, damit die **Staffel** mitreist. Ohne sie sind fuenf
    # Staffelanfragen derselben Serie fuenf Meldungen mit identischem Text -
    # gemeldet als "ohne die Info, dass das nur eine Folge ist und welche".
    # ``selectin`` statt Nachladen je Zeile: Die Glocke holt dreissig auf
    # einmal.
    request: Mapped[MediaRequest | None] = relationship(lazy="selectin")

    @property
    def season(self) -> int | None:
        """Staffel der zugehoerigen Anfrage, sofern es eine ist."""
        return self.request.season if self.request is not None else None

    @property
    def episodes(self) -> list | None:
        """Folgen-Paket der zugehoerigen Anfrage - aus demselben Grund wie
        die Staffel: Zwei Pakete derselben Staffel muessen sich in der Glocke
        unterscheiden lassen."""
        return self.request.episodes if self.request is not None else None


class ChannelKind(str, enum.Enum):
    """Serverseitige Benachrichtigungskanaele.

    Serverseitig heisst: vom Administrator eingerichtet, mit genau einem Ziel
    fuer die ganze Installation. Sie haben keinen Empfaenger im Sinne eines
    Benutzers - deshalb haengen sie an einem *Ereignis*, nicht an einer
    ``Notification``. Die persoenlichen Wege (Glocke, E-Mail) bleiben davon
    unberuehrt.
    """

    ntfy = "ntfy"
    gotify = "gotify"
    email = "email"
    telegram = "telegram"
    discord = "discord"
    webhook = "webhook"
    apprise = "apprise"
    # ⚠️ **Die eine Art, die kein Administrator einrichtet.** Ein Web-Push-Ziel
    # ist ein Browser, der sich selbst angemeldet hat; es gehoert immer einem
    # Menschen (``user_id``) und bekommt, was ihn angeht, gefiltert ueber die
    # ``push_*``-Haken an seinem Konto. Die Kanalverwaltung weist die Art ab.
    webpush = "webpush"
    # Die zweite, die sich selbst anmeldet: ein iPhone oder iPad mit der eigenen
    # App (``services/app_push.py``). Anders als beim Browser haengt die Auswahl
    # am **Geraet** (``ChannelTarget.events``), nicht an den Haken des Kontos.
    app = "app"


class ChannelTarget(Base):
    """Ein eingerichtetes Ziel eines serverseitigen Kanals.

    Eine eigene Tabelle statt flacher Einstellungsschluessel, weil es je Dienst
    **mehrere** davon geben soll: ein Gotify-Postfach fuer die Entscheider,
    eines fuer den Betreiber, ein ntfy-Topic fuer die Familie.

    ``name`` ist frei gewaehlt und steht auf der Kachel in den Einstellungen -
    "Handy Jonas" sagt mehr als eine Serveradresse.

    Nicht jeder Dienst nutzt jedes Feld: Gotify kennt kein Topic, ntfy kein
    Anwendungs-Token. Eine Tabelle je Dienst waere sauberer und kostete fuer
    jeden neuen Dienst eine weitere Tabelle samt Migration - bei einer Handvoll
    Feldern ueberwiegt das Gemeinsame.

    ``token`` und ``password`` liegen verschluesselt wie die uebrigen
    Geheimnisse und verlassen den Server nie im Klartext.
    """

    __tablename__ = "channel_targets"
    __table_args__ = (
        Index("ix_channel_targets_kanal", "channel"),
        # Der Postausgang fragt bei jeder persoenlichen Meldung: hat dieser
        # Mensch ein Ziel? Ohne den Index waere das ein Tabellendurchlauf je
        # Benachrichtigung.
        Index("ix_channel_targets_besitzer", "user_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    channel: Mapped[ChannelKind] = mapped_column(enum_column(ChannelKind), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)

    # Manche Dienste haben zwei Ebenen. Bei ntfy ist die Instanz der Server
    # (Adresse und Anmeldung) und das Topic das eigentliche Postfach - eine
    # Instanz traegt beliebig viele davon. Bei Gotify ist die Application
    # schon das Postfach; dort bleibt es bei einer Ebene und ``parent_id``
    # leer.
    #
    # Bewusst dieselbe Tabelle mit Selbstbezug statt zweier: Beide Ebenen
    # haben dieselben Felder, nur an unterschiedlichen Stellen gefuellt, und
    # der Postausgang verweist so weiterhin auf genau eine Tabelle.
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("channel_targets.id", ondelete="CASCADE")
    )

    # ⚠️ **Wem gehoert dieses Ziel?** ``None`` heisst: dem Haus.
    #
    # Ein Ziel ohne Besitzer ist ein geteiltes Postfach - eine Gotify-Anwendung
    # fuer die Entscheider, ein ntfy-Topic fuer die Familie. Was dort landet,
    # sieht jeder, der es abonniert hat, und deshalb sind die Texte dazu als
    # Durchsage geschrieben: Sie nennen den Titel, nie die Person.
    #
    # Ein Ziel **mit** Besitzer ist das Gegenteil: Es bekommt genau das, was
    # diese eine Person auch in ihrer Glocke sieht, und der Text darf "deine
    # Anfrage" sagen. Angelegt wird so eines nicht von Hand, sondern von einer
    # Anbindung ueber ``/api/v1/me/push`` - deshalb steht es auch nicht in der
    # Kanalverwaltung, sondern bei den Schluesseln des Besitzers.
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )

    # Mit welchem Schluessel wurde es angemeldet?
    #
    # ⚠️ **Der Bezug ist kein Beiwerk, sondern die Sollbruchstelle.** Wer einen
    # Schluessel widerruft, will damit eine Anbindung abschalten. Bliebe das
    # Ziel stehen, funkte Nexview weiter an ein Home Assistant, dessen Zugang
    # gerade gesperrt wurde - und niemand wuesste, warum dort noch etwas
    # ankommt. ``ondelete=CASCADE`` raeumt es deshalb mit ab.
    api_key_id: Mapped[int | None] = mapped_column(
        ForeignKey("api_keys.id", ondelete="CASCADE"), index=True
    )

    url: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    topic: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    address: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    subject: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    # ⚠️ **Ein Geraet der eigenen App** (``ChannelKind.app``) belegt diese Spalten
    # anders, damit es ohne neue Tabelle auskommt: ``topic`` ist die Kennung des
    # Geraets, ``password`` das versiegelte Ticket fuer das Relay, ``address``
    # die Pruefsumme davon (Tickets sind verschluesselt nicht vergleichbar) und
    # ``token`` der oeffentliche Schluessel des Geraets, ein Geheimnis ist er
    # nicht. Abgemeldet heisst: Ticket und Schluessel leer, ``verified`` aus; die
    # Zeile bleibt, denn an ihr haengt die Auswahl.
    #
    # Telegram: der Chat und - bei Gruppen mit Themen - das Thema darin.
    chat_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    thread_id: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    # Ja/Nein als Text, weil die Zielverwaltung alle Felder als Text
    # durchreicht. Ein eigener Wahrheitswert waere hier die Ausnahme, die
    # jede Schleife darueber gesondert behandeln muesste.
    silent: Mapped[str] = mapped_column(String(8), default="", nullable=False)
    auth: Mapped[str] = mapped_column(String(16), default="none", nullable=False)
    username: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    password: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    token: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    language: Mapped[str] = mapped_column(String(5), default="de", nullable=False)

    # Voruebergehend stillgelegt? Ein Ziel abzuschalten muss moeglich sein,
    # ohne es wegzuwerfen - im Urlaub, waehrend eines Umbaus, zum Eingrenzen
    # eines Fehlers. Wer stattdessen loescht, tippt hinterher alles neu ein.
    #
    # Bei ntfy zieht eine stillgelegte Instanz ihre Topics mit: Ohne Adresse
    # und Anmeldung koennten sie ohnehin nichts ausrichten.
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # Wurde eine Testnachricht verschickt **und** der Code daraus eingetippt?
    # Erst dann darf hier etwas herausgehen. Ein HTTP 200 vom Push-Dienst
    # heisst nur "angenommen", nicht "angekommen".
    verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # Worueber soll dieses Ziel informieren, und wie dringend?
    #
    # ``{"request_pending": "high"}`` - was nicht drinsteht, ist aus. Bewusst
    # eine Spalte statt zweier je Meldung: die Liste der Meldungen waechst,
    # die Tabelle soll es nicht.
    #
    # Bei einem Geraet der eigenen App die Auswahl dort: ``{"watch": true}``.
    events: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)

    # Bei einem Geraet der eigenen App die **letzte** Anmeldung, nicht die erste:
    # Es meldet sich bei jedem Start, und wer zu viele hat, verliert das am
    # laengsten nicht gemeldete (``app_push.HOECHSTENS``).
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    parent: Mapped[ChannelTarget | None] = relationship(
        remote_side=[id], back_populates="children"
    )
    children: Mapped[list[ChannelTarget]] = relationship(
        back_populates="parent", cascade="all, delete-orphan"
    )


class ChannelMessage(Base):
    """Postausgang der serverseitigen Kanaele - eine Zeile je Ereignis und Ziel.

    Warum ueberhaupt eine Warteschlange? Aus demselben Grund wie beim
    Mailversand: ein Push-Dienst kann Sekunden brauchen oder gar nicht
    antworten, und daran darf kein Klick auf "Freigeben" haengen. Steht der
    Auftrag in der Datenbank, ueberlebt er auch einen Neustart mitten im
    Versand.

    Bewusst **eine Zeile je Ereignis**, nicht je Empfaenger: ``notify`` legt
    fuer eine wartende Anfrage eine Meldung pro Entscheider an. Haengte der
    Kanal daran, stuende dieselbe Nachricht bei drei Administratoren dreimal
    im selben Topic.

    Der Inhalt wird nicht gespeichert, sondern beim Versand aus ``request``
    bzw. ``ticket`` erzeugt - so wie es ``mail_outbox`` auch macht. Sonst
    haette man denselben Text zweimal in der Datenbank, einmal davon veraltet.
    """

    # Benannt wie das Modul, das ihn abarbeitet. Der frueher hier stehende
    # Name "channel_messages" stammt aus der Fassung ohne mehrere Ziele; da
    # 0.12.0 nie veroeffentlicht wurde, gibt es ihn nur auf
    # Entwicklungsrechnern - dort bleibt die alte Tabelle ungenutzt liegen und
    # kann bei Gelegenheit von Hand weg.
    __tablename__ = "channel_outbox"
    # Der Postausgang fragt immer dasselbe: was ist noch nicht raus?
    __table_args__ = (Index("ix_channel_outbox_offen", "sent_at", "attempts"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    channel: Mapped[ChannelKind] = mapped_column(enum_column(ChannelKind), nullable=False)
    # An welches der eingerichteten Ziele. Verschwindet das Ziel, verschwinden
    # auch seine offenen Auftraege - sie haetten kein Gegenueber mehr.
    target_id: Mapped[int] = mapped_column(
        ForeignKey("channel_targets.id", ondelete="CASCADE"), nullable=False
    )
    type: Mapped[NotificationType] = mapped_column(enum_column(NotificationType), nullable=False)
    # Titel des Mediums bzw. Betreff des Tickets - fuer den Fall, dass der
    # Bezug zwischenzeitlich geloescht wurde.
    #
    # An ein Geraet der eigenen App steht davor, um welchen Titel es geht:
    # ``movie:438631|Dune``, ohne Bezug ``|Dune`` (``app_push.einpacken``). Die App
    # oeffnet ihn beim Tippen, und an einer Vormerkung haengt keine Anfrage.
    title: Mapped[str | None] = mapped_column(String(300))
    request_id: Mapped[int | None] = mapped_column(
        ForeignKey("media_requests.id", ondelete="CASCADE")
    )
    ticket_id: Mapped[int | None] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE")
    )

    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime)
    # Der letzte Fehlschlag im Klartext. Steht in den Einstellungen neben dem
    # Test-Knopf - ohne ihn merkt niemand, dass seit Wochen nichts durchgeht.
    last_error: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class TicketStatus(str, enum.Enum):
    open = "open"
    in_progress = "in_progress"
    closed = "closed"


class Ticket(Base):
    """Ein Anliegen eines Benutzers an den Administrator.

    Abgrenzung zur **Rueckmeldung** an einer Anfrage (``MediaRequest.rating`` /
    ``feedback`` / ``feedback_reply``): die klebt an einem heruntergeladenen
    Titel und endet nach einer Antwort. Ein Ticket ist ein Gespraech mit
    beliebig vielen Beitraegen und einem Zustand - fuer alles, was keinen
    fertigen Download betrifft ("ich komme nicht rein", "warum ist X
    gesperrt"). Beide bleiben nebeneinander bestehen; so bewusst entschieden.

    Sehen darf ein Ticket nur, wem es gehoert - und der Administrator. Ein
    Entscheider ist hier ausdruecklich **kein** Administrator: er entscheidet
    ueber Anfragen, liest aber nicht die Post der anderen.
    """

    __tablename__ = "tickets"
    __table_args__ = (Index("ix_tickets_user_status", "user_id", "status"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[TicketStatus] = mapped_column(
        enum_column(TicketStatus), default=TicketStatus.open, nullable=False
    )

    # --- Optionaler Bezug zu einem Titel ----------------------------------
    # Aus "Problem melden" auf der Detailseite. Der Name wird mitgespeichert -
    # wie bei ``Blocked`` -, damit die Uebersicht ohne eine TMDB-Abfrage je
    # Ticket auskommt.
    media_type: Mapped[MediaType | None] = mapped_column(enum_column(MediaType))
    tmdb_id: Mapped[int | None] = mapped_column(Integer)
    media_title: Mapped[str | None] = mapped_column(String(300))

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime)

    # Wer zuletzt geschrieben hat. Steht hier, damit die Uebersicht nicht fuer
    # jede Zeile den ganzen Verlauf nachladen muss, nur um "wartet auf dich"
    # anzuzeigen.
    last_reply_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_reply_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )

    user: Mapped[User] = relationship(foreign_keys=[user_id])
    messages: Mapped[list[TicketMessage]] = relationship(
        back_populates="ticket",
        cascade="all, delete-orphan",
        order_by="TicketMessage.created_at",
    )


class TicketMessage(Base):
    """Ein Beitrag in einem Ticket."""

    __tablename__ = "ticket_messages"
    __table_args__ = (Index("ix_ticket_messages_ticket", "ticket_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ticket_id: Mapped[int] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False
    )
    # SET NULL wie bei ``Blocked.blocked_by``: der Verlauf ueberlebt ein
    # geloeschtes Konto. Ein Gespraech mit Luecken waere unlesbar.
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    # Ein Feld statt eines Kennzeichens: es beantwortet "wurde bearbeitet?"
    # *und* "wann?". NULL heisst unveraendert.
    edited_at: Mapped[datetime | None] = mapped_column(DateTime)

    ticket: Mapped[Ticket] = relationship(back_populates="messages")
    author: Mapped[User | None] = relationship(foreign_keys=[user_id])


class Favorite(Base):
    """Ein Titel, den ein Benutzer mit dem Herz markiert hat.

    Grundlage fuer die kuratierten Empfehlungen: was jemand mag, sagt mehr
    ueber seinen Geschmack als das, was er zufaellig angefragt hat.
    """

    __tablename__ = "favorites"
    __table_args__ = (
        # Zweimal dasselbe zu markieren ergibt keinen Sinn - und wuerde die
        # Empfehlungen doppelt gewichten.
        UniqueConstraint("user_id", "media_type", "tmdb_id", name="uq_favorite"),
        Index("ix_favorites_user", "user_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    media_type: Mapped[MediaType] = mapped_column(enum_column(MediaType), nullable=False)
    tmdb_id: Mapped[int] = mapped_column(Integer, nullable=False)

    # Nur zur Anzeige der eigenen Favoritenliste - erspart eine TMDB-Abfrage
    # pro Eintrag, nur um den Namen zu kennen.
    title: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    poster_url: Mapped[str | None] = mapped_column(String(500))

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class FavoritePerson(Base):
    """Eine Person, die ein Benutzer mit dem Herz markiert hat.

    Bewusst eine eigene Tabelle statt einer Erweiterung von ``Favorite``:
    Personen haben keine Altersfreigabe und keinen Bibliothekszustand, und die
    ganze Logik dort (Alterspruefung, Radarr/Sonarr-Abgleich) traefe auf sie
    nicht zu. Getrennt bleibt beides klar.

    Grundlage - wie bei den Titel-Favoriten - fuer die kuratierten
    Empfehlungen: aus gemerkten Schauspielern kommen deren bekannteste Filme.
    """

    __tablename__ = "favorite_people"
    __table_args__ = (
        UniqueConstraint("user_id", "person_id", name="uq_favorite_person"),
        Index("ix_favorite_people_user", "user_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    person_id: Mapped[int] = mapped_column(Integer, nullable=False)

    # Nur zur Anzeige der eigenen Liste - erspart eine TMDB-Abfrage je Eintrag.
    name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    photo_url: Mapped[str | None] = mapped_column(String(500))
    # Hauptfach laut TMDB (Acting/Directing/Writing) - fuer die Anzeige.
    department: Mapped[str] = mapped_column(String(40), default="", nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class TitleRating(Base):
    """Wie jemand die Qualitaet eines vorhandenen Titels beurteilt.

    ⚠️ **Am Titel, nicht an der Anfrage** - und das ist der ganze Punkt.

    Bis 0.19 hing die Bewertung an ``MediaRequest``. Daraus folgte, dass nur
    der Besteller urteilen durfte: Wer denselben Film zwei Wochen spaeter sah
    und merkte, dass die Tonspur fehlt, hatte keine Moeglichkeit, es zu sagen.
    Dabei geht es hier nicht um Geschmack - dafuer gibt es das Herz -, sondern
    um die **Datei**, und die beurteilt jeder gleich gut, der sie gesehen hat.

    Bewusst **kein** Gatter ueber den Gesehen-Stand. Der sagt aus, dass jemand
    den *Titel* gesehen hat, nicht *diese Datei*: Nach einer Aufwertung durch
    Radarr bleibt der Haken stehen, obwohl die alte Fassung gemeint war. Als
    Nachweis taugt er also nicht. Stattdessen haengt die Gueltigkeit an der
    Datei selbst - siehe ``file_size_bytes``.

    **Je Staffel, nicht je Serie.** Die Dateien liegen staffelweise, die
    Qualitaet unterscheidet sich staffelweise, und die Anfragen sind es schon.
    Eine Serie als Ganzes zu bewerten hiesse, ueber zehn verschiedene Dateien
    ein Urteil zu faellen. ``season`` ist ``None`` bei Filmen.
    """

    __tablename__ = "title_ratings"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "media_type", "tmdb_id", "season", name="uq_title_rating"
        ),
        Index("ix_title_ratings_titel", "media_type", "tmdb_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    media_type: Mapped[MediaType] = mapped_column(enum_column(MediaType), nullable=False)
    tmdb_id: Mapped[int] = mapped_column(Integer, nullable=False)
    season: Mapped[int | None] = mapped_column(Integer)

    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)

    # Nur zur Anzeige in der Uebersicht des Betreibers - erspart eine
    # TMDB-Abfrage je Zeile. Dasselbe Vorgehen wie bei ``Blocked``.
    title: Mapped[str] = mapped_column(String(300), default="", nullable=False)

    # Die Antwort des Administrators. Steht hier und nicht in einem Verlauf:
    # Eine Rueckmeldung ist keine Unterhaltung - wer weiterreden will, macht
    # ein Ticket auf.
    reply: Mapped[str | None] = mapped_column(Text)
    replied_at: Mapped[datetime | None] = mapped_column(DateTime)
    replied_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )

    # Wie gross die Datei war, als geurteilt wurde.
    #
    # Daran haengt die Gueltigkeit: Waechst sie spuerbar, hat Radarr etwas
    # Besseres nachgeschoben, und das Urteil galt einer Datei, die es nicht
    # mehr gibt. Die Bewertung bleibt trotzdem stehen - loeschen verloere die
    # Information, und leere Sterne ohne Erklaerung saehen aus wie ein Fehler.
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    outdated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )

    user: Mapped[User] = relationship(foreign_keys=[user_id])


class TitleWatch(Base):
    """„Sag mir Bescheid" - jemand wartet auf einen Titel, ohne ihn anzufragen.

    Der Fall, den es bisher nicht gab: Ein Titel ist schon angefragt, also
    laesst er sich nicht noch einmal anfragen - und wer ihn auch haben will,
    erfaehrt nie, dass er angekommen ist. Bis 0.18 endete das mit „wurde
    bereits angefragt" und danach mit Schweigen.

    **Film und Serie verhalten sich verschieden**, und das ist Absicht:

    * Ein **Film** wird einmal gemeldet und ist damit erledigt - danach gibt es
      nichts mehr zu sagen. Die Zeile faellt weg, sobald sie ihren Zweck
      erfuellt hat.
    * Eine **Serie** wird dauerhaft verfolgt, ueber alle Staffeln hinweg, und
      meldet jede neue Folge. Sie endet erst, wenn jemand sie beendet.

    Bewusst **ohne** Staffelnummer. Wer eine Serie verfolgt, verfolgt sie -
    Staffel fuer Staffel abzuhaken waere Buchhaltung. Und die Stelle, an der
    ein Staffel-Knopf haette stehen muessen, gibt die Oberflaeche gar nicht
    her: Die eingeklappte Staffelzeile ist selbst ein Knopf.
    """

    __tablename__ = "title_watches"
    __table_args__ = (
        UniqueConstraint("user_id", "media_type", "tmdb_id", name="uq_title_watch"),
        Index("ix_title_watches_titel", "media_type", "tmdb_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    media_type: Mapped[MediaType] = mapped_column(enum_column(MediaType), nullable=False)
    tmdb_id: Mapped[int] = mapped_column(Integer, nullable=False)

    # Nur fuer die Anzeige der eigenen Liste - erspart eine TMDB-Abfrage je
    # Zeile, nur um den Namen zu kennen. Dasselbe Vorgehen wie bei ``Favorite``.
    title: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    poster_url: Mapped[str | None] = mapped_column(String(500))

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class SeasonProgress(Base):
    """Wie viele Folgen einer Staffel beim letzten Durchgang vorlagen.

    Der Merkposten, ohne den „neue Folge da" nicht zu haben ist. Der
    Status-Poller haengt an **Anfragen**: Er meldet, wenn *deine* Anfrage
    fertig wird. Ein vorgemerkter Titel hat keine Anfrage dahinter, also
    treibt ihn nichts an - es braucht einen eigenen Vergleich mit dem Vorlauf.

    Eine Zeile je Serie und Staffel, **nicht** je Benutzer: Der Stand einer
    Staffel ist eine Tatsache ueber die Bibliothek, keine ueber eine Person.
    Zehn Wartende teilen sich dieselbe Zeile.

    Gespeichert werden die **Nummern**, nicht nur ihre Anzahl - als Liste wie
    "1,2,3,7". Nur so laesst sich sagen, *welche* Folge dazugekommen ist, und
    genau darauf wartet man ("endlich Folge 9"). Eine blosse Anzahl waere
    ausserdem falsch, sobald eine Folge nachtraeglich geloescht und eine andere
    ergaenzt wird: Die Zahl bliebe gleich, die Staffel waere eine andere.

    Es kostet nichts: ``library.episode_availability`` liefert die Nummern
    ohnehin mit, und die Antwort liegt im Zwischenspeicher.
    """

    __tablename__ = "season_progress"
    __table_args__ = (
        UniqueConstraint("tmdb_id", "season_number", name="uq_season_progress"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tmdb_id: Mapped[int] = mapped_column(Integer, nullable=False)
    season_number: Mapped[int] = mapped_column(Integer, nullable=False)
    # Kommagetrennt, aufsteigend: "1,2,3,7". Leer heisst "noch keine".
    episodes: Mapped[str] = mapped_column(String(2000), default="", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )


class StreamingService(Base):
    """Ein Streaming-Abo, das dieser Benutzer nach eigener Angabe hat.

    Eine Zeile je Konto und Dienst. Bewusst eine eigene Tabelle und kein Feld
    am ``User``: die Freigabeliste soll spaeter danach fragen koennen ("hat
    der Anfragende Netflix?"), und dafuer ist eine Zeile das Richtige.

    Gespeichert wird der ``slug`` aus ``services/streaming.py``, **nicht** die
    TMDB-Kennung. Marken werden umbenannt, Tarife kommen dazu, und dieselbe
    Marke hat je nach Region eine andere Kennung - Amazon ist 9 in Deutschland
    und 119 in der Schweiz. Wer die Kennung speichert, muss bei jeder solchen
    Aenderung die Datenbank anfassen.

    Die Angabe ist eine **Selbstauskunft**. Nexview prueft sie nirgends nach
    und kann es nicht; sie dient nur dem Hinweis "das laeuft schon in deinem
    Abo". Nichts wird daran verhindert.

    Kinderkonten bekommen hier nie Zeilen: Sie haben keine eigenen Abos,
    sondern gucken ueber die ihrer Eltern. Der Hinweis erscheint deshalb beim
    Elternteil, wenn es den Wunsch entscheidet.
    """

    __tablename__ = "user_streaming_services"
    __table_args__ = (
        UniqueConstraint("user_id", "slug", name="uq_streaming_service"),
        Index("ix_streaming_services_user", "user_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    slug: Mapped[str] = mapped_column(String(60), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class RegelEntscheidung(str, enum.Enum):
    """Was eine Regel mit einer Anfrage macht."""

    freigeben = "freigeben"
    ablehnen = "ablehnen"


class Regel(Base):
    """Eine Regel, die ueber Anfragen entscheidet, bevor das Konto zaehlt.

    Verwandt mit der Sperrliste: beides sind Grundsatzentscheidungen des
    Administrators ueber alle Anfragen, und beide nehmen ihn selbst aus. Der
    Unterschied ist die Reichweite - die Sperrliste nennt einzelne Titel, eine
    Regel beschreibt eine Art von Titel.

    ⚠️ **Die Reihenfolge ist Teil der Bedeutung.** Nexview geht die Liste nach
    ``position`` durch und nimmt die **erste** Regel, die passt. Zwei Regeln
    duerfen sich widersprechen; das ist erlaubt und sogar ueblich, weil "eine
    weite Regel plus eine Ausnahme" so gedacht wird. Wer verbieten will, muss
    ueber die Erlaubnis - die Oberflaeche sagt das, wenn es auffaellt.

    ⚠️ **Bedingungen nur mit UND.** Kein ODER, keine Klammern. Das ist keine
    Sparsamkeit, sondern die Voraussetzung dafuer, dass sich Widersprueche
    ueberhaupt ausrechnen lassen: Jede Regel ist damit ein Kasten, und zwei
    Kaesten stossen zusammen, wenn sich in jeder Dimension die Bereiche
    ueberschneiden. Mit Klammern waere das nicht mehr entscheidbar. Wer ein
    ODER braucht, legt eine zweite Regel an.

    ⚠️ **Wo die Regel greift:** ganz am Ende von ``create_request``, an der
    Stelle, an der bisher allein ``user.auto_approve_for`` stand. Alles davor -
    Sperrliste, Bibliothek, Medienserver, Qualitaetsprofil, **Kontingent** -
    laeuft unveraendert und **vor** ihr. Eine Regel kann also nichts
    durchwinken, was aus einem anderen Grund schon gescheitert ist. Das ist
    Absicht: Sonst haette dieselbe Anfrage je nach Regellage ein anderes
    Ergebnis, und das Kontingent waere keine Grenze mehr.
    """

    __tablename__ = "regeln"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    #: Kleiner heisst frueher. Luecken sind erlaubt, Gleichstand wird nach
    #: ``id`` aufgeloest - sonst waere die Reihenfolge nach einem Umsortieren
    #: vom Zufall abhaengig, und genau davon haengt hier die Bedeutung ab.
    position: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    aktiv: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    #: Die Bedingungen als Liste, alle mit UND verknuepft. Je Eintrag ein
    #: ``feld`` und entweder ``von``/``bis`` (Zahl) oder ``werte`` (Menge).
    #:
    #: ⚠️ **JSON statt einer Kindtabelle**, weil Bedingungen immer nur
    #: vollstaendig gelesen und vollstaendig ersetzt werden. Es gibt keine
    #: Abfrage "alle Regeln mit Bedingung X" und wird keine geben: Ausgewertet
    #: wird gegen einen einzelnen Titel, nie ueber alle Regeln hinweg gesucht.
    bedingungen: Mapped[list | None] = mapped_column(JSON(none_as_null=True))

    entscheidung: Mapped[RegelEntscheidung] = mapped_column(
        enum_column(RegelEntscheidung), nullable=False
    )

    #: Nur bei ``freigeben``: Der Titel geht auf den Hausbestand und zaehlt
    #: damit bei niemandem gegen das **Speicher**-Kontingent. Die Stueckzahl
    #: zaehlt weiter, die haengt an der Anfrage und nicht am Speicherposten.
    hausbestand: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    #: Was der Anfragende bei einer Ablehnung liest. Leer heisst: nur
    #: "abgelehnt", ohne Begruendung.
    begruendung: Mapped[str | None] = mapped_column(String(500))

    #: Nur bei ``ablehnen``: Darf der Anfragende die Regel uebergehen und die
    #: Anfrage doch an den Entscheider schicken?
    #:
    #: ⚠️ **Je Regel, nicht haus-weit.** Bei "schwach bewertete Filme" will man
    #: das meistens - der Begruendungstext laedt ja zum Nachfragen ein. Bei
    #: "liegt schon in 4K vor" nie: Da gaebe es nichts nachzufragen, die Datei
    #: ist da.
    trotzdem_fragen: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class Blocked(Base):
    """Ein Titel, den der Administrator gesperrt hat.

    Bewusst etwas ganz anderes als die Altersbeschraenkung am ``User``:

    * Die Altersbeschraenkung gilt **je Benutzer** und macht Titel
      **unsichtbar** - wer beschraenkt ist, soll gar nicht erst wissen, dass es
      sie gibt.
    * Die Sperrliste gilt **fuer alle** und laesst Titel **sichtbar**. Sie
      tragen ein Abzeichen "Gesperrt" und lassen sich nicht anfragen. Wer
      danach sucht, soll die Antwort bekommen - naemlich dass es diesen Titel
      hier nicht geben wird. Sonst fragt derselbe Mensch dreimal nach und
      wundert sich jedes Mal.

    Pflegen darf sie **nur der Administrator**, nicht der Entscheider: der
    entscheidet ueber einzelne Anfragen, trifft aber keine Grundsatzentscheidung
    fuer die ganze Bibliothek.
    """

    __tablename__ = "blocked_titles"
    __table_args__ = (
        UniqueConstraint("media_type", "tmdb_id", name="uq_blocked_title"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    media_type: Mapped[MediaType] = mapped_column(enum_column(MediaType), nullable=False)
    tmdb_id: Mapped[int] = mapped_column(Integer, nullable=False)

    # Wie bei den Favoriten: erspart eine TMDB-Abfrage je Eintrag, nur um die
    # Uebersicht beschriften zu koennen.
    title: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    poster_url: Mapped[str | None] = mapped_column(String(500))

    # Warum gesperrt wurde. Beim Ablehnen einer Anfrage wandert die Begruendung
    # hierher, damit spaeter nachvollziehbar ist, was den Ausschlag gab.
    reason: Mapped[str | None] = mapped_column(String(500))

    # Wer gesperrt hat. SET NULL statt CASCADE: wird das Konto geloescht, soll
    # die Sperre bleiben - sie war eine Entscheidung ueber den Titel, nicht
    # ueber die Person.
    blocked_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class TmdbCache(Base):
    """Zwischenspeicher fuer TMDB-Antworten, damit nicht jeder Klick neu abfragt."""

    __tablename__ = "tmdb_cache"

    cache_key: Mapped[str] = mapped_column(String(255), primary_key=True)
    payload: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)


class ArrLibraryCache(Base):
    """Abbild der Radarr-/Sonarr-Bibliothek fuer die Status-Badges."""

    __tablename__ = "arr_library_cache"
    __table_args__ = (UniqueConstraint("media_type", "external_id", name="uq_arr_library_item"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    media_type: Mapped[MediaType] = mapped_column(enum_column(MediaType), nullable=False)
    external_id: Mapped[int] = mapped_column(Integer, nullable=False)  # tmdbId bzw. tvdbId
    arr_id: Mapped[int] = mapped_column(Integer, nullable=False)
    has_file: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class ChildWish(Base):
    """Ein Titel, den sich ein Kind wuenscht - **noch keine Anfrage**.

    Bewusst eine eigene Tabelle und kein weiterer ``RequestStatus``. Ein
    zusaetzlicher Zustand muesste in ``quota.COUNTED_STATUSES``,
    ``storage.ZURECHENBAR``, ``requests_service.find_active``, ``badges_for``,
    der Freigabeliste des Administrators, im Status-Abgleich und in der
    Kontoaufloesung jeweils richtig behandelt werden - und genau diese Art
    Leck hat in diesem Projekt schon mehrfach Fehler erzeugt.

    Fachlich stimmt die Trennung ohnehin: Ein Wunsch reserviert den Titel fuer
    niemanden, kostet nichts und der Administrator sieht ihn nie. Erst wenn das
    Elternteil ihn freigibt, entsteht ueber ``requests_service.create_request``
    eine gewoehnliche Anfrage - auf **seinen** Namen.
    """

    __tablename__ = "child_wishes"
    __table_args__ = (
        Index("ix_child_wishes_child", "child_id"),
        Index("ix_child_wishes_parent", "parent_id"),
        Index("ix_child_wishes_lookup", "media_type", "tmdb_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Ohne ``ON DELETE``-Regel, wie ``User.parent_id``: nachgetragene Spalten
    # koennen in SQLite keine tragen. Geloescht wird ausdruecklich im Dienst.
    child_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    parent_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)

    media_type: Mapped[MediaType] = mapped_column(enum_column(MediaType), nullable=False)
    tmdb_id: Mapped[int] = mapped_column(Integer, nullable=False)
    tvdb_id: Mapped[int | None] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    # Wie bei ``MediaRequest.poster_path`` die **fertige Adresse**, nicht der
    # Pfad-Teil von TMDB.
    poster_path: Mapped[str | None] = mapped_column(String(255))
    release_date: Mapped[str | None] = mapped_column(String(10))

    state: Mapped[WishState] = mapped_column(
        enum_column(WishState), default=WishState.open, nullable=False
    )
    # Kurze Nachricht des Elternteils bei einer Absage. Ohne sie steht dort nur
    # "diesmal nicht", und das Kind fragt so lange nach, bis es jemand sagt.
    decline_note: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)

    # Die Bruecke zur entstandenen Anfrage: nur darueber sieht das Kind, dass
    # sein Titel unterwegs ist und wann er da ist.
    request_id: Mapped[int | None] = mapped_column(
        ForeignKey("media_requests.id", ondelete="SET NULL")
    )

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    child: Mapped[User] = relationship(foreign_keys=[child_id])
    request: Mapped[MediaRequest | None] = relationship(foreign_keys=[request_id])


class OidcProvider(Base):
    """Ein Anmelde-Anbieter nach OpenID Connect.

    Spalte fuer Spalte so, dass das gemeinsame Modul ``vendor/nexoidc`` sie ueber
    ``services/oidc_store.SqlStore`` lesen und schreiben kann. Bis 1.0.1 hiess
    der Aussteller ``issuer_url`` und war eindeutig, das Geheimnis stand ohne
    eigenen Kontext in ``client_secret``; ``db._oidc_nach_bauplan`` hat die
    Tabelle einmal umgebaut.

    ⚠️ **Ab Werk ist diese Tabelle leer, und dann aendert sich nichts.** Keine
    Knoepfe auf der Anmeldeseite - eine Installation, deren Administrator nie
    einen Anbieter einrichtet, weiss von OIDC nichts.

    Jede Spalte traegt neben dem Vorgabewert des Modells einen der Datenbank
    (``server_default``): Ein Eintrag, den jemand ausserhalb des Modells
    anlegt, bekommt damit dieselben Werte.
    """

    __tablename__ = "oidc_providers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    #: Teil der Rueckleitadresse ``/api/oidc/<slug>/callback`` - fest, sobald
    #: angelegt, denn der Anbieter kennt die Adresse.
    slug: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    #: Was auf dem Knopf steht: "Mit <label> anmelden".
    label: Mapped[str] = mapped_column(String(80), nullable=False)
    #: Ohne Leerzeichen und ohne Schraegstrich am Ende gespeichert, verglichen
    #: mit ``same_issuer``.
    issuer: Mapped[str] = mapped_column(String(500), nullable=False, default="", server_default="")
    client_id: Mapped[str] = mapped_column(String(255), nullable=False)
    #: Verschluesselt mit eigenem Kontext ``oidc-provider:<id>``
    #: (``crypto.encrypt_im_kontext``); leer bei einem oeffentlichen Client.
    #: Geht nie an den Browser zurueck.
    client_secret_enc: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=""
    )
    scopes: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
        default="openid profile email",
        server_default="openid profile email",
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("1")
    )
    #: "Neue Personen bekommen ein Konto" - **ab Werk aus**.
    auto_create: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    #: "Der Anbieter prueft den zweiten Faktor selbst" - ab Werk an. Nexview hat
    #: keinen eigenen zweiten Faktor; die Spalte steht, weil der Bauplan sie fuer
    #: alle Apps gleich will, und wirkt erst, wenn es einen gibt.
    trusts_second_factor: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("1")
    )
    #: ``""`` von Hand, ``"authentik"`` vom authentik-Knopf angelegt.
    managed: Mapped[str] = mapped_column(String(20), nullable=False, default="", server_default="")
    #: Reihenfolge der Knoepfe auf der Anmeldeseite.
    position: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    #: Der Rueckleitpfad, den der Anbieter kennt, wenn es nicht der Standard
    #: ist: bei den Eintraegen aus 1.0.1 ``/api/auth/oidc/<slug>/callback``.
    #: Nur die Wanderung setzt ihn, nie das Formular.
    redirect_path: Mapped[str] = mapped_column(
        String(300), nullable=False, default="", server_default=""
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    #: Die Rueckleitadresse, die der authentik-Knopf zuletzt in authentik
    #: eingetragen hat; leer bei Eintraegen von Hand. Nur der Knopf schreibt sie.
    registered_redirect: Mapped[str] = mapped_column(
        String(500), nullable=False, default="", server_default=""
    )

    links: Mapped[list[OidcLink]] = relationship(
        back_populates="provider", cascade="all, delete-orphan", passive_deletes=True
    )


class OidcLink(Base):
    """Eine verknuepfte Identitaet: ein Konto bei einem Anbieter.

    Zugeordnet wird **nur** ueber ``(provider_id, subject)``, nie
    ueber die Mailadresse. ``email`` steht nur zur Anzeige da. Geht der
    Anbieter, gehen seine Verknuepfungen mit (``ON DELETE CASCADE``); aendert
    sich sein Aussteller, verfallen sie (eine Kennung gilt nur zusammen mit
    ihrem Aussteller).

    Bis 1.0.1 hingen die Verknuepfungen am Aussteller statt am Eintrag, in der
    Tabelle ``user_oidc_links``. ``db._oidc_nach_bauplan`` hat sie einmal
    hierher uebertragen; die alte Tabelle bleibt eine Fassung lang unangetastet
    stehen.
    """

    __tablename__ = "oidc_links"
    __table_args__ = (
        # Eine Identitaet gehoert genau einem Konto ...
        UniqueConstraint("provider_id", "subject", name="uq_oidc_links_identitaet"),
        # ... und ein Konto hat je Anbieter hoechstens eine.
        UniqueConstraint("provider_id", "account_id", name="uq_oidc_links_konto"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider_id: Mapped[int] = mapped_column(
        ForeignKey("oidc_providers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: Das tatsaechliche ``iss`` des Tokens bei der Verknuepfung (bei Entra mit
    #: ``common`` der echte Mandant).
    issuer: Mapped[str] = mapped_column(String(500), nullable=False, default="", server_default="")
    #: Nur zur Anzeige, nie zum Zuordnen.
    email: Mapped[str | None] = mapped_column(String(320))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime)

    user: Mapped[User] = relationship(back_populates="oidc_links")
    provider: Mapped[OidcProvider] = relationship(back_populates="links", lazy="selectin")

    @property
    def slug(self) -> str:
        """Kurzname des Anbieters - fuer die Marken in der Kontenliste."""
        return self.provider.slug if self.provider is not None else ""

    @property
    def label(self) -> str:
        return self.provider.label if self.provider is not None else ""


class OidcBlock(Base):
    """OIDC-Identitaeten, die sich kein Konto mehr anlegen duerfen.

    Dasselbe Loch wie beim Media-Server (``MediaServerBlock``): Loescht der
    Administrator ein Konto, waere das bei eingeschalteter automatischer
    Anlage wirkungslos - die Person meldet sich neu an und haette sofort
    wieder eines. Die Sperre haelt an (issuer, subject) fest, ueberlebt also
    auch ein Loeschen und Neuanlegen des Anbieter-Eintrags.
    """

    __tablename__ = "oidc_blocks"
    __table_args__ = (UniqueConstraint("issuer", "subject", name="uq_oidc_block"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    issuer: Mapped[str] = mapped_column(String(500), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    #: Nur zur Anzeige in der Liste - gesperrt wird ueber (issuer, subject).
    display: Mapped[str | None] = mapped_column(String(255))
    blocked_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    blocked_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class Hausordnung(Base):
    """Die Hausregeln des Betreibers - **genau eine Zeile**, ``id = 1``.

    Ein Text, den der Betreiber schreibt und der jedem erwachsenen Konto
    zugaenglich ist: was angefragt werden darf, wie lange Titel liegen
    bleiben, wen man bei Problemen anschreibt.

    ⚠️ **Eine Tabelle mit einer Zeile statt Eintraegen in ``settings``.**
    Naheliegend waere der Schluessel/Wert-Topf gewesen - aber hier gehoeren
    sechs Angaben zusammen, von denen zwei (``fassung``, ``veroeffentlicht``)
    das Verhalten anderer Stellen steuern. Als sechs lose Schluessel muesste
    jede davon einzeln gelesen, geprueft und umgewandelt werden, und ein
    fehlender waere ein stiller Sonderfall.

    ⚠️ **``fassung`` steigt nur auf ausdrueckliche Anweisung.** Nicht bei jedem
    Speichern: Ein berichtigter Tippfehler darf nicht bei allen den Hinweis
    erneut aufpoppen lassen. Wer wirklich will, dass alle noch einmal lesen,
    setzt beim Speichern den Haken - und sieht daneben, wie viele Konten das
    betrifft.

    Wer gelesen hat, steht am Konto (``User.hausordnung_gelesen``) und nicht
    in einer eigenen Tabelle: Es gibt eine Hausordnung und je Konto einen
    Stand. Eine Historie waere ein Nachweis-Feature mit eigenen Fragen
    (Aufbewahrung, Loeschfristen) - das ist es hier ausdruecklich nicht.
    """

    __tablename__ = "hausordnung"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    titel: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    #: Der Text in der Auszeichnungs-Teilmenge (siehe ``lib/auszeichnung.ts``).
    #: Die Grenze ist grosszuegig, aber vorhanden - ohne sie kann ein
    #: verunglueckter Einfuegevorgang die Datenbank aufblaehen.
    inhalt: Mapped[str] = mapped_column(Text, default="", nullable=False)
    #: Zaehlt bei 1 los. Steigt nur, wenn der Betreiber "alle muessen erneut
    #: lesen" waehlt.
    fassung: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    #: Darf man "gelesen" abhaken? Ist er aus, bleibt der Knopf immer stehen.
    quittierbar: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    #: Entwurf oder sichtbar. ⚠️ **Ohne das schreibt der Betreiber vor
    #: Publikum**: Eine halbfertige Hausordnung waere ab dem ersten Speichern
    #: fuer alle sichtbar.
    veroeffentlicht: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    aktualisiert_am: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )
    aktualisiert_von: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )


class BefundGesehen(Base):
    """Welche Befunde ein Betreiber schon gesehen hat.

    ⚠️ **Das Abzeichen am Menue zaehlt Ungelesenes, nicht Probleme.** Befunde
    sind Zustaende: "sucht seit ueber 14 Tagen" ist morgen genauso wahr, und
    der Zaehler stand deshalb dauerhaft auf derselben Zahl - auch nachdem
    jemand nachgesehen hatte. Er sagte damit nichts mehr, und ein Abzeichen,
    das immer leuchtet, sieht bald niemand mehr an.

    Gezaehlt wird jetzt, was seit dem letzten Blick aufs Dashboard **dazu**
    kam. Die Befunde selbst bleiben stehen, solange sie zutreffen; nur das
    Abzeichen geht auf null.

    ⚠️ **Je Betreiber.** Was der eine gesehen hat, hat der andere nicht.

    ``anzahl`` haelt fest, wie gross die Sache beim Hinsehen war. Steigt sie -
    haengt also ein zweiter Titel -, gilt der Befund wieder als ungesehen,
    obwohl sein Schluessel derselbe ist. Ohne das verstecke ein einziges
    Abhaken jede kuenftige Verschlechterung mit.

    ⚠️ **Nicht die uebrigen Werte.** Manche Befunde tragen Zahlen, die von
    selbst wachsen ("seit X Tagen", "X Minuten", "X Bytes"). Wer daran haengt,
    baut ein Abzeichen, das sich jeden Tag selbst wieder einschaltet.
    """

    __tablename__ = "befund_gesehen"
    __table_args__ = (
        # Eindeutig als **Index**, nicht als Constraint - dieselbe Begruendung
        # wie bei ``StorageEntry``: SQLite kann einer bestehenden Tabelle keine
        # Constraints nachtragen, Indizes dagegen schon. Als Constraint waere
        # die Regel auf jeder aktualisierten Installation stillschweigend
        # wirkungslos, und kein Test faende das, weil Tests auf frischen
        # Tabellen laufen.
        Index("ix_befund_gesehen_paar", "user_id", "schluessel", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    #: ``kennung`` bzw. ``kennung|zusatz`` - siehe ``befunde.Befund.schluessel``.
    schluessel: Mapped[str] = mapped_column(String(200), nullable=False)
    #: Wie viele Faelle der Befund beim Hinsehen umfasste. ``None`` bei
    #: Befunden, die gar keine Anzahl tragen.
    anzahl: Mapped[int | None] = mapped_column(Integer)
    gesehen_am: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )


class Wanderung(Base):
    """Das Wanderungsbuch: welcher Einmal-Schritt in dieser Datenbank gelaufen ist.

    ⚠️ **Warum es das gibt.** ``init_db`` fuehrt zwei ganz verschiedene Arten
    von Schritten aus, und man sieht ihnen das nicht an. Die einen sind
    **Pflege** und muessen bei jedem Start laufen (Spalten nachtragen, Waisen
    wegraeumen). Die anderen sind **Wanderungen**: Sie deuten Bestandsdaten um
    und duerfen danach nie wieder laufen. Drei von ihnen erkannten das bisher
    an ihren eigenen Daten ("steht schon eine Zeile in der Zieltabelle?"). Die
    vierte, ``_kontingente_dreiwertig_machen``, konnte das nicht: Sie schreibt
    ``storage_limit_gb = -1``, wo eine ``0`` steht, und eine frisch gesetzte
    ``0`` sieht genauso aus wie eine alte. Sie schlug deshalb bei **jedem**
    Start wieder zu, und ein Betreiber, der einem Konto ausdruecklich "darf
    nichts anfragen" gab, hatte nach dem naechsten Neustart "unbegrenzt"
    dastehen.

    Das Buch haelt die Antwort dort fest, wo sie hingehoert: an der Datenbank,
    nicht an ihren Daten.

    ``herkunft`` unterscheidet drei Wege in dieselbe Zeile. ``ausgefuehrt``
    heisst, dieser Lauf hat den Schritt gemacht. ``vorgefunden`` heisst, der
    Ankunftsbefund hat am Schema erkannt, dass er in einer frueheren Fassung
    schon lief - eine Bestandsdatenbank soll ihn nicht nachtraeglich noch
    einmal ueber sich ergehen lassen. ``offen`` heisst, der Befund hat ihn als
    ausstehend erkannt und angesagt, gelaufen ist er aber noch nicht: Der
    Eintrag entsteht **vor** allen Schema-Aenderungen, damit ein abgebrochener
    Start eine lesbare Spur hinterlaesst statt einer Luecke, die der naechste
    Start am inzwischen vorgerueckten Schema falsch fuellt. Beim Ausfuehren
    wird die Zeile auf ``ausgefuehrt`` gehoben.

    ⚠️ **Eigene Spaltennamen, mit Absicht.** ``name``, ``version`` und
    ``created_at`` waeren die naheliegenden gewesen und haetten einen anderen
    Waechter stumpf gemacht: ``tests/test_betreiber_waechter.py`` leitet die
    ueberwachten Kontofelder ab, indem es die Spalten **aller anderen**
    Tabellen abzieht. Jeder geteilte Name faellt dort heraus.
    """

    __tablename__ = "wanderungen"

    #: Der Funktionsname des Schrittes, etwa ``_kontingente_dreiwertig_machen``.
    #: Zugleich der Schluessel - er ist damit unveraenderlich: Wer die Funktion
    #: umbenennt, laesst ihre Wanderung noch einmal laufen.
    wanderung_name: Mapped[str] = mapped_column(String(64), primary_key=True)
    wanderung_am: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    #: ``ausgefuehrt`` | ``vorgefunden`` | ``offen`` - siehe oben.
    wanderung_herkunft: Mapped[str] = mapped_column(String(16), nullable=False)
    #: Die Fassung, die den Eintrag gemacht hat. Reine Spurensicherung: Ohne
    #: sie liesse sich bei einer eingeschickten Datenbank nicht sagen, ab wann
    #: das Buch gefuehrt wurde.
    wanderung_version: Mapped[str] = mapped_column(String(20), default="", nullable=False)


def _fassung_pflicht(_mapper, _verbindung, ziel: MediaRequest | StorageEntry) -> None:
    """Keine Anfrage und kein Posten ohne Fassung.

    Die Spalte darf in der Datenbank leer sein, weil eine bestehende
    Installation sie per ``ALTER TABLE`` bekommt und die Wanderung sie erst
    danach fuellt. Neu geschrieben wird aber nie ohne: Eine stille Vorgabe
    ("standard") waere im NEX-Betrieb falsch, und eine Zeile ohne Kennung
    faende keine Abfrage je Fassung mehr wieder.
    """
    if not ziel.fassung_kennung:
        raise ValueError(f"{type(ziel).__name__} without fassung_kennung")


event.listen(MediaRequest, "before_insert", _fassung_pflicht)
event.listen(StorageEntry, "before_insert", _fassung_pflicht)


def _ziele_mitnehmen(_mapper, verbindung, weg: ApiKey | User) -> None:
    """Mit einem Schluessel oder Konto gehen auch seine persoenlichen Ziele.

    ⚠️ **Das ``ON DELETE CASCADE`` an der Spalte reicht nicht.** ``user_id`` und
    ``api_key_id`` sind juenger als ``channel_targets``. Wer damals schon
    installiert hatte, bekam sie per ``ALTER TABLE``, und SQLite kann dabei
    keinen Fremdschluessel mitgeben. Dort bliebe das Ziel stehen, und Nexview
    schickte weiter an ein Geraet, dessen Schluessel gerade widerrufen wurde.
    """
    spalte = ChannelTarget.user_id if isinstance(weg, User) else ChannelTarget.api_key_id
    verbindung.execute(delete(ChannelTarget).where(spalte == weg.id))


event.listen(ApiKey, "after_delete", _ziele_mitnehmen)
event.listen(User, "after_delete", _ziele_mitnehmen)
