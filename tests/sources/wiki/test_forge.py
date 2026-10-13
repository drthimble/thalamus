import json
import logging

import httpx2
import pytest

from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.wiki.forge import FORGES, ForgejoForge

API = "https://git.example/api/v1/repos/tc/wiki"
PR_URL = "https://git.example/tc/wiki/pulls/7"


TOKEN = "fake-forge-token-7q2"


def forge(*responses: httpx2.Response, token: str | None = TOKEN) -> tuple[ForgejoForge, list[httpx2.Request]]:
    """A ForgejoForge whose server answers with `responses` in turn; returns it and the recorded requests."""
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return responses[len(requests) - 1]

    return ForgejoForge(API + "/", token, transport=httpx2.MockTransport(handler)), requests


def test_forgejo_is_registered():
    assert FORGES["forgejo"] is ForgejoForge


async def test_open_pr_posts_branch_base_title_and_body():
    f, requests = forge(httpx2.Response(201, json={"number": 7, "html_url": PR_URL}))
    assert await f.open_pr("kp/laptop/2026-10-12-x-ab12", "main", "Add x", "Body") == PR_URL
    request = requests[0]
    assert (request.method, str(request.url)) == ("POST", API + "/pulls")
    payload = {"head": "kp/laptop/2026-10-12-x-ab12", "base": "main", "title": "Add x", "body": "Body"}
    assert json.loads(request.content) == payload
    assert request.headers["authorization"] == f"token {TOKEN}"


@pytest.mark.parametrize(
    "response",
    [
        httpx2.Response(409, json={"message": "pull request already exists for internal/secret"}),
        httpx2.Response(302, headers={"location": "https://evil.example/steal"}),
        httpx2.Response(201, json={"number": 7}),
        httpx2.Response(201, text="<html>not json</html>"),
    ],
)
async def test_open_pr_failures_are_generic_and_never_follow_redirects(response, caplog):
    f, requests = forge(response)
    with pytest.raises(SourceError) as exc:
        await f.open_pr("kp/laptop/x", "main", "t", "b")
    assert "pull request" in str(exc.value)
    assert "secret" not in str(exc.value) and "evil" not in str(exc.value)
    assert len(requests) == 1  # a redirect is not followed: the token never reaches another host
    assert TOKEN not in caplog.text


async def test_forge_answer_goes_to_the_log_on_one_line(caplog):
    caplog.set_level(logging.INFO)
    f, _ = forge(httpx2.Response(500, text="first line\nsecond line"))
    with pytest.raises(SourceError) as exc:
        await f.open_pr("kp/laptop/x", "main", "t", "b")
    assert str(exc.value) == "opening the pull request failed"
    assert "first line second line" in caplog.text


@pytest.mark.parametrize(
    ("response", "errors", "warnings"),
    [
        (httpx2.Response(200, json={"permissions": {"admin": False, "push": True, "pull": True}}), 0, 0),
        (httpx2.Response(200, json={"permissions": {"admin": False, "push": False, "pull": True}}), 1, 0),
        (httpx2.Response(200, json={"permissions": {"admin": True, "push": True, "pull": True}}), 0, 1),
        (httpx2.Response(401, json={"message": "token is required"}), 1, 0),
        (httpx2.Response(200, json={"name": "wiki"}), 1, 0),
        (httpx2.Response(200, json={"permissions": None}), 1, 0),
    ],
)
async def test_check_reports_rights(response, errors, warnings):
    f, requests = forge(response)
    found = await f.check()
    assert (len(found[0]), len(found[1])) == (errors, warnings)
    assert (requests[0].method, str(requests[0].url)) == ("GET", API)


async def test_unusable_api_url_fails_cleanly():
    f = ForgejoForge("https://git.example:abc/api/v1/repos/tc/wiki", TOKEN)  # httpx2.InvalidURL, not an HTTPError
    with pytest.raises(SourceError):
        await f.open_pr("kp/laptop/x", "main", "t", "b")
    errors, warnings = await f.check()
    assert (len(errors), warnings) == (1, [])


async def test_no_token_means_no_header():
    f, requests = forge(httpx2.Response(200, json={"permissions": {"push": True}}), token=None)
    await f.check()
    assert "authorization" not in requests[0].headers
