import asyncio
import json
import logging

import httpx2
import pytest
from fastmcp import FastMCP

from fakes import app
from thalamus.core.access import hash_token
from thalamus.experimental import systemone_proxy
from thalamus.experimental.systemone_proxy import PATH

UPSTREAM = "https://llm.example.com/v1/systemone"
CLIENT_TOKEN = "hindsight-token"
UPSTREAM_TOKEN = "upstream-token"
SECRET_MEMORY = "the user's private memory"


class FakeSystemOne:
    """A System One endpoint as httpx2.MockTransport: answers every question with P(yes) 0.5 and 3 input tokens per
    question, recording each request. `fail(body)` may return (status, text) to answer a request with instead."""

    def __init__(self, fail=None, error=None):
        self.requests: list[httpx2.Request] = []
        self.fail = fail
        self.error = error

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        body = json.loads(request.content)
        if self.fail is not None and (failure := self.fail(body)) is not None:
            return httpx2.Response(failure[0], text=failure[1], headers={"content-type": "text/plain"})
        answers = {name: {"p_yes": 0.5} for name in body["questions"]}
        return httpx2.Response(
            200, json={"model": body["model"], "answers": answers, "usage": {"input_tokens": 3 * len(answers)}}
        )

    @property
    def bodies(self) -> list[dict]:
        return [json.loads(request.content) for request in self.requests]


def section(tmp_path, **overrides):
    (tmp_path / "upstream_token").write_text(UPSTREAM_TOKEN + "\n", encoding="utf-8")
    return {
        "upstream_url": "https://llm.example.com/",
        "upstream_token_file": "upstream_token",
        "upstream_model": "decision-model",
        "max_questions": 60,
        "clients": {"hindsight": hash_token(CLIENT_TOKEN)},
        **overrides,
    }


def config(tmp_path, unlock=("experimental",), **overrides):
    return app(tmp_path, unlock=frozenset(unlock), experimental={"systemone_proxy": section(tmp_path, **overrides)})


def client_of(mcp: FastMCP) -> httpx2.AsyncClient:
    transport = httpx2.ASGITransport(app=mcp.http_app(path="/mcp"))
    return httpx2.AsyncClient(transport=transport, base_url="http://thalamus.local:8000")


@pytest.fixture
def proxy(tmp_path):
    """Factory: `proxy(upstream, **section overrides)` -> a client (to use with `async with`) of an MCP app with the
    proxy mounted, `upstream` in place of the network."""

    def make(upstream: FakeSystemOne, **overrides) -> httpx2.AsyncClient:
        mcp = FastMCP("t")
        assert systemone_proxy.mount(mcp, config(tmp_path, **overrides), httpx2.MockTransport(upstream.handler))
        return client_of(mcp)

    return make


def request_body(count: int, flatten: bool = True) -> dict:
    questions = {}
    for i in range(count):
        instructions = {"task": "Memory B is a repeat of Memory A.", "memory_a": SECRET_MEMORY, "memory_b": f"m{i}"}
        questions[f"q{i}"] = {"instructions": instructions if flatten else "Plain?", "answer": "yes_no"}
    return {"model": "hs-decide-1-flash", "state": {"note": SECRET_MEMORY}, "questions": questions}


def auth(token: str = CLIENT_TOKEN) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def test_forwards_one_request_flattened_with_own_model_and_token(proxy):
    upstream = FakeSystemOne()
    async with proxy(upstream) as client:
        r = await client.post(PATH, json=request_body(2), headers=auth())
    assert r.status_code == 200 and r.json()["usage"] == {"input_tokens": 6}
    [sent] = upstream.requests
    assert str(sent.url) == UPSTREAM
    assert sent.headers["authorization"] == f"Bearer {UPSTREAM_TOKEN}"  # never the client's token
    body = upstream.bodies[0]
    assert body["model"] == "decision-model" and body["state"] == {"note": SECRET_MEMORY}
    assert body["questions"]["q1"] == {
        "instructions": f"Memory A: {SECRET_MEMORY}\nMemory B: m1\nIs this statement true: Memory B is a repeat of "
        "Memory A?",
        "answer": "yes_no",
    }


async def test_splits_by_question_count_and_merges(proxy, caplog):
    upstream = FakeSystemOne()
    caplog.set_level(logging.INFO, logger="thalamus.experimental")
    async with proxy(upstream, max_parallel=2) as client:
        r = await client.post(PATH, json=request_body(155), headers=auth())
    assert r.status_code == 200
    assert [len(body["questions"]) for body in upstream.bodies] == [60, 60, 35]
    assert all(body["state"] == {"note": SECRET_MEMORY} for body in upstream.bodies)  # each chunk gets the state
    answer = r.json()
    assert list(answer["answers"]) == [f"q{i}" for i in range(155)]
    assert answer["usage"] == {"input_tokens": 3 * 155} and answer["model"] == "decision-model"
    [line] = [rec.getMessage() for rec in caplog.records if rec.getMessage().startswith("systemone client=")]
    assert line.startswith("systemone client=hindsight questions=155 flattened=155 chunks=3 status=200 duration=")
    assert SECRET_MEMORY not in caplog.text and "Memory A" not in caplog.text


async def test_a_failing_chunk_answers_for_the_whole_request(proxy):
    upstream = FakeSystemOne(fail=lambda body: (503, "chunk two is down") if "q60" in body["questions"] else None)
    async with proxy(upstream) as client:
        r = await client.post(PATH, json=request_body(130), headers=auth())
    assert r.status_code == 503 and r.text == "chunk two is down" and r.headers["content-type"].startswith("text/plain")


@pytest.mark.parametrize("status", [400, 422, 500])
async def test_upstream_status_and_body_pass_through(proxy, status):
    upstream = FakeSystemOne(fail=lambda body: (status, '{"detail": "context too long"}'))
    async with proxy(upstream) as client:
        r = await client.post(PATH, json=request_body(3, flatten=False), headers=auth())
    assert r.status_code == status and r.text == '{"detail": "context too long"}'
    assert upstream.bodies[0]["questions"]["q0"]["instructions"] == "Plain?"  # string instructions stay


@pytest.mark.parametrize("headers", [{}, auth("wrong"), {"Authorization": f"Basic {CLIENT_TOKEN}"}, auth(" ")])
async def test_bad_token_is_refused_before_upstream(proxy, headers, caplog):
    upstream = FakeSystemOne()
    caplog.set_level(logging.INFO, logger="thalamus.experimental")
    async with proxy(upstream) as client:
        r = await client.post(PATH, json=request_body(1), headers=headers)
    assert r.status_code == 401 and upstream.requests == []
    assert "systemone client=- questions=0 flattened=0 chunks=0 status=401" in caplog.text


@pytest.mark.parametrize("body", [b"not json", b"[]", b'{"questions": []}'])
async def test_no_system_one_body_is_400(proxy, body):
    upstream = FakeSystemOne()
    async with proxy(upstream) as client:
        r = await client.post(PATH, content=body, headers=auth())
    assert r.status_code == 400 and upstream.requests == []


@pytest.mark.parametrize(
    ("error", "status"), [(httpx2.ReadTimeout("slow"), 504), (httpx2.ConnectError("refused"), 502)]
)
async def test_unreachable_upstream_is_the_proxys_own_error(proxy, error, status):
    async with proxy(FakeSystemOne(error=error)) as client:
        r = await client.post(PATH, json=request_body(1), headers=auth())
    assert r.status_code == status and "upstream" in r.json()["detail"]


async def test_a_split_answer_that_cannot_be_merged_is_502(proxy):
    upstream = FakeSystemOne(fail=lambda body: (200, "no json") if "q60" in body["questions"] else None)
    async with proxy(upstream) as client:
        r = await client.post(PATH, json=request_body(61), headers=auth())
    assert r.status_code == 502


async def test_without_the_section_nothing_is_mounted(tmp_path):
    mcp = FastMCP("t")
    assert not systemone_proxy.mount(mcp, app(tmp_path, unlock=frozenset({"experimental"})))
    async with client_of(mcp) as client:
        r = await client.post(PATH, json=request_body(1), headers=auth())
    assert r.status_code == 404


async def test_without_the_unlock_the_section_is_ignored_with_a_warning(tmp_path, caplog):
    mcp = FastMCP("t")
    assert not systemone_proxy.mount(mcp, config(tmp_path, unlock=()))
    assert 'needs unlock = ["experimental"]' in caplog.text
    async with client_of(mcp) as client:
        assert (await client.post(PATH, json=request_body(1), headers=auth())).status_code == 404


def test_a_section_in_error_is_ignored_with_a_warning(tmp_path, caplog):
    assert not systemone_proxy.mount(FastMCP("t"), config(tmp_path, clients={}, upstream_url="ftp://x"))
    assert "[experimental.systemone_proxy] ignored" in caplog.text
    assert not systemone_proxy.mount(FastMCP("t"), config(tmp_path, upstream_token_file="missing"))
    assert "upstream_token" in caplog.text


def test_unknown_experimental_sections_are_named(tmp_path, caplog):
    systemone_proxy.mount(FastMCP("t"), app(tmp_path, unlock=frozenset({"experimental"}), experimental={"other": {}}))
    assert "[experimental]: unknown sections ignored: other" in caplog.text


class Handler:
    """An upstream of its own: `handler` is the given (async) function."""

    def __init__(self, handler):
        self.handler = handler


def answer_of(request: httpx2.Request, tokens: int = 1) -> httpx2.Response:
    names = json.loads(request.content)["questions"]
    return httpx2.Response(200, json={"answers": {n: 1 for n in names}, "usage": {"input_tokens": tokens}})


async def test_at_most_max_parallel_requests_at_once(proxy):
    running, peak = 0, 0

    async def handler(request):
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.01)
        running -= 1
        return answer_of(request)

    async with proxy(Handler(handler), max_questions=5, max_parallel=3) as client:
        r = await client.post(PATH, json=request_body(100), headers=auth())
    assert r.status_code == 200 and len(r.json()["answers"]) == 100 and r.json()["usage"] == {"input_tokens": 20}
    assert peak == 3


async def test_a_failing_chunk_cancels_the_others(proxy):
    finished = []

    async def handler(request):
        if "q0" in json.loads(request.content)["questions"]:
            return httpx2.Response(422, json={"detail": "too long"})
        await asyncio.sleep(10)  # would hold the test for 10 s if not cancelled
        finished.append(request)
        return answer_of(request)

    async with proxy(Handler(handler), max_questions=1) as client:
        r = await asyncio.wait_for(client.post(PATH, json=request_body(3), headers=auth()), 2)
    assert r.status_code == 422 and r.json() == {"detail": "too long"} and finished == []


async def test_retry_after_passes_through(proxy):
    def handler(request):
        return httpx2.Response(429, text="slow down", headers={"Retry-After": "7", "X-Secret-Upstream": "x"})

    async with proxy(Handler(handler)) as client:
        r = await client.post(PATH, json=request_body(1), headers=auth())
    assert r.status_code == 429 and r.headers["retry-after"] == "7" and "x-secret-upstream" not in r.headers


async def test_an_unreadable_upstream_answer_is_502_and_logged(proxy, caplog):
    def handler(request):
        return httpx2.Response(200, content=b"no gzip", headers={"content-encoding": "gzip"})

    caplog.set_level(logging.INFO, logger="thalamus.experimental")
    async with proxy(Handler(handler)) as client:
        r = await client.post(PATH, json=request_body(1), headers=auth())
    assert r.status_code == 502
    assert "upstream failed (DecodingError)" in caplog.text and "status=502" in caplog.text


@pytest.mark.parametrize("body", [b'{"questions": {"q": NaN}}', b'{"questions": {"q": Infinity}}', b"[" * 100_000])
async def test_bodies_python_reads_but_no_upstream_would_are_400(proxy, body):
    upstream = FakeSystemOne()
    async with proxy(upstream) as client:
        r = await client.post(PATH, content=body, headers=auth())
    assert r.status_code == 400 and upstream.requests == []


async def test_an_unexpected_error_is_logged_with_its_request(tmp_path, caplog):
    def handler(request):
        raise RuntimeError("boom")

    caplog.set_level(logging.INFO, logger="thalamus.experimental")
    mcp = FastMCP("t")
    assert systemone_proxy.mount(mcp, config(tmp_path), httpx2.MockTransport(handler))
    transport = httpx2.ASGITransport(app=mcp.http_app(path="/mcp"), raise_app_exceptions=False)
    async with httpx2.AsyncClient(transport=transport, base_url="http://thalamus.local:8000") as client:
        r = await client.post(PATH, json=request_body(1), headers=auth())
    assert r.status_code == 500
    assert "systemone client=hindsight questions=1 flattened=1 chunks=1 status=error" in caplog.text


async def test_upstream_token_from_env_or_none(proxy, monkeypatch):
    monkeypatch.setenv("SYSTEMONE_TEST_TOKEN", "from-env")
    upstream = FakeSystemOne()
    async with proxy(upstream, upstream_token_file=None, upstream_token_env="SYSTEMONE_TEST_TOKEN") as client:
        await client.post(PATH, json=request_body(1), headers=auth())
    assert upstream.requests[0].headers["authorization"] == "Bearer from-env"
    upstream = FakeSystemOne()
    async with proxy(upstream, upstream_token_file=None) as client:
        assert (await client.post(PATH, json=request_body(1), headers=auth())).status_code == 200
    assert "authorization" not in upstream.requests[0].headers  # no upstream token: none, never the client's
