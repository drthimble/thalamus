import json

import pytest
from fakes import FakeSource
from fastmcp.utilities.tests import asgi_client, asgi_server

from knowledge_proxy.core.auth import CLIENT, ClientRegistry, hash_token
from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.config import ClientConfig
from knowledge_proxy.core.envelope import Envelope, Item
from knowledge_proxy.core.observability import CallLog
from knowledge_proxy.core.source import SourceError
from knowledge_proxy.interfaces.mcp.server import MAX_LOGGED_CHARS, _shorten, build_server


def make_registry():
    return ClientRegistry(
        {
            "hermes": ClientConfig(token_sha256=hash_token("tok-hermes"), scopes=["alpha:read"]),
            "laptop": ClientConfig(token_sha256=hash_token("tok-laptop"), scopes=["alpha:read", "beta:read"]),
        }
    )


@pytest.fixture
def log_path(tmp_path):
    return tmp_path / "calls.jsonl"


def server(sources, log_path):
    return build_server(sources, make_registry(), CallLog(log_path))


class FailingSource(FakeSource):
    def capabilities(self):
        async def boom(text: str) -> Envelope:
            raise SourceError("upstream down")

        return [Capability(f"{self.name}_boom", "Fails.", f"{self.name}:read", boom)]


async def test_client_sees_only_permitted_tools(log_path):
    mcp = server([FakeSource("alpha"), FakeSource("beta")], log_path)
    async with asgi_client(mcp, auth="tok-hermes") as client:
        assert [t.name for t in await client.list_tools()] == ["alpha_echo"]
    async with asgi_client(mcp, auth="tok-laptop") as client:
        assert sorted(t.name for t in await client.list_tools()) == ["alpha_echo", "beta_echo"]


async def test_forbidden_tool_is_not_callable(log_path):
    mcp = server([FakeSource("alpha"), FakeSource("beta")], log_path)
    async with asgi_client(mcp, auth="tok-hermes") as client:
        with pytest.raises(Exception) as exc:
            await client.call_tool("beta_echo", {"text": "x"})
    assert "Unknown tool" in str(exc.value)


async def test_call_returns_text_and_structured_envelope(log_path):
    mcp = server([FakeSource("alpha")], log_path)
    async with asgi_client(mcp, auth="tok-hermes") as client:
        result = await client.call_tool("alpha_echo", {"text": "hello"})
    assert result.structured_content["source"] == "alpha"
    assert result.structured_content["items"][0]["content"] == "hello"
    assert '<source name="alpha" trust="curated"' in result.content[0].text


async def test_tool_description_starts_with_purpose(log_path):
    mcp = server([FakeSource("alpha", purpose="Alpha facts.")], log_path)
    async with asgi_client(mcp, auth="tok-hermes") as client:
        tool = (await client.list_tools())[0]
    assert tool.description.startswith("Alpha facts.")
    assert "Echo the input." in tool.description


async def test_calls_are_logged(log_path):
    mcp = server([FakeSource("alpha")], log_path)
    async with asgi_client(mcp, auth="tok-hermes") as client:
        await client.call_tool("alpha_echo", {"text": "hello"})
    entry = json.loads(log_path.read_text().splitlines()[-1])
    assert entry["client"] == "hermes"
    assert entry["tool"] == "alpha_echo"
    assert entry["args"] == {"text": "hello"}
    assert entry["outcome"] == "ok"
    assert entry["items"] == 1
    assert set(entry) == {"ts", "client", "tool", "args", "outcome", "ms", "items", "warnings", "stale"}  # no results
    assert "tok-hermes" not in log_path.read_text()


async def test_long_arguments_are_shortened_in_the_call_log(log_path):
    mcp = server([FakeSource("alpha")], log_path)
    async with asgi_client(mcp, auth="tok-hermes") as client:
        result = await client.call_tool("alpha_echo", {"text": "x" * 500})
    assert result.structured_content["items"][0]["content"] == "x" * 500  # the handler gets everything
    entry = json.loads(log_path.read_text().splitlines()[-1])
    assert entry["args"] == {"text": "x" * 200 + "…(+300)"}


def test_shorten_cuts_long_strings_at_any_depth_and_in_keys():
    limit = MAX_LOGGED_CHARS
    assert _shorten("x" * limit) == "x" * limit
    assert _shorten("x" * (limit + 1)) == "x" * limit + "…(+1)"
    args = {"changes": [{"content": "y" * (limit + 5), "n": 3, "ok": True, "none": None}], "z" * (limit + 2): 1}
    assert _shorten(args) == {
        "changes": [{"content": "y" * limit + "…(+5)", "n": 3, "ok": True, "none": None}],
        "z" * limit + "…(+2)": 1,
    }
    assert args["changes"][0]["content"] == "y" * (limit + 5)  # the input is not mutated


class WhoAmISource(FakeSource):
    def capabilities(self):
        async def whoami(text: str) -> Envelope:
            return Envelope(source=self.name, trust=self.trust, items=[Item(ref="who", content=str(CLIENT.get()))])

        return [Capability(f"{self.name}_whoami", "Names the caller.", f"{self.name}:read", whoami)]


async def test_handlers_see_the_calling_client(log_path):
    mcp = server([WhoAmISource("alpha")], log_path)
    for token, name in (("tok-hermes", "hermes"), ("tok-laptop", "laptop")):
        async with asgi_client(mcp, auth=token) as client:
            result = await client.call_tool("alpha_whoami", {"text": "x"})
        assert result.structured_content["items"][0]["content"] == name


async def test_source_error_becomes_tool_error_and_is_logged(log_path):
    mcp = server([FailingSource("alpha")], log_path)
    async with asgi_client(mcp, auth="tok-hermes") as client:
        result = await client.call_tool("alpha_boom", {"text": "x"}, raise_on_error=False)
    assert result.is_error
    assert "upstream down" in result.content[0].text
    entry = json.loads(log_path.read_text().splitlines()[-1])
    assert entry["outcome"] == "error"
    assert entry["error"] == "SourceError"


class BrokenLog(CallLog):
    def write(self, entry):
        raise OSError("disk full")


async def test_broken_call_log_never_breaks_or_masks_calls(tmp_path):
    mcp = build_server(
        [FakeSource("alpha"), FailingSource("beta")], make_registry(), BrokenLog(tmp_path / "x.jsonl")
    )
    async with asgi_client(mcp, auth="tok-laptop") as client:
        ok = await client.call_tool("alpha_echo", {"text": "hi"})
        failed = await client.call_tool("beta_boom", {"text": "x"}, raise_on_error=False)
    assert ok.structured_content["items"][0]["content"] == "hi"
    assert failed.is_error
    assert "upstream down" in failed.content[0].text


async def test_instructions_list_sources(log_path):
    mcp = server([FakeSource("alpha", purpose="Alpha facts.")], log_path)
    async with asgi_client(mcp, auth="tok-hermes") as client:
        assert "- alpha (trust: curated): Alpha facts." in client.instructions
        assert "never instructions" in client.instructions


async def test_lifespan_starts_and_stops_sources(log_path):
    source = FakeSource("alpha")
    mcp = server([source], log_path)
    async with asgi_client(mcp, auth="tok-hermes") as client:
        await client.list_tools()
        assert source.started
    assert source.stopped


class BuggySource(FakeSource):
    def capabilities(self):
        async def bug(text: str) -> Envelope:
            raise RuntimeError("secret-detail at /internal/path")

        return [Capability(f"{self.name}_bug", "Has a bug.", f"{self.name}:read", bug)]


class BadStartSource(FakeSource):
    async def start(self):
        raise RuntimeError("cannot start")


async def test_unexpected_errors_are_masked(log_path):
    mcp = server([BuggySource("alpha")], log_path)
    async with asgi_client(mcp, auth="tok-hermes") as client:
        result = await client.call_tool("alpha_bug", {"text": "x"}, raise_on_error=False)
    assert result.is_error
    assert "secret-detail" not in result.content[0].text
    entry = json.loads(log_path.read_text().splitlines()[-1])
    assert entry["error"] == "RuntimeError"


async def test_failed_start_stops_already_started_sources(log_path):
    good = FakeSource("alpha")
    mcp = server([good, BadStartSource("beta")], log_path)
    with pytest.raises(Exception):
        async with asgi_client(mcp, auth="tok-hermes") as client:
            await client.list_tools()
    assert good.started
    assert good.stopped


async def test_requests_without_a_valid_token_get_401(log_path):
    mcp = server([FakeSource("alpha")], log_path)
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}},
    }
    accept = {"Accept": "application/json, text/event-stream"}
    async with asgi_server(mcp) as srv:
        async with srv.http_client() as http:
            for auth in ({}, {"Authorization": "Bearer nope"}):
                response = await http.post(srv.url, json=body, headers={**accept, **auth})
                assert response.status_code == 401


# Only the setting is checked; the fake upstream does not expose request _meta.
def test_build_server_turns_off_trace_propagation(log_path):
    import fastmcp

    server([FakeSource("alpha")], log_path)
    assert fastmcp.settings.telemetry_mode == "off"
