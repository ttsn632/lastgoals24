# Lastgoals24 für iPhone und Android

Flutter-App (`com.lastgoals24.app`) mit drei Tabs:

- **Live:** die Livescore-Seite lastgoals24.com mit Tor-Sound und Hinweis ohne Netz.
- **Meine Scheine:** eigene Wettscheine mit Anbieter, Herkunft, Filtern und Summen. Jeder Schein lässt sich als Tabelle, als Papier-Bon oder als Originalschein ansehen, also als das Bild, aus dem er gelesen wurde. Auf dem Papier setzt die App die Haken selbst, mit dem Stift kann man dazu kritzeln.
- **Assistent:** Fragen zu den eigenen Scheinen. Er meldet sich von selbst, wenn auf einem Schein nur noch ein Spiel offen ist.

Ein Schein kommt per Scan, als Bild oder PDF oder von Hand in die App. Den Import aus dem Wettkonto bietet sie nur an, wenn der Server ihn unterstützt (siehe „Server“). Jeden Schein prüft der Nutzer vor dem Speichern. Die App ist ein Tracker: Man kann darin nicht wetten, und sie enthält weder Wettangebote noch Werbung. Quoten zeigt sie nur von den eigenen Scheinen.

## Starten

Nötig sind Flutter 3.41 oder neuer, für Android das Android-SDK mit JDK 17, für iOS ein Mac mit Xcode und CocoaPods.

```bash
cd app
flutter pub get
flutter run
```

Die App spricht mit `https://lastgoals24.com`. Für einen eigenen Server im Projektordner starten und die Adresse mitgeben:

```bash
ENABLE_ACCOUNTS=true ENABLE_DEV_ENDPOINTS=true uv run python -m backend --host 0.0.0.0
```

```bash
cd app
flutter run --dart-define=LG24_BASE_URL=http://10.0.2.2:8000    # Android-Emulator
flutter run --dart-define=LG24_BASE_URL=http://localhost:8000   # iOS-Simulator
```

Unverschlüsseltes HTTP erlaubt Android nur in Debug-Builds. Ohne `SMTP_HOST` steht der Anmelde-Link im Server-Log. Man kann ihn in der App unter „Anmelden“ einfügen.

| `--dart-define` | Bedeutung |
|---|---|
| `LG24_BASE_URL` | Webseite und API, Standard `https://lastgoals24.com` |
| `FIREBASE_PROJECT_ID`, `FIREBASE_SENDER_ID` | Firebase-Projekt für Push. Fehlt einer der Werte, bleibt Push aus. |
| `FIREBASE_API_KEY_IOS`, `FIREBASE_APP_ID_IOS` | iOS-App im Firebase-Projekt |
| `FIREBASE_API_KEY_ANDROID`, `FIREBASE_APP_ID_ANDROID` | Android-App im Firebase-Projekt |

## Tests

```bash
cd app
dart format --set-exit-if-changed lib test
flutter analyze
flutter test
```

## Aufbau

```
lib/
├── main.dart, app.dart   Start, 18+-Frage, Tabs, Deep Link
├── config.dart           Einstellungen aus --dart-define
├── data/                 API, Konto und Scheine, Zeichnungen, Originalscheine, Push, Bilder
├── logic/                reine Funktionen: Formate, Anbieter, Text einer Anbieter-Seite, Anmelde-Link
├── screens/              Seiten
└── widgets/              Karten, Papier-Bon, Stift, Originalschein
assets/js/                Skripte für die eingebauten Webseiten
store/                    Texte und Icon für App Store und Play Store
```

## Server

Die App nutzt die API unter `/api/app`, die es nur mit `ENABLE_ACCOUNTS=true` gibt. Ohne sie läuft der Tab „Live“, die anderen beiden sagen, dass Konten noch nicht eingeschaltet sind.

Der Import aus dem Wettkonto nutzt `POST /api/app/slips/scan-text`:

- **Anfrage:** `{"text": "…"}`, der sichtbare Text der Seite, 1 bis 20.000 Zeichen, mit `Authorization: Bearer <session>`.
- **Antwort:** derselbe Entwurf wie bei `POST /api/app/slips/scan`. Gespeichert wird nichts. Ein Aufruf zählt als ein gelesener Schein im Tageslimit.
- **Fehler:** 422 ohne erkennbaren Schein, 429 am Tageslimit, 502, wenn der KI-Dienst nicht antwortet, 503, wenn der Server keinen KI-Dienst hat oder das Auslesen abgeschaltet ist, jeweils mit deutschem `detail`.

„Aus Wettkonto importieren“ erscheint nur, wenn der Server Scheine auslesen kann. Meldet `GET /api/app/account` `scan.available: false`, bleibt der Import ausgeblendet und die App fragt nicht weiter. Sonst fragt sie den Endpunkt nach Anmeldung und Start einmal mit leerem Text (`{"text": ""}`). Der Server lehnt das mit 422 ab, ohne es im Tageslimit zu zählen.

| Antwort | Bedeutung |
|---|---|
| 422 | Import vorhanden, die App zeigt ihn an |
| 404 oder 405 | ein älterer Server ohne diesen Endpunkt, der Import bleibt ausgeblendet. 405 kommt, weil der Pfad dort als `/slips/{slip_id}` gilt. |
| 503 | kein KI-Dienst (`ANTHROPIC_API_KEY` fehlt) oder Auslesen abgeschaltet (`SCAN_DAILY_LIMIT` ist 0), der Import bleibt ausgeblendet. Die App fragt später wieder, solange `scan.available` gilt. |
| 401 | Anmeldung abgelaufen, zurück zum Login |
| alles andere, auch ohne Netz | unklar, der Import bleibt ausgeblendet. Die App fragt beim nächsten Verbinden oder Aktualisieren wieder. |

Scan, Foto, Datei und Eintragen von Hand hängen davon nicht ab.

### Was nur auf dem Handy liegt

- **Zeichnungen** auf dem Papier-Bon, eine Datei je Schein. Der Server hat dafür keinen Endpunkt. Auf einem zweiten Handy fehlen sie deshalb, und beim Löschen der App gehen sie verloren.
- **Originalscheine:** das Foto, der Screenshot oder die PDF-Seite, aus der ein Schein gelesen wurde, ein Ordner je Konto mit einer Datei je Schein (`lib/data/originals.dart`). Der Ordner heißt nach einem Hash der E-Mail-Adresse. Der Server bekommt das Bild nur zum Auslesen und speichert es nicht. Es wird mit dem Schein oder dem Konto gelöscht. Wurde der Schein auf einem anderen Handy gelöscht, verschwindet es hier beim nächsten Laden der Scheine. Nach dem Abmelden oder einer abgelaufenen Anmeldung bleibt es erhalten. Auf einem zweiten Handy, bei Scheinen ohne Bild (von Hand, aus dem Wettkonto) und bei Scheinen aus älteren App-Versionen steht dort „Kein Originalschein gespeichert“.
- **Anmeldungen bei Wettanbietern** im eingebauten Browser. „Bei Wettanbietern abmelden“ in den Einstellungen löscht alle Webdaten der App: Cookies, localStorage und übrigen Speicher der Webseiten sowie den Cache. Die Live-Seite nutzt denselben Speicher. Ihre Einstellungen wie der Tor-Sound werden deshalb zurückgesetzt, und sie lädt danach neu.

## Import aus dem Wettkonto

Der Nutzer meldet sich im eingebauten Browser selbst beim Anbieter an und öffnet seinen Schein. Solange die Seite offen ist, liest `assets/js/read_page.js` ihren sichtbaren Text regelmäßig auf dem Handy und prüft, ob ein Schein zu sehen ist. Erst der Knopf „Diesen Schein importieren“ schickt Text an den Server.

- Gelesen wird nur sichtbarer Text, auch aus Shadow-DOM und eingebetteten Seiten derselben Adresse. Eingebettete Seiten fremder Adressen gibt der Browser nicht frei. Dort hilft ein Screenshot.
- Eingabefelder, Cookies und Passwörter liest das Skript nie. Ist ein Passwortfeld zu sehen, liest es gar nichts.
- Zeilen mit Kundennummer, Kontostand, Namen- und Adress-Feldern oder nur Postleitzahl und Ort (auch mit Land) sowie E-Mail-Adressen und IBANs entfernt die App vor dem Senden (`lib/logic/slip_text.dart`).
- Tipico, bwin und Oddset öffnen direkt „Meine Wetten“. bet365, Interwetten und Betano öffnen die Startseite, weil es dort keine bestätigte Adresse für diese Seite gibt. Eine selbst eingegebene Adresse öffnet sich so, wie sie eingegeben wurde. Die Adressen stehen in `lib/logic/bookmakers.dart` und sollten vor jedem Release mit einem echten Konto geprüft werden.

## Anmelde-Link

`https://lastgoals24.com/app/login?token=…` öffnet die App. Dafür liefert der Server die Zuordnungsdateien unter `/.well-known/`, sobald zwei Werte gesetzt sind:

- `APP_APPLE_TEAM_ID`: Team-ID aus dem Apple-Entwicklerkonto.
- `APP_ANDROID_CERT_SHA256`: SHA-256 des Zertifikats, mit dem die App signiert ist. Beim Play Store steht er in der Play Console unter „App-Signatur“.

Bis dahin öffnet der Link die Hinweisseite mit einem Code, den man in der App einfügt.

## Android bauen

```bash
cd app
flutter build apk --release         # zum Testen auf dem Handy
flutter build appbundle --release   # für den Play Store
```

Ohne `android/key.properties` ist der Build mit dem Debug-Schlüssel signiert. Der Play Store lehnt ihn dann ab. Für den Store einen Upload-Schlüssel anlegen und die Datei schreiben (beides nie committen):

```properties
storeFile=/pfad/zu/upload.jks
storePassword=…
keyAlias=upload
keyPassword=…
```

## iPhone und TestFlight

Auf einem Mac mit Xcode und CocoaPods:

1. Im [Apple-Entwicklerkonto](https://developer.apple.com/account) die App-ID `com.lastgoals24.app` mit „Associated Domains“ und „Push Notifications“ anlegen.
2. In [App Store Connect](https://appstoreconnect.apple.com) eine neue App mit dieser ID anlegen. Texte dafür stehen in `store/`.
3. Ohne Signatur prüfen, ob der Build läuft:
   ```bash
   cd app
   flutter build ios --no-codesign
   ```
4. `ios/Runner.xcworkspace` in Xcode öffnen und unter „Signing & Capabilities“ das Team wählen.
5. In `pubspec.yaml` die Build-Nummer hinter dem `+` erhöhen, dann bauen:
   ```bash
   flutter build ipa
   ```
6. Die Datei aus `build/ios/ipa/` mit der App „Transporter“ hochladen.
7. In App Store Connect unter „TestFlight“ Tester einladen. Externe Tester brauchen eine kurze Prüfung durch Apple. Dafür ein Testkonto angeben, weil die Anmeldung per E-Mail läuft.

## Push

Push ist nur vorbereitet: Erlaubnis holen, Gerät bei Firebase anmelden, Auswahl merken. Das Senden vom Server gibt es noch nicht. Bis dahin führt in der App kein Weg zur Seite „Benachrichtigungen“. Zum Einschalten:

1. Firebase-Projekt mit einer iOS- und einer Android-App (`com.lastgoals24.app`) anlegen und den APNs-Schlüssel hochladen.
2. Die sechs Werte aus der Tabelle oben beim Bauen mitgeben.
3. Auf dem Server einen Endpunkt für `Push.deviceId` und `Push.wanted` (`lib/data/push.dart`) und das Senden ergänzen.
4. `NotificationsScreen` in den Einstellungen (`lib/screens/settings.dart`) wieder verlinken.
