"""Forgejo (and Gitea): address http(s)://host/owner/repo, API https://host/api/v1/repos/owner/repo, token in
`Authorization: token …`, heading anchors from runs of word characters."""

from __future__ import annotations

import asyncio
import logging
import re

import httpx2

from thalamus.core.source import SourceError
from thalamus.forges.base import HOST, NAME_PART, TIMEOUT, bad_address, client, describe, rights, unusable

log = logging.getLogger(__name__)

_URL = re.compile(rf"(https?)://({HOST})/({NAME_PART})/({NAME_PART})")  # exactly owner/repo


class ForgejoForge:
    """Forgejo (and Gitea). `api_url` is the repository's API address: https://<host>/api/v1/repos/<owner>/<repo>."""

    NAME = "Forgejo"

    @staticmethod
    def api_of(web_url: str) -> str:
        match = _URL.fullmatch(web_url)
        # "." and ".." would make the API address climb out of /repos/.
        if match is None or match.group(4).endswith(".git") or {match.group(3), match.group(4)} & {".", ".."}:
            raise bad_address("repository's address http(s)://host/owner/repo")
        scheme, host, owner, repo = match.groups()
        return f"{scheme}://{host}/api/v1/repos/{owner}/{repo}"

    @staticmethod
    def page_prefix(web_url: str, ref: str) -> str:
        return f"{web_url}/src/branch/{ref}/"

    @staticmethod
    def slug(text: str) -> str:
        """The runs of word characters joined by `-`, lowercase."""
        return "-".join(re.findall(r"\w+", text)).lower()

    def __init__(self, api_url: str, token: str | None, transport: httpx2.AsyncBaseTransport | None = None):
        self.api_url = api_url.rstrip("/")
        self._headers = {"Authorization": f"token {token}"} if token else {}
        self._transport = transport  # tests: httpx2.MockTransport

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
