# knowledge-proxy Plan 5: Wiki-Check

> **Umgesetzt 2026-10-12:** Was der Code anders macht als der Plan-Text, steht am Ende unter „Abweichungen nach Review“.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Jedes Wiki wird nach jedem neuen Commit im Lese-Spiegel ganz validiert, im Hintergrund. Solange es Fehler hat, trägt jede Antwort von search, read und list die Notice `wiki_issues`; das neue Lese-Tool `<wiki>_check` listet alle Funde, und `kp smoke` meldet Fehler als Warnung.

**Architecture:** Neues Modul `sources/wiki/check.py` (`WikiCheck`, `CheckResult`): ein Lauf von `validate_repo` pro HEAD in einem Worker-Thread, unter dem Lock des Lese-Spiegels (`WikiMirror.examine`), damit kein Sync den Arbeitsbaum mitten im Lauf umsetzt und das Ergebnis genau zu seinem HEAD gehört. `WikiSource.refresh()` stößt den Lauf an (nur nach `start()`), `WikiTools` hängt die Notice an Antworten desselben HEADs und bietet `<wiki>_check`, `smoke()` wartet auf den Lauf. Das Zeilenformat der Funde kommt aus den Write-Tools und zieht dafür nach `schema/validate.py` um.

**Tech Stack:** Python 3.13, uv, FastMCP 4.0.11, pytest (asyncio auto). Keine neue Abhängigkeit, also kein `uv lock`.

**Spec:** `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md` §9.7 (dazu §3, §4, §5, §9.4, §10.4, §13, §17, §19).

**Voraussetzung:** `main` = `4ec5cae` (550 passed, ~37–40 s) plus die Spec-Commits dieses Branches. Unverändert genutzt: `sources.wiki.schema` (`validate_repo`, `SCHEMA_FILE`, `ValidateError`, `Issue`), `sources.wiki.repo.WikiMirror` (`ensure`, `head`, `directory`, `_lock`), die Fixtures `remote` und `v2_remote` sowie die Klasse `Remote` aus `tests/sources/wiki/conftest.py`.

**Umgebung (für jeden Task):** nur im Worktree arbeiten; git immer als `/usr/bin/git …` (der RTK-Hook schreibt `git` zu `rtk git` um, das blockt der Worktree-Schutz); echte pytest-Ausgabe mit `rtk proxy uv run pytest -q …`; ein Befehl pro Shell-Aufruf; Dateien mit dem Write- oder Edit-Tool. Commit-Trailer: der des eigenen Modells. Keine Proben, die einen Key oder Token ausgeben.

**Verifizierte Fakten (Prototyp auf einer Kopie von `main`, danach Task für Task rot/grün auf einer frischen Kopie nachgespielt: Task 1 → 559 passed, Task 2 → 561 passed, ~40 s):**
- Kosten von `validate_repo` (bestes von 3, auf einer Kopie des echten Facts-Wiki-Spiegels): 74 Seiten 41 ms; vervielfacht auf 740 Seiten 0,20 s, auf 3.700 Seiten 0,94 s. `load_pages` + `SectionIndex`, die `refresh()` pro HEAD ohnehin synchron baut: 17 ms, 0,15 s, 0,79 s.
- Mutationsproben: Ohne Lock in `examine` fällt `test_a_run_holds_the_mirror_lock`; ohne `asyncio.shield` in `WikiCheck.current` fällt `test_a_caller_giving_up_does_not_stop_the_run`.
- `asyncio.to_thread` läuft weiter, wenn der wartende Task abgebrochen wird; `async with` gibt den Lock dabei frei. Deshalb verwirft `stop()` das Ergebnis eines Laufs, der gerade im Thread steckt.
- Die Klasse `Remote` committet mit `git add -A`: Ein gelöschtes `wiki-schema.toml` lässt sich so committen.
- `test_capabilities.py` darf die Fixtures `remote` und `v2_remote` nicht zusammen nutzen (beide kopieren nach `tmp_path/remote.git`).
- Python 3.13: `async def examine[T](…)` (PEP 695) braucht kein `TypeVar`.

**Abweichungen von der Spec:** keine. Zwei Befunde des Prototyps sind schon in die Spec eingeflossen: §5 (der Wiki-Check liest `wiki-schema.toml`) und der genaue Text der Notice bei ungültigem Schema (§9.7).

**Bewusst nicht im Plan** (geprüft, Ertrag zu klein): ein Lauf ohne Lock mit Generationszähler und neuem Versuch (mehr Code, schwerer zu testen; bei 41 ms unnötig); Seiten zwischen Index und Validator teilen (der Validator braucht alle `.md` samt ignorierter, die Quelle nicht); Parameter für `<wiki>_check` (Pfad-Präfix, Schwere); Warnung in `kp smoke` für ein Wiki mit `mode`, aber ohne `wiki-schema.toml` (das Write-Tool sagt es beim Aufruf).

**Arbeitsweise (aus der Übergabe, mit Freigabe des Users für stärkere Modelle):** pro Task Implementer (Sonnet) → Spec-Review (Sonnet) und Code-Review parallel (Opus für Task 1 und 2: Hintergrund-Task, Lock, Notice, Thread; für Task 3 genügt ein Review mit Sonnet) → Fixes per `SendMessage` an denselben Implementer → Re-Review nur der Fixes. Review-Funde als Folge-Commits; was vom Plan-Text abweicht, kommt am Ende in „Abweichungen nach Review“ (Task 4).

## Global Constraints

- Python 3.13, keine neue Abhängigkeit, kein `uv lock`.
- Notice-Code genau `wiki_issues`; Notice nur bei Fehlern (oder nicht lauffähiger Prüfung), nie bei reinen Warnungen oder Hinweisen.
- Eine Antwort trägt die Notice nur, wenn das Ergebnis zu ihrem eigenen HEAD gehört (dem Commit in `meta.commit`).
- `<wiki>_check` hat den Scope `<wiki>:read` und keine Parameter.
- Texte an Agents enthalten keine absoluten Server-Pfade (`without_root`).
- `SourceError`-Texte erreichen den Client wörtlich: keine Secrets.
- Quellen importieren keine anderen Quellen und kein FastMCP-Server-API (§4).

## Review Focus

1. **Notice zum falschen HEAD bei search:** `search` liest `head` direkt nach `refresh()`, vor dem Warten auf TEI; die Notice muss diesen `head` bekommen, nicht `self.mirror.head` nach dem Warten (sonst Notice des neuen HEADs an Treffern des alten). Kein eigener Test (der bestehende `test_search_items_carry_the_commit_of_their_index` hält TEI fest); im Code-Review prüfen.
2. **Kein Deadlock bei `pull_ttl = 0`:** Jeder Aufruf synct und wartet dann auf einen laufenden Check (höchstens einen Lauf). Der Check darf unter dem Lock nie auf einen Sync oder ein `refresh()` warten. Abgedeckt durch `test_a_run_holds_the_mirror_lock` (der Sync wartet, dann läuft beides durch).
3. **Ein abgebrochener Aufrufer bricht den gemeinsamen Lauf nicht ab** (Tool-Timeout von `<wiki>_check`, zwei Aufrufer auf demselben Task): `test_a_caller_giving_up_does_not_stop_the_run` (Task 1).
4. **`stop()` während eines Laufs im Thread:** kein Hängen beim Server-Stopp, Lock frei, Ergebnis verworfen. Abgedeckt nur für den Fall ohne laufenden Thread (`test_answers_carry_the_check_notice_after_the_background_check`); im Code-Review prüfen.
5. **Lange Fehlertexte im Notice:** Ein ungültiges Schema liefert pydantic-Texte über mehrere Zeilen. Gewollt und wie bei den Write-Tools; der Text darf nur keine Server-Pfade enthalten (`test_an_invalid_schema_gives_a_notice_without_server_paths`).

---

## Dateistruktur nach Plan 5

```
src/knowledge_proxy/sources/wiki/
  check.py              neu: CheckResult, WikiCheck (kick, current, stop, notices), FIX
  repo.py               + WikiMirror.examine (fn im Thread unter dem Lock des Spiegels)
  schema/validate.py    + without_root (aus write._local), MAX_REPORT, issue_lines (aus write.py)
  schema/__init__.py    exportiert MAX_REPORT, SEVERITIES, issue_lines, without_root
  write.py              nutzt without_root und issue_lines
  capabilities.py       WikiTools(…, check, …): Notice an search/read/list; report() und Tool <wiki>_check
  __init__.py           WikiSource.check; refresh() stößt an, stop() stoppt, smoke() warnt
tests/sources/wiki/
  test_check.py         neu (7 Tests)
  test_source.py        + 2 Tests, Toollisten mit check
  test_capabilities.py  make_tools mit WikiCheck, + 2 Tests, Toolliste mit check
  test_write.py         MAX_REPORT aus schema, Toolliste mit check
```

---

### Task 1: Hintergrund-Prüfung, Notice und Smoke-Warnung

**Files:**
- Create: `src/knowledge_proxy/sources/wiki/check.py`
- Modify: `src/knowledge_proxy/sources/wiki/repo.py`, `src/knowledge_proxy/sources/wiki/schema/validate.py`, `src/knowledge_proxy/sources/wiki/schema/__init__.py`, `src/knowledge_proxy/sources/wiki/write.py`, `src/knowledge_proxy/sources/wiki/capabilities.py`, `src/knowledge_proxy/sources/wiki/__init__.py`
- Test: `tests/sources/wiki/test_check.py` (neu), `tests/sources/wiki/test_source.py`, `tests/sources/wiki/test_capabilities.py`

**Interfaces:**
- Consumes: `validate_repo(root) -> list[Issue]`, `load_schema` wirft `ValidateError`; `WikiMirror._lock`, `.head`, `.directory`.
- Produces (für Task 2):
  - `WikiMirror.examine[T](fn: Callable[[Path, str], T]) -> T | None` (async)
  - `schema.without_root(text: str, root: Path) -> str`
  - `check.CheckResult(head: str, issues: list[Issue] = [], problem: str | None = None, schema: bool = True)` mit `count(severity: str) -> int`
  - `check.WikiCheck(name: str, mirror: WikiMirror, mode: str)` mit `kick() -> asyncio.Task | None`, `async current() -> CheckResult | None`, `async stop()`, `notices(head: str | None) -> list[Notice]`, Attribut `result`
  - `WikiTools(name, config, mirror, refresh, check: WikiCheck, semantic, writer=None)` (neuer Parameter `check` vor `semantic`)
  - `WikiSource.check: WikiCheck`

- [ ] **Step 1: Die fehlschlagenden Tests schreiben**

`tests/sources/wiki/test_check.py` anlegen:
```python
import asyncio
import threading

from knowledge_proxy.sources.wiki import check as check_module
from knowledge_proxy.sources.wiki.check import WikiCheck
from knowledge_proxy.sources.wiki.repo import Git, WikiMirror
from knowledge_proxy.sources.wiki.schema import validate_repo


def page(title: str, body: str = "") -> str:
    return f"---\ntype: fact\nupdated: 2026-10-01\n---\n# {title}\n\n{body}"


BROKEN = page("Broken", "See [nothing](nope.md).\n")  # LINK error; not in README.md: INDEX warning


def make_check(remote, tmp_path, mode="read") -> WikiCheck:
    mirror = WikiMirror("facts_wiki", remote.url, "main", tmp_path / "mirror", Git(tmp_path / "home"), 0.0)
    return WikiCheck("facts_wiki", mirror, mode)


def hold_validator(monkeypatch) -> tuple[threading.Event, threading.Event]:
    """Every validator run waits for `release`, like on a large wiki; `inside` tells that one is waiting."""
    inside, release = threading.Event(), threading.Event()

    def held(root):
        inside.set()
        release.wait(10)
        return validate_repo(root)

    monkeypatch.setattr(check_module, "validate_repo", held)
    return inside, release


async def test_errors_give_a_notice_for_their_head_only(v2_remote, tmp_path):
    v2_remote.commit("break", {"broken.md": BROKEN})
    check = make_check(v2_remote, tmp_path, "pr_only")
    await check.mirror.ensure()
    result = await check.current()
    assert (result.head, result.count("error"), result.count("warning")) == (check.mirror.head, 1, 1)
    [notice] = check.notices(check.mirror.head)
    assert notice.code == "wiki_issues"
    assert notice.message.startswith("1 errors and 1 warnings in this wiki")
    assert "not caused by this call" in notice.message
    assert "facts_wiki_check" in notice.message and "facts_wiki_propose" in notice.message
    assert check.notices("0" * 40) == [] and check.notices(None) == []  # an answer built from another HEAD


async def test_warnings_alone_give_no_notice(v2_remote, tmp_path):
    v2_remote.commit("unindexed page", {"homelab/dns.md": page("DNS")})  # INDEX warning only
    check = make_check(v2_remote, tmp_path)
    await check.mirror.ensure()
    assert (await check.current()).count("warning") == 1
    assert check.notices(check.mirror.head) == []


async def test_a_run_holds_the_mirror_lock(v2_remote, tmp_path, monkeypatch):
    check = make_check(v2_remote, tmp_path)
    await check.mirror.ensure()
    old_head = check.mirror.head
    inside, release = hold_validator(monkeypatch)
    run = check.kick()
    assert await asyncio.to_thread(inside.wait, 10)
    assert check.mirror._lock.locked()  # no sync can reset the working tree under the validator
    new_head = v2_remote.commit("break", {"broken.md": BROKEN})
    sync = asyncio.create_task(check.mirror.ensure())  # due at once (TTL 0): it waits for the lock
    release.set()
    await run
    await sync
    assert (check.result.head, check.result.issues) == (old_head, [])  # the tree of the HEAD it names
    assert check.mirror.head == new_head
    assert check.notices(new_head) == []  # the result belongs to the old HEAD
    await check.kick()
    assert check.result.head == new_head and [n.code for n in check.notices(new_head)] == ["wiki_issues"]


async def test_a_caller_giving_up_does_not_stop_the_run(v2_remote, tmp_path, monkeypatch):
    check = make_check(v2_remote, tmp_path)
    await check.mirror.ensure()
    inside, release = hold_validator(monkeypatch)
    caller = asyncio.create_task(check.current())
    assert await asyncio.to_thread(inside.wait, 10)
    caller.cancel()  # e.g. the tool timeout of facts_wiki_check
    release.set()
    await check._task
    assert check.result.head == check.mirror.head


async def test_an_invalid_schema_gives_a_notice_without_server_paths(v2_remote, tmp_path):
    v2_remote.commit("break the schema", {"wiki-schema.toml": "base = 2\n"})
    check = make_check(v2_remote, tmp_path)
    await check.mirror.ensure()
    assert (await check.current()).problem
    [notice] = check.notices(check.mirror.head)
    assert notice.code == "wiki_issues"
    assert notice.message.startswith("the wiki check could not run: wiki-schema.toml: ")
    assert "only a human may change wiki-schema.toml" in notice.message
    assert str(tmp_path) not in notice.message


async def test_a_wiki_without_schema_is_not_checked(remote, tmp_path):
    check = make_check(remote, tmp_path)
    await check.mirror.ensure()
    result = await check.current()
    assert (result.schema, result.issues, result.problem) == (False, [], None)
    assert check.notices(check.mirror.head) == []


async def test_an_unexpected_failure_is_logged_once_per_head(v2_remote, tmp_path, monkeypatch, caplog):
    def crash(root):
        raise RuntimeError("boom")

    monkeypatch.setattr(check_module, "validate_repo", crash)
    check = make_check(v2_remote, tmp_path)
    await check.mirror.ensure()
    await check.current()
    [notice] = check.notices(check.mirror.head)
    assert "unexpected error, see the server log" in notice.message and "boom" not in notice.message
    assert "facts_wiki: wiki check failed" in caplog.text and "RuntimeError: boom" in caplog.text
    assert check.kick() is None  # no new run until the next HEAD
```

In `tests/sources/wiki/test_source.py` direkt nach der Zeile `DIRECT = {…}` einfügen:
```python
BROKEN = "---\ntype: fact\nupdated: 2026-10-01\n---\n# Broken\n\nSee [nothing](nope.md).\n"  # LINK error, INDEX warning
```

direkt vor `async def test_a_failed_warm_up_is_logged_not_raised` einfügen:
```python
async def test_answers_carry_the_check_notice_after_the_background_check(v2_remote, tmp_path):
    v2_remote.commit("break", {"broken.md": BROKEN})
    source = make_source(v2_remote, tmp_path)
    await source.start()
    await source._task  # the warm-up's refresh starts the check
    await source.check._task
    tools = {cap.name: cap.handler for cap in source.capabilities()}
    answers = [
        await tools["facts_wiki_search"](query="Broken"),
        await tools["facts_wiki_read"](path="broken.md"),
        await tools["facts_wiki_list"](),
    ]
    assert [[w.code for w in env.warnings] for env in answers] == [["wiki_issues"]] * 3
    await source.stop()
    assert source.check._task is None
```

und direkt vor `async def test_smoke_checks_the_forge` einfügen:
```python
async def test_smoke_warns_about_validator_errors(v2_remote, tmp_path):
    v2_remote.commit("break", {"broken.md": BROKEN})
    source = make_source(v2_remote, tmp_path, pull_ttl="0s")
    result = await source.smoke()
    assert result.ok and result.warnings == ["check: 1 errors, 1 warnings; list them with facts_wiki_check"]
    v2_remote.commit("break the schema", {"wiki-schema.toml": "base = 2\n"})
    [warning] = (await source.smoke()).warnings
    assert warning.startswith("check could not run: wiki-schema.toml: ")
```

In `tests/sources/wiki/test_capabilities.py` nach `from knowledge_proxy.sources.wiki.capabilities import WikiTools, page_path` einfügen:
```python
from knowledge_proxy.sources.wiki.check import WikiCheck
```
und in `make_tools` die letzte Zeile
```python
    return WikiTools("facts_wiki", config, mirror, refresh, semantic)
```
ersetzen durch:
```python
    return WikiTools("facts_wiki", config, mirror, refresh, WikiCheck("facts_wiki", mirror, config.mode), semantic)
```

- [ ] **Step 2: Rot prüfen**

Run: `rtk proxy uv run pytest -q tests/sources/wiki/test_check.py tests/sources/wiki/test_capabilities.py`
Expected: 2 errors during collection, `ModuleNotFoundError: No module named 'knowledge_proxy.sources.wiki.check'`

Run: `rtk proxy uv run pytest -q tests/sources/wiki/test_source.py`
Expected: 2 failed (`test_answers_carry_the_check_notice_after_the_background_check`, `test_smoke_warns_about_validator_errors`: `'WikiSource' object has no attribute 'check'` bzw. Warnungsliste leer), 23 passed

- [ ] **Step 3: `without_root` nach `schema/validate.py`**

In `src/knowledge_proxy/sources/wiki/schema/validate.py` am Dateiende anfügen:
```python


def without_root(text: str, root: Path) -> str:
    """An error text for agents without the clone's absolute path: the host's layout is not theirs to know."""
    return text.replace(f"{root}/", "").replace(str(root), "the repository")
```

In `src/knowledge_proxy/sources/wiki/schema/__init__.py` die Import-Zeile von `validate` ersetzen durch:
```python
from knowledge_proxy.sources.wiki.schema.validate import format_json, format_markdown, validate_repo, without_root
```
und in `__all__` nach `"validate_repo",` die Zeile `"without_root",` ergänzen.

In `src/knowledge_proxy/sources/wiki/write.py`:
- den Import `from knowledge_proxy.sources.wiki.schema import SCHEMA_FILE, Issue, ValidateError, load_schema, validate_repo` ersetzen durch:
```python
from knowledge_proxy.sources.wiki.schema import (
    SCHEMA_FILE,
    Issue,
    ValidateError,
    load_schema,
    validate_repo,
    without_root,
)
```
- die Funktion `_local` (samt Docstring und den zwei Leerzeilen danach) löschen;
- beide Aufrufe `_local(str(exc), root)` durch `without_root(str(exc), root)` ersetzen (in `_schema_ignore` und `_validate`).

- [ ] **Step 4: `WikiMirror.examine`**

In `src/knowledge_proxy/sources/wiki/repo.py` direkt vor `async def renames(self)` einfügen:
```python
    async def examine[T](self, fn: Callable[[Path, str], T]) -> T | None:
        """fn(directory, head) in a worker thread while no sync can change the working tree; None before the first
        sync. A sync that falls due meanwhile waits for it."""
        async with self._lock:
            if self.head is None:
                return None
            return await asyncio.to_thread(fn, self.directory, self.head)
```
(`Callable` und `Path` sind schon importiert.)

- [ ] **Step 5: `check.py` anlegen**

`src/knowledge_proxy/sources/wiki/check.py`:
```python
"""Wiki check (spec §9.7): the validator over the whole read mirror, once per HEAD, in the background."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from dataclasses import dataclass, field
from pathlib import Path

from knowledge_proxy.core.envelope import Notice
from knowledge_proxy.sources.wiki.repo import WikiMirror
from knowledge_proxy.sources.wiki.schema import SCHEMA_FILE, Issue, ValidateError, validate_repo, without_root

log = logging.getLogger(__name__)

FIX = {"pr_only": "fix them with {name}_propose", "direct_write": "fix them with {name}_write", "read": "tell the user"}


@dataclass(frozen=True)
class CheckResult:
    head: str  # the commit the issues belong to
    issues: list[Issue] = field(default_factory=list)
    problem: str | None = None  # why the check could not run, for the agent
    schema: bool = True  # False: the wiki has no wiki-schema.toml, so there is nothing to check

    def count(self, severity: str) -> int:
        return sum(issue.severity == severity for issue in self.issues)


class WikiCheck:
    """Validator results of the read mirror, one per HEAD. A run holds the mirror's lock: no sync resets the working
    tree under it, so a result belongs to exactly the HEAD it names."""

    def __init__(self, name: str, mirror: WikiMirror, mode: str):
        self.name = name
        self.mirror = mirror
        self.fix = FIX[mode].format(name=name)
        self.result: CheckResult | None = None
        self._task: asyncio.Task | None = None

    def kick(self) -> asyncio.Task | None:
        """The running check, or a new one if the result does not belong to the current HEAD; None if up to date."""
        if self._task is not None and not self._task.done():
            return self._task
        head = self.mirror.head
        if head is None or (self.result is not None and self.result.head == head):
            return None
        self._task = asyncio.create_task(self._run())
        return self._task

    async def current(self) -> CheckResult | None:
        """The result for the current HEAD, checking first if needed; a caller giving up does not stop the run."""
        task = self.kick()
        if task is not None:
            await asyncio.shield(task)
        return self.result

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()  # the worker thread reads on; its result is dropped
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _run(self) -> None:
        result = await self.mirror.examine(self._check)
        if result is not None:
            self.result = result

    def _check(self, root: Path, head: str) -> CheckResult:
        """Runs in a worker thread under the mirror lock."""
        schema = root / SCHEMA_FILE
        if not schema.exists() and not schema.is_symlink():
            return CheckResult(head, schema=False)
        try:
            return CheckResult(head, validate_repo(root))
        except ValidateError as exc:
            reason = without_root(str(exc), root)
            return CheckResult(head, problem=f"{reason} (only a human may change {SCHEMA_FILE})")
        except Exception:  # a bug must not end in a notice-free wiki or a retry on every call
            log.exception("%s: wiki check failed", self.name)
            return CheckResult(head, problem="unexpected error, see the server log")

    def notices(self, head: str | None) -> list[Notice]:
        """`wiki_issues` for an answer built from `head`, if that HEAD's result has errors or could not run."""
        result = self.result
        if head is None or result is None or result.head != head:
            return []  # no result for this HEAD yet: rather no notice than a stale one
        if result.problem:
            return [Notice("wiki_issues", f"the wiki check could not run: {result.problem}; not caused by this call")]
        errors = result.count("error")
        if not errors:
            return []
        return [
            Notice(
                "wiki_issues",
                f"{errors} errors and {result.count('warning')} warnings in this wiki (background check, not caused "
                f"by this call): list them with {self.name}_check; {self.fix}",
            )
        ]
```

- [ ] **Step 6: Notice an search, read und list (`capabilities.py`)**

In `src/knowledge_proxy/sources/wiki/capabilities.py`:
- nach `from knowledge_proxy.core.source import SourceError` einfügen:
```python
from knowledge_proxy.sources.wiki.check import WikiCheck
```
- in `WikiTools.__init__` den Parameter `check: WikiCheck,` zwischen `refresh: …,` und `semantic: Semantic | None,` einfügen und nach `self.refresh = refresh  # …` die Zeile:
```python
        self.check = check  # its notice joins search, read and list answers of a HEAD with errors
```
- in `search` die letzte Zeile `return self._envelope(items, notices)` ersetzen durch:
```python
        return self._envelope(items, [*notices, *self.check.notices(head)])
```
- in `read` vor der letzten Zeile `return self._envelope([self._item(page, page.body, meta)], notices)` einfügen:
```python
        notices += self.check.notices(self.mirror.head)
```
- in `list_pages` die letzte Zeile `return self._envelope(items)` ersetzen durch:
```python
        return self._envelope(items, self.check.notices(self.mirror.head))
```

- [ ] **Step 7: Verdrahten in `WikiSource` (`__init__.py`)**

In `src/knowledge_proxy/sources/wiki/__init__.py`:
- nach `from knowledge_proxy.sources.wiki.capabilities import WikiTools` einfügen:
```python
from knowledge_proxy.sources.wiki.check import WikiCheck
```
- in `__init__` die Zeile `self._tools = WikiTools(name, config, mirror, self.refresh, semantic, writer)` ersetzen durch:
```python
        self.check = WikiCheck(name, mirror, config.mode)
        self._tools = WikiTools(name, config, mirror, self.refresh, self.check, semantic, writer)
```
- in `refresh` den Docstring ersetzen durch:
```python
        """Pull if due; rebuild pages and index on a new HEAD; start the wiki check and the embedding fill if needed."""
```
  und
```python
        if self._started and self.semantic is not None:
            self.semantic.kick(max(self.config.pull_ttl, MIN_FILL_INTERVAL))
```
  ersetzen durch:
```python
        if self._started:
            self.check.kick()
            if self.semantic is not None:
                self.semantic.kick(max(self.config.pull_ttl, MIN_FILL_INTERVAL))
```
- in `stop` vor `if self.semantic is not None:` einfügen:
```python
        await self.check.stop()
```
- in `smoke` direkt vor `detail = f"search ok ({len(hits)} hits) at {self.mirror.head[:10]}"` einfügen:
```python
        check = await self.check.current()
        if check is not None and check.problem:
            warnings.append(f"check could not run: {check.problem}")
        elif check is not None and check.count("error"):
            errors, others = check.count("error"), check.count("warning")
            warnings.append(f"check: {errors} errors, {others} warnings; list them with {self.name}_check")
```

- [ ] **Step 8: Grün prüfen**

Run: `rtk proxy uv run pytest -q tests/sources/wiki`
Expected: 325 passed

Run: `rtk proxy uv run pytest -q`
Expected: 559 passed (~40 s)

- [ ] **Step 9: Commit**

```bash
/usr/bin/git add src/knowledge_proxy/sources/wiki tests/sources/wiki
/usr/bin/git commit -m "feat(wiki): background wiki check per HEAD, wiki_issues notice and smoke warning"
```

---

### Task 2: Tool `<wiki>_check`

**Files:**
- Modify: `src/knowledge_proxy/sources/wiki/schema/validate.py`, `src/knowledge_proxy/sources/wiki/schema/__init__.py`, `src/knowledge_proxy/sources/wiki/write.py`, `src/knowledge_proxy/sources/wiki/capabilities.py`
- Test: `tests/sources/wiki/test_capabilities.py`, `tests/sources/wiki/test_source.py`, `tests/sources/wiki/test_write.py`

**Interfaces:**
- Consumes (aus Task 1): `WikiCheck.current()`, `CheckResult` (`head`, `issues`, `problem`, `schema`, `count`), `WikiTools.check`, `WikiTools._envelope(items, notices=None)`.
- Produces:
  - `schema.MAX_REPORT = 50`, `schema.SEVERITIES` (exportiert), `schema.issue_lines(issues: list[Issue], changed: set[str] | None = None, bullet: str = "") -> list[str]`
  - `WikiTools.report() -> Envelope` (async) und die Capability `<name>_check` (Scope `<name>:read`, Timeout `FETCH_TIMEOUT + 30` = 45 s)

- [ ] **Step 1: Die fehlschlagenden Tests schreiben**

In `tests/sources/wiki/test_capabilities.py` nach `WEB = …` einfügen:
```python
BROKEN = "---\ntype: fact\nupdated: 2026-10-01\n---\n# Broken\n\nSee [nothing](nope.md).\n"  # LINK error, INDEX warning
```

direkt vor `def test_page_path_normalizes():` einfügen:
```python
async def test_check_lists_every_issue_errors_first(v2_remote, tmp_path):
    schema = "max_age_days = 30\n" + (v2_remote.work / "wiki-schema.toml").read_text()
    old = "---\ntype: fact\nupdated: 2020-01-01\n---\n# Old\n"  # FRESH hint, INDEX warning
    v2_remote.commit("findings", {"wiki-schema.toml": schema, "broken.md": BROKEN, "homelab/old.md": old})
    tools = make_tools(v2_remote, tmp_path)
    env = await tools.report()
    [item] = env.items
    head = tools.mirror.head[:10]
    headline, *lines = item.content.splitlines()
    assert headline == f"Wiki check at {head}: 1 errors, 2 warnings, 1 hints."
    assert [line.split()[1:4] for line in lines] == [
        ["error", "LINK", "broken.md:7:"],
        ["warning", "INDEX", "broken.md:1:"],
        ["warning", "INDEX", "homelab/old.md:1:"],
        ["info", "FRESH", "homelab/old.md:1:"],
    ]
    assert "not in your change" not in item.content
    assert item.meta == {"commit": head, "errors": 1, "warnings": 2, "hints": 1}
    assert env.warnings == []  # the check's own answer carries no wiki_issues notice


async def test_check_without_a_usable_schema(v2_remote, tmp_path):
    v2_remote.commit("break the schema", {"wiki-schema.toml": "base = 2\n"})
    with pytest.raises(SourceError) as exc:
        await make_tools(v2_remote, tmp_path / "broken").report()
    assert str(exc.value).startswith("the wiki check could not run: wiki-schema.toml: ")
    (v2_remote.work / "wiki-schema.toml").unlink()
    v2_remote.commit("drop the schema")
    item = (await make_tools(v2_remote, tmp_path / "none").report()).items[0]
    assert item.content == "This wiki has no wiki-schema.toml: there is nothing to check."
```

und in `test_capabilities` die drei Zeilen
```python
    assert list(plain) == ["facts_wiki_search", "facts_wiki_read", "facts_wiki_list"]
    assert {c.scope for c in plain.values()} == {"facts_wiki:read"}
    assert [c.timeout for c in plain.values()] == [20, 35, 20]
```
ersetzen durch:
```python
    assert list(plain) == ["facts_wiki_search", "facts_wiki_read", "facts_wiki_list", "facts_wiki_check"]
    assert {c.scope for c in plain.values()} == {"facts_wiki:read"}
    assert [c.timeout for c in plain.values()] == [20, 35, 20, 45]
```

In `tests/sources/wiki/test_source.py`:
- in `test_write_tools_follow_the_mode` `("search", "read", "list")` durch `("search", "read", "list", "check")` ersetzen;
- in `test_end_to_end_through_the_mcp_server` die Zeile `assert sorted(tools) == ["facts_wiki_list", "facts_wiki_read", "facts_wiki_search"]` ersetzen durch:
```python
    assert sorted(tools) == ["facts_wiki_check", "facts_wiki_list", "facts_wiki_read", "facts_wiki_search"]
```

In `tests/sources/wiki/test_write.py`:
- die Imports
```python
from knowledge_proxy.sources.wiki.schema import Issue, validate_repo
from knowledge_proxy.sources.wiki.write import IDENTITY, MAX_REPORT, Change, WikiWriter, apply_changes
```
  ersetzen durch:
```python
from knowledge_proxy.sources.wiki.schema import MAX_REPORT, Issue, validate_repo
from knowledge_proxy.sources.wiki.write import IDENTITY, Change, WikiWriter, apply_changes
```
- in `test_propose_through_the_mcp_server` die Zeile
```python
        assert {tool.name for tool in await client.list_tools()} == {"wiki_search", "wiki_read", "wiki_list"}
```
  ersetzen durch:
```python
        read_tools = {"wiki_search", "wiki_read", "wiki_list", "wiki_check"}
        assert {tool.name for tool in await client.list_tools()} == read_tools
```

- [ ] **Step 2: Rot prüfen**

Run: `rtk proxy uv run pytest -q tests/sources/wiki/test_write.py`
Expected: 1 error during collection, `ImportError: cannot import name 'MAX_REPORT' from 'knowledge_proxy.sources.wiki.schema'`

Run: `rtk proxy uv run pytest -q tests/sources/wiki/test_capabilities.py tests/sources/wiki/test_source.py`
Expected: 7 failed (`test_check_lists_every_issue_errors_first`, `test_check_without_a_usable_schema`: kein `report`; `test_capabilities`, dreimal `test_write_tools_follow_the_mode`, `test_end_to_end_through_the_mcp_server`: Toolliste ohne `facts_wiki_check`), 50 passed

- [ ] **Step 3: Zeilenformat der Funde nach `schema/validate.py`**

In `src/knowledge_proxy/sources/wiki/schema/validate.py` nach `SEVERITIES = {"error": 0, "warning": 1, "info": 2}` einfügen:
```python
MAX_REPORT = 50  # issue lines in one answer to an agent
```
und direkt vor `def format_json(` einfügen:
```python
def issue_lines(issues: list[Issue], changed: set[str] | None = None, bullet: str = "") -> list[str]:
    """`<severity> <code> <path>:<line>: <message> — fix: <fix>` per issue, at most MAX_REPORT plus "… and N more".
    With `changed` (the pages of a write), issues on other pages say "(not in your change)"."""
    lines = []
    for issue in issues[:MAX_REPORT]:
        fix = f" — fix: {issue.fix}" if issue.fix else ""
        outside = " (not in your change)" if changed is not None and issue.path not in changed else ""
        lines.append(f"{bullet}{issue.severity} {issue.code} {issue.path}:{issue.line}: {issue.message}{fix}{outside}")
    if len(issues) > MAX_REPORT:
        lines.append(f"{bullet}… and {len(issues) - MAX_REPORT} more")
    return lines


```

In `src/knowledge_proxy/sources/wiki/schema/__init__.py` die Import-Zeile von `validate` ersetzen durch:
```python
from knowledge_proxy.sources.wiki.schema.validate import (
    MAX_REPORT,
    SEVERITIES,
    format_json,
    format_markdown,
    issue_lines,
    validate_repo,
    without_root,
)
```
und `__all__` ergänzen: `"MAX_REPORT"` vor `"SCHEMA_FILE"`, `"SEVERITIES"` direkt nach `"SCHEMA_FILE"`, `"issue_lines"` nach `"format_markdown"`.

In `src/knowledge_proxy/sources/wiki/write.py`:
- die Zeile `MAX_REPORT = 50  # issue lines in one answer` löschen;
- die Funktionen `_issue_line` und `_issue_lines` löschen;
- im Schema-Import `issue_lines,` nach `ValidateError,` ergänzen;
- in `_report` `*_issue_lines(ordered, changed, "- ")` durch `*issue_lines(ordered, changed, "- ")` ersetzen;
- in `_pr_body` `_issue_lines(issues, set(changed))` durch `issue_lines(issues, set(changed))` ersetzen.

- [ ] **Step 4: `report()` und das Tool (`capabilities.py`)**

In `src/knowledge_proxy/sources/wiki/capabilities.py`:
- den Modul-Docstring ersetzen durch:
```python
"""Facade tools of one wiki: <name>_search, <name>_read, <name>_list, <name>_check and, with a write mode,
<name>_propose or <name>_write. Tool texts live here."""
```
- nach `from knowledge_proxy.sources.wiki.repo import CLONE_TIMEOUT, FETCH_TIMEOUT, WikiMirror, follow_rename` einfügen:
```python
from knowledge_proxy.sources.wiki.schema import MAX_REPORT, SCHEMA_FILE, SEVERITIES, issue_lines
```
- direkt vor `def capabilities(self) -> list[Capability]:` einfügen:
```python
    async def report(self) -> Envelope:
        """All validator findings of the wiki at the current HEAD, errors first (spec §9.7)."""
        await self.refresh()
        result = await self.check.current()
        if result is None:  # refresh() has raised already if there is no HEAD
            raise SourceError(f"{self.name} is unavailable (no successful sync yet)")
        head = result.head[:10]
        if result.problem:
            raise SourceError(f"the wiki check could not run: {result.problem}")
        if not result.schema:
            content = f"This wiki has no {SCHEMA_FILE}: there is nothing to check."
            return self._envelope([Item(ref=head, title="Wiki check", content=content, meta={"commit": head})])
        counts = {"errors": result.count("error"), "warnings": result.count("warning"), "hints": result.count("info")}
        headline = f"Wiki check at {head}: " + ", ".join(f"{count} {name}" for name, count in counts.items()) + "."
        ordered = sorted(result.issues, key=lambda issue: SEVERITIES[issue.severity])  # stable: path order kept
        content = "\n".join([headline, *issue_lines(ordered, bullet="- ")])
        return self._envelope([Item(ref=head, title="Wiki check", content=content, meta={"commit": head, **counts})])

```
- in `capabilities()` nach der inneren Funktion `list_pages` einfügen:
```python

        async def check() -> Envelope:
            return await self.report()
```
- in der Liste `tools` nach der Capability `f"{n}_list"` einfügen:
```python
            Capability(
                f"{n}_check",
                f"Check the whole wiki with its validator (wiki-schema.toml; the write tools enforce the same rules): "
                f"all errors, warnings and hints at the current commit, errors first, at most {MAX_REPORT} lines. "
                f"While the wiki has errors, answers of {n}_search, {n}_read and {n}_list carry the warning "
                "'wiki_issues'. Fix findings with this wiki's write tool if you have one, otherwise tell the user.",
                f"{n}:read",
                check,
                timeout=FETCH_TIMEOUT + 30,  # a sync, then one validator run (about 1 s for 3,700 pages)
            ),
```

- [ ] **Step 5: Grün prüfen**

Run: `rtk proxy uv run pytest -q tests/sources/wiki`
Expected: 327 passed

Run: `rtk proxy uv run pytest -q`
Expected: 561 passed (~40 s)

- [ ] **Step 6: Commit**

```bash
/usr/bin/git add src/knowledge_proxy/sources/wiki tests/sources/wiki
/usr/bin/git commit -m "feat(wiki): <wiki>_check lists every validator finding of the wiki"
```

---

### Task 3: Doku (README, Wiki-README)

**Files:**
- Modify: `README.md`, `src/knowledge_proxy/sources/wiki/README.md`

- [ ] **Step 1: `README.md`**

In der Tabelle „Exit codes“, Zeile `kp smoke`, Spalte 2: `warnings only (e.g. drift, no lock)` → `warnings only (e.g. drift, no lock, validator errors in a wiki)`.

Unter „Operations notes“ direkt nach dem Punkt **Wikis.** einfügen:
```markdown
- **Wiki check.** After every new commit in a wiki's read mirror the proxy validates the whole wiki in the
  background with its `wiki-schema.toml` (the rules of `kp validate`; measured 41 ms for 74 pages, about 1 s for
  3,700). While the wiki has errors, every search, read and list answer of it carries the notice `wiki_issues`
  (warnings alone do not); `<wiki>_check` lists every finding, and `kp smoke` reports errors as a warning
  (exit 2). For a fixed schedule run `kp smoke` from cron. A wiki without `wiki-schema.toml` is not checked.
```

Im Abschnitt „Wiki format v2“ den Satz
`For search, read and list the proxy does not use `wiki-schema.toml`: results carry `updated`, drafts come back as `unverified`, and the wiki's `purpose` tells agents how old is too old.`
ersetzen durch:
```markdown
Search, read and list do not judge pages by `wiki-schema.toml`: results carry `updated`, drafts come back as
`unverified`, and the wiki's `purpose` tells agents how old is too old. The wiki check (see "Operations notes")
validates the whole wiki in the background; `<wiki>_check` lists its findings.
```

- [ ] **Step 2: `src/knowledge_proxy/sources/wiki/README.md`**

In der Tool-Tabelle nach der Zeile `<name>_list(prefix="")` einfügen:
```markdown
| `<name>_check()` | every validator finding of the whole wiki at the current commit: errors, warnings, hints, errors first, at most 50 lines (see "Wiki check") |
```

Im Abschnitt „Format v2“ `but not `wiki-schema.toml`, and they do not judge age` ersetzen durch `but not `wiki-schema.toml` (only the wiki check reads it, see below), and they do not judge age`.

Nach dem Abschnitt „Format v2“ (vor `## Write tools`) einfügen:
```markdown
## Wiki check

`check.py` (spec §9.7). On a new HEAD of the read mirror `refresh()` starts one background run of
`validate_repo` over the whole wiki (only after `start()`; `<name>_check` and `kp smoke` run it on demand). The
run holds the mirror's lock (`WikiMirror.examine`, a worker thread) and reads the HEAD under it: no sync resets
the working tree midway, and the result belongs to exactly that HEAD. Calls whose mirror is not due never touch
the lock; a due sync waits at most one run (measured: 41 ms for 74 pages, 0.94 s for 3,700). A result counts only
for its own HEAD: until the run for a new HEAD is done no answer carries the notice.

- Notice `wiki_issues` on search, read and list answers whose HEAD has validator errors: "<E> errors and <W>
  warnings in this wiki (background check, not caused by this call): list them with <name>_check; fix them with
  <name>_propose" (`<name>_write` with `direct_write`, "tell the user" without a write mode). Warnings and hints
  alone give none.
- An invalid `wiki-schema.toml` gives the notice "the wiki check could not run: … (only a human may change
  wiki-schema.toml); not caused by this call", without server paths. Any other exception is logged with its
  traceback and reported as "unexpected error, see the server log", with no new run until the next HEAD. Without
  `wiki-schema.toml` the wiki is not checked and gets no notice.
- The write clone never feeds the check: after a `direct_write` the read mirror is due at once, and the next read
  starts the run for the new commit.
- `kp smoke` waits for the run: errors → warning "check: <E> errors, <W> warnings; list them with <name>_check",
  an invalid schema → "check could not run: …" (exit 2).
```

Im Abschnitt „Write tools“ `` `_local` cuts the write clone's path`` ersetzen durch `` `schema.without_root` cuts the write clone's path``.

- [ ] **Step 3: Prüfen**

Run: `rtk proxy uv run pytest -q tests/test_example_config.py`
Expected: passed (die Beispiel-Config bleibt unverändert gültig)

Jede Aussage der neuen Abschnitte gegen `check.py`, `capabilities.py` und `__init__.py` lesen (Texte der Notices und Warnungen, 50 Zeilen, Timeout nicht dokumentiert).

- [ ] **Step 4: Commit**

```bash
/usr/bin/git add README.md src/knowledge_proxy/sources/wiki/README.md
/usr/bin/git commit -m "docs: wiki check in README and wiki README"
```

---

### Task 4: Abschluss

- [ ] **Step 1:** Abschluss-Review des ganzen Branches (Opus), Funde gegen Spec und Code prüfen, Fixes als Folge-Commits.
- [ ] **Step 2:** Abschnitt „Abweichungen nach Review“ am Ende dieses Plans: was der Code anders macht als der Plan-Text (Review-Funde, Testzahlen, Laufzeit der Suite).
- [ ] **Step 3:** Spec (§9.7 und Umgebung), README und Wiki-README dem Code nachziehen, falls Reviews etwas geändert haben; Spec-Status „umgesetzt“.
- [ ] **Step 4:** Übergabe `docs/superpowers/plans/2026-10-05-plan-1-handoff.md` knapp nachziehen (paralleles LightRAG-Brainstorming: kleine Änderungen): Etappe 1b erledigt, Stand Plan 5, nächster Schritt LightRAG.
- [ ] **Step 5:** Commit; Merge nach `main` und Push nach Forgejo laufen über den User.

---

## Abweichungen nach Review (Umsetzung 2026-10-12)

Umgesetzt auf `claude/elastic-meitner-856346` (Worktree, Basis `main` = `4ec5cae`, 550 passed) wie unter „Arbeitsweise“:
Implementer Sonnet; Spec-Review Sonnet und Code-Review Opus parallel für Task 1 und 2, ein Review mit Sonnet für Task 3;
Abschluss-Review des ganzen Branches Opus, Urteil „with fixes“, eine Fix-Welle mit Re-Review. Der User hat den Plan vor
der Umsetzung nicht gesehen („Schaue, wie weit du kommst“ vor einer Pause); alles liegt nur auf dem Branch. Der Code
im Branch ist maßgeblich, nicht der Plan-Text oben; Spec, README und Wiki-README folgen dem Code.

**Testzahlen:** Task 1 559 wie geplant, Task 2 561 wie geplant, nach der Fix-Welle **562 passed** (~38 s; vorher ~37–40 s,
der Wiki-Check kostet etwa 1 s Suite-Zeit).

**Task 1** (`0da5fe4`): Code wie geplant, beide Reviews ohne Befund über „Minor“. Das Code-Review prüfte die
Review-Focus-Punkte mit Proben (Lock, Shield, `stop()` während des Threads, `pull_ttl = 0`) und fand mit einer
Mutationsprobe eine Lücke: Kein Test pinnte, dass ein Lauf den HEAD erst unter dem Lock liest (Fix-Welle, unten).

**Task 2** (`c901d06`, Fix-Runde `b384cef`):
- Der geplante Test `test_check_lists_every_issue_errors_first` hing am heutigen Datum: Mit `max_age_days = 30` wären die
  Fixture-Seiten (`updated: 2026-10-01`) ab 2026-11-01 selbst `FRESH` geworden (Probe mit gefälschtem Datum). Jetzt
  `max_age_days = 36500` und die alte Seite mit `updated: 1900-01-01`.
- Die Tool-Beschreibung nennt das Fix-Tool des Modus (`<n>_propose`/`<n>_write` „if you have it, otherwise tell the
  user“; ohne Write-Modus „Tell the user about findings.“), prüft „against its wiki-schema.toml“ und sagt „at most 50
  findings, then '… and N more'“ statt „50 lines“ (die Antwort hat dazu Kopfzeile und Rest-Zeile).
- Der Test ohne Schema prüft nur noch „nothing to check“ als Teilstring.

**Task 3** (`189014d`): Die Tool-Zeile im Wiki-README sagt „at most 50 findings“ (folgt Task 2).

**Abschluss-Review und Fix-Welle** (`c929d87`, `ead2826`):
- `Path.exists()`/`is_symlink()` stehen jetzt im `try` von `WikiCheck._check`: Ein `PermissionError` beendete sonst den
  Task mit einer Ausnahme, jedes `refresh()` startete einen neuen Lauf, `report()` und `smoke()` warfen, und `stop()`
  warf weiter und übersprang `semantic.stop()`.
- Notice-Text: „fix them with <wiki>_propose if you have it, otherwise tell the user“ (auch Clients ohne Schreibrecht
  sehen die Notice).
- Neuer Test `test_a_run_waiting_for_a_sync_checks_the_head_after_it` (vom Reviewer, fällt bei einer Mutante, die den
  HEAD vor dem Lock liest).
- Lokale Variable `writer` in `capabilities()` heißt `fix_tool`.
- Doku: Ein Cron auf `kp smoke` braucht einen eigenen Datenordner (`KP_DATA_DIR=/data/smoke kp smoke`). Das
  Abschluss-Review hat gemessen, was ein zweiter Prozess auf dem Spiegel des Servers macht (die Locks gelten nur pro
  Prozess): Überlappende Syncs scheitern mit `cannot lock ref` (beim Server dann `sync_failed` bis zum nächsten Pull),
  und ein Reset zwischen Sync und Lauf des Servers legt Funde eines anderen Commits unter dem HEAD des Servers ab.
  Dazu Wortlaut-Korrekturen in beiden READMEs (Notice auch bei nicht lauffähiger Prüfung, Grenze von 50, „search, read
  und list berühren den Lock nicht“, `invalidate()` rund um einen Schreibvorgang, `FRESH` zum Zeitpunkt des Laufs).
- Spec §9.7 und §19 vom Controller nachgezogen.

**Bewusst offen** (Triage des Abschluss-Reviews):
- kein Test für `stop()` während eines laufenden Threads (Probe: Lock frei nach 0,1 ms, Ergebnis verworfen);
- `current()` kann nach `stop()` noch einen Lauf starten (nur beim Server-Stopp; `asyncio.run` bricht Reste ab);
- `FRESH`-Hinweise gelten zum Zeitpunkt des Laufs (ohne neuen Commit keine neuen Hinweise; dokumentiert);
- der Validator-Thread konkurriert um das GIL mit der Event-Loop (~1 s bei 3.700 Seiten), `git log -M` für die
  Umbenennungs-Hinweise läuft unter dem Lock (60 ms bei 176 Commits gemessen, Grenze 60 s);
- kein Ende-zu-Ende-Aufruf von `<wiki>_check` über MCP (der Handler ist direkt getestet, das Tool erscheint in der
  Toolliste).

**Auto-Modus:** in dieser Session keine Ablehnung.
