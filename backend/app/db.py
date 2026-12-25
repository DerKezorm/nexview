"""SQLite-Verbindung und Session-Verwaltung."""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Callable, Iterator
from datetime import datetime
from enum import Enum
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from . import __version__
from .config import get_settings
from .models import Base, NotificationType, Wanderung, utcnow

logger = logging.getLogger("nexview.db")

# Wie viele Sicherungen aufgehoben werden. Sie entstehen nur bei einer
# tatsaechlichen Aenderung an der Datenbank, also praktisch nur nach Updates.
BACKUPS_TO_KEEP = 5

_settings = get_settings()

#: Wie viele Verbindungen der Vorrat zum Wiederverwenden aufhebt. Mehr als
#: diese duerfen jederzeit offen sein, siehe ``max_overflow`` unten.
#: ⚠️ Sie bleiben auch im Leerlauf offen, und das zaehlt: Schliesst die
#: **letzte** Verbindung, raeumt SQLite das Schreibprotokoll (``-wal``) weg,
#: und der naechste Schreiber legt es neu an - mit der Schreibsperre in der
#: Hand und mit Warten auf die Platte. Der Vorrat verhindert das von selbst;
#: wer ihn durch ``NullPool`` ersetzt, holt sich das zurueck
#: (``test_langsame_platte.py``).
VORRAT_PLAETZE = 5

#: So lange wartet ein gewoehnlicher Schreiber auf den davor.
WARTEN_MS = 5000

#: So lange wartet ein blosser Vermerk, siehe ``vermerken``.
VERMERK_WARTEN_MS = 250

# ⚠️ **``max_overflow=-1``: Der Vorrat hat keine Obergrenze, und das muss so
# bleiben.** Mit dem Standard (fuenf Plaetze plus zehn Ueberlauf) blieb Nexview
# minutenlang stehen, gemeldet in Issue #17 am 17.11.2026: "QueuePool limit of
# size 5 overflow 10 reached, connection timed out, timeout 30.00".
#
# Der Ablauf: Viele Routen sind ``async`` und halten ihre Sitzung, waehrend sie
# auf TMDB warten (etwa ``seerr_api/routen.py::_detail``). Jede gleichzeitige
# Anfrage belegt so eine Verbindung. Ein Fernseher-Client wie Litefin schickt
# beim Blaettern Dutzende auf einmal. Ab der sechzehnten wartet die Entnahme
# - und zwar **synchron in der Ereignisschleife**. Die fuenfzehn Halter laufen
# in derselben Schleife und koennen ihre Verbindung deshalb nie zurueckgeben:
# Die Schleife steht 30 Sekunden, bis die Entnahme aufgibt, und das wiederholt
# sich, solange der Ansturm anhaelt. Weil der Seerr-Port, die Oberflaeche und
# alle Hintergrundschleifen dieselbe Schleife teilen, stand dabei alles.
#
# Ohne Obergrenze wartet keine Entnahme auf eine andere. SQLite mit WAL
# vertraegt viele gleichzeitige Leser; Schreiber warten wie bisher ueber
# ``busy_timeout``. Die fuenf Plaetze bleiben fuer das Wiederverwenden im
# Normalbetrieb, Verbindungen darueber hinaus werden bei der Rueckgabe
# geschlossen.
engine = create_engine(
    f"sqlite:///{_settings.db_path}",
    connect_args={"check_same_thread": False},
    pool_size=VORRAT_PLAETZE,
    max_overflow=-1,
    future=True,
)


@event.listens_for(engine, "connect")
def _configure_sqlite(dbapi_connection, _connection_record) -> None:
    """WAL fuer parallele Lese-/Schreibzugriffe, Fremdschluessel aktivieren."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA foreign_keys=ON")
    # ⚠️ Seit der Sicherungstakt in einem eigenen Thread laeuft, schreibt
    # planmaessig ein zweiter Faden. Ohne busy_timeout wirft der zweite
    # Schreiber sofort "database is locked" statt kurz zu warten. Bisher trug
    # das allein der stillschweigende Standard von ``sqlite3.connect``
    # (timeout=5.0) - der stand aber nirgends im Code, und wer je ein
    # ``timeout`` uebergibt oder den Treiber wechselt, verloere den Schutz
    # unbemerkt. Deshalb steht der Wert hier ausdruecklich. 5000 ms decken
    # die gemessenen 8 bis 16 ms einer Taktrunde weit ab.
    cursor.execute(f"PRAGMA busy_timeout={WARTEN_MS}")
    # ⚠️ **Ohne diese Zeile gilt FULL, und dann wartet jedes Speichern auf die
    # Platte, waehrend es die Schreibsperre haelt.** Auf einem NAS, dessen
    # Platten gerade schlafen oder ausgelastet sind, dauert das Sekunden; der
    # naechste Schreiber gibt nach ``busy_timeout`` mit "database is locked"
    # auf. Mit WAL genuegt NORMAL: Auf die Platte gewartet wird nur noch beim
    # Zurueckschreiben des Protokolls in die Datenbank (rund alle 4 MB).
    #
    # Der Preis: Faellt der **Strom** aus, koennen die letzten Aenderungen vor
    # dem Ausfall fehlen. Kaputt geht dabei nichts, die Datenbank ist danach
    # auf einem etwas aelteren, in sich stimmigen Stand. Ein Absturz oder ein
    # Neustart nur von Nexview verliert nichts, denn geschrieben ist dann
    # schon, nur noch nicht auf die Platte gezwungen.
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.close()


@event.listens_for(engine, "checkout")
def _fremdschluessel_sicherstellen(dbapi_connection, _connection_record, _proxy) -> None:
    """Bei **jeder** Entnahme aus dem Vorrat: Fremdschluessel wieder an.

    ⚠️ **Das Ereignis ``connect`` darueber genuegt nicht.** Es feuert nur,
    wenn SQLite wirklich eine neue Verbindung aufmacht. Danach reicht der
    Verbindungsvorrat (QueuePool, fuenf Plaetze) dieselbe Verbindung beliebig
    oft weiter, und ``PRAGMA foreign_keys`` gilt **je Verbindung**, nicht je
    Sitzung. Wer es einmal abschaltet und die Verbindung zurueckgibt, gibt sie
    abgeschaltet an den naechsten Aufrufer weiter, und nichts protokolliert das.

    Gemessen: frisch aus dem Vorrat ``foreign_keys=1``, nach einem einzigen
    ``PRAGMA foreign_keys=OFF`` samt Rueckgabe ``foreign_keys=0``. Betroffen
    sind dann 37 der 40 Fremdschluessel in ``models.py``, naemlich alle mit
    ``ON DELETE CASCADE`` (23) oder ``ON DELETE SET NULL`` (14): Das Loeschen
    eines Kontos liesse seine Tickets, Anfragen und Wuensche stehen.

    Das ist keine reine Testsorge. Auch im Betrieb legt vielleicht einmal
    jemand ein PRAGMA um, und dann traegt es der Vorrat weiter, bis der
    Prozess neu startet. Aufgefallen ist es in der Testreihe, weil dort
    ``tests/test_child_wishes.py`` genau das tat und eine Datei spaeter das
    Loeschen eines Kontos seine Tickets nicht mehr mitnahm.

    Kosten, gemessen, damit es niemand aus Sorge wieder herausnimmt. Eine
    Entnahme kostet mit diesem Horcher 14,8 statt 7,96 Mikrosekunden, also
    6,8 mehr (je 100.000 Entnahmen, bester von drei Durchlaeufen). Das ist
    fast das Doppelte, aber vom Falschen: Eine Entnahme ist nichts gegen das,
    was danach auf ihr passiert. In Zahlen, die zaehlen: Ein Test nimmt
    gemessen 19 mal (Waechter-Ausschnitt, 933 Entnahmen auf 50 Tests) bis 46
    mal (datenbanklastiger Ausschnitt, 2.970 auf 64 Tests) aus dem Vorrat. Auf
    die rund 2.400 Tests der Reihe sind das 45.000 bis 110.000 Entnahmen und
    damit 0,3 bis 0,8 Sekunden auf einen Lauf von 28 Minuten.

    Erst nachsehen und nur bei Bedarf setzen waere uebrigens **teurer**, nicht
    billiger: Das Abholen der Antwort kostet mehr als das blosse Setzen (5,0
    gegen 4,3 Mikrosekunden im Cursor gemessen).

    ``journal_mode`` steht bewusst nicht hier: WAL haengt an der Datei, nicht
    an der Verbindung, und ueberlebt die Rueckgabe ohnehin.
    """
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


def _gesperrt(fehler: OperationalError) -> bool:
    """Haelt gerade ein anderer die Schreibsperre? Der Fehlercode von SQLite, nicht der Wortlaut."""
    return (getattr(fehler.orig, "sqlite_errorcode", 0) & 0xFF) == sqlite3.SQLITE_BUSY


def vermerken(db: Session, schreiben: Callable[[], object]) -> bool:
    """Etwas festhalten, auf das niemand wartet, etwa "zuletzt benutzt".

    Haelt ein anderer die Schreibsperre, entfaellt der Vermerk nach einem
    Moment (``VERMERK_WARTEN_MS``), und die Anfrage, die ja nur lesen will,
    geht weiter. Vorher wartete sie die vollen fuenf Sekunden und endete dann
    mit einem Serverfehler. Der Rueckgabewert sagt, ob es geklappt hat.

    ⚠️ **Nur fuer Entbehrliches und nur, solange in dieser Sitzung noch nichts
    anderes ansteht**: Entfaellt der Vermerk, wird sie zurueckgerollt.

    ⚠️ Die kurze Wartezeit gilt je Verbindung, und die geht danach zurueck in
    den Vorrat. Sie muss deshalb **vor** ``commit`` und ``rollback`` wieder
    lang sein, sonst scheiterte der naechste Schreiber nach einer
    Viertelsekunde (dieselbe Falle wie bei ``foreign_keys`` darueber).
    """
    verbindung = db.connection()
    verbindung.exec_driver_sql(f"PRAGMA busy_timeout={VERMERK_WARTEN_MS}")
    try:
        schreiben()
        db.flush()
    except BaseException as fehler:
        # ⚠️ Jeder Fehler, nicht nur der von SQLite: Sonst ginge die Verbindung
        # mit der kurzen Wartezeit zurueck in den Vorrat.
        verbindung.exec_driver_sql(f"PRAGMA busy_timeout={WARTEN_MS}")
        db.rollback()
        if isinstance(fehler, OperationalError) and _gesperrt(fehler):
            return False
        raise
    verbindung.exec_driver_sql(f"PRAGMA busy_timeout={WARTEN_MS}")
    db.commit()
    return True


@event.listens_for(SessionLocal, "after_flush")
def _einstellungen_merker_verwerfen(session: Session, _kontext) -> None:
    """Wer Einstellungen schreibt, soll sie danach auch neu lesen.

    ``load_settings`` merkt sich sein Ergebnis an der Sitzung, damit eine
    Anfrage die Einstellungen einmal holt statt bis zu achtmal. Der Merker
    haelt genau so lange, bis in **derselben** Sitzung eine Zeile der Tabelle
    ``settings`` oder ``media_server_connections`` geschrieben wird - dann
    wirft dieser Horcher ihn weg.

    Ohne ihn liefe jedes "speichern und zurueckgeben" ins Leere: Die Antwort
    auf ``PUT /api/settings`` zeigte den Stand von vorher, der frisch
    verbundene Medienserver fehlte im Bibliotheks-Abgleich, und die
    Geraetekennung wuerde bei jeder Anmeldung neu erzeugt statt einmal.

    ⚠️ **Beide Typen muessen hier stehen.** ``Setting`` allein liesse das
    Verbinden und Trennen eines Medienservers durchrutschen, denn eine
    Verbindung ist seit 0.18.0 eine eigene Zeile und kein Einstellungswert
    mehr.

    ⚠️ **Rohes SQL laeuft hier vorbei.** Der Horcher haengt am
    Objektzustand der Sitzung, nicht an der Tabelle. In ``db.py`` schreiben
    vier Stellen mit ``exec_driver_sql`` an die bewachten Tabellen:
    ``_kontingente_dreiwertig_machen`` (DELETE und INSERT an ``settings``)
    und ``_verbindung_in_die_tabelle`` (UPDATE an ``settings`` sowie das
    INSERT in ``media_server_connections`` - die einzige rohe Schreibstelle
    an der zweiten bewachten Tabelle). Nachgesehen nach dem Umbau auf
    das Wanderungsbuch: Beide sind Einmal-Schritte, stehen in ``init_db`` und
    laufen beim Start, bevor die erste Anfrage eine Sitzung hat - und seit dem
    Buch ohnehin hoechstens ein einziges Mal je Datenbank. Der zweite
    ``init_db``-Lauf, der nach dem Einspielen einer Sicherung folgt, kommt
    hinter ``engine.dispose()``, und der einspielende Endpunkt liest danach
    keine Einstellungen mehr. Wer hier eine fuenfte Stelle ergaenzt, muss sie
    selbst pruefen.

    ``after_flush`` und nicht ``after_flush_postexec``: Nur davor stehen
    ``new``, ``dirty`` und ``deleted`` noch gefuellt.
    """
    from .models import MediaServerConnection, Setting
    from .services.settings_service import merker_verwerfen

    betroffen = (*session.new, *session.dirty, *session.deleted)
    if any(isinstance(objekt, (Setting, MediaServerConnection)) for objekt in betroffen):
        merker_verwerfen(session)


#: ⚠️ Hoechstens so viele Schluessel je IN-Abfrage. SQLite deckelt gebundene
#: Parameter: heutige Builds bei 32766, aeltere (SQLITE_MAX_VARIABLE_NUMBER
#: vor 3.32) schon bei 999. Eine gewachsene Anfragetabelle liess die
#: Sammelabfragen sonst mit "too many SQL variables" in einen 500 laufen, wo
#: der alte Je-Zeile-Weg nur langsam war. 900 laesst neben den Schluesseln
#: noch Luft fuer die uebrigen Parameter derselben Abfrage (Status, Datum)
#: und bleibt auch unter der alten Grenze.
SCHEIBE = 900


def scheiben(werte: list, groesse: int = SCHEIBE) -> Iterator[list]:
    """Eine Schluesselliste in Scheiben fuer je eine IN-Abfrage schneiden.

    Bei kleinen Mengen - dem Normalfall - kommt genau **eine** Scheibe
    heraus, es bleibt also bei einer Abfrage; die Waagen in
    ``test_abfragezahl.py`` messen das. Eine leere Liste ergibt keine
    Scheibe und damit gar keine Abfrage.
    """
    for anfang in range(0, len(werte), groesse):
        yield werte[anfang : anfang + groesse]


#: Schritte in ``init_db``, die **genau einmal** laufen duerfen.
#:
#: Sie deuten Bestandsdaten um. Drei von ihnen tragen ihre Sperre selbst:
#: ``_verbindung_in_die_tabelle``, ``_bewertungen_in_die_tabelle`` und
#: ``_verknuepfungen_in_die_tabelle`` steigen bei einem zweiten Lauf ueber
#: ihren eigenen Zustandsblick sofort wieder aus, ohne Duplikat und ohne
#: Fehler (nachgemessen). Fuer sie ist das Buch das zweite Schloss, gegen ein
#: spaeter geleertes Ziel, das den Zustandsblick wieder scharf machte. Nur bei
#: ``_kontingente_dreiwertig_machen`` ist das Buch das einzige Schloss: Ein
#: zweiter Lauf deutet dort eine Eingabe um, die inzwischen jemand bewusst
#: gemacht hat. Genau das ist passiert, siehe dort.
#:
#: Wer hier etwas eintraegt, sagt damit: Der Schritt ist ab jetzt durch das
#: Wanderungsbuch gesperrt und laeuft in dieser Datenbank nie wieder.
EINMAL_SCHRITTE = (
    "_verbindung_in_die_tabelle",
    "_bewertungen_in_die_tabelle",
    "_verknuepfungen_in_die_tabelle",
    "_kontingente_dreiwertig_machen",
    "_fassungen_einfuehren",
    "_medienserver_posten_abraeumen",
    "_oidc_nach_bauplan",
)

#: Die Stufen-Spalten, die ``_fassungen_einfuehren`` in das Fassungsmodell
#: traegt und danach entfernt. Solange eine davon in der Datenbank steht, ist
#: der Schritt nicht gelaufen.
STUFEN_SPALTEN: dict[str, tuple[str, ...]] = {
    "media_requests": ("tier",),
    "storage_entries": ("tier",),
    "users": ("can_request_uhd_movies", "can_request_uhd_series", "auto_approve_uhd"),
    "auth_tokens": (
        "invite_can_request_uhd_movies",
        "invite_can_request_uhd_series",
        "invite_auto_approve_uhd",
    ),
}

#: Schritte in ``init_db``, die **bei jedem Start** laufen - und laufen muessen.
#:
#: ⚠️ **Das ist die Voreinstellung, nicht der Rest.** Mehrere davon sehen wie
#: Wanderungen aus und sind keine: ``_altersgrenzen_aufraeumen`` faengt jedes
#: Kinderkonto ab, das spaeter zum vollwertigen Konto hochgestuft wird;
#: ``_gesehen_herkunft_nachtragen`` bekommt vom laufenden Abgleich immer neue
#: Marker ohne Herkunft; ``_verwaiste_meldungsarten_aufraeumen`` bekommt sie
#: bei jeder kuenftigen Umbenennung einer Meldungsart. Wer einen von ihnen ins
#: Buch traegt, schaltet eine Reparatur ab, die noch gebraucht wird - und
#: nichts protokolliert das.
PFLEGE_SCHRITTE = (
    "_ankunftsbefund",
    "_buchtabelle_anlegen",
    "_wanderungsbuch_nachtragen",
    "_pending_changes",
    "_leere_installation",
    # Lesen den Stand vor der Sicherung und nennen danach den Rueckweg; beide
    # aendern nichts an den Daten.
    "_datenstand",
    # Haelt den Start an, wenn die Sicherung vor einer Wanderung ohne
    # Rueckweg scheitert; aendert selbst nichts.
    "_ohne_sicherung_anhalten",
    # Merker und Riegel gegen aeltere Fassungen: pruefen, setzen und anlegen
    # muessen bei jedem Start laufen, auch auf laengst gewanderten Datenbanken.
    "_merker_pruefen",
    "_merker_setzen",
    "_alte_spalten_abraeumen",
    "_riegel_anlegen",
    "_backup_database",
    "_rueckweg_nennen",
    "create_all",
    "_add_missing_columns",
    "_add_missing_indexes",
    # Sieht nach, ob die Datenbank Spalten hat, die es im Modell nicht mehr
    # gibt, und sagt es. Pflege und nicht Wanderung, aus zwei Gruenden: Sie
    # aendert nichts, und sie muss bei **jedem** Start etwas sagen koennen -
    # ein Hinweis, der nur einmal kommt und dann nie wieder, ist bei genau der
    # Gelegenheit weg, bei der jemand ins Protokoll sieht.
    "_verwaiste_spalten_melden",
    "_altersgrenzen_aufraeumen",
    "_verwaiste_meldungsarten_aufraeumen",
    "_verwaiste_kinderwuensche_aufraeumen",
    # Pflege, obwohl es nach einer einmaligen Wanderung aussieht: Wer auf eine
    # Fassung vor 1.0.0 zurueckgeht, bekommt dort neue Beispielanfragen unter
    # den alten Nummern, und der naechste Start hier muss sie wieder umziehen.
    "_beispieltitel_umziehen",
    "_gesehen_herkunft_nachtragen",
    "_betreiber_bestimmen",
    "_speicher_zurueckgeben_umstellen",
)

#: Die Tabelle, in der das Wanderungsbuch steht - siehe ``models.Wanderung``.
WANDERUNGSBUCH = "wanderungen"

#: Dieser Lauf hat den Schritt gemacht.
AUSGEFUEHRT = "ausgefuehrt"
#: Der Ankunftsbefund hat ihn in einer bestehenden Datenbank wiedererkannt.
VORGEFUNDEN = "vorgefunden"
#: Der Ankunftsbefund hat ihn als noch ausstehend erkannt, gelaufen ist er
#: aber noch nicht. Ein Schritt mit dieser Herkunft gilt als **nicht**
#: gelaufen; ``_einmal`` fuehrt ihn aus und hebt die Zeile auf ``ausgefuehrt``.
#: Bleibt sie stehen, ist der Start dazwischen abgebrochen - und der naechste
#: holt den Schritt nach, statt die Luecke aus dem inzwischen vorgerueckten
#: Schema falsch zu fuellen.
OFFEN = "offen"


def init_db() -> None:
    """Datenbank auf den Stand der laufenden Version bringen.

    Wird bei jedem Start aufgerufen. Nach einem Update fehlen der bestehenden
    Datenbank die Tabellen, Spalten und Indizes, die inzwischen dazugekommen
    sind - die werden hier ergaenzt. Vorher wird gesichert, damit ein
    fehlgeschlagener Schritt nie Daten kostet.

    ⚠️ **Der Ankunftsbefund muss vor jeder Schema-Aenderung stehen.** Er
    beantwortet fuer jeden Einmal-Schritt die Frage "in dieser Datenbank schon
    gelaufen?", und die laesst sich nur am Schema *vor* dem Update beantworten.
    ``create_all`` und ``_add_missing_columns`` weiter unten ergaenzen genau
    die Tabellen und Spalten, an denen man das Alter einer Datenbank noch
    erkennen konnte - danach sieht jede Installation aus wie die neueste, und
    das Buch bekaeme fuer alle dieselbe, falsche Antwort.

    ⚠️ **Und sein Urteil kommt sofort ins Buch, aus demselben Grund.** Frueher
    wurde es erst hinter ``_add_missing_columns`` festgehalten. Brach der
    Start dazwischen ab, hatte der abgebrochene Lauf das Schema schon
    vorgerueckt, und der naechste hielt die Wanderungen faelschlich fuer
    erledigt - eine alte 0 blieb dann fuer immer stehen und hiess ab sofort
    "darf nichts anfragen". Jetzt steht fuer jeden noch offenen Schritt eine
    ``offen``-Zeile im Buch, **bevor** irgendeine Schema-Aenderung laeuft; ein
    Abbruch hinterlaesst damit eine Spur, die der naechste Start richtig
    liest, statt einer Luecke, die er falsch fuellt. Die einzige Ausnahme ist
    die Buchtabelle selbst - siehe ``_buchtabelle_anlegen``.

    Der Befund steht **hinter** ``_pending_changes``, nicht davor: Er oeffnet
    die Datenbank, und SQLite legt die Datei dabei an. Davor gestellt naehme er
    der Schema-Pruefung ihren Kurzweg "die Datei gibt es noch gar nicht".
    Lesen aendert am Schema nichts, die Reihenfolge der beiden ist also frei.
    """
    # Vor allem anderen: Hat schon eine neuere Fassung auf dieser Datenbank
    # gearbeitet, wird hier nichts angefasst, auch nicht das Buch.
    _merker_pruefen()
    ausstehend = _pending_changes()
    _buchtabelle_anlegen()
    befund, spuren = _ankunftsbefund()
    # ⚠️ **Bei einer brandneuen Installation wird nicht gesichert.**
    # Die Schema-Pruefung meldet dort zwangslaeufig "alles fehlt", und Nexview
    # legte gehorsam eine Kopie einer leeren Datenbank an: Sie schuetzt nichts,
    # verbraucht aber einen der fuenf Plaetze - und wer nach dem ersten Start
    # in die Liste sieht, fragt sich zu Recht, wovor die schuetzen soll.
    vorher: tuple[str, Path | None] | None = None
    if ausstehend and not _leere_installation():
        logger.info("Database schema update: %s", ", ".join(ausstehend))
        # Der Datenstand wird gelesen, bevor dieser Start etwas ins Buch
        # schreibt - danach stuende dort schon die laufende Fassung.
        stand = _datenstand()
        vorher = (stand, _backup_database(stand))
        if vorher[1] is None:
            _ohne_sicherung_anhalten(befund)
    # Sofort, vor ``create_all`` und ``_add_missing_columns`` - siehe oben.
    # Hinter der Sicherung, damit die Kopie die Datenbank zeigt, wie sie
    # angekommen ist.
    _wanderungsbuch_nachtragen(befund, spuren)

    Base.metadata.create_all(bind=engine)
    _add_missing_columns()
    _add_missing_indexes()
    # Braucht die eben ergaenzten Spalten und entfernt die Stufen-Spalten. Muss
    # deshalb **vor** der Waisenmeldung laufen: Die hielte die Stufen-Spalten
    # sonst beim ersten Start fuer verwaist und warnte vor einem Datenverlust,
    # den es nicht gibt - eine Zeile spaeter sind sie umgezogen.
    _einmal(_fassungen_einfuehren)
    # Die Anmelde-Anbieter auf die Tabellen des Anmeldemoduls (1.0.1 -> danach).
    # Vor der Waisenmeldung: Bis zum Umbau steht ``issuer_url`` noch in der
    # Tabelle, und die hielte sie sonst fuer verwaist.
    _einmal(_oidc_nach_bauplan)
    # Erst wenn die Stufen-Spalten sicher weg sind: Der Riegel feuert, sobald
    # sie wieder da sind, und haette sonst schon die Wanderung selbst gestoppt.
    _alte_spalten_abraeumen()
    _riegel_anlegen()
    # Direkt hinter dem Ergaenzen, denn erst danach steht fest, was wirklich
    # uebrig bleibt und nicht bloss noch nicht angelegt war.
    _verwaiste_spalten_melden()
    _altersgrenzen_aufraeumen()
    _verwaiste_meldungsarten_aufraeumen()
    _verwaiste_kinderwuensche_aufraeumen()
    _beispieltitel_umziehen()
    # Muss **vor** dem Nachtragen der Herkunft laufen - das liest den
    # Anbieternamen bevorzugt aus dieser Tabelle.
    _einmal(_verbindung_in_die_tabelle)
    _einmal(_bewertungen_in_die_tabelle)
    _gesehen_herkunft_nachtragen()
    _einmal(_verknuepfungen_in_die_tabelle)
    _einmal(_kontingente_dreiwertig_machen)
    _einmal(_medienserver_posten_abraeumen)
    _betreiber_bestimmen()
    _speicher_zurueckgeben_umstellen()
    # Zuletzt: Erst ein vollstaendiger Start zaehlt als "diese Fassung lief hier".
    _merker_setzen()
    if vorher is not None:
        _rueckweg_nennen(*vorher)


class SicherungFehlt(RuntimeError):
    """Die Sicherung vor einer Wanderung ohne Rueckweg ist gescheitert - Start verweigert."""


def _ohne_sicherung_anhalten(befund: dict[str, bool]) -> None:
    """Ohne Sicherung nicht wandern, wenn die Wanderung Daten umdeutet.

    Frueher lief der Start nach einer gescheiterten Sicherung einfach weiter:
    Ein Container, der wegen einer nicht schreibbaren Sicherung nicht
    hochkommt, schien schlimmer als eine fehlende Sicherung. Fuer eine
    Wanderung, die nur Spalten ergaenzt, stimmt das weiter. Fuer eine, die
    Bestandsdaten umdeutet oder Spalten entfernt (die Einmal-Schritte, etwa
    ``_fassungen_einfuehren``), nicht: Die Sicherung ist dort der einzige
    Rueckweg, und ohne sie waere er still verloren. Dann haelt der
    Start an, bevor irgendetwas geschrieben ist, und sagt, was zu tun ist.

    Offen ist ein Schritt, wenn das Buch ihn als ``offen`` fuehrt, oder wenn er
    dort fehlt und der Ankunftsbefund ihn nicht wiedererkannt hat - genau die
    Schritte, die ``_einmal`` gleich ausfuehren wuerde.
    """
    with engine.connect() as verbindung:
        buch = dict(
            verbindung.exec_driver_sql(
                f"SELECT wanderung_name, wanderung_herkunft FROM {WANDERUNGSBUCH}"  # noqa: S608 - fester Name
            ).all()
        )
    offen = [
        name
        for name in EINMAL_SCHRITTE
        if buch.get(name) == OFFEN or (name not in buch and not befund.get(name))
    ]
    if not offen:
        return
    meldung = (
        "Nexview does not start: the backup before the database update failed (see the line "
        "above), and this update changes existing data in a way that cannot be undone "
        f"({', '.join(offen)}). Without that backup there would be no way back. Make room in the "
        "data directory or check that its backups folder (sicherungen/) is writable, then start "
        "again. The data has not been changed"
    )
    logger.critical(meldung)
    raise SicherungFehlt(meldung)


def _rueckweg_nennen(stand: str, datei: Path | None) -> None:
    """Nach einer Wanderung sagen, wo der Weg zurueck liegt - und wo nicht.

    ⚠️ **Eine aeltere Fassung auf dieser Datenbank zu starten, beschaedigt sie
    lautlos.** Gemessen an 0.35.2 nach 1.0.0: Sie legt ihre alten
    Spalten leer wieder an, bricht eine laufende 4K-Anfrage ab ("no longer
    present in Radarr"), nimmt jedem Konto das 4K-Recht und erkennt keinen
    Speicherposten wieder - bei gruenem Gesundheitszustand. Sagen laesst es
    sich hier: im Protokoll des Starts, das nach einem Update als erstes
    gelesen wird, mit dem Namen der Sicherung, die den Rueckweg traegt.

    Der Satz nennt diese Folgen bewusst **nicht**: Er erscheint bei jeder
    kuenftigen Wanderung, und was eine aeltere Fassung dann falsch macht, weiss
    heute niemand. Er nennt, was immer gilt: nur per Dateitausch zurueck, und
    nicht mit der Sicherung, die eine aeltere Fassung beim Start auf dieser
    Datenbank selbst anlegt - die enthaelt schon die neuen Daten (0.35.2 nennt
    sie ``nexview-automatisch-0.35.2-...``).
    """
    von = f"Nexview {stand}" if stand != "0" else "an older Nexview"
    if datei is None:
        logger.warning(
            "Database updated from %s to %s without a backup (it failed, see above). "
            "An older Nexview cannot read this database correctly any more, so there is no "
            "way back to it",
            von,
            __version__,
        )
        return
    logger.info(
        "Database updated from %s to %s. The backup taken before the update is %s in the "
        "backups folder (sicherungen/ in the data directory). Do not start an older Nexview "
        "on this database: it cannot read the newer data correctly. To go back, stop the "
        "container, copy this backup over nexview.db, delete nexview.db-wal and "
        "nexview.db-shm, then start the older version. Do not use a backup that an older "
        "version creates when it is started on this database: it already holds the new data",
        von,
        __version__,
        datei.name,
    )


def _datenstand() -> str:
    """Welche Fassung die Daten dieser Datenbank geschrieben hat - so genau es geht.

    **Genau** nur mit dem Merker (``PRAGMA user_version``), den es seit 1.0.0
    gibt: Er haelt die Fassung, die zuletzt vollstaendig gestartet ist, und
    eine aeltere startet auf der Datenbank nicht mehr.

    Davor schrieb keine Fassung sich selbst in die Datenbank. Es bleibt eine
    **untere Grenze**, und die Antwort sagt das auch: ``"0.35.2 or later"``.
    ⚠️ Das Wanderungsbuch allein reichte nicht - es gibt es seit 0.26.2, und bis
    0.35.2 kam kein Einmal-Schritt dazu. Eine Installation, die ueber 0.30.0 auf
    0.35.2 kam, hiess damit "0.30.0" (gemessen). Deshalb zaehlen drei
    Spuren, jede von einer Fassung hinterlassen, die hier gelaufen ist:

    * das Wanderungsbuch,
    * ``users.changelog_gesehen``: die Fassung, deren "Was ist neu" ein
      Administrator quittiert hat,
    * die Steckbriefe der Sicherungen im Ordner, auch der regelmaessigen.

    ⚠️ **Ohne Merker zaehlen nur Spuren unter 1.0.0.** Jede Fassung ab 1.0.0
    haette ihn gesetzt; steht er auf 0, stammen die Daten von davor. Spuren von
    1.0.0 und spaeter gibt es trotzdem - etwa die Steckbriefe von Sicherungen,
    die 1.0.0 angelegt hat, bevor jemand per Dateitausch auf 0.35.2 zurueckging.
    Beim naechsten Update hiess die Sicherung sonst "1.0.0 or later" (gemessen),
    und 0.35.2 haette sie nicht mehr eingespielt.

    Die Richtung ist die sichere: Die Sicherung vor der Wanderung soll sich in
    die alte Fassung einspielen lassen, und die prueft nur, dass sie nicht
    neuer ist als sie selbst. Ohne jede Spur bleibt ``"0"``.
    """
    from .services import sicherung

    with engine.connect() as verbindung:
        merker = verbindung.exec_driver_sql("PRAGMA user_version").scalar() or 0
        if merker:
            return _fassung_aus_zahl(merker)
        spuren = [
            zeile[0]
            for zeile in verbindung.exec_driver_sql(
                f"SELECT wanderung_version FROM {WANDERUNGSBUCH}"  # noqa: S608 - fester Name
            )
        ]
        if "changelog_gesehen" in _existing_columns(verbindung, "users"):
            spuren += [
                zeile[0]
                for zeile in verbindung.exec_driver_sql("SELECT DISTINCT changelog_gesehen FROM users")
            ]
    ordner = sicherung.ordner()
    if ordner.is_dir():
        spuren += [sicherung._steckbrief_lesen(datei).version for datei in ordner.glob("*.db")]

    vor_dem_merker = sicherung._als_zahlen(MERKER_SEIT)
    stufen = [
        zahlen
        for zahlen in (sicherung._als_zahlen(spur) for spur in spuren if spur)
        if zahlen != (0,) and zahlen < vor_dem_merker
    ]
    if not stufen:
        return "0"
    hoechste = max(stufen)
    return f"{'.'.join(str(teil) for teil in hoechste[:3])} or later"


# ---------------------------------------------------------------------------
# Aeltere Fassungen fernhalten
# ---------------------------------------------------------------------------


#: Ab dieser Fassung steht der Merker (``PRAGMA user_version``) in jeder
#: Datenbank, auf der sie einmal vollstaendig gestartet ist.
MERKER_SEIT = "1.0.0"


class NeuereDatenbank(RuntimeError):
    """Auf dieser Datenbank lief schon eine neuere Fassung - der Start wird verweigert."""


def _fassungszahl(version: str) -> int:
    """``1.2.3`` als eine Zahl, wie ``PRAGMA user_version`` sie haelt (1002003)."""
    from .services.sicherung import _als_zahlen

    zahl = 0
    for teil in (list(_als_zahlen(version)) + [0, 0, 0])[:3]:
        zahl = zahl * 1000 + min(teil, 999)
    return zahl


def _fassung_aus_zahl(zahl: int) -> str:
    return f"{zahl // 1_000_000}.{zahl // 1000 % 1000}.{zahl % 1000}"


def _merker_pruefen() -> None:
    """Den Start verweigern, wenn schon eine neuere Fassung hier gearbeitet hat.

    ⚠️ **Eine aeltere Fassung auf einer gewanderten Datenbank beschaedigt sie
    lautlos** - gemessen am Rueckweg von 1.0.0 auf 0.35.2: offene
    Anfragen abgebrochen, 4K-Rechte weg, Speicherposten neu aufgebaut, bei
    gruenem Gesundheitszustand. 0.35.2 laesst sich nicht mehr aendern, dagegen
    steht der Riegel (``_riegel_anlegen``). Ab 1.0.0 merkt sich jede Fassung
    in ``PRAGMA user_version`` die hoechste, die je hier gestartet ist; eine
    aeltere haelt hier an, bevor sie irgendetwas schreibt.

    Verweigern und nicht bloss warnen: Eine Warnung im Protokoll liest man nach
    dem Schaden, und der Container stuende gruen da. Ein Container, der nicht
    hochkommt, faellt sofort auf - und die Meldung nennt den Rueckweg.

    ``user_version`` und keine Tabelle: Es steht im Kopf der Datei, braucht
    kein Schema und wird von keiner Fassung vor 1.0.0 angefasst.
    """
    if not _settings.db_path.exists():
        return
    with engine.connect() as verbindung:
        gesehen = verbindung.exec_driver_sql("PRAGMA user_version").scalar() or 0
    if gesehen <= _fassungszahl(__version__):
        return

    from .services import sicherung

    neuer = _fassung_aus_zahl(gesehen)
    rueckweg = sicherung.vor_update(hoechstens=__version__)
    if rueckweg is not None:
        weg = (
            f"To go back, restore the backup {rueckweg.name} from the backups folder "
            f"(sicherungen/ in the data directory) over nexview.db, delete nexview.db-wal and "
            f"nexview.db-shm, then start this version again. Or start Nexview {neuer} again"
        )
    else:
        weg = (
            f"No backup from before the update to {neuer} was found for this version. "
            f"Start Nexview {neuer} again, or restore an older copy of nexview.db made "
            f"before the update"
        )
    meldung = (
        f"This database has already been used by Nexview {neuer}, which is newer than this "
        f"version ({__version__}). Nexview does not start: an older version cannot read the "
        f"newer data correctly and would change it silently. {weg}."
    )
    logger.critical(meldung)
    raise NeuereDatenbank(meldung)


def _merker_setzen() -> None:
    """Festhalten, dass diese Fassung hier gelaufen ist - nur nach oben.

    Gelesen wird zuerst: Ab dem zweiten Start steht die Zahl schon da, und ein
    Schreibvorgang nur fuers Nachsehen kostet die Testreihe einen Commit je
    Test.
    """
    eigene = _fassungszahl(__version__)
    with engine.connect() as verbindung:
        gesehen = verbindung.exec_driver_sql("PRAGMA user_version").scalar() or 0
    if gesehen >= eigene:
        return
    with engine.begin() as verbindung:
        # Eine Zahl aus der eigenen Fassung, kein Wert von aussen.
        verbindung.exec_driver_sql(f"PRAGMA user_version = {eigene:d}")


#: Je Tabelle die Spalte, an der eine Fassung vor 1.0.0 zu erkennen ist. Sie
#: legt sie beim Start wieder an (``_add_missing_columns`` dort), denn 1.0.0
#: hat sie beim Einfuehren der Fassungen entfernt.
RIEGEL_SPALTEN: dict[str, str] = {
    "users": "can_request_uhd_movies",
    "media_requests": "tier",
    "storage_entries": "tier",
}

_RIEGEL_VORGAENGE = ("INSERT", "UPDATE", "DELETE")


def riegel_meldung() -> str:
    """Der Satz, mit dem der Riegel ein Schreiben abbricht.

    Ohne Hochkomma und ohne Anfuehrungszeichen: Er steht als SQL-Zeichenkette
    im Trigger.
    """
    return (
        f"This database belongs to Nexview {__version__} or newer. An older version must not "
        "write to it, it would silently cancel requests and drop rights. Accounts, requests "
        "and storage entries are protected, other data may already have changed. To go back, "
        "stop Nexview, copy the backup taken before the update (sicherungen folder, name "
        "contains before-update-to) over nexview.db, delete nexview.db-wal and nexview.db-shm, "
        "then start the older version. See Going back to an older version in the README."
    )


def _spalte_im_schema(tabelle: str, spalte: str) -> str:
    """SQL-Bedingung: Steht ``spalte`` als Spalte im CREATE-Text von ``tabelle``?

    ⚠️ **Nicht ueber ``pragma_table_info``.** Das ist eine virtuelle Tabelle,
    und unter ``PRAGMA trusted_schema=OFF`` (SQLite, das mit
    ``SQLITE_TRUSTED_SCHEMA=0`` gebaut ist) darf ein Trigger keine benutzen:
    Jedes Schreiben an den drei Tabellen scheiterte dann mit "unsafe use of
    virtual table" - auch das dieser Fassung (gemessen).

    Stattdessen der Tabellentext aus ``sqlite_master``, eine gewoehnliche
    Tabelle. Er fuehrt jede Spalte, auch eine per ``ALTER TABLE`` angehaengte
    und keine per ``DROP COLUMN`` entfernte. Gezaehlt wird der Name nur als
    Anfang einer Spaltendefinition: in Anfuehrungszeichen (so haengt 0.35.2 sie
    an) oder nach Komma, Tab, Zeilenumbruch oder Klammer (so schreibt
    ``create_all`` sie). ``invite_can_request_uhd_movies`` oder ein ``x_tier``
    zaehlen damit nicht.
    """
    muster = (
        f"'\"{spalte}\" '",
        f"', {spalte} '",
        f"'({spalte} '",
        f"char(9) || '{spalte} '",
        f"char(10) || '{spalte} '",
    )
    treffer = " OR ".join(f"instr(sql, {teil}) > 0" for teil in muster)
    return (
        f"(SELECT {treffer} FROM sqlite_master "  # noqa: S608 - feste Namen
        f"WHERE type = 'table' AND name = '{tabelle}')"
    )


def _riegel_sql() -> dict[str, str]:
    """Die Trigger des Riegels: Name und vollstaendiger Text."""
    meldung = riegel_meldung().replace("'", "")
    return {
        f"nexview_riegel_{tabelle}_{vorgang.lower()}": (
            f"CREATE TRIGGER nexview_riegel_{tabelle}_{vorgang.lower()} "  # noqa: S608 - feste Namen
            f"BEFORE {vorgang} ON {tabelle} "
            f"WHEN {_spalte_im_schema(tabelle, spalte)} "
            f"BEGIN SELECT RAISE(ABORT, '{meldung}'); END"
        )
        for tabelle, spalte in RIEGEL_SPALTEN.items()
        for vorgang in _RIEGEL_VORGAENGE
    }


def _riegel_anlegen() -> None:
    """Trigger, die eine Fassung vor 1.0.0 am Schreiben hindern.

    ⚠️ **Warum es sie gibt.** Wer nach dem Update auf 1.0.0 einfach das alte
    Abbild wieder startet - der naheliegendste Rueckweg -, beschaedigte bis
    hierher seine Daten lautlos (gemessen an 0.35.2): Die alte
    Fassung legt ihre Stufen-Spalten leer wieder an, liest daraus "kein
    4K-Recht" und "Stufe standard", bricht deshalb laufende 4K-Anfragen ab und
    baut jeden Speicherposten neu auf. Gesundheitszustand gruen, keine Meldung
    in der Oberflaeche. Aendern laesst sich 0.35.2 nicht mehr; die Datenbank
    schon.

    **Wie.** Je Tabelle und Vorgang ein ``BEFORE``-Trigger, der nur feuert,
    wenn die alte Spalte wieder da ist (``RIEGEL_SPALTEN``). Diese Fassung hat
    sie nie, fuer sie bleibt der Riegel folgenlos. Die alte legt sie beim
    Start per ``ALTER TABLE`` an - das feuert keinen Trigger -, und ab da
    bricht jedes Schreiben an Konten, Anfragen und Speicherposten mit dem Satz
    aus ``riegel_meldung`` ab: Anmelden, Abbrechen, Neuaufbau. Laut statt
    still, und diese drei Tabellen bleiben, wie sie waren.

    ⚠️ **Was er nicht schuetzt, und das ist Absicht.** Alles ausserhalb der drei
    Tabellen: Herzen, Einstellungen, Einladungen, Tickets, Sperrliste,
    Kinderwuensche. Eine schon offene Sitzung laeuft in 0.35.2 weiter, denn
    Erneuern schreibt nicht in ``users``. Ausgeweitet wird der Riegel nicht;
    die Anleitung sagt stattdessen, nach einem versehentlichen Start der alten
    Fassung immer die Sicherung "Before update to ..." einzuspielen.

    **Was er kostet.** Die Bedingung wird je geaenderter Zeile ausgewertet,
    Zahlen im Kopf von ``test_riegel_gegen_alte_fassungen.py``.

    Angelegt wird bei jedem Start, damit auch eine schon vorher gewanderte
    Datenbank ihn bekommt; neu geschrieben nur, wenn sich der Text geaendert
    hat (etwa die Fassung im Satz).
    """
    soll = _riegel_sql()
    with engine.connect() as verbindung:
        ist = dict(
            verbindung.exec_driver_sql(
                "SELECT name, sql FROM sqlite_master "
                "WHERE type = 'trigger' AND name LIKE 'nexview_riegel_%'"
            ).all()
        )
        tabellen = {
            zeile[0]
            for zeile in verbindung.exec_driver_sql(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        # Steht die alte Spalte noch da, wuerde der Riegel diese Fassung selbst
        # aussperren. ``_alte_spalten_abraeumen`` laeuft davor; bleibt trotzdem
        # eine stehen, lieber ohne Riegel weiter als gar nicht.
        noch_da = [
            f"{tabelle}.{spalte}"
            for tabelle, spalte in RIEGEL_SPALTEN.items()
            if tabelle in tabellen and spalte in _existing_columns(verbindung, tabelle)
        ]
    if noch_da:
        logger.warning(
            "Guard against older versions not installed: old columns still present (%s)",
            ", ".join(noch_da),
        )
        return
    if ist == soll or not set(RIEGEL_SPALTEN) <= tabellen:
        return
    with engine.begin() as verbindung:
        for name in ist:
            verbindung.exec_driver_sql(f'DROP TRIGGER IF EXISTS "{name}"')
        for text in soll.values():
            verbindung.exec_driver_sql(text)


def _alte_spalten_abraeumen() -> None:
    """Stufen-Spalten, die eine aeltere Fassung wieder angelegt hat, entfernen.

    Das geschieht, wenn nach 1.0.0 eine Fassung davor gestartet wurde: Sie
    legt ihre Spalten leer wieder an. Der Riegel haelt sie danach vom
    Schreiben ab, aber die Spalten bleiben - und solange sie stehen, sperrte
    der Riegel auch diese Fassung aus. Ihr Inhalt ist nur die Vorgabe der
    alten Fassung, diese liest ihn nicht.

    Nur wenn die Fassungen laengst eingefuehrt sind (Buch). Davor sind es die
    echten alten Spalten, und die traegt ``_fassungen_einfuehren`` um.
    """
    with engine.connect() as verbindung:
        herkunft = verbindung.exec_driver_sql(
            f"SELECT wanderung_herkunft FROM {WANDERUNGSBUCH} "  # noqa: S608 - fester Name
            "WHERE wanderung_name = '_fassungen_einfuehren'"
        ).scalar()
        if herkunft is None or herkunft == OFFEN:
            return
        tabellen = {
            zeile[0]
            for zeile in verbindung.exec_driver_sql(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        wieder = [
            (tabelle, spalte)
            for tabelle, alte in STUFEN_SPALTEN.items()
            if tabelle in tabellen
            for spalte in alte
            if spalte in _existing_columns(verbindung, tabelle)
        ]
    if not wieder:
        return
    with engine.begin() as verbindung:
        # Was vom Wert abweicht, den die alte Fassung beim Anlegen eintraegt,
        # hat sie selbst geschrieben (ohne Riegel, oder an ihm vorbei). Das
        # geht mit der Spalte verloren und wird deshalb gezaehlt.
        abweichend = {
            (tabelle, spalte): _vom_vorgabewert_abweichend(verbindung, tabelle, spalte)
            for tabelle, spalte in wieder
        }
        for tabelle, spalte in wieder:
            verbindung.exec_driver_sql(f'ALTER TABLE "{tabelle}" DROP COLUMN "{spalte}"')
    logger.warning(
        "An older Nexview was started on this database and added its old columns again. "
        "They have been removed, with the number of rows holding a value other than the "
        "default, which is discarded: %s. Other data may have been changed by that version; "
        "if in doubt, restore the backup taken before the update",
        ", ".join(
            f"{tabelle}.{spalte} ({abweichend[(tabelle, spalte)]} row(s))"
            for tabelle, spalte in wieder
        ),
    )


def _vom_vorgabewert_abweichend(verbindung, tabelle: str, spalte: str) -> int:
    """Wie viele Zeilen einen anderen Wert haben als die Vorgabe der Spalte."""
    vorgabe = next(
        (
            zeile[4]
            for zeile in verbindung.exec_driver_sql(f'PRAGMA table_info("{tabelle}")')
            if zeile[1] == spalte
        ),
        None,
    )
    if vorgabe is None:
        bedingung = f'"{spalte}" IS NOT NULL'
    else:
        # Die Vorgabe steht hier als SQL-Text, genau so, wie die alte Fassung
        # sie in ihr ALTER TABLE geschrieben hat (etwa 'standard' oder 0).
        bedingung = f'"{spalte}" IS NOT {vorgabe}'
    return verbindung.exec_driver_sql(
        f'SELECT COUNT(*) FROM "{tabelle}" WHERE {bedingung}'  # noqa: S608 - feste Namen
    ).scalar()


def _buchtabelle_anlegen() -> None:
    """Die Buchtabelle allein, vor allem anderen.

    ``create_all`` weiter unten legte sie frueher mit an - zu spaet: Das Buch
    muss den Ankunftsbefund aufnehmen koennen, **bevor** die Schema-Schritte
    laufen, sonst gibt es zwischen Befund und Eintrag ein Fenster, in dem ein
    Abbruch das Urteil verliert und das Schema trotzdem vorrueckt. Deshalb
    entsteht genau diese eine Tabelle hier zuerst.

    Sie ist damit die einzige Schema-Aenderung vor dem Ankunftsbefund. Fuer
    ihn ist sie unsichtbar (er nimmt ``wanderungen`` aus seiner Betrachtung),
    und ``_leere_installation`` zaehlt sie nicht mit - eine brandneue
    Installation bleibt also eine.

    ``checkfirst=True``: ab dem zweiten Start gibt es sie schon.
    """
    Wanderung.__table__.create(bind=engine, checkfirst=True)


def _leere_installation(ziel: Engine | None = None) -> bool:
    """Gibt es ueberhaupt schon Tabellen?

    Nur beim allerersten Start ist die Antwort nein - danach steht das Schema,
    auch wenn noch niemand ein Konto angelegt hat.

    ``ziel`` ist fuer Tests: Ohne den Parameter muesste ein Test die
    Datenbank des ganzen Laufs austauschen, um den Erstfall zu pruefen - und
    haenge damit an der Reihenfolge der Tests.

    Die Buchtabelle zaehlt nicht mit: ``_buchtabelle_anlegen`` hat sie schon
    angelegt, bevor diese Frage gestellt wird. Mit ihr in der Zaehlung saehe
    jede brandneue Installation nach Bestand aus - und bekaeme beim ersten
    Start eine Sicherung ihrer leeren Datenbank.
    """
    with (ziel or engine).connect() as verbindung:
        vorhanden = verbindung.exec_driver_sql(
            "SELECT COUNT(*) FROM sqlite_master "
            "WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name != ?",
            (WANDERUNGSBUCH,),
        ).scalar()
    return not vorhanden


def _ankunftsbefund() -> tuple[dict[str, bool], dict[str, str]]:
    """Je Einmal-Schritt: Ist er in dieser Datenbank schon gelaufen - und woran?

    Zurueck kommen zwei Woerterbuecher: das Urteil und die **Proben**, aus
    denen es entstanden ist.

    ⚠️ **Warum die Proben mitkommen.** Diese Entscheidung faellt je Datenbank
    genau einmal und ueber fremde Bestandsdaten; ab dem naechsten Start liest
    ``init_db`` nur noch das Buch, und nachstellen laesst sie sich dann nicht
    mehr. War sie falsch, ist die Spur im Protokoll das Einzige, woran sich
    das nachlesen laesst. Ein blosses "gilt als erledigt" beantwortet die
    Frage, die man dann stellt, gerade nicht - naemlich *woran* das erkannt
    wurde. Geschrieben werden die Spuren in ``_wanderungsbuch_nachtragen``,
    und nur solange das Buch noch Luecken hat.

    Dafuer wird jede Probe gezogen, auch die, die das Urteil nicht mehr
    aendern kann - frueher hoerte die Auswertung beim ersten ``or`` auf. Das
    kostet je Start bis zu zwei zusaetzliche EXISTS-Abfragen auf ``settings``,
    im Regelfall eine; eine halbe Spur waere die Muehe nicht wert.

    Gelesen wird die Datenbank, **wie sie ankommt** - vor ``create_all`` und
    vor ``_add_missing_columns``. Danach waere die Frage nicht mehr zu
    beantworten, siehe ``init_db``.

    ⚠️ **Nichts davon wird zwischengespeichert.** ``sicherung.wiederherstellen``
    tauscht die Datenbankdatei im laufenden Prozess aus und ruft danach
    ``init_db()`` erneut. Ein gemerkter Befund gehoerte dann noch zur alten
    Datei, und eine eingespielte Sicherung aus 0.18 wuerde als fertig gewandert
    eingetragen - ihre Nullen blieben stehen und hiessen ab sofort das
    Gegenteil.

    Fehlende Tabellen und fehlende Spalten sind kein Fehler, sondern die
    Antwort "nein, noch nicht gelaufen".

    ⚠️ **Eine Luecke bleibt, und sie wird hier benannt statt verschwiegen.**
    Bricht ein Start dieser Fassung ab, ist das kein Problem mehr: Das Urteil
    steht als ``offen`` im Buch, bevor irgendeine Schema-Aenderung laeuft, und
    der naechste Start holt den Schritt nach. Was bleibt, ist der Abbruch
    unter einer **aelteren** Fassung ohne Buch: Wessen Start seinerzeit
    zwischen ``_add_missing_columns`` und den Wanderungen abgestuerzt ist und
    wer danach direkt auf diese Fassung springt, traegt die neuen Spalten,
    ohne dass seine Wanderungen je liefen - und gilt hier als erledigt. Diese
    Datenbanken tragen keine Spur mehr, an der man den Fehlstart noch erkennen
    koennte; ihr Urteil laesst sich nachtraeglich nicht reparieren, nur im
    Protokoll nachlesen.
    """
    befund: dict[str, bool] = dict.fromkeys(EINMAL_SCHRITTE, False)
    spuren: dict[str, str] = {}

    with engine.connect() as verbindung:
        tabellen = {
            zeile[0]
            for zeile in verbindung.exec_driver_sql(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        # Die Buchtabelle gehoert zur Buchfuehrung, nicht zum Ankunftszustand:
        # ``_buchtabelle_anlegen`` hat sie eben erst angelegt. Bliebe sie in
        # der Menge, saehe eine brandneue Installation hier nach Bestand aus -
        # und ihre vier Schritte wuerden angekuendigt statt als "database was
        # empty on arrival" abgehakt.
        tabellen.discard(WANDERUNGSBUCH)
        if not tabellen:
            # Frische Installation: Es gibt nichts zu wandern, also gilt alles
            # als erledigt. Ohne diese Regel bliebe das Buch bis zum ersten
            # Datensatz offen, und der erste angelegte Server oder die erste
            # Bewertung wuerde eine Wanderung ausloesen, die nie gemeint war.
            #
            # Die Spur sagt das ausdruecklich. Ohne sie stuende im Protokoll
            # einer brandneuen Installation viermal, ihre Wanderungen seien in
            # einer bestehenden Datenbank wiedererkannt worden - und das ist
            # die eine Auskunft, die hier nicht stimmt.
            return (
                dict.fromkeys(EINMAL_SCHRITTE, True),
                dict.fromkeys(
                    EINMAL_SCHRITTE, "database was empty on arrival, nothing to migrate"
                ),
            )

        def da(vorhanden: bool) -> str:
            return "present" if vorhanden else "missing"

        def ja(zutreffend: bool) -> str:
            return "yes" if zutreffend else "no"

        def zeilen(tabelle: str) -> bool:
            if tabelle not in tabellen:
                return False
            return bool(
                verbindung.exec_driver_sql(
                    f"SELECT EXISTS(SELECT 1 FROM {tabelle})"  # noqa: S608 - feste Namen
                ).scalar()
            )

        def einstellung_leer(*schluessel: str) -> bool:
            """Steht zu **keinem** dieser Schluessel noch ein Wert da?"""
            if "settings" not in tabellen:
                return True
            frage = ", ".join("?" for _ in schluessel)
            return not verbindung.exec_driver_sql(
                f"SELECT EXISTS(SELECT 1 FROM settings "  # noqa: S608 - feste Namen
                f"WHERE key IN ({frage}) AND value IS NOT NULL AND value != '')",
                schluessel,
            ).scalar()

        # Der Server aus den Einstellungen in seine Tabelle. Steht dort eine
        # Zeile, ist die Sache klar. Ist sie leer, entscheidet die zweite
        # Haelfte: Der Schritt setzt die flachen Werte am Ende auf '', ein
        # leeres Paar heisst also "schon gewandert oder nie verbunden" - und
        # beides fuehrt zu demselben Ergebnis, naemlich nichts zu tun.
        hat_tabelle = "media_server_connections" in tabellen
        hat_zeilen = zeilen("media_server_connections")
        flach_leer = einstellung_leer("mediaserver_provider", "mediaserver_machine_id")
        befund["_verbindung_in_die_tabelle"] = hat_tabelle and (hat_zeilen or flach_leer)
        spuren["_verbindung_in_die_tabelle"] = (
            f"table media_server_connections={da(hat_tabelle)}, rows={ja(hat_zeilen)}, "
            f"flat settings mediaserver_provider/machine_id="
            f"{'empty' if flach_leer else 'still set'}"
        )

        # Dieselbe Ueberlegung eine Ebene tiefer. Hier bleiben die Spalten am
        # Konto zwar stehen, aber ``mediaserver_accounts.link`` raeumt sie beim
        # Loesen der letzten Verknuepfung ab: "Zieltabelle leer und trotzdem
        # Spalten gefuellt" kann deshalb nur "nie gewandert" heissen.
        spalten_konto = _existing_columns(verbindung, "users") if "users" in tabellen else set()
        noch_am_konto = False
        if {"mediaserver_provider", "mediaserver_account_id"} <= spalten_konto:
            noch_am_konto = bool(
                verbindung.exec_driver_sql(
                    "SELECT EXISTS(SELECT 1 FROM users "
                    "WHERE mediaserver_provider IS NOT NULL AND mediaserver_provider != '' "
                    "AND mediaserver_account_id IS NOT NULL AND mediaserver_account_id != '')"
                ).scalar()
            )
        hat_tabelle = "user_media_server_accounts" in tabellen
        hat_zeilen = zeilen("user_media_server_accounts")
        befund["_verknuepfungen_in_die_tabelle"] = hat_tabelle and (
            hat_zeilen or not noch_am_konto
        )
        spuren["_verknuepfungen_in_die_tabelle"] = (
            f"table user_media_server_accounts={da(hat_tabelle)}, rows={ja(hat_zeilen)}, "
            f"links still on users={ja(noch_am_konto)}"
        )

        # ⚠️ Hier bleibt ein Rest unentscheidbar: Ist ``title_ratings`` leer
        # und stehen an den Anfragen noch Bewertungen, laesst sich "nie
        # gewandert" nicht von "gewandert und danach alles geloescht"
        # unterscheiden. Dann gilt "nicht gelaufen", der Schritt laeuft also -
        # genau wie heute schon, und ab dem ersten Start dieser Fassung
        # schliesst das Buch dahinter zu.
        spalten_anfrage = (
            _existing_columns(verbindung, "media_requests")
            if "media_requests" in tabellen
            else set()
        )
        noch_an_der_anfrage = False
        if "rating" in spalten_anfrage:
            noch_an_der_anfrage = bool(
                verbindung.exec_driver_sql(
                    "SELECT EXISTS(SELECT 1 FROM media_requests WHERE rating IS NOT NULL)"
                ).scalar()
            )
        hat_tabelle = "title_ratings" in tabellen
        hat_zeilen = zeilen("title_ratings")
        befund["_bewertungen_in_die_tabelle"] = hat_tabelle and (
            hat_zeilen or not noch_an_der_anfrage
        )
        spuren["_bewertungen_in_die_tabelle"] = (
            f"table title_ratings={da(hat_tabelle)}, rows={ja(hat_zeilen)}, "
            f"ratings still on media_requests={ja(noch_an_der_anfrage)}"
        )

        # ⚠️ **Der Schritt ohne eigene Spur.** Er schreibt ``-1``, wo eine ``0``
        # steht, und eine frisch gesetzte ``0`` sieht aus wie eine alte. Die
        # Frage muss deshalb ueber Bande beantwortet werden:
        #
        # * ``storage_entries.arr_managed`` kam in **derselben** Fassung wie
        #   dieser Schritt (0.19.0, ein Commit). Wer die Spalte hat, hat
        #   mindestens einen 0.19er Start hinter sich - und auf dem lief er.
        # * Die Zeile ``storage_enabled`` loescht der Schritt am Ende. Sie
        #   allein waere aber **kein** Beweis: Sie entsteht nur, wenn ein
        #   Administrator die Speicherseite einmal ausdruecklich gespeichert
        #   hat. Eine 0.18er Installation, die den Schalter nie anfasste, sieht
        #   ohne diese Zeile genauso aus wie eine fertig gewanderte - und ihre
        #   bewusst gesetzten Nullen wuerden nie umziehen.
        #
        # Also beides zusammen: ``arr_managed`` entscheidet die Richtung,
        # ``storage_enabled`` faengt zusaetzlich einen halb gewanderten Stand ab.
        spalten_speicher = (
            _existing_columns(verbindung, "storage_entries")
            if "storage_entries" in tabellen
            else set()
        )
        hat_spalte = "arr_managed" in spalten_speicher
        schalter_weg = einstellung_leer("storage_enabled")
        befund["_kontingente_dreiwertig_machen"] = hat_spalte and schalter_weg
        spuren["_kontingente_dreiwertig_machen"] = (
            f"column storage_entries.arr_managed={da(hat_spalte)}, "
            f"setting storage_enabled={'gone' if schalter_weg else 'still there'}"
        )

        # Das Fassungsmodell. Erledigt ist es genau dann, wenn die Anfragen
        # schon eine Kennung haben **und** keine Stufen-Spalte mehr steht. Die
        # zweite Haelfte allein genuegte nicht: Eine Datenbank aus der Zeit
        # vor 4K hat gar keine Stufen-Spalte, ihre Anfragen brauchen die
        # Kennung aber genauso.
        stufen = [
            f"{tabelle}.{spalte}"
            for tabelle, alte in STUFEN_SPALTEN.items()
            if tabelle in tabellen
            for spalte in alte
            if spalte in _existing_columns(verbindung, tabelle)
        ]
        hat_kennung = "fassung_kennung" in spalten_anfrage
        befund["_fassungen_einfuehren"] = hat_kennung and not stufen
        spuren["_fassungen_einfuehren"] = (
            f"column media_requests.fassung_kennung={da(hat_kennung)}, "
            f"tier columns still present: {', '.join(stufen) or 'none'}"
        )

        # Die Posten, die der Medienserver angelegt hat. Erledigt ist der
        # Schritt, wenn keiner mehr steht. Fehlt ``arr_managed``, stammt die
        # Datenbank aus der Zeit vor 0.19, und der Schritt laeuft - nach dem
        # Ergaenzen der Spalte (Vorgabe: verwaltet) trifft er dort nichts.
        geister = False
        if "arr_managed" in spalten_speicher:
            geister = bool(verbindung.exec_driver_sql(_GEISTER_GIBT_ES).scalar())
        befund["_medienserver_posten_abraeumen"] = "arr_managed" in spalten_speicher and not geister
        spuren["_medienserver_posten_abraeumen"] = (
            f"column storage_entries.arr_managed={da('arr_managed' in spalten_speicher)}, "
            f"movie entries without path and not managed={ja(geister)}"
        )

        # Die Anmelde-Anbieter nach dem Anmeldemodul. Erledigt, sobald
        # ``oidc_providers`` keine Spalte ``issuer_url`` mehr hat - oder es die
        # Tabelle gar nicht gibt (dann legt ``create_all`` sie gleich neu an,
        # und es gibt nichts umzutragen).
        spalten_anbieter = (
            _existing_columns(verbindung, "oidc_providers")
            if "oidc_providers" in tabellen
            else set()
        )
        alt = "issuer_url" in spalten_anbieter
        befund["_oidc_nach_bauplan"] = not alt
        spuren["_oidc_nach_bauplan"] = (
            f"table oidc_providers={da('oidc_providers' in tabellen)}, "
            f"column issuer_url={da(alt)}"
        )

    return befund, spuren



def _wanderungsbuch_nachtragen(befund: dict[str, bool], spuren: dict[str, str]) -> None:
    """Das Urteil des Ankunftsbefunds vollstaendig ins Buch schreiben - sofort.

    **Vollstaendig** heisst: fuer alle vier Schritte, nicht nur fuer die
    wiedererkannten. Was der Befund als "lief schon" erkannt hat, kommt als
    ``vorgefunden`` hinein; was noch aussteht, als ``offen``. Damit steht die
    Entscheidung in der Datenbank, **bevor** ``create_all`` und
    ``_add_missing_columns`` das Schema vorruecken - ein Abbruch irgendwo
    dahinter hinterlaesst ``offen``-Zeilen, und der naechste Start fuehrt
    genau diese Schritte aus, statt das inzwischen aktuelle Schema falsch zu
    deuten.

    Vorhandene Zeilen bleiben unangetastet, fehlende werden ergaenzt. Ein
    Buch aus einer Fassung, die noch keine ``offen``-Zeilen schrieb, kommt
    damit unveraendert durch: Was drinsteht, gilt; nur Luecken fuellt der
    Befund.

    Entschieden wird hier nichts weiter - ``_einmal`` liest die Herkunft
    spaeter selbst aus dem Buch, nicht aus einer mitgefuehrten Menge im
    Speicher.

    ⚠️ **Hier steht die einzige Gelegenheit, den Befund festzuhalten.** Solange
    das Buch Luecken hat, kommt zu jedem Schritt sein Urteil samt Proben ins
    Protokoll - einmal je Datenbank, danach nie wieder. Ab dem zweiten Start
    ist das Buch voll, und diese Funktion schweigt; nur eine liegengebliebene
    ``offen``-Zeile wird noch einmal angesagt, denn ihr Schritt laeuft gleich.

    ⚠️ **Auf ``INFO`` und nicht auf der Diagnose-Stufe.** ``init_db`` laeuft
    **vor** ``logs.apply_stored_mode()`` (siehe ``main.py``); eine gespeicherte
    ``detailed``-Stufe greift hier noch gar nicht. Und selbst wer sie ueber
    ``NEXVIEW_LOG_LEVEL`` setzt und neu startet, kaeme zu spaet: Die
    Entscheidung ist dann laengst gefallen und wird nicht noch einmal
    getroffen. Eine Zeile, die man nur zu spaet einschalten kann, ist keine.
    """
    with engine.connect() as verbindung:
        buch = dict(
            verbindung.exec_driver_sql(
                f"SELECT wanderung_name, wanderung_herkunft FROM {WANDERUNGSBUCH}"  # noqa: S608 - fester Name
            ).all()
        )

    # Eine ``offen``-Zeile im Buch heisst: Der Start, der sie geschrieben hat,
    # ist vor diesem Schritt abgebrochen. Er laeuft gleich nach - das gehoert
    # angesagt, denn der Befund dieses Laufs sieht das vorgerueckte Schema und
    # koennte die Wiederholung nicht mehr begruenden.
    for name in EINMAL_SCHRITTE:
        if buch.get(name) == OFFEN:
            logger.info(
                "Migration %r is recorded as open, a previous start did not finish it. "
                "It will run now",
                name,
            )

    # Lesen genuegt fast immer: Ab dem zweiten Start steht alles schon im Buch.
    # Eine Schreib-Transaktion nur fuers Nachsehen kostet einen Commit, und den
    # bezahlt die Testreihe rund 2400 mal.
    fehlend = [name for name in EINMAL_SCHRITTE if name not in buch]
    if not fehlend:
        return

    with engine.begin() as verbindung:
        for name in fehlend:
            if befund.get(name):
                _eintragen(verbindung, name, VORGEFUNDEN)
                logger.info(
                    "Migration %r recorded as already done, it will not run again. "
                    "Evidence: %s",
                    name,
                    spuren.get(name, "none recorded"),
                )
                if name == "_kontingente_dreiwertig_machen":
                    _umgedeutete_nullen_melden(verbindung)
            else:
                # Der Eintrag *vor* der Aenderung: was ein Schritt getan hat,
                # sagt er selbst, aber nur wenn er heil durchkommt.
                _eintragen(verbindung, name, OFFEN)
                logger.info(
                    "Migration %r has not run in this database yet and will run now. "
                    "Evidence: %s",
                    name,
                    spuren.get(name, "none recorded"),
                )


def _umgedeutete_nullen_melden(verbindung) -> None:
    """Einmalig sagen, dass frueher gesetzte Nullen umgedeutet worden sind.

    ⚠️ **Der Schaden ist schon eingetreten und nicht mehr rueckgaengig zu
    machen.** Auf jeder Installation ab 0.19 schlug
    ``_kontingente_dreiwertig_machen`` bei **jedem** Start wieder zu. Wer einem
    Konto ausdruecklich "darf nichts anfragen" gab, fand nach dem naechsten
    Neustart "unbegrenzt" vor. Nexview kann das nicht selbst reparieren: In der
    Datenbank steht danach dieselbe ``-1`` wie bei einem Konto, dem jemand
    absichtlich "unbegrenzt" gegeben hat, und der alte Schritt hat sich keine
    Kennungen gemerkt.

    Deshalb wird **nichts** geaendert, nur gesagt.

    ⚠️ **Und sie schweigt, wo nichts passiert sein kann.** Die Meldung haengt
    an zwei Bedingungen: Der Schritt wird gerade als *vorgefunden* eingetragen
    (nur solche Datenbanken hatten den alten Schritt ueberhaupt laufen), und es
    gibt ueberhaupt ein Konto mit ``-1``. Eine Warnung, die auch dort erscheint,
    wo es nichts zu sehen gibt, liest beim dritten Mal niemand mehr.
    """
    # Das Buch wird vor ``create_all`` geschrieben. Bei einer brandneuen
    # Installation gibt es die Kontotabelle hier also noch nicht - und wo
    # keine Konten sind, kann auch nichts umgedeutet worden sein.
    hat_konten = verbindung.exec_driver_sql(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='users'"
    ).scalar()
    if not hat_konten:
        return
    betroffen = verbindung.exec_driver_sql(
        "SELECT COUNT(*) FROM users WHERE storage_limit_gb = -1"
    ).scalar()
    if not betroffen:
        return
    logger.warning(
        "Storage limits: until this version, a stored 0 was rewritten to -1 on every "
        "start, not just once. A 0 set on purpose ('may not request anything') was "
        "therefore turned into 'unlimited' again after the next restart. %d account(s) "
        "currently hold -1 and may be affected. Nexview cannot repair this by itself: a "
        "rewritten 0 is indistinguishable from an 'unlimited' set on purpose, so nothing "
        "has been changed. Please check the storage limits of these accounts",
        betroffen,
    )


def _eintragen(verbindung, name: str, herkunft: str) -> None:
    """Eine Zeile ins Wanderungsbuch schreiben - oder eine ``offen``-Zeile heben.

    ⚠️ **Nur ``offen`` darf ueberschrieben werden.** Diese Herkunft ist die
    Ankuendigung "laeuft gleich"; fuehrt ``_einmal`` den Schritt dann aus,
    muss aus derselben Zeile ``ausgefuehrt`` werden - ein blosses
    ``INSERT OR IGNORE`` liesse sie fuer immer auf ``offen`` stehen, und der
    Schritt liefe bei jedem Start erneut. Die beiden fertigen Herkuenfte
    bleiben dagegen unantastbar: Ein Schritt darf sich auch **selbst**
    eintragen (``_kontingente_dreiwertig_machen`` tut das in derselben
    Transaktion wie seine Aenderung), und ``_einmal`` kommt danach ein zweites
    Mal vorbei. Ein Fehler waere das nicht, nur laut - deshalb prallt der
    zweite Versuch hier ab, statt Zeitstempel und Herkunft zu ueberschreiben.
    """
    verbindung.exec_driver_sql(
        f"INSERT INTO {WANDERUNGSBUCH} "  # noqa: S608 - fester Name
        "(wanderung_name, wanderung_am, wanderung_herkunft, wanderung_version) "
        "VALUES (?, ?, ?, ?) "
        "ON CONFLICT(wanderung_name) DO UPDATE SET "
        "wanderung_am = excluded.wanderung_am, "
        "wanderung_herkunft = excluded.wanderung_herkunft, "
        "wanderung_version = excluded.wanderung_version "
        f"WHERE {WANDERUNGSBUCH}.wanderung_herkunft = ?",
        (name, str(utcnow().replace(tzinfo=None)), herkunft, __version__, OFFEN),
    )


def _einmal(schritt: Callable[[], None]) -> None:
    """Einen Einmal-Schritt nur laufen lassen, wenn das Buch ihn nicht sperrt.

    ⚠️ **Die Entscheidung kommt aus dem Buch in der Datenbank, nicht aus einer
    mitgefuehrten Menge im Speicher.** Eine Menge, die durch ``init_db``
    weitergereicht wird, kann vom Stand der Datei abweichen, ohne dass es
    jemand sieht - genau so ein Verdacht stand einmal im Raum, als eine
    Einspielung eine bewusst gesetzte 0 doch umgedeutet hatte. Vier winzige
    Abfragen auf einer Tabelle mit vier Zeilen sind der Preis dafuer, dass
    diese Frage sich gar nicht mehr stellt.

    ``offen`` heisst "angesagt, aber nie fertig geworden" und sperrt darum
    nicht - der Schritt laeuft und die Zeile wird auf ``ausgefuehrt`` gehoben.
    Eine ganz fehlende Zeile heisst dasselbe; sie kommt im Regelfall nicht
    vor, weil ``_wanderungsbuch_nachtragen`` vorher alles eintraegt.

    ⚠️ **Die Zustandssperren in den Schritten selbst bleiben trotzdem
    stehen.** Zwei Schloesser sind hier billiger als eines: Das Buch schuetzt
    gegen ein spaeter geleertes Ziel (die Zieltabelle ist irgendwann leer, der
    Schritt wuerde wieder losziehen), die alte Sperre gegen einen Absturz
    zwischen Schritt und Bucheintrag.
    """
    name = schritt.__name__
    with engine.connect() as verbindung:
        herkunft = verbindung.exec_driver_sql(
            f"SELECT wanderung_herkunft FROM {WANDERUNGSBUCH} "  # noqa: S608 - fester Name
            "WHERE wanderung_name = ?",
            (name,),
        ).scalar()
    if herkunft is not None and herkunft != OFFEN:
        return
    schritt()
    with engine.begin() as verbindung:
        _eintragen(verbindung, name, AUSGEFUEHRT)
    logger.info("Migration %r ran", name)


def _kontingente_dreiwertig_machen() -> None:
    """Die Speichergrenze auf die neue Schreibweise bringen - **einmalig**.

    ⚠️ **Dieselbe Zahl hat ihre Bedeutung gewechselt.** Bis 0.19 hiess eine
    ``0`` bei ``storage_limit_gb`` "fuer dieses Konto unbegrenzt". Seit die
    Kontingente dreiwertig sind, heisst sie "darf nichts anfragen" - und
    "unbegrenzt" ist die ``-1``. Ohne diesen Schritt waere jedes so gesetzte
    Konto ueber Nacht **still gesperrt** worden, ohne dass jemand etwas
    geaendert haette.

    ``NULL`` bleibt ``NULL``: Es hiess vorher "es gilt die Standardgrenze" und
    heisst es weiter.

    ⚠️ **Bis 0.26 lief er nicht einmalig, sondern bei jedem Start.** Die drei
    anderen Wanderungen erkennen an ihren eigenen Daten, dass sie fertig sind
    ("steht schon eine Zeile in der Zieltabelle?"). Dieser hier kann das nicht:
    Eine frisch gesetzte ``0`` sieht aus wie eine alte. Ein Betreiber, der einem
    Konto ausdruecklich "darf nichts anfragen" gab, fand nach dem naechsten
    Neustart "unbegrenzt" vor - und niemand konnte sagen, warum. Seitdem haelt
    das Wanderungsbuch fest, dass er gelaufen ist.

    Ausserdem zieht der Kontingent-Zeitraum von den Konten in die
    Einstellungen um. Er gilt jetzt haus-weit; gab es unter den Konten genau
    einen abweichenden Wert, wird er uebernommen, damit sich fuer eine
    bestehende Installation nichts aendert. Waren mehrere verschiedene im
    Umlauf, gewinnt der haeufigste - eine Entscheidung muss fallen, und die
    Mehrheit trifft am wenigsten Leute.

    Laeuft bei jedem Start und trifft nach dem ersten Mal nichts mehr.
    """
    with engine.begin() as connection:
        ergebnis = connection.exec_driver_sql(
            "UPDATE users SET storage_limit_gb = -1 WHERE storage_limit_gb = 0"
        )
        if ergebnis.rowcount:
            logger.info(
                "Storage limit of %d account(s) migrated: 0 meant 'unlimited' and now "
                "means 'nothing allowed' - they were set to -1 (unlimited)",
                ergebnis.rowcount,
            )

        # ⚠️ **Der Umstellungs-Pardon.** War der alte Hauptschalter *aus*,
        # galten die gespeicherten GB-Grenzen bis eben gar nicht - weder die
        # des Hauses noch die der Konten. Ab jetzt gelten sie. Ohne diesen
        # Schritt waeren Leute nach dem Update schlagartig gesperrt, wegen
        # einer Zahl, die seit Monaten wirkungslos herumlag, und wegen einer
        # Zurechnung, von der sie nicht wussten, dass sie einmal zaehlen wuerde.
        #
        # Also dieselbe Regel wie beim frueheren Umschalten: alles ins Haus,
        # jedes Konto startet bei null. Keine Datei wird angefasst, gespeicherte
        # Grenzen bleiben stehen - sie greifen nur ab jetzt statt rueckwirkend.
        war_aus = connection.exec_driver_sql(
            "SELECT value FROM settings WHERE key = 'storage_enabled'"
        ).scalar()
        if war_aus is not None and (war_aus or "").strip().lower() not in {
            "on",
            "true",
            "1",
            "yes",
            "ja",
        }:
            ergebnis = connection.exec_driver_sql(
                "UPDATE storage_entries SET user_id = NULL, state = 'house', "
                "released_at = NULL, release_wish = NULL WHERE user_id IS NOT NULL"
            )
            if ergebnis.rowcount:
                logger.warning(
                    "Quotas merged: storage limits were inert until now, so %d item(s) "
                    "were moved to the household - every account starts at zero",
                    ergebnis.rowcount,
                )

        # Der alte Hauptschalter wird nicht mehr gelesen. Die Zeile stehen zu
        # lassen waere eine Einstellung, die es nicht mehr gibt - und beim
        # naechsten Blick in die Datenbank eine falsche Faehrte.
        connection.exec_driver_sql("DELETE FROM settings WHERE key = 'storage_enabled'")

        # ⚠️ **Der Bucheintrag gehoert hier hinein, in dieselbe Transaktion.**
        # Dieser Schritt ist der einzige der vier ohne eigene Zustandssperre;
        # ein Absturz zwischen der Aenderung und dem Eintrag liesse ihn beim
        # naechsten Start noch einmal ueber die Konten laufen. So faellt
        # entweder beides oder nichts. Die beiden Rueckspruenge weiter unten
        # liegen dahinter und tragen den Eintrag deshalb mit.
        _eintragen(connection, "_kontingente_dreiwertig_machen", AUSGEFUEHRT)

        # Der Zeitraum nur, solange niemand ihn haus-weit gesetzt hat: Ein
        # zweiter Lauf duerfte eine bewusste Wahl nicht ueberschreiben.
        schon_da = connection.exec_driver_sql(
            "SELECT COUNT(*) FROM settings WHERE key = 'quota_period'"
        ).scalar()
        if schon_da:
            return
        zeile = connection.exec_driver_sql(
            """
            SELECT quota_period, COUNT(*) AS anzahl
            FROM users
            WHERE quota_period IS NOT NULL AND quota_period != 'week'
            GROUP BY quota_period
            ORDER BY anzahl DESC
            LIMIT 1
            """
        ).first()
        if zeile is None:
            return
        # ⚠️ ``is_secret`` und ``updated_at`` sind Pflichtspalten - beim
        # rohen SQL springt kein Standardwert aus dem Modell ein. Ohne sie
        # scheitert das INSERT beim **Start**, also bei jeder Installation,
        # die gerade aktualisiert.
        connection.exec_driver_sql(
            "INSERT INTO settings (key, value, is_secret, updated_at) "
            "VALUES ('quota_period', ?, 0, ?)",
            (zeile[0], str(utcnow().replace(tzinfo=None))),
        )
        logger.info(
            "Quota period is now house-wide; adopted %r from %d account(s)",
            zeile[0],
            zeile[1],
        )


#: Die Posten, die nur der Medienserver angelegt haben kann: Film, nicht
#: verwaltet, kein Pfad. Radarr nennt zu jedem Film einen Pfad, und ein Posten
#: behaelt ihn, auch wenn er danach nur noch im Medienserver liegt.
_GEISTER = (
    "media_type = 'movie' AND arr_managed = 0 AND (path IS NULL OR path = '')"
)
_GEISTER_GIBT_ES = f"SELECT EXISTS(SELECT 1 FROM storage_entries WHERE {_GEISTER})"  # noqa: S608 - fester Text


def _medienserver_posten_abraeumen() -> None:
    """Die Speicherposten abraeumen, die der Medienserver angelegt hat - **einmalig**.

    Bis 1.0.0 durfte der Medienserver Posten anlegen, seitdem misst er nur
    weiter, was ein Beschaffungsweg gemeldet hat (``storage._aus_media_server``).
    An einer echten Anlage standen 81 solche Posten, alle dem Haus: 66 davon
    byte-gleich mit einer Datei, die Radarr schon meldete - Jellyfin hatte den
    Film ueber den Titel falsch zugeordnet -, und 14 echte Dateien, die Radarr
    nicht fuehrte. Beides zaehlt ab jetzt nicht mehr; ein Titel muss im
    Beschaffungsweg stehen, damit er zaehlt.

    ⚠️ **Das Merkmal taugt nur fuer den Bestand von heute, deshalb einmalig.**
    nexcrate nennt keinen Pfad. Ein Posten aus nexcrate, den der Medienserver
    ab jetzt weitermisst, sieht genauso aus - im Abgleich waere diese Regel
    falsch. Bis hierher konnte es ihn nicht geben: Der alte Zweig suchte
    fest unter der Arr-Fassung und liess jeden nexcrate-Posten fallen, sobald
    nexcrate ihn nicht mehr meldete.

    Auf die Posten zeigt kein Fremdschluessel; eine Anfrage, die einen davon
    trug, bleibt unberuehrt.
    """
    with engine.begin() as verbindung:
        if "storage_entries" not in {
            zeile[0]
            for zeile in verbindung.exec_driver_sql(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }:
            return
        ergebnis = verbindung.exec_driver_sql(
            f"DELETE FROM storage_entries WHERE {_GEISTER}"  # noqa: S608 - fester Text
        )
        if ergebnis.rowcount:
            logger.info(
                "Storage: %d movie entries that only the media server knew were removed - "
                "a title now has to be in Radarr or nexcrate to count",
                ergebnis.rowcount,
            )


def _fassungen_einfuehren() -> None:
    """Von zwei festen Stufen auf Fassungen umziehen - **einmalig**.

    Bauplan NEX-Modus, Abschnitt 2.2. Was bisher ``standard`` oder ``uhd``
    hiess, traegt jetzt die Kennung einer Fassung. Im ARR-Betrieb ist das die
    Instanz: ``movie`` + ``standard`` wird ``radarr-standard``, ``tv`` +
    ``uhd`` wird ``sonarr-uhd``.

    * **Anfragen:** ``tier`` wird ``fassung_kennung``. ``beschaffung`` steht
      schon auf ``arr``, das bringt die neue Spalte als Vorgabe mit.
    * **Speicherposten:** ebenso, und der Schluessel wird umgeschrieben -
      ``movie:standard:tmdb:603`` wird ``movie:radarr-standard:tmdb:603``.
      Massgeblich ist das zweite Glied des **Schluessels**, nicht die Spalte:
      Auf ihm beruht die Eindeutigkeit, und nur so kann das Umschreiben keine
      zwei Posten auf denselben neuen Schluessel legen.
    * **Konten:** die drei 4K-Haken werden Zeilen in ``fassung_rechte``, je
      eine fuer ``radarr-uhd`` und ``sonarr-uhd``, und nur, wo ein Haken
      gesetzt war. ``auto_approve_uhd`` galt fuer beide Medienarten und geht
      deshalb an beide Zeilen.
    * **Einladungen:** dieselbe Abbildung nach ``invite_fassung_rechte``.
    * **Regeln** bleiben, wie sie sind: ``hd`` und ``uhd`` sind Klassen und
      behalten ihre Bedeutung auch dann, wenn es mehr als eine Fassung je
      Klasse gibt (``services/regeln``).

    Danach werden die Stufen-Spalten entfernt (``STUFEN_SPALTEN``). Eine
    Spalte, die niemand mehr liest, waere eine zweite, veraltete Wahrheit -
    und die Sicherung vor dem Update (``_backup_database``) haelt den alten
    Stand fest. Der Rueckweg ist diese Sicherung, nicht ein Schritt in der App.

    ⚠️ **Alles in einer Transaktion, samt Bucheintrag.** SQLite nimmt auch
    ``DROP COLUMN`` in die Transaktion. Bricht etwas ab, bleibt die Datenbank,
    wie sie war, und das Buch sagt ``offen``: Der naechste Start versucht es
    noch einmal an denselben Daten.
    """
    from .services.fassungen import arr_kennung

    def kennung(art: str, stufe: str | None) -> str | None:
        try:
            return arr_kennung(art, stufe or "standard")
        except (KeyError, ValueError):
            # ⚠️ **Erst normalisieren, dann aufgeben.** ``'UHD'`` oder ``' uhd
            # '`` sind keine unbekannte Stufe - nur anders geschrieben (eine
            # Zwischenversion, ein Eingriff von Hand). Ohne diesen zweiten
            # Versuch zog der Rueckfall darunter auch sie still auf
            # Standard, obwohl klar gemeint war: 4K.
            genormt = (stufe or "").strip().lower()
            if genormt and genormt != "standard":
                try:
                    return arr_kennung(art, genormt)
                except (KeyError, ValueError):
                    pass
            # Eine Stufe, die auch genormt weder leer noch ``standard``/``uhd``
            # ist: lieber die Hauptfassung dieser Medienart als eine Zeile, die
            # auf ``fassung_kennung = NULL`` stehen bleibt. Erfunden wird
            # nichts - nur dieselbe Zusage wie fuer eine Zeile ganz ohne
            # Stufe. Ist auch die Medienart selbst unbekannt, bleibt es bei
            # ``None``: das toleriert das Schema (``RequestPublic.fassung``).
            try:
                ergebnis = arr_kennung(art, "standard")
            except (KeyError, ValueError):
                return None
            if genormt and genormt != "standard":
                logger.warning(
                    "Fassungen migration: unknown tier %r for %r fell back to %r",
                    stufe,
                    art,
                    ergebnis,
                )
            return ergebnis

    with engine.begin() as verbindung:
        spalten = {
            tabelle: _existing_columns(verbindung, tabelle) for tabelle in STUFEN_SPALTEN
        }

        # --- Anfragen ------------------------------------------------------
        mit_stufe = "tier" in spalten["media_requests"]
        stufe_oder_nichts = "tier" if mit_stufe else "NULL"
        zeilen = verbindung.exec_driver_sql(
            f"SELECT id, media_type, {stufe_oder_nichts} FROM media_requests "  # noqa: S608 - feste Namen
            "WHERE fassung_kennung IS NULL"
        ).all()
        anfragen = [(kennung(art, stufe), nummer) for nummer, art, stufe in zeilen]
        gefunden = [paar for paar in anfragen if paar[0] is not None]
        if gefunden:
            verbindung.exec_driver_sql(
                "UPDATE media_requests SET fassung_kennung = ? WHERE id = ?", gefunden
            )
        ohne = len(anfragen) - len(gefunden)
        if ohne:
            logger.warning(
                "Versions: %d request(s) have a media type or tier Nexview does not "
                "know and got no version",
                ohne,
            )

        # --- Speicherposten -----------------------------------------------
        mit_stufe = "tier" in spalten["storage_entries"]
        stufe_oder_nichts = "tier" if mit_stufe else "NULL"
        posten = verbindung.exec_driver_sql(
            f"SELECT id, key, media_type, {stufe_oder_nichts} FROM storage_entries "  # noqa: S608 - feste Namen
            "WHERE fassung_kennung IS NULL"
        ).all()
        umgeschrieben: list[tuple[str | None, str, int]] = []
        abweichend = 0
        for nummer, schluessel, art, stufe in posten:
            teile = (schluessel or "").split(":", 2)
            if len(teile) == 3 and teile[1] in ("standard", "uhd"):
                neu = kennung(teile[0], teile[1])
                if stufe and stufe != teile[1]:
                    abweichend += 1
                if neu is not None:
                    umgeschrieben.append((neu, f"{teile[0]}:{neu}:{teile[2]}", nummer))
                    continue
            # Ein Schluessel ohne Stufe an zweiter Stelle kam nie vor; bleibt
            # er trotzdem, bleibt er unangetastet und bekommt nur die Kennung.
            umgeschrieben.append((kennung(art, stufe), schluessel, nummer))
        if umgeschrieben:
            verbindung.exec_driver_sql(
                "UPDATE storage_entries SET fassung_kennung = ?, key = ? WHERE id = ?",
                umgeschrieben,
            )
        if abweichend:
            logger.warning(
                "Versions: %d storage item(s) had a tier column that disagreed with "
                "their key; the key decided",
                abweichend,
            )

        # --- Konten ---------------------------------------------------------
        konto = spalten["users"]
        rechte: list[tuple[int, str, bool, bool]] = []
        if {"can_request_uhd_movies", "can_request_uhd_series", "auto_approve_uhd"} <= konto:
            for nummer, filme, serien, auto in verbindung.exec_driver_sql(
                "SELECT id, can_request_uhd_movies, can_request_uhd_series, "
                "auto_approve_uhd FROM users"
            ):
                for fassung, anfragen_recht in (
                    (kennung("movie", "uhd"), filme),
                    (kennung("tv", "uhd"), serien),
                ):
                    if anfragen_recht or auto:
                        rechte.append((nummer, fassung, bool(anfragen_recht), bool(auto)))
        if rechte:
            verbindung.exec_driver_sql(
                "INSERT OR IGNORE INTO fassung_rechte "
                "(user_id, fassung_kennung, anfragen, auto_freigabe) VALUES (?, ?, ?, ?)",
                rechte,
            )

        # --- Einladungen ----------------------------------------------------
        einladung = spalten["auth_tokens"]
        vorgaben: list[tuple[str, int]] = []
        if {
            "invite_can_request_uhd_movies",
            "invite_can_request_uhd_series",
            "invite_auto_approve_uhd",
        } <= einladung:
            for nummer, filme, serien, auto in verbindung.exec_driver_sql(
                "SELECT id, invite_can_request_uhd_movies, invite_can_request_uhd_series, "
                "invite_auto_approve_uhd FROM auth_tokens WHERE invite_fassung_rechte IS NULL"
            ):
                liste = [
                    {"kennung": fassung, "anfragen": bool(recht), "auto_freigabe": bool(auto)}
                    for fassung, recht in (
                        (kennung("movie", "uhd"), filme),
                        (kennung("tv", "uhd"), serien),
                    )
                    if recht or auto
                ]
                if liste:
                    vorgaben.append((json.dumps(liste), nummer))
        if vorgaben:
            verbindung.exec_driver_sql(
                "UPDATE auth_tokens SET invite_fassung_rechte = ? WHERE id = ?", vorgaben
            )

        # --- Die Stufen-Spalten gehen --------------------------------------
        entfernt = []
        for tabelle, alte in STUFEN_SPALTEN.items():
            for spalte in alte:
                if spalte in spalten[tabelle]:
                    verbindung.exec_driver_sql(
                        f'ALTER TABLE "{tabelle}" DROP COLUMN "{spalte}"'
                    )
                    entfernt.append(f"{tabelle}.{spalte}")

        _eintragen(verbindung, "_fassungen_einfuehren", AUSGEFUEHRT)

    logger.info(
        "Versions introduced: %d request(s), %d storage item(s), %d permission row(s), "
        "%d invitation(s) moved; removed columns: %s",
        len(gefunden),
        len(umgeschrieben),
        len(rechte),
        len(vorgaben),
        ", ".join(entfernt) or "none",
    )


def _verknuepfungen_in_die_tabelle() -> None:
    """Die eine Medienserver-Identitaet je Benutzer in ihre Tabelle.

    Dasselbe Muster wie ``_verbindung_in_die_tabelle``, eine Ebene tiefer: Dort
    wanderte der *Server* aus flachen Werten in eine Tabelle, hier die
    *Identitaeten der Menschen*. Der Grund ist derselbe - bis 0.18.0 konnte es
    nur eine geben, im Parallelbetrieb sind es zwei.

    Der Schritt laeuft **genau einmal**: Steht schon eine Zeile da, passiert
    nichts.

    ⚠️ **Anders als beim Server bleiben die alten Spalten stehen und behalten
    ihren Wert.** Beim Server wurden sie geleert, damit es nicht zwei
    Wahrheiten gibt. Hier waere genau das falsch: Die Spalten am Benutzer
    fuehren weiterhin die *zuletzt* verknuepfte Identitaet, und ein gutes
    Dutzend Stellen liest sie - Profil, Anmeldung, Wiedererkennen. Sie zu
    leeren hiesse, jeden Benutzer bei laufendem Betrieb als "nicht verbunden"
    dastehen zu lassen. Gepflegt werden sie ab jetzt von
    ``mediaserver_accounts.link``.

    Das Token wandert verschluesselt und ungeoeffnet - wie beim Server auch.
    """
    with engine.begin() as connection:
        schon_da = connection.exec_driver_sql(
            "SELECT COUNT(*) FROM user_media_server_accounts"
        ).scalar()
        if schon_da:
            return

        zeilen = connection.exec_driver_sql(
            "SELECT id, mediaserver_provider, mediaserver_account_id, "
            "mediaserver_username, mediaserver_email, mediaserver_thumb, "
            "mediaserver_linked_at, watchlist_token, watchlist_connected_at, "
            "watchlist_token_invalid_at FROM users "
            "WHERE mediaserver_provider IS NOT NULL "
            "AND mediaserver_provider != '' "
            "AND mediaserver_account_id IS NOT NULL "
            "AND mediaserver_account_id != ''"
        ).fetchall()
        if not zeilen:
            return

        jetzt = str(utcnow().replace(microsecond=0))
        for zeile in zeilen:
            connection.exec_driver_sql(
                "INSERT INTO user_media_server_accounts "
                "(user_id, provider, account_id, username, email, thumb, "
                "linked_at, token, token_connected_at, token_invalid_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    zeile[0],
                    zeile[1],
                    zeile[2],
                    zeile[3],
                    zeile[4],
                    zeile[5],
                    zeile[6] or jetzt,
                    zeile[7],
                    zeile[8],
                    zeile[9],
                ),
            )
        logger.info(
            "Personal media server links moved into their own table: %d account(s)",
            len(zeilen),
        )


def _oidc_nach_bauplan() -> None:
    """Anmelde-Anbieter und Verknuepfungen von 1.0.1 in die Tabellen des Anmeldemoduls.

    Die Arbeit macht ``services.oidc_store.nach_bauplan_wandern``; dort steht,
    was mit welcher Zeile geschieht. Die Sicherung davor legt ``init_db`` an,
    weil die neuen Spalten und ``oidc_links`` eine Schema-Aenderung sind.
    """
    from .services import oidc_store

    oidc_store.nach_bauplan_wandern(engine)


def _existing_columns(connection, table_name: str) -> set[str]:
    return {
        row[1]
        for row in connection.exec_driver_sql(f"PRAGMA table_info('{table_name}')").fetchall()
    }


def _existing_indexes(connection, table_name: str) -> set[str]:
    return {
        row[1]
        for row in connection.exec_driver_sql(f"PRAGMA index_list('{table_name}')").fetchall()
    }


def _pending_changes() -> list[str]:
    """Was muesste an der bestehenden Datenbank geaendert werden?

    Dient nur als Ausloeser fuer die Sicherung. Die Pruefung nutzt bewusst
    dieselben PRAGMA-Abfragen wie die Aenderungsschritte weiter unten: waeren
    es zwei unterschiedliche Verfahren, koennte diese Funktion dauerhaft eine
    Aenderung melden, die dort schon als erledigt gilt - und Nexview wuerde bei
    jedem Start eine neue Sicherung anlegen.
    """
    if not _settings.db_path.exists():
        return []  # frische Installation, es gibt nichts zu sichern

    offen: list[str] = []
    with engine.connect() as connection:
        tabellen = {
            row[0]
            for row in connection.exec_driver_sql(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }

        for table in Base.metadata.sorted_tables:
            if table.name not in tabellen:
                offen.append(f"Tabelle {table.name}")
                continue

            spalten = _existing_columns(connection, table.name)
            offen.extend(
                f"Spalte {table.name}.{column.name}"
                for column in table.columns
                if column.name not in spalten
            )

            indizes = _existing_indexes(connection, table.name)
            offen.extend(
                f"Index {index.name}" for index in table.indexes if index.name not in indizes
            )

    return offen


def _backup_database(stand: str | None = None) -> Path | None:
    """Kopie der Datenbank anlegen, bevor sie veraendert wird.

    ``stand`` ist die Fassung, deren Daten die Kopie enthaelt (``_datenstand``).
    Sie steht im Namen und im Steckbrief, damit die alte Fassung die Kopie als
    ihre eigene erkennt und einspielen laesst; der Kommentar nennt das Update.
    Zurueck kommt der Pfad der Kopie, oder ``None``, wenn sie nicht entstand.

    Die eigentliche Arbeit macht ``services.sicherung`` - dort liegt auch das
    Auflisten und das Ausliefern als verschluesseltes Archiv, und beides muss
    denselben Ordner und dieselben Namen sehen wie das hier.

    Scheitert die Sicherung, kommt ``None`` zurueck, und ``init_db``
    entscheidet: Ergaenzt die Wanderung nur Spalten, laeuft der Start weiter
    (ein Container, der daran nicht hochkommt, waere schlimmer als eine
    fehlende Sicherung). Deutet sie Bestandsdaten um, haelt er an - siehe
    ``_ohne_sicherung_anhalten``.
    """
    # Erst hier importiert - ``sicherung`` greift auf ``engine`` aus diesem
    # Modul zu, ein Import oben waere ein Ring.
    from .services import sicherung

    try:
        return sicherung.anlegen(
            art=sicherung.AUTOMATISCH, kommentar=f"{sicherung.VOR_UPDATE}{__version__}", version=stand
        )
    except Exception as fehler:  # noqa: BLE001 - Start darf daran nicht scheitern
        logger.warning("Database backup failed: %s", fehler)
        return None


def _prune_backups(ordner: Path, behalten: int = BACKUPS_TO_KEEP) -> None:
    """Alte automatische Staende wegraeumen.

    Bleibt als Einstiegspunkt bestehen, weil Tests und aeltere Aufrufe ihn
    kennen; die Regel selbst - von Hand angelegte Sicherungen bleiben liegen -
    steht in ``services.sicherung``.
    """
    from .services import sicherung

    sicherung.aufraeumen(behalten=behalten, ordner_=ordner)


def _sql_literal(wert: object) -> str | None:
    """Standardwert einer Spalte als SQL-Literal - oder ``None``, wenn er sich
    nicht ausdruecken laesst.

    Die Reihenfolge der Pruefungen ist hier entscheidend: Auswahllisten (Rolle,
    Status, Kontingent-Zeitraum) erben in Nexview von ``str``, und ``bool``
    erbt von ``int``. Wer zuerst auf ``str`` bzw. ``int`` prueft, schreibt
    ``DEFAULT <QuotaPeriod.week: 'week'>`` in das ALTER TABLE - und die
    Datenbank eines aktualisierten Nexview laesst sich nicht mehr oeffnen.
    """
    if isinstance(wert, Enum):
        wert = wert.value
    if wert is None:
        return "NULL"
    if isinstance(wert, bool):
        return "1" if wert else "0"
    if isinstance(wert, (int, float)):
        return str(wert)
    if isinstance(wert, datetime):
        # Genau das Format, in dem SQLAlchemy Zeitstempel in SQLite ablegt.
        return "'" + str(wert) + "'"
    if isinstance(wert, str):
        return "'" + wert.replace("'", "''") + "'"
    return None


# Unterscheidet "kein Standardwert vorhanden" von "Standardwert ist NULL".
# Ohne diese Trennung wuerde eine Pflichtspalte ohne Standardwert stillschweigend
# ein ``DEFAULT NULL`` bekommen statt den beabsichtigten deutlichen Fehler.
_KEIN_WERT = object()


def _default_value(column) -> object:
    """Standardwert einer Spalte ermitteln - auch wenn er berechnet wird.

    Zeitstempel wie ``created_at`` haben eine Funktion als Standardwert. In ein
    ALTER TABLE laesst sich keine Funktion schreiben, also wird sie hier einmal
    ausgefuehrt: die bereits vorhandenen Zeilen bekommen damit den Zeitpunkt des
    Updates. Neue Zeilen holen ihren Wert weiterhin wie gewohnt aus dem Modell.
    """
    default = column.default
    if default is None:
        return _KEIN_WERT
    if default.is_scalar:
        return default.arg
    if default.is_callable:
        try:
            # SQLAlchemy verpackt parameterlose Funktionen so, dass sie einen
            # Kontext entgegennehmen; andere Fassungen kommen ohne aus.
            return default.arg(None)
        except TypeError:
            try:
                return default.arg()
            except Exception:  # noqa: BLE001
                return _KEIN_WERT
        except Exception:  # noqa: BLE001
            return _KEIN_WERT
    return _KEIN_WERT


def _add_missing_columns() -> None:
    """Spalten nachruesten, die in neueren Nexview-Versionen dazugekommen sind.

    ``create_all`` legt nur fehlende *Tabellen* an. Ohne diesen Schritt wuerde
    eine bestehende Installation nach einem Update auf fehlende Spalten laufen.
    SQLite kann Spalten problemlos anhaengen, solange sie einen Standardwert
    haben oder NULL erlauben.
    """
    with engine.begin() as connection:
        for table in Base.metadata.sorted_tables:
            vorhanden = _existing_columns(connection, table.name)
            if not vorhanden:
                continue  # Tabelle gibt es (noch) nicht

            for column in table.columns:
                if column.name in vorhanden:
                    continue

                typ = column.type.compile(dialect=engine.dialect)
                klausel = f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {typ}'

                wert = _default_value(column)
                literal = None if wert is _KEIN_WERT else _sql_literal(wert)

                if literal is not None:
                    klausel += f" DEFAULT {literal}"
                elif not column.nullable:
                    # Ohne Standardwert kann eine Pflichtspalte nicht ergaenzt
                    # werden - dann lieber sichtbar scheitern als still.
                    raise RuntimeError(
                        f"Spalte {table.name}.{column.name} fehlt und hat keinen Standardwert."
                    )

                logger.info("Database extended: %s.%s", table.name, column.name)
                connection.exec_driver_sql(klausel)


def _add_missing_indexes() -> None:
    """Indizes nachruesten, die zu neu ergaenzten Spalten gehoeren.

    ``create_all`` legt Indizes nur zusammen mit einer *neuen* Tabelle an. Bei
    einer bestehenden Installation bliebe die Eindeutigkeit der E-Mail-Adresse
    sonst unerzwungen - und Doppelkonten faenden ihren Weg hinein.
    """
    with engine.begin() as connection:
        for table in Base.metadata.sorted_tables:
            vorhanden = _existing_indexes(connection, table.name)
            for index in table.indexes:
                if index.name in vorhanden:
                    continue
                logger.info("Database extended: index %s", index.name)
                index.create(bind=connection)


def _verwaiste_spalten_melden() -> None:
    """Spalten, die die Datenbank noch hat und das Modell nicht mehr.

    ⚠️ **Die eine Stelle, an der Nexview Daten verlieren kann, ohne es zu
    sagen.** Der Startweg ergaenzt, was fehlt - Tabellen, Spalten, Indizes -,
    und das deckt den haeufigen Fall ab. Er kann aber nicht umbenennen. Wird im
    Modell aus ``display_name`` ein ``anzeigename``, legt der naechste Start
    eine **leere** neue Spalte an, laesst die Werte in der alten stehen und
    meldet nichts. Nachgestellt am 02.09.2026: Die Anwendung zeigte danach
    einen leeren Anzeigenamen, im Protokoll stand kein Wort, und beim naechsten
    Aufraeumen waeren die Werte wirklich fort gewesen.

    Repariert wird hier **nichts**. Eine Spalte automatisch zu loeschen waere
    genau der Griff, der Daten kostet; und ob eine verwaiste Spalte eine
    Umbenennung oder ein bewusster Rueckbau war, kann der Startweg nicht
    wissen. Er sagt es nur - einmal, deutlich, mit Namen.

    ``tests/test_schema_abdruck.py`` haelt die andere Haelfte fest: Dort faellt
    eine Umbenennung schon im Diff auf, bevor sie je eine Datenbank erreicht.
    """
    if not _settings.db_path.exists():
        return

    verwaist: list[str] = []
    with engine.connect() as connection:
        vorhandene_tabellen = {
            row[0]
            for row in connection.exec_driver_sql(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        for tabelle in Base.metadata.sorted_tables:
            if tabelle.name not in vorhandene_tabellen:
                continue
            im_modell = {spalte.name for spalte in tabelle.columns}
            for name in _existing_columns(connection, tabelle.name) - im_modell:
                verwaist.append(f"{tabelle.name}.{name}")

    if verwaist:
        logger.warning(
            "These columns exist in the database but not in the model any more: %s. "
            "Nothing was changed. If a column was renamed, its values are still in the "
            "old one and the new one is empty - move them across before the next "
            "cleanup removes it.",
            ", ".join(sorted(verwaist)),
        )


def get_db() -> Iterator[Session]:
    """FastAPI-Dependency: eine Datenbank-Session pro Anfrage."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def _altersgrenzen_aufraeumen() -> None:
    """Altersgrenzen an vollwertigen Konten entfernen.

    Frueher konnte der Administrator jedem Konto ein Alter geben. Seit es
    Kinderkonten gibt, ist das der falsche Weg: Wer ein vollwertiges Konto hat,
    gilt als volljaehrig, und Kinder werden von ihren Eltern gepflegt. Die
    Einstellung ist deshalb aus der Benutzerverwaltung verschwunden - und ohne
    diesen Schritt bliebe ein frueher beschraenktes Konto fuer immer
    beschraenkt, weil es keine Stelle mehr gaebe, an der man es aufhebt.

    Bei Kinderkonten bleibt das Alter selbstverstaendlich stehen; dort ist es
    genau das Feld, an dem die Sperre haengt.

    Laeuft bei jedem Start und trifft nach dem ersten Mal nichts mehr.
    """
    with engine.begin() as connection:
        ergebnis = connection.exec_driver_sql(
            "UPDATE users SET age = NULL WHERE age IS NOT NULL AND role != 'child'"
        )
        if ergebnis.rowcount:
            logger.info(
                "Age limit removed from %d adult account(s), it now applies to children only",
                ergebnis.rowcount,
            )


def _bewertungen_in_die_tabelle() -> None:
    """Bewertungen von den Anfragen an die Titel umhaengen.

    Bis 0.19 hing eine Bewertung an ``MediaRequest``. Damit durfte nur der
    Besteller urteilen - wer denselben Film spaeter sah und merkte, dass die
    Tonspur fehlt, hatte keine Moeglichkeit, es zu sagen. Seit 0.19 haengt sie
    am Titel, und die bestehenden muessen mit.

    ⚠️ **Laeuft genau einmal**, erkennbar an der leeren Zieltabelle - wie bei
    den Medienserver-Verbindungen. Ein zweiter Lauf wuerde vorhandene
    Bewertungen verdoppeln oder am Eindeutigkeitsschluessel scheitern.

    Die Spalten an der Anfrage bleiben vorerst stehen und werden nicht mehr
    gelesen. Sie zu loeschen hiesse, eine Tabelle in SQLite neu zu bauen - und
    solange sie niemanden stoeren, ist der stille Rueckweg mehr wert als die
    aufgeraeumte Spalte.
    """
    with engine.begin() as connection:
        schon_da = connection.exec_driver_sql("SELECT COUNT(*) FROM title_ratings").scalar()
        if schon_da:
            return

        # Dieselbe Person kann denselben Titel zweimal angefragt haben (etwa in
        # 1080p und 4K) und beide Male bewertet. Am Titel gibt es aber nur ein
        # Urteil - genommen wird das juengste.
        connection.exec_driver_sql(
            """
            INSERT INTO title_ratings (
                user_id, media_type, tmdb_id, season, rating, comment, title,
                reply, replied_at, file_size_bytes, outdated, created_at, updated_at
            )
            SELECT
                r.user_id, r.media_type, r.tmdb_id, r.season, r.rating, r.feedback,
                r.title, r.feedback_reply, r.replied_at,
                COALESCE(r.file_size_bytes, 0), COALESCE(r.rating_outdated, 0),
                COALESCE(r.rated_at, r.requested_at), COALESCE(r.rated_at, r.requested_at)
            FROM media_requests r
            WHERE r.rating IS NOT NULL
              AND r.id = (
                  SELECT r2.id FROM media_requests r2
                  WHERE r2.user_id = r.user_id
                    AND r2.media_type = r.media_type
                    AND r2.tmdb_id = r.tmdb_id
                    AND (r2.season IS r.season)
                    AND r2.rating IS NOT NULL
                  ORDER BY r2.rated_at DESC, r2.id DESC
                  LIMIT 1
              )
            """
        )


def _verbindung_in_die_tabelle() -> None:
    """Die eine Medienserver-Verbindung aus den Einstellungen in ihre Tabelle.

    Bis zum Parallelbetrieb lag sie in fuenf flachen Werten - Anbieter,
    Kennung, Name, Adresse, Token. Das ging, solange es nur eine geben konnte.

    Der Schritt laeuft **genau einmal**: Steht schon eine Zeile in der Tabelle,
    passiert nichts. Danach werden die alten Werte geleert, damit es nicht zwei
    Wahrheiten gibt - die zweite waere sonst genau die Art Altlast, die einem
    ein halbes Jahr spaeter als "warum steht da noch Plex" begegnet.

    ⚠️ **Das Token wandert verschluesselt und ungeoeffnet.** Es steht in beiden
    Tabellen als derselbe Text; entschluesselt wird es erst beim Benutzen. So
    braucht dieser Schritt weder den Schluessel noch den Einstellungsdienst -
    und ein Schluesselwechsel macht die Wanderung nicht kaputt, sondern
    hoechstens das Token, und das war vorher genauso.

    Die Client-Kennung bleibt, wo sie ist: Sie gehoert zur Installation, nicht
    zum Server.
    """
    with engine.begin() as connection:
        schon_da = connection.exec_driver_sql(
            "SELECT COUNT(*) FROM media_server_connections"
        ).scalar()
        if schon_da:
            return

        werte = dict(
            connection.exec_driver_sql(
                "SELECT key, value FROM settings WHERE key IN "
                "('mediaserver_provider', 'mediaserver_machine_id', "
                "'mediaserver_name', 'mediaserver_url', 'mediaserver_token')"
            ).all()
        )
        anbieter = (werte.get("mediaserver_provider") or "").strip()
        kennung = (werte.get("mediaserver_machine_id") or "").strip()
        if not anbieter or not kennung:
            # Nie verbunden gewesen, oder eine halbe Verbindung ohne Kennung -
            # daraus laesst sich keine Zeile machen, die den Zugriff pruefen
            # koennte. Dann lieber nichts.
            return

        # ⚠️ **Jede Spalte der Tabelle gehoert in diese Aufzaehlung.**
        #
        # Rohes SQL nennt die Spalten selbst, und Standardwerte aus dem Modell
        # gelten hier nicht - die kennt nur SQLAlchemy, nicht SQLite. Eine
        # vergessene Pflichtspalte laesst diesen Schritt scheitern, und mit ihm
        # den ganzen Start. Genau so passiert, als ``account_id`` dazukam.
        connection.exec_driver_sql(
            "INSERT INTO media_server_connections "
            "(provider, machine_id, name, url, token, account_id, connected_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                anbieter,
                kennung,
                werte.get("mediaserver_name") or "",
                werte.get("mediaserver_url") or "",
                werte.get("mediaserver_token") or "",
                # Leer: Eine Verbindung aus der Zeit davor kennt die
                # Kontonummer nicht. Der Adapter fragt dann wie bisher beim
                # Server nach - bei Plex und Jellyfin geht das.
                "",
                str(utcnow().replace(microsecond=0)),
            ),
        )
        connection.exec_driver_sql(
            "UPDATE settings SET value = '' WHERE key IN "
            "('mediaserver_provider', 'mediaserver_machine_id', "
            "'mediaserver_name', 'mediaserver_url', 'mediaserver_token')"
        )
        logger.info(
            "Media server connection moved into its own table: %r on %r",
            anbieter,
            werte.get("mediaserver_name") or kennung,
        )


# Tabellen mit einer Spalte ``providers`` - siehe ``UserWatched.providers``.
GESEHEN_TABELLEN = ("user_watched", "user_watched_seasons")


def _gesehen_herkunft_nachtragen() -> None:
    """Bestehenden Gesehen-Markern den Anbieter eintragen, von dem sie stammen.

    Vor dieser Spalte gab es genau einen Medienserver, also ist die Antwort
    eindeutig: Alles, was dasteht, kam von dem, der gerade verbunden ist.

    ⚠️ **Ohne diesen Schritt waeren die Marker herrenlos** - und der Abgleich
    kann eine herrenlose Zeile nicht zuordnen. Beim ersten Lauf eines zweiten
    Anbieters wuesste er nicht, ob "der andere Server sagt gesehen" gilt oder
    ob die Zeile einfach nur alt ist.

    Bewusst ueber rohes SQL statt ueber die Dienste: Diese Datei laeuft ganz am
    Anfang des Starts, und der Anbietername ist kein Geheimnis. Sie einzubinden
    brauchte ein Sitzungsobjekt und haette hier nichts zu suchen.

    Gelesen wird aus **beiden** Quellen: aus ``media_server_connections``,
    sobald es sie gibt, sonst aus den Einstellungen. Solange die Wanderung dahin
    noch nicht angeschaltet ist, steht der Anbieter naemlich weiterhin dort -
    und dieser Schritt soll von jener Umstellung unabhaengig richtig sein.

    Sind **mehrere** Server verbunden, passiert nichts: Dann liesse sich nicht
    mehr sagen, von welchem ein alter Marker stammt, und Raten waere schlimmer
    als eine leere Angabe.

    Ist gar kein Server verbunden, passiert ebenfalls nichts.

    Laeuft bei jedem Start und trifft nach dem ersten Mal nichts mehr.
    """
    with engine.begin() as connection:
        anbieter_liste = [
            zeile[0]
            for zeile in connection.exec_driver_sql(
                "SELECT provider FROM media_server_connections"
            )
            if zeile[0] and str(zeile[0]).strip()
        ]
        if not anbieter_liste:
            aus_einstellungen = connection.exec_driver_sql(
                "SELECT value FROM settings WHERE key = 'mediaserver_provider'"
            ).scalar()
            if aus_einstellungen and str(aus_einstellungen).strip():
                anbieter_liste = [str(aus_einstellungen).strip()]
        if len(anbieter_liste) != 1:
            return
        anbieter = anbieter_liste[0]

        for tabelle in GESEHEN_TABELLEN:
            ergebnis = connection.exec_driver_sql(
                f"UPDATE {tabelle} SET providers = ? "  # noqa: S608 - feste Namen
                "WHERE providers IS NULL OR providers = ''",
                (str(anbieter).strip(),),
            )
            if ergebnis.rowcount:
                logger.info(
                    "Watched: %d marker(s) in %s attributed to the connected server %r",
                    ergebnis.rowcount,
                    tabelle,
                    str(anbieter).strip(),
                )


# Tabellen, deren Spalte ``type`` eine ``NotificationType`` fuehrt.
MELDUNGSTABELLEN = ("notifications", "channel_outbox")


def _verwaiste_kinderwuensche_aufraeumen() -> None:
    """Kinderwuensche wegraeumen, deren Kind oder Elternteil es nicht mehr gibt.

    ⚠️ **Eine einzige solche Zeile legt die Wunschliste eines Elternteils
    lahm.** ``_wunsch_zeile`` in ``routers/children`` liest
    ``wunsch.child.display_name``; fehlt das Kind, ist das kein leerer Name,
    sondern ein ``AttributeError`` - und damit ein 500er fuer die ganze Liste,
    nicht nur fuer die eine Zeile.

    Wie solche Zeilen entstehen: ``ChildWish.child_id`` traegt keine
    ``ON DELETE``-Regel, weil nachgetragene Spalten in SQLite keine tragen
    koennen. Abgeraeumt wird deshalb ausdruecklich im Dienst - und genau ein
    Weg vergass es bis 0.27: ``DELETE /api/users/{id}`` auf ein Konto, das
    selbst ein Kind ist. Der Weg ist inzwischen dicht, aber Datenbanken, die
    ihn genommen haben, tragen die Zeilen weiter. Dasselbe gilt fuer
    eingespielte Staende aus einer anderen Installation, in der die Konten
    andere Nummern hatten.

    Auf **WARNING**, nicht INFO: Hier verschwinden Wuensche, die jemand einmal
    geaeussert hat. Dass sie ohnehin niemandem mehr zuzuordnen sind, macht das
    Loeschen richtig, aber nicht unsichtbar.

    Laeuft bei jedem Start und trifft nach dem ersten Mal nichts mehr.
    """
    with engine.begin() as connection:
        offen = connection.exec_driver_sql(
            "SELECT COUNT(*) FROM child_wishes "
            "WHERE child_id NOT IN (SELECT id FROM users) "
            "OR parent_id NOT IN (SELECT id FROM users)"
        ).scalar()
        if not offen:
            return

        connection.exec_driver_sql(
            "DELETE FROM child_wishes "
            "WHERE child_id NOT IN (SELECT id FROM users) "
            "OR parent_id NOT IN (SELECT id FROM users)"
        )
        logger.warning(
            "Removed %d child wish(es) whose child or parent account no longer exists. "
            "They could not be shown or decided any more.",
            offen,
        )


#: Wo Beispieltitel mit ihrem Namen gespeichert sein koennen: Tabelle,
#: Spalte des Titels, Spalte der TVDB-Kennung (nur wo es sie gibt).
#:
#: Nicht dabei sind die Tabellen, die nur aus echten Quellen gefuellt werden
#: (Medienserver, Radarr/Sonarr, nexcrate): Dort kann kein Beispieltitel stehen.
_BEISPIEL_TABELLEN: tuple[tuple[str, str, str | None], ...] = (
    ("media_requests", "title", "tvdb_id"),
    ("child_wishes", "title", "tvdb_id"),
    ("favorites", "title", None),
    ("title_ratings", "title", None),
    ("title_watches", "title", None),
    ("blocked_titles", "title", None),
    ("tickets", "media_title", None),
)
#: Die davon, die je Konto und Titel nur eine Zeile erlauben.
_BEISPIEL_EINDEUTIG = frozenset({"favorites", "title_ratings", "title_watches", "blocked_titles"})


def _beispieltitel_umziehen() -> None:
    """Gespeicherte Beispieltitel aus TMDBs Nummernraum in ihren eigenen holen.

    Bis 1.0.0 trugen die Beispieltitel Kennungen zwischen 900.000 und 990.000,
    und das sind echte TMDB-Kennungen. Trug jemand nach dem Beispielbetrieb
    einen TMDB-Schluessel ein, zeigte jede alte Beispielanfrage auf einen
    fremden, echten Titel - weiter als "wartet auf Freigabe". Seit
    1.0.0 haben sie einen eigenen Bereich (``demo_data.BEISPIEL_ANFANG``); was
    eine aeltere Fassung gespeichert hat, zieht hier nach.

    ⚠️ **Umgezogen wird nur, wo Nummer *und* Titel passen.** Unter derselben
    alten Nummer kann inzwischen ein echter Titel stehen, den jemand mit
    TMDB-Schluessel angefragt oder markiert hat. Der bleibt, wo er ist. Wo
    kein Titel gespeichert ist, laesst sich das nicht unterscheiden, und dann
    bleibt die Zeile ebenfalls stehen.

    Eine Zeile, die unter der neuen Nummer schon ein Gegenstueck hat (dasselbe
    Konto, derselbe Beispieltitel, etwa nach einem Rueckweg auf eine alte
    Fassung und zurueck), ist ein Doppel und geht; dort verbietet die
    Tabelle ohnehin zwei Zeilen.

    Laeuft bei jedem Start. Die Frage vorab ist eine Leseabfrage je Tabelle;
    geschrieben wird nur, wenn im alten Bereich ueberhaupt etwas steht.
    """
    from .mocks import demo_data

    unten, oben = demo_data.alte_kennungen_bereich()
    with engine.connect() as verbindung:
        tabellen = {
            zeile[0]
            for zeile in verbindung.exec_driver_sql(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        betroffen = []
        for tabelle, titelspalte, tvdb_spalte in _BEISPIEL_TABELLEN:
            if tabelle not in tabellen:
                continue
            spalten = _existing_columns(verbindung, tabelle)
            if not {"media_type", "tmdb_id", titelspalte} <= spalten:
                continue
            if verbindung.exec_driver_sql(
                f"SELECT EXISTS(SELECT 1 FROM {tabelle} "  # noqa: S608 - feste Namen
                "WHERE tmdb_id >= ? AND tmdb_id < ?)",
                (unten, oben),
            ).scalar():
                betroffen.append(
                    (tabelle, titelspalte, tvdb_spalte if tvdb_spalte in spalten else None)
                )
    if not betroffen:
        return

    umgezogen: dict[str, int] = {}
    with engine.begin() as verbindung:
        for tabelle, titelspalte, tvdb_spalte in betroffen:
            zahl = 0
            for art, titel, alt, neu, alt_tvdb, neu_tvdb in demo_data.alte_kennungen():
                wo = f"WHERE media_type = ? AND tmdb_id = ? AND {titelspalte} = ?"
                zahl += verbindung.exec_driver_sql(
                    f"UPDATE OR IGNORE {tabelle} SET tmdb_id = ? {wo}",  # noqa: S608 - feste Namen
                    (neu, art, alt, titel),
                ).rowcount
                # Was stehen blieb, hat unter der neuen Nummer schon ein Doppel.
                # Nur wo die Tabelle Doppel verbietet; eine Anfrage wird nie
                # geloescht.
                if tabelle in _BEISPIEL_EINDEUTIG:
                    zahl += verbindung.exec_driver_sql(
                        f"DELETE FROM {tabelle} {wo}",  # noqa: S608 - feste Namen
                        (art, alt, titel),
                    ).rowcount
                if tvdb_spalte and alt_tvdb is not None:
                    verbindung.exec_driver_sql(
                        f"UPDATE {tabelle} SET {tvdb_spalte} = ? "  # noqa: S608 - feste Namen
                        f"WHERE media_type = ? AND tmdb_id = ? AND {tvdb_spalte} = ?",
                        (neu_tvdb, art, neu, alt_tvdb),
                    )
            if zahl:
                umgezogen[tabelle] = zahl
    if umgezogen:
        logger.info(
            "Sample titles moved out of TMDB's number range, so they can never point "
            "at a real title: %s",
            ", ".join(f"{tabelle}={zahl}" for tabelle, zahl in umgezogen.items()),
        )


def _verwaiste_meldungsarten_aufraeumen() -> None:
    """Meldungen wegraeumen, deren Art es nicht mehr gibt.

    ⚠️ **Eine einzige unbekannte Zeile legt die ganze Glocke eines Kontos
    lahm.** ``Notification.type`` ist eine strikte Aufzaehlung; findet
    SQLAlchemy beim Auspacken einen Wert, den ``NotificationType`` nicht kennt,
    wirft es ``LookupError`` - und zwar nicht fuer die eine Zeile, sondern fuer
    die ganze Abfrage. Der Endpunkt antwortet mit 500, die Oberflaeche zeigt
    "Nichts Neues", und **der Zaehler daneben laeuft weiter**, weil er ueber
    ``func.count`` geht und nie eine Zeile auspackt. Genau diese Kombination
    macht den Fehler so tueckisch: Er sieht nicht aus wie ein Fehler, sondern
    wie ein Zaehler, der spinnt.

    Gemessen in einer echten Datenbank: vier Zeilen der Art
    ``watchlist_imported`` - ein Name, den es im Code laengst nicht mehr gibt -
    haben die Glocke eines Kontos dauerhaft blockiert und dabei eine **echte,
    ungelesene** Rueckmeldung mit verdeckt.

    Solche Zeilen entstehen, sobald eine Meldungsart umbenannt oder entfernt
    wird: ``init_db`` ergaenzt Tabellen, Spalten und Indizes, aber es fasst
    **niemals Zeileninhalte** an. Die alten Werte bleiben also liegen.

    Wer hier eine Art umbenennt, muss deshalb wissen: Ohne diesen Schritt ist
    das kein kosmetischer Eingriff, sondern eine kaputte Glocke bei jedem
    Konto, das eine solche Meldung hatte.

    Geloescht statt umgeschrieben, weil sich eine verschwundene Art nicht
    sinnvoll auf eine andere abbilden laesst - der Text stuende dann unter
    einer Ueberschrift, die nicht dazu gehoert. Auf **WARNING**, nicht INFO:
    Hier gehen Daten verloren, und das soll jemand sehen.

    Laeuft bei jedem Start und trifft nach dem ersten Mal nichts mehr,
    solange es vorwaerts geht. ⚠️ **Beim Zurueckrollen loescht dieser
    Schritt echte Daten, bei jedem Start aufs Neue:** Rollt der Betreiber das
    Abbild eine Fassung zurueck, sind alle Meldungen von Arten, die erst die
    neuere Fassung kennt, hier "unbekannt" und damit weg, aus
    ``notifications`` wie aus ``channel_outbox``. Das ist hingenommen, kein
    Versehen; wer nach einem missglueckten Update zurueckgeht, soll nur nicht
    ueberrascht sein, wohin die Meldungen der neuen Fassung verschwunden sind.
    """
    bekannt = sorted(art.value for art in NotificationType)
    frage = ", ".join("?" for _ in bekannt)

    with engine.begin() as connection:
        for tabelle in MELDUNGSTABELLEN:
            # Erst nachsehen, was da ist - die Namen sind der eigentliche
            # Hinweis fuer den Betreiber. Eine reine Anzahl sagt ihm nicht,
            # welche Umbenennung ihm das eingebrockt hat.
            fremd = [
                zeile[0]
                for zeile in connection.exec_driver_sql(
                    f"SELECT DISTINCT type FROM {tabelle} "  # noqa: S608 - feste Namen
                    f"WHERE type NOT IN ({frage})",
                    tuple(bekannt),
                )
            ]
            if not fremd:
                continue

            ergebnis = connection.exec_driver_sql(
                f"DELETE FROM {tabelle} WHERE type NOT IN ({frage})",  # noqa: S608
                tuple(bekannt),
            )
            logger.warning(
                "Removed %d row(s) from %s with unknown notification type(s): %s - "
                "these were unreadable and blocked the whole list for the affected users",
                ergebnis.rowcount,
                tabelle,
                ", ".join(sorted(fremd)),
            )


def _betreiber_bestimmen() -> None:
    """Wer traegt den Betreiber-Haken? - beim Hochfahren, einmal.

    Bei einer **bestehenden** Installation hat ihn nach dem Update niemand.
    Sie bekommt den aeltesten aktiven Administrator; das ist in aller Regel das
    Konto aus dem Einrichtungsassistenten. Ist ``NEXVIEW_BETREIBER`` gesetzt,
    gewinnt die Variable. Die Regeln stehen in ``services/betreiber.py``, hier
    haengt nur der Startweg daran.

    ⚠️ **Nicht in ``_add_missing_columns`` aufgehoben.** Das Nachtragen der
    Spalte ist eine Schema-Aenderung, das Vergeben des Hakens eine
    Entscheidung ueber Daten - und die muss auch bei einer Datenbank laufen,
    der die Spalte schon gehoert (etwa nach einer eingespielten Sicherung aus
    einer aelteren Fassung).
    """
    from .services import betreiber

    with SessionLocal() as db:
        betreiber.beim_start(db)


def _speicher_zurueckgeben_umstellen() -> None:
    """Die Datenbank einmalig auf ``auto_vacuum=INCREMENTAL`` umstellen.

    Ohne die Umstellung gibt SQLite die Seiten geloeschter Zeilen nie ans
    Dateisystem zurueck: die echte Datei stand bei 180 MB mit 81 Prozent
    Freiraum. Danach traegt ``platz_zurueckgeben`` den Freiraum am
    stuendlichen Sicherungstakt stueckweise ab.

    ⚠️ **Bewusst Pflegeschritt, kein Wanderungsbucheintrag.** Die Entscheidung
    haengt am direkt ablesbaren ``PRAGMA auto_vacuum``, ein zweiter Lauf
    richtet also keinen Schaden an. Und nur so heilt sich eine eingespielte
    Sicherung von vor der Umstellung von selbst: ``VACUUM INTO`` vererbt das
    ``auto_vacuum`` der Quelle (gemessen), die eingespielte Datei ist damit
    wieder NONE. Ein Bucheintrag reiste in ihr mit und hielte den Schritt fuer
    erledigt; das PRAGMA sagt beim ``init_db`` des Wiederherstellens die
    Wahrheit, und der Schritt laeuft einfach noch einmal.

    ⚠️ **PRAGMA, VACUUM und Checkpoint gehoeren auf dieselbe Verbindung.**
    Das PRAGMA allein wirkt nicht; erst das ``VACUUM`` baut die Datei um, und
    es nimmt dabei die Einstellung der eigenen Verbindung (gemessen). Das
    ``VACUUM`` braucht voruebergehend zusaetzlichen Platz etwa in
    Inhaltsgroesse, denn der Inhalt wird einmal gelesen und doppelt
    geschrieben (gemessen an der echten Kopie: 33,9 MB Datei plus 34,1 MB
    WAL); der Checkpoint TRUNCATE raeumt das WAL danach in Millisekunden
    wieder auf 0.

    Scheitert der Schritt, etwa mit SQLITE_BUSY durch eine offene Transaktion,
    dann laeuft der Start weiter: das PRAGMA meldet weiterhin 0, und der
    naechste Start versucht es erneut. Beim Start trifft das einmalige volle
    ``VACUUM`` keine laufende Anfrage (``main.py``, lifespan - bedient wird
    erst danach). Der zweite Aufrufer ist aber das **Einspielen einer
    Sicherung**: dort laeuft ``init_db`` mitten im Betrieb. Deshalb rufen die
    Einspiel-Endpunkte das Ganze per ``asyncio.to_thread`` - die
    Ereignisschleife bleibt frei, und ``sicherung._pflege_schloss`` haelt
    waehrenddessen den Takt fern. Auf einer frischen Datei kostet der
    ganze Schritt nur das Lesen des PRAGMAs plus ein leeres ``VACUUM``.
    """
    pfad = _settings.db_path
    try:
        verbindung = sqlite3.connect(pfad)
    except sqlite3.Error as fehler:
        logger.warning("Auto vacuum conversion skipped, database not readable: %s", fehler)
        return
    try:
        modus = verbindung.execute("PRAGMA auto_vacuum").fetchone()[0]
        if modus != 0:
            return
        seitengroesse = verbindung.execute("PRAGMA page_size").fetchone()[0]
        seiten = verbindung.execute("PRAGMA page_count").fetchone()[0]
        frei = verbindung.execute("PRAGMA freelist_count").fetchone()[0]
        vorher = pfad.stat().st_size
        # Die Kosten haengen am Inhalt, nicht an der Dateigroesse. Beide
        # Zahlen kommen ins Protokoll, bevor es losgeht, damit ein langsamer
        # Start auf NAS Platten dort erklaert ist.
        logger.info(
            "Converting database to incremental auto vacuum: file %.1f MB, "
            "content %.1f MB. This runs once and may delay this start on slow disks",
            vorher / 1048576,
            (seiten - frei) * seitengroesse / 1048576,
        )
        verbindung.execute("PRAGMA auto_vacuum=2")
        verbindung.execute("VACUUM")
        verbindung.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        logger.info(
            "Auto vacuum conversion done: file size %.1f MB before, %.1f MB after",
            vorher / 1048576,
            pfad.stat().st_size / 1048576,
        )
    except sqlite3.Error as fehler:
        logger.warning("Auto vacuum conversion failed, the next start retries: %s", fehler)
    finally:
        verbindung.close()


def platz_zurueckgeben(seiten: int = 1000) -> int:
    """Bis zu ``seiten`` freie Seiten ans Dateisystem zurueckgeben.

    Der laufende Teil der Selbstpflege: ``_speicher_zurueckgeben_umstellen``
    macht den Platz abtragbar, dieser Aufruf traegt ihn ab. Er haengt am
    stuendlichen Sicherungstakt (``services/sicherung.py``, ``_takt``).

    1000 Seiten sind rund 4 MB je Runde, gemessen in 8 bis 16 ms. Das Polster
    ist gross: die beobachtete Freiliste von 35668 Seiten entstand in rund 15
    Tagen, also etwa 100 Seiten je Stunde. Ein Blick auf die Freiliste vorab
    lohnt nicht, der Leerlauf kostet gemessen 0,08 ms und auf einer nicht
    umgestellten Datei 0,7 ms ohne Wirkung.

    Eigene sqlite3 Verbindung statt des Verbindungsvorrats, damit hier kein
    PRAGMA auf einer Vorratsverbindung liegen bleibt (siehe
    ``_fremdschluessel_sicherstellen``) und der Aufruf aus jedem Thread
    kommen darf.
    """
    verbindung = sqlite3.connect(_settings.db_path)
    try:
        vorher = verbindung.execute("PRAGMA freelist_count").fetchone()[0]
        # fetchall zwingt das PRAGMA zur Ausfuehrung; ohne Abholen bliebe das
        # Statement stehen und nichts wuerde freigegeben.
        verbindung.execute(f"PRAGMA incremental_vacuum({int(seiten)})").fetchall()
        nachher = verbindung.execute("PRAGMA freelist_count").fetchone()[0]
        # PASSIVE genuegt: die Hauptdatei schrumpft mit dem Checkpoint, und
        # niemand wird dafuer angehalten.
        verbindung.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchall()
    finally:
        verbindung.close()
    freigegeben = vorher - nachher
    if freigegeben:
        logger.info("Returned %d free pages to the file system", freigegeben)
    return freigegeben

