# Übergabe: knowledge-proxy (Stand 2026-10-06, nach Plan 1b)

Für die nächste Session. Specs: `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md`,
`docs/superpowers/specs/2026-10-06-slow-tool-tickets-design.md`. Pläne in Reihenfolge:
`docs/superpowers/plans/2026-10-06-plan-1b-slow-tool-tickets.md`, dann
`2026-10-05-plan-2-wiki-source.md`, dann `2026-10-05-plan-3-wiki-format-v2.md`.

## Nächste Schritte

1. **Plan 1b ist umgesetzt, gemergt und gepusht**; danach ein unabhängiges Review mit Aufräum-Branch
   `chore/lean-drift-and-tests` (**227 passed**). Vor Plan 2 den Abschnitt „Unabhängiges Review und
   beschlossene Kürzungen“ unten lesen: Er ändert Plan 2 und 3 und listet das offene Test-Aufräumen
   (erst das, dann Plan 2).
2. Danach **Plan 2** (Wiki-Quelle), dann **Plan 3** (Format v2, Validator, Migration). Beide
   setzen Plan 1b voraus (Plan 1b verschiebt `PositiveDuration` in den Core; Plan 2 Task 1 ist
   darauf angepasst). Beide enden mit einem manuellen Task für den User (Plan 2 Task 13:
   Forgejo-Token und Header-Form, Suchqualität, `kp smoke` im Container; Plan 3 Task 10: Migration
   des Facts-Wikis als PR).
3. Merges nach `main` macht der User im Haupt-Checkout (Sessions dürfen ihn nicht anfassen), Push
   nach Forgejo nach Rückfrage. Für manuelle Tests `kp serve` in Terminal.app starten, nicht aus
   einem Worktree in der IDE.
4. Offen aus Plan 1: `kp upstream diff hindsight` nach dem nächsten ohnehin fälligen
   Hindsight-Neustart (erwartet Exit 0).

## Unabhängiges Review und beschlossene Kürzungen (2026-10-06)

Zwei unabhängige Reviews (Tests per Mutationstest, Komplexität gegen Problem und Pläne 2/3). Urteil:
Tests überwiegend gut (25 von 29 Mutationen gefangen), Architektur trägt Plan 2 ohne Umbau, größter
Überhang war die Drift-Erkennung. Umgesetzt im Branch `chore/lean-drift-and-tests`:
- **Drift schlank:** stündliche Prüfung und Hinweis `upstream_drift` bleiben (jetzt auch für
  fehlende Tools); kein Ausblenden von Tools mehr, `Source.start()` ohne `disable`, kein `LockError`,
  keine Info zu neuen Tools/Versionen; der Lock pinnt nur die genutzten Tools (16 → 2). Ertrag
  bescheiden (Python −31 Zeilen, Lock −470); Plan 2 ist angepasst (`start(self)`).
- **Vier Testlücken geschlossen** (Call-Log ohne Ergebnisse, harter Tool-Timeout ohne `wait`,
  generischer Upstream-Fehlertext, `max_jobs == max_running_jobs`).

**Offen, später (vom User als wichtig markiert): Test-Aufräumen** aus dem Test-Review, ohne
Schutzverlust (~10–12 Tests, ~100 Zeilen; Suite ~10 s → ~6–7 s):
- streichen: `tests/test_package.py` (Versionsliteral); `test_auth.py::test_hash_token_is_sha256_hex`;
  `test_registry.py::test_fake_source_echo` (testet den Testhelfer); `test_server.py::test_unknown_token_is_rejected`
  (⊂ `test_requests_without_a_valid_token_get_401`); `test_source.py::test_build_fails_without_token`
  (⊂ `test_build_token_error_names_the_source`); `test_upstream.py::test_short_flattens_and_caps`
  (privater Helfer);
- zusammenlegen: `test_capabilities.py::test_degraded_notice_is_plain` in den Fall `reflect-error`;
  `test_drift.py::test_lock_roundtrip` mit `…write_lock_is_atomic…`; die Smoke-Tests in
  `test_source.py` (ein Fake-Server, mehrere Aufrufe); `test_cli.py::test_smoke_without_sources_fails`
  in `test_smoke_exit_codes`;
- `test_tickets.py`: Teilstrings statt exakter Texte (`"unknown or expired job"`, `"too many running jobs"`,
  `"timed out"`); den exakten Abholschein-Text nur in `test_render.py` prüfen;
- Sleeps kürzen (Marge ≥ 2–3×): `test_upstream.py` (`test_slow_call_within_its_own_limit_succeeds`,
  `test_call_deadline_is_enforced`: 1,0 → 0,3 s, Timeouts 0,5 → 0,1 s), `test_capabilities.py`
  (`test_reflect_may_take_longer_than_the_base_timeout`, `test_explore_waits_for_a_reflect_slower_than_the_base_timeout`,
  Fallback-Fall `timeout` 2,0/0,5 → 0,6/0,2 s);
- optional: `FakeSource` aus `core/source.py` nach `tests/` verschieben, totes `threading.Lock` in
  `core/observability.py` entfernen.

**Für Plan 2 beschlossen** (als Abweichung umsetzen, mit Review):
- git-Fixture der Tests: Remote einmal pro Modul bauen, pro Test kopieren (spart ~8–9 s).
- Geprüft und **verworfen** (Plan-Code bleibt): Clone-Übernahme streichen (ohne sie ist das Wiki nach
  einem Neustart bei nicht erreichbarem Forgejo `unavailable` statt mit altem Stand, Spec §9.1);
  TEI nacheinander statt `max_concurrent` (die Grenze schützt den mit Hindsight geteilten TEI auch
  bei gleichzeitigen Suchen); Embeddings synchron (die erste Suche nach einer Änderung würde mit dem
  CPU-TEI bis zu 120 s blockieren).

**Für Plan 3 beschlossen** (als Abweichungen umsetzen, mit Review):
- Migrationsskript als Wegwerf-Werkzeug: Trockenlauf und `check_ready` bleiben (schützt eine
  Arbeitskopie mit ungesicherten Änderungen), die Testdatei des Skripts entfällt; nach dem Merge
  der Migration Skript und `facts-wiki-schema.toml` löschen.
- `review_overdue` nicht zur Laufzeit: ein Satz im `purpose` des Wikis statt Kopplung der Quelle an
  den Validator.
- Bleibt: `--changed-since`, JSON-Ausgabe, Schema-Fragmente.

**Testzahlen:** Basis jetzt 227. Die Gesamtzahlen in Plan 2/3 (351, 408) und die Zählung von
`tests/core/test_config.py tests/sources/hindsight` in Plan 2 Task 1 Step 5 (`117`) stimmen dadurch
nicht mehr exakt; Abweichungen in den Zählungen sind erwartet, rot/grün pro Test zählt.

## Stand Plan 1b (2026-10-06)

- Umgesetzt mit `superpowers:subagent-driven-development` wie unter „Arbeitsweise“; jeder Task mit
  Spec-Review (haiku) und Code-Review (sonnet, Opus für `jobs.py` und `server.py`), dazu ein
  Abschluss-Review des ganzen Branches. Review-Fixes sind Folge-Commits; der Plan hat den Abschnitt
  „Abweichungen nach Review“, die Slow-Tool-Spec folgt dem Code.
- Wichtigste Abweichung: Aufrufe, die noch innerhalb von `wait` laufen, zählen gegen
  `max_running_jobs` (sonst kamen parallele Aufrufe alle durch). Auch schnelle Aufrufe eines
  Clients mit `wait` zählen, solange sie laufen.
- Testzahlen: Plan 1b endet bei 228 statt 226 (2 Tests aus Review-Fixes). Die Gesamtzahlen in
  Plan 2 (`351`) und Plan 3 (`408`) sind nachgezogen; die Zahlen pro Datei ändern sich nicht.
- Task 6 (User): Claude Desktop bekommt ein eigenes Token (`[clients.desktop]`, `wait = "40s"`),
  Claude Code wird nativ per HTTP mit `"timeout": 600000` angebunden. Nach dem Merge im
  Haupt-Checkout, `kp serve` in Terminal.app.
- Task 6 (2026-10-06): Claude Desktop mit Client `desktop` bestätigt (Abholschein nach 40 s,
  erneuter Schein beim Abholen, Abschlusszeile, Fehlertext durchgereicht, Jobliste). Den
  Claude-Code-Teil hat der User ausgelassen und so akzeptiert. Befund: `hindsight_reflect` braucht
  mit dem CPU-Reranker über 120 s (Default `reflect_timeout`); Hermes geht direkt mit 300 s.
  Vorschlag für die lokale Config: `reflect_timeout = "280s"` (unter Hermes' 300 s), nicht umgesetzt;
  der Reranker zieht später um.
- Bewusst offen: Ablauf nach `job_ttl` wird erst beim nächsten Zugriff desselben Clients geprüft
  (ein untätiger Client hält Ergebnisse bis dahin im Speicher, höchstens bis zum Neustart).

## Abholschein (Plan 1b), Entscheidungen vom 2026-10-06

- Clients mit `wait` (pro Client, z. B. Claude Desktop `wait = "40s"`) bekommen nach `wait` einen
  menschenlesbaren Abholschein mit Kurzcode; `fetch_result(job)` holt ab, `fetch_result()` listet
  eigene Jobs. Grenzen global in `[server]`: `job_ttl` (1 h), `max_running_jobs` (3), `max_jobs` (20).
  Nur im Arbeitsspeicher.
- Warum kein Standard: Probe mit `mcp-remote` 0.14.3 zeigte, dass weder Claude Desktop
  (`claude-ai`) noch der Code-Tab MCP-Tasks anbieten und `tools/call` keinen `progressToken` trägt.
  Claude Code nativ per HTTP braucht den Abholschein nicht (`timeout` pro Server, z. B. 600000;
  eigenes Hintergrund-Verschieben nach 2 min). Hermes auch nicht (`timeout: 300` in
  `~/.hermes/config.yaml`; keine Tasks/Progress laut Doku).
- Job-Speicher so geschnitten, dass später ein MCP-Tasks-Adapter ohne Worker darauf passt.

## Befund aus Task 15 (2026-10-06)

- Vertrag stabil (`kp upstream diff` → Exit 0 nach `accept`); Hindsight deklariert für `recall`
  und `reflect` nur das generische `output_schema` `{"type": "object", "additionalProperties": true}`.
- `kp smoke` scheiterte am 30-s-Timeout: Hindsights `recall` (Budget `low`) braucht ~30 s, weil
  TEI auf der CPU läuft (Rerank ~0,65 ms pro Token). Entscheidung des Users: Design nicht an den
  langsamen Reranker anpassen, nur Defaults: Hindsight-`timeout` 60 s (Commit `484b4b7`), Plan 2
  `rerank_candidates = 20`, `rerank_max_chars = 1000` (Commits `fa32b7e`, `c247b25`). Der Reranker
  zieht später auf schnellere Hardware um; dann nur die Werte erhöhen.
- Smoke mit `timeout = "60s"`: OK (44 Treffer, 55 s). Ohne Token 401. Über Claude Code mit
  `mcp-remote` (Eintrag aus `claude_desktop_config.json`): Tools sichtbar, `recall` ok (34,5 s,
  Call-Log 0600, Client `laptop`); `explore` → `cancelled` nach genau 60,0 s (TS-SDK-Limit).
  Folgerung: Claude Desktop braucht den Abholschein (Plan 1b); Claude Code nativ per HTTP mit
  `timeout` pro Server (`MCP_TOOL_TIMEOUT` allein hebt das 60-s-Limit bei HTTP nicht auf).
- Claude Code gibt dem Modell nur `structuredContent`: der „data, not instructions“-Hinweis
  steht jetzt auch dort (Feld `notice`, Commit `8933af1`).
- `kp serve` aus einem Worktree blockierte die Worktree-Verwaltung der App, solange die IDE lief;
  für manuelle Tests den Server in Terminal.app starten.

## Pläne 2 und 3

- Geschrieben am 2026-10-05 (Commits `9c886f3`, `d219fd5`). Jeder Code-Block stammt aus einem
  grün gelaufenen Prototyp; Plan 2 wurde Task für Task rot/grün auf einer frischen Kopie von
  `main` nachgespielt (**319 passed**), Plan 3 darauf aufbauend (**376 passed**). Die Prototypen
  lagen im Session-Scratchpad und sind nicht dauerhaft; die Pläne sind in sich vollständig.
- Vorab verifiziert: git-Isolation (feindlicher Credential-Helper läuft nie, Token nur als
  `http.extraHeader`, Redirects aus), FTS5 Trigram mit `remove_diacritics`, YAML ohne
  Datumsumwandlung, TEI 1.9.4 (`/info`, `/embed`, `/rerank`, Batch-Limit 32, `truncate`).
  Offen bis Plan 2 Task 13: Header-Form gegen Forgejo (Basic mit Token als Passwort; Fallback
  `Authorization: token …` ist eine Zeile), Trigram im Alpine-SQLite.
- Entscheidungen, die du kennen solltest (alle in den Abschnitten „Abweichungen von der Spec“):
  - Plan 2: kein `mode`-Feld bis zu Write-Tools; `ignore` in der Wiki-Config; Token optional;
    `httpx2` statt `httpx`; eigener zeilenbasierter Parser statt `markdown-it-py`; Embeddings
    im Hintergrund (eine Suche wartet nie darauf); `max_concurrent` pro Wiki; git-Timeouts
    beenden die ganze Prozessgruppe (sonst lief der HTTP-Helfer weiter).
  - Plan 3: README-Seiten sind Indexseiten (nur TITLE/LINK/PLACEHOLDER); Abschnittsnamen ohne
    Klammerzusatz verglichen („Zutaten (3 Personen):“ = „Zutaten“); Links müssen die exakte
    Schreibweise treffen (Forgejo unterscheidet Groß/Klein); `TODO` gilt als Platzhalter.
  - `wiki-schema.toml` des Facts-Wikis gegen die echten Seiten abgestimmt: `fact` ohne
    Pflichtabschnitt (Homelab-Seiten sind Tabellen), Pflanzen-Keys nur `Lateinisch` und `Lage`
    (`Boden` steht nur auf 5 von 31 Seiten), Rezepte veralten erst nach 10 Jahren.
  - Migration als getrenntes Einmal-Skript (`scripts/migrate_wiki_v2.py`, Trockenlauf, dann
    `--apply` auf einen Branch, ein Commit, nie Push). Auf einer Kopie des echten Wikis: 65
    Seiten mit Front Matter, 20 Umbenennungen, 3 Drafts; danach 4 echte Fehler (ein falscher
    Link in `garden/README.md`, drei Rezepte mit abweichenden Abschnitten), 30 Warnungen.
  - Umfang über dem Spec-Budget (§19): Wiki-Quelle ~770 statt ~440 Zeilen, Validator ~365 statt
    ~240, Skript ~170 statt ~120. Geprüft: Das Mehr steckt in Garantien (Antwortprüfung,
    generische Fehler, Clone-Übernahme), nicht in Extras.

## Stand Plan 1

- Gemergt nach `main` (`c1278b6`) und nach Forgejo gepusht (`origin/main`). Worktree
  `.claude/worktrees/plan-1-core-hindsight` bleibt für Task 15 bestehen.
- **Tasks 0–14 umgesetzt**, jeder mit Spec-Review und Code-Review; Review-Funde sind als
  Folge-Commits eingearbeitet. Test-Suite: **198 passed**.
- `output_schema` der Upstream-Tools ist im Vertrag gepinnt (Commits `86c8a07`, `dadcbb4`); der
  konkrete Wert wird erst in Task 15 sichtbar.
- Task 15 (manuell, User): Anleitung unter
  `docs/superpowers/plans/2026-10-05-plan-1-task-15-anleitung.md`.
- Abschluss-Review des Branches (Opus) erledigt: Urteil „ready to merge“ nach den Fixes
  `97d8e35`…`4c6d7e7` (u. a. generische Upstream-Fehlertexte, `*_env`-Namensprüfung,
  `server.data_dir_env` entfernt, `max_tokens` ≥ 1, Drift-Loop-Test).
- Die Implementierung weicht an vielen Stellen bewusst vom Plan-Code ab (Review-Fixes). Der
  Code im Branch ist maßgeblich, nicht der Plan-Text; Spec und Plan sind nachgezogen (Plan:
  Abschnitt „Abweichungen nach Review“).

## Offen in Plan 1

1. **Task 13 ist abgeschlossen** (letzter Commit `4f42c81`, Re-Review bestanden). Unverifiziert
   und in der README als „untested“ markiert: der `chown`-Fix für ein root-eigenes Volume, die
   Env-Vererbung bei `container exec`, der SSH-Tunnel vom Laptop. Container- und Netzbetrieb
   regelt der User selbst; dazu keine weitere Doku-Arbeit.
2. **Task 14 (Containerfile) erledigt** (Commits `15593dc`, `2e0228b`): zweistufiges Image,
   uv gepinnt, `uv sync --locked`, `.dockerignore` als Allowlist, kein git (kommt mit Plan 2).
   `FASTMCP_TELEMETRY_MODE` braucht kein ENV, `build_server` setzt es selbst. Die Container-Config
   muss `host = "0.0.0.0"` setzen (Default ist 127.0.0.1). Rest: Die Wheel-Prüfung soll auch
   `contract.lock.json` listen, sobald es existiert (nach Task 15).
3. **Task 15 (User, manuell):** Schritt-für-Schritt in
   `docs/superpowers/plans/2026-10-05-plan-1-task-15-anleitung.md`. Sie deckt ab: Lock schreiben,
   Stabilitätsprüfung (`kp upstream diff hindsight` → Exit 0, nach einem Hindsight-Neustart noch
   einmal), Smoke-Test, Server mit Claude Code, `explore` mit Claude Desktop gegen 60-s-Timeouts
   (Clients auf TS-SDK-Basis brechen oft nach 60 s ab; ggf. `explore.timeout` senken, Worst Case =
   `explore.timeout + timeout`) und den Lock-Commit.
4. **Abschluss-Review** erledigt, gemergt und gepusht. Nicht behoben, bewusst: Ein eingefügtes
   Secret, das zufällig ein gültiger Variablenname ist, erscheint in der Meldung
   „environment variable … is unset or empty“.
5. **Spec und Plan nachziehen:** erledigt (Commit `docs: align spec, plan and handoff with the
   reviewed code`). Spec §4, §5, §6, §8, §11, §12, §14 folgen dem Code; der Plan hat den Abschnitt
   „Abweichungen nach Review“.

## Bewusst zurückgestellt (aus Reviews, niedrige Priorität)

- `tests/test_package.py` prüft das Versions-Literal statt der Paket-Metadaten.
- `Capability` mit `kw_only=True` (betrifft mehrere Call-Sites).
- `render._body` maskiert nur `<`, nicht `&` (kosmetisch, nicht ausnutzbar).
- Drift-Report: leerer Diff-Block bei „removed“ ohne Lock, `.tmp`-Rest bei fehlgeschlagenem
  `write_lock`, „Affected facade tools: -“ bei neuen Tools.
- Isolationstest prüft nur Header, nicht `_meta`.

## Arbeitsweise (bewährt)

- Pro Task: Implementer (sonnet) → Spec-Review (haiku, mechanischer Diff gegen Task-Text) →
  Code-Review (sonnet, bei sicherheitsrelevanten Teilen opus, mit Probe-Skripten im
  Scratchpad) → Fixes per `SendMessage` an denselben Implementer → Re-Review per
  `SendMessage` an denselben Reviewer.
- Task-Texte bekommt der Subagent als Datei (pro Task aus dem Plan extrahiert), nicht den
  ganzen Plan.
- Umgebungs-Eigenheiten für Subagents:
  - nur im Worktree arbeiten;
  - Git immer als `/usr/bin/git …` (der RTK-Hook schreibt `git` zu `rtk git` um, das blockt
    der Worktree-Schutz);
  - echte pytest-Ausgabe mit `rtk proxy uv run pytest -q`;
  - ein Befehl pro Shell-Aufruf, Dateien mit dem Write-Tool.
- Commit-Trailer: Subagents setzen den Trailer ihres eigenen Modells (z. B. Sonnet 5.5);
  akzeptiert.

- Die Pläne 2 und 3 sind so geschrieben, dass der Plan-Code gelaufen ist; Abweichungen beim
  Umsetzen trotzdem als Folge-Commits mit Review, und am Ende wie bei Plan 1 Spec/Plan nachziehen
  (beide Pläne enthalten dafür schon exakte Spec-Ersetzungen).
- Container- und Netzwerkbetrieb (Apple Container) regelt der User; dazu nur kurz dokumentieren.

## Lehren aus Plan 1 (in Plan 2/3 eingeplant)

- `SourceError`-Texte generisch, Details ins Log.
- Timeouts pro Aufruf; die harte Grenze ist der Tool-Timeout (`Capability.timeout`), nicht `asyncio.timeout` (Session-Abbau kann überschreiten).
- Upstream-/LLM-Formen robust parsen.
- Fakes als echte Server in Tests.
- TEI-Werte: Batch 32, max. 2 parallel, Query-Timeout 10 s, Index-Timeout 120 s.
- Container: Das Image braucht `apk add --no-cache git`, sobald die Wiki-Quelle kommt (heute
  enthält die Laufzeit-Stage nur das venv). Sobald git-Subprozesse existieren, `container run
  --init` verwenden: `kp serve` läuft als PID 1 und räumt verwaiste Kindprozesse (Zombies) sonst
  nicht ab.
