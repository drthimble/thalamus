"""Config models: a `[sources.<name>]` section with `type = "wiki"` and the optional top-level `[semantic]`."""

from __future__ import annotations

from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator

from knowledge_proxy.core.config import Duration, PositiveDuration, StrictModel
from knowledge_proxy.core.envelope import Trust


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


class WikiConfig(StrictModel):
    type: Literal["wiki"]
    purpose: str
    repo_url: str = Field(pattern=r"^(https?|file)://\S+$")  # file:// for tests
    web_url: str = Field(pattern=r"^https?://\S+$")  # page URL = web_url + quoted path
    branch: str = Field("main", pattern=r"^[A-Za-z0-9._][A-Za-z0-9._/-]*$")
    token_env: str | None = Field(None, min_length=1)  # optional: a public repo needs no token
    token_file: str | None = Field(None, min_length=1)
    trust: Trust = Trust.CURATED
    pull_ttl: Duration = 300.0  # 0 = fetch before every call
    smoke_query: str = Field("ports", min_length=1)  # an empty query would make the smoke test vacuous
    ignore: list[str] = ["_*.md", "**/_*.md"]  # globs (PurePosixPath.full_match): not indexed, not listed

    @field_validator("repo_url", "web_url")
    @classmethod
    def _no_credentials(cls, value: str) -> str:
        # The token belongs in token_env/token_file; a URL ends up in git argv, .git/config, logs and client output.
        parts = urlsplit(value)
        if parts.username or parts.password:
            raise ValueError("put credentials in token_env or token_file, not in the URL")
        return value
