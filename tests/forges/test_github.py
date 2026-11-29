import json

import httpx2
import pytest

from thalamus.core.source import SourceError
from thalamus.forges import FORGES, forge_urls
from thalamus.forges.github import GitHubForge

API = "https://api.github.com/repos/example-user/wiki"
PR_URL = "https://github.com/example-user/wiki/pull/4"
TOKEN = "github_pat_fake_token_11"

NO_PUSH = ["the token's user cannot push to the repository"]
ADMIN = ["the token's user has admin rights on the repository; use a bot user without admin"]


def unusable(error: str) -> list[str]:
    return [f"forge API not usable ({error}); check the wiki connection's forge and web_url, and the token"]


def forge(*responses: httpx2.Response, token: str | None = TOKEN) -> tuple[GitHubForge, list[httpx2.Request]]:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return responses[len(requests) - 1]

    return GitHubForge(API, token, transport=httpx2.MockTransport(handler)), requests


def test_github_is_registered():
    assert FORGES["github"] is GitHubForge and GitHubForge.NAME == "GitHub"


@pytest.mark.parametrize(
    ("web_url", "api"),
    [
        ("https://github.com/o/r", "https://api.github.com/repos/o/r"),
        ("http://ghe.example/o/r", "http://ghe.example/api/v3/repos/o/r"),
        ("https://ghe.example/o/r", "https://ghe.example/api/v3/repos/o/r"),
        ("http://github.com:8080/o/r", "http://github.com:8080/api/v3/repos/o/r"),
        ("https://[::1]:3000/o/r.x", "https://[::1]:3000/api/v3/repos/o/r.x"),
    ],
)
def test_github_api_url(web_url, api):
    assert GitHubForge.api_of(web_url) == api


@pytest.mark.parametrize(
    "bad",
    [
        "https://github.com/o/r.git",
        "https://github.com/o/r/",
        "https://github.com/o",
        "https://github.com/o/r/x",
        "https://tok@github.com/o/r",
        "https://github.com/../r",
        "ftp://github.com/o/r",
        "http://github.com/o/r",
        "https://www.github.com/o/r",
        "https://WWW.GitHub.com/o/r",
    ],
)
def test_github_rejects_other_addresses(bad):
    with pytest.raises(ValueError) as exc:
        GitHubForge.api_of(bad)
    assert bad not in str(exc.value) and "tok" not in str(exc.value)


def test_github_page_prefix():
    assert forge_urls("github", "https://github.com/o/r", "main") == (
        "https://api.github.com/repos/o/r",
        "https://github.com/o/r/blob/main/",
    )


@pytest.mark.parametrize(
    ("heading", "anchor"),
    [
        ("Fragen & Antworten", "fragen--antworten"),
        ("Version 3.5", "version-35"),
        ("Ein/Aus", "einaus"),
        ("Größe und Ü", "größe-und-ü"),
        ("a - b", "a---b"),
    ],
)
def test_github_slug(heading, anchor):
    assert GitHubForge.slug(heading) == anchor


async def test_github_open_pr():
    f, requests = forge(httpx2.Response(201, json={"number": 4, "html_url": PR_URL}))
    assert await f.open_pr("thalamus/laptop/x", "main", "Add x", "Body") == PR_URL
    request = requests[0]
    assert (request.method, str(request.url)) == ("POST", API + "/pulls")
    assert json.loads(request.content) == {
        "head": "thalamus/laptop/x",
        "base": "main",
        "title": "Add x",
        "body": "Body",
    }
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert request.headers["accept"] == "application/vnd.github+json"
    assert request.headers["x-github-api-version"] == "2022-11-28"


@pytest.mark.parametrize(
    "response",
    [
        httpx2.Response(422, json={"message": "A pull request already exists for secret"}),
        httpx2.Response(302, headers={"location": "https://evil.example/steal"}),
        httpx2.Response(201, json={"number": 4}),
    ],
)
async def test_github_open_pr_failure_is_source_error(response, caplog):
    f, requests = forge(response)
    with pytest.raises(SourceError, match="^opening the pull request failed$"):
        await f.open_pr("thalamus/laptop/x", "main", "t", "b")
    assert len(requests) == 1
    assert TOKEN not in caplog.text


@pytest.mark.parametrize(
    ("response", "errors", "warnings"),
    [
        (httpx2.Response(200, json={"permissions": {"admin": False, "push": True}}), [], []),
        (httpx2.Response(200, json={"permissions": {"admin": True, "push": True}}), [], ADMIN),
        (httpx2.Response(200, json={"permissions": {"admin": False, "push": False}}), NO_PUSH, []),
        (httpx2.Response(200, json={"full_name": "example-user/wiki"}), unusable("KeyError"), []),
        (httpx2.Response(404, json={"message": "Not Found"}), unusable("HTTPStatusError"), []),
    ],
)
async def test_github_check(response, errors, warnings):
    f, requests = forge(response)
    assert await f.check() == (errors, warnings)
    assert (requests[0].method, str(requests[0].url)) == ("GET", API)


async def test_github_without_token_sends_no_authorization():
    f, requests = forge(httpx2.Response(200, json={"permissions": {"push": False}}), token=None)
    await f.check()
    assert "authorization" not in requests[0].headers
