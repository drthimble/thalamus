# Plan 14: Pipeline-V2-Wikis lesen, Windows – Umsetzungsplan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Ziel:** Der Proxy (V1, `main`) liest die Wikis der Pipeline V2 ohne falsche Warnungen, auch auf
GitLab, schreibt nie in eine von Spine geführte Wiki und läuft unter Windows.

**Architektur:** Drei neue Schlüssel in `wiki-schema.toml` (`anchors`, `managed_by`,
`[types.<t>] skip_rules`) werden vom Validator ausgewertet; der Writer verweigert Schreibaufrufe auf
markierten Wikis. Die git-Aufrufe bekommen Windows-Zweige. Die Config des Proxys ändert sich nicht.

**Tech Stack:** Python 3.14 (nach dem laufenden Update), fastmcp, pydantic, pytest.

**Spec:** `knowledge-pipeline: docs/superpowers/specs/2026-11-24-v2-proxy-kompatibilitaet-design.md`
(§5.8 Proxy-Seite, §5.9, §6 Windows). Branch der Spec: `claude/knowledge-proxy-v2-compat-14857f`.

## Wann gestartet wird

- **Erst nach** dem Merge des Python-3.14-Updates (Worktree `.claude/worktrees/python-3-14`, Branch
  `claude/python-3-14`, noch unfertig) in `main`; dann diesen Branch (`claude/pipeline-v2-lesen`) auf
  `main` rebasen. Zeilennummern unten sind vom Stand `fa41fcd`.
- Die Pipeline schreibt die neuen Schlüssel erst, wenn Tasks 1-3 hier gemergt sind (ihr Plan, Task 3).

## Global Constraints

- `wiki-schema.toml`: `anchors: "forgejo" | "gitlab"` (Vorgabe `"forgejo"`), `managed_by: "spine"`
  (fehlt sonst), `[types.<t>] skip_rules: list[str]` (nur bekannte Regel-Codes, sonst Fehler beim
  Laden). Unbekannte Schlüssel bleiben ein Fehler (`StrictModel`).
- Ein markiertes Wiki (`managed_by` gesetzt) startet den Server nie aus; Schreibaufrufe werden zur
  Laufzeit verweigert, die Werkzeuge bleiben angemeldet.
- Windows ist „gebaut, nicht erprobt“: getestet wird unter macOS, Windows-Zweige über eingespeiste
  Plattform-Werte; die Doku sagt das.
- Kein Job-Objekt (ctypes): git-Prozesse unter Windows mit `taskkill /T /F /PID <pid>`.
- Tests: `uv run pytest`.

## Review Focus

1. `skip_rules` mit einem Tippfehler (`PLACEHOLDR`) → `ValidateError` beim Laden, nie still ignoriert.
2. Indexseiten (`README.md`, `INDEX.md`) haben keinen Typ: `skip_rules` greift dort nie.
3. Ein Pull macht ein Wiki erst nachträglich zu `managed_by = "spine"`: der nächste Schreibaufruf wird
   verweigert (der Writer lädt das Schema je Schreibvorgang aus dem Schreib-Klon).
4. GitLab-Anker bei doppelten Überschriften und Sonderzeichen: gleiche Ergebnisse wie Spines
   `gitlab_slug` (`knowledge-pipeline: spine/wiki/anchors.py`).
5. Windows: ein Klon-Ordner mit schreibgeschützten Dateien in `.git/objects` wird ersetzt, nicht
   übrig gelassen.

---

### Task 1: `INDEX.md` zählt als Index

**Files:** Commit `da8a830` (Branch `claude/wiki-index-struktur-d03818`).

- [ ] **Step 1:** `git cherry-pick da8a830`, die Commit-Nachricht ohne „wip“ und ohne „Not merged“
  (`git commit --amend`); die Notizen `docs/superpowers/specs/2026-11-23-wiki-index-notizen.md`
  bekommen oben eine Zeile: „INDEX.md als Index ausgeliefert (Plan 14); ein erzeugter INDEX.md bleibt
  offen.“
- [ ] **Step 2:** Run: `uv run pytest tests/sources/wiki -q` → PASS
- [ ] **Step 3:** Commit (amend aus Step 1 reicht).

### Task 2: Neue Schlüssel in `wiki-schema.toml`

**Files:**
- Modify: `src/knowledge_proxy/sources/wiki/schema/model.py` (`TypeRule` 23-28, `WikiSchema` 31-57)
- Modify: `src/knowledge_proxy/sources/wiki/schema/rules.py` (`slugs` 151-160, `check_link` 174-196)
- Modify: `src/knowledge_proxy/sources/wiki/schema/validate.py` (Regelschleife 95-98)
- Modify: `src/knowledge_proxy/sources/wiki/README.md`, Spec `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md` §10
- Test: `tests/sources/wiki/schema/test_model.py`, `test_rules.py`, `test_validate.py`

**Interfaces:**
- Produces: `WikiSchema.anchors: Literal["forgejo", "gitlab"] = "forgejo"`,
  `WikiSchema.managed_by: Literal["spine"] | None = None`, `TypeRule.skip_rules: list[str] = []`
  (Validator: jedes Element in `RULE_CODES`).
- Produces: `RULE_CODES: frozenset[str]` in `rules.py` (alle Codes, die die Regeln erzeugen).
- Produces: `slugs(page, anchors: str = "forgejo") -> set[str]`.

- [ ] **Step 1: Failing tests**

```python
def test_skip_rules_must_name_known_codes(tmp_path):   # skip_rules = ["PLACEHOLDR"] → ValidateError
def test_new_keys_load(tmp_path):                       # anchors/managed_by/skip_rules → Werte im Modell
def test_skipped_rule_is_silent_for_its_type(wiki):     # chats/x.md mit "<wan-port>" und skip_rules=["PLACEHOLDER"] → keine PLACEHOLDER-Issue; pages/y.md mit "<x>" → Issue bleibt
def test_index_pages_ignore_skip_rules(wiki):           # README.md mit "<x>" → PLACEHOLDER bleibt
@pytest.mark.parametrize("heading, forgejo, gitlab", [...])   # Fälle aus knowledge-pipeline tests zu gitlab_slug übernehmen
def test_slugs_follow_the_anchor_rule(heading, forgejo, gitlab): ...
def test_link_check_uses_the_wiki_anchor_rule(wiki):    # anchors="gitlab", Link mit GitLab-Anker → keine LINK-Issue
```

- [ ] **Step 2:** Run: `uv run pytest tests/sources/wiki/schema -q` → FAIL
- [ ] **Step 3: Implementieren**
  - Modellfelder wie oben; `RULE_CODES` in `rules.py`.
  - Regelschleife: nach jeder Regel die Issues verwerfen, deren `code` in
    `schema.types[t].skip_rules` steht, mit `t = schema.type_for(path)` (für Indexseiten kein Typ).
  - `slugs` nimmt `repo.schema.anchors`; die GitLab-Regel wörtlich nach `gitlab_slug` und
    `_numbered` aus `knowledge-pipeline: spine/wiki/anchors.py`.
- [ ] **Step 4:** Run: `uv run pytest -q` → PASS
- [ ] **Step 5: Gegen eine echte V2-Wiki**: `uv run kp validate "<Pfad einer Pipeline-Test-Wiki>"` nach
  Einfügen der drei Schlüssel von Hand in deren Klon-Kopie → `0 errors`, keine `PLACEHOLDER` in `chats/`.
- [ ] **Step 6: Commit** `feat(wiki): wiki-schema.toml takes anchors, managed_by and skip_rules per type`

### Task 3: Markierte Wikis werden nicht beschrieben

**Files:**
- Modify: `src/knowledge_proxy/sources/wiki/write.py` (`_commit` 324-358, `_schema_ignore` 360-365)
- Modify: `src/knowledge_proxy/sources/wiki/check.py` (`_check` 62-79)
- Modify: `src/knowledge_proxy/sources/wiki/README.md` („Wiki write tools“)
- Test: `tests/sources/wiki/test_write.py`, `tests/sources/wiki/test_check.py`

**Interfaces:**
- Consumes: `WikiSchema.managed_by` (Task 2).
- Produces: Issue-Code `MANAGED` (warning), Meldung: `"managed by spine: the proxy does not write here; set mode = \"read\""`.
- Produces: `SourceError` im Writer: `"<name> is managed by spine; the proxy does not write to it"`.

- [ ] **Step 1: Failing tests**

```python
async def test_write_refused_on_a_managed_wiki(...):     # Schema mit managed_by="spine" im Remote → write/propose → SourceError, kein Commit, kein PR (FakeForge.prs leer)
async def test_marker_after_pull_refuses_next_write(...): # erst ohne Marker schreiben (ok), Remote bekommt Marker, nächster write → SourceError
async def test_check_warns_on_write_mode_for_managed(...): # mode=pr_only + Marker → Issue MANAGED; mode=read + Marker → keine
```

- [ ] **Step 2:** Run: `uv run pytest tests/sources/wiki/test_write.py tests/sources/wiki/test_check.py -q` → FAIL
- [ ] **Step 3:** Der Writer lädt das Schema heute schon je Schreibvorgang (`_schema_ignore`); dort
  `managed_by` prüfen und vor `apply_changes` verweigern. `WikiCheck` bekommt den `mode` der Quelle
  und fügt `MANAGED` an, wenn `mode != "read"` und das Schema markiert ist.
- [ ] **Step 4:** Run: `uv run pytest -q` → PASS
- [ ] **Step 5: Commit** `feat(wiki): never write to a wiki spine manages`

### Task 4: GitLab-Klon prüfen

**Files:** `src/knowledge_proxy/sources/wiki/repo.py` (`auth_header` 32-34), `README.md`

- [ ] **Step 1:** Mit dem Nutzer eine GitLab-Test-Wiki und ein Token mit `read_repository` nehmen;
  `[sources.<x>]` mit `repo_url` (…`.git`) und `web_url` (…`/-/blob/main/`) in einer lokalen Config,
  `uv run kp smoke`. Erwartet: `indexed N pages`, kein `could not read Username`.
- [ ] **Step 2:** Lehnt GitLab den Benutzernamen `kp` ab: `auth_header` nimmt `oauth2` statt `kp`,
  Test `test_repo.py:33` anpassen, gegen Forgejo **und** GitLab erneut `kp smoke`. Sonst nichts ändern.
- [ ] **Step 3:** README: ein Satz, dass GitLab-Wikis lesend gehen (Token `read_repository`,
  `web_url` mit `/-/blob/<branch>/`).
- [ ] **Step 4: Commit** `docs(wiki): reading GitLab wikis` (bzw. `fix(wiki): …` bei Step 2)

### Task 5: Windows

**Files:**
- Modify: `src/knowledge_proxy/sources/wiki/repo.py` (`git_env` 37-53, `GIT_BASE_ARGS` 56, `Git.run` 143-167, `WikiMirror._clone` 266-283)
- Modify: `src/knowledge_proxy/sources/wiki/schema/validate.py` (`_git` 30-35: dieselben Basis-Argumente)
- Modify: `src/knowledge_proxy/core/observability.py` (29-30)
- Modify: `README.md` (Abschnitt Windows: „gebaut, nicht erprobt“, Voraussetzung Git for Windows)
- Test: `tests/sources/wiki/test_repo.py`, `tests/core/test_observability.py`; POSIX-only Tests (Symlinks,
  `chmod`, `time.tzset`) mit `@pytest.mark.skipif(sys.platform == "win32", reason=…)`

**Interfaces:**
- Produces: `IS_WINDOWS = sys.platform == "win32"` in `repo.py`; `git_base_args(windows: bool = IS_WINDOWS) -> tuple[str, ...]`
  (mit `-c core.longpaths=true` unter Windows); `kill_tree(pid: int, windows: bool = IS_WINDOWS) -> None`;
  `remove_tree(path: Path) -> None` (wie `rmtree`, hebt Schreibschutz auf und versucht erneut; was dann
  noch bleibt, bleibt still, wie heute `ignore_errors=True`).

- [ ] **Step 1: Failing tests**

```python
def test_windows_git_args_allow_long_paths(): assert "core.longpaths=true" in git_base_args(windows=True)
def test_posix_git_args_unchanged(): assert git_base_args(windows=False) == GIT_BASE_ARGS
def test_kill_tree_on_windows_calls_taskkill(monkeypatch): ...   # subprocess.run aufgezeichnet: ["taskkill", "/T", "/F", "/PID", "123"]
def test_git_env_global_config_is_devnull(): assert git_env(tmp)["GIT_CONFIG_GLOBAL"] == os.devnull
def test_remove_tree_clears_read_only_files(tmp_path): ...       # Datei chmod 0o444 in Unterordner → Ordner ist danach weg
def test_call_log_works_without_fchmod(monkeypatch, tmp_path): ...  # monkeypatch.delattr(os, "fchmod") → Schreiben geht
```

- [ ] **Step 2:** Run: `uv run pytest tests/sources/wiki/test_repo.py tests/core/test_observability.py -q` → FAIL
- [ ] **Step 3: Implementieren**
  - `Git.run`: unter Windows ohne `start_new_session`, im `finally` `kill_tree(proc.pid)`; POSIX bleibt `os.killpg`.
  - `git_env`: `GIT_CONFIG_GLOBAL = os.devnull`, `PATH`-Rückfall `os.defpath`.
  - `_clone`: beide `shutil.rmtree(..., ignore_errors=True)` → `remove_tree`.
  - `CallLog`: `os.fchmod` nur, wenn vorhanden (`hasattr`).
- [ ] **Step 4:** Run: `uv run pytest -q` → PASS (unter macOS; `test_timeout_kills_git_and_its_http_helper` unverändert grün)
- [ ] **Step 5: Commit** `feat: run on Windows (built, not yet tried there)`
