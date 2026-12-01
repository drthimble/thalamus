"""The `[experimental.systemone_proxy]` section."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit

from pydantic import Field, field_validator

from thalamus.core.config import (
    PositiveDuration,
    StrictModel,
    no_credentials,
    optional_secret,
    parse_section,
    valid_name,
)

WHERE = "[experimental.systemone_proxy]"
TokenHash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]  # the hash printed by `thalamus token new`


class SystemOneProxyConfig(StrictModel):
    upstream_url: str = Field(pattern=r"^https?://\S+$")  # the base; /v1/systemone is appended
    upstream_token_env: str | None = Field(None, min_length=1)
    upstream_token_file: str | None = Field(None, min_length=1)
    upstream_model: str = Field(min_length=1)  # replaces the `model` the client sends
    max_questions: int = Field(60, ge=1, le=1000)  # questions per upstream request; more are split
    max_parallel: int = Field(4, ge=1, le=16)  # upstream requests at once for one split request
    timeout: PositiveDuration = 60.0  # per upstream request
    clients: dict[str, TokenHash] = Field(min_length=1)  # client name -> token hash; only these may call

    _url = field_validator("upstream_url")(no_credentials)

    @field_validator("upstream_url")
    @classmethod
    def _base_only(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.query or parts.fragment or "?" in value or "#" in value:
            raise ValueError("the base URL only, without ?query or #fragment (tokens go in upstream_token_*)")
        return value

    @field_validator("clients")
    @classmethod
    def _names(cls, value: dict[str, str]) -> dict[str, str]:
        bad = [name for name in value if not valid_name(name)]
        if bad:
            raise ValueError(f"client names must match [a-z][a-z0-9_]{{0,39}}: {', '.join(map(repr, bad))}")
        if len(set(value.values())) < len(value):
            raise ValueError("two clients share a token hash: give each its own token")
        return value


@dataclass(frozen=True)
class ProxySettings:
    config: SystemOneProxyConfig
    upstream_token: str | None

    @property
    def endpoint(self) -> str:
        return self.config.upstream_url.rstrip("/") + "/v1/systemone"


def proxy_settings(section: Any, base: Path | None = None) -> ProxySettings:
    """The settings of a raw section; ConfigError starting with WHERE. `base` is the config file's directory: a
    relative `upstream_token_file` counts from it."""
    config = parse_section(SystemOneProxyConfig, section, WHERE)
    return ProxySettings(config, optional_secret(section, "upstream_token", WHERE, base))
