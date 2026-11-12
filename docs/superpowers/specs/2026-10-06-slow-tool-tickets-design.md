# Abholschein für langsame Tools — Design

**Datum:** 2026-10-06
**Status:** Mit dem User abgestimmt (Brainstorming 2026-10-06); umgesetzt mit Plan 1b (2026-10-06,
`docs/superpowers/plans/2026-10-06-plan-1b-slow-tool-tickets.md`; Umfang in §9). Ergänzt
`2026-10-05-knowledge-proxy-design.md` (§7 Auth, §8 Hindsight, §12 Observability).

## 1. Problem

Claude Desktop und Bridges per `npx mcp-remote` (TypeScript-SDK) brechen jede Anfrage nach 60 s
ab. Gemessen in Task 15 (Plan 1): `hindsight_recall` ~35 s, `hindsight_explore` → `cancelled`
nach genau 60,0 s. `reflect` bleibt auch mit schnellerer Hardware langsam (LLM-Synthese). Diese
Clients können langsame Tools heute gar nicht nutzen.

## 2. Ziel und Abgrenzung

- Langsame Tools funktionieren mit jedem Client: Statt eines Timeouts kommt ein **Abholschein**,
  das Ergebnis wird später mit `fetch_result` abgeholt, vom Modell oder auf Nachfrage des Users.
- Clients ohne Einstellung verhalten sich wie heute (Hermes, Claude Code mit langem Timeout).
- Die Quellen bleiben unverändert; alles liegt in der MCP-Schicht (`interfaces/mcp/`), weil das
  60-s-Limit ein Problem der Schnittstelle ist.
- Nicht im Umfang: Persistenz über Neustarts, Abkürzungen im Ablauf einzelner Tools.
- **Warum kein Standard-Mechanismus** (Probe am 2026-10-06, ein Server, der jede eingehende
  Nachricht protokolliert, angebunden über `mcp-remote` 0.14.3):
  - MCP-Tasks (eingeführt 2025-11-25, seit 2026-07-28 die Erweiterung
    `io.modelcontextprotocol/tasks`): Weder `claude-ai` (Claude Desktop) noch der Code-Tab
    (`local-agent-mode-…`) melden `capabilities.tasks` oder die Erweiterung; beide sprechen
    2025-11-25 und melden nur `io.modelcontextprotocol/ui` (und `roots`). FastMCPs eigene
    Task-Umsetzung bräuchte zudem eine Queue mit Worker.
  - Fortschrittsmeldungen: Der `tools/call` trägt keinen `progressToken`; ohne ihn darf der
    Server keinen Fortschritt melden.
  - Claude Code nativ per HTTP braucht den Abholschein nicht: `timeout` pro Server in der Config
    (z. B. `600000`) und eigenes Verschieben in den Hintergrund nach 2 min.
  - Der Job-Speicher bleibt so geschnitten (Job = Task, `fetch_result` ≈ `tasks/result`), dass ein
    Tasks-Adapter ohne Worker darauf aufsetzen kann, sobald ein Client Tasks anbietet.

## 3. Config

```toml
[server]
job_ttl = "1h"          # so lange bleibt ein fertiges Ergebnis abholbar
max_running_jobs = 3    # pro Client mit `wait` gleichzeitig laufende Aufrufe
max_jobs = 20           # pro Client gespeicherte Jobs; die ältesten fertigen fallen raus

[clients.desktop]
wait = "40s"            # ab hier Abholschein; ohne Angabe wartet der Proxy bis zum Ende
```

- `wait` gilt pro Client, die drei Grenzen gelten global. Defaults: `job_ttl = 1h`,
  `max_running_jobs = 3`, `max_jobs = 20`, `wait` nicht gesetzt.
- Alle Dauern positiv; `max_jobs >= max_running_jobs` (sonst Startfehler).
- `wait` muss unter dem Limit des Clients liegen (Claude Desktop: 60 s → 40 s).
- Claude Desktop und Claude Code bekommen getrennte Tokens; nur Desktop bekommt `wait`.

## 4. Verhalten

**Aufruf eines Tools durch einen Client mit `wait`:**
1. Der Handler läuft als Task; der Aufruf wartet höchstens `wait`.
2. Fertig innerhalb `wait` → normale Antwort, wie ohne `wait`.
3. Sonst → der Task wird ein Job, die Antwort ist der Abholschein. Der Task läuft weiter, höchstens
   bis zum Tool-Limit (`Capability.timeout`; ohne Limit unbegrenzt).
4. Bricht der Client schon während des Wartens ab, wird der Task abgebrochen (es gab keinen
   Abholschein).

Welche Tools betroffen sind, entscheidet allein die Dauer; es gibt kein Merkmal pro Tool. Ein
`recall` mit 35 s kommt direkt, ein `reflect` mit 90 s wird ein Job, schnelle Tools nie.

**Abholschein** (Textkanal, für Modell und Mensch lesbar):
```
Job k7m2qx: hindsight_reflect is still running (40 s so far). Fetch the result with
fetch_result(job="k7m2qx") in about a minute, or ask later for "result k7m2qx".
Results are kept for 60 min after they finish.
```
`structuredContent`: `{"notice": …, "status": "pending", "job": "k7m2qx", "tool": "hindsight_reflect",
"running_s": 40, "keep_s": 3600}`.

**Kurzcode:** 6 Zeichen, zufällig (`secrets`), aus `abcdefghjkmnpqrstuvwxyz23456789` (ohne
`0 o 1 l i`). Eindeutig pro Client; Eingaben werden getrimmt und kleingeschrieben.

**`fetch_result(job: str = "")`:**
- Mit Code, Job läuft: wartet selbst bis zu `wait` des Clients; dann Ergebnis oder ein neuer
  Abholschein.
- Mit Code, Job fertig: das Ergebnis, gerendert wie beim direkten Aufruf (Quelle, Trust,
  Hinweis). Mehrfaches Abholen ist erlaubt, bis `job_ttl` abläuft.
- Mit Code, Job gescheitert: dieselbe Fehlermeldung wie beim direkten Aufruf (`SourceError`-Text;
  sonst maskiert).
- Unbekannter, fremder oder abgelaufener Code: Fehler
  `unknown or expired job "k7m2qx"; fetch_result() lists your jobs`.
- Ohne Code: die eigenen Jobs, neueste zuerst: Code, Tool, Status (`running`, `done`, `failed`),
  Alter, Anfang der Frage (erstes Argument, höchstens 80 Zeichen). Text und `structuredContent`
  (`{"notice": …, "jobs": [{"job", "tool", "status", "age_s", "summary"}]}`).
- Wird nur registriert, wenn mindestens ein Client `wait` hat; braucht keinen Scope (jeder
  authentifizierte Client sieht nur eigene Jobs).

**Grenzen:**
- Hat ein Client mit `wait` schon `max_running_jobs` laufende Aufrufe (Jobs und Aufrufe, die
  noch innerhalb von `wait` laufen, auch schnelle), scheitert jeder weitere Aufruf sofort, vor
  dem Start des Handlers (Zweck: Last auf dem Upstream begrenzen, auch bei parallelen Aufrufen), mit
  `too many running jobs (3); fetch their results first: fetch_result()`. `fetch_result` selbst
  ist davon ausgenommen.
- Mehr als `max_jobs` Jobs eines Clients: der älteste fertige fällt raus.
- Fertige Jobs werden `job_ttl` nach ihrem Ende entfernt (geprüft beim nächsten Zugriff desselben
  Clients).
- Beim Herunterfahren werden laufende Jobs abgebrochen (vor dem Stoppen der Quellen).

## 5. Aufbau

| Datei | Inhalt |
|---|---|
| `core/config.py` | `PositiveDuration` (aus der Hindsight-Config hierher verschoben), `ServerConfig.job_ttl/max_running_jobs/max_jobs`, `ClientConfig.wait` |
| `core/auth.py` | `ClientRegistry.wait_for(client_id) -> float | None` |
| `interfaces/mcp/jobs.py` (neu) | `Job`, `JobStore` (Kurzcode, Grenzen, Ablauf, `close()`), austauschbare Uhr für Tests |
| `interfaces/mcp/render.py` | `ticket_result(job)`, `jobs_result(jobs)` (Text + `structuredContent` mit `notice`) |
| `interfaces/mcp/server.py` | Tool-Wrapper mit `wait`, Tool `fetch_result`, Call-Log für Job-Ende, `JobStore.close()` im Lifespan |

Der Wrapper liest den Client aus dem Access-Token (`get_access_token()`), wie die Call-Log-
Middleware schon heute. Die Quellen und `core/source.py` ändern sich nicht.

## 6. Call-Log

- Ursprünglicher Aufruf mit Abholschein: `outcome: "pending"`, `job: "<code>"` (die Middleware
  erkennt `status: "pending"` im `structuredContent`).
- Ende eines Jobs: eigene Zeile `{"client", "tool", "job", "outcome": "ok" | "error" | "cancelled",
  "error"?, "ms" (seit Start), "items"?}`.
- `fetch_result`-Aufrufe wie jedes Tool (Argument `job`).

## 7. Fehler und Sicherheit

- Fehler im Hintergrund verhalten sich beim Abholen wie beim direkten Aufruf: `SourceError`-Text
  an den Client, alles andere maskiert, Details im Log. Das Tool-Limit im Hintergrund meldet
  `<tool> timed out after <n> s`.
- Jobs gehören dem Client des Tokens; ein fremder Code ist „unknown“, auch wenn er existiert.
- Ergebnisse (Memory-Inhalte) liegen nur im Arbeitsspeicher. Der Ablauf nach `job_ttl` wird beim
  nächsten Zugriff desselben Clients geprüft; ein untätiger Client hält sie also länger im Speicher,
  höchstens bis zum Neustart.
- Die Liste zeigt nur eigene Jobs; der Anfang der Frage stammt vom Client selbst.
- Grenzen gegen Überlast des Upstreams: `max_running_jobs` pro Client.

## 8. Tests

Mit dem echten HTTP-Stack (`fastmcp.utilities.tests.asgi_client`) und einer Fake-Quelle mit
einem absichtlich langsamen Tool (Dauer pro Test einstellbar):
- Client ohne `wait`: langsamer Aufruf liefert das Ergebnis wie bisher.
- Client mit `wait`: schneller Aufruf direkt; langsamer Aufruf → Abholschein (Text und JSON);
  `fetch_result(job)` wartet und liefert das Ergebnis, gerendert wie direkt.
- Fremder und unbekannter Code → Fehlermeldung; Großschreibung/Leerzeichen im Code toleriert.
- `fetch_result()` listet eigene Jobs (keine fremden).
- `job_ttl` (Uhr austauschbar), `max_jobs` (ältester fertiger fällt raus), `max_running_jobs`.
- `SourceError` im Hintergrund → gleiche Meldung beim Abholen; Tool-Limit im Hintergrund.
- Call-Log: `pending`-Zeile und Abschlusszeile.
- Herunterfahren bricht laufende Jobs ab.
- Config: neue Felder, Validierung (`max_jobs >= max_running_jobs`, positive Dauern).

## 9. Umfang und Reihenfolge

- Etwa 150 Zeilen Code, 180 Zeilen Tests; ein kleiner Plan mit etwa 4 Tasks, umgesetzt **vor
  Plan 2** in einer neuen Session. Umgesetzt (2026-10-06): etwa 250 Zeilen Code (netto) und 470
  Zeilen Tests, 29 neue Tests; das Mehr bei den Tests steckt im echten HTTP-Stack pro Fall.
- Plan 2 verschiebt in Task 1 `PositiveDuration` in den Core; das erledigt dieser Plan. Plan 2
  Task 1 muss danach angepasst werden (nur noch `[tei]`, Abhängigkeiten).
- Doku: README (Config, Verhalten für Claude Desktop), Haupt-Spec §7/§12 kurz mit Verweis auf
  diese Datei.
