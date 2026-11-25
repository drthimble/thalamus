"""Config model of a Hindsight source's resolved section (core.resolve): the source's own keys plus the bank-scoped
`url` and the token pair of its `[hindsight.*]` connection."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator

from knowledge_proxy.core.config import PositiveDuration, StrictModel, no_credentials
from knowledge_proxy.core.envelope import Trust


class ExploreConfig(StrictModel):
    reflect_budget: Literal["low", "mid"] = "low"
    reflect_max_tokens: int = 800
    max_followups: int = Field(3, ge=0, le=5)
    followup_budget: Literal["low", "mid", "high"] = "mid"
    prefer_observations: bool = True  # the overview: world facts an observation already restates are left out
    timeout: PositiveDuration = 90.0


class HindsightConfig(StrictModel):
    purpose: str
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
    drift_check_interval: PositiveDuration = 3600.0
    explore: ExploreConfig = Field(default_factory=ExploreConfig)

    _url = field_validator("url")(no_credentials)
