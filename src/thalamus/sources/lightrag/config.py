"""Config model of a LightRAG source's resolved section (core.resolve): the source's own keys plus the `url` and
the token pair of its `[lightrag.*]` connection."""

from __future__ import annotations

from pydantic import Field, field_validator

from thalamus.core.config import PositiveDuration, StrictModel, no_credentials
from thalamus.core.envelope import Trust

# The purpose of a source that sets none; hand-curated, a source's own purpose replaces it.
DEFAULT_PURPOSE = (
    "Stored documents to look things up in: search them for passages, ask a question answered from them, or list "
    "what is stored."
)


class LightRagConfig(StrictModel):
    purpose: str = Field(DEFAULT_PURPOSE, min_length=1)
    url: str = Field(pattern=r"^https?://")  # API base, e.g. http://lightrag:9621
    token_env: str | None = None  # X-API-Key; optional: a LightRAG without LIGHTRAG_API_KEY is open
    token_file: str | None = None
    workspace: str | None = Field(None, pattern=r"^[A-Za-z0-9_]{1,64}$")  # header LIGHTRAG-WORKSPACE
    trust: Trust = Trust.SELECTED
    timeout: PositiveDuration = Field(  # search, documents, contract (measured 0.7-5.6 s)
        30.0, description="Time limit of searches, document lists and the contract check."
    )
    ask_timeout: PositiveDuration = Field(  # ask: LightRAG's own LLM answers (measured 39 s)
        120.0, description="Time limit of a question that LightRAG's own LLM answers."
    )
    max_tokens: int = Field(  # default budget of <name>_search
        8000, ge=1, le=30000, description="Default token budget of a search result."
    )
    smoke_query: str = Field(  # runs as mode naive: no LLM
        "overview", min_length=3, description="Search query the smoke test runs; it must find something."
    )
    drift_check_interval: PositiveDuration = Field(
        3600.0, description="How often at most the source checks that LightRAG's API still matches."
    )

    _url = field_validator("url")(no_credentials)

    @classmethod
    def default_purpose(cls, trust: Trust) -> str:
        """The purpose of a source that sets none (the source form's placeholder): the same for every trust."""
        return DEFAULT_PURPOSE
