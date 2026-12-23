"""The app's check of a wiki connection on each forge: git answers, then the forge's API tells the token's rights.
A connection that only reads (no token, or a token that may read the repository but not its API) is no fault."""

import httpx2
import pytest

from thalamus.interfaces.web import connection_check
from thalamus.sources.wiki.repo import Git

BLOCKS = {
    "forgejo": {"web_url": "https://g.x/a/w", "forge": "forgejo"},
    "gitlab": {"web_url": "https://gitlab.x/team/w", "forge": "gitlab"},
    "github": {"web_url": "https://github.com/a/w", "forge": "github"},
}


@pytest.fixture
def git_answers(monkeypatch):
    async def run(self, *args, **kwargs):
        return b"0123456789abcdef\trefs/heads/main\n"

    monkeypatch.setattr(Git, "run", run)


def transport(monkeypatch, handler):
    seen = []

    def record(request):
        seen.append(str(request.url))
        return handler(request)

    monkeypatch.setattr(connection_check, "TRANSPORT", httpx2.MockTransport(record))
    return seen


def push_allowed(request):
    url = str(request.url)
    if url.endswith("/user"):
        return httpx2.Response(200, json={"id": 5})
    if "/members/all/" in url:
        return httpx2.Response(200, json={"access_level": 30})
    return httpx2.Response(200, json={"id": 1, "permissions": {"push": True, "admin": False}})


@pytest.mark.parametrize("forge", list(BLOCKS))
async def test_a_token_that_may_push(forge, git_answers, monkeypatch):
    transport(monkeypatch, push_allowed)
    result = await connection_check._wiki(BLOCKS[forge], "tok", [])
    assert result.ok and result.warnings == []
    assert result.detail == "branch main at 0123456789; forge API ok, push allowed"


@pytest.mark.parametrize("forge", list(BLOCKS))
async def test_without_a_token_the_api_is_not_asked(forge, git_answers, monkeypatch):
    seen = transport(monkeypatch, push_allowed)
    result = await connection_check._wiki(BLOCKS[forge], None, [])
    assert result.ok and result.warnings == [] and seen == []
    assert result.detail == "branch main at 0123456789; forge API not asked (no token)"


@pytest.mark.parametrize("forge", list(BLOCKS))
async def test_a_read_only_token_is_no_fault(forge, git_answers, monkeypatch):
    """GitLab's read_repository may not call the API (403); that is enough for reading."""
    transport(monkeypatch, lambda request: httpx2.Response(403, json={"message": "insufficient_scope"}))
    result = await connection_check._wiki(BLOCKS[forge], "tok", [])
    assert result.ok and result.warnings == []
    assert result.detail == (
        "branch main at 0123456789; forge API not usable with this token (enough for reading; "
        "writing agent pages needs the token's write rights there)"
    )
