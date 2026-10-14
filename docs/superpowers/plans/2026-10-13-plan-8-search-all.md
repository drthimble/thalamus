# knowledge-proxy Plan 8: `memory_search_all`

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

> **Umgesetzt 2026-10-14:** Was der Code anders macht als der Plan-Text, steht am Ende unter „Abweichungen nach Review“.

**Goal:** Ein zusätzliches Tool `memory_search_all(query, limit=10, max_trust=4)` fragt alle Quellen, die der Client lesen darf, parallel, rankt alle Treffer gemeinsam mit dem `[semantic]`-Reranker und liefert jeden mit Quelle, Trust, Datum und Score. Es ist der Einstieg, wenn nicht erkennbar ist, welche Quelle eine Frage beantwortet; die Tools der Quellen bleiben (Spec §11a).

**Architecture:** `core/search_all.py` kennt die Quellen nur über das optionale Protokoll `Searchable` (`async search_hits(query) -> Envelope`, wie `HasContract` beim Drift). Daraus und aus `[search_all]` entsteht ein `SearchAll`: Fan-out mit Frist pro Quelle, Fenster pro Treffer, ein gemeinsamer Rerank, Fallback in Trust-Reihenfolge. Der Reranker-Client (`SemanticConfig`, `TeiClient`) zieht dafür aus der Wiki nach `core/semantic.py`. Der Envelope lernt gemischten Trust (`trust=None`), Wiki, Hindsight und LightRAG bekommen je ein `search_hits`, und `kp serve` reicht das `SearchAll` an `build_server` (Tool mit Scope `memory:read`, Purpose in den `instructions`, Client im Lifespan geschlossen).

**Tech Stack:** Python 3.13, uv, FastMCP 4.0.11, `httpx2` 2.13, pydantic, pytest (asyncio auto, `--import-mode=importlib`). Keine neue Abhängigkeit, kein `uv lock`.

**Spec:** `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md` §11a (dazu §3, §4, §5, §6, §7, §8a, §16.23–25, §17, §19). Mit dem User entworfen am 2026-10-13 (Brainstorming: Rolle, LightRAG `mix`, Fenster per Reranker, keine Anreicherung, Ansatz A, konfigurierbare Fristen und Deckel).

**Voraussetzung:** `main` mit Spec §11a und diesem Plan (Basis `dda258a`, 638 passed, ~41–48 s; auf `main` liegt zudem `2e44742` mit `Dockerfile` und einem README-Absatz zu Docker im Abschnitt „Deployment“, den dieser Plan nicht berührt). Unverändert genutzt: `core.config` (`StrictModel`, `PositiveDuration`, `parse_section`, `section_secret`, `ConfigError`, `AppConfig`), `core.envelope` (`Envelope`, `Item`, `Notice`, `Trust`, `worst`), `core.capability.Capability`, `core.source` (`Source`, `SourceError`, `elapsed_ms`), `core.auth` (`CLIENT`, `ClientRegistry`), `interfaces.mcp.server` (`_as_tool`, Abholschein), die Fixtures `hindsight_server`, `fake_lightrag`, `remote`, `tools` der Quellen-Tests.

**Umgebung (für jeden Task):** nur im Worktree arbeiten; git immer als `/usr/bin/git …` (der RTK-Hook schreibt `git` zu `rtk git` um, das blockt der Worktree-Schutz); echte pytest-Ausgabe mit `rtk proxy uv run pytest -q …`; ein Befehl pro Shell-Aufruf; Dateien mit dem Write- oder Edit-Tool. Commit-Trailer: der des eigenen Modells. Keine Proben, die einen Key oder Token ausgeben; Tests nur gegen Fakes, nie gegen echte Dienste.

**Verifizierte Fakten (Prototyp auf einer Kopie von `340e00d`, danach dieser Plan-Text Task für Task rot/grün auf einer frischen Kopie nachgespielt; das Ergebnis ist Datei für Datei gleich dem Prototyp):**
- Zählung: Task 1 → 638 (zwei Tests ziehen nur um), Task 2 → 641, Task 3 → 665, Task 4 → 668, Task 5 → 683, Task 6 → 683 passed (voller Lauf ~45 s).
- Rot: Task 1 der Importfehler beim Sammeln von `tests/core/test_semantic.py`; Task 2 drei Fehlschläge (`AttributeError`: `effective` fehlt bzw. `None.as_dict`); Task 3 der Importfehler beim Sammeln von `tests/core/test_search_all.py` und ein Fehlschlag (`scopes_for`); Task 4 sechs Fehlschläge (drei neue Tests, drei Protokoll-Tests); Task 5 der Importfehler beim Sammeln von `tests/core/test_search_all.py`, fünf Fehlschläge in `tests/interfaces/test_server.py` (`TypeError`) und drei in Config und CLI; Task 6 ein Fehlschlag (`test_example_config_sections_are_valid`).
- Mutationsproben (Task 3): Ohne den Scope-Filter in `_chosen` fallen `test_only_readable_sources_are_asked_and_named` und `test_nothing_to_search_is_an_error[nobody-…]`; ohne `task.add_done_callback(_retrieve)` fällt `test_a_hanging_source_is_not_awaited_and_its_late_error_is_not_logged`.
- Gemessen (Call-Log 2026-10-13, echte Dienste): `facts_wiki_search` 0,2–1 s (einmal 10 s, TEI-Timeout), `hindsight_recall` `mid` ~2 s bei ~31 Treffern (4.096 Tokens), `stories_search` `mix` 4 s, `naive` 0,9–11,4 s. Damit liegt das Fan-out mit 20 s pro Quelle plus gemeinsamem Rerank (geschätzt ~55–60 Fenster, zwei Batches) unter dem `wait` von Claude Desktop (40 s).
- LightRAG liefert mit `max_tokens` unter ~5.000 keine Textstellen (Probe 2026-10-13): Deshalb fragt `search_hits` mit dem Budget der Config (8.000) und kürzt im Proxy (Fenster), nicht über LightRAGs Budget.
- `windows()` auf einem Text mit 1 MB: 0,017 s; mit 5 MB: 0,5 s (läuft auf der Event-Loop; siehe „Bewusst nicht im Plan“).

**Bewusst nicht im Plan** (Entscheidung des Users oder ohne Auslöser): Anreicherung (zu Treffern einer Quelle passende Treffer der anderen; Auslöser: Call-Log zeigt häufiges Nachfragen zum selben Thema); eine `score`-Schwelle (erst nach der Live-Probe, Task 7); ein `mode` pro LightRAG-Instanz (Konstante `SEARCH_ALL_MODE = "mix"`); eine eigene Zeile in `kp smoke`; `kp smoke` und `kp upstream` prüfen `[search_all]` nicht (nur `kp serve` baut es); ein Deckel für riesige Kandidaten-Texte vor dem Zerlegen (5 MB kosten 0,5 s; die Wiki-Seiten des Users sind klein); den eigenen Rerank der Wiki-Suche im Fan-out abschalten (doppelter Rerank; erst messen); die Doku-Diät; `pytest-xdist` (Entscheidung des Users: nein).

**Arbeitsweise:** wählt der User (Vorschlag wie Plan 7: pro Task Implementer Sonnet → Spec-Review Sonnet und Code-Review parallel, Opus für Task 3 und 5 (Rechte, Nebenläufigkeit, Verdrahtung), Sonnet für Task 1, 2, 4 und 6 → Fixes per `SendMessage` an denselben Implementer → Re-Review nur der Fixes; Abschluss-Review des ganzen Branches mit Opus; Review-Funde als Folge-Commits, Abweichungen vom Plan-Text in „Abweichungen nach Review“ (Task 6)).

## Global Constraints

- Python 3.13, keine neue Abhängigkeit (auch kein `pytest-xdist`, Entscheidung des Users 2026-10-13), kein `uv lock`.
- Quellen importieren keine anderen Quellen und kein FastMCP-Server-API; der Core kennt keine konkrete Quelle; `core/search_all.py` kennt die Quellen nur über `Searchable` (§4).
- Kein Client sieht über `memory_search_all` etwas, das er über die Tools der Quellen nicht sehen dürfte: gefragt werden nur Quellen mit `<quelle>:read` des Clients und Rang ≤ `max_trust`; Treffer, Warnungen und Server-Log nennen nur diese (§11a).
- Ohne `[search_all]` ändert sich nichts: kein Tool, kein Scope `memory:read`, bestehende Configs starten wie bisher; Texte und Ausgaben der bestehenden Tools bleiben zeichengleich.
- `SourceError`-Texte bleiben generisch (sie erreichen den Client wörtlich); andere Exceptions einer Quelle werden zu `<name>: failed`, Details nur ins Log; die Query steht nie im Server-Log.
- Code, Kommentare und Commit-Messages Englisch; Testinhalte erfunden; Tests nur gegen Fakes.

## Review Focus

1. **Claude Desktop (`wait = "40s"`) ruft `memory_search_all`, eine Quelle ist langsam:** Der Aufruf gibt einen Abholschein, und der Job fragt nur die Quellen dieses Clients, auch nach dem Wechsel in den Job-Task (`test_a_slow_search_all_keeps_the_callers_sources_in_its_job`, Task 5).
2. **Eine Quelle hängt über `timeout` hinaus und räumt nach dem Abbruch langsam auf** (Hindsights Session-Abbau kann nach einem Abbruch noch laufen, §8): Die Antwort kommt nach `timeout`, ohne auf das Aufräumen zu warten, und ein späterer Fehler darin erscheint nicht als „Task exception was never retrieved“ im Log (`test_a_hanging_source_is_not_awaited_and_its_late_error_is_not_logged`, Task 3).
3. **Ein Agent schickt `limit = 0`, `max_trust = 6` oder eine Query mit zwei Zeichen:** ein lesbarer Fehler, kein Absturz und keine Warnung von LightRAG (`test_memory_search_all_rejects_arguments_out_of_range`, Task 5).
4. **Keine Quelle findet etwas:** eine leere Antwort ohne Rerank-Aufruf und ohne Warnung (`test_no_hits_at_all_need_no_rerank`, Task 3).
5. **Ein Treffer hat keinen Text** (ein Wiki-Abschnitt nur mit Überschrift): Er nimmt mit seinem Titel am Rerank teil, statt zu verschwinden oder den Aufruf zu brechen (`test_a_hit_without_text_still_takes_part`, Task 3).

---

## Dateistruktur nach Plan 8

```
src/knowledge_proxy/
  core/semantic.py                neu: SemanticConfig, SemanticError, TeiClient (aus sources/wiki/), semantic_client
  core/search_all.py              neu: Searchable, SearchAllConfig, windows/fit/interleave, SearchAll, build_search_all
  core/envelope.py                Envelope.trust darf None sein (gemischt), Envelope.effective(item)
  core/auth.py                    ClientRegistry.scopes_for
  core/config.py                  Sektion [search_all] (roh, wie [semantic])
  interfaces/mcp/render.py        Kopf ohne Trust bei gemischtem Envelope
  interfaces/mcp/server.py        build_server(..., search_all=): Tool, instructions, Lifespan
  cli.py                          kp serve baut SearchAll, Scope memory:read in der Startprüfung
  sources/wiki/config.py          ohne SemanticConfig
  sources/wiki/semantic.py        ohne Client (Cache, Vektoren, nearest bleiben)
  sources/wiki/search.py          SemanticError aus dem Core
  sources/wiki/capabilities.py    search(..., whole=), search_hits
  sources/wiki/__init__.py        semantic_client, search_hits
  sources/hindsight/capabilities.py  SEARCH_ALL_TOKENS, search_hits
  sources/hindsight/__init__.py   search_hits
  sources/lightrag/__init__.py    SEARCH_ALL_MODE, search_hits
  sources/lightrag/README.md      memory_search_all nutzt mix
config.example.toml               [search_all], memory:read, Hindsight-purpose
README.md                         Abschnitt „Searching all sources“
docs/extending.md                 Searchable
tests/
  fakes.py                        + HitSource, FakeReranker
  core/test_semantic.py           neu (2, aus sources/wiki/test_config.py)
  core/test_search_all.py         neu (23 in Task 3, + 7 in Task 5)
  core/test_envelope.py           + 2
  core/test_auth.py               + 1
  core/test_config.py             + 2
  interfaces/test_render.py       + 1
  interfaces/test_server.py       + 5
  test_cli.py                     + 1
  sources/*/test_source.py        Searchable im Protokoll-Test; Hindsight und LightRAG + 1
  sources/wiki/test_capabilities.py  + 1
  sources/hindsight/conftest.py   der Fake merkt sich max_tokens von recall
```

---
### Task 1: Reranker-Client in den Core

Reiner Umzug plus ein kleiner Helfer: `SemanticConfig` (aus `sources/wiki/config.py`) und `SemanticError`, `Vector`, `_vectors`, `_scores`, `TeiClient` (aus `sources/wiki/semantic.py`) ziehen nach `core/semantic.py`. Neu ist nur `semantic_client(section)`: Er baut den Client samt Rerank-Key aus der rohen `[semantic]`-Sektion; die Wiki nutzt ihn sofort, `memory_search_all` ab Task 5 (sonst stünde die Key-Logik doppelt da). Geändert sind zwei Kommentare (`max_concurrent` gilt pro Client, `SemanticError`: „Callers fall back“); Texte von Fehlern und Logs bleiben gleich. Der Logger der Client-Meldungen heißt jetzt `knowledge_proxy.core.semantic`.

**Files:**
- Create: `src/knowledge_proxy/core/semantic.py`, `tests/core/test_semantic.py`
- Modify: `src/knowledge_proxy/sources/wiki/config.py`, `src/knowledge_proxy/sources/wiki/semantic.py`, `src/knowledge_proxy/sources/wiki/__init__.py`, `src/knowledge_proxy/sources/wiki/search.py`, `tests/sources/wiki/test_config.py`, `tests/sources/wiki/conftest.py`, `tests/sources/wiki/test_semantic.py`, `tests/test_example_config.py`

**Interfaces:**
- Consumes: `core.config` (`PositiveDuration`, `StrictModel`, `parse_section`, `section_secret`).
- Produces: `core.semantic` mit `SemanticConfig`, `SemanticError`, `Vector`, `TeiClient(config, transport=None, *, rerank_token=None)` (Methoden `model`, `embed`, `rerank(query, texts, timeout) -> list[float]`, `close`; Attribut `config`) und `semantic_client(section: dict) -> TeiClient`. Task 3 nutzt `TeiClient.rerank` und `.config.rerank_max_chars`, Task 5 `semantic_client`.

- [ ] **Step 1: Die Config-Tests ziehen um (rot)**

**Neue Datei `tests/core/test_semantic.py`:**

```python
import pytest
from pydantic import ValidationError

from knowledge_proxy.core.semantic import SemanticConfig


def test_semantic_defaults():
    cfg = SemanticConfig(embed_url="http://tei:30008", rerank_url="http://tei:30009")
    assert (cfg.batch_size, cfg.max_concurrent, cfg.rerank_candidates, cfg.rerank_max_chars) == (32, 2, 20, 1000)
    assert (cfg.query_timeout, cfg.index_timeout) == (10.0, 120.0)
    assert cfg.rerank_token_env is None and cfg.rerank_token_file is None


@pytest.mark.parametrize(
    "override",
    [
        {"batch_size": 0},
        {"max_concurrent": 0},
        {"query_timeout": "0s"},
        {"rerank_candidates": 1},
        {"rerank_max_chars": 10},
        {"rerank_token_env": ""},
        {"rerank_token_file": ""},
        {"embed_url": "tei:1"},
        {"embed_url": "http://"},
    ],
)
def test_semantic_rejects(override):
    with pytest.raises(ValidationError):
        SemanticConfig(**{"embed_url": "http://e", "rerank_url": "http://r", **override})
```

**In `tests/sources/wiki/test_config.py`:**

Alt:
```python
from knowledge_proxy.sources.wiki.config import SemanticConfig, WikiConfig
```
Neu:
```python
from knowledge_proxy.sources.wiki.config import WikiConfig
```

Alt:
```python
def test_wiki_accepts_file_urls_for_tests():
    assert WikiConfig(**{**BASE, "repo_url": "file:///tmp/remote.git"}).repo_url.startswith("file://")


def test_semantic_defaults():
    cfg = SemanticConfig(embed_url="http://tei:30008", rerank_url="http://tei:30009")
    assert (cfg.batch_size, cfg.max_concurrent, cfg.rerank_candidates, cfg.rerank_max_chars) == (32, 2, 20, 1000)
    assert (cfg.query_timeout, cfg.index_timeout) == (10.0, 120.0)
    assert cfg.rerank_token_env is None and cfg.rerank_token_file is None


@pytest.mark.parametrize(
    "override",
    [
        {"batch_size": 0},
        {"max_concurrent": 0},
        {"query_timeout": "0s"},
        {"rerank_candidates": 1},
        {"rerank_max_chars": 10},
        {"rerank_token_env": ""},
        {"rerank_token_file": ""},
        {"embed_url": "tei:1"},
        {"embed_url": "http://"},
    ],
)
def test_semantic_rejects(override):
    with pytest.raises(ValidationError):
        SemanticConfig(**{"embed_url": "http://e", "rerank_url": "http://r", **override})
```
Neu:
```python
def test_wiki_accepts_file_urls_for_tests():
    assert WikiConfig(**{**BASE, "repo_url": "file:///tmp/remote.git"}).repo_url.startswith("file://")
```

- [ ] **Step 2: Rot prüfen**

Run: `rtk proxy uv run pytest -q tests/core/test_semantic.py`
Expected: FAIL beim Sammeln: `ModuleNotFoundError: No module named 'knowledge_proxy.core.semantic'`

- [ ] **Step 3: `core/semantic.py` anlegen**

**Neue Datei `src/knowledge_proxy/core/semantic.py`:**

```python
"""The `[semantic]` section and its client: TEI embeddings and the llama.cpp reranker.

Shared by the wiki search (spec §9.3) and memory_search_all (§11a); knows no concrete source.
"""

from __future__ import annotations

import asyncio
import logging
from array import array
from collections.abc import Callable
from typing import Any

import httpx2
from pydantic import Field

from knowledge_proxy.core.config import PositiveDuration, StrictModel, parse_section, section_secret

log = logging.getLogger(__name__)

Vector = array  # array("f"): 4 bytes per dimension instead of a Python float object


class SemanticConfig(StrictModel):
    """The `[semantic]` section: TEI embeddings plus the llama.cpp reranker."""

    embed_url: str = Field(pattern=r"^https?://\S+$")  # TEI: /embed and /info
    rerank_url: str = Field(pattern=r"^https?://\S+$")  # llama-server (llama.cpp): POST /v1/rerank, Cohere/Jina API
    # API key of the reranker (llama-server --api-key); sent as Bearer to rerank_url only, never to embed_url.
    rerank_token_env: str | None = Field(None, min_length=1)
    rerank_token_file: str | None = Field(None, min_length=1)
    batch_size: int = Field(32, ge=1, le=256)  # = max_client_batch_size of TEI; the reranker gets the same chunks
    max_concurrent: int = Field(2, ge=1, le=16)  # per endpoint and per client (each wiki, memory_search_all)
    query_timeout: PositiveDuration = 10.0
    index_timeout: PositiveDuration = 120.0
    # Defaults sized for the current CPU reranker (~0.65 ms per token): 20 x 1000 chars ≈ 3 s.
    # Raise both with a faster reranker.
    rerank_candidates: int = Field(20, ge=2, le=200)  # FTS top N/2 plus vector top N/2
    rerank_max_chars: int = Field(1000, ge=20)  # each candidate text is cut to this length


class SemanticError(Exception):
    """TEI or the reranker failed. The message is generic; details go to the log. Callers fall back."""


def _vectors(data: Any, count: int) -> list[Vector]:
    if not isinstance(data, list) or len(data) != count:
        raise ValueError("unexpected embed result")
    return [array("f", row) for row in data]


def _scores(data: Any, count: int) -> list[float]:
    results = data["results"]
    if not isinstance(results, list) or len(results) != count:  # exactly one entry per text: no duplicates
        raise ValueError("unexpected rerank result")
    scores = {int(entry["index"]): float(entry["relevance_score"]) for entry in results}
    if sorted(scores) != list(range(count)):
        raise ValueError("unexpected rerank result")
    return [scores[i] for i in range(count)]


class TeiClient:
    """TEI embeddings and llama.cpp rerank scores: batches of `batch_size`, `max_concurrent` requests per endpoint."""

    def __init__(
        self,
        config: SemanticConfig,
        transport: httpx2.AsyncBaseTransport | None = None,
        *,
        rerank_token: str | None = None,
    ):
        self.config = config
        self._rerank_token = rerank_token  # sent as Bearer to the rerank endpoint only; never logged or echoed
        self._http = httpx2.AsyncClient(trust_env=False, transport=transport)
        self._slots = {name: asyncio.Semaphore(config.max_concurrent) for name in ("embed", "rerank")}
        self._model: str | None = None

    async def model(self, timeout: float) -> str:
        """`model_id` of the embedding server (part of the cache key), cached for the process."""
        if self._model is None:
            try:
                response = await self._http.get(f"{self.config.embed_url.rstrip('/')}/info", timeout=timeout)
                response.raise_for_status()
                self._model = str(response.json()["model_id"])
            except Exception as exc:
                log.warning("tei info failed: %r", exc)
                raise SemanticError("tei info failed") from exc
        return self._model

    async def embed(self, texts: list[str], timeout: float) -> list[Vector]:
        url = f"{self.config.embed_url.rstrip('/')}/embed"
        return await self._run(
            "embed", url, lambda batch: {"inputs": batch, "truncate": True}, texts, _vectors, timeout
        )

    async def rerank(self, query: str, texts: list[str], timeout: float) -> list[float]:
        """One score per text, aligned to `texts` (higher = more relevant); llama.cpp's Cohere/Jina rerank API.

        The API key goes into this request's header only: not into the client defaults, the URL or any message.
        """
        url = f"{self.config.rerank_url.rstrip('/')}/v1/rerank"
        headers = {"Authorization": f"Bearer {self._rerank_token}"} if self._rerank_token else None
        return await self._run(
            "rerank", url, lambda batch: {"query": query, "documents": batch}, texts, _scores, timeout, headers
        )

    async def _run(
        self,
        endpoint: str,
        url: str,
        body: Callable[[list[str]], dict[str, Any]],
        texts: list[str],
        parse: Callable[[Any, int], list],
        timeout: float,
        headers: dict[str, str] | None = None,
    ) -> list:
        size = self.config.batch_size
        batches = [texts[i : i + size] for i in range(0, len(texts), size)]

        async def post(batch: list[str]) -> list:
            async with self._slots[endpoint]:
                response = await self._http.post(url, json=body(batch), headers=headers, timeout=timeout)
            response.raise_for_status()
            return parse(response.json(), len(batch))

        try:
            async with asyncio.timeout(timeout), asyncio.TaskGroup() as group:
                tasks = [group.create_task(post(batch)) for batch in batches]
        except Exception as exc:
            log.warning("tei %s failed: %r", endpoint, exc)
            raise SemanticError(f"tei {endpoint} failed") from exc
        return [value for task in tasks for value in task.result()]

    async def close(self) -> None:
        await self._http.aclose()


def semantic_client(section: dict[str, Any]) -> TeiClient:
    """The client of a raw `[semantic]` section, with its rerank key if one is configured; errors start with
    "[semantic]". Each user (every wiki, memory_search_all) builds its own: own connections, own slots."""
    config = parse_section(SemanticConfig, section, "[semantic]")
    token = None
    if config.rerank_token_env or config.rerank_token_file:
        token = section_secret(section, "rerank_token", "[semantic]")
    return TeiClient(config, rerank_token=token)
```

- [ ] **Step 4: Die Wiki gibt den Client ab**

**In `src/knowledge_proxy/sources/wiki/config.py`:**

Alt:
```python
"""Config models: a `[sources.<name>]` section with `type = "wiki"` and the optional top-level `[semantic]`."""
```
Neu:
```python
"""Config model of a `[sources.<name>]` section with `type = "wiki"` (`[semantic]` lives in core.semantic)."""
```

Alt:
```python
from knowledge_proxy.core.config import Duration, PositiveDuration, StrictModel
```
Neu:
```python
from knowledge_proxy.core.config import Duration, StrictModel
```

Alt:
```python
    return value


class SemanticConfig(StrictModel):
    """The `[semantic]` section: TEI embeddings plus the llama.cpp reranker."""

    embed_url: str = Field(pattern=r"^https?://\S+$")  # TEI: /embed and /info
    rerank_url: str = Field(pattern=r"^https?://\S+$")  # llama-server (llama.cpp): POST /v1/rerank, Cohere/Jina API
    # API key of the reranker (llama-server --api-key); sent as Bearer to rerank_url only, never to embed_url.
    rerank_token_env: str | None = Field(None, min_length=1)
    rerank_token_file: str | None = Field(None, min_length=1)
    batch_size: int = Field(32, ge=1, le=256)  # = max_client_batch_size of TEI; the reranker gets the same chunks
    max_concurrent: int = Field(2, ge=1, le=16)  # per endpoint and per wiki source
    query_timeout: PositiveDuration = 10.0
    index_timeout: PositiveDuration = 120.0
    # Defaults sized for the current CPU reranker (~0.65 ms per token): 20 x 1000 chars ≈ 3 s.
    # Raise both with a faster reranker.
    rerank_candidates: int = Field(20, ge=2, le=200)  # FTS top N/2 plus vector top N/2
    rerank_max_chars: int = Field(1000, ge=20)  # each candidate text is cut to this length
```
Neu:
```python
    return value
```

**In `src/knowledge_proxy/sources/wiki/semantic.py`:**

Alt:
```python
"""Semantic part of the wiki search: TEI/llama.cpp client, on-disk embedding cache, section vectors.

Only active with a `[semantic]` section. Embedding never blocks a query: vectors are filled in one
background task per index; a search uses the vectors that exist right now.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import heapq
import logging
import math
import sqlite3
import time
from array import array
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx2

from knowledge_proxy.sources.wiki.config import SemanticConfig
from knowledge_proxy.sources.wiki.index import SectionIndex
from knowledge_proxy.sources.wiki.page import Page, Section

log = logging.getLogger(__name__)

Vector = array  # array("f"): 4 bytes per dimension instead of a Python float object


class SemanticError(Exception):
    """TEI or the reranker failed. The message is generic; details go to the log. The search falls back to FTS."""


def embed_text(page: Page, section: Section) -> str:
    return "\n".join(part for part in (page.title or "", section.heading, section.text) if part)


def _vectors(data: Any, count: int) -> list[Vector]:
    if not isinstance(data, list) or len(data) != count:
        raise ValueError("unexpected embed result")
    return [array("f", row) for row in data]


def _scores(data: Any, count: int) -> list[float]:
    results = data["results"]
    if not isinstance(results, list) or len(results) != count:  # exactly one entry per text: no duplicates
        raise ValueError("unexpected rerank result")
    scores = {int(entry["index"]): float(entry["relevance_score"]) for entry in results}
    if sorted(scores) != list(range(count)):
        raise ValueError("unexpected rerank result")
    return [scores[i] for i in range(count)]


class TeiClient:
    """TEI embeddings and llama.cpp rerank scores: batches of `batch_size`, `max_concurrent` requests per endpoint."""

    def __init__(
        self,
        config: SemanticConfig,
        transport: httpx2.AsyncBaseTransport | None = None,
        *,
        rerank_token: str | None = None,
    ):
        self.config = config
        self._rerank_token = rerank_token  # sent as Bearer to the rerank endpoint only; never logged or echoed
        self._http = httpx2.AsyncClient(trust_env=False, transport=transport)
        self._slots = {name: asyncio.Semaphore(config.max_concurrent) for name in ("embed", "rerank")}
        self._model: str | None = None

    async def model(self, timeout: float) -> str:
        """`model_id` of the embedding server (part of the cache key), cached for the process."""
        if self._model is None:
            try:
                response = await self._http.get(f"{self.config.embed_url.rstrip('/')}/info", timeout=timeout)
                response.raise_for_status()
                self._model = str(response.json()["model_id"])
            except Exception as exc:
                log.warning("tei info failed: %r", exc)
                raise SemanticError("tei info failed") from exc
        return self._model

    async def embed(self, texts: list[str], timeout: float) -> list[Vector]:
        url = f"{self.config.embed_url.rstrip('/')}/embed"
        return await self._run(
            "embed", url, lambda batch: {"inputs": batch, "truncate": True}, texts, _vectors, timeout
        )

    async def rerank(self, query: str, texts: list[str], timeout: float) -> list[float]:
        """One score per text, aligned to `texts` (higher = more relevant); llama.cpp's Cohere/Jina rerank API.

        The API key goes into this request's header only: not into the client defaults, the URL or any message.
        """
        url = f"{self.config.rerank_url.rstrip('/')}/v1/rerank"
        headers = {"Authorization": f"Bearer {self._rerank_token}"} if self._rerank_token else None
        return await self._run(
            "rerank", url, lambda batch: {"query": query, "documents": batch}, texts, _scores, timeout, headers
        )

    async def _run(
        self,
        endpoint: str,
        url: str,
        body: Callable[[list[str]], dict[str, Any]],
        texts: list[str],
        parse: Callable[[Any, int], list],
        timeout: float,
        headers: dict[str, str] | None = None,
    ) -> list:
        size = self.config.batch_size
        batches = [texts[i : i + size] for i in range(0, len(texts), size)]

        async def post(batch: list[str]) -> list:
            async with self._slots[endpoint]:
                response = await self._http.post(url, json=body(batch), headers=headers, timeout=timeout)
            response.raise_for_status()
            return parse(response.json(), len(batch))

        try:
            async with asyncio.timeout(timeout), asyncio.TaskGroup() as group:
                tasks = [group.create_task(post(batch)) for batch in batches]
        except Exception as exc:
            log.warning("tei %s failed: %r", endpoint, exc)
            raise SemanticError(f"tei {endpoint} failed") from exc
        return [value for task in tasks for value in task.result()]

    async def close(self) -> None:
        await self._http.aclose()
```
Neu:
```python
"""Semantic part of the wiki search: on-disk embedding cache, section vectors, nearest neighbours.

Only active with a `[semantic]` section; the TEI/llama.cpp client lives in core.semantic. Embedding never blocks a
query: vectors are filled in one background task per index; a search uses the vectors that exist right now.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import heapq
import logging
import math
import sqlite3
import time
from array import array
from pathlib import Path

from knowledge_proxy.core.semantic import SemanticConfig, SemanticError, TeiClient, Vector
from knowledge_proxy.sources.wiki.index import SectionIndex
from knowledge_proxy.sources.wiki.page import Page, Section

log = logging.getLogger(__name__)


def embed_text(page: Page, section: Section) -> str:
    return "\n".join(part for part in (page.title or "", section.heading, section.text) if part)
```

**In `src/knowledge_proxy/sources/wiki/search.py`:**

Alt:
```python
from knowledge_proxy.core.envelope import Notice
```
Neu:
```python
from knowledge_proxy.core.envelope import Notice
from knowledge_proxy.core.semantic import SemanticError
```

Alt:
```python
from knowledge_proxy.sources.wiki.semantic import Semantic, SemanticError, embed_text
```
Neu:
```python
from knowledge_proxy.sources.wiki.semantic import Semantic, embed_text
```

**In `src/knowledge_proxy/sources/wiki/__init__.py`:**

Alt:
```python
from knowledge_proxy.core.source import SmokeResult, SourceError, describe, elapsed_ms
```
Neu:
```python
from knowledge_proxy.core.semantic import semantic_client
from knowledge_proxy.core.source import SmokeResult, SourceError, describe, elapsed_ms
```

Alt:
```python
from knowledge_proxy.sources.wiki.config import SemanticConfig, WikiConfig
```
Neu:
```python
from knowledge_proxy.sources.wiki.config import WikiConfig
```

Alt:
```python
from knowledge_proxy.sources.wiki.semantic import EmbeddingCache, Semantic, TeiClient
```
Neu:
```python
from knowledge_proxy.sources.wiki.semantic import EmbeddingCache, Semantic
```

Alt:
```python
    semantic_config = parse_section(SemanticConfig, app.semantic, "[semantic]") if app.semantic is not None else None
    rerank_token = None
    if semantic_config is not None and (semantic_config.rerank_token_env or semantic_config.rerank_token_file):
        rerank_token = section_secret(app.semantic, "rerank_token", "[semantic]")
    token
```
Neu:
```python
    tei = semantic_client(app.semantic) if app.semantic is not None else None
    token
```

Alt:
```python
    if semantic_config is not None:
        cache = EmbeddingCache(data / "wikis" / f"{name}.embeddings.sqlite")
        semantic = Semantic(semantic_config, TeiClient(semantic_config, rerank_token=rerank_token), cache)
```
Neu:
```python
    if tei is not None:
        semantic = Semantic(tei.config, tei, EmbeddingCache(data / "wikis" / f"{name}.embeddings.sqlite"))
```

- [ ] **Step 5: Imports der Tests**

**In `tests/sources/wiki/conftest.py`:**

Alt:
```python
from knowledge_proxy.sources.wiki.config import SemanticConfig
```
Neu:
```python
from knowledge_proxy.core.semantic import SemanticConfig, TeiClient
```

Alt:
```python
from knowledge_proxy.sources.wiki.semantic import EmbeddingCache, Semantic, TeiClient
```
Neu:
```python
from knowledge_proxy.sources.wiki.semantic import EmbeddingCache, Semantic
```

**In `tests/sources/wiki/test_semantic.py`:**

Alt:
```python
from knowledge_proxy.sources.wiki.index import SectionIndex
from knowledge_proxy.sources.wiki.semantic import EmbeddingCache, SemanticError, embed_text
```
Neu:
```python
from knowledge_proxy.core.semantic import SemanticError
from knowledge_proxy.sources.wiki.index import SectionIndex
from knowledge_proxy.sources.wiki.semantic import EmbeddingCache, embed_text
```

**In `tests/test_example_config.py`:**

Alt:
```python
from knowledge_proxy.core.config import ClientConfig, ServerConfig
```
Neu:
```python
from knowledge_proxy.core.config import ClientConfig, ServerConfig
from knowledge_proxy.core.semantic import SemanticConfig
```

Alt:
```python
from knowledge_proxy.sources.wiki.config import SemanticConfig, WikiConfig
```
Neu:
```python
from knowledge_proxy.sources.wiki.config import WikiConfig
```

- [ ] **Step 6: Grün prüfen**

Run: `rtk proxy uv run pytest -q`
Expected: PASS, 638 passed (zwei Tests sind nur umgezogen).
Run: `grep -rnE "wiki.config import .*SemanticConfig|wiki.semantic import .*(TeiClient|SemanticError)" src tests`
Expected: keine Ausgabe.

- [ ] **Step 7: Commit**

```bash
/usr/bin/git add src/knowledge_proxy/core/semantic.py src/knowledge_proxy/sources/wiki tests/core/test_semantic.py tests/sources/wiki tests/test_example_config.py
/usr/bin/git commit -m "refactor: the [semantic] client moves to core/semantic.py (memory_search_all needs it too)"
```

---
### Task 2: Gemischter Trust in Envelope und Darstellung

Ein Envelope mit `trust=None` mischt Quellen (§5): Jedes Item bringt seinen eigenen Trust mit (Pflicht, sonst `ValueError`), `to_dict` liefert `"trust": null`, der Textblock zeigt den Kopf ohne `trust`/`rank` und an jedem Item `trust`. `Envelope.effective(item)` gibt den Trust zurück, mit dem ein Item ausgeliefert wird, und seinen Grund (nur bei Herabstufung); `_item_dict` nutzt es, `memory_search_all` übernimmt damit in Task 3 den wirksamen Trust der Quell-Envelopes. Für Envelopes mit Trust ändert sich nichts.

**Files:**
- Modify: `src/knowledge_proxy/core/envelope.py`, `src/knowledge_proxy/interfaces/mcp/render.py`
- Test: `tests/core/test_envelope.py`, `tests/interfaces/test_render.py`

**Interfaces:**
- Consumes: `Trust`, `worst`, `Item` (unverändert).
- Produces: `Envelope.trust: Trust | None`; `Envelope.effective(item: Item) -> tuple[Trust, str | None]`. Task 3 baut `Envelope(source="memory_search_all", trust=None, ...)` mit Items, deren `trust` gesetzt ist.

- [ ] **Step 1: Die fehlschlagenden Tests schreiben**

**In `tests/core/test_envelope.py`:**

Alt:
```python
from datetime import datetime, timezone

from knowledge_proxy.core.envelope import Envelope, Item, Notice, Trust, worst
```
Neu:
```python
from datetime import datetime, timezone

import pytest

from knowledge_proxy.core.envelope import Envelope, Item, Notice, Trust, worst
```

**An `tests/core/test_envelope.py` anhängen:**

```python
def test_effective_trust_of_an_item():
    env = Envelope(source="facts_wiki", trust=Trust.CURATED)
    assert env.effective(Item(ref="a", content="x")) == (Trust.CURATED, None)
    assert env.effective(Item(ref="a", content="x", trust=Trust.UNVERIFIED, trust_reason="draft")) == (
        Trust.UNVERIFIED,
        "draft",
    )
    low = Envelope(source="agent_wiki", trust=Trust.UNVERIFIED)
    assert low.effective(Item(ref="b", content="y", trust=Trust.CURATED, trust_reason="claims curated")) == (
        Trust.UNVERIFIED,
        None,
    )


def test_mixed_envelope_keeps_the_trust_of_each_item():
    env = Envelope(
        source="memory_search_all",
        trust=None,
        items=[
            Item(ref="a.md", content="x", trust=Trust.CURATED),
            Item(ref="b.md", content="y", trust=Trust.UNVERIFIED, trust_reason="draft"),
        ],
    )
    d = env.to_dict()
    assert d["trust"] is None
    levels = [(i["trust"]["level"], i["trust_reason"]) for i in d["items"]]
    assert levels == [("curated", None), ("unverified", "draft")]
    with pytest.raises(ValueError):
        Envelope(source="memory_search_all", trust=None, items=[Item(ref="c", content="z")]).to_dict()
```

**In `tests/interfaces/test_render.py`:**

Alt:
```python
    assert "[warning upstream_drift] update due" in text
    assert 'trust="unverified" trust_reason="draft"' in text
```
Neu:
```python
    assert "[warning upstream_drift] update due" in text
    assert 'trust="unverified" trust_reason="draft"' in text


def test_mixed_envelope_shows_the_trust_on_every_item():
    env = Envelope(
        source="memory_search_all",
        trust=None,
        as_of=TS,
        items=[
            Item(ref="p.md", content="c", trust=Trust.CURATED, meta={"source": "facts_wiki"}),
            Item(ref="m1", content="d", trust=Trust.CONVERSATIONAL, meta={"source": "hindsight"}),
        ],
    )
    text = render_text(env.to_dict())
    assert '<source name="memory_search_all" as_of="2026-10-05T00:00:00+00:00">' in text
    assert '<item ref="p.md" source="facts_wiki" trust="curated">' in text
    assert '<item ref="m1" source="hindsight" trust="conversational">' in text
```

- [ ] **Step 2: Rot prüfen**

Run: `rtk proxy uv run pytest -q tests/core/test_envelope.py tests/interfaces/test_render.py`
Expected: FAIL, 3 failed (`test_effective_trust_of_an_item`, `test_mixed_envelope_keeps_the_trust_of_each_item`, `test_mixed_envelope_shows_the_trust_on_every_item`).

- [ ] **Step 3: Umsetzen**

**In `src/knowledge_proxy/core/envelope.py`:**

Alt:
```python
    source: str
    trust: Trust
    items: list[Item] = field(default_factory=list)
    warnings: list[Notice] = field(default_factory=list)
    stale: bool = False
    as_of: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "trust": self.trust.as_dict(),
            "freshness": {"as_of": self.as_of.isoformat(timespec="seconds"), "stale": self.stale},
            "warnings": [{"code": w.code, "message": w.message} for w in self.warnings],
            "items": [self._item_dict(item) for item in self.items],
        }

    def _item_dict(self, item: Item) -> dict[str, Any]:
        effective = self.trust if item.trust is None else worst(self.trust, item.trust)
        return {
            "ref": item.ref,
            "title": item.title,
            "content": item.content,
            "url": item.url,
            "trust": effective.as_dict(),
            "trust_reason": item.trust_reason if effective != self.trust else None,
            "synthesized": item.synthesized,
            "meta": item.meta,
        }
```
Neu:
```python
    source: str
    trust: Trust | None  # None: mixed sources (memory_search_all); every item then carries its own trust
    items: list[Item] = field(default_factory=list)
    warnings: list[Notice] = field(default_factory=list)
    stale: bool = False
    as_of: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def effective(self, item: Item) -> tuple[Trust, str | None]:
        """The trust an item is delivered with, and its reason (only for a downgrade)."""
        if self.trust is None:
            if item.trust is None:
                raise ValueError("an item of a mixed envelope needs its own trust")
            return item.trust, item.trust_reason
        trust = self.trust if item.trust is None else worst(self.trust, item.trust)
        return trust, item.trust_reason if trust != self.trust else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "trust": None if self.trust is None else self.trust.as_dict(),
            "freshness": {"as_of": self.as_of.isoformat(timespec="seconds"), "stale": self.stale},
            "warnings": [{"code": w.code, "message": w.message} for w in self.warnings],
            "items": [self._item_dict(item) for item in self.items],
        }

    def _item_dict(self, item: Item) -> dict[str, Any]:
        trust, reason = self.effective(item)
        return {
            "ref": item.ref,
            "title": item.title,
            "content": item.content,
            "url": item.url,
            "trust": trust.as_dict(),
            "trust_reason": reason,
            "synthesized": item.synthesized,
            "meta": item.meta,
        }
```

**In `src/knowledge_proxy/interfaces/mcp/render.py`:**

Alt:
```python
    trust = data["trust"]
    freshness = data["freshness"]
    stale = ' stale="true"' if freshness["stale"] else ""
    lines = [
        NOTICE,
        f'<source name="{_attr(data["source"])}" trust="{trust["level"]}" '
        f'rank="{trust["rank"]}" as_of="{freshness["as_of"]}"{stale}>',
    ]
```
Neu:
```python
    trust = data["trust"]  # None for mixed sources: then every item shows its own trust
    freshness = data["freshness"]
    stale = ' stale="true"' if freshness["stale"] else ""
    level = f' trust="{trust["level"]}" rank="{trust["rank"]}"' if trust else ""
    lines = [NOTICE, f'<source name="{_attr(data["source"])}"{level} as_of="{freshness["as_of"]}"{stale}>']
```

Die Items brauchen in `render_text` keine Änderung: `item["trust"] != trust` ist bei `trust = None` immer wahr, also steht `trust` (und ein `trust_reason`) an jedem Item.

- [ ] **Step 4: Grün prüfen**

Run: `rtk proxy uv run pytest -q`
Expected: PASS, 641 passed.

- [ ] **Step 5: Commit**

```bash
/usr/bin/git add src/knowledge_proxy/core/envelope.py src/knowledge_proxy/interfaces/mcp/render.py tests/core/test_envelope.py tests/interfaces/test_render.py
/usr/bin/git commit -m "feat: envelopes of mixed sources (trust None): every item carries its own trust"
```

---
### Task 3: `core/search_all.py`

Das Kernstück (§11a): Protokoll `Searchable`, Config-Modell `SearchAllConfig`, die reinen Helfer `windows`, `fit`, `interleave` und die Klasse `SearchAll` mit Fan-out, Fenstern, gemeinsamem Rerank, Fallback, Log-Zeile und Capability. Dazu `ClientRegistry.scopes_for` (Scopes eines Clients) und zwei geteilte Test-Fakes. `build_search_all` (Config → `SearchAll`) folgt mit der Config-Sektion in Task 5.

Ablauf von `search(query, limit, max_trust)`:
1. Query mindestens 3 Zeichen (nach `strip`), sonst `SourceError("query too short: at least 3 characters")`.
2. `_chosen`: Client aus `CLIENT`; ohne Client `SourceError("memory_search_all needs a client identity")`; Quellen mit `<name>:read` in `scopes_for(client)` und `trust.rank <= max_trust`, sonst `SourceError("no sources to search (check max_trust and this client's scopes)")`. `self.sources` ist nach Rang sortiert (stabil: Config-Reihenfolge innerhalb eines Rangs).
3. `_ask` (Fan-out): ein Task pro Quelle, `asyncio.wait(..., timeout=config.timeout)`; noch laufende Tasks werden abgebrochen, nicht abgewartet, und bekommen `_retrieve` als Done-Callback (ein Fehler beim späten Aufräumen wird abgeholt statt geloggt). Timeout → Notice `source_timeout` `<name>: no answer within <timeout> s`; `SourceError` → `source_failed` `<name>: <Text>`; jede andere Exception → `source_failed` `<name>: failed` plus Log-Warnung mit Traceback. Warnungen der Quelle mit Präfix `<name>: `, `stale` wenn eine Quelle stale ist.
4. Jeder Treffer wird ein `_Hit`: wirksamer Trust aus `envelope.effective(item)`, `meta = {"source": name, **item.meta}`, Präfix = Titel (höchstens 100 Zeichen und `rerank_max_chars // 4`) plus Zeilenumbruch, `pieces = windows(content, rerank_max_chars - len(präfix))` (mindestens `[""]`).
5. `interleave` (abwechselnd je Quelle in Rang-Reihenfolge) ist die Fallback-Reihenfolge; höchstens `rerank_texts` Treffer; `fit` verteilt höchstens `rerank_texts` Fenster (die längsten verlieren zuerst ihre hinteren).
6. Ein Rerank-Aufruf mit `query[:rerank_max_chars]` und `präfix + fenster` je Fenster, Frist `rerank_timeout`. Bestes Fenster je Treffer → Punktzahl, sortiert, `limit`, gezeigt das beste Fenster mit `…` an Schnitten und `meta.score` (zwei Stellen). `SemanticError` → Fallback: erste `limit` Treffer in Fallback-Reihenfolge, erstes Fenster, kein `score`, Notice `semantic_unavailable`. Ohne Treffer kein Rerank-Aufruf.
7. Eine Info-Zeile `memory_search_all: <quelle> <ms> ms <n> hits; …; rerank <n> texts <ms> ms` (ohne Query), dann `Envelope(source="memory_search_all", trust=None, ...)`.

**Files:**
- Create: `src/knowledge_proxy/core/search_all.py`, `tests/core/test_search_all.py`
- Modify: `src/knowledge_proxy/core/auth.py`, `tests/fakes.py`, `tests/core/test_auth.py`

**Interfaces:**
- Consumes: `TeiClient.rerank`, `TeiClient.config.rerank_max_chars`, `SemanticError` (Task 1); `Envelope.effective`, `Envelope(trust=None)` (Task 2); `CLIENT` (`core.auth`).
- Produces: `NAME = "memory"`, `TOOL = "memory_search_all"`, `SCOPE = "memory:read"`, `Searchable` (Protokoll mit `name`, `trust`, `async search_hits(query: str) -> Envelope`), `SearchAllConfig` (`purpose`, `timeout` 20 s, `rerank_timeout` 15 s, `rerank_texts` 64), `windows(text, size) -> list[str]`, `fit(counts, limit) -> list[int]`, `interleave(groups) -> list`, `SearchAll(config, sources, tei, scopes)` mit `purpose`, `sources`, `tei`, `search(query, limit=10, max_trust=4) -> Envelope`, `capability() -> Capability`, `close()`; `ClientRegistry.scopes_for(client_id: str | None) -> frozenset[str]`; in `tests/fakes.py` `HitSource(name, trust=CURATED, items=(), error=None, delay=0.0, warnings=(), stale=False)` und `FakeReranker` (`documents`, `down`, `delay`, `handler`). Task 4 implementiert `search_hits` in den Quellen, Task 5 baut `SearchAll` aus der Config.

- [ ] **Step 1: Test-Fakes für beide Testdateien (Task 3 und 5)**

**In `tests/fakes.py`:**

Alt:
```python
"""Shared test doubles; importable as `fakes` through `pythonpath` in pyproject.toml."""

from knowledge_proxy.core.capability import Capability
```
Neu:
```python
"""Shared test doubles; importable as `fakes` through `pythonpath` in pyproject.toml."""

import asyncio
import json

import httpx2

from knowledge_proxy.core.capability import Capability
```

**An `tests/fakes.py` anhängen:**

```python
class HitSource:
    """A Searchable fake: answers with `items`, raises `error` or sleeps `delay` first; records the queries."""

    def __init__(self, name, trust=Trust.CURATED, items=(), error=None, delay=0.0, warnings=(), stale=False):
        self.name, self.trust = name, trust
        self.items, self.error, self.delay = list(items), error, delay
        self.warnings, self.stale = list(warnings), stale
        self.queries: list[str] = []

    async def search_hits(self, query: str) -> Envelope:
        self.queries.append(query)
        await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error
        return Envelope(self.name, self.trust, items=self.items, warnings=self.warnings, stale=self.stale)


class FakeReranker:
    """llama.cpp's rerank API: the score of a text is how often it contains "match"; may be down or slow."""

    def __init__(self):
        self.documents: list[str] = []
        self.down = False
        self.delay = 0.0

    async def handler(self, request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        self.documents += body["documents"]
        await asyncio.sleep(self.delay)
        if self.down:
            return httpx2.Response(503)
        scores = [text.count("match") / 10 for text in body["documents"]]
        results = [{"index": i, "relevance_score": score} for i, score in enumerate(scores)]
        return httpx2.Response(200, json={"results": results})
```

- [ ] **Step 2: Die fehlschlagenden Tests schreiben**

**Neue Datei `tests/core/test_search_all.py`:**

```python
import asyncio
import gc
import json
import time

import httpx2
import pytest
from fakes import FakeReranker, HitSource

from knowledge_proxy.core.auth import CLIENT
from knowledge_proxy.core.envelope import Item, Notice, Trust
from knowledge_proxy.core.search_all import (
    SCOPE,
    TOOL,
    SearchAll,
    SearchAllConfig,
    Searchable,
    fit,
    interleave,
    windows,
)
from knowledge_proxy.core.semantic import SemanticConfig, TeiClient
from knowledge_proxy.core.source import SourceError


SCOPES = {"laptop": frozenset({"alpha:read", "beta:read", "gamma:read", SCOPE}), "hermes": frozenset({"alpha:read"})}


@pytest.fixture
def reranker():
    return FakeReranker()


@pytest.fixture
async def make(reranker):
    """Factory: `make(*sources, rerank_max_chars=1000, **search_all_config)` -> SearchAll on the fake reranker."""
    made = []

    def build(*sources, rerank_max_chars=1000, **config):
        semantic = SemanticConfig(embed_url="http://tei", rerank_url="http://rerank", rerank_max_chars=rerank_max_chars)
        tei = TeiClient(semantic, transport=httpx2.MockTransport(reranker.handler))
        made.append(tei)
        settings = SearchAllConfig(**{"purpose": "Everything.", **config})
        return SearchAll(settings, list(sources), tei, lambda client: SCOPES.get(client, frozenset()))

    yield build
    for tei in made:
        await tei.close()


async def run(search_all, query="apple tree", client="laptop", **kwargs):
    token = CLIENT.set(client)
    try:
        return await search_all.search(query, **kwargs)
    finally:
        CLIENT.reset(token)


def texts(envelope):
    return [(i.meta["source"], i.content) for i in envelope.items]


def test_windows_cut_at_word_boundaries():
    assert windows("aaa bbb ccc", 7) == ["aaa bbb", "ccc"]
    assert windows("line one\nline two", 12) == ["line one", "line two"]
    assert windows("x" * 10, 4) == ["xxxx", "xxxx", "xx"]  # no whitespace: a hard cut
    assert windows("  \n ", 5) == []


def test_fit_and_interleave():
    assert fit([6, 2, 3], 7) == [2, 2, 3]  # the longest lose their trailing windows first
    assert fit([1, 1], 5) == [1, 1]
    assert interleave([[1, 2, 3], [4], [5, 6]]) == [1, 4, 5, 2, 6, 3]


def test_sources_with_search_hits_are_searchable():
    assert isinstance(HitSource("alpha"), Searchable)


async def test_only_readable_sources_are_asked_and_named(make):
    alpha = HitSource("alpha", items=[Item(ref="a", content="match")])
    beta = HitSource("beta", Trust.CONVERSATIONAL, error=SourceError("beta is down"))
    result = await run(make(alpha, beta), client="hermes")
    assert alpha.queries == ["apple tree"] and beta.queries == []
    assert "beta" not in json.dumps(result.to_dict())


async def test_max_trust_leaves_out_less_trustworthy_sources(make):
    alpha = HitSource("alpha", items=[Item(ref="a", content="match")])
    beta = HitSource("beta", Trust.CONVERSATIONAL, items=[Item(ref="b", content="match")])
    result = await run(make(alpha, beta), max_trust=2)
    assert beta.queries == []
    assert texts(result) == [("alpha", "match")]


@pytest.mark.parametrize(
    ("client", "max_trust", "message"),
    [
        (None, 4, "memory_search_all needs a client identity"),
        ("nobody", 4, "no sources to search (check max_trust and this client's scopes)"),
        ("laptop", 1, "no sources to search (check max_trust and this client's scopes)"),
    ],
)
async def test_nothing_to_search_is_an_error(make, client, max_trust, message):
    search_all = make(HitSource("beta", Trust.CONVERSATIONAL))
    with pytest.raises(SourceError) as exc:
        await run(search_all, client=client, max_trust=max_trust)
    assert str(exc.value) == message


async def test_too_short_query_is_an_error(make):
    with pytest.raises(SourceError) as exc:
        await run(make(HitSource("alpha")), query=" ab ")
    assert str(exc.value) == "query too short: at least 3 characters"


async def test_hits_are_reranked_together_with_source_trust_and_score(make):
    alpha = HitSource(
        "alpha",
        items=[
            Item(ref="a1", content="match", meta={"updated": "2026-01-01"}),
            Item(ref="a2", content="match match match", trust=Trust.UNVERIFIED, trust_reason="draft"),
        ],
    )
    beta = HitSource("beta", Trust.CONVERSATIONAL, items=[Item(ref="b1", content="match match", meta={"date": "x"})])
    result = await run(make(alpha, beta))
    data = result.to_dict()
    assert data["source"] == TOOL and data["trust"] is None
    assert [(i["ref"], i["meta"]["source"], i["meta"]["score"]) for i in data["items"]] == [
        ("a2", "alpha", 0.3),
        ("b1", "beta", 0.2),
        ("a1", "alpha", 0.1),
    ]
    assert [(i["trust"]["level"], i["trust_reason"]) for i in data["items"]] == [
        ("unverified", "draft"),
        ("conversational", None),
        ("curated", None),
    ]
    assert data["items"][1]["meta"] == {"source": "beta", "date": "x", "score": 0.2}


async def test_the_best_window_is_shown_and_scored(make, reranker):
    text = "plain words " * 10 + "match match here " + "tail words " * 10
    alpha = HitSource("alpha", items=[Item(ref="a", title="Title", content=text)])
    result = await run(make(alpha, rerank_max_chars=60))
    shown = result.items[0].content
    assert shown.startswith("…") and shown.endswith("…") and "match match" in shown
    assert result.items[0].meta["score"] == 0.2
    assert all(doc.startswith("Title\n") and len(doc) <= 60 for doc in reranker.documents)
    assert len(reranker.documents) > 3  # the text was cut into several windows


async def test_limit_counts_hits_not_windows(make):
    items = [Item(ref=f"a{i}", content=f"match {'x ' * 40}") for i in range(5)]
    result = await run(make(HitSource("alpha", items=items), rerank_max_chars=40), limit=2)
    assert len(result.items) == 2


async def test_rerank_texts_takes_trailing_windows_from_the_longest_first(make, reranker):
    long = Item(ref="long", content=" ".join(f"w{i:02d}" for i in range(60)))  # 6 windows of at most 40 chars
    short = Item(ref="short", content="match")
    await run(make(HitSource("alpha", items=[long, short]), rerank_max_chars=40, rerank_texts=4))
    assert len(reranker.documents) == 4
    assert reranker.documents[-1] == "match"  # the short hit keeps its window; the long one keeps its first three
    assert reranker.documents[0].startswith("w00")


async def test_too_few_texts_keep_the_hits_in_fallback_order(make):
    alpha = HitSource("alpha", items=[Item(ref="a", content="match")])
    beta = HitSource("beta", Trust.CONVERSATIONAL, items=[Item(ref="b", content="match match")])
    gamma = HitSource("gamma", Trust.SELECTED, items=[Item(ref="g", content="match match match")])
    result = await run(make(alpha, beta, gamma, rerank_texts=2))
    assert sorted(i.ref for i in result.items) == ["a", "g"]  # trust order: alpha (1), gamma (2); beta (3) left out


@pytest.mark.parametrize("setup", [lambda r: setattr(r, "down", True), lambda r: setattr(r, "delay", 1.0)])
async def test_a_failed_rerank_falls_back_to_trust_order(make, reranker, setup):
    setup(reranker)
    alpha = HitSource("alpha", items=[Item(ref="a1", content="one two three", title="T"), Item(ref="a2", content="x")])
    beta = HitSource("beta", Trust.CONVERSATIONAL, items=[Item(ref="b1", content="match")])
    gamma = HitSource("gamma", Trust.SELECTED, items=[Item(ref="g1", content="match")])
    result = await run(make(beta, alpha, gamma, rerank_max_chars=20, rerank_timeout="0.3s"))
    assert [i.ref for i in result.items] == ["a1", "g1", "b1", "a2"]
    assert result.items[0].content == "one two three"
    assert all("score" not in i.meta for i in result.items)
    assert [w.code for w in result.warnings] == ["semantic_unavailable"]


async def test_slow_and_failing_sources_become_warnings(make, caplog):
    alpha = HitSource("alpha", items=[Item(ref="a", content="match")])
    slow = HitSource("beta", Trust.CONVERSATIONAL, delay=5.0)
    broken = HitSource("gamma", Trust.SELECTED, error=RuntimeError("secret-detail at /internal"))
    started = time.perf_counter()
    result = await run(make(alpha, slow, broken, timeout="0.3s"))
    assert time.perf_counter() - started < 2
    assert texts(result) == [("alpha", "match")]
    assert [(w.code, w.message) for w in result.warnings] == [
        ("source_failed", "gamma: failed"),
        ("source_timeout", "beta: no answer within 0.3 s"),
    ]
    assert "secret-detail" not in json.dumps(result.to_dict())
    assert "gamma" in caplog.text  # the details go to the log


class StubbornSource(HitSource):
    """Hangs, then cleans up slowly after the cancel and fails while doing so (like a session teardown)."""

    async def search_hits(self, query):
        try:
            await asyncio.sleep(5)
        except asyncio.CancelledError:
            await asyncio.sleep(0.4)
            raise RuntimeError("teardown failed") from None


async def test_a_hanging_source_is_not_awaited_and_its_late_error_is_not_logged(make, caplog):
    alpha = HitSource("alpha", items=[Item(ref="a", content="match")])
    started = time.perf_counter()
    result = await run(make(alpha, StubbornSource("beta", Trust.CONVERSATIONAL), timeout="0.1s"))
    assert time.perf_counter() - started < 0.4  # the teardown is not awaited
    assert [w.code for w in result.warnings] == ["source_timeout"]
    await asyncio.sleep(0.5)  # the teardown ends and fails
    gc.collect()
    assert "never retrieved" not in caplog.text


async def test_no_hits_at_all_need_no_rerank(make, reranker):
    result = await run(make(HitSource("alpha"), HitSource("beta", Trust.CONVERSATIONAL)))
    assert (result.items, result.warnings, reranker.documents) == ([], [], [])


async def test_a_hit_without_text_still_takes_part(make, reranker):
    alpha = HitSource("alpha", items=[Item(ref="empty", title="References", content="")])
    result = await run(make(alpha))
    assert [(i.ref, i.content) for i in result.items] == [("empty", "")]
    assert reranker.documents == ["References\n"]


async def test_source_errors_warnings_and_stale_are_passed_on(make):
    alpha = HitSource("alpha", warnings=[Notice("upstream_drift", "update due")], stale=True)
    beta = HitSource("beta", Trust.CONVERSATIONAL, error=SourceError("hindsight recall failed (upstream error)"))
    result = await run(make(alpha, beta))
    assert result.stale and result.items == []
    assert [(w.code, w.message) for w in result.warnings] == [
        ("upstream_drift", "alpha: update due"),
        ("source_failed", "beta: hindsight recall failed (upstream error)"),
    ]


async def test_the_log_line_names_times_and_hits_without_the_query(make, caplog):
    caplog.set_level("INFO", logger="knowledge_proxy.core.search_all")
    alpha = HitSource("alpha", items=[Item(ref="a", content="match")])
    await run(make(alpha), query="secret question")
    assert "alpha" in caplog.text and "1 hits" in caplog.text and "rerank 1 texts" in caplog.text
    assert "secret question" not in caplog.text


async def test_capability_name_scope_timeout_and_description(make):
    cap = make(HitSource("alpha"), timeout="20s", rerank_timeout="15s").capability()
    assert (cap.name, cap.scope, cap.timeout) == ("memory_search_all", "memory:read", 40)
    assert "updated" in cap.description and "indexed" in cap.description and "max_trust" in cap.description
```

**An `tests/core/test_auth.py` anhängen:**

```python
def test_scopes_for_returns_the_client_scopes():
    r = registry(hermes=("tok-h", ["hindsight:read", "memory:read"]))
    assert r.scopes_for("hermes") == frozenset({"hindsight:read", "memory:read"})
    assert r.scopes_for("unknown") == frozenset()
    assert r.scopes_for(None) == frozenset()
```

- [ ] **Step 3: Rot prüfen**

Run: `rtk proxy uv run pytest -q tests/core/test_search_all.py tests/core/test_auth.py`
Expected: FAIL: Importfehler beim Sammeln von `tests/core/test_search_all.py` (`No module named 'knowledge_proxy.core.search_all'`).
Run: `rtk proxy uv run pytest -q tests/core/test_auth.py`
Expected: FAIL, 1 failed (`test_scopes_for_returns_the_client_scopes`: `AttributeError` … `scopes_for`).

- [ ] **Step 4: Umsetzen**

**Neue Datei `src/knowledge_proxy/core/search_all.py`:**

```python
"""memory_search_all (spec §11a): one search over every source the client may read, reranked together.

Knows the sources only through the `Searchable` protocol. Not a source itself: no trust of its own, no smoke.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Annotated, Protocol, runtime_checkable

from pydantic import Field

from knowledge_proxy.core.auth import CLIENT
from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.config import PositiveDuration, StrictModel
from knowledge_proxy.core.envelope import Envelope, Item, Notice, Trust
from knowledge_proxy.core.semantic import SemanticError, TeiClient
from knowledge_proxy.core.source import SourceError, elapsed_ms

log = logging.getLogger(__name__)

NAME = "memory"  # tool memory_search_all, scope memory:read: no source may carry this name
TOOL = f"{NAME}_search_all"
SCOPE = f"{NAME}:read"
MIN_QUERY = 3
MAX_TITLE = 100  # characters of a hit's title put before each of its windows as context
UNAVAILABLE = "reranker unavailable; hits in trust order, alternating between sources"


@runtime_checkable
class Searchable(Protocol):
    """A source taking part in memory_search_all: a bounded list of candidates with their full text, in the
    source's own order, with the source's warnings and `stale` as its tools return them."""

    name: str
    trust: Trust

    async def search_hits(self, query: str) -> Envelope: ...


class SearchAllConfig(StrictModel):
    """The optional `[search_all]` section."""

    purpose: str = Field(min_length=1)  # hand-curated like a source purpose: tool description and instructions
    timeout: PositiveDuration = 20.0  # per source; Hindsight and LightRAG rerank internally
    rerank_timeout: PositiveDuration = 15.0  # the common rerank (~64 texts instead of the wiki search's 20)
    rerank_texts: int = Field(64, ge=1, le=256)  # texts per common rerank; lower it for a slow reranker


def windows(text: str, size: int) -> list[str]:
    """`text` in pieces of at most `size` characters, each cut at the last whitespace before the limit if any."""
    pieces = []
    rest = text.strip()
    while rest:
        if len(rest) <= size:
            pieces.append(rest)
            break
        cut = max(rest.rfind(c, 0, size + 1) for c in " \n\t")
        cut = cut if cut > 0 else size
        pieces.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
    return pieces


def fit(counts: list[int], limit: int) -> list[int]:
    """Windows kept per hit, at most `limit` in all (if every hit keeps one): the longest lose trailing ones first."""
    kept = list(counts)
    while sum(kept) > limit:
        longest = max(range(len(kept)), key=kept.__getitem__)
        if kept[longest] <= 1:
            break
        kept[longest] -= 1
    return kept


def interleave[T](groups: list[list[T]]) -> list[T]:
    """One of each group in turn, in group order."""
    return [x for row in itertools.zip_longest(*groups) for x in row if x is not None]


@dataclass
class _Hit:
    item: Item  # its source's effective trust and `meta.source` already set
    prefix: str  # the title as context before each window
    pieces: list[str]  # the windows of its content


def _shown(hit: _Hit, window: int, score: float | None) -> Item:
    last = len(hit.pieces) - 1
    content = ("…" if window else "") + hit.pieces[window] + ("…" if window < last else "")
    meta = hit.item.meta if score is None else {**hit.item.meta, "score": round(score, 2)}
    return replace(hit.item, content=content, meta=meta)


def _retrieve(task: asyncio.Task) -> None:
    """A cancelled search may still fail while it cleans up: fetch the exception so asyncio does not log it."""
    if not task.cancelled():
        task.exception()


class SearchAll:
    def __init__(
        self,
        config: SearchAllConfig,
        sources: list[Searchable],
        tei: TeiClient,
        scopes: Callable[[str | None], frozenset[str]],
    ):
        self.config = config
        self.purpose = config.purpose
        self.sources = sorted(sources, key=lambda s: s.trust.rank)  # stable: config order within a rank
        self.tei = tei
        self._scopes = scopes  # client name -> its scopes (ClientRegistry.scopes_for)

    async def close(self) -> None:
        await self.tei.close()

    def _chosen(self, max_trust: int) -> list[Searchable]:
        client = CLIENT.get()
        if client is None:
            raise SourceError(f"{TOOL} needs a client identity")
        scopes = self._scopes(client)
        chosen = [s for s in self.sources if f"{s.name}:read" in scopes and s.trust.rank <= max_trust]
        if not chosen:
            raise SourceError("no sources to search (check max_trust and this client's scopes)")
        return chosen

    def _hit(self, name: str, envelope: Envelope, item: Item) -> _Hit:
        trust, reason = envelope.effective(item)
        size = self.tei.config.rerank_max_chars
        title = (item.title or "")[: min(MAX_TITLE, size // 4)]
        prefix = f"{title}\n" if title else ""
        shown = replace(item, trust=trust, trust_reason=reason, meta={"source": name, **item.meta})
        return _Hit(shown, prefix, windows(item.content, size - len(prefix)) or [""])

    async def _ask(
        self, sources: list[Searchable], query: str
    ) -> tuple[list[list[_Hit]], list[Notice], bool, list[str]]:
        """Fan-out: every source in parallel, at most `timeout`; the rest is cancelled without waiting for it.
        Returns the hits per answering source, the warnings, `stale` and the log report."""
        times: dict[str, int] = {}

        async def timed(source: Searchable) -> Envelope:
            started = time.perf_counter()
            try:
                return await source.search_hits(query)
            finally:
                times[source.name] = elapsed_ms(started)

        tasks = [asyncio.create_task(timed(source)) for source in sources]
        try:
            await asyncio.wait(tasks, timeout=self.config.timeout)
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
                    task.add_done_callback(_retrieve)
        groups, warnings, stale, report = [], [], False, []
        for source, task in zip(sources, tasks):
            name = source.name
            if not task.done() or task.cancelled():
                warnings.append(Notice("source_timeout", f"{name}: no answer within {self.config.timeout:g} s"))
                report.append(f"{name} timeout")
                continue
            if (exc := task.exception()) is not None:
                if isinstance(exc, SourceError):  # its text is meant for clients
                    message = f"{name}: {exc}"
                else:  # masked like an unexpected tool error; the details go to the log
                    log.warning("%s: source %s failed", TOOL, name, exc_info=exc)
                    message = f"{name}: failed"
                warnings.append(Notice("source_failed", message))
                report.append(f"{name} failed")
                continue
            envelope = task.result()
            stale = stale or envelope.stale
            warnings += [Notice(w.code, f"{name}: {w.message}") for w in envelope.warnings]
            groups.append([self._hit(name, envelope, item) for item in envelope.items])
            report.append(f"{name} {times[name]} ms {len(envelope.items)} hits")
        return groups, warnings, stale, report

    async def search(self, query: str, limit: int = 10, max_trust: int = 4) -> Envelope:
        if len(query.strip()) < MIN_QUERY:
            raise SourceError(f"query too short: at least {MIN_QUERY} characters")
        groups, warnings, stale, report = await self._ask(self._chosen(max_trust), query)
        hits = interleave(groups)[: self.config.rerank_texts]  # the fallback order
        kept = fit([len(hit.pieces) for hit in hits], self.config.rerank_texts)
        spans = [(i, w) for i, hit in enumerate(hits) for w in range(kept[i])]
        items: list[Item] = []
        if spans:
            started = time.perf_counter()
            try:
                scores = await self.tei.rerank(
                    query[: self.tei.config.rerank_max_chars],
                    [hits[i].prefix + hits[i].pieces[w] for i, w in spans],
                    self.config.rerank_timeout,
                )
            except SemanticError:
                report.append(f"rerank {len(spans)} texts failed after {elapsed_ms(started)} ms")
                warnings.append(Notice("semantic_unavailable", UNAVAILABLE))
                items = [_shown(hit, 0, None) for hit in hits[:limit]]
            else:
                report.append(f"rerank {len(spans)} texts {elapsed_ms(started)} ms")
                best: dict[int, tuple[float, int]] = {}
                for (i, w), score in zip(spans, scores):
                    if i not in best or score > best[i][0]:
                        best[i] = (score, w)
                ranked = sorted(best, key=lambda i: -best[i][0])[:limit]
                items = [_shown(hits[i], best[i][1], best[i][0]) for i in ranked]
        log.info("%s: %s", TOOL, "; ".join(report))
        return Envelope(source=TOOL, trust=None, items=items, warnings=warnings, stale=stale)

    def capability(self) -> Capability:
        cfg = self.config

        async def search_all(
            query: str,
            limit: Annotated[int, Field(ge=1, le=30)] = 10,
            max_trust: Annotated[int, Field(ge=1, le=5)] = 4,
        ) -> Envelope:
            return await self.search(query, limit, max_trust)

        return Capability(
            TOOL,
            "Searches every memory source you may read at once and reranks all hits together (can take up to "
            f"{int(cfg.timeout + cfg.rerank_timeout)} s). Each hit names its source and trust and shows its "
            "best-matching passage; score is the reranker's relevance (higher is more relevant). Dates keep their "
            "source's meaning: updated (a wiki page's last review), date (when a memory happened or was "
            "mentioned), indexed (when a document was ingested); text passages have none. synthesized marks "
            "summaries an LLM wrote. max_trust (1-5, default 4) leaves out less trustworthy levels; 5 includes "
            "external sources. Sources that fail or time out are named in warnings.",
            SCOPE,
            search_all,
            timeout=cfg.timeout + cfg.rerank_timeout + 5,
        )
```

**In `src/knowledge_proxy/core/auth.py`:**

Alt:
```python
    def wait_for(self, client_id: str | None) -> float | None:
```
Neu:
```python
    def scopes_for(self, client_id: str | None) -> frozenset[str]:
        """The scopes of a client; none for an unknown client or without identity (memory_search_all, §11a)."""
        return next((scopes for name, _, scopes in self._clients if name == client_id), frozenset())

    def wait_for(self, client_id: str | None) -> float | None:
```

- [ ] **Step 5: Grün prüfen**

Run: `rtk proxy uv run pytest -q tests/core/test_search_all.py tests/core/test_auth.py`
Expected: PASS, 30 passed.
Run: `rtk proxy uv run pytest -q`
Expected: PASS, 665 passed.

- [ ] **Step 6: Mutationsproben (nicht committen)**

- In `_chosen` den Scope-Filter weglassen (`chosen = [s for s in self.sources if s.trust.rank <= max_trust]`): `test_only_readable_sources_are_asked_and_named` und `test_nothing_to_search_is_an_error[nobody-…]` müssen fallen.
- In `_ask` die Zeile `task.add_done_callback(_retrieve)` weglassen: `test_a_hanging_source_is_not_awaited_and_its_late_error_is_not_logged` muss fallen.

Danach beide Änderungen zurücknehmen (mit dem Edit-Tool, nicht mit `git checkout`) und erneut `rtk proxy uv run pytest -q tests/core/test_search_all.py` → PASS.

- [ ] **Step 7: Commit**

```bash
/usr/bin/git add src/knowledge_proxy/core/search_all.py src/knowledge_proxy/core/auth.py tests/fakes.py tests/core/test_search_all.py tests/core/test_auth.py
/usr/bin/git commit -m "feat: core/search_all.py: fan-out over the client's sources, windows, one common rerank"
```

---
### Task 4: Die Quellen nehmen teil (`search_hits`)

Jede der drei Quellen implementiert `Searchable` mit ihren eigenen Helfern (keine importiert eine andere, §4):
- **Wiki:** `WikiTools.search(query, limit, whole=False)`; mit `whole=True` ist der Inhalt der ganze beste Abschnitt (`section.text.strip()`) statt des Ausschnitts. `search_hits(query)` = `search(query, SEARCH_ALL_LIMIT, whole=True)` mit `SEARCH_ALL_LIMIT = 10`; `meta`, URL, Drafts und Notices wie bei `<wiki>_search`.
- **Hindsight:** `search_hits(query)` = `recall` mit Budget `mid` und `max_tokens = SEARCH_ALL_TOKENS = 2000` (der Tool-Default ist 4.096, gemessen 31 Treffer), Abbildung wie `hindsight_recall`, Drift-Notices wie bei den Tools.
- **LightRAG:** `search_hits(query)` = die Suche von `<name>_search` mit `mode = SEARCH_ALL_MODE = "mix"` und dem `max_tokens` der Config (samt Zeichensicherung). Unter ~5.000 Tokens gäbe es keine Textstellen; gekürzt wird in Task 3 über die Fenster.

**Files:**
- Modify: `src/knowledge_proxy/sources/wiki/capabilities.py`, `src/knowledge_proxy/sources/wiki/__init__.py`, `src/knowledge_proxy/sources/hindsight/capabilities.py`, `src/knowledge_proxy/sources/hindsight/__init__.py`, `src/knowledge_proxy/sources/lightrag/__init__.py`
- Test: `tests/sources/wiki/test_capabilities.py`, `tests/sources/wiki/test_source.py`, `tests/sources/hindsight/conftest.py`, `tests/sources/hindsight/test_source.py`, `tests/sources/lightrag/test_source.py`

**Interfaces:**
- Consumes: `Searchable` (Task 3, nur in den Tests importiert; die Quellen erfüllen das Protokoll strukturell), `HindsightTools._recall`, `HindsightTools._envelope`, `LightRagTools.search`, `WikiTools.search`.
- Produces: `WikiSource.search_hits`, `HindsightSource.search_hits`, `LightRagSource.search_hits` (je `async (query: str) -> Envelope`); `WikiTools.search_hits`, `HindsightTools.search_hits`. Task 5 nimmt alle `Searchable`-Quellen in `SearchAll` auf.

- [ ] **Step 1: Die fehlschlagenden Tests schreiben**

Der Hindsight-Fake merkt sich `max_tokens` von `recall`:

**In `tests/sources/hindsight/conftest.py`:**

Alt:
```python
    state: dict[str, list] = {"headers": [], "calls": [], "reflect_args": []}
```
Neu:
```python
    state: dict[str, list] = {"headers": [], "calls": [], "reflect_args": [], "recall_tokens": []}
```

Alt:
```python
        state["calls"].append(("recall", query, budget))
        if raise_recall:
```
Neu:
```python
        state["calls"].append(("recall", query, budget))
        state["recall_tokens"].append(max_tokens)
        if raise_recall:
```

**In `tests/sources/hindsight/test_source.py`:**

Alt:
```python
from knowledge_proxy.core.registry import build_sources
```
Neu:
```python
from knowledge_proxy.core.registry import build_sources
from knowledge_proxy.core.search_all import Searchable
```

Alt:
```python
    assert isinstance(source, Source)
    assert isinstance(source, HasContract)
```
Neu:
```python
    assert isinstance(source, Source)
    assert isinstance(source, HasContract)
    assert isinstance(source, Searchable)
```

**An `tests/sources/hindsight/test_source.py` anhängen:**

```python
async def test_search_hits_recall_mid_with_a_smaller_budget(hindsight_server, tmp_path):
    url, state = await hindsight_server()
    env = await make_source(url, tmp_path).search_hits("ports")
    assert (env.source, env.items[0].ref, env.items[0].meta["date"]) == ("hindsight", "m-ports", "2026-06-06")
    assert (state["calls"][-1], state["recall_tokens"][-1]) == (("recall", "ports", "mid"), 2000)
```

**In `tests/sources/lightrag/test_source.py`:**

Alt:
```python
from knowledge_proxy.core.registry import build_sources
```
Neu:
```python
from knowledge_proxy.core.registry import build_sources
from knowledge_proxy.core.search_all import Searchable
```

Alt:
```python
    assert isinstance(source, Source)
    assert isinstance(source, HasContract)
```
Neu:
```python
    assert isinstance(source, Source)
    assert isinstance(source, HasContract)
    assert isinstance(source, Searchable)
```

**An `tests/sources/lightrag/test_source.py` anhängen:**

```python
async def test_search_hits_search_in_mix_with_the_configured_budget(fake_lightrag, tmp_path):
    env = await make_source(fake_lightrag, tmp_path, max_tokens=6000).search_hits("Mira Holt")
    assert (fake_lightrag.bodies[-1]["mode"], fake_lightrag.bodies[-1]["max_total_tokens"]) == ("mix", 6000)
    assert {item.meta["kind"] for item in env.items} == {"entity", "relation", "passage"}
    assert all(item.meta.get("indexed") for item in env.items if item.meta["kind"] != "passage")
```

**In `tests/sources/wiki/test_source.py`:**

Alt:
```python
from knowledge_proxy.core.registry import build_sources
```
Neu:
```python
from knowledge_proxy.core.registry import build_sources
from knowledge_proxy.core.search_all import Searchable
```

Alt:
```python
    assert isinstance(source, Source)
    assert not isinstance(source, HasContract)
```
Neu:
```python
    assert isinstance(source, Source)
    assert not isinstance(source, HasContract)
    assert isinstance(source, Searchable)
```

**In `tests/sources/wiki/test_capabilities.py`:**

Alt:
```python
async def test_drafts_are_downgraded(tools):
```
Neu:
```python
async def test_search_hits_carry_the_whole_section(tools, remote):
    text = " ".join(["Kompost reift im Schatten."] * 30)
    remote.commit("long section", {"garden/kompost.md": f"# Kompost\n\n## Pflege\n{text}\n"})
    hits = await tools.search_hits("Kompost")
    item = next(i for i in hits.items if i.ref == "garden/kompost.md")
    assert (item.content, item.meta["section"], item.title) == (text, "Pflege", "Kompost")
    assert len((await tools.search("Kompost", 10)).items[0].content) < len(text)  # the tool keeps its snippet
    draft = (await tools.search_hits("Half-finished")).items[0]
    assert (draft.trust, draft.trust_reason) == (Trust.UNVERIFIED, "draft")


async def test_drafts_are_downgraded(tools):
```

- [ ] **Step 2: Rot prüfen**

Run: `rtk proxy uv run pytest -q tests/sources`
Expected: FAIL, 6 failed (die drei Protokoll-Tests und `test_search_hits_recall_mid_with_a_smaller_budget`, `test_search_hits_search_in_mix_with_the_configured_budget`, `test_search_hits_carry_the_whole_section`).

- [ ] **Step 3: Umsetzen**

**In `src/knowledge_proxy/sources/wiki/capabilities.py`:**

Alt:
```python
SYNC_FAILED = "wiki sync failed; serving the last good state"
```
Neu:
```python
SYNC_FAILED = "wiki sync failed; serving the last good state"
SEARCH_ALL_LIMIT = 10  # memory_search_all (spec §11a): hits like the default of <wiki>_search
```

Alt:
```python
    async def search(self, query: str, limit: int) -> Envelope:
        index = await self.refresh()
```
Neu:
```python
    async def search(self, query: str, limit: int, whole: bool = False) -> Envelope:
        """`whole`: each hit with its whole best section instead of a snippet (memory_search_all, spec §11a)."""
        index = await self.refresh()
```

Alt:
```python
                snippet(hit.section.text, query),
```
Neu:
```python
                hit.section.text.strip() if whole else snippet(hit.section.text, query),
```

Alt:
```python
    async def read(self, path: str) -> Envelope:
```
Neu:
```python
    async def search_hits(self, query: str) -> Envelope:
        return await self.search(query, SEARCH_ALL_LIMIT, whole=True)

    async def read(self, path: str) -> Envelope:
```

**In `src/knowledge_proxy/sources/wiki/__init__.py`:**

Alt:
```python
from knowledge_proxy.core.config import AppConfig, parse_section, section_secret
```
Neu:
```python
from knowledge_proxy.core.config import AppConfig, parse_section, section_secret
from knowledge_proxy.core.envelope import Envelope
```

Alt:
```python
    def capabilities(self) -> list[Capability]:
        return self._tools.capabilities()

    async def refresh
```
Neu:
```python
    def capabilities(self) -> list[Capability]:
        return self._tools.capabilities()

    async def search_hits(self, query: str) -> Envelope:
        return await self._tools.search_hits(query)

    async def refresh
```

**In `src/knowledge_proxy/sources/hindsight/capabilities.py`:**

Alt:
```python
def memory_item(memory: dict[str, Any]) -> Item:
```
Neu:
```python
SEARCH_ALL_TOKENS = 2000  # memory_search_all (spec §11a): about 15 memories instead of the tool's 4096 tokens


def memory_item(memory: dict[str, Any]) -> Item:
```

Alt:
```python
    async def _orient(self, question: str, warnings: list[Notice]) -> tuple[str, list[str]]:
```
Neu:
```python
    async def search_hits(self, query: str) -> Envelope:
        """Candidates for memory_search_all: recall with budget mid and a smaller size (spec §11a)."""
        return self._envelope(await self._recall(query, "mid", SEARCH_ALL_TOKENS))

    async def _orient(self, question: str, warnings: list[Notice]) -> tuple[str, list[str]]:
```

**In `src/knowledge_proxy/sources/hindsight/__init__.py`:**

Alt:
```python
from knowledge_proxy.core.drift import Contract, DriftWatch, smoke_warnings
```
Neu:
```python
from knowledge_proxy.core.drift import Contract, DriftWatch, smoke_warnings
from knowledge_proxy.core.envelope import Envelope
```

Alt:
```python
    async def contract(self) -> Contract:
        return await self.upstream.contract()
```
Neu:
```python
    async def contract(self) -> Contract:
        return await self.upstream.contract()

    async def search_hits(self, query: str) -> Envelope:
        return await self._tools.search_hits(query)
```

**In `src/knowledge_proxy/sources/lightrag/__init__.py`:**

Alt:
```python
MAX_LISTED = 5  # failed documents named in a smoke warning
```
Neu:
```python
MAX_LISTED = 5  # failed documents named in a smoke warning
# memory_search_all (spec §11a): graph and passages like <name>_search; "naive" would skip LightRAG's LLM
SEARCH_ALL_MODE = "mix"
```

Alt:
```python
    async def contract(self) -> Contract:
        return await self.upstream.contract(self.used_by, self.config.timeout)
```
Neu:
```python
    async def contract(self) -> Contract:
        return await self.upstream.contract(self.used_by, self.config.timeout)

    async def search_hits(self, query: str) -> Envelope:
        """Candidates for memory_search_all: the search of <name>_search with the configured budget (spec §11a)."""
        return await self._tools.search(query, SEARCH_ALL_MODE)
```

- [ ] **Step 4: Grün prüfen**

Run: `rtk proxy uv run pytest -q`
Expected: PASS, 668 passed.

- [ ] **Step 5: Commit**

```bash
/usr/bin/git add src/knowledge_proxy/sources tests/sources
/usr/bin/git commit -m "feat: wiki, Hindsight and LightRAG take part in memory_search_all (search_hits)"
```

---
### Task 5: Verdrahtung: Config, `kp serve`, Server

- **Config:** `[search_all]` wird ein bekannter Abschnitt; `AppConfig.search_all` hält ihn roh (wie `[semantic]`), geprüft wird er in `build_search_all`.
- **`build_search_all(app, sources, scopes)`** in `core/search_all.py`: `None` ohne `[search_all]`; sonst Modell prüfen (Fehler beginnen mit `[search_all]`), `ConfigError` ohne `[semantic]` (`[search_all] needs [semantic] (the common reranker)`) und bei einer Quelle namens `memory`; aufgenommen werden nur Quellen, die `Searchable` sind; der Client kommt aus `semantic_client(app.semantic)`.
- **`kp serve`:** baut das `SearchAll` mit `registry.scopes_for`, nimmt `memory:read` in die Startprüfung, wenn es eines gibt, und reicht es an `build_server`.
- **`build_server(..., search_all=None)`:** registriert dessen Capability wie die der Quellen (Beschreibung = `purpose` + Tool-Text, `require_scopes("memory:read")`, Timeout), ergänzt die `instructions` um `- memory_search_all (all sources you may read): <purpose>` und schließt den Client im Lifespan nach den Quellen.

**Files:**
- Modify: `src/knowledge_proxy/core/config.py`, `src/knowledge_proxy/core/search_all.py`, `src/knowledge_proxy/interfaces/mcp/server.py`, `src/knowledge_proxy/cli.py`
- Test: `tests/core/test_config.py`, `tests/core/test_search_all.py`, `tests/interfaces/test_server.py`, `tests/test_cli.py`

**Interfaces:**
- Consumes: `SearchAll`, `SearchAllConfig`, `Searchable`, `NAME`, `TOOL`, `SCOPE` (Task 3); `semantic_client` (Task 1); `ClientRegistry.scopes_for` (Task 3); `search_hits` der Quellen (Task 4).
- Produces: `AppConfig.search_all: dict | None`; `build_search_all(app: AppConfig, sources: list[Source], scopes: Callable[[str | None], frozenset[str]]) -> SearchAll | None`; `build_server(sources, registry, call_log, *, config=None, search_all=None)`; `build_instructions(sources, search_all=None)`.

- [ ] **Step 1: Die fehlschlagenden Tests schreiben**

**In `tests/core/test_config.py`:**

Alt:
```python
    assert load_config(write(tmp_path, ""), env={}).semantic is None
```
Neu:
```python
    assert load_config(write(tmp_path, ""), env={}).semantic is None


def test_search_all_section_is_kept_raw_and_optional(tmp_path):
    cfg = load_config(write(tmp_path, '[search_all]\npurpose = "All."\nrerank_texts = 8\n'), env={})
    assert cfg.search_all == {"purpose": "All.", "rerank_texts": 8}
    assert load_config(write(tmp_path, ""), env={}).search_all is None
```

Alt:
```python
        ("semantic = 5", "[semantic] must be a table"),
```
Neu:
```python
        ("semantic = 5", "[semantic] must be a table"),
        ("search_all = 5", "[search_all] must be a table"),
```

**In `tests/core/test_search_all.py`:**

Alt:
```python
from fakes import FakeReranker, HitSource
```
Neu:
```python
from fakes import FakeReranker, FakeSource, HitSource
```

Alt:
```python
from knowledge_proxy.core.auth import CLIENT
```
Neu:
```python
from knowledge_proxy.core.auth import CLIENT
from knowledge_proxy.core.config import AppConfig, ConfigError, ServerConfig
```

Alt:
```python
    Searchable,
    fit,
```
Neu:
```python
    Searchable,
    build_search_all,
    fit,
```

**An `tests/core/test_search_all.py` anhängen:**

```python
SEMANTIC = {"embed_url": "http://tei:1", "rerank_url": "http://llama:2"}


def app(tmp_path, search_all=None, semantic=SEMANTIC):
    return AppConfig(
        server=ServerConfig(), clients={}, sources={}, data_dir=tmp_path, semantic=semantic, search_all=search_all
    )


async def test_build_search_all_takes_the_searchable_sources(tmp_path):
    assert build_search_all(app(tmp_path), [HitSource("alpha")], SCOPES.get) is None  # no [search_all]
    built = build_search_all(app(tmp_path, {"purpose": "All."}), [HitSource("alpha"), FakeSource("beta")], SCOPES.get)
    assert [s.name for s in built.sources] == ["alpha"]  # FakeSource has no search_hits
    assert (built.purpose, built.config.timeout, built.config.rerank_timeout, built.config.rerank_texts) == (
        "All.",
        20.0,
        15.0,
        64,
    )
    assert built.tei.config.rerank_url == "http://llama:2"
    await built.close()


@pytest.mark.parametrize(
    ("section", "semantic", "names", "needle"),
    [
        ({"purpose": "All."}, None, [], "[search_all] needs [semantic] (the common reranker)"),
        ({}, SEMANTIC, [], "[search_all]: "),  # purpose is required
        ({"purpose": "All.", "rerank_texts": 0}, SEMANTIC, [], "[search_all]: "),
        ({"purpose": "All.", "timeout": "0s"}, SEMANTIC, [], "[search_all]: "),
        ({"purpose": "All.", "extra": 1}, SEMANTIC, [], "[search_all]: "),
        ({"purpose": "All."}, SEMANTIC, ["memory"], "no source may be named 'memory'"),
    ],
)
def test_build_search_all_rejects(tmp_path, section, semantic, names, needle):
    with pytest.raises(ConfigError) as exc:
        build_search_all(app(tmp_path, section, semantic), [HitSource(n) for n in names], SCOPES.get)
    assert needle in str(exc.value)
```

**In `tests/interfaces/test_server.py`:**

Alt:
```python
import json

import pytest
from fakes import FakeSource
from fastmcp.utilities.tests import asgi_client, asgi_server
```
Neu:
```python
import json

import httpx2
import pytest
from fakes import FakeReranker, FakeSource, HitSource
from fastmcp.utilities.tests import asgi_client, asgi_server
```

Alt:
```python
from knowledge_proxy.core.envelope import Envelope, Item
from knowledge_proxy.core.observability import CallLog
```
Neu:
```python
from knowledge_proxy.core.envelope import Envelope, Item, Trust
from knowledge_proxy.core.observability import CallLog
from knowledge_proxy.core.search_all import SearchAll, SearchAllConfig
from knowledge_proxy.core.semantic import SemanticConfig, TeiClient
```

**An `tests/interfaces/test_server.py` anhängen:**

```python
def search_all_server(log_path, reranker, delay=0.0):
    tei = TeiClient(
        SemanticConfig(embed_url="http://tei", rerank_url="http://rerank"),
        transport=httpx2.MockTransport(reranker.handler),
    )
    alpha = HitSource("alpha", items=[Item(ref="a", content="match")], delay=delay)
    beta = HitSource("beta", Trust.CONVERSATIONAL, items=[Item(ref="b", content="match match")])
    registry = ClientRegistry(
        {
            "hermes": ClientConfig(token_sha256=hash_token("tok-hermes"), scopes=["alpha:read"]),
            "laptop": ClientConfig(
                token_sha256=hash_token("tok-laptop"), scopes=["alpha:read", "beta:read", "memory:read"]
            ),
            "desktop": ClientConfig(
                token_sha256=hash_token("tok-desktop"), scopes=["alpha:read", "memory:read"], wait=0.1
            ),
        }
    )
    search_all = SearchAll(SearchAllConfig(purpose="When unsure, search all."), [alpha, beta], tei, registry.scopes_for)
    sources = [FakeSource("alpha"), FakeSource("beta")]
    return build_server(sources, registry, CallLog(log_path), search_all=search_all), search_all


async def test_memory_search_all_needs_memory_read(log_path):
    mcp, _ = search_all_server(log_path, FakeReranker())
    async with asgi_client(mcp, auth="tok-hermes") as client:
        assert "memory_search_all" not in [t.name for t in await client.list_tools()]
    async with asgi_client(mcp, auth="tok-laptop") as client:
        tool = next(t for t in await client.list_tools() if t.name == "memory_search_all")
        assert "- memory_search_all (all sources you may read): When unsure, search all." in client.instructions
    assert tool.description.startswith("When unsure, search all.\n\n")
    assert set(tool.input_schema["properties"]) == {"query", "limit", "max_trust"}


async def test_memory_search_all_returns_hits_of_mixed_trust(log_path):
    mcp, _ = search_all_server(log_path, FakeReranker())
    async with asgi_client(mcp, auth="tok-laptop") as client:
        result = await client.call_tool("memory_search_all", {"query": "apple tree"})
    assert [(i["ref"], i["trust"]["level"]) for i in result.structured_content["items"]] == [
        ("b", "conversational"),
        ("a", "curated"),
    ]
    assert '<source name="memory_search_all" as_of=' in result.content[0].text
    entry = json.loads(log_path.read_text().splitlines()[-1])
    assert (entry["tool"], entry["outcome"], entry["items"]) == ("memory_search_all", "ok", 2)


async def test_lifespan_closes_the_search_all_client(log_path):
    mcp, search_all = search_all_server(log_path, FakeReranker())
    async with asgi_client(mcp, auth="tok-laptop") as client:
        await client.list_tools()
        assert not search_all.tei._http.is_closed
    assert search_all.tei._http.is_closed


async def test_a_slow_search_all_keeps_the_callers_sources_in_its_job(log_path):
    mcp, _ = search_all_server(log_path, FakeReranker(), delay=0.3)
    async with asgi_client(mcp, auth="tok-desktop") as client:
        first = await client.call_tool("memory_search_all", {"query": "apple tree"})
        assert first.structured_content["status"] == "pending"
        job = {"job": first.structured_content["job"]}
        while (result := await client.call_tool("fetch_result", job)).structured_content.get("status") == "pending":
            pass
    assert [i["ref"] for i in result.structured_content["items"]] == ["a"]  # desktop may not read beta
    assert "beta" not in result.content[0].text


async def test_memory_search_all_rejects_arguments_out_of_range(log_path):
    mcp, _ = search_all_server(log_path, FakeReranker())
    async with asgi_client(mcp, auth="tok-laptop") as client:
        for args in ({"query": "apple", "limit": 0}, {"query": "apple", "max_trust": 6}, {"query": "ab"}):
            assert (await client.call_tool("memory_search_all", args, raise_on_error=False)).is_error
```

**In `tests/test_cli.py`:**

Alt:
```python
def test_serve_rejects_unknown_scopes(tmp_path, capsys, fake_builders):
```
Neu:
```python
SEMANTIC = '\n[semantic]\nembed_url = "http://tei:1"\nrerank_url = "http://llama:2"\n'
SEARCH_ALL = '\n[search_all]\npurpose = "When unsure, search all."\n'


def test_serve_wires_memory_search_all(tmp_path, monkeypatch, capsys, fake_builders):
    seen = {}
    monkeypatch.setattr(FastMCP, "run", lambda self, **kwargs: seen.update(instructions=self.instructions))
    monkeypatch.setenv("KP_DATA_DIR", str(tmp_path / "data"))
    path = write_config(tmp_path, scopes='["fake:read", "memory:read"]')
    base = path.read_text()
    path.write_text(base + SEMANTIC + SEARCH_ALL)
    assert main(["--config", str(path), "serve"]) == 0
    assert "- memory_search_all (all sources you may read): When unsure, search all." in seen["instructions"]
    path.write_text(base + SEMANTIC)  # memory:read without [search_all]: an unknown scope
    assert main(["--config", str(path), "serve"]) == 1
    assert "unknown scopes ['memory:read']" in capsys.readouterr().err
    path.write_text(base + SEARCH_ALL)
    assert main(["--config", str(path), "serve"]) == 1
    assert "[search_all] needs [semantic]" in capsys.readouterr().err


def test_serve_rejects_unknown_scopes(tmp_path, capsys, fake_builders):
```

- [ ] **Step 2: Rot prüfen**

Run: `rtk proxy uv run pytest -q tests/core/test_config.py tests/test_cli.py`
Expected: FAIL, 3 failed (`test_search_all_section_is_kept_raw_and_optional`, `test_invalid_configs[search_all = 5-…]`, `test_serve_wires_memory_search_all`).
Run: `rtk proxy uv run pytest -q tests/core/test_search_all.py`
Expected: FAIL: Importfehler beim Sammeln (`cannot import name 'build_search_all'`).
Run: `rtk proxy uv run pytest -q tests/interfaces/test_server.py`
Expected: FAIL, 5 failed (`TypeError`: `build_server` kennt `search_all` nicht).

- [ ] **Step 3: Config**

**In `src/knowledge_proxy/core/config.py`:**

Alt:
```python
_TOP_LEVEL = {"server", "clients", "sources", "semantic"}
```
Neu:
```python
_TOP_LEVEL = {"server", "clients", "sources", "semantic", "search_all"}
```

Alt:
```python
    semantic: dict[str, Any] | None = None  # raw [semantic] section; the wiki source validates it
```
Neu:
```python
    semantic: dict[str, Any] | None = None  # raw [semantic] section; core.semantic validates it
    search_all: dict[str, Any] | None = None  # raw [search_all] section; core.search_all validates it
```

Alt:
```python
    semantic = raw.get("semantic")
    if semantic is not None:
        _table(semantic, "[semantic]")
    data_dir = Path(env.get("KP_DATA_DIR") or "data")
    return AppConfig(server=server, clients=clients, sources=sources, data_dir=data_dir, semantic=semantic)
```
Neu:
```python
    semantic, search_all = raw.get("semantic"), raw.get("search_all")
    for name, value in (("semantic", semantic), ("search_all", search_all)):
        if value is not None:
            _table(value, f"[{name}]")
    data_dir = Path(env.get("KP_DATA_DIR") or "data")
    return AppConfig(
        server=server, clients=clients, sources=sources, data_dir=data_dir, semantic=semantic, search_all=search_all
    )
```

- [ ] **Step 4: `build_search_all`**

**In `src/knowledge_proxy/core/search_all.py`:**

Alt:
```python
from knowledge_proxy.core.config import PositiveDuration, StrictModel
```
Neu:
```python
from knowledge_proxy.core.config import AppConfig, ConfigError, PositiveDuration, StrictModel, parse_section
```

Alt:
```python
from knowledge_proxy.core.semantic import SemanticError, TeiClient
from knowledge_proxy.core.source import SourceError, elapsed_ms
```
Neu:
```python
from knowledge_proxy.core.semantic import SemanticError, TeiClient, semantic_client
from knowledge_proxy.core.source import Source, SourceError, elapsed_ms
```

**An `src/knowledge_proxy/core/search_all.py` anhängen:**

```python
def build_search_all(
    app: AppConfig, sources: list[Source], scopes: Callable[[str | None], frozenset[str]]
) -> SearchAll | None:
    """memory_search_all over the sources that implement `Searchable`; None without `[search_all]`."""
    if app.search_all is None:
        return None
    config = parse_section(SearchAllConfig, app.search_all, "[search_all]")
    if app.semantic is None:
        raise ConfigError("[search_all] needs [semantic] (the common reranker)")
    if any(source.name == NAME for source in sources):
        raise ConfigError(f"no source may be named {NAME!r} with [search_all]: tool {TOOL} and scope {SCOPE}")
    searchable = [source for source in sources if isinstance(source, Searchable)]
    return SearchAll(config, searchable, semantic_client(app.semantic), scopes)
```

- [ ] **Step 5: Server und CLI**

**In `src/knowledge_proxy/interfaces/mcp/server.py`:**

Alt:
```python
from knowledge_proxy.core.observability import CallLog
```
Neu:
```python
from knowledge_proxy.core.observability import CallLog
from knowledge_proxy.core.search_all import TOOL, SearchAll
```

Alt:
```python
def build_instructions(sources: list[Source]) -> str:
```
Neu:
```python
def build_instructions(sources: list[Source], search_all: SearchAll | None = None) -> str:
```

Alt:
```python
    lines += [f"- {s.name} (trust: {s.trust.value}): {s.purpose}" for s in sources]
    return "\n".join(lines)
```
Neu:
```python
    lines += [f"- {s.name} (trust: {s.trust.value}): {s.purpose}" for s in sources]
    if search_all is not None:
        lines.append(f"- {TOOL} (all sources you may read): {search_all.purpose}")
    return "\n".join(lines)
```

Alt:
```python
    config: ServerConfig | None = None,
) -> FastMCP:
```
Neu:
```python
    config: ServerConfig | None = None,
    search_all: SearchAll | None = None,
) -> FastMCP:
```

Alt:
```python
                    logger.warning("stopping source %s failed", source.name, exc_info=True)
```
Neu:
```python
                    logger.warning("stopping source %s failed", source.name, exc_info=True)
            if search_all is not None:
                await search_all.close()
```

Alt:
```python
        instructions=build_instructions(sources),
```
Neu:
```python
        instructions=build_instructions(sources, search_all),
```

Alt:
```python
    for source in sources:
        for cap in source.capabilities():
            mcp.tool(
                _as_tool(cap, registry, jobs, waiting),
                name=cap.name,
                description=f"{source.purpose}\n\n{cap.description}",
                auth=require_scopes(cap.scope),
                output_schema=None,
                timeout=None if cap.timeout is None else cap.timeout + TIMEOUT_GRACE,
            )
```
Neu:
```python
    tools = [(source.purpose, cap) for source in sources for cap in source.capabilities()]
    if search_all is not None:
        tools.append((search_all.purpose, search_all.capability()))
    for purpose, cap in tools:
        mcp.tool(
            _as_tool(cap, registry, jobs, waiting),
            name=cap.name,
            description=f"{purpose}\n\n{cap.description}",
            auth=require_scopes(cap.scope),
            output_schema=None,
            timeout=None if cap.timeout is None else cap.timeout + TIMEOUT_GRACE,
        )
```

**In `src/knowledge_proxy/cli.py`:**

Alt:
```python
from knowledge_proxy.core.registry import build_sources, offered_scopes
```
Neu:
```python
from knowledge_proxy.core.registry import build_sources, offered_scopes
from knowledge_proxy.core.search_all import SCOPE, build_search_all
```

Alt:
```python
    registry = ClientRegistry(config.clients)
    registry.check_scopes(offered_scopes(sources))
```
Neu:
```python
    registry = ClientRegistry(config.clients)
    search_all = build_search_all(config, sources, registry.scopes_for)
    registry.check_scopes(offered_scopes(sources) | ({SCOPE} if search_all is not None else set()))
```

Alt:
```python
    mcp = build_server(sources, registry, call_log, config=config.server)
```
Neu:
```python
    mcp = build_server(sources, registry, call_log, config=config.server, search_all=search_all)
```

- [ ] **Step 6: Grün prüfen**

Run: `rtk proxy uv run pytest -q`
Expected: PASS, 683 passed.

- [ ] **Step 7: Commit**

```bash
/usr/bin/git add src/knowledge_proxy/core/config.py src/knowledge_proxy/core/search_all.py src/knowledge_proxy/interfaces/mcp/server.py src/knowledge_proxy/cli.py tests/core/test_config.py tests/core/test_search_all.py tests/interfaces/test_server.py tests/test_cli.py
/usr/bin/git commit -m "feat: [search_all] wires memory_search_all into kp serve (scope memory:read)"
```

---
### Task 6: Doku

**Files:**
- Modify: `config.example.toml`, `tests/test_example_config.py`, `README.md`, `docs/extending.md`, `src/knowledge_proxy/sources/lightrag/README.md`, `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md`, `docs/superpowers/plans/2026-10-05-plan-1-handoff.md`, dieser Plan

**Interfaces:**
- Consumes: `SearchAllConfig` (Task 3), die Texte und Defaults aus Task 3 bis 5.
- Produces: nur Doku; die Beispiel-Config ist gültig (Test).

- [ ] **Step 1: Der Test der Beispiel-Config kennt `[search_all]` (rot)**

**In `tests/test_example_config.py`:**

Alt:
```python
from knowledge_proxy.core.config import ClientConfig, ServerConfig
```
Neu:
```python
from knowledge_proxy.core.config import ClientConfig, ServerConfig
from knowledge_proxy.core.search_all import SearchAllConfig
```

Alt:
```python
    assert set(raw) <= {"server", "clients", "sources", "semantic"}
```
Neu:
```python
    assert set(raw) <= {"server", "clients", "sources", "semantic", "search_all"}
```

Alt:
```python
    SemanticConfig(**raw["semantic"])
```
Neu:
```python
    SemanticConfig(**raw["semantic"])
    SearchAllConfig(**raw["search_all"])
```

Run: `rtk proxy uv run pytest -q tests/test_example_config.py`
Expected: FAIL, 1 failed (`KeyError: 'search_all'`).

- [ ] **Step 2: `config.example.toml`**

**In `config.example.toml`:**

Alt:
```toml
max_concurrent = 2                                  # per endpoint and per wiki; TEI is shared with Hindsight
```
Neu:
```toml
max_concurrent = 2                                  # per endpoint, per wiki and for memory_search_all; TEI is shared with Hindsight
```

Alt:
```toml
rerank_max_chars = 1000                             # query and candidate texts are cut to this; raise both with a faster reranker
```
Neu:
```toml
rerank_max_chars = 1000                             # query and candidate texts are cut to this; raise both with a faster reranker

# Optional: memory_search_all (spec §11a), one search over every source a client may read, reranked together.
# Needs [semantic]; clients need "memory:read". Without this section there is neither the tool nor the scope.
[search_all]
purpose = """When it is unclear which source knows the answer: one search across all memory sources \
you may read, hits reranked together, each with source, trust and date. If a question clearly fits \
one source's purpose (the user's books, explicitly long-term memory, a hard current fact), use that \
source's tools directly. Follow up on hits with the source tools."""
timeout = "20s"           # per source; raise it with a slow reranker (Hindsight and LightRAG rerank internally)
rerank_timeout = "15s"    # the common rerank of up to rerank_texts windows
rerank_texts = 64         # windows (of rerank_max_chars) per common rerank; lower it for a slow reranker
```

Alt:
```toml
# stories:read only while [sources.stories] (LightRAG) exists below; delete it there too.
```
Neu:
```toml
# stories:read only while [sources.stories] (LightRAG) exists below; delete it there too.
# memory:read (memory_search_all over the sources a client may read) only with [search_all] above.
```

Alt:
```toml
scopes = ["hindsight:read", "facts_wiki:read", "stories:read"]
# With a write mode in [sources.facts_wiki] (and the agent wiki below):
# scopes = ["hindsight:read", "facts_wiki:read", "facts_wiki:write", "agent_wiki:read", "agent_wiki:write", "stories:read"]
```
Neu:
```toml
scopes = ["hindsight:read", "facts_wiki:read", "stories:read", "memory:read"]
# With a write mode in [sources.facts_wiki] (and the agent wiki below):
# scopes = ["hindsight:read", "facts_wiki:read", "facts_wiki:write", "agent_wiki:read", "agent_wiki:write", "stories:read", "memory:read"]
```

Alt:
```toml
scopes = ["hindsight:read", "facts_wiki:read", "stories:read"]
wait = "40s"
```
Neu:
```toml
scopes = ["hindsight:read", "facts_wiki:read", "stories:read", "memory:read"]
wait = "40s"
```

Alt:
```toml
decisions Hindsight wins over the wiki. Start with hindsight_explore; use hindsight_recall for \
specifics and hindsight_reflect for analysis."""
```
Neu:
```toml
decisions Hindsight wins over the wiki. For Hindsight alone, start with hindsight_explore; use \
hindsight_recall for specifics and hindsight_reflect for analysis."""
```

Run: `rtk proxy uv run pytest -q tests/test_example_config.py`
Expected: PASS, 1 passed.

- [ ] **Step 3: `README.md`, `docs/extending.md`, Quellen-README**

**In `README.md`:**

Alt:
```markdown
collections are read-only sources (`search`, `ask`, `documents`), see `src/knowledge_proxy/sources/lightrag/README.md`.
```
Neu:
```markdown
collections are read-only sources (`search`, `ask`, `documents`), see `src/knowledge_proxy/sources/lightrag/README.md`.
`memory_search_all` searches every source a client may read at once, see "Searching all sources".
```

Alt:
```markdown
otherwise set `url` (natively e.g. `http://127.0.0.1:20005`) and replace `token_file` with `token_env = "KP_LIGHTRAG_TOKEN"` (export it with the others).
```
Neu:
```markdown
otherwise set `url` (natively e.g. `http://127.0.0.1:20005`) and replace `token_file` with `token_env = "KP_LIGHTRAG_TOKEN"` (export it with the others). `[search_all]` needs `[semantic]`: without `[semantic]` delete it together with the `memory:read` scopes.
```

Alt:
```markdown
memory: a restart cancels running jobs and forgets results. Design:
`docs/superpowers/specs/2026-10-06-slow-tool-tickets-design.md`.
```
Neu:
```markdown
memory: a restart cancels running jobs and forgets results. Design:
`docs/superpowers/specs/2026-10-06-slow-tool-tickets-design.md`.

## Searching all sources

With `[search_all]` (it needs `[semantic]`) clients with the scope `memory:read` get `memory_search_all`. It asks
every source the client may read (`<source>:read`, up to `max_trust`) in parallel, reranks all hits together with
the `[semantic]` reranker and shows each hit's best-matching window of `rerank_max_chars` with its source, trust,
date and `score`. The `purpose` in `[search_all]` tells agents when to use it: when no source clearly fits a
question. The tools of each source stay the way to follow up. Design: spec §11a.

- What each source contributes: a wiki its hybrid search (10 hits, whole sections), Hindsight `recall` with budget
  `mid` and 2000 tokens, a LightRAG collection its `search` in mode `mix`, so every call also reaches LightRAG's LLM.
- A source that fails or does not answer within `timeout` becomes a warning (`source_failed`, `source_timeout`);
  if the common rerank fails, the hits come in trust order, alternating between sources (`semantic_unavailable`).
- A call takes at most `timeout` + `rerank_timeout` (default 35 s); clients with `wait` get a job ticket beyond it.
- For a slow reranker: lower `rerank_texts` (and `[semantic] rerank_max_chars`), raise `timeout` and
  `rerank_timeout`. Every call writes one info line to the server log: time and hits per source, rerank texts and
  time; never the query.
```

**In `docs/extending.md`:**

Alt:
```markdown
     with `smoke_warnings()` in `smoke()` (see `HindsightSource`).
```
Neu:
```markdown
     with `smoke_warnings()` in `smoke()` (see `HindsightSource`).
   - Optional: `core.search_all.Searchable` (`async search_hits(query) -> Envelope`) lets the source take part
     in `memory_search_all` (spec §11a): a bounded list of candidates with their full text (no snippets: the
     common rerank picks each hit's best window), in the source's own order, with its warnings and `stale` as
     its tools return them. Name a date in `meta` after what it means (`updated`, `date`, `indexed`).
```

**In `src/knowledge_proxy/sources/lightrag/README.md`:**

Alt:
```markdown
- Every mode except `naive` sends the query to the LLM LightRAG is configured with.
```
Neu:
```markdown
- Every mode except `naive` sends the query to the LLM LightRAG is configured with. `memory_search_all` (spec
  §11a) uses `search` in mode `mix` with the configured `max_tokens`, so each of its calls reaches that LLM too.
```

- [ ] **Step 4: Spec, Übergabe und Plan dem Code nachziehen**

- Spec, Status (Zeile 12): „`memory_search_all` (§11a, Plan 8) ist mit dem User entworfen (2026-10-13), noch nicht umgesetzt.“ → „`memory_search_all` (§11a, Plan 8) ist umgesetzt und mit dem Code abgeglichen (<Datum>); die Inbetriebnahme (Plan 8, Task 7) macht der User.“ Weicht der Code nach den Reviews von §11a ab (Texte, Grenzen, Felder), §11a, §17 und §19 nachziehen; §19 bekommt die umgesetzte Zeilenzahl (`grep -Ecv '^[[:space:]]*($|#)' src/knowledge_proxy/core/search_all.py`, im Prototyp 214, dazu ~40 Zeilen in Core, Server, CLI und Quellen).
- Übergabe (`docs/superpowers/plans/2026-10-05-plan-1-handoff.md`): in „Nächste Schritte“ Etappe 2b abhaken, einen Abschnitt „Stand Plan 8“ mit Suite-Zahl und Laufzeit, Review-Funden und bewusst Offenem anlegen, Plan 8 in die Liste der Pläne aufnehmen.
- Dieser Plan: am Anfang die Zeile „> **Umgesetzt <Datum>:** Was der Code anders macht als der Plan-Text, steht am Ende unter „Abweichungen nach Review“.“ und am Ende den Abschnitt „Abweichungen nach Review“ (jede Abweichung mit Grund und Commit).

- [ ] **Step 5: Prüfen und Commit**

Run: `rtk proxy uv run pytest -q`
Expected: PASS, 683 passed (plus die Tests aus Review-Fixes).

```bash
/usr/bin/git add config.example.toml tests/test_example_config.py README.md docs src/knowledge_proxy/sources/lightrag/README.md
/usr/bin/git commit -m "docs: memory_search_all in example config, README, extending guide, spec, handoff and plan"
```

---

### Task 7: Inbetriebnahme (User, manuell)

Nach dem Merge im Haupt-Checkout; `kp serve` in Terminal.app, nicht aus einem Worktree.

- [x] **Step 1: Config.** In `knowledge-proxy.local.toml` eine Sektion `[search_all]` wie in `config.example.toml`, mit einem handgepflegten `purpose` (Startwert dort). Dem Client `desktop` den Scope `memory:read` geben. Im `purpose` von `[sources.hindsight]` „Start with hindsight_explore“ zu „For Hindsight alone, start with hindsight_explore“ ändern.
- [x] **Step 2: Neustart.** `kp serve` neu starten (die Info-Zeilen erscheinen im Terminal) und Claude neu starten (die Tool-Liste und die `instructions` werden beim Start geladen). `kp smoke` muss unverändert durchlaufen.
- [x] **Step 3: Proben aus Claude.**
  - Eine Frage ohne klare Quelle (z. B. „Was weiß ich über Sauerteig?“ oder „Was weiß ich über Reranker?“): Claude soll `memory_search_all` nehmen. Ergebnis prüfen: Treffer mehrerer Quellen, jeder mit `source`, Trust, Datum (`updated`, `date`, `indexed`) und `score`; die gezeigten Fenster passen zur Frage.
  - Eine Frage, die klar zu einer Quelle passt (deine Geschichten; ausdrücklich das Langzeitgedächtnis; ein Port): Claude soll direkt das Tool der Quelle nehmen.
  - Im Terminal von `kp serve` die Zeilen `memory_search_all: … ms … hits; …; rerank <n> texts <ms> ms` lesen: Wo bleibt die Zeit, wie viele Fenster gehen in den Rerank?
  - Call-Log: Zeilen mit `"tool": "memory_search_all"`, `ms` und `warnings`.
- [x] **Step 4: Einstellen.** Nach den Messungen `timeout`, `rerank_timeout` und `rerank_texts` (und `[semantic] rerank_max_chars`) anpassen; notieren, welche Werte `score` annimmt (Logits oder 0–1) und ob eine Schwelle sinnvoll ist; mehr als 40 s sind in Ordnung, wenn die Treffer dadurch besser werden (Abholschein in Claude Desktop). Ergebnis in die Übergabe („Stand Plan 8“).

## Abweichungen nach Review (Umsetzung 2026-10-14)

Umgesetzt auf `claude/agitated-dijkstra-2239de` (Worktree, Basis `main` = `c18e907`, 640 passed) wie unter „Arbeitsweise“:
Implementer Sonnet; pro Task Spec-Review Sonnet und Code-Review parallel (Opus für Task 3 und 5, Sonnet für Task 1, 2 und 4).
Task 1, 2, 4 und 5: Spec bestanden, Code „Approved“. Task 3: Spec bestanden, Code-Review „Needs fixes“ mit einem Important
(Eintrag 3), per `SendMessage` an denselben Implementer behoben, Re-Review ohne Rest. Der Code im Branch ist maßgeblich,
nicht der Plan-Text oben; Spec, READMEs und Beispiel-Config folgen dem Code. Der Abschluss-Review des ganzen Branches
(Opus, 2026-10-14) ist erledigt: „mit Korrekturen“, kein Critical. Ein Important, eine Testlücke: Kein Test prüfte, dass die
Fan-out-Quellen nach `timeout` oder beim Abbruch des Aufrufers wirklich abgebrochen werden (mit `task.cancel()` → `pass`
blieben alle Tests grün). Der Folge-Commit nach dem Abschluss-Review lässt `StubbornSource` ihren Abbruch festhalten und
prüft ihn im Timeout- und im Aufrufer-Abbruch-Test (Mutationsprobe: beide fallen rot); die Rechte-Probe pinnt „beta“ auch
nicht im Server-Log. Dazu fünf Doku- und Wortlautzeilen (README-Abholschein, `max_trust`-Beschreibung, Spec-§6-Zeile zu
`max_concurrent`, Kopfzeile von `[semantic]` in der Beispiel-Config, `check_scopes`-Docstring). Testzahl unverändert 686.

**Testzahlen:** Task 1 640, Task 2 643, Task 3 667 (668 mit dem Fix), Task 4 671, Task 5 686, Task 6 686: **686 passed**
(42,6 s; vorher 640 passed, 42 s). Die Zahlen des Plans (638, 641, 665, 668, 683, 683) sind um 2 (Eintrag 2) und ab dem
Fix um 1 höher. Der Robustheits-Commit (Eintrag 5) ergänzt zwei Tests: **688 passed**. Auf `main` (706 passed, `67c9d6c`)
ergänzen die Änderungen nach Task 7 (Eintrag 6) zehn Tests (716) und die Korrekturrunde zwei: **718 passed**.

**Abweichungen vom Plan-Text:**
1. **`rerank_model` und allgemeine Formulierung des Rerankers** (Task 1 `a84c3ef`, Task 3 `756ef7a`): Der Plan entstand vor
   `a9b7002` (auf `main` mit `c18e907`), das `[semantic] rerank_model` ergänzt (Feld `rerank_model: str | None`, als `model`
   in jedem Rerank-Request, wenn gesetzt) und „llama.cpp“ in den Docstrings und Kommentaren durch die allgemeine
   Formulierung ersetzt hat (Cohere/Jina-Reranker; llama-server oder LiteLLM). `core/semantic.py` übernimmt das Feld samt
   Kommentar und das Senden von `model`; die umgezogenen Tests sind die aktuellen Fassungen (`rerank_model` ist in den
   Defaults `None`, `{"rerank_model": ""}` wird abgelehnt, die parametrisierte Ablehnung hat damit 10 Fälle). Der neue
   Docstring von `FakeReranker` (`tests/fakes.py`) sagt wie `core/semantic.py` „Cohere/Jina“ statt „llama.cpp“ (der neue
   Docstring von `sources/wiki/semantic.py` verweist nur auf `core.semantic`).
   Wo ein „Alt“-Block des Plans wegen der neuen Formulierung nicht mehr wörtlich passte, wurde seine Absicht auf den
   aktuellen Text angewandt. Grund: Spec §6 und §9.3 definieren `rerank_model` seit `a9b7002`, der Plan kannte es nicht.
2. **Testzahlen +2** (Basis `c18e907`): `a9b7002` brachte zwei Tests mit (`rerank_model` in Config und Request), `main` hatte
   statt 638 schon 640. Alle Zahlen des Plans sind deshalb um 2 höher, ab Task 3 (mit dem Fix aus Eintrag 3) um 3.
3. **Review-Fix in Task 3** (Code-Review Opus, ein Important; Commit `8a578a6`): Wird der Aufrufer während des Fan-outs
   abgebrochen (Client trennt, der Job-Store schließt beim Herunterfahren), blieb bei Quellen, die schon gescheitert waren,
   die Exception ungelesen, und asyncio loggte „Task exception was never retrieved“. `_ask` bricht jetzt im `finally` jeden
   Task ab und hängt `_retrieve` an jeden Task (auch an fertige), sodass die späte Exception immer abgeholt wird. Dazu ein
   Regressionstest, `test_the_errors_of_failed_sources_are_not_logged_when_the_caller_is_cancelled` (+1 Test; ohne den Fix
   rot, im Re-Review in einer Scratch-Kopie bestätigt). Grund: Review-Fokus 2 des Plans will genau dieses Log-Rauschen
   vermeiden. Spec §11a (Ablauf, Schritt 1) und §17 nennen es.
4. **Task 6 gegenüber dem Auftrag** (Commit `69186ef` und die Korrektur nach dem Spec-Review): Alle Texte für
   Beispiel-Config, README, Erweiterungsleitfaden und LightRAG-README sind wörtlich übernommen (jeder „Alt“-Block passte
   wörtlich). Spec §11a, §17 und §19 sind wie beauftragt dem Code nachgezogen (§19: 214 Zeilen für `core/search_all.py`,
   wie im Prototyp, und netto 38 in Core, Server, CLI und Quellen, gerundet „~40“, zusammen „~250“). Abweichend vom
   Auftrag: Auch die Verzeichnis-Zeile zu `core/semantic.py` in §4 und der Satz zu `httpx2` in den Abhängigkeiten nennen
   den Reranker nicht mehr „llama.cpp“, sondern allgemein (Cohere/Jina-Server); beide trugen dieselbe veraltete
   Formulierung wie §11a „Verdrahtung“ (wie Eintrag 1).
5. **Robustheits-Commit** (Folge-Commit; vom User am 2026-10-14 aus zurückgestellten Review-Funden freigegeben, +2 Tests):
   (a) `_hit` läuft im Task der Quelle (`timed` gibt Envelope und Treffer zurück): Eine Quelle mit nicht umwandelbaren
   Treffern scheitert allein (`<name>: failed`, Details im Log, keine Treffer, Warnungen oder `stale`); vorher brach der
   ganze Aufruf ab. Mutationsprobe: Verschiebt man nur `_hit` zurück in die Ergebnisschleife, fällt der Test; dafür
   braucht er ein Item, das `_blank` übersteht (`meta=None`), die erste Fassung mit `content=None` bewies das nicht.
   (b) Ein Treffer ohne Titel und Text (nach `strip()`, ein Titel aus Leerzeichen zählt nicht) entfällt vor dem Fenstern:
   nie `""` oder `"  \n…"` an den Reranker. (c) Der Argumenttest prüft Fehlertext und dass keine Quelle gefragt wurde.
   Spec §11a und §19 (219 Zeilen, zusammen ~260) nachgezogen.
6. **Nach Task 7: Fenster nach Query-Wörtern und `source_min_score`** (zwei Folge-Commits; Entscheidung des Users am
   2026-10-14 nach den Live-Proben, +12 Tests, **718 passed** auf `main` = `67c9d6c`): (a) Ein Treffer mit mehr Fenstern,
   als `fit` ihm lässt, behält die mit den meisten Query-Wörtern (Wörter ab 4 Zeichen, als Teilstring, bei Gleichstand das
   frühere, ohne Query-Wort die ersten wie bisher) statt der ersten; der Fallback zeigt dieses beste Fenster. Ein Wort
   zählt so viele Punkte, wie der Treffer Fenster ohne es hat (eines in jedem Fenster nichts): Der Review des ersten
   Commits fand, dass „port“ in fünf von sieben Fenstern von `homelab/ports.md` stand, „litellm“ in einem, und die reine
   Zählung das erste Fenster wählte (Änderung vom User am 2026-10-14 freigegeben, Regressionstest). Grund: Bei 60–80 Kandidaten
   gegen `rerank_texts = 64` blieb ein Fenster je Treffer, immer das erste, und ein langer Wiki-Abschnitt verlor seine
   relevante Zeile (`homelab/ports.md`, „20003 | LiteLLM“, Score 0,02, Rang 21). Die Wahl per Embedding wurde gemessen
   (~230 ms je Fenster, 64 Fenster 15 s) und verworfen. (b) Optional `[search_all] source_min_score` (ohne Eintrag aus):
   Nach dem gemeinsamen Rerank bekommt jede antwortende Quelle ohne Treffer unter den `limit` ihren besten Treffer ins
   Ergebnis, wenn er mindestens so viel erreicht; er ersetzt das niedrigste Ergebnis einer Quelle mit mindestens zwei
   Ergebnissen. Grund: Hindsights viele kurze Aussagen füllten in jeder Probe alle zehn Plätze. `_Hit` trägt dafür den
   Namen seiner Quelle (`source`). Spec §11a (Config, Ablauf 2 bis 4) und §19 (260 Zeilen, zusammen ~300), Beispiel-Config
   und README sind nachgezogen; die veralteten Hindsight-Zeitangaben („~30 s“) nennen daneben die Messung vom 2026-10-14.

**Offen aus den Reviews (Auswahl; alles Minor, nicht behoben; die vollständige Liste steht im Ledger der Umsetzung, nicht
im Repository):**
- `core/search_all.py`: `windows()` mit `size <= 0` liefe endlos (per Config unerreichbar); ein `meta["source"]` einer
  Quelle überschriebe das Label (keine setzt es); der Fallback liefert bei `rerank_texts < limit` höchstens
  `rerank_texts` Treffer (wörtlich nach Spec); die abgebrochenen Fan-out-Tasks haben keine starke Referenz.
- Wortlaut: die `truncated`-Warnung von LightRAG nennt `max_tokens`, das `memory_search_all`-Clients nicht setzen können
  (die Beschreibung von `max_trust` und der Docstring von `check_scopes` sind im Folge-Commit nach dem Abschluss-Review
  korrigiert).
- Quellen: Der Wiki-Treffer trägt den ganzen Abschnitt ohne dessen H2-Überschrift (der Rerank sieht Titel plus Text, die
  Überschrift steht nur in `meta.section`); die Platzierung von `search_hits` ist uneinheitlich (LightRAG in der Source, Wiki
  und Hindsight in `*Tools`); „etwa 15 Erinnerungen“ bei 2000 Tokens ist hochgerechnet.
- Verdrahtung: `search_all.close()` im Lifespan ist nicht wie `source.stop()` abgesichert (Traceback statt Warnung); der
  Reranker-Client entsteht in `cmd_serve` vor `check_scopes` und wird bei einem Fehler dort nicht geschlossen (harmlos); ein
  kaputtes `[search_all]` besteht `kp smoke` (nur `kp serve` baut es, im Plan so entschieden).
- Tests und Core: `semantic_client` hat keinen direkten Core-Test; die Client-Tests und `fake_tei`/`make_semantic` liegen noch
  unter `tests/sources/wiki/` (deren `conftest.py` sagt noch „llama.cpp reranker“); `Semantic(config, tei, cache)` nimmt die
  Config doppelt; der `ValueError`-Zweig von `Envelope.effective()` ist nur über `to_dict()` getestet; schwache oder fehlende
  Asserts in Task 3 (festes `sleep(0.5)` im Hänger-Test, `limit`- und `max_trust`-Grenzen nicht im Schema gepinnt), Task 4 (kein Test, dass
  `search_hits` Warnungen und `stale` trägt) und Task 5 (der Job-Test zeigt
  die Abwesenheit von `beta` nur über die Ausgabe, keiner für ein scheiterndes `stop()` bei laufendem `search_all.close()`).
