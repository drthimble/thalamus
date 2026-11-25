# Plan 18: Token-Rotation live, V2-Texte im Code Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ein rotierter Upstream-Token (auf der Seite Quellen neu eingefügt oder unter `/run/secrets` in place
getauscht) wirkt ohne Neustart; die Texte, die Nutzer aus dem Code sehen, sprechen V2 („Thalamus“, Nutzer,
Verbindung, Recht) statt V1 („the proxy“, client, `forge.api_url`, scope).

**Architecture:** Der lebende Stand (`core/stand.py`) beobachtet neben der eigenen und den eingebundenen Dateien
auch jede Token-Datei, die eine Quelle liest (ihr `token_file` und die `*_token_file` von `[semantic]`), mit
demselben Stempel aus Änderungszeit, Größe und Inode. Ein geänderter Stempel löst wie bisher ein Neuladen aus, und
eine Quelle wird nur übernommen, wenn neben dem Fingerprint auch die Stempel ihrer Token-Dateien gleich sind. Die
Seite Quellen braucht dafür nichts Eigenes: ihr Speichern lädt ohnehin neu. Der zweite Teil ändert nur Texte und
ihre Tests.

**Tech Stack:** Python 3.12+, pytest, asyncio. Keine neue Abhängigkeit.

**Spec:** `docs/superpowers/specs/2026-11-25-v2-oberflaeche-config-design.md` (§5.7 lebender Stand). Auftrag:
Abschnitt „Folgearbeit für einen späteren Code-Plan“ am Ende von `docs/superpowers/plans/2026-11-25-plan-17-doku.md`.
Abweichung von der Spec: §5.7 sagt „Token-Datei: nur Neustart“; dieser Plan macht sie live (Ruling unten).

**Branch:** `claude/plan-18-token-rotation` aus `origin/v2/develop` (`872beef`). Merge nach `v2/develop` und Push
nur nach Rückfrage.

## Global Constraints

- KISS, schlanker Code, keine Migrationshilfe. Kein neues Modul, wo eine Funktion in `core/stand.py` reicht.
- Ein Token-Wert erscheint nie in einer Meldung, einem Log oder einem Test-Assert auf Ausgabetext; Stempel ja,
  Inhalt nie (kein Digest des Inhalts im Speicher).
- `core/resolve.py` liest weiter keine Datei („Reads no file and no environment“); Stempel nimmt `core/stand.py`.
- `token_env` bleibt, wie es ist: Umgebungsvariablen ändern sich im laufenden Prozess nicht, dort bleibt der Neustart.
- Doku auf Englisch, Pläne auf Deutsch; Prosa in Markdown bei höchstens 120 Zeichen umbrechen, wo eine Zeile ohnehin
  neu geschrieben wird. `tests/test_docs.py` bleibt grün.
- Test-Lauf im Worktree: `rtk proxy uv run pytest -q`; git über `/usr/bin/git`. Commits enden mit
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Token-Datei halb geschrieben (in place: erst gekürzt, dann geschrieben)** → die Runde, die die leere Datei sieht,
   baut nicht (eigene Quelle: letzter guter Stand bleibt, Warnung; abgeleitete Quelle: übersprungen, Warnung); die
   nächste Runde sieht den neuen Stempel und baut mit dem fertigen Token. Test in Task 1
   (`test_token_file_that_appears_later_builds_the_source`, deckt „leer/fehlt → später da“ ab).
2. **Rotation mit gleich langem Token** (der Normalfall: gleiche Token-Art, gleiche Länge) → wird erkannt; atomares
   Ersetzen über den Inode, Schreiben in place über `st_mtime_ns`. Test in Task 1
   (`test_same_length_token_replaced_atomically_rebuilds`).
3. **Mehrere Quellen teilen eine Token-Datei** (alle Banken einer `[hindsight.*]`-Verbindung) → alle werden neu
   gebaut, keine bleibt mit dem alten Token. Test in Task 1 (`test_rotated_connection_token_rebuilds_every_user`).
4. **Unveränderte Token-Datei** → keine Quelle wird neu gebaut, kein Neuladen pro Runde (sonst ein Neuklonen alle
   2 s). Test in Task 1 (`test_unchanged_token_file_reuses_the_source`, plus der bestehende
   `test_watch_does_not_repeat_a_failed_reload`).
5. **Rotierter `[semantic]`-Token** (Embed/Rerank) → Wikis und `memory_search_all` lesen ihn neu, wie jede andere
   `[semantic]`-Änderung. Test in Task 1 (`test_rotated_semantic_token_rebuilds`).

---

## Entscheidung: wie ein rotierter Token übernommen wird (2–3 Wege geprüft)

| Weg | Seite Quellen | `/run/secrets` unter `serve` | Kosten |
|---|---|---|---|
| A: Stempel (mtime_ns, size, ino) jeder Token-Datei beobachten, Wiederverwendung nur bei gleichem Stempel | ja (Speichern lädt neu, Stempel neu) | ja (Watcher sieht den Stempel) | ein `stat` je Token-Datei alle 2 s; ~30 Zeilen in `stand.py` |
| B: Seite erzwingt nach dem Einfügen den Neubau der benannten Quelle | ja | **nein** | neuer Parameter durch `reload`/`_prepare`, eigener Pfad nur für die Seite |
| C: Digest des Inhalts im Fingerprint | ja | nur wenn der Watcher jede Token-Datei alle 2 s **liest** | Secrets dauernd lesen, Hash des Tokens im Speicher |

**Gewählt: A.** Deckt beide Fälle mit einem Mechanismus ab, den der Watcher für die Config-Dateien schon hat; B löst
den Betriebsfall nicht, C liest Secrets im Takt. Der Inode kommt in den Stempel (für alle beobachteten Dateien), weil
ein rotierter Token meist gleich lang ist und die Seite atomar ersetzt (neuer Inode); in place geschriebene Dateien
fängt `st_mtime_ns`. Nebeneffekt: eine Token-Datei, die beim Start fehlte, baut ihre Quelle, sobald sie erscheint.

---

## Dateien

| Datei | Verantwortung |
|---|---|
| `src/thalamus/core/stand.py` | Stempel mit Inode; `token_files`; `Stand.stamps`, `Stand.watched()`; Wiederverwendung prüft Token-Stempel |
| `src/thalamus/core/resolve.py` | nur der Kommentar an `SourceSpec.fingerprint` |
| `tests/core/test_stand.py` | Rotation, gemeinsame Datei, `[semantic]`, unverändert, später erscheinend |
| `tests/interfaces/web/test_sources_edit.py` | erneut eingefügter Token wirkt ohne Neustart |
| `README.md`, `config.example.toml` | Neustart-Hinweise für Token-Dateien streichen |
| `src/thalamus/sources/wiki/{forge,check,write}.py`, `core/connections.py`, `sources/hindsight/{capabilities,config}.py`, `core/source.py`, `core/access.py`, `core/capability.py` | V2-Texte |
| `src/thalamus/sources/wiki/README.md` + Tests der Texte | zitieren die neuen Texte |

---

### Task 1: Token-Dateien im lebenden Stand beobachten

**Files:**
- Modify: `src/thalamus/core/stand.py` (`Stamp`, `_stamp`, `Stand`, `_Draft`-Nutzung, `Live._stamps`,
  `Live._prepare`, `Live._reusable`, `Live._reload`, `Live.watch`, Modul-Docstring)
- Modify: `src/thalamus/core/resolve.py:58-59` (Kommentar an `fingerprint`)
- Test: `tests/core/test_stand.py`

**Interfaces:**
- Produces:
  - `Stamp = tuple[int, int, int] | None` — `(st_mtime_ns, st_size, st_ino)`; `None`: fehlt oder unlesbar.
  - `token_files(spec: SourceSpec, config: AppConfig) -> tuple[Path, ...]` (Modulebene, `stand.py`): `Path` des
    `token_file` im Abschnitt der Spec (schon absolut, aus `resolve`), dann, wenn `config.semantic` gesetzt ist, jedes
    `embed_token_file`/`rerank_token_file` daraus, relativ zu `config.path.parent` (wie `semantic_client` es liest:
    `base / value`, ohne `expanduser`). Reihenfolge stabil, ohne Duplikate.
  - `Stand.stamps: Mapping[Path, Stamp]` — neues Feld: die Stempel der eigenen Datei, der eingebundenen Dateien und
    aller Token-Dateien, genommen **vor** dem Lesen (das ist der bisherige `draft.seen`, um die Token-Dateien erweitert).
  - `Stand.watched(self) -> tuple[Path, ...]` — `config.include` plus die Token-Dateien aller `specs` (über
    `token_files`), ohne Duplikate. Die eigene Datei fügt `Live._stamps` wie bisher selbst hinzu.
- Verhalten: `_reusable(previous, spec, config, stamps)` ist wahr nur, wenn wie bisher Fingerprint und
  `config.semantic` gleich sind **und** für jede Datei aus `token_files(spec, config)` gilt
  `previous.stamps.get(path) == stamps[path]`. `watch()` vergleicht `self._stamps(self.current.watched())` mit
  `self._seen`; `_reload` nimmt `seen = self._stamps(previous.watched())`.

- [ ] **Step 1: Fake-Builder liest den Token, Tests schreiben**

In `tests/core/test_stand.py`: `Builders.build` merkt sich je Bau den gelesenen Token,
`self.tokens.setdefault(name, []).append(Path(f).read_text().strip() if (f := section.get("token_file")) else None)`
(`self.tokens: dict[str, list[str | None]] = {}` in `__init__`); eine fehlende oder leere Datei wirft im Fake
`ConfigError(f"source {name!r}: token missing")` wie der echte Builder. Neue Tests (eigene Datei mit `include = []`
reicht, Token-Datei unter `tmp_path / "secrets"`; Hilfsfunktion `rotate(path, value)` schreibt atomar per Temp-Datei
und `os.replace`):

```python
async def test_rotated_token_file_rebuilds_on_watch(tmp_path, fake, started):
    # own wiki connection with token_file = "secrets/facts" (relative), source alpha on it; token "tok-old"
    live = await started(own, watch=True, interval=0.02)
    (tmp_path / "secrets" / "facts").write_text("tok-newer", encoding="utf-8")  # in place, other length
    await until(lambda: fake.tokens["alpha"] == ["tok-old", "tok-newer"])
    assert fake.instances["alpha"][0].stopped and live.current.sources["alpha"].started

async def test_same_length_token_replaced_atomically_rebuilds(tmp_path, fake, started):
    # as above; rotate(secret, "tok-new") (same length as "tok-old")
    await until(lambda: fake.tokens["alpha"] == ["tok-old", "tok-new"])

async def test_unchanged_token_file_reuses_the_source(tmp_path, fake, started):
    live = await started(own)
    assert await live.reload()
    assert fake.built.count("alpha") == 1  # a reload without change builds nothing anew

async def test_rotated_connection_token_rebuilds_every_user(tmp_path, fake, started):
    # one [hindsight.mini] with token_file, two sources (banks a, b) on it, one wiki source without token
    rotate(secret, "tok-two")
    assert await live.reload()
    assert fake.tokens["a"][-1] == fake.tokens["b"][-1] == "tok-two"
    assert fake.built.count("w") == 1  # the source without a token file carries over

async def test_token_file_that_appears_later_builds_the_source(files, fake, started):
    # Spine's wiki `team` gets token_file = "team-token" (relative to spine.toml), the file missing at start
    live = await started(files[0], watch=True, interval=0.02)
    assert "team" not in live.current.sources  # derived: skipped with a warning
    (files[1].parent / "team-token").write_text("tok-team", encoding="utf-8")
    await until(lambda: "team" in live.current.sources)

async def test_rotated_semantic_token_rebuilds(tmp_path, fake, started):
    # [semantic] with embed_url and embed_token_file = "secrets/embed"; wiki source alpha without own token
    rotate(embed, "emb-new")
    assert await live.reload()
    assert fake.built.count("alpha") == 2
```

Plus: in `test_watch_does_not_repeat_a_failed_reload` ändert sich nichts; er muss grün bleiben (eine kaputte eigene
Datei wird einmal versucht, nicht jede Runde).

- [ ] **Step 2: Tests laufen lassen, sie schlagen fehl**

Run: `rtk proxy uv run pytest tests/core/test_stand.py -q`
Expected: die neuen Tests FAIL (Token-Stempel werden nicht beobachtet; `fake.tokens` hat nur einen Eintrag bzw.
`team` erscheint nicht), alle alten PASS.

- [ ] **Step 3: Implementieren in `src/thalamus/core/stand.py`**

`_stamp` gibt `(stat.st_mtime_ns, stat.st_size, stat.st_ino)`. `Live._stamps(paths, known=None)` nimmt statt
`include` beliebige Pfade (die eigene Datei bleibt vorn). `_prepare`: Stempel der eigenen und eingebundenen Dateien
wie bisher vor `read_includes`; nach `resolve` und **vor** `build_sources` die Stempel aller
`token_files(spec, config)` hinzunehmen (bekannte aus `seen` übernehmen, fehlende jetzt nehmen); dieses Dict ist
`draft.seen` und `stand.stamps`. `reuse` reicht es an `_reusable` weiter. Docstrings von Modul, `watch` und
`_reusable` nennen die Token-Dateien; der Kommentar an `SourceSpec.fingerprint` in `resolve.py` sagt: der Inhalt
einer Token-Datei steht nicht drin, `core/stand.py` vergleicht ihren Stempel.

- [ ] **Step 4: Tests laufen lassen**

Run: `rtk proxy uv run pytest tests/core -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
/usr/bin/git add src/thalamus/core/stand.py src/thalamus/core/resolve.py tests/core/test_stand.py
/usr/bin/git commit -m "feat: take over a rotated token file without a restart"
```

---

### Task 2: Seite Quellen und Doku

**Files:**
- Test: `tests/interfaces/web/test_sources_edit.py`
- Modify: `README.md` („Live changes“ ~Z. 242–244, Härtungs-Checkliste Z. 464, 471–472, 506–508, „Operations notes“
  „Upstream tokens“ Z. 560), `config.example.toml:7-8`

**Interfaces:**
- Consumes: Verhalten aus Task 1 (Speichern → `live.reload()` → Quelle mit geändertem Token-Stempel wird neu gebaut).

- [ ] **Step 1: Test schreiben**

```python
async def test_token_pasted_again_takes_effect_at_once(make_web, login, post):
    read: list[str | None] = []

    def build(name, section, app):
        read.append(optional_secret(section, "token", f"source {name!r}"))
        return FakeSource(name, purpose=section["purpose"])

    builders = {"wiki": build, "hindsight": build, "lightrag": build}
    state, client, path = await _open(make_web, login, builders=builders)
    for token in ("tok-first", "tok-again"):  # same length: only the stamp tells them apart
        r = await post(client, "/sources/source/hs", {**HS, "token_mode": "paste", "token_value": token})
        assert r.status_code == 303
    assert read[-1] == "tok-again"
    assert state.live.current.sources["hs"] is not None
```

- [ ] **Step 2: Test laufen lassen**

Run: `rtk proxy uv run pytest tests/interfaces/web/test_sources_edit.py -q`
Expected: PASS (Task 1 liefert das Verhalten; der Test hält es für die Seite fest). Schlägt er fehl, ist das ein
Befund zu Task 1, kein Grund für Seitencode.

- [ ] **Step 3: Doku anpassen**

- „Live changes“: Der Absatz am Anfang nennt neben eigener und eingebundener Datei „every token file a source reads“.
  Die Ausnahme lautet nur noch: `[server]` wirkt beim nächsten Start; ein Token aus einer Umgebungsvariable
  (`*_env`) ebenso. Neuer Punkt: new content in a token file (same path, also a token pasted anew on the page
  Sources, also a key rotated under `/run/secrets`) rebuilds the sources that read it, within the 2 s round; a
  token file of `[semantic]` counts as a change of `[semantic]`.
- „Operations notes“, „Upstream tokens“: new content in the same token file takes effect within 2 s (see „Live
  changes“); a token from an environment variable at the next start.
- Härtungs-Checkliste: Hindsight (Z. 464) und LightRAG (Z. 471–472): „then put the new key in Thalamus's token file
  (taken over live; restart only if it comes from an environment variable)“; „Rotation and leak check“
  (Z. 506–508): „Upstream tokens that ever sat in a client rotated (token files are taken over live, `*_env` needs a
  restart)“.
- `config.example.toml:7-8`: „… while it runs, without a restart, and so does new content in a token file; only
  [server] and tokens from environment variables need one.“ (≤ 120 Zeichen je Zeile.)

- [ ] **Step 4: Suite der Doku und Beispiel-Config**

Run: `rtk proxy uv run pytest tests/test_docs.py tests/test_example_config.py tests/interfaces/web -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
/usr/bin/git add tests/interfaces/web/test_sources_edit.py README.md config.example.toml
/usr/bin/git commit -m "docs: rotated token files take effect live"
```

---

### Task 3: V2-Texte im Code

**Files:**
- Modify: `src/thalamus/sources/wiki/forge.py:76`, `src/thalamus/sources/wiki/check.py:84`,
  `src/thalamus/sources/wiki/write.py:217` und `:376`, `src/thalamus/core/connections.py:85`,
  `src/thalamus/sources/hindsight/capabilities.py:179`, `src/thalamus/sources/hindsight/config.py:24`,
  `src/thalamus/core/source.py:76`, `src/thalamus/core/access.py:45`, `src/thalamus/core/capability.py:19`
  (Kommentar an `scope`), `src/thalamus/sources/wiki/README.md` Z. 181, 204, 226
- Test: `tests/sources/wiki/test_forge.py:71`, `tests/sources/wiki/test_check.py:123`,
  `tests/sources/wiki/test_write.py:352` und `:572`, `tests/sources/hindsight/test_capabilities.py:272`,
  `tests/core/test_connections.py:74` (den scp-artigen `repo_url`: `match="Thalamus clones over http"` ergänzen)

**Interfaces:** keine neuen; nur Texte. `Capability.scope` bleibt als Feldname (Rechte-Prüfung, `SourceInfo` und
die Doku nutzen ihn); nur seine Beschreibung ändert sich.

Exakte neue Texte:

| Stelle | neu |
|---|---|
| `forge.py:76` | `forge API not usable ({type}); check the wiki connection's forge and web_url, and the token` |
| `check.py:84` | `managed by {managed_by}: Thalamus does not write here; set mode = "read"` |
| `write.py:376` | `{name} is managed by {managed_by}; Thalamus does not write to it` |
| `write.py:217` | `Proposed by user \`{user}\` through Thalamus.` (Parameter von `_pr_body` heißt `user`) |
| `connections.py:85` | `repo_url must be an http(s):// or file:// address: Thalamus clones over http(s) only` |
| `hindsight/capabilities.py:179` | `(setting sources_max_tokens={…})` statt `(proxy setting …)` |
| `hindsight/config.py:24` | `Time limit of the orienting reflect of an explore; its follow-up recalls use timeout.` |
| `core/source.py:76` | `` tools are `<name>_<verb>`; a tool's `scope` is `<name>:read` or `<name>:write`, the right it needs. `` |
| `capability.py:19` | `# the right a call needs: "<source>:read" or "<source>:write"; "" for memory_search_all (it checks each source's right)` |
| `core/access.py:45` | `# offers a tool that needs the right to write (`<name>:write`)` |

- [ ] **Step 1: Tests auf die neuen Texte umstellen** (die vier Asserts oben, `test_capabilities.py:272` auf
  `"setting sources_max_tokens=4096"` mit `"proxy" not in message`, neuer bzw. ergänzter Assert für
  `connections.py`).

- [ ] **Step 2: Tests laufen lassen, sie schlagen fehl**

Run: `rtk proxy uv run pytest tests/sources/wiki tests/sources/hindsight tests/core -q`
Expected: die geänderten Asserts FAIL.

- [ ] **Step 3: Texte ändern** (Tabelle oben; Commit-Trailer `Client: <user>` und Branch `thalamus/<user>/…` bleiben:
  `history` liest den Trailer aus alten Commits). Wiki-README Z. 181, 204, 226 zitieren die neuen Texte.

- [ ] **Step 4: Rest-Check und Suite**

Run: `grep -rnE "\"[^\"]*\b(the proxy|proxy setting)\b|forge\.api_url|Proposed by client" src/thalamus --include='*.py'`
Expected: keine Treffer.
Run: `rtk proxy uv run pytest -q`
Expected: PASS, keine Warnungen.

- [ ] **Step 5: Commit**

```bash
/usr/bin/git add -A src/thalamus tests
/usr/bin/git commit -m "fix: user-facing texts in V2 terms"
```

---

### Task 4: Abschluss

- [ ] **Step 1:** Ganze Suite: `rtk proxy uv run pytest -q` → PASS, Zahl der Tests notieren.
- [ ] **Step 2:** Abschnitt „Abweichungen und Entscheidungen bei der Umsetzung“ an diesen Plan anhängen: Rulings
  aus den Reviews, Suite-Zahl, Abweichung von Spec §5.7, offene Kleinigkeiten.
- [ ] **Step 3:** Commit `docs(plan): plan 18 rulings`.

---

## Entscheidungen dieses Plans (Claude, zum Prüfen beim Lesen)

- Weg A (Stempel) statt Seiten-Neubau oder Inhalts-Digest; Begründung in der Tabelle oben.
- `st_ino` in den Stempel aller beobachteten Dateien, nicht nur der Token-Dateien (ein Stempeltyp, ein `_stamp`).
- Eine rotierte `[semantic]`-Token-Datei baut jede Quelle neu, wie jede `[semantic]`-Änderung heute; feiner wäre
  „nur Wikis“, aber die README sagt seit Plan 17 „a change of `[semantic]` counts as a change of every source“.
- PR-Text nennt den Nutzer; Commit-Trailer `Client:` bleibt (vorhandene Historie, `history` liest ihn).
- Zusätzlich zur Liste aus Plan 17 gefunden und mit erledigt: `connections.py:85` („the proxy clones“) und
  `hindsight/capabilities.py:179` („proxy setting“). Die Kontextvariable `CLIENT` bleibt (intern).

## Nicht in diesem Plan

- Die übrigen aufgeschobenen Kleinigkeiten aus Plan 15/16/17 (Wächter `kp`, Purpose von `agent_wiki`,
  tomlkit-Layout, `grep -rn lightrag`).
- Live-Übernahme eines Tokens aus einer Umgebungsvariable (geht im laufenden Prozess nicht).

## Abweichungen und Entscheidungen bei der Umsetzung (2026-11-25)

Umgesetzt subagent-driven (alle Subagenten Opus, Review nach jedem Task, Abschluss-Review über den ganzen Branch mit
einer Fix-Runde, deren Re-Review sauber war). Der Nutzer gab vor dem Start „Feuer frei“; der Plan lief ohne
Freigabe-Pause. Suite am Ende: 1342 passed, keine Warnungen (vorher 1331). Branch `claude/plan-18-token-rotation` aus
`v2/develop` (`872beef`); Merge und Push stehen aus (nur nach Rückfrage).

**Abweichung von der Spec:** §5.7 sagt „Änderungszeit und Größe“ und „Token-Dateien werden nicht beobachtet, neuer
Inhalt erst nach einem Neustart“. Jetzt: der Stempel ist `(st_mtime_ns, st_size, st_ino, st_ctime_ns)`, und jede
Token-Datei, die eine Quelle liest (ihr `token_file`, dazu die `*_token_file` von `[semantic]`), wird beobachtet; ein
neuer Inhalt baut die Quellen, die sie lesen, in der nächsten 2-s-Runde neu. `token_env` braucht weiter einen Neustart.
Die Spec bleibt unverändert (wie in Plan 17: die Pläne halten die Abweichungen fest).

**Entscheidungen des Controllers (Rulings):**

- Task 1: `Stand.watched()` liefert die Schlüssel von `Stand.stamps` (eigene Datei, eingebundene Dateien, jede
  Token-Datei einer aufgelösten Spec, ob gebaut oder nicht) statt „Includes plus Token-Dateien gebauter Specs“: die
  Token-Datei einer übersprungenen Quelle muss beobachtet bleiben, und `_seen` muss dieselben Schlüssel haben wie die
  nächste Runde, sonst lädt der Watcher jede Runde neu. Ein Test hält das fest (`team` wird bei fehlender Datei über
  mehrere Runden nur einmal gebaut). `_Draft.seen` fiel als Alias weg.
- Task 2: das nichtssagende `is not None` im Seitentest entfiel; der Test prüft stattdessen, dass das zweite Einfügen
  nur `hs` neu baut.
- Abschluss-Review, vier wichtige Befunde in einer Fix-Runde: ein NUL-Byte in einem eingebundenen `token_file` ließ
  `os.stat` mit `ValueError` den Start abbrechen (Regression der Regel „eine eingebundene Datei stoppt Thalamus nie“;
  jetzt `None`-Stempel, Quelle übersprungen); ein nicht-String `*_token_file` in `[semantic]` gab `TypeError` statt
  des `[semantic]`-Fehlers; `st_ctime_ns` kam in den Stempel, damit ein `chmod`/`chown` (Token-Datei lesbar gemacht)
  erkannt wird; ein `log.info("reloaded: rebuilt …")` je Umschaltung mit neu gebauten Quellen (nur Namen), damit die
  Live-Prüfungen unten etwas zu sehen haben. Dazu Kleinigkeiten derselben Runde: README „is picked up within 2 s“
  (die Quelle drained zuerst), kurze Form des Hinweises „temp file + rename“, „mount the folder, not single files“,
  Docstrings von `token_files` und `serve`, `docs/extending.md` (nur `token_file` und `[semantic]`s
  `*_token_file` live, `token_env` beim nächsten Start; der Fixer korrigierte damit eine falsche Vorgabe des
  Controllers), Kommentar-Sweep „the proxy“ → Thalamus, Hindsight-Beschreibung „use the source's timeout“.
- Bleiben bewusst: ein zusätzliches Leer-Neuladen, wenn sich die Menge der beobachteten Dateien während eines langen
  Drains ändert; ein eingefügter Token, der schon geschrieben ist, wenn danach das Ersetzen der Config scheitert
  (selten, die Seite meldet „not written“); „client identity“/„authenticated client“ in `search_all.py` und
  `write.py` (dort ist der MCP-Aufrufer gemeint); die lokale Variable `hint` in `forge.py` (hält die Zeile ≤ 120);
  eine rotierte `[semantic]`-Token-Datei baut auch Hindsight und LightRAG neu (wie jede `[semantic]`-Änderung).
- Planfehler: das Rest-`grep` in Task 3 Step 4 trifft mit `forge\.api_url` auch den legitimen Code
  `sources/wiki/__init__.py` (`config.forge.api_url`); kein offener Befund.

**Zu prüfen im Betrieb (Nutzer):** auf dem Mini unter Apple Container eine Token-Datei per Umbenennen rotieren
(Ordner-Mount `/run/secrets`) und im Log `reloaded: rebuilt <quelle>` sehen; dabei prüfen, dass der Mount stabile
Inode- und ctime-Werte liefert (sonst stünde die Zeile jede Runde im Log).

**Offen, außerhalb dieses Plans:** ruff/mypy sind nicht in der venv; `tests/sources/wiki/test_index.py::
test_a_dropped_index_closes_its_database` flackert gelegentlich (ungeschlossener Socket-Transport, vom Branch
unberührt).
