# Chats ohne Abtippen: Ergebnis des MCP-Tests und ein Sammler-Eingang — Design-Nachtrag

**Datum:** 2026-10-28
**Status:** Notiz aus dem Brainstorming mit dem User (2026-10-28); **noch nicht zur Planung freigegeben**. Der User
will zuerst den Selbst-Export der Mitglieder von claude.ai real sehen und ausprobieren (§5). OpenWebUI als weitere
Quelle ist im Gespräch und kommt als eigener Abschnitt dazu.
**Bezug:** Nachtrag zu `2026-10-22-pipeline-chat-intake-design.md` (Plan 10, Branch `claude/bold-dijkstra-cceacf`,
noch nicht auf `main`), dort §1 (Testfrage), §4 (Tool), §5 (Wiedererkennen), §10 (Später), §11 (Risiken), und zur
Ergebnis-Notiz von Task 7 in `docs/superpowers/plans/2026-10-26-plan-10-pipeline-chat-intake.md`.

## 1. Befund aus Task 7

- **Kurze Chats gehen.** Zwei Saves aus Claude Desktop (5 und 11 Turns) liefen durch, 0 Forks; das Modell hat die
  ersten 5 Turns wortgleich abgetippt.
- **Lange Chats werden blockiert.** Zwei Versuche, beide aus Claude Desktop: ein reiner Chat (Software-Thema, MCP in
  Django, lang) und eine Claude-Code-Session im Code-Tab (gut 300.000 Tokens). Beide Male hat der Sicherheitsfilter
  die Antwort mit dem `chats_save`-Aufruf angehalten, der Aufruf lief nie. Die Meldung: Opus 5.5's safeguards
  flagged this message, mit dem Detail `[reasoning_extraction]` und dem Angebot, mit Sonnet 4.6 weiterzumachen oder
  Feedback zu senden.
- **Unabhängig vom Filter gibt es eine zweite Grenze:** Ein Chat dieser Länge passt nicht in die Ausgabe einer
  einzigen Antwort, und `max_chat_kb` (1 MB) wäre überschritten. Gemessen am größten Claude-Code-Transkript dieses
  Projekts: 6,4 MB JSONL, davon rund 85 KB sichtbarer Text (31 User-, 143 Assistant-Abschnitte). Groß ist also nicht
  der Chat, sondern das, was das Modell beim Abtippen erzeugen müsste.
- **Nebenbefund:** Hindsight extrahiert die Bitte „save this chat“ selbst als Erfahrung (Rauschen).

**Antwort auf die Testfrage der Spec** („Wie weit kommen wir mit MCP-Saves allein?“): nur bis zu kurzen Chats. Für
das eigentliche Ziel (alle Chats einer Person in ihr Gedächtnis, ohne Export/Import) reicht das nicht. Die
Zusammenfassung ist höchstens eine Notlösung; das Ziel bleibt der ganze Chat.

## 2. Grundsätze für jeden Weg

- **Nicht um den Schutz herum bauen.** Kein Zerstückeln eines fertigen Chats in Saves, die unter dem Filter bleiben,
  kein Abstimmen auf den Filter, keine Proben. Schlägt er im normalen Betrieb an, ist das die Antwort. Fehlalarme
  meldet der User über „send feedback“; das Design hängt nicht davon ab.
- **Thinking wird nie gespeichert**, auf keinem Weg. Ebenso wenig Tool-Aufrufe und -Ergebnisse, Subagenten und die
  Einschübe der Clients: nur der sichtbare Text von User und Assistent, wie in den Normalizern der knowledge-pipeline.
  Die Gründe für Entscheidungen stehen im sichtbaren Gespräch, nicht im Reasoning des Modells.
- **Opt-in bleibt:** pro Chat (Marker, §4.2) oder einmal pro Person („alles“). Kein Admin-Zugriff auf alle Chats.
- **Nichts Inoffizielles für die Breite:** keine Frontend-API von claude.ai, keine Login-Cookies, kein App-Cache.
  Der User nutzt die Frontend-API heute per JS-Skript aus der Developer Console
  (`tools/claude_chat_export.js` in der knowledge-pipeline, seit rund neun Monaten stabil); das bleibt sein eigener
  Weg, nicht der für andere Nutzer. Gründe: Bedienung über die Konsole und manueller Upload, und offen, wie lange
  Anthropic das bei vielen Nutzern duldet.

## 3. Geprüfte Wege

| Weg | Ergebnis | Grund |
|---|---|---|
| Wortgetreuer MCP-Save (Plan 10) | bleibt, für kurze Chats | Filter und Ausgabegrenze bei langen |
| Alten Chat in Stücken per MCP speichern | verworfen | wäre ein Weg um den Schutz herum (§2) |
| Inkrementeller Save (Spec §10) | keine Lösung | der erste Save eines langen Chats bleibt groß; hilft nur, wer unterwegs speichert |
| Journal-Modus: jede Runde per MCP mitschreiben, Freigabe am Ende per MCP, sonst Löschen nach 1–2 Tagen ohne Update | zurückgestellt, höchstens nach einem Spike | siehe unten |
| Gegengelesene Zusammenfassung per MCP | zurückgestellt (Notlösung) | Ziel ist der ganze Chat |
| Claude-Code-Transkript von der Platte | **Weg A** (§4) | vollständig, exakt, kein Modell beteiligt |
| Claude-Code-Plugin mit `/save-chat` | möglich, nicht gewählt | siehe unten; der User bevorzugt eine kleine App |
| Chrome-Add-on auf die Frontend-API | verworfen | beim Bau des JS-Skripts ging die API aus einem Add-on nicht; inoffiziell |
| Bookmarklet statt Konsole | verworfen für die Breite | löst nur die Bedienung, nicht die Duldungsfrage |
| Lokales Plugin im Chat-Tab von Claude Desktop | gibt es nicht | `.mcpb`-Extensions, MCP Apps, MCP-Prompts, Skills und Mods sehen den Verlauf nicht; jeder Weg aus dem Chat-Tab führt durch die Ausgabe des Modells |
| Lokaler Speicher von Claude Desktop | verworfen | Chat-Tab: nichts Lesbares (IndexedDB für claude.ai 3,5 MB ohne Nachrichten, sonst Caches); Code-Tab: nur Metadaten, das Transkript ist das normale Claude-Code-JSONL |
| Export durch den Owner, Compliance-Zugriff | verworfen | kein Opt-in; „erst alles sperren, dann freigeben“ trägt nicht |
| Selbst-Export der Mitglieder | **Weg B** (§4), Voraussetzung offen (§5) | offiziell, Opt-in pro Person |

**Journal-Modus**, warum zurückgestellt: Er würde Forks sauber lösen. Das Tool gibt pro Runde eine `turn_id` zurück,
das Modell nennt beim nächsten Aufruf die letzte, die es im Kontext sieht. Bei Bearbeiten oder Regenerieren rollt
der Kontext zurück, das Modell nennt den richtigen Vorgänger, und es entsteht ein echter Fork statt Drift. Dagegen
stehen vier Punkte:
- Das Modell muss in jeder Runde daran denken, und eine Lücke fällt in der Kette nicht auf.
- Jede Antwort wird zweimal ausgegeben, also etwa doppelte Ausgabe-Tokens und Wartezeit, dazu ein sichtbarer
  Tool-Aufruf pro Runde.
- Der Inhalt liegt vor der Zustimmung auf dem Server; das widerspricht §1 der Spec („kein passives Mitschneiden“).
- Er wirkt nur im Chat-Tab von Claude Desktop über die lokale Config; claude.ai bräuchte OAuth.

**Plugin-Fakten** (Claude-Code-Doku, 2026-10-28), falls der Weg später gebraucht wird:
- Ein `!`-Befehl in einem Skill oder Command startet immer einen Modell-Turn.
- Ohne Modell-Turn geht es mit einem Plugin-Hook auf `UserPromptExpansion`. Der Hook bekommt `transcript_path` und
  `session_id`, lädt hoch und blockiert den Befehl (Exit 2). Der Befehl heißt dann `/<plugin>:save-chat`.
- Ein bloßes `/save-chat` ginge nur als Mod (CLI ab 2.1.287, Desktop ab 2.1.286). Mods sind per Policy und von
  Anthropic abschaltbar.
- `SessionEnd` hat 1,5 s Budget und taugt nicht zum Hochladen.
- Hooks feuern laut Doku in CLI und Desktop gleich; für den Code-Tab ist das nicht ausdrücklich belegt.

## 4. Richtung: ein Sammler-Eingang neben `chats_save`

### 4.1 Die App beim Nutzer

- **Quellen:**
  - Weg A: die Claude-Code-Transkripte unter `~/.claude/projects/`, auch die aus dem Code-Tab von Claude Desktop.
  - Weg B: die Export-Zips von claude.ai im Download-Ordner, und die Dateien des JS-Skripts, die dasselbe Format
    haben.
- **Was sie schickt, bestimmt der Proxy:** Die App fragt ihn, was er von ihrem Client will: „alles“ oder die Marker
  der Sinks, in denen der Client steht. *Claudes Entscheidung (vom User noch zu prüfen):* Die Server-Config ist die einzige
  Wahrheit; die App hat keine eigene Auswahl-Config.
- **Sie wählt lokal aus** (Suche nach dem Marker als feste Zeichenkette) und lädt nur neue oder geänderte
  Konversationen hoch, roh und unverändert. Damit verlassen unmarkierte Chats den Rechner nie, und der große
  Gesamt-Export geht nicht über die Leitung.
- **Claude Code löscht Transkripte** standardmäßig nach 30 Tagen (`cleanupPeriodDays`). Die App muss öfter laufen,
  oder man erhöht den Wert.
- Der User denkt an etwas Simples, für Claude Code allein etwa ein rsync über den Projekte-Ordner (das entspräche dem
  Modus „alles“).

### 4.2 Marker

- **Form:** eine fest dokumentierte Zeichenkette, z. B. `#memory`.
- **Wann sie zählt:** nur als eigene User-Nachricht, die nach dem Trimmen exakt der Marker ist; Groß- und
  Kleinschreibung egal. Im Fließtext zählt sie nicht, sonst wäre schon das Gespräch, aus dem dieser Nachtrag stammt,
  markiert.
- *Claudes Entscheidung (vom User noch zu prüfen):* Der Marker zählt überall im Chat, nicht nur am Ende. Geht der Chat nach
  dem Marker weiter, kommt die Fortsetzung beim nächsten Durchlauf mit.
- **Vor dem Speichern entfernt:** die Marker-Nachricht und die direkt folgende Antwort des Modells. Das erledigt den
  Nebenbefund aus §1. Welche Marker ein Chat trägt, merkt sich der Proxy deshalb neben dem Chat.

### 4.3 Im Proxy

- **Ein neuer Eingang** in `sources/pipeline/`: HTTP, Bearer-Token des Clients wie bisher; der Eigentümer kommt aus
  dem Token, nie aus den Daten. Er nimmt rohe Konversationen an.
- **Normalisiert wird auf dem Server**, mit den portierten Normalizern der knowledge-pipeline
  (`spine/normalizer/claude_code.py`, 289 Zeilen mit Tests; `spine/normalizer/claude_chat.py`). Grund: Anthropic
  nennt das JSONL-Format ausdrücklich intern, es ändert sich zwischen Versionen. Bricht es, wird an einer Stelle
  repariert statt bei jedem Nutzer. Die Rohdaten werden weder abgelegt noch geloggt.
- **Echte Lineage:** `uuid`/`parentUuid` bzw. `parent_message_uuid` werden zu `key`/`parent_key`, dazu die
  Zeitstempel der Quelle. Das ergibt echte Forks und keinen Drift. Store, `saves`, Sinks und Fork-Analyse aus Plan
  10 bleiben, und die Identität eines Chats folgt der Regel aus Spec §5.
- **Sinks filtern nach Markern:** `markers = ["#memory"]`, `["#Dadeldu"]` oder `"all"`. Ein Sink nimmt einen Chat
  seiner `clients`, wenn der Chat einen seiner Marker trägt oder der Sink „all“ hat. Ohne den Schlüssel bleibt es
  wie in Plan 10 („all“). So bildet die Config beide Ziele aus Spec §1 ab: ein Sink fürs persönliche Gedächtnis,
  einer für die zentrale Wissensbasis, einer mit allem.
- *Claudes Entscheidung (vom User noch zu prüfen):* Ein MCP-Save zählt wie der Marker aus `save_marker` der Quelle. Ohne ihn
  erreicht ein MCP-Save nur Sinks mit „all“. Damit landet ein MCP-Save nicht ungefragt in einem Sink für die
  zentrale Wissensbasis.
- *Claudes Entscheidung (vom User noch zu prüfen):* **Ruhezeit.** Ein Sink schickt einen Chat erst, wenn dessen letzter Save
  älter als `settle` ist. Sonst extrahiert Hindsight bei Sinks mit „all“ jede Zwischenfassung neu (Spec §11, Last).
  Default 0 heißt Verhalten wie in Plan 10.

## 5. Nächster Schritt und Offenes

- **Zuerst (User):** prüfen, ob in der eigenen Claude-Organisation die Owner-Einstellung „Allow members to export their own data“ an ist,
  und den Selbst-Export real ausprobieren. Bekannt laut Anthropic-Hilfe ist bisher:
  - nur Gesamt-Export, kein einzelner Chat;
  - der Download-Link kommt per Mail und läuft nach 24 Stunden ab;
  - Inhalte hochgeladener Dateien fehlen.
- **Zu prüfen am echten Export:**
  - Dauer bis zur Mail. Der User erwartet höchstens wöchentliche Exporte; das ist für ihn okay-ish.
  - Größe.
  - Ob `parent_message_uuid` und Zeitstempel drin sind.
  - Ob Thinking drin ist. Wenn ja, muss der Normalizer es entfernen; das ist am Normalizer zu prüfen.
  Erst danach wird entschieden, ob geplant wird.
- **Haken des Exports**, vom User benannt: Er kommt verzögert, er ist nicht inkrementell (die Dedup im Store fängt
  das ab, die Auswahl in der App hält die Leitung klein), und er enthält alles (die lokale Auswahl, §4.1).
- **OpenWebUI** als weitere Chat-Quelle: im Gespräch. Der Server ist eigener, und alle potenziellen Nutzer haben
  Zugriff, nur wenige haben Claude; damit ist OpenWebUI womöglich relevanter als Weg B.
- **Später:**
  - Löschen bzw. ein Gegen-Marker für Sinks mit „all“.
  - Cowork-Transkripte: `audit.jsonl` unter `~/Library/Application Support/Claude/local-agent-mode-sessions/`,
    gleiche Form.
  - Codex und Gemini CLI.
  - Journal-Spike und Zusammenfassungen (§3).

## 6. Dem Builder überlassen

- Technik der App (Skript, rsync-artig, Menüleisten-App), Plattformen, Verteilung.
- Form des Eingangs und Upload-Grenzen; wie der Proxy der App die Marker nennt; Erkennung geänderter Konversationen
  (Hash, `updated_at`, mtime).
- Wo die Marker eines Chats liegen (Spalte oder Tabelle) und Default sowie Grenzen von `settle`.
