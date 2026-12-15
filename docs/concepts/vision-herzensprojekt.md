# Bag of Holding — Vision eines Herzensprojekts

> Stand: 2026-12-15. Ein Ideen- und Wunschkatalog, geschrieben aus der Haltung „diese App ist
> mein Lebenswerk“. **Kein Arbeitsauftrag:** Die verbindliche Reihenfolge steht in
> [`TODO.md`](../../TODO.md) und [Spec §17–18](../spec.md#17-mvp-scope-and-release-gates).
> Alles hier, was KI (Phase 6), die Linux-GUI oder die „Later“-Punkte berührt, braucht laut
> [`AGENTS.md`](../../AGENTS.md) eine eigene Freigabe; Schema- und Sicherheitsentscheidungen
> brauchen vorher ein ADR.

---

## 0. Warum ich dieser Tasche mein Leben widmen würde

Jeder Mensch verliert jeden Tag Gedanken, Links, Fotos von Whiteboards, PDFs von Behörden,
den einen Code-Schnipsel, das Rezept vom Kollegen. Nicht, weil er sie nicht gespeichert hat,
sondern weil er sie an *zwanzig* Orten gespeichert hat: Lesezeichen, Downloads-Ordner, Chats
mit sich selbst, Screenshots, Notiz-Apps, E-Mail-Entwürfe. Bag of Holding hat eine einzige,
radikale Antwort darauf: **Alles kommt in eine Tasche, ohne Nachdenken, und kommt wieder heraus,
wenn man es braucht.**

Drei Dinge machen das Projekt besonders, und die würde ich nie aufgeben:

1. **Erfassen ist heilig.** Kein Formular, keine Ordnerwahl, kein „Typ auswählen“. Wer nachdenken
   muss, bevor er speichert, speichert nicht.
2. **Das Original ist heilig.** Alles Abgeleitete (Text, Vorschau, Titel, irgendwann KI) ist
   Beiwerk mit Herkunftsangabe. Nichts überschreibt, was der Mensch selbst eingegeben hat.
3. **Die Tasche gehört dir.** Selbst gehostet, exportierbar, ohne Pflicht-Cloud, ohne
   Lock-in. Die Daten überleben die App.

Daraus folgt meine Leitfrage für jedes Feature: *Macht es das Hineinlegen schneller, das
Bewahren sicherer oder das Wiederfinden wahrscheinlicher, ohne eines der drei Versprechen zu
brechen?* Wenn nicht, wird es nicht gebaut.

### Der Nordstern

> „Ich habe nie wieder das Gefühl, etwas verloren zu haben, und ich habe nie das Gefühl, dass
> meine Tasche mich verwaltet statt umgekehrt.“

Messbar gemacht (Vorschläge, siehe [§14](#14-woran-ich-erfolg-messen-würde)):
- **Zeit bis gespeichert** von jedem Gerät < 2 Sekunden, < 3 Interaktionen.
- **Wiederfindequote:** Von 10 Dingen, die ich vor einem Jahr gespeichert habe, finde ich 10
  in unter 30 Sekunden.
- **Verlustquote:** null. Nicht „fast null“.

---

## Legende

| Kürzel | Bedeutung |
| --- | --- |
| **Aufwand** S / M / L / XL | grob: Tage / 1–2 Wochen / Wochen / Monate (für eine Person mit Agent) |
| **Wert** ★ bis ★★★ | wie stark es den Nordstern bewegt |
| **Freigabe** | `frei` = passt in die aktuelle Roadmap · `ADR` = vorher Entscheidung dokumentieren · `Freigabe` = laut AGENTS.md ausdrücklich genehmigen lassen (KI, Linux-GUI, Later) |
| **Stand** (seit 2026-12-15) | ✅ umgesetzt · ◐ teilweise · 🧪 Prototyp, wartet auf Test · ⏸ zurückgestellt; ohne Zeichen: offen |

Jede Idee hat eine ID (z. B. **V-03**), damit man in Issues, ADRs und Gesprächen darauf
verweisen kann.

---

## 1. Vertrauen: Die Tasche verliert nie etwas

Bevor irgendetwas glänzt, muss die Tasche *vertrauenswürdiger als der eigene Kopf* sein. Das
ist die Grundlage, auf der alles andere steht.

### V-01 Integritätsprüfung `bag fsck` · M · ★★★ · frei
> ✅ **Umgesetzt** 2026-12-15 (ADR-0032, #30).
**Was:** Ein CLI-Befehl (und später ein nächtlicher Job), der prüft, dass jedes Item, das einen
Blob referenziert, diesen Blob auch hat, dass der SHA-256 des Blobs noch zum Inhalt passt
(„Bitrot-Scrubbing“), dass keine Jobs ewig hängen und dass Such-Vektoren zum Item passen.
**Warum:** Content-addressed Storage (ADR-0003) macht das billig, und eine Festplatte, die
leise kippt, merkt man sonst erst, wenn das Steuer-PDF fehlt.
**Wie:** `bag fsck [--repair] [--sample 5%]` mit JSON-Report; `maintenance.py` kennt schon
Purge/GC, dort einhängen; Ergebnis als Metrik und auf einer „Gesundheit“-Seite (V-07).

### V-02 Backup, das man wirklich zurückspielt · M · ★★★ · ADR
> ✅ **Umgesetzt** 2026-12-15 (ADR-0033, #33).
**Was:** Ein dokumentierter, getesteter Weg „Server tot → alles wieder da“, inklusive
automatischer **Wiederherstellungsprobe**: Ein CI-Job oder ein monatlicher Job auf dem Server
spielt das letzte Backup in eine Wegwerf-Instanz und vergleicht Item-Anzahl, Hashes und eine
Stichprobe von Suchtreffern.
**Warum:** Ein Backup, das nie zurückgespielt wurde, ist eine Hoffnung, kein Backup.
**Wie:** Export (ADR-0014) und `pg_dump` + Blob-Verzeichnis per restic/borg; `scripts/restore-drill.sh`;
die e2e-Infrastruktur (Compose-Projekt mit eigenem Namen) lässt sich dafür wiederverwenden.

### V-03 Offline-Ausgangskorb für alle Erfassungen · L · ★★★ · ADR
> ✅ **Umgesetzt** 2026-12-15 (ADR-0035, #38).
**Was:** Heute parkt der Service Worker nur *geteilte* Inhalte. Ich würde **jede** Erfassung in
der PWA zuerst lokal in IndexedDB ablegen und dann senden, mit derselben Idempotenz-ID
(ADR-0001, `derivedKey`). Im U-Bahn-Tunnel tippen, später kommt es an.
**Warum:** „Speichern fehlgeschlagen“ ist der schlimmste Satz, den diese App sagen kann.
**Wie:** Die Bausteine gibt es schon (`share-store.ts`, Retry mit stabilen Keys, Pending-Liste).
Background Sync, wo verfügbar, sonst beim nächsten Öffnen. Sichtbarer Zähler „3 warten auf
Verbindung“. Konflikt-frei, weil Erfassungen nur angelegt, nie geändert werden.

### V-04 Erfassungsquittung · S · ★★ · frei
**Was:** Nach jedem Speichern eine kurze, eindeutige Bestätigung mit Item-ID und
„bestätigt vom Server um 14:03:12“; abrufbar als Verlauf „Zuletzt eingesteckt“ pro Gerät.
**Warum:** Sicherheit fühlt man. Wer zweifelt, ob etwas angekommen ist, speichert doppelt oder
gar nicht.

### V-05 Unveränderliches Ereignisprotokoll · M · ★★ · ADR
**Was:** Jede Änderung an einem Item (Titel, Notiz, Tags, Löschen, Wiederherstellen, Links) als
Ereignis mit Zeit, Gerät/Token und altem/neuem Wert. Pro Item als „Verlauf“ sichtbar.
**Warum:** Undo für alles, nachvollziehbar, und die Grundlage für das offene ADR „Text
editierbar oder versioniert“ (TODO: *Text edits ADR*).
**Wie:** Tabelle `item_event` (append-only), Export-Format erweitern; bestehende
`metadata.fields`-Provenienz (ADR-0031) bleibt der schnelle Lesepfad.

### V-06 Papierkorb mit Zeitreise · S · ★★ · frei
**Was:** Im Papierkorb anzeigen, *wann* etwas endgültig verschwindet („noch 23 Tage“), und eine
Sammel-Wiederherstellung „alles, was ich heute gelöscht habe“.
**Warum:** Löschen muss sich gefahrlos anfühlen, sonst traut man sich nicht aufzuräumen.

### V-07 Gesundheitsseite für den Betreiber · M · ★★ · frei
**Was:** Eine Admin-Seite (nur für den Besitzer): Queue-Länge, fehlgeschlagene Läufe nach
Prozessor, Speicherbelegung, letzter erfolgreicher Backup-/fsck-Lauf, Versionsstand,
Migration, Zertifikatsablauf.
**Warum:** Selbst-Hosting scheitert daran, dass man Probleme zu spät merkt.
**Wie:** `/ready` erweitern, Prometheus-Endpunkt `/metrics` (opt-in), kleine Web-Ansicht.

### V-08 Wiederaufnahme nach Server-Neustart beweisen · S · ★★ · frei
> ✅ **Umgesetzt** 2026-12-15 (#31).
**Was:** Ein e2e-Test, der mitten im Verarbeiten den Worker und die API hart beendet und prüft,
dass jeder Job mit Lease (ADR-0008) wieder aufgenommen wird und nichts doppelt entsteht.
**Warum:** Steht implizit im TODO als offener Zuverlässigkeitspunkt; ist billig zu testen.

---

## 2. Erfassen: von überall, in einer Bewegung

### C-01 Browser-Erweiterung · L · ★★★ · frei (Spec §3.5)
> ✅ **Umgesetzt** 2026-12-15 (ADR-0037, #36).
**Was:** Firefox/Chromium-Erweiterung: Seite, Link, Markierung oder Bild per Rechtsklick oder
Tastenkürzel einstecken, optional mit einem Gedanken. **Markierter Text wird als Zitat mit
Quell-URL gespeichert** und automatisch mit dem Link-Item verknüpft (ADR-0030).
**Warum:** Der Browser ist der Ort, an dem die meisten Dinge gefunden werden.
**Wie:** Manifest V3, nur `activeTab` + Kontextmenü, Token mit Scope „nur erfassen“ (S-02).
Optional: „ganze Seite archivieren“ schickt das gerenderte DOM mit (P-01), damit auch
Seiten hinter Login bewahrt werden, ohne dass der Server Zugangsdaten braucht.

### C-02 Linux Shared Shelf (Phase 4) · XL · ★★★ · Freigabe
> 🧪 **Prototyp gebaut** (ADR-0048, #39): DMS-Widget über `bagc`, wartet auf den Test des Owners unter Niri.
**Was:** Wie geplant: DMS-Popout unter Niri, Drop-Zone, Paste, globales Tastenkürzel, zuletzt
Eingestecktes zum Wieder-Herausziehen.
**Wunsch obendrauf:** Ziehen *aus* der Shelf in jede App liefert die Originaldatei, nicht einen
Link, und zwar mit dem ursprünglichen Dateinamen.

### C-03 `bag` als Kommandozeilen-Werkzeug für Menschen · M · ★★ · frei
> ✅ **Umgesetzt** 2026-12-15 (ADR-0036, #37).
**Was:** `bag add datei.pdf`, `echo "Idee" | bag add`, `bag add https://…`, `bag find steuer
2025`, `bag get <id> > datei`, `bag open <id>`. Ein kleines Python-Paket oder ein statisches
Go-Binary, spricht nur die öffentliche API.
**Warum:** Für Entwickler ist das Terminal der schnellste Ort; Shell-Skripte können dann
Dinge automatisch einstecken (z. B. jede Rechnung aus einem Download-Ordner).

### C-04 Ordner-Wächter („Hot Folder“) · M · ★★ · ADR
**Was:** Ein Ordner wie `~/Einstecken/`: Was hineinfällt, landet in der Tasche und wird danach
(optional) in `~/Einstecken/erledigt/` verschoben. Gleiches für den Scanner-Ausgabeordner.
**Warum:** Scanner, Screenshot-Tools und Browser-Downloads können dann ohne jede Integration
einstecken.

### C-05 E-Mail an die Tasche · L · ★★★ · ADR
> ✅ **Umgesetzt** 2026-12-15 (ADR-0044, #48).
**Was:** Eine eigene Adresse oder ein IMAP-Ordner „Bag“: weitergeleitete Mails werden ein Item
(Original `.eml` bleibt erhalten), Anhänge werden eigene Items und automatisch verknüpft.
**Warum:** Rechnungen, Buchungsbestätigungen und Tickets kommen per Mail. Weiterleiten ist die
Geste, die jeder schon kann.
**Wie:** IMAP-Pull (kein eigener SMTP-Server nötig), Allowlist der Absender, Anhang-Größenlimit,
HTML nur als sandboxed Snapshot (wie ADR-0006/Snapshot-Vorschau).

### C-06 Sprachnotizen mit lokaler Transkription · L · ★★★ · Freigabe (KI)
**Was:** In der PWA lange auf „In die Tasche“ drücken → Aufnahme. Gespeichert wird das Audio
(Original!), transkribiert wird **lokal** (whisper.cpp/faster-whisper) als abgeleiteter Text mit
Provenienz. Suche findet gesprochene Worte.
**Warum:** Unterwegs, beim Autofahren, beim Kochen ist Tippen unmöglich, Reden nicht.
**Hinweis:** Transkription ist ein ML-Modell, also Phase-6-Nähe: Freigabe nötig, strikt opt-in,
lokal zuerst.

### C-07 Dokumenten-Scanner in der PWA · M · ★★ · frei
**Was:** Kamera öffnen, Kanten erkennen, perspektivisch entzerren, mehrere Seiten zu einem PDF
zusammenfügen. Das unbearbeitete Foto bleibt als Original erhalten.
**Warum:** Briefe von Behörden, Kassenzettel, Whiteboards.

### C-08 iOS-Kurzbefehl und Android-Kachel · S · ★★ · frei
> ◐ **Teilweise umgesetzt** (#35): iOS-Kurzbefehl mit Anleitung; die Android-Kachel ist offen (Android nicht im Geräte-Scope).
**Was:** Eine fertige, signierbare iOS-Kurzbefehl-Vorlage „In die Tasche“ (Share-Sheet,
Zwischenablage, Diktat), die mit einem Erfassungs-Token die API ruft. Unter Android eine
Schnelleinstellungs-Kachel über die TWA.
**Warum:** iOS kennt keinen Web Share Target. Ein Kurzbefehl schließt diese Lücke heute schon.

### C-09 Importe aus der alten Welt · L · ★★★ · frei
> ✅ **Umgesetzt** 2026-12-15 (ADR-0042, #47).
**Was:** Einmalige Importer für Browser-Lesezeichen (HTML), Pocket/Raindrop/Instapaper-Exporte,
Google Keep (Takeout), Apple Notes (Export), Evernote (`.enex`), Obsidian/Markdown-Ordner,
Telegram „Gespeicherte Nachrichten“ (JSON-Export).
**Warum:** Die Tasche wird erst dann *die* Tasche, wenn das Alte drin ist. Jeder Import
erhält Originaldatum (`captured_at` ≠ `created_at`, Spec §4.2) und Quelle.
**Wie:** `bag import --from pocket export.csv`; Idempotenz-Keys aus Quelle + ID, damit ein
zweiter Lauf nichts doppelt anlegt.

### C-10 Zwischenablage-Verlauf (bewusst opt-in) · M · ★ · ADR
**Was:** Auf dem Linux-Desktop optional: Jede kopierte URL wird *vorgeschlagen* (nicht
automatisch gespeichert), z. B. als kleine Liste in der Shelf.
**Warum:** Halb-automatisch hilft, voll-automatisch wäre gegen die Spec (keine universelle
Zwischenablage-Synchronisation) und ein Datenschutzrisiko (Passwörter!).

### C-11 Chat-Bot als Eingang · M · ★★ · ADR
**Was:** Ein Matrix- oder Telegram-Bot, dem man Dinge schickt. Viele Menschen „speichern“
heute schon, indem sie sich selbst Nachrichten schicken.
**Warum:** Der Weg ist bereits eingeübt.

### C-12 „Mit Gedanken“-Schnellfeld überall · S · ★★ · frei
**Was:** Nach dem Teilen auf dem Handy erscheint ein Feld „Warum?“ mit Diktierknopf, das aber
*nie* blockiert: Ignorieren speichert trotzdem.
**Warum:** Der Kontext beim Speichern („für Annas Geburtstag“) ist später das stärkste
Suchsignal und geht sonst verloren.

---

## 3. Bewahren: das Original überlebt das Internet

### P-01 Vollständige Seitenarchive · L · ★★★ · ADR
> ✅ **Umgesetzt** 2026-12-15 (ADR-0043, #45).
**Was:** Zusätzlich zum heutigen HTML-Snapshot eine **eigenständige Archivdatei** pro Link
(SingleFile-artiges HTML mit eingebetteten Ressourcen oder WARC), optional ein Screenshot und
ein PDF der Seite.
**Warum:** Links verrotten. Nach fünf Jahren sind ~30–50 % der Links tot oder verändert. Die Tasche
soll zeigen können, *was ich damals gesehen habe*.
**Wie:** Ressourcen-Laden ist SSRF-sensibel (ADR-0015): nur über dieselbe Fetch-Pipeline mit
Allowlist-Regeln, Größenlimit, kein JavaScript-Ausführen auf dem Server, oder Variante über die
Browser-Erweiterung (C-01), die das DOM des Nutzers schickt. Vorschau weiter im
`sandbox`-iframe mit CSP `default-src 'none'`.

### P-02 Link-Wächter · M · ★★ · frei
> ✅ **Umgesetzt** 2026-12-15 (ADR-0041, #46).
**Was:** Ein seltener Hintergrundjob prüft gespeicherte Links (HEAD, höflich, mit
Rate-Limit) und markiert „Seite nicht mehr erreichbar“ oder „Seite stark verändert“. Bei Bedarf
Knopf „archivierte Fassung anzeigen“.
**Warum:** Man merkt sonst erst beim Öffnen, dass die Seite weg ist. Dann ist es zu spät,
*außer* die Tasche hat sie bewahrt.

### P-03 Versionen einer Seite · M · ★★ · ADR
**Was:** „Erneut abrufen“ legt keine Kopie an, sondern eine neue *Fassung* desselben Link-Items,
mit Diff-Ansicht des Textes.
**Warum:** Preise, Dokumentationen und Nutzungsbedingungen ändern sich; die Änderung ist oft
genau das Interessante.

### P-04 Texterkennung (OCR) für Bilder und Scans · M · ★★★ · ADR
> ✅ **Umgesetzt** 2026-12-15 (ADR-0040, #40).
**Was:** Tesseract lokal (deu+eng) für Bilder und für PDFs ohne Textebene. Ergebnis als
abgeleiteter, durchsuchbarer Text mit Provenienz `ocr`; Original unverändert.
**Warum:** Screenshots, Fotos von Schildern, gescannte Briefe sind heute „stumm“ für die Suche.
Das ist vermutlich der größte einzelne Gewinn beim Wiederfinden.
**Hinweis:** Klassisches OCR ist kein generatives KI-Feature; ich würde trotzdem per ADR klären,
ob es unter die Phase-6-Freigabe fällt. Speicher- und Zeitlimits wie bei Thumbnails (ADR-0023:
eigener Kindprozess, 1-GiB-Grenze).

### P-05 Mehr Formate verstehen · M · ★★ · frei
> ◐ **Teilweise umgesetzt:** E-Mails (`.eml`) über C-05 (ADR-0044); die übrigen Formate sind offen.
**Was:** Textextraktion für DOCX/ODT/XLSX/ODS/PPTX, EPUB, RTF, Markdown mit Front-Matter, E-Mail
(`.eml`/`.msg`), Archive (ZIP-Inhaltsverzeichnis, ohne Entpacken auf Platte), Code mit
Spracherkennung. Vorschauen für HEIC/AVIF/WebP/SVG (SVG nur gerastert!).
**Warum:** „Datei ist in der Tasche, aber nicht auffindbar“ ist fast so schlimm wie verloren.

### P-06 EXIF und Ortsdaten respektvoll behandeln · S · ★★ · ADR
**Was:** EXIF bleibt im Original, wird aber beim *Teilen/Herunterladen* auf Wunsch entfernt
(„ohne Standort teilen“). Aufnahmedatum aus EXIF als `captured_at`-Vorschlag.
**Warum:** Datenschutz nach außen, Komfort nach innen.

### P-07 Speicher-Deduplizierung sichtbar machen · S · ★ · frei
**Was:** „Diese Datei hast du schon am 3. März eingesteckt“ (Spec §5.9 Duplikat-Semantik), mit
Link zum Original, statt still zu deduplizieren.
**Warum:** Hilft beim Wiederfinden und erklärt, warum die Tasche nicht voller wird.

---

## 4. Wiederfinden: die Suche, die mitdenkt (ohne KI)

### F-01 Suchsprache für Fortgeschrittene · M · ★★★ · frei
> ✅ **Umgesetzt** 2026-12-15 (ADR-0038, #42).
**Was:** `steuer kind:pdf tag:2025 site:elster.de vor:2026-01 nach:2025-06 ist:gemerkt
hat:notiz`, plus Auto-Vervollständigung im Suchfeld. Einsteiger merken nichts davon.
**Warum:** Spec §8: strukturierte Filter sind Teil der Suche; im UI fehlt die schnelle
Eingabe.
**Wie:** Kleiner Parser in `search.py`, Tokens, die nicht passen, bleiben Volltext; Tests mit
Hypothesis (Q-02), damit kein Eingabestring je einen 500er erzeugt.

### F-02 Gespeicherte Suchen als „intelligente Sammlungen“ · S · ★★ · frei
> ✅ **Umgesetzt** 2026-12-15 (ADR-0038, #42).
**Was:** Jede Suche speicherbar und in der Navigation anpinnbar („Alle Rechnungen“ =
`kind:pdf rechnung`).
**Warum:** Ordnung ohne Ordner, ganz im Sinne von Prinzip 5.

### F-03 Zeitstrahl und Kalender-Heatmap · M · ★★ · frei
> ✅ **Umgesetzt** 2026-12-15 (#43).
**Was:** Eine Ansicht „Wann habe ich was eingesteckt?“, mit Jahres-Heatmap, Klick auf einen Tag
zeigt den Tag. Dazu **„Heute vor einem Jahr“**.
**Warum:** Menschen erinnern sich an *wann* oft besser als an *was*. „Das war kurz vor dem
Urlaub“ ist eine echte Suchanfrage.

### F-04 „Zusammen eingesteckt“ · M · ★★★ · ADR
**Was:** Items, die innerhalb weniger Minuten vom selben Gerät kamen, werden im Detail als
„Zur selben Zeit eingesteckt“ angezeigt, ohne sie automatisch zu gruppieren (Spec:
keine automatische Mehrfach-Gruppierung).
**Warum:** Der Screenshot, der Link und die Notiz von derselben Recherche gehören zusammen,
auch wenn ich sie nie verknüpft habe. Das ist assoziatives Erinnern, ohne KI.

### F-05 Tippfehlertoleranz und Umschreibung · M · ★★ · frei
**Was:** `pg_trgm`-Ähnlichkeit für „Meinten Sie …?“; Umschrift `mueller` ↔ `Müller`, `ss` ↔ `ß`
in extrahiertem Text (offener Punkt aus ADR-0029, erst mit gemessenem Bedarf).
**Warum:** Wer sich nur ungefähr erinnert, tippt auch nur ungefähr.

### F-06 Treffer *im* Dokument · M · ★★★ · frei
> ✅ **Umgesetzt** 2026-12-15 (ADR-0039, #41).
**Was:** Bei PDF-Treffern die **Seitenzahl** und einen Ausschnitt mit markiertem Suchwort
zeigen; Klick öffnet den Viewer auf dieser Seite mit Hervorhebung.
**Warum:** „Gefunden in: Seitentext“ (heute) ist gut, „Seite 14, Absatz 3“ ist magisch.
**Wie:** Extraktion pro Seite speichern (`pdf_text` kennt die Seiten schon), `ts_headline`
pro Seite.

### F-07 Befehls-Palette und Tastatur-first · M · ★★ · frei
**Was:** `Strg+K` öffnet eine Palette: suchen, Item öffnen, „Neue Notiz“, „Zur Merkliste“,
„Verknüpfen mit …“. Durchgängige Tastenkürzel (`j/k`, `Enter`, `e` für Bearbeiten, `m` merken,
`#` taggen), mit Spickzettel unter `?`.
**Warum:** Power-User leben auf der Tastatur; Barrierefreiheit profitiert mit.

### F-08 Facetten in der Trefferliste · S · ★★ · frei
> ✅ **Umgesetzt** 2026-12-15 (ADR-0038, #42).
**Was:** Neben den Treffern Zähler nach Art, Jahr, Tag und Website, anklickbar als Filter.
**Warum:** Bei 300 Treffern ist „davon 12 PDFs aus 2024“ der schnellste Weg.

### F-09 Suchqualität messen statt raten · S · ★★ · frei
> ✅ **Umgesetzt** 2026-12-15 (#44).
**Was:** Ein kleiner Satz „goldener Anfragen“ mit erwarteten Treffern (aus anonymisierten
Testdaten), der in CI läuft und Ranking-Änderungen sichtbar macht (Recall@10, MRR).
**Warum:** Jede Suchänderung (ADR-0022/25/26/29) war bisher Handarbeit; ein Messwerkzeug macht
mutige Verbesserungen möglich, ohne Rückschritte.

---

## 5. Ordnen, Verbinden, Wiederbegegnen

### O-01 Rückverweise aus Notizen · M · ★★★ · ADR
> ✅ **Umgesetzt** 2026-12-15 (ADR-0046, #50).
**Was:** In einer Notiz `[[` tippen → Item-Suche → Verweis. Das verlinkte Item zeigt
„Erwähnt in …“. Technisch eine neutrale Relation (ADR-0030) mit Quelle `mention`.
**Warum:** Verknüpfen wird zur Nebensache beim Schreiben statt zu einem eigenen Arbeitsschritt.

### O-02 Geordnete Sammlungen und Galerien · L · ★★ · Freigabe (Later)
**Was:** Wie im TODO vorgesehen: Sammlungen mit Reihenfolge, Galerie-Ansicht für Bilder,
Ziehen zum Umsortieren, ohne Originale zu duplizieren.
**Warum:** Moodboards, Reiseunterlagen, Projektmappen.

### O-03 Nachbarschaftsansicht statt Graph-Spielerei · M · ★★ · Freigabe (Later)
**Was:** Kein großer „Wissensgraph“ (laut Spec ausgeschlossen), sondern im Item-Detail eine
kleine Karte: dieses Item, seine direkten Verknüpfungen, deren Verknüpfungen (2 Ebenen), mit
Tastatur bedienbar und als Liste für Screenreader.
**Warum:** Zusammenhänge sehen, ohne sich in einem Sternenhimmel aus Punkten zu verlieren.

### O-04 Wiedervorlage („Erinnere mich“) · M · ★★★ · ADR
> ✅ **Umgesetzt** 2026-12-15 (ADR-0045, #49).
**Was:** Pro Item „Erinnere mich in 2 Wochen / am 1. März / wenn ich wieder nach X suche“.
Fällige Items erscheinen oben im Feed und optional als Web-Push.
**Warum:** Eine Tasche, in die man nur hineinlegt, wird zum Friedhof. Wiedervorlage macht sie
zum Werkzeug: „Angebot vergleichen, wenn die Kündigungsfrist naht.“

### O-05 Zufälliges Fundstück / sanftes Wiederbegegnen · S · ★★ · frei
**Was:** Auf der Startseite optional ein „Fundstück“: ein zufälliges älteres Item, das man lange
nicht geöffnet hat. Abschaltbar, nie aufdringlich.
**Warum:** Wiederentdecken ist ein eigenes Glück, und es hilft beim Aufräumen.

### O-06 Leseliste mit Zustand · S · ★★ · ADR
**Was:** Links bekommen optional „ungelesen / gelesen“, Lesezeit-Schätzung aus dem Seitentext,
Lesemodus aus dem Snapshot (ohne Netz, ohne Tracker).
**Warum:** Ersetzt Pocket für viele Menschen, ohne die Tasche in eine Lese-App zu verwandeln.

### O-07 Markierungen und Anmerkungen · L · ★★ · ADR
**Was:** In PDF und Snapshot Textstellen markieren und kommentieren. Markierungen sind eigene,
verknüpfte Items (Zitat + Position + Notiz), damit sie durchsuchbar sind.
**Warum:** Das, was man an einem Dokument wichtig fand, ist oft wertvoller als das Dokument.

### O-08 Stapelaktionen · M · ★★ · frei
**Was:** Mehrfachauswahl im Feed und in der Suche: taggen, in Sammlung legen, verknüpfen,
löschen, exportieren, alles mit einem Undo.
**Warum:** Nach einem Import (C-09) oder einer Recherche ist Einzelbearbeitung qualvoll.

### O-09 Tag-Pflege · S · ★ · frei
**Was:** Tags umbenennen, zusammenführen („rechnung“ + „Rechnungen“), Synonyme, und
Vorschläge aus bisherigen Tags beim Tippen.
**Warum:** Tags sind optional, aber wer sie nutzt, braucht Hygiene.

---

## 6. Intelligenz, aber mit Anstand (Phase 6 · nur mit Freigabe)

Alles in diesem Abschnitt ist **opt-in, lokal zuerst, mit Herkunftsangabe** (Spec §19), und
die App bleibt ohne es vollständig nutzbar. Laut AGENTS.md erst nach stabilen Phasen 0–5 und mit
ausdrücklicher Freigabe.

### A-01 Semantische Suche lokal · L · ★★★ · Freigabe
> ⏸ **Zurückgestellt** (#52): freigegeben, aber der Owner entscheidet noch, wo die Modelle laufen.
**Was:** Embeddings mit einem kleinen lokalen Modell (z. B. ein mehrsprachiges
Sentence-Transformer-Modell auf CPU), gespeichert in `pgvector`; Hybrid-Ranking wie in Spec
§8.2 skizziert, ohne Änderung des Client-Vertrags.
**Warum:** „das Ding über Passwort-Rotation“ findet auch den Artikel, der „Credential Rollover“
heißt.

### A-02 Ähnliche Items · M · ★★ · Freigabe
**Was:** Im Detail „Ähnlich zu diesem“, als *Vorschlag* zum Verknüpfen, nie automatisch.
**Warum:** Verknüpfen wird zum Ein-Klick-Akt.

### A-03 Fragen an die eigene Tasche · L · ★★★ · Freigabe
> ⏸ **Zurückgestellt** (#53): freigegeben, aber der Owner entscheidet noch, wo die Modelle laufen.
**Was:** „Was habe ich in den letzten drei Monaten über Authentifizierung gesammelt?“ (Spec
§19). Antwort **immer mit Quellen-Items** als Belege; ohne Beleg keine Behauptung.
**Wie:** RAG über die Hybrid-Suche; Anbieter austauschbar (lokal via Ollama/llama.cpp oder ein
Cloud-Modell mit ausdrücklicher Einwilligung pro Anfrage, sichtbar markiert, was das Gerät
verlässt).

### A-04 Bag als MCP-Server · M · ★★★ · Freigabe
> ✅ **Umgesetzt** 2026-12-15 (ADR-0047, #51).
**Was:** Ein MCP-Server, der KI-Assistenten (Claude & Co.) **lesend** Zugriff auf die Tasche
gibt: `search`, `get_item`, `list_links`, optional `capture` mit eigenem, eingeschränktem Token.
**Warum:** Die Tasche wird zum Langzeitgedächtnis *aller* Werkzeuge, ohne dass sie selbst ein
Chatbot werden muss. Das ist vielleicht der eleganteste Weg, KI anzubinden: Die Intelligenz
bleibt draußen, die Daten bleiben drinnen, der Zugriff ist widerrufbar.
**Wie:** Token-Scopes (S-02) sind Voraussetzung; Audit-Log (V-05) protokolliert jeden Zugriff.

### A-05 Vorschläge für Titel, Tags, Sprache · M · ★★ · Freigabe
**Was:** Vorschläge erscheinen als Chips „Vorschlag: #steuer“ mit Herkunft
`created_by = ai`, einmal tippen übernimmt, ignorieren lässt sie verschwinden. Niemals stilles
Überschreiben (ADR-0031-Regeln gelten weiter).

### A-06 Bildbeschreibung für Barrierefreiheit · M · ★★ · Freigabe
**Was:** Lokale Bildbeschreibung als Alt-Text-Vorschlag, durchsuchbar, als KI-Text
gekennzeichnet.
**Warum:** Hilft Screenreader-Nutzern und macht Fotos ohne Text auffindbar („Foto mit rotem
Fahrrad“).

---

## 7. Plattformen und Integrationen

### X-01 Android: echte App-Gefühle über TWA · M · ★★ · frei (zurückgestellt laut TODO)
Trusted Web Activity mit Share-Target, Schnellkachel, App-Shortcuts. Keine zweite Codebasis.

### X-02 macOS-Menüleiste · L · ★★ · Freigabe
Kleines Tauri-Programm: Menüleisten-Symbol, Drop-Zone, globales Kürzel, nur API-Client.
Spec: native Apps sind keine MVP-Voraussetzung, also bewusst später.

### X-03 Launcher-Plugins · S · ★★ · frei
Raycast/Alfred (macOS), Ulauncher/Walker/anyrun (Linux): `bag <suchbegriff>` → Treffer →
Enter öffnet, `⌘+Enter` kopiert Datei.

### X-04 Obsidian- und Logseq-Brücke · M · ★ · ADR
Items als Markdown-Verweise einbetten (`bag://item/<id>`), Rückweg: Notiz-Datei einstecken.
Nicht synchronisieren, nur verweisen.

### X-05 Webhooks und Automationen · M · ★★ · ADR
Ausgehende Webhooks bei neuen Items (z. B. für n8n/Home Assistant), signiert, mit Retry.
„Wenn ein PDF von absender@stadtwerke eingeht, tagge #strom.“ Regeln laufen *nach* der
Erfassung, nie davor.

### X-06 DAV-0 und Kalender/Kontakte (Later) · L · ★ · Freigabe
Wie im TODO: zuerst nur `.ics`/`.vcf` als gewöhnliche Datei-Items mit lesbarer Vorschau;
Synchronisation viel später und nur mit eigenem ADR.

---

## 8. Oberfläche und Gefühl

### U-01 Ein kleines, eigenes Designsystem · M · ★★ · frei
**Was:** Design-Tokens (Farben, Abstände, Typografie, Radien) als CSS-Variablen, ein Dutzend
Grundbausteine (Button, Chip, Karte, Notiz, Dialog, Menü), dokumentiert auf einer
Beispielseite mit allen Zuständen. Visuelle Regressionstests (Q-04) gegen diese Seite.
**Warum:** Die App wächst; ohne System wird jede neue Ansicht ein bisschen anders.

### U-02 Dunkler Modus und hoher Kontrast · S · ★★ · frei
> ◐ **Teilweise umgesetzt:** dunkler Modus über `prefers-color-scheme`; manuelles Umschalten und hoher Kontrast sind offen.
`prefers-color-scheme`, `prefers-contrast`, `prefers-reduced-motion` respektieren; manuell
umschaltbar. Thumbnails im dunklen Modus mit dezentem Rahmen.

### U-03 Gute leere Zustände und sanftes Onboarding · S · ★★ · frei
**Was:** Die leere Tasche erklärt in drei Sätzen die drei Wege hineinzulegen (Tippen/Einfügen,
Teilen, Ziehen) und bietet „Lege dein erstes Ding hinein“ an. Keine Tour mit zehn Schritten.

### U-04 Detailansicht als Arbeitsfläche · M · ★★ · frei
**Was:** Große Vorschau links, rechts Notiz, Verknüpfungen, Herkunft, Verlauf (V-05); auf dem
Handy als Reiter. Notiz mit Markdown-Vorschau (kein Rich-Text-Editor, laut Spec
ausgeschlossen).

### U-05 Drag & Drop überall · M · ★★ · frei
Dateien auf jede Stelle der Seite ziehen (teilweise vorhanden), Items aus dem Feed auf eine
Sammlung ziehen, auf dem Desktop Items aus dem Feed *heraus* auf den Desktop ziehen
(`DownloadURL`-Drag in Chromium).

### U-06 Englische Oberfläche · M · ★ · frei
Die UI ist deutsch; eine saubere i18n-Schicht (Texte aus `labels.ts` und Komponenten
herauslösen) öffnet das Projekt für andere Menschen, falls es je geteilt wird.

### U-07 Barrierefreiheit als Prüfstein · M · ★★★ · frei
**Was:** axe-core in den Playwright-Tests für jede Ansicht, Fokus-Reihenfolge-Tests, echte
VoiceOver-Durchgänge laut Geräte-Scope, Mindest-Trefferflächen 44 px.
**Warum:** Was mit Tastatur und Screenreader gut geht, geht für alle gut. Die Links-Arbeit
(ADR-0030) hat gezeigt, dass die Tests echte Fehler finden.

### U-08 Kleine Freuden · S · ★ · frei
Eine dezente Animation, wenn etwas in die Tasche fällt; eine Wochenstatistik „23 Dinge
eingesteckt, 5 wiedergefunden“; ein Favicon, das offene geteilte Inhalte als Punkt zeigt.
Abschaltbar, nie verspielt auf Kosten der Geschwindigkeit.

---

## 9. Sicherheit und Datenschutz

### S-01 Passkeys (WebAuthn) und optional TOTP · M · ★★★ · ADR
**Was:** Anmeldung mit Passkey, Passwort als Rückfall; Wiederherstellungscodes (CLI hat schon
`token recover`).
**Warum:** Die Tasche enthält das halbe Leben; ein Passwort allein ist zu wenig.

### S-02 Token-Scopes · M · ★★★ · ADR
> ✅ **Umgesetzt** 2026-12-15 (ADR-0034, #34).
**Was:** Tokens mit Rechten: `capture` (nur einstecken), `read`, `admin`; optional auf
Item-Arten oder Sammlungen beschränkt; Ablaufdatum. („Zuletzt benutzt“ gibt es schon:
`api_token.last_used_at`, angezeigt in `tokens.tsx`.)
**Warum:** Ein Kurzbefehl auf dem Handy oder ein Ordner-Wächter braucht nie Lesezugriff auf
alles. Voraussetzung für C-01, C-03, C-08, A-04.

### S-03 Sitzungsübersicht · S · ★★ · frei
Liste aktiver Web-Sitzungen mit Gerät, Ort (ungefähr, aus IP nur wenn gewünscht), letzter
Aktivität und „abmelden“.

### S-04 Verschlüsselung ruhender Daten · L · ★★ · ADR
**Was:** Optionale Verschlüsselung der Blobs auf Platte (z. B. mit `age`), Schlüssel nur im
Speicher des Servers bzw. aus einem Secret. Ehrlich dokumentieren, wogegen das schützt
(gestohlene Platte, Backup-Anbieter) und wogegen nicht (kompromittierter Server).

### S-05 Geheimnis-Warnung beim Einfügen · S · ★★ · frei
**Was:** Erkennt die Erfassung ein offensichtliches Geheimnis (privater Schlüssel, AWS-Key,
`password=`), fragt sie *einmal*: „Sieht nach einem Geheimnis aus. Trotzdem einstecken?“
**Warum:** Code-Schnipsel sind ein Hauptanwendungsfall, und die Tasche soll kein
Passwort-Leck werden. Das blockiert nie, es fragt nur.

### S-06 Lieferkette absichern · S · ★★ · frei
> ✅ **Umgesetzt** 2026-12-15 (#32).
Renovate/Dependabot mit Auto-Merge für Patch-Updates bei grüner CI, SBOM pro Image,
signierte Images (cosign), gepinnte Basis-Image-Digests, `npm audit`/`pip-audit` als
CI-Schritt.
**Warum:** Diese Sitzung hat 30 Dependabot-Warnungen abgebaut; besser, sie entstehen gar nicht
erst in dieser Menge.

### S-07 Teilen nach außen, aber sicher · M · ★★ · ADR
**Was:** Ein einzelnes Item oder eine Sammlung per Link teilen: zufälliges Token, Ablaufdatum,
optional Passwort, Widerruf, Zugriffsprotokoll, EXIF-Entfernung (P-06).
**Warum:** „Schick mir mal das PDF“ ist die häufigste Bitte an eine Tasche.

---

## 10. Betrieb und Selbst-Hosting

### B-01 Installation in fünf Minuten · M · ★★ · frei
Ein Installationsskript, das `.env` mit sicheren Zufallswerten erzeugt, Compose startet, den
ersten Nutzer anlegt und die URL ausgibt. Multi-Arch-Images (amd64 + arm64 für Raspberry Pi
und ARM-Server).

### B-02 Update-Hinweis und sichere Upgrades · S · ★★ · frei
Die App zeigt dem Besitzer „Version X verfügbar, Änderungen: …“; vor jeder Migration ein
automatischer Dump; Migrationen sind bereits paarweise (`.py` + `.sql`) und testbar.

### B-03 Speicherübersicht · S · ★ · frei
„Was belegt Platz?“: nach Art, nach Jahr, größte Items, Papierkorb-Anteil, Ersparnis durch
Deduplizierung.

### B-04 S3-kompatibler Speicher · M · ★ · ADR
`BlobStorage` ist schon eine Schnittstelle; ein S3/MinIO/Garage-Backend erlaubt größere Taschen
und günstige Off-Site-Kopien.

### B-05 Beobachtbarkeit · S · ★★ · frei
`/metrics` (opt-in), strukturierte Logs gibt es schon; Beispiel-Grafana-Dashboard im Repo;
Alarm „Queue staut sich seit 30 min“.

### B-06 Speicherverbrauch des Workers messen · S · ★★ · frei (offen im TODO)
Messung gegen die 1-GiB-Grenze aus ADR-0023 auf dem Produktivsystem; als wiederholbares Skript,
damit es nicht einmalig bleibt.

---

## 11. Qualität des Codes und der Tests

### Q-01 Export-Import-Rundreise im großen Maßstab · S · ★★★ · frei
> ✅ **Umgesetzt** 2026-12-15 (#29).
Ein Test, der 10 000 synthetische Items aller Arten exportiert, in eine leere Instanz importiert
und bitgenau vergleicht. Das Versprechen „Die Daten überleben die App“ wird damit beweisbar.

### Q-02 Eigenschaftsbasierte Tests und Fuzzing · M · ★★ · frei
Hypothesis für Importer, Export-Format, Suchparser (F-01), `pagemeta` (Grenzen 300/1000 Zeichen,
JSON-LD-Tiefe) und `share.ts` (fast-check). Atheris/libFuzzer für die HTML- und PDF-Pfade.

### Q-03 Lasttests · S · ★ · frei
k6/Locust-Szenario: 100 parallele Erfassungen, Suche unter Last, Worker-Durchsatz. Grundlage
für die Messungen, die ADR-0026 verlangt.

### Q-04 Visuelle Regressionstests · M · ★★ · frei
Playwright-Screenshots der wichtigsten Ansichten bei 360/390/1280 px in allen drei Browsern
gegen freigegebene Referenzen; kleine Toleranz, Diff als CI-Artefakt.

### Q-05 OpenAPI als Vertrag · S · ★★ · frei
OpenAPI-Schema aus FastAPI in CI gegen eine eingecheckte Fassung prüfen (Breaking-Change-Wächter),
TypeScript-Typen in `api.ts` daraus generieren statt von Hand pflegen.

### Q-06 Mutationstests stichprobenartig · S · ★ · frei
`mutmut` auf die heiklen Module (`capture.py`, `jobs.py`, `links.py`) laufen lassen, um zu sehen,
welche Tests nichts beweisen.

### Q-07 Leistungsbudget für das Frontend · S · ★ · frei
Bundle heute ~65 kB JS (gzip ~23 kB). Ein CI-Budget (z. B. 35 kB gzip) und ein
Lighthouse-Lauf halten die PWA schnell auf alten Handys.

---

## 12. Was ich bewusst **nicht** bauen würde

Ein Herzensprojekt braucht auch ein Nein. Ich würde diese Versuchungen ablehnen, auch wenn
Nutzer danach fragen:

- **Ordnerbäume.** Sammlungen und Tags ja, Hierarchie nein (Prinzip 5).
- **Pflichtfelder beim Speichern.** Jeder „Bitte Kategorie wählen“-Dialog ist ein Verrat am
  Kern.
- **Automatisches Löschen.** Keine „Shelf läuft nach 24 h ab“-Magie, keine KI, die „unwichtige“
  Items wegräumt.
- **Stilles Überschreiben durch Automatik.** Weder Seitentitel noch KI-Vorschläge überschreiben
  je, was ein Mensch eingegeben hat (ADR-0031).
- **Eigenes P2P/Clipboard-Sync.** LocalSend & Co. können das besser; die Tasche ist ein
  Gedächtnis, kein Transportprotokoll.
- **Ein Rich-Text-Editor oder eine Notiz-App.** Notizen bleiben schlicht; wer lange schreibt,
  nutzt sein Lieblingswerkzeug und steckt das Ergebnis ein.
- **Tracking, Telemetrie, „Wachstum“.** Keine Analyse-Pixel, keine Nutzungsstatistik nach außen.
- **Microservices, Redis, Vektordatenbank** ohne gemessene Not (Spec §2 Anti-Patterns).
  PostgreSQL kann erstaunlich viel.

---

## 13. Meine Reihenfolge, wenn ich frei wählen dürfte

Die verbindliche Reihenfolge bleibt TODO.md. Innerhalb der Grenzen würde ich so priorisieren:

> **Stand 2026-12-15:** Jede Aufgabe unten hat ein GitHub-Issue (Labels `vision`, `welle-1` … `welle-5`).
> **Gesamt:** 23 Ideen sind umgesetzt (✅ unter ihrer Überschrift), 4 teilweise oder als Prototyp
> (C-02, C-08, P-05, U-02), 2 zurückgestellt (A-01, A-03); alle anderen sind offen.
> **Welle 1 ist umgesetzt:** S-06, Q-01, V-01 (ADR-0032), V-08 und V-02 (ADR-0033).
> **Welle 2 ist umgesetzt; C-02 als Prototyp (ADR-0048), der Test des Owners steht aus:** S-02 (ADR-0034), C-08 (Anleitung, Gerätetest offen),
> V-03 (ADR-0035), C-03 `bagc` (ADR-0036) und C-01 (ADR-0037, signierter Build offen).
> **Welle 3 ist umgesetzt:** F-09 (Golden Queries), F-01/F-08/F-02 (ADR-0038),
> F-06 (ADR-0039), F-03 und P-04 (OCR mit Tesseract, ADR-0040; vom Owner freigegeben).
> **Welle 4 ist umgesetzt:** P-02 Link-Wächter (ADR-0041), C-09 Importe (ADR-0042),
> P-01 Seitenarchive (ADR-0043) und C-05 E-Mail an die Tasche (ADR-0044). Offen sind nur
> Owner-Schritte: Postfach einrichten, Altbestand nachverarbeiten (Archiv-Umfang:
> `same-site`, vom Owner bestätigt).
> **Freigegeben 2026-12-15:** C-02 (Linux Shared Shelf) und die ganze Welle 5, auch mit
> lokalem Modell (A-01, A-03).
> **Welle 5 ist umgesetzt bis auf A-01/A-03:** O-04 Wiedervorlage (ADR-0045), O-01
> Erwähnungen (ADR-0046), A-04 MCP-Server `bagc mcp` (ADR-0047); dazu der Prototyp der
> Linux Shared Shelf für DMS (C-02, ADR-0048), den der Owner testet. A-01 und A-03 hat der
> Owner zurückgestellt, bis entschieden ist, wo die Modelle laufen.

### Welle 1 — „Ich kann ihr blind vertrauen“ (jetzt möglich, ohne Freigaben)
1. ✅ **Q-01** Export-Import-Rundreise im großen Maßstab · [#29](https://github.com/almighty-atlas/bag/issues/29)
2. ✅ **V-01** `bag fsck` mit Bitrot-Prüfung · [#30](https://github.com/almighty-atlas/bag/issues/30)
3. ✅ **V-08** Neustart-Test für Worker und API · [#31](https://github.com/almighty-atlas/bag/issues/31)
4. ✅ **S-06** Lieferkette (Renovate, Audit in CI, gepinnte Digests) · [#32](https://github.com/almighty-atlas/bag/issues/32)
5. ✅ **V-02** Wiederherstellungsprobe als Skript (ADR für das Backup-Format) · [#33](https://github.com/almighty-atlas/bag/issues/33)

### Welle 2 — „Sie ist überall in einer Bewegung erreichbar“
6. ✅ **S-02** Token-Scopes (ADR), denn alles Folgende braucht sie · [#34](https://github.com/almighty-atlas/bag/issues/34)
7. ◐ **C-08** iOS-Kurzbefehl (das iPhone ist im aktuellen Geräte-Scope!) · [#35](https://github.com/almighty-atlas/bag/issues/35)
8. ✅ **C-01** Browser-Erweiterung · [#36](https://github.com/almighty-atlas/bag/issues/36)
9. ✅ **C-03** `bag`-CLI für Menschen · [#37](https://github.com/almighty-atlas/bag/issues/37)
10. ✅ **V-03** Offline-Ausgangskorb für alle Erfassungen (ADR) · [#38](https://github.com/almighty-atlas/bag/issues/38)
11. 🧪 **C-02** Linux Shared Shelf, wie in Phase 4 geplant · [#39](https://github.com/almighty-atlas/bag/issues/39)

### Welle 3 — „Ich finde alles wieder, auch Ungefähres“
12. ✅ **P-04** OCR (ADR, Freigabefrage klären) · [#40](https://github.com/almighty-atlas/bag/issues/40)
13. ✅ **F-06** Treffer mit Seitenzahl im PDF · [#41](https://github.com/almighty-atlas/bag/issues/41)
14. ✅ **F-01** Suchsprache + **F-08** Facetten + **F-02** gespeicherte Suchen · [#42](https://github.com/almighty-atlas/bag/issues/42)
15. ✅ **F-03** Zeitstrahl und „Heute vor einem Jahr“ · [#43](https://github.com/almighty-atlas/bag/issues/43)
16. ✅ **F-09** Suchqualität messen · [#44](https://github.com/almighty-atlas/bag/issues/44)

### Welle 4 — „Sie bewahrt die Welt, wie ich sie gesehen habe“
17. ✅ **P-01** vollständige Seitenarchive (ADR, sicherheitskritisch) · [#45](https://github.com/almighty-atlas/bag/issues/45)
18. ✅ **P-02** Link-Wächter · [#46](https://github.com/almighty-atlas/bag/issues/46)
19. ✅ **C-09** Importe aus Pocket/Keep/Lesezeichen · [#47](https://github.com/almighty-atlas/bag/issues/47)
20. ✅ **C-05** E-Mail an die Tasche · [#48](https://github.com/almighty-atlas/bag/issues/48)

### Welle 5 — „Sie hilft mir denken“ (nach Freigabe)
21. ✅ **O-04** Wiedervorlage · [#49](https://github.com/almighty-atlas/bag/issues/49)
22. ✅ **O-01** Rückverweise aus Notizen · [#50](https://github.com/almighty-atlas/bag/issues/50)
23. ✅ **A-04** MCP-Server (lesend) · [#51](https://github.com/almighty-atlas/bag/issues/51)
24. ⏸ **A-01** lokale semantische Suche · [#52](https://github.com/almighty-atlas/bag/issues/52)
25. ⏸ **A-03** Fragen an die Tasche mit Belegen · [#53](https://github.com/almighty-atlas/bag/issues/53)

---

Konkrete Entwurfsskizzen für die Wellen 1 und 2 stehen in [§16](#16-entwurfsskizzen-welle-1-und-2).

## 14. Woran ich Erfolg messen würde

Messung ohne Telemetrie nach außen: alles lokal, auf der Gesundheitsseite (V-07), nur für den
Besitzer sichtbar.

| Kennzahl | Ziel | Wie gemessen |
| --- | --- | --- |
| Zeit bis gespeichert (p95) | < 2 s ab Tippen auf „In die Tasche“ | Client-Zeitstempel in der Quittung (V-04) |
| Verlorene Erfassungen | 0 | Offline-Korb leer nach Wiederverbindung; fsck ohne Befund |
| Verarbeitungsrückstand (p95) | < 1 min bis „ready“ | Queue-Metriken |
| Wiederfinden | „goldene Anfragen“ Recall@10 ≥ 0,9 | F-09 in CI |
| Erfolgreiche Wiederherstellungsprobe | monatlich grün | V-02 |
| Offene Dependabot-Warnungen | 0 länger als 7 Tage | S-06 |
| Barrierefreiheit | 0 axe-Verstöße „serious/critical“ | U-07 in CI |

---

## 15. Offene Fragen an dich

Diese Antworten würden die Reihenfolge am stärksten verändern:

1. ~~**Wofür nutzt du die Tasche heute am meisten?**~~ Erledigt 2026-12-15: Welle 3 und
   Welle 4 sind beide umgesetzt, die Reihenfolge ist damit entschieden.
2. ~~**Fällt OCR für dich unter „KI“ und damit unter die Phase-6-Freigabe?**~~ Beantwortet
   2026-12-15: OCR ist freigegeben (ADR-0040).
3. ~~**Soll die Tasche je von anderen Menschen benutzt werden**~~ Beantwortet 2026-12-15:
   **Open Source** — andere installieren sie selbst. Damit werden Installation (B-01),
   die englische Oberfläche (U-06) und Doku für Fremde wichtig; Teilen (S-07) bleibt
   nachrangig, solange jede Installation einen Owner hat.
4. ~~**Wie wichtig ist dir das iPhone gegenüber dem Linux-Desktop**~~ Erledigt 2026-12-15:
   C-08 ist gebaut, C-02 ist freigegeben.
5. **Darf ein lokales Modell auf deinem Server laufen?** Freigegeben 2026-12-15 (Welle 5
   mit lokalem Modell, A-01/A-03). Offen ist nur das CPU/RAM-Budget des Servers.

---

## 16. Entwurfsskizzen: Welle 1 und 2

Stand des Codes: `main` nach PR #27 (2026-12-15). Jede Skizze trennt, **was es schon gibt**,
von dem, **was neu wäre**. Datei- und Funktionsnamen beziehen sich auf das Repository. Alles
Neue ist ein Vorschlag, keine Entscheidung; die markierten ADR-Fragen müssen vorher geklärt
werden.

### 16.1 Q-01 Export-Import-Rundreise im großen Maßstab

**Ausgangslage.** `bag export <dir>` (`export.py`, ADR-0014) schreibt `manifest.json`,
`items.jsonl`, `blobs.jsonl`, `tags.jsonl`, `collections.jsonl`, `relations.jsonl`,
`processing_runs.jsonl` und `objects/<sha256>`, alles in einer Repeatable-Read-Transaktion;
Originale gehen durch `open_verified`. `bag import` (`importer.py`) stellt nach ID wieder her und
überspringt Vorhandenes. `tests/test_export.py` prüft die Rundreise
(`test_import_round_trip_is_idempotent_and_verifies_objects`) mit einer Handvoll Items.

**Entwurf.**
- Neuer Test `tests/test_export_scale.py` (Marker `integration`, zusätzlich `slow`), der direkt
  per SQL und `FileSystemStorage.put` erzeugt: ~10 000 Items aller Arten (Text mit Unicode und
  Steuerzeichen-Grenzfällen, URL mit Snapshot, Datei mit geteilten Blobs), Tags mit Provenienz,
  Sammlungen, Relationen (gerichtete und `related_to` in sortierter Reihenfolge, ADR-0030),
  Merkliste (`pinned_at`), Papierkorb-Items, `metadata.fields`-Provenienz (ADR-0031).
- Export → leere zweite Datenbank (zweites Schema oder zweite DB im selben Container) →
  Import → Vergleich: jede Tabelle als sortierte Zeilenmenge (ohne generierte Spalten wie den
  Suchvektor), jedes Objekt per SHA-256, dazu Stichproben-Suchanfragen mit identischen IDs.
- Zweiter Import in dieselbe Ziel-DB: null neue Zeilen (Idempotenz).

**API/Schema.** Keine Änderung. Möglicher Befund: Felder, die der Export nicht mitnimmt
(z. B. Thumbnails, falls sie als abgeleitete Blobs gespeichert sind; das müsste der Test
zeigen), werden dokumentiert oder nachgezogen.

**Tests.** Der Test *ist* das Feature. In CI nur mit kleiner Menge (z. B. 500 Items) und
`slow` lokal/nächtlich mit 10 000, damit `pytest` in CI nicht um Minuten wächst.

**Risiken.** Laufzeit und Plattenplatz in CI; Datengenerator, der unrealistisch sauber ist
(deshalb Hypothesis-Strategien aus Q-02 wiederverwenden).

**Offene ADR-Fragen.** Keine für den Test selbst. Falls Lücken auftauchen: ADR-0014 um ein
Format v2 ergänzen (Versionsfeld existiert schon im Manifest).

### 16.2 V-01 Integritätsprüfung `bag fsck`

**Ausgangslage.** Blobs liegen content-addressed unter `xx/yy/<sha256>`
(`storage.storage_key`); die Tabelle `blob` erzwingt per CHECK, dass `storage_key` zum
`sha256` passt. `FileSystemStorage.open_verified` prüft Hash und Größe bei *jedem* Lesen
(Download, Export) und wirft `StorageError("Original integrity check failed")`.
`FileSystemStorage.scan` listet veröffentlichte Objekte und `.upload-*`-Reste;
`maintenance.collect_garbage` entfernt unreferenzierte Objekte nach `min_age`. Was fehlt, ist
ein Durchgang, der Bitrot *vor* dem nächsten Lesen findet.

**Entwurf.**
- Neues Modul `apps/api/src/bag/fsck.py` mit `check(settings, storage, *, sample: float = 1.0,
  owner_id=None) -> FsckReport`:
  1. **Referenzen:** jede `blob`-Zeile → Datei vorhanden? (fehlend = kritisch)
  2. **Inhalt:** Hash und Größe neu berechnen, gestreckt über `sample` (deterministisch nach
     Hash-Präfix, damit eine nächtliche 10-%-Stichprobe in 10 Nächten alles abdeckt).
  3. **Waisen:** `scan()`-Objekte ohne Referenz, älter als `min_age` (nur Bericht; Löschen
     macht weiter `bag gc`).
  4. **Warteschlange:** Jobs in `running` mit abgelaufener Lease seit > n Leases; Items in
     `processing` ohne offenen Job (sollte `derive_status` nie zulassen).
  5. **Suche:** Items, deren Suchvektor leer ist, obwohl Inhalt existiert (Stichprobe).
- CLI in `cli.py`: `bag fsck [--sample 0.1] [--owner UUID] [--json]`, Exit-Code 0/1/2
  (ok/Warnung/kritisch), damit Cron und Monitoring es auswerten können.
- Optional im `MaintenanceLoop` (`maintenance.py`) mit kleiner Stichprobe; Ergebnis als
  Zeile in einer Tabelle `maintenance_run` (Zeit, Art, Befunde als JSON) für die
  Gesundheitsseite V-07.

**API/Schema.** Kein öffentliches API. Optional eine neue Tabelle `maintenance_run`
(Migration `0011_…` als `.py` + `.sql` wie üblich).

**Tests.** `tests/test_fsck.py`: Datei löschen → kritisch; ein Byte kippen → kritisch;
Waise anlegen (alt/neu) → nur alte gemeldet; Stichproben-Determinismus; Exit-Codes über
`main()` wie in `test_reprocess.py`. Kein Test darf etwas reparieren, was er nicht soll.

**Risiken.** I/O-Last beim Vollscan auf großen Taschen (Stichprobe und Drosselung);
Wettlauf mit laufenden Uploads (`.upload-*` und `min_age` wie bei `gc` respektieren).

**Offene ADR-Fragen.** Soll `fsck --repair` je etwas tun dürfen (z. B. ein beschädigtes
Objekt aus einem Export-Verzeichnis zurückholen)? Vorschlag: nein, nur berichten; Reparatur
ist Wiederherstellung (V-02).

### 16.3 V-08 Wiederaufnahme nach Neustart beweisen

**Ausgangslage.** Mehr als gedacht ist schon abgedeckt: `CLAIM_SQL` in `jobs.py` holt auch
`running`-Jobs mit abgelaufener `lease_expires_at` zurück; `finish` verwirft Ergebnisse
verlorener Leases („returns False when the lease was lost“); `tests/test_processing.py`
prüft das (`test_lease_expiry_recovery_and_stale_results_are_discarded`), und
`tests/test_integration.py` prüft Erfassen-Neustart-Wiederholen auf API-Ebene. Die
Lease-Dauer ist `job_lease_seconds` (Standard 300). README sagt bereits, dass ein
gestoppter Worker während des Backups sicher ist.

**Entwurf.** Was fehlt, ist der Beweis **mit echten Prozessen und Containern**:
- Erweiterung von `scripts/e2e.sh` um einen Abschnitt „kill test“ (oder ein eigenes
  `scripts/e2e-restart.sh`), das im e2e-Compose-Projekt mit `BAG_JOB_LEASE_SECONDS=5`
  läuft:
  1. 20 Dateien erfassen (PNG und PDF, damit Thumbnail- und PDF-Prozessoren arbeiten).
  2. `docker kill -s KILL` auf den Worker, während Jobs `running` sind (per SQL abwarten).
  3. `docker kill` auf die API mitten in einer Folge von Erfassungen mit festen
     `Idempotency-Key`s; danach dieselben Anfragen wiederholen.
  4. Beide Container starten, warten bis keine Jobs mehr offen sind.
  5. Prüfen: jedes Item genau einmal (Keys), alle `processing_run`s abgeschlossen, keine
     doppelten Thumbnails, `bag fsck` (V-01) ohne Befund.
- Dasselbe für den Datenbank-Container (Postgres-Neustart während Erfassung): der Client
  bekommt einen Fehler oder eine Bestätigung, nie beides; Wiederholung mit gleichem Key
  liefert dasselbe Item.

**API/Schema.** Keine.

**Tests.** Das Skript ist der Test; in CI als eigener Schritt nach `scripts/e2e.sh --browser`.

**Risiken.** Zeitabhängigkeit (Flakiness): mit SQL-Polling statt `sleep` arbeiten; kurze Lease
nur im Testprojekt setzen.

**Offene ADR-Fragen.** Keine; das Verhalten ist durch ADR-0008 festgelegt, der Test macht es
sichtbar.

### 16.4 S-06 Lieferkette absichern

**Ausgangslage.** Es gibt **keine** `.github/dependabot.yml`: nur die Sicherheitswarnungen
sind aktiv (diese Sitzung hat 30 davon abgebaut, PR #20 und #27). CI (`.github/workflows/ci.yml`)
nutzt Actions per Tag (`actions/checkout@v4`, `astral-sh/setup-uv@v6`, `actions/setup-node@v4`,
`actions/upload-artifact@v4`), `npm ci --no-audit`, und die Images bauen auf
`python:3.12-slim`, `node:22-alpine`, `nginx:1.27-alpine`, `postgres:17` ohne Digest.
`uv.lock` und `package-lock.json` sind eingecheckt, `uv sync --frozen` ist gesetzt.

**Entwurf.**
1. `.github/dependabot.yml` für `pip`/uv (Root), `npm` (`apps/web`), `github-actions` und
   `docker` (`deploy/compose`), wöchentlich, gruppiert (ein PR pro Ökosystem für Minor/Patch).
2. CI-Schritte `uv run pip-audit` (oder `uvx pip-audit` gegen den Lock-Export) und
   `npm audit --omit=dev --audit-level=high` als harte Prüfung; Dev-Abhängigkeiten als Warnung.
3. Actions auf Commit-SHA pinnen (Dependabot aktualisiert SHAs mit).
4. Basis-Images per Digest pinnen (`FROM python:3.12-slim@sha256:…`); Dependabot `docker`
   hält sie aktuell. Achtung: `scripts/e2e.sh` leitet für `E2E_CA_CERT` die `FROM`-Images ab
   und muss mit Digest-Referenzen umgehen können.
5. SBOM (`syft`) und Image-Signatur (`cosign`) erst, wenn Images irgendwo veröffentlicht
   werden; heute baut der Server selbst.

**API/Schema.** Keine.

**Tests.** CI selbst; einmalig prüfen, dass `scripts/e2e.sh` mit Digest-`FROM` und
`E2E_CA_CERT` funktioniert.

**Risiken.** PR-Flut (Gruppierung), Auto-Merge nur für Patch-Updates bei grüner CI, und nur,
wenn du das willst (AGENTS.md erlaubt Mergen nach grüner CI, aber Auto-Merge ist eine
Einstellungsfrage). npm 10.9 scheitert an manchen Baum-Updates (`edgesOut`, siehe PR #27),
Dependabot nutzt eigenes npm: beobachten.

**Offene ADR-Fragen.** Keine Architekturfrage; eine kurze Notiz im README-Abschnitt
„Tests“/„Deployment“ reicht.

### 16.5 V-02 Wiederherstellungsprobe

**Ausgangslage.** README „Deployment and backup“ beschreibt das Backup: API und Worker
stoppen, `pg_dump -Fc` > `bag.dump`, Storage-Volume per `tar` > `bag-storage.tar`, wieder
starten; Wiederherstellung per `pg_restore` in eine leere DB und Entpacken in ein leeres
Volume (UID 10001). Unabhängig davon gibt es `bag export` (ADR-0014) als
anwendungsneutrale Kopie. Ein Skript, das beides automatisiert *und prüft*, fehlt.

**Entwurf.**
- `scripts/backup.sh` (Server, von dir per Cron/Timer gestartet): genau die README-Befehle,
  plus Zeitstempel-Dateinamen, Prüfsummen-Datei, optional `restic backup` auf ein Ziel aus
  `.env`. Kurze Schreibpause, wie dokumentiert.
- `scripts/restore-drill.sh <bag.dump> <bag-storage.tar>`: startet ein Wegwerf-Compose-Projekt
  (wie `scripts/e2e.sh`, eigener Projektname und Ports, keine fremden Volumes), spielt Dump
  und Archiv ein, führt `bag migrate` (No-op oder Upgrade) und `bag fsck --sample 1.0` aus,
  vergleicht Zählungen pro Tabelle mit einer beim Backup geschriebenen `counts.json` und lädt
  drei zufällige Originale über die API herunter (Hash-Vergleich). Ende: `docker compose down -v`.
- Optional dieselbe Probe mit einem `bag export`-Verzeichnis über `bag import`.

**API/Schema.** Keine; nutzt `bag fsck` aus 16.2.

**Tests.** In CI: Backup und Probe gegen den e2e-Stack (kleine Datenmenge). Auf dem Server:
monatlich; das Ergebnis landet in `maintenance_run` (16.2) für die Gesundheitsseite.

**Risiken.** Plattenplatz für die Probe; Geheimnisse (`.env`, restic-Passwort) dürfen nicht
ins Repo und nicht in Logs. Deployment und Cron auf dem Server machst du (ich habe keinen
SSH-Zugriff); ich liefere Skripte und Befehle.

**Offene ADR-Fragen.** Backup-Format und -Ziel: `pg_dump` + `tar` (vollständig, schnell
zurückgespielt) gegenüber `bag export` (anwendungsneutral, langsamer); Aufbewahrungsregeln;
ob verschlüsselt (restic) Pflicht ist. Vorschlag: beide, mit `pg_dump`+`tar` als primärem
Weg.

### 16.6 S-02 Token-Scopes

**Ausgangslage.** `api_token` (Migration 0001) hat `id, owner_id, name, token_hash,
created_at, last_used_at, revoked_at`. `auth.authenticate` sucht per Hash und liefert
`Identity(owner_id, via="token")`; Rechte gibt es nicht: Jedes Token darf alles außer der
Token-Verwaltung (`session_only` in `api.py` erzwingt dafür eine Passwort-Sitzung). Die
Token-Liste in `tokens.tsx` zeigt `last_used_at` schon an.

**Entwurf.**
- Migration `0011_token_scopes`: `api_token.scopes text[] NOT NULL DEFAULT
  '{read,write}'` (bestehende Tokens behalten volle Rechte), `expires_at timestamptz NULL`;
  CHECK, dass `scopes` nur bekannte Werte enthält.
- Scopes, bewusst wenige: `capture` (nur `POST /api/v1/capture/*`), `read` (GET auf Items,
  Suche, Inhalte, Thumbnails, Links), `write` (Ändern, Löschen, Verknüpfen, Merken,
  Reprocess). Token-Verwaltung bleibt sitzungsgebunden.
- `Identity` bekommt `scopes: frozenset[str]`; eine Abhängigkeit `requires("read")` in
  `api.py` an jeder Route, Sitzungen haben alle Scopes. `authenticate` filtert zusätzlich
  `expires_at IS NULL OR expires_at > now()`.
- `TokenCreate` (`schemas.py`) und `tokens.tsx`: Auswahl „Nur einstecken (für Kurzbefehle,
  Erweiterung, Ordner-Wächter)“ als empfohlene Voreinstellung für neue Tokens; Ablaufdatum
  optional.
- `bag token create --scope capture` in `cli.py`.

**API/Schema.** Neue Felder in `TokenCreate`/`TokenResponse`; 403 mit klarer Meldung bei
fehlendem Scope. Export: `api_token` ist heute nicht im Export (ADR-0014), bleibt so.

**Tests.** Tabellengetriebener Test über **alle** Routen der App (aus `app.routes`
generiert), damit keine neue Route ohne Scope-Prüfung durchrutscht; ein `capture`-Token
bekommt auf `GET` 403, auch auf `/content` und `/thumbnail`.

**Risiken.** Gering, weil die Erfassungsantwort (`CaptureResponse`) nur `id`, `status`,
`processing_status` und `duplicate_of` enthält, keinen Inhalt: Ein `capture`-Token, das einen
bekannten `client_capture_id` wiederholt, erfährt höchstens eine Item-ID, die es ohne `read`
nicht öffnen kann. Größer ist das Risiko, eine Route beim Nachrüsten zu vergessen (daher der
generierte Routentest).

**Offene ADR-Fragen.** Scope-Namen und -Schnitt; ob die Idempotenz-Antwort für `capture`
die ID überhaupt nennen soll; Ablauf-Standard; ob Scopes je Sammlungen/Arten einschränken (Vorschlag: noch nicht).

### 16.7 C-08 iOS-Kurzbefehl

**Ausgangslage.** iOS Safari unterstützt keinen Web Share Target, die PWA kann also aus dem
Teilen-Menü nicht erreicht werden (ADR-0024/Geräte-Scope: iPhone ist Pflichtgerät). Die API
nimmt aber alles an, was ein Kurzbefehl senden kann:
- `POST /api/v1/capture/text` mit JSON `{content, user_note?, captured_at?}`,
- `POST /api/v1/capture/url` mit JSON `{url, user_note?, captured_at?}`,
- `POST /api/v1/capture/file` als multipart mit `file` und `metadata` (JSON-String),
- Header `Authorization: Bearer <token>` und optional `Idempotency-Key: <UUID>`.
Token-Anfragen brauchen keinen `X-Bag-Csrf`-Header (der gilt nur für Sitzungen).

**Entwurf.**
- Kurzbefehl „In die Tasche“ (Teilen-Menü-fähig, Eingabe: URLs, Text, Bilder, Dateien):
  verzweigt nach Eingabetyp, fragt optional „Ein Gedanke dazu?“ (leer erlaubt), erzeugt eine
  UUID für `Idempotency-Key`, sendet, zeigt „Gespeichert“ oder den Fehler. Bei Netzfehler
  mit *demselben* Key wiederholen.
- Im Repo: `clients/ios-shortcut/README.md` mit Schritt-für-Schritt-Anleitung und
  Screenshots, plus eine exportierte `.shortcut`-Datei (signiert per `shortcuts sign` auf
  einem Mac). Keine Token im Repo.
- Web-UI: Auf der Token-Seite ein Abschnitt „iPhone einrichten“ mit Link zur Anleitung, und
  ein Token mit Scope `capture` (16.6) als Voreinstellung.

**API/Schema.** Keine (Scopes aus 16.6 empfohlen, nicht nötig).

**Tests.** Ein API-Test, der genau die Anfragen des Kurzbefehls nachbaut (inkl. multipart mit
`metadata` und `Idempotency-Key`-Wiederholung), damit API-Änderungen den Kurzbefehl nicht
still brechen. Der Kurzbefehl selbst: Gerätetest auf dem iPhone (kann ich nicht ausführen).

**Risiken.** Kurzbefehl-Format ändert sich zwischen iOS-Versionen; Token liegt im Kurzbefehl
im Klartext (deshalb nur `capture`-Scope); große Videos über Mobilfunk (`max_upload_bytes`
Standard 50 MB).

**Offene ADR-Fragen.** Keine Architekturfrage, wenn S-02 umgesetzt ist.

### 16.8 C-01 Browser-Erweiterung

**Ausgangslage.** Die API hat **kein CORS** (keine `CORSMiddleware`, nginx setzt keine
CORS-Header), was für die Sicherheit richtig ist. Manifest-V3-Erweiterungen dürfen mit
`host_permissions` für die Bag-Origin trotzdem direkt anfragen (Firefox und Chromium). Der
Erfassungsvertrag ist derselbe wie in 16.7.

**Entwurf.**
- Neues Verzeichnis `apps/extension/` (TypeScript, gemeinsam mit `apps/web` nur Typen aus
  `api.ts`, kein Preact nötig): Hintergrund-Service-Worker, Optionsseite (Bag-URL und Token,
  gespeichert in `chrome.storage.local`), Kontextmenü „In die Tasche“ für Seite, Link,
  Auswahl, Bild; Tastenkürzel über `commands`.
- **Auswahl** wird als Text-Item mit `user_note`-Feld „Zitat aus <Titel>“ gespeichert *und*
  die Seiten-URL als URL-Item; beide verknüpft über `PUT /api/v1/items/{id}/links/{other}`
  (ADR-0030, `related_to`). Ein Retry nutzt dieselben `Idempotency-Key`s.
- **Bild:** Die Erweiterung lädt das Bild selbst (mit den Cookies des Nutzers, also auch
  hinter Login) und sendet es als Datei; der Server muss nichts abrufen.
- Berechtigungen minimal: `contextMenus`, `storage`, `activeTab`, optionale
  `host_permissions` nur für die eingetragene Bag-Origin (zur Laufzeit angefragt).

**API/Schema.** Keine für die Grundfunktion. Später „ganze Seite archivieren“ (P-01) braucht
ein ADR.

**Tests.** Unit-Tests (vitest) für das Aufbauen der Anfragen; Playwright kann Chromium mit
geladener Erweiterung starten (`launchPersistentContext` mit `--load-extension`) und gegen
den e2e-Stack speichern. Firefox: `web-ext lint` in CI.

**Risiken.** Token in `storage.local` (deshalb `capture`-Scope); Store-Veröffentlichung
(Chrome Web Store, AMO) ist optional, Selbst-Installation geht unsigniert nur eingeschränkt
(Firefox verlangt Signatur, auch für selbst verteilte Erweiterungen).

**Offene ADR-Fragen.** Verteilung (Store vs. selbst signiert); ob „Auswahl + Link
verknüpfen“ automatisch passieren darf (Vorschlag: ja, weil der Nutzer beides in *einer*
Geste eingesteckt hat; die Spec verbietet nur automatische Gruppierung von Feed-Items, nicht
das Verknüpfen auf ausdrücklichen Wunsch).

### 16.9 C-03 Kommandozeile für Menschen

**Ausgangslage.** `bag` (`cli.py`, `[project.scripts] bag = "bag.cli:main"`) ist ein
**Server-Admin-Werkzeug**: Es spricht direkt mit der Datenbank (`migrate`, `serve`,
`worker`, `token`, `export`, `import`, `reprocess`, `purge`, `gc`). Ein Nutzer-Client über
HTTP fehlt; das Server-Paket hat keine HTTP-Client-Bibliothek (`fetch.py` nutzt
`http.client` aus der Standardbibliothek).

**Entwurf.**
- Eigener, kleiner Client unter `clients/cli/` als eigenes Paket, Befehl **`bagc`** (oder
  `bag-client`), um den Namenskonflikt mit dem Server-`bag` zu vermeiden. Nur Standardbibliothek
  (`urllib.request`, `json`, `mimetypes`), damit `pipx install` ohne Abhängigkeiten geht.
- Konfiguration in `~/.config/bag/client.toml` (URL) und das Token im Schlüsselbund über
  `secret-tool`/Keychain, ersatzweise Datei mit Rechten `0600`; Umgebungsvariable
  `BAG_TOKEN` für Skripte.
- Befehle: `bagc add <datei|url|->` (stdin = Text), `--note`, `--captured-at`;
  `bagc find <anfrage> [--kind] [--json]`; `bagc get <id> [-o datei]`; `bagc open <id>`
  (öffnet die Web-Ansicht). Jeder `add` erzeugt einen `Idempotency-Key` und wiederholt bei
  Netzfehlern bis zu dreimal mit demselben Key.
- Ausgabe: menschenlesbar, mit `--json` maschinenlesbar.

**API/Schema.** Keine.

**Tests.** pytest gegen die `TestClient`-App (über einen kleinen Transport-Adapter) für
alle Befehle; Wiederholungslogik mit simuliertem Verbindungsabbruch; ein e2e-Schritt in
`scripts/e2e.sh`, der `bagc add` gegen den echten Stack ausführt.

**Risiken.** Zwei Pakete im Repo (Versionierung, CI-Schritte); Namensverwechslung (deshalb
`bagc`).

**Offene ADR-Fragen.** Name; Speicherort des Tokens; ob der Client eine eigene Release-Spur
bekommt (Releases brauchen laut AGENTS.md eine ausdrückliche Anfrage).

### 16.10 V-03 Offline-Ausgangskorb für alle Erfassungen

**Ausgangslage.** Zwei Mechanismen existieren:
- **Geteilte Inhalte** parkt `public/sw.js` im Cache `bag-share` als Batch (`/shared/<batch>/…`),
  `share-store.ts` speichert sie mit abgeleiteten, stabilen Keys (`derivedKey`), auch über
  Neuladen hinweg; `pending.tsx` listet offene Batches. Browser-Tests seit PR #25.
- **Normale Erfassungen** im Formular nutzen `CaptureKeys` (`retry.ts`): stabile Keys pro
  Nutzlast, aber **nur im Speicher** (`Map`); nach einem Neuladen ist der Key weg, und der
  eingegebene Text auch.

**Entwurf.**
- Erfassungen aus dem Formular laufen durch denselben Batch-Speicher wie geteilte Inhalte:
  Beim Tippen auf „In die Tasche“ wird zuerst ein Batch geschrieben (Text/URL/Dateien +
  Notiz + `created_at`), dann gesendet; bestätigte Teile werden entfernt (wie
  `saveBatch`). Damit erben sie Wiederholung mit gleichen Keys, die Liste „Noch nicht
  gespeichert“ und die Neuladen-Festigkeit.
- Speicher: Cache Storage wie heute (funktioniert auch ohne Service-Worker-Kontrolle aus der
  Seite) oder IndexedDB; Vorschlag: bei Cache Storage bleiben, weil `share-store.ts` es schon
  robust nutzt (Meta-Eintrag zuletzt, Teilausfälle, gleichzeitiges Speichern).
- Automatisches erneutes Senden bei `online`-Ereignis, beim Öffnen der App und (wo
  verfügbar) über Background Sync aus dem Service Worker; sichtbarer Zähler
  „3 warten auf Verbindung“.
- Nichts wird je ohne Rückfrage verworfen (gleiche Regel wie heute, `DISCARD_CONFIRMATION`).

**API/Schema.** Keine; die Server-Idempotenz (`client_capture_id`, ADR-0001) trägt alles.

**Tests.** vitest mit `FakeCaches`/`FakeServer` aus `test-support.ts` (verlorene Antwort,
Neuladen zwischen Senden und Antwort, zwei Tabs gleichzeitig); Playwright mit
`context.setOffline(true)`: tippen, speichern, neu laden, online gehen, genau ein Item.

**Risiken.** Speicher-Kontingent und Räumung durch den Browser (Safari löscht
Script-Speicher nach 7 Tagen ohne Nutzung, außer bei installierter PWA): sichtbar warnen,
nie still verlieren; zwei offene Tabs (die bestehende Serialisierung in `saveBatch` hilft);
große Dateien offline (Größenlimit für den Korb).

**Offene ADR-Fragen.** Einheitliches Batch-Format für Formular und Teilen (Versionierung
des Meta-Eintrags); Aufbewahrung unbestätigter Erfassungen (Vorschlag: unbegrenzt, nur
manuelles Verwerfen); Background Sync ja/nein (nur Chromium).

### 16.11 Abhängigkeiten zwischen den Skizzen

```text
Q-01 ──┐
V-01 ──┼──> V-02 (Probe nutzt fsck und Rundreise-Vergleich)
V-08 ──┘
S-06 (unabhängig, sofort)
S-02 ──> C-08, C-01, C-03 (Tokens mit Scope capture)
V-03 (unabhängig; teilt Code mit dem Teilen-Pfad)
```

Vorgeschlagene Reihenfolge innerhalb der Wellen: **S-06 → Q-01 → V-01 → V-08 → V-02**, dann
**S-02 (ADR) → C-08 → V-03 → C-03 → C-01**. C-08 vor C-01, weil das iPhone im aktuellen
Geräte-Scope ist und heute gar keinen Teilen-Weg hat.

---

*Geschrieben aus Liebe zu einem Werkzeug, das nichts vergisst und niemanden verwaltet.*
