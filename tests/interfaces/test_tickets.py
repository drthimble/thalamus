import asyncio
import contextlib
import json
import re
import time

import pytest
from fakes import FakeSource, WhoAmISource, serve
from fastmcp.utilities.tests import asgi_client, asgi_server

from thalamus.core.capability import Capability
from thalamus.core.config import ServerConfig
from thalamus.core.envelope import Envelope, Item
from thalamus.core.source import SourceError
from thalamus.interfaces.mcp import server as server_module
from thalamus.interfaces.mcp.render import NOTICE

WAIT = 0.1  # `wait` of the clients desktop and phone: a call that runs longer gets a ticket
PATIENT = 30.0  # `wait` of the client patient: no call in these tests runs that long
FOREVER = 60.0  # `seconds` of a call that runs until the server shuts down


class SlowSource(FakeSource):
    """Tools that wait until `release` is set (`hold`) or take `seconds`: `alpha_slow` echoes, `alpha_fail` raises
    SourceError, `alpha_bug` a bug, `alpha_stubborn` swallows the first cancellation and waits again."""

    def __init__(self, name="alpha", timeout=30.0):
        super().__init__(name)
        self.timeout = timeout
        self.release = asyncio.Event()
        self.calls = []  # texts of the started slow calls
        self.cancelled = []  # per cancelled slow call: did the source still run?
        self.cancel_seen = asyncio.Event()  # set when a slow call is cancelled

    async def take(self, seconds: float, hold: bool) -> None:
        if hold:
            await self.release.wait()
        else:
            await asyncio.sleep(seconds)

    def capabilities(self):
        async def slow(text: str, seconds: float = 0.0, hold: bool = False) -> Envelope:
            self.calls.append(text)
            try:
                await self.take(seconds, hold)
            except asyncio.CancelledError:
                self.cancelled.append(not self.stopped)
                self.cancel_seen.set()
                raise
            return Envelope(source=self.name, trust=self.trust, items=[Item(ref="slow", content=text)])

        async def fail(text: str, seconds: float = 0.0, hold: bool = False) -> Envelope:
            await self.take(seconds, hold)
            raise SourceError("upstream down")

        async def bug(text: str, seconds: float = 0.0, hold: bool = False) -> Envelope:
            await self.take(seconds, hold)
            raise RuntimeError("q_secret")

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


def server(log_path, source=None, **config):
    """Clients hermes (no wait), desktop and phone (WAIT) and patient (PATIENT), all reading alpha."""
    clients = {name: ["alpha"] for name in ("hermes", "desktop", "phone", "patient")}
    waits = {"desktop": WAIT, "phone": WAIT, "patient": PATIENT}
    return serve([source or SlowSource()], log_path, clients, waits, server=ServerConfig(**config))


@contextlib.asynccontextmanager
async def connected(log_path, token, source=None, **config):
    """One client with `token` on `server(...)`."""
    async with server(log_path, source, **config) as mcp, asgi_client(mcp, auth=token) as client:
        yield client


async def ticket(client, tool="alpha_slow", text="hi", **args):
    """Call `tool` with `args`, by default held until the source's `release`; return the code of its ticket."""
    result = await client.call_tool(tool, {"text": text, **(args or {"hold": True})})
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


async def test_jobs_keep_the_calling_client(log_path):
    source = WhoAmISource()
    async with (
        server(log_path, source) as mcp,
        asgi_server(mcp) as srv,
        srv.client(auth="tok-desktop") as desktop,
        srv.client(auth="tok-hermes") as hermes,
    ):
        code = await ticket(desktop, tool="alpha_whoami")
        other = await hermes.call_tool("alpha_whoami", {"text": "x"})  # runs while the desktop job is held
        source.release.set()
        fetched = await fetch(desktop, code)
    assert other.structured_content["items"][0]["content"] == "hermes"
    assert fetched.structured_content["items"][0]["content"] == "desktop"


async def test_client_without_wait_gets_slow_results_directly(log_path):
    source = SlowSource()
    async with (
        server(log_path, source) as mcp,
        asgi_server(mcp) as srv,
        srv.client(auth="tok-hermes") as hermes,
        srv.client(auth="tok-desktop") as desktop,
    ):
        call = asyncio.create_task(hermes.call_tool("alpha_slow", {"text": "hi", "hold": True}))
        await ticket(desktop)  # the same call is slow enough for a ticket
        source.release.set()
        result = await call
    assert result.structured_content["items"][0]["content"] == "hi"


async def test_fast_call_with_wait_is_answered_directly(log_path):
    async with connected(log_path, "tok-desktop") as client:
        result = await client.call_tool("alpha_slow", {"text": "hi"})
    assert result.structured_content["items"][0]["content"] == "hi"


async def test_slow_call_returns_a_ticket_and_fetch_result_delivers_it(log_path):
    source = SlowSource()
    async with connected(log_path, "tok-desktop", source) as client:
        result = await client.call_tool("alpha_slow", {"text": "hi", "hold": True})
        code = result.structured_content["job"]
        again = await client.call_tool("fetch_result", {"job": code})  # still held after WAIT more
        source.release.set()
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
    source = SlowSource()
    async with (
        server(log_path, source) as mcp,
        asgi_server(mcp) as srv,
        srv.client(auth="tok-desktop") as desktop,
        srv.client(auth="tok-phone") as phone,
    ):
        code = await ticket(desktop)
        foreign = await phone.call_tool("fetch_result", {"job": code}, raise_on_error=False)
        unknown = await desktop.call_tool("fetch_result", {"job": "000000"}, raise_on_error=False)
        source.release.set()
        own = await fetch(desktop, f"  {code.upper()} ")
    assert foreign.is_error
    assert "unknown or expired job" in unknown.content[0].text
    # same answer as for a code that never existed
    assert foreign.content[0].text == unknown.content[0].text.replace("000000", code)
    assert own.structured_content["items"][0]["content"] == "hi"


async def test_fetch_result_without_code_lists_own_jobs_newest_first(log_path):
    source = SlowSource()
    async with (
        server(log_path, source) as mcp,
        asgi_server(mcp) as srv,
        srv.client(auth="tok-desktop") as desktop,
        srv.client(auth="tok-phone") as phone,
    ):
        first = await ticket(desktop, text="first   question\n")
        second = await ticket(desktop, text="x" * 100, seconds=FOREVER)
        source.release.set()
        await fetch(desktop, first)
        await ticket(phone, seconds=FOREVER)
        listed = await desktop.call_tool("fetch_result", {})
    jobs = listed.structured_content["jobs"]
    assert next(iter(listed.structured_content)) == "notice"
    assert [(j["job"], j["status"]) for j in jobs] == [(second, "running"), (first, "done")]
    assert [j["summary"] for j in jobs] == ["x" * 80, "first question"]
    assert re.search(rf'{first}  alpha_slow  done  \d+ s  "first question"', listed.content[0].text)


async def test_too_many_running_jobs_fail_before_the_handler_starts(log_path):
    source = SlowSource()
    async with connected(log_path, "tok-desktop", source, max_running_jobs=1) as client:
        code = await ticket(client, text="a")
        refused = await client.call_tool("alpha_slow", {"text": "b"}, raise_on_error=False)
        listed = await client.call_tool("fetch_result", {})  # fetch_result itself is not limited
        source.release.set()
        await fetch(client, code)
        after = await client.call_tool("alpha_slow", {"text": "c"})
    assert "too many running jobs" in refused.content[0].text
    assert "fetch_result()" in refused.content[0].text
    assert len(listed.structured_content["jobs"]) == 1
    assert after.structured_content["items"][0]["content"] == "c"
    assert source.calls == ["a", "c"]


async def test_calls_still_inside_wait_count_towards_the_limit(log_path):
    source = SlowSource()
    async with connected(log_path, "tok-desktop", source, max_running_jobs=2) as client:
        results = await asyncio.gather(
            *(client.call_tool("alpha_slow", {"text": t, "hold": True}, raise_on_error=False) for t in "abc")
        )
    refused = [r.content[0].text for r in results if r.is_error]
    assert len(refused) == 1
    assert "too many running jobs" in refused[0]
    assert len(source.calls) == 2


async def test_background_errors_read_like_direct_errors(log_path, caplog):
    source = SlowSource()
    tools = ("alpha_fail", "alpha_bug")
    async with connected(log_path, "tok-desktop", source) as client:
        codes = [await ticket(client, tool) for tool in tools]
        source.release.set()
        fetched = [await fetch(client, code) for code in codes]
        direct = [await client.call_tool(tool, {"text": "x"}, raise_on_error=False) for tool in tools]
    assert [r.content[0].text for r in fetched] == [r.content[0].text for r in direct]
    assert fetched[0].content[0].text == "upstream down"
    assert "q_secret" not in fetched[1].content[0].text
    ends = [line for line in log_lines(log_path) if "job" in line and line["outcome"] == "error"]
    assert [(e["tool"], e["error"]) for e in ends] == [("alpha_fail", "SourceError"), ("alpha_bug", "RuntimeError")]


@pytest.mark.parametrize("on", [False, True], ids=["off", "on"])
async def test_job_failure_logs_class_only(log_path, caplog, on):
    source = SlowSource()
    async with connected(log_path, "tok-desktop", source, log_queries=on) as client:  # Live sets the switch
        code = await ticket(client, "alpha_bug")
        source.release.set()
        await fetch(client, code)
    [record] = [r for r in caplog.records if r.name == "thalamus.interfaces.mcp.server"]
    assert record.getMessage() == "tool alpha_bug failed: RuntimeError"  # once, by the call itself
    assert (record.exc_info is not None) is on  # the traceback and its text only with `[server] log_queries`
    assert ("q_secret" in caplog.text) is on


async def test_tool_limit_applies_in_the_background(log_path):
    async with connected(log_path, "tok-desktop", SlowSource(timeout=0.2)) as client:
        fetched = await fetch(client, await ticket(client))  # never released: only the limit ends it
    assert fetched.is_error
    assert "timed out" in fetched.content[0].text


async def test_tool_limit_stops_a_direct_call_of_a_client_without_wait(log_path):
    async with connected(log_path, "tok-hermes", SlowSource(timeout=0.2)) as client:
        started = time.monotonic()
        result = await client.call_tool("alpha_slow", {"text": "hi", "hold": True}, raise_on_error=False)
        elapsed = time.monotonic() - started
    assert result.is_error
    assert "alpha_slow timed out after 0.2 s" in result.content[0].text  # same text as in the background
    assert elapsed < 5  # held, the call never ends by itself
    entry = log_lines(log_path)[-1]
    assert (entry["tool"], entry["outcome"], entry["error"]) == ("alpha_slow", "error", "TimeoutError")


async def test_fastmcp_limit_is_the_hard_bound_for_a_handler_that_swallows_one_cancellation(log_path, monkeypatch):
    monkeypatch.setattr(server_module, "TIMEOUT_GRACE", 0.3)
    async with connected(log_path, "tok-hermes", SlowSource(timeout=0.2)) as client:
        started = time.monotonic()
        result = await client.call_tool("alpha_stubborn", {"text": "hi", "seconds": FOREVER}, raise_on_error=False)
        elapsed = time.monotonic() - started
    assert result.is_error  # masked: anyio's limit fired, not ours
    assert elapsed < 10  # 0.2 s + 0.3 s grace; without the hard bound the handler sleeps FOREVER after the cancel


async def test_call_log_has_a_pending_line_and_one_when_the_job_ends(log_path):
    source = SlowSource()
    async with connected(log_path, "tok-desktop", source, log_queries=True) as client:
        code = await ticket(client)
        source.release.set()
        await fetch(client, code)
    lines = log_lines(log_path)
    first, last = lines[0], lines[-1]
    assert (first["tool"], first["outcome"], first["job"]) == ("alpha_slow", "pending", code)
    assert (first["user"], first["token"], first["args"]) == ("desktop", "desktop", {"text": "hi", "hold": True})
    [end] = [line for line in lines if line["tool"] == "alpha_slow" and line["outcome"] == "ok"]
    assert (end["user"], end["token"], end["job"], end["items"]) == ("desktop", "desktop", code, 1)
    assert end["ms"] >= WAIT * 1000 - 1  # the job outlived the WAIT before its ticket (-1: ms are cut to whole ones)
    # the fields of a direct call (test_server), but no arguments: those are in the ticket's line
    assert set(end) == {"ts", "user", "token", "tool", "source", "job", "outcome", "ms", "items", "warnings", "stale"}
    assert (last["tool"], last["args"], last["outcome"], last["items"]) == ("fetch_result", {"job": code}, "ok", 1)


async def test_shutdown_cancels_running_jobs_before_sources_stop(log_path):
    source = SlowSource()
    async with server(log_path, source) as mcp:
        async with asgi_client(mcp, auth="tok-desktop") as client:
            code = await ticket(client)  # never released
        assert source.cancelled == [True]  # the server's shutdown cancelled the job, the source still ran
        assert not source.stopped
    assert source.stopped  # the live state stops the sources after the server
    end = log_lines(log_path)[-1]
    assert (end["job"], end["outcome"]) == (code, "cancelled")


async def test_a_call_abandoned_before_its_ticket_is_cancelled(log_path):
    source = SlowSource()
    async with connected(log_path, "tok-patient", source) as client:
        with pytest.raises(Exception, match="timed out"):  # the client gives up long before its wait ends
            await client.call_tool("alpha_slow", {"text": "hi", "hold": True}, timeout=0.2)
        async with asyncio.timeout(10):
            await source.cancel_seen.wait()  # the server noticed the abandoned request
        listed = await client.call_tool("fetch_result", {})
    assert source.cancelled == [True]
    assert listed.structured_content["jobs"] == []


async def test_fetch_result_only_for_clients_with_wait(log_path):
    async with server(log_path) as mcp:
        async with asgi_client(mcp, auth="tok-desktop") as client:
            assert "fetch_result" in [t.name for t in await client.list_tools()]
            listed = await client.call_tool("fetch_result", {})  # no right on a source needed
        async with asgi_client(mcp, auth="tok-hermes") as client:
            assert "fetch_result" not in [t.name for t in await client.list_tools()]
    assert "No jobs" in listed.content[0].text
