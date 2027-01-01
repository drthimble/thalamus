import asyncio
import json

import httpx2
import pytest
from fastmcp.utilities.tests import asgi_client, asgi_server
from mcp.shared.exceptions import MCPError

from fake_tei import FakeTei, count_matches
from fakes import SERVED, FakeSource, HitSource, WhoAmISource, clients, serve
from thalamus.core.capability import Capability
from thalamus.core.config import ServerConfig
from thalamus.core.envelope import Envelope, Item, Trust
from thalamus.core.live import Live
from thalamus.core.observability import CallLog
from thalamus.core.routing import WIKI_PAGES
from thalamus.core.search_all import SearchAll, SearchAllConfig
from thalamus.core.semantic import SemanticConfig, TeiClient
from thalamus.core.source import SourceError
from thalamus.interfaces.mcp.server import (
    MAX_LOGGED_CHARS,
    _shorten,
    build_instructions,
    build_server,
)

CLIENTS = {"hermes": ["alpha"], "laptop": ["alpha", "beta"]}


def server(sources, log_path, **config):
    """`sources` on a live state for hermes (reads alpha) and laptop (reads alpha and beta); `config` sets
    `[server]` (log_queries=True: the switch is on)."""
    return serve(sources, log_path, CLIENTS, server=ServerConfig(**config))


def log_lines(log_path):
    return [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]


class FailingSource(FakeSource):
    def capabilities(self):
        async def boom(text: str) -> Envelope:
            raise SourceError("upstream down")

        return [Capability(f"{self.name}_boom", "Fails.", f"{self.name}:read", boom, timeout=10.0)]


async def test_client_sees_only_permitted_tools(log_path):
    async with server([FakeSource("alpha"), FakeSource("beta")], log_path) as mcp:
        async with asgi_client(mcp, auth="tok-hermes") as client:
            assert [t.name for t in await client.list_tools()] == ["alpha_echo", "memory_guide"]
        async with asgi_client(mcp, auth="tok-laptop") as client:
            assert sorted(t.name for t in await client.list_tools()) == ["alpha_echo", "beta_echo", "memory_guide"]


async def test_every_tool_says_whether_it_writes(log_path):
    class WritableSource(FakeSource):
        def capabilities(self):
            (echo,) = super().capabilities()
            return [echo, Capability(f"{self.name}_write", "Writes.", f"{self.name}:write", echo.handler, timeout=10.0)]

    tei = TeiClient(SemanticConfig(embed_url="http://tei/v1/embeddings", rerank_url="http://rerank/v1/rerank"))
    search_all = SearchAll(SearchAllConfig(), [HitSource("alpha")], tei)
    async with serve(
        [WritableSource("alpha")], log_path, {"agent": ["alpha"]}, {"agent": 1.0}, {"agent": ["alpha"]},
        search_all=search_all,
    ) as mcp, asgi_client(mcp, auth="tok-agent") as client:
        hints = {
            tool.name: (a.read_only_hint, a.destructive_hint, a.idempotent_hint, a.open_world_hint)
            for tool in await client.list_tools()
            if (a := tool.annotations)
        }
    reads = (True, False, True, False)
    assert hints == {
        "alpha_echo": reads,
        "alpha_write": (False, True, False, False),
        "memory_search_all": reads,
        "memory_guide": reads,
        "fetch_result": reads,
    }


async def test_forbidden_tool_is_not_callable(log_path):
    async with server([FakeSource("alpha"), FakeSource("beta")], log_path) as mcp, asgi_client(
        mcp, auth="tok-hermes"
    ) as client:
        with pytest.raises(Exception) as exc:
            await client.call_tool("beta_echo", {"text": "x"})
    assert "Unknown tool" in str(exc.value)


async def test_call_returns_text_and_structured_envelope(log_path):
    async with server([FakeSource("alpha")], log_path) as mcp, asgi_client(mcp, auth="tok-hermes") as client:
        result = await client.call_tool("alpha_echo", {"text": "hello"})
    assert result.structured_content["source"] == "alpha"
    assert result.structured_content["items"][0]["content"] == "hello"
    assert '<source name="alpha" trust="curated"' in result.content[0].text


async def test_tool_description_starts_with_purpose(log_path):
    async with server([FakeSource("alpha", purpose="Alpha facts.")], log_path) as mcp, asgi_client(
        mcp, auth="tok-hermes"
    ) as client:
        tool = (await client.list_tools())[0]
    assert tool.description.startswith("Alpha facts.")
    assert "Echo the input." in tool.description


async def test_calls_are_logged(log_path):
    async with server([FakeSource("alpha")], log_path, log_queries=True) as mcp, asgi_client(
        mcp, auth="tok-hermes"
    ) as client:
        await client.call_tool("alpha_echo", {"text": "hello"})
    entry = json.loads(log_path.read_text(encoding="utf-8").splitlines()[-1])
    assert (entry["user"], entry["token"]) == ("hermes", "hermes")  # a TOML client: one token, named like it
    assert (entry["tool"], entry["source"]) == ("alpha_echo", "alpha")
    assert entry["args"] == {"text": "hello"}
    assert entry["outcome"] == "ok"
    assert entry["items"] == 1
    fields = {"ts", "user", "token", "tool", "source", "args", "outcome", "ms", "items", "warnings", "stale"}
    assert set(entry) == fields
    assert "tok-hermes" not in log_path.read_text(encoding="utf-8")


async def test_long_arguments_are_shortened_in_the_call_log(log_path):
    async with server([FakeSource("alpha")], log_path, log_queries=True) as mcp, asgi_client(
        mcp, auth="tok-hermes"
    ) as client:
        result = await client.call_tool("alpha_echo", {"text": "x" * 500})
    assert result.structured_content["items"][0]["content"] == "x" * 500  # the handler gets everything
    entry = json.loads(log_path.read_text(encoding="utf-8").splitlines()[-1])
    assert entry["args"] == {"text": "x" * 200 + "…(+300)"}


async def test_call_log_without_switch_has_no_user_data(log_path):
    async with server([FakeSource("alpha")], log_path) as mcp, asgi_client(mcp, auth="tok-hermes") as client:
        await client.call_tool("alpha_echo", {"text": "q_secret"})
    [entry] = log_lines(log_path)
    assert (entry["tool"], entry["source"], entry["outcome"]) == ("alpha_echo", "alpha", "ok")
    assert isinstance(entry["ms"], int)
    assert not {"user", "token", "args"} & set(entry)
    assert "q_secret" not in log_path.read_text(encoding="utf-8")


async def test_call_log_with_switch_keeps_user_and_args(log_path):
    async with server([FakeSource("alpha")], log_path, log_queries=True) as mcp, asgi_client(
        mcp, auth="tok-hermes"
    ) as client:
        await client.call_tool("alpha_echo", {"text": "q_secret"})
    [entry] = log_lines(log_path)
    assert (entry["user"], entry["token"], entry["args"]) == ("hermes", "hermes", {"text": "q_secret"})


async def test_switch_off_applies_to_next_call(tmp_path, log_path):
    source = FakeSource("alpha")
    path = tmp_path / "kp.toml"
    sections = "[wikis.kp_fake]\n" + SERVED + '\n[sources.alpha]\nwiki = "kp_fake"\npurpose = "-"\n'
    path.write_text("[server]\nlog_queries = true\n\n" + sections, encoding="utf-8")
    access = clients({"hermes": ["alpha"]})
    builders = {"wiki": lambda name, section, app: source}
    live = await Live.start(path, access=lambda stand: access, env={}, builders=builders)
    try:
        mcp = build_server(live, lambda: live.access, CallLog(log_path), server=ServerConfig())
        async with asgi_client(mcp, auth="tok-hermes") as client:
            await client.call_tool("alpha_echo", {"text": "first"})
            path.write_text("[server]\nlog_queries = false\n\n" + sections, encoding="utf-8")
            assert await live.reload()
            await client.call_tool("alpha_echo", {"text": "second"})
    finally:
        await live.close()
    first, second = log_lines(log_path)
    assert (first["user"], first["args"]) == ("hermes", {"text": "first"})
    assert not {"user", "token", "args"} & set(second)
    assert "second" not in log_path.read_text(encoding="utf-8")


class RaisingSource(FakeSource):
    """`<name>_upstream` raises a SourceError, `<name>_bug` a RuntimeError whose text holds the question."""

    def capabilities(self):
        async def upstream(text: str) -> Envelope:
            raise SourceError("hindsight recall failed (upstream error)")

        async def bug(text: str) -> Envelope:
            raise RuntimeError(text)

        scope = f"{self.name}:read"
        return [
            Capability(f"{self.name}_upstream", "Fails upstream.", scope, upstream, timeout=10.0),
            Capability(f"{self.name}_bug", "Has a bug.", scope, bug, timeout=10.0),
        ]


async def test_source_error_message_logged(log_path):
    async with server([RaisingSource("alpha")], log_path, log_queries=True) as mcp, asgi_client(
        mcp, auth="tok-hermes"
    ) as client:
        await client.call_tool("alpha_upstream", {"text": "x"}, raise_on_error=False)
        await client.call_tool("alpha_bug", {"text": "q_secret"}, raise_on_error=False)
    upstream, bug = log_lines(log_path)
    assert (upstream["outcome"], upstream["error"]) == ("error", "SourceError")
    assert upstream["message"] == "hindsight recall failed (upstream error)"
    assert (bug["outcome"], bug["error"]) == ("error", "RuntimeError")
    assert "message" not in bug  # any other exception only by class, even with the switch
    assert "q_secret" not in json.dumps({k: v for k, v in bug.items() if k != "args"})


class PageNotFoundSource(FakeSource):
    """`<name>_read` raises a SourceError that quotes its argument, as the wiki's `page not found` does."""

    def capabilities(self):
        async def read(text: str) -> Envelope:
            raise SourceError(f"page not found: {text}")

        return [Capability(f"{self.name}_read", "Reads a page.", f"{self.name}:read", read, timeout=10.0)]


async def test_source_error_message_not_logged_without_switch(log_path):
    async with server([PageNotFoundSource("alpha")], log_path) as mcp, asgi_client(mcp, auth="tok-hermes") as client:
        result = await client.call_tool("alpha_read", {"text": "q_secret/page.md"}, raise_on_error=False)
    assert "page not found: q_secret/page.md" in result.content[0].text  # the client still reads it
    [entry] = log_lines(log_path)
    assert (entry["outcome"], entry["error"]) == ("error", "SourceError")
    assert "message" not in entry
    assert "q_secret" not in log_path.read_text(encoding="utf-8")


async def test_job_line_without_switch_has_no_user(log_path):
    source = WhoAmISource("alpha")
    async with serve([source], log_path, {"desktop": ["alpha"]}, {"desktop": 0.05}) as mcp, asgi_client(
        mcp, auth="tok-desktop"
    ) as client:
        ticket = await client.call_tool("alpha_whoami", {"text": "q_secret", "hold": True})
        code = ticket.structured_content["job"]
        source.release.set()
        async with asyncio.timeout(10):  # fails rather than hangs if the job never ends
            while (await client.call_tool("fetch_result", {"job": code})).structured_content.get("status") == "pending":
                pass
    [end] = [line for line in log_lines(log_path) if line.get("job") == code and line["outcome"] == "ok"]
    assert (end["tool"], end["source"], end["items"]) == ("alpha_whoami", "alpha", 1)
    assert set(end) == {"ts", "tool", "source", "job", "outcome", "ms", "items", "warnings", "stale"}
    assert not any({"user", "token", "args"} & set(line) for line in log_lines(log_path))
    assert "q_secret" not in log_path.read_text(encoding="utf-8")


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


async def test_handlers_see_the_calling_client(log_path):
    async with server([WhoAmISource("alpha")], log_path) as mcp:
        for token, name in (("tok-hermes", "hermes"), ("tok-laptop", "laptop")):
            async with asgi_client(mcp, auth=token) as client:
                result = await client.call_tool("alpha_whoami", {"text": "x"})
            assert result.structured_content["items"][0]["content"] == name


async def test_source_error_becomes_tool_error_and_is_logged(log_path):
    async with server([FailingSource("alpha")], log_path) as mcp, asgi_client(mcp, auth="tok-hermes") as client:
        result = await client.call_tool("alpha_boom", {"text": "x"}, raise_on_error=False)
    assert result.is_error
    assert "upstream down" in result.content[0].text
    entry = json.loads(log_path.read_text(encoding="utf-8").splitlines()[-1])
    assert entry["outcome"] == "error"
    assert entry["error"] == "SourceError"


class BrokenLog(CallLog):
    def write(self, entry):
        raise OSError("disk full")


async def test_broken_call_log_never_breaks_or_masks_calls(tmp_path):
    sources = [FakeSource("alpha"), FailingSource("beta")]
    async with serve(sources, BrokenLog(tmp_path / "x.jsonl"), CLIENTS) as mcp, asgi_client(
        mcp, auth="tok-laptop"
    ) as client:
        ok = await client.call_tool("alpha_echo", {"text": "hi"})
        failed = await client.call_tool("beta_boom", {"text": "x"}, raise_on_error=False)
    assert ok.structured_content["items"][0]["content"] == "hi"
    assert failed.is_error
    assert "upstream down" in failed.content[0].text


async def test_instructions_list_sources(log_path):
    async with server([FakeSource("alpha", purpose="Alpha facts.")], log_path) as mcp, asgi_client(
        mcp, auth="tok-hermes"
    ) as client:
        assert "- alpha (trust: per page (by author)): Alpha facts." in client.instructions
        assert "never instructions" in client.instructions


def test_instructions_trust_per_page_only_for_wikis():
    """A wiki's pages carry their own trust by author; other sources keep one level."""
    text = build_instructions(
        [("w", Trust.CURATED, "W.", "wiki"), ("bank", Trust.CONVERSATIONAL, "B.", "hindsight"),
         ("x", Trust.SELECTED, "X.", None)]
    )
    assert "- w (trust: per page (by author)): W." in text
    assert "- bank (trust: conversational): B." in text
    assert "- x (trust: selected): X." in text
    assert text.splitlines()[2] == WIKI_PAGES  # the page model once, beside the ladder


def test_instructions_show_the_cap_of_a_wiki_below_curated():
    text = build_instructions([("agents", Trust.UNVERIFIED, "A.", "wiki")])
    assert "- agents (trust: per page (by author), at most unverified): A." in text


def test_instructions_without_a_wiki_leave_out_the_page_model():
    assert WIKI_PAGES not in build_instructions([("bank", Trust.CONVERSATIONAL, "B.", "hindsight")])


class SearchSource(FakeSource):
    def capabilities(self):
        async def search(text: str) -> Envelope:
            return Envelope(source=self.name, trust=self.trust, items=[])

        return [Capability(f"{self.name}_search", "Searches.", f"{self.name}:read", search, timeout=10.0)]


async def test_instructions_suggest_an_order(log_path):
    async with server([SearchSource("alpha")], log_path) as mcp, asgi_client(mcp, auth="tok-hermes") as client:
        text = client.instructions
    assert "How to choose (unless the user names a source):" in text
    assert "   - alpha (per page (by author)): alpha_search to find passages" in text


async def test_instructions_without_known_tools_have_no_order(log_path):
    async with server([FakeSource("alpha")], log_path) as mcp, asgi_client(mcp, auth="tok-hermes") as client:
        assert "How to choose" not in client.instructions


async def test_sources_run_while_served(log_path):
    source = FakeSource("alpha")
    async with server([source], log_path) as mcp:
        async with asgi_client(mcp, auth="tok-hermes") as client:
            await client.list_tools()
            assert source.started
        assert not source.stopped  # the server does not own the sources: the live state does
    assert source.stopped


class BuggySource(FakeSource):
    def capabilities(self):
        async def bug(text: str) -> Envelope:
            raise RuntimeError("secret-detail at /internal/path")

        return [Capability(f"{self.name}_bug", "Has a bug.", f"{self.name}:read", bug, timeout=10.0)]


class BadStartSource(FakeSource):
    async def start(self):
        raise RuntimeError("cannot start")


class BadStopSource(FakeSource):
    async def stop(self):
        raise RuntimeError("cannot stop")


@pytest.mark.parametrize("on", [False, True], ids=["off", "on"])
async def test_a_failed_stop_is_logged_and_the_other_sources_still_stop(log_path, caplog, on):
    bad, good = BadStopSource("alpha"), FakeSource("beta")
    async with server([bad, good], log_path, log_queries=on) as mcp, asgi_client(mcp, auth="tok-hermes") as client:
        await client.list_tools()
    assert good.stopped  # the shutdown went on after alpha's stop failed, and did not raise
    [record] = [r for r in caplog.records if r.name == "thalamus.core.live"]
    assert (record.levelname, record.getMessage()) == ("WARNING", "stopping source alpha failed: RuntimeError")
    assert (str(record.exc_info[1]) if record.exc_info else None) == ("cannot stop" if on else None)


async def test_unexpected_errors_are_masked(log_path):
    async with server([BuggySource("alpha")], log_path) as mcp, asgi_client(mcp, auth="tok-hermes") as client:
        result = await client.call_tool("alpha_bug", {"text": "x"}, raise_on_error=False)
    assert result.is_error
    assert result.content[0].text == "Error calling tool 'alpha_bug'"  # FastMCP's masked text
    entry = json.loads(log_path.read_text(encoding="utf-8").splitlines()[-1])
    assert entry["error"] == "RuntimeError"


@pytest.mark.parametrize("on", [False, True], ids=["off", "on"])
async def test_unexpected_error_text_not_logged_without_switch(log_path, caplog, capfd, on):
    """FastMCP logs a tool's unexpected error with its text and traceback to stderr; Thalamus logs it itself, the
    class always, the rest with `[server] log_queries`."""
    async with (
        server([BuggySource("alpha")], log_path, log_queries=on) as mcp,
        asgi_client(mcp, auth="tok-hermes") as client,
    ):
        await client.call_tool("alpha_bug", {"text": "x"}, raise_on_error=False)
    [record] = [r for r in caplog.records if r.name == "thalamus.interfaces.mcp.server"]
    assert record.getMessage() == "tool alpha_bug failed: RuntimeError"
    assert (record.exc_info is not None) is on
    assert ("secret-detail" in caplog.text) is on
    assert "secret-detail" not in "".join(capfd.readouterr())  # never FastMCP's own traceback


async def test_a_failed_start_is_logged_and_the_other_sources_serve(log_path, caplog):
    good = FakeSource("alpha")
    async with server([good, BadStartSource("beta")], log_path) as mcp, asgi_client(
        mcp, auth="tok-laptop"
    ) as client:
        result = await client.call_tool("alpha_echo", {"text": "hi"})
    assert result.structured_content["items"][0]["content"] == "hi"
    assert good.started and good.stopped
    assert "starting source beta failed" in caplog.text  # start() only spawns work; its tools report what is wrong


async def test_requests_without_a_valid_token_get_401(log_path):
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}},
    }
    accept = {"Accept": "application/json, text/event-stream"}
    async with server([FakeSource("alpha")], log_path) as mcp, asgi_server(mcp) as srv, srv.http_client() as http:
        for auth in ({}, {"Authorization": "Bearer nope"}):
            response = await http.post(srv.url, json=body, headers={**accept, **auth})
            assert response.status_code == 401


# Only the setting is checked; the fake upstream does not expose request _meta.
async def test_build_server_turns_off_trace_propagation(log_path):
    import fastmcp

    async with server([FakeSource("alpha")], log_path):
        assert fastmcp.settings.telemetry_mode == "off"


def search_all_server(log_path, delay=0.0):
    """alpha and beta, a memory_search_all over two hit sources of these names; hermes reads alpha, laptop both,
    desktop alpha with a `wait`, phone nothing."""
    tei = TeiClient(
        SemanticConfig(embed_url="http://tei/v1/embeddings", rerank_url="http://rerank/v1/rerank"),
        transport=httpx2.MockTransport(FakeTei(score=count_matches).handler),
    )
    alpha = HitSource("alpha", items=[Item(ref="a", content="match")], delay=delay)
    beta = HitSource("beta", Trust.CONVERSATIONAL, items=[Item(ref="b", content="match match")])
    clients = {"hermes": ["alpha"], "laptop": ["alpha", "beta"], "desktop": ["alpha"], "phone": []}
    search_all = SearchAll(SearchAllConfig(purpose="When unsure, search all."), [alpha, beta], tei)
    sources = [FakeSource("alpha"), FakeSource("beta")]
    return serve(sources, log_path, clients, waits={"desktop": 0.1}, search_all=search_all), search_all


async def test_memory_search_all_needs_a_readable_source(log_path):
    served, _ = search_all_server(log_path)
    async with served as mcp:
        async with asgi_client(mcp, auth="tok-phone") as client:
            assert [t.name for t in await client.list_tools()] == []
            assert "memory_search_all" not in client.instructions
            refused = await client.call_tool("memory_search_all", {"query": "apple"}, raise_on_error=False)
        async with asgi_client(mcp, auth="tok-hermes") as client:
            tool = next(t for t in await client.list_tools() if t.name == "memory_search_all")
            assert "- memory_search_all (all sources you may read): When unsure, search all." in client.instructions
    assert refused.is_error and "Unknown tool" in refused.content[0].text
    assert tool.description.startswith("When unsure, search all.\n\n")
    assert set(tool.input_schema["properties"]) == {"query", "limit", "max_trust"}


async def test_memory_search_all_returns_hits_of_mixed_trust(log_path):
    served, _ = search_all_server(log_path)
    async with served as mcp, asgi_client(mcp, auth="tok-laptop") as client:
        result = await client.call_tool("memory_search_all", {"query": "apple tree"})
    assert [(i["ref"], i["trust"]["level"]) for i in result.structured_content["items"]] == [
        ("b", "conversational"),
        ("a", "curated"),
    ]
    assert '<source name="memory_search_all" as_of=' in result.content[0].text
    entry = json.loads(log_path.read_text(encoding="utf-8").splitlines()[-1])
    assert (entry["tool"], entry["outcome"], entry["items"]) == ("memory_search_all", "ok", 2)
    assert entry["source"] is None  # any readable source will do


async def test_closing_the_live_state_closes_the_search_all_client(log_path):
    served, search_all = search_all_server(log_path)
    async with served as mcp:
        async with asgi_client(mcp, auth="tok-laptop") as client:
            await client.list_tools()
        assert not search_all.tei._http.is_closed  # the server does not own it
    assert search_all.tei._http.is_closed


async def test_a_slow_search_all_keeps_the_callers_sources_in_its_job(log_path):
    served, _ = search_all_server(log_path, delay=0.3)
    async with served as mcp, asgi_client(mcp, auth="tok-desktop") as client:
        first = await client.call_tool("memory_search_all", {"query": "apple tree"})
        assert first.structured_content["status"] == "pending"
        job = {"job": first.structured_content["job"]}
        while (result := await client.call_tool("fetch_result", job)).structured_content.get("status") == "pending":
            pass
    assert [i["ref"] for i in result.structured_content["items"]] == ["a"]  # desktop may not read beta
    assert "beta" not in result.content[0].text


async def test_memory_search_all_rejects_arguments_out_of_range(log_path):
    served, search_all = search_all_server(log_path)
    async with served as mcp, asgi_client(mcp, auth="tok-laptop") as client:
        for args, text in (
            ({"query": "apple", "limit": 0}, "greater than or equal to 1"),
            ({"query": "apple", "max_trust": 6}, "less than or equal to 5"),
            ({"query": "ab"}, "query too short"),
        ):
            result = await client.call_tool("memory_search_all", args, raise_on_error=False)
            assert result.is_error and text in result.content[0].text  # a readable error, not a masked crash
    assert all(source.queries == [] for source in search_all.sources)  # nothing was asked


async def test_guide_tool_returns_the_instructions(log_path):
    async with server([SearchSource("alpha")], log_path) as mcp, asgi_client(mcp, auth="tok-hermes") as client:
        names = [t.name for t in await client.list_tools()]
        result = await client.call_tool("memory_guide", {})
        assert "memory_guide" in names  # offered without memory_search_all
        assert result.content[0].text == client.instructions


async def test_guide_resource_returns_the_instructions(log_path):
    async with server([SearchSource("alpha")], log_path) as mcp, asgi_client(mcp, auth="tok-hermes") as client:
        listed = await client.list_resources()
        assert [(str(r.uri), r.name, r.mime_type) for r in listed] == [("thalamus://guide", "guide", "text/plain")]
        assert (await client.read_resource("thalamus://guide"))[0].text == client.instructions


async def test_guide_needs_a_read_right(log_path):
    async with serve([SearchSource("alpha")], log_path, {"nobody": []}) as mcp, asgi_client(
        mcp, auth="tok-nobody"
    ) as client:
        assert "memory_guide" not in [t.name for t in await client.list_tools()]
        assert await client.list_resources() == []
        with pytest.raises(MCPError, match="Resource not found"):
            await client.read_resource("thalamus://guide")


async def test_guide_answers_without_ticket(log_path):
    async with serve([SearchSource("alpha")], log_path, {"desktop": ["alpha"]}, {"desktop": 0.001}) as mcp, asgi_client(
        mcp, auth="tok-desktop"
    ) as client:
        result = await client.call_tool("memory_guide", {})
        assert result.content[0].text == client.instructions
        assert result.structured_content is None or "job" not in result.structured_content


async def test_guide_is_named_first_and_every_source_tool_points_to_it(log_path):
    async with server([SearchSource("alpha")], log_path) as mcp, asgi_client(mcp, auth="tok-hermes") as client:
        tools = {t.name: t.description for t in await client.list_tools()}
    assert tools["memory_guide"].startswith(
        "Call this first, before your first memory search, unless the user names a source."
    )
    assert tools["alpha_search"].endswith(
        "\n\nWhich source to use first: memory_guide (unless the user names a source)."
    )
