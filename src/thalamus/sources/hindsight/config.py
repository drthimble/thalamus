"""Config model of a Hindsight source's resolved section (core.resolve): the source's own keys plus the bank-scoped
`url` and the token pair of its `[hindsight.*]` connection."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator

from thalamus.core.config import PositiveDuration, StrictModel, no_credentials
from thalamus.core.envelope import Trust

# The purpose of a source that sets none; hand-curated, a source's own purpose replaces it.
DEFAULT_PURPOSE = (
    "Long-term memory distilled from AI chats (user and agents): past decisions, design discussions, experience, "
    "preferences. Experience, not current truth: older discussions may be outdated, so cross-check hard current facts "
    "in a curated source; for past context and decisions this memory wins. Start with its explore tool; use recall "
    "for specifics and reflect for analysis."
)


class ExploreConfig(StrictModel):
    reflect_budget: Literal["low", "mid"] = Field("low", description="Hindsight budget of the orienting reflect.")
    reflect_max_tokens: int = Field(800, description="Token limit of the orienting reflect's answer.")
    max_followups: int = Field(3, ge=0, le=5, description="Most follow-up recalls the reflect may suggest.")
    followup_budget: Literal["low", "mid", "high"] = Field(
        "mid", description="Hindsight budget of each follow-up recall."
    )
    prefer_observations: bool = Field(  # the overview: world facts an observation already restates are left out
        True, description="Leave out world facts that an observation already restates."
    )
    timeout: PositiveDuration = Field(
        90.0,
        description=(
            "Time limit of the orienting reflect of an explore; its follow-up recalls use the source's timeout."
        ),
    )


class HindsightConfig(StrictModel):
    purpose: str = Field(DEFAULT_PURPOSE, min_length=1)
    url: str = Field(pattern=r"^https?://")  # bank-scoped MCP endpoint, e.g. http://hindsight:8888/mcp/knowledge/
    token_env: str | None = None  # optional: Spine allows a Hindsight without a token
    token_file: str | None = None
    trust: Trust = Trust.CONVERSATIONAL
    smoke_query: str = Field(
        "Which projects are currently active?", description="Recall query the smoke test runs against the bank."
    )
    # recalls, the pages tools, the contract check (reflects: reflect_timeout, explore.timeout); a recall took ~30 s
    # with a CPU reranker, 1.6-2.0 s on 2026-10-14
    timeout: PositiveDuration = Field(
        60.0, description="Time limit of recalls, the pages tools and the contract check."
    )
    reflect_timeout: PositiveDuration = Field(120.0, description="Time limit of a reflect.")
    sources_max_tokens: int = Field(  # recall with sources: size limit of the source facts
        4096, ge=1, description="Token limit of the source facts that a recall with sources returns."
    )
    drift_check_interval: PositiveDuration = Field(
        3600.0, description="How often at most the source checks that Hindsight's tools still match."
    )
    explore: ExploreConfig = Field(default_factory=ExploreConfig)

    _url = field_validator("url")(no_credentials)

    @classmethod
    def default_purpose(cls, trust: Trust) -> str:
        """The purpose of a source that sets none (the source form's placeholder): the same for every trust."""
        return DEFAULT_PURPOSE
