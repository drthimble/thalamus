"""Semantic part of the wiki search: on-disk embedding cache, section vectors, nearest neighbours.

Only active with a `[semantic]` section; the TEI/reranker client lives in core.semantic. Embedding never blocks a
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
        """Section ids of `index` with the highest cosine similarity (the client normalizes the vectors: dot product).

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
