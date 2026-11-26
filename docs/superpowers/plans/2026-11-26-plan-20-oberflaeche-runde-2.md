# Plan 20: Oberfläche Runde 2 — eine Wiki-Adresse, Spines Muster, Hermes, skalierbare Nutzer — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Eine Wiki-Verbindung hat nur noch `web_url`; die Seiten Quellen, Zugänge und Nutzer & Gruppen arbeiten wie
Spine (Tabs, Hinzufügen/Bearbeiten inline mit Abbrechen); Zugänge kennt Hermes Agent; Nutzer und Gruppen sind
Tabellen mit Filter; `@included` entfällt.

**Architecture:** `core/connections.py` verliert `repo_url` und bekommt `clone_url(web_url)`; `resolve.py` setzt das
interne `repo_url` der Wiki-Quelle daraus. Die Seite Quellen wird ein Renderer mit drei Tabs (`sources_render.py`),
den die GET-Routen (`sources_page.py`) und die Ablehnungen der Formulare (`sources_edit.py`, `settings_edit.py`)
gemeinsam nutzen; offen ist immer höchstens **ein** Formular, gewählt über `?add=`/`?open=` in der Adresse und
serverseitig gerendert (keine doppelten ids, kein JavaScript, Abbrechen ist ein Link). Zugänge und Nutzer & Gruppen
folgen demselben Muster in ihren eigenen Modulen.

**Tech Stack:** Python 3.12+, Starlette, Jinja2, htmx (vendored), pydantic, pytest. Keine neue Abhängigkeit.

**Spec:** `docs/superpowers/specs/2026-11-26-plan-20-oberflaeche-runde-2-design.md` (freigegeben 2026-11-26).
Vorlage für Aussehen: Spine `knowledge-pipeline` `v2/develop` `spine_app/web/templates/settings.html` (`.tabs`),
`_settings_parts.html` (`form_fold`), `_settings_sinks.html` (Hinzufügen unter der Liste), `static/app.css` (nur lesen).

**Branch:** `claude/v2-interface-feedback-aaf809` (aus `origin/v2/develop` `51f08de`, Spec-Commits `0fb5fd3`,
`5a13a12`). Merge nach `v2/develop` und Push nur nach Rückfrage. Spines Teil (§5.5) ist ein eigener Plan im
Spine-Repository, nicht dieser.

## Global Constraints

- KISS, schlanke Module; **keine Rücksicht auf alte Konfigurationen, Klone, Datenbanken** (Nutzer: am Ende wird alles
  neu angelegt): keine Migration, keine Übergangswarnung.
- Klon-Adresse = `web_url + ".git"`, für Forgejo und GitLab, an genau einer Stelle (`clone_url`).
- Formulare ohne JavaScript: GET-Links und -Formulare öffnen, POST speichert; htmx nur als Zugabe.
- Immer höchstens ein offenes Formular pro Seite; jedes hat „Speichern“ (bzw. „Anlegen“/„Erzeugen“) und
  „Abbrechen“ (Link auf den Tab ohne `add`/`open`, Filter `q` bleibt).
- Kein Knopf hervorgehoben, wo mehrere gleichrangig sind (Zugänge).
- Ein Token erscheint genau einmal, in der Antwort auf den POST (`Cache-Control: no-store`), nie in Adresse,
  Cookie oder Sitzung.
- Jeder Text in `i18n/de.toml` und `i18n/en.toml`; `strict_texts` findet fehlende Schlüssel. Verwaiste Schlüssel
  entfernen.
- Doku auf Englisch, Pläne auf Deutsch; Markdown-Prosa bei höchstens 120 Zeichen umbrechen.
- Test-Lauf im Worktree: `rtk proxy uv run pytest -q`; git über `/usr/bin/git`. Commits enden mit
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Eine `spine.toml`, deren `[wikis.*]` noch `repo_url` trägt** (Spine ist noch nicht umgestellt) → die Wiki wird
   trotzdem Quelle, ohne Warnung. Test in Task 1 (`test_included_wiki_with_repo_url_still_a_source`).
2. **Ein abgelehntes Formular auf einem Tab, dessen Adresse `?q=` oder einen Anker trägt** → die Antwort zeigt das
   abgelehnte Formular offen mit Eingaben und Meldung, Status 400, und kein zweites Formular. Tests in Task 3
   (`test_refused_new_source_renders_tab_with_open_form`) und Task 6 (`test_refused_user_keeps_filter`).
3. **`?open=` mit einem Namen, den es nicht gibt** (Eintrag gerade gelöscht, Tippfehler) → der Tab ohne offenes
   Formular, Status 200, kein 404. Tests in Task 3 (`test_open_unknown_entry_shows_tab`) und Task 6
   (`test_open_unknown_user_shows_tab`).
4. **Neuladen der Seite nach dem Erzeugen eines Tokens** → das Token steht nicht mehr da. Test in Task 5
   (`test_token_not_shown_again`).
5. **„Alle Quellen“ angehakt und zusätzlich Einzelquellen** → Speichern behält alles, die Spalte „Lesen“ zeigt
   „alle“. Test in Task 6 (`test_read_column_all`).

---

## Dateien

| Datei | Änderung |
|---|---|
| `src/thalamus/core/connections.py` | `WikiConnection` ohne `repo_url`; `clone_url()` neu |
| `src/thalamus/core/resolve.py` | `repo_url` der Quelle aus `clone_url()` |
| `src/thalamus/core/config.py`, `core/access.py`, `core/stand.py` | `@included` raus (Task 7) |
| `src/thalamus/core/userdb.py` | `Kind` + `"hermes"` |
| `src/thalamus/interfaces/web/sources.py` | nur noch Daten (Zeilen); `page`/`routes` wandern; `ConnectionRow.clone` raus |
| `src/thalamus/interfaces/web/sources_render.py` | **neu**: `OpenForm`, `TABS`, `render_tab()` |
| `src/thalamus/interfaces/web/sources_page.py` | **neu**: GET `/sources`, `/sources/connections`, `/sources/search` |
| `src/thalamus/interfaces/web/sources_edit.py` | GET-Formularseiten raus; Ablehnung → `render_tab`; neue Redirect-Ziele |
| `src/thalamus/interfaces/web/settings_edit.py` | GET-Formularseite raus; Ablehnung → `render_tab` |
| `src/thalamus/interfaces/web/tokens.py`, `snippets.py` | Dropdown, inline, Hermes |
| `src/thalamus/interfaces/web/users.py` | Tabs, Tabellen, Filter, ein offenes Formular, wirksame Rechte |
| `src/thalamus/interfaces/web/__init__.py` | Routen der neuen Module eintragen |
| Templates | `_ui.html` (`tabs`, `kind_adds`, `cancel_link`), `sources.html`, `_source_forms.html`, `tokens.html`, `users.html`, `_forms.html`; **entfallen:** `source_form.html`, `settings_form.html`, `token_new.html` |
| `static/app.css` | `.tabs`, `.adds`, `tr.edit-row`, `.boxes` „alle“ |
| `i18n/de.toml`, `i18n/en.toml` | Texte |
| Doku | `README.md`, `config.example.toml`, `src/thalamus/sources/wiki/README.md`, `tests/fixtures/spine.toml.example` |

---

### Task 1: Eine Wiki-Adresse

**Files:**
- Modify: `src/thalamus/core/connections.py`, `src/thalamus/core/resolve.py:200-215`,
  `src/thalamus/interfaces/web/sources.py` (`ConnectionRow.clone`, `_connection`),
  `src/thalamus/interfaces/web/templates/sources.html` (Titel der Adresse), `i18n/{de,en}.toml`
  (`sources.edit.connection.repo_url*` raus, `web_url`/`web_url_help` neu)
- Modify (Doku/Beispiele): `config.example.toml`, `README.md`, `src/thalamus/sources/wiki/README.md`,
  `tests/fixtures/spine.toml.example` (wie Spines künftiges Beispiel: nur `web_url`), `tests/test_docs.py`
- Modify (Tests, jede `repo_url = …`-Zeile in einer `[wikis.*]`-TOML streichen): `tests/fakes.py`,
  `tests/interfaces/web/conftest.py`, `tests/interfaces/test_live_server.py`, `tests/test_cli.py`,
  `tests/core/test_connections.py`, `tests/core/test_resolve.py`, `tests/core/test_include.py`,
  `tests/core/test_config.py`, `tests/core/test_stand.py`, `tests/interfaces/web/test_*.py` (wo vorhanden).
  `WikiConfig` (`sources/wiki/config.py`) behält `repo_url` (inkl. `file://`), Tests in `tests/sources/wiki/` bleiben.

**Interfaces:**
- Produces: `clone_url(web_url: str) -> str` in `thalamus.core.connections`; `WikiConnection` ohne Feld `repo_url`
  (StrictModel: `repo_url` in der eigenen Datei ist ein unbekannter Schlüssel → Config-Fehler).

- [ ] **Step 1: Failing tests** in `tests/core/test_connections.py`, `tests/core/test_resolve.py`,
  `tests/core/test_include.py`, `tests/test_docs.py`:

```python
def test_clone_url_appends_git():
    assert clone_url("https://git.example.org/me/wiki") == "https://git.example.org/me/wiki.git"
    assert clone_url("https://gitlab.com/team/sub/docs") == "https://gitlab.com/team/sub/docs.git"

def test_wiki_connection_has_no_repo_url():
    assert "repo_url" not in WikiConnection.model_fields
    with pytest.raises(ValidationError):
        WikiConnection(web_url="https://g.x/a/w", forge="forgejo", repo_url="https://g.x/a/w.git")

# test_resolve.py: eine eigene Wiki-Quelle auf [wikis.w] (web_url "https://g.x/a/w")
def test_wiki_source_clones_web_url_dot_git(...):
    assert spec.section["repo_url"] == "https://g.x/a/w.git"

# test_include.py: ein [wikis.team] mit web_url, forge UND repo_url = "git@g.x:a/team.git"
def test_included_wiki_with_repo_url_still_a_source(...):
    assert "team" in included.connections["wikis"] and not included.warnings
```

  `tests/test_docs.py`: in `V1` zwei Einträge ergänzen: `r"\brepo_url\s*=": "web_url (cloned as web_url + .git)"`
  und `r"@included": "@all or chosen sources"` (der zweite wird erst in Task 7 grün: bis dahin mit
  `pytest.mark.xfail(strict=True)` an einem eigenen Test `test_no_included_set_in_docs`, Task 7 entfernt das xfail).

- [ ] **Step 2:** `rtk proxy uv run pytest -q tests/core tests/test_docs.py` → die neuen Tests FAIL.
- [ ] **Step 3: Implement.** `clone_url` neben `forge_urls`; `WikiConnection.repo_url` und `_cloneable` raus,
  `_REPO_URL` raus; in `resolve.py` `"repo_url": clone_url(connection.web_url)`. `ConnectionRow.clone` raus, im
  Template der Titel nur noch die Adresse. Formular: `CONNECTION_FIELDS` folgt dem Modell von selbst; Label
  „Webadresse des Repositorys (https)“, Hilfe nach Spec §5.1 („Die Adresse des Repositorys im Browser, z. B.
  https://git.example.org/ich/wiki; von ihr klont Thalamus und daraus bildet es die Links auf die Seiten.“), en
  entsprechend. Doku: jedes `repo_url` in Beispielen streichen; README-Sätze zu SSH/`repo_url` ersetzen durch „cloned
  over https from `web_url` + `.git`“; wiki-README Z. 13 und 41 anpassen (`remote.origin.url` = `web_url` + `.git`).
- [ ] **Step 4:** Alle `repo_url = …`-Zeilen in `[wikis.*]`-Test-TOMLs streichen (die abgeleitete Adresse ist dort
  dieselbe wie vorher). `rtk proxy uv run pytest -q` → PASS (bis auf das xfail).
- [ ] **Step 5: Commit** `feat: a wiki connection has one address, cloned as web_url + .git`

---

### Task 2: Seite Quellen in Tabs (Anzeige)

**Files:**
- Create: `src/thalamus/interfaces/web/sources_render.py`, `src/thalamus/interfaces/web/sources_page.py`
- Modify: `sources.py` (`page`, `routes` raus), `__init__.py` (Routen), `templates/_ui.html` (`tabs`),
  `templates/sources.html`, `static/app.css` (`.tabs` aus Spine Z. 80–82 kopieren), `i18n`
  (`sources.tabs.connections` „Verbindungen“, `sources.tabs.sources` „Quellen“, `sources.tabs.search` „Suche &
  Server“, `sources.tabs.label`, `sources.tabs.attention` „braucht Aufmerksamkeit“)
- Test: `tests/interfaces/web/test_sources_page.py`

**Interfaces:**
- Produces (in `sources_render.py`):
  - `Tab = Literal["connections", "sources", "search"]`;
    `TABS: dict[Tab, str] = {"connections": "/sources/connections", "sources": "/sources", "search": "/sources/search"}`
    (Reihenfolge = Anzeige).
  - `@dataclass(frozen=True) class OpenForm: at: str; page: dict[str, Any]; form: Form` — `at` ist der Anker und
    der Platz der Meldung: `new-connection`, `connection-<kind>-<name>`, `new-source`, `source-<name>`,
    `settings-<section>`.
  - `async def render_tab(request: Request, tab: Tab, open: OpenForm | None = None, *, status: int = 200) -> Response`
    — rendert `sources.html` mit allem, was `sources.page` heute übergibt, plus `tab`, `tabs=TABS`,
    `attention: set[Tab]` und `open`.
  - `def attention(rows: list[SourceRow]) -> set[Tab]` — `{"sources"}` wenn eine aktive Zeile `status.state` in
    `("error", "unreachable")` hat, sonst leer.
- Produces (in `sources_page.py`): `routes` mit GET `/sources`, `/sources/connections`, `/sources/search`.
  `/sources` leitet mit 303 auf `/sources/connections` um, wenn `connection_rows(stand)` leer ist.
- Produces (`_ui.html`): `{% macro tabs(items, current, attention=()) %}` — `items`: Liste `(key, title, href)`.

- [ ] **Step 1: Failing tests:**

```python
async def test_tabs_in_order_and_current(web, login):  # GET /sources
    # drei Links in der Reihenfolge Verbindungen, Quellen, Suche & Server; der von /sources aria-current
async def test_connections_tab_lists_connections_only(web, login):  # GET /sources/connections
    # data-connection="wikis.w" da, kein data-source=
async def test_search_tab_shows_settings_cards(web, login):  # data-section="semantic"/"search_all"/"server"
async def test_sources_without_any_connection_redirects_to_connections(make_web, login):
    # TOML ohne [wikis.*]/[hindsight.*]/[lightrag.*]: GET /sources → 303 Location /sources/connections
async def test_attention_chip_on_sources_tab(...):  # eine Quelle im Zustand "error": Chip am Tab Quellen
```

  Bestehende Tests der Seite, die eine Karte auf `/sources` erwarten, die jetzt auf einem anderen Tab steht, auf den
  passenden Tab umstellen.
- [ ] **Step 2:** `rtk proxy uv run pytest -q tests/interfaces/web/test_sources_page.py` → FAIL.
- [ ] **Step 3: Implement.** `sources.html`: Kopf, dann `tabs(...)`, dann Meldungen/Warnungen/Hinweise/Prüf-Panel
  wie heute über allen Tabs, dann je nach `tab` die Karte(n). Die Hilfe oben bleibt auf allen Tabs; die Kartenhilfen
  bleiben bei ihren Karten. `here` (Rückweg von „Prüfen“) ist die Adresse des Tabs.
- [ ] **Step 4:** `rtk proxy uv run pytest -q tests/interfaces/web` → PASS.
- [ ] **Step 5: Commit** `feat: the page Sources in tabs, connections first`

---

### Task 3: Verbindungen, Quellen und Überschreibungen inline

**Files:**
- Modify: `sources_edit.py`, `sources_page.py`, `templates/sources.html`, `templates/_source_forms.html`,
  `templates/_ui.html` (`kind_adds`, `cancel_link`), `static/app.css` (`.adds`), `i18n` (`ui.cancel` „Abbrechen“,
  `sources.edit.add` „Hinzufügen“, `sources.edit.edit` „Bearbeiten“, Hinweis „Lege zuerst eine Verbindung an“)
- Delete: `templates/source_form.html`
- Test: `tests/interfaces/web/test_sources_edit.py`, `test_sources_page.py`

**Interfaces:**
- Consumes: `OpenForm`, `render_tab`, `TABS` (Task 2); `connection_page`, `source_page`, `override_page` (bestehend,
  `action`/`delete` bleiben).
- Produces (in `sources_page.py`): `def open_form(stand: Stand, tab: Tab, query: Mapping[str, str]) -> OpenForm | None`
  — `add=<kind>` (Tab Verbindungen: `wikis|hindsight|lightrag`; Tab Quellen: `wiki|hindsight|lightrag`) baut das
  leere Formular dieser Art; `open=<anker>` das des Eintrags (`connection-<kind>-<name>` → `connection_page`,
  `source-<name>` → `source_page`, sonst `override_page`); unbekannte Art oder Name → `None`.
- Changes (in `sources_edit.py`): `_page(...)` ersetzt durch
  `async def _refused(request, tab: Tab, at: str, page: dict, refusal: Refusal, inputs: Mapping[str, str] | None) -> Response`
  → `render_tab(..., OpenForm(at, page, Form(values, refusal)), status=400)` (Eingaben ohne eingefügtes Token wie
  heute `_inputs`). Die GET-Routen `connection_form`, `source_form`, `override_form` entfallen; die POST-Routen
  bleiben unter ihren Pfaden.
- Redirects nach Erfolg: Verbindung `/sources/connections?saved=1#connection-<kind>-<name>`, Verbindung löschen
  `/sources/connections?saved=1`, Quelle/Überschreibung `/sources?saved=1#source-<name>`, Quelle löschen
  `/sources?saved=1`, Zurücksetzen eines Erweitert-Felds `/sources?saved=1&open=source-<name>#advanced`.
- Template: in jeder Zeile ein Link „Bearbeiten“ (`?open=<anker>#<anker>`, für die offene Zeile stattdessen das
  Formular darunter im Stil von Spines `details.edit[open]`); eingebundene Verbindungen ohne Link. Unter der Liste
  `kind_adds(action, choices, label)`: ein GET-Formular `<form method="get" action="<tab-adresse>#new-…">` mit
  `<select name="add">` und dem Knopf „Hinzufügen“; ist `open.at` `new-connection`/`new-source`, steht das Formular
  darunter. Im offenen Formular: Speichern, `cancel_link(href)` (Tab-Adresse + `#<anker>`), „Löschen“ als eigenes
  POST-Formular (wie heute im Kopf der Formularseite). Tab Quellen ohne Verbindung der gewählten Art: statt der
  Felder der Hinweis mit Link `/sources/connections?add=<table>#new-connection`.

- [ ] **Step 1: Failing tests:**

```python
async def test_add_connection_opens_form_inline(web, login):
    # GET /sources/connections?add=hindsight: genau ein <form method="post" action="/sources/connection/hindsight/new">,
    # ein Link "Abbrechen" auf /sources/connections#new-connection
async def test_edit_connection_opens_under_its_row(web, login):  # ?open=connection-wikis-w
async def test_open_unknown_entry_shows_tab(web, login):  # ?open=source-nope → 200, kein method="post"-Formular
async def test_refused_new_source_renders_tab_with_open_form(web, login):
    # POST /sources/source/new mit new=1, kind=wiki, name="" → 400, Tab Quellen, Formular offen mit Meldung
async def test_saved_connection_returns_to_connections_tab(web, login):
    # Location == "/sources/connections?saved=1#connection-hindsight-mini"
async def test_source_without_connection_points_to_connections(make_web, login):
    # nur [wikis.*]: GET /sources?add=lightrag → Link /sources/connections?add=lightrag#new-connection
async def test_old_form_pages_are_gone(web, login):  # GET /sources/source/facts_wiki → 404 oder 405
```

  Bestehende Tests in `test_sources_edit.py`, die GET-Formularseiten oder alte Redirect-Ziele erwarten, auf die neuen
  Adressen umstellen.
- [ ] **Step 2:** Tests laufen → FAIL.
- [ ] **Step 3: Implement** (s. Interfaces). `source_page(…)` ohne Verbindung: `connections == []`, das Template
  zeigt den Hinweis statt der Felder.
- [ ] **Step 4:** `rtk proxy uv run pytest -q tests/interfaces/web` → PASS.
- [ ] **Step 5: Commit** `feat: add and edit connections and sources inline, with cancel`

---

### Task 4: `[semantic]` und `[search_all]` inline im Tab Suche & Server

**Files:**
- Modify: `settings_edit.py`, `sources_page.py` (`open_form` kennt `settings-semantic`/`settings-search_all`),
  `templates/sources.html` (`file_card`: „Einrichten“/„Ändern“ → `?open=settings-<section>#settings-<section>`),
  `templates/_source_forms.html` (Teile des bisherigen `settings_form.html` als Makro `settings_fields`)
- Delete: `templates/settings_form.html`
- Test: `tests/interfaces/web/test_settings_edit.py`

**Interfaces:**
- Consumes: `OpenForm`, `render_tab` (Task 2), `_refused` (Task 3).
- Changes: GET `/settings/{section}` entfällt; POST `/settings/{section}` und `/settings/{section}/delete` bleiben.
  Erfolg → `/sources/search?saved=1#settings-<section>`; Ablehnung → Tab `search`, `at="settings-<section>"`, 400.
  „Entfernen“ und (bei gesetztem `[semantic]`) „Prüfen“ stehen im offenen Formular.

- [ ] **Step 1: Failing tests:** `test_semantic_form_opens_inline` (GET `/sources/search?open=settings-semantic`:
  `action="/settings/semantic"`), `test_settings_saved_returns_to_search_tab` (Location
  `/sources/search?saved=1#settings-semantic`), `test_refused_settings_render_search_tab` (400, Formular offen).
  Bestehende Tests auf die neuen Adressen umstellen.
- [ ] **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** `rtk proxy uv run pytest -q tests/interfaces/web` → PASS.
- [ ] **Step 5: Commit** `feat: [semantic] and [search_all] edited inline`

---

### Task 5: Zugänge — Dropdown, inline, Hermes Agent

**Files:**
- Modify: `snippets.py`, `tokens.py`, `core/userdb.py` (`Kind`), `templates/tokens.html`, `i18n`
- Delete: `templates/token_new.html`
- Test: `tests/interfaces/web/test_tokens_page.py`, `tests/interfaces/web/test_snippets.py`, `tests/core/test_userdb.py`

**Interfaces:**
- Produces: `Kind = Literal["claude_code", "claude_desktop", "hermes", "other"]`;
  `KINDS = ("claude_code", "claude_desktop", "hermes", "other")`; `DEFAULT_WAIT["hermes"] = None`;
  `def hermes_env_name(server: str) -> str` = `"MCP_" + re.sub(r"[^A-Za-z0-9]", "_", server).upper() + "_API_KEY"`.
- `snippets("hermes", name=…, port=…, token=…)` → zwei Snippets:
  1. `Snippet("tokens.snippet.hermes_config", <block>, ("tokens.notes.hermes_config", "tokens.notes.hermes_reload", "tokens.notes.hermes_container"))`
     mit genau diesem Block (`<name>` als YAML-Schlüssel, in `"…"` per `json.dumps`, wenn er nicht
     `[A-Za-z0-9_-]+` ist):

     ```yaml
     mcp_servers:
       <name>:
         url: http://127.0.0.1:<port>/mcp
         headers:
           Authorization: Bearer ${<ENV>}
         timeout: 300
         connect_timeout: 30
         enabled: true
     ```
  2. `Snippet("tokens.snippet.hermes_env", f"{env}={token}", ("tokens.notes.hermes_env",))`.
- Notizen (de): `hermes_config` „In ~/.hermes/config.yaml einfügen (unter mcp_servers, falls es das schon gibt).“;
  `hermes_reload` „In einer laufenden Hermes-Sitzung lädt /reload-mcp die Server neu.“; `hermes_container` „Läuft
  Hermes in einem Container, steht statt 127.0.0.1 die Adresse, unter der der Container Thalamus erreicht.“;
  `hermes_env` „In ~/.hermes/.env einfügen: Hermes setzt das Token von dort in den Header ein.“ en entsprechend.
- Seite: GET `/access` (`?add=<kind>` öffnet das Formular über der Liste, Anker `#new-token`); GET `/access/new`
  entfällt; POST `/access/new` rendert `tokens.html` direkt: Erfolg mit `created` oben (Header `NO_STORE`) und der
  Liste darunter, Ablehnung mit offenem Formular (400). Über der Liste `kind_adds` (Task 3) mit den vier Arten und dem
  Knopf „Erstellen“; alle Knöpfe `btn plain`. `tokens.connect.*`/`tokens.kind.*` + `hermes` = „Hermes Agent“.

- [ ] **Step 1: Failing tests:**

```python
def test_hermes_snippet_block_and_env():
    config, env = snippets("hermes", name="thalamus", port=8700, token="tok")
    assert config.text == ("mcp_servers:\n  thalamus:\n    url: http://127.0.0.1:8700/mcp\n    headers:\n"
                           "      Authorization: Bearer ${MCP_THALAMUS_API_KEY}\n    timeout: 300\n"
                           "    connect_timeout: 30\n    enabled: true")
    assert env.text == "MCP_THALAMUS_API_KEY=tok" and "tok" not in config.text
def test_hermes_env_name():
    assert hermes_env_name("knowledge-proxy") == "MCP_KNOWLEDGE_PROXY_API_KEY"
async def test_page_offers_four_kinds_in_one_select(web, login):
    # <select name="add"> mit claude_code, claude_desktop, hermes, other; kein "btn primary" auf der Seite
async def test_add_opens_form_inline(web, login):  # GET /access?add=hermes: action="/access/new", Abbrechen-Link
async def test_created_token_on_top_once(web, login):  # POST → 200, no-store, Token + Liste
async def test_token_not_shown_again(web, login):  # danach GET /access: Token-Text nicht im HTML
async def test_refused_token_form_renders_page(web, login):  # name="" → 400, Formular offen
```

  `tests/core/test_userdb.py`: `add_token(..., "hermes", None)` geht. Bestehende Tests mit `/access/new?kind=` und
  „drei Clients“ umstellen.
- [ ] **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** `rtk proxy uv run pytest -q tests` → PASS.
- [ ] **Step 5: Commit** `feat: Access with one kind select, inline form and Hermes Agent`

---

### Task 6: Nutzer & Gruppen — Tabs, Tabellen, Filter, ein offenes Formular

**Files:**
- Modify: `users.py`, `templates/users.html`, `templates/_forms.html` (`rights_fields`: Reihenfolge, Klasse für
  „alle“), `static/app.css` (`tr.edit-row`, `.boxes:has(input[value="@all"]:checked)`), `i18n`
- Test: `tests/interfaces/web/test_users_page.py`

**Interfaces:**
- Routen: GET `/users` (Tab Nutzer), GET `/users/groups` (Tab Gruppen); POST- und Lösch-Routen bleiben.
  Erfolg: `/users?saved=1#user-<name>` bzw. `/users/groups?saved=1#group-<name>`; Löschen: der Tab mit
  `?deleted=1`. Ablehnung: der Tab des Eintrags, `draft.at` offen, `q` aus dem Referer-freien Formularfeld `q`
  (hidden im Formular mitgeschickt), 400.
- Produces:
  - `@dataclass(frozen=True) class UserRow: name: str; email: str; groups: tuple[str, ...]; reads: ReadSummary; admin: bool; tokens: int`
  - `@dataclass(frozen=True) class GroupRow: name: str; members: tuple[str, ...]; reads: ReadSummary; writes: int`
  - `@dataclass(frozen=True) class ReadSummary: all: bool; names: tuple[str, ...]; unknown: bool` — aus
    `resolve_rights(bundles, info)`: `all` wenn `info` nicht leer und `grant.read == set(info)`; `names` sortiert;
    `unknown = bool(grant.unknown)`. Nutzer: Bündel = eigene Rechte + die seiner existierenden Gruppen; Gruppe: ihr
    Bündel.
  - `def user_rows(db: UserDb, info: Mapping[str, SourceInfo], q: str = "") -> list[UserRow]` — `q` filtert
    (ohne Groß/klein) nach Teiltext in Name, E-Mail oder einem Gruppennamen.
  - `def group_rows(db: UserDb, info: Mapping[str, SourceInfo]) -> list[GroupRow]`
  - `def open_card(db, info, open: str, draft: Inputs | None) -> Card | None` — die eine offene Karte
    (`user-<name>`, `group-<name>`, `new-user`, `new-group`); unbekannt → `None`. `UsersPage`/`cards` entfallen.
- Template: Tabelle Nutzer (Name, E-Mail, Gruppen, Lesen, Admin, Tokens, Aktion „Bearbeiten“ = Link
  `?open=user-<name>&q=<q>#user-<name>`); die offene Zeile hat darunter `<tr class="edit-row"><td colspan="7">` mit
  dem Formular. Über der Tabelle: Filter (GET `q`, Knopf „Filtern“; htmx `hx-get` mit `hx-trigger="keyup changed delay:300ms"`
  auf `#users-table` als Zugabe) und Link „Hinzufügen“ (`?open=new-user#new-user`), das neue Formular über der
  Tabelle. Spalte Lesen: „alle“ oder die Zahl mit den Namen im `title`, Chip „unbekannt“ bei `unknown`. Tab Gruppen
  entsprechend (Name, Mitglieder: Zahl mit Namen im `title`, Lesen, Schreiben: Zahl), ohne Filter.
- Formular Nutzer: Name (nur neu), E-Mail ohne `grow`, Admin in einer Reihe; alle Hilfezeilen darunter.

- [ ] **Step 1: Failing tests:**

```python
async def test_users_table_columns(web, login):  # data-user="me" in einer <tr>, Spaltenköpfe, kein <details class="fold">
async def test_filter_by_group(web, login):  # zwei Nutzer, einer in Gruppe "ops": GET /users?q=OPS zeigt nur ihn
async def test_open_unknown_user_shows_tab(web, login):  # ?open=user-nope → 200, kein Formular
async def test_refused_user_keeps_filter(web, login):  # POST mit q=ops, name="" → 400, Formular offen, Filterfeld value="ops"
async def test_read_column_all(web, login):  # read=["@all","facts_wiki"] → Zelle "alle"
async def test_read_column_counts_group_rights(web, login):  # Nutzer ohne eigene Rechte in Gruppe mit facts_wiki → "1"
async def test_groups_tab(web, login):  # GET /users/groups: data-group=…, Mitgliederzahl
async def test_new_user_fields_in_one_row(web, login):  # ?open=new-user: E-Mail-Feld ohne class="field grow"
```

  Bestehende Tests auf Tabellen und neue Adressen umstellen.
- [ ] **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** `rtk proxy uv run pytest -q tests/interfaces/web` → PASS.
- [ ] **Step 5: Commit** `feat: users and groups as filterable tables with one open form`

---

### Task 7: `@included` entfällt, „Alle Quellen“ klar

**Files:**
- Modify: `core/config.py` (`INCLUDED` raus, `GROUPS = frozenset({ALL})`), `core/access.py` (`_names` ohne
  `INCLUDED`, `SourceInfo.included` raus), `core/stand.py:218`, `core/userdb.py` (falls `GROUPS` genutzt),
  `interfaces/web/users.py` (`rights_view` ohne `INCLUDED`), `templates/_forms.html` (Box `@all` mit Text „Alle
  Quellen“, Klasse `all`, Hinweis `.all-hint` „Mit „Alle Quellen“ ändern die einzelnen Haken nichts.“),
  `i18n` (`users.rights.included` raus; `users.rights.all` = „Alle Quellen“; `users.help` nach Spec §5.4),
  `config.example.toml:186-192`, `README.md:229`, `tests/test_docs.py` (xfail aus Task 1 entfernen)
- Test: `tests/core/test_access.py`, `tests/core/test_config.py`, `tests/interfaces/web/test_users_page.py`

- [ ] **Step 1: Failing tests:** `test_included_set_is_gone` (`[clients.x] read = ["@included"]` → ConfigError),
  `test_rights_offer_all_and_sources_only` (keine Box `value="@included"`; Box `@all` zuerst mit „Alle Quellen“),
  `test_no_included_set_in_docs` ohne xfail. Tests, die `@included` oder `SourceInfo(..., included=…)` nutzen,
  anpassen oder streichen.
- [ ] **Step 2:** FAIL. **Step 3:** Implement; CSS: einzelne Labels unter `.boxes:has(input[value="@all"]:checked)`
  mit `opacity:.5`, `.all-hint` nur dann sichtbar.
- [ ] **Step 4:** `rtk proxy uv run pytest -q` → PASS (ganze Suite).
- [ ] **Step 5: Commit** `feat: read rights are all sources or a choice; @included is gone`

---

### Task 8: Abschluss

- [ ] **Step 1:** Verwaiste i18n-Schlüssel (`sources.edit.connection.repo_url*`, `tokens.created.back`, Texte der
  entfallenen Formularseiten) und verwaiste Makros/CSS entfernen; `rtk proxy uv run pytest -q` → PASS.
- [ ] **Step 2:** App starten (`thalamus app --no-browser` in einer Test-Instanz) und die drei Seiten im Browser
  durchklicken: Tabs, Hinzufügen/Abbrechen je Art, Bearbeiten, Ablehnung, Zugänge mit Hermes, Nutzerfilter.
- [ ] **Step 3: Commit** `chore: plan 20 cleanup` (nur wenn Step 1 etwas geändert hat).
