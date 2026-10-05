# Übergabe: Umsetzung Plan 1 (Stand 2026-10-05)

Für die nächste Session. Spec: `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md`,
Plan: `docs/superpowers/plans/2026-10-05-plan-1-core-hindsight.md`.

## Stand

- Branch `feat/plan-1-core-hindsight` im Worktree `.claude/worktrees/plan-1-core-hindsight`
  (vom lokalen `main` abgezweigt; `origin/main` existiert noch nicht, nichts gepusht).
- **Tasks 0–13 umgesetzt**, jeder mit Spec-Review und Code-Review; Review-Funde sind als
  Folge-Commits eingearbeitet. Test-Suite: **186 passed**.
- Die Implementierung weicht an vielen Stellen bewusst vom Plan-Code ab (Review-Fixes). Der
  Code im Branch ist maßgeblich, nicht der Plan-Text.

## Offen in Plan 1

1. **Task 13 ist abgeschlossen** (letzter Commit `4f42c81`, Re-Review bestanden). Unverifiziert
   und in der README als „untested“ markiert: der `chown`-Fix für ein root-eigenes Volume, die
   Env-Vererbung bei `container exec`, der SSH-Tunnel vom Laptop. Kleiner Doku-Nachtrag: Bei
   #2051 zuerst den Netzwerk-Helper neu starten statt `container system stop/start`, das alle
   ~30 Container stoppt.
2. **Task 14 (Containerfile):** wie im Plan. Zusätzlich: Die Wheel-Prüfung soll auch
   `contract.lock.json` listen, sobald es existiert (nach Task 15). `FASTMCP_TELEMETRY_MODE`
   braucht kein ENV, `build_server` setzt es selbst. Die Container-Config muss
   `host = "0.0.0.0"` setzen (Default ist 127.0.0.1).
3. **Task 15 (User, manuell):** wie im Plan, plus
   - nach `kp upstream accept hindsight` erneut `kp upstream diff hindsight` → Exit 0
     (Stabilität der Vertrags-Felder), nach einem Hindsight-Neustart noch einmal;
   - prüfen, ob Hindsight `output_schema` deklariert; falls ja, ggf. in den Vertrag aufnehmen;
   - `explore` mit Claude Desktop testen: Clients auf TS-SDK-Basis brechen oft nach 60 s ab;
     ggf. `explore.timeout` senken (Worst Case = `explore.timeout + timeout`).
4. **Abschluss-Review** des ganzen Branches (stärkstes Modell), danach
   `superpowers:finishing-a-development-branch` (Merge/PR; Remote ist Forgejo `origin`).
5. **Spec und Plan nachziehen** (Doku-Drift aus den Reviews):
   - §4: `Source` hat `start(disable)`/`stop()`; `contract()` ist optional über
     `core.drift.HasContract`; `_builders()` statt `SOURCE_BUILDERS`;
     `build(name, section, app)`; `Capability.timeout`; Registry prüft Namen und
     Tool-Kollisionen.
   - §5: `Notice` statt `Warning`; Item-Trust wird immer explizit ausgegeben; `as_of` mit
     `+00:00`.
   - §6: `server.host` Default 127.0.0.1; `server.name`.
   - §8: KB-Tools vertagt; Orientierung mit `context` und beschriebenem Schema; `recall` mit
     `budget`; Timeouts pro Aufruf (Client-Timeout = Aufruf-Limit + harte Deadline).
   - §11: Lock-Fehler → `LockError`; Report zeigt den Vertrag auch ohne Lock.
   - FastMCP-Telemetrie ist aus (keine Trace-Weitergabe an Upstreams).
   - Im Plan einen kurzen Abschnitt „Abweichungen nach Review“ ergänzen.

## Bewusst zurückgestellt (aus Reviews, niedrige Priorität)

- `tests/test_package.py` prüft das Versions-Literal statt der Paket-Metadaten.
- `Capability` mit `kw_only=True` (betrifft mehrere Call-Sites).
- `render._body` maskiert nur `<`, nicht `&` (kosmetisch, nicht ausnutzbar).
- Drift-Report: leerer Diff-Block bei „removed“ ohne Lock, `.tmp`-Rest bei fehlgeschlagenem
  `write_lock`, „Affected facade tools: -“ bei neuen Tools.
- Isolationstest prüft nur Header, nicht `_meta`.
- Deaktivierte Tools kommen erst nach einem Neustart zurück (dokumentiert, gewollt).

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

## Danach

Plan 2 (Wiki-Quelle inkl. TEI-Hybridsuche) und Plan 3 (Wiki-Format v2, Validator, Migration)
schreiben, wenn Plan 1 gemergt ist. Lehren aus Plan 1 direkt einplanen:
- `SourceError`-Texte generisch, Details ins Log.
- Timeouts pro Aufruf als harte Deadline.
- Upstream-/LLM-Formen robust parsen.
- Fakes als echte Server in Tests.
- TEI-Werte: Batch 32, max. 2 parallel, Query-Timeout 10 s, Index-Timeout 120 s.
