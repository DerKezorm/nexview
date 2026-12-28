"""Einstiegspunkt von Nexview.

Im Docker-Container liefert dieselbe Anwendung sowohl die API unter ``/api/*``
als auch das gebaute React-Frontend aus. Im Entwicklungsmodus laeuft das
Frontend separat auf dem Vite-Server und wird ueber CORS erlaubt.
"""

from __future__ import annotations

import asyncio
import json
import mimetypes
import os
import re
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
)
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__, api_texte
from .config import get_settings
from .db import init_db
from .deps import require_adult
from .middleware import (
    BasisPfadMiddleware,
    RequestContextMiddleware,
    SicherheitskopfMiddleware,
    WeitergereichtesSchemaMiddleware,
    unhandled_error,
)
from .routers import (
    about as about_router,
)
from .routers import (
    admin_requests,
    auth,
    discover,
    notifications,
    onboarding,
    setup,
    users,
)
from .routers import (
    analyse as analyse_router,
)
from .routers import (
    app1 as app1_router,
)
from .routers import (
    app_kopplung as app_kopplung_router,
)
from .routers import (
    app_push as app_push_router,
)
from .routers import (
    beschaffung as beschaffung_router,
)
from .routers import (
    blocklist as blocklist_router,
)
from .routers import (
    calendar as calendar_router,
)
from .routers import (
    channels as channels_router,
)
from .routers import (
    children as children_router,
)
from .routers import (
    dashboard as dashboard_router,
)
from .routers import (
    details as details_router,
)
from .routers import (
    downloads as downloads_router,
)
from .routers import (
    favorites as favorites_router,
)
from .routers import (
    feedback as feedback_router,
)
from .routers import (
    geraete_code as geraete_code_router,
)
from .routers import (
    hausordnung as hausordnung_router,
)
from .routers import (
    home as home_router,
)
from .routers import (
    kids as kids_router,
)
from .routers import (
    logs as logs_router,
)
from .routers import (
    mediaserver as mediaserver_router,
)
from .routers import (
    oidc as oidc_router,
)
from .routers import (
    push as push_router,
)
from .routers import (
    regeln as regeln_router,
)
from .routers import (
    requests as requests_router,
)
from .routers import (
    settings as settings_router,
)
from .routers import (
    sicherungen as sicherungen_router,
)
from .routers import (
    stats as stats_router,
)
from .routers import (
    stoebern as stoebern_router,
)
from .routers import (
    storage as storage_router,
)
from .routers import (
    streaming as streaming_router,
)
from .routers import (
    tickets as tickets_router,
)
from .routers import (
    umstieg as umstieg_router,
)
from .routers import (
    v1 as v1_router,
)
from .routers import (
    watch as watch_router,
)
from .routers import (
    watchlist as watchlist_router,
)
from .seerr_api import lauscher as seerr_lauscher
from .services import (
    beschaffung,
    channel_outbox,
    csp,
    fassungen,
    logs,
    oidc_store,
    sicherung,
    status_poller,
    tokens,
)
from .services.mediaserver import close_http_client as close_mediaserver_client
from .services.tmdb import close_http_client
from .vendor import nexoidc

settings = get_settings()

# Das gemeinsame Anmeldemodul wissen lassen, in welcher App es laeuft - vor der
# ersten Anfrage.
oidc_store.configure()


# In Tests wuerde die Hintergrundschleife nur stoeren.
POLLER_ENABLED = os.getenv("NEXVIEW_DISABLE_POLLER", "").lower() not in ("1", "true", "yes")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logs.setup()
    init_db()
    # Die Fassungen aus den eingerichteten Instanzen - bei jedem Start, damit
    # die Tabelle auch nach einer eingespielten Sicherung zur Einrichtung passt.
    fassungen.beim_start()
    # Erst jetzt: Die gewaehlte Protokoll-Stufe steht in der Datenbank, und die
    # gibt es beim allerersten Start noch nicht.
    logs.apply_stored_mode()
    # Erzeugt beim allerersten Start data/secret.key, falls kein
    # NEXVIEW_SECRET_KEY gesetzt ist.
    settings.resolved_secret_key()

    # Startbericht: Woher kommt der Geheimschluessel, und ist die
    # Media-Server-Verbindung mit ihm lesbar? Das Raetsel "Verbindung weg"
    # liess sich aus der Ferne nie entscheiden, weil genau diese drei Zeilen
    # fehlten - mit ihnen steht die Antwort im ersten Log nach dem Start.
    # Der Schluessel selbst wird selbstverstaendlich nie geloggt.
    from .services.settings_service import verbindungsbericht

    verbindungsbericht()
    # Den TLS-Kontext des Anmeldemoduls einmal lesen, im Arbeitsthread: Sonst
    # wartet die erste Anmeldung ueber einen Anbieter darauf (README des Moduls).
    await nexoidc.warm()

    stop = asyncio.Event()
    # Zwei Schleifen mit unterschiedlichem Takt. Die Status-Abfrage fragt
    # standardmaessig alle zwei Minuten bei Radarr/Sonarr nach; der Versand
    # ueber die serverseitigen Kanaele alle zehn Sekunden, weil eine
    # Push-Nachricht sonst zwei Minuten nach dem Klick eintrudelt.
    tasks = (
        [
            asyncio.create_task(status_poller.run_forever(stop)),
            asyncio.create_task(channel_outbox.run_forever(stop)),
        ]
        if POLLER_ENABLED
        else []
    )
    # Der Waechter der Protokoll-Stufe laeuft immer - auch ohne Poller. Eine
    # eingeschaltete Diagnose-Stufe muss sich verlaesslich selbst abschalten.
    tasks.append(asyncio.create_task(logs.run_forever(stop)))
    # Regelmaessige Sicherungen. Haengt am selben Schalter wie der Poller:
    # ⚠️ Diese Schleife **schreibt Dateien**. In Tests laege sonst nach jedem
    # Lauf eine Sicherung im Datenverzeichnis, und ein Test, der Staende zaehlt,
    # zaehlte die des Nachbarn mit.
    if POLLER_ENABLED:
        tasks.append(asyncio.create_task(sicherung.run_forever(stop)))
        # Die Dauerlaeufer der Beschaffung (heute: einmal am Tag nachsehen, ob
        # es einen neueren TRaSH-Stand gibt). Haengt am Poller-Schalter, weil
        # hier das Netz angesprochen wird und Tests das nicht tun sollen.
        for aufgabe in beschaffung.hintergrundaufgaben(stop):
            tasks.append(asyncio.create_task(aufgabe))
        # Abgelaufene und verbrauchte Links einmal am Tag aufraeumen. Haengt am
        # Poller-Schalter, weil es Zeilen loescht, die ein Test gerade anlegt.
        tasks.append(asyncio.create_task(tokens.run_forever(stop)))
        # Der Seerr-kompatible Port (Issue #17), ab Werk aus. Am
        # Poller-Schalter, weil er einen Port oeffnet - ein Test, der das
        # taete, stiesse beim naechsten Lauf auf seinen eigenen Rest.
        tasks.append(asyncio.create_task(seerr_lauscher.run_forever(stop)))

        # Was die Beschaffung beim Start aufnimmt (heute: abgebrochene
        # Umbenennungslaeufe, siehe dort).
        beschaffung.beim_start()

    yield

    if tasks:
        stop.set()
        for task in tasks:
            task.cancel()
        try:
            # Mit Zeitgrenze: das Herunterfahren darf nie an einer
            # Hintergrundschleife haengenbleiben (Container-Stopp, Neustart).
            await asyncio.wait_for(
                asyncio.gather(*tasks, return_exceptions=True), timeout=5
            )
        except (asyncio.CancelledError, TimeoutError):
            pass

    await close_http_client()
    await beschaffung.schliessen()
    await close_mediaserver_client()


app = FastAPI(
    title="Nexview",
    version=__version__,
    description="Persoenliches Media-Discovery-Dashboard mit Radarr-/Sonarr-Anbindung.",
    lifespan=lifespan,
    # ⚠️ **Beide abgeschaltet - und weiter unten selbst gebaut.**
    #
    # FastAPIs eigene Doku-Seiten holen Swagger UI bzw. ReDoc von
    # ``cdn.jsdelivr.net``. Seit 0.21.0 schickt Nexview eine
    # Content-Security-Policy mit ``script-src 'self'``, und damit weigert sich
    # der Browser, diese Dateien zu laden: ``/docs`` und ``/redoc`` waren in
    # jeder Installation eine **weisse Seite**. Nicht kaputt aussehend - leer.
    #
    # Das ist beim Einbau der CSP niemandem aufgefallen, weil geprueft wurde,
    # ob die *Anwendung* noch laeuft. Sie lief. Die Doku-Seiten gehoeren aber
    # nicht zur Anwendung, sondern zu FastAPI, und niemand ruft sie im Alltag
    # auf.
    docs_url=None,
    redoc_url=None,
)

# Vorgangsnummer fuer jede Anfrage. Bewusst vor CORS eingetragen, damit CORS
# aussen liegt und die Vorabfragen (OPTIONS) gar nicht erst hier ankommen.
app.add_middleware(RequestContextMiddleware)

# Auffangnetz: Ein unbehandelter Fehler soll eine nennbare Nummer haben, statt
# nur "Internal Server Error" zu sagen.
app.add_exception_handler(Exception, unhandled_error)

if settings.cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

# ⚠️ **Erlaubnisliste, keine Verbotsliste.** Jeder Router, der nicht
# ausdruecklich fuer Kinderkonten gedacht ist, bekommt hier die
# Erwachsenen-Pruefung - und zwar am Router, nicht am einzelnen Endpunkt.
#
# Umgekehrt gedacht ("ich sperre die Stellen, die einem Kind schaden") waere
# die erste vergessene Zeile kein falsches Abzeichen, sondern ein Kind in einer
# Erwachsenenfunktion. ``test_child_permissions.py`` laeuft ueber die ganze
# Routentabelle und schlaegt fehl, sobald ein Pfad weder hier haengt noch in
# der Kinder-Erlaubnisliste steht.
#
# Router, die schon durchgehend Administratoren oder Entscheidern vorbehalten
# sind (``users``, ``settings``, ``logs``, ``blocklist``, ``admin_requests``,
# ``stats``, ``channels``, ``mediaserver.admin_router``), brauchen nichts
# zusaetzlich - ein Kind ist weder das eine noch das andere.
NUR_ERWACHSENE = [Depends(require_adult)]

app.include_router(setup.router)
app.include_router(auth.router)
app.include_router(users.router)
app.include_router(settings_router.router)
# Die eigenen Adressen der Beschaffung: Einstellungen je Instanz, Werkzeuge
# (Qualitaetsprofile), und ohne Anmeldung, mit Anruf-Geheimnis, die Adresse,
# die Radarr/Sonarr rufen. Warum die sicher ist, steht in ihrem Router; die
# bewusste Ausnahme vom Kinderschutz in test_child_permissions.py.
#
# ⚠️ Direkt nach ``settings_router``: ``/settings/test/{service}`` darf die
# festen Pfade dort (``tmdb``, ``smtp``) nicht verdecken.
for _router in beschaffung.alle_router():
    app.include_router(_router)
app.include_router(channels_router.router)
# Durchgehend admin-only, deshalb ohne NUR_ERWACHSENE.
app.include_router(children_router.router, dependencies=NUR_ERWACHSENE)
app.include_router(discover.router, dependencies=NUR_ERWACHSENE)
app.include_router(stoebern_router.router, dependencies=NUR_ERWACHSENE)
app.include_router(discover.public_router)
app.include_router(kids_router.router)
app.include_router(requests_router.router, dependencies=NUR_ERWACHSENE)
app.include_router(feedback_router.router, dependencies=NUR_ERWACHSENE)
app.include_router(admin_requests.router)
app.include_router(hausordnung_router.router)
app.include_router(stats_router.router)
# Durchgehend admin-only, deshalb ohne NUR_ERWACHSENE - wie qualitaetsprofile.
app.include_router(dashboard_router.router)
app.include_router(analyse_router.router)
app.include_router(downloads_router.router)
app.include_router(home_router.router, dependencies=NUR_ERWACHSENE)
app.include_router(onboarding.router)
app.include_router(notifications.router, dependencies=NUR_ERWACHSENE)
# Web Push: Kinderkonten sind Unterprofile ihrer Eltern und haben kein
# eigenes Geraet - die Meldungen gehen an die Eltern.
app.include_router(push_router.router, dependencies=NUR_ERWACHSENE)
app.include_router(logs_router.router)
app.include_router(sicherungen_router.router)
app.include_router(umstieg_router.router)
app.include_router(beschaffung_router.router, dependencies=NUR_ERWACHSENE)
app.include_router(beschaffung_router.instanzen_router)
# ⚠️ **Die zugesagte Flaeche.** Dieselben Handler, zweite Adresse - siehe
# routers/v1.py. Bewusst zuletzt eingehaengt: Was hier steht, ist ein
# Versprechen, und das soll man beim Lesen als Letztes sehen, nicht zwischen
# den uebrigen Routern verschwinden.
# ⚠️ **Mit ``NUR_ERWACHSENE``.** Dieselben Handler unter einer zweiten Adresse
# waeren sonst ein Weg am Kinderschutz vorbei - der haengt hier am Einhaengen,
# nicht am Handler.
app.include_router(v1_router.router, dependencies=NUR_ERWACHSENE)
app.include_router(v1_router.public_router)
# ⚠️ **Die Flaeche der eigenen iPhone-App** - siehe routers/app1.py. Dieselbe
# Regel wie bei v1: Die Erwachsenenadressen haengen mit ``NUR_ERWACHSENE``,
# sonst kaeme ein Kinderschluessel an ihnen vorbei. Die Kinderadressen
# verlangen selbst ein Kinderkonto. Das Abholen des Schluessels ist die eine
# Adresse ohne Anmeldung: Wer noch keinen Schluessel hat, kann sich nicht
# anmelden.
app.include_router(app1_router.router, dependencies=NUR_ERWACHSENE)
# Mitteilungen an die App. Wie bei Web Push nichts fuer Kinderkonten.
app.include_router(app_push_router.router, dependencies=NUR_ERWACHSENE)
app.include_router(app1_router.kids_router)
app.include_router(app_kopplung_router.public_router)
# Fernseher koppeln: Code holen und nachfragen, ebenfalls ohne Schluessel.
app.include_router(geraete_code_router.public_router)
app.include_router(geraete_code_router.hallo_router)
# Code erzeugen und Geraete der Kinder: Oberflaeche, jede Adresse ``AdultUser``.
app.include_router(app_kopplung_router.router, dependencies=NUR_ERWACHSENE)
app.include_router(geraete_code_router.router, dependencies=NUR_ERWACHSENE)
app.include_router(about_router.router, dependencies=NUR_ERWACHSENE)
app.include_router(details_router.router, dependencies=NUR_ERWACHSENE)
app.include_router(calendar_router.router, dependencies=NUR_ERWACHSENE)
app.include_router(favorites_router.router, dependencies=NUR_ERWACHSENE)
app.include_router(blocklist_router.router)
app.include_router(regeln_router.router)
app.include_router(tickets_router.router, dependencies=NUR_ERWACHSENE)
app.include_router(mediaserver_router.router)
# Wie die Medienserver-Anmeldung ohne NUR_ERWACHSENE: Die Anmeldewege stehen
# vor jeder Sitzung; die Endpunkte mit Sitzung verlangen selbst ``AdultUser``.
app.include_router(oidc_router.router)
app.include_router(oidc_router.alter_router)
app.include_router(storage_router.router, dependencies=NUR_ERWACHSENE)
app.include_router(streaming_router.router, dependencies=NUR_ERWACHSENE)
app.include_router(mediaserver_router.admin_router)
app.include_router(watchlist_router.router, dependencies=NUR_ERWACHSENE)
app.include_router(watch_router.router, dependencies=NUR_ERWACHSENE)


@app.get("/api/health", tags=["system"])
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


def fehler_als_json(exc: StarletteHTTPException) -> JSONResponse:
    """Eine HTTPException als JSON-Antwort - **mit** ihren Kopfzeilen.

    ⚠️ **Die Kopfzeilen sind der ganze Grund, warum es diese Funktion gibt.**
    Der SPA-Rueckfall unten faengt *jede* HTTPException der ganzen Anwendung
    ab und baut die Antwort neu zusammen. Was hier fehlt, fehlt ueberall -
    und es fehlte: ``exc.headers`` wurde stillschweigend weggeworfen. Damit
    verlor jede 401 ihr ``WWW-Authenticate`` (``deps.get_current_user``) und
    die Anmeldebremse ihr ``Retry-After``, mit dem die Oberflaeche sagen
    koennte, wie lange zu warten ist. Auffallen konnte das nicht: Die Antwort
    hatte den richtigen Status und den richtigen Text, ihr fehlte nur die
    Haelfte.

    Bewusst eine eigene Funktion auf Modulebene statt einer Zeile in der
    Schliessung darunter: Der Rueckfall wird nur eingehaengt, wenn ein
    gebautes Frontend danebenliegt. In der CI laufen die Tests **vor** dem
    Frontend-Bau - ein Test ueber die Anwendung haette den Rueckschritt dort
    also gar nicht bemerkt. So laesst er sich direkt pruefen.
    """
    return JSONResponse(
        {"detail": exc.detail},
        status_code=exc.status_code,
        headers=getattr(exc, "headers", None),
    )


# ⚠️ **Nach allen include_router-Aufrufen.** Legt die englischen Texte ueber
# die Routen; vorher gibt es die Routen noch nicht. Warum sie in einer eigenen
# Datei stehen und nicht am Dekorator, steht dort.
api_texte.anwenden(app)


#: Wo Swagger UI liegt - bei uns, nicht bei einem CDN.
#:
#: ⚠️ **Die zwei Dateien liegen im Abbild** (rund 1,7 MB, Fassung 5.32.14).
#: Das ist Absicht und kein Versehen: Nexview laeuft auf Geraeten, die im Keller
#: stehen und nicht zwingend ins Internet duerfen. Eine Doku, die erst laedt,
#: wenn jsdelivr erreichbar ist, waere dort genauso leer wie vorher - nur aus
#: einem anderen Grund. Und ein Loch in die CSP zu schneiden, um fremde Skripte
#: wieder zuzulassen, waere die Regel von gestern rueckgaengig zu machen.
#:
#: Erneuern von Hand: die beiden Dateien aus
#: ``https://cdn.jsdelivr.net/npm/swagger-ui-dist@5/`` neu holen.
SWAGGER_DIR = Path(__file__).resolve().parent / "static" / "swagger"

app.mount("/docs-dateien", StaticFiles(directory=SWAGGER_DIR), name="swagger")


@app.get("/docs", include_in_schema=False)
async def api_dokumentation() -> HTMLResponse:
    """Die anklickbare Beschreibung der Schnittstelle.

    Selbst gebaut statt ``get_swagger_ui_html``: Dessen Seite traegt die
    Startanweisung als eingebettetes ``<script>``, und das verbietet unsere
    CSP. Hier steht sie stattdessen in ``start.js`` daneben.
    """
    # Ein einziger Text mit echten Zeilenumbruechen - keine zusammengesetzten
    # Bruchstuecke. Die Seite ist so kurz, dass jede Zerlegung sie nur
    # schwerer lesbar machen wuerde. Der Unterpfad steht vor jedem Verweis,
    # damit die Seite auch hinter einem Reverse Proxy ihre Dateien findet;
    # ohne NEXVIEW_URL_BASE ist er leer und alles bleibt wie gehabt.
    basis = settings.url_base
    return HTMLResponse(
        f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Nexview API</title>
<link rel="stylesheet" href="{basis}/docs-dateien/swagger-ui.css">
</head>
<body>
<div id="swagger-ui"></div>
<script src="{basis}/docs-dateien/swagger-ui-bundle.js"></script>
<script src="{basis}/docs-dateien/start.js"></script>
</body>
</html>
"""
    )


@app.get("/redoc", include_in_schema=False)
async def redoc_umleiten() -> RedirectResponse:
    """Alte Lesezeichen auf die eine Doku-Seite fuehren.

    ⚠️ **Ohne diese Zeile landet /redoc in der Weboberflaeche.** Bei
    unbekannten Pfaden liefert Nexview ``index.html`` aus, damit React Router
    seine Adressen selbst verwalten kann - eine abgeschaltete Doku-Seite faellt
    genau in diesen Auffang und zeigt dann die Anwendung mit Status 200. Das
    ist schlimmer als ein Fehler: Wer eine Beschreibung sucht, bekommt eine
    Startseite und haelt sie fuer die Antwort.

    ReDoc selbst gibt es nicht mehr - es holt seine Dateien ebenfalls von einem
    CDN, und ein zweites Megabyte im Abbild fuer eine zweite Ansicht derselben
    Daten waere es nicht wert.
    """
    return RedirectResponse(f"{settings.url_base}/docs", status_code=308)


def _static_dir() -> Path | None:
    """Ordner mit dem gebauten Frontend, falls vorhanden."""
    if settings.static_dir:
        candidate = Path(settings.static_dir)
    else:
        candidate = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
    return candidate if (candidate / "index.html").exists() else None


def _index_mit_basis(index_file: Path) -> str | None:
    """``index.html`` mit vorangestelltem Unterpfad - oder ``None`` ohne Basis.

    Die gebaute Seite verweist mit absoluten Pfaden auf sich selbst
    (``/assets/…``, ``/logo.svg``). Unter einem Unterpfad muessen diese
    Verweise den Vorbau tragen, sonst fragt der Browser an der Wurzel der
    Domain - dort, wohin der Proxy gar nicht zeigt. Zusaetzlich bekommt die
    Seite die Basis als Inline-Wert mit; daraus beziehen React Router und der
    API-Aufrufer im Frontend ihren Vorbau.

    Einmal beim Start umgeschrieben, nicht je Anfrage - und **vor** der
    CSP-Berechnung unten, denn deren Pruefsummen muessen das eingefuegte
    Skript einschliessen.
    """
    basis = settings.url_base
    if not basis:
        return None
    html = index_file.read_text(encoding="utf-8")
    html = re.sub(
        r'\b(href|src)="/(?!/)',
        lambda treffer: f'{treffer.group(1)}="{basis}/',
        html,
    )
    marke = f"<script>window.__NEXVIEW_BASIS__ = {json.dumps(basis)};</script>"
    if "<head>" in html:
        return html.replace("<head>", f"<head>\n    {marke}", 1)
    return marke + html


#: Dateien ohne Hash im Namen, die sich mit einem Update aendern koennen: der
#: Service Worker fuer Web Push, das Manifest der Web-App und die Symbole.
#: ``no-cache`` heisst nicht "nicht speichern", sondern "vor dem Benutzen
#: nachfragen" - der Browser holt sie nur neu, wenn sie sich geaendert haben.
#:
#: ⚠️ Die Symbole gehoeren dazu: Ohne Angabe schaetzt der Browser selbst, wie
#: lange er sie behalten darf (ein Zehntel ihres Alters), und nach dem neuen
#: Symbol in 1.11.2 installierte Chrome die Web-App mit dem alten aus dem
#: eigenen Speicher - auch nach Deinstallieren und neu Installieren.
_STETS_NACHFRAGEN = frozenset(
    {
        "sw.js",
        "manifest.webmanifest",
        "logo.svg",
        "icon-192.png",
        "icon-512.png",
        "icon-maskable-512.png",
        "apple-touch-icon.png",
        "badge-96.png",
    }
)
_NACHFRAGE_KOPF = {"Cache-Control": "no-cache"}

# ⚠️ Ohne diese Zeile kaeme das Manifest als ``application/octet-stream``:
# Pythons Tabelle kennt die Endung nicht, und ein Browser, der ein Manifest
# mit fremdem Typ bekommt, laesst "Zum Home-Bildschirm" still ohne Symbol.
mimetypes.add_type("application/manifest+json", ".webmanifest")


def _datei_im_frontend(wurzel: Path, pfad: str) -> Path | None:
    """Die Datei zu einer Adresse - oder ``None``, wenn sie nicht im Frontend liegt.

    ⚠️ **Der einzige Riegel zwischen einer Adresse und der Platte**, und er
    steht vor jeder Anmeldung. ``wurzel / pfad`` allein genuegt nicht:
    ``..%2f..%2fdata%2fsecret.key`` steigt aus dem Ordner aus, und bei
    ``%2fdata%2fsecret.key`` wirft ``Path`` die Wurzel ganz weg, weil der
    zweite Teil absolut ist. Bis 1.12.0 kamen so Datenbank und Schluessel
    heraus. Darum erst aufloesen (auch Verweise), dann vergleichen.

    ``wurzel`` muss selbst schon aufgeloest sein.
    """
    if not pfad:
        return None
    try:
        kandidat = (wurzel / pfad).resolve()
        if kandidat.is_relative_to(wurzel) and kandidat.is_file():
            return kandidat
    except (OSError, ValueError):
        # Ein Nullzeichen oder ein ueberlanger Name: keine Datei von uns.
        pass
    return None


def _mount_frontend(directory: Path, index_inhalt: str | None) -> None:
    """Gebautes Frontend ausliefern.

    React Router verwaltet die Adressen im Browser. Ruft jemand direkt
    ``/login`` auf, kennt der Server diese Datei nicht - deshalb wird bei
    unbekannten Pfaden ``index.html`` zurueckgegeben (SPA-Fallback).
    ``/api/*`` bleibt davon ausgenommen und liefert weiterhin echte 404er.

    ``index_inhalt`` ist die beim Start umgeschriebene Fassung fuer den
    Betrieb unter einem Unterpfad; ohne Unterpfad kommt die Datei unveraendert
    von der Platte.
    """
    app.mount("/assets", StaticFiles(directory=directory / "assets"), name="assets")
    index_file = directory / "index.html"
    wurzel = directory.resolve()

    def index_antwort():
        if index_inhalt is not None:
            return HTMLResponse(index_inhalt)
        return FileResponse(index_file)

    @app.exception_handler(StarletteHTTPException)
    async def spa_fallback(request, exc: StarletteHTTPException):
        if exc.status_code == 404 and not request.url.path.startswith("/api"):
            return index_antwort()
        return fehler_als_json(exc)

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str):
        # Unbekannte API-Adressen duerfen nicht die Weboberflaeche liefern -
        # sonst bekaeme ein Tippfehler in der URL eine HTML-Seite mit Status
        # 200 statt eines Fehlers.
        if full_path == "api" or full_path.startswith("api/"):
            raise StarletteHTTPException(status_code=404, detail="Not Found")

        candidate = _datei_im_frontend(wurzel, full_path)
        if candidate is not None:
            # ⚠️ Der Service Worker und das Manifest tragen keinen Hash im
            # Namen und aendern sich mit jedem Update. Ein Browser, der sie
            # aus seinem Zwischenspeicher nimmt, liefe mit einem Worker von
            # gestern - und eine Aenderung dort kaeme bei niemandem an.
            if full_path in _STETS_NACHFRAGEN:
                return FileResponse(candidate, headers=_NACHFRAGE_KOPF)
            return FileResponse(candidate)
        return index_antwort()


_frontend_dir = _static_dir()
_index_umgeschrieben: str | None = None
if _frontend_dir is not None:
    _index_umgeschrieben = _index_mit_basis(_frontend_dir / "index.html")
    _mount_frontend(_frontend_dir, _index_umgeschrieben)

# ⚠️ **Ganz zum Schluss, und das ist Absicht.** Die Regeln brauchen die
# Pruefsummen der Inline-Skripte aus der ausgelieferten ``index.html`` - und
# wo die liegt, steht erst hier fest. Zuletzt eingetragen heisst ausserdem
# aussen: Die Kopfzeile haengt dann auch an Antworten, die weiter innen
# entstehen, einschliesslich der Fehlerseiten.
#
# Mit Unterpfad zaehlt die **umgeschriebene** Fassung - sie enthaelt ein
# zusaetzliches Inline-Skript, dessen Pruefsumme sonst fehlen wuerde und die
# Seite beim ersten Laden lautlos brechen liesse.
_inhaltsregeln = csp.kopfzeile(
    settings.csp,
    _index_umgeschrieben
    if _index_umgeschrieben is not None
    else ((_frontend_dir / "index.html") if _frontend_dir is not None else None),
    settings.frame_ancestors,
    settings.img_sources,
)
if _inhaltsregeln is not None:
    app.add_middleware(
        SicherheitskopfMiddleware, name=_inhaltsregeln[0], regeln=_inhaltsregeln[1]
    )

# ⚠️ **Nach den Inhaltsregeln, damit ganz aussen.** Jede Anfrage wird zuerst
# vom Unterpfad befreit, bevor irgendetwas anderes sie sieht - so zaehlen
# Routing, Kinderschutz-Erlaubnisliste und die stillen Pfade des Protokolls
# weiter auf dieselben Wurzel-Adressen wie ohne Unterpfad. Ohne gesetzte
# Basis wird gar nichts eingehaengt.
if settings.url_base:
    app.add_middleware(BasisPfadMiddleware, basis=settings.url_base)

# Das Schema eines vertrauten Proxys (``X-Forwarded-Proto``), ganz aussen -
# ab Werk wirkt es nicht, siehe ``WeitergereichtesSchemaMiddleware``.
app.add_middleware(WeitergereichtesSchemaMiddleware)
