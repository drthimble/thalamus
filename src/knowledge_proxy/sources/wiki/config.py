"""Config model of a `[sources.<name>]` section with `type = "wiki"` (`[semantic]` lives in core.semantic)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator, model_validator

from knowledge_proxy.core.config import Duration, StrictModel, no_credentials
from knowledge_proxy.core.envelope import Trust
from knowledge_proxy.sources.wiki.forge import FORGES

WRITE_TOOLS = {"pr_only": "propose", "direct_write": "write"}  # the write tool <name>_<tool> of each write mode


def fix_hint(name: str, mode: str) -> str:
    """What an agent does about the findings of the wiki check: fix them with the wiki's write tool or tell the user."""
    tool = WRITE_TOOLS.get(mode)
    return f"fix them with {name}_{tool} if you have it, otherwise tell the user" if tool else "tell the user"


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

    _api_url = field_validator("api_url")(no_credentials)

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

    _urls = field_validator("repo_url", "web_url")(no_credentials)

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
