"""Technische Konfiguration von Nexview.

Hier stehen bewusst nur Betriebs-Einstellungen (Pfade, Token-Laufzeiten).
Die API-Keys von TMDB/Radarr/Sonarr liegen verschluesselt in der Datenbank
und werden ueber die Einstellungsseite gepflegt.
"""

from __future__ import annotations

import logging
import re
import secrets
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger("nexview.config")

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent

#: Rundenzahl fuer bcrypt im Betrieb. Steht hier als Konstante, damit die
#: Vorgabe und der Rueckfall bei unsinnigen Werten nicht auseinanderlaufen.
BCRYPT_ROUNDS_DEFAULT = 12


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="NEXVIEW_",
        env_file=(PROJECT_ROOT / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    secret_key: str = ""
    data_dir: Path = PROJECT_ROOT / "data"
    access_token_minutes: int = 30
    refresh_token_days: int = 30
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    static_dir: str = ""

    # Wie viele Runden bcrypt rechnet, wenn Nexview ein Passwort hasht.
    #
    # 12 ist die Vorgabe, und dabei bleibt es. Der Rechenaufwand **ist** der
    # Schutz: Jede Runde verdoppelt ihn. 12 Runden kosten rund 0,3 Sekunden je
    # Hash, 4 Runden rund eine Millisekunde. Wer die Zahl in einer echten
    # Installation herunterdreht, schwaecht jedes Passwort, das danach gesetzt
    # wird, und zwar dauerhaft: Nexview hasht beim Anmelden nicht nach
    # (``security.py`` kennt nur ``hashpw`` und ``checkpw``).
    #
    # ``NEXVIEW_BCRYPT_ROUNDS`` gibt es allein fuer den **Testlauf**. Die
    # Testreihe legt tausende Konten an und meldet sich tausende Male an; mit
    # 12 Runden geht der groessere Teil der Laufzeit fuer bcrypt drauf.
    # ``tests/conftest.py`` setzt die Variable deshalb auf 4, bevor ``app``
    # importiert wird. In ``.env.example`` und ``docker-compose.yml`` steht sie
    # bewusst **nicht**: Ein Betreiber hat keinen Anlass, daran zu drehen, und
    # was dort steht, wird ausprobiert.
    #
    # Bestehende Hashes bleiben unberuehrt. Die Rundenzahl steht im Hash selbst
    # (``$2b$12$...``), ``verify_password`` liest sie von dort; ein aelteres
    # Konto behaelt seine 12 also bis zum naechsten Passwortwechsel.
    bcrypt_rounds: int = BCRYPT_ROUNDS_DEFAULT

    # Unterpfad, unter dem Nexview hinter einem Reverse Proxy laeuft -
    # z. B. ``/nexview`` fuer ``https://example.com/nexview/``.
    #
    # Leer (Vorgabe) heisst: Nexview wohnt an der Wurzel, alles bleibt exakt
    # wie bisher. Ist der Pfad gesetzt, beantwortet Nexview jede Adresse
    # **doppelt** - mit und ohne Vorbau. Beides ist noetig, weil Proxys auf
    # zwei Arten eingestellt sind: Die einen reichen den Pfad mitsamt Vorbau
    # durch, die anderen schneiden ihn vorher ab. Ausserdem rufen der
    # Docker-Healthcheck und die Radarr-/Sonarr-Webhooks den Server direkt an
    # der Wurzel an. Details und Proxy-Beispiele stehen in der README unter
    # "Behind a reverse proxy".
    #
    # Der Wert wird beim Einlesen aufgeraeumt (fuehrender Schraegstrich wird
    # ergaenzt, ein abschliessender entfernt, eine versehentlich eingetragene
    # ganze Adresse auf ihren Pfad verkuerzt). ``/api`` ist als Vorbau
    # verboten - er wuerde mit der Schnittstelle selbst zusammenfallen.
    url_base: str = ""

    # Woher die Adresse des Anfragenden kommt - gebraucht von der
    # ``anmeldebremse``, die nach Konto **und** Adresse zaehlt.
    #
    # Leer lassen ist die sichere Vorgabe: Dann zaehlt nur das Konto. Nexview
    # weiss von sich aus naemlich nicht, ob es direkt am Netz haengt oder
    # hinter einem Reverse Proxy - und hinter einem Proxy sehen alle Anfragen
    # aus wie dieselbe Adresse. Eine Sperre nach Adresse wuerde dort beim
    # ersten Vertipper den ganzen Haushalt aussperren.
    #
    # ``proxy`` ist zugleich die Einstellung fuer vertraute Proxys: Nur mit ihr
    # gilt das Schema aus ``X-Forwarded-Proto`` (``WeitergereichtesSchemaMiddleware``).
    # Ab Werk vertraut Nexview selbst keinem Absender. ⚠️ uvicorn davor nimmt
    # den Kopf ab Werk von 127.0.0.1 (``--forwarded-allow-ips``), ganz und
    # nur bei genau ``http``/``https``; das betrifft nur Absender auf dem Rechner
    # selbst, etwa einen Proxy daneben im Host-Netzwerk.
    #
    # Erlaubt: direct | proxy | proxy:<Zahl>
    client_ip: str = ""

    # Ob das Sitzungs-Cookie das Merkmal ``Secure`` traegt - also nur ueber
    # HTTPS mitgeschickt wird.
    #
    # ``auto`` (Vorgabe) setzt es genau dann, wenn **diese Anfrage** ueber
    # https hereinkam. Das kann nie etwas kaputtmachen: Wer Nexview unter
    # ``http://192.168.0.10:8080`` betreibt, bekommt ein Cookie ohne Secure
    # und bleibt angemeldet - ein Secure-Cookie wuerde der Browser dort
    # wegwerfen, und niemand kaeme mehr hinein.
    #
    # Steht ein Reverse Proxy davor, der HTTPS abschliesst und intern
    # schlichtes http weiterreicht, kommt die Anfrage als ``http`` an. Dann
    # gibt es zwei Wege: ``NEXVIEW_CLIENT_IP=proxy`` (siehe ``client_ip``), mit
    # dem Nexview dem Schema des Proxys glaubt und ``auto`` ihm folgt, oder
    # ``NEXVIEW_COOKIE_SECURE=on``.
    #
    # ⚠️ ``X-Forwarded-Proto`` wird **nicht** geraten. Der Kopf ist genauso
    # faelschbar wie ``X-Forwarded-For`` und zaehlt deshalb nur mit derselben
    # Einstellung wie bei der Anmeldebremse, und dann nur der rechteste Wert
    # (``middleware.WeitergereichtesSchemaMiddleware``). Zwei Stellen mit
    # derselben Frage sollen dieselbe Antwort geben. Ein gefaelschter Wert
    # macht das Cookie hoechstens strenger.
    #
    # Erlaubt: auto | on | off
    cookie_secure: str = "auto"

    # Die Inhaltsregeln der Seite (Content-Security-Policy). Sie sagen dem
    # Browser, woher er laden und wohin er schicken darf; alles andere lehnt
    # er ab. Was sie bringt und was nicht, steht in ``services/csp.py``.
    #
    #   on           Regeln gelten (Vorgabe)
    #   report-only  Regeln werden nur **gemeldet**, nicht durchgesetzt -
    #                fuer alle, die erst in der Browser-Konsole nachsehen
    #                wollen, bevor sie scharf schalten
    #   off          gar keine Kopfzeile
    #
    # ⚠️ Der Notausschalter ist kein Zierrat: Eine zu enge Regel zeigt keine
    # Fehlermeldung, sondern eine halb geladene Seite.
    csp: str = "on"

    # Wer Nexview in einen Rahmen stecken darf. Vorgabe ``none`` - niemand.
    #
    # Wer Nexview in einem Uebersichts-Brett wie Organizr eingebettet hat,
    # setzt hier ``self`` oder die Adresse des Bretts. Sonst bleibt der Rahmen
    # dort leer, und zwar **ohne jede Fehlermeldung** - der Browser sagt es nur
    # in seiner Konsole.
    frame_ancestors: str = "none"

    # Zusaetzliche Bildquellen, mit Leerzeichen getrennt.
    #
    # Gebraucht, wenn die Poster im Kalender leer bleiben: Nexview reicht dort
    # die Adressen durch, die Radarr/Sonarr gespeichert haben, und die haengen
    # am Metadaten-Anbieter des Hauses. Die ueblichen sind schon erlaubt
    # (``services/csp.py``); wer einen anderen benutzt, traegt ihn hier nach.
    #
    # Beispiel: NEXVIEW_IMG_SOURCES=https://bilder.example.org
    img_sources: str = ""

    # Ueber welches Relay Mitteilungen an die eigene iPhone-App gehen.
    #
    # Apple nimmt Push nur vom Entwickler der App an, deshalb geht es nicht ohne.
    # Das Relay sieht nur ein versiegeltes Ticket und Inhalt, den allein das
    # Geraet oeffnen kann (``channels/app.py``). Solange kein Geraet angemeldet
    # ist, gibt es keine Verbindung dorthin.
    #
    # Leer schaltet diese Mitteilungen ab; die App bietet sie dann nicht an.
    push_relay: str = "https://push.nexapps.dev"

    # Notausgang fuer die Protokoll-Stufe: Ist ``NEXVIEW_LOG_LEVEL`` gesetzt,
    # gilt sie und die in der Oberflaeche gewaehlte Stufe wird ignoriert.
    # Gebraucht, wenn die Anwendung gar nicht erst startet - dann kommt man an
    # keine Oberflaeche, um die Diagnose einzuschalten.
    # Erlaubt: quiet | normal | detailed | trace (auch WARNING/INFO/DEBUG).
    log_level: str = ""

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("push_relay", mode="after")
    @classmethod
    def _normalize_push_relay(cls, value: str) -> str:
        wert = value.strip().rstrip("/")
        if not wert:
            return ""
        try:
            teile = urlsplit(wert)
            brauchbar = teile.scheme in ("http", "https") and bool(teile.hostname)
        except ValueError:
            brauchbar = False
        if not brauchbar:
            # Lieber hoerbar aus als bei jeder Mitteilung ein Fehlschlag.
            logger.warning(
                "NEXVIEW_PUSH_RELAY %r is not an http(s) address. Notifications "
                "to the iPhone app are switched off.",
                wert,
            )
            return ""
        return wert

    @field_validator("url_base", mode="before")
    @classmethod
    def _normalize_url_base(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        wert = value.strip()
        if not wert:
            return ""
        if "://" in wert:
            # Wer die ganze Adresse eintraegt, meint den Pfad darin.
            wert = urlsplit(wert).path
            logger.warning(
                "NEXVIEW_URL_BASE looks like a full address; using only its "
                "path %r. The setting takes just the path, e.g. /nexview.",
                wert,
            )
        wert = "/" + wert.strip("/")
        if wert == "/":
            return ""
        # Nur Zeichen, die in einem URL-Pfad nichts Besonderes bedeuten.
        # Alles andere (Leerzeichen, Doppelpunkte, ...) ist kein Unterpfad,
        # sondern ein Versehen - etwa ein von der Windows-Shell in einen
        # Laufwerkspfad verwandelter Wert. Stumm ausgeliefert ergaebe das
        # eine halb kaputte Seite ohne jede Fehlermeldung.
        if not re.fullmatch(r"[A-Za-z0-9/_.-]+", wert):
            logger.warning(
                "NEXVIEW_URL_BASE %r contains characters that do not belong "
                "in a URL path. Ignoring the setting; use something like "
                "/nexview.",
                wert,
            )
            return ""
        if wert == "/api" or wert.startswith("/api/"):
            logger.warning(
                "NEXVIEW_URL_BASE must not be %r - it would collide with the "
                "API itself. Ignoring the setting; pick a prefix like /nexview.",
                wert,
            )
            return ""
        return wert

    @field_validator("bcrypt_rounds", mode="after")
    @classmethod
    def _pruefe_bcrypt_rounds(cls, value: int) -> int:
        # bcrypt selbst nimmt nur 4 bis 31. Alles darunter oder darueber wirft
        # einen ValueError, und zwar erst beim ersten Hashen: also lange nach
        # dem Start, mitten in einer Anmeldung. Hier faellt es beim Einlesen
        # auf, wo es hingehoert.
        if not 4 <= value <= 31:
            logger.warning(
                "NEXVIEW_BCRYPT_ROUNDS=%s is outside the range bcrypt accepts "
                "(4 to 31). Falling back to %s.",
                value,
                BCRYPT_ROUNDS_DEFAULT,
            )
            return BCRYPT_ROUNDS_DEFAULT
        if value < BCRYPT_ROUNDS_DEFAULT:
            # Angenommen, aber nicht stillschweigend: Der Wert wirkt auf jedes
            # Passwort, das ab jetzt gesetzt wird, und niemand sieht es der
            # Anwendung an.
            logger.warning(
                "NEXVIEW_BCRYPT_ROUNDS=%s hashes passwords weaker than the "
                "default of %s. This setting exists for the test suite and "
                "does not belong in a real installation.",
                value,
                BCRYPT_ROUNDS_DEFAULT,
            )
        return value

    # Der Nothammer im Glaskasten: Wer sich als Betreiber aussperrt - Passwort
    # weg, Anmeldedienst tot, Konto unbrauchbar -, traegt hier den
    # **Benutzernamen** ein und startet den Behaelter neu. Dieses Konto traegt
    # danach den Betreiber-Haken.
    #
    # Bei einer neuen Installation braucht es die Variable nicht: Das Konto aus
    # dem Einrichtungsassistenten bekommt den Haken von selbst. Sie steht
    # normalerweise nirgends.
    #
    # ⚠️ **Sie wird bei jedem Start gelesen, nicht einmal.** Bleibt sie stehen,
    # ist der Betreiber dauerhaft von aussen festgelegt - die Uebergabe in der
    # Oberflaeche wird dann ausdruecklich verweigert (siehe
    # ``services/betreiber.py``), statt beim naechsten Neustart still
    # zurueckzuspringen.
    #
    # ⚠️ **Und die Abgrenzung, die ausgesprochen sein muss:** Der Betreiber-
    # Haken schuetzt gegen einen zweiten *Administrator*, nicht gegen jemanden
    # mit Zugriff auf den Server. Wer den Behaelter neu starten kann, hat
    # ohnehin die volle Kontrolle ueber Anwendung und Datenbank.
    betreiber: str = ""

    @property
    def db_path(self) -> Path:
        return self.data_dir / "nexview.db"

    @property
    def key_file(self) -> Path:
        return self.data_dir / "secret.key"

    def schluesseldatei_zuschliessen(self) -> None:
        """``secret.key`` nur fuer den Besitzer lesbar machen (0600).

        ⚠️ **Warum das noetig ist.** Der Schluessel entschluesselt die
        abgelegten Zugaenge zu Radarr, Sonarr, TMDB und dem Mailserver. Er
        entstand bisher mit den Rechten, die die Maske gerade hergab - im
        Docker-Abbild gemessen ``-rw-r--r--``, also lesbar fuer jeden Prozess
        im Behaelter und fuer jeden, der das eingehaengte Datenverzeichnis
        sehen kann.

        Das ist Haertung, kein geschlossenes Loch: Wer ``/data`` lesen darf,
        liest ohnehin ``nexview.db``. Aber die Verschluesselung der Zugaenge
        ist genau fuer den Fall gebaut, dass jemand die **Datenbank allein**
        in die Haende bekommt - eine hochgeladene Sicherung, eine Kopie fuer
        die Fehlersuche -, und dann soll der Schluessel nicht die Datei
        daneben mit denselben Rechten sein.

        ⚠️ Wird bei **jedem** Start gerufen, nicht nur beim Anlegen. Sonst
        bliebe jede bestehende Installation auf ihren alten Rechten stehen,
        und die Haertung gaelte nur fuer Neuinstallationen.

        Unter Windows setzt ``chmod`` nur das Schreibschutz-Bit; der Aufruf
        schadet dort nicht und wirkt eben nur unter Linux, wo Nexview laeuft.
        Schlaegt er fehl (Dateisystem ohne Rechte, etwa eine SMB-Freigabe),
        ist das kein Grund, den Start abzubrechen - ohne Schluessel gaebe es
        gar keinen Dienst mehr.
        """
        try:
            self.key_file.chmod(0o600)
        except OSError:  # noqa: S110 - siehe Docstring: Start darf nicht scheitern
            pass

    def resolved_secret_key(self) -> str:
        """Geheimen Schluessel liefern; beim ersten Start automatisch erzeugen.

        So muss der Nutzer beim Ausprobieren nichts konfigurieren, waehrend ein
        gesetztes ``NEXVIEW_SECRET_KEY`` (Docker/Produktion) immer Vorrang hat.
        """
        if self.secret_key:
            return self.secret_key

        self.data_dir.mkdir(parents=True, exist_ok=True)
        if self.key_file.exists():
            existing = self.key_file.read_text(encoding="utf-8").strip()
            if existing:
                # Auch die schon vorhandene Datei zuschliessen - siehe dort.
                self.schluesseldatei_zuschliessen()
                return existing

        generated = secrets.token_urlsafe(48)
        self.key_file.write_text(generated, encoding="utf-8")
        self.schluesseldatei_zuschliessen()
        return generated


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.data_dir = Path(settings.data_dir).expanduser().resolve()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    return settings
