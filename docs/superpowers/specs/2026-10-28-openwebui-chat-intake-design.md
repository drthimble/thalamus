# OpenWebUI-Chats in Hindsight-Banken — Design

**Datum:** 2026-10-28
**Status:** Im Brainstorming mit dem User abgestimmt (2026-10-28); Builder-Check gelaufen, Antworten eingearbeitet
(§4, §5.1, §5.3, §5.4, §5.5, §8); Claudes markierte Entscheidungen vom User bestätigt (2026-10-28). Noch nicht zur
Planung freigegeben.
**Bezug:** Löst das MCP-Experiment ab: Plan 10, Spec `2026-10-22-pipeline-chat-intake-design.md`, Code auf dem
Branch `experiment/mcp-for-knowledge-pipeline`, nicht gemergt. Warum es endet und welche Wege für Claude geprüft
wurden, steht in `2026-10-28-chat-intake-beyond-mcp-design.md`. Vorbild für Lineage und Forks ist die
knowledge-pipeline, `docs/specs/2026-06-06-phase2-lineage-sink-design.md`.

## 1. Worum es geht

Der User will Wissen aus KI-Chats sammeln, ohne Chats zu exportieren und zu importieren. Das Speichern per MCP
(Plan 10) trägt nur kurze Chats und fällt weg. OpenWebUI ist der bessere Eingang:
- Alle potenziellen Nutzer haben Zugriff auf eine gemeinsame OpenWebUI-Instanz, nur relativ wenige auf Claude.
- Der Server gehört uns. Es tippt kein Modell ab, es gibt keine inoffizielle API und keinen Export.
- Die Chats liegen in der eigenen Datenbank, nach Claudes Stand als Baum: `history.messages` mit `id`, `parentId`,
  `childrenIds`, Zeitstempel und Modell je Nachricht, dazu `currentId` für den Zweig, den der Nutzer sieht. Forks
  lassen sich also zuverlässig erkennen.

**Ziele des Users:**
- Kurz- wie langfristig mehrere zentrale Wissensbasen, dazu ein oder zwei persönliche für einige Core-User.
- Keine persönliche Bank pro Nutzer: Die Extraktion in Hindsight kostet Tokens und würde die geteilten Banken
  bremsen.
- Der Prototyp bleibt bei `config.toml`. Mehrere Tokens schreiben in eine Bank, ein Token in mehrere Banken. Viele Nutzer
  auszustatten, braucht später eine andere Bereitstellung.

**Neustart:** Gebaut wird neu von `main` aus. Teile und Ideen aus dem Experiment-Branch werden übernommen, wo sie
passen (§7).

## 2. Ziele, Nicht-Ziele, Anti-Ziele

**Ziele**
- Ein Teilen-Knopf in OpenWebUI schickt einen Chat in eine Bank, die der Nutzer wählt.
- „Alles speichern“ pro Nutzer in ein festes Ziel, für Core-User.
- Exakte Lineage: Der Proxy hält den ganzen Baum, und jeder Zweig wird ein Hindsight-Dokument (every-fork-wins wie
  in der knowledge-pipeline).
- Rückweg ohne neuen Code: eine normale `type = "hindsight"`-Quelle pro Bank, wie bisher.
- Entfernbar: eigener Ordner im Proxy, eine Zeile in der Registry, Config-Abschnitt, Doku, und die Function in
  OpenWebUI. Einzige Änderung am Core ist ein allgemeiner Haken für HTTP-Routen (§5.1); er darf beim Entfernen
  bleiben.

**Nicht-Ziele**
- **Speichern per MCP** (`chats_save`) entfällt. Es kommt vielleicht später zurück, als Zusammenfassung. Vorher will
  der User mit Nutzern reden, was ihnen lieber ist: eine automatische Zusammenfassung, oder sie schreiben sie selbst
  und speichern sie dann.
- **Die Wege für Claude** (Sammler-App für Claude Code, Selbst-Export von claude.ai) sind geparkt; siehe die Notiz
  im Bezug.
- **Bereitstellung für alle Nutzer**, OAuth, eine persönliche Bank für jeden.
- **Löschen und Zurückziehen** eines geteilten Chats.
- **Lesen aus OpenWebUI heraus:** Wie Nutzer die Banken in OpenWebUI abfragen, ist ein eigenes Thema.
- **Zusammenfassungen und Secret-Scan.**
- **Die Fork-Analyse** aus Plan 10 entfällt. Bei exakten Forks braucht es keine Ähnlichkeitsprüfung.

**Anti-Ziele** (wäre ein Fehlschlag, auch wenn es technisch läuft)
- Reasoning, Tool-Ergebnisse, Inhalte von Dateien oder RAG-Quellen landen in einer Bank.
- Ein Chat landet in einer Bank, die der Nutzer nicht gewählt hat und die nicht „all“ ist.
- Falsche Forks landen als Beinahe-Doppel in Hindsight.
- Der Proxy hält einen Schlüssel, mit dem er alle Chats lesen kann.
- Der Proxy glaubt OpenWebUI, wer der Nutzer ist; die Identität kommt nur aus dem Token.
- Ein Teilen geht verloren, weil Hindsight nicht erreichbar ist, oder es wartet auf Hindsight.
- Der Code verteilt sich so über den Core, dass er sich nicht mehr sauber entfernen lässt.

## 3. Ablauf

```
OpenWebUI, Function des Nutzers
  Teilen-Knopf ──GET  Ziele (Token)───────────────────────▶ Proxy: Sinks, in denen der Client steht
             ◀── Liste ─────────────────────────────────────
  Ziel gewählt ──POST Chat-Datensatz + Ziel (Token)───────▶ Proxy: prüfen → normalisieren → Store (Baum)
             ◀── ok, sofort ────────────────────────────────    (kein Warten auf Hindsight)
  Filter „alles speichern“ ──POST nach jeder Antwort──────▶ wie oben, Ziel aus der persönlichen Einstellung

Hintergrund (pro Sink): Chats mit diesem Ziel (oder alle, bei „all“) → geänderte Zweige → Hindsight retain
Lesen: [sources.<bank>] type = "hindsight" (bestehender Code)
```

## 4. In OpenWebUI: eine Function

- **Teilen-Knopf** (Action am Chat):
  - Der Nutzer klickt. Die Function holt beim Proxy die Ziele, die sein Token beschreiben darf, und fragt in einem
    kurzen Dialog nach einem davon.
  - Sie schickt den Chat mit dem gewählten Ziel. Die Oberfläche meldet sofort, wohin gespeichert wurde, oder warum
    nicht.
  - Geht der Chat weiter, klickt der Nutzer erneut (Entscheidung des Users). Eine Bank bekommt Neues nur durch
    einen Klick für genau diese Bank (§5.5).
- **„Alles speichern“** (Filter, `outlet`, nach jeder Antwort; Entscheidung des Users):
  - Eine persönliche Einstellung der Function (UserValve) nennt ein Ziel, z. B. die Bank eines Core-Users. Standard:
    aus. Zur Wahl stehen nur Sinks, die das erlauben (`auto = true`, §5.5).
  - Ist sie gesetzt, schickt der Filter nach jeder Antwort den Chat mit diesem Ziel, als automatischer Upload
    gekennzeichnet. Die Ruhezeit des Sinks (§5.5) hält ihn zurück, bis der Chat ruht.
  - Temporäre Chats überspringt der Filter.
- **Identität** (*Claudes Entscheidung, vom User bestätigt*):
  - Jeder Nutzer trägt einmal sein eigenes Proxy-Token in die persönlichen Einstellungen der Function ein.
  - Der Proxy bleibt damit, wie er ist: Identität aus dem Token, Rechte aus der Config.
  - Ohne Token meldet der Knopf, dass Teilen nicht eingerichtet ist. Teilen kann nur, wer ein Token bekommen hat;
    das schützt auch die Qualität der zentralen Banken.
  - Das Token liegt in der Datenbank von OpenWebUI und ist für dessen Admin lesbar. Für den Prototyp ist das
    vertretbar, der Admin ist der User selbst.
- **Was geschickt wird:** der Chat-Datensatz, wie OpenWebUI ihn hält: der ganze Baum mit IDs, `parentId`,
  Zeitstempeln und `currentId`, unverändert. Gefiltert wird im Proxy. Ob die Function den Datensatz lesen kann,
  klärt die Probe (§8). *Claudes Entscheidung, vom User bestätigt:* Geht das nicht, endet die Planung dort und
  es geht zurück ins Design. Einen Rückfall auf den Zweig aus dem Request, mit der Inhalts-Hashkette aus Plan 10,
  plant der Builder nicht mit.
- **Die Function bleibt klein.** Sie hängt an der Function-API von OpenWebUI; die eigentliche Arbeit macht der
  Proxy.
- **Verworfen: Der Proxy holt per Tag.** Ein Admin-Key liest die Chats, Zustimmung wäre ein Tag am Chat. Dagegen
  spricht:
  - Der Nutzer bekommt keine Rückmeldung.
  - Es gibt einen Verzug.
  - Der Proxy hielte einen Schlüssel, der alle Chats lesen kann.
  - OpenWebUI erzeugt Tags auch selbst per LLM, ein Ziel-Tag könnte zufällig entstehen.

## 5. Im Proxy

### 5.1 Ort und Eingang

- **Ort** (*Claudes Entscheidung, vom User bestätigt*): im knowledge-proxy, als eigener Ordner wie Plan 10.
  Hier liegen Tokens, Scopes, Config, `kp smoke` und der Rückweg zu den Banken; dasselbe Token schreibt und liest.
  Die knowledge-pipeline hat kein Mehrbenutzer-Modell.
- **Eingang:** zwei HTTP-Routen am Proxy, neben `/mcp`, auf demselben Port, mit Bearer-Token wie bisher und Scope
  `<name>:write`:
  - die Ziele des Clients abfragen;
  - einen Chat mit einem Ziel schicken.
- **Haken im Core** (*Claudes Entscheidung, vom User bestätigt*): Heute kennt der Core nur MCP-Tools. Eine
  Quelle ohne Tool kann weder Routen anmelden noch `<name>:write` anbieten; die Scope-Prüfung beim Start würde
  einen Client mit diesem Scope ablehnen. Deshalb kommt ein kleines, optionales Protokoll dazu, neben `HasContract`:
  Eine Quelle meldet darüber Routen und Scopes an. Das ist dieselbe Art Ausnahme wie der Log-Haken in Plan 10, und
  er darf beim Entfernen bleiben.
  - Routen über FastMCP gehen am Token-Prüfer vorbei. Sie prüfen das Token deshalb selbst
    (`ClientRegistry.verify`) und setzen `CLIENT`.
  - Ein zweiter Port ist verworfen, weil der Container ihn zusätzlich veröffentlichen müsste.
- **Eigentümer** ist der Client aus dem Token, nie ein Feld in den Daten. Ein Ziel, in dessen Sink der Client nicht
  steht, wird abgelehnt.

### 5.2 Normalisieren

- Ein neuer `openwebui`-Normalizer behält nur den sichtbaren Text von User und Assistent. Er entfernt:
  - Reasoning, das OpenWebUI als `<details type="reasoning">` in den Text schreibt;
  - Tool-Aufrufe und ihre Ergebnisse;
  - RAG-Quellen und Zitate;
  - Inhalte angehängter Dateien.
- Dazu NFC und das Entfernen von NUL-Bytes wie in der Pipeline. Der Rohdatensatz wird weder abgelegt noch geloggt.

### 5.3 Identität und Lineage

- **Chat:** `document_id` = `{client}:{sha256(OpenWebUI-Chat-ID)[:32]}`, die Formel der Pipeline mit der Chat-ID
  als Anker. Der Client steht vorn, damit niemand über eine fremde Chat-ID in den Baum eines anderen schreibt.
- **Der Baum von OpenWebUI ist maßgeblich** (*Claudes Entscheidung, vom User bestätigt*):
  - `key` ist die Nachrichten-ID von OpenWebUI, `parent_key` die `parentId`. Dazu die Zeitstempel der Quelle
    (`ts_source = "original"`).
  - Die Event-ID wird aus Quelle, Chat und Nachrichten-ID gebildet, nicht aus dem Inhalt. Das ist die Trennung von
    Inhalt und Event aus der v2-Skizze, §3.5.
  - Ändert OpenWebUI den Text einer Nachricht an Ort und Stelle, wird er aktualisiert; es entsteht kein neuer Zweig.
    Mit der Inhalts-Hashkette der Pipeline würde jede solche Bearbeitung einen falschen Zweig erzeugen, und
    every-fork-wins schickte ihn als Beinahe-Doppel an Hindsight.
- **Ein Upload ist idempotent.** Bekannte Nachrichten mit gleichem Text ändern nichts, neue kommen dazu, geänderte
  werden aktualisiert. Nachrichten, die in OpenWebUI gelöscht wurden, bleiben im Proxy (Löschen ist ein Nicht-Ziel).
- *Claudes Entscheidung, vom User bestätigt:* **Der zuerst gespeicherte Vorgänger einer Nachricht gilt.**
  Hängt OpenWebUI beim Löschen einer Nachricht deren Kinder um, kommt eine bekannte Nachricht mit anderem `parentId`.
  Der Proxy bleibt dann beim alten Baum. Sonst verschöben sich Fork-Suffixe und Dokument-IDs, und alte Dokumente
  blieben in Hindsight verwaist. Maßgeblich ist der Baum von OpenWebUI also für neue Nachrichten und für Texte, nicht
  für die Lage bekannter Nachrichten.

### 5.4 Was an Hindsight geht

- **every-fork-wins** wie in der knowledge-pipeline (Lineage-Design §1 und §4): Jeder Zweig, also jeder Pfad von der
  Wurzel bis zu einem Blatt, wird ein eigenes Hindsight-Dokument.
  - **Begründung des Users dort:** Forks sind selten, tragen aber echtes Wissen: den Stand über die Zeit,
    parallele Erkundung, dieselbe Frage an mehrere KIs. In OpenWebUI sind das zum Beispiel die Antworten mehrerer
    Modelle auf dieselbe Frage.
  - **Dokument-ID eines Zweigs** wie dort: Der zuerst gesehene Zweig behält die `document_id` des Chats, spätere
    hängen einen Suffix aus den IDs ihrer Fork-Entscheidungen an. Das ist stabil, auch wenn der Zweig weiterwächst.
    Die Logik wird aus `spine/sink/branches.py` portiert, 55 Zeilen.
- *Claudes Entscheidung, vom User bestätigt:* **Welche Zweige ein Dokument werden.** Ein Baum aus OpenWebUI
  enthält mehr als echte Forks. Nach dem Normalisieren gilt deshalb:
  - Leere Knoten fallen weg: abgebrochene oder fehlgeschlagene Antworten, leere Platzhalter, Antworten nur aus
    Reasoning oder Tool-Aufrufen.
  - Eine unbeantwortete User-Nachricht am Ende eines Zweigs wird abgeschnitten.
  - Ein Zweig, der nur der Anfang eines anderen ist, wird kein eigenes Dokument.
  - Ein Chat mit nur einem Zweig behält ihn.
- **Sink-Option `branches = "current"`:** nur der Zweig, den der Nutzer in OpenWebUI sieht (`currentId`).
  *Claudes Entscheidung, vom User bestätigt:* Das Dokument trägt dann die `document_id` des Chats. Ein neuer
  sichtbarer Zweig ersetzt den alten wie in Plan 10, statt daneben ein Beinahe-Doppel zu bilden. Es gilt die
  `currentId` des Uploads, der den Sink auslöst (§5.5); sie wird pro Upload gespeichert.
- **Darstellung** wie in Plan 10: `User: …` / `Assistant: …`, durch Leerzeilen getrennt. `context` ist der Titel des
  Chats, `timestamp` die Zeit der letzten Nachricht des Zweigs, dazu das Tag `client:<name>`.

### 5.5 Ziele und Sinks

- **Ein Ziel ist ein Sink** (*Claudes Entscheidung, vom User bestätigt*). Die Ziel-Liste eines Clients sind die
  Sinks, in deren `clients` er steht, mit einem `label` für den Dialog. Damit ist ein eigener Marker-Begriff unnötig.
  - Ein Chat merkt sich die Ziele, die für ihn gewählt wurden; sie sammeln sich an.
  - Ein Sink nimmt einen Chat, wenn er für ihn gewählt wurde. Ein Sink mit `all = true` nimmt jeden Chat seiner
    Clients, egal für welches Ziel er geschickt wurde. Das ist der „Sink mit allem“ des Users.
- **Ein Sink handelt nur auf Uploads, die ihn nennen.** Ein Sink mit `all = true` handelt auf jeden Upload seiner
  Clients. Das folgt aus der Entscheidung des Users „erneut klicken“.
  - Der Sink schickt den Chat mit den Nachrichten, die dieser Upload enthielt.
  - Was danach über Uploads für andere Ziele dazukommt, etwa über „alles speichern“ in die eigene Bank oder über
    einen Klick für eine zweite Bank, rückt diesen Sink nicht weiter. Eine zentrale Bank wächst nur durch einen
    Klick für sie.
  - Wie der Store den freigegebenen Stand pro Sink festhält, bleibt dem Builder überlassen.
- *Claudes Entscheidung, vom User bestätigt:* **„Alles speichern“ nur in erlaubte Sinks.** Automatische
  Uploads gehen nur an Sinks mit `auto = true` (Standard aus); für alle anderen lehnt der Proxy sie ab. Sonst könnte
  jeder Token-Inhaber alle seine Chats in eine zentrale Bank leiten, mit den Risiken aus §9.
- **Ruhezeit `settle`** pro Sink: Ein Chat geht erst raus, wenn der letzte Upload, der diesen Sink nennt, älter ist
  als `settle`. Für Banken mit „alles speichern“ verhindert das, dass Hindsight jede Zwischenfassung neu extrahiert.
  Standard 0: Ein geteilter Chat geht sofort raus.
- **Nur geänderte Zweige** werden neu geschickt. Jeder Retain extrahiert den ganzen Zweig neu.
- **Vom Sink aus Plan 10 bleibt:**
  - ein Dokument zur Zeit;
  - „gesendet“ heißt von Hindsight fertig verarbeitet (asynchroner Retain, dann die Operation abfragen);
  - Backoff, und ein scheiterndes Dokument blockiert die anderen nicht;
  - eigener httpx2-Client, Token nur an `url`;
  - kein Lock für die REST-Route.
- **Regel, nicht Code:** Keine Sink-Bank ist die Bank `knowledge` der knowledge-pipeline.

**Config-Skizze** (Namen dem Builder überlassen):

```toml
[sources.chats]
type = "<neuer Typ>"
max_chat_kb = 1024

[sources.chats.sinks.netzwerk]
type = "hindsight"
label = "KB Netzwerk"
url = "http://hindsight:8888"
bank = "kb_netzwerk"
token_env = "KP_HINDSIGHT_TOKEN"
clients = ["anna", "bert", "tc"]

[sources.chats.sinks.tc_mine]
type = "hindsight"
label = "Mein Gedächtnis"
url = "http://hindsight:8888"
bank = "tc_memory"
token_env = "KP_HINDSIGHT_TOKEN"
clients = ["tc"]
auto = true                             # erlaubt „alles speichern“
settle = "30m"
# all = true
# branches = "current"

[clients.anna]
token_sha256 = "…"
scopes = ["chats:write", "kb_netzwerk:read"]
```

## 6. Grundsätze aus dem Experiment, die bleiben

- Thinking und Reasoning werden nie gespeichert, ebenso wenig Tool-Ergebnisse und Dateiinhalte.
- Opt-in: Ein Chat wird nur gespeichert, wenn der Nutzer ihn teilt oder „alles speichern“ eingeschaltet hat.
- Kein Weg um Schutzmechanismen herum und nichts Inoffizielles; das betrifft vor allem die Claude-Wege.

## 7. Was aus dem Experiment übernommen wird

| Teil (Branch `experiment/mcp-for-knowledge-pipeline`) | |
|---|---|
| `schema.py` (Lineage-Port, NFC, `build_events`) | übernehmen; Event-ID aus der Nachrichten-ID (§5.3) |
| `store.py` (events, chats, saves, sink_state) | anpassen: Baum statt linearer Kette, Update geänderter Texte, `saves` = Uploads mit Ziel, Sink-Zustand pro Zweig |
| `sink/hindsight.py` (REST-Retain, Operation abfragen) | übernehmen |
| `sink/runner.py` (Schleife, Backoff, eins nach dem anderen) | übernehmen; Ruhezeit, Ziele, Zweige dazu |
| `sink/render.py` | übernehmen |
| `config.py` | anpassen: `label`, `all`, `auto`, `settle`, `branches` |
| `__init__.py` (Anbindung, Smoke) | anpassen: HTTP-Routen statt MCP-Tool |
| `capabilities.py` (`chats_save`), Anker über die erste Nachricht | entfällt |
| `forks.py` und `kp pipeline forks` | entfällt |
| Core-Haken für die Log-Zusammenfassung (`Capability`) | entfällt (kein MCP-Tool); stattdessen der Routen-Haken (§5.1) |
| Branch-Logik | neu, portiert aus `spine/sink/branches.py` der knowledge-pipeline |

## 8. Reihenfolge

1. **Probe** gegen die eingesetzte OpenWebUI-Version:
   - Was bekommen eine Action und ein `outlet`-Filter vom Chat?
   - Kann die Function den ganzen Datensatz lesen, mit Baum, IDs, Zeitstempeln und `currentId`?
   - Wie sieht ein Dialog mit Auswahl aus?
   - Wie zeigen sich im Baum Bearbeiten (an Ort und Stelle oder als Kopie), Neu-Generieren und mehrere Modelle?
   - Hängt OpenWebUI beim Löschen einer Nachricht deren Kinder um (§5.3)?
   - Wie stehen Reasoning, Tool-Aufrufe, RAG-Quellen und Dateien im Datensatz?
   - Abweichungen von dieser Spec gehen vor. Kann die Function den Datensatz mit IDs nicht lesen, geht es zurück
     ins Design (§4).
2. **Bau gegen Fakes:** Proxy-Seite mit aufgezeichneten Datensätzen aus der Probe, dazu die Function.
3. **Live Ende-zu-Ende** auf dem Mac Mini mit OpenWebUI:
   - einen Chat in eine zentrale Bank teilen;
   - ihn weiterführen und erneut teilen;
   - einen Fork erzeugen;
   - „alles speichern“ ausprobieren;
   - über die Rückweg-Quelle lesen.

## 9. Risiken

- **Last auf Hindsight:** every-fork-wins vervielfacht die Extraktion, jeder Zweig ist ein Dokument. Gegenmittel sind
  die Ruhezeit, nur geänderte Zweige und, wo nötig, `branches = "current"`.
- **Secrets in geteilten Banken:** Noch gibt es keinen Scan; der kommt mit den Zusammenfassungen.
- **Qualität der zentralen Banken:** Geteilt wird ohne Prüfung. Bisher begrenzt das nur, wer ein Token bekommt.
- **Updates von OpenWebUI** können die Function-API brechen. Deshalb bleibt die Function klein, und die Probe wird
  bei einem Update wiederholt.
- **Das Token im Datensatz von OpenWebUI** ist für dessen Admin lesbar (§4).

## 10. Dem Builder überlassen

- Name des Quellentyps und Ordners, Modulschnitt, Form der Routen, Upload-Grenzen.
- Form des Ziel-Dialogs und Wortlaut der Rückmeldungen.
- Wie die Function den Chat liest (Datensatz oder Request), nach der Probe.
- Zuschnitt des `openwebui`-Normalizers, nach der Probe.
- Sink-Zustand pro Zweig, Defaults und Grenzen von `settle` und Backoff.
- Welcher Zweig als zuerst gesehen gilt, wenn schon der erste Upload Forks hat, z. B. nach Zeitstempel, dann nach
  `childrenIds`. Ob ein neuer Titel allein ein erneutes Senden auslöst. Pfad der Datenbank und Name in der Config,
  getrennt von der Datenbank des Experiments.
- Was `kp smoke` prüft: mindestens die Datenbank, ob die Sink-Ziele erreichbar sind, und offene oder scheiternde
  Chats als Warnung.
- Verteilung und Installation der Function in OpenWebUI.

## 11. Doku

- README im Ordner der Quelle: Ablauf, Config, Ziele und Sinks, Lineage, Rückweg.
- `config.example.toml`: ein auskommentierter Block, mit der Regel zur Pipeline-Bank.
- Eine kurze Anleitung zur Function: installieren, Token eintragen, „alles speichern“.
- Haupt-Design: §3 Umfang, §7 (was `write` hier heißt), §16.2 (REST-Schreiben durch Sinks), §19 Budget.
