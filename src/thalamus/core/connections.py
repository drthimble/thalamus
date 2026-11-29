"""Connection sections `[wikis.*]`, `[hindsight.*]`, `[lightrag.*]` (spec §5.2): where a source's data lives and
how Thalamus reaches it. A wiki connection names its forge and its web page; the forge API address and the
prefix of page links are derived from `web_url` by the forge's rules (thalamus/forges/, as Spine's
spine/wiki/forges/), the clone address too (clone_url), so both tools read one `[wikis.<name>]` block the same
way."""

from __future__ import annotations

import re
from urllib.parse import quote

from pydantic import Field, field_validator, model_validator

from thalamus.core.config import StrictModel, no_credentials
from thalamus.forges import ForgeName, forge_urls


def clone_url(web_url: str) -> str:
    """What both apps clone, fetch and push: the repository's page + ".git", the https form Forgejo, GitLab and
    GitHub give (spec plan 20 §5.1). Spine derives it by the same rule."""
    return f"{web_url}.git"


_BAD_REF_CHARS = re.compile(r"[\x00-\x20\x7f~^:?*\[\\]")


def branch_name(value: str) -> str:
    """Field validator for a branch: what git takes as a branch name (git check-ref-format --branch), as in Spine:
    no component that is empty or starts with "." or ends with ".lock", no "..", "@{" or character of
    _BAD_REF_CHARS, no "." at the end, no "-" at the start, not "@" or "HEAD"."""
    if (
        value in ("", "@", "HEAD")
        or value.startswith("-")
        or value.endswith(".")
        or ".." in value
        or "@{" in value
        or _BAD_REF_CHARS.search(value)
        or not all(part and not part.startswith(".") and not part.endswith(".lock") for part in value.split("/"))
    ):
        raise ValueError(f"{value!r} is not a branch name")
    return value


def hindsight_mcp_url(url: str, bank: str) -> str:
    """The bank-scoped MCP endpoint of a Hindsight server: one connection serves every bank."""
    return f"{url.rstrip('/')}/mcp/{quote(bank, safe='')}/"


class WikiConnection(StrictModel):
    """`[wikis.<name>]`: a wiki repository on a forge."""

    web_url: str  # the repository's page on the forge; API address, page links and clone_url derive from it
    forge: ForgeName
    branch: str = "main"
    token_env: str | None = Field(None, min_length=1)  # optional: a public repo needs no token
    token_file: str | None = Field(None, min_length=1)
    description: str | None = None

    _web_url = field_validator("web_url")(no_credentials)
    _branch = field_validator("branch")(branch_name)

    @model_validator(mode="after")
    def _web_url_fits_forge(self) -> WikiConnection:
        forge_urls(self.forge, self.web_url, self.branch)
        return self


class HindsightConnection(StrictModel):
    """`[hindsight.<name>]`: a Hindsight server; each source picks its bank."""

    url: str = Field(pattern=r"^https?://")  # server base, e.g. http://hindsight:8888
    token_env: str | None = Field(None, min_length=1)
    token_file: str | None = Field(None, min_length=1)

    _url = field_validator("url")(no_credentials)


class LightRagConnection(StrictModel):
    """`[lightrag.<name>]`: a LightRAG server."""

    url: str = Field(pattern=r"^https?://")  # API base, e.g. http://lightrag:9621
    token_env: str | None = Field(None, min_length=1)  # X-API-Key; optional: a LightRAG without one is open
    token_file: str | None = Field(None, min_length=1)

    _url = field_validator("url")(no_credentials)


# Connection section -> its model, and -> the key by which a source section names a connection of that kind.
CONNECTION_KINDS: dict[str, type[StrictModel]] = {
    "wikis": WikiConnection,
    "hindsight": HindsightConnection,
    "lightrag": LightRagConnection,
}
SOURCE_KEY = {"wikis": "wiki", "hindsight": "hindsight", "lightrag": "lightrag"}
