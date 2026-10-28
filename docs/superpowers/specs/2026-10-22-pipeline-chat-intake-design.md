# Pipeline im Proxy: Chats per MCP speichern und nach Hindsight projizieren — Design

**Datum:** 2026-10-22
**Status:** Im Brainstorming mit dem User abgestimmt (2026-10-22); Builder-Check gelaufen, Antworten eingearbeitet
(§7 Senden, §7a Call-Log, §12 Probe); vom User als erste Version freigegeben (2026-10-26). Ergänzt
`2026-10-05-knowledge-proxy-design.md` (§3 Umfang, §7 Scopes, §16 Risiken).
**Ergebnis (2026-10-28):** Gebaut und live getestet (Plan 10, Task 7); das Experiment ist abgeschlossen und nicht
gemergt. MCP-Saves tragen nur kurze Chats, `chats_save` entfällt. Der Code liegt auf dem Branch
`experiment/mcp-for-knowledge-pipeline`. Befund und geprüfte Wege: `2026-10-28-chat-intake-beyond-mcp-design.md`;
weiter geht es mit `2026-10-28-openwebui-chat-intake-design.md`.

**Vorarbeiten (knowledge-pipeline, nur Design, nie gebaut bzw. anderer Einsatz):**
- `docs/specs/2026-06-15-write-mcp-design.md` — Write-MCP v1: ein `save`-Tool, ganze Konversation wortgetreu,
  Anker = erste User-Nachricht, Zeitstempel serverseitig.
- `docs/specs/2026-06-06-phase2-lineage-sink-design.md` — Lineage-Modell (Hash-Kette, Forks) und HindsightSink.
- Branch `claude/version-2-scaling-discussion`, `docs/v2/2026-09-11-v2-befunde-und-architektur.md` — v2-Skizze:
  Mehrbenutzer, Consent statt Capture, Handle + Content-Anker, Write-Seam, Destillate.
- Code: `spine/schema.py`, `spine/log.py`, `spine/ingest.py`, `spine/sink/` (Stand `main` = `166fc5c`).

## 1. Worum es geht

Der User will einen möglichst einfachen Weg, Wissen aus KI-Chats zu sammeln, ohne Chats manuell zu exportieren
und zu importieren. Zwei Zielgruppen, ein Eingang:

1. **Zentrale Wissensbasis (Hauptziel):** Leute teilen Lösungen, die sie mit einer KI erarbeitet haben.
2. **Persönliches Gedächtnis für andere:** Einige wollen den Ansatz des Users nachbauen (alle eigenen Chats im
   eigenen Gedächtnis), aber ohne Export/Import und ohne eigene Server.

Beides ist **Opt-in**: Gespeichert wird nur, wenn die Person im Chat darum bittet und das Modell das MCP-Tool
aufruft. Kein passives Mitschneiden, kein Admin-Zugriff auf alle Chats.

Der Proxy ist der **Spielplatz** für den Versuch. Der Code bleibt in einem eigenen Ordner, damit er sich wieder
entfernen lässt. Die Testfrage lautet: **Wie weit kommen wir mit MCP-Saves allein?** Die DB und die Fork-Analyse
(§9) beantworten sie.

**Dieser Zyklus** baut den Pfad der knowledge-pipeline im Kleinen nach: Normalizer → DB → Sink.
MCP-Tool `<name>_save` → SQLite (Standardformat, Lineage-Modell der Pipeline) → Sink in eine Hindsight-Bank
(ganzer Chat). Zusammenfassungen und alles Weitere kommen in späteren Zyklen (§10).

### 1.1 Abgrenzung zur knowledge-pipeline

| | knowledge-pipeline (Spine) | Pipeline im Proxy |
|---|---|---|
| Eingang | Bulk-Exporte (Dateien), byte-identisch bei jedem Export | MCP-Saves; das Modell tippt den Chat ab |
| Nutzer | einer | mehrere Clients (Bearer-Tokens) |
| DB | append-only (Trigger) | nicht append-only (spätere GUI darf ändern und löschen) |
| Projektion | jeder Zweig ein Hindsight-Dokument („every-fork-wins“) | nur der Zweig des letzten Saves, ein Dokument pro Chat |
| Ziel-Bank | `knowledge` | eigene, konfigurierte Banken; **nie** `knowledge` (dort bleibt die Pipeline einziger Schreiber) |

Der Code wird **portiert, nicht importiert** (die Spine-Kernmodule haben ~760 Zeilen und nur stdlib); die
Identitätsregeln bleiben gleich (Hash-Kette, NFC, Anker-Formel), damit Daten später in eine Pipeline v2 umziehen
können.

## 2. Ziele, Nicht-Ziele, Anti-Ziele

**Ziele**
- Neuer Quellentyp `pipeline` in `sources/pipeline/` mit Unterordner `sink/` (wie in der knowledge-pipeline). Ein
  Tool `<name>_save`, Scope `<name>:write`. Der Instanzname in der Config bestimmt den Tool-Namen
  (`[sources.chats] type = "pipeline"` → `chats_save`).
- Chats in SQLite nach dem Lineage-Modell der Pipeline: ein Eintrag pro Turn, Hash-Kette, Forks im Baum; dazu jeder
  Save als Version (§6).
- Ein Hintergrund-Sink schickt pro Chat den Zweig des letzten Saves als **ein** Hindsight-Dokument in eine
  konfigurierte Bank. Mehrere Clients in eine Bank ist reine Config.
- Fork-Analyse als CLI (§9): wie oft Forks entstehen und ob sie Beinahe-Doppel sind.
- Rückweg ohne neuen Code: eine normale `type = "hindsight"`-Quelle auf die Ziel-Bank.
- Entfernbar: Ordner `sources/pipeline/`, eine Zeile in der Registry, die CLI-Anbindung, der Config-Abschnitt, Doku.
  Einzige Änderung am Core ist ein allgemeiner Haken für die Log-Zusammenfassung von Argumenten (§7a); er darf beim
  Entfernen bleiben.
- Nur `config.toml` und Bearer-Tokens (wie bisher).

**Nicht-Ziele (dieser Zyklus)**
- Zusammenfassungen (Format, LLM-Sink) und ein Wiki als Ausgang (§10).
- Inkrementelles Speichern (nur die neuen Nachrichten seit dem letzten Save).
- GUI, Freigabe vor dem Teilen, Bearbeiten oder Löschen durch den User.
- OAuth, Claude Web/iPhone (Cloud-Flächen); bleibt als Plan-Hinweis (v2-Skizze §2, §3.9).
- Import aus Export-Dateien (bleibt Sache der knowledge-pipeline).
- Lese-Tools auf die DB (`list`, `read`) und Teilnahme an `memory_search_all` (die Quelle hat kein `search_hits`;
  `core/search_all.py` nimmt nur Quellen mit `search_hits`).
- Secret-Scan (kommt mit der Anreicherung im Zusammenfassungs-Zyklus).
- Ein Eigentümer als Person über mehrere Clients (§5, §10).

**Anti-Ziele** (wäre ein Fehlschlag, auch wenn es technisch läuft)
- Fälschlich erkannte Forks landen als Beinahe-Doppel in Hindsight.
- Ein Save schreibt in die Bank der knowledge-pipeline oder in eine nicht konfigurierte Bank.
- Das Modell bestimmt Eigentümer, Quelle oder Ziel-Bank (alles kommt aus Token und Config).
- Ein Save geht verloren, weil Hindsight gerade nicht erreichbar ist.
- Der Save wartet auf Hindsight oder dessen Extraktion.
- Der Code verteilt sich so über den Core, dass er sich nicht mehr sauber entfernen lässt.

## 3. Ablauf

```
Claude ──<name>_save(conversation, title?, chat_id?)──▶ Proxy
   Tool: prüfen → Chat finden (§5) → RawEvents als lineare Kette → build_events → DB: events + chats + saves
   ◀── {chat_id, turns_received, turns_new, forked}            (kein Warten auf Hindsight)

Hintergrund (pro Sink): offene Chats (§7) → Zweig des letzten Saves rendern → Hindsight REST retain (async)

Lesen: [sources.<bank>] type = "hindsight" → <bank>_explore / _recall / … (bestehender Code)
```

## 4. Das Tool `<name>_save`

**Parameter**
- `conversation: list[{role: "user" | "assistant", content: str}]` — die ganze Konversation in Reihenfolge,
  wortgetreu. Nur der sichtbare Text von User und Assistent; Tool-Aufrufe, Tool-Ergebnisse und Dateiinhalte nur,
  soweit sie im Text standen.
- `title: str | None` — optional, kurz.
- `chat_id: str | None` — die `chat_id` aus dem Ergebnis eines früheren Saves **dieses** Chats.

**Ergebnis** (Envelope, ein Item): `ref` = `chat_id`, `content` = kurze Bestätigung, `meta`: `turns_received`,
`turns_new`, `forked` (nur wenn wahr: dieser Save hat einen neuen Zweig angelegt). Die Bestätigung sagt dem Modell,
die `chat_id` beim nächsten Save dieses Chats mitzugeben.

**Tool-Beschreibung** (Text in `capabilities.py`, Grenzen für den Builder): nur speichern, wenn der User darum
bittet; ganze Konversation wortgetreu, nicht zusammenfassen, nichts umformatieren, keine Turns auslassen; `chat_id`
eines früheren Saves dieses Chats mitgeben. Die `purpose` der Quelle bleibt handgepflegt in der Config.

**Prüfung (harte Fehler, dann wird nichts geschrieben):** leere `conversation`; keine `user`-Nachricht; leerer
`content` (nach dem Trimmen); `role` außerhalb von `user`/`assistant`; Größe über `max_chat_kb`. Ohne
Client-Identität (z. B. stdio) lehnt das Tool ab, wie die Wiki-Write-Tools (Haupt-Design §7). Ein Save ist pro
Aufruf atomar (eine Transaktion).

**Normalisierung pro Turn:** NFC, NUL-Bytes entfernen (wie `spine.schema.finalize`), dazu **äußere Leerzeichen und
Zeilenumbrüche trimmen**. Das Trimmen ist neu gegenüber der Pipeline: Modelle hängen beim Abtippen gern Zeilenumbrüche
an oder lassen sie weg; ohne Trimmen wäre das jedes Mal ein Fork. Innerhalb des Textes wird nichts geändert (Pipeline
§3.4: Text bleibt Text).

**Zeitstempel:** serverseitig wie im Write-MCP-Design §7: `ts` = Empfangszeit des Saves (`ts_source = "ingest"`).
Ein schon bekannter Turn behält den Zeitstempel seines ersten Saves.

## 5. Einen Chat wiedererkennen

- **Quelle und Eigentümer** = der Client-Name aus dem Token (`core.auth.CLIENT`), nie vom Modell. Das entspricht dem
  `X-Spine-Source`-Header des Write-MCP-Designs, nur schon vorhanden. Ein Eigentümer als Person über mehrere Clients
  (v2: `owner` als eigene Spalte) ist später (§10).
- **`chat_id`** = die `document_id` der Pipeline: `{client}:{sha256(nfc(erste User-Nachricht))[:32]}`.
  Deterministisch, also findet auch ein Save ohne `chat_id` denselben Chat wieder (Anker-Fallback).
- **Mit `chat_id`:** Gehört sie dem Client, ist es dieser Chat, auch wenn sich die erste Nachricht geändert hat.
  Unbekannt oder fremd: Anker-Fallback plus Warnung im Ergebnis (`unknown_chat_id`), kein Fehler; ob eine fremde ID
  existiert, verrät die Antwort nicht.
- MCP liefert keine Konversations-ID (Sessions sind seit der Spec-Revision 2026-07-28 entfernt; v2-Skizze §2.2). Das
  vom Server ausgegebene Handle ist das vorgesehene Muster.

**Was in den schmutzigen Fällen passiert:**

| Fall | Ergebnis in der DB | in Hindsight |
|---|---|---|
| Erster Save | neuer Chat (Anker), `chat_id` zurück | neues Dokument |
| Chat weitergeführt, erneut gespeichert (mit oder ohne `chat_id`) | bekannte Turns dedupliziert, neue angehängt | Dokument ersetzt (länger) |
| Nichts Neues | kein neuer Turn, ein neuer Save-Eintrag | nichts zu tun |
| Nachricht bearbeitet oder regeneriert, dann Save | Fork im Baum ab der Stelle | neuer Zweig ersetzt das Dokument |
| Modell tippt eine alte Antwort leicht anders ab | Fork (Drift) | neuer Zweig ersetzt das Dokument (inhaltlich fast gleich) |
| Modell lässt beim Abtippen Turns weg | Fork | Dokument ohne die fehlenden Turns; der alte Zweig bleibt in der DB |
| Zurück auf einen alten Zweig, dann Save | kein neuer Turn, Save zeigt auf das alte Blatt | wieder der alte Zweig |
| Erste Nachricht bearbeitet, mit `chat_id` | zweite Wurzel im selben Chat | neuer Zweig |
| Erste Nachricht bearbeitet, ohne `chat_id` | neuer Chat | neues Dokument |
| Zwei Chats mit wortgleicher erster Nachricht, ohne `chat_id` | ein Chat mit zwei Zweigen | nur der zuletzt gespeicherte (**bekannte Grenze**) |
| Hindsight nicht erreichbar | Save ok | Sink wiederholt später |

Die vorletzte Zeile ist die eine echte Lücke des Anker-Fallbacks: Er kann „anderer Chat, gleiche Eröffnung“ nicht
von „derselbe Chat, Fork nach der ersten Nachricht“ unterscheiden. Die DB verliert nichts; die Fork-Analyse (§9)
zeigt solche Fälle (Fork direkt unter der ersten Nachricht).

## 6. Datenmodell (SQLite)

Datei `$KP_DATA_DIR/pipeline/<name>.sqlite`, WAL. Vier Tabellen:

- **`events`** — die DDL von `spine/log.py` **ohne** die beiden Immutability-Trigger: `offset` (Autoincrement),
  `id` (UNIQUE, `sha256(json([source, document_id, role, content, prev_id]))`), `source`, `document_id`, `prev_id`,
  `role`, `content`, `ts`, `ts_source`, `ingested_at`, `meta`, `schema_version`; Indizes `(document_id, offset)` und
  `(document_id, prev_id)`. Gleiche Spalten und gleiche Identität wie in der Pipeline: ein späterer Umzug ist ein
  Export. Ein Save wird wie beim Write-MCP zu einer linearen RawEvent-Kette (`key = str(i)`,
  `parent_key = str(i-1)`), deren erstes Glied an den Baum anschließt; `build_events` (portiert) übersetzt in
  `prev_id`, `INSERT OR IGNORE` dedupliziert.
- **`chats`** — eine Zeile pro Chat: `document_id` (PK), `owner` (Client-Name), `title` (zuletzt gegebener Titel),
  `created_at`, `updated_at`.
- **`saves`** — die Versionen: eine Zeile pro Save: `seq` (Autoincrement), `document_id`, `leaf_id` (das letzte Turn
  dieses Saves), `client`, `saved_at`, `turns_received`, `turns_new`. Der Chat zum Zeitpunkt eines Saves ist der Pfad
  von der Wurzel bis `leaf_id`; der aktuelle Chat ist der des letzten Saves. Gebraucht, weil ein Save, der nur auf
  einen alten Zweig zurückgeht, kein neues Event erzeugt und ein Offset-Cursor über `events` ihn nicht sähe.
- **`sink_state`** — pro `(sink, document_id)`: was zuletzt erfolgreich gesendet wurde (Blatt und Titel), Zahl der
  Fehlversuche, letzter Fehler (nur fürs Log), letzter Versuch.

**Nicht append-only:** keine Trigger. Dieser Zyklus ändert und löscht trotzdem nichts; spätere Änderungen von Inhalt
(GUI) brechen die Gleichung „`id` = Hash des Inhalts“. Dann sind die IDs nur noch stabile Kennungen (v2-Skizze §3.5:
Inhalt und Event trennen); das entscheidet der GUI-Zyklus.

## 7. Sink `sink/hindsight.py`

- **Was gesendet wird:** pro Chat der Zweig des **letzten Saves** (Wurzel bis `leaf_id`), gerendert wie
  `spine/sink/render.py`: `User: …` / `Assistant: …`, durch Leerzeilen getrennt. Hindsight-Item: `content`,
  `document_id` = `chat_id`, `context` = Titel (sonst ein fester Text), `timestamp` = `ts` des Blatts,
  `tags` = `client:<name>` (für mehrere Nutzer in einer Bank).
- **Wann:** Eine Schleife pro Sink im Hintergrund (`start()` startet sie): nach jedem Save sofort angestoßen, sonst
  alle `interval`. Offen ist ein Chat dieses Sinks, dessen letzter Save ein anderes Blatt oder einen anderen Titel hat
  als zuletzt gesendet.
- **Wie:** REST `POST {url}/v1/default/banks/{bank}/memories` mit `{"async": true, "items": [item]}` — die Form des
  `HindsightSink` der Pipeline, die gegen die Instanz des Users läuft. Hindsight ersetzt ein Dokument bei gleicher
  `document_id` (Pipeline-Spike, Lineage-Design §2). Request-Stil wie `sources/lightrag/upstream.py`: eigener
  httpx2-Client, Token nur an `url`, keine Redirects, keine Proxy-Variablen aus der Umgebung; Upstream-Text nur ins
  Log.
- **Eins nach dem anderen, und „gesendet“ heißt verarbeitet:** Ein Sink schickt immer nur ein Dokument zur Zeit und
  schickt ein Dokument erst wieder, wenn Hindsight den vorigen Retain dafür fertig verarbeitet hat. Sonst könnte
  Version N+1 ankommen, während N noch extrahiert wird (Fakten beider Versionen gemischt), oder eine später
  fehlschlagende asynchrone Extraktion stünde in `sink_state` als gesendet (verlorener Save). Umsetzung je nach
  Live-Probe (§12): asynchroner Retain und danach den Status der Operation abfragen, bis sie fertig ist; gibt die
  Instanz keine Operation zurück, ein synchroner Retain mit langem Timeout (die Schleife läuft ohnehin im Hintergrund,
  der Save wartet nie). Erst nach erfolgreichem Abschluss wird `sink_state` fortgeschrieben; eine fehlgeschlagene
  Operation lässt den Chat offen. Das bremst auch das Nachholen: Ein neuer Sink über einer vollen DB arbeitet die
  Chats nacheinander ab, nicht alle auf einmal.
- **Fehler:** Der Chat bleibt offen und wird mit Backoff wiederholt; ein dauerhaft scheiterndes Dokument
  (Hindsight-500) blockiert die anderen nicht (Lehre aus der Pipeline: `sink_failures`).
- **Kein Lock für die REST-Route:** anders als die MCP-Tools (`contract.lock.json`) wird `…/memories` nicht gepinnt.
  Bricht die Route nach einem Hindsight-Update, zeigen das `kp smoke` und das Log des Sinks; die Saves bleiben in der
  DB und gehen nach der Korrektur raus. (REST-Routen sind zwischen Hindsight-Versionen schon verschwunden,
  `memories/list` und `memories/stats` laut Pipeline-`spike/RESULTS.md`; ein Lock wäre der nächste Schritt, falls es
  hier passiert.)
- **Welche Chats:** ein Sink nimmt die Chats der Clients in seiner Liste `clients`. Mehrere Clients in eine Bank:
  längere Liste. Ein Client in mehreren Sinks: sein Chat geht in jede dieser Banken.
- **Grundsatzänderung:** Das Haupt-Design §16.2 sagt „die Facade ruft REST nie auf“. Mit diesem Zyklus ruft der
  Sink REST auf, schreibend, aber nur für konfigurierte Sink-Banken. Der Hindsight-Key konnte das schon vorher;
  §16.2 wird angepasst.

## 7a. Call-Log und Jobliste

Heute schreibt die Middleware jeden Aufruf mit seinen Argumenten ins Call-Log (`interfaces/mcp/server.py`,
`_shorten`: jeder String auf 200 Zeichen gekürzt, auch in Listen und Objekten). Für einen Save hieße das: die ersten
200 Zeichen **jedes** Turns bei **jedem** Save, bei 100 Turns rund 20 KB pro Logzeile. Die Rotation (3 × 10 MB) würde
so die Historie der übrigen Tools verdrängen. Dazu schreibt `_summary` die ersten 80 Zeichen des ersten Arguments in
die Jobliste, wenn der Client `wait` hat.

**Entscheidung:** ein kleiner, allgemeiner Haken im Core. `Capability` bekommt ein optionales Feld, das die
Argumente für Log und Jobliste zusammenfasst; Call-Log-Middleware und `_summary` nutzen es, wenn es gesetzt ist.
`<name>_save` loggt damit nur `turns`, `chars`, `chat_id` (wenn gegeben) und ob ein Titel da war, keine Inhalte. Das ist
die eine bewusste Ausnahme von „nichts am Core“; der Haken ist quellenneutral und darf beim Entfernen der Pipeline
bleiben.

## 8. Config

```toml
[sources.chats]
type = "pipeline"
purpose = """…"""                      # handgepflegt: wann ein Agent speichert ("save this chat")
max_chat_kb = 1024                      # Default; Größe der ganzen conversation

[sources.chats.sinks.team]
type = "hindsight"
url = "http://hindsight:8888"           # REST-Basis, nicht der MCP-Pfad
bank = "team_chats"
token_env = "KP_HINDSIGHT_TOKEN"        # oder token_file
clients = ["laptop", "anna"]            # wessen Chats in diese Bank gehen
interval = "30s"                        # Default

[clients.anna]
token_sha256 = "…"
scopes = ["chats:write", "team_chats:read"]

[sources.team_chats]                    # Rückweg: bestehender Code
type = "hindsight"
purpose = """…"""
url = "http://hindsight:8888/mcp/team_chats/"
token_env = "KP_HINDSIGHT_TOKEN"
```

- Startprüfung: jeder Name in `clients` existiert unter `[clients]`; ein Sink-`type` außer `hindsight` ist ein
  Fehler. Ein Client mit `<name>:write`, der in keinem Sink steht, speichert nur in die DB: Warnung in `kp smoke`.
- Die DB-Datei liegt fest unter `$KP_DATA_DIR/pipeline/` (kein Config-Schlüssel).
- **Regel, nicht Code:** Keine Sink-Bank ist die Bank der knowledge-pipeline. Die Config kennt diese Bank nicht;
  README und `config.example.toml` sagen es deutlich.
- `trust` verlangt das Source-Protokoll; ohne Lese-Tools spielt er keine Rolle (fest `conversational`).

## 9. Fork-Analyse (CLI)

`kp pipeline forks <quelle>` liest die DB nur lesend und beantwortet, wie oft Forks entstehen und welcher Art.

- Pro Chat: Zahl der Saves, Turns, Zweige, Fork-Stellen.
- Pro Fork-Stelle: Tiefe (Turn-Nummer), Rolle, Zahl der Geschwister, und für jedes spätere Geschwister die
  **Ähnlichkeit** zum ersten (z. B. `difflib.SequenceMatcher` nach Zusammenfassen der Leerzeichen) mit Urteil
  `drift` (ab einer Schwelle, Default 0,9: das Modell hat abgetippt) oder `edit` (echte Änderung, Regenerierung oder
  ausgelassener Turn). Forks direkt unter der ersten Nachricht sind gesondert markiert (§5, gleiche Eröffnung).
- Am Ende eine Summe: Chats, Saves, Forks, Anteil `drift`.
- Ausgabe als Text, mit `--json` maschinenlesbar.

**Wozu:** Zeigt die Analyse viel `drift`, ist der nächste Schritt der inkrementelle Save (§10). Zeigt sie viele
Forks unter der ersten Nachricht, braucht der Anker-Fallback eine Zusatzregel.

## 10. Später (Naht offen halten, nicht bauen)

- **Zusammenfassungen** (nächster Zyklus): ein Standardformat pro Art (`solution`: Problem / Components / Solution /
  optional Tried; Front Matter `title`, `components`, `tags`; Server-Felder Eigentümer, Link zum Chat, Datum),
  definiert wie die Seitentypen in `wiki-schema.toml` (Pflichtabschnitte, Front-Matter-Schema, vorhandener
  Validator). Geschrieben von einem LLM auf dem Server als Sink (JSON nach Schema, der Proxy rendert das Markdown,
  der Validator prüft); „nichts Wiederverwendbares“ ist eine gültige Antwort. In der DB neben dem Chat gespeichert, in
  dieser Version automatisch geteilt, Ziel zuerst eine geteilte Hindsight-Bank (Wikis skalieren schlecht).
  Secret-Prüfung im selben LLM-Durchlauf. Neu dafür: ein LLM-Client (OpenAI-kompatibel) in der Config.
- **Freigabe vor dem Teilen** und **GUI** (Zusammenfassungen bearbeiten; eine bearbeitete Zusammenfassung darf ein
  neuer Save nicht überschreiben).
- **Inkrementeller Save:** nur die Nachrichten seit dem letzten Save, mit `chat_id` (Write-MCP §14) — wenn die
  Fork-Analyse viel Drift zeigt.
- **Eigentümer als Person** über mehrere Clients; `owner` und `hub` als Spalten in der Identität (v2-Skizze §3.6).
- **OAuth und Cloud-Flächen** (v2-Skizze §2, §3.9).
- **Fork-Erkennung bis nach Hindsight** (jeder echte Zweig ein Dokument) als Sink-Option. Der User wünscht sie sich
  am Ende, aber erst, wenn die Fork-Analyse zeigt, dass die Abtipp-Treue höher ist als erwartet (2026-10-26).
  Begründung für die Reihenfolge: Fälschlich mehrfach geladene Chats richten mehr Schaden an und sind
  wahrscheinlicher als verlorene wertvolle Forks. Mit einer WebUI: die Ähnlichkeit der Zweige als Wert zeigen
  (dasselbe Maß wie in §9) und den User mehrere Forks aktivieren lassen.
- **Löschen** eines Chats (DB und Hindsight `DELETE …/documents/{id}`).

## 11. Risiken

- **Abtipp-Treue:** Bei langen Chats weicht das Modell beim Abtippen ab. In der DB harmlos (Forks), Hindsight
  bekommt nur den letzten Zweig. Lässt das Modell Turns weg, fehlen sie im Hindsight-Dokument; die DB hat den alten
  Zweig noch. Die Fork-Analyse macht beides sichtbar.
- **Gleiche Eröffnung ohne `chat_id`** (§5).
- **Last auf Hindsight:** Jeder Retain löst LLM-Extraktion auf dem Mini aus; ein Replace extrahiert den ganzen Chat
  neu. Kosten wachsen mit Chatlänge × Zahl der Saves. Eine zweite Bank hat die Instanz schon einmal überlastet (A/B-Test
  der Pipeline); für einen Versuch mit wenigen Nutzern vertretbar, im Auge behalten.
- **Token-Kosten:** Jeder Save trägt den ganzen Chat in den Tool-Argumenten.
- **Prompt-Injection → Save:** Ein Agent, der fremde Inhalte gelesen hat, kann zu einem Save mit erfundenem Inhalt
  gebracht werden. Begrenzt: nur in die eigenen Chats des Clients, nur mit Scope, Claude zeigt den Tool-Aufruf zur
  Freigabe (außer bei automatischer Freigabe).
- **Secrets in geteilten Banken:** Teilen sich mehrere Nutzer eine Bank, landen Secrets aus einem Chat bei allen.
  Kein Scan in diesem Zyklus; der Scan kommt mit den Zusammenfassungen.
- **Call-Log:** ohne den Haken aus §7a landeten die ersten 200 Zeichen jedes Turns im Log; mit ihm nur Zahlen.

## 12. Reihenfolge

1. **Live-Probe** gegen Hindsight 1.0.0 (Ground Truth, Projektlektion „verifizieren, nicht annehmen“): Legt ein
   Retain in eine neue Bank diese an, oder braucht es einen eigenen Aufruf? Ist der Key für REST derselbe wie das
   MCP-Token des Proxys? Ersetzt ein Retain mit gleicher `document_id` weiterhin? Was liefert ein asynchroner
   Retain zurück (eine Operations-ID?), wie fragt man ihren Status ab, und ist eine später fehlgeschlagene Extraktion
   dort sichtbar (§7)? Liest `/mcp/<neue bank>/` mit der bestehenden Tool-Allowlist? Abweichungen gehen vor.
2. Bau gegen Fakes (Hindsight-REST-Fake wie `tests/fake_lightrag.py`): Quelle, DB und Tool; Sink; Fork-Analyse; Doku.
3. **Live-Ende-zu-Ende:** Save aus Claude Desktop, DB prüfen, Hindsight-Dokument prüfen, erweiterten Chat erneut
   speichern (Replace), Fork-Analyse laufen lassen.

## 13. Dem Builder überlassen

- Modulschnitt in `sources/pipeline/` (z. B. `schema.py`, `store.py`, `capabilities.py`, `config.py`, `forks.py`,
  `sink/hindsight.py`, `sink/runner.py`) und wie die Fork-Analyse in `cli.py` eingehängt wird (Grenze: dort nur die
  Anbindung, die Logik im Ordner der Quelle).
- SQLite-Zugriff aus asyncio (z. B. `asyncio.to_thread` mit einer Verbindung und einem Lock).
- Backoff (Grenzen: wachsend, gedeckelt, ein Dokument blockiert keine anderen), Default-Intervall.
- Wortlaut von Tool-Beschreibung und Bestätigung (Grenzen §4).
- Ähnlichkeitsmaß, Schwelle und Ausgabeformat der Fork-Analyse.
- Was `kp smoke` prüft (mindestens: DB öffnet, Sink-Ziele erreichbar; offene und fehlgeschlagene Chats als Warnung).

## 14. Doku

- `sources/pipeline/README.md` (Tool, Ablauf, Config, die Tabelle aus §5, Rückweg, Fork-Analyse).
- `config.example.toml`: auskommentierter Block wie in §8, mit der Regel zur Pipeline-Bank.
- Haupt-Design: §3 Umfang (dieser Plan), §7 (was `write` bei `pipeline` heißt: Chat speichern), §12 (Haken für die
  Log-Zusammenfassung, §7a), §16.2 (REST-Schreiben durch den Sink), §19 (Budget-Zeile).
- Projekt-README, wo es Quellen und Tools aufzählt.

**Grobes Budget:** Schema/Store ~150 Zeilen, Tool ~80, Sink ~150 (mit Warten auf die Operation), Fork-Analyse ~100,
Config ~50, Core-Haken ~15 — rund 550 plus Tests.
