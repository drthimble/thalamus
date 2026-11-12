import asyncio
import json
import re
import time

import pytest
from fakes import FakeSource
from fastmcp.utilities.tests import asgi_client, asgi_server

from knowledge_proxy.core.auth import CLIENT, ClientRegistry, hash_token
from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.config import ClientConfig, ServerConfig
from knowledge_proxy.core.envelope import Envelope, Item
from knowledge_proxy.core.observability import CallLog
from knowledge_proxy.core.source import SourceError
from knowledge_proxy.interfaces.mcp import server as server_module
from knowledge_proxy.interfaces.mcp.render import NOTICE
from knowledge_proxy.interfaces.mcp.server import build_server

WAIT = 0.1  # `wait` of the clients desktop and phone
SLOW = 0.3  # a call this long gets a ticket; fetch_result waits WAIT per call


class SlowSource(FakeSource):
    """Tools that take `seconds`: `alpha_slow` echoes, `alpha_fail` raises SourceError, `alpha_bug` a bug,
    `alpha_stubborn` swallows the first cancellation and waits again."""

    def __init__(self, name="alpha", timeout=30.0):
        super().__init__(name)
        self.timeout = timeout
        self.calls = []  # texts of the started slow calls
        self.cancelled = []  # per cancelled slow call: did the source still run?

    def capabilities(self):
        async def slow(text: str, seconds: float = 0.0) -> Envelope:
            self.calls.append(text)
            try:
                await asyncio.sleep(seconds)
            except asyncio.CancelledError:
                self.cancelled.append(not self.stopped)
                raise
            return Envelope(source=self.name, trust=self.trust, items=[Item(ref="slow", content=text)])

        async def fail(text: str, seconds: float = 0.0) -> Envelope:
            await asyncio.sleep(seconds)
            raise SourceError("upstream down")

        async def bug(text: str, seconds: float = 0.0) -> Envelope:
            await asyncio.sleep(seconds)
            raise RuntimeError("secret-detail")

        async def stubborn(text: str, seconds: float = 0.0) -> Envelope:
            try:
                await asyncio.sleep(seconds)
            except asyncio.CancelledError:  # like a client teardown that overshoots: only anyio's re-cancel stops it
                await asyncio.sleep(seconds)
            return Envelope(source=self.name, trust=self.trust, items=[Item(ref="stubborn", content=text)])

        scope = f"{self.name}:read"
        return [
            Capability(f"{self.name}_slow", "Slow echo.", scope, slow, timeout=self.timeout),
            Capability(f"{self.name}_fail", "Fails.", scope, fail, timeout=self.timeout),
            Capability(f"{self.name}_bug", "Has a bug.", scope, bug, timeout=self.timeout),
            Capability(f"{self.name}_stubborn", "Ignores one cancellation.", scope, stubborn, timeout=self.timeout),
        ]


@pytest.fixture
def log_path(tmp_path):
    return tmp_path / "calls.jsonl"


def server(log_path, source=None, **config):
    registry = ClientRegistry(
        {
            "hermes": ClientConfig(token_sha256=hash_token("tok-hermes"), scopes=["alpha:read"]),
            "desktop": ClientConfig(token_sha256=hash_token("tok-desktop"), scopes=["alpha:read"], wait=WAIT),
            "phone": ClientConfig(token_sha256=hash_token("tok-phone"), scopes=["alpha:read"], wait=WAIT),
        }
    )
    return build_server([source or SlowSource()], registry, CallLog(log_path), config=ServerConfig(**config))


async def ticket(client, tool="alpha_slow", text="hi", seconds=SLOW):
    result = await client.call_tool(tool, {"text": text, "seconds": seconds})
    assert result.structured_content["status"] == "pending"
    return result.structured_content["job"]


async def fetch(client, code):
    """fetch_result until the job has ended."""
    while True:
        result = await client.call_tool("fetch_result", {"job": code}, raise_on_error=False)
        if result.is_error or result.structured_content.get("status") != "pending":
            return result


def log_lines(log_path):
    return [json.loads(line) for line in log_path.read_text().splitlines()]


def without_time(result):
    data = {k: v for k, v in result.structured_content.items() if k != "freshness"}
    return re.sub(r' as_of="[^"]*"', "", result.content[0].text), data


class WhoAmISource(SlowSource):
    def capabilities(self):
        async def whoami(text: str, seconds: float = 0.0) -> Envelope:
            await asyncio.sleep(seconds)
            return Envelope(source=self.name, trust=self.trust, items=[Item(ref="who", content=str(CLIENT.get()))])

        return [Capability(f"{self.name}_whoami", "Names the caller.", f"{self.name}:read", whoami, timeout=10.0)]


async def test_jobs_keep_the_calling_client(log_path):
    async with (
        asgi_server(server(log_path, WhoAmISource())) as srv,
        srv.client(auth="tok-desktop") as desktop,
        srv.client(auth="tok-hermes") as hermes,
    ):
        code = await ticket(desktop, tool="alpha_whoami")
        other = await hermes.call_tool("alpha_whoami", {"text": "x"})  # runs while the desktop job still sleeps
        fetched = await fetch(desktop, code)
    assert other.structured_content["items"][0]["content"] == "hermes"
    assert fetched.structured_content["items"][0]["content"] == "desktop"


async def test_client_without_wait_gets_slow_results_directly(log_path):
    async with asgi_client(server(log_path), auth="tok-hermes") as client:
        result = await client.call_tool("alpha_slow", {"text": "hi", "seconds": SLOW})
    assert result.structured_content["items"][0]["content"] == "hi"


async def test_fast_call_with_wait_is_answered_directly(log_path):
    async with asgi_client(server(log_path), auth="tok-desktop") as client:
        result = await client.call_tool("alpha_slow", {"text": "hi"})
    assert result.structured_content["items"][0]["content"] == "hi"


async def test_slow_call_returns_a_ticket_and_fetch_result_delivers_it(log_path):
    async with asgi_client(server(log_path), auth="tok-desktop") as client:
        result = await client.call_tool("alpha_slow", {"text": "hi", "seconds": SLOW})
        code = result.structured_content["job"]
        again = await client.call_tool("fetch_result", {"job": code})  # still running after WAIT more
        fetched = await fetch(client, code)
        direct = await client.call_tool("alpha_slow", {"text": "hi"})
    assert result.structured_content == {
        "notice": NOTICE,
        "status": "pending",
        "job": code,
        "tool": "alpha_slow",
        "running_s": 0,
        "keep_s": 3600,
    }
    assert result.content[0].text.startswith(f"Job {code}: alpha_slow is still running (0 s so far).")
    assert (again.structured_content["status"], again.structured_content["job"]) == ("pending", code)
    assert without_time(fetched) == without_time(direct)


async def test_codes_are_private_and_forgiving(log_path):
    async with (
        asgi_server(server(log_path)) as srv,
        srv.client(auth="tok-desktop") as desktop,
        srv.client(auth="tok-phone") as phone,
    ):
        code = await ticket(desktop)
        foreign = await phone.call_tool("fetch_result", {"job": code}, raise_on_error=False)
        unknown = await desktop.call_tool("fetch_result", {"job": "000000"}, raise_on_error=False)
        own = await fetch(desktop, f"  {code.upper()} ")
    assert foreign.is_error
    assert "unknown or expired job" in unknown.content[0].text
    # same answer as for a code that never existed
    assert foreign.content[0].text == unknown.content[0].text.replace("000000", code)
    assert own.structured_content["items"][0]["content"] == "hi"


async def test_fetch_result_without_code_lists_own_jobs_newest_first(log_path):
    async with (
        asgi_server(server(log_path)) as srv,
        srv.client(auth="tok-desktop") as desktop,
        srv.client(auth="tok-phone") as phone,
    ):
        first = await ticket(desktop, text="first   question\n")
        second = await ticket(desktop, text="x" * 100, seconds=5)
        await fetch(desktop, first)
        await ticket(phone, seconds=5)
        listed = await desktop.call_tool("fetch_result", {})
    jobs = listed.structured_content["jobs"]
    assert next(iter(listed.structured_content)) == "notice"
    assert [(j["job"], j["status"]) for j in jobs] == [(second, "running"), (first, "done")]
    assert [j["summary"] for j in jobs] == ["x" * 80, "first question"]
    assert re.search(rf'{first}  alpha_slow  done  \d+ s  "first question"', listed.content[0].text)


async def test_too_many_running_jobs_fail_before_the_handler_starts(log_path):
    source = SlowSource()
    async with asgi_client(server(log_path, source, max_running_jobs=1), auth="tok-desktop") as client:
        code = await ticket(client, text="a")
        refused = await client.call_tool("alpha_slow", {"text": "b"}, raise_on_error=False)
        listed = await client.call_tool("fetch_result", {})  # fetch_result itself is not limited
        await fetch(client, code)
        after = await client.call_tool("alpha_slow", {"text": "c"})
    assert "too many running jobs" in refused.content[0].text
    assert "fetch_result()" in refused.content[0].text
    assert len(listed.structured_content["jobs"]) == 1
    assert after.structured_content["items"][0]["content"] == "c"
    assert source.calls == ["a", "c"]


async def test_calls_still_inside_wait_count_towards_the_limit(log_path):
    source = SlowSource()
    async with asgi_client(server(log_path, source, max_running_jobs=2), auth="tok-desktop") as client:
        results = await asyncio.gather(
            *(client.call_tool("alpha_slow", {"text": t, "seconds": 5}, raise_on_error=False) for t in "abc")
        )
    refused = [r.content[0].text for r in results if r.is_error]
    assert len(refused) == 1
    assert "too many running jobs" in refused[0]
    assert len(source.calls) == 2


async def test_background_errors_read_like_direct_errors(log_path, caplog):
    tools = ("alpha_fail", "alpha_bug")
    async with asgi_client(server(log_path), auth="tok-desktop") as client:
        codes = [await ticket(client, tool) for tool in tools]
        fetched = [await fetch(client, code) for code in codes]
        direct = [await client.call_tool(tool, {"text": "x"}, raise_on_error=False) for tool in tools]
    assert [r.content[0].text for r in fetched] == [r.content[0].text for r in direct]
    assert fetched[0].content[0].text == "upstream down"
    assert "secret-detail" not in fetched[1].content[0].text
    assert "secret-detail" in caplog.text  # the details are in the log
    ends = [line for line in log_lines(log_path) if "job" in line and line["outcome"] == "error"]
    assert [(e["tool"], e["error"]) for e in ends] == [("alpha_fail", "SourceError"), ("alpha_bug", "RuntimeError")]


async def test_tool_limit_applies_in_the_background(log_path):
    async with asgi_client(server(log_path, SlowSource(timeout=0.2)), auth="tok-desktop") as client:
        fetched = await fetch(client, await ticket(client, seconds=5))
    assert fetched.is_error
    assert "timed out" in fetched.content[0].text


async def test_tool_limit_stops_a_direct_call_of_a_client_without_wait(log_path):
    async with asgi_client(server(log_path, SlowSource(timeout=0.2)), auth="tok-hermes") as client:
        started = time.monotonic()
        result = await client.call_tool("alpha_slow", {"text": "hi", "seconds": 5}, raise_on_error=False)
        elapsed = time.monotonic() - started
    assert result.is_error
    assert "alpha_slow timed out after 0.2 s" in result.content[0].text  # same text as in the background
    assert elapsed < 1
    entry = log_lines(log_path)[-1]
    assert (entry["tool"], entry["outcome"], entry["error"]) == ("alpha_slow", "error", "TimeoutError")


async def test_fastmcp_limit_is_the_hard_bound_for_a_handler_that_swallows_one_cancellation(log_path, monkeypatch):
    monkeypatch.setattr(server_module, "TIMEOUT_GRACE", 0.3)
    async with asgi_client(server(log_path, SlowSource(timeout=0.2)), auth="tok-hermes") as client:
        started = time.monotonic()
        result = await client.call_tool("alpha_stubborn", {"text": "hi", "seconds": 5}, raise_on_error=False)
        elapsed = time.monotonic() - started
    assert result.is_error  # masked: anyio's limit fired, not ours
    assert elapsed < 1.5


async def test_call_log_has_a_pending_line_and_one_when_the_job_ends(log_path):
    async with asgi_client(server(log_path), auth="tok-desktop") as client:
        code = await ticket(client)
        await fetch(client, code)
    lines = log_lines(log_path)
    first, last = lines[0], lines[-1]
    assert (first["tool"], first["outcome"], first["job"]) == ("alpha_slow", "pending", code)
    assert (first["client"], first["args"]) == ("desktop", {"text": "hi", "seconds": SLOW})
    [end] = [line for line in lines if line["tool"] == "alpha_slow" and line["outcome"] == "ok"]
    assert (end["client"], end["job"], end["items"]) == ("desktop", code, 1)
    assert end["ms"] >= 250
    # the fields of a direct call (test_server), but no arguments: those are in the ticket's line
    assert set(end) == {"ts", "client", "tool", "job", "outcome", "ms", "items", "warnings", "stale"}
    assert (last["tool"], last["args"], last["outcome"], last["items"]) == ("fetch_result", {"job": code}, "ok", 1)


async def test_shutdown_cancels_running_jobs_before_sources_stop(log_path):
    source = SlowSource()
    async with asgi_client(server(log_path, source), auth="tok-desktop") as client:
        code = await ticket(client, seconds=5)
    assert source.cancelled == [True]
    assert source.stopped
    end = log_lines(log_path)[-1]
    assert (end["job"], end["outcome"]) == (code, "cancelled")


async def test_a_call_abandoned_before_its_ticket_is_cancelled(log_path):
    source = SlowSource()
    async with asgi_client(server(log_path, source), auth="tok-desktop") as client:
        with pytest.raises(Exception, match="timed out"):  # the client gives up after 0.05 s
            await client.call_tool("alpha_slow", {"text": "hi", "seconds": 5}, timeout=0.05)
        await asyncio.sleep(0.05)  # the server notices the abandoned request
        listed = await client.call_tool("fetch_result", {})
    assert source.cancelled == [True]
    assert listed.structured_content["jobs"] == []


async def test_fetch_result_exists_only_if_a_client_has_wait(log_path):
    async with asgi_client(server(log_path), auth="tok-hermes") as client:
        assert "fetch_result" in [t.name for t in await client.list_tools()]
        listed = await client.call_tool("fetch_result", {})  # no scope needed
    assert "No jobs" in listed.content[0].text
    registry = ClientRegistry({"hermes": ClientConfig(token_sha256=hash_token("tok-hermes"), scopes=["alpha:read"])})
    async with asgi_client(build_server([SlowSource()], registry, CallLog(log_path)), auth="tok-hermes") as client:
        assert "fetch_result" not in [t.name for t in await client.list_tools()]
