import json

import httpx2
import pytest
from fakes import FakeReranker, FakeSource, HitSource
from fastmcp.utilities.tests import asgi_client, asgi_server

from knowledge_proxy.core.auth import CLIENT, ClientRegistry, hash_token
from knowledge_proxy.core.capability import Capability
from knowledge_proxy.core.config import ClientConfig
from knowledge_proxy.core.envelope import Envelope, Item, Trust
from knowledge_proxy.core.observability import CallLog
from knowledge_proxy.core.search_all import SearchAll, SearchAllConfig
from knowledge_proxy.core.semantic import SemanticConfig, TeiClient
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

        return [Capability(f"{self.name}_boom", "Fails.", f"{self.name}:read", boom, timeout=10.0)]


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

        return [Capability(f"{self.name}_whoami", "Names the caller.", f"{self.name}:read", whoami, timeout=10.0)]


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

        return [Capability(f"{self.name}_bug", "Has a bug.", f"{self.name}:read", bug, timeout=10.0)]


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


def search_all_server(log_path, reranker, delay=0.0):
    tei = TeiClient(
        SemanticConfig(embed_url="http://tei", rerank_url="http://rerank"),
        transport=httpx2.MockTransport(reranker.handler),
    )
    alpha = HitSource("alpha", items=[Item(ref="a", content="match")], delay=delay)
    beta = HitSource("beta", Trust.CONVERSATIONAL, items=[Item(ref="b", content="match match")])
    registry = ClientRegistry(
        {
            "hermes": ClientConfig(token_sha256=hash_token("tok-hermes"), scopes=["alpha:read"]),
            "laptop": ClientConfig(
                token_sha256=hash_token("tok-laptop"), scopes=["alpha:read", "beta:read", "memory:read"]
            ),
            "desktop": ClientConfig(
                token_sha256=hash_token("tok-desktop"), scopes=["alpha:read", "memory:read"], wait=0.1
            ),
        }
    )
    search_all = SearchAll(SearchAllConfig(purpose="When unsure, search all."), [alpha, beta], tei, registry.scopes_for)
    sources = [FakeSource("alpha"), FakeSource("beta")]
    return build_server(sources, registry, CallLog(log_path), search_all=search_all), search_all


async def test_memory_search_all_needs_memory_read(log_path):
    mcp, _ = search_all_server(log_path, FakeReranker())
    async with asgi_client(mcp, auth="tok-hermes") as client:
        assert "memory_search_all" not in [t.name for t in await client.list_tools()]
    async with asgi_client(mcp, auth="tok-laptop") as client:
        tool = next(t for t in await client.list_tools() if t.name == "memory_search_all")
        assert "- memory_search_all (all sources you may read): When unsure, search all." in client.instructions
    assert tool.description.startswith("When unsure, search all.\n\n")
    assert set(tool.input_schema["properties"]) == {"query", "limit", "max_trust"}


async def test_memory_search_all_returns_hits_of_mixed_trust(log_path):
    mcp, _ = search_all_server(log_path, FakeReranker())
    async with asgi_client(mcp, auth="tok-laptop") as client:
        result = await client.call_tool("memory_search_all", {"query": "apple tree"})
    assert [(i["ref"], i["trust"]["level"]) for i in result.structured_content["items"]] == [
        ("b", "conversational"),
        ("a", "curated"),
    ]
    assert '<source name="memory_search_all" as_of=' in result.content[0].text
    entry = json.loads(log_path.read_text().splitlines()[-1])
    assert (entry["tool"], entry["outcome"], entry["items"]) == ("memory_search_all", "ok", 2)


async def test_lifespan_closes_the_search_all_client(log_path):
    mcp, search_all = search_all_server(log_path, FakeReranker())
    async with asgi_client(mcp, auth="tok-laptop") as client:
        await client.list_tools()
        assert not search_all.tei._http.is_closed
    assert search_all.tei._http.is_closed


async def test_a_slow_search_all_keeps_the_callers_sources_in_its_job(log_path):
    mcp, _ = search_all_server(log_path, FakeReranker(), delay=0.3)
    async with asgi_client(mcp, auth="tok-desktop") as client:
        first = await client.call_tool("memory_search_all", {"query": "apple tree"})
        assert first.structured_content["status"] == "pending"
        job = {"job": first.structured_content["job"]}
        while (result := await client.call_tool("fetch_result", job)).structured_content.get("status") == "pending":
            pass
    assert [i["ref"] for i in result.structured_content["items"]] == ["a"]  # desktop may not read beta
    assert "beta" not in result.content[0].text


async def test_memory_search_all_rejects_arguments_out_of_range(log_path):
    mcp, search_all = search_all_server(log_path, FakeReranker())
    async with asgi_client(mcp, auth="tok-laptop") as client:
        for args, text in (
            ({"query": "apple", "limit": 0}, "greater than or equal to 1"),
            ({"query": "apple", "max_trust": 6}, "less than or equal to 5"),
            ({"query": "ab"}, "query too short"),
        ):
            result = await client.call_tool("memory_search_all", args, raise_on_error=False)
            assert result.is_error and text in result.content[0].text  # a readable error, not a masked crash
    assert all(source.queries == [] for source in search_all.sources)  # nothing was asked
