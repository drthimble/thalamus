# Thalamus Plan 21: Seite Übersicht — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Thalamus bekommt eine Seite Übersicht (`/overview`) als Startseite: Kacheln (vom Log umgezogen, plus
Zugang), Karte Endpunkt, Karte Begleit-Apps mit Spine (Öffnen, Starten, kein Stoppen).

**Architecture:** Neues Modul `src/thalamus/interfaces/web/overview.py` mit den Routen der Seite, wiederverwendet
`log.read_logs`/`log.tiles`. Starten von Spine kommt in `spine.py` (Gegenstück zu Spines `spine_app/thalamus.py`);
der laufende Start liegt als asyncio-Task auf `WebState`. Die Zeile Spine lädt per htmx getrennt nach.

**Tech Stack:** Python 3, Starlette, Jinja2, htmx, pytest (async), httpx2 ASGITransport.

**Spec:** `docs/superpowers/specs/2026-11-28-uebersicht-design.md`

## Global Constraints

- Repos/Worktrees: Thalamus `…/knowledge-proxy/.claude/worktrees/thalamus-overview-page-5ab368` (Branch von
  `v2/develop`), Spine `…/knowledge-pipeline/.claude/worktrees/thalamus-overview-page-d2c606` (von `develop`),
  Dr.Thimble `…/drthimble/.claude/worktrees/thalamus-overview-page-fd7a84` (von `main`).
- **Kein Stoppen von Spine aus Thalamus**; kein Aufruf von `spine-app --quit` irgendwo in Thalamus.
- Startaufruf genau: `spine-app --config <spine.toml> --no-browser`, abgelöst; Ausgabe angehängt an
  `<instance>/logs/spine.log`; warten bis `--url` antwortet, höchstens 20 s, Abfrage alle 0,25 s.
- Fehlschlag zeigt die letzten 20 Zeilen, die der Start an `spine.log` angehängt hat; leer → „keine Ausgabe, siehe
  logs/spine.log“.
- Jede Zahl an einer Stelle: Die drei Kacheln stehen nach Plan 21 nur noch auf `/overview`, nicht mehr auf `/log`.
- Alle Texte en **und** de in `src/thalamus/interfaces/web/i18n/{en,de}.toml`; `render.STRICT` lässt fehlende Texte
  in Tests scheitern.
- Keine Versionsnummern ändern (Thalamus, Spine, Dr.Thimble).
- Kein Code in Spine; nur `docs/app.md`.
- Commit-Nachrichten enden mit `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Spine antwortet nach dem Start nicht** (hängt, falsche Version ohne `--url`): nach 20 s Zeile „Start
   gescheitert“ mit Logende und wieder **Starten** — Test in Task 3.
2. **Zweimal Starten** (Doppelklick, zwei Tabs): solange ein Start läuft, startet ein zweiter POST keinen zweiten
   Prozess — Test in Task 3.
3. **`include` der spine.toml entfernt**, während die Seite offen ist: `GET /overview/companions` und
   `POST /overview/spine/start` antworten 404, die Karte fehlt beim nächsten Laden — Test in Task 3.
4. **Neue Instanz ohne Quellen und mit leeren/unlesbaren Logs:** Übersicht rendert mit 0 und dem Hinweis auf das
   unlesbare Log, kein 500 — Test in Task 1.
5. **POST Starten ohne Origin** (fremde Seite): der Guard weist ihn ab, kein Prozess — Test in Task 3.

---

### Task 1: Seite Übersicht mit Kacheln; Log ohne Kacheln; Startseite

**Files:**
- Create: `src/thalamus/interfaces/web/overview.py`
- Create: `src/thalamus/interfaces/web/templates/overview.html`
- Modify: `src/thalamus/interfaces/web/__init__.py` (Routen von `overview` einhängen, Docstring)
- Modify: `src/thalamus/interfaces/web/session.py:18` (`HOME = "/overview"`)
- Modify: `src/thalamus/interfaces/web/templates/base.html` (Navigationseintrag vor Quellen)
- Modify: `src/thalamus/interfaces/web/log.py` (`page` ohne `tiles` und `warnings`), `templates/log.html` (Kacheln
  und Warnungen raus, Hilfe umformuliert, Kommentar oben angepasst)
- Modify: `src/thalamus/interfaces/web/i18n/en.toml`, `de.toml` (`[base.nav] overview`, `[overview]`, `[overview.tiles…]`
  aus `[log.tiles…]` umziehen, `log.help` neu)
- Test: `tests/interfaces/web/test_overview_page.py` (neu), `tests/interfaces/web/test_log_page.py`,
  `tests/interfaces/web/test_session.py`

**Interfaces:**
- Consumes: `log.read_logs(call_log, app_log, now, messages) -> Logs`, `log.tiles(statuses, switched_at, logs) -> Tiles`,
  `source_status`, `rights_warnings`, `state.db.users()/groups()/tokens()`.
- Produces: `overview.routes` mit `Route("/overview", page)`; Template-Kontext `tiles: Tiles`, `access: Access`,
  `warnings: list[str]`, `calls_unreadable: bool`, `app_unreadable: bool`, `nav="overview"`.
  `@dataclass(frozen=True) class Access: users: int; groups: int; tokens: int` in `overview.py`.

- [ ] **Step 1: Tests schreiben** in `test_overview_page.py` (Fixtures `make_web`, `login` aus conftest; `Unreachable`
  und `ENTRIES`/`_open` wie in `test_log_page.py`, dort gemeinsam Nutzbares nach `tests/fakes.py` ziehen, falls nötig):
  - `test_home_leads_to_overview`: `GET /` → 303, `location == "/overview"`; `/start?key=…` → 303 auf `/overview`.
  - `test_tiles_moved_from_log`: dieselben Asserts wie heute `test_tiles_show_health_problems_calls`, aber auf
    `/overview` (`'data-count="unreachable">1 unreachable<'`, `'data-count="errors">2 errors<'`,
    `'data-count="today">2<'`, de: `1 nicht erreichbar`, `2 Fehler`); auf `/log` steht kein `data-tile=` mehr.
  - `test_access_tile_counts_users_groups_tokens`: nach `state.db.add_token("me", "laptop", …)` und einer gespeicherten
    Gruppe zeigt die Kachel `data-tile="access"` die Zahlen aus `len(db.users())`, `len(db.groups())`,
    `len(db.tokens())`, mit `href="/users"`, `href="/users/groups"`, `href="/access"`.
  - `test_stand_warnings_on_overview_not_log`: wie `test_stand_warnings_shown`, Warnungen auf `/overview`, nicht auf
    `/log`.
  - `test_empty_instance_renders`: TOML ohne `[sources.*]`, keine Logs → 200, `data-count="sources">0<`.
  - `test_unreadable_logs_note_on_overview`: wie `test_unreadable_logs_show_a_note`, auf `/overview` (beide Hinweise).
  - `test_nav_marks_overview`: `/overview` enthält `class="on" aria-current="page" href="/overview"`; der Eintrag
    steht vor `href="/sources"`.
  - In `test_log_page.py`: `test_tiles_show_health_problems_calls` und `test_stand_warnings_shown` entfernen (umgezogen);
    `test_problems_from_app_log` prüft `3 warnings` nicht mehr per Kachel, sondern nur die Problemzeile.
- [ ] **Step 2:** `uv run pytest tests/interfaces/web/test_overview_page.py tests/interfaces/web/test_log_page.py -q` →
  neue Tests FAIL (404 auf `/overview`).
- [ ] **Step 3: `overview.page(request) -> Response`** in `overview.py`: liest wie `log.page` Logs in
  `asyncio.to_thread` und Status per `asyncio.gather`; `Access` aus der DB (in `asyncio.to_thread`, die DB ist
  SQLite). Template `overview.html`: `page_head` mit Titel und Datum (wie Spine: `crumbs=[(day|long_date, none)]`;
  Thalamus hat den Filter `long_date` noch nicht: in `render.py` neben `local_time` anlegen, Ausgabe wie Spines,
  z. B. en „Friday, 28 November 2026“, de „Freitag, 28. November 2026“, mit Test in `test_render.py`), Warnungen, Hinweise auf unlesbare Logs, die vier Kacheln
  (Markup der drei aus `log.html` unverändert mit `data-tile`/`data-count`; Werte als `<a class="v" href=…>` wie in
  Spines `overview.html`: Quellen → `/sources`, Probleme → `/log#problems`, Aufrufe → `/log#amount`). Die Karten
  Endpunkt und Begleit-Apps kommen in Task 2 und 3. Nav-Icon: das Vier-Kästchen-SVG aus Spines `base.html:55`.
- [ ] **Step 4:** Tests aus Step 2 plus `uv run pytest tests/interfaces/web -q` → PASS.
- [ ] **Step 5: Commit** `feat(app): Seite Übersicht als Start, Kacheln ziehen vom Log um`

### Task 2: Karte Endpunkt

**Files:**
- Modify: `src/thalamus/interfaces/web/sources_render.py` (Vergleich in `needs_restart` herausziehen)
- Modify: `src/thalamus/interfaces/web/overview.py`, `templates/overview.html`, i18n en/de
- Test: `tests/interfaces/web/test_overview_page.py`

**Interfaces:**
- Produces: `sources_render.needs_restart(state: WebState, server: ServerConfig) -> bool` (genau der heutige Ausdruck
  aus `sources_render.py:66`; `sources_render` nutzt ihn selbst). Kontext `endpoint: Endpoint` mit
  `@dataclass(frozen=True) class Endpoint: url: str; everywhere: bool; restart: bool; queries: bool`.

- [ ] **Step 1: Tests:**
  - `test_endpoint_local`: Standard-TOML → Karte `data-card="endpoint"` enthält `http://127.0.0.1:8700/mcp`, Text
    „only this computer“ (de „nur dieser Rechner“), Kopierknopf, Link `href="/access"`; kein `log_queries`-Hinweis.
  - `test_endpoint_public_host`: `[server] public_host = "myhost.local"` → `http://myhost.local:8700/mcp`.
  - `test_endpoint_everywhere_and_restart`: `[server] host = "0.0.0.0"` in der Datei, App läuft auf 127.0.0.1 →
    „reachable on the network“ und der Chip „restart needed“ (de „Neustart nötig“, vorhandener Text
    `sources.server.restart`).
  - `test_endpoint_queries_note`: `log_queries = true` → Hinweis wie auf `/log` (`log.queries_on_html`) in der Karte.
- [ ] **Step 2:** Tests laufen → FAIL.
- [ ] **Step 3:** `needs_restart` herausziehen; in `overview.page` `Endpoint` bilden: `url` wie `snippets` es baut
  (`f"http://{server.public_host or '127.0.0.1'}:{state.port}/mcp"`), `everywhere = state.address != "127.0.0.1"`
  (wie `tokens.py:161`). Karte im Template mit den Macros `card` und `copy_button` aus `_ui.html`.
- [ ] **Step 4:** `uv run pytest tests/interfaces/web -q` → PASS.
- [ ] **Step 5: Commit** `feat(app): Übersicht zeigt den Endpunkt`

### Task 3: Karte Begleit-Apps (Spine öffnen und starten)

**Files:**
- Modify: `src/thalamus/interfaces/web/spine.py` (Start), `state.py` (Feld für den laufenden Start),
  `overview.py` (zwei Routen), `templates/overview.html`, Create `templates/_companions.html`, i18n en/de
- Test: `tests/interfaces/web/test_spine.py` (Start-Funktion), `tests/interfaces/web/test_overview_page.py` (Karte)

**Interfaces:**
- Consumes: `spine.spine_config`, `spine.find_spine_app`, `spine.running_url`; Route `GET /spine` (Öffnen).
- Produces in `spine.py`:
  - `START_TIMEOUT = 20.0`, `POLL = 0.25`, `TAIL_LINES = 20`, `LOG_NAME = "spine.log"`.
  - `start(exe: Path, config: Path, log_path: Path, timeout: float = START_TIMEOUT) -> str | None` — blockiert:
    hängt an `log_path` an, startet abgelöst `[exe, "--config", str(config), "--no-browser"]`, fragt `running_url` alle
    `POLL` s bis `timeout`; `None` wenn Spine antwortet, sonst der Fehlertext (Ende des Logs ab dem Offset vor dem Start,
    höchstens `TAIL_LINES` Zeilen; leer → `""`). Abgelöst wie Spines `spine_app/thalamus.py::_spawn_detached`
    (POSIX `start_new_session=True`; Windows `DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP` mit
    `CREATE_BREAKAWAY_FROM_JOB`, bei `OSError` ohne; `stdin=DEVNULL`, stdout/stderr ins Log). Ein `OSError` beim
    Starten ist der Fehlertext (`os_reason`-artig, ohne Pfade von außen).
- Produces in `state.py`: `WebState.spine_start: asyncio.Task[str | None] | None = None` (Default, die Fixture in
  `conftest.py` setzt es nicht).
- Produces in `overview.py`: `Route("/overview/companions", companions)` (GET, Partial `_companions.html`),
  `Route("/overview/spine/start", start_spine, methods=["POST"])` (303 auf `/overview`). Beide 404 ohne `include` einer
  `spine.toml`.
- Zustände der Zeile (`data-state`): `not_installed`, `starting` (Task läuft; Partial trägt
  `hx-get="/overview/companions" hx-trigger="every 1s" hx-swap="outerHTML"`), `running` (Knopf **Open ↗** =
  `<a href="/spine" target="_blank" rel="noreferrer">`), `not_running` (Formular **Start** auf
  `/overview/spine/start`), `failed` (wie `not_running`, dazu der Fehlertext in `<pre>`, oder der Text „no output, see
  logs/spine.log“). Ein fertiger Task bleibt liegen, bis der nächste Start ihn ersetzt; `failed` gilt nur, solange
  `running_url` nichts liefert.
- Die Seite `/overview` rendert die Karte nur mit `include` einer `spine.toml`, mit einem Platzhalter
  `hx-get="/overview/companions" hx-trigger="load" hx-swap="outerHTML"` (die Seite fragt Spine nicht selbst).

- [ ] **Step 1: Tests** (fake `spine-app` wie `fake_spine_app` in `test_spine.py`; für den Start eine Variante, die
  nach dem ersten Aufruf mit `--no-browser` eine Marker-Datei schreibt, und ab dann bei `--url` `START` druckt):
  - `test_start_waits_until_spine_answers`: `spine.start(exe, cfg, log)` → `None`; die Argumente des Starts sind
    `["--config", str(cfg), "--no-browser"]`.
  - `test_start_gives_up_with_log_tail` (Review Focus 1): fake druckt beim Start `boom` und antwortet nie;
    `start(…, timeout=1.0)` → Text enthält `boom`; mit stiller fake → `""`.
  - `test_start_appends_to_spine_log`: zwei Starts → beide Ausgaben in `logs/spine.log`, der zweite Fehlertext nur
    mit der eigenen Ausgabe.
  - `test_companions_card_only_with_spine_include`: ohne include kein `data-card="companions"` auf `/overview`;
    `GET /overview/companions` und `POST /overview/spine/start` → 404 (Review Focus 3).
  - `test_companions_row_states`: `find_spine_app` → None ⇒ `data-state="not_installed"` ohne Knopf; fake mit
    `--url` exit 0 ⇒ `running` mit `href="/spine"` und **kein** Formular/Text „Stop“; exit 1 ⇒ `not_running` mit
    Formular auf `/overview/spine/start`.
  - `test_start_button_starts_once` (Review Focus 2): `spine.start` per monkeypatch durch eine Funktion ersetzen, die
    auf ein `threading.Event` wartet und Aufrufe zählt; zwei POSTs → 303, eine Zählung; `GET /overview/companions` →
    `data-state="starting"` mit `hx-trigger="every 1s"`; Event setzen, Task abwarten.
  - `test_failed_start_shows_reason`: ersetztes `spine.start` liefert `"boom"`, `running_url` → None ⇒
    `data-state="failed"` mit `boom`; liefert `""` ⇒ Text „no output, see logs/spine.log“ (de entsprechend).
  - `test_start_needs_origin` (Review Focus 5): POST ohne `Origin` → 403, `spine.start` nicht aufgerufen.
  - `test_no_quit_anywhere`: `"--quit" not in Path(spine.__file__).read_text()` und nicht in `overview.py`.
- [ ] **Step 2:** `uv run pytest tests/interfaces/web/test_spine.py tests/interfaces/web/test_overview_page.py -q` → FAIL.
- [ ] **Step 3:** `spine.start` implementieren; `WebState.spine_start`; in `overview.start_spine`: Konfiguration und
  Programm prüfen (fehlt das Programm: 303 zurück, die Zeile sagt „nicht installiert“), läuft kein Task, einen anlegen:
  `asyncio.create_task(asyncio.to_thread(spine.start, exe, config, state.instance.logs_dir / spine.LOG_NAME))`.
  `companions` wertet aus: Task nicht fertig ⇒ `starting`; sonst `running_url` in `asyncio.to_thread` ⇒ `running`;
  sonst Task-Ergebnis ein Text ⇒ `failed`, sonst `not_running`. Texte: Name „Spine“, Zweck (en „collects your chats and
  writes the wikis and banks“, de „sammelt deine Chats und schreibt die Wikis und Banken“), die fünf Zustandssätze im
  Ton von Spines Karte („Spine is running.“ / „Spine läuft.“, „Spine is not running or does not answer.“ / „Spine läuft
  nicht oder antwortet nicht.“, „Spine is starting …“ / „Spine startet …“, „Spine is not installed.“ / „Spine ist nicht
  installiert.“, Fehlschlag „Spine did not start:“ / „Spine ist nicht gestartet:“).
- [ ] **Step 4:** `uv run pytest -q` (alles) → PASS.
- [ ] **Step 5: Commit** `feat(app): Begleit-Apps auf der Übersicht – Spine öffnen und starten`

### Task 4: Dokumentation in drei Repos

**Files:**
- Modify (Thalamus): `docs/app.md` (Abschnitt „The pages“: **Overview** zuerst, **Log** ohne Tiles; Starten: „opens
  the browser“ auf der Übersicht; Abschnitt „Spine and Dr.Thimble“: Thalamus startet Spine mit
  `spine-app --config <spine.toml> --no-browser`, Ausgabe in `logs/spine.log`, nie `--quit`), `README.md` (Satz zu
  den Seiten: Übersicht nennen), `src/thalamus/interfaces/web/__init__.py`-Docstring (schon in Task 1).
- Modify (Spine): `docs/app.md:152-156` (Absatz `--url`: Thalamus ruft auch `spine-app --config <spine.toml>
  --no-browser`; ein zweiter Start mit `--no-browser` endet mit 0 und öffnet nichts).
- Modify (Dr.Thimble): `README.md`, Abschnitt „The contract with Spine and Thalamus“: neuer Unterabschnitt
  „Companion apps“ mit der Regel aus Spec §5 (installiert / gehört dazu / läuft / starten / `--quit`), und Spines neuer
  Punkt (der Startaufruf durch Thalamus).
- Test: `tests/test_docs.py` (Thalamus), Spines und Dr.Thimbles Doku-Tests, falls vorhanden.

- [ ] **Step 1:** Texte schreiben, im Stil der Nachbarabsätze (Englisch, Sätze statt Stichpunkte, wo die Datei es so
  hält).
- [ ] **Step 2:** `uv run pytest tests/test_docs.py -q` in Thalamus; in Spine und Dr.Thimble deren Testläufe für
  Doku/Vertrag (`uv run pytest -q -k "doc or contract"`) → PASS.
- [ ] **Step 3: Commit** je Repo: `docs: Übersicht und Start von Spine` (Thalamus),
  `docs(app): Thalamus startet Spine` (Spine), `docs: Vertrag für Begleit-Apps` (Dr.Thimble).
