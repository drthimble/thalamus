"""The `[semantic]` section and its client: OpenAI-compatible embeddings (TEI, LiteLLM) and a Cohere/Jina reranker.

Shared by the wiki search (spec §9.3) and memory_search_all (§11a); knows no concrete source.
"""

from __future__ import annotations

import asyncio
import logging
import math
import weakref
from array import array
from collections import deque
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx2
from pydantic import Field, field_validator

from thalamus.core.config import PositiveDuration, StrictModel, no_credentials, optional_secret, parse_section
from thalamus.core.privacy import detail

log = logging.getLogger(__name__)

Vector = array  # array("f"): 4 bytes per dimension instead of a Python float object


class SemanticConfig(StrictModel):
    """The `[semantic]` section: OpenAI-compatible embeddings (TEI, LiteLLM) plus a Cohere/Jina reranker (llama.cpp,
    or vLLM behind LiteLLM)."""

    embed_url: str = Field(pattern=r"^https?://\S+$")
    embed_model: str | None = Field(None, min_length=1)
    embed_token_env: str | None = Field(None, min_length=1)
    embed_token_file: str | None = Field(None, min_length=1)
    embed_max_chars: int = Field(8000, ge=20)
    rerank_url: str = Field(pattern=r"^https?://\S+$")
    rerank_model: str | None = Field(None, min_length=1)
    rerank_token_env: str | None = Field(None, min_length=1)
    rerank_token_file: str | None = Field(None, min_length=1)
    # A server pads the short texts of a batch to its longest one: with 32, a slow one overran index_timeout on batches
    # with one long section, on every attempt.
    batch_size: int = Field(8, ge=1, le=256)
    max_concurrent: int = Field(2, ge=1, le=16)
    query_timeout: PositiveDuration = 10.0
    index_timeout: PositiveDuration = 120.0
    # Sized for a CPU reranker (~0.65 ms per token): 20 candidates x 1000 chars ≈ 3 s; raise both with a faster one.
    rerank_candidates: int = Field(20, ge=2, le=200)
    rerank_max_chars: int = Field(1000, ge=20)

    _urls = field_validator("embed_url", "rerank_url")(no_credentials)


class SemanticError(Exception):
    """TEI or the reranker failed. The message is generic; details go to the log. Callers fall back."""


def _unit(values: Any) -> Vector:
    """Normalized to length 1 (the search takes dot products); not every server normalizes, TEI does."""
    vector = array("f", values)
    norm = math.sqrt(math.sumprod(vector, vector))
    return array("f", (x / norm for x in vector)) if norm else vector


def _vectors(data: Any, count: int) -> list[Vector]:
    rows = data["data"]
    if not isinstance(rows, list) or len(rows) != count:  # exactly one entry per text: no duplicates
        raise ValueError("unexpected embed result")
    vectors = {int(row["index"]): _unit(row["embedding"]) for row in rows}
    if sorted(vectors) != list(range(count)):
        raise ValueError("unexpected embed result")
    return [vectors[i] for i in range(count)]


def _model_name(data: Any, count: int) -> list[str]:
    model = data["model"]
    if not isinstance(model, str) or not model:
        raise ValueError("unexpected embed result")
    return [model]


def _scores(data: Any, count: int) -> list[float]:
    results = data["results"]
    if not isinstance(results, list) or len(results) != count:  # exactly one entry per text: no duplicates
        raise ValueError("unexpected rerank result")
    scores = {int(entry["index"]): float(entry["relevance_score"]) for entry in results}
    if sorted(scores) != list(range(count)):
        raise ValueError("unexpected rerank result")
    return [scores[i] for i in range(count)]


def _bearer(token: str | None) -> dict[str, str] | None:
    return {"Authorization": f"Bearer {token}"} if token else None


class Slots:
    """At most `size` requests at once to one endpoint, for the whole process: every wiki and memory_search_all build
    their own TeiClient, but a CPU TEI serves them all. A waiting query (a search's embedding or rerank) goes before
    every waiting background request (the wikis' embedding fill); among each, first come first served."""

    def __init__(self, size: int):
        self.size = size
        self.busy = 0
        self._waiting: tuple[deque[asyncio.Future], deque[asyncio.Future]] = (deque(), deque())  # queries, background

    @asynccontextmanager
    async def hold(self, background: bool = False) -> AsyncIterator[None]:
        if self.busy < self.size and not any(self._waiting):
            self.busy += 1
        else:
            queue = self._waiting[background]
            turn = asyncio.get_running_loop().create_future()
            queue.append(turn)
            try:
                await turn  # _release hands its slot over: busy stays counted
            except BaseException:
                if turn.done() and not turn.cancelled():
                    self._release()  # handed over, then cancelled: pass the slot on
                elif turn in queue:
                    queue.remove(turn)
                raise
        try:
            yield
        finally:
            self._release()

    def _release(self) -> None:
        for queue in self._waiting:
            while queue:
                turn = queue.popleft()
                if not turn.done():
                    turn.set_result(None)
                    return
        self.busy -= 1


# (endpoint URL, size) -> its Slots while a client holds them; a reload's new clients with another max_concurrent
# get new ones, the old clients finish on theirs.
_SLOTS: weakref.WeakValueDictionary[tuple[str, int], Slots] = weakref.WeakValueDictionary()


def endpoint_slots(url: str, size: int) -> Slots:
    """The process-wide Slots of the endpoint `url` with `size` places."""
    slots = _SLOTS.get((url, size))
    if slots is None:
        slots = _SLOTS[url, size] = Slots(size)
    return slots


class TeiClient:
    """Embeddings and rerank scores: batches of `batch_size`, at most `max_concurrent` requests per endpoint URL
    across all clients of the process (endpoint_slots), queries before background work."""

    def __init__(
        self,
        config: SemanticConfig,
        transport: httpx2.AsyncBaseTransport | None = None,
        *,
        embed_token: str | None = None,
        rerank_token: str | None = None,
    ):
        self.config = config
        # Each key is sent as Bearer to its own endpoint only; never logged or echoed.
        self._embed_token = embed_token
        self._rerank_token = rerank_token
        self._http = httpx2.AsyncClient(trust_env=False, transport=transport)
        self._slots = {
            "embed": endpoint_slots(config.embed_url, config.max_concurrent),
            "rerank": endpoint_slots(config.rerank_url, config.max_concurrent),
        }
        self._model: str | None = None

    async def model(self, timeout: float, *, background: bool = False) -> str:
        """The model part of the cache key, once per process: `embed_model`, else the server's answer to a probe."""
        if self._model is None:
            probe = self.config.embed_model or (await self._embed(["model probe"], _model_name, timeout, background))[0]
            self._model = probe
        return self._model

    async def embed(self, texts: list[str], timeout: float, *, background: bool = False) -> list[Vector]:
        """One vector per text, aligned to `texts`; the OpenAI embeddings API. Texts are cut to `embed_max_chars`.
        `background` (the wikis' fill): waits behind queries, and `timeout` holds per request, not for the queue."""
        return await self._embed(texts, _vectors, timeout, background)

    async def _embed(
        self, texts: list[str], parse: Callable[[Any, int], list], timeout: float, background: bool
    ) -> list:
        cut = self.config.embed_max_chars
        model = {"model": self.config.embed_model} if self.config.embed_model else {}

        def body(batch: list[str]) -> dict[str, Any]:
            return {**model, "input": [text[:cut] for text in batch]}

        headers = _bearer(self._embed_token)
        return await self._run("embed", self.config.embed_url, body, texts, parse, timeout, headers, background)

    async def rerank(self, query: str, texts: list[str], timeout: float) -> list[float]:
        """One score per text, aligned to `texts` (higher = more relevant); the Cohere/Jina rerank API.

        The API key goes into this request's header only: not into the client defaults, the URL or any message.
        """
        url, headers = self.config.rerank_url, _bearer(self._rerank_token)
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
        background: bool = False,
    ) -> list:
        """A query's `timeout` holds for the whole call, its wait for a slot included (someone waits for the answer);
        a background call's for each request once it has its slot (other wikis' batches may come first)."""
        size = self.config.batch_size
        batches = [texts[i : i + size] for i in range(0, len(texts), size)]

        async def post(batch: list[str]) -> list:
            async with self._slots[endpoint].hold(background), asyncio.timeout(timeout if background else None):
                response = await self._http.post(url, json=body(batch), headers=headers, timeout=timeout)
            response.raise_for_status()
            return parse(response.json(), len(batch))

        try:
            async with asyncio.timeout(None if background else timeout), asyncio.TaskGroup() as group:
                tasks = [group.create_task(post(batch)) for batch in batches]
        except Exception as exc:
            # repr: a TaskGroup's ExceptionGroup names its causes only there
            log.warning("tei %s failed: %s: %s", endpoint, type(exc).__name__, detail(repr(exc)))
            raise SemanticError(f"tei {endpoint} failed") from exc
        return [value for task in tasks for value in task.result()]

    async def close(self) -> None:
        await self._http.aclose()


def semantic_client(section: dict[str, Any], base: Path | None = None) -> TeiClient:
    """The client of a raw `[semantic]` section, with the server keys that are configured; errors start with
    "[semantic]". Each user (every wiki, memory_search_all) builds its own connections; the slots of an endpoint are
    shared (endpoint_slots). `base` is
    the directory of the config file: relative `*_token_file` paths count from it."""
    config = parse_section(SemanticConfig, section, "[semantic]")
    embed_token = optional_secret(section, "embed_token", "[semantic]", base)
    rerank_token = optional_secret(section, "rerank_token", "[semantic]", base)
    return TeiClient(config, embed_token=embed_token, rerank_token=rerank_token)
