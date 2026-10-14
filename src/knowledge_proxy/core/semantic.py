"""The `[semantic]` section and its client: TEI embeddings and a Cohere/Jina reranker.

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
    """The `[semantic]` section: TEI embeddings plus a Cohere/Jina reranker (llama.cpp, or vLLM behind LiteLLM)."""

    embed_url: str = Field(pattern=r"^https?://\S+$")  # TEI: /embed and /info
    # The full endpoint, posted to as given: llama-server or LiteLLM `.../v1/rerank`, Cohere/Jina API.
    rerank_url: str = Field(pattern=r"^https?://\S+$")
    # Sent as `model` in every rerank request: LiteLLM/vLLM route by it; unset for a single-model llama-server.
    rerank_model: str | None = Field(None, min_length=1)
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
        url = self.config.rerank_url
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


def semantic_client(section: dict[str, Any]) -> TeiClient:
    """The client of a raw `[semantic]` section, with its rerank key if one is configured; errors start with
    "[semantic]". Each user (every wiki, memory_search_all) builds its own: own connections, own slots."""
    config = parse_section(SemanticConfig, section, "[semantic]")
    token = None
    if config.rerank_token_env or config.rerank_token_file:
        token = section_secret(section, "rerank_token", "[semantic]")
    return TeiClient(config, rerank_token=token)
