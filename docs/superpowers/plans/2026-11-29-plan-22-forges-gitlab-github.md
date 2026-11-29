# Thalamus Plan 22: Forgejo, GitLab und GitHub gleichwertig — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ein Wiki auf Forgejo, GitLab oder GitHub verhält sich für den Nutzer gleich: lesen, Links auf Seiten,
Anker-Prüfung, `pr_only` (Pull/Merge Request öffnen), `thalamus smoke` und die Verbindungsprüfung der App.

**Architecture:** Alles Forge-Eigene liegt je Forge in einer Datei des neuen Pakets
`src/thalamus/forges/` (`forgejo.py`, `gitlab.py`, `github.py`; oberste Ebene, weil `core/connections.py` es importiert und `sources/wiki/__init__.py` sonst einen Import-Kreis bildet; es importiert nur `core.source` und `core.privacy`); `thalamus/forges/__init__.py` hält das
Protokoll, das Gemeinsame und die eine Registry `FORGES`. Adress-Regeln (`api_url`, Seiten-Präfix), Anker-Regel,
Anzeigename, PR und Rechteprüfung hängen an der Forge-Klasse; `core/connections.py`, `schema/rules.py` und die
Web-Seiten fragen nur noch die Registry.

**Tech Stack:** Python 3.13, pydantic, httpx2 (async), pytest (async, `httpx2.MockTransport`).

**Spec:** Die Entscheidungen unten (Gespräch vom 2026-11-29); Spines Gegenstück:
`spine/docs/superpowers/plans/2026-11-29-v2-github-forge.md`. Gemeinsamer Vertrag: `[wikis.<name>]` mit
`forge = "forgejo" | "gitlab" | "github"`, `wiki-schema.toml` mit `anchors = "forgejo" | "gitlab" | "github"`.

**Testlauf:** `uv run pytest -q` aus dem Worktree-Root; vor Task 1 die Baseline notieren.

## Entscheidungen (die Spec)

1. Alle drei Forges sind für den Nutzer funktional gleich. Was nur eine Forge betrifft, steht in deren Datei.
2. GitHub: github.com (API `https://api.github.com/repos/<owner>/<repo>`) und GitHub Enterprise Server
   (API `<scheme>://<host>/api/v3/repos/<owner>/<repo>`). Adresse wie Forgejo: `http(s)://host/owner/repo`.
3. Anker-Regel `github` als eigene Regel (heute gleich der von gitlab.com: klein, alles außer `\w`, `-` und
   Leerzeichen weg, Leerzeichen zu `-`, keine `-`-Folge zusammengefasst, Dubletten `-1`, `-2`, …).
4. GitLab bekommt in Thalamus `open_pr` (Merge Request) und `check`, wie Forgejo.
5. Die Admin-Warnung bleibt unverändert: sie kommt, sobald der Nutzer des Tokens Admin-Rechte hat — auch auf dem
   eigenen GitHub-Konto. Wer sie nicht will, gibt dem Agenten einen eigenen Account.
6. GitHub wird live gegen `https://github.com/example-user/test` geprüft (Token `~/.config/forge-dev/github-token`).

## Global Constraints

- Das Token nur in einem Request-Header: Forgejo `Authorization: token <t>`, GitLab `PRIVATE-TOKEN: <t>`, GitHub
  `Authorization: Bearer <t>`. Nie in URL, Meldung oder Log; keinem Redirect folgen (`follow_redirects=False`).
- Fehler wie heute bei Forgejo: `open_pr` wirft `SourceError("opening the pull request failed")`, Details nur ins
  Log über `_describe`; `check` wirft nie und liefert `(errors, warnings)`.
- Forgejo-Verhalten bleibt byte-gleich; bestehende Tests bleiben inhaltlich unverändert (nur Imports ziehen um).
- Pre-v1: keine Kompatibilitäts-Shims (kein altes `sources/wiki/forge.py` stehen lassen).
- Commits enden mit `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **GitHub Enterprise vs. github.com:** `https://github.com/o/r` → `https://api.github.com/repos/o/r`,
   `https://ghe.example/o/r` → `https://ghe.example/api/v3/repos/o/r`, `http://github.com:8080/o/r` ist kein
   github.com → Task 3 (`test_github_api_url`).
2. **GitLab-Rolle aus der Obergruppe / kein Mitglied:** `members/all/<id>` 404 ⇒ Fehler „cannot push“, kein
   Ausnahmefehler → Task 2 (`test_gitlab_check_not_a_member`).
3. **Eine Forge-Antwort ohne erwartete Felder** (HTML-Fehlerseite, `permissions` fehlt) ⇒ `check` meldet
   „forge API not usable“ statt zu werfen → Task 2/3 (`test_*_check_unusable_answer`).
4. **Alte `wiki-schema.toml` mit `anchors = "gitlab"`** und neue mit `"github"` werden beide gelesen; ein
   unbekannter Wert ist ein Config-Fehler mit den drei gültigen Werten → Task 1/3 (`test_anchors_values`).
5. **App-Formular mit `forge = "github"`** speichert und prüft wie die anderen → Task 4
   (`test_sources_edit_github`).

---

### Task 1: Paket `forges/` mit Forgejo (reines Umziehen)

**Files:**
- Create: `src/thalamus/forges/__init__.py`, `src/thalamus/forges/forgejo.py`
- Delete: `src/thalamus/sources/wiki/forge.py`
- Modify: `src/thalamus/core/connections.py`, `src/thalamus/sources/wiki/config.py`,
  `src/thalamus/sources/wiki/__init__.py`, `src/thalamus/sources/wiki/write.py`,
  `src/thalamus/sources/wiki/schema/model.py`, `src/thalamus/sources/wiki/schema/rules.py`,
  `src/thalamus/interfaces/web/connection_check.py`, `src/thalamus/interfaces/web/sources.py`,
  `src/thalamus/interfaces/web/sources_edit.py`
- Test: `tests/sources/wiki/test_forge.py` → `tests/forges/test_forgejo.py`,
  neu `tests/forges/test_registry.py`

**Interfaces:**
- Produces (`thalamus/forges/__init__.py`):
  - `ForgeName = Literal["forgejo", "gitlab"]` (Task 2/3 erweitern), benutzt von `WikiConnection.forge`,
    `ForgeConfig.type`, `WikiSchema.anchors`.
  - `class Forge(Protocol)` mit `NAME: ClassVar[str]` (Anzeigename), `@staticmethod api_url(web_url) -> str`,
    `@staticmethod page_prefix(web_url: str, ref: str) -> str` (`ref` schon gequotet),
    `@staticmethod slug(text: str) -> str` (Anker ohne Dubletten-Zähler),
    `__init__(api_url, token, transport=None)`, `async open_pr(branch, base, title, body) -> str`,
    `async check() -> tuple[list[str], list[str]]`.
  - `FORGES: dict[str, type[Forge]]`, `TIMEOUT`, `_describe`, `client(headers, transport)` (der
    `AsyncClient` ohne Redirects, `trust_env=False`), Regex-Bausteine `HOST`, `NAME`.
  - `def forge_urls(forge: str, web_url: str, branch: str) -> tuple[str, str]` zieht von
    `core/connections.py` hierher um; `connections.py` importiert sie (Name bleibt, Aufrufer unverändert).
- `forgejo.py`: `ForgejoForge` wie bisher plus `NAME = "Forgejo"`, `api_url` (aus `_forgejo_api`),
  `page_prefix` (`{web_url}/src/branch/{ref}/`), `slug` (Forgejo-Regel aus `rules.slugs`).
- `rules.slugs(page, anchors)` nimmt `FORGES[anchors].slug` und zählt Dubletten selbst.
- Web: `FORGE_NAMES` und das Tupel `FORGES` in `sources_edit.py` entfallen; beide lesen `FORGES` und `.NAME`.

- [ ] **Step 1:** `test_registry.py`: `test_forge_names_match_registry` —
  `set(get_args(ForgeName)) == set(FORGES)`; `test_every_forge_has_its_parts` — jede Klasse hat `NAME`,
  `api_url`, `page_prefix`, `slug`, `open_pr`, `check`. Forgejo-Tests nach `forges/test_forgejo.py` verschieben,
  Import `from thalamus.forges.forgejo import ForgejoForge`.
- [ ] **Step 2:** `uv run pytest tests/forges -q` → FAIL (Modul fehlt).
- [ ] **Step 3:** Umziehen wie oben. `forge_urls` ruft `FORGES[forge].api_url(web_url)` und
  `.page_prefix(web_url, quote(branch, safe="/"))`; unbekannt ⇒ `ValueError("unknown forge; known: [...]")`
  wie heute. GitLab ist hier noch nicht in `FORGES` — `forge_urls` braucht es aber schon: deshalb in diesem Task
  bereits `gitlab.py` mit `NAME`, `api_url`, `page_prefix`, `slug` (aus `_gitlab_api` und `rules.slugs`) und
  `open_pr`/`check` als `raise NotImplementedError`; `config.py` hält `pr_only` für GitLab weiter ab, indem es
  eine Menge `PR_FORGES = {"forgejo"}` prüft (Task 2 entfernt sie).
- [ ] **Step 4:** `uv run pytest -q` → PASS, gleiche Zahl wie Baseline plus die neuen Tests.
- [ ] **Step 5:** Commit `refactor(wiki): Forge-Code je Forge in thalamus/forges/`.

### Task 2: GitLab vollständig (Merge Request und Rechteprüfung)

**Files:**
- Modify: `src/thalamus/forges/gitlab.py`, `src/thalamus/sources/wiki/config.py`
- Test: `tests/forges/test_gitlab.py`, `tests/sources/wiki/test_config.py`

**Interfaces:**
- Consumes: `forges.client`, `forges._describe`, `TIMEOUT` aus Task 1.
- Produces: `GitLabForge(api_url, token, transport=None)`; Header `PRIVATE-TOKEN`.

- [ ] **Step 1: Tests** (`API = "https://gitlab.example/api/v4/projects/team%2Fsub%2Fwiki"`):
  - `test_gitlab_open_pr_posts_merge_request`: POST `API + "/merge_requests"`, JSON
    `{"source_branch": b, "target_branch": "main", "title": t, "description": body}`, Header
    `private-token == TOKEN`, Rückgabe `web_url` der Antwort.
  - `test_gitlab_open_pr_failure_is_source_error`: 409 ⇒ `SourceError("opening the pull request failed")`,
    Token nicht im Log.
  - `test_gitlab_check_developer_can_push`: GET `API` 200, GET `https://gitlab.example/api/v4/user`
    `{"id": 5}`, GET `API + "/members/all/5"` `{"access_level": 30}` ⇒ `([], [])`.
  - `test_gitlab_check_maintainer_is_admin`: `access_level` 40 ⇒ `([], [admin_warning])` mit dem Text von
    Forgejo.
  - `test_gitlab_check_reporter_cannot_push`: 20 ⇒ `(["the token's user cannot push to the repository"], [])`.
  - `test_gitlab_check_not_a_member`: members 404 ⇒ wie Reporter.
  - `test_gitlab_check_unusable_answer`: Projekt 404 oder `{"id": "x"}` ⇒ `errors[0]` beginnt mit
    `"forge API not usable"`.
  - `test_config.py::test_pr_only_on_gitlab`: `mode = "pr_only"` mit `forge = "gitlab"` ist gültig.
- [ ] **Step 2:** `uv run pytest tests/forges/test_gitlab.py tests/sources/wiki/test_config.py -q`
  → FAIL.
- [ ] **Step 3:** `open_pr` und `check` umsetzen. Admin = `access_level >= 40` (Maintainer), Push =
  `>= 30` (Developer), wie Spine (`_GITLAB_DEVELOPER`). `/user` liegt unter `api_url.rsplit("/", 2)[0]`.
  `GitLabForge` in `FORGES`; `PR_FORGES` aus Task 1 entfällt (Prüfung wieder `not in FORGES`).
- [ ] **Step 4:** `uv run pytest -q` → PASS.
- [ ] **Step 5:** Commit `feat(wiki): GitLab öffnet Merge Requests und prüft die Rechte des Tokens`.

### Task 3: GitHub

**Files:**
- Create: `src/thalamus/forges/github.py`
- Modify: `src/thalamus/forges/__init__.py` (`ForgeName`, `FORGES`)
- Test: `tests/forges/test_github.py`, `tests/core/test_connections.py`,
  `tests/sources/wiki/schema/test_rules.py`, `tests/fixtures/spine-contract.toml`

**Interfaces:**
- Produces: `GitHubForge` mit `NAME = "GitHub"`; Header `Authorization: Bearer <t>`, dazu
  `Accept: application/vnd.github+json` und `X-GitHub-Api-Version: 2022-11-28`.

- [ ] **Step 1: Tests**
  - `test_github_api_url`: Fälle aus Review Focus 1; `https://github.com/o/r.git`, `…/o/r/`,
    `https://github.com/o` ⇒ `ValueError` ohne den Wert in der Meldung.
  - `test_github_page_prefix`: `("https://github.com/o/r", "main")` ⇒ `"https://github.com/o/r/blob/main/"`.
  - `test_github_slug`: `"Fragen & Antworten"` ⇒ `"fragen--antworten"`, `"Version 3.5"` ⇒ `"version-35"`,
    `"Größe und Ü"` ⇒ `"größe-und-ü"`, `"a - b"` ⇒ `"a---b"`.
  - `test_github_open_pr`: POST `API + "/pulls"` mit `{"head", "base", "title", "body"}`, Header
    `authorization == "Bearer " + TOKEN`, Rückgabe `html_url`; Fehler wie Task 2.
  - `test_github_check`: `permissions` `{"push": True, "admin": False}` ⇒ `([], [])`; `admin: True` ⇒ Warnung;
    `push: False` ⇒ Fehler; ohne `permissions` ⇒ „forge API not usable“.
  - `test_anchors_values`: `WikiSchema(anchors="github")` gültig, `"bitbucket"` ⇒ ValidationError.
  - `spine-contract.toml`: ein dritter Block `[wikis.gh_wiki]` mit `forge = "github"`,
    `web_url = "https://github.com/you/wiki"`; der Vertragstest liest ihn ohne Warnung.
- [ ] **Step 2:** `uv run pytest tests/forges/test_github.py tests/core -q` → FAIL.
- [ ] **Step 3:** `github.py` umsetzen. Adress-Regex wie Forgejo (`HOST`, `NAME`); `api_url`: Host (ohne Port)
  `github.com` und kein Port ⇒ `https://api.github.com/repos/{o}/{r}`, sonst `{scheme}://{host}/api/v3/repos/{o}/{r}`.
  `check` liest `permissions` wie Forgejo (gemeinsamen Teil nach `thalamus/forges/__init__.py` ziehen, wenn er gleich ist).
  `ForgeName` und `FORGES` um `"github"` erweitern.
- [ ] **Step 4:** `uv run pytest -q` → PASS.
- [ ] **Step 5:** Commit `feat(wiki): GitHub als dritte Forge`.

### Task 4: Oberfläche und Doku

**Files:**
- Modify: `src/thalamus/interfaces/web/i18n/de.toml`, `…/en.toml`, `src/thalamus/sources/wiki/README.md`,
  `README.md`, `docs/configuration.md`, `docs/installation.md`, `docs/operations.md`, `docs/architecture.md`,
  `docs/tools.md`, `docs/app.md`, `config.example.toml`
- Test: `tests/interfaces/web/test_sources_edit.py`, `tests/test_docs.py`

- [ ] **Step 1:** `test_sources_edit_github`: das Formular bietet `GitHub` an; Speichern mit
  `forge=github`, `web_url=https://github.com/you/wiki` schreibt den Block, Prüfen ruft `GitHubForge.check`
  (Transport gemockt).
- [ ] **Step 2:** `uv run pytest tests/interfaces/web/test_sources_edit.py -q` → FAIL.
- [ ] **Step 3:** Texte: jedes „Forgejo oder GitLab“ / „Forgejo or GitLab“ wird „Forgejo, GitLab oder GitHub“
  (`grep -rn -i 'forgejo' src/thalamus/interfaces docs README.md config.example.toml src/thalamus/sources/wiki/README.md`).
  Token-Hilfe je Forge: GitHub „Fine-grained Token, nur dieses Repository, Contents: Read (lesen) bzw.
  Read and write und Pull requests: Read and write (schreiben)“; GitLab-Schreiben braucht jetzt `api` und
  `write_repository`. `README.md` des Wiki-Adapters: Abschnitt „Eine Forge hinzufügen“ — eine Datei in
  `forges/`, ein Eintrag in `ForgeName` und `FORGES`, sonst nichts.
- [ ] **Step 4:** `uv run pytest -q` → PASS.
- [ ] **Step 5:** Commit `docs: GitHub und GitLab gleichwertig zu Forgejo`.

### Task 5: Live gegen GitHub

Keine Code-Änderung, außer ein Fehler zeigt sich (dann Test + Fix, eigener Commit).

- [ ] **Step 1:** Temporäre Config im Scratchpad: `[wikis.gh]` `web_url = "https://github.com/example-user/test"`,
  `forge = "github"`, `token_file = "<home>/.config/forge-dev/github-token"`; Quelle mit `mode = "pr_only"`.
- [ ] **Step 2:** `uv run thalamus smoke --config <tmp>` → git ok, „forge API ok, push allowed, admin“.
- [ ] **Step 3:** Über das Tool `…_wiki_write` eine Seite vorschlagen ⇒ PR auf GitHub, URL zurück; Seite in der
  Suche, Link auf `…/blob/main/…` öffnet sich. PR danach schließen und Branch löschen (Nutzer fragen).
- [ ] **Step 4:** Ergebnis in die Commit-Nachricht des letzten Commits bzw. in `sources/wiki/README.md`
  („tried against github.com, 2026-11-29“).
