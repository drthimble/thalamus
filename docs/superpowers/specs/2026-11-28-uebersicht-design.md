# Thalamus: Seite Übersicht (mit Begleit-Apps) — Design

**Datum:** 2026-11-28
**Status:** Im Brainstorming mit dem Nutzer abgestimmt; wartet auf die Freigabe des Nutzers.
**Stand:** Thalamus `v2/develop` `dbecdf8`. Spine `develop` `25de665`. Dr.Thimble `main` `3db0af8`.
**Größe:** kleine Änderung (kurzes Design).

Markierungen: **(Nutzer)** = vom Nutzer entschieden, **(Claude)** = Claudes Entscheidung, vom Nutzer nicht
widersprochen.

## 1. Worum es geht

Thalamus öffnet heute auf **Quellen** (`HOME = "/sources"`); eine Seite, die zuerst sagt, ob alles läuft, gibt es
nicht. Die Seite **Log** trägt oben drei Kacheln (Quellen nach Zustand, Probleme 24 h, Aufrufe heute/gestern) und ist
damit eine halbe Übersicht. Thalamus bekommt eine Übersicht nach Spines Vorbild, mit eigenem Inhalt **(Nutzer)**:
was läuft, gibt es Probleme, wie viele User, Gruppen und Quellen eingerichtet sind.

Spine fragt beim Öffnen „Was hat der letzte Lauf gemacht?“, Thalamus „Läuft er, kommen die Agenten an alles heran,
wer ist eingerichtet?“: Thalamus ist ein Server, der wartet.

## 2. Ziele, Nicht-Ziele, Anti-Ziele

**Ziele**

- Neue Seite **Übersicht** (`/overview`), erster Eintrag der Seitenleiste, Startseite (`HOME`) **(Nutzer: Weg A)**.
- Die drei Kacheln ziehen vom Log auf die Übersicht; das Log behält nur die Details **(Nutzer: Weg A)**.
- Karte **Begleit-Apps** symmetrisch zu Spines Karte, mit einer Zeile für Spine **(Nutzer)**.
- Eine Regel für Begleit-Apps, die auch die dritte App (Colliculus, der News-Radar) später erfüllt, festgehalten in
  Dr.Thimbles Vertrag **(Nutzer fragte danach; Regel Claude)**.

**Nicht-Ziele**

- **Kein Stoppen von Spine aus Thalamus** **(Nutzer)**: „Spine ist etwas wie eine Basis.“ Zudem bricht
  `spine-app --quit` ein laufendes Aktualisieren ab, und Thalamus sieht nicht, ob Spine gerade arbeitet.
- Kein Schalter „Spine mit Thalamus starten“: Die Zeile hängt am `include` der `spine.toml` **(Nutzer stimmte zu)**.
- Keine Zeile für Colliculus, solange es ihn nicht gibt.
- Keine Anzeige „Token heute aktiv“: Ohne `[server] log_queries` hält das Aufruf-Log bewusst nicht fest, wer fragt
  (operations.md, „Call log“). Die Kachel zählt, was eingerichtet ist **(Claude)**.
- Keine Änderung an Spines Code oder Spines Karte.

**Anti-Ziele**

- Dieselbe Zahl an zwei Stellen (Weg B wurde deshalb verworfen).
- Eine Übersicht, die beim Laden spürbar wartet, weil sie Spine fragt.

## 3. Wege

- **A. Neue Seite als Startseite, Kacheln ziehen vom Log um** — gewählt **(Nutzer)**. Jede Zahl an einer Stelle; die
  Übersicht fasst zusammen, die Seiten gehen ins Detail, wie in Spine.
- **B. Neue Seite, Log unverändert** — weniger Arbeit, aber die Kacheln stehen doppelt und müssen künftig an zwei
  Stellen gepflegt werden.
- **C. Log zur Übersicht ausbauen** — die wenigsten Seiten, aber Zustand, Einrichtung, Begleit-Apps und lange
  Aufruflisten auf einer Seite; das Log verliert seinen klaren Zweck.

## 4. Die Seite Übersicht

Kopf: Titel „Übersicht“ und das Datum wie in Spine. Darunter, wie heute auf Quellen und Log: die Warnungen des Live-
Stands (`stand.warnings`, `rights_warnings`) **(Claude)**.

**Kacheln** (die `stats` aus `base.css`, wie im Log):

1. **Quellen** — unverändert aus dem Log: Anzahl, nach Zustand (Fehler und „nicht erreichbar“ rot), letztes Neuladen.
   Die Zahl verlinkt auf `/sources`.
2. **Probleme (24 h)** — unverändert aus dem Log: Fehler · Warnungen. Verlinkt auf `/log#problems`.
3. **Aufrufe heute** — unverändert aus dem Log: heute, gestern. Verlinkt auf `/log#amount`.
4. **Zugang** — neu: „N User · N Gruppen · N Tokens“, je mit Link auf `/users` (Tab Nutzer bzw. Gruppen) und
   `/access`. Gezählt aus der Datenbank der Instanz.

**Karte Endpunkt** **(Claude)**:

- Die Adresse, unter der Clients `/mcp` erreichen: `http://<public_host oder 127.0.0.1>:<port>/mcp`, wie die
  Snippets auf Zugang sie bilden, mit Kopierknopf.
- Erreichbarkeit nach `[server] host`: „nur dieser Rechner“ (`127.0.0.1`) oder „im Netz erreichbar“ (`0.0.0.0`);
  weicht die Datei vom laufenden Stand ab, der vorhandene Chip „Neustart nötig“.
- Bei `[server] log_queries` der Hinweis „Anfragen werden protokolliert“ (der Hinweis bleibt auch auf dem Log, wo die
  Aufrufliste steht).
- Ein Link „Client anbinden“ auf `/access`.

**Karte Begleit-Apps** (§5).

Die Übersicht liest nur; sie ändert nichts an Datei oder Datenbank. Die Logs liest sie wie das Log in einem Thread,
abseits der Schleife von `/mcp`.

## 5. Begleit-Apps

**Regel für jede Begleit-App** (Spine heute, Colliculus später; gilt in beiden Richtungen) **(Claude)**:

1. **Installiert:** Ihr Programm liegt im Ordner des eigenen Programms (uv tool bin), sonst auf `PATH` — wie
   `find_spine_app` heute.
2. **Gehört dazu:** Spine über das `include` einer `spine.toml` in `thalamus.toml`. Eine App ohne Verbindung in der
   Konfiguration: ihre Standard-Instanz (Aufruf ohne `--config`).
3. **Läuft:** `<app> --url [--config …]` endet mit 0 und druckt die Start-URL; 1 heißt „läuft nicht“.
4. **Starten:** `<app> [--config …] --no-browser`, abgelöst (eigene Session bzw. Prozessgruppe), blockiert, solange
   die App läuft. Läuft sie schon, startet sie keinen zweiten Server, öffnet nichts und endet mit 0.
5. **Stoppen:** `<app> --quit` — gehört zum Vertrag (Dr.Thimbles Installer nutzt es), Thalamus bietet es für Spine
   nicht an (§2).

**Zeile Spine** (nur solange `thalamus.toml` eine `spine.toml` einbindet; ohne sie fehlt die Karte, wie heute der
Eintrag in der Seitenleiste):

- „**Spine**: sammelt deine Chats und schreibt die Wikis und Banken“ (Wortlaut beim Bauen, en und de).
- **Spine läuft.** → **Öffnen ↗** (die vorhandene Route `GET /spine`, neuer Tab).
- **Spine läuft nicht oder antwortet nicht.** → **Starten**: `spine-app --config <spine.toml> --no-browser`
  abgelöst, Ausgabe angehängt an `<Instanz>/logs/spine.log`; danach fragt die Zeile `--url`, bis Spine antwortet
  (höchstens 20 s). Solange: **Spine startet …** ohne Knopf, die Zeile lädt sich jede Sekunde neu. Ein Start, der
  scheitert, zeigt die letzten Zeilen von `spine.log` in der Zeile („keine Ausgabe, siehe logs/spine.log“, wenn leer).
- **Spine ist nicht installiert.** ohne Knopf, wenn `spine-app` fehlt.
- Beenden von Thalamus beendet Spine nie (abgelöster Prozess).
- Ein zweiter Start, während Spine schon läuft (Doppelklick, Start über Dr.Thimble dazwischen), ist harmlos:
  `spine-app` endet mit 0 und „already running“; die Zeile zeigt danach „läuft“ (geprüft in Spines
  `launcher.py:109`).

**Die Zeile lädt getrennt** (htmx, `GET /overview/companions`), damit die Seite nicht auf `spine-app --url` (bis 3 s)
wartet **(Claude)**. Spine fragt Thalamus beim Laden synchron; der Unterschied ist bewusst und betrifft nur die
Wartezeit.

Das Starten übernimmt Spines Muster aus `spine_app/thalamus.py` (abgelöster Start, Warten bis `--url` antwortet,
Ende der Logdatei bei Fehlschlag), angepasst an Starlette und asyncio; das Formular „Starten“ geht durch den
`WebGuard` wie jedes andere.

## 6. Die Seite Log danach

Ohne die drei Kacheln. Es bleiben: Hinweis „Anfragen werden protokolliert“, Hinweise auf unlesbare Logs, ein Satz
Hilfe (umformuliert: „Die Zusammenfassung steht auf der Übersicht“), Karte Probleme, Karte Umfang, mit `log_queries`
die Karte Aufrufe. Die Warnungen des Live-Stands ziehen auf die Übersicht **(Claude)**; auf Quellen bleiben sie.

## 7. Was sich in den anderen Repos ändert

- **Dr.Thimble, README, „The contract with Spine and Thalamus“:** die Regel aus §5 als gemeinsamer Vertrag für
  Begleit-Apps; neu für Spine: Thalamus ruft `spine-app --config <spine.toml> --no-browser` auf (bisher nur `--url`),
  und ein zweiter Start mit `--no-browser` endet mit 0 und öffnet nichts.
- **Spine, `docs/app.md`:** im Absatz zu `--url` ergänzen, dass Thalamus Spine damit auch startet. Kein Code.
- **Thalamus, `docs/app.md`:** Seite Übersicht beschreiben, Log anpassen, Abschnitt „Spine and Dr.Thimble“ um den
  Start ergänzen.

Keine Versionsnummern ändern; die setzt der Nutzer bei Releases.

## 8. Dem Bauenden überlassen

- Genaue Texte (en, de) im Ton der vorhandenen Kataloge.
- Ob die Kachel-Logik aus `log.py` in ein gemeinsames Modul zieht oder die Übersicht sie importiert.
- Ob die Übersicht die Logs bei jedem Laden ganz liest (wie das Log heute) — bei 10 MB-Rotation unkritisch.
- Tests: Übersicht ohne Quellen, mit Fehlerquelle, mit und ohne `include` von `spine.toml`, Spine nicht installiert,
  läuft, läuft nicht, Start gelingt, Start scheitert; Log ohne Kacheln; `/` führt auf `/overview`.
