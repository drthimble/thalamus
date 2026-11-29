"""GitLab (gitlab.com and self-hosted): address http(s)://host/group[/subgroup…]/project, API
https://host/api/v4/projects/<the path, "/" as %2F>, token in `PRIVATE-TOKEN`, a pull request is a merge request."""

from __future__ import annotations

import re
from urllib.parse import quote

import httpx2

from thalamus.forges.base import HOST, NAME, bad_address

_URL = re.compile(rf"(https?)://({HOST})/({NAME}(?:/{NAME})+)")  # group[/subgroup…]/project


class GitLabForge:
    """GitLab. `api_url` is the project's API address: https://<host>/api/v4/projects/<group>%2F<project>."""

    NAME = "GitLab"

    @staticmethod
    def api_of(web_url: str) -> str:
        match = _URL.fullmatch(web_url)
        # "." and ".." are no names; GitLab reserves "-" for its own pages (/-/blob/…).
        if match is None or match.group(3).endswith(".git") or set(match.group(3).split("/")) & {".", "..", "-"}:
            raise bad_address("project's address http(s)://host/group[/subgroup…]/project")
        scheme, host, path = match.groups()
        return f"{scheme}://{host}/api/v4/projects/{quote(path, safe='')}"

    @staticmethod
    def page_prefix(web_url: str, ref: str) -> str:
        return f"{web_url}/-/blob/{ref}/"

    @staticmethod
    def slug(text: str) -> str:
        """Lowercase, everything but word characters, `-` and the space removed, then every space a `-` (no run of
        `-` collapsed), as gitlab.com does."""
        return re.sub(r"[^\w\- ]", "", text.lower()).replace(" ", "-")

    def __init__(self, api_url: str, token: str | None, transport: httpx2.AsyncBaseTransport | None = None):
        self.api_url = api_url.rstrip("/")
        self._headers = {"PRIVATE-TOKEN": token} if token else {}
        self._transport = transport

    async def open_pr(self, branch: str, base: str, title: str, body: str) -> str:
        raise NotImplementedError  # Task 2

    async def check(self) -> tuple[list[str], list[str]]:
        raise NotImplementedError  # Task 2
