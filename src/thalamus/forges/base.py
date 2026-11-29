"""What the forges share: their protocol, the names of the known forges, the HTTP client and the pieces of the
rights check and of the address rules."""

from __future__ import annotations

from typing import ClassVar, Literal, Protocol

import httpx2

from thalamus.core.privacy import detail
from thalamus.core.source import one_line

TIMEOUT = 15.0

# The known forges: the values of a connection's `forge` and of a wiki-schema.toml's `anchors` (a forge's anchor
# rule has the forge's name). Kept equal to the keys of FORGES by a test.
ForgeName = Literal["forgejo", "gitlab", "github"]

# As in Spine: the host is a name or an IPv6 address in [], with an optional port; names use the characters the
# forges allow ([0-9], not \d, which takes any Unicode digit).
HOST = r"(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\])(?::[0-9]+)?"
NAME_PART = r"[A-Za-z0-9_.-]+"

ADMIN_WARNING = "the token's user has admin rights on the repository; use a bot user without admin"
CANNOT_PUSH = "the token's user cannot push to the repository"


class Forge(Protocol):
    """A forge hosting a wiki repository. The static parts work on addresses alone (config, links, anchors); an
    instance talks to the repository's API."""

    NAME: ClassVar[str]  # the forge as the pages name it

    @staticmethod
    def api_of(web_url: str) -> str:
        """The repository's API address of the repository page `web_url`; a ValueError that never repeats the value
        (it might hold credentials) for any other address."""
        ...

    @staticmethod
    def page_prefix(web_url: str, ref: str) -> str:
        """The web address a page's quoted path is appended to, on the branch `ref` (quoted already)."""
        ...

    @staticmethod
    def slug(text: str) -> str:
        """The anchor the forge gives a heading `text`, before the count of repeats (-1, -2, …)."""
        ...

    def __init__(self, api_url: str, token: str | None, transport: httpx2.AsyncBaseTransport | None = None): ...

    async def open_pr(self, branch: str, base: str, title: str, body: str) -> str:
        """Open a pull request from `branch` into `base` and return its web URL; SourceError on failure."""
        ...

    async def check(self) -> tuple[list[str], list[str]]:
        """(errors, warnings) about the rights of the token's user on the repository, for `thalamus smoke`.
        Never raises.

        The token's own scope (e.g. write:repository) shows only on a real push."""
        ...


def describe(exc: Exception) -> str:
    """For the log: the failure's class, or the status of an HTTP error, and with `[server] log_queries` its text or
    the start of the forge's answer on one line (never the request)."""
    if isinstance(exc, httpx2.HTTPStatusError):
        return f"HTTP {exc.response.status_code}: {detail(one_line(exc.response.text))}"
    return f"{type(exc).__name__}: {detail(exc)}"


def client(headers: dict[str, str], transport: httpx2.AsyncBaseTransport | None) -> httpx2.AsyncClient:
    """The HTTP client of one forge call. No redirects: the token must never follow one to another host; no proxy
    settings from the environment."""
    return httpx2.AsyncClient(
        headers=headers, timeout=TIMEOUT, follow_redirects=False, trust_env=False, transport=transport
    )


def unusable(exc: Exception) -> list[str]:
    """The error of a rights check whose forge API could not be used."""
    hint = "check the wiki connection's forge and web_url, and the token"
    return [f"forge API not usable ({type(exc).__name__}); {hint}"]


def rights(push: object, admin: object) -> tuple[list[str], list[str]]:
    """(errors, warnings) of a rights check from the user's right to push and admin right."""
    return ([] if push is True else [CANNOT_PUSH]), ([ADMIN_WARNING] if admin else [])


def bad_address(what: str) -> ValueError:
    """The ValueError of a web_url that is not the forge's repository address `what`; never the value."""
    return ValueError(f"web_url must be the {what} (no credentials, no '.git', no '/' at the end)")
