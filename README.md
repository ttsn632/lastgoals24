# Lastgoals24

Lastgoals24 ist ein schneller, kompakter Fußball-Livescore mit ruhiger, moderner Optik. Das Besondere ist die Box **„Letzte Tore“**: Sie zeigt jedes neue Tor der angezeigten Spiele von selbst und spielt einen Tor-Sound. Dafür muss niemand vorher ein Spiel favorisieren.

Ligen: **alle Spiele weltweit**, die API-Football liefert, ohne Ausschlüsse: Ligen, nationale Pokale, internationale Wettbewerbe, Nationalteams, Freundschaftsspiele, Frauen- und Jugendfußball. Neun davon sind **Top-Ligen** mit eigener Farbe und fester Reihenfolge: 1. und 2. Bundesliga, Premier League, La Liga, Serie A, Ligue 1, Champions League, Europa League, Conference League.

> **Screenshot-Platzhalter:** Hier kommt ein Screenshot der Startseite hin (z. B. `docs/screenshot.png`).

## Funktionen

- **Spielliste:** jedes Spiel ist eine eigene Karte in einer Zeile, alle durchgehend untereinander mit demselben kleinen Abstand, ohne Liga-Kopfzeilen. Links steht ein Block in Liga-Farbe mit Länderkürzel (FIFA-Code, z. B. `GER`, `KSA`) und Liga-Kürzel (`BL1`, `PL`), daneben Spielminute inkl. Nachspielzeit (`45+2'`) oder Anstoßzeit, dann Heim mit Wappen, Spielstand groß in der Mitte mit kleinem Halbzeitstand darunter, Auswärts mit Wappen und rote Karten als kleines Icon. Am Handy (bis 600 px) steht die Minute oder Anstoßzeit rechts in einer Spalte, die so breit ist wie der Liga-Block links; so sitzt der Spielstand genau in der Mitte der Karte. Der volle Liganame steht im Tooltip und in der Spielstatistik. Das Kürzel einer Nicht-Top-Liga entsteht aus ihrem Namen (`frontend/js/codes.js`); welche Spielklasse eine Liga ist, liefert API-Football nicht. Top-Ligen haben feste Farben; alle anderen Ligen bekommen eine neutrale, pro Liga stabile Farbe aus einer kleinen Palette (lesbar mit weißer Schrift). Gelbe Karten stehen nicht in der Zeile, nur in der Spielstatistik.
- **Datumsleiste:** Über den Tabs steht `‹ Heute ›` mit Datum und daneben ein Kalender-Knopf (das Datumsfeld des Browsers). Die Pfeile blättern tageweise (Gestern, Morgen, sonst der Wochentag), wählbar sind 7 Tage zurück bis 14 Tage voraus. Andere Tage zeigen alle Spiele des Tages nach Anstoßzeit, auch die beendeten. „Letzte Tore“, Sound und Toasts laufen dabei weiter.
- **Tabs:** „Live | Alle Spiele | Beendet | Bevorstehend“. Die Seite öffnet mit „Live“. Läuft gerade kein Spiel (oder endet das letzte), zeigt sie stattdessen „Alle Spiele“ von heute, auch bei einem Link mit `?live=1`. Wer selbst auf „Live“ tippt, bleibt dort, auch wenn kein Spiel läuft. „Live“ meint immer heute und führt von jedem Tag dorthin zurück. Auswahl und Tag stehen in der Adresse (`?date=2026-12-26`, `?live=1`, `?tab=finished`), damit Links und die Zurück-Taste funktionieren (`frontend/js/view.js`).
- **Kurze Teamnamen am Handy:** Bis 600 px Breite zeigen die Spielliste und „Letzte Tore“ gekürzte Namen (`frontend/js/names.js`), z. B. „Bayern“, „M'gladbach“ oder „Man Utd“, damit ab 360 px beide Teams lesbar sind. Die Live-Abfrage von API-Football liefert keine Kurznamen; sie entstehen aus einer kleinen Ausnahmen-Tabelle und Regeln (Zusätze wie FC oder Jahreszahlen fallen weg). Passt ein Name trotzdem nicht, wird nur seine Schrift kleiner (11 px); reicht auch das nicht, bricht er auf zwei Zeilen um. Der volle Name steht im Tooltip und in der Spielstatistik.
- **Großchance vor dem Tor:** Erkennt das Backend ein neues Tor, steht zuerst 6 Sekunden lang „⚡ Großchance <Team>“ sanft rot pulsierend unter dem Spiel, erst dann erscheint das Tor mit Spielstand, Sound, Toast und Eintrag in „Letzte Tore“ (`backend/teaser.py`). Die Dauer steht in `GOAL_TEASER_SECONDS` (0 bis 12, 0 = aus). Bis dahin zeigt die ganze Zeile samt Spielstatistik den alten Stand, auch für neue Besucher. Nimmt der VAR das Tor in dieser Zeit zurück, verschwindet der Hinweis still. Fallen in einem Spiel mehrere Tore fast gleichzeitig, erscheinen sie nacheinander: Mit jedem Tor beginnt der Hinweis auf das nächste. Echte Großchancen ohne Tor zeigt die Seite nicht. Wettscheine warten nicht auf den Teaser.
- **Tor in der Liste:** Die neue Ziffer rollt herein und der Spielstand poppt kurz auf, dazu pulsiert die ganze Karte dreimal grün. Danach bleibt der Spielstand 60 Sekunden grün hinterlegt und der Name des treffenden Teams hervorgehoben. Bei `prefers-reduced-motion` ändert sich nur die Farbe.
- **Flüssige Updates:** Neue Daten bauen die Liste nie neu auf. Zeilen bleiben pro Spiel bestehen, nur geänderte Felder werden geschrieben. Scrollposition, Fokus und offene Dialoge bleiben erhalten.
- **Immer aktuell ohne Neuladen:** Kommt der Besucher zurück (Tab, Fenster, Standby, Zurück-Taste) oder ist das Netz wieder da, prüft die Seite die Verbindung und holt den aktuellen Stand. Kommt 45 Sekunden lang nichts vom Server, baut sie die Verbindung neu auf.
- **Spielstatistik:** Ein Klick auf den Spielstand in der Mitte einer Zeile öffnet den Spielverlauf (am Desktop als Dialog, am Handy als Bottom-Sheet): Tore (mit Elfmeter/Eigentor, Torschütze und Vorlage), gelbe, gelb-rote und rote Karten, Wechsel, VAR-Entscheidungen und verschossene Elfmeter, je mit Minute, Heim links und Auswärts rechts. Ein Elfmeterschießen steht in einem eigenen Abschnitt „Elfmeterschießen“ mit den verwandelten und verschossenen Schüssen je Team; diese Schüsse zählen nicht als Tore, erscheinen also weder in „Letzte Tore“ noch lösen sie Sound oder Toasts aus. Die Daten stecken schon in der Live-Abfrage (`events`). Fehlen sie, etwa bei Spielen, die vor einem Server-Neustart endeten, lädt das Backend sie beim Öffnen einmal nach (höchstens eine Abfrage pro Spiel und Tag) und merkt sie sich; rote Karten, die erst so bekannt werden, erscheinen nicht als neue Ereignisse in „Letzte Tore“. Gibt es auch dann keine, steht dort „Keine Ereignisdaten verfügbar“. Fehlende Namen werden weggelassen. Vor dem Anpfiff zeigt die Ansicht nur Anstoßzeit und Liga. Sie aktualisiert sich live.
- **Sortierung:** Laufende und kommende Spiele stehen oben, sortiert nach Anstoßzeit und danach nach Liga: zuerst die Top-Ligen in fester Reihenfolge, dann alle anderen nach Land und Liganame (alphabetisch). Abgepfiffene Spiele wandern ganz nach unten und verschwinden dort nach 15 Minuten (im Tab „Beendet“ bleiben sie sichtbar).
- **„Letzte Tore“:** die letzten Tore und roten Karten (Standard 10, einstellbar über `RECENT_GOALS_LIMIT`) der angezeigten Ligen, eine kompakte Zeile pro Ereignis, das neueste oben und hell hinterlegt: Länderkürzel in Liga-Farbe, Minute als rotes Badge, Heim, Spielstand nach dem Ereignis, Auswärts und rechts ein Symbol (Ball oder rote Karte). Das Team, das getroffen hat (oder die Karte bekam), steht in einer dunklen Pille. Der Torschütze (oder der Spieler, der die Karte bekam) steht am Desktop klein darunter. Server und Browser merken sich die letzten 200 Tore und 200 roten Karten weltweit, erst nach dem Liga-Filter wird auf die Anzeigezahl gekürzt. Nimmt der VAR ein Tor oder eine Karte zurück, wird die Zeile durchgestrichen. Am Desktop steht die Box rechts (umschaltbar: oben oder schwebend), am Handy öffnet sie sich als Bottom-Sheet mit Griff. Dazu gibt es für Tore optional kurze dunkle Toasts mit rotem TOR-Badge.
- **Tor-Sound** per Web Audio API, ohne Audiodateien: „Ding“ (Standard) oder „Jubel“, Auswahl im kleinen Menü neben dem Lautsprecher. Der Ton ist standardmäßig an. Ein Klick auf den Lautsprecher (Wellen = an, X = stumm) schaltet um. Weil Browser Audio erst nach einer Nutzeraktion erlauben, entsperrt der erste beliebige Klick, Tap oder Tastendruck auf der Seite den Ton still; Tore davor bleiben einfach stumm. Ton und Toasts gibt es nur für Tore der gerade angezeigten (gefilterten) Ligen.
- **Filter:** Tabs als Segment-Control, Schnellsuche nach Teamnamen (Taste `/`). Im Menü „Ligen“: die Top-Ligen als Checkboxen, darunter der Schalter „Nur Top-Ligen“ (Standard: aus, also alle Spiele).
- **Sieben Sprachen:** Deutsch, Englisch, Türkisch, Spanisch, Italienisch, Französisch und Portugiesisch, für die Startseite und jede Spielseite (siehe [Sprachen](#sprachen)).
- **Hell (Standard) und Dunkel**, Desktop-First und responsiv. Alle Einstellungen bleiben im `localStorage`.
- **TV-Sender:** In der Spielstatistik und auf der Spielseite steht die Box „📺 Wo läuft das Spiel?“: je Land eine Zeile mit Flagge und Sendern, z. B. „Deutschland: Sky · DAZN · teils Free-TV: SAT.1, RTL“. Das Land des Besuchers steht oben und ist hervorgehoben, alle anderen stehen eingeklappt unter „Alle Länder“. Sind die Rechte fest nach Anstoßzeit verteilt, stehen dort nur die Sender dieses Termins (Bundesliga am Sonntag in Deutschland: „DAZN“). Die Spielliste zeigt keine Sender, damit sie kompakt bleibt. Das gilt für 23 Wettbewerbe in 32 Ländern, soweit die Rechte gesichert sind; alle anderen Spiele haben keine Box. Es sind Übertragungsrechte pro Liga und Saison, keine Angaben einer Programmzeitschrift (siehe [TV-Sender](#tv-sender)).
- **Vereinswappen:** klein (18 px, am Handy 14 px) neben dem Teamnamen, per Hotlink direkt von der Logo-URL, die API-Football im Feld `team.logo` liefert. Lastgoals24 kopiert keine Wappen ins Repo und speichert oder proxt sie nicht. Lädt ein Wappen nicht (oder im Mock-Modus), erscheint das Kürzel im Kreis in Vereinsfarbe. Abschaltbar mit `SHOW_TEAM_LOGOS=false`.
- **Liga-Logos:** 16 px in der Spielstatistik, per Hotlink von `league.logo` aus der API-Antwort, nach demselben Prinzip wie die Wappen (nichts kopiert oder gespeichert). Ohne Logo erscheint die Flagge. Abschaltbar mit `SHOW_LEAGUE_LOGOS=false`.
- **Spielseiten für Google:** jedes Spiel hat eine eigene, dauerhafte Seite mit Ergebnis, Torschützen, Spielverlauf und auf Wunsch einem kurzen KI-Spielbericht in der Sprache der Seite (siehe [Spielseiten](#spielseiten-für-google)). In der Liste führt ein Klick auf einen Teamnamen dorthin (an anderen Tagen nur, wenn das Spiel schon eine Seite hat), der Spielstand in der Mitte öffnet weiter die Spielstatistik.
- **Besucherzählung:** neue und wiederkehrende Besucher ohne Tracking-Cookies und ohne Drittanbieter, eigene Geräte ausgenommen, abrufbar nur mit geheimem Token (siehe [Besucherzählung](#besucherzählung)).
- **Icons:** `favicon.svg` plus PNG-Varianten (`favicon-32.png`, `apple-touch-icon.png`, aus dem SVG gerendert).
- **Rechtliches:** Impressum und Datenschutz als Dialoge, direkt verlinkbar über `#impressum` und `#datenschutz`. Flaggen sind selbst gezeichnet; Länder ohne eigene Flagge bekommen eine neutrale.

> **Wichtig zu Wappen und Liga-Logos:** Beide sind geschützt. Die Anzeige ist nur für die werbefreie Phase gedacht. Sobald Werbung geschaltet oder anderweitig Geld verdient wird, müssen sie abgeschaltet (`SHOW_TEAM_LOGOS=false` und `SHOW_LEAGUE_LOGOS=false`) oder lizenziert werden. Beim Hotlink sieht außerdem der Bildserver von API-Football die IP-Adresse der Besucher; das steht in der Datenschutzerklärung (`frontend/index.html`).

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
pip install fastapi "uvicorn[standard]" httpx pydantic pydantic-settings tzdata anthropic pillow pi-heif jinja2
python -m backend --reload
```

## Mock-Modus: testen ohne API-Key

Solange kein `API_FOOTBALL_KEY` gesetzt ist, liefert der `MockProvider` (`backend/providers/mock.py`) die Daten. Er simuliert realistische Spieltage:

- Simuliert werden die neun Top-Ligen und vier weitere Ligen (Iran, Ägypten, Algerien, Saudi-Arabien), die wie echte Nicht-Top-Ligen dynamisch angelegt werden.
- Jede Liga hat eine Runde mit vier Spielen und zwei gemeinsamen Anstoßzeiten. Beim Start sind schon einige Spiele beendet, andere laufen, andere kommen noch. Ist eine Runde vorbei, folgt die nächste.
- Für jedes Spiel wird beim Anlegen die ganze Geschichte geplant: Nachspielzeit in beiden Halbzeiten, Tore (poissonverteilt, mit erfundenen Torschützen, Elfmetern und Eigentoren), vereinzelt vom VAR zurückgenommene Tore, seltene rote Karten sowie gelbe Karten, Wechsel und verschossene Elfmeter für die Spielstatistik.
- Die simulierte Zeit läuft im **Zeitraffer** (`MOCK_SPEED=4`, also viermal so schnell). So fallen beim Entwickeln laufend Tore. Die angezeigten Anstoßzeiten sind deshalb auf echte Uhrzeit umgerechnet.
- Mit `MOCK_SEED=7` entsteht bei jedem Start derselbe Spieltag.

Ein Tor auf Knopfdruck (nur im Mock-Modus und nur mit `ENABLE_DEV_ENDPOINTS=true`, Standard ist aus):

```bash
ENABLE_DEV_ENDPOINTS=true uv run python -m backend --reload
curl -X POST http://localhost:8000/api/dev/goal
curl -X POST "http://localhost:8000/api/dev/goal?match_id=mock-bl1-1-0"
```

In allen offenen Browserfenstern erscheint sofort der Hinweis „Großchance“ und nach `GOAL_TEASER_SECONDS` das Tor, mit Sound, Tor-Animation (siehe „Tor in der Liste“) und Eintrag in „Letzte Tore“.

## Echte Daten (API-Football)

1. `.env.example` nach `.env` kopieren.
2. `API_FOOTBALL_KEY=...` eintragen (der Key bleibt auf dem Server, der Browser sieht ihn nie).
3. Server neu starten. `GET /api/health` zeigt dann `"provider": "api_football"`.

Der `ApiFootballProvider` (`backend/providers/api_football.py`) fragt mit einer einzigen Abfrage alle laufenden Spiele weltweit ab (`/fixtures?live=all`), lädt alle 10 Minuten die Tagesliste ohne Liga-Filter (`/fixtures?date=<heute>&timezone=Europe/Berlin`) und holt Spiele, die aus der Live-Liste fallen, gesammelt nach (bis zu 20 je Abfrage, für den Abpfiff). Beim Tageswechsel bleiben laufende Spiele stehen, gerade beendete, bis `FINISHED_VISIBLE_MINUTES` abgelaufen ist. Ligen außerhalb der Top-Ligen legt eine `LeagueRegistry` (`backend/leagues.py`) aus der Antwort an: Name, Land, Liga-ID, Logo und Ländercode für die Flagge. Vor dem Livegang sollte das Mapping mit echten Antworten geprüft werden, besonders Eigentore und VAR-Ereignisse. Rechnung für das Tageslimit: tagsüber 4 Live-Abfragen pro Minute, nachts 1, zusammen etwa 4.700 pro Tag, dazu 144 Abrufe der Tagesliste und höchstens eine Nachhol-Abfrage pro Poll, in dem Spiele enden (weltweit grob einige Hundert am Tag), sowie höchstens eine Abfrage pro Tag für jedes Spiel ohne Ereignisse, dessen Spielstatistik jemand öffnet. Mit `ENABLE_ACCOUNTS` kommen für Wettscheine höchstens 30 Abfragen pro Stunde für andere Tage und 30 für fehlende Ergebnisse dazu (für die ganze Seite, zusammen höchstens 1.440 am Tag). Ereignisse und Statistiken für besondere Wetten (siehe [Auswertung](#auswertung-besonderer-wetten)) laufen im Limit für Ergebnisse mit und erhöhen diese Summe nicht. Die Spielseiten brauchen etwa 28 Abfragen am Tag für die Vorschau der nächsten 14 Tage, höchstens noch einmal so viele für Spiele, die dort nicht mehr stehen, und höchstens eine Sammelabfrage (bis 20 Spiele) alle 2 Minuten für Nachträge, also höchstens 720 am Tag. Die Datumsleiste braucht höchstens etwa 150 am Tag, egal wie viele Besucher blättern: Jeder andere Tag wird einmal für alle geladen (`backend/days.py`) und gemerkt, kommende Tage 3 Stunden, vergangene 12 Stunden, der gestrige bis 4 Uhr nur 10 Minuten, weil dort noch Spiele laufen können. Nach einem Fehler fragt das Backend denselben Tag 5 Minuten lang nicht erneut an. Das passt in die 7.500 Abfragen pro Tag des Pro-Tarifs.

## API für die App: Konten, Scheine, KI-Assistent

Die Webseite zeigt nur Ergebnisse, Spieltermine und die Spielseiten. Konten, „Meine Scheine“, Schein-Erkennung und KI-Assistent gibt es nur in der Lastgoals24-App. Dieses Backend liefert ihr dafür eine API unter `/api/app`. `ENABLE_ACCOUNTS=true` schaltet sie ein. Die Webseite ist mit und ohne Schalter gleich. Ohne ihn (Standard) gibt es keine Konten-Datenbank, und die Module dafür werden nicht geladen.

```bash
ENABLE_ACCOUNTS=true ENABLE_DEV_ENDPOINTS=true uv run python -m backend --reload
```

Ohne `SMTP_HOST` steht der Anmelde-Link im Server-Log. Im Mock-Modus beginnen die Spiel-IDs bei jedem Start neu, gespeicherte Scheine passen danach also nicht mehr zu den simulierten Spielen. Die Endpunkte stehen unten in der Tabelle und mit allen Feldern in `/docs`.

- **Anmeldung:** Die App schickt die E-Mail-Adresse an `/api/app/account/login-link`. Der Link in der Mail (20 Minuten gültig, einmal benutzbar) lautet `https://lastgoals24.com/app/login?token=…` und öffnet die App. Sie tauscht den Token mit `POST /api/app/account/login` gegen eine Sitzung (`session` in der Antwort). Antwortet der Server mit 409, muss der Nutzer erst „Ich bin 18+“ bestätigen (`"adult": true`). Danach schickt die App `Authorization: Bearer <session>` mit. Es gibt kein Passwort und keine Cookies, gespeichert sind nur Hashes von Link und Sitzung. Limits: 3 Mails je Adresse in 15 Minuten, 10 je IP und Stunde. `DELETE /api/app/account` entfernt sofort alle Daten.
- **Deep Link:** Damit iOS und Android den Link an die App (`com.lastgoals24.app`) geben, liefert der Server mit `APP_APPLE_TEAM_ID` und `APP_ANDROID_CERT_SHA256` die Zuordnungsdateien unter `/.well-known/`. Ohne App erscheint die kurze Seite „Bitte in der App öffnen“ mit dem Token als Code zum Kopieren. Sie verbraucht den Token nicht. Das Zugriffslog von uvicorn zeigt ihn nicht. Schreibt ein Proxy davor eigene Logs, dort die Abfrageparameter von `/app/login` ausblenden.
- **Schein erfassen:** Foto oder Screenshot (JPEG, PNG oder HEIC, höchstens 8 MB und 25 Megapixel, übliche Kamera-JPEGs bis 220) oder von Hand. Der Server verkleinert das Bild im Arbeitsspeicher, entfernt Metadaten und lässt es von Claude auslesen. Es landet nie auf der Festplatte. Die Erkennung speichert nichts: Die App zeigt den Entwurf zum Prüfen, und erst `POST /api/app/slips` legt den Schein an. Dabei schickt sie je Entwurf eine UUID als `Idempotency-Key` mit. Kommt derselbe Entwurf innerhalb von 24 Stunden noch einmal, zum Beispiel weil die Antwort verloren ging, liefert der Server den gespeicherten Schein statt einen zweiten anzulegen. Wurde der Entwurf dazwischen geändert, antwortet er mit 409. Ein Schein hat höchstens 20 Tipps, größere werden abgelehnt. Systemwetten und mehrere Einzelwetten auf einem Schein werden nicht unterstützt.
- **Import aus dem Wettkonto:** Die App schickt den sichtbaren Text der Schein-Seite an `POST /api/app/slips/scan-text` und bekommt denselben Entwurf wie bei einem Foto, aus demselben Tageslimit. Die App filtert Kundendaten schon auf dem Handy, der Server vor der Übertragung an Claude noch einmal (`backend/accounts/page_text.py`: Kontostand, Kundennummer, Name, Adresse, E-Mail, IBAN). Er erkennt sie an Beschriftungen und Mustern, ein Name ganz ohne Beschriftung kann also durchrutschen. Der Text wird nicht gespeichert. Ob es den Import gibt, fragt die App mit leerem Text ab: 422 heißt ja (zählt nicht im Tageslimit), 503 heißt, dass `ANTHROPIC_API_KEY` fehlt oder `SCAN_DAILY_LIMIT` 0 ist.
- **Zuordnung:** Tipps werden über Teamnamen (normalisiert, unscharf) und Anstoß einem Spiel zugeordnet, im Zweifel lieber gar nicht. Steht auf dem Schein nur ein Datum ohne Uhrzeit, wird erst dieser Tag und dann der Tag davor und danach durchsucht. Bleibt der Tipp ohne Spiel, wird nur das Datum gespeichert, keine erfundene Uhrzeit. Passt nichts, wählt der Nutzer das Spiel selbst (`/api/app/fixtures`). Andere Tage kommen aus `/fixtures?date=` und werden sechs Stunden gemerkt (nur 7 Tage zurück bis 30 Tage voraus). Ist das Stundenlimit für diese Abfragen erreicht, bleiben Tipps ohne Spiel, und die Spielauswahl bittet, es später noch mal zu versuchen.
- **Auswertung:** 1X2, Doppelte Chance, Über/Unter x,5 und „Beide treffen“, jeweils nach 90 Minuten ohne Verlängerung (`backend/accounts/evaluate.py`, reine Funktionen). Andere Wetten liest Claude einmal nach dem Speichern und übersetzt sie in eine feste Regel, nach der das Backend sie auswertet (siehe [unten](#auswertung-besonderer-wetten)). Ist eine Wette nicht eindeutig, bleibt sie als Text stehen, und der Nutzer trägt ihr Ergebnis selbst ein. Dasselbe gilt für Spiele, die am grünen Tisch entschieden wurden oder ohne Ergebnis nach 90 Minuten geliefert werden. Ein stornierter Tipp senkt den möglichen Gewinn um seine Quote.
- **Anbieter:** Jeder Schein trägt den Wettanbieter (aus Foto oder Seitentext erkannt, sonst „Wettbüro/Papierschein“), seine Herkunft (`photo`, `manual` oder `account` für „aus dem Wettkonto“) und die Ticketnummer, falls sie lesbar war. Schreibweisen werden vereinheitlicht (`backend/accounts/bookmakers.py`), damit die App nach Anbieter filtern kann. Name, Anbieter und Ticketnummer lassen sich auch nach dem Speichern ändern (`PATCH /api/app/slips/{id}`). Es sind nur Namen, keine Links oder Logos.
- **Live:** Solange die App offen und ein Schein noch nicht entschieden ist, lädt sie `/api/app/slips` alle 15 Sekunden neu (`app/lib/data/account_model.dart`). Die Auswertung kennt ein Tor schon, während die Live-Liste noch „Großchance“ zeigt. Fehlt ein Spiel in der Live-Liste (zum Beispiel nach einem Ausfall über den Spieltag hinaus), holt der Server das Ergebnis selbst.
- **Assistent:** Claude mit drei Werkzeugen (`list_slips`, `month_summary`, `live_match`), die der Server immer nur mit den Daten des angemeldeten Nutzers beantwortet. Er gibt keine Wett-Tipps oder Prognosen.

### Auswertung besonderer Wetten

1. **Lesen:** Wetten, die nicht zu den vier einfachen Arten gehören, speichert der Server als Text, zum Beispiel „Spieler erzielt 2 oder mehr Tore - reguläre Spielzeit? Tipp: Arda Guler“. Innerhalb weniger Sekunden nach dem Speichern liest Claude den Text einmal (`recognition.py`, Modell in `ANTHROPIC_MODEL_BETS`) und füllt ein festes Schema aus: Art der Wette, Team oder Spieler, Zahl, Zeitraum. An Claude gehen nur die beiden Teamnamen und der Text.
2. **Prüfen:** `rules.py` nimmt die Regel nur an, wenn sie vollständig und sinnvoll ist und jeder Spielername und jede Zahl daraus im Text steht, Ergebnisse in der gedruckten Reihenfolge und Handicaps mit dem gedruckten Vorzeichen. Nennt der Text keine Zahl („Torschütze Kane“), gilt mindestens 1. Sonst bleibt die Wette beim Nutzer. Kombinierte Wetten („Sieg und über 2,5“) sind immer unklar.
3. **Daten holen:** Torschützen, Karten, Ecken und Schüsse brauchen mehr als den Spielstand. Dafür fragt der Server jedes beendete Spiel mit so einer Wette ab, 10 Minuten nach dem Abpfiff. Erneut fragt er nur, solange einer offenen Wette Daten fehlen (siehe unten).
4. **Auswerten:** `settle.py` rechnet ohne KI. Wetten auf den Spielstand zeigen schon während des Spiels, wie sie stehen, alle anderen stehen nach dem Abpfiff fest. Ein von Hand eingetragenes Ergebnis geht immer vor.

| Wette | Zeitraum | Daten |
| --- | --- | --- |
| Sieger, Doppelte Chance, Unentschieden keine Wette, genaues Ergebnis, beide treffen, Tore gesamt oder eines Teams, Handicap (0:1), Asiatisches Handicap | 90 Minuten, 1. oder 2. Halbzeit, inkl. Verlängerung | Spielstand |
| Halbzeit/Endstand | 90 Minuten | Spielstand |
| Torschütze (jederzeit, 2+, 3+), erster und letzter Torschütze | 90 Minuten, 1. oder 2. Halbzeit, inkl. Verlängerung | Ereignisse, Spielerdaten |
| Karten gesamt, eines Teams oder eines Spielers | 90 Minuten, inkl. Verlängerung | Ereignisse, Statistik, Spielerdaten |
| Ecken, Schüsse, Schüsse aufs Tor: gesamt, eines Teams, „wer hat mehr“, Schüsse auch je Spieler | 90 Minuten, inkl. Verlängerung | Statistik, Spielerdaten |

Im Zweifel entscheidet der Nutzer. Die App nennt dann den Grund. Das gilt, wenn

- Daten fehlen oder sich widersprechen: Die Tore in den Ereignissen müssen zu Halbzeit- und Endstand passen, die Karten zur Statistik. Viele kleine Ligen haben keine Statistik.
- der Spielername nicht genau einen Spieler trifft. Akzente, Reihenfolge und Initialen dürfen abweichen („Arda Guler“, „A. Güler“), Schreibfehler werden nicht geraten.
- unklar ist, welches gedruckte Team im zugeordneten Spiel Heim- und welches Auswärtsteam ist, und die Wette davon abhängt. Stehen die Teams auf dem Schein eindeutig andersherum, dreht der Server die Wette um.
- der Spieler nicht oder womöglich nur außerhalb des gewetteten Zeitraums gespielt hat oder beim ersten Torschützen erst eingewechselt wurde. Die Anbieter stornieren dann unterschiedlich.
- die Zahl genau auf einer ganzen Linie liegt („über 2“ bei zwei Toren) oder eine Viertellinie halb gewinnt. Nur beim Asiatischen Handicap mit ganzer Linie ist der Tipp dann storniert.
- bei „wer hat mehr“ Gleichstand herrscht und nicht X getippt ist. Je nach Anbieter ist die Wette dann verloren oder storniert.
- ein Platzverweis den Ausschlag gibt: Rot und Gelb-Rot zählen je nach Anbieter als eine oder zwei Karten.
- das Spiel in die Verlängerung ging und die Wette auf Ecken oder Schüsse nur 90 Minuten meint: Die Statistik trennt das nicht.

**Abfragen bei API-Football:** Eine Abfrage `/fixtures?ids=` liefert Ereignisse, Statistik und Spielerdaten für bis zu 20 Spiele auf einmal, `/fixtures/statistics` und `/fixtures/players` braucht es deshalb nicht. Üblich ist eine Abfrage je Spiel, zusammengefasst mit anderen. Nach 1 und nach weiteren 12 Stunden fragt der Server noch einmal, aber nur, solange zu dem Spiel ein offener Tipp ohne eingetragenes Ergebnis gehört, dessen Regel genau die fehlenden Daten braucht. Fehlen nur die Ecken, löst eine schon ausgewertete Torschützenwette also keine Abfrage aus, eine offene Eckenwette schon. Nach einer fehlgeschlagenen Abfrage zählt jeder offene Tipp, der Spieldaten braucht. Mehr als drei Abfragen je Spiel gibt es nie. Kommt später ein Tipp dazu, dem noch etwas fehlt, darf er die übrigen Versuche nutzen, bis das Spiel 7 Tage zurückliegt. Ist für einen Tipp keine Abfrage mehr vorgesehen, bittet die App sofort darum, das Ergebnis selbst einzutragen. Für die ganze Seite sind es höchstens 10 Abfragen pro Stunde (200 Spiele), also 240 am Tag. Sie zählen in den 30 pro Stunde für fehlende Ergebnisse mit, das Tageslimit bleibt also gleich. Die Daten liegen in der Tabelle `match_facts`, bis kein Tipp mehr auf dem Spiel steht.

**Claude:** Ein Aufruf je Wette, höchstens `BET_DAILY_LIMIT` (Standard 100) pro Nutzer und Tag, der Rest folgt am nächsten Tag. Mit Claude Haiku 5.5 (Preise siehe [Spielseiten](#spielseiten-für-google)), geschätzten 2.500 Eingabe- und höchstens 4.000 Ausgabe-Token kostet eine Wette höchstens 0,00225 USD. Antwortet Claude nicht, versucht es der Server nach 10 Minuten wieder.

**Ältere Scheine:** Nach dem Update liest der Server offene Wetten aus der Zeit davor einmal nach, aber nur auf Scheinen aus einem Foto oder dem Wettkonto. Deren Text ging ohnehin schon an Anthropic. Wetten auf Scheinen, die vor dem Update von Hand eingetragen wurden, bleiben beim Nutzer, und ihr Text wird nicht übertragen. Ausgenommen sind außerdem Texte mit 80 Zeichen, denn so lang durfte ein Text früher höchstens sein, er kann also abgeschnitten sein.

**Vor dem Livegang** mit echten Antworten prüfen: die Spielerdaten, Statistiken und IDs der Spieler in den Ereignissen. Das Mapping (`map_facts`) ist nur mit einer nachgebauten Antwort getestet (`tests/fixtures/api_football_facts.json`).

Vor dem Einschalten im Betrieb:

1. `PUBLIC_BASE_URL`, `SMTP_*`, `ANTHROPIC_API_KEY`, `APP_APPLE_TEAM_ID` und `APP_ANDROID_CERT_SHA256` setzen (alle Einstellungen stehen in `.env.example`).
2. Dafür sorgen, dass der Host aus `PUBLIC_BASE_URL` diese drei Pfade an das Backend gibt: `/app/login`, `/.well-known/apple-app-site-association` und `/.well-known/assetlinks.json`. Die beiden Zuordnungsdateien müssen direkt per HTTPS kommen, ohne Weiterleitung (auch nicht auf `www`). Sonst öffnet der Link in der Mail weder die App noch die Seite mit dem Code. Am einfachsten liefert das Backend die ganze Seite aus (siehe Deployment).
3. `CLIENT_IP_HEADER` setzen, hinter Cloudflare `CF-Connecting-IP`. Sonst teilen sich alle Nutzer ein gemeinsames Limit für Anmelde-Mails. Der Server darf dann nur über den Proxy erreichbar sein, weil sich der Header sonst fälschen lässt.
4. `/app/data` als Docker-Volume einbinden (siehe Deployment) und sichern. Darin liegen alle SQLite-Dateien.
5. Datenschutzerklärung in `frontend/index.html` prüfen, zum Beispiel den Mail-Anbieter ergänzen, und mit Anthropic und dem Mail-Anbieter die Auftragsverarbeitung klären.

Die API braucht rund 65 MB mehr Arbeitsspeicher. Beim Auslesen eines großen Fotos kommen kurzzeitig rund 150 MB dazu (gemessen mit einem PNG mit 25 Megapixeln, es wird immer nur ein Foto gleichzeitig verkleinert).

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
    S -- neues Tor --> T[Teaser<br/>reine Funktion]
    T -- Großchance, Tor erst danach --> S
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
2. Die **Diff-Engine** (`backend/diff_engine.py`) vergleicht den alten mit dem neuen Stand und erkennt neue und zurückgenommene Tore und rote Karten, Anpfiff, Halbzeit, Wiederanpfiff und Abpfiff.
3. Der **MatchStore** speichert den Stand, die letzten Tore und roten Karten und den Abpfiff-Zeitpunkt jedes Spiels. **Ordering** (`backend/ordering.py`) berechnet daraus die Reihenfolge der Tabelle.
   Ein neues Tor hält er für `GOAL_TEASER_SECONDS` zurück (`backend/teaser.py`): `matches` ist der gezeigte Stand, `actual` der gemeldete, mit dem die Wettscheine rechnen. Der Poller stellt einen Timer, damit das Tor pünktlich und nicht erst mit der nächsten Abfrage kommt.
4. Der **Broadcaster** schickt nur die Änderungen per Server-Sent Events an alle Browser. Den Spielverlauf (`timeline`) eines Spiels enthält eine Nachricht nur, wenn sich dessen Ereignisse geändert haben; sonst fehlt das Feld und der Browser behält den bekannten Verlauf. Neue Besucher holen sich den kompletten Stand per `GET /api/matches`.
5. Das Frontend ruft nie die externe API auf. Es kennt nur das eigene Backend.

### Endpunkte

| Methode | Pfad | Zweck |
| --- | --- | --- |
| GET | `/api/matches` | kompletter Stand: Ligen, Spiele (mit Spielverlauf `timeline`), Reihenfolge (`layout`), laufende Großchance-Hinweise (`chances`), TV-Sender je Land und Liga, das Land des Besuchers zuerst (`tv`, Texte mit `?lang=en` in einer anderen Sprache), die letzten 200 Tore und roten Karten, `version` |
| GET | `/api/days/{tag}` | alle Spiele eines anderen Tages (`2026-12-26`) ohne Spielverlauf, aus dem Cache. `pages` nennt die Spiele mit Spielseite. 404 außerhalb von 7 Tagen zurück bis 14 Tagen voraus, 503 wenn der Tag nicht geladen werden konnte |
| GET | `/api/matches/{id}/timeline` | Spielverlauf eines Spiels, fehlende Ereignisse werden vorher einmal nachgeladen. Bei Spielen anderer Tage kommt er aus dem Archiv der Spielseiten |
| GET | `/api/stream` | SSE: `hello` beim Verbinden, `changes` je Abfrage mit Änderungen und am Ende eines Großchance-Hinweises, `resync` bei Überlast, `ping` nach 20 s ohne Nachricht |
| GET | `/api/health` | Status, Anzahl Spiele und Clients, letzter Fehler |
| GET | `/api/stats` | Besucherzahlen, nur mit `STATS_TOKEN` (sonst 404) |
| POST | `/api/dev/goal` | nur Mock-Modus mit `ENABLE_DEV_ENDPOINTS=true`: sofort ein Tor erzeugen (die Live-Liste zeigt zuerst „Großchance“) |
| GET | `/api/app/account` | App: angemeldeter Nutzer (`email`, sonst `null`), Tageskontingente und bekannte Wettanbieter |
| POST | `/api/app/account/login-link`, `/login`, `/logout` | App: Anmelde-Mail, Anmelden (409: erst 18+ bestätigen), Abmelden |
| GET | `/app/login?token=` | App: Anmelde-Link der Mail, öffnet die App, sonst eine kurze Hinweisseite |
| DELETE | `/api/app/account` | App: Konto mit allen Daten löschen |
| POST | `/api/app/slips/scan` | App: Foto auslesen (Bild als Request-Body), speichert nichts |
| POST | `/api/app/slips/scan-text` | App: Text einer Anbieter-Seite auslesen (`{"text": …}`, höchstens 20.000 Zeichen), speichert nichts |
| GET, POST | `/api/app/slips` | App: eigene Scheine mit aktuellem Stand, Schein speichern (optional mit `Idempotency-Key`) |
| PATCH, DELETE | `/api/app/slips/{id}` | App: Name, Anbieter oder Ticketnummer ändern, Schein löschen |
| PATCH | `/api/app/tips/{id}` | App: Spiel zuordnen oder Ergebnis eintragen |
| GET | `/api/app/fixtures?day=&q=` | App: Spiele eines Tages zum Zuordnen |
| GET, POST, DELETE | `/api/app/chat` | App: Chatverlauf, Frage stellen, Verlauf löschen |
| GET | `/`, `/en/`, `/tr/`, … | Startseite je Sprache (HTML). `/en` leitet per 301 auf `/en/` |
| GET | `/spiel/{adresse}`, `/en/match/{adresse}`, `/tr/mac/{adresse}`, … | Spielseite je Sprache (HTML). Frühere Adressen und Spiel-IDs leiten per 301 auf die aktuelle |
| GET | `/sitemap.xml`, `/sitemap-start.xml`, `/sitemap-spiele-{tag}.xml`, `/sitemap-{sprache}-{tag}.xml`, `/robots.txt` | für Suchmaschinen |
| GET | `/docs` | automatische API-Dokumentation (OpenAPI) |

Die mit „App“ markierten Endpunkte gibt es nur mit `ENABLE_ACCOUNTS=true`. Bis auf die Anmeldung verlangen sie `Authorization: Bearer <session>`.

Beginnt oder endet ein Großchance-Hinweis, stehen in `chances` alle laufenden (`match_id` und `side`), sonst ist das Feld `null`. Taucht eine neue Liga auf (oder kommt ihr Logo dazu), steht sie im Feld `leagues` derselben Nachricht. Jede `changes`-Nachricht trägt eine fortlaufende `version` und die SSE-ID `<stream>:<version>`. Verbindet sich ein Browser neu, schickt er `Last-Event-ID` und bekommt die verpassten Änderungen nachgeliefert. Passt etwas nicht zusammen (Lücke oder Server-Neustart), lädt er den kompletten Stand neu.

## Spielseiten für Google

Jedes Spiel bekommt eine Seite wie `/spiel/dortmund-leipzig-2026-12-26` (`backend/pages/`). Sie kommt fertig vom Server, mit Titel, Beschreibung, Canonical-Link, Open Graph und JSON-LD (`SportsEvent`, mit bekannten Sendern auch `FAQPage`). JavaScript hält nur die Seite eines laufenden Spiels aktuell.

| Spiel | Seite | für Google sichtbar |
| --- | --- | --- |
| Top-Liga oder Liga mit bekannten TV-Sendern, nächste 14 Tage | Vorschau mit Anstoß und Sendern | ja |
| andere Liga vor Anpfiff | Vorschau, sobald das Spiel in der Tagesliste steht | nein |
| ab Anpfiff, alle Ligen | Spielstand, Torschützen, Verlauf | ja, dauerhaft, sobald ein Spielstand (auch 0:0) oder ein Ereignis bekannt ist |
| beendet | bleibt dauerhaft online. Fehlt das Ergebnis, steht dort der letzte bekannte Stand, ohne Spielbericht | ja, mit Spielstand oder Ereignis |
| verschoben | „Verschoben“. Steht der neue Termin fest, leitet die alte Adresse per 301 auf die neue | nein, bis der neue Termin feststeht, dann wie vor Anpfiff |
| Termin offen (Status `TBD`) | „Termin noch offen“, ohne den Platzhalter der API. Die Adresse bleibt, bis ein echter Termin feststeht | wie vor Anpfiff, nach einer Verschiebung nein |
| nach Anpfiff unterbrochen oder abgebrochen | „Unterbrochen“ oder „Abgebrochen“ mit Spielstand, Torschützen und Verlauf, ohne Spielbericht | ja, mit Spielstand (auch 0:0) oder Ereignis |
| unterbrochen und neu angesetzt | „Unterbrochen – Fortsetzung geplant“ mit dem letzten bekannten Stand, bis das Spiel weitergeht | ja, mit Spielstand oder Ereignis |
| vor Anpfiff abgesagt, beendet ohne Spielstand und Ereignisse oder einen Tag nach dem Termin noch ohne Daten | Status | nein (`noindex`) |

- **„Wer zeigt es?“:** Vor dem Anpfiff fragen Titel und Beschreibung danach, z. B. „Bayern – Liverpool: Wer zeigt es? TV & Livestream (18.09.2026)“, wenn für das Spiel in mindestens einem Land ein Sender bekannt ist. Ab Anpfiff steht dort das Ergebnis, die Box mit den Sendern bleibt. Die Adresse ist immer dieselbe. Titel, Beschreibung und JSON-LD sind für alle Besucher gleich, nur die Reihenfolge in der Box hängt vom Land ab.
- **Speicher:** SQLite-Datei `SEO_DB_PATH` (Standard `./data/pages.sqlite`), rund 1 KB pro Spiel, dazu etwa 0,5 KB je Spielbericht und Sprache. Eine Datei aus einer früheren Version wird beim ersten Start umgestellt, die deutschen Berichte bleiben. Geht sie verloren, sind die Seiten vergangener Spiele weg, also sichern. Wappen und Logos werden nicht gespeichert, nur ihre Adresse.
- **Sitemap:** `/sitemap.xml` verweist auf eine Sitemap pro Spieltag und Sprache. Sie entstehen beim Abruf aus der Datenbank, die Übersicht höchstens alle 10 Minuten neu. `/robots.txt` nennt sie. `SITE_URL` ist die Adresse in allen Links.
- **KI-Spielbericht:** drei bis fünf Sätze zu jedem beendeten Spiel mit Toren, in jeder Sprache ein eigener Bericht, sobald `ANTHROPIC_API_KEY` gesetzt ist, frühestens 10 Minuten nach der letzten Änderung am beendeten Spiel. Claude bekommt nur Wettbewerb und Ereignisse des Spiels, in der Sprache des Berichts. Ein Bericht mit Spielständen oder Zahlen, die nicht in den Daten stehen, oder mit Wett-Begriffen wird verworfen (nach drei Versuchen bleibt das Spiel in dieser Sprache ohne). Falsche Aussagen ohne Zahlen erkennt diese Prüfung nicht. Kein Bericht entsteht, wenn die Tore in den Ereignissen nicht für beide Teams zum Endstand passen. Ändern sich die Daten nachträglich, werden die Berichte aller Sprachen neu geschrieben. Jede Sprache arbeitet ihre Spiele für sich ab, Top-Ligen zuerst; ein Ausfall oder ein verworfener Bericht in einer Sprache hält die anderen nicht auf. Solange der Bericht einer Sprache fehlt, steht auf ihrer Seite der Text aus den Satzvorlagen. Das Modell steht in `ANTHROPIC_MODEL_REPORT`.
- **Tageslimits:** `REPORT_DAILY_LIMIT` (Standard 2000) gilt für Deutsch, `REPORT_DAILY_LIMIT_OTHER_LANGUAGES` (Standard 300) für jede andere Sprache einzeln. Gezählt wird jede Anfrage, auch wenn ihr Bericht verworfen wird. Was nicht mehr in den Tag passt, folgt an den nächsten Tagen. Kommen täglich mehr Spiele dazu als das Limit erlaubt, bleiben die übrigen beim Text aus den Vorlagen.
- **Kosten der Spielberichte:** Claude Haiku 5.5 (`claude-haiku-5-5`) kostet 0,10 USD je Million Eingabe-Token und 0,50 USD je Million Ausgabe-Token (Prompts bis 100.000 Token, [Preisliste von Anthropic](https://platform.claude.com/docs/en/about-claude/pricing), abgerufen am 01.01.2027). Die Rechnung nimmt höchstens 1.500 Eingabe-Token je Bericht an (Anweisung und Spieldaten, geschätzt, nicht gemessen) und 4.000 Ausgabe-Token. Mehr lässt `max_tokens` nicht zu, Denk-Token zählen mit. Ein Bericht kostet damit höchstens 0,00215 USD. Übliche Berichte sind deutlich kürzer, die echten Kosten stehen in der Claude Console.

  | Sprachen | Berichte pro Tag | höchstens pro Tag | höchstens pro Monat (31 Tage) |
  | --- | --- | --- | --- |
  | Deutsch | 2.000 | 4,30 USD | 133,30 USD |
  | jede weitere Sprache | 300 | 0,65 USD | 20,00 USD |
  | alle sieben | 3.800 | 8,17 USD | 253,27 USD |

  Nicht enthalten sind Steuern und die eine Wiederholung, mit der das SDK auf Verbindungsfehler reagiert. Ein anderes Modell in `ANTHROPIC_MODEL_REPORT` hat andere Preise.
- **Mock-Modus:** die Seiten funktionieren, liegen aber nur im Arbeitsspeicher, stehen in keiner Sitemap und sind immer `noindex`. Spielberichte entstehen hier nie, auch nicht mit Anthropic-Schlüssel.
- **Grenze:** Legt API-Football für ein verschobenes Spiel eine neue Spiel-ID an, statt die alte zu ändern, entsteht eine zweite Seite ohne Verbindung zur ersten.

## Sprachen

Alle Texte stehen in `frontend/i18n/<code>.json`, eine Datei je Sprache, gemeinsam für Server und Browser.

| Sprache | Startseite | Spielseite | Zeitzone der Spielseite |
| --- | --- | --- | --- |
| Deutsch (Standard) | `/` | `/spiel/…` | `TIMEZONE` |
| Englisch | `/en/` | `/en/match/…` | London |
| Türkisch | `/tr/` | `/tr/mac/…` | Istanbul |
| Spanisch | `/es/` | `/es/partido/…` | Madrid |
| Italienisch | `/it/` | `/it/partita/…` | Rom |
| Französisch | `/fr/` | `/fr/match/…` | Paris |
| Portugiesisch (Brasilien) | `/pt/` | `/pt/jogo/…` | Brasília |

- **Neue Sprache:** eine weitere Datei, zum Beispiel `nl.json`, mit `language` (`code` wie der Dateiname, `name`, `locale`, `match_path`) und den übersetzten Texten. Adressen, Sitemaps, hreflang-Links, der Eintrag in der Sprachauswahl und die Spielberichte entstehen daraus, auch für schon gespeicherte Spiele. Unter `report` stehen die Anweisung für Claude (`prompt`), die Wörter für die Spieldaten (`facts`), die gesperrten Wett-Begriffe (`betting`) und das Wort in Ergebnissen wie „2 zu 1“ (`score_word`), die beiden letzten als reguläre Ausdrücke. Der deutsche Wortlaut von `facts` bestimmt auch, ob ein Bericht noch aktuell ist: Wer ihn ändert, lässt alle Berichte neu schreiben. Fehlt ein Text, erscheint der deutsche. `tests/test_languages.py` meldet fehlende Texte und falsche Platzhalter und hat eine Liste der Sprachen, die dann zu ergänzen ist. Liegt das Frontend woanders, braucht auch der Proxy den neuen Ordner.
- **Geänderte Texte** wirken erst nach einem Neustart des Servers.
- **Startseite:** `frontend/index.html` ist die deutsche Seite und zugleich die Vorlage. `data-i18n="index.leagues"` ersetzt den Text nach dem Tag, `data-i18n-title="…"` das Attribut `title` (Regeln in `backend/pages/start.py`). Deutsche Texte stehen deshalb dort und in `de.json`; ein Test prüft, dass beide gleich sind.
- **Spielseiten:** Titel, Beschreibung und ein kurzer Text zum Spiel entstehen aus Satzvorlagen, ohne zusätzliche Abfragen bei API-Football. Mit `ANTHROPIC_API_KEY` schreibt Claude zusätzlich einen Spielbericht in jeder Sprache, der den kurzen Text ersetzt (siehe [Spielseiten](#spielseiten-für-google)).
- **Suchmaschinen:** Jede Seite hat einen Canonical-Link auf sich selbst und hreflang-Links auf alle Sprachen, `x-default` ist Deutsch.
- **Sprachauswahl:** oben rechts. Passt die Seite nicht zur gewählten oder zur Browsersprache, erscheint ein kleiner Hinweis mit Link. Weitergeleitet wird nie. Die Wahl bleibt als `lg24.lang` im `localStorage`.
- **Ligen und Länder:** Liganamen kommen von API-Football, bekannte Wettbewerbe haben unter `leagues` einen eigenen Namen (Schlüssel: Liga-ID). Die JSON-Antworten der API bleiben für die App unverändert.
- **Impressum und Datenschutz** gibt es nur auf Deutsch. Die Seiten der anderen Sprachen verlinken in der Fußzeile darauf, mit dem Hinweis „nur auf Deutsch verfügbar“ in ihrer Sprache.

## TV-Sender

`backend/data/tv_rights_2026_27.json` enthält die recherchierten Übertragungsrechte der Saison 2026/27: 23 Wettbewerbe (auch der türkische Pokal) in 32 Ländern, mit Notiz und Quellen. `backend/tv_rights.py` macht daraus beim Start die Zeilen pro Liga und Land. Abfragen bei API-Football kostet das nicht.

- **Texte:** Alle Texte rund um die Sender stehen je Sprache im Abschnitt `tv` von `frontend/i18n/<code>.json` (siehe [Sprachen](#sprachen)). Die Ländernamen kommen aus `countries`, für wenige Länder hat die Box unter `tv.countries` eigene. Der Browser bekommt Texte und Namen mit `/api/matches`. Die Flaggen liegen in `frontend/flags.svg`, eine je Land.
- **Reihenfolge der Länder:** zuerst das Land des Besuchers, dann das Land der Sprache (`language.locale`, z. B. `pt-BR`: Brasilien), Deutschland, Österreich, die Schweiz und die Türkei, danach alle anderen nach Namen. Titel, Beschreibung und JSON-LD lassen das Land des Besuchers weg, deshalb beginnt die Beschreibung der türkischen Seite mit den Sendern in der Türkei.
- **Zuordnung:** `LEAGUE_IDS` verbindet die Liganamen der Datei mit den Liga-IDs von API-Football.
- **Sicherheit:** Gezeigt werden nur Einträge mit `confidence` „hoch“ oder „mittel“. Bei „niedrig“ fehlt das Land in der Box; ist es das Land des Besuchers, steht dort „Kein Sender bekannt“.
- **Anstoßzeit:** `slots` legt die Sender für einen Wochentag und, wenn angegeben, eine Uhrzeit fest (Ortszeit laut `timezone`). Regeln gibt es nur, wo die Recherche sie eindeutig hergibt: Bundesliga (DE, AT, CH, GB), 2. Bundesliga am Samstag um 20:30 Uhr (DE) und Champions League (DE, AT, GB). Alle anderen Spiele zeigen alle Sender der Liga, zum Beispiel englische Wochen der Bundesliga und Spiele, deren Termin noch offen ist. Auch die Premier League hat keine Regeln, weil die Recherche keine Termine nennt.
- **Free-TV:** Zeigt ein freier Sender nur einen Teil der Spiele, steht dort „teils Free-TV“ (`free_tv_scope`: `all`, `some` oder `final`). `only_team` beschränkt einen Eintrag auf Spiele einer Mannschaft (Nations League und WM-Qualifikation im Land Deutschland: nur Spiele der deutschen Mannschaft).
- **Land des Besuchers:** Header `CF-IPCountry` von Cloudflare. Saudi-Arabien steht für die ganze MENA-Region (z. B. Ägypten, Katar, Marokko), weil die Rechte dort zusammen vergeben werden. Für ein Land außerhalb der Tabelle steht Deutschland oben. Nur wenn das Land fehlt oder unbekannt ist (`XX`, Tor: `T1`), zählt die Region aus `Accept-Language` (z. B. `de-AT`), sonst Deutschland. Das Land wird nicht gespeichert. In Cloudflare muss dafür „IP Geolocation“ eingeschaltet sein.
- **Neue Saison:** Nach `valid_until` (30.06.2027) zeigt die Seite keine Sender mehr, und nur noch Top-Ligen bekommen eine Vorschau. Für die nächste Saison eine neue Datei anlegen, `CURRENT_TABLE` umstellen, fertig. Der Hinweis „TV-Angaben ohne Gewähr“ nimmt die Saison aus der Datei. Nur für ein separat gehostetes Frontend steht sie auch in `frontend/index.html`.
- **Kein Sender** steht bei verschobenen und abgesagten Spielen.
- **Noch offen:** Die Qualifikation zur EM 2028 (Liga-ID 960) zeigt noch keine Sender. Sie müssen erst recherchiert und geprüft werden.
- **Noch offen:** Die Spielstatistik (`/api/matches`) prüft die Saisongrenze am heutigen Tag, die Spielseite am Anstoß. Ein Spiel, das in der Nacht vom 30.06. auf den 01.07.2027 über Mitternacht läuft, verliert deshalb in der Spielstatistik seine Sender. Vor der Tabelle für die nächste Saison beheben: auch dort den Anstoß prüfen.

## Besucherzählung

Das Backend (`backend/stats.py`) zählt Besuche selbst: ohne Tracking-Cookies, ohne Kennung im Browser, ohne Drittanbieter.

- **Besucher** erkennt es an einem Hash aus IP-Adresse und User-Agent mit einem geheimen Schlüssel. Jeder Tag (in `TIMEZONE`) hat einen eigenen Schlüssel, abgeleitet aus `STATS_SECRET`: Ohne dieses Geheimnis lassen sich Hashes verschiedener Tage nicht verbinden. Von einer IPv6-Adresse zählt nur das Netz (/64), weil Geräte den Rest etwa täglich ändern. Mehrere gleiche Geräte an einem Anschluss sind deshalb ein Besucher.
- **Neu oder wiederkehrend:** `returning` sind Besucher, die in den letzten 7 Tagen (heute mitgezählt) schon an einem früheren Tag da waren, alle anderen sind `new`. Der Wochentag spielt keine Rolle: Wer am Sonntag und am Montag kommt, ist am Montag wiederkehrend. Wer zuletzt vor 7 oder mehr Tagen da war, gilt wieder als neu. Für `unique_7d` (verschiedene Besucher der letzten 7 Tage) zählt jeder nur einmal.
- **`STATS_SECRET`** in `.env` setzen (`openssl rand -hex 32`). Ohne `STATS_SECRET` gilt ein zufälliges Geheimnis bis zum Neustart, danach zählt jeder Besucher noch einmal als neu. Beim Start steht dann eine Warnung im Log.
- **Gespeichert** werden in einer SQLite-Datei (`STATS_DB_PATH`, Standard `./data/stats.sqlite`) Tageszahlen: Besucher (neu und wiederkehrend), Seitenaufrufe, Domain der verweisenden Seite und Höchstwert gleichzeitiger Live-Zuschauer (offene SSE-Verbindungen). Dazu kommt ein Hash je Besucher vom Tag des letzten Besuchs, der nach 7 Tagen automatisch gelöscht wird. IP-Adresse, User-Agent und Schlüssel werden nie gespeichert, und keine Ausgabe zeigt einen Hash.
- **Eigene Besuche** zählen nicht, auch nicht als Live-Zuschauer:
  - Auf jedem eigenen Gerät und in jedem Browser einmal `https://lastgoals24.com/?intern` aufrufen (geht mit jeder Seite). Das setzt das Cookie `lg24_intern` und leitet auf dieselbe Adresse ohne den Zusatz weiter: Ist `?intern` aus der Adresszeile verschwunden, ist das Gerät markiert. Das Cookie hält 400 Tage ab dem letzten Besuch. `?intern=off` hebt es auf.
  - `STATS_EXCLUDE_IPS` nimmt ganze Anschlüsse aus, z. B. `203.0.113.7,2001:db8:1:2::/64`. Das hilft auch bei der Live-Seite in der App, wo sich `?intern` nicht aufrufen lässt. Die Adressen werden nur im Arbeitsspeicher verglichen.
  - **Bekannte Lücke:** Besuche aus der eigenen App außerhalb der ausgenommenen Netze (z. B. über Mobilfunk) zählen noch mit. Das ist eine offene Folgeaufgabe, denn die App ist noch nicht veröffentlicht.
- **Gezählt** wird jeder Aufruf einer Startseite (`/`, `/en/`, …) und jeder gefundenen Spielseite (`/spiel/…`, `/en/match/…`, …). `GET /api/matches` zählt nur, wenn der Besucher an diesem Tag noch unbekannt ist (separat gehostetes Frontend, über Nacht offener Tab). Offensichtliche Bots und automatische Abrufe wie Link-Vorschauen (User-Agent leer, mit `bot`, `crawler`, `spider`, `preview`, `externalhit`, `headless`, `curl`, `wget`, `python`, `go-http-client`, `okhttp` oder `zgrab`, oder beginnend mit `WhatsApp/`) zählen nicht.
- **Hinter einem Proxy** kommt die Besucher-IP aus `CF-Connecting-IP`, sonst aus `X-Forwarded-For`.

Abruf der letzten 30 Tage, der Besucher der letzten 7 Tage und der aktuellen Live-Zuschauer (`STATS_TOKEN` in `.env` setzen, z. B. mit `openssl rand -hex 32` erzeugt; ohne oder mit falschem Token kommt 404):

```bash
curl -H "Authorization: Bearer $STATS_TOKEN" http://localhost:8000/api/stats
```

```json
{
  "live_viewers": 3,
  "unique_7d": 180,
  "days": [
    {
      "day": "2026-12-25", "visitors": 42, "new": 30, "returning": 12,
      "page_views": 97, "live_peak": 9, "referrers": {"direkt": 35, "google.com": 7}
    }
  ]
}
```

`visitors` ist die Summe aus `new` und `returning`. Beide sind `null` an Tagen, die vor Einführung dieser Aufteilung gezählt wurden; eigene Besuche sind in diesen alten Zahlen noch enthalten. `unique_7d` beginnt mit der Einführung bei null und ist nach 7 Tagen vollständig.

`referrers` zählt Besucher, nicht Aufrufe. Maßgeblich ist der erste Besuch des Tages. Bei separat gehostetem Frontend sieht das Backend die Herkunft nicht, dort steht für die Startseite immer `direkt`, und ihre Aufrufe zählen nur einmal pro Besucher und Tag. `?intern` wirkt dort nur auf den Spielseiten, für die Startseite bleibt `STATS_EXCLUDE_IPS`. Spielseiten kommen vom Backend und zählen normal.

## Ordnerstruktur

```text
lastgoals24/
├── backend/
│   ├── __main__.py        # Start: python -m backend
│   ├── main.py            # FastAPI-App: REST, SSE, statische Dateien, Sicherheits-Header
│   ├── config.py          # Einstellungen aus Umgebungsvariablen / .env
│   ├── languages.py       # Sprachen: liest frontend/i18n, Adressen, Datum, Namen von Ligen und Ländern
│   ├── leagues.py         # Top-Ligen, dynamische Ligen (LeagueRegistry), Farben, Reihenfolge
│   ├── models.py          # Datenmodelle (Match, MatchEvent, ChangeBatch, Layout)
│   ├── match_facts.py     # Tore, Karten, Statistik und Spieler eines beendeten Spiels, geprüft
│   ├── diff_engine.py     # reine Funktion: alter vs. neuer Stand -> Ereignisse
│   ├── teaser.py          # reine Funktion: neue Tore zurückhalten, vorher „Großchance“
│   ├── tv_rights.py       # TV-Sender je Liga und Land, Land des Besuchers
│   ├── data/              # Übertragungsrechte der Saison (JSON)
│   ├── days.py            # Spiele anderer Tage für die Datumsleiste, mit Cache
│   ├── ordering.py        # reine Funktion: Sortierung, Abschnitte, Liga-Blöcke
│   ├── static_files.py    # Frontend ausliefern, JS/CSS mit Versions-Query (?v=<hash>)
│   ├── stats.py           # Besucherzählung (neu/wiederkehrend), Tageszahlen in SQLite
│   ├── store.py           # In-Memory-Zustand, Versionen, letzte Tore und rote Karten, Abpfiff-Zeiten
│   ├── broadcaster.py     # SSE-Verteilung mit Nachlieferung
│   ├── poller.py          # Abfrage-Schleife
│   ├── schedule.py        # Tag-/Nacht-Intervall
│   ├── security.py        # Content-Security-Policy
│   ├── pages/             # Spielseiten für Google und Startseiten
│   │   ├── routes.py      # Endpunkte
│   │   ├── service.py     # füllt das Archiv: Live-Daten, Vorschau, Nachträge, Berichte
│   │   ├── archive.py     # SQLite
│   │   ├── lifecycle.py   # reine Funktionen: was Google sehen darf, wann nachgefragt wird
│   │   ├── slugs.py       # Adresse aus Teamnamen und Datum
│   │   ├── texts.py       # Texte der Spielseiten aus den Sprachdateien zusammensetzen
│   │   ├── links.py       # hreflang-Links und Sprachauswahl
│   │   ├── start.py       # Startseite je Sprache aus frontend/index.html
│   │   ├── render.py, templates/    # HTML (Jinja2)
│   │   ├── sitemap.py     # Sitemaps und robots.txt
│   │   └── report.py, report_facts.py   # Claude: Spielbericht je Sprache, Fakten und Prüfung
│   ├── accounts/          # API für die App, nur mit ENABLE_ACCOUNTS geladen
│   │   ├── routes.py      # Endpunkte, verbindet die Teile
│   │   ├── database.py    # SQLite
│   │   ├── auth.py        # Anmelde-Links, Sitzungen, Limits
│   │   ├── mail.py        # Versand per SMTP
│   │   ├── app_links.py   # Anmelde-Link, der die App öffnet, und Hinweisseite
│   │   ├── bookmakers.py  # einheitliche Namen der Wettanbieter
│   │   ├── slips.py       # Scheine und Monatssumme
│   │   ├── evaluate.py    # reine Funktionen: Status von Tipp und Schein
│   │   ├── recognition.py # lässt Claude den Text besonderer Wetten einmal lesen
│   │   ├── rules.py       # Regel einer besonderen Wette und ihre Prüfung
│   │   ├── settle.py      # reine Funktionen: besondere Wetten nach ihrer Regel auswerten
│   │   ├── matching.py    # reine Funktionen: Tipp -> Spiel über Teamnamen, Name -> Spieler
│   │   ├── fixtures.py    # Spiele anderer Tage, Ergebnisse nachhalten, Spieldaten laden
│   │   ├── images.py      # Fotos verkleinern, Metadaten entfernen
│   │   ├── page_text.py   # Kundendaten aus dem Seitentext filtern
│   │   └── ai.py          # Claude: Schein lesen (Foto, Seitentext), Wette in Regel übersetzen, Assistent mit Werkzeugen
│   └── providers/
│       ├── base.py        # Provider-Schnittstelle
│       ├── mock.py        # Mock-Daten-Generator
│       ├── mock_data.py   # simulierte Nicht-Top-Ligen, Teams je Liga, erfundene Torschützen
│       └── api_football.py
├── app/                   # App für iPhone und Android (Flutter), siehe app/README.md
├── frontend/              # statische Dateien, kein Build-Schritt
│   ├── index.html         # deutsche Startseite, Vorlage für die anderen Sprachen
│   ├── i18n/              # alle Texte, eine Datei je Sprache
│   ├── css/theme.css      # alle Farben, Schriften, Radien, Schatten (Design-Tokens)
│   ├── fonts/             # Inter, selbst gehostet (OFL)
│   ├── css/style.css      # Layout
│   ├── css/match.css      # Layout der Spielseiten
│   └── js/                # app.js (Seite), sync.js (Verbindung), state.js, view.js (Tag und Tab in der Adresse), rows.js (Spielzeile), dom.js, codes.js, names.js (kurze Teamnamen), format.js, sound.js, icons.js, tv.js (TV-Sender), match.js (Spielseite), i18n.js (Texte), language.js (Sprachauswahl und Hinweis)
├── tests/                 # pytest (+ tests/js für node --test)
├── Dockerfile
├── .env.example
└── pyproject.toml
```

## Tests und Code-Qualität

```bash
uv run pytest                      # Backend: Diff-Engine, Sortierung, Store, Mock, API, SSE
node --test tests/js/*.test.mjs    # Frontend: Logik, Patchen der Liste, Resync und Bedienung
                                   # (layout.test.mjs misst in Headless-Chrome; ohne Chrome übersprungen, Pfad: CHROME_PATH)
uv run ruff check . && uv run ruff format --check .
uv run mypy
```

## Docker

```bash
docker build -t lastgoals24 .
docker run --rm -p 8000:8000 lastgoals24                                 # Mock-Modus
docker run --rm -p 8000:8000 -e API_FOOTBALL_KEY=dein-key lastgoals24     # echte Daten
```

Damit die Spielseiten und Besucherzahlen ein neues Image oder einen neuen Container überleben, `/app/data` als Volume einbinden (`-v lastgoals24-data:/app/data`) und für den Abruf `-e STATS_TOKEN=...` setzen, dazu `-e STATS_SECRET=...`, damit Besucher nach einem Neustart wiedererkannt werden.

Der Spielstand liegt im Arbeitsspeicher, deshalb läuft genau ein Prozess. Für mehrere Instanzen müsste der `MatchStore` z. B. auf Redis umziehen. Hinter einem Reverse-Proxy (z. B. nginx) darf die SSE-Antwort nicht gepuffert werden. Der Server setzt dafür `X-Accel-Buffering: no`.

## Design anpassen

Alle Farben, Schriften, Schriftgrößen, Radien und Schatten stehen als CSS-Variablen in `frontend/css/theme.css`, auch die Werte für den Dark-Mode. Für eine andere Optik reicht eine angepasste Kopie dieser Datei, Layout und JavaScript bleiben gleich. Die Liga-Farben (Top-Ligen und die Palette für alle anderen) kommen aus `backend/leagues.py`.

Die Schrift ist Inter (SIL Open Font License, siehe `frontend/fonts/Inter-OFL.txt`). Die Dateien stammen von Google Fonts, werden aber vom eigenen Server ausgeliefert. So geht beim Seitenaufruf keine Anfrage an Google, und es fließen keine Daten an Dritte. Ist die Schrift nicht verfügbar, greift `system-ui`.

## Deployment

**Backend (z. B. Hetzner-Server mit Docker):**

```bash
docker build -t lastgoals24 .
docker run -d --name lastgoals24 --restart unless-stopped -p 127.0.0.1:8000:8000 \
  -v lastgoals24-data:/app/data -e STATS_TOKEN=dein-token -e STATS_SECRET=dein-geheimnis \
  -e API_FOOTBALL_KEY=dein-key lastgoals24
```

Mit eingeschalteter App-API die Einstellungen aus einer Datei lesen und die Datenbank in ein Volume legen:

```bash
docker run -d --name lastgoals24 --restart unless-stopped -p 127.0.0.1:8000:8000 \
  --env-file .env -v lastgoals24-data:/app/data lastgoals24
```

Davor sitzt ein Reverse-Proxy mit HTTPS, z. B. Caddy. Das Backend liefert hier die ganze Seite aus, also auch den Anmelde-Link der App und die Zuordnungsdateien:

```text
lastgoals24.com {
    reverse_proxy 127.0.0.1:8000 {
        flush_interval -1   # SSE sofort durchreichen, nicht puffern
    }
}
```

Bei nginx gilt dasselbe: `proxy_buffering off;` für `/api/stream` (der Server setzt zusätzlich `X-Accel-Buffering: no`).

**Frontend separat (z. B. Cloudflare Pages):** Der Ordner `frontend/` ist eine fertige statische Seite ohne Build-Schritt. Das Backend läuft dann unter einer eigenen Adresse, im Caddy-Beispiel steht `api.lastgoals24.com` statt `lastgoals24.com`.

1. In `frontend/index.html` die Backend-Adresse eintragen: `<meta name="lg24-api-base" content="https://api.lastgoals24.com">`.
2. Im Backend `CORS_ORIGINS` auf die Frontend-Domain setzen (z. B. `https://lastgoals24.com,https://www.lastgoals24.com`).
3. Beim statischen Hosting eine Content-Security-Policy setzen, die das Backend, die Wappen und die Liga-Logos erlaubt, z. B. `connect-src 'self' https://api.lastgoals24.com; img-src 'self' data: https://media.api-sports.io`.
4. Nur mit `ENABLE_ACCOUNTS=true`: Auf der Frontend-Domain (dem Host aus `PUBLIC_BASE_URL`) `/app/login`, `/.well-known/apple-app-site-association` und `/.well-known/assetlinks.json` per Proxy an das Backend geben, nicht per Weiterleitung. Das statische Hosting allein antwortet dort mit 404, und die Anmeldung in der App geht nicht. Kann das Hosting das nicht, das Backend die ganze Seite ausliefern lassen.
5. Für die Spielseiten auf der Frontend-Domain `/spiel/*`, die Ordner der anderen Sprachen (`/en/*`, `/tr/*`, `/es/*`, `/it/*`, `/fr/*`, `/pt/*`), `/sitemap*.xml` und `/robots.txt` per Proxy an das Backend geben, dazu `/api/stream`, damit laufende Spiele sich aktualisieren. Sonst findet Google sie nicht. Die statische Startseite ist nur deutsch und ohne Sprachauswahl; soll sie beides haben, auch `/` an das Backend geben.

Die Versions-Query an JS und CSS (`?v=<hash>`, damit Browser nach einem Deploy keine alten und neuen Module mischen) ergänzt das Backend beim Ausliefern. Bei separatem Hosting fehlt sie; dort müssen JS und CSS mit `Cache-Control: no-cache` ausgeliefert werden.

Ohne diese Schritte (leeres `lg24-api-base`) liefert das Backend das Frontend selbst aus, dann ist keine CORS-Einstellung nötig.

## Noch nicht enthalten

Werbung, das eigentliche Hosting und kostenpflichtiger API-Zugang.
