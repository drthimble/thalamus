"""Config model of a Hindsight source's resolved section (core.resolve): the source's own keys plus the bank-scoped
`url` and the token pair of its `[hindsight.*]` connection."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator

from thalamus.core.config import PositiveDuration, StrictModel, no_credentials
from thalamus.core.envelope import Trust
from thalamus.core.routing import NEWER_WINS

# The purpose of a source that sets none; hand-curated, a source's own purpose replaces it.
DEFAULT_PURPOSE = (
    "Long-term memory distilled from AI chats (user and agents): past decisions, design discussions, experience, "
    "preferences. Experience, not current truth: older discussions may be outdated, so cross-check hard current facts "
    "on a person's pages in a curated wiki; for past context and decisions this memory wins. Start with its explore "
    "tool; use recall for specifics and reflect for analysis. " + NEWER_WINS
)


class ExploreConfig(StrictModel):
    reflect_budget: Literal["low", "mid"] = "low"
    reflect_max_tokens: int = 800
    max_followups: int = Field(3, ge=0, le=5)
    followup_budget: Literal["low", "mid", "high"] = "mid"
    prefer_observations: bool = True  # the overview: world facts an observation already restates are left out
    timeout: PositiveDuration = 90.0


class HindsightConfig(StrictModel):
    purpose: str = Field(DEFAULT_PURPOSE, min_length=1)
    url: str = Field(pattern=r"^https?://")  # bank-scoped MCP endpoint, e.g. http://hindsight:8888/mcp/knowledge/
    token_env: str | None = None  # optional: Spine allows a Hindsight without a token
    token_file: str | None = None
    trust: Trust = Trust.CONVERSATIONAL
    smoke_query: str = "Which projects are currently active?"
    # recalls, the pages tools, the contract check (reflects: reflect_timeout, explore.timeout); a recall took ~30 s
    # with a CPU reranker, 1.6-2.0 s on 2026-10-14
    timeout: PositiveDuration = 60.0
    reflect_timeout: PositiveDuration = 120.0
    sources_max_tokens: int = Field(4096, ge=1)  # recall with sources: size limit of the source facts
    # recall and explore: below this best reranker score (0-1) the result says that probably nothing fits; 0 = never.
    # bge-reranker-v2-m3 on 2026-12-30, 90 recalls: 44 of 45 off-topic questions stayed below 0.1, those on topic
    # scored 0.33 or more.
    weak_below: float = Field(0.1, ge=0, le=1)
    drift_check_interval: PositiveDuration = 3600.0
    explore: ExploreConfig = Field(default_factory=ExploreConfig)

    _url = field_validator("url")(no_credentials)

    @classmethod
    def default_purpose(cls, trust: Trust) -> str:
        """The purpose of a source that sets none (the source form's placeholder): the same for every trust."""
        return DEFAULT_PURPOSE
