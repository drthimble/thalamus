import logging

import httpx2
import pytest

from thalamus.core.privacy import set_log_queries
from thalamus.forges import FORGES
from thalamus.forges.forgejo import ForgejoForge

API = "https://git.example/api/v1/repos/tc/wiki"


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


async def test_check_sends_the_token_and_never_follows_a_redirect(caplog):
    f, requests = forge(httpx2.Response(302, headers={"location": "https://evil.example/steal"}))
    errors, _ = await f.check()
    assert errors == unusable("HTTPStatusError") and "evil" not in errors[0]
    assert len(requests) == 1  # a redirect is not followed: the token never reaches another host
    assert requests[0].headers["authorization"] == f"token {TOKEN}"
    assert TOKEN not in caplog.text


@pytest.mark.parametrize("on", [False, True], ids=["off", "on"])
async def test_forge_answer_goes_to_the_log_on_one_line(caplog, on):
    caplog.set_level(logging.INFO)
    set_log_queries(on)
    f, _ = forge(httpx2.Response(500, text="first line\nsecond line"))
    assert await f.check() == (unusable("HTTPStatusError"), [])
    assert "failed: HTTP 500" in caplog.text
    assert ("first line second line" in caplog.text) is on  # the forge's answer only with `[server] log_queries`


def unusable(error: str) -> list[str]:
    return [f"forge API not usable ({error}); check the wiki connection's forge and web_url, and the token"]


NO_PUSH = ["the token's user cannot push to the repository"]
ADMIN = ["the token's user has admin rights on the repository; use a bot user without admin"]


@pytest.mark.parametrize(
    ("response", "errors", "warnings"),
    [
        (httpx2.Response(200, json={"permissions": {"admin": False, "push": True, "pull": True}}), [], []),
        (httpx2.Response(200, json={"permissions": {"admin": False, "push": False, "pull": True}}), NO_PUSH, []),
        (httpx2.Response(200, json={"permissions": {"admin": True, "push": True, "pull": True}}), [], ADMIN),
        (httpx2.Response(401, json={"message": "token is required"}), unusable("HTTPStatusError"), []),
        (httpx2.Response(200, json={"name": "wiki"}), unusable("KeyError"), []),
        (httpx2.Response(200, json={"permissions": None}), unusable("AttributeError"), []),
    ],
)
async def test_check_reports_rights(response, errors, warnings):
    f, requests = forge(response)
    assert await f.check() == (errors, warnings)
    assert (requests[0].method, str(requests[0].url)) == ("GET", API)


async def test_unusable_api_url_fails_cleanly():
    f = ForgejoForge("https://git.example:abc/api/v1/repos/tc/wiki", TOKEN)  # httpx2.InvalidURL, not an HTTPError
    assert await f.check() == (unusable("InvalidURL"), [])


async def test_no_token_means_no_header():
    f, requests = forge(httpx2.Response(200, json={"permissions": {"push": True}}), token=None)
    await f.check()
    assert "authorization" not in requests[0].headers
