"""The `[semantic]` section and its client: OpenAI-compatible embeddings (TEI, LiteLLM) and a Cohere/Jina reranker.

Shared by the wiki search (spec §9.3) and memory_search_all (§11a); knows no concrete source.
"""

from __future__ import annotations

import asyncio
import logging
import math
from array import array
from collections.abc import Callable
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

    embed_url: str = Field(
        pattern=r"^https?://\S+$",
        description="The full endpoint, posted to as given: TEI or LiteLLM `.../v1/embeddings`, OpenAI embeddings API.",
    )
    embed_model: str | None = Field(
        None,
        min_length=1,
        description="Sent as `model` in every embed request and the model part of the cache key; unset (TEI): the "
        "model the server reports for a probe, once per process.",
    )
    embed_token_env: str | None = Field(
        None,
        min_length=1,
        description="API key of the embedding server (LiteLLM); sent as Bearer to embed_url only, never to "
        "rerank_url.",
    )
    embed_token_file: str | None = Field(None, min_length=1)
    embed_max_chars: int = Field(
        8000,
        ge=20,
        description="Every text is cut to this before embedding: the OpenAI API cannot ask the server to truncate. "
        "8000 characters fit 8k-token models (bge-m3, text-embedding-3); lower it for a smaller context (512 tokens: "
        "about 1000).",
    )
    rerank_url: str = Field(
        pattern=r"^https?://\S+$",
        description="The full endpoint, posted to as given: llama-server or LiteLLM `.../v1/rerank`, Cohere/Jina API.",
    )
    rerank_model: str | None = Field(
        None,
        min_length=1,
        description="Sent as `model` in every rerank request: LiteLLM/vLLM route by it; unset for a single-model "
        "llama-server.",
    )
    rerank_token_env: str | None = Field(
        None,
        min_length=1,
        description="API key of the reranker (llama-server --api-key); sent as Bearer to rerank_url only, never to "
        "embed_url.",
    )
    rerank_token_file: str | None = Field(None, min_length=1)
    batch_size: int = Field(
        32, ge=1, le=256, description="= max_client_batch_size of TEI; the reranker gets the same chunks."
    )
    max_concurrent: int = Field(
        2, ge=1, le=16, description="Per endpoint and per client (each wiki, memory_search_all)."
    )
    query_timeout: PositiveDuration = Field(10.0, description="Each embed and rerank request of a wiki search.")
    index_timeout: PositiveDuration = Field(
        120.0, description="Each embed request (one chunk) while a wiki fills its index."
    )
    rerank_candidates: int = Field(
        20,
        ge=2,
        le=200,
        description="FTS top N/2 plus vector top N/2. Defaults sized for the current CPU reranker (~0.65 ms per "
        "token): 20 x 1000 chars ≈ 3 s. Raise both with a faster reranker.",
    )
    rerank_max_chars: int = Field(
        1000,
        ge=20,
        description="Each candidate text is cut to this length. Defaults sized for the current CPU reranker (~0.65 ms "
        "per token): 20 x 1000 chars ≈ 3 s. Raise both with a faster reranker.",
    )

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


class TeiClient:
    """Embeddings and rerank scores: batches of `batch_size`, `max_concurrent` requests per endpoint."""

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
        self._slots = {name: asyncio.Semaphore(config.max_concurrent) for name in ("embed", "rerank")}
        self._model: str | None = None

    async def model(self, timeout: float) -> str:
        """The model part of the cache key, once per process: `embed_model`, else the server's answer to a probe."""
        if self._model is None:
            self._model = self.config.embed_model or (await self._embed(["model probe"], _model_name, timeout))[0]
        return self._model

    async def embed(self, texts: list[str], timeout: float) -> list[Vector]:
        """One vector per text, aligned to `texts`; the OpenAI embeddings API. Texts are cut to `embed_max_chars`."""
        return await self._embed(texts, _vectors, timeout)

    async def _embed(self, texts: list[str], parse: Callable[[Any, int], list], timeout: float) -> list:
        cut = self.config.embed_max_chars
        model = {"model": self.config.embed_model} if self.config.embed_model else {}

        def body(batch: list[str]) -> dict[str, Any]:
            return {**model, "input": [text[:cut] for text in batch]}

        return await self._run("embed", self.config.embed_url, body, texts, parse, timeout, _bearer(self._embed_token))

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
            # repr: a TaskGroup's ExceptionGroup names its causes only there
            log.warning("tei %s failed: %s: %s", endpoint, type(exc).__name__, detail(repr(exc)))
            raise SemanticError(f"tei {endpoint} failed") from exc
        return [value for task in tasks for value in task.result()]

    async def close(self) -> None:
        await self._http.aclose()


def semantic_client(section: dict[str, Any], base: Path | None = None) -> TeiClient:
    """The client of a raw `[semantic]` section, with the server keys that are configured; errors start with
    "[semantic]". Each user (every wiki, memory_search_all) builds its own: own connections, own slots. `base` is
    the directory of the config file: relative `*_token_file` paths count from it."""
    config = parse_section(SemanticConfig, section, "[semantic]")
    embed_token = optional_secret(section, "embed_token", "[semantic]", base)
    rerank_token = optional_secret(section, "rerank_token", "[semantic]", base)
    return TeiClient(config, embed_token=embed_token, rerank_token=rerank_token)
