"""GitHub (github.com and GitHub Enterprise Server): address http(s)://host/owner/repo, API
https://api.github.com/repos/owner/repo on github.com and <scheme>://host/api/v3/repos/owner/repo on a server of
one's own, token in `Authorization: Bearer …`."""

from __future__ import annotations

import asyncio
import logging
import re

import httpx2

from thalamus.core.source import SourceError
from thalamus.forges.base import HOST, NAME_PART, TIMEOUT, bad_address, client, describe, rights, unusable

log = logging.getLogger(__name__)

_URL = re.compile(rf"(https?)://({HOST})/({NAME_PART})/({NAME_PART})")  # exactly owner/repo
_API_VERSION = "2022-11-28"


class GitHubForge:
    """GitHub. `api_url` is the repository's API address: https://api.github.com/repos/<owner>/<repo>."""

    NAME = "GitHub"

    @staticmethod
    def api_of(web_url: str) -> str:
        """github.com (no port) has its API on api.github.com and takes https only (over http git would send the
        token in clear, and the redirect fails it); any other host is a GitHub Enterprise Server with its API below
        /api/v3."""
        match = _URL.fullmatch(web_url)
        # "." and ".." would make the API address climb out of /repos/.
        if match is None or match.group(4).endswith(".git") or {match.group(3), match.group(4)} & {".", ".."}:
            raise bad_address("repository's address http(s)://host/owner/repo")
        scheme, host, owner, repo = match.groups()
        if host.lower() == "www.github.com":
            # GitHub redirects it to github.com, and git follows no redirect (the token would follow it).
            raise ValueError("web_url must name github.com, not www.github.com")
        if host.lower() == "github.com":
            if scheme != "https":
                raise ValueError("web_url on github.com must start with https://")
            return f"https://api.github.com/repos/{owner}/{repo}"
        return f"{scheme}://{host}/api/v3/repos/{owner}/{repo}"

    @staticmethod
    def page_prefix(web_url: str, ref: str) -> str:
        return f"{web_url}/blob/{ref}/"

    @staticmethod
    def slug(text: str) -> str:
        """Lowercase, everything but word characters, `-` and the space removed, then every space a `-` (no run of
        `-` collapsed): GitHub's rule, today the same as gitlab.com's."""
        return re.sub(r"[^\w\- ]", "", text.lower()).replace(" ", "-")

    def __init__(self, api_url: str, token: str | None, transport: httpx2.AsyncBaseTransport | None = None):
        self.api_url = api_url.rstrip("/")
        self._headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": _API_VERSION}
        if token:
            self._headers["Authorization"] = f"Bearer {token}"
        self._transport = transport

    async def open_pr(self, branch: str, base: str, title: str, body: str) -> str:
        payload = {"head": branch, "base": base, "title": title, "body": body}
        try:
            async with asyncio.timeout(TIMEOUT), client(self._headers, self._transport) as http:
                response = await http.post(f"{self.api_url}/pulls", json=payload)
            response.raise_for_status()
            url = response.json()["html_url"]
            if not isinstance(url, str):
                raise TypeError("html_url is not a string")
        except Exception as exc:
            log.warning("pull request at %s failed: %s", self.api_url, describe(exc))  # details stay in the log
            raise SourceError("opening the pull request failed") from None
        return url

    async def check(self) -> tuple[list[str], list[str]]:
        """`permissions` of the repository for the token's user, as on Forgejo. The owner of a repository on a
        personal account is always its admin."""
        try:
            async with asyncio.timeout(TIMEOUT), client(self._headers, self._transport) as http:
                response = await http.get(self.api_url)
            response.raise_for_status()
            permissions = response.json()["permissions"]
            push, admin = permissions.get("push"), permissions.get("admin")
        except Exception as exc:
            log.warning("forge check at %s failed: %s", self.api_url, describe(exc))
            return unusable(exc), []
        return rights(push, admin)
