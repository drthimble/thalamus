"""GitLab (gitlab.com and self-hosted): address http(s)://host/group[/subgroup…]/project, API
https://host/api/v4/projects/<the path, "/" as %2F>, token in `PRIVATE-TOKEN`, a pull request is a merge request."""

from __future__ import annotations

import asyncio
import logging
import re
from urllib.parse import quote

import httpx2

from thalamus.core.source import SourceError
from thalamus.forges.base import HOST, NAME_PART, TIMEOUT, bad_address, client, describe, rights, unusable

log = logging.getLogger(__name__)

_URL = re.compile(rf"(https?)://({HOST})/({NAME_PART}(?:/{NAME_PART})+)")  # group[/subgroup…]/project
# GitLab's roles: from Developer a member may push to an unprotected branch (as in Spine), from Maintainer it may
# change the project's settings and protections.
_DEVELOPER = 30
_MAINTAINER = 40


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
        """A merge request; `body` goes into its description, its `web_url` is returned."""
        payload = {"source_branch": branch, "target_branch": base, "title": title, "description": body}
        try:
            async with asyncio.timeout(TIMEOUT), client(self._headers, self._transport) as http:
                response = await http.post(f"{self.api_url}/merge_requests", json=payload)
            response.raise_for_status()
            url = response.json()["web_url"]
            if not isinstance(url, str):
                raise TypeError("web_url is not a string")
        except Exception as exc:
            log.warning("merge request at %s failed: %s", self.api_url, describe(exc))  # details stay in the log
            raise SourceError("opening the pull request failed") from None
        return url

    async def check(self) -> tuple[list[str], list[str]]:
        """The role of the token's user in the project (GET /user: its `id`; GET /projects/<path>/members/all/<id>:
        `access_level`, inherited from a parent group too): Developer or higher may push, Maintainer or higher
        counts as admin (it can change the project's settings and protections). No member (404): cannot push."""
        try:
            async with asyncio.timeout(TIMEOUT), client(self._headers, self._transport) as http:
                (await http.get(self.api_url)).raise_for_status()
                user = await http.get(f"{self.api_url.rsplit('/', 2)[0]}/user")  # .../api/v4/projects/<path>
                user.raise_for_status()
                user_id = user.json()["id"]
                if not isinstance(user_id, int) or isinstance(user_id, bool):
                    raise TypeError("id is not an integer")
                member = await http.get(f"{self.api_url}/members/all/{user_id}")
                if member.status_code == 404:
                    return rights(False, False)
                member.raise_for_status()
                level = member.json()["access_level"]
                if not isinstance(level, int) or isinstance(level, bool):
                    raise TypeError("access_level is not an integer")
        except Exception as exc:
            log.warning("forge check at %s failed: %s", self.api_url, describe(exc))
            return unusable(exc), []
        return rights(level >= _DEVELOPER, level >= _MAINTAINER)
