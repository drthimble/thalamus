"""Config model of a wiki source's resolved section (core.resolve): the source's own keys plus what its `[wikis.*]`
connection provides (`repo_url`, `branch`, `page_url`, `forge`). `[semantic]` lives in core.semantic."""

from __future__ import annotations

from typing import Any

from pydantic import Field, field_validator, model_validator

from thalamus.core.config import Duration, StrictModel, no_credentials
from thalamus.core.connections import branch_name
from thalamus.core.envelope import Trust
from thalamus.core.routing import PAGE_AUTHORS, STALE_AFTER
from thalamus.forges import ForgeName

# The purpose of a wiki that sets none, by its trust (default_purpose); hand-curated, a wiki's own purpose replaces it.
CURATED_PURPOSE = (
    "Authoritative, human-curated current facts. Check here first before stating any hard current fact. "
    + PAGE_AUTHORS
    + " "
    + STALE_AFTER
)
NOTES_PURPOSE = (
    "Notes kept without human review, mostly agent pages (`author: agent:<client>`): observations, working notes, "
    "intermediate results. Whoever the author, nothing here counts as reviewed: confirm on a person's page in a "
    "curated wiki or with the user before relying on it."
)


def fix_hint(name: str) -> str:
    """What an agent does about the findings of the wiki check: fix them with the wiki's write tool or tell the user."""
    return f"fix them with {name}_write if you have it (agent pages only), otherwise tell the user"


class ForgeConfig(StrictModel):
    """`forge = { type, api_url }`, derived from the connection: the forge that hosts the wiki and the repository's
    full API address."""

    type: ForgeName
    # Forgejo: https://<host>/api/v1/repos/<owner>/<repo>; GitLab: https://<host>/api/v4/projects/<owner>%2F<repo>;
    # GitHub: https://api.github.com/repos/<owner>/<repo>, Enterprise https://<host>/api/v3/repos/<owner>/<repo>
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
    # Optional: a public repo needs no token. With one the source has a writer and <name>_write; whether agents may
    # write, the wiki's _meta/wiki.toml says (settings.why_not: valid settings with agents = true).
    token_env: str | None = Field(None, min_length=1)
    token_file: str | None = Field(None, min_length=1)
    trust: Trust = Trust.CURATED
    pull_ttl: Duration = 300.0
    smoke_query: str = Field("ports", min_length=1)  # an empty query would make the smoke test vacuous
    # globs (PurePosixPath.full_match, where ** also matches no segment): not indexed, not listed, not writable.
    # Default: a path segment starting with "_" is infrastructure (_template.md, _meta/review.md, a/_Sidebar.md).
    ignore: list[str] = ["**/_*", "**/_*/**"]
    forge: ForgeConfig  # only `thalamus smoke` uses it: the rights of the token's user
    max_changes: int = Field(20, ge=1, le=100)  # changes per write call
    max_page_kb: int = Field(100, ge=1, le=1024)  # size of every changed page after the change

    _urls = field_validator("repo_url", "page_url")(no_credentials)
    _branch = field_validator("branch")(branch_name)

    @classmethod
    def default_purpose(cls, trust: Trust) -> str:
        """The purpose of a wiki that sets none (the source form's placeholder): curated facts, or else notes."""
        return CURATED_PURPOSE if trust is Trust.CURATED else NOTES_PURPOSE

    @model_validator(mode="before")
    @classmethod
    def _no_mode(cls, data: Any) -> Any:
        if isinstance(data, dict) and "mode" in data:  # the write modes before the page model
            raise ValueError("mode: removed: agents write agent pages when _meta/wiki.toml allows it")
        return data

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
