# iOS-Kurzbefehl „In die Tasche“

iOS kennt keinen Web Share Target. Dieser Kurzbefehl schließt die Lücke: Er erscheint im
Teilen-Menü jeder App und speichert Text, Links, Safari-Seiten, Fotos und Dateien in Bag
of Holding. Ohne Eingabe (aus der Kurzbefehle-App, dem Home-Bildschirm, der Aktionstaste
oder per Siri) fragt er: Zwischenablage, Diktat oder Tippen. Vision C-08, Issue #35.

Der Kurzbefehl spricht nur die öffentliche Erfassungs-API an (`POST /api/v1/capture/text`,
`/url`, `/file`). Er braucht keine Erweiterung des Servers.
`tests/test_ios_shortcut.py` sendet genau die Anfragen, die diese Anleitung baut, und hält
den Vertrag damit fest.

> **Stand:** Die Anleitung ist gegen die API getestet, aber noch nicht auf einem iPhone
> durchgeklickt. Aktionsnamen gelten für iOS 17/18 auf Deutsch und können je nach Version
> leicht abweichen. Eine fertige, importierbare `.shortcut`-Datei folgt, sobald der Ablauf
> auf einem Gerät bestätigt ist (siehe `TODO.md`).

## 1. Token anlegen

In der Web-App mit Passwort anmelden, **Token** öffnen, Name „iPhone“, **Nur einstecken
(empfohlen)** wählen und optional ein Ablaufdatum setzen. Den angezeigten Wert sofort
kopieren; er erscheint nur einmal. Auf dem Server geht das auch so:

```sh
docker compose --env-file .env -f deploy/compose/compose.yaml run --rm bag-api \
  bag token create --name iphone --scope capture --expires-days 365
```

Ein Token „Nur einstecken“ kann speichern, aber nichts lesen, ändern oder löschen
(ADR-0034). Geht das iPhone verloren, widerrufst du ihn auf der Token-Seite. Die Tasche
selbst bleibt dabei geschützt.

## 2. Kurzbefehl bauen

Kurzbefehle-App → **+** → Name **In die Tasche**. Aktionen in dieser Reihenfolge
hinzufügen (die Suche oben findet sie beim Namen):

1. **Text** – Inhalt: deine Server-Adresse ohne Schrägstrich am Ende, z. B.
   `https://tasche.example.org`. Danach **Variable festlegen** → `Server`.
2. **Text** – Inhalt: `Bearer ` (mit Leerzeichen) und direkt dahinter den Token.
   Danach **Variable festlegen** → `Anmeldung`.
3. **Schlüssel für Wiederholungen.** Dieser Schlüssel macht einen zweiten Versuch harmlos:
   Der Server speichert dieselbe Anfrage nur einmal. Kurzbefehle kann keine UUID erzeugen.
   Baue sie deshalb aus Zufallszahlen. Füge sechsmal **Zufallszahl** hinzu, mit den
   Bereichen 10000000–99999999, 1000–9999, 100–999, 100–999, 100000–999999 und
   100000–999999. Danach **Text** mit dem Inhalt `Z1-Z2-4Z3-8Z4-Z5Z6` (die sechs Zahlen
   als Variablen einsetzen, die Bindestriche und die `4` und `8` wörtlich), dann
   **Variable festlegen** → `Schlüssel`.
   Ergebnis: z. B. `48213377-5121-4734-8250-318842116043`.
4. In den Details des Kurzbefehls (ⓘ unten): **Im Share-Sheet anzeigen** einschalten.
   Ganz oben erscheint die Aktion **Kurzbefehleingabe empfangen**. Dort auswählen:
   Text, URLs, Safari-Webseiten, Bilder, Dateien, PDFs.
   **Wenn keine Eingabe vorhanden ist:** *Weiter*.
5. **Wenn** `Kurzbefehleingabe` **hat keinen Wert**:
   - **Aus Menü auswählen** mit drei Punkten:
     - **Zwischenablage**: **Zwischenablage abrufen**.
     - **Diktieren**: **Text diktieren**.
     - **Tippen**: **Nach Eingabe fragen** (Text, „Was soll in die Tasche?“).
   - **Variable festlegen** → `Eingabe`. Diese Aktion kommt *nach* „Ende Menü“, so dass
     sie das Ergebnis des gewählten Punkts übernimmt.
   - **Sonst**: `Kurzbefehleingabe` → **Variable festlegen** → `Eingabe`.
   - **Ende Wenn**.
6. **Typ abrufen** von `Eingabe`. Mit **Ergebnis anzeigen** kannst du beim ersten Test
   sehen, wie iOS den Typ nennt; danach entfernen.
7. **Wenn** `Typ` **ist** `URL` (oder **Safari-Webseite**, als zweites „Wenn“ im Sonst-Zweig):
   - **URLs aus Eingabe abrufen** (aus `Eingabe`).
   - **Inhalte von URL abrufen**: URL `Server/api/v1/capture/url`, wobei `Server` die
     Variable ist. **Methode** POST. **Header:** `Authorization` = `Anmeldung`,
     `Idempotency-Key` = `Schlüssel`. **Haupttext anfordern:** JSON mit
     `url` (Text) = `URLs` und `source` (Text) = `ios-shortcut`.
8. **Sonst, wenn** `Typ` **ist** `Text`: wie oben, aber URL `Server/api/v1/capture/text`
   und JSON mit `content` (Text) = `Eingabe` und `source` (Text) = `ios-shortcut`.
9. **Sonst** (Foto, PDF, Datei):
   - Nur für Fotos: **Bild konvertieren** in JPEG. iPhone-Fotos sind oft HEIC, und daraus
     erzeugt der Server keine Vorschau. Für PDFs und andere Dateien weglassen.
   - **Inhalte von URL abrufen**: URL `Server/api/v1/capture/file`, Methode POST, dieselben
     zwei Header. **Haupttext anfordern:** Formular mit zwei Feldern. `file` hat den Typ
     **Datei** und den Wert der Eingabe (bzw. des konvertierten Bilds). `metadata` hat den
     Typ **Text** und den Wert `{"source":"ios-shortcut"}`.
10. **Ende Wenn**. Danach **Wörterbuchwert abrufen**: Schlüssel `id` aus dem Ergebnis von
    **Inhalte von URL abrufen**.
11. **Wenn** `Wörterbuchwert` **hat einen Wert** → **Mitteilung anzeigen** „Eingesteckt ✓“.
    **Sonst** → **Ergebnis anzeigen** mit dem Ergebnis von **Inhalte von URL abrufen**.
    Die Antwort des Servers nennt dann den Grund, z. B. `This token lacks the capture
    scope` oder `Upload too large`.

Optional: Willst du eine Notiz mitgeben, setze vor die Anfrage **Nach Eingabe fragen**
(„Notiz?“, Standardantwort leer). Im JSON von Text und URL kommt dann ein weiteres Feld
`user_note` dazu. Bei Dateien wird `metadata` zu
`{"source":"ios-shortcut","user_note":"…"}`.

## 3. Erster Test

1. In Safari eine Seite öffnen → Teilen → **In die Tasche**. Beim ersten Mal fragt iOS,
   ob der Kurzbefehl deinen Server erreichen darf: **Immer erlauben**.
2. In Notizen einen Satz markieren → Teilen → **In die Tasche**.
3. In Fotos ein Bild teilen.
4. Kurzbefehl ohne Eingabe starten und **Diktieren** wählen.

Alle vier Einträge erscheinen im Verlauf der Web-App mit der Quelle `ios-shortcut`.

## Fehler und Wiederholung

- **Keine Verbindung:** Kurzbefehle bricht mit einer Fehlermeldung ab. Es wurde nichts
  gespeichert, also den Kurzbefehl einfach noch einmal ausführen.
- **Antwort 503** („retry with the same capture ID“): Die Datenbank war kurz weg. Willst du
  das automatisch abfangen, lege Schritt 7–9 in **Wiederholen** (3-mal) mit **Warten**
  (2 Sekunden), solange `id` keinen Wert hat. Weil `Schlüssel` vor der Schleife entsteht,
  speichert der Server dabei nichts doppelt (`tests/test_ios_shortcut.py`).
- **Antwort 401:** Der Token ist falsch, widerrufen oder abgelaufen.
- **Antwort 403:** Dem Token fehlt das Recht `capture`.
- Startest du den Kurzbefehl nach einem Abbruch neu, entsteht ein neuer Schlüssel. Kam der
  erste Versuch doch an, liegt der Text dann zweimal in der Tasche; der Server verknüpft
  gleiche Texte als Duplikat (`duplicate_of`).

## Sicherheit

- Der Token steht im Klartext im Kurzbefehl. Teile den Kurzbefehl deshalb **nie** mit Token.
  Willst du ihn weitergeben, richte für die Aktionen aus Schritt 1 und 2 unter ⓘ →
  **Importfragen** je eine Frage ein. Dann ersetzt iOS beim Teilen die Werte durch Fragen.
- Nutze nur einen Token „Nur einstecken“. Ein gestohlener Token kann dann höchstens den
  Eingang füllen; widerrufen geht in der Web-App mit einem Klick.
- Der Server sollte nur über HTTPS erreichbar sein (siehe README, Abschnitt Deployment).
