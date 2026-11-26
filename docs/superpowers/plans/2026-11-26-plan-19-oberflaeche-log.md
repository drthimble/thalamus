# Plan 19: Seite Quellen wie Spine, Log ohne Nutzerdaten, Token-Texte, `[semantic]`/`[search_all]` im Formular — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ohne `log_queries` steht in keinem Log von Thalamus etwas Nutzerbezogenes; die Seite Log zeigt Gesundheit,
Probleme und Menge; die Seite Quellen liest sich wie Spine (Zeilen mit Chips, Hilfetexte); die Token-Wahl ist für
lokale Nutzer verständlich; `[semantic]` und `[search_all]` sind Formulare.

**Architecture:** Ein kleines Kernmodul `core/privacy.py` hält den aktuellen Wert von `[server] log_queries` (gesetzt
bei jedem Wechsel des Stands) und den Helfer `detail()`, der fremden Text nur mit Schalter durchlässt; die
Call-Log-Middleware und alle Log-Stellen mit fremdem Text fragen ihn. Die Seite Log liest `calls.jsonl` und
`logs/thalamus.log` bei jedem Aufruf in einem Thread und rechnet daraus Kacheln, Probleme (gebündelt) und Zahlen
(neues Modul `interfaces/web/log_view.py`). Die Seite Quellen behält ihre Datenfunktionen und Unterseiten; Templates,
i18n und ein paar Felder der Zeilen ändern sich. Die Formulare für `[semantic]`/`[search_all]` kommen in ein eigenes
Modul `interfaces/web/settings_edit.py` und nutzen `fields.py` und die Speicher-/Token-Helfer von `sources_edit.py`.
„Prüfen“ (`interfaces/web/check.py`) führt den Smoke-Test einer Quelle oder eine `[semantic]`-Probe als Task im
Prozess aus und zeigt Ergebnis und eigene Log-Zeilen in Spines Ausgabe-Panel; eine ContextVar grenzt die Zeilen der
Prüfung ab und lässt in ihr fremden Text durch (nur feste Probetexte, nichts Nutzerbezogenes).

**Tech Stack:** Python 3.12+, Starlette, Jinja2, htmx, pydantic, pytest. Keine neue Abhängigkeit.

**Spec:** `docs/superpowers/specs/2026-11-26-plan-19-oberflaeche-log-design.md` (freigegeben 2026-11-26). Vorlage
für Aussehen: Spine `knowledge-pipeline` `v2/develop` `spine_app/web/templates/` (`_forms.html` `sink_row`,
`_ui.html`, `overview.html`, `_settings_*.html`) und `spine_app/web/static/app.css` (nur lesen).

**Branch:** `v2/plan-19-ui-log` aus `origin/v2/develop` (`758e3cf`); Spec-Commit `2dd3e68`. Merge nach `v2/develop`
und Push nur nach Rückfrage.

## Global Constraints

- KISS, schlanker Code, kleine Module; keine Migrationshilfe; alte Logs bleiben, wie sie sind.
- „Im Zweifel weniger loggen, nichts umbauen“ (Nutzer): kein Ersetzen von Werten in Texten; fremder Text ohne
  Schalter gar nicht.
- Nie ein Antworttext einer Quelle in einem Log; nie ein Token-Wert auf einer Seite, in einem Log oder einer Antwort;
  URLs ohne Userinfo.
- Spines Bausteine übernehmen (CSS-Klassen `.row .t .d .chip .chip.red a.chip .help .more .stats .stat`), nicht neu
  erfinden. Spine kennt nur graue, rote und blaue Chips: „Upstream nicht erreichbar“ ist `.chip.red` (Ruling 1).
- Jeder Text der Seiten in `i18n/de.toml` und `i18n/en.toml`; Ausnahme: Feldhilfen aus Modell-`description`s
  (Englisch, wie „Erweitert“). Der Test `strict_texts` (tests/interfaces/web/conftest.py) findet fehlende Schlüssel.
- Doku auf Englisch, Pläne auf Deutsch; Prosa in Markdown bei höchstens 120 Zeichen umbrechen.
- Test-Lauf im Worktree: `rtk proxy uv run pytest -q`; git über `/usr/bin/git`. Commits enden mit
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Schalter im Betrieb ausgeschaltet** (Datei von Hand geändert, Stand lädt neu) → der nächste Aufruf schreibt
   weder `user`/`token`/`args` noch fremden Text. Test in Task 1 (`test_switch_off_applies_to_next_call`).
2. **Upstream-Fehler, der die Frage zurückgibt** (Hindsight `returned an error: … <Frage> …`, LightRAG HTTP 500 mit
   der Frage im Body) → ohne Schalter steht die Frage weder in `calls.jsonl` noch im Log. Test in Task 2
   (`test_upstream_error_text_not_logged_without_switch`).
3. **Hindsight seit dem Start nicht erreichbar** → `/sources` und Kachel „Quellen“ zeigen „nicht erreichbar seit …“,
   nicht „bereit“. Tests in Task 3 (`test_unreachable_since_first_failure`) und Task 6 (`test_unreachable_chip`).
4. **Altes `calls.jsonl` mit Nutzern und Fragen, Schalter aus** → die Seite Log zeigt keinen Nutzer, kein Token,
   kein Argument daraus. Test in Task 5 (`test_old_entries_show_no_user_data`).
5. **`thalamus.log` mit Traceback-Zeilen und derselben Warnung jede Minute; oder gar keine Datei** → erste Zeile
   je Eintrag, gebündelt mit Anzahl und Zeitraum; ohne Datei eine leere Problemliste, kein Fehler. Tests in Task 4
   (`test_problems_bundle_repeats_and_skip_tracebacks`, `test_missing_files_give_empty_view`).

---

## Dateien

| Datei | Aufgabe |
|---|---|
| `src/thalamus/core/privacy.py` (neu) | Schalter `log_queries` im Prozess, `detail()` |
| `src/thalamus/core/config.py` | `ServerConfig.log_queries` |
| `src/thalamus/core/stand.py` | setzt den Schalter bei jedem Wechsel; `Live.switched_at` |
| `src/thalamus/core/drift.py`, `core/source.py` | Upstream-Prüfung merkt sich den ersten Fehlschlag; Zustand `unreachable` |
| `src/thalamus/sources/hindsight/*`, `sources/lightrag/*`, `sources/wiki/{repo,write,forge,check,__init__}.py`, `core/semantic.py`, `core/search_all.py` | Log-Stellen mit fremdem Text über `detail()` |
| `src/thalamus/interfaces/mcp/server.py` | Call-Log-Format abhängig vom Schalter, `source`, `message` |
| `src/thalamus/cli.py`, `app/launcher.py` | Access-Log unter `serve` aus; erster Nutzer ohne Namen |
| `src/thalamus/interfaces/web/log_view.py` (neu) | Logdateien lesen, Kacheln/Probleme/Zahlen rechnen |
| `src/thalamus/interfaces/web/log.py`, `templates/log.html`, `_log_rows.html` | Seite Log |
| `src/thalamus/interfaces/web/sources.py`, `templates/sources.html` | Übersicht mit Zeilen und Chips |
| `src/thalamus/interfaces/web/sources_edit.py`, `templates/_source_forms.html`, `_forms.html` | Formulare: geerbt/Default als Platzhalter, Token-Texte, Token-Helfer mit Präfix |
| `src/thalamus/interfaces/web/settings_edit.py` (neu), `templates/settings_form.html` (neu) | Formulare `[semantic]`, `[search_all]` |
| `src/thalamus/interfaces/web/check.py` (neu), `templates/_check.html` (neu) | „Prüfen“ und Ausgabe-Panel |
| `src/thalamus/interfaces/web/fields.py` | `float`, optionale Typen, Pflichtfelder |
| `src/thalamus/core/toml_edit.py` | Probe prüft `[semantic]`/`[search_all]` |
| `src/thalamus/interfaces/web/static/app.css` | `.stats`/`.stat` aus Spine |
| `src/thalamus/interfaces/web/i18n/{de,en}.toml` | alle neuen Texte |
| `README.md`, `config.example.toml` | Doku |

---

### Task 1: Schalter `log_queries` und das Call-Log-Format

**Files:**
- Create: `src/thalamus/core/privacy.py`, `tests/core/test_privacy.py`
- Modify: `src/thalamus/core/config.py` (`ServerConfig`), `src/thalamus/core/stand.py` (`Live._switch`),
  `src/thalamus/interfaces/mcp/server.py` (`CallLogMiddleware`, `_failed`, `_log_job`, `build_server`),
  `tests/conftest.py` (Fixture), `tests/interfaces/test_server.py`, `tests/core/test_stand.py`

**Interfaces:**
- Produces:
  - `ServerConfig.log_queries: bool = False`
  - `thalamus.core.privacy`: `set_log_queries(on: bool) -> None`, `log_queries() -> bool`,
    `detail(text: object) -> str` (mit Schalter `str(text)`, ohne `HIDDEN`), `HIDDEN = "(hidden: [server] log_queries is off)"`
  - `Live._switch` ruft `set_log_queries(stand.config.server.log_queries)` bei jedem Wechsel (auch beim Start).
  - `CallLogMiddleware(log: CallLog, live: Live)`; Eintrag ohne Schalter: `tool`, `source` (Name der Quelle des
    Tools aus `live.current`, `None` für `memory_search_all`), `outcome`, `error`, `message`, `items`, `warnings`,
    `stale`, `ms`, `job`; mit Schalter zusätzlich `user`, `token`, `args` (wie heute, `_shorten`).
  - `_failed(exc)` setzt `message` = `str(cause)[:200]` nur, wenn `cause` ein `thalamus.core.source.SourceError` ist.
  - `_log_job` schreibt `user`/`token` nur mit Schalter; `source` wie oben.

- [ ] **Step 1: Failing tests schreiben**
  - `tests/conftest.py`: autouse-Fixture `privacy_off`, die `set_log_queries(False)` vor und nach jedem Test setzt.
  - `tests/core/test_privacy.py`: `test_detail_hides_text_by_default` (`detail("q") == HIDDEN`),
    `test_detail_passes_text_when_on` (`set_log_queries(True)`; `detail(ValueError("x")) == "x"`).
  - `tests/core/test_stand.py`: `test_switch_sets_log_queries` (Datei mit `[server] log_queries = true` →
    `log_queries()` True nach `Live.start`; Datei ändern auf `false`, `reload()` → False).
  - `tests/interfaces/test_server.py`:
    - `test_call_log_without_switch_has_no_user_data`: ein Aufruf mit `{"query": "q_secret"}` → Zeile hat
      `tool`, `source`, `outcome == "ok"`, `ms`; keinen Schlüssel `user`, `token`, `args`; `"q_secret"` nicht in der
      Zeile.
    - `test_call_log_with_switch_keeps_user_and_args`: mit `log_queries = true` → `user`, `token`, `args` wie heute.
    - `test_switch_off_applies_to_next_call`: Schalter an, Aufruf; Config auf aus, `reload()`; zweiter Aufruf ohne
      `user`/`args`.
    - `test_source_error_message_logged`: ein Tool wirft `SourceError("hindsight recall failed (upstream error)")` →
      `message == "hindsight recall failed (upstream error)"`; eine andere Ausnahme (`RuntimeError("q_secret")`) →
      kein `message`, `error == "RuntimeError"`.
    - `test_job_line_without_switch_has_no_user`: Job-Endzeile ohne `user`/`token`.

- [ ] **Step 2: Laufen lassen, Fehlschlag sehen**

Run: `rtk proxy uv run pytest -q tests/core/test_privacy.py tests/core/test_stand.py tests/interfaces/test_server.py`
Expected: FAIL (`thalamus.core.privacy` fehlt, `log_queries` unbekannt)

- [ ] **Step 3: Umsetzen** wie unter Interfaces. `privacy.py` ist ein Modul-Global ohne Lock (nur der Event-Loop
  schreibt). Docstring von `ServerConfig.log_queries`: „who asked what: user, token name and arguments in the call
  log, and foreign texts (upstream errors, git output, tracebacks) in the app log; takes effect at once“.
  `build_server` reicht `live` an die Middleware.

- [ ] **Step 4: Tests grün**

Run: `rtk proxy uv run pytest -q`
Expected: PASS (bestehende Tests, die `user`/`args` in `calls.jsonl` erwarten, setzen `log_queries = true` in ihrer
Config oder `set_log_queries(True)`; keiner wird gelöscht)

- [ ] **Step 5: Commit** `feat: log_queries switch; the call log holds no user data without it`

---

### Task 2: Kein fremder Text im Log ohne Schalter

**Files:**
- Modify: `src/thalamus/sources/hindsight/upstream.py` (Zeilen ~60–109), `sources/lightrag/upstream.py` (~66–87),
  `sources/lightrag/capabilities.py` (~189, ~226), `sources/wiki/repo.py` (~194–208, ~274),
  `sources/wiki/write.py` (~290–328, ~420), `sources/wiki/forge.py` (~63, ~75), `sources/wiki/check.py` (~91),
  `sources/wiki/__init__.py` (~92), `sources/wiki/pages.py` (~52), `sources/wiki/semantic.py` (~116, ~130),
  `core/semantic.py` (~174), `core/search_all.py` (~204), `core/drift.py` (Schleife), `interfaces/mcp/server.py`
  (`_log_job`), `app/launcher.py` (~402), `cli.py` (`serve`)
- Test: `tests/core/test_privacy.py` (Durchsicht), `tests/sources/hindsight/…`, `tests/sources/lightrag/…`,
  `tests/sources/wiki/test_write*.py`, `tests/test_cli.py`, `tests/app/test_launcher.py`

**Interfaces:**
- Consumes: `detail()`, `log_queries()` aus Task 1.
- Regel für jede Log-Stelle: Text, der von außen kommt oder einen Wert tragen kann (Antwort-/Fehlertext eines
  Upstreams, git-stderr, `%r`/`str` einer Ausnahme, deren Text vom Upstream oder aus Eingaben stammen kann,
  Seitenpfade, Branch-Namen), geht durch `detail()`. Was bleibt: Quellenname, Operation/Tool, Fehlerklasse
  (`type(exc).__name__`), HTTP-Status, Zeitlimit, Thalamus' eigene feste Texte.
- `exc_info`: ohne Schalter `exc_info=None` und die Klasse im Text (`job %s (%s) failed: %s`, `type(exc).__name__`),
  mit Schalter wie heute. Gilt für `server._log_job`, `search_all` (`source %s failed`), `stand` (`starting source`,
  `stopping source`), `wiki/check.py`, `wiki/semantic.py` (`embedding fill failed`). Ein kleiner Helfer
  `privacy.exc_info(exc) -> BaseException | None` (mit Schalter `exc`, sonst `None`) hält das einzeilig.
- `write.py`: ohne Schalter nur der Commit-SHA (`pushed %s`, `push of %s not confirmed`), kein Branch-Name, kein
  `ref`; mit Schalter wie heute.
- `launcher.py`: `log.info("created the first user")` ohne Namen, immer.
- `cli.serve`: `mcp.run_http_async(..., uvicorn_config={"access_log": False})`, immer.

- [ ] **Step 1: Failing tests schreiben**
  - `test_upstream_error_text_not_logged_without_switch` (Hindsight, mit dem Fake aus `tests/fake_hindsight.py`):
    der Fake antwortet auf `recall` mit `is_error` und dem Text `"bad query: q_secret"` → `caplog.text` enthält
    `recall` und `SourceError`-freien Hinweis, aber nicht `q_secret`; mit `set_log_queries(True)` enthält es
    `q_secret`.
  - Gegenstück für LightRAG (`tests/fake_lightrag.py`): HTTP 500 mit Body `"q_secret"` → `caplog` hat `500`,
    nicht `q_secret`.
  - `test_git_stderr_not_logged_without_switch` (`repo.py`): ein scheiterndes git-Kommando mit stderr `q_secret`
    → nicht im Log; `exit` Code steht drin.
  - `test_push_logs_sha_only_without_switch` (`write.py`): Log enthält den SHA, nicht den Branch
    `thalamus/<client>/…`.
  - `test_job_failure_logs_class_only` (`server.py`): Job wirft `RuntimeError("q_secret")` → Log hat `RuntimeError`,
    kein Traceback, nicht `q_secret`.
  - `test_first_user_not_named` (`launcher`): `caplog` hat `created the first user`, nicht den Kontonamen.
  - `test_serve_turns_access_log_off` (`cli`): `run_http_async` gepatcht, `uvicorn_config["access_log"] is False`.
  - `test_no_log_call_passes_foreign_text_raw` (Durchsicht in `tests/core/test_privacy.py`): liest alle
    `src/thalamus/**/*.py` und meldet jede Zeile mit `log.`/`logger.` und `%r` oder `exc_info=True`, die nicht
    `detail(`/`privacy.exc_info(` enthält; erlaubte Ausnahmen stehen als Liste `(datei, textstück)` im Test, jede mit
    Begründung (z. B. `config %s: %s; keeping the last good state` — Meldung der eigenen Datei, kein Nutzerinhalt).

- [ ] **Step 2: Laufen lassen, Fehlschlag sehen**

Run: `rtk proxy uv run pytest -q -k "not_logged or sha_only or class_only or first_user or access_log or foreign_text"`
Expected: FAIL

- [ ] **Step 3: Die Stellen umbauen** (Liste unter Files; die Durchsicht aus Step 1 findet vergessene).

- [ ] **Step 4: Tests grün**

Run: `rtk proxy uv run pytest -q`
Expected: PASS

- [ ] **Step 5: Commit** `feat: foreign texts reach the log only with log_queries`

---

### Task 3: Gesundheit — „nicht erreichbar seit …“ und letztes Neuladen

**Files:**
- Modify: `src/thalamus/core/drift.py` (`DriftWatch`), `src/thalamus/core/source.py` (`SourceStatus`),
  `src/thalamus/sources/hindsight/__init__.py`, `src/thalamus/sources/lightrag/__init__.py`,
  `src/thalamus/core/stand.py` (`Live`)
- Test: `tests/core/test_drift.py`, `tests/core/test_stand.py`, `tests/sources/hindsight/…`, `tests/sources/lightrag/…`

**Interfaces:**
- Produces:
  - `DriftWatch.failing_since: datetime | None` (UTC, Zeit des ersten Fehlschlags in Folge; `None` nach einem
    gelungenen Check) und `DriftWatch.failure: str | None` (Klasse der letzten Ausnahme).
  - `SourceStatus.state: Literal["ready", "warming", "error", "unreachable"]`; bei `unreachable` ist `since: datetime`
    gesetzt (neues Feld `since: datetime | None = None`), `detail` = Fehlerklasse.
  - `HindsightSource.status()` / `LightRAGSource.status()` (neu; Namen wie die Klassen dort): `unreachable`, solange
    `drift.failing_since` gesetzt ist, sonst `ready`.
  - `Live.switched_at: datetime` (UTC), gesetzt bei jedem `_switch` (Start und jedes Neuladen).

- [ ] **Step 1: Failing tests schreiben**
  - `test_unreachable_since_first_failure` (`test_drift.py`): Contract-Fake wirft zweimal `RuntimeError` →
    `failing_since` ist die Zeit des ersten Wurfs, bleibt beim zweiten gleich, `failure == "RuntimeError"`; danach
    ein gelungener Check → beide `None`.
  - `test_hindsight_status_unreachable` (Hindsight): `drift.failing_since` gesetzt → `status().state ==
    "unreachable"`, `since` gesetzt; sonst `ready`. Gleiches für LightRAG.
  - `test_switched_at_moves_on_reload` (`test_stand.py`): `switched_at` nach `start` gesetzt; nach `reload()`
    später als vorher.

- [ ] **Step 2: Laufen lassen, Fehlschlag sehen** — Run: `rtk proxy uv run pytest -q tests/core/test_drift.py tests/core/test_stand.py` — Expected: FAIL

- [ ] **Step 3: Umsetzen** wie unter Interfaces; die Log-Zeile `drift check failed` bleibt (über `detail()` aus
  Task 2 für den Text der Ausnahme, Klasse immer).

- [ ] **Step 4: Tests grün** — Run: `rtk proxy uv run pytest -q` — Expected: PASS

- [ ] **Step 5: Commit** `feat: a source whose upstream check fails reports unreachable since`

---

### Task 4: `log_view.py` — Logdateien lesen und auswerten

**Files:**
- Create: `src/thalamus/interfaces/web/log_view.py`, `tests/interfaces/web/test_log_view.py`
- Modify: `src/thalamus/core/observability.py` (`read_all`)

**Interfaces:**
- Produces:
  - `observability.read_all(path: Path) -> list[dict[str, Any]]`: alle Einträge aus `<name>.1` und der Datei, älteste
    zuerst; kaputte Zeilen übersprungen; fehlende Datei = nichts; `OSError` sonst wird geworfen.
  - `log_view.py`:
    ```python
    @dataclass(frozen=True)
    class Problem:
        last: datetime          # lokale Zeit des letzten Auftretens
        first: datetime         # lokale Zeit des ersten Auftretens im Zeitraum
        count: int
        where: str              # Quelle oder Tool (calls.jsonl), sonst der Logger-Name ohne "thalamus."
        kind: str               # Fehlerklasse (calls.jsonl) oder "WARNING"/"ERROR"/"CRITICAL"
        text: str               # message (calls.jsonl) bzw. erste Zeile der Log-Meldung
        ms: int | None          # Dauer (nur Aufrufe; bei mehreren die des letzten)

    @dataclass(frozen=True)
    class Amount:
        days: list[tuple[date, int, int]]       # die letzten 7 Tage (lokal), je (Tag, Aufrufe, Fehler), ältester zuerst
        tools: list[tuple[str, int, int]]       # je Tool (Aufrufe, Fehler), meiste zuerst
        sources: list[tuple[str, int, int]]     # je Quelle, wie tools; Einträge ohne source fehlen hier

    def problems(calls: list[dict], log_lines: list[str], now: datetime, hours: int = 24) -> list[Problem]
    def amount(calls: list[dict], now: datetime) -> Amount
    def read_app_log(path: Path) -> list[str]   # Zeilen aus thalamus.log.1 und thalamus.log, älteste zuerst
    ```
  - Format von `thalamus.log`: `%(asctime)s %(levelname)s %(name)s: %(message)s` (`launcher.configure_logging`),
    `asctime` lokal `YYYY-MM-DD HH:MM:SS,mmm`. Eine Zeile, die nicht so beginnt, gehört zum Eintrag davor
    (Traceback) und wird übersprungen. Nur `WARNING`, `ERROR`, `CRITICAL`.
  - Bündeln: gleicher `where`, gleicher `kind`, gleicher `text` → ein `Problem` mit `count`, `first`, `last`.
    Sortiert nach `last`, neueste zuerst. Aufrufe zählen als Problem bei `outcome == "error"`.

- [ ] **Step 1: Failing tests schreiben** (`test_log_view.py`, alle mit festem `now`)
  - `test_problems_bundle_repeats_and_skip_tracebacks`: drei gleiche Drift-Warnungen 07:00/07:01/08:01 plus eine
    Traceback-Folgezeile → ein `Problem(count=3, first=07:00, last=08:01, where="core.drift", kind="WARNING")`; die
    Traceback-Zeile taucht nirgends auf.
  - `test_problems_merge_calls_and_log`: ein Aufruf mit `outcome "error"`, `error "SourceError"`, `message`, `ms 1200`
    und eine Log-Warnung → zwei Problems, neueste zuerst, das des Aufrufs mit `ms == 1200`.
  - `test_problems_only_last_24_hours`: ein Eintrag 25 h alt fehlt.
  - `test_amount_counts_days_tools_sources`: Einträge an drei Tagen → `days` hat 7 Tage, Zählungen stimmen, ein
    Eintrag ohne `source` fehlt nur in `sources`.
  - `test_missing_files_give_empty_view`: `read_all` und `read_app_log` auf fehlende Pfade → `[]`; `problems([], [],
    now) == []`.

- [ ] **Step 2: Laufen lassen, Fehlschlag sehen** — Run: `rtk proxy uv run pytest -q tests/interfaces/web/test_log_view.py` — Expected: FAIL

- [ ] **Step 3: Umsetzen** (reine Funktionen, keine Request-Objekte; `calls.jsonl` hat UTC-`ts`, umrechnen mit
  `astimezone()` wie `log._time`).

- [ ] **Step 4: Tests grün** — Run: `rtk proxy uv run pytest -q tests/interfaces/web/test_log_view.py` — Expected: PASS

- [ ] **Step 5: Commit** `feat: log_view reads the call log and the app log into problems and amounts`

---

### Task 5: Die Seite Log

**Files:**
- Modify: `src/thalamus/interfaces/web/log.py`, `templates/log.html`, `templates/_log_rows.html`,
  `static/app.css` (`.stats`, `.stat` mit `.k .v .s .err` aus Spines `app.css`, Abschnitt „the overview“),
  `i18n/de.toml`, `i18n/en.toml` (`[log]`)
- Test: `tests/interfaces/web/test_log_page.py`

**Interfaces:**
- Consumes: `log_view.problems/amount/read_app_log`, `read_all` (Task 4); `SourceStatus` mit `unreachable`,
  `Live.switched_at` (Task 3); `source_status` (`core/source.py`).
- Produces: `GET /log` rendert, neben `nav="log"`: `queries: bool` (aus `live.current.config.server.log_queries`),
  `tiles` (Quellen: Anzahl je Zustand und `switched_at`; Probleme 24 h: Fehler und Warnungen; Aufrufe heute und
  gestern), `warnings` (wie auf `/sources`: Stand und Rechte), `problems: list[Problem]`, `amount: Amount`, und nur
  mit `queries` die bisherige `view: LogView`. `GET /log/rows` antwortet ohne Schalter 404.
  Pfad von `thalamus.log`: `state.instance.logs_dir / launcher.LOG_NAME`.
  Ohne Schalter zeigt die Seite aus keiner Zeile `user`, `token` oder `args`, auch nicht aus alten.

Aufbau der Seite (oben nach unten): Hilfe (`div.help.plain`, ein Satz: was die Seite zeigt, und dass sie ohne
`log_queries` nichts Nutzerbezogenes enthält) · mit Schalter eine `note("warn")`: „Fragen werden mitgeschrieben
(`[server] log_queries`).“ · drei Kacheln · Warnungen des Stands · Karte „Probleme (24 h)“ (Zeilen: Zeit des letzten
Auftretens, `where` als Chip, `kind` als roter Chip bei Fehlern, Text, „15× seit 07:00“ bei `count > 1`, Dauer) ·
Karte „Menge“ (drei kleine Tabellen: Tage, Tools, Quellen; Zahl und Fehler) · mit Schalter Karte „Aufrufe“ wie heute
(Filter, Aktualisieren, Tabelle).

- [ ] **Step 1: Failing tests schreiben**
  - `test_old_entries_show_no_user_data`: `ENTRIES` (mit `user`, `token`, `args`) geschrieben, Schalter aus →
    Seite 200, keins von `q_ports`, `q_first`, `laptop`, `hermes` im Text; `facts_wiki_search` (Tool in „Menge“)
    steht drin; kein `hx-get="/log/rows"`; `GET /log/rows` → 404.
  - `test_switch_on_shows_calls_and_banner`: Config `log_queries = true` → Hinweistext (de und en) und die
    bisherigen Asserts von `test_log_page_lists_calls_newest_first`.
  - `test_tiles_show_health_problems_calls`: eine Quelle `unreachable` (Fake-Builder mit `status()`), zwei
    Fehler-Aufrufe heute → Kacheln zeigen `1` bei „nicht erreichbar“, Fehlerzahl `2`, Aufrufe heute.
  - `test_problems_from_app_log`: `logs/thalamus.log` mit drei gleichen Warnungen → eine Zeile mit `3×`.
  - Bestehende Tests (`test_log_page_lists_calls_newest_first`, `test_log_page_filters`, …) setzen den Schalter an.

- [ ] **Step 2: Laufen lassen, Fehlschlag sehen** — Run: `rtk proxy uv run pytest -q tests/interfaces/web/test_log_page.py` — Expected: FAIL

- [ ] **Step 3: Umsetzen**; Lesen in `asyncio.to_thread` wie heute.

- [ ] **Step 4: Tests grün** — Run: `rtk proxy uv run pytest -q tests/interfaces/web` — Expected: PASS

- [ ] **Step 5: Commit** `feat: the page Log shows health, problems and amounts; calls only with log_queries`

---

### Task 6: Die Seite Quellen — Zeilen mit Chips, Hilfe, Karten

**Files:**
- Modify: `src/thalamus/interfaces/web/sources.py` (`SourceRow`, `ConnectionRow`, `file_settings`, `page`),
  `templates/sources.html`, `i18n/de.toml`, `i18n/en.toml` (`[sources]`)
- Test: `tests/interfaces/web/test_sources_page.py`

**Interfaces:**
- Consumes: `SourceStatus.state == "unreachable"`, `since` (Task 3).
- Produces:
  - `SourceRow.token: str` — `"own"` (die eigene Sektion setzt `token_file` bzw. ein `token_env`, das kein
    Variablenname ist), `"env:<NAME>"`, `"connection"` (die eigene Sektion setzt keins, die wirksame
    `stand.specs[name].section` hat eins), `"none"`; `""` bei inaktiven Zeilen.
  - `ConnectionRow` bekommt `address: str` (`web_url` oder `url`, ohne Userinfo), `chips: list[str]` (Forge, Branch;
    die übrigen Schlüssel ohne Adresse und Token, als `key = value` gekürzt), `token: str` (`"set"`, `"env:<NAME>"`,
    `"none"`); `settings` entfällt.
  - `file_settings` liefert für `semantic` und `search_all` zusätzlich, ob die Tabelle da ist; die Karten verlinken
    auf `/settings/semantic` bzw. `/settings/search_all` (Routen aus Task 8; bis dahin 404, Test erst in Task 8).
- Template (nach Spines `_forms.html` `sink_row` und `_settings_sinks.html`):
  - Oben `div.help.plain` mit einem Satz und `more()` (Includes, Overrides, woher ein Token kommt).
  - Karte Quellen: je Quelle `div.row` mit `div.t`: Name als Link auf ihr Formular (eigene Quelle:
    `/sources/source/<name>`, eingebundene: `/sources/override/<name>`), Chips: Art, Herkunft
    (`origin.name`, Titel = Pfad; nichts für die eigene Datei), `Override`, Zustand (`bereit`, `wärmt auf`, rot
    `Fehler`, rot `nicht erreichbar seit HH:MM`, `deaktiviert`, `inaktiv`), Vertrauen, Token (`Token gesetzt`,
    `Token aus $NAME`, `Token über Verbindung`, `kein Token`); `div.d`: Zweck (gekürzt wie heute), Tools als
    `.sub`. Darunter „Neue Quelle: Wiki · Hindsight · LightRAG“ und `div.help` mit 1–2 Sätzen plus `more()`.
  - Karte Verbindungen: je Verbindung `div.row`: Name (Link aufs Formular nur für eigene), Chips Art, `chips`,
    Herkunft, Token; `div.d`: `address`. Hilfe wie oben.
  - Karten „Semantische Suche“ und „Suche über alle“: eine Zeile mit Chip `nicht eingerichtet` oder den URLs/Modellen
    als `div.d` und dem Link „Einrichten“ bzw. „Ändern“; Hilfe nennt, wofür sie gebraucht werden (Wiki-Suche mit
    Embeddings, `memory_search_all`).
  - Karte Server: Chips `Port`, `Name`, `log_queries an/aus`, Rest als `div.d`; `host`-Hinweis wie heute; Hilfe: „nur
    Anzeige, von Hand in der Datei; wirkt ab dem nächsten Start, `log_queries` sofort“.
  - Keine `<table>` mehr auf dieser Seite. Die Anker (`source-<name>`, `connection-<kind>-<name>`) bleiben.

- [ ] **Step 1: Failing tests schreiben** (bestehende Tests an Zeilen statt Tabellenzellen anpassen; `_row` sucht
  `data-source`/`data-connection` weiter)
  - `test_rows_use_chips`: die Zeile einer eingebundenen Wiki-Quelle hat `<span class="chip"` mit `Wiki`, mit dem
    Namen der eingebundenen Datei, mit `Override` (falls überschrieben), mit dem Vertrauen und mit `Token über
    Verbindung`; kein `<table` auf der Seite.
  - `test_unreachable_chip`: Fake-Quelle mit `status() → unreachable, since 21:12` → `chip red` mit „nicht
    erreichbar seit 21:12“ (de).
  - `test_connection_row_shows_address_and_token_state`: Adresse ohne Userinfo im `div.d`, Chip `Token gesetzt`,
    nie der Token-Wert (bestehende Tests `test_connection_token_never_shown`, `test_url_credentials_never_shown`
    bleiben).
  - `test_page_and_cards_have_help`: `data-help` oben und je Karte; `<details class="more">` vorhanden.
  - `test_semantic_card_unset`: ohne `[semantic]` → Chip `nicht eingerichtet` und Link `/settings/semantic`.

- [ ] **Step 2: Laufen lassen, Fehlschlag sehen** — Run: `rtk proxy uv run pytest -q tests/interfaces/web/test_sources_page.py` — Expected: FAIL

- [ ] **Step 3: Umsetzen**

- [ ] **Step 4: Tests grün** — Run: `rtk proxy uv run pytest -q tests/interfaces/web` — Expected: PASS

- [ ] **Step 5: Commit** `feat: the page Sources shows rows with chips and help, as Spine does`

---

### Task 7: Formulare — geerbt/Default als Platzhalter, Token-Texte

**Files:**
- Modify: `src/thalamus/interfaces/web/sources_edit.py` (`override_page`, `save_override`, `_token`, `_Pending`,
  `_token_state`), `templates/_source_forms.html` (`token_fields`, `override_fields`, `enabled_field`,
  `trust_field`, `purpose_field`), `i18n/de.toml`, `i18n/en.toml` (`[sources.edit]`, `[sources.edit.token]`)
- Test: `tests/interfaces/web/test_sources_edit.py`

**Interfaces:**
- Produces (für Task 8):
  - `_token(form, current, table, name, pending, prefix: str = "") -> dict` — Formularnamen
    `f"{prefix}token_mode"`, `f"{prefix}token_value"`, `f"{prefix}token_env"`; Schlüssel in der Datei
    `f"{prefix}token_env"`/`f"{prefix}token_file"`; Dateiname `"-".join(filter(None, (table, name,
    f"{prefix}token")))` — Quellen unverändert `sources-<name>-token`, `[semantic]` (`name` leer)
    `semantic-embed_token` und `semantic-rerank_token` (Ruling 3).
  - `_Pending.secrets: list[_Secret]` statt `secret`; `_probe` schreibt alle.
  - `_token_state(table, prefix="")`, `_token_values(table, prefix="")`, `_inputs(form, prefixes=("",))`.
  - Makro `token_fields(form, page, help, prefix="")` in `_source_forms.html`.
- Override-Formular: `values["purpose"]` ist der eigene Wert oder `""`; der geerbte Zweck steht als `placeholder`.
  „Aktiv“ hat die erste Option `""` = „wie eingebunden: ja“ (bzw. „nein“), dann „ja“, „nein“; gespeichert wird
  `enabled = false` nur bei „nein“, `enabled = true` nie (Default). „Vertrauen“ hat schon „Default (…)“, Text
  wird „wie eingebunden: <trust>“. Token-Label sagt mit `page.token.via_connection` „über die Verbindung gesetzt“,
  wenn die eigene Sektion keins setzt und die wirksame eins hat.
- Token-Texte (§3.5 der Spec, beide Sprachen): `paste` = „Lokales Token“ / „Local token“; `env` = „Aus
  Umgebungsvariable (Server)“ / „From an environment variable (server)“. Hilfe je Wahl als eigene Zeile beim Feld
  (`token_help_paste`, `token_help_env`), Wortlaut der Spec-Tabelle; `help`/`source_help` werden zu einem Satz
  „Ohne eigenes Token nimmt die Quelle das ihrer Verbindung.“ (nur `source_help`).

- [ ] **Step 1: Failing tests schreiben**
  - `test_override_shows_inherited_purpose_as_placeholder`: Override-Seite einer eingebundenen Quelle → `textarea`
    leer, `placeholder` = geerbter Zweck; leeres Speichern legt keine `[sources.<name>]`-Tabelle an.
  - `test_override_token_via_connection`: eingebundene Quelle, deren Verbindung ein Token hat → Label enthält „über
    die Verbindung gesetzt“, nicht „nicht gesetzt“.
  - `test_override_enabled_inherit_option`: erste Option von `enabled` hat `value=""` und „wie eingebunden“;
    Speichern mit `""` schreibt kein `enabled`.
  - `test_token_texts`: Formular zeigt „Lokales Token“, „Aus Umgebungsvariable (Server)“ und beide Hilfezeilen
    (de), „Local token“ (en).
  - `test_token_prefix_writes_own_file` (Funktionstest auf `_token`): `prefix="embed_"`, Modus `paste` →
    `{"embed_token_file": "secrets/semantic-embed_token"}`, ein `_Secret` in `pending.secrets`.

- [ ] **Step 2: Laufen lassen, Fehlschlag sehen** — Run: `rtk proxy uv run pytest -q tests/interfaces/web/test_sources_edit.py` — Expected: FAIL

- [ ] **Step 3: Umsetzen**

- [ ] **Step 4: Tests grün** — Run: `rtk proxy uv run pytest -q tests/interfaces/web` — Expected: PASS

- [ ] **Step 5: Commit** `feat: forms show inherited values as placeholders; token choices explained`

---

### Task 8: Formulare für `[semantic]` und `[search_all]`

**Files:**
- Create: `src/thalamus/interfaces/web/settings_edit.py`, `templates/settings_form.html`,
  `tests/interfaces/web/test_settings_edit.py`
- Modify: `src/thalamus/core/semantic.py` (`SemanticConfig`: Kommentare → `Field(description=…)`),
  `src/thalamus/core/search_all.py` (`SearchAllConfig` ebenso), `src/thalamus/interfaces/web/fields.py`,
  `src/thalamus/core/toml_edit.py` (`probe_config`), `src/thalamus/interfaces/web/__init__.py` (Routen),
  `i18n/de.toml`, `i18n/en.toml` (`[settings]`), `tests/interfaces/web/test_fields.py`, `tests/core/test_toml_edit.py`

**Interfaces:**
- Consumes: `_token`, `_Pending`, `_token_state`, `_save`, `_page`-Muster, `token_fields(prefix)` (Task 7);
  `FormField`, `read_form`, `show`, `nest`, `flatten` (`fields.py`).
- Produces:
  - `fields.section_fields(model: type[BaseModel], skip: set[str]) -> list[FormField]` (wie `advanced_fields`, für
    jedes Modell); `Kind` um `"float"` erweitert; `X | None` wird als `X` gezeigt (leer = Schlüssel weg);
    `FormField.required: bool` (Default `PydanticUndefined`), ein Pflichtfeld ohne Wert ergibt in `read_form` den
    Fehler `"required"` (Text aus i18n `settings.errors.required`).
  - `settings_edit.py`: `SECTIONS = {"semantic": (SemanticConfig, TOKENS), "search_all": (SearchAllConfig, ())}`,
    `TOKENS = ("embed_", "rerank_")`; Routen `GET/POST /settings/{section}`, `POST /settings/{section}/delete`; nach
    dem Speichern 303 auf `/sources?saved=1#settings-<section>`.
  - `probe_config` prüft zusätzlich `parse_section(SemanticConfig, config.semantic, "[semantic]")` und
    `parse_section(SearchAllConfig, …)`, wenn die Tabellen da sind, und lehnt `[search_all]` ohne `[semantic]` ab
    (Text wie `build_search_all` ihn heute loggt/meldet).
  - Entfernen von `[semantic]` bei vorhandenem `[search_all]` → abgelehnt mit `settings.errors.search_all_needs_semantic`.
- Seite (`settings_form.html`, nach `source_form.html`): Kopf mit Krümel „Quellen“, Hilfe oben (de/en):
  - `semantic`: Embeddings = OpenAI-kompatible Embeddings-API, `embed_url` voller Endpunkt (`…/v1/embeddings`, TEI,
    LiteLLM), Anfrage `{"model"?, "input": [...]}`, Antwort `data[].embedding` mit `index`; Reranker =
    Cohere/Jina-Rerank-API, `rerank_url` voller Endpunkt (`…/v1/rerank`, llama-server, LiteLLM/vLLM), Anfrage
    `{"model"?, "query", "documents": [...]}`, Antwort `results[].index` und `relevance_score`.
  - `search_all`: wofür `memory_search_all` da ist, dass `purpose` die Tool-Beschreibung ist und `[semantic]` nötig
    ist.
  - Felder aus `section_fields` (Hilfe = `description`, Default als Platzhalter, „geändert“-Chip), die zwei
    Token-Widgets mit Präfix (`embed_`, `rerank_`) statt der vier `*_token_*`-Felder, Speichern, Entfernen.

- [ ] **Step 1: Failing tests schreiben**
  - `test_fields.py`: `test_section_fields_cover_semantic_and_search_all` (jeder Schlüssel außer den Token-Paaren
    hat ein Feld; `source_min_score` ist `float`; `embed_url.required`), `test_read_form_required_and_float`.
  - `test_toml_edit.py`: `test_probe_rejects_invalid_semantic` (`embed_url = "ftp://x"` → `ConfigError`),
    `test_probe_rejects_search_all_without_semantic`.
  - `test_settings_edit.py`:
    - `test_semantic_form_creates_section`: POST mit `embed_url`, `rerank_url` → Datei hat `[semantic]` mit beiden,
      ohne Defaults; 303 auf `/sources?saved=1#settings-semantic`.
    - `test_semantic_tokens_pasted`: `embed_token_mode=paste`, `embed_token_value=t1` → `secrets/semantic-embed_token`
      (0600), Datei hat `embed_token_file`, die Antwort enthält `t1` nie.
    - `test_semantic_invalid_url_refused`: `embed_url = "nope"` → 400, Meldung am Feld, Datei unverändert.
    - `test_help_names_api_formats`: Seite enthält `/v1/embeddings`, `data[].embedding`, `/v1/rerank`,
      `relevance_score` (de und en).
    - `test_search_all_needs_semantic`: `[search_all]` speichern ohne `[semantic]` → 400.
    - `test_remove_semantic_refused_while_search_all`: → 400, Datei unverändert.
    - `test_sources_page_links_settings` (aus Task 6 nachgezogen): `/sources` verlinkt beide Formulare, Link
      funktioniert (200).

- [ ] **Step 2: Laufen lassen, Fehlschlag sehen** — Run: `rtk proxy uv run pytest -q tests/interfaces/web/test_settings_edit.py tests/interfaces/web/test_fields.py tests/core/test_toml_edit.py` — Expected: FAIL

- [ ] **Step 3: Umsetzen**; die `description`s übernehmen den Wortlaut der heutigen Kommentare.

- [ ] **Step 4: Tests grün** — Run: `rtk proxy uv run pytest -q` — Expected: PASS

- [ ] **Step 5: Commit** `feat: [semantic] and [search_all] are forms on the page Sources`

---

### Task 9: „Prüfen“ mit Ausgabe-Panel

**Files:**
- Create: `src/thalamus/interfaces/web/check.py`, `templates/_check.html`, `tests/interfaces/web/test_check.py`
- Modify: `src/thalamus/core/privacy.py` (Kontext der Prüfung), `src/thalamus/interfaces/web/state.py`
  (`WebState.check`), `src/thalamus/interfaces/web/__init__.py` (Routen), `templates/sources.html`,
  `templates/source_form.html`, `templates/settings_form.html`, `templates/_ui.html` (`check_button`),
  `static/app.css` (Spines `.run*`-Regeln, Abschnitt „the run panel“, soweit gebraucht), `i18n/de.toml`,
  `i18n/en.toml` (`[check]`)

**Interfaces:**
- Consumes: `Live.current.sources`, `Source.smoke() -> SmokeResult`, `semantic_client(section, base)`
  (`core/semantic.py`: `.embed(texts, timeout)`, `.rerank(query, texts, timeout)`, `.close()`), `detail()` (Task 1).
- Produces:
  - `privacy.checking: ContextVar[bool]` (Default `False`); `detail()` und `privacy.exc_info()` lassen den Text auch
    durch, solange `checking.get()` wahr ist.
  - `check.py`:
    ```python
    @dataclass
    class Check:
        title: str                     # "Prüfen: test_install" / "[semantic]"
        started: datetime
        lines: list[str]               # Ergebnis- und Log-Zeilen, in Reihenfolge
        state: Literal["running", "ok", "warn", "fail"]
        task: asyncio.Task | None

    async def run_source(live: Live, name: str) -> list[str]   # Zeilen wie cmd_smoke; Rückgabe-Zustand über Check
    async def run_semantic(config: AppConfig) -> list[str]     # embed(["thalamus check"]) + rerank("thalamus check", ["thalamus check"])
    def start(state: WebState, title: str, work: Callable[[], Awaitable[...]]) -> Check | None  # None: eine läuft schon
    ```
  - Log-Zeilen der Prüfung: ein `logging.Handler` am Root-Logger, solange die Prüfung läuft, der nur Records annimmt,
    während `checking.get()` wahr ist (der Task der Prüfung setzt die ContextVar; von ihm gestartete Tasks erben
    sie). Format wie `thalamus.log` ohne Datum: `%(levelname)s %(name)s: %(message)s`, nur die erste Zeile.
  - Zeitlimit der Prüfung: das größte `capability.timeout` der Quelle bzw. `query_timeout` von `[semantic]`, plus
    5 s; danach Zustand `fail` mit „timed out“.
  - Routen: `POST /check/source/{name}`, `POST /check/semantic` (303 zurück auf `back` = die Seite, von der der Button
    kam, nur relative Pfade, die mit `/sources` oder `/settings` beginnen; sonst `/sources`), `GET /check` (das Panel
    allein, für htmx). Läuft schon eine: 303 zurück, das Panel zeigt die laufende.
  - `_check.html`: Panel nach Spines `_run.html` (`section.card.run`, Kopf mit Titel, Zustand + Startzeit,
    `copy_button("check-out")`; `details.run-out` „Ausgabe“, offen nach Ende bei `warn`/`fail`; während
    `running` `hx-get="/check" hx-trigger="every 1s" hx-swap="outerHTML"`). Steht unter dem Seitenkopf von
    `/sources`, Quellen-Formularen und `settings_form.html`, solange es eine Prüfung gab.
  - `check_button(action, back)` in `_ui.html`: `form method=post` mit `back`, Button „Prüfen“ (`btn plain`).

- [ ] **Step 1: Failing tests schreiben** (`test_check.py`; Fake-Builder mit steuerbarem `smoke()`)
  - `test_check_source_shows_smoke_line`: POST `/check/source/<name>` → 303; bis zum Ende `GET /check` → enthält
    `OK` bzw. `FAIL`, Namen und `ms`; Zustand in Worten.
  - `test_check_output_has_full_error_text_without_switch`: `smoke()` loggt `log.warning("…: %s", detail("upstream
    said q_probe"))` → Panel enthält `upstream said q_probe`, obwohl `log_queries` aus ist.
  - `test_check_does_not_capture_other_calls`: während der Prüfung loggt ein anderer Task (ohne ContextVar)
    `"q_secret"` → nicht im Panel.
  - `test_one_check_at_a_time`: zweiter POST während der ersten → kein zweiter Task, Panel zeigt die erste.
  - `test_check_semantic_probes_both`: Fake-TEI (`tests/fake_tei.py`) → Zeilen für Embeddings und Reranker.
  - `test_check_timeout_fails`: `smoke()` hängt → nach dem Zeitlimit (im Test klein gepatcht) Zustand `fail`.
  - `test_back_only_local_pages`: `back=https://example.org` → 303 auf `/sources`.
  - `test_sources_rows_have_check_buttons`: jede aktive Quelle hat ein Formular auf `/check/source/<name>`; Karte
    `[semantic]` nur, wenn eingerichtet.

- [ ] **Step 2: Laufen lassen, Fehlschlag sehen** — Run: `rtk proxy uv run pytest -q tests/interfaces/web/test_check.py` — Expected: FAIL

- [ ] **Step 3: Umsetzen**

- [ ] **Step 4: Tests grün** — Run: `rtk proxy uv run pytest -q` — Expected: PASS

- [ ] **Step 5: Commit** `feat: "Check" runs a source's smoke test or a [semantic] probe, with its output`

---

### Task 10: Doku und Abschluss

**Files:**
- Modify: `README.md` („Two modes“-Tabelle falls nötig, „Live changes“, „Hardening checklist“, „Operations notes“ →
  „Call log“ und „App log“), `config.example.toml` (`[server]`), `tests/test_example_config.py` (falls nötig),
  dieser Plan (Abschnitt „Entscheidungen dieses Plans“ und „Abnahme“ ergänzen)

- [ ] **Step 1: README**
  - „Call log“: Felder ohne Schalter (`ts`, `tool`, `source`, `outcome`, `error`, `message`, `items`, `warnings`,
    `stale`, `ms`, `job`), mit Schalter dazu `user`, `token`, `args` (200 Zeichen); `message` nur bei `SourceError`;
    nie Ergebnisse; alte Dateien bleiben, wie sie sind.
  - „App log“ (`logs/thalamus.log`, nur `app`; unter `serve` stderr): ohne Schalter keine fremden Texte, keine
    Tracebacks, keine Branch-Namen; das gilt auch für das, was Spine von stderr mitschreibt.
  - „Live changes“: `[server]` wirkt ab dem nächsten Start, **außer** `log_queries` (sofort).
  - „Hardening checklist“: `log_queries` aus lassen, wenn andere die App oder den Server nutzen; das Access-Log von
    `serve` ist aus.
  - Seite Log: was sie zeigt (Kacheln, Probleme, Menge; Aufrufe nur mit Schalter).
  - Seite Quellen: Formulare für `[semantic]` und `[search_all]`; Token-Wahl „Local token“ vs. „From an environment
    variable (server)“; „Check“ je Quelle und für `[semantic]` (was es tut, dass das Panel fremde Fehlertexte voll
    zeigt, weil eine Prüfung nur feste Probetexte schickt, und dass diese Zeilen auch ungekürzt ins App-Log gehen).
- [ ] **Step 2: `config.example.toml`**: unter `[server]` die Zeile
  `# log_queries = false   # true: the call log keeps who asked what (user, token name, arguments); takes effect at once`
- [ ] **Step 3: Tests** — Run: `rtk proxy uv run pytest -q` — Expected: PASS (inkl. `tests/test_docs.py`,
  `tests/test_example_config.py`)
- [ ] **Step 4: Abnahme auf einer Wegwerf-Instanz** (`thalamus app --config <scratchpad>/thalamus.toml`, Port 8799):
  `/sources` (Zeilen, Chips, Hilfe, Links, „Prüfen“ einer erreichbaren und einer unerreichbaren Quelle mit Panel),
  `/settings/semantic` (Hilfe, Fehler am Feld), `/log` ohne und mit
  Schalter (Datei ändern, Seite neu laden: Banner erscheint ohne Neustart), `logs/thalamus.log` und
  `data/logs/calls.jsonl` ohne Schalter nach einem Tool-Aufruf mit `query` frei von der Frage. Ergebnis in
  „Abnahme“ unten.
- [ ] **Step 5: Commit** `docs: log_queries, the call and app logs, the new pages`

---

### Task 11: Menüpunkt „Spine“

Nachtrag des Nutzers (2026-11-26): Spine hat im Menü einen Link zu Thalamus (`GET /thalamus` in Spine fragt
`thalamus app --url` und leitet weiter); Thalamus bekommt das Gegenstück. Spine bekommt dafür `spine-app --url
[--config PATH]` (eigene Session im Repo `knowledge-pipeline`, eigener Branch): druckt die Start-Adresse der laufenden
Spine-App, Exit 0; läuft keine, Exit 1 ohne Ausgabe. Thalamus liest nie Spines `secrets/app.secret` (verworfen).

**Files:**
- Create: `src/thalamus/interfaces/web/spine.py`, `templates/spine.html`, `tests/interfaces/web/test_spine.py`
- Modify: `templates/base.html` (Menüpunkt), `src/thalamus/interfaces/web/__init__.py` (Route),
  `i18n/de.toml`, `i18n/en.toml` (`[spine]`, `base.nav.spine`), `README.md` (ein Satz bei der Seite/Menü)

**Interfaces:**
- `spine.py`:
  ```python
  SPINE_TOML = "spine.toml"
  URL_TIMEOUT = 3.0
  def spine_config(config: AppConfig) -> Path | None   # das erste include, dessen Dateiname spine.toml ist
  def find_spine_app(argv0: str | None = None) -> Path | None  # spine-app (Windows: spine-app.exe) im Ordner von sys.argv[0], sonst PATH
  def running_url(exe: Path, config: Path) -> str | None  # `spine-app --url --config <config>`; None bei Exit ≠ 0, leerer Ausgabe, Zeitlimit, OSError
  ```
  `running_url` nimmt die Ausgabe nur, wenn sie mit `http://127.0.0.1:` beginnt (kein offener Weiterleiter).
- Route `GET /spine`: ohne `spine_config` → 404; sonst `running_url` in `asyncio.to_thread` → 303 auf die URL; ohne
  Programm oder ohne laufende App die Seite `spine.html` (200) mit einem Satz: „Spine ist nicht installiert“ bzw.
  „Spine läuft nicht – starte es über seine Verknüpfung“ (en entsprechend).
- `base.html`: Menüpunkt „Spine“ nach „Log“, nur wenn `spine_config(live.current.config)` gesetzt ist (Kontext aus
  `render`), `target="_blank" rel="noreferrer"` wie Spines Thalamus-Link, mit Icon (nur Linien, wie die anderen) und
  `title` im eingeklappten Zustand.

- [ ] **Step 1: Failing tests schreiben** (`test_spine.py`; ein Fake-Programm als ausführbares Skript in `tmp_path`,
  `find_spine_app` gepatcht)
  - `test_nav_shows_spine_only_with_spine_include`: Config mit `include = ["…/spine.toml"]` → Menü hat
    `href="/spine"` mit `target="_blank"`; ohne → kein Link.
  - `test_spine_redirects_to_running_app`: Fake druckt `http://127.0.0.1:47117/start?key=k` → 303 mit dieser
    `location`; das Fake bekam `--url --config <pfad der spine.toml>`.
  - `test_spine_not_running_page`: Fake mit Exit 1 → 200, Satz „läuft nicht“ (de) / „not running“ (en).
  - `test_spine_not_installed_page`: kein Programm → 200, „nicht installiert“.
  - `test_spine_refuses_foreign_url`: Fake druckt `https://example.org/` → Seite „läuft nicht“, kein Redirect.
  - `test_spine_without_include_404`.
- [ ] **Step 2: Laufen lassen, Fehlschlag sehen** — Run: `rtk proxy uv run pytest -q tests/interfaces/web/test_spine.py` — Expected: FAIL
- [ ] **Step 3: Umsetzen**
- [ ] **Step 4: Tests grün** — Run: `rtk proxy uv run pytest -q` — Expected: PASS
- [ ] **Step 5: Commit** `feat: the sidebar links to Spine through spine-app --url`

---

## Entscheidungen dieses Plans

1. **„Nicht erreichbar“ ist ein roter Chip** (`.chip.red`), kein gelber: Spine kennt nur grau, rot und blau; ein
   neuer Farbton bräuchte eigene Kontrastprüfung. Die Spec sagt „gelb“ — bewusste Abweichung zugunsten von Spines
   Palette.
2. **Der Schalter lebt als Modul-Global in `core/privacy.py`**, gesetzt bei jedem Wechsel des Stands. Die
   Log-Stellen der Quellen haben keinen Zugriff auf den Stand; ein Global ist die kleinste Lösung. Tests setzen ihn
   per autouse-Fixture zurück.
3. **Token-Dateien von `[semantic]`**: `secrets/semantic-embed_token` und `secrets/semantic-rerank_token`
   (Muster `<table>-<name>-token`, `name` leer, Präfix vorn am `token`).
4. **`/log/rows` antwortet ohne Schalter 404**: Es gibt ohne Schalter keine Aufrufliste, die man nachladen könnte.
5. **„Prüfen“ ist Task 9, die Doku Task 10**: Der Nutzer wollte die Prüfung als zehnte Aufgabe; sie steht vor der
   Doku, damit die Doku zuletzt alles beschreibt.
6. **Eine Durchsicht als Test** (`test_no_log_call_passes_foreign_text_raw`) hält neue Log-Stellen ehrlich; erlaubte
   Ausnahmen stehen begründet im Test.
7. **Ruling A — Tests mit Schalter und Live**: Sie setzen `[server] log_queries = true` in der Config (Live.start setzt
   das Global aus der Config); ein bloßes `set_log_queries(True)` nur in Tests ohne Live.
8. **Ruling B — Pfad von `thalamus.log`**: `LOG_NAME` liegt in `app/instance.py`, damit Launcher und Seite Log ihn
   ohne Importzyklus teilen.
9. **Ruling C — Anker der Einstellungskarten**: `settings-semantic`, `settings-search_all`, `settings-server`; nach dem
   Speichern leitet `/settings/<section>` auf `/sources?saved=1#settings-<section>` um.
10. **Ruling D — `message` im Call-Log nur mit Schalter**: Ohne `log_queries` steht nur die Fehlerklasse (`error`) da,
    weil der Text eines `SourceError` Argumente zitieren kann (Seitenpfade); weicht von Spec §3.2 („message immer“) ab.
11. **Ruling E — Rechte-Warnungen bleiben ungekürzt**: Warnungen, die Nutzer oder Clients aus der Config nennen,
    beschreiben die Konfiguration, nicht die Nutzung; sie gehen auch ohne Schalter ins App-Log.
12. **Ruling F — unlesbares Contract-Lock**: Ein `ConfigError` aus `check()` zeigt ebenfalls „nicht erreichbar seit …“
    mit dem Detail `ConfigError`; das Prüf-Panel erklärt es.
13. **Ruling G — kein „geändert“-Chip an den Kernfeldern des Override-Formulars**: Eigener Wert im Feld gegenüber
    geerbtem grauem Platzhalter zeigt den Unterschied schon; „Erweitert“ behält seinen Chip.
14. **Ruling H — Reihenfolge 9 → 11 → 10**: Die Doku kommt zuletzt und beschreibt auch den Menüpunkt „Spine“.
15. **Ruling I — die Ausgabe des Prüf-Panels bleibt offen**: Der 1-s-Poll klappt die Ausgabe nicht mehr zu (wie in
    Spines `app.js`), damit man sie während der Prüfung lesen kann.
16. **Ruling J — App-Log-Zeilen auf `/log`**: Zeilen, die mit Schalter (oder vor dem Update) geschrieben wurden,
    bleiben bis zu 24 h mit ihrem Text sichtbar (bekannte Grenze aus §3.2); der Hilfesatz der Seite sagt das jetzt.
    Alle App-Log-Texte auszublenden hätte „was ist schiefgegangen“ entwertet.
17. **Ruling K — eine Hilfezeile unter jedem Feld**: Aus der Spec (§3.1), im Plan vergessen, im Gesamt-Review
    gefunden und in der Fix-Welle gebaut (Verbindungs-, Quellen- und Override-Formular), weil genau das die Kritik des
    Nutzers war („weniger Erklärungen“).
18. **Ruling L — CLI-Befehle ohne Live zeigen fremde Texte**: `thalamus smoke`, `upstream`, `validate` schicken nur
    feste Probetexte; sie schalten fremde Texte für ihre eigene Ausgabe an, damit niemand für eine Diagnose
    `log_queries` am laufenden Server einschalten muss. `serve` und `app` setzen den Schalter nur aus der Config.

## Ausführung

Subagent-getrieben (alle Opus), Review nach jeder Aufgabe, Gesamt-Review und eine Fix-Welle (20 Punkte, Re-Review
ohne offene Befunde). Suite am Ende: 1451 passed, keine Warnungen. Sichtprüfung im Browser-Pane auf einer
Wegwerf-Instanz mit der `spine.toml` des Nutzers (Port 8798): `/sources` mit Chips und Prüf-Panel („recall ok (74
results)“ für `test_install`), `/log` mit Kacheln, Override-Formular mit Hilfezeilen und „set through the
connection“.

## Folgepunkte (nicht in diesem Plan)

- `spine-app --url` liegt im Repo `knowledge-pipeline` auf Branch `claude/spine-app-url-c00e00` (c91e648), nicht
  gemerged; der Menüpunkt „Spine“ braucht eine Spine-Version damit.
- Vorschlag aus der Netzwerk-Session: Hinweis unter „nicht erreichbar seit …“ auf macOS bei LAN-Adresse und
  Verbindungsfehler („Lokales Netzwerk“ für `python3.14` erlauben; tritt nach jedem uv-Python-Upgrade wieder auf).
- Kleinere Reste aus den Reviews (z. B. `test_serve_leaves_the_switch_to_the_config` kann den Fehler, den sein Name
  nennt, nicht fangen; zweite ungebremste Poll-Schleife in `tests/interfaces/test_server.py` ~422; Spines
  `pressOnRunOut` nicht übernommen; ein Check läuft beim Beenden weiter).

- Drift-Warnung `test_install`: Thalamus (von Spine gestartet, uv-Python `cpython-3.14.10`) erreicht
  `192.0.2.10:30007` nicht, die Shell schon. Vermutung: macOS-Recht „Lokales Netzwerk“ fehlt für dieses Python
  (in der Freigabeliste steht ein anderes Python). **Geklärt (2026-11-26, eigene Session):** Ursache war das
  macOS-Recht „Lokales Netzwerk“ für das uv-Python 3.14.10 (ohne App-Bundle, per Pfad erfasst); seit die Regel um
  08:02 gespeichert ist, keine Fehlschläge mehr. Kein Code geändert.

## Abnahme

2026-11-26, Wegwerf-Instanz im Scratchpad (`plan19-accept/thalamus.toml`, Port 8799), gestartet mit
`thalamus app --config … --no-browser`, Cookie über die Start-URL (`key=…`), geprüft per curl/HTTP; am Ende
`thalamus app --config … --quit` (Exit 0). Quellen: `local_wiki` (Wiki über `file://`, erreichbar),
`gone_memory` (Hindsight auf `127.0.0.1:1`, unerreichbar), `echo_books` (LightRAG gegen einen kleinen Echo-Server,
der auf alles HTTP 500 mit dem Anfragetext antwortet), `[semantic]` auf `127.0.0.1:1`. Die laufenden Instanzen des
Nutzers (8700, 47117) blieben unberührt.

- **`/sources`**: drei Zeilen mit Chips (`ready`, zweimal `not reachable since 14:04`, Trust, `no token`), Hilfe und
  „More“ unter jeder Karte, Karten `[semantic]` (Check, Change), `[search_all]` (`not set up`, Set up), `[server]`
  (`log_queries off`). Alle 18 Links der Seite antworten 200. Das Quellenformular bietet „Local token“, „From an
  environment variable (server)“ und „None“ mit je einem Hilfetext.
- **„Check“**: `local_wiki` → „passed with warnings“, Panel mit `WARN local_wiki … search ok (1 hits)` und der
  ungekürzten Zeile `tei embed failed: ExceptionGroup: ExceptionGroup('unhandled errors …', [ConnectError(…)])`;
  `gone_memory` → „failed“, `FAIL gone_memory … RuntimeError: Client failed to connect: All connection attempts
  failed`; `[semantic]` → „failed“, je eine Zeile für embeddings und reranker. In `logs/thalamus.log` stehen die
  Zeilen der Prüfungen ungekürzt, dieselbe Zeile außerhalb einer Prüfung mit `(hidden: [server] log_queries is off)`.
- **`/settings/semantic`**: Hilfe mit beiden API-Formaten (Embeddings: OpenAI-kompatibel, Rerank: Cohere/Jina),
  Feldhilfen mit Defaults. `adv.query_timeout=soon` → HTTP 400, „Some values are invalid; see the marked fields.“,
  am Feld `aria-invalid="true"` und „expected a duration such as 250ms, 30s, 5m or 1h“; die Datei blieb unverändert.
- **Tool-Aufruf ohne Schalter**: Token über die Seite Access (`/access/new`, Art „other“), dann per MCP
  `local_wiki_search` (ok) und `echo_books_search` (Fehler; der Echo-Server spiegelt die Frage in seinem 500-Text)
  mit `query = "zebra4711 …"`. `grep zebra4711` findet nichts in `data/logs/calls.jsonl` und `logs/thalamus.log`
  (auch nichts sonst unter `data/` und `logs/`). Die Zeilen in `calls.jsonl`: `ts`, `tool`, `source`, `outcome`,
  `items`, `warnings`, `stale`, `ms` bzw. `error: "SourceError"` ohne `message`; im App-Log `lightrag search answered
  HTTP 500: (hidden: [server] log_queries is off)`.
- **`/log` ohne Schalter**: Kacheln (Sources 3: „1 ready · 2 unreachable“, „loaded 2026-11-26 14:04“; Problems 13:
  „1 error · 12 warnings“; Calls today 2, „yesterday: 0“), Probleme gebündelt („2× since 14:04“), Menge nach Tag,
  Tool und Quelle. Kein Banner, keine Aufrufliste, `/log/rows` → 404.
- **`/log` mit Schalter**: `log_queries = true` in die Datei geschrieben, nach 4 s neu geladen, derselbe Prozess:
  Banner „Queries are logged ([server] log_queries).“ und die Karte „Calls“ mit Filtern, `/log/rows` → 200. Ein
  Aufruf mit Schalter schreibt `user`, `token`, `args` und beim Fehler `message`. Schalter wieder aus: Banner und
  Liste weg, `/log/rows` → 404, Nutzer- und Token-Name nicht mehr auf der Seite.
- **Befund**: Die Liste „Problems (24 h)“ zeigt das App-Log, wie es geschrieben wurde (`log_view.problems`: „the app
  log's texts stay“). Eine App-Log-Zeile aus der Zeit mit Schalter (hier die gespiegelte Frage im 500-Text von
  `echo_books`) steht nach dem Ausschalten noch bis zu 24 h auf der Seite. Im README unter „App log“ beschrieben;
  ob die Seite solche Zeilen ohne Schalter ausblenden soll, entscheidet der Controller.
- **Sichtprüfung**: im Anschluss vom Controller gemacht (siehe „Ausführung“); der Befund oben ist Ruling J.

