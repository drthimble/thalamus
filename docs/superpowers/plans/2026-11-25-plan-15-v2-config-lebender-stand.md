# Plan 15: V2 – Config, Einbinden und lebender Stand (ohne Oberfläche) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `kp serve` (am Ende umbenannt in `thalamus serve`, Task 10) liest die V2-Config (Verbindungen, Quellen, `include` der `spine.toml`, `[clients.*]` mit `read`/`write`/`max_trust`) und übernimmt jede Änderung der eigenen oder einer eingebundenen Datei im laufenden Betrieb, ohne Neustart und ohne Verbindungen zu trennen.

**Architecture:** Eine Kette reiner Funktionen macht aus den Dateien eine Liste von `SourceSpec` (Name, Art, wirksame Einstellungen, Herkunft, Fingerabdruck). Ein `Stand` hält die daraus gebauten, gestarteten Quellen, ihre Werkzeuge und Warnungen; `Live` baut bei Dateiänderungen einen neuen Stand, übernimmt unveränderte Quellen, lässt geänderte und entfernte Quellen auslaufen (neue Aufrufe auf sie bekommen kurz „wird umgestellt“) und schaltet erst dann um. Jede Quelle steckt hinter einem `Guard`, der laufende Aufrufe zählt; so gibt es nie zwei Instanzen eines Namens gleichzeitig und kein Warten in Aufrufen. Der MCP-Server listet und ruft Werkzeuge pro Anfrage aus dem aktuellen Stand, gefiltert nach den aufgelösten Rechten des Aufrufers.

**Tech Stack:** Python 3.14, FastMCP 4.0.11 (Provider, Middleware), pydantic 2, `tomllib`, pytest + pytest-asyncio. Keine neue Abhängigkeit in diesem Plan (`tomlkit`, `jinja2` erst in Plan 16).

**Spec:** `docs/superpowers/specs/2026-11-25-v2-oberflaeche-config-design.md` (§5.1 nur `kp serve`, §5.2–§5.5, §5.7, §5.8). Vorlage im Pipeline-Repo: `git -C ~/PycharmProjects/knowledge-pipeline show v2/develop:docs/superpowers/specs/2026-11-24-v2-proxy-kompatibilitaet-design.md`.

**Branch:** `v2/develop`, angelegt aus `main` (`8c90745`) plus den Spec-Commits dieses Branches. `main` bleibt V1. Merge und Push nur nach Rückfrage.

## Global Constraints

- Namen von Verbindungen, Quellen und Clients: `[a-z][a-z0-9_]{0,39}`, ohne Umwandlung; der Quellenname ist das Werkzeug-Präfix.
- Geheimnisse nie in der TOML, nur `token_file`/`token_env`; Fehlermeldungen wiederholen nie einen Wert, der ein Geheimnis sein könnte (wie `resolve_secret` heute).
- Relative `token_file` gelten relativ zur Datei, in der sie stehen.
- Die eigene Datei ist streng (unbekannte Schlüssel und Abschnitte sind Fehler); eingebundene Dateien sind nachsichtig (übergehen Unbekanntes, ein ungültiger Block fällt allein weg, mit Warnung).
- Nichts, was aus einer eingebundenen Datei kommt oder dort fehlt, ist je ein Startfehler.
- MCP-Seite kompatibel zu V1: Endpunkt `/mcp`, gleiche Werkzeugnamen, Parameter, Ergebnisse, Abholscheine.
- Kein Loader für die V1-Config, keine Migrationshilfe. `type` in `[sources.*]`, `scopes` in `[clients.*]`, `forge = { type, api_url }` gibt es nicht mehr.
- Windows bleibt „gebaut, nicht erprobt“: keine POSIX-only-Aufrufe ohne Windows-Zweig.
- Zwischen Task 2 und Task 8 ist die volle Suite rot (die alte Config- und Auth-Schicht wird schrittweise ersetzt); jeder Task nennt die Testmodule, die grün sein müssen. Ab Task 8 ist die ganze Suite grün.
- Test-Lauf in Worktrees: `rtk proxy uv run pytest` (Hinweis aus dem Projektgedächtnis); git über `/usr/bin/git`, falls `rtk` stört.

## Review Focus

1. **Halb geschriebene `spine.toml` während des Betriebs** → letzter guter Stand bleibt, Warnung; kein Quellen-Verlust, kein Absturz des Watchers. Test in Task 7 (`test_broken_include_keeps_last_good`).
2. **Eine Quelle ändert sich, während ein Aufruf auf ihr läuft** → der laufende Aufruf (auch als Abholschein-Job und innerhalb von `memory_search_all`) endet normal; die neue Instanz startet erst, wenn die alte gestoppt ist (zwei Instanzen desselben Namens fassen nie gleichzeitig `data/wikis/<name>` an). Tests in Task 7 (`test_changed_source_drains_first`) und Task 8 (`test_call_survives_swap`, `test_job_survives_swap`).
3. **Client hat `read = ["team_old"]`, die Quelle verschwindet** → kein Startfehler, Werkzeug weg aus seiner Liste, Aufruf abgelehnt; kommt die Quelle zurück, wirkt das Recht wieder. Tests in Task 6 und Task 8.
4. **Zwei Quellen mit demselben Namen oder Werkzeugnamen** (eigene vs. eingebundene; Wiki-Verbindung `team` und Sink `team`; eingebundene Wiki `hindsight_pages` neben eigener `hindsight`; eingebundene Quelle `memory` mit `[search_all]`) → eigene gewinnt bzw. die zuerst abgeleitete; Warnung; nie zwei Werkzeuge mit gleichem Namen, nie ein Startfehler. Tests in Task 4 und Task 7 (`test_included_tool_collision_drops_included`).
5. **Ein Client fragt die Anleitung ab** → er sieht nur Quellen, die er lesen darf (nie Namen fremder Banken). Gilt für beide Handshakes (`initialize` und `server/discover`). Test in Task 8 (`test_instructions_list_only_readable_sources`, mit Standard-Client und mit `mode="legacy"`).

---

## Dateien

| Datei | Verantwortung |
|---|---|
| `src/knowledge_proxy/core/connections.py` (neu) | Verbindungs-Modelle `[wikis.*]`, `[hindsight.*]`, `[lightrag.*]`; Ableitung von API-Adresse und Seiten-Präfix aus `web_url` |
| `src/knowledge_proxy/core/config.py` (umbauen) | Laden der eigenen Datei (streng), `AppConfig` V2, `ClientConfig` V2, Namensregel, Geheimnisse |
| `src/knowledge_proxy/core/include.py` (neu) | Lesen eingebundener Dateien (nachsichtig) |
| `src/knowledge_proxy/core/resolve.py` (neu) | Eigene + eingebundene Angaben → `SourceSpec`s und Warnungen; `purpose`-Vorlagen |
| `src/knowledge_proxy/core/registry.py` (umbauen) | `SourceSpec` → `Source` (Builder je Art) |
| `src/knowledge_proxy/sources/{wiki,hindsight,lightrag}/config.py` + `__init__.py` (anpassen) | Modelle ohne `type`; Wiki mit abgeleiteter Forge |
| `src/knowledge_proxy/core/access.py` (neu, ersetzt `core/auth.py`) | Rechte, Auflösung gegen den Stand, `Principal`, `AccessStore`, `TomlClients`, Token-Hilfen |
| `src/knowledge_proxy/core/guard.py` (neu) | `Guard`: laufende Arbeit einer Instanz zählen, schließen, auslaufen lassen |
| `src/knowledge_proxy/core/stand.py` (neu) | `Stand`, `Live` (Umschalten, Watcher, letzter guter Stand, Hinweise) |
| `src/knowledge_proxy/core/search_all.py` (anpassen) | Auswahl der Quellen über aufgelöste Rechte statt Scopes |
| `src/knowledge_proxy/interfaces/mcp/server.py` (umbauen) | Provider pro Anfrage, Anleitung je Sitzung, Aufruf-Gate, Aufruf-Log mit `user`/`token` |
| `src/knowledge_proxy/cli.py` (anpassen) | `kp serve` mit `Live`, `kp token new`, `kp smoke`/`upstream` über Specs |
| `config.example.toml` (neu schreiben) | V2-Beispiel |
| `tests/fixtures/spine.toml.example` (neu) | Kopie aus Spine `v2/develop` (≥ `630cb79`), Vertragstest |

---

### Task 1: Verbindungen und Forge-Adressen

**Files:**
- Create: `src/knowledge_proxy/core/connections.py`
- Test: `tests/core/test_connections.py`

**Interfaces:**
- Produces:
  - `class WikiConnection(StrictModel)`: `web_url: str`, `repo_url: str`, `forge: Literal["forgejo", "gitlab"]`, `branch: str = "main"` (Muster wie heute in `WikiConfig.branch`), `token_env: str | None`, `token_file: str | None`, `description: str | None`. Validatoren: `no_credentials` auf beide URLs; `repo_url` muss `https?://` oder `file://` sein (Meldung: „the proxy clones over http(s) only“); `web_url` muss zur Forge passen (`forge_urls` wirft sonst).
  - `class HindsightConnection(StrictModel)`: `url: str` (`^https?://`, `no_credentials`), `token_env`, `token_file`.
  - `class LightRagConnection(StrictModel)`: wie `HindsightConnection`.
  - `def forge_urls(forge: str, web_url: str, branch: str) -> tuple[str, str]` → `(api_url, page_prefix)`.
  - `def hindsight_mcp_url(url: str, bank: str) -> str` → `f"{url.rstrip('/')}/mcp/{quote(bank, safe='')}/"`.
  - `CONNECTION_KINDS = {"wikis": WikiConnection, "hindsight": HindsightConnection, "lightrag": LightRagConnection}` und `SOURCE_KEY = {"wikis": "wiki", "hindsight": "hindsight", "lightrag": "lightrag"}`.

- [ ] **Step 1: Write the failing tests**

```python
def test_forgejo_urls():
    assert forge_urls("forgejo", "https://git.example.com/team/homelab", "main") == (
        "https://git.example.com/api/v1/repos/team/homelab",
        "https://git.example.com/team/homelab/src/branch/main/",
    )

def test_gitlab_urls_with_subgroups():
    assert forge_urls("gitlab", "https://gitlab.com/team/docs/wiki", "dev") == (
        "https://gitlab.com/api/v4/projects/team%2Fdocs%2Fwiki",
        "https://gitlab.com/team/docs/wiki/-/blob/dev/",
    )

@pytest.mark.parametrize("bad", ["https://git.x/a/b/", "https://git.x/a/b.git", "https://git.x/a", "https://u:p@git.x/a/b"])
def test_forgejo_rejects_non_repo_pages(bad):
    with pytest.raises(ValueError) as exc:
        forge_urls("forgejo", bad, "main")
    assert "p@" not in str(exc.value)

def test_wiki_connection_rejects_ssh_repo_url():
    with pytest.raises(ValidationError, match="http"):
        WikiConnection(web_url="https://git.x/a/b", repo_url="git@git.x:a/b.git", forge="forgejo")

def test_hindsight_mcp_url():
    assert hindsight_mcp_url("http://h:8888/", "knowledge") == "http://h:8888/mcp/knowledge/"
```

- [ ] **Step 2: Run** `rtk proxy uv run pytest tests/core/test_connections.py -v` — Expected: FAIL (module missing).
- [ ] **Step 3: Implement `core/connections.py`.** `forge_urls` folgt Spines Regeln (`spine/wiki/forge.py`, `ForgejoForge.parse_web_url`, `GitLabForge.parse_web_url` auf `v2/develop`): Forgejo genau `http(s)://host[:port]/owner/repo`, GitLab `http(s)://host[:port]/group[/subgroup…]/project`; kein `/` am Ende, kein `.git`, keine Zugangsdaten, `.`/`..` (GitLab auch `-`) als Teil abgelehnt; Meldung ohne den Wert. Der Branch im Präfix wird mit `quote(branch, safe="/")` gesetzt.
- [ ] **Step 4: Run** the tests — Expected: PASS.
- [ ] **Step 5: Commit** `feat(config): connection models and forge URLs from web_url`

---

### Task 2: Die eigene Datei laden (streng)

**Files:**
- Modify: `src/knowledge_proxy/core/config.py`
- Modify: `tests/fakes.py` (`app()` mit den neuen `AppConfig`-Feldern: `path=data_dir / "kp.toml"`, `include=()`, `connections={}`)
- Test: `tests/core/test_config.py` (V1-Tests zu `type`/`scopes`/`clients` ersetzen)

**Interfaces:**
- Consumes: `CONNECTION_KINDS`, `SOURCE_KEY` (Task 1).
- Produces:
  - `NAME = re.compile(r"[a-z][a-z0-9_]{0,39}")`, `valid_name(name) -> bool`, `NAME_RULE` (Text um „at most 40 characters“ ergänzt).
  - `class ClientConfig(StrictModel)`: `token_sha256` (wie heute), `read: list[str] = []`, `write: list[str] = []`, `max_trust: Trust | None = None`, `wait: PositiveDuration | None = None`. Einträge in `read` sind Namen oder `@all`/`@included`; in `write` nur Namen (Validator, Meldung nennt den Eintrag nicht, falls er kein gültiger Name ist).
  - `@dataclass(frozen=True) class AppConfig`: `path: Path` (eigene Datei, absolut), `server: ServerConfig`, `include: tuple[Path, ...]` (je Eintrag `Path(e).expanduser()`, relativ gegen `path.parent`, dann `.resolve()`), `connections: dict[str, dict[str, dict]]` (Art `"wikis"|"hindsight"|"lightrag"` → Name → rohe Tabelle), `sources: dict[str, dict]` (roh), `clients: dict[str, ClientConfig]`, `data_dir: Path`, `semantic: dict | None`, `search_all: dict | None`.
  - `load_config(path, env=None) -> AppConfig` wirft `ConfigError` wie heute.
  - `OVERRIDE_KEYS = {"trust", "purpose", "enabled", "token_env", "token_file"}`; `source_kind(section) -> str | None` = die Verbindungs-Art (`"wikis"`, `"hindsight"`, `"lightrag"`) des einen Verbindungs-Schlüssels, `None` für eine Überschreibung.
  - `resolve_secret(section, key, env=None, base: Path | None = None)`: relative `token_file` gegen `base`. `section_secret`/`optional_secret` reichen `base` durch; `core/semantic.py` löst `embed_token_file`/`rerank_token_file` gegen `config.path.parent` auf.

- [ ] **Step 1: Write the failing tests** (Auszug; Werte exakt)

```python
def test_top_level_v2(tmp_path):
    cfg = load(tmp_path, 'include = ["../spine/spine.toml"]\n[wikis.facts]\nweb_url="https://g.x/a/b"\n'
                         'repo_url="https://g.x/a/b.git"\nforge="forgejo"\n[sources.facts_wiki]\nwiki="facts"\npurpose="p"\n')
    assert cfg.include == ((tmp_path / "../spine/spine.toml").resolve(),)
    assert cfg.connections["wikis"]["facts"]["forge"] == "forgejo"
    assert source_kind(cfg.sources["facts_wiki"]) == "wikis"

def test_type_key_is_gone(tmp_path):
    with pytest.raises(ConfigError, match="type"):
        load(tmp_path, '[sources.x]\ntype="wiki"\npurpose="p"\n')

def test_override_may_set_only_labels_and_token(tmp_path):
    load(tmp_path, '[sources.team]\ntrust="selected"\nenabled=false\n')       # ok
    with pytest.raises(ConfigError, match="pull_ttl"):
        load(tmp_path, '[sources.team]\npull_ttl="1m"\n')

def test_source_names_two_connections(tmp_path):
    with pytest.raises(ConfigError, match="exactly one"):
        load(tmp_path, '[sources.x]\nwiki="a"\nhindsight="b"\npurpose="p"\n')

def test_client_rights(tmp_path):
    cfg = load(tmp_path, '[clients.hermes]\ntoken_sha256="' + "a" * 64 + '"\nread=["facts_wiki","@included"]\n'
                         'max_trust="conversational"\nwait="40s"\n')
    c = cfg.clients["hermes"]
    assert (c.read, c.write, c.max_trust, c.wait) == (["facts_wiki", "@included"], [], Trust.CONVERSATIONAL, 40.0)

def test_client_scopes_key_is_gone(tmp_path):
    with pytest.raises(ConfigError, match="scopes"):
        load(tmp_path, '[clients.c]\ntoken_sha256="' + "a" * 64 + '"\nscopes=[]\n')

def test_name_longer_than_40_is_refused(tmp_path):
    with pytest.raises(ConfigError, match="invalid source name"):
        load(tmp_path, f'[sources.{"a" * 41}]\nwiki="w"\npurpose="p"\n')

def test_relative_token_file_against_base(tmp_path):
    (tmp_path / "secrets").mkdir(); (tmp_path / "secrets" / "t").write_text("tok\n")
    assert resolve_secret({"token_file": "secrets/t"}, "token", base=tmp_path) == "tok"
```

- [ ] **Step 2: Run** `rtk proxy uv run pytest tests/core/test_config.py -v` — Expected: FAIL. (Grün sein muss nach Step 4 nur `tests/core/test_config.py`.)
- [ ] **Step 3: Implement.** `_TOP_LEVEL = {"include", "server", "wikis", "hindsight", "lightrag", "sources", "clients", "semantic", "search_all"}`. Verbindungen werden hier nur auf Namensregel und Tabellenform geprüft (die Modelle aus Task 1 prüfen sie in Task 4). Quellen: Namensregel; genau ein oder kein Verbindungs-Schlüssel (`wiki`, `hindsight`, `lightrag`); ohne Verbindungs-Schlüssel nur `OVERRIDE_KEYS`; mit ist `purpose` Pflicht; `bank` Pflicht bei `hindsight`. `include` muss eine Liste von Strings sein.
- [ ] **Step 4: Run** the tests — Expected: PASS.
- [ ] **Step 5: Commit** `feat(config)!: V2 config file (connections, sources, clients with rights)`

---

### Task 3: Eingebundene Dateien lesen (nachsichtig)

**Files:**
- Create: `src/knowledge_proxy/core/include.py`, `tests/fixtures/spine.toml.example` (Kopie: `git -C ~/PycharmProjects/knowledge-pipeline show v2/develop:spine.toml.example > tests/fixtures/spine.toml.example`, Stand ≥ `630cb79`)
- Test: `tests/core/test_include.py`

**Interfaces:**
- Consumes: `CONNECTION_KINDS` (Task 1).
- Produces:
  - `@dataclass(frozen=True) class Bank: sink: str; hindsight: str; bank: str`
  - `@dataclass(frozen=True) class Included: path: Path; connections: dict[str, dict[str, dict]]` (nur `"wikis"`, `"hindsight"`; Werte roh, aber mit `token_file` bereits absolut gegen `path.parent`) `; banks: tuple[Bank, ...]` (Reihenfolge der Datei, je Paar `(hindsight, bank)` nur der erste Sink) `; warnings: tuple[str, ...]`
  - `class IncludeError(Exception)` — Datei fehlt, nicht lesbar, kein UTF-8, kein TOML (die Meldung nennt den Pfad).
  - `def read_included(path: Path) -> Included`

- [ ] **Step 1: Write the failing tests**

```python
def test_reads_only_contract_blocks(tmp_path):
    p = write(tmp_path, '[[sources]]\npath="/c"\n[app]\nx=1\n[hindsight.server]\nurl="http://h:1"\nnew_key=1\n'
                        '[sinks.main]\nprovider="hindsight"\nhindsight="server"\nbank="knowledge"\n'
                        '[sinks.again]\nprovider="hindsight"\nhindsight="server"\nbank="knowledge"\n'
                        '[sinks.radar]\nprovider="radar"\nbank="radar"\n')
    inc = read_included(p)
    assert list(inc.connections["hindsight"]) == ["server"] and inc.warnings == ()
    assert inc.banks == (Bank("main", "server", "knowledge"),)

def test_invalid_block_drops_alone(tmp_path):
    p = write(tmp_path, '[wikis.bad]\nweb_url="https://g.x/a/b"\nforge="forgejo"\n'
                        '[wikis.good]\nweb_url="https://g.x/a/c"\nrepo_url="https://g.x/a/c.git"\nforge="forgejo"\n')
    inc = read_included(p)
    assert list(inc.connections["wikis"]) == ["good"]
    assert any("bad" in w and "repo_url" in w for w in inc.warnings)

def test_ssh_repo_url_is_a_warning(tmp_path):
    p = write(tmp_path, '[wikis.w]\nweb_url="https://g.x/a/b"\nrepo_url="git@g.x:a/b.git"\nforge="forgejo"\n')
    inc = read_included(p)
    assert inc.connections["wikis"] == {} and "http" in inc.warnings[0]

def test_half_written_file_raises(tmp_path):
    with pytest.raises(IncludeError):
        read_included(write(tmp_path, '[wikis.w]\nweb_url="https://g'))

def test_contract_fixture_with_every_key_enabled(tmp_path):
    # Wie Spines test_example_config_loads_with_every_commented_key_enabled: jede kommentierte `# key = value`-
    # Zeile und `# [table]` wird einkommentiert.
    inc = read_included(uncommented_fixture(tmp_path))
    assert list(inc.connections["wikis"]) == ["wiki", "team_wiki"]
    assert list(inc.connections["hindsight"]) == ["server"]
    assert [b.sink for b in inc.banks] == ["main", "med", "team"]
    assert inc.connections["wikis"]["team_wiki"]["token_file"] == str(tmp_path / ".team-wiki-token")
```

- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement.** Bekannte Schlüssel eines Blocks über `CONNECTION_KINDS[kind].model_fields` filtern, dann mit dem Modell prüfen (unbekannte fallen still weg). Ein ungültiger Name (Namensregel) ist eine Warnung für diesen Block. `include` in der eingebundenen Datei wird übergangen.
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `feat(include): read wikis, hindsight and banks from an included spine.toml`

---

### Task 4: Quellen auflösen

**Files:**
- Create: `src/knowledge_proxy/core/resolve.py`
- Test: `tests/core/test_resolve.py`

**Interfaces:**
- Consumes: `AppConfig`, `source_kind`, `OVERRIDE_KEYS` (Task 2); `Included`, `read_included`, `IncludeError` (Task 3); `forge_urls`, `hindsight_mcp_url`, Modelle (Task 1).
- Produces:
  - `@dataclass(frozen=True) class SourceSpec`: `name: str`, `kind: Literal["wiki", "hindsight", "lightrag"]`, `section: dict` (die wirksame, flache Einstellung für den Builder, siehe unten), `origin: Path | None` (die eingebundene Datei, `None` = eigene), `fingerprint: str` (sha256 über `kind` und `section` als kanonisches JSON).
  - `@dataclass(frozen=True) class Resolved: specs: tuple[SourceSpec, ...]; warnings: tuple[str, ...]; included_names: frozenset[str]`
  - `def resolve(config: AppConfig, included: Sequence[Included]) -> Resolved` — reine Funktion ohne Datei- oder Umgebungszugriff (Tokens liest erst der Builder, Task 5), wirft `ConfigError` nur für Fehler der **eigenen** Datei.
  - `def read_includes(config: AppConfig, previous: Mapping[Path, Included]) -> tuple[list[Included], list[str]]` — liest jede Datei aus `config.include`; bei `IncludeError` das vorherige `Included` dieser Datei (falls vorhanden) plus Warnung, sonst nur Warnung.
  - `WIKI_PURPOSE`, `HINDSIGHT_PURPOSE`: die Vorlagen aus Spec §5.4, wörtlich.

**Wirksame `section` je Art** (Eingabe der Builder in Task 5):
- Immer: `enabled` wird entfernt. Token: Setzt die Quelle `token_env` oder `token_file`, ersetzt dieses Paar das der Verbindung **als Ganzes**; sonst gilt das Paar der Verbindung.
- wiki: alle Quellen-Schlüssel außer `wiki` + aus der Verbindung `repo_url`, `branch`, `page_url` (= Seiten-Präfix aus `forge_urls`), `forge = {"type": <forge>, "api_url": <api_url>}`, Token wie oben (`token_file` absolut).
- hindsight: alle Quellen-Schlüssel außer `hindsight`, `bank` + `url = hindsight_mcp_url(conn.url, bank)`, Token wie oben.
- lightrag: alle Quellen-Schlüssel außer `lightrag` + `url`, Token wie oben.

**Regeln** (je eine Zeile = ein Test, Namen in Klammern):
- Eigene Verbindung schlägt gleichnamige eingebundene; Warnung (`test_own_connection_wins`). Zwei eingebundene Dateien: die erste gewinnt; Warnung.
- Jede eingebundene `[wikis.<n>]` (nach dem Verdecken: Name aus der eingebundenen Datei, Einstellungen der gewinnenden Verbindung) wird Quelle `<n>`, `trust = "conversational"`, `purpose = WIKI_PURPOSE` (`test_derived_wiki`, `test_shadowed_wiki_uses_own_connection`).
- Jede `Bank` wird Quelle `<sink>`, `trust = "conversational"`, `purpose = HINDSIGHT_PURPOSE`; zweite Bank-Nennung entfällt schon in Task 3 (`test_derived_bank_named_after_first_sink`).
- Abgeleitete Namenskollision (Wiki `team` und Sink `team`): die Wiki bleibt, die Bank fällt mit Warnung weg (`test_derived_name_collision`).
- Eigene Quelle schlägt gleichnamige abgeleitete; Warnung (`test_own_source_wins`).
- Überschreibung setzt `trust`/`purpose`/`enabled`/Token auf der abgeleiteten Quelle; ohne passende abgeleitete Quelle: Warnung „override without a source“ (`test_override`, `test_override_without_source_warns`).
- `enabled = false` entfernt die Quelle (eigene wie abgeleitete) (`test_disabled`).
- Eigene Quelle auf fehlender Verbindung: Quelle fällt weg, Warnung, **kein** `ConfigError` (`test_dangling_connection_is_a_warning`). Eigene Quelle auf eingebundener Verbindung funktioniert (`test_own_source_on_included_connection`).
- Ungültige eigene Verbindung (Modell aus Task 1 lehnt ab): `ConfigError` (`test_invalid_own_connection_is_an_error`).
- `{description}` fehlt → samt Leerzeichen weg: `"... chat files. Conversational: ..."` (`test_purpose_without_description`).
- Reihenfolge der Specs: eigene Quellen in Dateireihenfolge, dann abgeleitete in Dateireihenfolge (Wikis vor Banken).

- [ ] **Step 1: Write the failing tests** (die Regeln oben, je ein Test; Beispiel)

```python
def test_derived_bank_named_after_first_sink(tmp_path):
    cfg = load(tmp_path, "")
    inc = Included(tmp_path / "spine.toml", {"wikis": {}, "hindsight": {"server": {"url": "http://h:8888"}}},
                   (Bank("main", "server", "knowledge"),), ())
    spec, = resolve(cfg, [inc]).specs
    assert (spec.name, spec.kind, spec.origin) == ("main", "hindsight", tmp_path / "spine.toml")
    assert spec.section["url"] == "http://h:8888/mcp/knowledge/" and spec.section["trust"] == "conversational"
    assert spec.section["purpose"].startswith("Hindsight memory bank knowledge, filled by the knowledge pipeline")
    assert "main_explore" in spec.section["purpose"]
```

- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement.** Fingerabdruck: `sha256(json.dumps({"kind": …, "section": …}, sort_keys=True))`. Ein geänderter Token-**Inhalt** in derselben Datei ändert den Fingerabdruck nicht und wird (wie in V1) erst mit einer Config-Änderung oder einem Neustart wirksam.
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `feat(resolve): sources from own and included connections, purpose templates`

---

### Task 5: Quellen aus Specs bauen

**Files:**
- Modify: `src/knowledge_proxy/core/registry.py`, `src/knowledge_proxy/sources/wiki/config.py`, `src/knowledge_proxy/sources/wiki/__init__.py`, `src/knowledge_proxy/sources/wiki/capabilities.py:87`, `src/knowledge_proxy/sources/hindsight/config.py`, `src/knowledge_proxy/sources/hindsight/__init__.py`, `src/knowledge_proxy/sources/lightrag/config.py`, `src/knowledge_proxy/sources/lightrag/__init__.py`
- Test: `tests/core/test_registry.py`, bestehende Tests unter `tests/sources/**` (Sektionen ohne `type`, `web_url` → `page_url`, `forge` immer gesetzt)

**Interfaces:**
- Consumes: `SourceSpec` (Task 4).
- Produces:
  - `SourceBuilder = Callable[[str, dict, AppConfig], Source]` (unverändert in der Form; `section` ist jetzt `spec.section`).
  - `def build_source(spec: SourceSpec, app: AppConfig) -> Source` — wirft `ConfigError`.
  - `def tool_owners(sources: Iterable[Source]) -> dict[str, str]` — Werkzeugname → Quellenname; wirft `ConfigError` bei Doppelung (wie heute in `build_sources`).
  - `WikiConfig`: kein `type`; `web_url` heißt `page_url` (Bedeutung unverändert: Präfix der Seiten-URLs); `forge: ForgeConfig` Pflicht (`type: Literal["forgejo","gitlab"]`, `api_url`). Regel neu: `pr_only` verlangt `forge.type in FORGES` (heute nur `forgejo`), Meldung „pr_only needs a forge that opens pull requests (forgejo)“. Der Builder erzeugt das `Forge`-Objekt nur bei Schreib-`mode` und nur für Typen in `FORGES`.
  - `HindsightConfig`, `LightRagConfig`: kein `type`. Hindsight-Token wird optional (`optional_secret`): Spine erlaubt einen offenen Endpunkt.
  - `tool_owners` prüft in der übergebenen Reihenfolge; Task 7 nutzt `def accept_tools(sources: Sequence[Source], taken: dict[str, str]) -> list[str]` (Werkzeuge einer Quelle, die schon vergeben sind), um eingebundene Quellen mit Kollision fallen zu lassen.

- [ ] **Step 1: Write the failing tests**

```python
def test_build_source_from_spec(tmp_path):
    spec = SourceSpec("w", "wiki", {"purpose": "p", "repo_url": "file:///r", "branch": "main",
                                    "page_url": "https://g.x/a/b/src/branch/main/",
                                    "forge": {"type": "gitlab", "api_url": "https://g.x/api/v4/projects/a%2Fb"}}, None, "f")
    source = build_source(spec, fakes.app(tmp_path))
    assert source.name == "w" and source.forge is None   # read mode: no forge object

def test_pr_only_on_gitlab_is_refused(tmp_path):
    with pytest.raises(ConfigError, match="pr_only"):
        build_source(replace(spec_gitlab, section={**spec_gitlab.section, "mode": "pr_only", "token_env": "T"}), app)

def test_tool_collision(tmp_path):
    with pytest.raises(ConfigError, match="offered by both"):
        tool_owners([FakeSource("a"), FakeSource("a")])
```

- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement** und die bestehenden Quellen-Tests auf die neue Form umstellen (nur Fixture-Sektionen, keine Verhaltensänderung). `capabilities.py:87` liest `self.config.page_url`.
- [ ] **Step 4: Run** `rtk proxy uv run pytest tests/core/test_connections.py tests/core/test_config.py tests/core/test_include.py tests/core/test_resolve.py tests/core/test_registry.py tests/sources -q` — Expected: PASS.
- [ ] **Step 5: Commit** `refactor(sources)!: build sources from resolved specs`

---

### Task 6: Rechte und Zugänge

**Files:**
- Create: `src/knowledge_proxy/core/access.py`
- Delete: `src/knowledge_proxy/core/auth.py` (Inhalt wandert: `hash_token`, `new_token`, `CLIENT` → `access.py`)
- Modify: `src/knowledge_proxy/core/search_all.py` (Auswahl über `Grant`), `tests/fakes.py`, alle Importe von `core.auth`: `src/knowledge_proxy/sources/wiki/write.py`, `src/knowledge_proxy/interfaces/mcp/server.py` (nur der Import; Umbau in Task 8), `src/knowledge_proxy/cli.py` (nur der Import), `tests/test_cli.py`, `tests/sources/wiki/test_write.py`
- Test: `tests/core/test_access.py` (ersetzt `tests/core/test_auth.py`), `tests/core/test_search_all.py` (anpassen)

**Interfaces:**
- Consumes: `ClientConfig`, `Trust`.
- Produces:
  - `CLIENT: ContextVar[str | None]` — jetzt der **Nutzername** (Schreib-Werkzeuge benennen Zweige danach, unverändert).
  - `GRANT: ContextVar[Grant | None]` — die aufgelösten Rechte der laufenden Anfrage; die Schnittstelle setzt es wie `CLIENT`, Quellen und `SearchAll` lesen es, ohne die Schnittstelle zu kennen.
  - `hash_token(token) -> str`, `new_token() -> tuple[str, str]` (unverändert).
  - `@dataclass(frozen=True) class Rights: read: tuple[str, ...] = (); write: tuple[str, ...] = (); max_trust: Trust | None = None`
  - `@dataclass(frozen=True) class SourceInfo: trust: Trust; included: bool; writable: bool` (`writable` = die Quelle bietet ein Werkzeug mit Scope `<name>:write`).
  - `@dataclass(frozen=True) class Grant: read: frozenset[str]; write: frozenset[str]; unknown: frozenset[str]`
  - `def resolve_rights(bundles: Iterable[Rights], sources: Mapping[str, SourceInfo]) -> Grant`
  - `@dataclass(frozen=True) class Principal: user: str; token: str; wait: float | None; bundles: tuple[Rights, ...]`
  - `class AccessStore(Protocol): def verify(self, token: str) -> Principal | None: ...; def principals(self) -> Iterable[Principal]: ...` (`principals` braucht Task 7 für die Hinweise).
  - `class TomlClients(AccessStore)`: `__init__(clients: Mapping[str, ClientConfig])`; wirft `ConfigError` bei gleichem Hash (wie heute); `Principal(user=<client>, token=<client>, wait, (Rights(read, write, max_trust),))`; Vergleich ohne frühen Ausstieg wie heute (`hmac.compare_digest` über alle).

**Semantik von `resolve_rights`** (je Bündel, dann vereinigt):
- `read`: Namen bleiben, `@all` = alle Quellen, `@included` = alle mit `included`; `max_trust` des **Bündels** filtert dieses `read` auf `trust.rank <= max_trust.rank`.
- `write`: nur Namen; nur wirksam für `writable` Quellen; jeder wirksame `write`-Name kommt auch in `read`.
- `unknown`: alle Namen aus `read`/`write`, die es nicht gibt, plus `write`-Namen, die nicht `writable` sind.

- [ ] **Step 1: Write the failing tests**

```python
SOURCES = {"facts": SourceInfo(Trust.CURATED, False, False), "team": SourceInfo(Trust.CONVERSATIONAL, True, False),
           "agent": SourceInfo(Trust.UNVERIFIED, False, True), "web": SourceInfo(Trust.EXTERNAL, False, False)}

def test_all_with_max_trust():
    g = resolve_rights([Rights(read=("@all",), max_trust=Trust.CONVERSATIONAL)], SOURCES)
    assert g.read == {"facts", "team"}

def test_included():
    assert resolve_rights([Rights(read=("@included",))], SOURCES).read == {"team"}

def test_max_trust_is_per_bundle():
    g = resolve_rights([Rights(read=("@all",), max_trust=Trust.CURATED), Rights(read=("web",))], SOURCES)
    assert g.read == {"facts", "web"}

def test_write_implies_read_and_needs_writable():
    g = resolve_rights([Rights(write=("agent", "facts"))], SOURCES)
    assert (g.read, g.write, g.unknown) == ({"agent"}, {"agent"}, {"facts"})

def test_unknown_name_is_reported_not_raised():
    assert resolve_rights([Rights(read=("team_old",))], SOURCES).unknown == {"team_old"}

def test_toml_clients_verify():
    store = TomlClients({"hermes": ClientConfig(token_sha256=hash_token("t"), read=["facts"], wait=40.0)})
    p = store.verify("t")
    assert (p.user, p.token, p.wait, p.bundles) == ("hermes", "hermes", 40.0, (Rights(read=("facts",)),))
    assert store.verify("x") is None and store.verify("") is None
```

- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement.** `SearchAll` verliert den Parameter `scopes`, liest `GRANT.get()` (ohne Rechte: `SourceError` wie heute ohne Identität) und wählt `[s for s in self.sources if s.name in grant.read and s.trust.rank <= max_trust]`; Meldung ohne Rechte: „no sources to search (check max_trust and your rights)“. `fakes.registry` wird `fakes.clients(clients: dict[str, list[str]], waits=None) -> TomlClients` (Token `tok-<name>`, `read` = die Liste).
- [ ] **Step 4: Run** `rtk proxy uv run pytest tests/core/test_access.py tests/core/test_search_all.py tests/sources/wiki/test_write.py -q` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(access)!: rights with @all, @included and max_trust; clients from the TOML`

---

### Task 7: Guard und lebender Stand

**Files:**
- Create: `src/knowledge_proxy/core/guard.py`, `src/knowledge_proxy/core/stand.py`
- Test: `tests/core/test_guard.py`, `tests/core/test_stand.py`

**Interfaces:**
- Consumes: `load_config` (Task 2), `read_includes`, `resolve`, `SourceSpec` (Task 4), `build_source`, `accept_tools` (Task 5), `SourceInfo`, `AccessStore`, `resolve_rights` (Task 6), `build_search_all` (bestehend, angepasst in Task 6).
- Produces:
  - `class Guard` (in `core/guard.py`) — zählt laufende Arbeit an **einer** Instanz:
    - `def use(self) -> AsyncContextManager[None]`: wirft sofort `SourceError(f"{name} is being reconfigured; try again in a moment")`, wenn der Guard schließt; sonst zählt es die laufende `asyncio.current_task()` bis zum Ende des Blocks. **Kein `await` vor dem Zählen** (Prüfen und Zählen in einem Schritt).
    - `async def close(self, deadline: float) -> None`: ab jetzt keine neuen `use()`; wartet, bis keine Arbeit mehr läuft; nach `deadline` Sekunden bricht es die gezählten Tasks ab (`cancel()`) und **wartet trotzdem**, bis sie zu Ende sind.
  - `def guarded(source: Source, guard: Guard) -> Source` — gibt eine Hülle zurück, deren `capabilities()` dieselben `Capability`s liefert, nur mit `handler` in `guard.use()` eingewickelt (`dataclasses.replace`), und deren `search_hits` (falls `Searchable`) ebenso; alle übrigen Attribute reicht sie durch. Der Server und `SearchAll` sehen nur Hüllen. Weil der Handler selbst gezählt wird, zählt ein Abholschein-Job im Job-Task, und ein abgebrochener, noch auslaufender `search_hits`-Task aus `SearchAll._ask` zählt, bis er wirklich endet.
  - `@dataclass(frozen=True, eq=False) class Stand` (Identität als Hash): `config: AppConfig`, `sources: Mapping[str, Source]` (Hüllen), `specs: Mapping[str, SourceSpec]`, `info: Mapping[str, SourceInfo]`, `search_all: SearchAll | None`, `warnings: tuple[str, ...]`, `included: Mapping[Path, Included]`; `def purposes(self, readable: Collection[str]) -> list[tuple[str, Trust, str]]` für die Anleitung.
  - `class Live`:
    - `@classmethod async def start(cls, path: Path, *, access: Callable[[Stand], AccessStore], env: Mapping[str, str] | None = None, builders: Mapping[str, SourceBuilder] | None = None, interval: float = 2.0) -> Live` — lädt, baut, startet; ein `ConfigError` der eigenen Datei (auch aus Build, Werkzeug-Kollision eigener Quellen oder doppeltem Client-Hash) wird geworfen (Startfehler wie heute).
    - `current: Stand`; `access: AccessStore` (vom `access`-Callable für den aktuellen Stand).
    - `async def reload(self) -> bool` — unter einem `asyncio.Lock` (nie zwei gleichzeitig). `False` mit Warnung im Log, wenn ein `ConfigError` der eigenen Datei auftritt; der letzte gute Stand bleibt.
    - `async def watch(self) -> None` — alle `interval` s den Stempel `(st_mtime_ns, st_size)` oder `None` (Datei fehlt) der eigenen Datei und jeder Datei aus `current.config.include`; bei Änderung `reload()`; die Stempel werden auch nach einem `False` gespeichert (keine Wiederholung derselben Warnung alle 2 s). Fehler einer Runde werden geloggt, die Schleife läuft weiter.
    - `notices: list[str]` (seit dem Start, neueste zuletzt); `async def close(self) -> None` (stoppt alle Instanzen und schließt `search_all`).

**Ablauf von `reload()`:**
1. Eigene Datei laden; `read_includes` mit `current.included` als Vorgabe; `resolve`.
2. Für jede Spec: gleicher `fingerprint` wie im aktuellen Stand → **dieselbe Hülle** übernehmen. Sonst bauen (nicht starten). Ein Build-Fehler einer abgeleiteten Spec: Warnung, Quelle fällt weg; einer eigenen: `ConfigError` → `False`.
3. Werkzeuge vergeben, eigene Quellen zuerst, dann abgeleitete in Spec-Reihenfolge (`accept_tools`): Kollision einer eigenen → `ConfigError` → `False`; einer abgeleiteten → Quelle fällt mit Warnung weg. Ist `[search_all]` gesetzt, fällt eine abgeleitete Quelle namens `memory` mit Warnung weg (eine eigene bleibt `ConfigError`).
4. `TomlClients` bzw. das `access`-Callable für den neuen Stand bauen (doppelter Hash → `ConfigError` → `False`); unbekannte Namen in den Rechten jedes Principals (`resolve_rights(...).unknown`) als Warnung in den Stand.
5. **Auslaufen lassen:** Für jede Instanz des alten Stands, die im neuen nicht mehr vorkommt (geändert oder entfernt): `await guard.close(deadline=max(cap.timeout for cap in caps) + 2.0)`, dann `await source.stop()`. Bis dahin bleibt der alte Stand aktuell; seine übrigen Quellen arbeiten normal.
6. Neue Instanzen starten (`start()` kehrt sofort zurück), neuen `SearchAll` bauen, neuen Stand veröffentlichen. Der alte `SearchAll` wird geschlossen, sobald sein eigener `Guard` (gleiches Muster, um `search`) leer ist — im Hintergrund, `close()` wartet darauf.
7. Hinweise: je entfernte Quelle „`<name>` entfällt (`<origin oder 'own file'>`)“ und, falls Principals sie einzeln nennen, „…, freigegeben für hermes“. In `notices` und ins Log.

- [ ] **Step 1: Write the failing tests** (Builder über den Parameter `builders` mit `FakeSource`/`WhoAmISource`)

```python
async def test_guard_refuses_after_close_and_waits(): ...      # use() läuft; close() wartet; neues use() → SourceError "being reconfigured"
async def test_guard_cancels_after_deadline_and_awaits(): ...  # Handler schläft; close(deadline=0.05) bricht ab und kehrt erst nach Task-Ende zurück
async def test_guarded_job_task_counts_until_done(): ...       # Handler in eigenem Task gestartet, close() wartet auf ihn
async def test_unchanged_source_is_reused(tmp_path): ...       # gleiche Hülle nach reload; nicht neu gestartet
async def test_new_include_source_appears(tmp_path): ...       # spine.toml bekommt [wikis.x] → reload → "x" gestartet
async def test_removed_source_is_stopped_and_noticed(tmp_path):
    # notices == [f"team entfällt ({spine}), freigegeben für hermes"]
async def test_changed_source_drains_first(tmp_path):
    # Aufruf auf alter Instanz läuft (hold); Spec ändert sich; reload() wartet; neuer Aufruf auf den Namen → "being reconfigured";
    # Aufruf endet → alte stop() vor neuer start(); reload() gibt True; current zeigt die neue Instanz
async def test_broken_include_keeps_last_good(tmp_path): ...   # halb geschrieben → Quellen unverändert, Warnung im Stand
async def test_broken_own_file_keeps_last_good(tmp_path): ...  # reload() False, current unverändert
async def test_missing_include_at_start_starts(tmp_path): ...  # Live.start ok, Warnung; Datei erscheint → watch lädt sie
async def test_included_tool_collision_drops_included(tmp_path): ... # eingebundene Wiki "hindsight_pages" neben eigener "hindsight"
async def test_derived_build_error_is_a_warning(tmp_path): ... # Builder wirft für abgeleitete Spec → Quelle fehlt, Start ok
async def test_reloads_are_serialized(tmp_path): ...           # zwei reload() gleichzeitig → Builder je Name genau einmal
async def test_watch_picks_up_change(tmp_path): ...            # interval=0.05; Datei ändern; innerhalb 1 s neuer Stand
```

- [ ] **Step 2: Run** `rtk proxy uv run pytest tests/core/test_guard.py tests/core/test_stand.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement** `core/guard.py`, `core/stand.py`; `SearchAll` bekommt die Hüllen und einen eigenen `Guard` um `search`.
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `feat(stand): live state; sources drain behind a guard before they are replaced`

---

### Task 8: MCP-Server auf dem lebenden Stand

**Files:**
- Modify: `src/knowledge_proxy/interfaces/mcp/server.py`, `src/knowledge_proxy/interfaces/mcp/jobs.py` (Schlüssel), `tests/fakes.py` (`serve`)
- Test: `tests/interfaces/test_server.py`, `tests/interfaces/test_tickets.py`, `tests/interfaces/test_jobs.py` (anpassen), neu `tests/interfaces/test_live_server.py`

**Interfaces:**
- Consumes: `Live`, `Stand` (Task 7), `AccessStore`, `Principal`, `resolve_rights`, `CLIENT`, `GRANT` (Task 6), `CallLog`, `JobStore` (bestehend).
- Produces:
  - `def build_server(live: Live, access: Callable[[], AccessStore], call_log: CallLog, *, server: ServerConfig) -> FastMCP` — `access` liefert den aktuellen Zugangs-Speicher (für `kp serve`: `lambda: live.access`; Plan 16 gibt die Datenbank).
  - Aufruf-Log-Felder: `user`, `token` statt `client`.
  - Jobs, Warte-Zähler und `fetch_result` sind je **`(user, token)`** geschlüsselt (Token-Namen sind ab Plan 16 nur je Nutzer eindeutig).

**Verhalten:**
- Auth: ein `TokenVerifier`, der `access().verify(token)` aufruft; `AccessToken(token=…, client_id=principal.user, scopes=[], claims={"principal": principal})`. Keine Scopes an Werkzeugen.
- **Werkzeugliste je Anfrage:** ein `Provider` (FastMCP 4, `_list_tools`, `_get_tool`). Ohne Access-Token (`get_access_token() is None`, kommt pro Verbindung vor dem Handshake vor) liefert er `[]` bzw. `None`. Sonst aus `live.current` die Werkzeuge, deren Scope der Aufrufer hat (`<name>:read` ∈ `grant.read`, `<name>:write` ∈ `grant.write`); `memory_search_all`, wenn `search_all` gesetzt und `grant.read` nicht leer; `fetch_result`, wenn `principal.wait` gesetzt.
- **Werkzeug-Objekte** (`FunctionTool.from_function`, Beschreibung `"{purpose}\n\n{cap.description}"`, `timeout = cap.timeout + TIMEOUT_GRACE`, `output_schema=None`) werden in `server.py` zwischengespeichert, geschlüsselt nach Stand (`weakref.WeakKeyDictionary[Stand, dict[str, Tool]]`). Der Stand kennt FastMCP nicht.
- **Aufruf:** Die Werkzeug-Funktion nimmt beim Aufruf `stand = live.current` und holt die Fähigkeit **aus diesem Stand** über den Werkzeugnamen (nicht aus einer beim Bauen gebundenen Instanz); fehlt sie dort oder fehlt das Recht: `ToolError("unknown tool")`. Dann `_call` wie heute; die Hülle (Task 7) zählt am Handler. `CLIENT = principal.user`, `GRANT = resolve_rights(principal.bundles, stand.info)`.
- **Anleitung je Sitzung:** Der `FastMCP(...)`-Konstruktor bekommt eine Anleitung **ohne** Quellen (nur die festen Zeilen von `build_instructions`). Middleware `on_initialize` **und** `on_discover` ersetzen `instructions` im Ergebnis durch `build_instructions(stand.purposes(grant.read), search_all if grant.read else None)`.

- [ ] **Step 1: Write the failing tests**

```python
async def test_tools_follow_rights(tmp_path):        # hermes read=["alpha"] sieht alpha_echo, nicht beta_echo; Aufruf beta_echo → Fehler
async def test_instructions_list_only_readable_sources(tmp_path):
    # Standard-Client (discover) und Client(mode="legacy") (initialize): Text enthält "- alpha (trust: curated)", nicht "beta"
async def test_new_source_visible_on_next_list(tmp_path):   # Datei ändern, live.reload(); list_tools zeigt neues Werkzeug ohne Neuverbinden
async def test_removed_source_call_refused(tmp_path):
async def test_call_survives_swap(tmp_path):         # WhoAmISource(hold=True) läuft; Spec ändert sich; release → Ergebnis kommt; alte Instanz danach stopped
async def test_job_survives_swap(tmp_path):          # dasselbe mit wait-Client: Abholschein, Swap, fetch_result liefert das Ergebnis
async def test_right_on_missing_source_is_harmless(tmp_path):  # read=["ghost","alpha"]: Start ok, alpha nutzbar, Warnung im Stand
async def test_call_log_has_user_and_token(tmp_path):
async def test_fetch_result_only_for_wait_tokens(tmp_path):
async def test_jobs_are_per_user_and_token(tmp_path):  # zwei Principals mit Token-Namen "laptop" sehen nur ihre Jobs (Fake-AccessStore)
```

- [ ] **Step 2: Run** `rtk proxy uv run pytest tests/interfaces -v` — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `rtk proxy uv run pytest -q` — Expected: PASS (ganze Suite).
- [ ] **Step 5: Commit** `feat(mcp)!: tools, rights and instructions per request from the live state`

---

### Task 9: `kp serve`, `kp token new`, Beispiel-Config

**Files:**
- Modify: `src/knowledge_proxy/cli.py`, `config.example.toml` (neu schreiben), `tests/test_cli.py`, `tests/test_example_config.py`

**Interfaces:**
- Consumes: alles Vorige.
- Produces:
  - `async def serve(path: Path, *, env=None, builders=None, host: str | None = None, port: int | None = None) -> None` — **eine** Event-Loop für alles: `live = await Live.start(path, access=lambda s: TomlClients(s.config.clients), env=env, builders=builders)`, Task `live.watch()`, `mcp = build_server(...)`, `await mcp.run_http_async(transport="http", host=…, port=…, path="/mcp", show_banner=False)`; im `finally`: Watch-Task abbrechen, `await live.close()`. Die Jobs schließt der Server in seinem Lifespan, also vor `live.close()` (Reihenfolge wie heute). `host`/`port` überschreiben `[server]` (für Tests).
  - `cmd_serve` ruft `asyncio.run(serve(...))` und behält die SIGTERM-Behandlung von heute (nur im Hauptthread).
  - `kp token new <client>` gibt aus: Token (einmal), dann `[clients.<client>]`, `token_sha256 = "…"`, `read = []`.
  - `kp smoke` / `kp upstream diff|accept`: `load_config`, `read_includes`, `resolve`, `build_source` je Spec (Build-Fehler einer abgeleiteten Spec als Warnung), ohne `start()` (wie heute). Warnungen der Auflösung werden vor den Ergebnissen gedruckt.
  - `config.example.toml`: V2-Form wie Spec §5.2 (Beispiele mit `[wikis.facts]`, `[hindsight.mini]`, `[lightrag.books]`, Quellen `facts_wiki`, `hindsight`, `stories`, auskommentiertes `agent_wiki` mit `direct_write`, `include` auskommentiert, `[clients.hermes]`/`[clients.desktop]` mit `read` und `wait`, `[semantic]`, `[search_all]` wie heute). Die `purpose`-Texte von V1 bleiben wörtlich.

- [ ] **Step 1: Write the failing tests**

```python
def test_example_config_resolves():          # load_config(config.example.toml); resolve(cfg, []).specs-Namen == ["facts_wiki", "hindsight", "stories"]
def test_token_new_prints_v2_block(capsys):  # Ausgabe enthält "[clients.laptop]", 'read = []', keine "scopes"
def test_serve_refuses_broken_own_file(tmp_path, capsys):  # main(["--config", p, "serve"]) → Exit 1, "config error:" auf stderr
async def test_serve_end_to_end(tmp_path):
    # task = asyncio.create_task(serve(p, builders={"wiki": fake_builder}, port=<freier Port>)); Client listet Werkzeuge;
    # Datei ändern → nach watch (interval aus Live.start-Vorgabe über einen Test-Parameter verkürzen) neues Werkzeug; task.cancel()
```

- [ ] **Step 2: Run** `rtk proxy uv run pytest tests/test_cli.py tests/test_example_config.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement.** (`serve` reicht `interval` an `Live.start` durch; Vorgabe 2.0.)
- [ ] **Step 4: Run** `rtk proxy uv run pytest -q` — Expected: PASS, keine Warnungen (pytest `filterwarnings = error`).
- [ ] **Step 5: Manuell prüfen:** eigene lokale TOML mit `include` auf die `spine.toml` der lokalen Pipeline-V2-Testinstanz (nie Live-Banken), `kp serve`, `claude mcp add-json` gegen `127.0.0.1:<port>`, ein Werkzeug aufrufen; in der `spine.toml` eine Wiki hinzufügen → ohne Neustart erscheint sie nach erneutem Abrufen der Werkzeugliste. Ergebnis im Commit-Text festhalten.
- [ ] **Step 6: Commit** `feat(cli)!: kp serve on the live state; V2 example config`

---

### Task 10: Umbenennung in Thalamus

**Files:**
- Move: `src/knowledge_proxy/` → `src/thalamus/` (`git mv`), alle Importe `knowledge_proxy` → `thalamus` in `src/` und `tests/`
- Modify: `pyproject.toml` (`name = "thalamus"`, Skript `thalamus = "thalamus.cli:main"` statt `kp`, `packages = ["src/thalamus"]`), `uv.lock` (nur durch `uv lock`, Projektname), `Dockerfile` (Pfade, Entrypoint), `config.example.toml`, `src/thalamus/cli.py` (`prog="thalamus"`, Hilfetexte), `src/thalamus/core/config.py` (Vorgaben: `ServerConfig.name = "thalamus"`, Datei `thalamus.toml`, `THALAMUS_CONFIG`, `THALAMUS_DATA_DIR`), alle Tests, die diese Namen prüfen
- Test: die ganze Suite

**Interfaces:**
- Consumes: alles aus Task 1–9.
- Produces: Zuordnung aus Spec §5.15, wörtlich: Paket `thalamus`, CLI `thalamus`, MCP-Servername `thalamus`, Config `thalamus.toml`, Umgebungsvariablen `THALAMUS_CONFIG` und `THALAMUS_DATA_DIR`. Werkzeugnamen und `/mcp` bleiben.

- [ ] **Step 1: Write the failing tests**

```python
def test_cli_is_called_thalamus(capsys):      # main(["--help"]) → Ausgabe beginnt mit "usage: thalamus"
def test_server_name_default():               # ServerConfig().name == "thalamus"
def test_config_from_thalamus_env(tmp_path):  # load_config(None, env={"THALAMUS_CONFIG": str(p)}).path == p
def test_default_config_file_name(tmp_path, monkeypatch):  # ohne Pfad und Variable: ./thalamus.toml
def test_data_dir_from_thalamus_env(tmp_path):              # env THALAMUS_DATA_DIR → cfg.data_dir
```

- [ ] **Step 2: Run** `rtk proxy uv run pytest -q` — Expected: FAIL (die neuen Tests).
- [ ] **Step 3: Implement:** `git mv`, Importe ersetzen, Vorgaben ändern, `uv lock`. `KP_*` werden nicht mehr gelesen (keine Migrationshilfe). Die Repo-README und die Quellen-READMEs bekommen in Plan 17 ihren neuen Text; hier nur Befehls- und Paketnamen, wo sie in Code-Blöcken stehen, damit nichts auf ein fehlendes `kp` zeigt.
- [ ] **Step 4: Run** `rtk proxy uv run pytest -q` — Expected: PASS, keine Warnungen; `rtk proxy uv run thalamus --help` zeigt die Befehle.
- [ ] **Step 5: Commit** `refactor!: rename knowledge-proxy to Thalamus`

---

## Nicht in diesem Plan

Oberfläche, `kp app`, Datenbank, Wächter, Anbinde-Schnipsel (Plan 16); README, Windows-Hinweise in der Doku (Plan 17). Die README beschreibt bis Plan 17 noch V1; Task 9 ändert nur `config.example.toml`.

## Abweichungen und Entscheidungen bei der Umsetzung (2026-11-25)

Umgesetzt subagent-driven (Opus, Review nach jedem Task, Abschluss-Review mit einer Fix-Runde). Suite am Ende: 1094 passed, keine Warnungen. Gearbeitet auf `claude/knowledge-proxy-v2-spec-3bf0d1` statt `v2/develop`.

**Entscheidungen des Controllers (Rulings):**

- Ruling: work on the current branch claude/knowledge-proxy-v2-spec-3bf0d1 instead of creating v2/develop now — creating/switching branches in a worktree session is a side effect better done at finish with the user's OK; content identical — cost if wrong: one rename later.
- Task 2: implementer DONE_WITH_CONCERNS d71e1ea. Ruling: accept semantic_client(app.semantic, app.path.parent) in search_all.py and wiki/__init__.py — the base must reach the callers for the global constraint on relative token_file; cost if wrong: two one-line reverts.
- Task 5: implementer DONE_WITH_CONCERNS 057bf74 (12 failures via fakes.serve/registry, broken since Task 2, fixed in Task 8). Ruling: accept_tools over a Sequence is fine; Task 7 passes [source] — cost if wrong: one-line signature change.
- Task 6: implementer DONE_WITH_CONCERNS a5efbdb (13 access tests; same 12 serve-path failures). Ruling: write-implied read is not cut by the bundle's max_trust — a write grant is explicit and per name; cost if wrong: one filter line. Carry to Task 8: fakes.clients needs write (and max_trust) params; test_server.py:232 SearchAll scopes callback; server ClientRegistry hints.
- Task 8: implementer DONE_WITH_CONCERNS 38c4d98 (1051 passed, 8 failed = Task 9 files test_cli/test_example_config). Ruling: accept — those files belong to Task 9; cost if wrong: none (Task 9 must green them). Direct calls run the handler in their own task so a guard cancel ends only that request.
- Ruling (Task 9 step 5): manual check runs against a throwaway file:// wiki and fastmcp Client in the scratchpad, not via claude mcp add-json or the user's real pipeline instance — changing client configs is outside the worktree; cost if wrong: the user does the Claude check themselves.
- Task 10: implementer DONE_WITH_CONCERNS dae35d9 (suite 1074). Ruling: rename visible write identity (Thalamus <thalamus@localhost>, PR text) and branch prefix thalamus/; keep Basic-auth user kp: and .git/kp-synced (internal, side effects); README container/volume names → plan 17. Cost if wrong: small follow-up rename. Sent to implementer before review.
- Final review: With fixes (I1 wiki stop not quiet; I2 bad override downgraded). Ruling: M5 token-file content changes need a restart (as V1), spec §5.7 text adjusted by controller — cost if wrong: a later stamp+digest check. Fix wave dispatched (base e38f94f) with I1, I2, M1, M2, M6, M3, M4, T7 stamps, T8 message, M7 tests.
- Final: parked — trust = ["x"] (unhashable) in an own override → TypeError traceback at start instead of ConfigError (resolve.py:293) — Ruling: park; the start still refuses an invalid own file, only the message is ugly; reload keeps the last good Stand — cost if wrong: a 1-line isinstance check later.
- Final: parked — misplaced comment resolve.py:261 — Ruling: cosmetic.

**Offene Kleinigkeiten (bewusst aufgeschoben, Kandidaten für eine spätere Aufräumrunde):**

- Task 3: minor (deferred): provider=hindsight sink without hindsight key silently dropped; invalid-name warning for sinks that contribute nothing; strerror None cosmetic; German comment in test; indirect assert test_include 257.
- Task 4: minor (deferred, spec-relevant — fix in final wave): derived order is all-wikis-then-all-banks across files; spec §5.3 wants first file wins → loop per file (wikis then banks).
- Task 4: minor (deferred): disabled/dangling own sources skip static own-file checks; _absolute duplicates include.py token handling; expanduser reads HOME (docstring says no env access); Windows skip for ~user test; coverage gaps (_merge ValidationError branch, override of derived bank, own shadowing derived bank); silent cross-file bank dedup.
- Task 5: minor (deferred): redundant/stale cases in tests/sources/wiki/test_config.py (:70 stale comment, :75 dup, two github cases); test_registry copies GITLAB dict; tool_owners "x and x" message. Carry to Task 9: remove cli.py:54-56 dead import with type: ignore.
- Task 6: minor (deferred): ALL/INCLUDED spelled twice (make public in config, import in access); named source cut by max_trust gives no hint; unknown mixes missing and not-writable; fakes alias _clients; add test write+restrictive max_trust.
- Task 7: minor (deferred): notice order by set difference (use list comprehension); include stamps taken after the read (race window; stamp before read_includes); [semantic] check restarts hindsight/lightrag too (limit to wiki); instances built in a failing _prepare not stopped (TeiClient leak); thin SearchAll close test (sleep, no drain proof); own non-ConfigError build error at start keeps its type; stand.py 308 lines.
- Task 8: minor (deferred): fetch_result after guard cancel says "Error calling tool" (route via _result text); _Offer fails open on odd scope strings (fail closed; same test in stand.py:190); fakes.clients max_trust unused; import order test_isolation.py; server.py 415 lines (split LiveTools optional).
- Task 9: minor (deferred): config read twice (main + Live.start); jobs-then-live.close order not covered by an automated test; commented example blocks unchecked by a test. Accepted: example keeps container values (Dockerfile/README use it).
- Task 9: fix 2d42f9e (shared build_sources in registry; suite 1069). Re-review dispatched. Minor (deferred): own source named memory with [search_all] refused only in serve, not smoke.
- Task 9: complete (commits 38c4d98..2d42f9e, review clean). Minor (deferred): three blank lines test_registry.py:103.
- Task 10: minor (deferred): test names still say kp (lightrag test_source:163, wiki test_source:48); near-duplicate config tests; README local example file name (plan 17); two example comment lines >120 chars.
- Final: parked — trust = ["x"] (unhashable) in an own override → TypeError traceback at start instead of ConfigError (resolve.py:293) — Ruling: park; the start still refuses an invalid own file, only the message is ugly; reload keeps the last good Stand — cost if wrong: a 1-line isinstance check later.
- Final: parked — misplaced comment resolve.py:261 — Ruling: cosmetic.
