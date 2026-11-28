"""The forge that hosts a wiki: pull requests and a rights check (spec §9.6). FORGES lists the known types."""

from __future__ import annotations

import asyncio
import logging
from typing import Protocol

import httpx2

from thalamus.core.privacy import detail
from thalamus.core.source import SourceError, one_line

log = logging.getLogger(__name__)

TIMEOUT = 15.0


def _describe(exc: Exception) -> str:
    """For the log: the failure's class, or the status of an HTTP error, and with `[server] log_queries` its text or
    the start of the forge's answer on one line (never the request)."""
    if isinstance(exc, httpx2.HTTPStatusError):
        return f"HTTP {exc.response.status_code}: {detail(one_line(exc.response.text))}"
    return f"{type(exc).__name__}: {detail(exc)}"


class Forge(Protocol):
    async def open_pr(self, branch: str, base: str, title: str, body: str) -> str:
        """Open a pull request from `branch` into `base` and return its web URL; SourceError on failure."""
        ...

    async def check(self) -> tuple[list[str], list[str]]:
        """(errors, warnings) about the rights of the token's user on the repository, for `thalamus smoke`.
        Never raises.

        The token's own scope (e.g. write:repository) shows only on a real push."""
        ...


class ForgejoForge:
    """Forgejo (and Gitea). `api_url` is the repository's API address: https://<host>/api/v1/repos/<owner>/<repo>."""

    def __init__(self, api_url: str, token: str | None, transport: httpx2.AsyncBaseTransport | None = None):
        self.api_url = api_url.rstrip("/")
        self._headers = {"Authorization": f"token {token}"} if token else {}
        self._transport = transport  # tests: httpx2.MockTransport

    def _client(self) -> httpx2.AsyncClient:
        # No redirects: the token must never follow one to another host.
        return httpx2.AsyncClient(
            headers=self._headers, timeout=TIMEOUT, follow_redirects=False, trust_env=False, transport=self._transport
        )

    async def open_pr(self, branch: str, base: str, title: str, body: str) -> str:
        payload = {"head": branch, "base": base, "title": title, "body": body}
        try:
            async with asyncio.timeout(TIMEOUT), self._client() as client:
                response = await client.post(f"{self.api_url}/pulls", json=payload)
            response.raise_for_status()
            url = response.json()["html_url"]
            if not isinstance(url, str):
                raise TypeError("html_url is not a string")
        except Exception as exc:
            log.warning("pull request at %s failed: %s", self.api_url, _describe(exc))  # details stay in the log
            raise SourceError("opening the pull request failed") from None
        return url

    async def check(self) -> tuple[list[str], list[str]]:
        try:
            async with asyncio.timeout(TIMEOUT), self._client() as client:
                response = await client.get(self.api_url)
            response.raise_for_status()
            permissions = response.json()["permissions"]
            push, admin = permissions.get("push"), permissions.get("admin")
        except Exception as exc:
            log.warning("forge check at %s failed: %s", self.api_url, _describe(exc))
            hint = "check the wiki connection's forge and web_url, and the token"
            return [f"forge API not usable ({type(exc).__name__}); {hint}"], []
        errors = [] if push is True else ["the token's user cannot push to the repository"]
        admin_warning = "the token's user has admin rights on the repository; use a bot user without admin"
        return errors, ([admin_warning] if admin else [])


FORGES = {"forgejo": ForgejoForge}
