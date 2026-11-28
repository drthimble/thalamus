"""Connection sections `[wikis.*]`, `[hindsight.*]`, `[lightrag.*]` (spec §5.2): where a source's data lives and
how Thalamus reaches it. A wiki connection names its forge and its web page; the forge API address and the
prefix of page links are derived from `web_url` by Spine's rules (spine/wiki/forge.py), the clone address too
(clone_url), so both tools read one `[wikis.<name>]` block the same way."""

from __future__ import annotations

import re
from typing import Literal
from urllib.parse import quote

from pydantic import Field, field_validator, model_validator

from thalamus.core.config import StrictModel, no_credentials

# As in Spine: the host is a name or an IPv6 address in [], with an optional port; names use the characters
# Forgejo and GitLab allow ([0-9], not \d, which takes any Unicode digit).
_HOST = r"(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\])(?::[0-9]+)?"
_NAME = r"[A-Za-z0-9_.-]+"
_FORGEJO_URL = re.compile(rf"(https?)://({_HOST})/({_NAME})/({_NAME})")  # exactly owner/repo
_GITLAB_URL = re.compile(rf"(https?)://({_HOST})/({_NAME}(?:/{_NAME})+)")  # group[/subgroup…]/project
_FORGES = ("forgejo", "gitlab")


def _forgejo_api(web_url: str) -> str:
    match = _FORGEJO_URL.fullmatch(web_url)
    # "." and ".." would make the API address climb out of /repos/.
    if match is None or match.group(4).endswith(".git") or {match.group(3), match.group(4)} & {".", ".."}:
        raise ValueError(
            "web_url must be the repository's address http(s)://host/owner/repo "
            "(no credentials, no '.git', no '/' at the end)"
        )
    scheme, host, owner, repo = match.groups()
    return f"{scheme}://{host}/api/v1/repos/{owner}/{repo}"


def _gitlab_api(web_url: str) -> str:
    match = _GITLAB_URL.fullmatch(web_url)
    # "." and ".." are no names; GitLab reserves "-" for its own pages (/-/blob/…).
    if match is None or match.group(3).endswith(".git") or set(match.group(3).split("/")) & {".", "..", "-"}:
        raise ValueError(
            "web_url must be the project's address http(s)://host/group[/subgroup…]/project "
            "(no credentials, no '.git', no '/' at the end)"
        )
    scheme, host, path = match.groups()
    return f"{scheme}://{host}/api/v4/projects/{quote(path, safe='')}"


def forge_urls(forge: str, web_url: str, branch: str) -> tuple[str, str]:
    """(api_url, page_prefix) of a wiki's repository page `web_url` on `forge`: the repository's API address and
    the web address that a page's quoted path is appended to. Anything but the forge's repository address is a
    ValueError whose message never repeats the value, which might hold credentials."""
    ref = quote(branch, safe="/")
    if forge == "forgejo":
        return _forgejo_api(web_url), f"{web_url}/src/branch/{ref}/"
    if forge == "gitlab":
        return _gitlab_api(web_url), f"{web_url}/-/blob/{ref}/"
    raise ValueError(f"unknown forge; known: {list(_FORGES)}")


def clone_url(web_url: str) -> str:
    """What both apps clone, fetch and push: the repository's page + ".git", the https form Forgejo and GitLab give
    (spec plan 20 §5.1). Spine derives it by the same rule."""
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
    forge: Literal["forgejo", "gitlab"]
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
