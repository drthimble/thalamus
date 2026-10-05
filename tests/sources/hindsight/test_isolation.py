"""End to end: client -> facade -> upstream. The upstream must never see client credentials."""

from fastmcp.utilities.tests import asgi_client

from knowledge_proxy.core.auth import ClientRegistry, hash_token
from knowledge_proxy.core.config import ClientConfig
from knowledge_proxy.core.observability import CallLog
from knowledge_proxy.interfaces.mcp.server import build_server
from knowledge_proxy.sources.hindsight import HindsightSource
from knowledge_proxy.sources.hindsight.config import HindsightConfig
from knowledge_proxy.sources.hindsight.upstream import HindsightUpstream


async def test_upstream_sees_only_the_facade_token(hindsight_server, tmp_path):
    url, state = await hindsight_server()
    cfg = HindsightConfig(type="hindsight", purpose="Long-term memory.", url=url)
    source = HindsightSource("hindsight", cfg, HindsightUpstream(url, "UPSTREAM-SECRET", 5.0))
    source.lock_path = tmp_path / "contract.lock.json"
    registry = ClientRegistry(
        {"hermes": ClientConfig(token_sha256=hash_token("client-token"), scopes=["hindsight:read"])}
    )
    mcp = build_server([source], registry, CallLog(tmp_path / "calls.jsonl"))
    async with asgi_client(mcp, auth="client-token", headers={"X-Leak": "client-secret"}) as client:
        result = await client.call_tool("hindsight_recall", {"query": "q"})
    assert result.structured_content["items"][0]["ref"] == "m-q"
    recall_headers = state["headers"]
    assert recall_headers
    for headers in recall_headers:
        assert headers["authorization"] == "Bearer UPSTREAM-SECRET"
        assert "x-leak" not in {key.lower() for key in headers}
        assert not any("client-token" in value or "client-secret" in value for value in headers.values())
