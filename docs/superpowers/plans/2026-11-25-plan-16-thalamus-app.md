# Plan 16: Thalamus – lokale Oberfläche (`thalamus app`) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `thalamus app` startet Thalamus lokal auf `127.0.0.1` mit einer Oberfläche im Aussehen von Spine (Quellen, Zugänge, Nutzer & Gruppen, Log); Nutzer, Gruppen und Tokens kommen aus `thalamus.db` statt aus `[clients.*]`, und jede Änderung in der Oberfläche wirkt über den lebenden Stand bei der nächsten Anfrage.

**Architecture:** Ein Prozess, ein Port: Eine Starlette-App trägt die Seiten und hängt die FastMCP-App (`/mcp`) darunter ein; ein reiner ASGI-Wächter schützt alles außer `/mcp`. Die Seiten lesen `live.current` (Stand) und schreiben die eigene TOML über einen `ConfigEditor` (tomlkit, Probe-Laden, atomar), danach `await live.reload()`. Zugänge liegen in SQLite (`UserDb`); `DbAccess` bedient dieselbe `AccessStore`-Schnittstelle wie `TomlClients`, also prüft der MCP-Server Tokens und Rechte ohne Änderung. Der Start (`app/launcher.py`) folgt `spine_app/launcher.py`: Instanz-Ordner, Sperre, Geheimnis, Start-URL, `/health` mit Beweis, `--quit`, `--url`.

**Tech Stack:** Python 3.14, Starlette 1.10 und uvicorn (beide schon über FastMCP 4.0.11 da), neu `jinja2` und `tomlkit`, `sqlite3` (Standardbibliothek), vendored htmx aus Spine, httpx2 (`ASGITransport`) in Tests.

**Spec:** `docs/superpowers/specs/2026-11-25-v2-oberflaeche-config-design.md`, maßgeblich §5.1 (Teil `app`), §5.5 (Rechte, Datenbank-Teil), §5.6, §5.9, §5.10, §5.12, §5.15. Vorlage für Aussehen und Start: Spine `v2/develop` (`2368732`), `git -C ~/PycharmProjects/knowledge-pipeline show v2/develop:spine_app/<datei>`.

**Branch:** `v2/plan-16-app`, angelegt aus `v2/develop` (`a8b3e22`). Merge nach `v2/develop` und Push nur nach Rückfrage.

## Global Constraints

- Neue Abhängigkeiten nur `jinja2` und `tomlkit` (Spec §4.3); kein Flask. Starlette, uvicorn, python-multipart kommen mit FastMCP.
- Die Projekte importieren einander nie. Aus Spine wird **kopiert** (CSS, htmx, Muster von Wächter, Instanz, i18n), nichts geteilt.
- **Vorgabe des Nutzers, wörtlich: „Orientiere dich an der knowledge-pipeline V2. Deutsch, Englisch, Design, Struktur.“** Also Deutsch und Englisch mit Umschalter wie `spine_app/i18n/` und `web/language.py`; dasselbe Design (`app.css`, `base.html`, Seitenleiste mit Einklappen, Formular- und Hinweis-Muster aus `_ui.html`/`_forms.html`); dieselbe Struktur: je Seite ein Modul mit seiner Route-Gruppe (`routes: list[Route]`, Gegenstück zu Spines Blueprint) und je Seite ein Template plus gemeinsame Teil-Templates (`_ui.html`, `_forms.html`, `_<seite>_….html`); Wächter, Sitzung, Sprache je ein eigenes Modul; Instanz und Start wie `spine_app/instance.py` und `launcher.py`. Daten für eine Seite stellt eine Funktion ohne Request zusammen (wie Spines `queries/`), die Route rendert nur. Im Zweifel: nachsehen, wie Spine es macht, und es genauso machen.
- Die Oberfläche lauscht nur auf `127.0.0.1`; `[server] host` wird von `thalamus app` übergangen, `[server] port` gilt.
- `thalamus app` übergeht `[clients.*]` **leise** (nicht einmal geprüft); `thalamus serve` übergeht die Datenbank.
- Client-Tokens: `new_token()` (32 Zufallsbytes), gespeichert nur als SHA-256; das Token erscheint genau einmal in einer Antwort, nie in einer URL, nie in einem Log, nie in der Datenbank.
- Upstream-Tokens: nach dem Speichern nie wieder angezeigt, nur „gesetzt“ / „aus Umgebungsvariable X“ / „nicht gesetzt“; `secrets/` `0700`, Token-Dateien `0600`. Meldungen wiederholen nie einen Wert, der ein Geheimnis sein könnte.
- Namen von Nutzern, Gruppen, Tokens, Verbindungen und Quellen: `[a-z][a-z0-9_]{0,39}` (`valid_name`).
- Die Oberfläche schreibt nur die eigene Datei, nie eine eingebundene; Änderungen mit tomlkit (Kommentare bleiben), atomar (Entwurf im selben Ordner, `os.replace`), nur nach erfolgreichem Probe-Laden.
- Texte der Oberfläche in `interfaces/web/i18n/{de,en}.toml`, gleiche Schlüssel und Platzhalter in beiden, Vorgabe Englisch. Texte für Agenten (`purpose`, Werkzeugbeschreibungen) bleiben englisch.
- Windows „gebaut, nicht erprobt“: keine POSIX-only-Aufrufe ohne Windows-Zweig (Sperre mit `msvcrt`, `chmod` nur wo vorhanden).
- Tests: `rtk proxy uv run pytest` (Worktree); git über `/usr/bin/git`. Nach **jedem** Task ist die ganze Suite grün, ohne Warnungen (`filterwarnings = error`).

## Review Focus

1. **Eine fremde Webseite oder ein anderer Host** schickt Anfragen an die Oberfläche (falscher `Host` wie bei DNS-Rebinding, POST mit fremdem oder ohne `Origin`/`Referer`, kein Cookie) → 403 bzw. 401, nichts geändert, kein Token angelegt; jede Antwort verbietet Frames; `/mcp` bleibt davon unberührt und prüft weiter nur das Bearer-Token. Tests in Task 6 (`test_foreign_host_refused`, `test_post_from_foreign_origin_refused`, `test_without_cookie_locked`, `test_mcp_not_guarded`).
2. **Ein Formular mit ungültigem Wert** (`timeout = "abc"`, `pr_only` auf GitLab) → nichts geschrieben, Datei bytegleich, das Formular kommt mit den Eingaben und der Meldung zurück. Ein Wert, den das Modell annimmt, der die Quelle aber lahmlegt (Zeitlimit `1s`), wird geschrieben. Tests in Task 4 (`test_probe_failure_writes_nothing`) und Task 9 (`test_invalid_value_shows_error_and_writes_nothing`, `test_valid_but_harsh_value_is_written`).
3. **Ein angelegtes Client-Token** erscheint genau einmal: in der Antwort auf das Anlegen (mit `Cache-Control: no-store`), danach weder auf der Seite noch in der Datenbank noch in einem Log. Tests in Task 10 (`test_create_token_shows_it_once`, `test_token_not_logged`).
4. **Eine Änderung an Rechten oder Tokens** wirkt bei der nächsten MCP-Anfrage desselben Clients, ohne Neustart und ohne Neuverbinden; ein gelöschtes Token wird sofort abgewiesen. Tests in Task 10 (`test_deleted_token_refused_next_request`) und Task 11 (`test_rights_change_applies_to_next_request`).
5. **Ein zweiter Start, eine liegengebliebene `app.json` oder ein belegter Port** → der zweite Start übergibt an den laufenden (öffnet nur die Start-URL); eine `app.json`, deren Port ein fremdes Programm hält, bekommt nie das Geheimnis (`find_running` verlangt den Beweis); ein belegter Port ist eine klare Meldung mit Exit 2. Tests in Task 7 (`test_second_start_hands_over`, `test_find_running_rejects_wrong_proof`, `test_port_taken_is_a_clear_error`).

---

## Dateien

| Datei | Verantwortung |
|---|---|
| `src/thalamus/core/config.py` (anpassen) | `load_config(..., clients=False)`; `ALL`, `INCLUDED`, `check_rights` |
| `src/thalamus/core/stand.py` (anpassen) | `Live.start(..., clients=...)`, `Live.last_error` |
| `src/thalamus/core/source.py`, `sources/wiki/__init__.py` (anpassen) | `SourceStatus`, `source_status`; Zustand der Wiki |
| `src/thalamus/core/registry.py` (anpassen) | `source_models()` |
| `src/thalamus/core/userdb.py` (neu) | SQLite: Nutzer, Gruppen, Mitgliedschaften, Tokens; `DbAccess` |
| `src/thalamus/core/toml_edit.py` (neu) | `ConfigEditor`, Tabellen setzen/entfernen, `add_include`, `write_secret`, `probe_config` |
| `src/thalamus/sources/{wiki,hindsight,lightrag}/config.py` (anpassen) | `description=` an den Feldern unter „Erweitert“ |
| `src/thalamus/app/instance.py` (neu) | Instanz-Ordner, Sperre, Geheimnis, Beweis für `/health` |
| `src/thalamus/app/launcher.py` (neu) | `thalamus app`: übergeben, Port, Server, `--url`, `--quit`, `--include` |
| `src/thalamus/cli.py` (anpassen) | Unterbefehl `app` |
| `src/thalamus/interfaces/web/__init__.py` (neu) | `build_app(state, mcp_app)` |
| `src/thalamus/interfaces/web/state.py`, `security.py`, `render.py`, `session.py` (neu) | Zustand, Wächter, Jinja/Sprache/Seitenleiste, Start/Health/Quit |
| `src/thalamus/interfaces/web/i18n/` (neu) | `Catalog`, `pick_language`, `de.toml`, `en.toml` |
| `src/thalamus/interfaces/web/fields.py` (neu) | „Erweitert“ aus den Modellen |
| `src/thalamus/interfaces/web/{sources,tokens,users,log}.py` (neu) | die vier Seiten |
| `src/thalamus/interfaces/web/snippets.py` (neu) | Anbinde-Schnipsel |
| `src/thalamus/interfaces/web/templates/`, `static/` (neu) | Jinja-Vorlagen; `app.css`, `htmx.min.js`, `app.js`, `thalamus-logo.svg` |
| `src/thalamus/core/observability.py` (anpassen) | `read_recent` für die Log-Seite |

---

### Task 1: Haken im Kern für die App

**Files:**
- Modify: `pyproject.toml`, `uv.lock` (`uv add jinja2 tomlkit`), `src/thalamus/core/config.py`, `src/thalamus/core/stand.py`, `src/thalamus/core/source.py`, `src/thalamus/sources/wiki/__init__.py`, `src/thalamus/core/registry.py`
- Test: `tests/core/test_config.py`, `tests/core/test_stand.py`, `tests/core/test_registry.py`, `tests/sources/wiki/test_source.py`

**Interfaces:**
- Produces:
  - `load_config(path=None, env=None, *, clients: bool = True) -> AppConfig` — mit `clients=False` wird `[clients]` weder geprüft noch gelesen, `AppConfig.clients == {}`.
  - `Live.start(path, *, access, env=None, builders=None, interval=2.0, clients: bool = True)`; `Live` reicht `clients` an jedes `load_config` durch.
  - `Live.last_error: str | None` — Text des letzten gescheiterten `reload()` (bei `ConfigError` dessen Text, sonst `f"reading failed: {type(exc).__name__}"`); `None` nach einem gelungenen.
  - `@dataclass(frozen=True) class SourceStatus: state: Literal["ready", "warming", "error"]; detail: str | None = None` und `async def source_status(source: Source) -> SourceStatus` in `core/source.py`: ruft `await source.status()`, falls vorhanden, sonst `SourceStatus("ready")`. Eine Ausnahme aus `status()` ergibt `SourceStatus("error", type(exc).__name__)`.
  - `WikiSource.status()`: `warming`, solange der Aufwärm-Task läuft; `error` mit dem Text der `SourceError` (sonst dem Typnamen), wenn das Aufwärmen scheiterte (gemerkt in `_warm_error`, gelöscht nach einem gelungenen `refresh()`); `error` mit `"check could not run: …"` bzw. `"check: N errors"` aus `self.check.current()`; sonst `ready`.
  - `source_models() -> dict[str, type[StrictModel]]` in `core/registry.py` (neben `_builders()`, die einzige Stelle mit konkreten Quellen): `{"wiki": WikiConfig, "hindsight": HindsightConfig, "lightrag": LightRagConfig}`.

- [ ] **Step 1: Write the failing tests**

```python
def test_app_mode_skips_clients(tmp_path):
    p = write(tmp_path, "[clients.x]\nnot_a_key = 1\n")
    assert load_config(p, clients=False).clients == {}
    with pytest.raises(ConfigError, match="not_a_key"):
        load_config(p)

async def test_live_without_clients_starts(tmp_path): ...   # Live.start(p, ..., clients=False) mit kaputtem [clients.x]

async def test_last_error_set_and_cleared(tmp_path):
    # eigene Datei kaputt → reload() False, "config" or "TOML" in live.last_error; repariert → reload() True, last_error None

async def test_status_default_is_ready():
    assert await source_status(FakeSource()) == SourceStatus("ready")

async def test_wiki_status_after_failed_warm_up(...): ...  # Klon-URL zeigt ins Leere → state "error", detail ohne URL-Zugangsdaten
async def test_wiki_status_ready_after_warm_up(...): ...

def test_source_models():
    assert set(source_models()) == {"wiki", "hindsight", "lightrag"}
```

- [ ] **Step 2: Run** `rtk proxy uv run pytest tests/core tests/sources/wiki/test_source.py -q` — Expected: FAIL.
- [ ] **Step 3: Implement.** `uv add jinja2 tomlkit` (bei Blockade durch den Auto-Modus: dem Nutzer melden, nicht umgehen). Warte-Zustand der Wiki ohne neue Polling-Schleife: nur Zustand des vorhandenen `_task`.
- [ ] **Step 4: Run** `rtk proxy uv run pytest -q` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(core): hooks for the app (clients off, last_error, source status, models)`

---

### Task 2: Instanz-Ordner

**Files:**
- Create: `src/thalamus/app/__init__.py`, `src/thalamus/app/instance.py`
- Test: `tests/app/test_instance.py`

**Interfaces:**
- Produces (Muster und Docstrings von `spine_app/instance.py`, ohne SSOT-Teile):
  - `DIR_NAME = "thalamus"`, `CONFIG_NAME = "thalamus.toml"`, `HEALTH_NONCE = re.compile(r"[0-9a-f]{32}")`
  - `MINIMAL_CONFIG = "# thalamus.toml of this instance, created by `thalamus app`; its pages edit this file and keep\n# your comments.\n[server]\nport = 8700\n"`
  - `default_home(*, platform=sys.platform, env=os.environ, user_home=None) -> Path` — macOS `~/Library/Application Support/thalamus`, Windows `%LOCALAPPDATA%\thalamus` (sonst `~/AppData/Local/thalamus`), sonst `$XDG_DATA_HOME/thalamus` bzw. `~/.local/share/thalamus`.
  - `@dataclass(frozen=True) class Instance: home: Path; config_path: Path` mit Eigenschaften `secrets_dir`, `logs_dir`, `data_dir` (`home/"data"`), `db_path` (`home/"thalamus.db"`), `app_json`, `app_lock`, `instance_id` (12 Hex-Zeichen aus dem aufgelösten `home`).
  - `class InstanceError(Exception)`; `locate_instance(config: str | None, *, home: Path | None = None) -> Instance`; `open_instance(config, *, home=None) -> Instance` (ohne `config`: legt `home` und `thalamus.toml` mit `MINIMAL_CONFIG` an, eine vorhandene bleibt; immer `secrets/` mit `0o700`, `logs/`, `data/`).
  - `class InstanceLock` (`release()`, Kontextmanager), `try_lock(instance) -> InstanceLock | None` (`flock` bzw. `msvcrt`, wie Spine).
  - `load_or_create_secret(instance) -> str` (`secrets/app.secret`, Entwurf + `os.link`, wie Spine); `health_proof(secret, nonce) -> str` = HMAC-SHA256 über `b"thalamus health " + nonce`.

- [ ] **Step 1: Write the failing tests**

```python
def test_default_home_per_platform(tmp_path):
    assert default_home(platform="darwin", user_home=tmp_path) == tmp_path / "Library/Application Support/thalamus"
    assert default_home(platform="win32", env={"LOCALAPPDATA": str(tmp_path)}) == tmp_path / "thalamus"
    assert default_home(platform="linux", env={}, user_home=tmp_path) == tmp_path / ".local/share/thalamus"

def test_open_creates_minimal_config_once(tmp_path):
    inst = open_instance(None, home=tmp_path / "i")
    assert load_config(inst.config_path, clients=False).server.port == 8700
    inst.config_path.write_text("# mine\n"); open_instance(None, home=tmp_path / "i")
    assert inst.config_path.read_text() == "# mine\n"

def test_config_folder_is_the_instance(tmp_path): ...      # --config tmp/x/t.toml → home == tmp/x, nichts außer secrets/, logs/, data/ angelegt
def test_missing_config_is_an_error(tmp_path): ...         # InstanceError nennt den Pfad
@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_secrets_dir_and_secret_are_private(tmp_path): ... # 0o700 / 0o600; zweiter Aufruf liefert dasselbe Geheimnis
def test_empty_secret_is_an_error(tmp_path): ...
def test_lock_is_exclusive(tmp_path): ...                  # zweites try_lock None; nach release wieder frei
def test_health_proof_depends_on_secret():
    assert health_proof("a", "0" * 32) != health_proof("b", "0" * 32)
```

- [ ] **Step 2: Run** `rtk proxy uv run pytest tests/app/test_instance.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement** `app/instance.py` (aus Spine kopieren und kürzen).
- [ ] **Step 4: Run** `rtk proxy uv run pytest -q` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(app): instance folder, lock and secret`

---

### Task 3: Datenbank für Nutzer, Gruppen und Tokens

**Files:**
- Create: `src/thalamus/core/userdb.py`
- Modify: `src/thalamus/core/config.py` (`ALL`, `INCLUDED`, `check_rights`; `ClientConfig`-Validatoren nutzen es), `src/thalamus/core/access.py` (importiert `ALL`, `INCLUDED` aus `config`; behebt die aufgeschobene Doppelung aus Plan 15, Task 6)
- Test: `tests/core/test_userdb.py`

**Interfaces:**
- Consumes: `Rights`, `Principal`, `AccessStore`, `new_token`, `hash_token` (`core/access.py`), `valid_name`, `Trust`.
- Produces:
  - `check_rights(read: Sequence[str], write: Sequence[str]) -> None` in `core/config.py` — `ValueError` mit den Texten der heutigen `ClientConfig`-Validatoren (nennt den Eintrag nicht).
  - `@dataclass(frozen=True) class User: name: str; email: str | None = None; admin: bool = False; groups: tuple[str, ...] = (); rights: Rights = Rights()`
  - `@dataclass(frozen=True) class Group: name: str; rights: Rights = Rights()`
  - `@dataclass(frozen=True) class TokenRow: user: str; name: str; kind: Literal["claude_code", "claude_desktop", "other"]; wait: float | None; created: str; last_used: str | None` (Zeiten ISO-8601 UTC, Sekunden).
  - `class DbError(ValueError)` — Meldungen nennen Namen, nie Tokens.
  - `class UserDb`: `__init__(path: Path)` (eine Verbindung, `check_same_thread=False`, ein `threading.Lock` um jede Operation, `PRAGMA journal_mode=WAL`, `PRAGMA foreign_keys=ON`, `CREATE TABLE IF NOT EXISTS`); `close()`; `users() -> list[User]`; `user(name) -> User | None`; `save_user(user) -> None` (anlegen oder ersetzen, Mitgliedschaften neu; unbekannte Gruppe → `DbError`); `delete_user(name)` (Tokens und Mitgliedschaften fallen mit); `groups() -> list[Group]`; `save_group(group)`; `delete_group(name)` (Mitgliedschaften fallen mit, Nutzer bleiben); `tokens() -> list[TokenRow]`; `add_token(user, name, kind, wait) -> str` (gibt das Token zurück, speichert nur `hash_token`); `delete_token(user, name)`; `touch(sha256: str, now: str)`; `ensure_first_user(account: str) -> str | None`.
  - Tabellen (Claude): `users(name PK, email, admin, read, write, max_trust)`, `groups(name PK, read, write, max_trust)`, `members(user, grp, PK(user, grp))` mit `ON DELETE CASCADE`, `tokens(user, name, sha256 UNIQUE, wait, kind, created, last_used, PK(user, name))` mit `ON DELETE CASCADE`. `read`/`write` als JSON-Liste, `max_trust` als Trust-Name oder `NULL`.
  - `class DbAccess(AccessStore)`: `__init__(db: UserDb, *, clock=time.time)`; `verify(token) -> Principal | None` (Suche über den Hash; `Principal(user, token=<Token-Name>, wait, bundles=(eigene Rechte, *Rechte der Gruppen in Namensfolge))`; schreibt `last_used` höchstens einmal pro 60 s je Token); `principals()` (ein Principal je Token).
  - `ensure_first_user(account)`: nur wenn **kein** Nutzer existiert: Name = `account`, falls `valid_name`, sonst `"me"`, `read = ("@all",)`; gibt den Namen zurück, sonst `None`.

- [ ] **Step 1: Write the failing tests**

```python
def test_first_user_from_account(tmp_path):
    db = UserDb(tmp_path / "t.db")
    assert db.ensure_first_user("tcgoellnitz") == "tcgoellnitz"
    assert db.users() == [User("tcgoellnitz", rights=Rights(read=("@all",)))]
    assert db.ensure_first_user("other") is None

def test_first_user_falls_back_to_me(tmp_path):
    assert UserDb(tmp_path / "t.db").ensure_first_user("Tobias G.") == "me"

def test_token_stored_as_hash_only(tmp_path):
    db = seeded(tmp_path)                                   # Nutzer "anna"
    token = db.add_token("anna", "laptop", "claude_code", None)
    assert token not in (tmp_path / "t.db").read_bytes().decode("latin-1")
    assert DbAccess(db).verify(token).token == "laptop"

def test_rights_are_own_plus_groups(tmp_path):
    db.save_group(Group("team", Rights(read=("wiki2",), max_trust=Trust.CONVERSATIONAL)))
    db.save_user(User("anna", groups=("team",), rights=Rights(read=("hs1",))))
    p = DbAccess(db).verify(db.add_token("anna", "t", "other", 40.0))
    assert (p.user, p.wait, p.bundles) == ("anna", 40.0, (Rights(read=("hs1",)), Rights(read=("wiki2",), max_trust=Trust.CONVERSATIONAL)))

def test_token_names_unique_per_user(tmp_path): ...       # zweimal ("anna","laptop") → DbError; ("bob","laptop") ok
def test_delete_user_drops_tokens(tmp_path): ...          # verify(token) None danach
def test_delete_group_keeps_users(tmp_path): ...
def test_invalid_names_and_rights_refused(tmp_path): ...  # User("Anna") / read=("x y",) → DbError, Text ohne den Wert
def test_last_used_written_at_most_once_a_minute(tmp_path): ...  # clock steuern
def test_verify_unknown_and_empty(tmp_path): ...          # verify("x") None, verify("") None
```

- [ ] **Step 2: Run** `rtk proxy uv run pytest tests/core/test_userdb.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `rtk proxy uv run pytest -q` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(access): users, groups and tokens in SQLite`

---

### Task 4: Die eigene TOML schreiben

**Files:**
- Create: `src/thalamus/core/toml_edit.py`
- Test: `tests/core/test_toml_edit.py`

**Interfaces:**
- Consumes: `load_config(..., clients=False)`, `source_models()` (Task 1), `resolve`, `Included` (Plan 15), `parse_section`.
- Produces:
  - `probe_config(path: Path, included: Sequence[Included], env=None) -> None` — `load_config(path, env, clients=False)`, `resolve(config, included)`, dann für jede **eigene** Spec `parse_section(source_models()[spec.kind], spec.section, f"source {spec.name!r}")`. Liest keine Tokens. Wirft `ConfigError`.
  - `class ConfigEditor`: `__init__(path: Path, probe: Callable[[Path], None])`; `update(change: Callable[[tomlkit.TOMLDocument], None]) -> None` — liest die Datei frisch, wendet `change` an, schreibt einen Entwurf `.<name>.<zufall>.tmp` in denselben Ordner, ruft `probe(entwurf)`; bei Erfolg `os.replace`, sonst Entwurf löschen und den `ConfigError` weiterwerfen. Nicht nebenläufig sicher: die Oberfläche hält ein `asyncio.Lock` darum (Task 9).
  - `set_table(doc, keys: Sequence[str], values: Mapping[str, Any]) -> None` — legt `[keys…]` an oder ändert sie **minimal**: Schlüssel, die in `values` fehlen, werden entfernt; ein Schlüssel wird nur zugewiesen, wenn sich sein Wert ändert (Kommentare an unveränderten Zeilen bleiben); verschachtelte Dicts werden Untertabellen.
  - `remove_table(doc, keys: Sequence[str]) -> None`
  - `add_include(path: Path, entry: Path) -> bool` — trägt `str(entry.expanduser().resolve())` in `include` ein, wenn kein Eintrag dorthin auflöst (gleiche Regel wie `_include`); `True`, wenn geschrieben. Ohne Probe (der Start lädt die Datei danach ohnehin), aber atomar.
  - `write_secret(config_path: Path, file_name: str, token: str) -> str` — schreibt `token.strip()` nach `config_path.parent / "secrets" / file_name` (Ordner `0700`, Datei `0600`, atomar), gibt `f"secrets/{file_name}"` zurück (relativ zur Datei, wie `token_file` es erwartet). Leer oder nicht druckbares ASCII → `ValueError` ohne den Wert.

- [ ] **Step 1: Write the failing tests**

```python
def test_update_keeps_comments(tmp_path):
    p = write(tmp_path, '# top\n[server]\nport = 8700  # fixed\n')
    ConfigEditor(p, probe).update(lambda d: set_table(d, ("hindsight", "mini"), {"url": "http://h:1"}))
    text = p.read_text()
    assert "# top" in text and "port = 8700  # fixed" in text and load_config(p, clients=False).connections["hindsight"]["mini"]

def test_set_table_touches_only_changed_keys(tmp_path): ...      # trust = "selected"  # why → bleibt, nur purpose ändert sich
def test_probe_failure_writes_nothing(tmp_path):
    before = p.read_bytes()
    with pytest.raises(ConfigError, match="timeout"):
        editor.update(lambda d: set_table(d, ("sources", "hs"), {"hindsight": "mini", "bank": "b", "purpose": "p", "timeout": "abc"}))
    assert p.read_bytes() == before and list(tmp_path.glob(".*.tmp")) == []

def test_value_the_model_accepts_is_written(tmp_path): ...     # timeout = "1s"
def test_add_include_once_before_tables(tmp_path):
    p = write(tmp_path, "[server]\nport = 8700\n")
    assert add_include(p, tmp_path / "spine.toml") is True and add_include(p, tmp_path / "spine.toml") is False
    assert load_config(p, clients=False).include == ((tmp_path / "spine.toml").resolve(),)

@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_write_secret_private_and_stripped(tmp_path): ...       # "tok\n" → Datei "tok", 0o600, Rückgabe "secrets/x-token"
def test_write_secret_refuses_control_characters(tmp_path):
    with pytest.raises(ValueError) as exc:
        write_secret(tmp_path / "t.toml", "x-token", "to​k")
    assert "to" not in str(exc.value)
```

- [ ] **Step 2: Run** `rtk proxy uv run pytest tests/core/test_toml_edit.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `rtk proxy uv run pytest -q` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(config): edit the own TOML with tomlkit, probe first, write atomically`

---

### Task 5: „Erweitert“ aus den Config-Modellen

**Files:**
- Create: `src/thalamus/interfaces/web/__init__.py` (leer bis Task 6), `src/thalamus/interfaces/web/fields.py`
- Modify: `src/thalamus/sources/wiki/config.py`, `src/thalamus/sources/hindsight/config.py`, `src/thalamus/sources/lightrag/config.py` (`description=` an jedem Feld unter „Erweitert“, englisch, ein Satz; die Kommentare bleiben)
- Test: `tests/interfaces/web/test_fields.py`

**Interfaces:**
- Consumes: `source_models()` (Task 1), `parse_duration`.
- Produces:
  - `CORE_KEYS = {"wiki": {"purpose", "repo_url", "page_url", "branch", "token_env", "token_file", "trust", "mode", "forge"}, "hindsight": {"purpose", "url", "token_env", "token_file", "trust"}, "lightrag": {"purpose", "url", "token_env", "token_file", "workspace", "trust"}}` — Felder, die das Kern-Formular oder die Verbindung setzt.
  - `@dataclass(frozen=True) class FormField: key: str` (verschachtelt mit Punkt: `"explore.timeout"`) `; kind: Literal["text", "int", "duration", "bool", "choice", "lines"]; default: Any; choices: tuple[str, ...]; help: str`
  - `advanced_fields(kind: str) -> list[FormField]` — alle Modellfelder außer `CORE_KEYS[kind]`, in Modellreihenfolge; ein Untermodell (`explore`) wird zu seinen Feldern mit Präfix. Art: `Duration`/`PositiveDuration` (Metadaten mit `BeforeValidator(parse_duration)`) → `duration`; `bool` → `bool`; `Literal` → `choice`; `int` → `int`; `list[str]` → `lines`; `str` → `text`; alles andere → `TypeError` (ein Test fängt neue Typen).
  - `show(field: FormField, value: Any) -> str` — Dauer als `"5m"`, `"1h"`, `"90s"`, `"250ms"`, `"1.5s"`; `lines` zeilenweise; `bool` `"true"`/`"false"`.
  - `read_form(fields: Sequence[FormField], form: Mapping[str, str]) -> tuple[dict[str, Any], dict[str, str]]` — Formularnamen `adv.<key>`. Leer → Schlüssel fehlt (Vorgabe). Wert gleich der Vorgabe → fehlt. Dauer bleibt der getippte Text (`"5m"`), geprüft mit `parse_duration`. Zweites Ergebnis: Fehler je Schlüssel (Text ohne den Wert). Rückgabe flach (`"explore.timeout"`).
  - `nest(values: Mapping[str, Any]) -> dict[str, Any]` und `flatten(section: Mapping[str, Any]) -> dict[str, Any]` (Umkehrung).

- [ ] **Step 1: Write the failing tests**

```python
def test_wiki_advanced_fields():
    fields = advanced_fields("wiki")
    assert [f.key for f in fields] == ["pull_ttl", "smoke_query", "ignore", "max_changes", "max_page_kb"]
    assert (fields[0].kind, fields[0].default, show(fields[0], fields[0].default)) == ("duration", 300.0, "5m")

def test_hindsight_explore_is_nested():
    f = {f.key: f for f in advanced_fields("hindsight")}["explore.reflect_budget"]
    assert (f.kind, f.choices, f.default) == ("choice", ("low", "mid"), "low")

def test_read_form_drops_empty_and_defaults():
    assert read_form(advanced_fields("wiki"), {"adv.pull_ttl": "5m", "adv.max_changes": "", "adv.smoke_query": "x"}) == ({"smoke_query": "x"}, {})

def test_read_form_keeps_harsh_but_valid_values():
    assert read_form(advanced_fields("wiki"), {"adv.pull_ttl": "1s"})[0] == {"pull_ttl": "1s"}

def test_read_form_errors_name_the_field():
    assert set(read_form(advanced_fields("wiki"), {"adv.max_changes": "abc"})[1]) == {"max_changes"}

def test_every_advanced_field_has_help():
    assert all(f.help for kind in ("wiki", "hindsight", "lightrag") for f in advanced_fields(kind))

def test_nest_and_flatten():
    assert nest({"explore.timeout": "2m", "timeout": "1m"}) == {"explore": {"timeout": "2m"}, "timeout": "1m"}
    assert flatten(nest({"explore.timeout": "2m"})) == {"explore.timeout": "2m"}
```

- [ ] **Step 2: Run** `rtk proxy uv run pytest tests/interfaces/web/test_fields.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement** (über `model.model_fields`, `FieldInfo.annotation`, `.metadata`, `.description`, `.get_default(call_default_factory=True)`).
- [ ] **Step 4: Run** `rtk proxy uv run pytest -q` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(web): advanced form fields from the source config models`

---

### Task 6: Gerüst der Oberfläche: Wächter, Sitzung, Sprache, Aussehen

**Files:**
- Create: `src/thalamus/interfaces/web/{__init__,state,security,render,session,language,sidebar}.py`, `src/thalamus/interfaces/web/i18n/{__init__.py,de.toml,en.toml}`, `src/thalamus/interfaces/web/{sources,tokens,users,log}.py` (je eine leere Seite mit Kopf und eigener `routes`-Liste, gefüllt in Task 8–12), `templates/{base,_ui,_forms,locked,forbidden,bye,sources,tokens,users,log}.html`, `static/{app.css,htmx.min.js,app.js,thalamus-logo.svg}`
- Test: `tests/interfaces/web/conftest.py`, `tests/interfaces/web/{test_security,test_session,test_i18n}.py`

**Interfaces:**
- Consumes: `Instance`, `health_proof`, `HEALTH_NONCE` (Task 2), `UserDb` (Task 3), `Live`.
- Produces:
  - `@dataclass class WebState` (`state.py`): `instance: Instance; secret: str; token: str` (Cookie-Wert dieses Starts, `secrets.token_urlsafe(32)`) `; port: int; live: Live; db: UserDb; call_log: Path; shutdown: Callable[[], None]; edit_lock: asyncio.Lock = field(default_factory=asyncio.Lock)`.
  - `build_app(state: WebState, mcp_app: Starlette | None = None) -> Starlette` — Routen der Seiten, `Mount("/static", StaticFiles(packages=[("thalamus.interfaces.web", "static")]))`, zuletzt `Mount("/", app=mcp_app)`; Middleware `WebGuard`; `lifespan=mcp_app.lifespan`, falls gegeben. `GET /` → 303 auf `/sources`.
  - `security.py`: `cookie_name(instance) = f"thalamus_{instance.instance_id}"`, `allowed_hosts(port)`, `matches(value, secret)`, `NO_FRAMING` — wie Spine. `class WebGuard` als **reine ASGI-Middleware** (nie `BaseHTTPMiddleware`: `/mcp` streamt): Pfad `/mcp` oder `/mcp/…` geht unberührt durch; sonst in Spines Reihenfolge Host → Origin/Referer bei nicht-sicheren Methoden → Cookie (offen: `/start`, `/health`, `/static/…`); 403 mit `forbidden.html` (Grund `host`/`origin`), 401 mit `locked.html` und bei `HX-Request` zusätzlich `HX-Refresh: true`; jede Antwort außerhalb von `/mcp` bekommt `NO_FRAMING`.
  - `session.py`: `GET /start?key=` (303 auf `/sources`, Cookie `HttpOnly`, `SameSite=Strict`, `max_age` ein Jahr), `GET /health[?nonce=]` → `{"app": "thalamus", "instance": <id>, "proof"?: …}`, `POST /quit` → `bye.html`, danach `state.shutdown()` (Starlette `BackgroundTask`), `POST /language` (`language.py`, wie `spine_app/web/language.py`) und `POST /sidebar` (`sidebar.py`, wie `spine_app/web/sidebar.py`) mit Cookies `thalamus_lang_<id>`, `thalamus_side_<id>`, Rücksprung nur auf lokale Pfade (`local_target` aus Spine).
  - `build_app` sammelt die `routes` der Module `session`, `language`, `sidebar`, `sources`, `tokens`, `users`, `log` in dieser Reihenfolge.
  - `i18n/__init__.py`: `LANGUAGES = ("en", "de")`, `DEFAULT_LANGUAGE = "en"`, `LANGUAGE_NAMES`, `Catalog` (`t(key, count=None, **params)`, Plural `one`/`other`), `catalog(lang)`, `pick_language(cookie, accept_language)` — aus Spine kopiert, ohne `KeyedText`/`text_key`.
  - `render.py`: ein `jinja2.Environment(PackageLoader("thalamus.interfaces.web"), autoescape=True)`; `render(request, template, *, status=200, headers=None, **context) -> HTMLResponse` mit `t`, `lang`, `here`, `folded`, `language_names`, `nav` im Kontext. Fehlt ein Text: Englisch, sonst der Schlüssel, Warnung im Log.
  - Aussehen: `app.css` aus Spine (`v2/develop:spine_app/web/static/app.css`) kopiert; behalten: tokens, base, frame, controls, cards and rows, messages, forms, folds, tables, pages without the sidebar, narrow windows; entfernt: run panel, overview, chats. `htmx.min.js` unverändert kopiert. `thalamus-logo.svg` = `icon/thalamus-logo.svg`. `app.js`: nur Kopier-Knöpfe (`[data-copy="<id>"]` kopiert den Text des Elements). `base.html` nach Spines Muster: Marke „Thalamus“ mit `t("base.local")` („lokal“/„local“), Einklappen, Navigation Quellen/Zugänge/Nutzer & Gruppen/Log (Icons aus Spines Linien-Stil), „Beenden“, Sprachumschaltung; `_ui.html` mit `page_head`, `note`, `card`, `fold`, `more`, `copy_button`; `_forms.html` aus Spines `_forms.html` mit `marked`, `form_note`, `text_field`, `secret_field`, `select_field`, `secret_state` (ohne die Spine-eigenen Felder wie `approval_field`, `tag_fields`). Die Formulare in Task 9–11 bauen auf diesen Makros auf.
  - Test-Fixture (`conftest.py`): `web` liefert `(state, client)` mit `Live` auf einer TOML im `tmp_path` (Builder aus `fakes`), `UserDb` im `tmp_path`, `httpx2.AsyncClient(transport=httpx2.ASGITransport(app), base_url="http://127.0.0.1:8700")`; `await login(client, state)` holt `/start?key=`.

- [ ] **Step 1: Write the failing tests**

```python
async def test_foreign_host_refused(web):
    r = await client.get("/sources", headers={"Host": "evil.example:8700"})
    assert r.status_code == 403 and r.headers["X-Frame-Options"] == "DENY"

async def test_post_from_foreign_origin_refused(web):    # Origin http://evil.example → 403; ohne Origin und Referer → 403
async def test_without_cookie_locked(web):               # GET /sources → 401, locked-Seite; mit HX-Request zusätzlich HX-Refresh
async def test_start_with_wrong_key_refused(web):        # 403
async def test_start_sets_cookie_and_hides_key(web):
    r = await client.get(f"/start?key={state.secret}")
    assert r.status_code == 303 and r.headers["location"] == "/sources"
    assert "HttpOnly" in r.headers["set-cookie"] and "SameSite=Strict" in r.headers["set-cookie"]

async def test_mcp_not_guarded(tmp_path):                # build_app(state, mcp_app) mit fremdem Host/ohne Cookie auf /mcp
    # → Antwort von FastMCP (401 der Bearer-Prüfung), nicht unsere locked-Seite, kein X-Frame-Options-Zwang nötig
async def test_health_proves_the_secret(web): ...         # proof == health_proof(state.secret, nonce); ohne nonce kein proof
async def test_quit_shuts_down_after_the_page(web): ...   # POST /quit → 200 bye; shutdown genau einmal aufgerufen
async def test_language_from_cookie_and_header(web): ...  # Accept-Language de → <html lang="de">, „Quellen“; POST /language en → Cookie
async def test_sidebar_fold(web): ...                     # POST /sidebar folded=1 → Seite mit class "window folded"
async def test_brand_and_nav(web): ...                    # „Thalamus“, „lokal“, vier Navigationslinks, Logo /static/thalamus-logo.svg
def test_catalogs_have_same_keys_and_placeholders(): ...
def test_used_keys_exist(): ...                           # jedes t("…")-Literal in templates/*.html und web/*.py steht in en.toml
```

- [ ] **Step 2: Run** `rtk proxy uv run pytest tests/interfaces/web -v` — Expected: FAIL.
- [ ] **Step 3: Implement.** Wächter-Docstrings sinngemäß aus `spine_app/web/security.py` übernehmen (warum jede Prüfung nötig ist).
- [ ] **Step 4: Run** `rtk proxy uv run pytest -q` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(web): app skeleton with guard, session, languages and the look of Spine`

---

### Task 7: `thalamus app`

**Files:**
- Create: `src/thalamus/app/launcher.py`
- Modify: `src/thalamus/cli.py`
- Test: `tests/app/test_launcher.py`, `tests/test_cli.py`

**Interfaces:**
- Consumes: Task 1–6; `build_server`, `CallLog`, `Live`.
- Produces:
  - `HOST = "127.0.0.1"`, `START_TIMEOUT = 20.0`, `QUIT_TIMEOUT = 15.0` (Live schließt Quellen bis zu deren Zeitlimit).
  - `main(config: str | None, include: str | None, *, browser: bool = True, quit: bool = False, url: bool = False) -> int` — Exit 0: läuft und wurde beendet, oder an einen laufenden übergeben, oder `--quit` fertig, oder `--url` gedruckt; Exit 1: nur `--url`, wenn keiner läuft; Exit 2: Instanz nicht zu öffnen, eigene Datei ungültig (`config error: …`), Port belegt, Sperre ohne Antwort binnen `START_TIMEOUT`, `--quit` ohne Ende binnen `QUIT_TIMEOUT`. `--url` und `--quit` legen nichts an.
  - Ablauf ohne `--quit`/`--url`: `open_instance` → Log nach `logs/thalamus.log` (rotierend) und stderr → `load_or_create_secret` → `--include`: `add_include` → `wait_for_turn` (läuft einer: Start-URL öffnen, falls `browser`, `thalamus is already running: http://127.0.0.1:<port>`, Exit 0) → mit Sperre: `load_config(..., clients=False)` für den Port, `bind_port`, `asyncio.run(run_app(...))`.
  - `wait_for_turn`, `find_running` (Antwort muss `app == "thalamus"`, `instance` und den Beweis tragen), `stop_running`, `_request_quit`, `start_url(port, secret)` — wie Spine.
  - `class PortTaken(OSError)`; `bind_port(port: int) -> socket.socket` — Verbindungsprobe zuerst, dann Bind mit `SO_REUSEADDR` nur auf POSIX, `listen()`; belegt → `PortTaken` mit Text `f"port {port} is taken; change [server] port in {path}"` (den Pfad ergänzt `main`). Kein Ausweichen auf einen anderen Port.
  - `async def run_app(instance: Instance, *, secret: str, sock: socket.socket, browser: bool, builders=None, interval: float = 2.0, account: str | None = None) -> None` — `UserDb(instance.db_path)`, `ensure_first_user(account or <getpass.getuser(), bei OSError "me">)`, `store = DbAccess(db)`; `live = await Live.start(instance.config_path, access=lambda _: store, env={**os.environ, "THALAMUS_DATA_DIR": str(instance.data_dir)}, builders=builders, interval=interval, clients=False)`; Task `live.watch()`; `call_log = CallLog(<data_dir>/logs/calls.jsonl)`; `mcp_app = build_server(live, lambda: store, call_log, server=config.server).http_app(path="/mcp")`; `app = build_app(WebState(...), mcp_app)`; `uvicorn.Server(uvicorn.Config(app, log_config=None, lifespan="on"))`, `serve(sockets=[sock])` als Task; sobald `server.started`: `app.json` (`{"port", "pid", "instance"}`) schreiben, URL ohne Schlüssel drucken, Browser öffnen, falls `browser`. `WebState.shutdown` setzt `server.should_exit = True`. `finally`: Watch abbrechen, `live.close()`, `db.close()`, `app.json` entfernen.
  - CLI: Unterbefehl `app` mit `--config PATH` (auch nach `app`; das globale `--config` vor dem Befehl gilt ebenfalls), `--include PATH`, gegenseitig ausschließend `--no-browser | --quit | --url`. `$THALAMUS_CONFIG` gilt für `app` nicht (Spec §5.1: Instanz-Ordner oder `--config`).

- [ ] **Step 1: Write the failing tests**

```python
def test_port_taken_is_a_clear_error(tmp_path):
    with socket.create_server(("127.0.0.1", 0)) as busy:
        with pytest.raises(PortTaken, match="is taken"):
            bind_port(busy.getsockname()[1])

def test_url_exit_1_when_not_running(tmp_path, capsys):
    assert main(str(config_file(tmp_path)), None, url=True) == 1

def test_quit_not_running_creates_nothing(tmp_path): ...       # home ohne app.lock → Exit 0, kein Ordner angelegt
async def test_find_running_rejects_wrong_proof(tmp_path): ... # fremder HTTP-Server antwortet mit instance-id, falschem proof → None
async def test_run_app_end_to_end(tmp_path):
    # sock = bind_port(0)-Variante über socket.create_server; task = create_task(run_app(..., browser=False, builders=fake));
    # warten bis app.json; find_running == port; /start → Cookie; GET /sources 200 mit "Thalamus";
    # token = state.db.add_token(<erster Nutzer>, "t", "claude_code", None); fastmcp Client mit Bearer sieht "<quelle>_echo";
    # await asyncio.to_thread(stop_running, instance, secret) == "stopped"; task endet; app.json fehlt
async def test_second_start_hands_over(tmp_path):              # während run_app läuft: await to_thread(main, …, browser=False) == 0
async def test_app_ignores_clients_section(tmp_path): ...       # [clients.x] mit Unsinn → run_app startet
def test_include_added_on_start(tmp_path): ...                   # konfigurierter Port von einem Test-Socket belegt: main(..., include=spine) → Exit 2, include steht trotzdem in der Datei
def test_cli_app_parses_config_after_command(...): ...           # thalamus app --config p --url → launcher.main(p, None, url=True)
```

- [ ] **Step 2: Run** `rtk proxy uv run pytest tests/app tests/test_cli.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `rtk proxy uv run pytest -q` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(app): thalamus app — one port for the pages and /mcp`

---

### Task 8: Seite „Quellen“ (Ansicht)

**Files:**
- Modify: `src/thalamus/interfaces/web/sources.py`, `templates/sources.html`, `i18n/*.toml`
- Test: `tests/interfaces/web/test_sources_page.py`

**Interfaces:**
- Consumes: `Live` (`current`, `notices`, `last_error`), `Stand` (`sources`, `specs`, `info`, `warnings`, `config`, `included`), `source_status` (Task 1).
- Produces:
  - `@dataclass(frozen=True) class SourceRow: name: str; kind: str; origin: Path | None; trust: Trust | None; status: SourceStatus | None; purpose: str; tools: tuple[str, ...]; active: bool; reason: Literal["disabled", "inactive"] | None; overridden: bool`
  - `async def source_rows(live: Live) -> list[SourceRow]` — zuerst die Quellen des Stands in seiner Reihenfolge (aktiv), dann eigene Abschnitte aus `config.sources` ohne Quelle im Stand (`reason = "disabled"` bei `enabled = false`, sonst `"inactive"`: Verbindung fehlt oder Bau scheiterte, die Warnung steht oben), dann Überschreibungen mit `enabled = false` (`"disabled"`).
  - `@dataclass(frozen=True) class ConnectionRow: kind: str; name: str; origin: Path | None; settings: dict[str, str]` (ohne Token-Werte; Token als `"set"`, `"env:<NAME>"` oder fehlend) und `connection_rows(stand) -> list[ConnectionRow]` (eigene aus `config.connections`, eingebundene aus `stand.included`).
  - `GET /sources`: oben `live.last_error` („Gespeichert, aber nicht übernommen“ bzw. „Datei fehlerhaft, letzter guter Stand bleibt“), Warnungen des Stands, Hinweise (`live.notices`, neueste zuerst); Tabelle der Quellen (Name, Art, Herkunft „eigene Datei“ oder Dateiname der eingebundenen, Trust, Zustand mit Detail, `purpose` gekürzt mit Aufklappen, Werkzeuge); Verbindungen; `[server]`, `[semantic]`, `[search_all]` nur als Schlüssel/Wert-Liste, ohne Formular.

- [ ] **Step 1: Write the failing tests**

```python
async def test_lists_own_and_included_sources(web):   # eigene "facts_wiki" ("eigene Datei"/"own file"), eingebundene "team" (spine.toml)
async def test_state_and_detail_shown(web): ...       # Fake-Quelle mit status() → SourceStatus("error", "check: 2 errors") → Text erscheint
async def test_warnings_notices_and_last_error(web): ...
async def test_disabled_source_listed_inactive(web): ...  # [sources.team] enabled=false → Zeile "team", abgeschaltet
async def test_server_sections_read_only(web): ...    # port 8700 sichtbar, kein <input name="port">
async def test_connection_token_never_shown(web): ...  # token_file mit Inhalt "s3cret" → "s3cret" nicht in der Seite
```

- [ ] **Step 2: Run** `rtk proxy uv run pytest tests/interfaces/web/test_sources_page.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `rtk proxy uv run pytest -q` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(web): sources page with state, warnings and notices`

---

### Task 9: Seite „Quellen“ (Bearbeiten)

**Files:**
- Modify: `src/thalamus/interfaces/web/sources.py`, `templates/sources.html` (+ `_source_forms.html`), `i18n/*.toml`
- Test: `tests/interfaces/web/test_sources_edit.py`

**Interfaces:**
- Consumes: `ConfigEditor`, `set_table`, `remove_table`, `write_secret`, `probe_config` (Task 4), `advanced_fields`, `read_form`, `nest`, `flatten`, `show` (Task 5), `CONNECTION_KINDS` (Plan 15).
- Produces (alle POSTs unter `state.edit_lock`; danach `await state.live.reload()`; Erfolg → 303 auf `/sources#<anker>`; Ablehnung → 400 mit dem Formular, den Eingaben und der Meldung):
  - Verbindungen: `GET /sources/connection/new?kind=`, `GET /sources/connection/{kind}/{name}`, `POST /sources/connection/{kind}/{name}` (neu: Name aus dem Formular), `POST /sources/connection/{kind}/{name}/delete`. Felder vollständig je Modell (`wikis`: `web_url`, `repo_url`, `forge`, `branch`, `description`; `hindsight`/`lightrag`: `url`) plus Token.
  - Eigene Quellen: `GET /sources/source/new?kind=`, `GET /sources/source/{name}`, `POST /sources/source/{name}`, `POST …/delete`. Kern oben: Verbindung (Auswahl aus eigenen **und** eingebundenen der Art), `bank` (Hindsight), `workspace` (LightRAG), `purpose`, `trust` (Auswahl mit „Vorgabe (<trust>)“ = Schlüssel fehlt), `enabled`, Token, bei Wikis `mode`. Darunter `<details>` „Erweitert“ aus `advanced_fields(kind)`: je Feld Eingabe (Wert, falls gesetzt; leer mit Platzhalter sonst), „Vorgabe: <show(default)>“, Markierung „geändert“, Knopf `name="reset" value="<key>"` (entfernt den Schlüssel, speichert sonst nichts anderes am Formular), Hilfe aus `help`.
  - Eingebundene Quellen: `GET /sources/override/{name}`, `POST /sources/override/{name}` (nur `trust`, `purpose`, `enabled`, Token; was der Vorgabe entspricht, fehlt; eine leere Überschreibung entfernt die Tabelle), `POST /sources/override/{name}/delete`.
  - Token-Feld (Verbindung, Quelle, Überschreibung): `token_mode` ∈ `keep` (Vorgabe, wenn gesetzt), `paste` (`token_value` → `write_secret(path, f"{table}-{name}-token", value)` und `token_file`), `env` (`token_env`), `none` (beide Schlüssel weg). Die Datei unter `secrets/` bleibt beim Wechsel liegen (kein Löschen von Geheimnissen ohne Not).
  - Probe: `probe_config(entwurf, list(state.live.current.included.values()))`.

- [ ] **Step 1: Write the failing tests**

```python
async def test_create_connection_and_source(web):    # POST Verbindung wikis/team2, dann Quelle team2_wiki → Datei hat beide Tabellen; live.current.sources hat "team2_wiki"
async def test_comment_in_file_survives_save(web): ...
async def test_invalid_value_shows_error_and_writes_nothing(web):
    r = await post(client, "/sources/source/hs", {..., "adv.timeout": "abc"})
    assert r.status_code == 400 and "timeout" in r.text and 'value="abc"' in r.text and path.read_bytes() == before

async def test_valid_but_harsh_value_is_written(web): ...          # adv.timeout "1s" → timeout = "1s" in der Datei
async def test_pasted_token_goes_to_secrets(web):
    # token_mode=paste, token_value="tok-xyz" → secrets/wikis-team2-token (0600 auf POSIX), token_file in der Datei;
    # "tok-xyz" weder in der Antwort noch in der folgenden GET-Seite
async def test_override_included_source(web): ...                  # trust selected → [sources.team] trust; spine.toml bytegleich
async def test_disable_and_reenable_included_source(web): ...
async def test_reset_advanced_field_removes_key(web): ...
async def test_delete_own_source(web): ...
async def test_save_that_fails_reload_shows_last_error(web): ...   # mode=pr_only, token_env=UNSET_VAR: Datei geschrieben, Seite zeigt last_error
async def test_post_without_session_changes_nothing(web): ...      # ohne Cookie → 401, Datei bytegleich
```

- [ ] **Step 2: Run** `rtk proxy uv run pytest tests/interfaces/web/test_sources_edit.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `rtk proxy uv run pytest -q` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(web): edit connections, sources and overrides; tokens pasted into secrets/`

---

### Task 10: Seite „Zugänge“ und Anbinde-Schnipsel

**Files:**
- Create: `src/thalamus/interfaces/web/snippets.py`
- Modify: `src/thalamus/interfaces/web/tokens.py`, `templates/tokens.html`, `i18n/*.toml`
- Test: `tests/interfaces/web/test_snippets.py`, `tests/interfaces/web/test_tokens_page.py`, `tests/app/test_launcher.py` (ein Ende-zu-Ende-Test)

**Interfaces:**
- Consumes: `UserDb.add_token`, `tokens`, `delete_token`, `users` (Task 3); `config.server.name`, `state.port`.
- Produces:
  - `@dataclass(frozen=True) class Snippet: label: str` (i18n-Schlüssel) `; text: str; notes: tuple[str, ...]` (i18n-Schlüssel)
  - `snippets(kind: str, *, name: str, port: int, token: str, platform: str = sys.platform) -> list[Snippet]`, `url = f"http://127.0.0.1:{port}/mcp"`:
    - `claude_code`, nicht Windows — wörtlich Spec §5.12: `claude mcp add-json {name} '{"type":"http","url":"{url}","headers":{"Authorization":"Bearer {token}"},"timeout":600000}'`
    - `claude_code`, Windows (PowerShell): `claude mcp add --transport http {name} {url} --header "Authorization: Bearer {token}"`, Hinweis, dass hier Claude Codes Standard-Zeitlimit gilt.
    - `claude_desktop`: JSON (2 Leerzeichen eingerückt) `{"mcpServers": {name: {"command": "npx", "args": ["mcp-remote", url, "--allow-http", "--header", "Authorization:${THALAMUS_AUTH}"], "env": {"THALAMUS_AUTH": "Bearer <token>"}}}}`; Hinweise: Pfad der `claude_desktop_config.json` je System (macOS `~/Library/Application Support/Claude/`, Windows `%APPDATA%\Claude\`, sonst `~/.config/Claude/`), Claude Desktop erst beenden, dann einfügen; braucht Node (`npx`).
    - `other`: zwei Zeilen `URL: {url}` und `Authorization: Bearer {token}`.
  - `DEFAULT_WAIT = {"claude_code": None, "claude_desktop": 40.0, "other": None}` — Vorgabe für `wait`; der Token-Name hat die Art als Vorgabe (`claude_code`, …).
  - `GET /access`: Tabelle aller Tokens (Nutzer, Name, Art, `wait`, erstellt, zuletzt benutzt) mit „Löschen“; drei Knöpfe „Claude Code anbinden“, „Claude Desktop anbinden“, „Anderer Client“ öffnen je ein Formular (Nutzer-Auswahl, Name mit Vorgabe, `wait` mit Vorgabe).
  - `POST /access/new` → 200 mit Token und Schnipseln (Kopier-Knöpfe), `Cache-Control: no-store`; Fehler (Name, doppelt, unbekannter Nutzer, `wait` keine Dauer) → 400 mit Formular. `POST /access/{user}/{name}/delete` → 303.

- [ ] **Step 1: Write the failing tests**

```python
def test_claude_code_snippet_posix():
    s, = snippets("claude_code", name="thalamus", port=8700, token="T", platform="darwin")
    assert s.text == ('claude mcp add-json thalamus \'{"type":"http","url":"http://127.0.0.1:8700/mcp",'
                      '"headers":{"Authorization":"Bearer T"},"timeout":600000}\'')

def test_claude_code_snippet_windows():
    assert snippets("claude_code", name="thalamus", port=8700, token="T", platform="win32")[0].text == (
        'claude mcp add --transport http thalamus http://127.0.0.1:8700/mcp --header "Authorization: Bearer T"')

def test_desktop_snippet():
    server = json.loads(snippets("claude_desktop", name="thalamus", port=8700, token="T")[0].text)["mcpServers"]["thalamus"]
    assert server["args"] == ["mcp-remote", "http://127.0.0.1:8700/mcp", "--allow-http", "--header", "Authorization:${THALAMUS_AUTH}"]
    assert server["env"] == {"THALAMUS_AUTH": "Bearer T"}

async def test_create_token_shows_it_once(web):
    r = await post(client, "/access/new", {"kind": "claude_code", "user": "me", "name": "laptop"})
    token = extract_token(r.text)
    assert r.headers["cache-control"] == "no-store" and len(token) >= 43
    assert token not in (await client.get("/access")).text
    assert hash_token(token) in {row for row in raw_hashes(state.db)} and token not in db_bytes(state)

async def test_desktop_default_wait(web): ...           # Token-Zeile wait == 40.0
async def test_token_name_rules(web): ...               # "Laptop" → 400; doppelt → 400
async def test_token_not_logged(web, caplog): ...        # nach Anlegen und erster MCP-Nutzung: Token in keinem Log-Eintrag und nicht in calls.jsonl
async def test_deleted_token_refused_next_request(tmp_path):  # run_app: Client listet Werkzeuge; POST delete; nächster Aufruf → 401
```

- [ ] **Step 2: Run** `rtk proxy uv run pytest tests/interfaces/web/test_snippets.py tests/interfaces/web/test_tokens_page.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `rtk proxy uv run pytest -q` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(web): access page; connect Claude Code, Claude Desktop and other clients`

---

### Task 11: Seite „Nutzer & Gruppen“

**Files:**
- Modify: `src/thalamus/interfaces/web/users.py`, `templates/users.html` (+ Makro `rights_fields` in `_ui.html`), `i18n/*.toml`
- Test: `tests/interfaces/web/test_users_page.py`, `tests/app/test_launcher.py` (ein Ende-zu-Ende-Test)

**Interfaces:**
- Consumes: `UserDb` (Task 3), `resolve_rights`, `ALL`, `INCLUDED`, `Trust`, `stand.info`.
- Produces:
  - `GET /users`: Nutzer je als Aufklapp-Karte mit Formular (Name fest, `email`, `admin` mit Hinweis „lokal ohne Wirkung“, Gruppen als Kästchen, Rechte), Gruppen ebenso, unten „Neuer Nutzer“/„Neue Gruppe“. Keine Umbenennung (löschen und neu anlegen).
  - Rechte-Felder: `read` = Kästchen für `@all`, `@included` und jede Quelle des Stands (Name, Trust), dazu gespeicherte Namen ohne Quelle, angehakt und markiert „unbekannt“ (§5.5: bleiben, bis man sie abhakt); `write` = Kästchen für jede beschreibbare Quelle (`info.writable`) plus gespeicherte unbekannte; `max_trust` = Auswahl „ohne“ + `Trust`-Werte.
  - `POST /users/user` (anlegen/ersetzen), `POST /users/user/{name}/delete`, `POST /users/group`, `POST /users/group/{name}/delete` → 303; `DbError` → 400 mit Formular.

- [ ] **Step 1: Write the failing tests**

```python
async def test_first_user_listed_with_all(web): ...     # "me" bzw. Kontoname, @all angehakt
async def test_create_group_and_member(web): ...         # POST group team read=["alpha"]; POST user anna groups=["team"] → db.user("anna").groups == ("team",)
async def test_unknown_right_marked_and_kept(web):
    state.db.save_user(User("anna", rights=Rights(read=("team_old",))))
    page = (await client.get("/users")).text
    assert "team_old" in page and "unknown" in page   # (englische Seite)
    await post(client, "/users/user", form_of(page, "anna"))     # unverändert abgeschickt
    assert state.db.user("anna").rights.read == ("team_old",)

async def test_invalid_name_refused(web): ...            # "Anna" → 400
async def test_delete_group_keeps_users(web): ...
async def test_rights_change_applies_to_next_request(tmp_path):
    # run_app mit Quellen alpha, beta; Nutzer anna read=["@all"], Token; Client sieht alpha_echo, beta_echo;
    # POST /users/user anna read=["alpha"]; derselbe Client (ohne Neuverbinden): list_tools ohne beta_echo, Aufruf beta_echo abgelehnt
```

- [ ] **Step 2: Run** `rtk proxy uv run pytest tests/interfaces/web/test_users_page.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `rtk proxy uv run pytest -q` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(web): users and groups with their rights`

---

### Task 12: Seite „Log“

**Files:**
- Modify: `src/thalamus/core/observability.py`, `src/thalamus/interfaces/web/log.py`, `templates/log.html` (+ `_log_rows.html`), `i18n/*.toml`
- Test: `tests/core/test_observability.py`, `tests/interfaces/web/test_log_page.py`

**Interfaces:**
- Produces:
  - `read_recent(path: Path, limit: int = 500) -> list[dict]` — die letzten `limit` Einträge aus `calls.jsonl` und, falls nötig, `calls.jsonl.1`, neueste zuerst; kaputte Zeilen werden übersprungen; fehlende Datei → `[]`.
  - `GET /log?user=&tool=&outcome=`: Filter als Auswahlen (Werte aus den gelesenen Einträgen), Tabelle Zeit, Nutzer, Token, Werkzeug, Argumente (JSON, auf 120 Zeichen gekürzt), Ergebnis, Anzahl (`items`), Dauer (`ms`); höchstens 200 Zeilen nach dem Filtern. Knopf „Aktualisieren“ mit `hx-get="/log/rows"`, `hx-include` des Filterformulars, `hx-target` = `tbody`.
  - `GET /log/rows` (gleiche Filter): nur die `<tr>`-Zeilen.

- [ ] **Step 1: Write the failing tests**

```python
def test_read_recent_newest_first_across_rotation(tmp_path): ...  # 3 in .1, 2 in calls.jsonl, limit=4 → die 4 neuesten, neueste zuerst
def test_read_recent_skips_broken_lines(tmp_path): ...
async def test_log_page_filters(web): ...        # user=hermes → nur hermes-Zeilen
async def test_rows_partial(web): ...            # GET /log/rows → beginnt mit <tr, kein <html
async def test_log_page_escapes_arguments(web):  # args {"q": "<script>x</script>"} → "&lt;script&gt;" in der Seite
```

- [ ] **Step 2: Run** `rtk proxy uv run pytest tests/core/test_observability.py tests/interfaces/web/test_log_page.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `rtk proxy uv run pytest -q` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(web): log page with filters and htmx refresh`

---

### Task 13: Abnahme

**Files:** keine (nur dieser Plan: Abschnitt „Abweichungen und Entscheidungen bei der Umsetzung“).

- [ ] **Step 1: Run** `rtk proxy uv run pytest -q` — Expected: PASS, keine Warnungen.
- [ ] **Step 2: Manuell:** In `<scratchpad>/inst/thalamus.toml` eine eigene `file://`-Wiki (Wegwerf-Repo im Scratchpad, nie Live-Banken), `rtk proxy uv run thalamus app --config <scratchpad>/inst/thalamus.toml --no-browser`, `--url` liefert die Start-URL; im Browser-Fenster der App alle vier Seiten öffnen; Quelle anlegen und ein „Erweitert“-Feld ändern und zurücksetzen; Token „Claude Code“ anlegen; mit einem fastmcp-Client und dem Token Werkzeuge listen und eins aufrufen; Recht entziehen → Werkzeug fehlt beim nächsten Listen; Log-Seite zeigt die Aufrufe; `thalamus app --quit` beendet. Kein Eingriff in die Claude-Configs des Nutzers.
- [ ] **Step 3: Commit** `docs(plan): plan 16 — rulings and deferred minors from the execution`

---

## Entscheidungen dieses Plans (Claude, zum Prüfen beim Lesen)

- **Token-Dateien heißen `secrets/<tabelle>-<name>-token`** (etwa `secrets/wikis-facts-token`, `secrets/sources-facts_wiki-token`) statt `secrets/<name>-token` (Spec §5.9): Eine Verbindung und eine Quelle dürfen gleich heißen.
- **Claude Desktop nutzt `THALAMUS_AUTH`** statt `KP_AUTH` (Spec §5.12), passend zu §5.15.
- **Claude Code unter Windows:** `claude mcp add --transport http … --header …` statt `add-json`: JSON in einem PowerShell-Argument verliert je nach PowerShell-Version und `claude.cmd`/`claude.exe` seine inneren Anführungszeichen. Dort ohne das 10-Minuten-Zeitlimit; „gebaut, nicht erprobt“.
- **Erster Nutzer:** angelegt, wann immer die Datenbank beim Start keinen Nutzer hat (nicht nur beim allerersten Start).
- **Rechte als JSON-Listen** in den Zeilen von Nutzern und Gruppen; keine eigene Rechte-Tabelle. Keine Umbenennung von Nutzern und Gruppen.
- **Exit-Codes von `thalamus app`:** 2 für Startfehler (wie `spine-app`), 1 nur für `--url` ohne laufende Instanz (Spec §5.10).
- **Gespeichert, aber nicht übernommen:** Was das Modell annimmt, wird geschrieben, auch wenn der Bau danach scheitert (fehlende Token-Datei, leere Umgebungsvariable); `Live.last_error` erklärt auf der Seite, warum der Stand blieb.
- **Hilfetexte unter „Erweitert“ nur englisch** (aus `description` des Modells), damit ein neuer Schlüssel ohne Zusatzarbeit erscheint.
- **Quellen ohne `status()`** (Hindsight, LightRAG) gelten als „bereit“.
- **`--config` nach `app`** wie in der Spec, das globale vor dem Befehl gilt weiter; `$THALAMUS_CONFIG` gilt für `app` nicht.

## Aus Plan 15 übernommen

Behoben in diesem Plan: `ALL`/`INCLUDED` doppelt geschrieben (Task 3). Die übrigen aufgeschobenen Kleinigkeiten aus Plan 15 bleiben für eine Aufräumrunde; keine liegt auf dem Weg dieses Plans.

## Nicht in diesem Plan

README, `config.example.toml`, Windows-Hinweise in der Doku (Plan 17). Login, Container mit Oberfläche, OAuth (Spec §5.14). Die Karte „Agenten-Zugang“ in Spine (Pipeline-Repo).

## Abweichungen und Entscheidungen bei der Umsetzung (2026-11-25)

Umgesetzt subagent-driven (alle Subagenten Opus, Review nach jedem Task, Abschluss-Review mit einer Fix-Runde).
Suite am Ende: 1323 passed, keine Warnungen. Branch `v2/plan-16-app` aus `v2/develop` (`a8b3e22`).

**Abnahme (Task 13), Wegwerf-Instanz im Scratchpad, Port 8799, `file://`-Wiki:** `thalamus app --config … --no-browser`
startet, `--url` liefert die Start-URL (Exit 0); alle vier Seiten im Browser-Fenster der App, Deutsch und Englisch;
„Erweitert“ `pull_ttl = "1s"` gespeichert (Stand sofort neu, Quelle wärmt auf) und per „Zurücksetzen“ wieder aus der
TOML entfernt; Token „Claude Code“ angelegt, Schnipsel wie §5.12; fastmcp-Client listet und ruft `demo_wiki_search`;
`@all` beim Nutzer abgehakt → derselbe Token sieht sofort keine Werkzeuge mehr; Log-Seite zeigt den Aufruf;
`--quit` beendet (Exit 0), danach `--url` Exit 1; weder Start-Schlüssel noch Token in `logs/thalamus.log` oder
`data/logs/calls.jsonl`. Kein Eingriff in die Claude-Configs des Nutzers. Beobachtet: die Log-Tabelle scrollt bei
schmalem Fenster seitlich.

**Entscheidungen des Controllers (Rulings):**

- Task 6 ändert das in Task 5 leer angelegte `interfaces/web/__init__.py` (nur Wortlaut der Dateiliste).
- Das Test-Fixture `make_web(toml=, files=, builders=, mcp=)` nimmt eigene TOML und eingebundene Dateien (Tasks 8–11).
- tomlkit im Lock 0.15.2 statt 0.15.3 (einen Tag alt), Untergrenze `>=0.13`: nur Versionen, die mindestens zwei
  Wochen alt sind.
- `WikiSource.status()` liest das letzte fertige Prüfergebnis und startet keine Prüfung (der Plan sagte
  `check.current()`; das konnte auf einer gestoppten Instanz eine Prüfung starten und Seiten warten lassen).
- `max_trust` in der Datenbank als Trust-Wert wie in der TOML (`"conversational"`).
- `add_token` prüft den Nutzernamen, bevor er in einer Meldung steht; ein unlesbares `last_used` gilt als fällig.
- Oberfläche: strenger Modus für fehlende Texte in Tests; nur `lifespan` und `/mcp` gehen ungeprüft am Wächter
  vorbei (Websockets sonst 1008); auch eine 500 trägt `NO_FRAMING`.
- `thalamus app` hört auf SIGHUP wie Spine; Text bei belegtem Port exakt `port N is taken; change [server] port in …`;
  `Instance.secret_path`; `access_log=False` (sonst stünde `/start?key=…` im Log).
- Aus dem Review von Task 8 in Task 9 übernommen: Zugangsdaten in `*_url`-Werten werden auf der Seite entfernt.
- Formular-Hilfen (`Form`, `Refusal`, `Refused`, `translated`) in `web/forms.py`; Seitenmodule importieren einander
  nicht. Die Formulare der Quellen liegen in `sources_edit.py` (eigene `routes`).
- Rechte-Makros in `_forms.html` statt `_ui.html` (sonst zirkulärer Import; Spine macht es ebenso).
- Abschluss-Review: Rechte-Warnungen stehen nicht mehr im Stand, die Seite „Quellen“ bildet sie beim Anzeigen
  (Speichern auf „Nutzer & Gruppen“ lädt den Stand nicht neu); Hinweise sind strukturiert (`Notice`) und
  erscheinen auf Deutsch und Englisch, im Log englisch (vorher deutscher Text auch auf der englischen Seite).
- Abschluss-Review, außerdem behoben: Löschen einer Verbindung, über die eine eingebundene Bank läuft, wird
  abgelehnt; Hinweise zu `[server] host` und „Beenden“; Instanz-Dateien in `.gitignore`; Log-Seite liest im Thread
  und zeigt ein unlesbares Log als Hinweis; Kleinigkeiten in Tests und Texten.

**Offene Kleinigkeiten (bewusst aufgeschoben, Kandidaten für eine Aufräumrunde):**

- Oberfläche: kein eigenes Seiten-Layout für 404/400 (Starlette-Text); „Zurücksetzen“ zeigt kein `last_error`;
  `/.well-known/…` bekommt die Sperrseite statt 404; Löschen ohne Rückfrage; Duplikate zwischen Seitenmodulen
  (`_found`, Formular-Dict, Cookie-Setzen, Art-Namen, Zeitformat, Trust-Liste); `tokens.py` heißt nicht `access.py`;
  `sources_edit.py` knapp 600 Zeilen; Makro `boxes` kennt Schlüssel der Nutzer-Seite; Löschen eines fehlenden
  Eintrags meldet „gelöscht“; Log: Job-Ende nicht mit seinem Abholschein verbunden, ganze Datei je Aktualisieren.
- Rechte-Warnungen und Hinweise nennen nur Nutzer mit Token (über `principals()`), keine Gruppen (§5.7-Beispiel).
- Start: `--include` wird mit `--quit`/`--url` still übergangen; SIGHUP während `Live.start` nicht abgefangen;
  fehlende Tests (Sperre ohne Antwort, `--quit`-Zeitlimit über `main`, `StartError`, Token-Log über `main`).
- Kern: `show()` formatiert Dauern ab 1e6 s wissenschaftlich; `ignore = []` aus dem Formular nicht erreichbar;
  Inline-Tabelle im Pfad gibt einen rohen `ValueError` (als Ablehnung abgefangen); `synchronous=NORMAL` für WAL;
  `holder()` lädt alle Nutzer je Anfrage (lokal unkritisch); kein ruff im Projekt.
- Tests: einige schwache Asserts und kleine Lücken (siehe Reviews; u. a. Windows-Skip für den `~`-Test).
