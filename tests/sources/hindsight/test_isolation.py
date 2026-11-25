"""End to end through the real server: client -> facade -> upstream. The upstream must never see client credentials."""

import pytest
import contextlib

from fakes import serve
from fastmcp.utilities.tests import asgi_client

from knowledge_proxy.sources.hindsight import HindsightSource
from knowledge_proxy.sources.hindsight.config import HindsightConfig
from knowledge_proxy.sources.hindsight.upstream import HindsightUpstream


@contextlib.asynccontextmanager
async def facade(url, tmp_path, **client):
    """A client of hermes (reads hindsight) on the facade of the Hindsight at `url`."""
    cfg = HindsightConfig(purpose="Long-term memory.", url=url)
    source = HindsightSource("hindsight", cfg, HindsightUpstream(url, "UPSTREAM-SECRET", 5.0))
    source.lock_path = tmp_path / "contract.lock.json"
    async with serve([source], tmp_path / "calls.jsonl", {"hermes": ["hindsight"]}) as mcp, asgi_client(
        mcp, auth="tok-hermes", **client
    ) as connected:
        yield connected


async def test_upstream_sees_only_the_facade_token(hindsight_server, tmp_path):
    url, state = await hindsight_server()
    async with facade(url, tmp_path, headers={"X-Leak": "client-secret"}) as client:
        result = await client.call_tool("hindsight_recall", {"query": "q"})
    assert result.structured_content["items"][0]["ref"] == "m-q"
    recall_headers = state["headers"]
    assert recall_headers
    for headers in recall_headers:
        assert headers["authorization"] == "Bearer UPSTREAM-SECRET"
        assert "x-leak" not in {key.lower() for key in headers}
        assert not any("tok-hermes" in value or "client-secret" in value for value in headers.values())


@pytest.mark.parametrize("max_tokens", [0, -5])
async def test_recall_rejects_non_positive_max_tokens(hindsight_server, tmp_path, max_tokens):
    url, state = await hindsight_server()
    async with facade(url, tmp_path) as client:
        result = await client.call_tool(
            "hindsight_recall", {"query": "q", "max_tokens": max_tokens}, raise_on_error=False
        )
        assert result.is_error
        assert state["calls"] == []  # rejected before it reached the upstream
        ok = await client.call_tool("hindsight_recall", {"query": "q", "max_tokens": 100})
    assert ok.structured_content["items"][0]["ref"] == "m-q"


@pytest.mark.parametrize("limit", [0, 51])
async def test_pages_search_rejects_a_limit_out_of_range(hindsight_server, tmp_path, limit):
    url, state = await hindsight_server()
    async with facade(url, tmp_path) as client:
        result = await client.call_tool(
            "hindsight_pages_search", {"query": "q", "limit": limit}, raise_on_error=False
        )
    assert result.is_error
    assert not [c for c in state["calls"] if c[0] == "search_pages"]  # rejected before the upstream
