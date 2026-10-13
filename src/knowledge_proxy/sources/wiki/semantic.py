"""Semantic part of the wiki search: TEI/reranker client, on-disk embedding cache, section vectors.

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
    """TEI embeddings and rerank scores: batches of `batch_size`, `max_concurrent` requests per endpoint."""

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
        """One score per text, aligned to `texts` (higher = more relevant); the Cohere/Jina rerank API.

        The API key goes into this request's header only: not into the client defaults, the URL or any message.
        """
        url = f"{self.config.rerank_url.rstrip('/')}/v1/rerank"
        headers = {"Authorization": f"Bearer {self._rerank_token}"} if self._rerank_token else None
        model = {"model": self.config.rerank_model} if self.config.rerank_model else {}
        return await self._run(
            "rerank", url, lambda batch: {**model, "query": query, "documents": batch}, texts, _scores, timeout, headers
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


class EmbeddingCache:
    """SQLite file: key = sha256(model NUL embed text), data = float32 bytes. Opened on first use."""

    def __init__(self, path: Path):
        self.path = path
        self._db: sqlite3.Connection | None = None

    @staticmethod
    def key(model: str, text: str) -> str:
        return hashlib.sha256(f"{model}\0{text}".encode()).hexdigest()

    def _conn(self) -> sqlite3.Connection:
        if self._db is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._db = sqlite3.connect(self.path)
            self._db.execute("CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, data BLOB NOT NULL)")
        return self._db

    def get(self, keys: list[str]) -> dict[str, Vector]:
        found: dict[str, Vector] = {}
        db = self._conn()
        for key in set(keys):
            row = db.execute("SELECT data FROM vectors WHERE key = ?", (key,)).fetchone()
            if row is not None:
                vector = array("f")
                vector.frombytes(row[0])
                found[key] = vector
        return found

    def put(self, vectors: dict[str, Vector]) -> None:
        rows = [(key, vector.tobytes()) for key, vector in vectors.items()]
        with self._conn() as db:
            db.executemany("INSERT OR REPLACE INTO vectors VALUES (?, ?)", rows)

    def close(self) -> None:
        if self._db is not None:
            self._db.close()
            self._db = None


class Semantic:
    """Vectors of the current index, the background fill and the nearest-neighbour search."""

    def __init__(self, config: SemanticConfig, tei: TeiClient, cache: EmbeddingCache):
        self.config = config
        self.tei = tei
        self.cache = cache
        self.vectors: dict[int, Vector] = {}  # section id of the current index -> vector
        self._index: SectionIndex | None = None
        self._task: asyncio.Task | None = None
        self._attempt: float | None = None  # monotonic start of the last fill

    def use(self, index: SectionIndex) -> None:
        """A new index (new HEAD): its vectors start empty; a running fill finishes and fills the cache."""
        self._index, self.vectors, self._attempt = index, {}, None

    def kick(self, interval: float) -> None:
        """Start one background fill if vectors are missing and the last attempt is `interval` old."""
        index = self._index
        if index is None or len(self.vectors) == len(index.sections):
            return
        if self._task is not None and not self._task.done():
            return
        if self._attempt is not None and time.monotonic() - self._attempt < interval:
            return
        self._attempt = time.monotonic()
        self._task = asyncio.create_task(self._fill_in_background(index))

    async def _fill_in_background(self, index: SectionIndex) -> None:
        try:
            await self.fill(index)
        except SemanticError:
            pass  # logged by the client; the next kick after the interval retries
        except Exception:
            log.exception("embedding fill failed")

    async def fill(self, index: SectionIndex) -> None:
        """Vectors for every section of `index`: cached ones from disk, the missing ones from TEI."""
        timeout = self.config.index_timeout
        model = await self.tei.model(timeout)
        texts = [embed_text(page, section) for page, section in index.sections]
        keys = [EmbeddingCache.key(model, text) for text in texts]
        try:
            known = self.cache.get(keys)
        except (sqlite3.Error, ValueError) as exc:  # the cache is an optimization: embed again
            log.warning("embedding cache unreadable: %r", exc)
            known = {}
        unique = dict(zip(keys, texts))  # identical texts once
        missing = [(key, text) for key, text in unique.items() if key not in known]
        # Chunks of one "round" of requests: a chunk that arrived is kept (cache, `known`), a timeout loses at most one,
        # and a query embedding never queues behind more than the chunk in flight.
        step = self.config.batch_size * self.config.max_concurrent
        for start in range(0, len(missing), step):
            chunk = missing[start : start + step]
            fresh = dict(zip((key for key, _ in chunk), await self.tei.embed([text for _, text in chunk], timeout)))
            known.update(fresh)
            try:
                self.cache.put(fresh)
            except sqlite3.Error as exc:  # keep the vectors in memory
                log.warning("embedding cache not writable: %r", exc)
        if index is self._index:
            self.vectors = {i: known[key] for i, key in enumerate(keys)}
            log.info("embedded %d sections (%d new)", len(keys), len(missing))

    def nearest(self, index: SectionIndex, vector: Vector, k: int) -> list[int]:
        """Section ids of `index` with the highest cosine similarity (TEI vectors are normalized: dot product).

        Empty if `index` was replaced meanwhile: the ids of the new index would point at other sections.
        """
        if index is not self._index:
            return []
        scored = ((math.sumprod(vector, v), i) for i, v in self.vectors.items() if len(v) == len(vector))
        return [i for _, i in heapq.nlargest(k, scored)]

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        await self.tei.close()
        self.cache.close()
