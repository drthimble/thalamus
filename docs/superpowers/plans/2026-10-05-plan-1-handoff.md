# Übergabe: Umsetzung Plan 1 (Stand 2026-10-05)

Für die nächste Session. Spec: `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md`,
Plan: `docs/superpowers/plans/2026-10-05-plan-1-core-hindsight.md`.

## Stand

- Branch `feat/plan-1-core-hindsight` im Worktree `.claude/worktrees/plan-1-core-hindsight`
  (vom lokalen `main` abgezweigt; `origin/main` existiert noch nicht, nichts gepusht).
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
4. **Abschluss-Review** erledigt (siehe Stand). Offen: Merge/PR
   (`superpowers:finishing-a-development-branch`; Remote ist Forgejo `origin`). Nicht behoben,
   bewusst: Ein eingefügtes Secret, das zufällig ein gültiger Variablenname ist, erscheint in
   der Meldung „environment variable … is unset or empty“.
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
- Timeouts pro Aufruf; die harte Grenze ist der Tool-Timeout (`Capability.timeout`), nicht `asyncio.timeout` (Session-Abbau kann überschreiten).
- Upstream-/LLM-Formen robust parsen.
- Fakes als echte Server in Tests.
- TEI-Werte: Batch 32, max. 2 parallel, Query-Timeout 10 s, Index-Timeout 120 s.
- Container: Das Image braucht `apk add --no-cache git`, sobald die Wiki-Quelle kommt (heute
  enthält die Laufzeit-Stage nur das venv). Sobald git-Subprozesse existieren, `container run
  --init` verwenden: `kp serve` läuft als PID 1 und räumt verwaiste Kindprozesse (Zombies) sonst
  nicht ab.
