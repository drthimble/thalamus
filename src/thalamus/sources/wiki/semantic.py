"""Semantic part of the wiki search: on-disk embedding cache, section vectors, nearest neighbours.

Only active with a `[semantic]` section; the TEI/reranker client lives in core.semantic. Embedding never blocks a
query: vectors are filled in one background task per index; a search uses the vectors that exist right now.
"""

from __future__ import annotations

import asyncio
import hashlib
import heapq
import logging
import math
import sqlite3
import time
from array import array
from collections.abc import Callable
from pathlib import Path

from thalamus.core.privacy import detail, exc_info
from thalamus.core.semantic import SemanticError, TeiClient, Vector
from thalamus.core.source import cancel
from thalamus.sources.wiki.index import SectionIndex
from thalamus.sources.wiki.page import Page, Section

log = logging.getLogger(__name__)
MAX_RETRY_PAUSE = 3600.0  # a server that gives nothing is still asked once an hour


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

    def __init__(self, tei: TeiClient, cache: EmbeddingCache):
        self.config = tei.config
        self.tei = tei
        self.cache = cache
        self.vectors: dict[int, Vector] = {}  # section id of the current index -> vector
        self._index: SectionIndex | None = None
        self._task: asyncio.Task | None = None
        self._attempt: float | None = None  # monotonic start of the last fill
        self._timer: asyncio.TimerHandle | None = None  # the next attempt after a fill that did not get through
        self._pause: float | None = None  # seconds before that attempt
        self._progress: tuple[int, int] | None = None  # (texts with a vector, texts) of the current index's fill

    def use(self, index: SectionIndex) -> None:
        """A new index (new HEAD): its vectors start empty; a running fill ends after its chunk, which the cache keeps,
        and the new index's fill follows it."""
        self._index, self.vectors, self._attempt, self._progress = index, {}, None, None
        self._pause = None

    def progress(self) -> tuple[int, int] | None:
        """(distinct section texts embedded, all of them) while the current index lacks vectors, for the page's chip;
        (0, 0) before its fill has counted them; None once every section has its vector (or there is no index)."""
        index = self._index
        if index is None or len(self.vectors) == len(index.sections):
            return None
        return self._progress or (0, 0)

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
        self._task = asyncio.create_task(self._fill_in_background(index, interval))

    async def _fill_in_background(self, index: SectionIndex, interval: float) -> None:
        """One fill. If it fails, the next one starts by itself, without a search: after `interval`, and after twice
        the last pause (up to MAX_RETRY_PAUSE) while no attempt gains a vector. A kick may come before it."""
        before = len(self.vectors)
        try:
            await self.fill(index)
        except SemanticError:
            pass  # logged by the client
        except Exception as exc:
            log.error("embedding fill failed: %s", type(exc).__name__, exc_info=exc_info(exc))
        if index is not self._index:
            self._retry_after(0, interval)
        elif len(self.vectors) < len(index.sections):
            if self._pause is None or len(self.vectors) > before:
                self._pause = interval
            else:
                self._pause = max(interval, min(2 * self._pause, MAX_RETRY_PAUSE))
            self._retry_after(self._pause, interval)

    def _retry_after(self, pause: float, interval: float) -> None:
        if self._timer is not None:
            self._timer.cancel()
        self._timer = asyncio.get_running_loop().call_later(pause, self._retry, interval)

    def _retry(self, interval: float) -> None:
        self._timer = self._attempt = None  # the pause is over, whatever the clocks say
        self.kick(interval)

    async def fill(self, index: SectionIndex) -> None:
        """Vectors for every section of `index`, the current one: cached ones from disk, the missing ones from TEI. A
        search uses each as soon as it is there. Ends when another index takes its place."""
        timeout = self.config.index_timeout
        model = await self.tei.model(timeout, background=True)
        if index is not self._index:
            return
        texts = [embed_text(page, section) for page, section in index.sections]
        keys = [EmbeddingCache.key(model, text) for text in texts]
        try:
            known = self.cache.get(keys)
        except (sqlite3.Error, ValueError) as exc:  # the cache is an optimization: embed again
            log.warning("embedding cache unreadable: %s: %s", type(exc).__name__, detail(exc))
            known = {}
        unique = dict(zip(keys, texts))  # identical texts once
        missing = [(key, text) for key, text in unique.items() if key not in known]
        ids: dict[str, list[int]] = {}  # key -> the sections with that text
        for i, key in enumerate(keys):
            ids.setdefault(key, []).append(i)

        def use(vectors: dict[str, Vector]) -> None:
            self.vectors.update((i, vector) for key, vector in vectors.items() for i in ids[key])

        use(known)
        self._progress = (len(unique) - len(missing), len(unique))
        # Chunks of one "round" of requests: a chunk that arrived is kept (vectors, cache), a timeout loses at most one,
        # and a query embedding never queues behind more than the chunk in flight.
        step = self.config.batch_size * self.config.max_concurrent
        for start in range(0, len(missing), step):
            chunk = missing[start : start + step]
            vectors = await self.tei.embed([text for _, text in chunk], timeout, background=True)
            fresh = dict(zip((key for key, _ in chunk), vectors))
            try:
                self.cache.put(fresh)
            except sqlite3.Error as exc:  # keep the vectors in memory
                log.warning("embedding cache not writable: %s: %s", type(exc).__name__, detail(exc))
            if index is not self._index:
                return
            use(fresh)
            self._progress = (len(unique) - len(missing) + start + len(chunk), len(unique))
        log.info("embedded %d sections (%d new)", len(keys), len(missing))

    def nearest(
        self, index: SectionIndex, vector: Vector, k: int, keep: Callable[[Page], bool] | None = None
    ) -> list[int]:
        """Section ids of `index` with the highest cosine similarity (the client normalizes the vectors: dot product).
        `keep`: only sections of the pages it accepts, left out before the `k` best are taken.

        Empty if `index` was replaced meanwhile: the ids of the new index would point at other sections.
        """
        if index is not self._index:
            return []
        scored = (
            (math.sumprod(vector, v), i)
            for i, v in self.vectors.items()
            if len(v) == len(vector) and (keep is None or keep(index.sections[i][0]))
        )
        return [i for _, i in heapq.nlargest(k, scored)]

    async def stop(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        await cancel(self._task)
        self._task = None
        await self.tei.close()
        self.cache.close()
