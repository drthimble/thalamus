"""Config model of a `[sources.<name>]` section with `type = "hindsight"`."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from knowledge_proxy.core.config import Duration, StrictModel
from knowledge_proxy.core.envelope import Trust

PositiveDuration = Annotated[Duration, Field(gt=0)]  # 0 would disable timeouts / spin the drift loop


class ExploreConfig(StrictModel):
    reflect_budget: Literal["low", "mid"] = "low"
    reflect_max_tokens: int = 800
    max_followups: int = Field(3, ge=0, le=5)
    followup_budget: Literal["low", "mid", "high"] = "mid"
    timeout: PositiveDuration = 90.0


class HindsightConfig(StrictModel):
    type: Literal["hindsight"]
    purpose: str
    url: str = Field(pattern=r"^https?://")  # bank-scoped MCP endpoint, e.g. http://hindsight:8888/mcp/knowledge/
    token_env: str | None = None
    token_file: str | None = None
    trust: Trust = Trust.CONVERSATIONAL
    smoke_query: str = "Which projects are currently active?"
    timeout: PositiveDuration = 60.0  # per recall call; recall takes ~30 s on the current CPU reranker
    reflect_timeout: PositiveDuration = 120.0
    drift_check_interval: PositiveDuration = 3600.0
    explore: ExploreConfig = Field(default_factory=ExploreConfig)
