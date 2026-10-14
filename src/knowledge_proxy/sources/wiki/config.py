"""Config model of a `[sources.<name>]` section with `type = "wiki"` (`[semantic]` lives in core.semantic)."""

from __future__ import annotations

from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator

from knowledge_proxy.core.config import Duration, StrictModel
from knowledge_proxy.core.envelope import Trust
from knowledge_proxy.sources.wiki.forge import FORGES


def _no_credentials(value: str) -> str:
    # Tokens belong in token_env/token_file; a URL ends up in git argv, .git/config, logs and client output.
    parts = urlsplit(value)
    if parts.username or parts.password:
        raise ValueError("put credentials in token_env or token_file, not in the URL")
    # `https:///tok@host/x` has no netloc for urlsplit, but git and curl read `tok@host` as userinfo.
    if parts.scheme != "file" and not parts.hostname:
        raise ValueError("the URL needs a host")
    return value


class ForgeConfig(StrictModel):
    """`forge = { type, api_url }`: where pull requests are opened. api_url is the repository's full API address."""

    type: str
    api_url: str = Field(pattern=r"^https?://\S+$")  # Forgejo: https://<host>/api/v1/repos/<owner>/<repo>

    @field_validator("type")
    @classmethod
    def _known(cls, value: str) -> str:
        if value not in FORGES:
            raise ValueError(f"unknown forge type; known: {sorted(FORGES)}")
        return value

    _api_url = field_validator("api_url")(_no_credentials)

    @field_validator("api_url")
    @classmethod
    def _no_query(cls, value: str) -> str:
        # api_url is logged on every failure and gets "/pulls" appended; a query would leak and break the request.
        if "?" in value or "#" in value:
            raise ValueError("api_url must not contain a query or fragment")
        return value


class WikiConfig(StrictModel):
    type: Literal["wiki"]
    purpose: str
    repo_url: str = Field(pattern=r"^(https?|file)://\S+$")  # file:// for tests
    web_url: str = Field(pattern=r"^https?://\S+$")  # page URL = web_url + quoted path
    branch: str = Field("main", pattern=r"^[A-Za-z0-9._][A-Za-z0-9._/-]*$")
    token_env: str | None = Field(None, min_length=1)  # optional without mode: a public repo needs no token
    token_file: str | None = Field(None, min_length=1)
    trust: Trust = Trust.CURATED
    pull_ttl: Duration = 300.0  # 0 = fetch before every call
    smoke_query: str = Field("ports", min_length=1)  # an empty query would make the smoke test vacuous
    ignore: list[str] = ["_*.md", "**/_*.md"]  # globs (PurePosixPath.full_match): not indexed, not listed, not writable
    # Write tools (spec §9.6): pr_only opens pull requests, direct_write commits to `branch` of an agent wiki.
    mode: Literal["read", "pr_only", "direct_write"] = "read"
    forge: ForgeConfig | None = None  # required for pr_only; for direct_write only `kp smoke` uses it
    max_changes: int = Field(20, ge=1, le=100)  # changes per write call
    max_page_kb: int = Field(100, ge=1, le=1024)  # size of every changed page after the change

    _urls = field_validator("repo_url", "web_url")(_no_credentials)

    @model_validator(mode="after")
    def _write_mode_rules(self) -> WikiConfig:
        if self.mode == "read":
            if self.forge is not None:
                raise ValueError("'forge' needs mode 'pr_only' or 'direct_write'")
            return self
        if not (self.token_env or self.token_file):
            raise ValueError(f"mode {self.mode!r} needs token_env or token_file (a token with write access)")
        if self.mode == "pr_only" and self.forge is None:
            raise ValueError("mode 'pr_only' needs 'forge' (where pull requests are opened)")
        if self.mode == "direct_write" and self.trust.rank < Trust.UNVERIFIED.rank:
            raise ValueError("mode 'direct_write' needs trust 'unverified' or 'external': nobody reviews the writes")
        return self
