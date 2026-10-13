# knowledge-proxy Plan 6: Quelle LightRAG

> **Umgesetzt 2026-10-13:** Was der Code anders macht als der Plan-Text, steht am Ende unter „Abweichungen nach Review“.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** LightRAG wird eine Quelle des Proxys, nur lesend: pro Instanz (`type = "lightrag"`) die Tools `<name>_search` (Kontext ohne LLM-Antwort, begrenzt), `<name>_ask` (Antwort von LightRAGs LLM) und `<name>_documents` (Bestand), Trust `selected`, mit Drift-Check gegen die drei genutzten Operationen aus `/openapi.json`.

**Architecture:** Neuer Ordner `sources/lightrag/` nach dem Muster von Hindsight: `config.py` (Sektion), `upstream.py` (REST-Client über `httpx2`, ein kurzlebiger Client pro Aufruf, Fehler generisch; Vertrag aus der OpenAPI mit aufgelösten `$ref`s), `capabilities.py` (die drei Tools, Abbildung auf Items, Budget), `__init__.py` (Quelle, Smoke, `build`). Die Drift-Schleife zieht vorher aus der Hindsight-Quelle als `DriftWatch` nach `core/drift.py`; Hindsight und LightRAG nutzen sie gleich. Eine Zeile in `_builders()` meldet den Typ an.

**Tech Stack:** Python 3.13, uv, FastMCP 4.0.11, `httpx2` 2.13 (schon deklariert), pytest (asyncio auto, `--import-mode=importlib`). Keine neue Abhängigkeit, also kein `uv lock`.

**Spec:** `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md` §8a (dazu §3, §4, §5, §6, §11, §13, §15, §16.20–22, §17, §18.4–5, §19).

**Voraussetzung:** `main` = `3e8fd2d` (562 passed, ~40 s) plus die Spec-Commits dieses Branches. Unverändert genutzt: `core.drift` (`compare`, `load_lock`, `pin`, `write_lock`, `diff_markdown`, `HasContract`, `DriftReport`), `core.config` (`StrictModel`, `PositiveDuration`, `resolve_secret`, `ConfigError`), `core.envelope` (`Envelope`, `Item`, `Notice`, `Trust`), `core.capability.Capability`, `core.source` (`SourceError`, `SmokeResult`), `cli.cmd_upstream`, `interfaces.mcp.server.build_server` und die Fixture `hindsight_server` aus `tests/sources/hindsight/conftest.py`.

**Umgebung (für jeden Task):** nur im Worktree arbeiten; git immer als `/usr/bin/git …` (der RTK-Hook schreibt `git` zu `rtk git` um, das blockt der Worktree-Schutz); echte pytest-Ausgabe mit `rtk proxy uv run pytest -q …`; ein Befehl pro Shell-Aufruf; Dateien mit dem Write- oder Edit-Tool. Commit-Trailer: der des eigenen Modells. Keine Proben, die einen Key oder Token ausgeben; Tests nur gegen den Fake (`tests/fake_lightrag.py`), nie gegen die echte LightRAG-Instanz.

**Verifizierte Fakten (Prototyp auf einer Kopie des Branches, danach Task für Task rot/grün auf einer frischen Kopie nachgespielt: rot ist jeweils der Importfehler beim Sammeln, grün Task 1 → 567, Task 2 → 589, Task 3 → 613, Task 4 → 627 passed, ~40–44 s; das Ergebnis ist Datei für Datei gleich dem Prototyp):**
- Gemessen gegen LightRAG 1.5.7 (API `0344`) am 2026-10-12 mit Key (Probe des Users): `/query/data` `mix` 5,6 s und 146 KB (25 Entitäten, 68 Beziehungen, 9 Textstellen), `local` 3,8 s, `naive` 0,74 s (20 Textstellen), `/query` `mix` 39,0 s, `/documents/paginated` 16 ms. `created_at` an Entitäten und Beziehungen sind Unix-Sekunden, `updated_at` an Dokumenten ISO-Text; Textstellen haben kein Datum.
- `/openapi.json` und `/health` antworten ohne Key, `/api/*` ohne Key mit 403. `contract_from_openapi` auf die echte OpenAPI: drei Operationen, kein `$ref` übrig, 20,7 KB kompakt; der Lock (eingerückt) hat 36 KB und liegt diesem Plan bei: `docs/superpowers/plans/2026-10-13-plan-6-contract.lock.json` (erzeugt am 2026-10-13 mit `contract_from_openapi` + `pin` aus der laufenden Instanz).
- `render.py` schreibt nur skalare `meta`-Werte in den Textblock für LLM-Clients; Listen stehen nur im `structured_content`. Deshalb ist `files` eine Zeichenkette (`"a.md; b.md"`), wie Hindsights `tags`.
- Beim Start eines Servers mit LightRAG-Quelle holt die Drift-Schleife sofort `/openapi.json` (sichtbar in den Requests des Fakes, `test_through_mcp_…` filtert sie heraus).
- `httpx2` 2.13: `TimeoutException` und `ConnectError` sind `TransportError`; ein Timeout von `asyncio.timeout` ist das eingebaute `TimeoutError`. Mit `follow_redirects=False` endet eine 307-Antwort ohne zweiten Request.
- Mutationsproben (jede einzeln, auf der nachgespielten Kopie): Redirects folgen, `bypass` erlauben, das erste Item nicht kürzen, `files` als Liste, den Key-Header auch ohne Token senden, den Workspace-Header auch beim Vergleich mit dem Default senden, den Workspace-Vergleich im Smoke weglassen, Upstream-Text in der Meldung, Wiederholung nach Fehlschlag im normalen Abstand: jede lässt mindestens einen Test fallen.
- Shared Helfer liegen in `tests/` und werden über `pythonpath` importiert (`from fake_lightrag import …`, wie `from fakes import …`), nicht aus einer `conftest.py`.

**Probe 2 (User, 2026-10-13, mit Key):** Gemessen gegen die laufende Instanz, nur Zahlen ausgegeben. **Workspace:** `POST /documents/paginated` lieferte ohne und mit `LIGHTRAG-WORKSPACE: kp-probe` dieselben 2 Dokumente. Der Name war nicht eingerichtet, und der User nutzt bisher nur den Default-Workspace; vermutlich wirkt der Header nur für eingerichtete Workspaces. `workspace` bleibt deshalb (Entscheidung des Users), und `kp smoke` vergleicht bei gesetztem `workspace` die Dokumentliste mit der des Default-Workspace (Spec §8a, §18.4). **Budget:** `/query/data` `mix` mit `max_total_tokens` 8.000 (Anteile 1.600/2.133): 6 Entitäten, 10 Beziehungen, 2 Textstellen, 23.656 Zeichen, 31,6 KB, 3,1 s; mit 4.000: 6 Entitäten, 6 Beziehungen, **keine** Textstelle, 5.823 Zeichen; `naive` mit 8.000: 4 Textstellen, 23.495 Zeichen. LightRAGs Budget begrenzt also auch die Textstellen (die Sicherung im Proxy, `4 × max_tokens` Zeichen, greift nur im Ausnahmefall), hält aber einen Teil für den eigenen Prompt frei: Unter etwa 5.000 Tokens bleiben keine Textstellen, das sagt die Tool-Beschreibung von `<name>_search`.

**Abweichungen von der Spec:** keine. Befunde des Prototyps und der Probe 2 sind schon in §8a, §6, §15, §17 und §18 eingeflossen: `files` als Zeichenkette, ein überlanges erstes Item wird gekürzt statt verworfen, die genauen Texte von `truncated`, Smoke und `ask` ohne Antwort, der Smoke-Vergleich bei gesetztem `workspace`, das gemessene Budget samt Hinweis in der Tool-Beschreibung, §19 mit der Zeilenzahl des Prototyps.

**Bewusst nicht im Plan** (geprüft, Ertrag zu klein oder ohne Auslöser): ein dauerhafter `httpx2`-Client (ein Request pro Aufruf, Lebenszyklus ohne `close`); eigene Timeouts für den Vertrag; `chunk_top_k`/`top_k` als Parameter; `conversation_history`, `user_prompt`, `response_type`; eine lokale Dokumentliste; ein Scan-Trigger; eine Prüfung des Workspace zur Laufzeit (der Smoke-Vergleich genügt: eine neue Sammlung richtet man mit `kp smoke` ein); ein Datum für Textstellen (wäre nur das Datum des Einspielens; entscheidet der Plan zu `memory_search_all`, §8a); eine eigene Hilfsfunktion im Core für `_short` (drei Zeilen, Quellen importieren einander nicht).

**Arbeitsweise (aus der Übergabe, mit Freigabe des Users für stärkere Modelle):** pro Task Implementer (Sonnet) → Spec-Review (Sonnet) und Code-Review parallel (Opus für Task 1–4: Umbau der getesteten Drift-Schleife, Key und Fehlertexte, Abbildung fremder Daten, Smoke; für Task 5 genügt ein Review mit Sonnet) → Fixes per `SendMessage` an denselben Implementer → Re-Review nur der Fixes. Review-Funde als Folge-Commits; was vom Plan-Text abweicht, kommt am Ende in „Abweichungen nach Review“ (Task 5). Task 6 macht der User.

## Global Constraints

- Python 3.13, keine neue Abhängigkeit, kein `uv lock`.
- Quellen importieren keine anderen Quellen und kein FastMCP-Server-API; der Core nennt Quellen nur in `_builders()` (§4).
- Tools genau `<name>_search(query, mode="mix", max_tokens=None)`, `<name>_ask(question, mode="mix")`, `<name>_documents()`, alle mit Scope `<name>:read`; Trust aus der Config, Default `selected`.
- `mode` ∈ `local`, `global`, `hybrid`, `naive`, `mix` (kein `bypass`); `max_tokens` 1–30.000, Default der Config 8.000; Query mindestens 3 Zeichen.
- Der Key geht nur als `X-API-Key` an `url`, und nur wenn ein Token konfiguriert ist: keine Redirects, `trust_env=False`, kein Client-Header upstream; `LIGHTRAG-WORKSPACE` nur mit `workspace` (der Smoke fragt zum Vergleich einmal ohne).
- `SourceError`-Texte generisch (`lightrag <op> failed (unreachable | timeout after <N>s | HTTP <code>, check the API key | upstream error)`), Upstream-Text nur einzeilig gekürzt ins Log; nie ein Secret.
- Notice-Codes `upstream_drift` (Text unverändert) und `truncated`.
- Lock-Schlüssel genau `POST /query/data`, `POST /query`, `POST /documents/paginated`.
- Testinhalte sind erfunden, keine Auszüge aus den Büchern des Users.

## Review Focus

1. **Sehr kleines `max_tokens` oder ein riesiges erstes Item:** Die Antwort darf nie leer sein; das erste Item wird gekürzt, die Notice sagt es (`test_search_cuts_a_first_result_longer_than_the_whole_budget`, Task 3).
2. **Clients, die nur den Textblock sehen:** Die Herkunft (`files`) muss dort stehen, nicht nur im `structured_content` (`test_through_mcp_three_tools_files_in_the_text_and_bad_arguments_refused`, Task 4).
3. **Ein Agent schickt `mode="bypass"` oder `max_tokens=30001`:** abgelehnt, bevor LightRAG etwas sieht (gleicher Test, Task 4).
4. **LightRAG ignoriert den Workspace einer Instanz** (Probe 2: ein nicht eingerichteter Name lieferte den Default): Die Instanz zeigt dann still eine fremde Sammlung unter ihrem eigenen Scope. Nur `kp smoke` merkt es (`test_smoke_warns_when_lightrag_ignores_the_workspace`, Task 4); bewusst keine Prüfung zur Laufzeit. Dazu ein Redirect (etwa nach einem Umzug hinter nginx): Der Key darf nie an eine andere Adresse gehen (`test_redirects_are_not_followed`, Task 2).
5. **Hindsight nach dem Umzug der Drift-Schleife:** gleicher Notice-Text, gleiche Wiederholung nach 60 s, Server startet auch ohne erreichbaren Upstream (`test_missing_upstream_tool_adds_a_warning_and_hides_no_tool`, `test_watch_loop_…`, `test_watch_start_and_stop_do_not_hang`, Task 1). Im Code-Review prüfen, dass `HindsightSource` kein eigenes `asyncio`-Hantieren mehr hat.

---

## Dateistruktur nach Plan 6

```
src/knowledge_proxy/
  core/drift.py               + DriftWatch (current, check, notices, start, stop, running), smoke_warnings,
                                RETRY_AFTER_FAILURE (aus der Hindsight-Quelle)
  core/registry.py            + "lightrag" in _builders()
  sources/hindsight/__init__.py   nutzt DriftWatch (Attribut drift), smoke mit smoke_warnings
  sources/lightrag/
    __init__.py               LightRagSource, build, LOCK_PATH
    config.py                 LightRagConfig
    upstream.py               LightRagUpstream (request, contract), contract_from_openapi, _short
    capabilities.py           USED_BY, Mode, budget, day, Item-Abbildung, LightRagTools
    contract.lock.json        die drei Operationen (aus der Plan-Beilage)
    README.md                 Fähigkeiten, Upgrade-Ablauf
config.example.toml           + [sources.stories]
docs/extending.md             DriftWatch statt check_drift
README.md                     LightRAG in Einleitung, Betrieb, Härtung, Upgrade
tests/
  fake_lightrag.py            neu: FakeLightRag (httpx2.MockTransport) und Antwortformen
  core/test_drift.py          + 8 Tests (DriftWatch, smoke_warnings)
  sources/hindsight/test_source.py   drift.check/notices/running; zwei Schleifen-Tests wandern in den Core
  sources/lightrag/conftest.py      Fixture fake_lightrag
  sources/lightrag/test_upstream.py      neu (22)
  sources/lightrag/test_capabilities.py  neu (24)
  sources/lightrag/test_source.py        neu (14)
  test_example_config.py      + LightRagConfig
```

---

### Task 1: Drift-Schleife in den Core

**Files:**
- Modify: `src/knowledge_proxy/core/drift.py`, `src/knowledge_proxy/sources/hindsight/__init__.py`, `docs/extending.md`
- Test: `tests/core/test_drift.py`, `tests/sources/hindsight/test_source.py`

**Interfaces:**
- Consumes: `compare(lock, current, used) -> DriftReport`, `load_lock(path)` (wirft `ConfigError` bei unbrauchbarem Lock), `HasContract` (`name`, `lock_path`, `used_by`, `async contract()`), `Notice(code, message)`.
- Produces (für Task 4):
  - `core.drift.RETRY_AFTER_FAILURE = 60.0`
  - `core.drift.DriftWatch(source: HasContract, interval: float)` mit `async current() -> DriftReport` (vergleicht, behält nichts), `async check() -> DriftReport` (behält `report`, loggt), `notices() -> list[Notice]`, `start()`, `async stop()`, Property `running: bool`, Attribut `report`
  - `core.drift.smoke_warnings(name: str, report: DriftReport) -> list[str]`
  - `HindsightSource.drift: DriftWatch` (statt `check_drift()`, `warnings()`, `_drift_loop()`, `_task`)

- [ ] **Step 1: Die fehlschlagenden Tests schreiben**

In `tests/core/test_drift.py` den Import-Block ersetzen:

Alt:
```python
import copy
from pathlib import Path

import pytest

from knowledge_proxy.core.config import ConfigError
from knowledge_proxy.core.drift import compare, diff_markdown, load_lock, pin, write_lock
```
Neu:
```python
import asyncio
import copy
from pathlib import Path
from types import SimpleNamespace

import pytest

from knowledge_proxy.core import drift
from knowledge_proxy.core.config import ConfigError
from knowledge_proxy.core.drift import (
    DriftReport,
    DriftWatch,
    compare,
    diff_markdown,
    load_lock,
    pin,
    smoke_warnings,
    write_lock,
)
```

und ans Ende der Datei anhängen (zwei Leerzeilen davor):

```python
class Contracted:
    """Minimal HasContract for DriftWatch: a lock path and a contract that can fail."""

    def __init__(self, tmp_path: Path, contract=LOCK):
        self.name = "up"
        self.lock_path = tmp_path / "contract.lock.json"
        self.used_by = {"recall": ["up_recall"], "reflect": ["up_reflect"]}
        self.result = contract

    async def contract(self):
        if isinstance(self.result, Exception):
            raise self.result
        return copy.deepcopy(self.result)


async def test_watch_without_lock_has_no_notice(tmp_path):
    watch = DriftWatch(Contracted(tmp_path), interval=3600.0)
    report = await watch.check()
    assert report.no_lock
    assert watch.notices() == []


async def test_watch_notice_names_changed_and_missing_tools(tmp_path):
    source = Contracted(tmp_path)
    write_lock(source.lock_path, LOCK)
    current = copy.deepcopy(LOCK)
    current["tools"]["recall"]["description"] = "new"
    del current["tools"]["reflect"]
    source.result = current
    watch = DriftWatch(source, interval=3600.0)
    await watch.check()
    assert [(n.code, n.message) for n in watch.notices()] == [
        ("upstream_drift", "Upstream tools changed (recall, reflect): facade update due – kp upstream diff up")
    ]


async def test_watch_current_compares_without_keeping_the_result(tmp_path):
    source = Contracted(tmp_path, contract={"server_version": None, "tools": {}})
    watch = DriftWatch(source, interval=3600.0)
    assert (await watch.current()).missing == {"recall", "reflect"}
    assert watch.notices() == []


@pytest.mark.parametrize("interval,retry", [(600.0, 60.0), (5.0, 5.0)])
async def test_watch_loop_waits_the_interval_after_success_and_retries_sooner_after_failure(
    monkeypatch, tmp_path, interval, retry
):
    watch = DriftWatch(Contracted(tmp_path), interval=interval)
    outcomes = iter([None, RuntimeError("down"), None])

    async def check():
        if (outcome := next(outcomes)) is not None:
            raise outcome

    delays = []

    async def sleep(delay):
        delays.append(delay)
        if len(delays) == 3:
            raise asyncio.CancelledError  # stops the endless loop

    monkeypatch.setattr(watch, "check", check)
    monkeypatch.setattr(drift, "asyncio", SimpleNamespace(sleep=sleep))  # not asyncio.sleep itself
    with pytest.raises(asyncio.CancelledError):
        await watch._loop()
    assert delays == [interval, retry, interval]


async def test_unreadable_lock_fails_the_check_and_the_loop_retries(monkeypatch, tmp_path, caplog):
    source = Contracted(tmp_path)
    source.lock_path.write_text("{broken")
    watch = DriftWatch(source, interval=3600.0)
    with pytest.raises(ConfigError):
        await watch.check()
    delays = []

    async def sleep(delay):
        delays.append(delay)
        raise asyncio.CancelledError

    monkeypatch.setattr(drift, "asyncio", SimpleNamespace(sleep=sleep))
    with pytest.raises(asyncio.CancelledError):
        await watch._loop()
    assert delays == [drift.RETRY_AFTER_FAILURE]
    assert "up: drift check failed" in caplog.text
    assert watch.notices() == []


async def test_watch_start_and_stop_do_not_hang(tmp_path):
    watch = DriftWatch(Contracted(tmp_path, contract=RuntimeError("down")), interval=3600.0)
    watch.start()
    assert watch.running
    await watch.stop()
    assert not watch.running


def test_smoke_warnings_for_a_missing_lock_and_changed_tools():
    assert smoke_warnings("up", DriftReport(no_lock=True)) == ["no contract lock – run `kp upstream accept up`"]
    assert smoke_warnings("up", DriftReport(changed={"reflect", "recall"})) == [
        "upstream changed ['recall', 'reflect'] – run `kp upstream diff up`"
    ]
    assert smoke_warnings("up", DriftReport()) == []
```

In `tests/sources/hindsight/test_source.py` (die Schleifen-Tests ziehen in den Core; die übrigen nutzen `source.drift`):

Alt:
```python
import asyncio
import copy
from types import SimpleNamespace

import pytest
from fastmcp.utilities.tests import asgi_client

import knowledge_proxy.sources.hindsight as hindsight
from knowledge_proxy.core.auth
```
Neu:
```python
import copy

import pytest
from fastmcp.utilities.tests import asgi_client

from knowledge_proxy.core.auth
```

Alt:
```python
    report = await source.check_drift()
    assert report.no_lock
    assert source.warnings() == []
```
Neu:
```python
    report = await source.drift.check()
    assert report.no_lock
    assert source.drift.notices() == []
```

Alt:
```python
    await source.check_drift()
    assert [n.code for n in source.warnings()] == ["upstream_drift"]
```
Neu:
```python
    await source.drift.check()
    assert [n.code for n in source.drift.notices()] == ["upstream_drift"]
```

Alt:
```python
    source = make_source(url, tmp_path)
    await source.check_drift()
    registry
```
Neu:
```python
    source = make_source(url, tmp_path)
    await source.drift.check()
    registry
```

Die Tests `test_drift_loop_waits_the_interval_after_success_and_retries_sooner_after_failure` und `test_unreadable_lock_fails_the_check_and_the_loop_retries` entfallen hier (ihre Fassung für `DriftWatch` steht jetzt in `tests/core/test_drift.py`), und `test_start_and_stop_do_not_hang` prüft `running`:

Alt:
```python
    await source.start()
    await source.stop()
    assert source._task is None


@pytest.mark.parametrize("interval,retry", [("10m", 60.0), ("5s", 5.0)])
async def test_drift_loop_waits_the_interval_after_success_and_retries_sooner_after_failure(
    monkeypatch, tmp_path, interval, retry
):
    source = make_source("http://unused/mcp", tmp_path, drift_check_interval=interval)
    outcomes = iter([None, RuntimeError("down"), None])

    async def check_drift():
        if (outcome := next(outcomes)) is not None:
            raise outcome

    delays = []

    async def sleep(delay):
        delays.append(delay)
        if len(delays) == 3:
            raise asyncio.CancelledError  # stops the endless loop

    monkeypatch.setattr(source, "check_drift", check_drift)
    monkeypatch.setattr(hindsight, "asyncio", SimpleNamespace(sleep=sleep))  # not asyncio.sleep itself
    with pytest.raises(asyncio.CancelledError):
        await source._drift_loop()
    assert delays == [source.config.drift_check_interval, retry, source.config.drift_check_interval]


async def test_unreadable_lock_fails_the_check_and_the_loop_retries(hindsight_server, monkeypatch, tmp_path, caplog):
    url, _ = await hindsight_server()
    source = make_source(url, tmp_path)
    source.lock_path.write_text("{broken")
    with pytest.raises(ConfigError):
        await source.check_drift()
    delays = []

    async def sleep(delay):
        delays.append(delay)
        raise asyncio.CancelledError

    monkeypatch.setattr(hindsight, "asyncio", SimpleNamespace(sleep=sleep))
    with pytest.raises(asyncio.CancelledError):
        await source._drift_loop()
    assert delays == [hindsight.RETRY_AFTER_FAILURE]
    assert "drift check failed" in caplog.text
    assert source.warnings() == []


```
Neu:
```python
    await source.start()
    assert source.drift.running
    await source.stop()
    assert not source.drift.running


```

- [ ] **Step 2: Rot prüfen**

Run: `rtk proxy uv run pytest -q tests/core/test_drift.py tests/sources/hindsight/test_source.py`
Expected: FAIL, `1 error` beim Sammeln: `ImportError: cannot import name 'DriftWatch' from 'knowledge_proxy.core.drift'` (allein gestartet scheitern die Hindsight-Tests mit `AttributeError: 'DriftReport' object has no attribute 'check'`).

- [ ] **Step 3: `DriftWatch` und `smoke_warnings` in `core/drift.py`**

Den Kopf nach dem Docstring ersetzen:

Alt:
```python
import difflib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from knowledge_proxy.core.config import ConfigError

# {"server_version": str | None, "tools": {name: {"description", "input_schema", "output_schema", "annotations"}}}
Contract = dict[str, Any]
```
Neu:
```python
import asyncio
import contextlib
import difflib
import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from knowledge_proxy.core.config import ConfigError
from knowledge_proxy.core.envelope import Notice

log = logging.getLogger(__name__)

# {"server_version": str | None, "tools": {name: definition}}; a definition is whatever the source pins
# (MCP tool: description, schemas, annotations; REST operation: request and response schema).
Contract = dict[str, Any]

RETRY_AFTER_FAILURE = 60.0  # seconds to the next try after a failed check (upstream down, unusable lock)
```

und vor `def _canon` einfügen (die Klasse steht nach `HasContract`, weil sie es als Typ nutzt):

```python
class DriftWatch:
    """The drift check of one source: at start and then every `interval` in the background, and the
    `upstream_drift` notice for every envelope of the source while a used upstream tool is missing or changed."""

    def __init__(self, source: HasContract, interval: float):
        self._source = source
        self._interval = interval
        self.report = DriftReport()
        self._task: asyncio.Task | None = None

    async def current(self) -> DriftReport:
        """Lock against the live contract, without keeping the result (for `kp smoke`)."""
        source = self._source
        return compare(load_lock(source.lock_path), await source.contract(), set(source.used_by))

    async def check(self) -> DriftReport:
        report = await self.current()
        self.report = report
        name = self._source.name
        if report.missing:
            log.error("%s: upstream tools missing %s; run `kp upstream diff %s`", name, sorted(report.missing), name)
        if report.changed:
            log.warning("%s: upstream changed %s; run `kp upstream diff %s`", name, sorted(report.changed), name)
        if report.no_lock:
            log.warning("%s: no contract lock; run `kp upstream accept %s`", name, name)
        return report

    def notices(self) -> list[Notice]:
        stale = self.report.missing | self.report.changed
        if not stale:
            return []
        names = ", ".join(sorted(stale))
        message = f"Upstream tools changed ({names}): facade update due – kp upstream diff {self._source.name}"
        return [Notice("upstream_drift", message)]

    @property
    def running(self) -> bool:
        return self._task is not None

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _loop(self) -> None:
        while True:
            try:
                await self.check()
                delay = self._interval
            except Exception as exc:
                log.warning("%s: drift check failed: %r", self._source.name, exc)
                delay = min(RETRY_AFTER_FAILURE, self._interval)
            await asyncio.sleep(delay)


def smoke_warnings(name: str, report: DriftReport) -> list[str]:
    """`kp smoke` warnings of a usable contract (nothing missing) that is not pinned yet or changed."""
    warnings = []
    if report.no_lock:
        warnings.append(f"no contract lock – run `kp upstream accept {name}`")
    if report.changed:
        warnings.append(f"upstream changed {sorted(report.changed)} – run `kp upstream diff {name}`")
    return warnings
```

- [ ] **Step 4: Die Hindsight-Quelle auf `DriftWatch` umstellen**

`src/knowledge_proxy/sources/hindsight/__init__.py` vollständig ersetzen (es entfallen `asyncio`, `contextlib`, `logging`, `RETRY_AFTER_FAILURE`, `check_drift`, `warnings`, `_drift_loop` und `_task`; `smoke` nutzt `drift.current()` und `smoke_warnings`):

```python
"""Hindsight (vectorize-io/hindsight) as a read-only memory source."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.config import AppConfig, ConfigError, resolve_secret
from knowledge_proxy.core.drift import Contract, DriftWatch, smoke_warnings
from knowledge_proxy.core.source import SmokeResult
from knowledge_proxy.sources.hindsight.capabilities import USED_BY, HindsightTools
from knowledge_proxy.sources.hindsight.config import HindsightConfig
from knowledge_proxy.sources.hindsight.upstream import HindsightUpstream

LOCK_PATH = Path(__file__).with_name("contract.lock.json")


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


class HindsightSource:
    lock_path: Path = LOCK_PATH

    def __init__(self, name: str, config: HindsightConfig, upstream: HindsightUpstream):
        self.name = name
        self.config = config
        self.upstream = upstream
        self.trust = config.trust
        self.purpose = config.purpose
        self.used_by = {up: [f"{name}_{suffix}" for suffix in tools] for up, tools in USED_BY.items()}
        self.drift = DriftWatch(self, config.drift_check_interval)
        self._tools = HindsightTools(name, config, upstream, self.drift.notices)

    def capabilities(self) -> list[Capability]:
        return self._tools.capabilities()

    async def contract(self) -> Contract:
        return await self.upstream.contract()

    async def start(self) -> None:
        self.drift.start()

    async def stop(self) -> None:
        await self.drift.stop()

    async def smoke(self) -> SmokeResult:
        started = time.perf_counter()
        try:
            report = await self.drift.current()
            if report.missing:
                return SmokeResult(
                    self.name, False, f"upstream tools missing: {sorted(report.missing)}", _ms(started)
                )
            items = await self._tools._recall(self.config.smoke_query, "low")
        except Exception as exc:
            reason = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
            return SmokeResult(self.name, False, reason, _ms(started))
        warnings = smoke_warnings(self.name, report)
        return SmokeResult(self.name, True, f"recall ok ({len(items)} results)", _ms(started), warnings)


def build(name: str, section: dict[str, Any], app: AppConfig) -> HindsightSource:
    try:
        config = HindsightConfig(**section)
    except ValidationError as exc:
        raise ConfigError(f"source {name!r}: {exc}") from None
    try:
        token = resolve_secret(section, "token")
    except ConfigError as exc:
        raise ConfigError(f"source {name!r}: {exc}") from None
    return HindsightSource(name, config, HindsightUpstream(config.url, token, config.timeout))
```

- [ ] **Step 5: `docs/extending.md` nachziehen**

Alt:
```markdown
   - Optional: `core.drift.HasContract` (`lock_path`, `used_by`, `contract()`) gives you
     `kp upstream diff/accept`. The runtime drift check (periodic compare, `upstream_drift`
     notice) is the source's own job: see `HindsightSource.check_drift`, using
     `core.drift.compare/load_lock`.
```
Neu:
```markdown
   - Optional: `core.drift.HasContract` (`lock_path`, `used_by`, `contract()`) gives you
     `kp upstream diff/accept`. For the runtime drift check (at start and every interval, the
     `upstream_drift` notice) give the source a `core.drift.DriftWatch(self, interval)`: start and
     stop it with the source, pass `watch.notices` to the envelopes, and use `watch.current()`
     with `smoke_warnings()` in `smoke()` (see `HindsightSource`).
```

- [ ] **Step 6: Grün prüfen**

Run: `rtk proxy uv run pytest -q tests/core/test_drift.py tests/sources/hindsight/test_source.py`
Expected: PASS, `42 passed`.

Run: `rtk proxy uv run pytest -q`
Expected: PASS, `567 passed` (562 + 8 neue Core-Tests − 3 entfallene Hindsight-Fälle).

- [ ] **Step 7: Commit**

```bash
/usr/bin/git add src/knowledge_proxy/core/drift.py src/knowledge_proxy/sources/hindsight/__init__.py docs/extending.md tests/core/test_drift.py tests/sources/hindsight/test_source.py
/usr/bin/git commit -m "refactor(drift): drift loop and notice move into core as DriftWatch; Hindsight uses it"
```

---

### Task 2: LightRAG-Config, REST-Client und Vertrag

**Files:**
- Create: `src/knowledge_proxy/sources/lightrag/__init__.py` (vorerst nur der Docstring), `src/knowledge_proxy/sources/lightrag/config.py`, `src/knowledge_proxy/sources/lightrag/upstream.py`, `tests/fake_lightrag.py`, `tests/sources/lightrag/conftest.py`
- Test: `tests/sources/lightrag/test_upstream.py`

**Interfaces:**
- Consumes: `StrictModel`, `PositiveDuration`, `Trust`, `SourceError`, `Contract`.
- Produces (für Task 3 und 4):
  - `LightRagConfig` mit `type`, `purpose`, `url`, `token_env`, `token_file`, `workspace` (`^[A-Za-z0-9_]{1,64}$`), `trust` (Default `selected`), `timeout` (30 s), `ask_timeout` (120 s), `max_tokens` (8000, 1–30000), `smoke_query` (`"overview"`, ≥ 3 Zeichen), `drift_check_interval` (1 h)
  - `LightRagUpstream(url: str, token: str | None, workspace: str | None, transport: httpx2.AsyncBaseTransport | None = None)` mit `async request(op, method, path, timeout, body=None, *, default_workspace=False) -> dict` und `async contract(operations: Iterable[str], timeout: float) -> Contract`
  - `contract_from_openapi(spec: dict, operations: Iterable[str]) -> Contract`; `_short(text) -> str` (einzeilig, höchstens 300 Zeichen)
  - Test-Helfer `fake_lightrag.FakeLightRag` (Attribute `requests`, `bodies`, `data`, `ask`, `documents`, `openapi`, `workspaces`, `status`, `raw`, `error`, `delay`; `transport()`), `NOVEL`, `RULES`, `document(file_path, **overrides)`, `documents_reply(docs=None, has_next=False)`; Fixture `fake_lightrag`

- [ ] **Step 1: Fake und Tests schreiben**

`tests/fake_lightrag.py`:

```python
"""Fake LightRAG 1.5.7 as httpx2.MockTransport (importable as `fake_lightrag` through `pythonpath`): the shapes
of /query/data, /query, /documents/paginated and /openapi.json as measured on 2026-10-12, with invented content
(no excerpts from the user's books)."""

import asyncio
import copy
import json
from typing import Any

import httpx2

NOVEL, RULES = "Glass Tower (novel).md", "Glass Tower - Rules.md"


def data_reply() -> dict[str, Any]:
    return {
        "status": "success",
        "message": "Query processed successfully",
        "data": {
            "entities": [
                {
                    "entity_name": "Mira Holt",
                    "entity_type": "person",
                    "description": "Mira Holt is a tall archivist with grey eyes.<SEP>She wears a green coat.",
                    "source_id": "chunk-1<SEP>chunk-2",
                    "file_path": f"{NOVEL}<SEP>{RULES}",
                    "created_at": 1791455289,
                },
                {
                    "entity_name": "Glass Tower",
                    "entity_type": "location",
                    "description": "A tower of green glass at the edge of the moor.",
                    "source_id": "chunk-2",
                    "file_path": NOVEL,
                    "created_at": 1791368889,  # a day before the others
                },
            ],
            "relationships": [
                {
                    "src_id": "Mira Holt",
                    "tgt_id": "Glass Tower",
                    "description": "Mira Holt guards the Glass Tower.",
                    "keywords": "Wache,Ort",
                    "weight": 2.0,
                    "source_id": "chunk-2",
                    "file_path": NOVEL,
                    "created_at": 1791455290,
                }
            ],
            "chunks": [
                {
                    "reference_id": "1",
                    "content": "### 3. The archive\n\nMira Holt pushed the heavy door open.",
                    "file_path": NOVEL,
                    "chunk_id": "chunk-1",
                },
                {
                    "reference_id": "2",
                    "content": "Rule 12: an archivist may carry one lantern.",
                    "file_path": RULES,
                    "chunk_id": "chunk-2",
                },
            ],
            "references": [{"reference_id": "1", "file_path": NOVEL}, {"reference_id": "2", "file_path": RULES}],
        },
        "metadata": {"query_mode": "mix", "keywords": {"high_level": ["Aussehen"], "low_level": ["Mira Holt"]}},
    }


def ask_reply() -> dict[str, Any]:
    return {
        "response": "Mira Holt is tall, has grey eyes and wears a green coat.",
        "references": [
            {"reference_id": "1", "file_path": NOVEL, "content": None},
            {"reference_id": "2", "file_path": RULES, "content": None},
        ],
        "response_time": 39.01,
        "llm_generated": True,
    }


def document(file_path: str, **overrides: Any) -> dict[str, Any]:
    return {
        "id": "doc-" + file_path.split()[0].lower(),
        "content_summary": f"# {file_path[:-3]}\n\nA. N. Author\n\nHamburg 2014...",
        "content_length": 433543,
        "status": "processed",
        "created_at": "2026-10-07T20:16:29.505126+00:00",
        "updated_at": "2026-10-08T10:37:24.854978+00:00",
        "track_id": "upload_20261007_201629_e1020d38",
        "chunks_count": 82,
        "error_msg": None,
        "metadata": {"source_file": file_path},
        "file_path": file_path,
        **overrides,
    }


def documents_reply(docs: list[dict[str, Any]] | None = None, has_next: bool = False) -> dict[str, Any]:
    docs = [document(NOVEL), document(RULES)] if docs is None else docs
    return {
        "documents": docs,
        "pagination": {"page": 1, "page_size": 200, "total_count": len(docs), "has_next": has_next},
        "status_counts": {"processed": len(docs), "all": len(docs)},
    }


def openapi() -> dict[str, Any]:
    """The used part of LightRAG's OpenAPI document (shape of api version 0344, schemas shortened)."""

    def body(name: str) -> dict[str, Any]:
        return {"content": {"application/json": {"schema": {"$ref": f"#/components/schemas/{name}"}}}}

    return {
        "openapi": "3.1.0",
        "info": {"title": "LightRAG Server API", "version": "0344"},
        "paths": {
            "/query": {"post": {"requestBody": body("QueryRequest"), "responses": {"200": body("QueryResponse")}}},
            "/query/data": {
                "post": {
                    "requestBody": body("QueryRequest"),
                    "responses": {
                        "200": {
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "$ref": "#/components/schemas/QueryDataResponse",
                                        "properties": {"status": {"type": "string", "enum": ["success", "failure"]}},
                                    }
                                }
                            }
                        }
                    },
                }
            },
            "/documents/paginated": {
                "post": {"requestBody": body("DocumentsRequest"), "responses": {"200": body("PaginatedDocsResponse")}}
            },
            "/documents/upload": {"post": {"responses": {"200": body("InsertResponse")}}},
        },
        "components": {
            "schemas": {
                "QueryRequest": {
                    "type": "object",
                    "required": ["query"],
                    "properties": {
                        "query": {"type": "string"},
                        "mode": {"type": "string", "enum": ["local", "global", "hybrid", "naive", "mix", "bypass"]},
                        "max_total_tokens": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
                    },
                },
                "QueryResponse": {"type": "object", "properties": {"response": {"type": "string"}}},
                "QueryDataResponse": {"type": "object", "properties": {"data": {"type": "object"}}},
                "DocumentsRequest": {"type": "object", "properties": {"page_size": {"type": "integer"}}},
                "PaginatedDocsResponse": {
                    "type": "object",
                    "properties": {
                        "documents": {"type": "array", "items": {"$ref": "#/components/schemas/DocStatusResponse"}}
                    },
                },
                "DocStatusResponse": {
                    "type": "object",
                    "properties": {
                        "status": {"$ref": "#/components/schemas/DocStatus"},
                        "file_path": {"type": "string"},
                    },
                },
                "DocStatus": {"type": "string", "enum": ["pending", "processing", "processed", "failed"]},
                "InsertResponse": {"type": "object"},
            }
        },
    }


ROUTES = {
    ("POST", "/query/data"): lambda fake: fake.data,
    ("POST", "/query"): lambda fake: fake.ask,
    ("POST", "/documents/paginated"): lambda fake: fake.documents,
    ("GET", "/openapi.json"): lambda fake: fake.openapi,
}


class FakeLightRag:
    """Answers like LightRAG 1.5.7 and records every request. Change `data`, `ask`, `documents` or `openapi` to
    answer differently; `workspaces` (name -> documents reply) answers /documents/paginated for a
    LIGHTRAG-WORKSPACE header, any other workspace gets `documents` (the header is ignored, as in the probe of
    2026-10-13). `status` (path -> HTTP status), `raw` (path -> body bytes), `error` (raised by the transport)
    and `delay` (seconds) simulate failures."""

    def __init__(self):
        self.requests: list[httpx2.Request] = []
        self.bodies: list[dict[str, Any]] = []
        self.data, self.ask, self.documents, self.openapi = data_reply(), ask_reply(), documents_reply(), openapi()
        self.workspaces: dict[str, dict[str, Any]] = {}
        self.status: dict[str, int] = {}
        self.raw: dict[str, bytes] = {}
        self.error: Exception | None = None
        self.delay = 0.0

    async def handler(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        await asyncio.sleep(self.delay)
        path = request.url.path
        if request.content:
            self.bodies.append(json.loads(request.content))
        if path in self.status:
            detail = {"detail": "internal detail at http://10.0.0.5/secret"}
            return httpx2.Response(self.status[path], json=detail)
        if path in self.raw:
            return httpx2.Response(200, content=self.raw[path])
        workspace = request.headers.get("lightrag-workspace")
        if path == "/documents/paginated" and workspace in self.workspaces:
            return httpx2.Response(200, json=copy.deepcopy(self.workspaces[workspace]))
        route = ROUTES.get((request.method, path))
        if route is None:
            return httpx2.Response(404, json={"detail": "Not Found"})
        return httpx2.Response(200, json=copy.deepcopy(route(self)))

    def transport(self) -> httpx2.MockTransport:
        return httpx2.MockTransport(self.handler)

```

`tests/sources/lightrag/conftest.py`:

```python
"""LightRAG fixtures: the fake upstream from tests/fake_lightrag.py."""

import pytest
from fake_lightrag import FakeLightRag


@pytest.fixture
def fake_lightrag() -> FakeLightRag:
    return FakeLightRag()
```

`tests/sources/lightrag/test_upstream.py`:

```python
import httpx2
import pytest
from pydantic import ValidationError

from knowledge_proxy.core.envelope import Trust
from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.lightrag.config import LightRagConfig
from knowledge_proxy.sources.lightrag.upstream import LightRagUpstream, contract_from_openapi

USED = ["POST /query/data", "POST /query", "POST /documents/paginated"]


def config(**overrides):
    return LightRagConfig(**{"type": "lightrag", "purpose": "p", "url": "http://rag:9621", **overrides})


def upstream(fake, token="RAG-KEY", workspace=None):
    return LightRagUpstream("http://rag:9621/", token, workspace, transport=fake.transport())


def test_config_defaults():
    cfg = config(timeout="10s")
    assert cfg.trust is Trust.SELECTED
    assert (cfg.timeout, cfg.ask_timeout, cfg.drift_check_interval) == (10.0, 120.0, 3600.0)
    assert (cfg.max_tokens, cfg.smoke_query, cfg.workspace) == (8000, "overview", None)


@pytest.mark.parametrize(
    "overrides",
    [
        {"url": "rag:9621"},
        {"workspace": "two words"},
        {"max_tokens": 0},
        {"max_tokens": 30001},
        {"smoke_query": "ab"},
        {"tokn_file": "/run/secrets/x"},
    ],
    ids=["url", "workspace", "max-tokens-0", "max-tokens-high", "smoke-query", "unknown-key"],
)
def test_config_rejects(overrides):
    with pytest.raises(ValidationError):
        config(**overrides)


async def test_request_returns_the_json_and_sends_key_and_workspace(fake_lightrag):
    data = await upstream(fake_lightrag, workspace="stories").request(
        "search", "POST", "/query/data", 5.0, {"query": "q", "mode": "mix"}
    )
    assert data["status"] == "success"
    request = fake_lightrag.requests[-1]
    assert str(request.url) == "http://rag:9621/query/data"
    assert request.headers["x-api-key"] == "RAG-KEY"
    assert request.headers["lightrag-workspace"] == "stories"
    assert "authorization" not in request.headers
    assert fake_lightrag.bodies[-1] == {"query": "q", "mode": "mix"}
    await upstream(fake_lightrag, workspace="stories").request(
        "documents", "POST", "/documents/paginated", 5.0, {}, default_workspace=True
    )
    assert "lightrag-workspace" not in fake_lightrag.requests[-1].headers
    assert fake_lightrag.requests[-1].headers["x-api-key"] == "RAG-KEY"


async def test_without_token_and_workspace_no_such_headers(fake_lightrag):
    await upstream(fake_lightrag, token=None).request("documents", "POST", "/documents/paginated", 5.0, {})
    headers = fake_lightrag.requests[-1].headers
    assert "x-api-key" not in headers
    assert "lightrag-workspace" not in headers


@pytest.mark.parametrize(
    "setup,message",
    [
        (lambda f: f.status.update({"/query/data": 403}), "lightrag search failed (HTTP 403, check the API key)"),
        (lambda f: f.status.update({"/query/data": 401}), "lightrag search failed (HTTP 401, check the API key)"),
        (lambda f: f.status.update({"/query/data": 500}), "lightrag search failed (upstream error)"),
        (lambda f: f.raw.update({"/query/data": b"<html>oops"}), "lightrag search failed (upstream error)"),
        (lambda f: f.raw.update({"/query/data": b"[1, 2]"}), "lightrag search failed (upstream error)"),
        (lambda f: setattr(f, "error", httpx2.ConnectError("refused")), "lightrag search failed (unreachable)"),
        (lambda f: setattr(f, "error", httpx2.ReadTimeout("slow")), "lightrag search failed (timeout after 5s)"),
    ],
    ids=["403", "401", "500", "not-json", "not-an-object", "unreachable", "read-timeout"],
)
async def test_failures_become_generic_source_errors(fake_lightrag, caplog, setup, message):
    setup(fake_lightrag)
    with pytest.raises(SourceError) as exc:
        await upstream(fake_lightrag).request("search", "POST", "/query/data", 5.0, {"query": "q"})
    assert str(exc.value) == message
    assert "RAG-KEY" not in caplog.text


async def test_upstream_detail_goes_to_the_log_only(fake_lightrag, caplog):
    fake_lightrag.status["/query/data"] = 500
    with pytest.raises(SourceError) as exc:
        await upstream(fake_lightrag).request("search", "POST", "/query/data", 5.0, {"query": "q"})
    assert "10.0.0.5" not in str(exc.value)
    assert "10.0.0.5" in caplog.text


async def test_the_whole_call_is_bounded_by_the_timeout(fake_lightrag):
    fake_lightrag.delay = 1.0
    with pytest.raises(SourceError) as exc:
        await upstream(fake_lightrag).request("ask", "POST", "/query", 0.05, {"query": "q"})
    assert str(exc.value) == "lightrag ask failed (timeout after 0.05s)"


async def test_redirects_are_not_followed():
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx2.Response(307, headers={"location": "http://elsewhere/collect"})

    client = LightRagUpstream("http://rag:9621", "RAG-KEY", None, transport=httpx2.MockTransport(handler))
    with pytest.raises(SourceError):
        await client.request("search", "POST", "/query/data", 5.0, {"query": "q"})
    assert seen == ["http://rag:9621/query/data"]


def test_contract_pins_used_operations_with_resolved_refs(fake_lightrag):
    contract = contract_from_openapi(fake_lightrag.openapi, USED)
    assert contract["server_version"] == "0344"
    assert sorted(contract["tools"]) == sorted(USED)  # /documents/upload is not used
    query = contract["tools"]["POST /query"]
    assert query["request"]["required"] == ["query"]
    assert "bypass" in query["request"]["properties"]["mode"]["enum"]
    data = contract["tools"]["POST /query/data"]["response"]
    assert data["properties"] == {"status": {"type": "string", "enum": ["success", "failure"]}}  # sibling wins
    docs = contract["tools"]["POST /documents/paginated"]["response"]
    assert docs["properties"]["documents"]["items"]["properties"]["status"]["enum"][-1] == "failed"
    assert "$ref" not in str(contract)


def test_contract_leaves_out_missing_operations_and_keeps_cyclic_refs(fake_lightrag):
    spec = fake_lightrag.openapi
    del spec["paths"]["/query"]
    spec["components"]["schemas"]["DocStatusResponse"]["properties"]["parent"] = {
        "$ref": "#/components/schemas/DocStatusResponse"
    }
    contract = contract_from_openapi(spec, USED)
    assert "POST /query" not in contract["tools"]
    item = contract["tools"]["POST /documents/paginated"]["response"]["properties"]["documents"]["items"]
    assert item["properties"]["parent"] == {"$ref": "#/components/schemas/DocStatusResponse"}


async def test_contract_fetches_openapi_with_the_key(fake_lightrag):
    contract = await upstream(fake_lightrag).contract(USED, 5.0)
    assert sorted(contract["tools"]) == sorted(USED)
    request = fake_lightrag.requests[-1]
    assert (request.method, request.url.path) == ("GET", "/openapi.json")
    assert request.headers["x-api-key"] == "RAG-KEY"
```

- [ ] **Step 2: Rot prüfen**

Run: `rtk proxy uv run pytest -q tests/sources/lightrag/test_upstream.py`
Expected: FAIL beim Sammeln, `ModuleNotFoundError: No module named 'knowledge_proxy.sources.lightrag'`.

- [ ] **Step 3: Paket, Config und Client anlegen**

`src/knowledge_proxy/sources/lightrag/__init__.py` (Task 4 füllt die Quelle ein):

```python
"""LightRAG (HKUDS/LightRAG) as a read-only document source."""
```

`src/knowledge_proxy/sources/lightrag/config.py`:

```python
"""Config model of a `[sources.<name>]` section with `type = "lightrag"`."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from knowledge_proxy.core.config import PositiveDuration, StrictModel
from knowledge_proxy.core.envelope import Trust


class LightRagConfig(StrictModel):
    type: Literal["lightrag"]
    purpose: str
    url: str = Field(pattern=r"^https?://")  # API base, e.g. http://lightrag:9621
    token_env: str | None = None  # X-API-Key; optional: a LightRAG without LIGHTRAG_API_KEY is open
    token_file: str | None = None
    workspace: str | None = Field(None, pattern=r"^[A-Za-z0-9_]{1,64}$")  # header LIGHTRAG-WORKSPACE
    trust: Trust = Trust.SELECTED
    timeout: PositiveDuration = 30.0  # search, documents, contract (measured 0.7-5.6 s)
    ask_timeout: PositiveDuration = 120.0  # ask: LightRAG's own LLM answers (measured 39 s)
    max_tokens: int = Field(8000, ge=1, le=30000)  # default budget of <name>_search
    smoke_query: str = Field("overview", min_length=3)  # runs as mode naive: no LLM
    drift_check_interval: PositiveDuration = 3600.0
```

`src/knowledge_proxy/sources/lightrag/upstream.py`:

```python
"""REST client to LightRAG (1.5.x) and its contract from /openapi.json.

The source builds every request itself, so no client header reaches LightRAG; the key goes only to `url`
(no redirects, no proxy settings from the environment). Failures become SourceErrors with generic texts;
LightRAG's own text goes to the log only, because it may hold internal addresses or foreign instructions.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterable
from typing import Any

import httpx2

from knowledge_proxy.core.drift import Contract
from knowledge_proxy.core.source import SourceError

log = logging.getLogger(__name__)

MAX_ERROR = 300
REF = "#/components/schemas/"


def _short(text: str) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= MAX_ERROR else text[: MAX_ERROR - 1] + "…"


class LightRagUpstream:
    def __init__(
        self,
        url: str,
        token: str | None,
        workspace: str | None,
        transport: httpx2.AsyncBaseTransport | None = None,
    ):
        self._url = url.rstrip("/")
        self._token = token  # never logged or echoed
        self._workspace = workspace
        self._transport = transport

    def _headers(self, default_workspace: bool) -> dict[str, str]:
        headers = {"X-API-Key": self._token} if self._token else {}
        if self._workspace and not default_workspace:
            headers["LIGHTRAG-WORKSPACE"] = self._workspace
        return headers

    async def request(
        self,
        op: str,
        method: str,
        path: str,
        timeout: float,
        body: dict[str, Any] | None = None,
        *,
        default_workspace: bool = False,
    ) -> dict[str, Any]:
        """One request; `timeout` caps every read and the whole call. `op` names the tool in messages;
        `default_workspace` leaves out the workspace header (kp smoke compares both)."""
        headers = self._headers(default_workspace)
        try:
            async with asyncio.timeout(timeout):
                async with httpx2.AsyncClient(
                    trust_env=False, follow_redirects=False, transport=self._transport
                ) as client:
                    response = await client.request(
                        method, self._url + path, json=body, headers=headers, timeout=timeout
                    )
        except (TimeoutError, httpx2.TimeoutException) as exc:
            log.warning("lightrag %s timed out after %gs: %r", op, timeout, exc)
            raise SourceError(f"lightrag {op} failed (timeout after {timeout:g}s)") from exc
        except httpx2.TransportError as exc:
            log.warning("lightrag %s unreachable: %r", op, exc)
            raise SourceError(f"lightrag {op} failed (unreachable)") from exc
        status = response.status_code
        if status in (401, 403):
            log.warning("lightrag %s answered HTTP %s: %s", op, status, _short(response.text))
            raise SourceError(f"lightrag {op} failed (HTTP {status}, check the API key)")
        if not response.is_success:
            log.warning("lightrag %s answered HTTP %s: %s", op, status, _short(response.text))
            raise SourceError(f"lightrag {op} failed (upstream error)")
        try:
            data = response.json()
        except ValueError as exc:
            log.warning("lightrag %s returned non-JSON: %s", op, _short(response.text))
            raise SourceError(f"lightrag {op} failed (upstream error)") from exc
        if not isinstance(data, dict):
            log.warning("lightrag %s returned %s instead of an object", op, type(data).__name__)
            raise SourceError(f"lightrag {op} failed (upstream error)")
        return data

    async def contract(self, operations: Iterable[str], timeout: float) -> Contract:
        return contract_from_openapi(await self.request("contract", "GET", "/openapi.json", timeout), operations)


def contract_from_openapi(spec: dict[str, Any], operations: Iterable[str]) -> Contract:
    """The pinned part of an OpenAPI document: per used operation ("POST /query") its parameters, request
    schema and 200 response schema, local `$ref`s resolved. An operation the document lacks is left out."""
    schemas = (spec.get("components") or {}).get("schemas") or {}
    paths = spec.get("paths") or {}
    tools: dict[str, Any] = {}
    for key in operations:
        method, path = key.split(" ", 1)
        op = (paths.get(path) or {}).get(method.lower())
        if not isinstance(op, dict):
            continue
        tools[key] = {
            "parameters": _resolve(op.get("parameters") or [], schemas),
            "request": _resolve(_json_schema(op.get("requestBody")), schemas),
            "response": _resolve(_json_schema((op.get("responses") or {}).get("200")), schemas),
        }
    return {"server_version": (spec.get("info") or {}).get("version"), "tools": tools}


def _json_schema(part: Any) -> Any:
    if not isinstance(part, dict):
        return None
    return ((part.get("content") or {}).get("application/json") or {}).get("schema")


def _resolve(node: Any, schemas: dict[str, Any], seen: tuple[str, ...] = ()) -> Any:
    """Inline `#/components/schemas/<name>` references; keys next to a `$ref` win. A cyclic or unknown
    reference stays as it is."""
    if isinstance(node, list):
        return [_resolve(item, schemas, seen) for item in node]
    if not isinstance(node, dict):
        return node
    out = {key: _resolve(value, schemas, seen) for key, value in node.items() if key != "$ref"}
    ref = node.get("$ref")
    if ref is None:
        return out
    name = ref[len(REF) :] if isinstance(ref, str) and ref.startswith(REF) else None
    if name is None or name in seen or name not in schemas:
        return {"$ref": ref, **out}
    target = _resolve(schemas[name], schemas, (*seen, name))
    return {**target, **out} if isinstance(target, dict) else target
```

- [ ] **Step 4: Grün prüfen**

Run: `rtk proxy uv run pytest -q tests/sources/lightrag/test_upstream.py`
Expected: PASS, `22 passed`.

Run: `rtk proxy uv run pytest -q`
Expected: PASS, `589 passed`.

- [ ] **Step 5: Commit**

```bash
/usr/bin/git add src/knowledge_proxy/sources/lightrag tests/fake_lightrag.py tests/sources/lightrag
/usr/bin/git commit -m "feat(lightrag): config, REST client with generic errors, contract from /openapi.json"
```

---

### Task 3: Die drei Tools

**Files:**
- Create: `src/knowledge_proxy/sources/lightrag/capabilities.py`
- Test: `tests/sources/lightrag/test_capabilities.py`

**Interfaces:**
- Consumes: `LightRagConfig`, `LightRagUpstream.request`, `_short`, `fake_lightrag` (Task 2).
- Produces (für Task 4):
  - `USED_BY: dict[str, tuple[str, ...]]` = `{"POST /query/data": ("search",), "POST /query": ("ask",), "POST /documents/paginated": ("documents",)}`
  - `Mode` (Literal der fünf Modi), `budget(max_tokens: int) -> dict[str, int]`, `day(value) -> str | None`
  - `LightRagTools(name: str, config: LightRagConfig, upstream: LightRagUpstream, warnings: Callable[[], list[Notice]])` mit `async search(query, mode="mix", max_tokens=None) -> Envelope`, `async ask(question, mode="mix") -> Envelope`, `async documents(default_workspace=False) -> Envelope`, `capabilities() -> list[Capability]` (Reihenfolge search, ask, documents)

- [ ] **Step 1: Die fehlschlagenden Tests schreiben**

`tests/sources/lightrag/test_capabilities.py`:

```python
from typing import get_args, get_type_hints

import pytest
from fake_lightrag import NOVEL, RULES, document, documents_reply

from knowledge_proxy.core.envelope import Notice
from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.lightrag.capabilities import LightRagTools, budget, day
from knowledge_proxy.sources.lightrag.config import LightRagConfig
from knowledge_proxy.sources.lightrag.upstream import LightRagUpstream


def tools(fake, warnings=list, **overrides):
    cfg = LightRagConfig(**{"type": "lightrag", "purpose": "p", "url": "http://rag:9621", **overrides})
    return LightRagTools("stories", cfg, LightRagUpstream(cfg.url, "RAG-KEY", None, fake.transport()), warnings)


def as_rows(env):
    return [(i.ref, i.title, i.content, i.synthesized, i.meta) for i in env.items]


async def test_search_maps_entities_relations_and_passages(fake_lightrag):
    env = await tools(fake_lightrag).search("Wie sieht Mira Holt aus?")
    assert env.source == "stories"
    assert env.trust.value == "selected"
    assert as_rows(env) == [
        (
            "entity:Mira Holt",
            "Mira Holt",
            "Mira Holt is a tall archivist with grey eyes.\nShe wears a green coat.",
            True,
            {"kind": "entity", "type": "person", "files": f"{NOVEL}; {RULES}", "indexed": "2026-10-08"},
        ),
        (
            "entity:Glass Tower",
            "Glass Tower",
            "A tower of green glass at the edge of the moor.",
            True,
            {"kind": "entity", "type": "location", "files": NOVEL, "indexed": "2026-10-07"},
        ),
        (
            "relation:Mira Holt→Glass Tower",
            "Mira Holt → Glass Tower",
            "Mira Holt guards the Glass Tower.",
            True,
            {"kind": "relation", "keywords": "Wache,Ort", "files": NOVEL, "indexed": "2026-10-08"},
        ),
        (
            "chunk-1",
            NOVEL,
            "### 3. The archive\n\nMira Holt pushed the heavy door open.",
            False,
            {"kind": "passage", "file": NOVEL},
        ),
        ("chunk-2", RULES, "Rule 12: an archivist may carry one lantern.", False, {"kind": "passage", "file": RULES}),
    ]
    assert env.warnings == []


async def test_search_sends_mode_and_the_budget(fake_lightrag):
    await tools(fake_lightrag).search("Wie sieht Mira aus?", mode="local")
    assert fake_lightrag.bodies[-1] == {
        "query": "Wie sieht Mira aus?",
        "mode": "local",
        "max_total_tokens": 8000,
        "max_entity_tokens": 1600,
        "max_relation_tokens": 2133,
    }
    await tools(fake_lightrag, max_tokens=3000).search("Mira Holt")
    assert fake_lightrag.bodies[-1]["max_total_tokens"] == 3000
    await tools(fake_lightrag).search("Mira Holt", max_tokens=300)
    assert {k: v for k, v in fake_lightrag.bodies[-1].items() if k.startswith("max_")} == budget(300)


async def test_search_cuts_a_first_result_longer_than_the_whole_budget(fake_lightrag):
    env = await tools(fake_lightrag).search("Mira Holt", max_tokens=5)  # cap 20 characters
    assert [(i.ref, i.content) for i in env.items] == [("entity:Mira Holt", "Mira Holt is a tall…")]
    assert env.warnings[0].message == "4 of 5 results left out, the first one shortened (size limit max_tokens=5)"


def test_budget_follows_lightrags_default_shares():
    assert budget(30000) == {"max_total_tokens": 30000, "max_entity_tokens": 6000, "max_relation_tokens": 8000}
    assert budget(1) == {"max_total_tokens": 1, "max_entity_tokens": 1, "max_relation_tokens": 1}


async def test_search_size_cap_drops_results_from_the_end_with_a_notice(fake_lightrag):
    env = await tools(fake_lightrag).search("Mira Holt", max_tokens=20)  # cap 80 characters of content
    assert [i.ref for i in env.items] == ["entity:Mira Holt"]
    assert [(n.code, n.message) for n in env.warnings] == [
        ("truncated", "4 of 5 results left out (size limit max_tokens=20)")
    ]


async def test_search_skips_entries_without_the_needed_fields(fake_lightrag):
    found = fake_lightrag.data["data"]
    found["entities"] = [None, {"entity_name": "", "description": "d"}, {"entity_name": "X"}, found["entities"][1]]
    found["relationships"] = [{"src_id": "a", "description": "no target"}, "text"]
    found["chunks"] = [{"content": "no id"}, {"chunk_id": "c", "content": "  "}, found["chunks"][1]]
    env = await tools(fake_lightrag).search("Mira Holt")
    assert [i.ref for i in env.items] == ["entity:Glass Tower", "chunk-2"]


async def test_search_without_data_is_empty(fake_lightrag):
    fake_lightrag.data = {"status": "success", "message": "no context", "data": {}}
    assert (await tools(fake_lightrag).search("Mira Holt")).items == []


async def test_search_failure_status_is_an_upstream_error(fake_lightrag, caplog):
    fake_lightrag.data = {"status": "failure", "message": "storage at http://10.0.0.5 is down", "data": {}}
    with pytest.raises(SourceError) as exc:
        await tools(fake_lightrag).search("Mira Holt")
    assert str(exc.value) == "lightrag search failed (upstream error)"
    assert "10.0.0.5" in caplog.text


@pytest.mark.parametrize("call", ["search", "ask"])
async def test_short_queries_are_refused_before_any_request(fake_lightrag, call):
    with pytest.raises(SourceError) as exc:
        await getattr(tools(fake_lightrag), call)("  ab ")
    assert str(exc.value) == "query too short: LightRAG needs at least 3 characters"
    assert fake_lightrag.requests == []


async def test_ask_returns_one_synthesized_answer_with_its_files(fake_lightrag):
    env = await tools(fake_lightrag).ask("Wie sieht Mira Holt aus?", mode="naive")
    assert as_rows(env) == [
        (
            "answer",
            "Answer",
            "Mira Holt is tall, has grey eyes and wears a green coat.",
            True,
            {"files": f"{NOVEL}; {RULES}", "mode": "naive"},
        )
    ]
    body = {"query": "Wie sieht Mira Holt aus?", "mode": "naive", "include_references": True}
    assert fake_lightrag.bodies[-1] == body


async def test_ask_without_an_answer_fails(fake_lightrag):
    fake_lightrag.ask = {"response": "  ", "references": []}
    with pytest.raises(SourceError) as exc:
        await tools(fake_lightrag).ask("Mira Holt")
    assert str(exc.value) == "lightrag ask returned an empty answer"


async def test_documents_lists_file_status_size_and_title_page(fake_lightrag):
    fake_lightrag.documents = documents_reply([document(NOVEL), document(RULES, status="failed", chunks_count=None)])
    env = await tools(fake_lightrag).documents()
    assert fake_lightrag.bodies[-1] == {"page": 1, "page_size": 200, "sort_field": "file_path", "sort_direction": "asc"}
    assert as_rows(env) == [
        (
            NOVEL,
            NOVEL,
            "# Glass Tower (novel)\n\nA. N. Author\n\nHamburg 2014...",
            False,
            {"status": "processed", "chars": 433543, "chunks": 82, "indexed": "2026-10-08"},
        ),
        (
            RULES,
            RULES,
            "# Glass Tower - Rules\n\nA. N. Author\n\nHamburg 2014...",
            False,
            {"status": "failed", "chars": 433543, "indexed": "2026-10-08"},
        ),
    ]
    assert "error_msg" not in str(env.items)


async def test_documents_beyond_one_page_add_a_notice(fake_lightrag):
    fake_lightrag.documents = documents_reply(has_next=True)
    env = await tools(fake_lightrag).documents()
    assert [n.code for n in env.warnings] == ["truncated"]
    assert "first 200" in env.warnings[0].message


async def test_documents_without_a_list_is_an_upstream_error(fake_lightrag):
    fake_lightrag.documents = {"detail": "nope"}
    with pytest.raises(SourceError) as exc:
        await tools(fake_lightrag).documents()
    assert str(exc.value) == "lightrag documents failed (upstream error)"


async def test_the_drift_notice_rides_on_every_answer(fake_lightrag):
    drift = [Notice("upstream_drift", "Upstream tools changed (POST /query): facade update due")]
    t = tools(fake_lightrag, warnings=lambda: list(drift))
    for env in [await t.search("Mira Holt"), await t.ask("Mira Holt"), await t.documents()]:
        assert [n.code for n in env.warnings] == ["upstream_drift"]


def test_capabilities_names_scopes_timeouts_and_modes(fake_lightrag):
    caps = tools(fake_lightrag, timeout="20s", ask_timeout="90s").capabilities()
    assert [(c.name, c.scope, c.timeout) for c in caps] == [
        ("stories_search", "stories:read", 25.0),
        ("stories_ask", "stories:read", 95.0),
        ("stories_documents", "stories:read", 25.0),
    ]
    for cap in caps[:2]:
        assert get_args(get_type_hints(cap.handler, include_extras=True)["mode"]) == (
            "local",
            "global",
            "hybrid",
            "naive",
            "mix",
        )
    assert "stories_search" in caps[1].description  # ask points to the faster tool


@pytest.mark.parametrize(
    "value,expected",
    [
        (1791455289, "2026-10-08"),
        (1791368889.5, "2026-10-07"),
        ("2026-10-08T10:37:24.854978+00:00", "2026-10-08"),
        ("yesterday", None),
        (True, None),
        (10**20, None),
        (None, None),
    ],
)
def test_day_of_lightrag_timestamps(value, expected):
    assert day(value) == expected
```

- [ ] **Step 2: Rot prüfen**

Run: `rtk proxy uv run pytest -q tests/sources/lightrag/test_capabilities.py`
Expected: FAIL beim Sammeln, `ModuleNotFoundError: No module named 'knowledge_proxy.sources.lightrag.capabilities'`.

- [ ] **Step 3: Die Tools implementieren**

`src/knowledge_proxy/sources/lightrag/capabilities.py`:

```python
"""Facade tools for LightRAG. Tool texts live here; the source purpose comes from the config."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from pydantic import Field

from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.envelope import Envelope, Item, Notice
from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.lightrag.config import LightRagConfig
from knowledge_proxy.sources.lightrag.upstream import LightRagUpstream, _short

log = logging.getLogger(__name__)

# Upstream operation -> facade tool suffixes that depend on it (drift check and `kp upstream accept` pin these).
USED_BY: dict[str, tuple[str, ...]] = {
    "POST /query/data": ("search",),
    "POST /query": ("ask",),
    "POST /documents/paginated": ("documents",),
}

Mode = Literal["local", "global", "hybrid", "naive", "mix"]  # no "bypass": it only relays to the LLM
SEP = "<SEP>"  # LightRAG's separator inside merged graph values
MIN_QUERY = 3  # LightRAG refuses shorter queries
CHARS_PER_TOKEN = 4  # the proxy's own size cap of a search result: 4 characters of content per token
PAGE_SIZE = 200  # LightRAG's largest page of /documents/paginated
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def budget(max_tokens: int) -> dict[str, int]:
    """LightRAG's own token budget, split like its defaults (entities 6000 and relations 8000 of 30000)."""
    return {
        "max_total_tokens": max_tokens,
        "max_entity_tokens": max(1, max_tokens // 5),
        "max_relation_tokens": max(1, max_tokens * 4 // 15),
    }


def day(value: Any) -> str | None:
    """UTC date of a LightRAG timestamp: Unix seconds (graph) or ISO text (documents)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        try:
            return datetime.fromtimestamp(value, UTC).date().isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str) and _DATE.match(value):
        return value[:10]
    return None


def _parts(value: Any) -> list[str]:
    return [part.strip() for part in str(value or "").split(SEP) if part.strip()]


def _files(value: Any) -> str:
    # One string like Hindsight's tags: the text block for LLM clients shows scalar meta values only.
    return "; ".join(dict.fromkeys(_parts(value)))


def _meta(**values: Any) -> dict[str, Any]:
    return {key: value for key, value in values.items() if value not in (None, "")}


def _name(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def entity_item(entity: Any) -> Item | None:
    if not isinstance(entity, dict):
        return None
    name, text = _name(entity.get("entity_name")), "\n".join(_parts(entity.get("description")))
    if not name or not text:
        return None
    kind = entity.get("entity_type")
    meta = _meta(
        kind="entity",
        type=str(kind) if kind else None,
        files=_files(entity.get("file_path")),
        indexed=day(entity.get("created_at")),
    )
    return Item(ref=f"entity:{name}", title=name, content=text, synthesized=True, meta=meta)


def relation_item(relation: Any) -> Item | None:
    if not isinstance(relation, dict):
        return None
    source, target = _name(relation.get("src_id")), _name(relation.get("tgt_id"))
    text = "\n".join(_parts(relation.get("description")))
    if not source or not target or not text:
        return None
    meta = _meta(
        kind="relation",
        keywords=", ".join(_parts(relation.get("keywords"))),
        files=_files(relation.get("file_path")),
        indexed=day(relation.get("created_at")),
    )
    return Item(
        ref=f"relation:{source}→{target}", title=f"{source} → {target}", content=text, synthesized=True, meta=meta
    )


def passage_item(chunk: Any) -> Item | None:
    if not isinstance(chunk, dict):
        return None
    ref, path = _name(chunk.get("chunk_id")), _name(chunk.get("file_path"))
    text = str(chunk.get("content") or "").strip()
    if not ref or not text:
        return None
    return Item(ref=ref, title=path, content=text, meta=_meta(kind="passage", file=path))


def document_item(doc: Any) -> Item | None:
    if not isinstance(doc, dict) or not (path := _name(doc.get("file_path"))):
        return None
    status, chars, chunks = doc.get("status"), doc.get("content_length"), doc.get("chunks_count")
    meta = _meta(
        status=str(status) if status else None,
        chars=chars if isinstance(chars, int) else None,
        chunks=chunks if isinstance(chunks, int) else None,
        indexed=day(doc.get("updated_at")),
    )
    return Item(ref=path, title=path, content=str(doc.get("content_summary") or "").strip(), meta=meta)


def _list(data: Any, key: str) -> list[Any]:
    value = data.get(key) if isinstance(data, dict) else None
    return value if isinstance(value, list) else []


def _cap(items: list[Item], limit: int) -> tuple[list[Item], int, bool]:
    """Keep items while their content fits `limit` characters and drop the rest from the end. A first item
    longer than the whole limit is cut instead, so a small budget never returns nothing.
    Returns (kept, dropped, first item cut)."""
    total = 0
    for index, item in enumerate(items):
        total += len(item.content)
        if total <= limit:
            continue
        if index == 0:
            return [replace(item, content=item.content[: max(1, limit - 1)] + "…")], len(items) - 1, True
        return items[:index], len(items) - index, False
    return items, 0, False


def _check_query(text: str) -> None:
    if len(text.strip()) < MIN_QUERY:
        raise SourceError(f"query too short: LightRAG needs at least {MIN_QUERY} characters")


class LightRagTools:
    def __init__(
        self,
        name: str,
        config: LightRagConfig,
        upstream: LightRagUpstream,
        warnings: Callable[[], list[Notice]],
    ):
        self.name = name
        self.config = config
        self.upstream = upstream
        self._warnings = warnings

    def _envelope(self, items: list[Item], extra: list[Notice] | None = None) -> Envelope:
        return Envelope(
            source=self.name, trust=self.config.trust, items=items, warnings=self._warnings() + (extra or [])
        )

    async def search(self, query: str, mode: Mode = "mix", max_tokens: int | None = None) -> Envelope:
        _check_query(query)
        tokens = max_tokens or self.config.max_tokens
        body = {"query": query, "mode": mode, **budget(tokens)}
        data = await self.upstream.request("search", "POST", "/query/data", self.config.timeout, body)
        if data.get("status") == "failure":
            log.warning("lightrag search reported a failure: %s", _short(data.get("message")))
            raise SourceError("lightrag search failed (upstream error)")
        found = data.get("data")
        items = [
            item
            for item in (
                *map(entity_item, _list(found, "entities")),
                *map(relation_item, _list(found, "relationships")),
                *map(passage_item, _list(found, "chunks")),
            )
            if item is not None
        ]
        kept, dropped, cut = _cap(items, CHARS_PER_TOKEN * tokens)
        extra = []
        if dropped or cut:
            message = f"{dropped} of {len(items)} results left out{', the first one shortened' if cut else ''}"
            extra.append(Notice("truncated", f"{message} (size limit max_tokens={tokens})"))
        return self._envelope(kept, extra)

    async def ask(self, question: str, mode: Mode = "mix") -> Envelope:
        _check_query(question)
        body = {"query": question, "mode": mode, "include_references": True}
        data = await self.upstream.request("ask", "POST", "/query", self.config.ask_timeout, body)
        answer = data.get("response")
        if not isinstance(answer, str) or not answer.strip():
            raise SourceError("lightrag ask returned an empty answer")
        refs = [ref for ref in _list(data, "references") if isinstance(ref, dict)]
        files = _files(SEP.join(str(ref.get("file_path") or "") for ref in refs))
        item = Item(
            ref="answer", title="Answer", content=answer.strip(), synthesized=True, meta=_meta(files=files, mode=mode)
        )
        return self._envelope([item])

    async def documents(self, default_workspace: bool = False) -> Envelope:
        body = {"page": 1, "page_size": PAGE_SIZE, "sort_field": "file_path", "sort_direction": "asc"}
        data = await self.upstream.request(
            "documents", "POST", "/documents/paginated", self.config.timeout, body, default_workspace=default_workspace
        )
        if not isinstance(data.get("documents"), list):
            log.warning("lightrag documents returned no document list: %s", _short(data))
            raise SourceError("lightrag documents failed (upstream error)")
        items = [item for item in map(document_item, data["documents"]) if item is not None]
        extra = []
        pagination = data.get("pagination")
        if isinstance(pagination, dict) and pagination.get("has_next"):
            message = f"more than {PAGE_SIZE} documents: this list shows the first {PAGE_SIZE} by file name"
            extra.append(Notice("truncated", message))
        return self._envelope(items, extra)

    def capabilities(self) -> list[Capability]:
        n, cfg = self.name, self.config

        async def search(
            query: str,
            mode: Mode = "mix",
            max_tokens: Annotated[int, Field(ge=1, le=30000)] | None = None,
        ) -> Envelope:
            return await self.search(query, mode, max_tokens)

        async def ask(question: str, mode: Mode = "mix") -> Envelope:
            return await self.ask(question, mode)

        async def documents() -> Envelope:
            return await self.documents()

        return [
            Capability(
                f"{n}_search",
                "Search the documents without an LLM answer (a few seconds). Returns knowledge-graph entities and "
                "relations (summaries LightRAG's LLM wrote at ingestion, marked synthesized) and original text "
                "passages (quotable), each with its file. mode: mix (default; graph and passages), local "
                "(entities), global (relations), hybrid (local and global), naive (passages only, fastest, no LLM). "
                f"max_tokens caps the result size (default {cfg.max_tokens}); below about 5000 LightRAG leaves "
                "no room for passages.",
                f"{n}:read",
                search,
                timeout=cfg.timeout + 5,
            ),
            Capability(
                f"{n}_ask",
                "Answer from LightRAG's own LLM over the documents, with the files it used (synthesized; slow, "
                f"can take up to {int(cfg.ask_timeout)} s). Prefer {n}_search when you can answer from the "
                f"passages yourself. mode as in {n}_search.",
                f"{n}:read",
                ask,
                timeout=cfg.ask_timeout + 5,
            ),
            Capability(
                f"{n}_documents",
                "List the documents of this collection: file, processing status, size in characters, chunks, "
                "indexed date and the first lines of the text (often the title page). Fast, no LLM.",
                f"{n}:read",
                documents,
                timeout=cfg.timeout + 5,
            ),
        ]
```

- [ ] **Step 4: Grün prüfen**

Run: `rtk proxy uv run pytest -q tests/sources/lightrag/test_capabilities.py`
Expected: PASS, `24 passed`.

Run: `rtk proxy uv run pytest -q`
Expected: PASS, `613 passed`.

- [ ] **Step 5: Commit**

```bash
/usr/bin/git add src/knowledge_proxy/sources/lightrag/capabilities.py tests/sources/lightrag/test_capabilities.py
/usr/bin/git commit -m "feat(lightrag): search, ask and documents tools with budget, item mapping and truncation"
```

---

### Task 4: Quelle, Registry, Lock und Beispiel-Config

**Files:**
- Modify: `src/knowledge_proxy/sources/lightrag/__init__.py`, `src/knowledge_proxy/core/registry.py`, `config.example.toml`, `tests/test_example_config.py`
- Create: `src/knowledge_proxy/sources/lightrag/contract.lock.json` (Kopie der Plan-Beilage)
- Test: `tests/sources/lightrag/test_source.py`

**Interfaces:**
- Consumes: `DriftWatch`, `smoke_warnings` (Task 1), `LightRagConfig`, `LightRagUpstream` (Task 2), `USED_BY`, `LightRagTools` (Task 3), `resolve_secret`, `cmd_upstream`, `build_server`.
- Produces: `sources.lightrag.LOCK_PATH`, `LightRagSource(name, config, upstream)` (Attribute `name`, `config`, `upstream`, `trust`, `purpose`, `used_by`, `drift`, `lock_path`; `capabilities()`, `async contract()`, `async start()`, `async stop()`, `async smoke()`), `build(name, section, app) -> LightRagSource`; Registry-Typ `"lightrag"`.

- [ ] **Step 1: Die fehlschlagenden Tests schreiben**

`tests/sources/lightrag/test_source.py`:

```python
import httpx2
import pytest
from fake_lightrag import NOVEL, RULES, document, documents_reply
from fastmcp.utilities.tests import asgi_client

from knowledge_proxy.cli import cmd_upstream
from knowledge_proxy.core.auth import ClientRegistry, hash_token
from knowledge_proxy.core.config import AppConfig, ClientConfig, ConfigError, ServerConfig
from knowledge_proxy.core.drift import HasContract, load_lock, write_lock
from knowledge_proxy.core.observability import CallLog
from knowledge_proxy.core.registry import build_sources
from knowledge_proxy.core.source import Source
from knowledge_proxy.interfaces.mcp.server import build_server
from knowledge_proxy.sources.lightrag import LOCK_PATH, LightRagSource, build
from knowledge_proxy.sources.lightrag.config import LightRagConfig
from knowledge_proxy.sources.lightrag.upstream import LightRagUpstream


def make_source(fake, tmp_path, name="stories", **overrides):
    cfg = LightRagConfig(**{"type": "lightrag", "purpose": "The user's books.", "url": "http://rag:9621", **overrides})
    source = LightRagSource(name, cfg, LightRagUpstream(cfg.url, "RAG-KEY", cfg.workspace, fake.transport()))
    source.lock_path = tmp_path / "contract.lock.json"
    return source


def section(**overrides):
    return {"type": "lightrag", "purpose": "p", "url": "http://rag:9621", **overrides}


def app(tmp_path, sources):
    return AppConfig(server=ServerConfig(), clients={}, sources=sources, data_dir=tmp_path)


def test_source_satisfies_protocols(fake_lightrag, tmp_path):
    source = make_source(fake_lightrag, tmp_path)
    assert isinstance(source, Source)
    assert isinstance(source, HasContract)
    assert source.used_by == {
        "POST /query/data": ["stories_search"],
        "POST /query": ["stories_ask"],
        "POST /documents/paginated": ["stories_documents"],
    }


async def test_a_changed_request_schema_adds_the_drift_notice(fake_lightrag, tmp_path):
    source = make_source(fake_lightrag, tmp_path)
    write_lock(source.lock_path, await source.contract())
    schema = fake_lightrag.openapi["components"]["schemas"]["QueryRequest"]
    schema["properties"]["stream"] = {"type": "boolean"}  # QueryRequest is shared by /query and /query/data
    await source.drift.check()
    env = await next(c for c in source.capabilities() if c.name == "stories_search").handler(query="Mira Holt")
    assert [(n.code, n.message) for n in env.warnings] == [
        (
            "upstream_drift",
            "Upstream tools changed (POST /query, POST /query/data): facade update due – kp upstream diff stories",
        )
    ]


async def test_smoke_counts_documents_searches_naive_and_warns_without_lock(fake_lightrag, tmp_path):
    source = make_source(fake_lightrag, tmp_path, smoke_query="Glass Tower")
    result = await source.smoke()
    assert result.ok
    assert result.detail == "2 documents, search ok (5 results)"
    assert result.warnings == ["no contract lock – run `kp upstream accept stories`"]
    assert fake_lightrag.bodies[-1]["mode"] == "naive"
    assert fake_lightrag.bodies[-1]["query"] == "Glass Tower"
    write_lock(source.lock_path, await source.contract())
    assert (await source.smoke()).warnings == []


async def test_smoke_warns_about_failed_documents(fake_lightrag, tmp_path):
    fake_lightrag.documents = documents_reply([document(NOVEL), document(RULES, status="failed")])
    source = make_source(fake_lightrag, tmp_path)
    write_lock(source.lock_path, await source.contract())
    result = await source.smoke()
    assert result.ok
    assert result.warnings == [f"failed documents (1): {RULES}"]


async def test_smoke_warns_when_lightrag_ignores_the_workspace(fake_lightrag, tmp_path):
    source = make_source(fake_lightrag, tmp_path, workspace="papers")
    write_lock(source.lock_path, await source.contract())
    result = await source.smoke()
    assert result.ok
    assert result.warnings == [
        "workspace 'papers' seems ignored by LightRAG: it lists the same documents as the default workspace"
    ]
    fake_lightrag.workspaces["papers"] = documents_reply([document("Attention Is All You Need.md")])
    assert (await source.smoke()).warnings == []
    listed = [
        r.headers.get("lightrag-workspace") for r in fake_lightrag.requests if r.url.path == "/documents/paginated"
    ]
    assert listed[-2:] == ["papers", None]  # own workspace, then the default for the comparison


async def test_smoke_fails_on_a_missing_operation(fake_lightrag, tmp_path):
    del fake_lightrag.openapi["paths"]["/documents/paginated"]
    result = await make_source(fake_lightrag, tmp_path).smoke()
    assert not result.ok
    assert result.detail == "upstream operations missing: ['POST /documents/paginated']"


async def test_smoke_fails_when_unreachable(fake_lightrag, tmp_path):
    fake_lightrag.error = httpx2.ConnectError("refused")
    result = await make_source(fake_lightrag, tmp_path).smoke()
    assert not result.ok
    assert "lightrag contract failed (unreachable)" in result.detail


async def test_start_and_stop_do_not_hang(fake_lightrag, tmp_path):
    source = make_source(fake_lightrag, tmp_path)
    await source.start()
    assert source.drift.running
    await source.stop()
    assert not source.drift.running


async def test_through_mcp_three_tools_files_in_the_text_and_bad_arguments_refused(fake_lightrag, tmp_path):
    source = make_source(fake_lightrag, tmp_path)
    registry = ClientRegistry({"desk": ClientConfig(token_sha256=hash_token("client-token"), scopes=["stories:read"])})
    mcp = build_server([source], registry, CallLog(tmp_path / "calls.jsonl"))
    async with asgi_client(mcp, auth="client-token") as client:
        listed = sorted(t.name for t in await client.list_tools())
        found = await client.call_tool("stories_search", {"query": "Mira Holt", "mode": "naive"})
        bypass = await client.call_tool(
            "stories_ask", {"question": "Mira Holt", "mode": "bypass"}, raise_on_error=False
        )
        too_big = await client.call_tool(
            "stories_search", {"query": "Mira Holt", "max_tokens": 30001}, raise_on_error=False
        )
    assert listed == ["stories_ask", "stories_documents", "stories_search"]
    kinds = [item["meta"]["kind"] for item in found.structured_content["items"]]
    assert kinds == ["entity", "entity", "relation", "passage", "passage"]
    assert found.structured_content["trust"] == {"level": "selected", "rank": 2}
    assert f'files="{NOVEL}; {RULES}"' in found.content[0].text  # the text block shows scalar meta only
    assert bypass.is_error
    assert too_big.is_error
    calls = [r.url.path for r in fake_lightrag.requests if r.url.path != "/openapi.json"]  # drift check at start
    assert calls == ["/query/data"]  # the refused calls sent nothing
    assert "client-token" not in str([dict(r.headers) for r in fake_lightrag.requests])


async def test_kp_upstream_accept_and_diff_work_for_rest_operations(fake_lightrag, tmp_path, capsys):
    source = make_source(fake_lightrag, tmp_path)
    assert await cmd_upstream("accept", "stories", [source]) == 0
    assert sorted(load_lock(source.lock_path)["tools"]) == [
        "POST /documents/paginated",
        "POST /query",
        "POST /query/data",
    ]
    fake_lightrag.openapi["components"]["schemas"]["DocStatus"]["enum"].append("archived")
    assert await cmd_upstream("diff", "stories", [source]) == 2
    report = capsys.readouterr().out
    assert "## POST /documents/paginated" in report
    assert any(line.startswith("+") and '"archived"' in line for line in report.splitlines())
    assert "Affected facade tools: stories_documents" in report


def test_build_without_token_and_with_a_missing_one(monkeypatch, tmp_path):
    assert isinstance(build("stories", section(), app(tmp_path, {})), LightRagSource)
    monkeypatch.delenv("KP_TEST_RAG_TOKEN", raising=False)
    with pytest.raises(ConfigError) as exc:
        build("stories", section(token_env="KP_TEST_RAG_TOKEN"), app(tmp_path, {}))
    assert "source 'stories'" in str(exc.value)


def test_build_rejects_an_invalid_section(tmp_path):
    with pytest.raises(ConfigError) as exc:
        build("stories", {"type": "lightrag", "url": "http://rag:9621"}, app(tmp_path, {}))
    assert "purpose" in str(exc.value)


def test_registry_builds_two_instances_with_separate_tools(monkeypatch, tmp_path):
    monkeypatch.setenv("KP_TEST_RAG_TOKEN", "secret")
    sources = build_sources(
        app(tmp_path, {"stories": section(token_env="KP_TEST_RAG_TOKEN"), "library": section(workspace="papers")})
    )
    assert [type(s).__name__ for s in sources] == ["LightRagSource", "LightRagSource"]
    assert [c.name for s in sources for c in s.capabilities()] == [
        "stories_search",
        "stories_ask",
        "stories_documents",
        "library_search",
        "library_ask",
        "library_documents",
    ]


def test_the_shipped_lock_pins_the_three_operations():
    lock = load_lock(LOCK_PATH)
    assert lock is not None
    assert sorted(lock["tools"]) == ["POST /documents/paginated", "POST /query", "POST /query/data"]
    assert lock["server_version"] == "0344"
```

In `tests/test_example_config.py`:

Alt:
```python
from knowledge_proxy.sources.hindsight.config import HindsightConfig
```
Neu:
```python
from knowledge_proxy.sources.hindsight.config import HindsightConfig
from knowledge_proxy.sources.lightrag.config import LightRagConfig
```

Alt:
```python
    WikiConfig(**raw["sources"]["facts_wiki"])
```
Neu:
```python
    WikiConfig(**raw["sources"]["facts_wiki"])
    LightRagConfig(**raw["sources"]["stories"])
```

- [ ] **Step 2: Rot prüfen**

Run: `rtk proxy uv run pytest -q tests/sources/lightrag/test_source.py tests/test_example_config.py`
Expected: FAIL beim Sammeln, `ImportError: cannot import name 'LOCK_PATH' from 'knowledge_proxy.sources.lightrag'`.

- [ ] **Step 3: Die Quelle schreiben**

`src/knowledge_proxy/sources/lightrag/__init__.py` vollständig ersetzen:

```python
"""LightRAG (HKUDS/LightRAG) as a read-only document source."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.config import AppConfig, ConfigError, resolve_secret
from knowledge_proxy.core.drift import Contract, DriftWatch, smoke_warnings
from knowledge_proxy.core.envelope import Envelope
from knowledge_proxy.core.source import SmokeResult
from knowledge_proxy.sources.lightrag.capabilities import USED_BY, LightRagTools
from knowledge_proxy.sources.lightrag.config import LightRagConfig
from knowledge_proxy.sources.lightrag.upstream import LightRagUpstream

LOCK_PATH = Path(__file__).with_name("contract.lock.json")
MAX_LISTED = 5  # failed documents named in a smoke warning


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


class LightRagSource:
    lock_path: Path = LOCK_PATH

    def __init__(self, name: str, config: LightRagConfig, upstream: LightRagUpstream):
        self.name = name
        self.config = config
        self.upstream = upstream
        self.trust = config.trust
        self.purpose = config.purpose
        self.used_by = {op: [f"{name}_{suffix}" for suffix in tools] for op, tools in USED_BY.items()}
        self.drift = DriftWatch(self, config.drift_check_interval)
        self._tools = LightRagTools(name, config, upstream, self.drift.notices)

    def capabilities(self) -> list[Capability]:
        return self._tools.capabilities()

    async def contract(self) -> Contract:
        return await self.upstream.contract(self.used_by, self.config.timeout)

    async def start(self) -> None:
        self.drift.start()

    async def stop(self) -> None:
        await self.drift.stop()

    async def smoke(self) -> SmokeResult:
        started = time.perf_counter()
        try:
            report = await self.drift.current()
            if report.missing:
                detail = f"upstream operations missing: {sorted(report.missing)}"
                return SmokeResult(self.name, False, detail, _ms(started))
            documents = await self._tools.documents()
            found = await self._tools.search(self.config.smoke_query, "naive")
            ignored = self.config.workspace is not None and await self._same_as_default(documents)
        except Exception as exc:
            reason = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
            return SmokeResult(self.name, False, reason, _ms(started))
        warnings = smoke_warnings(self.name, report)
        if ignored:
            warnings.append(
                f"workspace {self.config.workspace!r} seems ignored by LightRAG: it lists the same documents as the "
                "default workspace"
            )
        failed = [item.ref for item in documents.items if item.meta.get("status") == "failed"]
        if failed:
            more = " …" if len(failed) > MAX_LISTED else ""
            warnings.append(f"failed documents ({len(failed)}): {', '.join(failed[:MAX_LISTED])}{more}")
        detail = f"{len(documents.items)} documents, search ok ({len(found.items)} results)"
        return SmokeResult(self.name, True, detail, _ms(started), warnings)

    async def _same_as_default(self, documents: Envelope) -> bool:
        """True if the workspace lists exactly the documents of the default workspace: LightRAG then ignores the
        header, and this instance would show another collection."""
        default = await self._tools.documents(default_workspace=True)
        own = {item.ref for item in documents.items}
        return bool(own) and own == {item.ref for item in default.items}


def build(name: str, section: dict[str, Any], app: AppConfig) -> LightRagSource:
    try:
        config = LightRagConfig(**section)
    except ValidationError as exc:
        raise ConfigError(f"source {name!r}: {exc}") from None
    token = None
    if config.token_env or config.token_file:
        try:
            token = resolve_secret(section, "token")
        except ConfigError as exc:
            raise ConfigError(f"source {name!r}: {exc}") from None
    return LightRagSource(name, config, LightRagUpstream(config.url, token, config.workspace))
```

- [ ] **Step 4: Registry, Lock und Beispiel-Config**

In `src/knowledge_proxy/core/registry.py`:

Alt:
```python
    from knowledge_proxy.sources import hindsight, wiki

    return {"hindsight": hindsight.build, "wiki": wiki.build}
```
Neu:
```python
    from knowledge_proxy.sources import hindsight, lightrag, wiki

    return {"hindsight": hindsight.build, "wiki": wiki.build, "lightrag": lightrag.build}
```

Den Lock aus der Plan-Beilage übernehmen (er stammt aus der laufenden Instanz, siehe „Verifizierte Fakten“; Task 6 bestätigt ihn mit `kp upstream diff`):

```bash
cp docs/superpowers/plans/2026-10-13-plan-6-contract.lock.json src/knowledge_proxy/sources/lightrag/contract.lock.json
```

An `config.example.toml` anhängen (eine Leerzeile davor):

```toml
# LightRAG (spec §8a): read-only, one section per collection (instance). You load documents yourself
# (LightRAG's WebUI or REST); the proxy only searches, asks and lists. Clients need "<name>:read".
[sources.stories]
type = "lightrag"
purpose = """The user's own German-language books: a fantasy novel and a role-playing rulebook. \
Use for questions about these stories, their characters and rules, or when another source points to \
the user's books. Ask in German."""
url = "http://lightrag:8081"                   # API base (the container port; natively e.g. http://127.0.0.1:20005)
token_file = "/run/secrets/lightrag_token"     # LIGHTRAG_API_KEY, sent as X-API-Key to url only; optional
# workspace = "stories"                        # optional: header LIGHTRAG-WORKSPACE; kp smoke warns if LightRAG ignores it
trust = "selected"
timeout = "30s"                                # search, documents, contract
ask_timeout = "120s"                           # ask: LightRAG's own LLM answers (about 40 s measured)
max_tokens = 8000                              # default size budget of <name>_search
smoke_query = "overview"                       # kp smoke runs it as mode naive (no LLM)
drift_check_interval = "1h"
```

- [ ] **Step 5: Grün prüfen**

Run: `rtk proxy uv run pytest -q tests/sources/lightrag tests/test_example_config.py`
Expected: PASS, `61 passed`.

Run: `rtk proxy uv run pytest -q`
Expected: PASS, `627 passed`.

- [ ] **Step 6: Commit**

```bash
/usr/bin/git add src/knowledge_proxy/sources/lightrag src/knowledge_proxy/core/registry.py config.example.toml tests/test_example_config.py tests/sources/lightrag/test_source.py
/usr/bin/git commit -m "feat(lightrag): source with smoke and drift watch, registry entry, contract lock, example config"
```

---

### Task 5: Doku

**Files:**
- Create: `src/knowledge_proxy/sources/lightrag/README.md`
- Modify: `README.md`, `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md`, `docs/superpowers/plans/2026-10-05-plan-1-handoff.md`, dieser Plan

- [ ] **Step 1: `src/knowledge_proxy/sources/lightrag/README.md`**

```markdown
# Source: LightRAG

Read-only adapter for a LightRAG server (HKUDS/LightRAG, tested with 1.5.7, API version `0344`), one config
section per collection. Design: spec §8a.

| Facade tool | Upstream | Notes |
|---|---|---|
| `<name>_search` | `POST /query/data` | context without an LLM answer: entities and relations (LLM summaries from ingestion, `synthesized`) and original passages; `mode` local/global/hybrid/naive/mix (no `bypass`), size budget `max_tokens` |
| `<name>_ask` | `POST /query` | LightRAG's own LLM answers with the files it used; slow (about 40 s measured) |
| `<name>_documents` | `POST /documents/paginated` | first 200 documents by file name: status, size, chunks, indexed date, first lines |

REST over `httpx2`, a short-lived client per call, no redirects and no proxy settings from the environment: the
key (`X-API-Key`) goes to `url` only, no client header goes upstream. `workspace` adds the header
`LIGHTRAG-WORKSPACE`. Upstream error texts go to the log only; clients get `lightrag <op> failed (...)`.

## Result shape

- `search` items carry `meta.kind` (`entity`, `relation`, `passage`) and `files` (one string, `; ` between
  files). Entities and relations also carry `indexed` (the ingestion date, not the date of the content).
- LightRAG's own budget (`max_total_tokens` and its entity and relation shares) keeps answers small (measured
  with `mix`: 8000 tokens gave 6 entities, 10 relations, 2 passages, 24,000 characters; 4000 tokens no passage at
  all, because LightRAG keeps part of the budget for its own prompt). The proxy also caps the content at 4
  characters per token and drops results from the end (notice `truncated`).
- Every mode except `naive` sends the query to the LLM LightRAG is configured with.

## Upgrading LightRAG deliberately

1. `kp upstream diff <name>` shows what changed in the three pinned operations against `contract.lock.json`
   (request and response schemas from `/openapi.json`, `$ref`s resolved).
2. Adapt `capabilities.py` (and `USED_BY` if dependencies change), run `uv run pytest`.
3. `kp upstream accept <name>`, then commit the lock file together with the adapter change.

All LightRAG instances share the lock: fine as long as they run the same LightRAG version. A changed or
missing operation adds an `upstream_drift` notice to every result of the source; no tool is hidden.
`/openapi.json` must stay reachable for the proxy (with the key is enough).
```

- [ ] **Step 2: `README.md`**

Einleitung:

Alt:
```markdown
also gets `propose` (pull requests) or `write` (direct commits), see "Wiki write tools".
```
Neu:
```markdown
also gets `propose` (pull requests) or `write` (direct commits), see "Wiki write tools". LightRAG
collections are read-only sources (`search`, `ask`, `documents`), see `src/knowledge_proxy/sources/lightrag/README.md`.
```

Härtungs-Checkliste, Einleitungssatz:

Alt:
```markdown
v1 has the Hindsight and wiki sources: do the Hindsight, Forgejo, Hermes, Clients, Rotation and
Verify items now; the LightRAG items and removing Hermes' LightRAG key follow when that source exists
in the proxy.
```
Neu:
```markdown
Do the items of every source you use, then Hermes, Clients, Rotation and Verify.
```

LightRAG-Block:

Alt:
```markdown
**LightRAG (on reinstall)**
- [ ] Only `ai_internal`, no LAN port; `WHITELIST_PATHS=/health` (otherwise `/api/*` is open
      without auth); key only in the proxy.
```
Neu:
```markdown
**LightRAG**
- [ ] Bound to `127.0.0.1` natively, only `ai_internal` in a container, no LAN port. Its WebUI cannot be
      secured as well as the API.
- [ ] `LIGHTRAG_API_KEY` set and `WHITELIST_PATHS=/health` (otherwise `/api/*` is open without auth). Only the
      proxy and you as admin have the key; rotate a key used during development.
- [ ] `/openapi.json` stays reachable for the proxy (with the key is enough): the drift check reads it.
- [ ] Several workspaces in one container share one key: only the proxy's scopes keep them apart. `kp smoke`
      warns if LightRAG ignores an instance's `workspace` (same documents as the default workspace).
```

Hermes:

Alt:
```markdown
- [ ] In `ai_shared`; remove Hindsight key, LightRAG key and Forgejo token; add the proxy token;
      replace the memory skills with the proxy tools; routing hints from the replaced skills move
      into the `purpose` fields.
```
Neu:
```markdown
- [ ] In `ai_shared`; remove Hindsight key and Forgejo token (Hermes never had LightRAG access); add the
      proxy token (for LightRAG `<name>:read` per instance); replace the memory skills with the proxy tools;
      routing hints from the replaced skills move into the `purpose` fields.
```

Betriebshinweise:

Alt:
```markdown
- **One lock per adapter type.** `contract.lock.json` sits next to the adapter, so two `type = "hindsight"` instances share it. Fine as long as they point at the same Hindsight version.
```
Neu:
```markdown
- **One lock per adapter type.** `contract.lock.json` sits next to the adapter, so two `type = "hindsight"` (or `"lightrag"`) instances share it. Fine as long as they point at the same upstream version.
```

Alt:
```markdown
- **Wrong upstream token.** Hindsight answers 401, which surfaces as `MCPError` / "Server returned an error response" at connect in `kp smoke` and the log.
```
Neu:
```markdown
- **Wrong upstream token.** Hindsight answers 401, which surfaces as `MCPError` / "Server returned an error response" at connect in `kp smoke` and the log. LightRAG answers 401 or 403: `lightrag <op> failed (HTTP 403, check the API key)`.
- **LightRAG.** `<name>_search` returns entities and relations (LightRAG's LLM summaries, `synthesized`) and original passages within `max_tokens` (default 8000); `<name>_ask` waits for LightRAG's own LLM (about 40 s measured), so Claude Desktop often gets a job ticket. Every mode except `naive` sends the query to the LLM LightRAG is configured with. If LightRAG's reranker fails, LightRAG silently keeps the original order: neither the proxy nor `kp smoke` sees it, only LightRAG's log. Details: `src/knowledge_proxy/sources/lightrag/README.md`.
```

Upgrade-Abschnitt:

Alt:
```markdown
Run it where Hindsight is reachable (on the Mini via `127.0.0.1:30007`, see Development).
Details: `src/knowledge_proxy/sources/hindsight/README.md`.
```
Neu:
```markdown
Run it where the upstream is reachable (on the Mini: Hindsight via `127.0.0.1:30007`, see Development;
LightRAG via its `url`). Details: `src/knowledge_proxy/sources/hindsight/README.md` and
`src/knowledge_proxy/sources/lightrag/README.md`.
```

- [ ] **Step 3: Spec, Übergabe und Plan dem Code nachziehen**

- Spec, Status (Zeile 10): „Die Quelle LightRAG (§8a, Plan 6) ist mit dem User entworfen (2026-10-13), noch nicht umgesetzt.“ → „Die Quelle LightRAG (§8a, Plan 6) ist umgesetzt und mit dem Code abgeglichen (<Datum>); die Inbetriebnahme (Plan 6, Task 6) macht der User.“ Weicht der Code nach den Reviews von §8a ab (Texte, Grenzen, Felder), §8a, §13, §17 und §19 (umgesetzte Zeilenzahl ohne Leerzeilen: `grep -cv '^\s*$\|^\s*#' src/knowledge_proxy/sources/lightrag/*.py`) nachziehen.
- Übergabe (`docs/superpowers/plans/2026-10-05-plan-1-handoff.md`): oben in „Nächste Schritte“ Etappe 2 abhaken, einen Abschnitt „Stand Plan 6“ mit Suite-Zahl und Laufzeit, Review-Funden und bewusst Offenem anlegen, Plan 6 in die Liste der Pläne aufnehmen.
- Dieser Plan: am Anfang die Zeile „> **Umgesetzt <Datum>:** Was der Code anders macht als der Plan-Text, steht am Ende unter „Abweichungen nach Review“.“ und am Ende den Abschnitt „Abweichungen nach Review“ (jede Abweichung mit Grund und Commit).

- [ ] **Step 4: Prüfen und Commit**

Run: `rtk proxy uv run pytest -q`
Expected: PASS (627 plus die Tests aus Review-Fixes).

```bash
/usr/bin/git add README.md src/knowledge_proxy/sources/lightrag/README.md docs/superpowers
/usr/bin/git commit -m "docs: LightRAG source in README, source README, spec, handoff and plan deviations"
```

---

### Task 6: Inbetriebnahme (User, manuell)

Nach dem Merge im Haupt-Checkout; `kp serve` in Terminal.app, nicht aus einem Worktree.

- [ ] **Step 1: Config.** In `knowledge-proxy.local.toml` eine Sektion `[sources.stories]` wie in `config.example.toml`, mit `url = "http://127.0.0.1:20005"` (nativ auf dem Mini) und `token_file` auf eine Datei mit LightRAGs API-Key (z. B. `~/.config/knowledge-proxy/lightrag_token`, Rechte 0600); einen `purpose`, der Thema und Sprache nennt. Dem Client `desktop` den Scope `stories:read` geben.
- [ ] **Step 2: Vertrag.** `KP_CONFIG=knowledge-proxy.local.toml uv run kp upstream diff stories` → Exit 0 (der Lock passt zur laufenden Instanz). Exit 2 mit Änderungen: Report lesen; passt der Adapter weiter, `kp upstream accept stories` und den Lock committen.
- [ ] **Step 3: Smoke.** `KP_CONFIG=knowledge-proxy.local.toml uv run kp smoke` → `stories: ok … 2 documents, search ok (… results)`, ohne Warnung. Später für jede weitere Sammlung im selben Container: `workspace` setzen, in LightRAG den Workspace einrichten und `kp smoke` laufen lassen; die Warnung `workspace '<w>' seems ignored by LightRAG …` heißt, dass der Header nicht wirkt (dann eigener Container).
- [ ] **Step 4: Proben aus Claude** (nach Neustart von `kp serve` und Claude, die Tool-Liste wird beim Start geladen): `stories_documents`; `stories_search` mit „Wie sieht Karl Mahudi aus?“ (Entitäten, Beziehungen, Textstellen mit Dateien; Größe im Rahmen); `stories_ask` mit derselben Frage (in Claude Desktop nach 40 s ein Abholschein, `fetch_result` holt ab); `stories_search` mit `mode = "naive"`. Call-Log: drei Zeilen mit Client `desktop`.
- [ ] **Step 5: Härtung** (§15): LightRAG wieder nur an `127.0.0.1` binden; den in der Entwicklung genutzten Key rotieren und nur in die Token-Datei des Proxys legen; `WHITELIST_PATHS=/health`; danach `kp smoke` erneut.

---

## Abweichungen nach Review (Umsetzung 2026-10-13)

Umgesetzt auf `claude/compassionate-banach-404c08` (Worktree, Basis `main` = `c321387`, 562 passed) wie unter „Arbeitsweise“:
Implementer Sonnet; Spec-Review Sonnet und Code-Review Opus parallel für Task 1 bis 4, ein Review mit Sonnet für Task 5;
Abschluss-Review des ganzen Branches Opus (erledigt, Eintrag 6). Task 6 macht der User. Der Code im Branch ist maßgeblich,
nicht der Plan-Text oben; Spec und READMEs folgen dem Code.

**Testzahlen:** Task 1 567, Task 2 589, Task 3 613, Task 4 627, jeweils wie geplant; die Review-Fixes der Tasks haben
keinen Test hinzugefügt, der Fix des Abschluss-Reviews einen: **628 passed** (~40–43 s; vorher 562 passed, ~42 s).

**Abweichungen vom Plan-Text:**
1. **Task 3, Test `test_documents_lists_file_status_size_and_title_page`** (Commit `8746556`): Das fehlgeschlagene Dokument
   bekommt `error_msg="internal at 10.0.0.5"`, und der Test prüft `assert "10.0.0.5" not in str(env.items)` statt des
   geplanten `assert "error_msg" not in str(env.items)`. Grund: Die geplante Prüfung bewies nichts. Die Fixture hatte
   `error_msg=None`, und die Abbildung schreibt nie Schlüsselnamen in die Items, die Prüfung bestand also auch dann, wenn
   `error_msg` durchgereicht würde. Die neue Prüfung fällt, sobald der Text eines `error_msg` in die Items gelangt (Spec §8a:
   „Kein `error_msg`, kann Interna enthalten“).
2. **Spec §8a, Items von `documents`** (Commit `0ebf444`, Task 5): Ein Halbsatz sagt, dass `indexed` dort aus `updated_at`
   (Ende der Verarbeitung) kommt. Grund: `document_item` in `sources/lightrag/capabilities.py` macht es so (wie der Plan-Code),
   §8a nannte `created_at` aber nur für die Items von `search`. Die Spec folgt dem Code (Entscheidung während der Umsetzung:
   das Ende der Verarbeitung gilt als `indexed`); ein Tausch des Feldes wäre eine Zeile Code.
3. **README, Abschnitt „Upgrading an upstream deliberately“** (Commit `0ebf444`, Task 5): Der „Alt“-Text des Plans ist nur der
   Anfang der Zeile; der Satz „Adding a source: `docs/extending.md`.“ bleibt dahinter stehen. Grund: Der Plan ändert nur
   die Hindsight-spezifische Formulierung, den Verweis auf die Anleitung zu streichen wäre eine ungewollte Löschung.
4. **README, Abschnitte „Development“ und „Deployment (Apple Container)“** (Commit `d386bd1`, Task 5, Fix): Der Plan-Text fasste diese Abschnitte
   nicht an. Aber `config.example.toml` hat seit Task 4 die aktive Sektion `[sources.stories]` (`token_file =
   "/run/secrets/lightrag_token"`, `url = "http://lightrag:8081"`): Wer die Anleitung befolgt, kopiert das Beispiel und
   bekommt beim Start `ConfigError: source 'stories': cannot read token_file …`, mit einem Token danach einen
   `kp smoke` gegen das unerreichbare `lightrag:8081`. Jetzt sagt „Development“, dass `[sources.stories]` das
   LightRAG-Beispiel ist (löschen oder auskommentieren, sonst `url` und `token_env` setzen); „Deployment“ nennt
   `lightrag_token` unter „Mounted files“ und in „Networks“ LightRAG neben Hindsight in `ai_internal` (ein nativ an
   `127.0.0.1` gebundenes LightRAG ist aus dem Container nicht erreichbar).
5. **Quellen-README (`sources/lightrag/README.md`), „Result shape“** (Commit `d386bd1`, Task 5, Fix): Der Plan-Text sagte, `search`-Items
   trügen `files`. Das stimmt nur für Entitäten und Beziehungen; Textstellen tragen `file` (Einzahl, die eine Datei,
   `passage_item` in `capabilities.py`, Spec §8a) und kein Datum. Der Satz sagt das jetzt so.
6. **Task 3, `LightRagTools.search`: eine Suche ohne Treffer ist ein leeres Ergebnis** (Abschluss-Review, Commit `84fb722`):
   LightRAG 1.5.7 beantwortet eine Anfrage ohne Kontext mit HTTP 200 und `{"status": "failure", "message": "Query returned
   no results", "data": {}, "metadata": {"failure_reason": "no_results", …}}`. Der Plan-Code machte aus jedem
   `status: failure` einen `SourceError` („upstream error“). Agenten hielten die Quelle dann für kaputt, und `kp smoke`
   scheiterte an einem frisch eingerichteten, noch leeren Workspace. Jetzt gibt `search` bei `status: failure` mit
   `metadata.failure_reason == "no_results"` ein leeres Ergebnis zurück (ohne Treffer, ohne Log-Warnung, Drift-Notices
   bleiben); jeder andere Fehler bleibt ein Fehler. Neuer Test `test_search_without_hits_is_empty_not_an_error`; Spec §8a,
   Tabelle „Fehler“, nennt die Ausnahme. Gefunden im Abschluss-Review des ganzen Branches (Opus, „mit Korrekturen“).
