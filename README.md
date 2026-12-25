# Lastgoals24

Lastgoals24 ist ein schneller, schlichter Fußball-Livescore im Stil der klassischen Livescore-Ticker der 2000er. Das Besondere ist die Box **„Letzte Tore“**: Sie zeigt jedes Tor in den ausgewählten Ligen sofort und spielt einen Tor-Sound. Dafür muss niemand vorher ein Spiel favorisieren.

Ligen: 1. und 2. Bundesliga, Premier League, La Liga, Serie A, Ligue 1, Champions League, Europa League.

> **Screenshot-Platzhalter:** Hier kommt ein Screenshot der Startseite hin (z. B. `docs/screenshot.png`).

## Funktionen

- **Live-Tabelle**, dicht und kompakt: Anstoßzeit, Spielminute inkl. Nachspielzeit (`45+2'`), Heim, Spielstand, Auswärts, Halbzeitstand, rote Karten als kleines Icon. Bei einem Tor blinkt die Zeile kurz hellgelb.
- **Sortierung:** Laufende und kommende Spiele stehen oben, sortiert nach Anstoßzeit und danach nach einer festen Liga-Reihenfolge. Aufeinanderfolgende Spiele derselben Liga teilen sich eine farbige Liga-Kopfzeile. Abgepfiffene Spiele wandern in den Abschnitt „Beendet“ ganz unten und verschwinden dort nach 15 Minuten (im Tab „Beendet“ bleiben sie sichtbar).
- **„Letzte Tore“:** die letzten 10 Tore, das neueste gelb hinterlegt. Jeder Eintrag zeigt Liga, Minute, Paarung, neuen Spielstand (Torschützen-Team fett) und den Torschützen. Ein Tor, das der VAR zurücknimmt, wird durchgestrichen. Am Desktop steht die Box rechts (umschaltbar: oben oder schwebend), am Handy öffnet sie sich als Bottom-Sheet. Dazu gibt es optional kurze Toasts.
- **Tor-Sound** per Web Audio API, ohne Audiodateien: „Ding“ (Standard), „Stadion-Jubel“ oder „Stumm“. Wegen der Autoplay-Regeln der Browser gibt es beim ersten Besuch einen „Sound aktivieren“-Button.
- **Filter:** Tabs „Alle Spiele | Live | Beendet | Bevorstehend“, Schnellsuche nach Teamnamen (Taste `/`), Liga-Auswahl per Checkboxen.
- **Hell (Standard) und Dunkel**, Desktop-First und responsiv. Alle Einstellungen bleiben im `localStorage`.
- **Rechtliches:** keine Vereinslogos, nur neutrale Trikot-Icons und selbst gezeichnete Flaggen. Impressum und Datenschutz sind Platzhalter-Dialoge, dazu ein dezenter Werbeplatzhalter (728×90 / 320×50).

## Schnellstart

Voraussetzungen: Python 3.12+ und [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run python -m backend --reload
```

Danach <http://localhost:8000> öffnen. Ohne weitere Konfiguration läuft die App im **Mock-Modus**. `--reload` startet den Server bei Code-Änderungen neu, `--host`/`--port` ändern die Adresse.

Direkt mit uvicorn geht es auch. Die kurze Wartezeit beim Beenden ist wichtig, weil offene SSE-Verbindungen sonst das Herunterfahren blockieren:

```bash
uv run uvicorn backend.main:app --reload --timeout-graceful-shutdown 2
```

Ohne uv geht es mit einer normalen virtuellen Umgebung:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install fastapi "uvicorn[standard]" httpx pydantic pydantic-settings tzdata
python -m backend --reload
```

## Mock-Modus: testen ohne API-Key

Solange kein `API_FOOTBALL_KEY` gesetzt ist, liefert der `MockProvider` (`backend/providers/mock.py`) die Daten. Er simuliert realistische Spieltage:

- Jede Liga hat eine Runde mit vier Spielen und zwei gemeinsamen Anstoßzeiten. Beim Start sind schon einige Spiele beendet, andere laufen, andere kommen noch. Ist eine Runde vorbei, folgt die nächste.
- Für jedes Spiel wird beim Anlegen die ganze Geschichte geplant: Nachspielzeit in beiden Halbzeiten, Tore (poissonverteilt, mit erfundenen Torschützen, Elfmetern und Eigentoren), vereinzelt vom VAR zurückgenommene Tore und seltene rote Karten.
- Die simulierte Zeit läuft im **Zeitraffer** (`MOCK_SPEED=4`, also viermal so schnell). So fallen beim Entwickeln laufend Tore. Die angezeigten Anstoßzeiten sind deshalb auf echte Uhrzeit umgerechnet.
- Mit `MOCK_SEED=7` entsteht bei jedem Start derselbe Spieltag.

Ein Tor auf Knopfdruck (nur im Mock-Modus):

```bash
curl -X POST http://localhost:8000/api/dev/goal
curl -X POST "http://localhost:8000/api/dev/goal?match_id=mock-bl1-1-0"
```

Das Tor erscheint sofort in allen offenen Browserfenstern, mit Sound, blinkender Zeile und Eintrag in „Letzte Tore“.

## Echte Daten (API-Football)

1. `.env.example` nach `.env` kopieren.
2. `API_FOOTBALL_KEY=...` eintragen (der Key bleibt auf dem Server, der Browser sieht ihn nie).
3. Server neu starten. Die Fußzeile zeigt dann „Datenquelle: API-Football“.

Der `ApiFootballProvider` (`backend/providers/api_football.py`) ist ein Gerüst: Er fragt den Live-Endpunkt der acht Liga-IDs ab, lädt alle 10 Minuten die Tagesliste und holt Spiele, die aus der Live-Liste fallen, einmal einzeln nach (für den Abpfiff). Vor dem Livegang sollte das Mapping mit echten Antworten geprüft werden, besonders Eigentore und VAR-Ereignisse. Rechnung für das Tageslimit: tagsüber 4 Live-Abfragen pro Minute, nachts 1, zusammen etwa 4.700 pro Tag, dazu 144 Abrufe der Tagesliste. Das Limit des gewählten Tarifs vorher prüfen.

## Architektur

```mermaid
flowchart LR
    subgraph Extern
        AF[API-Football]
    end
    subgraph Backend [Backend - FastAPI]
        P[Provider<br/>MockProvider / ApiFootballProvider]
        POL[Poller<br/>15 s, nachts 60 s]
        D[Diff-Engine<br/>reine Funktion]
        S[(MatchStore<br/>In-Memory)]
        O[Ordering<br/>Sortierung + Liga-Blöcke]
        B[Broadcaster]
    end
    subgraph Browser [Browser - Vanilla JS]
        UI[Live-Tabelle]
        LG[Letzte Tore + Sound]
    end

    AF -. HTTPS, Key nur im Backend .-> P
    POL --> P
    P -- Snapshot --> S
    S -- alt vs. neu --> D
    D -- Tore, rote Karten, Statuswechsel --> S
    S --> O
    S -- ChangeBatch --> B
    S -- GET /api/matches<br/>kompletter Stand --> UI
    B -- SSE /api/stream<br/>nur Änderungen --> UI
    B --> LG
```

Ablauf:

1. Der **Poller** holt alle 15 Sekunden (02:00-08:00 alle 60 Sekunden) den aktuellen Stand vom Provider.
2. Die **Diff-Engine** (`backend/diff_engine.py`) vergleicht den alten mit dem neuen Stand und erkennt neue Tore, zurückgenommene Tore, rote Karten, Anpfiff, Halbzeit, Wiederanpfiff und Abpfiff.
3. Der **MatchStore** speichert den Stand, die letzten Tore und den Abpfiff-Zeitpunkt jedes Spiels. **Ordering** (`backend/ordering.py`) berechnet daraus die Reihenfolge der Tabelle.
4. Der **Broadcaster** schickt nur die Änderungen per Server-Sent Events an alle Browser. Neue Besucher holen sich den kompletten Stand per `GET /api/matches`.
5. Das Frontend ruft nie die externe API auf. Es kennt nur das eigene Backend.

### Endpunkte

| Methode | Pfad | Zweck |
| --- | --- | --- |
| GET | `/api/matches` | kompletter Stand: Ligen, Spiele, Reihenfolge (`layout`), letzte Tore, `version` |
| GET | `/api/stream` | SSE: `hello` beim Verbinden, `changes` je Abfrage mit Änderungen, `resync` bei Überlast |
| GET | `/api/health` | Status, Anzahl Spiele und Clients, letzter Fehler |
| POST | `/api/dev/goal` | nur Mock-Modus: sofort ein Tor erzeugen |
| GET | `/docs` | automatische API-Dokumentation (OpenAPI) |

Jede `changes`-Nachricht trägt eine fortlaufende `version` und die SSE-ID `<stream>:<version>`. Verbindet sich ein Browser neu, schickt er `Last-Event-ID` und bekommt die verpassten Änderungen nachgeliefert. Passt etwas nicht zusammen (Lücke oder Server-Neustart), lädt er den kompletten Stand neu.

## Ordnerstruktur

```text
lastgoals24/
├── backend/
│   ├── __main__.py        # Start: python -m backend
│   ├── main.py            # FastAPI-App: REST, SSE, statische Dateien, Sicherheits-Header
│   ├── config.py          # Einstellungen aus Umgebungsvariablen / .env
│   ├── leagues.py         # Ligen: Name, Land, Farbe, Priorität, API-Football-ID
│   ├── models.py          # Datenmodelle (Match, MatchEvent, ChangeBatch, Layout)
│   ├── diff_engine.py     # reine Funktion: alter vs. neuer Stand -> Ereignisse
│   ├── ordering.py        # reine Funktion: Sortierung, Abschnitte, Liga-Blöcke
│   ├── store.py           # In-Memory-Zustand, Versionen, letzte Tore, Abpfiff-Zeiten
│   ├── broadcaster.py     # SSE-Verteilung mit Nachlieferung
│   ├── poller.py          # Abfrage-Schleife
│   ├── schedule.py        # Tag-/Nacht-Intervall
│   └── providers/
│       ├── base.py        # Provider-Schnittstelle
│       ├── mock.py        # Mock-Daten-Generator
│       ├── mock_data.py   # Teams je Liga, erfundene Torschützen
│       └── api_football.py
├── frontend/              # statische Dateien, kein Build-Schritt
│   ├── index.html
│   ├── css/theme.css      # alle Farben, Schriften, Radien (Design-Tokens)
│   ├── css/style.css      # Layout
│   └── js/                # app.js, state.js, format.js, sound.js, icons.js
├── tests/                 # pytest (+ tests/js für node --test)
├── Dockerfile
├── .env.example
└── pyproject.toml
```

## Tests und Code-Qualität

```bash
uv run pytest                      # Backend: Diff-Engine, Sortierung, Store, Mock, API, SSE
node --test tests/js/*.test.mjs    # Frontend-Logik (Filter, Versionen, Letzte Tore)
uv run ruff check . && uv run ruff format --check .
uv run mypy
```

## Docker

```bash
docker build -t lastgoals24 .
docker run --rm -p 8000:8000 lastgoals24                                 # Mock-Modus
docker run --rm -p 8000:8000 -e API_FOOTBALL_KEY=dein-key lastgoals24     # echte Daten
```

Der Zustand liegt im Arbeitsspeicher, deshalb läuft genau ein Prozess. Für mehrere Instanzen müsste der `MatchStore` z. B. auf Redis umziehen. Hinter einem Reverse-Proxy (z. B. nginx) darf die SSE-Antwort nicht gepuffert werden. Der Server setzt dafür `X-Accel-Buffering: no`.

## Design anpassen

Alle Farben, Schriften, Schriftgrößen und Radien stehen als CSS-Variablen in `frontend/css/theme.css`. Für eine andere Optik (z. B. abgerundete Karten, Spielstand als Pille) reicht eine angepasste Kopie dieser Datei. Layout und JavaScript bleiben gleich. Die Liga-Farben kommen aus `backend/leagues.py`.

## Noch nicht enthalten

Echte Werbeeinbindung, Hosting/Deployment, Domain, kostenpflichtiger API-Zugang und Benutzerkonten. Vor einem öffentlichen Livegang müssen Impressum und Datenschutz mit echten Angaben gefüllt und rechtlich geprüft werden.
