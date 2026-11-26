# Thalamus Plan 19: Seite Quellen, Log ohne Nutzerdaten, Token-Texte, `[semantic]`/`[search_all]` im Formular — Design

**Datum:** 2026-11-26
**Status:** Im Brainstorming mit dem Nutzer abgestimmt; wartet auf die Freigabe des Nutzers.
**Stand:** Thalamus `origin/v2/develop` `758e3cf` (nach Plan 18). Spine `knowledge-pipeline` `v2/develop` `c989966`.
**Vorgänger:** `2026-11-25-v2-oberflaeche-config-design.md` (V2-Design), Plan 16 (App-Oberfläche), Plan 18 (Token live).

Markierungen: **(Nutzer)** = vom Nutzer entschieden, **(Claude)** = Claudes Entscheidung, vom Nutzer nicht
widersprochen.

## 1. Worum es geht

Rückmeldung des Nutzers zu `thalamus app` (2026-11-26), vier Punkte:

1. **Die Seite Quellen (`/sources`) ist schwer zu lesen und sieht anders aus als Spine.** Die Aufteilung auf
   Unterseiten (Formulare je Verbindung, Quelle, Override) ist richtig und bleibt **(Nutzer)**. Schlechter als Spine:
   weniger Erklärungen, weniger Übersicht. Konkret fehlen die **grau hinterlegten Chips**, die Spine in jeder Zeile hat
   (Bild des Nutzers: Spines Karte „Ziele“ der Übersicht, `my_test_wiki` mit den Chips `Wiki`, `veröffentlicht direkt
   in main`, `nur freigegebene · 16 Freigaben offen`, `nennt den Autor`, darunter die URL) **(Nutzer)**. Thalamus zeigt
   stattdessen Tabellen mit Text in Zellen und Verbindungen als Kette `key = value · …`.
2. **Das Log darf ohne ausdrückliches Einschalten nichts Nutzerbezogenes enthalten**, und zwar in den Logdateien
   selbst, nicht nur auf der Seite **(Nutzer)**. Die Seite Log soll zeigen: läuft alles, was ist schiefgegangen, wie
   viel geht durch.
3. **Die Token-Wahl** „Token einfügen“ / „Aus einer Umgebungsvariable“ ist für einen lokalen Nutzer unverständlich.
4. **`[semantic]` und `[search_all]`** sollen auf der Seite bearbeitbar sein **(Nutzer)**; heute nur Anzeige.

Grund hinter allem: Die App ist für Menschen ohne Server-Hintergrund gedacht (lokale Nutzung neben Spine). Sie
müssen auf einen Blick sehen, was eingerichtet ist und ob es läuft, und ein Admin darf nicht mitlesen, was Nutzer
fragen (Regel des Nutzers vom 2026-11-26: Logs zeigen Gesundheit, Probleme und Menge).

## 2. Ziele, Nicht-Ziele, Anti-Ziele

**Ziele**

- `/sources` sieht aus und liest sich wie Spines Seiten: Zeilen mit Name und Chips, eine Zeile Beschreibung darunter,
  kurze Hilfe oben und je Karte mit „Mehr“.
- Mit `log_queries = false` (Standard) steht in keinem Log von Thalamus etwas Nutzerbezogenes.
- Die Seite Log beantwortet (a) läuft alles, (b) was ging wann schief und warum, (c) wie viel geht durch.
- Token-Wahl mit Namen und je einer Hilfezeile, die ein lokaler Nutzer versteht.
- `[semantic]` und `[search_all]` haben eigene Formularseiten, aus den Modellen erzeugt.

**Nicht-Ziele**

- Keine Log-Rotation oder Migration alter Dateien: Ein altes `calls.jsonl` mit Fragen bleibt, wie es ist **(Nutzer)**.
- `[server]` bleibt reine Anzeige **(Nutzer)**.
- Keine Seiten für `thalamus serve` (es hat heute keine; daran ändert dieser Plan nichts).
- Keine Zusammenführung der Unterseiten zu einer Seite.

**Anti-Ziele** (würde scheitern, auch wenn es technisch läuft)

- Eine Frage, ein Nutzername, ein Token-Name oder eine Client-IP landet ohne Schalter in einer Logdatei oder auf
  stderr, auch über einen Umweg (Fehlertext eines Upstreams, Traceback).
- Der Antworttext einer Quelle landet in einem Log.
- Die Seite sieht nur „anders“ aus, aber nicht wie Spine (eigene Gestaltung statt Spines Bausteine).

## 3. Entscheidungen

### 3.1 Die Seite Quellen (`/sources`)

- **Aufbau wie Spines Karte „Ziele“** **(Nutzer)**: je Eintrag eine Zeile, oben Name (Link auf seine Formularseite)
  und grau hinterlegte Chips, darunter eine Zeile Beschreibung (`.row` mit `.t` und `.d`, `.chip`; Spines
  `_forms.html` `sink_row` und `_ui.html` sind die Vorlage). Ein Fehler ist ein roter Chip (`.chip.red`), ein Link-Chip
  blau (`a.chip`), wie in Spine. Keine Tabellen mehr auf dieser Seite. **(Claude)**
- **Karten, nicht klappbar** **(Claude)** (Spines Übersicht klappt nicht; Spines Einstellungen tun es, haben aber viele
  Karten): Quellen, Verbindungen, Semantische Suche (`[semantic]`), Suche über alle (`[search_all]`), Server
  (`[server]`, nur Anzeige).
- **Chips einer Quelle** **(Claude)**: Art (`Wiki`/`Hindsight`/`LightRAG`), Herkunft (`aus spine.toml` bzw. der Name
  der eingebundenen Datei; nichts für die eigene Datei), `Override` wenn die eigene Datei eine eingebundene Quelle
  überschreibt, Zustand (`bereit`, `wärmt auf`, rot `Fehler`, gelb `Upstream nicht erreichbar seit …` nach §3.4,
  `deaktiviert`, `inaktiv`), Vertrauen (`conversational` …), Token (`Token gesetzt`, `Token über Verbindung`,
  `Token aus $NAME`, `kein Token`). Beschreibungszeile: der Zweck, gekürzt wie heute (ausklappbar), darunter die Tools.
- **Chips einer Verbindung** **(Claude)**: Art, Forge (bei Wikis), Branch, Herkunft, Token-Zustand. Beschreibungszeile:
  die Adresse (`web_url` bzw. `url`, ohne Userinfo wie heute). Keine `key = value`-Kette mehr.
- **Erklärungen** **(Nutzer: „weniger Erklärungen“)**: oben auf der Seite ein, zwei Sätze, was Quellen und
  Verbindungen sind (Spines `div.help.plain`), je Karte ein, zwei Sätze Hilfe mit „Mehr“ für die Details (Includes,
  Overrides, woher ein Token kommt). Die Texte stehen in `i18n/de.toml` und `en.toml`.
- **Formularseiten** **(Claude)**: Geerbte Werte (aus der eingebundenen Datei) und Defaults stehen als grauer
  Platzhalter, nicht als Feldinhalt; ein eigener Wert steht im Feld und trägt den Chip „geändert“ wie heute im Teil
  „Erweitert“. Ein leeres Textfeld heißt „erben“. Auswahlfelder (Aktiv, Vertrauen) haben als erste Option „wie
  eingebunden: ja“ bzw. „wie eingebunden: conversational“ (Wert `""`, der Schlüssel bleibt aus der Datei). Im Override-Formular sagt das Token-Feld, woher das wirksame Token kommt (z. B. „über die Verbindung
  gesetzt“), statt „nicht gesetzt“. Unter jedem Feld eine Zeile Hilfe, wie im Teil „Erweitert“.

Skizze (Texte sind Entwurf):

```
Quellen
Was Thalamus den Agenten anbietet. Eine Verbindung sagt, wie Thalamus einen Dienst erreicht;
eine Quelle, was es daraus anbietet.                                                    Mehr

Quellen
  my_test_wiki  [Wiki] [aus spine.toml] [Override] [bereit] [conversational] [Token über Verbindung]
  Wiki my_test_wiki, maintained by the knowledge pipeline: LLM summaries … · 5 Tools
  test_install  [Hindsight] [aus spine.toml] [Override] [Upstream nicht erreichbar seit 21:12] …
  …
  Neue Quelle: Wiki · Hindsight · LightRAG                        Hilfe: 1–2 Sätze  Mehr

Verbindungen
  my_test_wiki  [Wiki] [Forgejo] [main] [aus spine.toml] [Token gesetzt]
  https://git.example.com/Karl/test_pipeline_install
Semantische Suche   [nicht eingerichtet]                                      Einrichten
Suche über alle     [nicht eingerichtet]                                      Einrichten
Server              [Port 8700] [Name thalamus] … (nur Anzeige, von Hand in der Datei)
```

### 3.2 Was in die Logs darf: der Schalter `log_queries`

- **Schalter** `[server] log_queries` (bool, Standard `false`) **(Nutzer)**. Name bleibt; dokumentiert als „wer was
  gefragt hat“ **(Claude)**.
- **Wirkt sofort** **(Claude, vom Nutzer bestätigt)**, als einzige Ausnahme in `[server]` (sonst: ab dem nächsten
  Start). Die Middleware liest den Wert bei jedem Aufruf aus dem aktuellen Stand (`live.current.config.server`).
  Begründung: Ausschalten soll ohne Neustart greifen; es kostet eine Zeile.
- **Mit `false` gilt für alle Logs von Thalamus** (`data/logs/calls.jsonl`, `logs/thalamus.log` der App, stderr unter
  `serve`) **(Nutzer)**: kein Nutzername, kein Token-Name, keine Argumente, keine Client-IP, nie ein Antworttext.
  - `calls.jsonl` je Aufruf: Zeit, Tool, Quelle, Ergebnis (`ok`/`error`/`pending`/`cancelled`), Fehlerklasse,
    **neu** Fehlermeldung (auf 200 Zeichen gekürzt), Anzahl Treffer, Warnungs-Codes, `stale`, Dauer, Job-Code.
    Job-Endzeilen ebenso. Die Meldung ist Thalamus' eigene und nur die eines `SourceError` (sie enthält per Vertrag
    keine Werte, z. B. `hindsight recall failed (upstream error)`); bei jeder anderen Ausnahme nur die Klasse.
    **Geändert durch Ruling D (Plan):** Die Meldung eines `SourceError` steht nur mit Schalter im Log, ohne nur die
    Fehlerklasse: Sie kann Argumente zitieren (Seitenpfade).
  - **KISS: im Zweifel weniger loggen, nichts umbauen** **(Nutzer)**. Keine Bereinigung von Texten (verworfen: Werte
    der Argumente samt JSON-/URL-Kodierung im Text ersetzen — fehleranfällig, gekürzte oder umformulierte Echos
    rutschen durch). Stattdessen: Was einen Wert enthalten kann, kommt ohne Schalter nicht ins Log. Ein Helfer
    `detail(text)` gibt einen fremden Text nur zurück, wenn `log_queries` an ist, sonst nichts (bzw. einen festen
    Hinweis). Er umschließt jede Stelle, die fremden Text loggt: Fehler- und Antworttexte von Upstreams (Hindsight
    `returned an error`, `reported an error`, `non-JSON text`; LightRAG `answered HTTP …: <Body>`, `returned non-JSON`,
    `reported a failure`, `no document list`), git-stderr (`git … failed: <detail>`), `repr` von Ausnahmen, deren Text
    vom Upstream stammen kann. Immer geloggt bleiben: Fehlerklasse, HTTP-Status, Thalamus' eigene Meldung.
  - Tracebacks (`exc_info`) gescheiterter Jobs (`job … failed`) und von `memory_search_all` (`source … failed`):
    ohne Schalter nur die Klasse, mit Schalter wie heute. **(Claude)**
  - Wiki-Schreiben (`write.py`): Branch-Namen enthalten Client-Name und Titel-Slug; ohne Schalter steht im Log nur der
    Commit-SHA. **(Claude)**
  - `created the first user <Name>` wird ohne Namen geloggt, immer **(Claude)**.
  - Gilt für jede Ausgabe des Loggings, auch stderr: Spine hängt stdout/stderr von Thalamus an sein eigenes
    `logs/thalamus.log` an (`spine_app/thalamus.py`). Ein Absturz-Traceback außerhalb von `logging` ist nicht
    erfasst; hingenommen. **(Claude)**
  - `thalamus serve` schaltet das uvicorn-Access-Log aus (es schreibt Client-IPs) **(Claude)**. Unter `app` ist es
    schon aus.
- **Mit `true`**: zusätzlich Nutzer, Token-Name und Argumente (JSON, 200 Zeichen) wie heute; fremde Texte und
  Tracebacks wie heute; das Access-Log unter `serve` bleibt trotzdem aus **(Claude)** (eine IP braucht niemand für die
  Entwicklung). Die Seite Log sagt oben in einer Zeile: „Fragen werden mitgeschrieben (`[server] log_queries`)“.
- **Alte Einträge**: bleiben in der Datei **(Nutzer)**. Die Seite zeigt ohne Schalter auch aus alten Zeilen von
  `calls.jsonl` keine Nutzer, Token-Namen oder Argumente **(Claude)**. Zeilen von `thalamus.log`, die vor dem Update
  oder bei eingeschaltetem Schalter geschrieben wurden, zeigt sie, wie sie in der Datei stehen: Die Seite kann sie
  nicht unterscheiden, und ein Marker im Format wäre neue Formatarbeit. Bekannte Grenze **(Claude)**.
- **Verworfen** **(Nutzer)**: ein Standard je Modus (`app` mit, `serve` ohne Fragen: implizit, und falsch, sobald die
  lokale App mehrere Nutzer hat); nie Fragen loggen (nimmt, was der Nutzer in der Entwicklung nützlich findet).

### 3.3 Die Seite Log (`/log`)

Eine Seite, in derselben Gestalt mit und ohne Schalter; nur die Aufrufliste hängt am Schalter **(Nutzer)**.
Daten: Die Seite liest bei jedem Aufruf `calls.jsonl` (mit `.1`) und `logs/thalamus.log` (mit `.1`) in einem Thread,
wie heute **(Claude; verworfen: Zähler im Speicher — nach jedem Neustart leer, mehr Code; eine Tagesstatistik-Datei —
ein zweites Format)**.

1. **Läuft alles?** Drei Kacheln wie Spines Übersicht (`.stats`/`.stat`, aus Spines `app.css` übernehmen):
   Quellen (bereit / wärmt auf / Fehler / nicht erreichbar, letztes Neuladen), Probleme der letzten 24 h (Fehler,
   Warnungen), Aufrufe heute (und gestern). Darunter die Warnungen des Stands (wie oben auf `/sources`).
2. **Probleme**: Fehler und Warnungen, neueste zuerst, aus beiden Dateien zusammengeführt: Zeit, Quelle oder Tool,
   Fehlerklasse, Meldung, Dauer (bei Aufrufen). Aus `thalamus.log` nur `WARNING` und höher, nur die erste Zeile eines
   Eintrags (kein Traceback). Gleiche Meldungen werden gebündelt: „15× seit 07:00, zuletzt 08:01“ (gleich = gleicher
   Logger und gleicher Text) **(Claude; Anlass: die Drift-Warnung von `test_install` steht jede Minute im Log)**.
3. **Menge** (nur Zahlen): Aufrufe pro Tag der letzten 7 Tage, pro Tool und pro Quelle, mit Fehleranteil. Keine
   Nutzerzahlen ohne Schalter.
4. **Aufrufe** nur mit `log_queries = true`: die Liste wie heute (Zeit, Nutzer, Token, Tool, Argumente, Ergebnis,
   Treffer, Dauer) mit Filtern und „Aktualisieren“ (htmx). Ohne Schalter gibt es diese Karte nicht.

Unter `serve` gibt es keine Seite; dort gilt nur das Format von `calls.jsonl` (gleich in beiden Modi).

### 3.4 Gesundheit einer Quelle: Upstream nicht erreichbar

Eine Quelle, deren Upstream-Prüfung (Drift-Check bei Hindsight; was LightRAG hat, prüft der Bauende) scheitert, ist
heute „bereit“. Neu: Solange die Prüfung scheitert, meldet die Quelle den Zustand mit dem Zeitpunkt des ersten
Scheiterns und der Fehlerklasse; die Seiten zeigen einen gelben Chip „Upstream nicht erreichbar seit 21:12“
**(Claude, vom Nutzer bestätigt)**. Anlass: `test_install` (Hindsight `192.0.2.10:30007`) scheitert seit dem
Start am 2026-11-25 21:12 jede Minute mit `Client failed to connect`, während `/sources` „bereit“ zeigt. (Die Ursache
dort liegt vermutlich außerhalb von Thalamus: macOS-Recht „Lokales Netzwerk“ für den von Spine gestarteten Prozess;
nicht Teil dieses Plans.)

### 3.5 Token-Texte (`[sources.edit.token]`, beide Sprachen)

**(Nutzer)** Entwurf der Texte; der Bauende darf sie glätten, nicht umdeuten:

| Wahl | Deutsch | Englisch | Hilfezeile (de) |
|---|---|---|---|
| `paste` | Lokales Token | Local token | Für die App auf diesem Rechner. Das Token liegt danach als Datei in `secrets/` neben der Konfiguration (nur für dich lesbar), wird nie wieder angezeigt und gilt sofort. |
| `env` | Aus Umgebungsvariable (Server) | From an environment variable (server) | Für `thalamus serve` auf einem Server oder im Container. Thalamus liest die Variable nur beim Start; eine Änderung braucht einen Neustart. |

`keep` („Behalten“) und `none` („Keins“) bleiben. Die Hilfe steht beim Feld, nicht nur als Sammeltext darunter.

### 3.6 `[semantic]` und `[search_all]` als Formulare

**(Nutzer: ja)** Je eine Formularseite, von `/sources` verlinkt („Einrichten“ bzw. „Ändern“), aus den Modellen
erzeugt wie heute „Erweitert“ (`fields.py`): `SemanticConfig` (`core/semantic.py`) und `SearchAllConfig`
(`core/search_all.py`). Die beiden Token-Paare von `[semantic]` (`embed_token_env`/`embed_token_file`,
`rerank_token_env`/`rerank_token_file`) bekommen das Token-Feld der Quellen (Datei unter `secrets/`, nie angezeigt).
Speichern wird wie die anderen Formulare gegen den Stand geprüft (Probe), und zwar mit der Validierung der beiden
Modelle; ein abgelehntes Formular zeigt die Meldung am Feld. „Entfernen“ löscht die Tabelle (`[search_all]` braucht
`[semantic]`: entfernen von `[semantic]` bei vorhandenem `[search_all]` wird abgelehnt oder sagt es) **(Claude)**.

Die Hilfe nennt die API-Formate **(Nutzer)**:

- **Embeddings** (`embed_url`): die OpenAI-kompatible Embeddings-API; `embed_url` ist der volle Endpunkt, z. B.
  `…/v1/embeddings` (TEI, LiteLLM). Anfrage `{"model"?, "input": [...]}`, Antwort `data[].embedding` mit `index`.
- **Reranker** (`rerank_url`): die Cohere/Jina-Rerank-API; `rerank_url` ist der volle Endpunkt, z. B. `…/v1/rerank`
  (llama-server, LiteLLM/vLLM). Anfrage `{"model"?, "query", "documents": [...]}`, Antwort `results[].index` und
  `relevance_score`.

Die Feldhilfen kommen aus den Modellen: Was heute als Kommentar über den Feldern steht, wird `description` (dieselbe
Quelle wie „Erweitert“). Sie bleiben Englisch wie heute in „Erweitert“; die Kartenhilfe mit den API-Formaten steht in
beiden Sprachen **(Claude)**.

### 3.7 „Prüfen“ mit Ausgabe-Panel (Nachtrag, Nutzer 2026-11-26)

**(Nutzer)** Prüf-Buttons wie in Spine, um Einstellungen direkt zu testen, mit dem Ausgabe-Panel, das Spine unter dem
Seitenkopf zeigt (Spines `_run.html`: Titel, Zustand mit Zeit, „Kopieren“, Ausgabe aufklappbar, während des Laufs
jede Sekunde neu geladen per htmx). Für Thalamus **(Claude, vom Nutzer bestätigt)**:

- „Prüfen“ je Quelle (Zeile auf `/sources` und Formularseite) = `thalamus smoke` für diese Quelle, im laufenden
  Prozess, gegen die Instanz des aktuellen Stands. Bei `[semantic]` (Karte und Formular): ein fester Probetext an
  Embeddings und Reranker. Eine Verbindung wird über ihre Quellen geprüft (kein eigener Button).
- Ausgabe: das Ergebnis im Format von `thalamus smoke` (`OK/WARN/FAIL name ms detail`, Warnungen darunter) und die
  Log-Zeilen, die genau diese Prüfung erzeugt (nicht die gleichzeitiger Aufrufe anderer).
- Fremde Fehlertexte zeigt das Panel vollständig, auch ohne `log_queries`: Eine Prüfung schickt nur feste Probetexte,
  nichts Nutzerbezogenes. Dieselben Zeilen dürfen deshalb auch ungekürzt ins App-Log.
- Eine Prüfung zur Zeit; das Panel steht auf `/sources` und den Formularseiten.

### 3.8 Menüpunkt „Spine“ (Nachtrag, Nutzer 2026-11-26)

**(Nutzer)** Spine hat im Menü einen Link zu Thalamus; Thalamus bekommt einen zu Spine. Spiegelbildlich zu Spines
`GET /thalamus` (fragt `thalamus app --url`): Spine bekommt `spine-app --url [--config PATH]` (eigene Arbeit im Repo
`knowledge-pipeline`), Thalamus zeigt „Spine“ im Menü, solange ein `include` auf eine `spine.toml` zeigt, und
`GET /spine` leitet auf die Start-Adresse weiter, die `spine-app --url --config <diese Datei>` druckt. Thalamus liest
nie Spines Geheimnis (`secrets/app.secret`) **(Claude, vom Nutzer bestätigt)**.

## 4. Ansätze

| Frage | Gewählt | Verworfen |
|---|---|---|
| Aufbau `/sources` | Unterseiten behalten, Übersicht als Zeilen mit Chips (Spines „Ziele“) **(Nutzer)** | Alles auf einer Seite mit aufklappbaren Formularen wie Spines Einstellungen (Nutzer: Unterseiten sind richtig) |
| Karten | Nicht klappbar (wenige Karten, Übersicht) | Klappbare Karten mit Zustandszeile (Spines Einstellungen; lohnt erst bei vielen Karten) |
| Datenquelle der Seite Log | Dateien bei jedem Aufruf lesen | Zähler im Speicher; Tagesstatistik-Datei |
| `log_queries` | Sofort wirksam | Ab Neustart wie der Rest von `[server]` |
| Fremde Texte ohne Schalter | Weglassen; Klasse, HTTP-Status und eigene Meldung bleiben **(Nutzer: KISS)** | Werte der Argumente im Text ersetzen (Umbauen von JSON/Strings, lückenhaft); unverändert (kann die Frage enthalten) |

## 5. Randbedingungen

- KISS, schlanker Code, kleine Module; `sources_edit.py` hat 605 Zeilen: die neuen Formulare in ein eigenes Modul.
- Keine Migrationshelfer. Kein Zurückschreiben alter Logs.
- Spines Bausteine übernehmen statt neu erfinden (CSS-Klassen aus Spines `app.css`, Makros aus `_ui.html`/`_forms.html`).
- Zwei Sprachen für jeden Text der Seiten (`de.toml`, `en.toml`); Ausnahme: Feldhilfen aus Modellen (§3.6).
- Nie ein Token-Wert auf einer Seite oder in einer Antwort; eine URL ohne Userinfo.
- `rtk proxy uv run pytest -q` grün, `tests/test_docs.py` grün.
- README („Call log“, Härtungs-Checkliste, Betriebshinweise), `config.example.toml` und Tests passen zum Code.

## 6. Dem Bauenden überlassen

- Wie `detail()` den aktuellen Wert von `log_queries` kennt (z. B. ein Wert in einem kleinen Kernmodul, den jedes
  Neuladen des Stands setzt), und die vollständige Liste der Stellen (Suche nach `log.` mit fremdem Text, `%r` von
  Ausnahmen, `exc_info`). `serve` lädt seine Config schon live; der Schalter wirkt dort genauso sofort.
- Ob LightRAG eine Upstream-Prüfung hat, die §3.4 speisen kann; sonst nur Hindsight.
- Wie „letztes Neuladen“ zur Seite kommt (z. B. ein Zeitstempel in `Live`).
- Das Format der Zeilen in `thalamus.log` beim Einlesen (es ist `%(asctime)s %(levelname)s %(name)s: %(message)s`).
- Die genauen Chip-Texte und Hilfetexte im Rahmen von §3.1 und §3.5.
