# knowledge-proxy Plan 10: Pipeline — Chats per MCP speichern, Sink nach Hindsight

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ein neuer Quellentyp `pipeline` speichert Chats, die ein Client über `<name>_save` schickt, nach dem Lineage-Modell der knowledge-pipeline in SQLite und schickt pro Chat den Zweig des letzten Saves als ein Dokument in konfigurierte Hindsight-Banken; `kp pipeline forks` zeigt, wie oft Forks entstehen und ob sie Beinahe-Doppel sind.

**Architecture:** Alles Neue liegt in `src/knowledge_proxy/sources/pipeline/` (Unterordner `sink/` wie in der knowledge-pipeline). `schema.py` portiert die Identität der Pipeline (Hash-Kette, NFC, Anker), `store.py` hält Turns, Chats, Saves und Sink-Zustand, `capabilities.py` das Tool, `sink/` den REST-Client, das Rendern und die Hintergrund-Schleife, `forks.py` die Analyse. Am Core ändern sich nur ein optionales Feld `Capability.log_args` (Call-Log ohne Chat-Inhalte), eine Zeile in der Registry und die CLI-Anbindung.

**Tech Stack:** Python 3.13, uv, FastMCP 4.0.11, pydantic, httpx2, sqlite3 und difflib (stdlib), pytest (asyncio auto, `--import-mode=importlib`). Keine neue Abhängigkeit, kein `uv lock`.

**Spec:** `docs/superpowers/specs/2026-10-22-pipeline-chat-intake-design.md` (freigegeben 2026-10-26; dazu Haupt-Design `2026-10-05-knowledge-proxy-design.md` §7, §12, §16). Portiert aus knowledge-pipeline `main` = `166fc5c`: `spine/schema.py`, `spine/log.py`, `spine/sink/render.py`.

**Voraussetzung:** Basis `c218ab9` (760 passed, ~45 s). Unverändert genutzt: `core.envelope` (`Envelope`, `Item`, `Notice`, `Trust`), `core.source` (`SourceError`, `SmokeResult`, `describe`, `elapsed_ms`, `one_line`), `core.capability.Capability`, `core.auth.CLIENT`, `core.config` (`StrictModel`, `parse_section`, `section_secret`, `PositiveDuration`, `no_credentials`, `valid_name`, `NAME_RULE`, `AppConfig`, `ConfigError`), `sources.hindsight.upstream.HindsightUpstream(url, token, timeout).call(tool, arguments, timeout)` (nur Task 1).

**Umgebung (für jeden Task):** nur im Worktree arbeiten; git immer als `/usr/bin/git …` (der RTK-Hook schreibt `git` zu `rtk git` um, das blockt der Worktree-Schutz); echte pytest-Ausgabe mit `rtk proxy uv run pytest -q …`; ein Befehl pro Shell-Aufruf; Dateien mit dem Write- oder Edit-Tool. Commit-Trailer: der des eigenen Modells. Keine Proben, die einen Key oder Token ausgeben. Tests laufen nur gegen Fakes; nur Task 1 (Probe) und Task 7 (Ende-zu-Ende) sprechen die echte Instanz an.

**Zugang zur echten Instanz (Task 1):** Hindsight lauscht nur auf `127.0.0.1:30007` des Mac Mini. Für Task 1 gibt der User Hindsight wie in Plan 9 direkt für den Laptop frei; erreichbar ist es dann unter `http://192.0.2.10:30007`. Vorher prüfen: `curl -s -o /dev/null -w '%{http_code}\n' --max-time 4 http://192.0.2.10:30007/health` liefert einen HTTP-Code statt `000`. Der REST-Key liegt in der Shell als `KP_HINDSIGHT_TOKEN` (derselbe Wert, den der Proxy für MCP nutzt; Task 1 prüft, ob REST ihn akzeptiert).

**Reihenfolge:** Task 1 vor Task 5 (die Formen des REST-Clients hängen daran); Task 2–4 können vorher laufen. Task 6 braucht Task 3. Task 7 braucht alle. Ist Task 1 nicht erledigt, baut Task 5 gegen die angenommenen Formen unten; der Zweig wird nicht gemergt, bevor Task 1 sie bestätigt hat. Gemergt und gepusht wird nur nach Rückfrage beim User.

**Bewusst nicht im Plan** (Spec §2, §10): Zusammenfassungen, Wiki als Ausgang, inkrementeller Save, GUI, Löschen, OAuth/Cloud-Flächen, Import aus Exporten, Lese-Tools auf die DB, `memory_search_all` (die Quelle hat kein `search_hits`), Secret-Scan, Eigentümer über mehrere Clients, ein Contract-Lock für die REST-Routen. Abweichung vom Spec-Wortlaut §6: `build_events` mit `key`/`parent_key` wird nicht portiert; ein Save ist immer eine lineare Kette ab der Wurzel, dafür genügt `chain()` (gleiche IDs).

**Hindsight-Formen** (in Task 1 am 2026-10-27 gegen Hindsight 1.1.0 bestätigt, siehe dort):
- Retain: `POST {url}/v1/default/banks/{bank}/memories`, Body `{"async": true, "items": [item]}`, Antwort 200 mit `{"operation_id": "<uuid>", …}`. Ein Item: `content`, `document_id`, `context`, `timestamp`, `tags` (Form des `HindsightSink` der Pipeline).
- Status: `GET {url}/v1/default/banks/{bank}/operations/{operation_id}`, Antwort mit `status` ∈ `pending | processing | completed | failed | cancelled | not_found` und `error_message` (Spalten der Tabelle `async_operations`). `not_found` (unbekannte Operation, Antwort 200) ist ein Endstatus und zählt wie `failed`: der Chat bleibt offen und geht nach dem Backoff neu raus.
- Bank prüfen: `GET {url}/v1/default/banks/{bank}/documents?limit=1`; 404 heißt: Bank gibt es noch nicht.
- Ein Retain mit gleicher `document_id` ersetzt das Dokument; ein Retain in eine unbekannte Bank legt sie an.

## Global Constraints

- Identität wie in der Pipeline: `content_hash_id = sha256(json.dumps([source, document_id, role, content, prev_id], ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()`; `document_id = f"{source}:{sha256(nfc(anchor).encode('utf-8')).hexdigest()[:32]}"`. `source` ist der Client-Name, der Anker die erste User-Nachricht nach der Normalisierung (Spec §5).
- Normalisierung pro Turn: NFC, NUL-Bytes entfernen, äußere Leerzeichen und Zeilenumbrüche trimmen; innerhalb des Textes nichts (Spec §4).
- Pro Save: `ts = ingested_at =` Empfangszeit (`datetime.now(timezone.utc).isoformat()`), `ts_source = "ingest"`, `meta = {}`, `schema_version = 1`. Ein schon gespeicherter Turn behält seinen ersten Zeitstempel.
- DB-Datei `$KP_DATA_DIR/pipeline/<name>.sqlite`, WAL, keine Trigger; eine Quelle bauen macht kein I/O (Source-Vertrag), die Datei entsteht beim ersten Zugriff.
- Tool `<name>_save`, Scope `<name>:write`; ohne Client-Identität `SourceError("writing needs an authenticated client")`. Eigentümer, Quelle und Ziel-Bank kommen nie vom Modell.
- Ein Sink hat nie mehr als einen Retain zur Zeit offen; „gesendet“ heißt: die Operation steht auf `completed` (Spec §7).
- REST-Client im Stil von `sources/lightrag/upstream.py`: eigener `httpx2.AsyncClient(trust_env=False, follow_redirects=False)`, Token nur an `url`, Upstream-Text nur ins Log, Fehler mit generischen Texten.
- Save-Argumente erscheinen nie im Klartext in Call-Log oder Jobliste (Spec §7a).
- Am Core nur: `Capability.log_args`, Call-Log-Middleware und `_summary`, eine Registry-Zeile, die CLI-Anbindung.
- Code, Kommentare, Tool-Texte und Commit-Messages Englisch; Testinhalte erfunden.

## Review Focus

- **Neuer Save, während der vorige Retain desselben Chats noch läuft** (der User speichert, chattet zwei Nachrichten weiter, speichert wieder): kein zweiter Retain, bevor der erste `completed` ist; danach geht der neue Zweig raus. Test: `test_runner_waits_for_the_running_operation_before_resending` (Task 5).
- **Neustart des Proxys mit offener Operation:** nach dem Start fragt der Sink zuerst den Status der gespeicherten Operation ab und schickt nicht sofort neu. Test: `test_runner_resumes_an_operation_left_in_flight` (Task 5).
- **Hindsight-Operation bleibt hängen** (bekannte Worker-Staus): nach `operation_timeout` ist der Chat fehlgeschlagen mit Backoff, andere Chats gehen weiter. Test: `test_a_stuck_operation_times_out_and_does_not_block_others` (Task 5).
- **Kaputte Argumente erreichen die Call-Log-Middleware** (die Middleware läuft vor der Validierung: `conversation` kein Array, Einträge ohne `content`): die Zusammenfassung stürzt nicht ab und loggt Zahlen. Tests: `test_save_summary_tolerates_malformed_arguments` (Task 4), `test_a_raising_log_summary_falls_back_to_empty_args` (Task 2).
- **Chat ohne verwertbare User-Nachricht** (nur Assistent-Text, nur Leerzeichen): klarer Fehler, nichts geschrieben. Test: `test_normalize_turns_rejects_bad_conversations` (Task 3), `test_save_rejects_a_conversation_without_user_message` (Task 4).

---

### Task 1: Live-Probe gegen Hindsight 1.0.0 (User und Builder)

**Files:**
- Create (nur Scratchpad, nicht im Repo): `probe_pipeline.py`

**Interfaces:**
- Consumes: `HindsightUpstream(url, token, timeout).call("recall", {"query": …}, timeout=60)`.
- Produces: bestätigte oder korrigierte „Angenommene Hindsight-Formen“ (oben) für Task 5.

- [x] **Step 1 (User): Zugang.** Hindsight für den Laptop freigeben (siehe „Zugang zur echten Instanz“), Erreichbarkeit mit dem `curl` von oben prüfen, `KP_HINDSIGHT_TOKEN` in der Shell setzen.

- [x] **Step 2: Routen ansehen.**

Run: `curl -s --max-time 10 http://192.0.2.10:30007/openapi.json | python3 -c "import json,sys; print('\n'.join(p for p in json.load(sys.stdin)['paths'] if any(w in p for w in ('memories', 'operations', 'documents', 'banks/{bank_id}'))))"`
Expected: eine Liste von Pfaden; notieren, welche für Retain, Operations-Status und Dokumentliste in Frage kommen. Weichen sie von den angenommenen Formen ab, das Skript in Step 3 anpassen.

- [x] **Step 3: Probe-Skript ins Scratchpad schreiben.** Zwei Retains mit gleicher `document_id` in die neue Bank `kp_probe`, nach jedem den Status bis zum Ende abfragen, danach Dokumentliste und ein MCP-Recall auf `/mcp/kp_probe/`.

```python
"""One-off probe (plan 10, Task 1): REST retain into a new bank, operation status, replace, MCP read-back."""

import asyncio
import json
import os
import sys

import httpx2

from knowledge_proxy.sources.hindsight.upstream import HindsightUpstream

BASE = "http://192.0.2.10:30007"
BANK = "kp_probe"
TOKEN = os.environ["KP_HINDSIGHT_TOKEN"]
HEADERS = {"Authorization": f"Bearer {TOKEN}"}


def show(label, response):
    try:
        body = response.json()
    except ValueError:
        body = response.text[:300]
    print(label, response.status_code, json.dumps(body, ensure_ascii=False)[:800])
    return body


async def finish(client, op):
    for _ in range(120):
        body = show("status", await client.get(f"{BASE}/v1/default/banks/{BANK}/operations/{op}", headers=HEADERS))
        if isinstance(body, dict) and body.get("status") in ("completed", "failed", "cancelled"):
            return
        await asyncio.sleep(5)


async def main():
    async with httpx2.AsyncClient(trust_env=False, follow_redirects=False, timeout=60) as client:
        show("documents before", await client.get(f"{BASE}/v1/default/banks/{BANK}/documents?limit=1", headers=HEADERS))
        for answer in ("Mit kp serve.", "Mit kp serve, nachdem kp smoke grün ist."):
            item = {
                "content": f"User: Wie starte ich den Proxy?\n\nAssistant: {answer}",
                "document_id": "laptop:probe",
                "context": "probe chat",
                "timestamp": "2026-10-26T10:00:00+00:00",
                "tags": ["client:laptop"],
            }
            url = f"{BASE}/v1/default/banks/{BANK}/memories"
            body = show("retain", await client.post(url, json={"async": True, "items": [item]}, headers=HEADERS))
            op = body.get("operation_id") if isinstance(body, dict) else None
            if not op:
                sys.exit("no operation_id in the retain answer: stop and ask the user (Spec §7 fallback)")
            await finish(client, op)
        show("documents after", await client.get(f"{BASE}/v1/default/banks/{BANK}/documents", headers=HEADERS))
    up = HindsightUpstream(f"{BASE}/mcp/{BANK}/", TOKEN, 60)
    print("mcp recall:", json.dumps(await up.call("recall", {"query": "Wie starte ich den Proxy?"}, timeout=60))[:800])


asyncio.run(main())
```

- [x] **Step 4: Probe laufen lassen** (im Worktree, damit `knowledge_proxy` aus dem Worktree kommt):

Run: `rtk proxy uv run python <scratchpad>/probe_pipeline.py`
Expected: kein Traceback. Prüfen:
- `documents before`: 404 oder leer (Bank fehlt), `documents after`: genau ein Dokument `laptop:probe` (Bank angelegt, zweiter Retain hat ersetzt).
- `retain`: 200 mit `operation_id`; 401 heißt, REST braucht einen anderen Key als MCP (dann bekommt jeder Sink in Task 7 sein eigenes `token_env`, am Code ändert sich nichts).
- `status`: Werte aus `pending | processing | completed | failed | cancelled`, das Feld mit der Fehlermeldung.
- `mcp recall`: Treffer zur Antwort mit „kp smoke“ (die Allowlist gilt für neue Banken ebenso).

- [x] **Step 5: Ergebnis festhalten.** Unter diesem Task eine Notiz „Ergebnis 2026-…: …“ mit den bestätigten Pfaden, Feldnamen und Statuswerten; weicht etwas ab, die „Angenommenen Hindsight-Formen“ oben korrigieren (Task 5 baut danach). Gibt der Retain keine Operations-ID oder gibt es keine Status-Route: anhalten und den User fragen (Spec §7 sieht dann einen synchronen Retain mit langem Timeout vor; dessen Timeout ist seine Entscheidung).

**Ergebnis 2026-10-27** (Hindsight meldet in `openapi.json` Version 1.1.0, nicht mehr 1.0.0): Alle angenommenen Formen bestätigt. `documents before`: 404 `Bank 'kp_probe' not found`; der erste Retain hat die Bank angelegt. Retain: 200 mit `operation_id` (`operation_ids` leer), REST nimmt denselben Key wie MCP. Status: `pending` → `completed` in 2–3 s, Operationstyp `batch_retain` mit `child_operations`, `result_metadata.extraction_errors_count`; eine unbekannte Operations-ID liefert 200 mit `status = "not_found"` (neu gegenüber der Annahme, oben ergänzt). `documents after`: genau ein Dokument `laptop:probe` mit dem Text des zweiten Retains (ersetzt), Tags `client:laptop`, `retain_params.event_date` = `timestamp`. MCP-Recall auf `/mcp/kp_probe/` über `HindsightUpstream`: Treffer zur Antwort mit „kp smoke“. Das Item-Schema kennt zusätzlich `update_mode` (`replace | append`); der Default ersetzt, der Sink setzt es nicht.

- [ ] **Step 6 (User, optional): Probe-Bank löschen** (Control Plane oder `DELETE /v1/default/banks/kp_probe`) und den Laptop-Zugang wieder schließen.

---

### Task 2: Core — Log-Zusammenfassung pro Capability

**Files:**
- Modify: `src/knowledge_proxy/core/capability.py`
- Modify: `src/knowledge_proxy/interfaces/mcp/server.py` (`CallLogMiddleware`, `_summary`, `_as_tool`, `build_server`)
- Test: `tests/interfaces/test_server.py`
- Modify (Doku): `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md` §12

**Interfaces:**
- Produces: `Capability.log_args: Callable[[dict[str, Any]], dict[str, Any]] | None = None` (letztes Feld, nach `timeout`). Kommentar: `# replaces the arguments in the call log and the job list (e.g. write tools carrying whole chats); must not raise`.
- Produces: `CallLogMiddleware(log: CallLog, summaries: Mapping[str, Callable[[dict[str, Any]], dict[str, Any]]] | None = None)`; `summaries` ist Tool-Name → `log_args`.
- Produces: `_summary(cap: Capability, args: tuple, kwargs: dict) -> str`.

- [ ] **Step 1: Failing Tests** in `tests/interfaces/test_server.py` (Importe `_summary`, `Capability` ergänzen):

```python
class PrivateSource(FakeSource):
    """`<name>_keep` logs only the length of its text; `<name>_broken` has a summary that raises."""

    def capabilities(self):
        async def keep(text: str) -> Envelope:
            return Envelope(source=self.name, trust=self.trust, items=[Item(ref="k", content="kept")])

        def boom(arguments):
            raise ValueError("no")

        scope = f"{self.name}:read"
        return [
            Capability(f"{self.name}_keep", "Keep.", scope, keep, log_args=lambda a: {"chars": len(a.get("text", ""))}),
            Capability(f"{self.name}_broken", "Broken.", scope, keep, log_args=boom),
        ]


async def test_log_args_replace_the_arguments_in_the_call_log(log_path):
    mcp = server([PrivateSource("alpha")], log_path)
    async with asgi_client(mcp, auth="tok-hermes") as client:
        await client.call_tool("alpha_keep", {"text": "private words"})
    entry = json.loads(log_path.read_text().splitlines()[-1])
    assert entry["args"] == {"chars": 13}
    assert entry["outcome"] == "ok"
    assert "private" not in log_path.read_text()


async def test_a_raising_log_summary_falls_back_to_empty_args(log_path):
    mcp = server([PrivateSource("alpha")], log_path)
    async with asgi_client(mcp, auth="tok-hermes") as client:
        result = await client.call_tool("alpha_broken", {"text": "private words"})
    assert result.structured_content["items"][0]["content"] == "kept"  # the call itself is unaffected
    entry = json.loads(log_path.read_text().splitlines()[-1])
    assert entry["args"] == {}
    assert "private" not in log_path.read_text()


def test_job_summary_uses_log_args():
    async def keep(text: str) -> Envelope: ...

    cap = Capability("alpha_keep", "Keep.", "alpha:read", keep, log_args=lambda a: {"chars": len(a["text"]), "x": 1})
    assert _summary(cap, (), {"text": "private"}) == "chars=7, x=1"
    plain = Capability("alpha_echo", "Echo.", "alpha:read", keep)
    assert _summary(plain, (), {"text": "first   question\n"}) == "first question"
```

- [ ] **Step 2: Rot prüfen.**

Run: `rtk proxy uv run pytest -q tests/interfaces/test_server.py`
Expected: Fehler beim Sammeln oder in den drei neuen Tests (`unexpected keyword argument 'log_args'`); alle übrigen bestehen.

- [ ] **Step 3: Implementieren.** `Capability` bekommt das Feld. `build_server` baut `summaries = {cap.name: cap.log_args for _, cap in tools if cap.log_args is not None}` und reicht sie an `CallLogMiddleware`. Die Middleware nimmt für ein Tool mit Zusammenfassung deren Ergebnis statt `_shorten(...)`; wirft die Zusammenfassung, steht `{}` im Log (Warnung mit `exc_info` ins Log, kein Abbruch). `_summary(cap, args, kwargs)`: mit `log_args` die Paare als `", ".join(f"{k}={v}" ...)` (gleiche Fallback-Regel, dann `""`), gekürzt auf 80 Zeichen; ohne wie bisher. `_as_tool` ruft `_summary(cap, args, kwargs)`. Hinweis: Die Middleware bekommt die rohen JSON-Argumente, `_summary` die validierten (z. B. pydantic-Modelle); eine Zusammenfassung muss beides vertragen.

- [ ] **Step 4: Grün prüfen.**

Run: `rtk proxy uv run pytest -q`
Expected: 763 passed.

- [ ] **Step 5: Doku.** Haupt-Design §12 nach dem Satz über die 200 Zeichen: `Eine Capability kann mit `log_args` statt der Argumente eine Zusammenfassung loggen (auch in der Jobliste); `<name>_save` der Pipeline loggt so nur Zahlen (Plan 10).`

- [ ] **Step 6: Commit.**

```bash
/usr/bin/git add src/knowledge_proxy/core/capability.py src/knowledge_proxy/interfaces/mcp/server.py tests/interfaces/test_server.py docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md
/usr/bin/git commit -m "feat(core): capabilities can summarize their arguments for the call log"
```

---

### Task 3: Schema und ChatStore

**Files:**
- Create: `src/knowledge_proxy/sources/pipeline/__init__.py` (vorerst nur Docstring `"""The pipeline source: chats saved over MCP, stored like the knowledge-pipeline, projected into sinks."""`; Task 4 ergänzt die Quelle)
- Create: `src/knowledge_proxy/sources/pipeline/schema.py`
- Create: `src/knowledge_proxy/sources/pipeline/store.py`
- Create: `src/knowledge_proxy/sources/pipeline/sink/__init__.py` (nur Docstring `"""Sinks of the pipeline source: projections of the stored chats into memory systems."""`)
- Create: `tests/pipeline_samples.py` (gemeinsame Testdaten, importierbar über `pythonpath` wie `fakes`): `Q`, `A`, `DOC`, `T1 = "2026-10-26T10:00:00+00:00"`, `T2 = "2026-10-26T11:00:00+00:00"`, `BASE = [("user", Q), ("assistant", A)]`, `MORE = BASE + [("user", "Und TLS?"), ("assistant", "Über nginx.")]`, `contents(events) -> list[str]`
- Create: `tests/sources/pipeline/conftest.py` (Fixture `store`: `ChatStore(tmp_path / "pipeline" / "chats.sqlite")`, nach dem Test geschlossen)
- Test: `tests/sources/pipeline/test_schema.py`, `tests/sources/pipeline/test_store.py`

**Interfaces:**
- Produces in `schema.py` (Docstring: `"""Identity and normalization, ported from knowledge-pipeline spine/schema.py (166fc5c): same ids for the same turns."""`):
  - `SCHEMA_VERSION = 1`
  - `class NormalizationError(ValueError)` — Text erreicht den Client.
  - `@dataclass(frozen=True) class Event` mit den Feldern von `spine.schema.Event`: `id: str, source: str, document_id: str, prev_id: str | None, role: str, content: str, ts: str, ts_source: str, ingested_at: str, meta: dict, schema_version: int`.
  - `nfc(text: str) -> str`, `clean(text: str) -> str` (NFC, `"\x00"` entfernt, `strip()`), `content_hash_id(source, document_id, role, content, prev_id) -> str`, `compute_document_id(source: str, anchor: str) -> str`.
  - `normalize_turns(turns: Iterable[tuple[str, str]]) -> list[tuple[str, str]]` — `clean` pro Inhalt; Fehler (Reihenfolge der Prüfung so): `"conversation is empty"`, `f"message {i} has role {role!r}; use user or assistant"`, `f"message {i} is empty"` (i ab 1), `"conversation has no user message"`.
  - `chain(source: str, document_id: str, turns: list[tuple[str, str]], now: str) -> list[Event]` — lineare Kette ab der Wurzel, `prev_id` = ID des Vorgängers.
- Produces in `store.py` (Docstring: `"""SQLite store of the pipeline source: turns (spine's events table without the append-only triggers), chats, saves (the versions) and sink state."""`):
  - `@dataclass(frozen=True) class SaveResult: chat_id: str; turns_received: int; turns_new: int; forked: bool; unknown_chat_id: bool`
  - `class ChatStore(path: Path, *, readonly: bool = False)` — Konstruktor ohne I/O; eine Verbindung (`check_same_thread=False`), jede Methode unter einem `threading.Lock`; beim ersten Zugriff Ordner anlegen, WAL, DDL. `readonly=True` öffnet `file:{path}?mode=ro` (URI), legt nichts an und führt keine DDL aus; fehlt die Datei, `FileNotFoundError`.
  - `save(client: str, turns: list[tuple[str, str]], title: str | None, chat_id: str | None, now: str) -> SaveResult` — `turns` schon normalisiert.
  - `current(document_id: str) -> list[Event]` — der Zweig des letzten Saves (Wurzel → Blatt); `[]` für unbekannte Chats.
  - `branch(document_id: str, leaf_id: str) -> list[Event]` — Wurzel → `leaf_id`.
  - `events(document_id: str) -> list[Event]` — alle Turns in `offset`-Reihenfolge.
  - `chats() -> list[tuple[str, str, int]]` — `(document_id, owner, saves)` nach `document_id`.
  - `title(document_id: str) -> str | None`.
  - `stats() -> dict[str, int]` — `{"chats": …, "saves": …, "turns": …}`.
  - `close() -> None`.
  - Aufrufer aus asyncio nutzen `asyncio.to_thread(store.<methode>, …)`.

DDL (alle vier Tabellen schon jetzt; die Sink-Methoden kommen in Task 5):

```sql
CREATE TABLE IF NOT EXISTS events (
  offset INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE, source TEXT NOT NULL,
  document_id TEXT NOT NULL, prev_id TEXT, role TEXT, content TEXT NOT NULL, ts TEXT NOT NULL,
  ts_source TEXT NOT NULL CHECK(ts_source IN ('original','ingest')), ingested_at TEXT NOT NULL,
  meta TEXT NOT NULL DEFAULT '{}', schema_version INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_document ON events(document_id, offset);
CREATE INDEX IF NOT EXISTS idx_children ON events(document_id, prev_id);
CREATE TABLE IF NOT EXISTS chats (
  document_id TEXT PRIMARY KEY, owner TEXT NOT NULL, title TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS saves (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, document_id TEXT NOT NULL REFERENCES chats(document_id),
  leaf_id TEXT NOT NULL, client TEXT NOT NULL, saved_at TEXT NOT NULL,
  turns_received INTEGER NOT NULL, turns_new INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_saves ON saves(document_id, seq);
CREATE TABLE IF NOT EXISTS sink_state (
  sink TEXT NOT NULL, document_id TEXT NOT NULL,
  sent_leaf TEXT, sent_title TEXT, op_id TEXT, op_leaf TEXT, op_title TEXT,
  failures INTEGER NOT NULL DEFAULT 0, next_attempt TEXT, last_error TEXT,
  PRIMARY KEY (sink, document_id)
);
```

Ablauf von `save` (eine Transaktion):
1. Chat bestimmen: `anchor_id = compute_document_id(client, erste user-Nachricht)`. Ist `chat_id` gegeben und gehört laut `chats` diesem `client`, ist es dieser Chat; sonst `anchor_id`, und `unknown_chat_id = chat_id is not None and chat_id != anchor_id`.
2. `events = chain(client, document_id, turns, now)`; schon vorhandene IDs abfragen. Vorhanden ist immer ein Präfix der Kette (eine ID kodiert ihre ganze Ahnenreihe); neu ist der Rest.
3. `forked`: Gibt es neue Turns, hat der Elternknoten des ersten neuen Turns (`prev_id`, bei der Wurzel `NULL`) im Chat schon ein anderes Kind (`prev_id IS ?` mit `id != ?`). Wachstum am Blatt ist kein Fork.
4. Neue Turns einfügen (`INSERT OR IGNORE`), `chats` anlegen oder `updated_at` fortschreiben (ein gegebener Titel ersetzt den alten, `None` behält ihn), `saves` mit `leaf_id = events[-1].id` anlegen.

- [ ] **Step 1: Failing Tests für das Schema** (`test_schema.py`). Die festen Werte sind mit `spine/schema.py` der knowledge-pipeline (`166fc5c`) berechnet:

```python
Q, A = "Wie richte ich den Proxy ein?", "So: config.toml anlegen."
DOC = "laptop:7f90a182354b491942a4b20b832c5714"

def test_ids_match_the_knowledge_pipeline():
    assert compute_document_id("laptop", Q) == DOC
    first, second = chain("laptop", DOC, [("user", Q), ("assistant", A)], "2026-10-26T10:00:00+00:00")
    assert first.id == "f5c074f4e598f3725df8e4ded73c02936158ede1cc9a391b41dfc1470569d335"
    assert second.id == "556e7cd98d83549b5892522aa706532c5c557dd36fca7411a94ae407ee94d38c"
    assert (first.prev_id, second.prev_id) == (None, first.id)
    assert (second.ts, second.ingested_at, second.ts_source, second.meta, second.schema_version) == (
        "2026-10-26T10:00:00+00:00", "2026-10-26T10:00:00+00:00", "ingest", {}, 1)

def test_anchor_is_unicode_canonical():
    assert compute_document_id("laptop", "Lösung?") == compute_document_id("laptop", "Lösung?")
    assert compute_document_id("laptop", "Lösung?") == "laptop:89ca426477cef77900bc611d30c750fb"

def test_clean_trims_the_edges_only():
    assert clean("  Hallo\x00 Welt \n") == "Hallo Welt"
    assert clean("a  b\n\nc") == "a  b\n\nc"

def test_normalize_turns_cleans_every_message():
    assert normalize_turns([("user", " Q \n"), ("assistant", "A\n")]) == [("user", "Q"), ("assistant", "A")]

@pytest.mark.parametrize("turns, message", [
    ([], "conversation is empty"),
    ([("user", "Q"), ("system", "S")], "message 2 has role 'system'; use user or assistant"),
    ([("user", "Q"), ("assistant", " \n ")], "message 2 is empty"),
    ([("assistant", "Hello")], "conversation has no user message"),
])
def test_normalize_turns_rejects_bad_conversations(turns, message):
    with pytest.raises(NormalizationError, match=re.escape(message)):
        normalize_turns(turns)
```

- [ ] **Step 2: Rot prüfen.**

Run: `rtk proxy uv run pytest -q tests/sources/pipeline/test_schema.py`
Expected: Fehler beim Sammeln (`ModuleNotFoundError: knowledge_proxy.sources.pipeline.schema`).

- [ ] **Step 3: `schema.py` schreiben** (Interfaces oben; `content_hash_id`, `compute_document_id`, `nfc` wörtlich wie in `spine/schema.py`).

- [ ] **Step 4: Grün prüfen.**

Run: `rtk proxy uv run pytest -q tests/sources/pipeline/test_schema.py`
Expected: alle bestanden.

- [ ] **Step 5: Failing Tests für den Store** (`test_store.py`): die Fälle aus Spec §5, mit der Fixture `store` und den Daten aus `pipeline_samples`.

```python
def test_store_does_no_io_until_used(tmp_path):
    ChatStore(tmp_path / "pipeline" / "chats.sqlite")
    assert not (tmp_path / "pipeline").exists()

def test_first_save_creates_a_chat_named_by_its_first_message(store):
    assert store.save("laptop", BASE, "Proxy", None, T1) == SaveResult(DOC, 2, 2, False, False)
    assert contents(store.current(DOC)) == [Q, A]
    assert store.stats() == {"chats": 1, "saves": 1, "turns": 2}

@pytest.mark.parametrize("chat_id", [None, DOC])
def test_a_longer_save_appends_only_the_new_turns(store, chat_id):
    store.save("laptop", BASE, None, None, T1)
    assert store.save("laptop", MORE, None, chat_id, T2) == SaveResult(DOC, 4, 2, False, False)
    current = store.current(DOC)
    assert contents(current) == [Q, A, "Und TLS?", "Über nginx."]
    assert [e.ts for e in current] == [T1, T1, T2, T2]  # known turns keep their first timestamp

def test_a_repeated_save_adds_a_save_but_no_turns(store):
    store.save("laptop", BASE, None, None, T1)
    assert store.save("laptop", BASE, None, None, T2).turns_new == 0
    assert store.stats() == {"chats": 1, "saves": 2, "turns": 2}

def test_an_edited_message_forks_and_becomes_current(store):
    store.save("laptop", MORE, None, None, T1)
    edited = BASE + [("user", "Und HTTPS?"), ("assistant", "Über nginx.")]
    assert store.save("laptop", edited, None, DOC, T2) == SaveResult(DOC, 4, 2, True, False)
    assert contents(store.current(DOC))[2] == "Und HTTPS?"
    assert len(store.events(DOC)) == 6

def test_going_back_to_an_old_branch_makes_it_current_again(store):
    store.save("laptop", MORE, None, None, T1)
    store.save("laptop", BASE + [("user", "Und HTTPS?"), ("assistant", "Über nginx.")], None, DOC, T2)
    assert store.save("laptop", MORE, None, DOC, T2) == SaveResult(DOC, 4, 0, False, False)
    assert contents(store.current(DOC))[2] == "Und TLS?"

def test_an_edited_first_message_with_chat_id_adds_a_second_root(store):
    store.save("laptop", BASE, None, None, T1)
    result = store.save("laptop", [("user", "Wie richte ich den Proxy richtig ein?"), ("assistant", A)], None, DOC, T2)
    assert (result.chat_id, result.forked, result.turns_new) == (DOC, True, 2)

def test_an_edited_first_message_without_chat_id_is_a_new_chat(store):
    store.save("laptop", BASE, None, None, T1)
    result = store.save("laptop", [("user", "Wie richte ich den Proxy richtig ein?"), ("assistant", A)], None, None, T2)
    assert result.chat_id != DOC and not result.forked
    assert store.stats()["chats"] == 2

def test_foreign_chat_id_falls_back_to_the_anchor(store):
    store.save("laptop", BASE, None, None, T1)
    result = store.save("anna", [("user", "Andere Frage"), ("assistant", "Antwort")], None, DOC, T2)
    assert result.chat_id.startswith("anna:") and result.unknown_chat_id
    assert contents(store.current(DOC)) == [Q, A]  # laptop's chat untouched

def test_an_unknown_chat_id_equal_to_the_anchor_is_no_warning(store):
    assert not store.save("laptop", BASE, None, DOC, T1).unknown_chat_id

def test_a_later_save_without_title_keeps_the_title(store):
    store.save("laptop", BASE, "Proxy", None, T1)
    store.save("laptop", MORE, None, DOC, T2)
    assert store.chats() == [(DOC, "laptop", 2)]
    assert store.title(DOC) == "Proxy"

def test_chats_with_the_same_opening_share_one_chat(store):
    # the one known limit of the anchor fallback (Spec §5): no chat_id, same first message
    store.save("laptop", [("user", "Hallo"), ("assistant", "Hi, worum geht es?")], None, None, T1)
    result = store.save("laptop", [("user", "Hallo"), ("assistant", "Hallo! Was kann ich tun?")], None, None, T2)
    assert result.forked and store.stats()["chats"] == 1

def test_readonly_store_never_creates_the_database(tmp_path):
    with pytest.raises(FileNotFoundError):
        ChatStore(tmp_path / "missing.sqlite", readonly=True).stats()
    assert not (tmp_path / "missing.sqlite").exists()
```

- [ ] **Step 6: Rot prüfen.**

Run: `rtk proxy uv run pytest -q tests/sources/pipeline/test_store.py`
Expected: Fehler beim Sammeln (`ModuleNotFoundError: knowledge_proxy.sources.pipeline.store`).

- [ ] **Step 7: `store.py` schreiben** (DDL und Ablauf oben). `current` = `branch(document_id, leaf des Saves mit dem größten seq)`. `branch` geht vom Blatt über `prev_id` zur Wurzel und dreht um.

- [ ] **Step 8: Grün prüfen.**

Run: `rtk proxy uv run pytest -q tests/sources/pipeline`
Expected: alle bestanden.

- [ ] **Step 9: Commit.**

```bash
/usr/bin/git add src/knowledge_proxy/sources/pipeline tests/sources/pipeline
/usr/bin/git commit -m "feat(pipeline): chat store with the knowledge-pipeline's lineage model"
```

---

### Task 4: Quelle `pipeline` mit dem Tool `<name>_save`

**Files:**
- Modify: `src/knowledge_proxy/sources/pipeline/__init__.py` (`PipelineSource`, `build`)
- Create: `src/knowledge_proxy/sources/pipeline/config.py`, `src/knowledge_proxy/sources/pipeline/capabilities.py`, `src/knowledge_proxy/sources/pipeline/README.md`
- Modify: `src/knowledge_proxy/core/registry.py` (`"pipeline": pipeline.build` in `_builders()`)
- Test: `tests/sources/pipeline/test_config.py`, `tests/sources/pipeline/test_capabilities.py`, `tests/sources/pipeline/test_source.py`
- Modify (Doku): `config.example.toml`, `README.md` (Einleitung), Haupt-Design §3 und §7

**Interfaces:**
- Consumes: `ChatStore`, `SaveResult`, `normalize_turns`, `clean`, `NormalizationError` (Task 3); `Capability.log_args` (Task 2).
- Produces in `config.py`: `class PipelineConfig(StrictModel)`: `type: Literal["pipeline"]`, `purpose: str = Field(min_length=1)`, `max_chat_kb: int = Field(1024, ge=1, le=16384)`. (Task 5 ergänzt `sinks`.)
- Produces in `capabilities.py`:
  - `class Turn(BaseModel)`: `role: Literal["user", "assistant"]`, `content: str` (zusätzliche Schlüssel werden ignoriert).
  - `summarize_save(arguments: dict[str, Any]) -> dict[str, Any]` → `{"turns": n, "chars": m}` plus `chat_id` (wenn ein nicht leerer String, auf 80 Zeichen gekürzt) und `"title": True` (wenn ein Titel da war); verträgt rohe Dicts und `Turn`-Objekte, wirft nie.
  - `SAVE_TIMEOUT = 30.0`
  - `class PipelineTools(name: str, config: PipelineConfig, store: ChatStore, on_save: Callable[[], None], clock: Callable[[], datetime] = <UTC jetzt>)`, `capabilities() -> list[Capability]` mit genau `{name}_save(conversation: list[Turn], title: str | None = None, chat_id: str | None = None) -> Envelope`, Scope `{name}:write`, `timeout=SAVE_TIMEOUT`, `log_args=summarize_save`.
- Produces in `__init__.py`: `class PipelineSource(name: str, config: PipelineConfig, store: ChatStore)` mit `trust = Trust.CONVERSATIONAL`, `purpose = config.purpose`, `capabilities()`, `start()`, `stop()` (schließt den Store), `smoke()`, und `_kick()` (in diesem Task leer; Task 5 weckt die Sinks); `build(name, section, app) -> PipelineSource` mit DB `app.data_dir.absolute() / "pipeline" / f"{name}.sqlite"`.

Ablauf des Handlers:
1. `client = CLIENT.get()`; `None` → `SourceError("writing needs an authenticated client")` (eigene kleine Funktion `_client()` in `capabilities.py`, nicht aus dem Wiki importiert).
2. Größe = Summe der UTF-8-Bytes aller `content`; über `max_chat_kb * 1024` → `SourceError(f"conversation too large ({math.ceil(size / 1024)} KB; at most {max_chat_kb} KB)")`.
3. `normalize_turns(...)`; `NormalizationError` → `SourceError(str(exc))`.
4. Titel: `" ".join(title.split())[:200] or None`; `chat_id`: `chat_id.strip() or None`.
5. `result = await asyncio.to_thread(store.save, client, turns, title, chat_id, clock().isoformat())`, danach `on_save()`.
6. `Envelope(source=name, trust=CONVERSATIONAL, items=[Item(ref=result.chat_id, title=title, content=CONFIRM, meta=META)], warnings=WARN)`:
   - `CONFIRM = f'Saved {result.turns_received} messages ({result.turns_new} new) as chat {result.chat_id}. When you save this chat again, pass chat_id="{result.chat_id}".'`
   - `META = {"turns_received": …, "turns_new": …}` plus `"forked": True` nur wenn wahr.
   - `WARN = [Notice("unknown_chat_id", "The chat_id is unknown for this client; the chat was matched by its first message instead.")]` nur bei `unknown_chat_id`.

Tool-Beschreibung wörtlich:
`"Save the whole current conversation to the user's memory, only when the user asks for it (\"save this chat\"). conversation is every message of this chat in order, word for word as shown: the user's messages and your replies as plain text. Do not summarize, shorten, reformat or leave out messages; leave out tool calls and tool results. title is optional (a few words). If this chat was saved before, pass the chat_id from that earlier result: saving again after the chat went on updates the stored chat."`

`smoke()`: `stats()` per `asyncio.to_thread`; ok → `SmokeResult(name, True, f"database ok ({chats} chats, {saves} saves)", …)`; Ausnahme → `SmokeResult(name, False, describe(exc), …)`.

- [ ] **Step 1: Failing Tests.** `test_config.py`:

```python
def test_minimal_config():
    cfg = PipelineConfig(type="pipeline", purpose="Save chats.")
    assert cfg.max_chat_kb == 1024

@pytest.mark.parametrize("extra", [{"purpose": ""}, {"max_chat_kb": 0}, {"max_chat_kb": 16385}, {"db": "x.sqlite"}])
def test_invalid_configs_are_rejected(extra):
    with pytest.raises(ValidationError):
        PipelineConfig(**{"type": "pipeline", "purpose": "Save chats.", **extra})
```

`test_capabilities.py` (Fixture `tools`: `PipelineTools("chats", PipelineConfig(type="pipeline", purpose="p", max_chat_kb=1), ChatStore(tmp_path / "c.sqlite"), on_save=saved.append-Zähler)`; Fixture `as_client` setzt `CLIENT` per `token = CLIENT.set("laptop")` und `CLIENT.reset(token)`):

```python
def test_name_scope_description_and_log_summary(tools):
    [cap] = tools.capabilities()
    assert (cap.name, cap.scope, cap.timeout) == ("chats_save", "chats:write", SAVE_TIMEOUT)
    assert "chat_id" in cap.description and "word for word" in cap.description
    assert cap.log_args is summarize_save

async def test_save_needs_an_authenticated_client(tools):
    with pytest.raises(SourceError, match="writing needs an authenticated client"):
        await save(tools)(conversation=[Turn(role="user", content="Q")])

async def test_save_stores_confirms_and_wakes_the_sinks(tools, as_client, saved):
    env = await save(tools)(conversation=[Turn(role="user", content=Q), Turn(role="assistant", content=A)], title="Proxy")
    [item] = env.items
    assert item.ref == DOC and item.title == "Proxy"
    assert item.meta == {"turns_received": 2, "turns_new": 2}
    assert f'pass chat_id="{DOC}"' in item.content
    assert env.trust is Trust.CONVERSATIONAL and not env.warnings
    assert saved == [1]

async def test_an_unknown_chat_id_is_a_warning_not_an_error(tools, as_client):
    env = await save(tools)(conversation=[Turn(role="user", content=Q)], chat_id="laptop:nope")
    assert [w.code for w in env.warnings] == ["unknown_chat_id"]

async def test_a_fork_is_reported(tools, as_client):
    await save(tools)(conversation=[Turn(role="user", content=Q), Turn(role="assistant", content=A)])
    env = await save(tools)(conversation=[Turn(role="user", content=Q), Turn(role="assistant", content="Anders.")])
    assert env.items[0].meta["forked"] is True

async def test_save_rejects_a_conversation_without_user_message(tools, as_client):
    with pytest.raises(SourceError, match="conversation has no user message"):
        await save(tools)(conversation=[Turn(role="assistant", content="Hello")])

async def test_save_rejects_a_conversation_over_max_chat_kb(tools, as_client):
    with pytest.raises(SourceError, match=r"conversation too large \(2 KB; at most 1 KB\)"):
        await save(tools)(conversation=[Turn(role="user", content="x" * 2000)])

def test_save_summary_tolerates_malformed_arguments():
    assert summarize_save({"conversation": "x", "title": ""}) == {"turns": 0, "chars": 0}
    raw = {"conversation": [{"role": "user", "content": "abc"}, {"role": "user"}, 7], "chat_id": "c1", "title": "T"}
    assert summarize_save(raw) == {"turns": 3, "chars": 3, "chat_id": "c1", "title": True}
    assert summarize_save({"conversation": [Turn(role="user", content="abcd")]}) == {"turns": 1, "chars": 4}
```

(`save(tools)` = der Handler der einzigen Capability; `Q`, `A`, `DOC` aus `pipeline_samples`.)

`test_source.py`:

```python
def app(tmp_path, clients=None):
    return AppConfig(server=ServerConfig(), clients=clients or {}, sources={"chats": {"type": "pipeline", "purpose": "Save chats."}}, data_dir=tmp_path)

def test_registry_builds_the_pipeline_without_io(tmp_path):
    [source] = build_sources(app(tmp_path))
    assert isinstance(source, PipelineSource) and source.name == "chats"
    assert not (tmp_path / "pipeline").exists()

async def test_smoke_reports_the_database(tmp_path):
    [source] = build_sources(app(tmp_path))
    result = await source.smoke()
    assert result.ok and result.detail == "database ok (0 chats, 0 saves)"

async def test_save_through_the_server_logs_only_counts(tmp_path):
    clients = {"laptop": ClientConfig(token_sha256=hash_token("tok-laptop"), scopes=["chats:write"])}
    [source] = build_sources(app(tmp_path, clients))
    log = tmp_path / "calls.jsonl"
    mcp = build_server([source], ClientRegistry(clients), CallLog(log))
    async with asgi_client(mcp, auth="tok-laptop") as client:
        result = await client.call_tool("chats_save", {"conversation": [{"role": "user", "content": "geheime Frage"}]})
    assert result.structured_content["items"][0]["ref"].startswith("laptop:")
    entry = json.loads(log.read_text().splitlines()[-1])
    assert entry["args"] == {"turns": 1, "chars": 13}
    assert "geheime" not in log.read_text()
```

- [ ] **Step 2: Rot prüfen.**

Run: `rtk proxy uv run pytest -q tests/sources/pipeline`
Expected: Fehler beim Sammeln (`config`, `capabilities`, `PipelineSource` fehlen); Schema- und Store-Tests bestehen.

- [ ] **Step 3: `config.py`, `capabilities.py`, `__init__.py` schreiben, Registry-Zeile ergänzen** (Interfaces und Ablauf oben).

- [ ] **Step 4: Grün prüfen.**

Run: `rtk proxy uv run pytest -q`
Expected: alles bestanden (Basis aus Task 2 plus die neuen Pipeline-Tests).

- [ ] **Step 5: Doku.**
  - `sources/pipeline/README.md`: Zweck (Spec §1 in drei Sätzen), das Tool mit Parametern und Ergebnis, die Tabelle „Was in den schmutzigen Fällen passiert“ aus Spec §5 (englisch), Datenmodell in fünf Zeilen, Config ohne Sinks. Die Abschnitte zu Sinks und zur Fork-Analyse kommen mit Task 5 und 6.
  - `config.example.toml`: auskommentierter Block nach dem Agent-Wiki (er bleibt auskommentiert: `test_example_config.py` verlangt für jede Beispielquelle einen Client mit `:read`, die Pipeline hat keins):

```toml
# Pipeline (plan 10): clients save whole chats with chats_save ("save this chat"); the chats are stored in
# $KP_DATA_DIR/pipeline/chats.sqlite like the knowledge-pipeline stores them. Clients need "chats:write".
# [sources.chats]
# type = "pipeline"
# purpose = """Save the current conversation to the user's memory when the user asks for it \
# ("save this chat"). Saving again later updates the stored chat."""
# max_chat_kb = 1024
```

  - `README.md`, Einleitung: ein Satz, dass die Quelle `pipeline` Chats auf Wunsch speichert (`<name>_save`) und in Hindsight-Banken projiziert, Verweis auf `src/knowledge_proxy/sources/pipeline/README.md`.
  - Haupt-Design §3: Zeile `**Plan 10:** Quelle `pipeline`: Chats per `<name>_save` speichern (SQLite, Lineage-Modell der knowledge-pipeline), Sink nach Hindsight, Fork-Analyse (`2026-10-22-pipeline-chat-intake-design.md`).`; §7 in der Aufzählung, was `write` heißt: `Pipeline = Chat speichern`.

- [ ] **Step 6: Grün prüfen** (Beispiel-Config bleibt gültig).

Run: `rtk proxy uv run pytest -q tests/test_example_config.py`
Expected: bestanden.

- [ ] **Step 7: Commit.**

```bash
/usr/bin/git add src/knowledge_proxy/sources/pipeline src/knowledge_proxy/core/registry.py tests/sources/pipeline config.example.toml README.md docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md
/usr/bin/git commit -m "feat(pipeline): pipeline source with the chats_save tool"
```

---

### Task 5: Sink nach Hindsight

**Files:**
- Modify: `src/knowledge_proxy/sources/pipeline/config.py` (`SinkConfig`, `PipelineConfig.sinks`)
- Modify: `src/knowledge_proxy/sources/pipeline/store.py` (Sink-Methoden)
- Create: `src/knowledge_proxy/sources/pipeline/sink/hindsight.py`, `sink/render.py`, `sink/runner.py`
- Modify: `src/knowledge_proxy/sources/pipeline/__init__.py` (Runner, Writer, `start`/`stop`/`_kick`/`smoke`, `build`)
- Create: `tests/fake_hindsight_rest.py` (Fake als `httpx2.MockTransport` wie `tests/fake_lightrag.py`, importierbar als `fake_hindsight_rest`); Modify: `tests/sources/pipeline/conftest.py` (Fixture `fake_hindsight`)
- Test: `tests/sources/pipeline/test_hindsight.py`, `tests/sources/pipeline/test_render.py`, `tests/sources/pipeline/test_runner.py`, Ergänzungen in `test_store.py`, `test_config.py`, `test_source.py`
- Modify (Doku): `sources/pipeline/README.md`, `config.example.toml`, `README.md` (Operations notes), Haupt-Design §16.2

**Interfaces:**
- Consumes: Task 3 und 4; die „Angenommenen Hindsight-Formen“ (in Task 1 bestätigt).
- Produces in `config.py`: `class SinkConfig(StrictModel)`: `type: Literal["hindsight"]`, `url: str` (Pattern `^https?://`, `no_credentials`, Pfad leer oder `/`: sonst `ValueError("url is Hindsight's REST base without a path, not the MCP URL")`), `bank: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")`, `token_env: str | None = None`, `token_file: str | None = None`, `clients: list[str] = Field(min_length=1)`, `context: str = Field("Chat saved through knowledge-proxy", min_length=1)` (Retain-`context` ohne Titel), `interval: PositiveDuration = 30.0`, `timeout: PositiveDuration = 30.0` (pro HTTP-Request), `operation_timeout: PositiveDuration = 1800.0`. `PipelineConfig.sinks: dict[str, SinkConfig] = {}`.
- Produces in `store.py`:
  - `@dataclass(frozen=True) class Pending: document_id: str; owner: str; title: str | None; leaf_id: str`
  - `@dataclass(frozen=True) class InFlight: document_id: str; op_id: str; leaf_id: str; title: str | None`
  - `pending(sink: str, clients: Collection[str], now: str) -> list[Pending]` — Chats dieser Eigentümer, deren letzter Save (`leaf_id`) oder Titel sich von `sent_leaf`/`sent_title` unterscheidet (`IS NOT`), ohne `op_id`, mit `next_attempt` leer oder `<= now`; sortiert nach dem `seq` des letzten Saves.
  - `in_flight(sink: str) -> list[InFlight]`
  - `start_operation(sink: str, document_id: str, op_id: str, leaf_id: str, title: str | None) -> None`
  - `finish(sink: str, document_id: str) -> None` — `sent_* = op_*`, `op_*` leer, `failures = 0`, `next_attempt`/`last_error` leer.
  - `failures(sink: str, document_id: str) -> int`
  - `fail(sink: str, document_id: str, error: str, next_attempt: str) -> None` — `op_*` leer, `failures + 1`.
  - `sink_counts(sink: str, clients: Collection[str]) -> tuple[int, int]` — `(offen, fehlschlagend)`; offen = letzter Save oder Titel weicht vom Gesendeten ab (egal ob gerade in Arbeit oder im Backoff), fehlschlagend = `failures > 0`.
- Produces in `sink/render.py`: `LABEL = {"user": "User", "assistant": "Assistant"}`; `render(events: list[Event], title: str | None, owner: str, context: str) -> dict[str, Any]` → `{"content": "\n\n".join(f"{LABEL[e.role]}: {e.content}"), "document_id": events[0].document_id, "context": title or context, "timestamp": events[-1].ts, "tags": [f"client:{owner}"]}`.
- Produces in `sink/hindsight.py`:
  - `class SinkError(Exception)` — generischer Text, Upstream-Text nur im Log.
  - `class HindsightWriter(url: str, bank: str, token: str, timeout: float, transport: httpx2.AsyncBaseTransport | None = None)`:
    - `async retain(item: dict[str, Any]) -> str` — Operations-ID; Antwort ohne ID → `SinkError("hindsight retain answered without an operation id")`.
    - `async status(operation_id: str) -> tuple[str, str | None]` — `(status, error_message)`.
    - `async check() -> str | None` — `None` = Bank erreichbar; 404 → `"bank '<bank>' does not exist yet; the first retain creates it"`; andere Fehler als `SinkError`.
    - Fehlertexte: `f"hindsight {op} failed (timeout after {timeout:g}s)"`, `"(unreachable)"`, `"(HTTP {status}, check the token)"` für 401/403, sonst `"(upstream error)"`; `op` ∈ `retain`, `status`, `check`.
- Produces in `sink/runner.py`: `class SinkRunner(name: str, config: SinkConfig, store: ChatStore, writer: HindsightWriter, *, poll: float = 5.0, now: Callable[[], datetime] = <UTC jetzt>, monotonic: Callable[[], float] = time.monotonic)` mit `kick() -> None`, `async start()`, `async stop()`, `async run_once() -> int` (Zahl der in diesem Lauf abgeschlossenen Chats) und den Attributen `name`, `writer`, `config`.
- Produces in `__init__.py`: `PipelineSource(name, config, store, runners: list[SinkRunner], writers: frozenset[str])` (`writers` = Clients mit `<name>:write`); `build` prüft je Sink: Name nach `valid_name`, jeder Name in `clients` steht in `app.clients` (`ConfigError(f"source {name!r} sink {sink!r}: unknown client {client!r}")`), kein zweiter Sink derselben Quelle mit gleichem `(url, bank)` (`ConfigError(f"source {name!r}: sinks {a!r} and {b!r} write to the same bank")`); Token per `section_secret(section["sinks"][sink], "token", f"source {name!r} sink {sink!r}")`.

Ablauf von `run_once` (ein Chat zur Zeit, Spec §7):
1. Zuerst jede Zeile aus `in_flight` abwarten (Neustart mit offener Operation).
2. Dann wiederholt den ersten Eintrag aus `pending(name, config.clients, jetzt)` nehmen: `store.branch(doc, leaf)` → `render(...)` → `writer.retain(item)` → `store.start_operation(...)` → abwarten. Ende, wenn nichts mehr offen ist.
3. Abwarten: alle `poll` Sekunden `writer.status(op)`. `completed` → `store.finish`; `failed`/`cancelled`/`not_found` → Fehlschlag mit `f"operation {status}"` (Task 1: `not_found` für eine unbekannte Operation, z. B. nach einem Neustart mit verlorener Operation); `SinkError` beim Status zählt nicht, weiter bis zur Frist; nach `operation_timeout` (gemessen mit `monotonic`) Fehlschlag mit `f"operation did not finish within {operation_timeout:g}s"`.
4. Fehlschlag (auch `SinkError` beim Retain): `next_attempt = jetzt + min(config.interval * 2 ** store.failures(name, doc), 3600)` Sekunden, `store.fail(...)`, Warnung ins Log mit Chat-ID und Fehler, nie Inhalte.

Die Schleife (`start`): `run_once` (Ausnahmen loggen, nie abbrechen), dann auf `kick()` oder `interval` warten, von vorn. `stop` bricht die Schleife ab und wartet auf ihr Ende. `PipelineSource._kick` ruft `kick()` jedes Runners; `start`/`stop` starten und stoppen alle Runner (danach `store.close()`).

`smoke` ergänzt Warnungen: pro Runner `writer.check()` (Text oder `describe(exc)` als `f"sink {r.name}: …"`), `sink_counts` mit fehlschlagenden Chats als `f"sink {r.name}: {failing} chats failing, see the log"`, und Clients mit `<name>:write`, die in keinem Sink stehen: `f"clients without a sink (their chats stay in the database): {sorted(...)}"`. Ein nicht erreichbarer Sink ist eine Warnung, kein Fehlschlag: Saves landen trotzdem in der DB.

- [ ] **Step 1: Fake schreiben** (`fake_hindsight_rest.py`, Klasse `FakeHindsightRest` mit `transport()`, wie `FakeLightRag`): beantwortet die drei angenommenen Routen. Zustand: `retains: list[dict]` (die Items), `bodies: list[dict]` (die ganzen Retain-Bodies), `requests: list[tuple[str, str]]` (Methode, Pfad), `auth: list[str | None]`, `statuses: dict[str, list[str]]` (pro Operations-ID die Folge der Antworten, die letzte bleibt stehen; Default für jede neue Operation `["processing", "completed"]`), `next_statuses: list[list[str]]` (überschreibt den Default für die nächsten Retains der Reihe nach), `retain_status: int = 200`, `bank_exists: bool = True`, `on_status: Callable[[str], None] | None` (wird bei jeder Statusabfrage aufgerufen; für den Test „neuer Save während der Operation“). Operations-IDs `op-1`, `op-2`, …; `open_operations()` zählt Operationen, die noch nicht auf einem Endstatus stehen, `max_open` die höchste Zahl gleichzeitig offener.

- [ ] **Step 2: Failing Tests für Client und Rendern** (`test_hindsight.py`, `test_render.py`):

```python
async def test_retain_posts_one_async_item_and_returns_the_operation(fake_hindsight):
    writer = HindsightWriter("http://hs:8888", "team", "tok", 5, transport=fake_hindsight.transport())
    assert await writer.retain({"content": "c", "document_id": "laptop:1"}) == "op-1"
    assert fake_hindsight.requests[-1] == ("POST", "/v1/default/banks/team/memories")
    assert fake_hindsight.bodies[-1] == {"async": True, "items": [{"content": "c", "document_id": "laptop:1"}]}
    assert fake_hindsight.auth[-1] == "Bearer tok"

async def test_status_reads_status_and_error(fake_hindsight): ...      # ("processing", None), dann ("completed", None)
async def test_check_reports_a_missing_bank(fake_hindsight): ...       # bank_exists=False -> Text mit "does not exist yet"
@pytest.mark.parametrize("code, text", [(401, "HTTP 401, check the token"), (500, "upstream error")])
async def test_errors_are_generic(fake_hindsight, code, text): ...    # retain_status=code; Upstream-Body "secret detail" nicht im Text
async def test_unreachable_is_a_sink_error(): ...                      # Transport wirft httpx2.ConnectError -> "(unreachable)"
async def test_retain_without_operation_id_is_an_error(fake_hindsight): ...

def test_render_labels_turns_and_tags_the_owner():
    events = chain("laptop", DOC, [("user", Q), ("assistant", A)], "2026-10-26T10:00:00+00:00")
    assert render(events, None, "laptop", "Chat saved through knowledge-proxy") == {
        "content": f"User: {Q}\n\nAssistant: {A}", "document_id": DOC,
        "context": "Chat saved through knowledge-proxy", "timestamp": "2026-10-26T10:00:00+00:00",
        "tags": ["client:laptop"]}
    assert render(events, "Proxy", "laptop", "x")["context"] == "Proxy"
```

(Die mit `...` markierten Tests schreibt der Implementierer nach der Angabe im Kommentar; `bodies` ist eine weitere Liste im Fake.)

- [ ] **Step 3: Rot prüfen.**

Run: `rtk proxy uv run pytest -q tests/sources/pipeline/test_hindsight.py tests/sources/pipeline/test_render.py`
Expected: Fehler beim Sammeln (`sink.hindsight`, `sink.render` fehlen).

- [ ] **Step 4: `sink/hindsight.py` und `sink/render.py` schreiben.** Request-Muster wie `LightRagUpstream.request` (ein Client pro Aufruf, `asyncio.timeout(timeout)`, `TimeoutError`/`httpx2.TimeoutException`, `httpx2.TransportError`, `httpx2.DecodingError`, kein JSON-Objekt → `upstream error`).

- [ ] **Step 5: Grün prüfen.**

Run: `rtk proxy uv run pytest -q tests/sources/pipeline/test_hindsight.py tests/sources/pipeline/test_render.py`
Expected: alle bestanden.

- [ ] **Step 6: Failing Tests für Store-Zustand, Runner, Config und Quelle.** In `test_store.py`:

```python
def test_pending_follows_saves_titles_operations_and_backoff(store):
    store.save("laptop", BASE, None, None, T1)
    [p] = store.pending("team", ["laptop"], T1)
    assert (p.document_id, p.owner, p.title) == (DOC, "laptop", None)
    assert store.pending("team", ["anna"], T1) == []                      # other owners only
    store.start_operation("team", DOC, "op-1", p.leaf_id, None)
    assert store.pending("team", ["laptop"], T1) == []                    # in flight
    store.finish("team", DOC)
    assert store.pending("team", ["laptop"], T1) == []                    # sent
    store.save("laptop", BASE, "Proxy", DOC, T2)
    assert [x.title for x in store.pending("team", ["laptop"], T2)] == ["Proxy"]  # a new title is a change
    store.fail("team", DOC, "operation failed", "2026-10-26T12:00:00+00:00")
    assert store.pending("team", ["laptop"], T2) == []                    # backing off
    assert store.failures("team", DOC) == 1
    assert len(store.pending("team", ["laptop"], "2026-10-26T12:00:00+00:00")) == 1
    assert store.sink_counts("team", ["laptop"]) == (1, 1)
```

`test_runner.py` (Helfer `runner(fake, store, **cfg)` baut `SinkRunner("team", SinkConfig(type="hindsight", url="http://hs:8888", bank="team", token_env="X", clients=["laptop"], **cfg), store, HindsightWriter("http://hs:8888", "team", "tok", 5, transport=fake.transport()), poll=0.01, now=lambda: NOW)` mit der festen Zeit `NOW = datetime(2026, 10, 26, 12, 0, tzinfo=timezone.utc)`; Tests, die Zeit vergehen lassen, reichen eine eigene veränderliche Uhr):

```python
async def test_runner_sends_the_latest_branch_once(fake_hindsight, store):
    store.save("laptop", BASE, None, None, T1)
    store.save("laptop", MORE, None, DOC, T2)
    r = runner(fake_hindsight, store)
    assert await r.run_once() == 1
    assert [i["content"].count("User:") for i in fake_hindsight.retains] == [2]  # only the latest branch
    assert await r.run_once() == 0 and len(fake_hindsight.retains) == 1

async def test_runner_waits_for_the_running_operation_before_resending(fake_hindsight, store):
    store.save("laptop", BASE, None, None, T1)
    fake_hindsight.next_statuses = [["processing", "processing", "completed"]]
    fake_hindsight.on_status = lambda op: store.save("laptop", MORE, None, DOC, T2)  # the user saves again meanwhile
    assert await runner(fake_hindsight, store).run_once() == 2
    assert [i["content"].count("User:") for i in fake_hindsight.retains] == [1, 2]
    assert fake_hindsight.max_open == 1

async def test_runner_resumes_an_operation_left_in_flight(fake_hindsight, store):
    store.save("laptop", BASE, None, None, T1)
    [p] = store.pending("team", ["laptop"], T1)
    store.start_operation("team", DOC, "op-7", p.leaf_id, None)
    fake_hindsight.statuses["op-7"] = ["completed"]
    assert await runner(fake_hindsight, store).run_once() == 1
    assert fake_hindsight.retains == []                                   # no new retain
    assert fake_hindsight.requests[0] == ("GET", "/v1/default/banks/team/operations/op-7")

async def test_a_stuck_operation_times_out_and_does_not_block_others(fake_hindsight, store):
    store.save("laptop", BASE, None, None, T1)
    store.save("laptop", [("user", "Andere Frage"), ("assistant", "Antwort")], None, None, T2)
    fake_hindsight.next_statuses = [["pending"], ["completed"]]
    r = runner(fake_hindsight, store, operation_timeout=0.05)
    assert await r.run_once() == 1                                        # the other chat went through
    assert store.failures("team", DOC) == 1
    assert store.pending("team", ["laptop"], NOW.isoformat()) == []       # DOC waits for its backoff

async def test_a_failed_operation_backs_off_and_others_proceed(fake_hindsight, store): ...   # ["failed"], dann Default
async def test_retain_errors_are_failures_not_crashes(fake_hindsight, store): ...            # retain_status=500
async def test_the_backoff_doubles_and_is_capped(fake_hindsight, store): ...                 # next_attempt = now + interval, 2×, …, höchstens 3600 s (now injiziert)
async def test_kick_wakes_the_loop(fake_hindsight, store): ...                               # start(), save, kick(), innerhalb 1 s gesendet, stop()
```

In `test_config.py`: gültiger Sink; `url` mit `/mcp/team/` abgewiesen (Text „not the MCP URL“); `clients = []` abgewiesen; ungültiger `bank`-Name abgewiesen. In `test_source.py`: `build` mit unbekanntem Client im Sink → `ConfigError` mit `unknown client 'anna'`; zwei Sinks auf dieselbe Bank → `ConfigError` mit `write to the same bank`; fehlendes Token → `ConfigError` (`set exactly one of 'token_env' or 'token_file'`); `smoke` mit Fake (über `PipelineSource(...)` direkt gebaut): Warnung für fehlende Bank, für fehlschlagende Chats und für `writers` ohne Sink; Ergebnis bleibt `ok`.

- [ ] **Step 7: Rot prüfen.**

Run: `rtk proxy uv run pytest -q tests/sources/pipeline`
Expected: Fehlschläge nur in den neuen Tests (fehlende Methoden, `SinkRunner`, `sinks`).

- [ ] **Step 8: Store-Methoden, `SinkConfig`, `sink/runner.py` und die Verdrahtung in `__init__.py` schreiben** (Interfaces und Ablauf oben).

- [ ] **Step 9: Grün prüfen.**

Run: `rtk proxy uv run pytest -q`
Expected: alles bestanden.

- [ ] **Step 10: Doku.**
  - `sources/pipeline/README.md`, Abschnitt „Sinks“: was gesendet wird (Zweig des letzten Saves, ein Dokument pro Chat, `document_id` = `chat_id`, Tag `client:<name>`), eins nach dem anderen und erst nach `completed`, Backoff, Config-Beispiel mit Sink und Rückweg-Quelle (Spec §8), die Regel „keine Sink-Bank ist die Bank der knowledge-pipeline (`knowledge`)“.
  - `config.example.toml`: im auskommentierten Block ergänzen:

```toml
# One sink per Hindsight bank: the latest version of each chat of the listed clients, one document per chat.
# Never point a sink at the knowledge-pipeline's bank (knowledge): the pipeline stays its only writer.
# [sources.chats.sinks.team]
# type = "hindsight"
# url = "http://hindsight:8888"        # Hindsight's REST base, not the MCP URL
# bank = "team_chats"                  # created by the first retain
# token_env = "KP_HINDSIGHT_TOKEN"
# clients = ["laptop", "desktop"]      # whose chats go into this bank
# Read the bank back with a normal Hindsight source on http://hindsight:8888/mcp/team_chats/.
```

  - `README.md`, Operations notes: ein Punkt „Pipeline sinks write to Hindsight over REST (only the configured banks); a stuck Hindsight operation shows as a failing chat in `kp smoke`.“
  - Haupt-Design §16.2: „Die Facade ruft REST nie auf“ wird zu „Die Facade ruft REST nur in den Sinks der Quelle `pipeline` auf, schreibend und nur in die dort konfigurierten Banken (Plan 10)“.

- [ ] **Step 11: Commit.**

```bash
/usr/bin/git add src/knowledge_proxy/sources/pipeline tests/sources/pipeline config.example.toml README.md docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md
/usr/bin/git commit -m "feat(pipeline): Hindsight sink, one chat at a time, sent once completed"
```

---

### Task 6: Fork-Analyse `kp pipeline forks`

**Files:**
- Create: `src/knowledge_proxy/sources/pipeline/forks.py`
- Modify: `src/knowledge_proxy/cli.py` (Subcommand, `cmd_pipeline_forks`, Docstring-Zeile des Moduls)
- Test: `tests/sources/pipeline/test_forks.py`, `tests/test_cli.py`
- Modify (Doku): `sources/pipeline/README.md`, `README.md` (Commands), Haupt-Design §13 (CLI-Tabelle) und §19 (Budget)

**Interfaces:**
- Consumes: `ChatStore(path, readonly=True)`, `events()`, `chats()` (Task 3).
- Produces in `forks.py`:
  - `@dataclass(frozen=True) class Sibling: similarity: float; verdict: Literal["drift", "edit"]`
  - `@dataclass(frozen=True) class Fork: depth: int; role: str; opening: bool; siblings: list[Sibling]` — `depth` = Turn-Nummer der Geschwister (Wurzel = 1); `opening` = der Elternknoten ist eine Wurzel oder es gibt mehrere Wurzeln; `siblings` = jedes spätere Kind verglichen mit dem ersten (nach `offset`).
  - `@dataclass(frozen=True) class ChatReport: chat_id: str; owner: str; saves: int; turns: int; branches: int; forks: list[Fork]`
  - `similarity(a: str, b: str) -> float` — `difflib.SequenceMatcher(None, " ".join(a.split()), " ".join(b.split())).ratio()`.
  - `analyze(path: Path, threshold: float = 0.9) -> list[ChatReport]` — nur lesend; fehlt die Datei, `FileNotFoundError`.
  - `format_text(reports: list[ChatReport]) -> str`, `format_json(reports: list[ChatReport]) -> str` (`dataclasses.asdict`, `ensure_ascii=False`, eingerückt).
  - Die letzte Zeile von `format_text`: `f"summary: {chats} chats, {saves} saves, {forks} forks ({drift} drift, {edit} edit, {opening} at the opening)"`; `forks` zählt Geschwister, nicht Fork-Stellen.
- Produces in `cli.py`: `kp pipeline forks <source> [--threshold 0.9] [--format text|json]`; `cmd_pipeline_forks(config: AppConfig, name: str, threshold: float, fmt: str) -> int`. Läuft vor `build_sources` (braucht keine Secrets): Quelle fehlt oder ist kein `pipeline` → stderr `f"no pipeline source {name!r}"`, Exit 1; DB fehlt → stderr `f"no database yet for {name!r} ({path})"`, Exit 1; sonst Bericht auf stdout, Exit 0.

- [ ] **Step 1: Failing Tests** (`test_forks.py`, Store wie in Task 3 befüllt, danach `store.close()`):

```python
def test_a_chat_without_forks(tmp_path):
    path = filled(tmp_path, [BASE, MORE])           # one chat, grown once
    [report] = analyze(path)
    assert (report.chat_id, report.saves, report.turns, report.branches, report.forks) == (DOC, 2, 4, 1, [])

def test_a_retyped_answer_is_drift_and_an_edit_is_an_edit(tmp_path):
    long = "Über nginx mit Certbot, Zertifikate liegen unter /etc/letsencrypt und werden erneuert."
    retyped = long.replace("werden erneuert", "werden automatisch erneuert")  # similarity ~0.94
    path = filled(tmp_path, [
        BASE + [("user", "Und TLS?"), ("assistant", long)],
        BASE + [("user", "Und TLS?"), ("assistant", retyped)],
        BASE + [("user", "Ganz andere Frage zu Backups?"), ("assistant", "Mit restic.")],
    ])
    [report] = analyze(path)
    verdicts = [(f.depth, f.role, [s.verdict for s in f.siblings]) for f in report.forks]
    assert verdicts == [(3, "user", ["edit"]), (4, "assistant", ["drift"])]
    assert report.branches == 3

def test_a_fork_below_the_first_message_is_marked_as_opening(tmp_path):
    path = filled(tmp_path, [[("user", "Hallo"), ("assistant", "Hi, worum geht es?")],
                             [("user", "Hallo"), ("assistant", "Hallo! Was kann ich tun?")]])
    [fork] = analyze(path)[0].forks
    assert fork.opening and fork.depth == 2

def test_summary_line(tmp_path):
    path = filled(tmp_path, [BASE, [("user", Q), ("assistant", "Anders.")]])
    assert format_text(analyze(path)).splitlines()[-1] == "summary: 1 chats, 2 saves, 1 forks (0 drift, 1 edit, 1 at the opening)"

def test_json_is_machine_readable(tmp_path):
    data = json.loads(format_json(analyze(filled(tmp_path, [BASE]))))
    assert data[0]["chat_id"] == DOC and data[0]["forks"] == []

def test_analyze_never_creates_a_database(tmp_path):
    with pytest.raises(FileNotFoundError):
        analyze(tmp_path / "pipeline" / "chats.sqlite")
    assert not (tmp_path / "pipeline").exists()
```

(`filled(tmp_path, conversations)` speichert jede Konversation als Save von `laptop` ohne `chat_id` (der Anker ordnet zu), schließt den Store und gibt den DB-Pfad zurück. `report.forks` ist nach Tiefe, dann `offset` sortiert.)

In `tests/test_cli.py`:

```python
def test_pipeline_forks_prints_the_report(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("KP_DATA_DIR", str(tmp_path))
    config = tmp_path / "kp.toml"
    config.write_text('[sources.chats]\ntype = "pipeline"\npurpose = "Save chats."\n')
    store = ChatStore(tmp_path / "pipeline" / "chats.sqlite")
    store.save("laptop", [("user", "Q"), ("assistant", "A")], None, None, "2026-10-26T10:00:00+00:00")
    store.close()
    assert main(["--config", str(config), "pipeline", "forks", "chats"]) == 0
    assert "summary: 1 chats, 1 saves, 0 forks" in capsys.readouterr().out

def test_pipeline_forks_without_database_or_source(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("KP_DATA_DIR", str(tmp_path))
    config = tmp_path / "kp.toml"
    config.write_text('[sources.chats]\ntype = "pipeline"\npurpose = "Save chats."\n')
    assert main(["--config", str(config), "pipeline", "forks", "chats"]) == 1
    assert "no database yet for 'chats'" in capsys.readouterr().err
    assert not (tmp_path / "pipeline").exists()
    assert main(["--config", str(config), "pipeline", "forks", "other"]) == 1
    assert "no pipeline source 'other'" in capsys.readouterr().err
```

- [ ] **Step 2: Rot prüfen.**

Run: `rtk proxy uv run pytest -q tests/sources/pipeline/test_forks.py tests/test_cli.py`
Expected: Fehler beim Sammeln (`forks` fehlt) bzw. argparse-Fehler für `pipeline`.

- [ ] **Step 3: `forks.py` schreiben und in `cli.py` einhängen.** Fork-Stellen: Kinder pro `prev_id` gruppieren (Reihenfolge `offset`), Gruppen mit mehr als einem Kind; mehrere Wurzeln (`prev_id` leer) sind eine Fork-Stelle mit `depth = 1`. Tiefe über die `prev_id`-Kette. Zweige = Zahl der Blätter. Zu jedem Chat die Zahl seiner Saves aus `chats()`. In `cli.py` nur Parser, Dispatch und `cmd_pipeline_forks`; der Import von `forks` lazy wie bei `validate`.

- [ ] **Step 4: Grün prüfen.**

Run: `rtk proxy uv run pytest -q`
Expected: alles bestanden.

- [ ] **Step 5: Doku.**
  - `sources/pipeline/README.md`, Abschnitt „Fork analysis“: Aufruf (im Container `container exec knowledge kp pipeline forks chats`), was `drift`/`edit`/`opening` heißen, Schwelle, und was daraus folgt (viel `drift` → inkrementeller Save; viele `opening` → Zusatzregel für den Anker; Spec §9).
  - `README.md`, Commands: Zeile `kp pipeline forks <source>`.
  - Haupt-Design §13: Zeile `| `kp pipeline forks <quelle>` | Fork-Analyse der Pipeline-DB, nur lesend (Plan 10) |`; §19: Zeile `| Pipeline (Store, Tool, Sink, Fork-Analyse, Core-Haken) | 550 (umgesetzt ~<gezählt>) | Plan 10 |` mit der tatsächlichen Zeilenzahl (`wc -l` der neuen Dateien ohne Tests).

- [ ] **Step 6: Commit.**

```bash
/usr/bin/git add src/knowledge_proxy/sources/pipeline src/knowledge_proxy/cli.py tests/sources/pipeline tests/test_cli.py README.md docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md
/usr/bin/git commit -m "feat(pipeline): kp pipeline forks reports forks and near-miss duplicates"
```

---

### Task 7: Ende-zu-Ende auf dem Mac Mini (User, mit Builder)

**Files:** keine im Repo; Ergebnis als Notiz unter diesem Task.

**Stand 2026-10-27:** Tasks 1–6 grün (881 Tests), Abschluss-Review mit Fix-Durchgang erledigt. Task 7 vom User auf den 2026-10-28 vertagt; erst danach die Frage nach Merge und Push.

**Ergebnis 2026-10-28** (Mini mit dem Image dieses Zweigs, Hindsight 1.1.0; Sink `test` in die neue Bank `chats_test`, Rückweg-Quelle `chats_test`, Client `desktop`):
- Smoke vor dem ersten Save: `chats` WARN nur mit „bank 'chats_test' does not exist yet“ (Detail „database ok (0 chats, 0 saves)“, weil der laufende `kp serve` die DB-Datei beim Start des Sinks anlegt); `chats_test` FAIL, solange die Bank fehlt (Recall auf eine unbekannte Bank). `hindsight` WARN „upstream changed ['recall', 'reflect']“: Hindsight 1.1.0, eigener Zweig, auf `main` gelöst (`09c1f2a`).
- Zwei Saves aus Claude Desktop (kurzer Test-Chat, Titel gesetzt): erster Save 5 Turns, zweiter 11 Turns mit der `chat_id` des ersten. Call-Log nur `{"turns", "chars", "chat_id", "title"}`, kein Inhalt. `kp pipeline forks chats`: 1 Chat, 2 Saves, 11 Turns, 1 Zweig, 0 Forks (das Modell hat die ersten 5 Turns beim zweiten Save wortgleich abgetippt).
- Rückweg `chats_test_recall`: Treffer aus genau einem Dokument `desktop:ad31887fd07b19daa49cc5dff0827673` mit Tag `client:desktop` (der zweite Retain hat ersetzt). Hindsight hat aus dem Test-Chat nur die Speicher-Bitten als Erfahrung extrahiert („Der Nutzer bat den Assistenten, den Chatverlauf … zu speichern“), kein Weltwissen zu Paris/Hamburg.
- **Befund:** Saves längerer bzw. alter Chats wurden vom Sicherheitsfilter blockiert (ein alter Chat in Claude Desktop, ebenso der Versuch, die lange Bau-Session aus Claude Code zu speichern); der Tool-Aufruf lief dabei nicht. Für die Testfrage der Spec („Wie weit kommen wir mit MCP-Saves allein?“) heißt das vorerst: nur bei kurzen Chats. Muss getrennt untersucht werden (Auslöser, inkrementeller Save nach Spec §10, Save ohne Abtippen, z. B. aus dem Transkript von Claude Code).
- Nebenbefund: Die Bitte „save this chat“ selbst landet als Erfahrung in Hindsight (Rauschen).

**Interfaces:**
- Consumes: alles aus Task 2–6; die Formen aus Task 1.

- [ ] **Step 1 (User): Config auf dem Mini.** In der Produktions-Config `[sources.chats]` mit einem Sink in eine neue Bank (z. B. `chats_test`), eine Hindsight-Quelle als Rückweg auf `http://hindsight:8888/mcp/chats_test/`, und für den Client von Claude Desktop die Scopes `chats:write` und `<rückweg>:read`. Image bauen, Container `knowledge` neu starten.
- [ ] **Step 2 (User): Smoke.** `container exec knowledge kp smoke`: `chats` OK oder WARN nur mit „bank … does not exist yet“.
- [ ] **Step 3 (User): Erster Save.** In Claude Desktop einen kurzen Chat führen und „save this chat“ sagen. Erwartet: Ergebnis mit `chat_id` und dem Hinweis, sie beim nächsten Mal mitzugeben; im Call-Log nur `turns`/`chars`.
- [ ] **Step 4 (User): Zweiter Save.** Zwei Nachrichten weiter erneut speichern (das Modell gibt die `chat_id` mit). Erwartet: `turns_new` = 2, kein `forked`; nach dem Ende der Extraktion genau ein Dokument in der Bank (Control Plane), mit dem längeren Text.
- [ ] **Step 5 (User): Rückweg.** Über den Rückweg-Client `<rückweg>_recall` zu einem Detail des Chats: Treffer.
- [ ] **Step 6: Fork-Analyse.** `container exec knowledge kp pipeline forks chats`. Erwartet: ein Chat, zwei Saves, keine Forks (oder sie sind `drift` und sagen etwas über die Abtipp-Treue).
- [ ] **Step 7: Ergebnis festhalten** (Notiz unter diesem Task) und den User fragen, ob gemergt und gepusht wird.
