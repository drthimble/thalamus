"""Config model of a wiki source's resolved section (core.resolve): the source's own keys plus what its `[wikis.*]`
connection provides (`repo_url`, `branch`, `page_url`, `forge`). `[semantic]` lives in core.semantic."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from thalamus.core.config import Duration, StrictModel, no_credentials
from thalamus.core.connections import branch_name
from thalamus.core.envelope import Trust
from thalamus.sources.wiki.forge import FORGES

WRITE_TOOLS = {"pr_only": "propose", "direct_write": "write"}  # the write tool <name>_<tool> of each write mode
# The purpose of a wiki that sets none, by its trust (default_purpose); hand-curated, a wiki's own purpose replaces it.
CURATED_PURPOSE = (
    "Authoritative, human-curated current facts. Check here first before stating any hard current fact; on conflict "
    "with conversational memory this wiki wins. Pages marked draft are incomplete: say so and never fill gaps by "
    "inventing. `updated` is the date of a page's last review: facts older than a year may be outdated, say so."
)
NOTES_PURPOSE = (
    "Notes written without human review: observations, working notes, intermediate results. Unverified: confirm in "
    "a curated source or with the user before relying on it."
)


def fix_hint(name: str, mode: str) -> str:
    """What an agent does about the findings of the wiki check: fix them with the wiki's write tool or tell the user."""
    tool = WRITE_TOOLS.get(mode)
    return f"fix them with {name}_{tool} if you have it, otherwise tell the user" if tool else "tell the user"


class ForgeConfig(StrictModel):
    """`forge = { type, api_url }`, derived from the connection: the forge that hosts the wiki and the repository's
    full API address. Only types in FORGES open pull requests."""

    type: Literal["forgejo", "gitlab"]
    # Forgejo: https://<host>/api/v1/repos/<owner>/<repo>; GitLab: https://<host>/api/v4/projects/<owner>%2F<repo>
    api_url: str = Field(pattern=r"^https?://\S+$")

    _api_url = field_validator("api_url")(no_credentials)

    @field_validator("api_url")
    @classmethod
    def _no_query(cls, value: str) -> str:
        # api_url is logged on every failure and gets "/pulls" appended; a query would leak and break the request.
        if "?" in value or "#" in value:
            raise ValueError("api_url must not contain a query or fragment")
        return value


class WikiConfig(StrictModel):
    purpose: str = Field(min_length=1)  # unset: default_purpose of its trust
    repo_url: str = Field(pattern=r"^(https?|file)://\S+$")  # file:// for tests
    page_url: str = Field(pattern=r"^https?://\S+$")  # page URL = page_url + quoted path
    branch: str = "main"  # from the connection, by its rule
    token_env: str | None = Field(None, min_length=1)  # optional without mode: a public repo needs no token
    token_file: str | None = Field(None, min_length=1)
    trust: Trust = Trust.CURATED
    pull_ttl: Duration = Field(
        300.0,
        description="How long the fetched repository stays current before a call fetches it again; 0 = fetch before "
        "every call.",
    )
    smoke_query: str = Field(  # an empty query would make the smoke test vacuous
        "ports", min_length=1, description="Search query the smoke test runs; it must find at least one page."
    )
    # globs (PurePosixPath.full_match, where ** also matches no segment): not indexed, not listed, not writable.
    # Default: a path segment starting with "_" is infrastructure (_template.md, _meta/review.md, a/_Sidebar.md).
    ignore: list[str] = Field(
        ["**/_*", "**/_*/**"], description="Glob patterns of pages that are not indexed, listed or writable."
    )
    # Write tools (spec §9.6): pr_only opens pull requests, direct_write commits to `branch` of an agent wiki.
    mode: Literal["read", "pr_only", "direct_write"] = "read"
    forge: ForgeConfig  # pr_only opens its pull requests there; for direct_write only `thalamus smoke` uses it
    max_changes: int = Field(  # changes per write call
        20, ge=1, le=100, description="Largest number of page changes in one write call."
    )
    max_page_kb: int = Field(  # size of every changed page after the change
        100, ge=1, le=1024, description="Largest size in KB of a changed page after the change."
    )

    _urls = field_validator("repo_url", "page_url")(no_credentials)
    _branch = field_validator("branch")(branch_name)

    @classmethod
    def default_purpose(cls, trust: Trust) -> str:
        """The purpose of a wiki that sets none (the source form's placeholder): curated facts, or else notes."""
        return CURATED_PURPOSE if trust is Trust.CURATED else NOTES_PURPOSE

    @model_validator(mode="before")
    @classmethod
    def _purpose_by_trust(cls, data: Any) -> Any:
        if not isinstance(data, dict) or "purpose" in data:
            return data
        try:
            trust = Trust(data.get("trust", Trust.CURATED))
        except ValueError:  # the trust's own error follows
            trust = Trust.CURATED
        return {**data, "purpose": cls.default_purpose(trust)}

    @model_validator(mode="after")
    def _write_mode_rules(self) -> WikiConfig:
        if self.mode == "read":
            return self
        if not (self.token_env or self.token_file):
            raise ValueError(f"mode {self.mode!r} needs token_env or token_file (a token with write access)")
        if self.mode == "pr_only" and self.forge.type not in FORGES:
            raise ValueError(f"pr_only needs a forge that opens pull requests ({', '.join(sorted(FORGES))})")
        if self.mode == "direct_write" and self.trust.rank < Trust.UNVERIFIED.rank:
            raise ValueError("mode 'direct_write' needs trust 'unverified' or 'external': nobody reviews the writes")
        return self
