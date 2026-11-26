# Thalamus Plan 20: Oberfläche Runde 2 (Spines Muster, eine Wiki-Adresse, Hermes, skalierbare Nutzer) — Design

**Datum:** 2026-11-26
**Status:** Im Brainstorming mit dem Nutzer abgestimmt; wartet auf die Freigabe des Nutzers.
**Stand:** Thalamus `origin/v2/develop` `51f08de` (nach Plan 19 und dem Local-Network-Hinweis). Spine
`knowledge-pipeline` `v2/develop` `dfc49e4`.
**Vorgänger:** `2026-11-25-v2-oberflaeche-config-design.md` (V2-Design, gemeinsamer Vertrag §5.2/§6, Rechte §5.5),
`2026-11-26-plan-19-oberflaeche-log-design.md` (Seite Quellen in Spines Zeilen und Chips).

Markierungen: **(Nutzer)** = vom Nutzer entschieden, **(Claude)** = Claudes Entscheidung, vom Nutzer nicht
widersprochen.

## 1. Worum es geht

Rückmeldung des Nutzers zu `thalamus app` (2026-11-26). Insgesamt gefällt ihm die Oberfläche schon deutlich besser;
offen sind:

1. **Eine Wiki-Verbindung fragt nach Webadresse und Klon-Adresse.** Das ist doppelt. Beide Felder stehen im
   gemeinsamen Vertrag `[wikis.<n>]` und deshalb in beiden Apps (Thalamus: „Webadresse des Repositorys“ und
   „Klon-Adresse“; Spine: „Adresse des Repositorys (web_url)“ und „Klon-URL (repo_url)“). In der echten `spine.toml`
   des Nutzers ist `repo_url` gleich `web_url` (ohne `.git`).
2. **Neue Einträge brauchen in Thalamus eine eigene Seite, ohne „Abbrechen“.** In Spine gefällt das Anlegen besser:
   Das Formular klappt in der Karte auf.
3. **Seite Zugänge:** „Claude Code anbinden“ ist blau, die anderen grau (das Template färbt den ersten Knopf,
   `loop.first`, ohne inhaltlichen Grund). Es kommen weitere Clients dazu, als nächstes **Hermes Agent**.
4. **Seite Nutzer & Gruppen:** `@all` und `@included` sind aus dem Text nicht verständlich. Beim neuen Nutzer
   brauchen Name, E-Mail und Admin keine drei Zeilen. Jeder Nutzer und jede Gruppe ist eine eigene Klappkarte, das
   skaliert nicht auf 100 Nutzer und ein Dutzend Gruppen.
5. **Seite Quellen:** In einer Quelle soll man eine Verbindung wählen, die es noch nicht gibt. Die Karte Verbindungen
   steht unter den Quellen.

Grund hinter allem: Die App ist für Menschen ohne Server-Hintergrund gedacht. Spine hat mehr Optimierungsrunden
hinter sich; Thalamus übernimmt sein Muster überall, wo es keinen guten Grund gibt, es anders zu machen **(Nutzer)**.
Die Apps unterscheiden sich funktional und dürfen deshalb vor allem in der Aufteilung abweichen **(Nutzer)**.

## 2. Ziele, Nicht-Ziele, Anti-Ziele

**Ziele**

- Eine Wiki-Verbindung hat **eine** Adresse, die https-Webadresse des Repositorys, in beiden Apps **(Nutzer)**. Code
  und Oberfläche werden dadurch einfacher.
- Anlegen und Bearbeiten geschehen in Thalamus wie in Spine inline in der Karte, mit Speichern und Abbrechen; die
  eigenen Formularseiten entfallen.
- Die Seite Quellen ist in Tabs geteilt wie Spines Einstellungen; Verbindungen kommen vor Quellen **(Nutzer)**.
- Zugänge: ein Dropdown der Client-Arten mit „Erstellen“ daneben; Hermes Agent als neue Art **(Nutzer)**.
- Nutzer & Gruppen skaliert auf ~100 Nutzer und ~12 Gruppen **(Nutzer)**.
- Rechte zum Lesen: „Alle Quellen“ oder eine Auswahl; `@included` entfällt **(Nutzer)**.

**Nicht-Ziele**

- **Klonen über SSH** und eine abweichende Klon-Adresse (etwa ein interner Hostname im Container) **(Nutzer)**. Der
  einzige echte Fall, eine Forge mit abgeschaltetem Git über https (GitLab „Only SSH“, Forgejo `DISABLE_HTTP_GIT`),
  lässt sich später mit einem optionalen Schlüssel nachrüsten.
- **Die Quellenauswahl bei ~50 Quellen** (Rechte, Listen). Kommt später **(Nutzer)**. Heute gibt es Quellen aus
  eingebundenen Dateien nur bei lokaler Installation, und dort sind es wenige.
- Spines Aufteilung „eine Karte je Art, Verbindung und Senke in einem Formular“ (Ansatz B, §4) **(Nutzer)**.
- Neue Funktionen der Seiten über das hier Genannte hinaus.

**Anti-Ziele** (wäre ein Fehlschlag, auch wenn es technisch läuft)

- Eine bestehende Arbeitskopie von Spine wird neu geklont oder verworfen (lokale, ungepushte Commits gingen verloren).
- Die beiden Apps lesen `[wikis.<n>]` wieder unterschiedlich.
- Eine Seite braucht JavaScript, um zu funktionieren (beide Apps kommen heute für Formulare ohne aus: `details`,
  Links, POST).
- Ein Token oder ein Geheimnis erscheint nach dieser Runde öfter auf dem Schirm als vorher (das Token weiterhin genau
  einmal).

## 3. Rahmen

- Beide Apps: Python, Jinja2, htmx vendored, `app.css`, i18n `de.toml`/`en.toml`; Thalamus auf Starlette, Spine auf
  Flask. Formulare ohne JavaScript; `details` für Klappteile.
- Spines Bausteine, an denen Thalamus sich orientiert: `form_fold` (Klappteil „Hinzufügen …“ / „Bearbeiten“,
  `_settings_parts.html`), `settings_card` (Karte mit einer Zustandszeile), `sink_row`, die Tab-Leiste `.tabs` in
  `settings.html` (einfache Links, `aria-current="page"`, roter Chip „braucht Aufmerksamkeit“), `form_note` (Meldung am
  Formular, `?open=`/Anker zurück zur Stelle).
- Gemeinsamer Vertrag: `[wikis.<n>]` wird von beiden Apps gleich gelesen (V2-Design §5.2, §6). Die Beispieldatei des
  Vertrags ist Spines `spine.toml.example`; Thalamus hält eine Kopie als `tests/fixtures/spine.toml.example`.
- Jede App schreibt nur ihre eigene Datei (V2-Design §5.3).

## 4. Ansätze

Für die Seite Quellen standen zwei Wege zur Wahl:

- **A – Aufteilung behalten, Bedienung wie Spine.** Verbindungen und Quellen bleiben getrennte Listen; Anlegen und
  Bearbeiten klappen inline auf, mit Art-Dropdown und Abbrechen. Begründung der Trennung: Ein Hindsight-Server bedient
  mehrere Banken, und eingebundene Verbindungen (aus Spine) tragen eigene, abgeleitete Quellen. Thalamus hat also
  echte n:1-Beziehungen, die Spine so nicht hat.
- **B – Ganz wie Spine.** Je Art eine Karte, ein Formular für Verbindung und Quelle zusammen, Verbindungen unsichtbar
  (gleiche Adresse und Token = dieselbe Verbindung). Für den Nutzer am einfachsten, aber neue Logik zum
  Zusammenlegen und Trennen von Verbindungen, und eingebundene Verbindungen und Überschreibungen wären schwer zu zeigen.

**Gewählt: A (Nutzer)**, „eines der Beispiele, wo sich die Tools einfach unterscheiden“, vergleichbar mit Eingang und
Zielen in Spines Einstellungen. Dazu die Aufteilung in Tabs, Verbindungen zuerst **(Nutzer)**.

Für `@included` standen zur Wahl: (1) streichen, nur „Alle Quellen“ oder Auswahl; (2) behalten als „Alle Quellen aus
Spine“. **Gewählt: 1 (Nutzer).** Wenn Thalamus später als Server läuft, liest er keine `spine.toml`; eingebundene
Quellen gibt es nur lokal, und dort sind es wenige.

Für Zugänge und Nutzer & Gruppen gab es einen sinnvollen Weg (Liste bzw. Tabelle, Dropdown/„Hinzufügen“, inline); der
Nutzer hat ihn bestätigt.

## 5. Design

### 5.1 Eine Wiki-Adresse (gemeinsamer Vertrag, beide Apps)

- **`[wikis.<n>]` verliert `repo_url` (Nutzer).** Pflicht bleiben `web_url` und `forge`; `branch`, `token_env`/
  `token_file`, `description` wie bisher.
- **Die Klon-Adresse leitet eine Regel je Forge aus `web_url` ab, in beiden Apps gleich (Claude):**
  - Forgejo: `web_url` unverändert. Die Arbeitskopie des Nutzers in Spine hat heute `origin` = `web_url` (ohne
    `.git`), und Spine prüft die Remote-Adresse exakt (`spine/wiki/remote.py`, `check_origin`); sie passt damit ohne
    Änderung.
  - GitLab: `web_url` + `.git`. So ist das Lesen von GitLab getestet (`sources/wiki/README.md`, gitlab.com,
    2026-11-24); ohne `.git` antwortet GitLab mit einer Umleitung, auf die sich das Token nicht verlassen soll.
  - Eine Funktion in jeder App (in Thalamus neben `forge_urls` in `core/connections.py`), die jede Stelle nutzt, die
    klont, holt, pusht oder `origin` prüft. Dort setzen auch die Tests an (§7).
- **Thalamus' eigene Klone** unter dem Daten-Ordner sind Zwischenspeicher; ein Schreibwerkzeug pusht sofort und hält
  keine ungepushten Commits. Passt `origin` eines vorhandenen Klons nicht zur abgeleiteten Adresse (heute etwa
  `facts.git` statt `facts`), klont Thalamus einmal neu, wie heute bei geänderter `repo_url` **(Claude)**.
- `web_url` ist eine `http(s)://`-Adresse ohne Zugangsdaten, wie heute von `forge_urls` geprüft (Forgejo
  `host/owner/repo`, GitLab `host/group[/…]/project`, kein `.git`, kein `/` am Ende).
- **Ein noch vorhandenes `repo_url` (Claude):** In einer eingebundenen Datei übergeht Thalamus es wie jeden
  unbekannten Schlüssel (§5.3 des V2-Designs: nachsichtig). In der eigenen, strengen Datei jeder App wird es ebenfalls
  übergangen, mit einer Warnung „repo_url wird nicht mehr gebraucht und beim nächsten Speichern entfernt“; das
  Speichern der Verbindung in der App entfernt es (tomlkit, Kommentare bleiben). Kein Startfehler.
- **Spine: Arbeitskopie mit anderer Remote-Adresse.** Eine Arbeitskopie, deren `origin` nicht `web_url` ist (etwa
  `git@…` oder `….git`), wird **nie** neu geklont oder verworfen (Anti-Ziel). Spine meldet es wie heute als Fehler
  der Wiki und sagt, was zu tun ist (die Remote-Adresse auf `web_url` stellen). Ob Spine das selbst anbietet (Knopf,
  `git remote set-url`) oder nur den Befehl nennt, entscheidet der Plan für Spine.
- **Spine verliert SSH.** Der SSH-Teil in `spine/wiki/git.py` (`GIT_SSH_COMMAND`, SSH-Optionen) und die
  scp-/`ssh://`-Formen in der Prüfung der Klon-Adresse entfallen. Spines lokale Wikis ohne Forge bleiben, wie sie
  sind.
- **Tests, die heute über `file://`-`repo_url` klonen:** `web_url` bleibt auch in Tests eine Forge-Adresse; kein
  `file://` in `web_url` und kein versteckter Test-Schlüssel in der Config **(Claude)**. Die Tests ersetzen die
  Ableitungsfunktion (oben) und landen so bei einem lokalen Repository. Das interne Quellenmodell der Wiki
  (`sources/wiki/config.py`) darf die abgeleitete Klon-Adresse als Feld behalten (dort weiter auch `file://`), solange
  sie nicht mehr aus der Config kommt; `_FROM_CONNECTION` in `core/resolve.py` setzt sie aus der Ableitung.
- Das Formular beider Apps hat ein Feld **„Webadresse des Repositorys (https)“** mit Hilfezeile/Tooltip: „Die Adresse
  des Repositorys im Browser, z. B. https://git.example.org/ich/wiki; von ihr klont die App und daraus bildet sie die
  Links auf die Seiten.“ Kein Feld „Klon-Adresse“ mehr.
- Die Beispieldatei des Vertrags (Spines `spine.toml.example`, Thalamus' Kopie in `tests/fixtures/`) und die Doku
  beider Repos (README, `sources/wiki/README.md`, `docs/`) werden angepasst.

### 5.2 Seite Quellen: Tabs, Verbindungen zuerst, inline

**Tabs (Nutzer)**, als einfache Links unter dem Kopf wie Spines Einstellungen; eine eigene Adresse je Tab:

| Tab | Inhalt |
|---|---|
| **Verbindungen** | die Karte Verbindungen (eigene und eingebundene) |
| **Quellen** | die Karte Quellen (eigene, eingebundene, Überschreibungen) |
| **Suche & Server** | die Karten `[semantic]`, `[search_all]`, `[server]` |

- Die Reihenfolge ist Verbindungen, Quellen, Suche & Server **(Nutzer: Verbindungen vor Quellen)**.
- Oberhalb der Tabs, auf jedem Tab, steht wie heute, was schiefging (letzter Fehler beim Neuladen, Warnungen,
  Hinweise auf entfernte Quellen) und das Prüf-Panel (`_check.html`).
- Ein Tab, auf dem etwas Aufmerksamkeit braucht, trägt den roten Chip wie in Spine **(Claude)**. Grob und ohne neue
  strukturierte Warnungen: „Quellen“, wenn eine aktive Quelle einen Fehler hat oder unerreichbar ist;
  „Suche & Server“, wenn `[semantic]` gesetzt ist und seine Prüfung fehlschlug, sofern dieser Zustand schon vorliegt.
  Warnungen als freie Texte stehen nur oben und geben keinem Tab einen Chip.
- `/sources` ohne Tab öffnet „Quellen“, weil es im Alltag die gefragte Liste ist **(Claude)**; beim ersten Start
  ohne jede Verbindung öffnet es „Verbindungen“.
- Die Zeilen und Chips aus Plan 19 bleiben, wie sie sind.

**Hinzufügen (Spines `form_fold`, Nutzer)**

- Unter der Liste jeder Karte: ein Dropdown der Art (Wiki, Hindsight, LightRAG) und der Knopf „Hinzufügen“. Ohne
  JavaScript ist das ein GET-Formular, das dieselbe Seite mit offenem Klappteil der gewählten Art lädt
  (`?add=<art>#…-new`) **(Claude)**. Darunter klappt das Formular in der Karte auf.
- Jedes Formular hat **Speichern** und **Abbrechen**. Abbrechen ist ein Link auf die Seite ohne `?add`/`?open`, der
  das Klappteil schließt und nichts sendet **(Claude)**.
- Im Tab Quellen: Gibt es für die gewählte Art noch keine Verbindung, zeigt das Klappteil statt der Felder „Lege
  zuerst eine Verbindung an“ mit einem Link, der den Tab Verbindungen mit offenem Hinzufügen-Formular dieser Art
  öffnet. Das Dropdown bietet trotzdem alle Arten an, damit der Weg sichtbar bleibt **(Claude)**.

**Bearbeiten**

- „Bearbeiten“ klappt unter der Zeile auf (Spines `form_fold` je Eintrag), mit Speichern und Abbrechen.
- „Prüfen“ bleibt ein Knopf in der Zeile (wie heute); „Löschen“ steht im aufgeklappten Formular, als eigenes
  POST-Formular wie heute **(Claude)**.
- Der Teil „Erweitert“ einer eigenen Quelle bleibt ein inneres `details` im Klappteil; seine „Zurücksetzen“-Knöpfe
  bleiben ein eigenes leeres Formular (`form`-Attribut), damit Enter im Feld weiter das ganze Formular speichert.
- Eine eingebundene Quelle hat „Bearbeiten“ für ihre Überschreibung, eine eingebundene Verbindung keines (wie heute).
- Nach dem Speichern führt die Antwort auf denselben Tab zurück, an den Anker des Eintrags (`#source-<name>`,
  `#connection-<kind>-<name>`), mit der Meldung dort; ein abgelehntes Formular öffnet sein Klappteil mit den
  Eingaben und der Meldung am Feld (wie heute `form_note`/`marked`).
- Die Routen der Formularseiten (`GET /sources/connection/…`, `/sources/source/…`, `/sources/override/…`) entfallen
  als eigene Seiten; die POST-Ziele bleiben unter ihren heutigen Pfaden **(Claude)**. Ein erfolgreiches Speichern
  leitet auf die Adresse des Tabs mit `?saved=1` und dem Anker des Eintrags um; ein abgelehntes rendert den Tab
  direkt, mit offenem Klappteil (`add` oder `open` aus dem gesendeten Formular). Alte GET-Links entfallen ohne
  Umleitung (die App ist lokal, Lesezeichen darauf sind unwahrscheinlich).
- Zustand in der Adresse: der Tab im Pfad (etwa `/sources/connections`), `?add=<art>` oder `?open=<anker>` für ein
  offenes Klappteil, `?q=` für den Filter (§5.4). Abbrechen behält Tab und Filter und lässt nur `add`/`open` weg.
- Die Formulare `[semantic]` und `[search_all]` (heute `/settings/<section>`, Plan 19) klappen ebenso inline im Tab
  Suche & Server auf **(Claude)**: Spines Muster ohne Grund für eine Ausnahme.

### 5.3 Zugänge (Nutzer)

- Über der Liste der Tokens: ein Dropdown der Client-Arten — **Claude Code, Claude Desktop, Hermes Agent, Anderer
  Client** — und daneben „Erstellen“. Alle Knöpfe der Seite gleich gestaltet, keiner hervorgehoben.
- „Erstellen“ öffnet das Formular (Nutzer, Name, Warten) inline über der Liste, mit Hilfetext der gewählten Art,
  Erzeugen und Abbrechen; Mechanik wie §5.2 (GET `?add=<art>`).
- **Das neue Token** steht nach dem Erzeugen genau einmal oben auf der Seite Zugänge, mit seinen Schnipseln und
  „Kopieren“, darunter die Liste. Es wird nicht in der Adresse, im Cookie oder in der Sitzung gehalten: Die Antwort auf
  den POST rendert die Seite direkt (kein Redirect), ein Neuladen zeigt es nicht mehr **(Claude)**.
- **Hermes Agent (Nutzer):** neue Art `hermes` in `userdb.Kind`, `snippets.KINDS` und `DEFAULT_WAIT`.
  - Schnipsel: der Block für `~/.hermes/config.yaml` unter `mcp_servers`, `url` und `headers` mit
    `Authorization: Bearer …`; dazu die Hinweise, wo die Datei liegt, und dass `/reload-mcp` in einer laufenden Sitzung
    die Server neu lädt. Das Token kann über `${VAR}` aus `~/.hermes/.env` kommen; ob der Schnipsel das so vorschlägt
    oder das Token direkt einsetzt, entscheidet der Plan nach der Doku.
  - **Vor dem Bauen gegen die offizielle Hermes-Doku prüfen**
    (hermes-agent.nousresearch.com, MCP und config-Referenz): Schlüsselnamen, Standard-`timeout` je Aufruf und ob ein
    `timeout` in den Schnipsel gehört. Davon hängt auch `DEFAULT_WAIT["hermes"]` ab (wie Claude Desktop: unter dem
    Zeitlimit des Clients bleiben).
  - Die Adresse im Schnipsel ist wie bei den anderen Arten `http://127.0.0.1:<port>/mcp`. Läuft Hermes in einem
    Container, braucht er die Adresse des Hosts; der Schnipsel sagt das in einem Hinweis, mehr nicht **(Claude)**.
- Neue Arten kommen später nur über diese Liste dazu (Kind, Schnipsel, Texte), ohne Änderung an der Seite.

### 5.4 Nutzer & Gruppen

**Tabs** Nutzer und Gruppen, wie §5.2 **(Claude: gleiches Muster wie die Seite Quellen)**.

**Tabelle Nutzer (Nutzer)**

- Spalten: Name, E-Mail, Gruppen, Lesen, Admin, Tokens (Zahl). Über der Tabelle ein Filterfeld und „Hinzufügen“.
- „Lesen“ zeigt die **wirksamen** Rechte (eigene und die der Gruppen, aufgelöst gegen den aktuellen Stand), weil das
  die Frage beantwortet, was der Nutzer sieht: „alle“ bei `@all`, sonst die Zahl der lesbaren Quellen, die Namen im
  Titel. Unbekannte Namen (auch ein altes `@included`) zählen nicht mit; gibt es welche, steht ein Chip „unbekannt“
  daneben **(Claude)**. In der Gruppentabelle dasselbe für die Rechte der Gruppe.
- Das Filterfeld filtert nach Name, E-Mail und Gruppe. Ohne JavaScript ist es ein GET-Formular (`?q=`), das der
  Server anwendet; mit dem vorhandenen htmx darf es beim Tippen nachladen **(Claude)**.
- „Bearbeiten“ klappt das Formular unter der Zeile auf (eine Tabellenzeile über die volle Breite), mit Speichern,
  Abbrechen und „Nutzer löschen“.
- Bei ~100 Nutzern reicht eine Seite ohne Blättern; Blättern ist nicht Teil dieser Runde.

**Tabelle Gruppen (Nutzer)**

- Spalten: Name, Mitglieder (Zahl, die Namen im Titel), Lesen (kurz), Schreiben (Zahl). „Hinzufügen“ und
  „Bearbeiten“ wie bei den Nutzern; ein Filterfeld erst, wenn es billig mitkommt **(Claude)**.

**Formular Nutzer**

- **Name, E-Mail und Admin in einer Reihe (Nutzer)**; die Hilfezeilen darunter, über die volle Breite. Das E-Mail-Feld
  verliert `grow`.
- Gruppen als Kästchen wie heute (bei ~12 Gruppen übersichtlich).

**Rechte (Nutzer)**

- Lesen: ein Kästchen **„Alle Quellen“** (`@all`), darunter die Quellen einzeln mit ihrem Trust. Ist „Alle Quellen“
  angehakt, sind die Einzelkästchen ausgegraut und tragen den Hinweis, dass sie dann nichts ändern **(Claude)**. Ohne
  JavaScript ist das ein reines CSS-Muster (`:has()`/Geschwister-Selektor), die gesendeten Werte bleiben gültig.
- Dass „alle“ auch künftige Quellen umfasst, steht nicht daneben **(Nutzer)**.
- **`@included` entfällt** in Oberfläche, Datenbank-Auswertung, `[clients.*]` von `thalamus serve` und Doku
  **(Nutzer)**. Mit ihm entfallen `INCLUDED` (`core/config.py`), das Feld `included` der Quelleninfo (`core/access.py`),
  soweit nur dafür gebraucht, und die Box in `users.py`/`_forms.html`.
- **Ein gespeichertes `@included`** (Datenbank, `[clients.*]`) wird wie jeder unbekannte Name behandelt: Warnung, kein
  Startfehler, in der Oberfläche als „unbekannt“ markiert und durch Abhaken entfernbar (V2-Design §5.5) **(Claude)**.
  Keine Migration.
- Schreiben und „Lesen bis Trust“ wie heute.
- Der Seitentext erklärt kurz: Ein Nutzer hat die Rechte seiner Gruppen und seine eigenen; „Alle Quellen“ oder eine
  Auswahl; Schreiben schließt Lesen ein.

### 5.5 Spine

Nur der gemeinsame Vertrag (§5.1): `repo_url` und SSH entfallen, das Wiki-Formular hat ein Adressfeld, die
Beispieldatei und die Doku folgen. Spines Seiten ändern sich sonst nicht. Spine bekommt einen eigenen Plan in seinem
Repository.

## 6. Reihenfolge

**Zwei Pläne:** dieser Plan 20 für Thalamus, ein eigener Plan im Spine-Repository für §5.5 **(Claude)**.

**Keine Reihenfolge zwischen den Repos nötig (Claude):** Thalamus liest `spine.toml` nur und schreibt sie nie; Spine
liest Thalamus' Datei nie (V2-Design §5.3). Thalamus übergeht `repo_url` beim Lesen, ob Spine es noch schreibt oder
nicht, und Spine entfernt es erst mit seiner eigenen Änderung aus seiner eigenen Datei. Thalamus' Fixture
`spine.toml.example` darf vor Spines Beispieldatei angepasst werden; Thalamus' Tests prüfen zusätzlich, dass eine
`spine.toml` **mit** `repo_url` weiter gelesen wird.

Innerhalb von Thalamus:

1. Eine Wiki-Adresse (§5.1).
2. Seite Quellen (§5.2).
3. Zugänge mit Hermes (§5.3).
4. Nutzer & Gruppen und `@included` (§5.4).

Schritte 2 bis 4 sind voneinander unabhängig; sie teilen sich nur die neuen Bausteine (Tab-Leiste, Klappteil
Hinzufügen/Bearbeiten mit Abbrechen), die der erste von ihnen anlegt.

## 7. Dem Plan überlassen

- Wie die Tests die Ableitungsfunktion ersetzen (Fixture, Monkeypatch) (§5.1).
- Ob Spine eine abweichende Remote-Adresse selbst umstellt oder nur den Befehl nennt (§5.1).
- Das genaue Hermes-Schnipsel und `DEFAULT_WAIT["hermes"]` nach der Doku (§5.3).
- Wie die neuen Bausteine heißen und wo sie liegen (`_ui.html`, `_forms.html`); dass sie Spines Namen und Markup
  folgen, wo es geht.
- Die genauen Texte (de/en), nach den bestehenden Katalogen.
