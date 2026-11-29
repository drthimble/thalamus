import json

import httpx2
import pytest

from thalamus.core.source import SourceError
from thalamus.forges import FORGES
from thalamus.forges.gitlab import GitLabForge

API = "https://gitlab.example/api/v4/projects/team%2Fsub%2Fwiki"
USER = "https://gitlab.example/api/v4/user"
MR_URL = "https://gitlab.example/team/sub/wiki/-/merge_requests/3"
TOKEN = "fake-gitlab-token-9x1"

NO_PUSH = ["the token's user cannot push to the repository"]
ADMIN = ["the token's user has admin rights on the repository; use a bot user without admin"]


def unusable(error: str) -> list[str]:
    return [f"forge API not usable ({error}); check the wiki connection's forge and web_url, and the token"]


def forge(*responses: httpx2.Response, token: str | None = TOKEN) -> tuple[GitLabForge, list[httpx2.Request]]:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return responses[len(requests) - 1]

    return GitLabForge(API, token, transport=httpx2.MockTransport(handler)), requests


def test_gitlab_is_registered():
    assert FORGES["gitlab"] is GitLabForge


async def test_gitlab_open_pr_posts_merge_request():
    f, requests = forge(httpx2.Response(201, json={"iid": 3, "web_url": MR_URL}))
    assert await f.open_pr("thalamus/laptop/x", "main", "Add x", "Body") == MR_URL
    request = requests[0]
    assert (request.method, str(request.url)) == ("POST", API + "/merge_requests")
    assert json.loads(request.content) == {
        "source_branch": "thalamus/laptop/x",
        "target_branch": "main",
        "title": "Add x",
        "description": "Body",
    }
    assert request.headers["private-token"] == TOKEN
    assert "authorization" not in request.headers


@pytest.mark.parametrize(
    "response",
    [
        httpx2.Response(409, json={"message": ["Another open merge request already exists for secret"]}),
        httpx2.Response(302, headers={"location": "https://evil.example/steal"}),
        httpx2.Response(201, json={"iid": 3}),
    ],
)
async def test_gitlab_open_pr_failure_is_source_error(response, caplog):
    f, requests = forge(response)
    with pytest.raises(SourceError, match="^opening the pull request failed$"):
        await f.open_pr("thalamus/laptop/x", "main", "t", "b")
    assert len(requests) == 1
    assert TOKEN not in caplog.text


def project(**fields) -> httpx2.Response:
    return httpx2.Response(200, json={"id": 11, "path_with_namespace": "team/sub/wiki", **fields})


@pytest.mark.parametrize(
    ("level", "errors", "warnings"),
    [(30, [], []), (40, [], ADMIN), (50, [], ADMIN), (20, NO_PUSH, [])],
    ids=["developer", "maintainer", "owner", "reporter"],
)
async def test_gitlab_check_by_role(level, errors, warnings):
    f, requests = forge(
        project(), httpx2.Response(200, json={"id": 5}), httpx2.Response(200, json={"access_level": level})
    )
    assert await f.check() == (errors, warnings)
    assert [str(r.url) for r in requests] == [API, USER, API + "/members/all/5"]
    assert all(r.headers["private-token"] == TOKEN for r in requests)


async def test_gitlab_check_not_a_member():
    f, _ = forge(project(), httpx2.Response(200, json={"id": 5}), httpx2.Response(404, json={"message": "404"}))
    assert await f.check() == (NO_PUSH, [])


@pytest.mark.parametrize(
    ("responses", "error"),
    [
        ((httpx2.Response(404, json={"message": "404 Project Not Found"}),), "HTTPStatusError"),
        ((project(), httpx2.Response(200, json={"id": "x"})), "TypeError"),
        ((project(), httpx2.Response(200, text="<html/>")), "JSONDecodeError"),
        (
            (project(), httpx2.Response(200, json={"id": 5}), httpx2.Response(200, json={"access_level": None})),
            "TypeError",
        ),
    ],
)
async def test_gitlab_check_unusable_answer(responses, error):
    f, _ = forge(*responses)
    errors, warnings = await f.check()
    assert errors == unusable(error) and warnings == []
