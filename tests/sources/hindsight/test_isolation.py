"""End to end through the real server: client -> facade -> upstream. The upstream must never see client credentials."""

import pytest
from fastmcp.utilities.tests import asgi_client

from knowledge_proxy.core.auth import ClientRegistry, hash_token
from knowledge_proxy.core.config import ClientConfig
from knowledge_proxy.core.observability import CallLog
from knowledge_proxy.interfaces.mcp.server import build_server
from knowledge_proxy.sources.hindsight import HindsightSource
from knowledge_proxy.sources.hindsight.config import HindsightConfig
from knowledge_proxy.sources.hindsight.upstream import HindsightUpstream


def facade(url, tmp_path):
    cfg = HindsightConfig(type="hindsight", purpose="Long-term memory.", url=url)
    source = HindsightSource("hindsight", cfg, HindsightUpstream(url, "UPSTREAM-SECRET", 5.0))
    source.lock_path = tmp_path / "contract.lock.json"
    registry = ClientRegistry(
        {"hermes": ClientConfig(token_sha256=hash_token("client-token"), scopes=["hindsight:read"])}
    )
    return build_server([source], registry, CallLog(tmp_path / "calls.jsonl"))


async def test_upstream_sees_only_the_facade_token(hindsight_server, tmp_path):
    url, state = await hindsight_server()
    async with asgi_client(
        facade(url, tmp_path), auth="client-token", headers={"X-Leak": "client-secret"}
    ) as client:
        result = await client.call_tool("hindsight_recall", {"query": "q"})
    assert result.structured_content["items"][0]["ref"] == "m-q"
    recall_headers = state["headers"]
    assert recall_headers
    for headers in recall_headers:
        assert headers["authorization"] == "Bearer UPSTREAM-SECRET"
        assert "x-leak" not in {key.lower() for key in headers}
        assert not any("client-token" in value or "client-secret" in value for value in headers.values())


@pytest.mark.parametrize("max_tokens", [0, -5])
async def test_recall_rejects_non_positive_max_tokens(hindsight_server, tmp_path, max_tokens):
    url, state = await hindsight_server()
    async with asgi_client(facade(url, tmp_path), auth="client-token") as client:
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
    async with asgi_client(facade(url, tmp_path), auth="client-token") as client:
        result = await client.call_tool(
            "hindsight_pages_search", {"query": "q", "limit": limit}, raise_on_error=False
        )
    assert result.is_error
    assert not [c for c in state["calls"] if c[0] == "search_knowledge_base"]  # rejected before the upstream
