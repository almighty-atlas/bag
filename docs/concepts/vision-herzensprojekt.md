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

Jede Idee hat eine ID (z. B. **V-03**), damit man in Issues, ADRs und Gesprächen darauf
verweisen kann.

---

## 1. Vertrauen: Die Tasche verliert nie etwas

Bevor irgendetwas glänzt, muss die Tasche *vertrauenswürdiger als der eigene Kopf* sein. Das
ist die Grundlage, auf der alles andere steht.

### V-01 Integritätsprüfung `bag fsck` · M · ★★★ · frei
**Was:** Ein CLI-Befehl (und später ein nächtlicher Job), der prüft, dass jedes Item, das einen
Blob referenziert, diesen Blob auch hat, dass der SHA-256 des Blobs noch zum Inhalt passt
(„Bitrot-Scrubbing“), dass keine Jobs ewig hängen und dass Such-Vektoren zum Item passen.
**Warum:** Content-addressed Storage (ADR-0003) macht das billig, und eine Festplatte, die
leise kippt, merkt man sonst erst, wenn das Steuer-PDF fehlt.
**Wie:** `bag fsck [--repair] [--sample 5%]` mit JSON-Report; `maintenance.py` kennt schon
Purge/GC, dort einhängen; Ergebnis als Metrik und auf einer „Gesundheit“-Seite (V-07).

### V-02 Backup, das man wirklich zurückspielt · M · ★★★ · ADR
**Was:** Ein dokumentierter, getesteter Weg „Server tot → alles wieder da“, inklusive
automatischer **Wiederherstellungsprobe**: Ein CI-Job oder ein monatlicher Job auf dem Server
spielt das letzte Backup in eine Wegwerf-Instanz und vergleicht Item-Anzahl, Hashes und eine
Stichprobe von Suchtreffern.
**Warum:** Ein Backup, das nie zurückgespielt wurde, ist eine Hoffnung, kein Backup.
**Wie:** Export (ADR-0014) und `pg_dump` + Blob-Verzeichnis per restic/borg; `scripts/restore-drill.sh`;
die e2e-Infrastruktur (Compose-Projekt mit eigenem Namen) lässt sich dafür wiederverwenden.

### V-03 Offline-Ausgangskorb für alle Erfassungen · L · ★★★ · ADR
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
**Was:** Ein e2e-Test, der mitten im Verarbeiten den Worker und die API hart beendet und prüft,
dass jeder Job mit Lease (ADR-0008) wieder aufgenommen wird und nichts doppelt entsteht.
**Warum:** Steht implizit im TODO als offener Zuverlässigkeitspunkt; ist billig zu testen.

---

## 2. Erfassen: von überall, in einer Bewegung

### C-01 Browser-Erweiterung · L · ★★★ · frei (Spec §3.5)
**Was:** Firefox/Chromium-Erweiterung: Seite, Link, Markierung oder Bild per Rechtsklick oder
Tastenkürzel einstecken, optional mit einem Gedanken. **Markierter Text wird als Zitat mit
Quell-URL gespeichert** und automatisch mit dem Link-Item verknüpft (ADR-0030).
**Warum:** Der Browser ist der Ort, an dem die meisten Dinge gefunden werden.
**Wie:** Manifest V3, nur `activeTab` + Kontextmenü, Token mit Scope „nur erfassen“ (S-02).
Optional: „ganze Seite archivieren“ schickt das gerenderte DOM mit (P-01), damit auch
Seiten hinter Login bewahrt werden, ohne dass der Server Zugangsdaten braucht.

### C-02 Linux Shared Shelf (Phase 4) · XL · ★★★ · Freigabe
**Was:** Wie geplant: DMS-Popout unter Niri, Drop-Zone, Paste, globales Tastenkürzel, zuletzt
Eingestecktes zum Wieder-Herausziehen.
**Wunsch obendrauf:** Ziehen *aus* der Shelf in jede App liefert die Originaldatei, nicht einen
Link, und zwar mit dem ursprünglichen Dateinamen.

### C-03 `bag` als Kommandozeilen-Werkzeug für Menschen · M · ★★ · frei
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
**Was:** Eine fertige, signierbare iOS-Kurzbefehl-Vorlage „In die Tasche“ (Share-Sheet,
Zwischenablage, Diktat), die mit einem Erfassungs-Token die API ruft. Unter Android eine
Schnelleinstellungs-Kachel über die TWA.
**Warum:** iOS kennt keinen Web Share Target. Ein Kurzbefehl schließt diese Lücke heute schon.

### C-09 Importe aus der alten Welt · L · ★★★ · frei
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
**Was:** Tesseract lokal (deu+eng) für Bilder und für PDFs ohne Textebene. Ergebnis als
abgeleiteter, durchsuchbarer Text mit Provenienz `ocr`; Original unverändert.
**Warum:** Screenshots, Fotos von Schildern, gescannte Briefe sind heute „stumm“ für die Suche.
Das ist vermutlich der größte einzelne Gewinn beim Wiederfinden.
**Hinweis:** Klassisches OCR ist kein generatives KI-Feature; ich würde trotzdem per ADR klären,
ob es unter die Phase-6-Freigabe fällt. Speicher- und Zeitlimits wie bei Thumbnails (ADR-0023:
eigener Kindprozess, 1-GiB-Grenze).

### P-05 Mehr Formate verstehen · M · ★★ · frei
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
**Was:** `steuer kind:pdf tag:2025 site:elster.de vor:2026-01 nach:2025-06 ist:gemerkt
hat:notiz`, plus Auto-Vervollständigung im Suchfeld. Einsteiger merken nichts davon.
**Warum:** Spec §8: strukturierte Filter sind Teil der Suche; im UI fehlt die schnelle
Eingabe.
**Wie:** Kleiner Parser in `search.py`, Tokens, die nicht passen, bleiben Volltext; Tests mit
Hypothesis (Q-02), damit kein Eingabestring je einen 500er erzeugt.

### F-02 Gespeicherte Suchen als „intelligente Sammlungen“ · S · ★★ · frei
**Was:** Jede Suche speicherbar und in der Navigation anpinnbar („Alle Rechnungen“ =
`kind:pdf rechnung`).
**Warum:** Ordnung ohne Ordner, ganz im Sinne von Prinzip 5.

### F-03 Zeitstrahl und Kalender-Heatmap · M · ★★ · frei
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
**Was:** Neben den Treffern Zähler nach Art, Jahr, Tag und Website, anklickbar als Filter.
**Warum:** Bei 300 Treffern ist „davon 12 PDFs aus 2024“ der schnellste Weg.

### F-09 Suchqualität messen statt raten · S · ★★ · frei
**Was:** Ein kleiner Satz „goldener Anfragen“ mit erwarteten Treffern (aus anonymisierten
Testdaten), der in CI läuft und Ranking-Änderungen sichtbar macht (Recall@10, MRR).
**Warum:** Jede Suchänderung (ADR-0022/25/26/29) war bisher Handarbeit; ein Messwerkzeug macht
mutige Verbesserungen möglich, ohne Rückschritte.

---

## 5. Ordnen, Verbinden, Wiederbegegnen

### O-01 Rückverweise aus Notizen · M · ★★★ · ADR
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
**Was:** Embeddings mit einem kleinen lokalen Modell (z. B. ein mehrsprachiges
Sentence-Transformer-Modell auf CPU), gespeichert in `pgvector`; Hybrid-Ranking wie in Spec
§8.2 skizziert, ohne Änderung des Client-Vertrags.
**Warum:** „das Ding über Passwort-Rotation“ findet auch den Artikel, der „Credential Rollover“
heißt.

### A-02 Ähnliche Items · M · ★★ · Freigabe
**Was:** Im Detail „Ähnlich zu diesem“, als *Vorschlag* zum Verknüpfen, nie automatisch.
**Warum:** Verknüpfen wird zum Ein-Klick-Akt.

### A-03 Fragen an die eigene Tasche · L · ★★★ · Freigabe
**Was:** „Was habe ich in den letzten drei Monaten über Authentifizierung gesammelt?“ (Spec
§19). Antwort **immer mit Quellen-Items** als Belege; ohne Beleg keine Behauptung.
**Wie:** RAG über die Hybrid-Suche; Anbieter austauschbar (lokal via Ollama/llama.cpp oder ein
Cloud-Modell mit ausdrücklicher Einwilligung pro Anfrage, sichtbar markiert, was das Gerät
verlässt).

### A-04 Bag als MCP-Server · M · ★★★ · Freigabe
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
**Was:** Tokens mit Rechten: `capture` (nur einstecken), `read`, `admin`; optional auf
Item-Arten oder Sammlungen beschränkt; Ablaufdatum; „zuletzt benutzt“ in der Token-Liste.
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

### Welle 1 — „Ich kann ihr blind vertrauen“ (jetzt möglich, ohne Freigaben)
1. **Q-01** Export-Import-Rundreise im großen Maßstab
2. **V-01** `bag fsck` mit Bitrot-Prüfung
3. **V-08** Neustart-Test für Worker und API
4. **S-06** Lieferkette (Renovate, Audit in CI, gepinnte Digests)
5. **V-02** Wiederherstellungsprobe als Skript (ADR für das Backup-Format)

### Welle 2 — „Sie ist überall in einer Bewegung erreichbar“
6. **S-02** Token-Scopes (ADR), denn alles Folgende braucht sie
7. **C-08** iOS-Kurzbefehl (das iPhone ist im aktuellen Geräte-Scope!)
8. **C-01** Browser-Erweiterung
9. **C-03** `bag`-CLI für Menschen
10. **V-03** Offline-Ausgangskorb für alle Erfassungen (ADR)
11. **C-02** Linux Shared Shelf, wie in Phase 4 geplant

### Welle 3 — „Ich finde alles wieder, auch Ungefähres“
12. **P-04** OCR (ADR, Freigabefrage klären)
13. **F-06** Treffer mit Seitenzahl im PDF
14. **F-01** Suchsprache + **F-08** Facetten + **F-02** gespeicherte Suchen
15. **F-03** Zeitstrahl und „Heute vor einem Jahr“
16. **F-09** Suchqualität messen

### Welle 4 — „Sie bewahrt die Welt, wie ich sie gesehen habe“
17. **P-01** vollständige Seitenarchive (ADR, sicherheitskritisch)
18. **P-02** Link-Wächter
19. **C-09** Importe aus Pocket/Keep/Lesezeichen
20. **C-05** E-Mail an die Tasche

### Welle 5 — „Sie hilft mir denken“ (nach Freigabe)
21. **O-04** Wiedervorlage
22. **O-01** Rückverweise aus Notizen
23. **A-04** MCP-Server (lesend)
24. **A-01** lokale semantische Suche
25. **A-03** Fragen an die Tasche mit Belegen

---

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

1. **Wofür nutzt du die Tasche heute am meisten?** Links, Dateien oder Gedanken? (Bestimmt, ob
   Welle 3 oder Welle 4 zuerst kommt.)
2. **Fällt OCR für dich unter „KI“ und damit unter die Phase-6-Freigabe?** (P-04 ist der größte
   Hebel fürs Wiederfinden.)
3. **Soll die Tasche je von anderen Menschen benutzt werden** (Familie, Open Source)? Dann
   werden i18n (U-06), Installation (B-01) und Teilen (S-07) wichtiger.
4. **Wie wichtig ist dir das iPhone gegenüber dem Linux-Desktop** für die nächsten Monate?
   (C-08 vs. C-02.)
5. **Darf ein lokales Modell auf deinem Server laufen** (CPU/RAM-Budget)? Das entscheidet, ob
   A-01/C-06 realistisch sind.

---

*Geschrieben aus Liebe zu einem Werkzeug, das nichts vergisst und niemanden verwaltet.*
