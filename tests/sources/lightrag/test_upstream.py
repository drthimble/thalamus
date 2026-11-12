import httpx2
import pytest
from pydantic import ValidationError

from knowledge_proxy.core.envelope import Trust
from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.lightrag.config import LightRagConfig
from knowledge_proxy.sources.lightrag.upstream import LightRagUpstream, contract_from_openapi

USED = ["POST /query/data", "POST /query", "POST /documents/paginated"]


def config(**overrides):
    return LightRagConfig(**{"type": "lightrag", "purpose": "p", "url": "http://rag:9621", **overrides})


def upstream(fake, token="RAG-KEY", workspace=None):
    return LightRagUpstream("http://rag:9621/", token, workspace, transport=fake.transport())


def test_config_defaults():
    cfg = config(timeout="10s")
    assert cfg.trust is Trust.SELECTED
    assert (cfg.timeout, cfg.ask_timeout, cfg.drift_check_interval) == (10.0, 120.0, 3600.0)
    assert (cfg.max_tokens, cfg.smoke_query, cfg.workspace) == (8000, "overview", None)


@pytest.mark.parametrize(
    "overrides",
    [
        {"url": "rag:9621"},
        {"url": "http://user:pw@rag:9621"},
        {"url": "http:///key@rag:9621"},
        {"workspace": "two words"},
        {"max_tokens": 0},
        {"max_tokens": 30001},
        {"smoke_query": "ab"},
        {"tokn_file": "/run/secrets/x"},
    ],
    ids=[
        "url", "url-credentials", "url-no-host", "workspace", "max-tokens-0", "max-tokens-high", "smoke-query",
        "unknown-key",
    ],
)
def test_config_rejects(overrides):
    with pytest.raises(ValidationError):
        config(**overrides)


async def test_request_returns_the_json_and_sends_key_and_workspace(fake_lightrag):
    data = await upstream(fake_lightrag, workspace="stories").request(
        "search", "POST", "/query/data", 5.0, {"query": "q", "mode": "mix"}
    )
    assert data["status"] == "success"
    request = fake_lightrag.requests[-1]
    assert str(request.url) == "http://rag:9621/query/data"
    assert request.headers["x-api-key"] == "RAG-KEY"
    assert request.headers["lightrag-workspace"] == "stories"
    assert "authorization" not in request.headers
    assert fake_lightrag.bodies[-1] == {"query": "q", "mode": "mix"}
    await upstream(fake_lightrag, workspace="stories").request(
        "documents", "POST", "/documents/paginated", 5.0, {}, default_workspace=True
    )
    assert "lightrag-workspace" not in fake_lightrag.requests[-1].headers
    assert fake_lightrag.requests[-1].headers["x-api-key"] == "RAG-KEY"


async def test_without_token_and_workspace_no_such_headers(fake_lightrag):
    await upstream(fake_lightrag, token=None).request("documents", "POST", "/documents/paginated", 5.0, {})
    headers = fake_lightrag.requests[-1].headers
    assert "x-api-key" not in headers
    assert "lightrag-workspace" not in headers


@pytest.mark.parametrize(
    "setup,message",
    [
        (lambda f: f.status.update({"/query/data": 403}), "lightrag search failed (HTTP 403, check the API key)"),
        (lambda f: f.status.update({"/query/data": 401}), "lightrag search failed (HTTP 401, check the API key)"),
        (lambda f: f.status.update({"/query/data": 500}), "lightrag search failed (upstream error)"),
        (lambda f: f.raw.update({"/query/data": b"<html>oops"}), "lightrag search failed (upstream error)"),
        (lambda f: f.raw.update({"/query/data": b"[1, 2]"}), "lightrag search failed (upstream error)"),
        (lambda f: setattr(f, "error", httpx2.ConnectError("refused")), "lightrag search failed (unreachable)"),
        (lambda f: setattr(f, "error", httpx2.ReadTimeout("slow")), "lightrag search failed (timeout after 5s)"),
        # a broken gzip body: httpx raises DecodingError, which is no TransportError
        (lambda f: setattr(f, "error", httpx2.DecodingError("bad gzip")), "lightrag search failed (upstream error)"),
    ],
    ids=["403", "401", "500", "not-json", "not-an-object", "unreachable", "read-timeout", "undecodable"],
)
async def test_failures_become_generic_source_errors(fake_lightrag, caplog, setup, message):
    setup(fake_lightrag)
    with pytest.raises(SourceError) as exc:
        await upstream(fake_lightrag).request("search", "POST", "/query/data", 5.0, {"query": "q"})
    assert str(exc.value) == message
    assert "RAG-KEY" not in caplog.text


async def test_the_fake_refuses_body_fields_the_lock_does_not_know(fake_lightrag, caplog):
    # LightRAG ignores unknown fields; the fake refuses them, so a misspelled field name fails the tests
    with pytest.raises(SourceError, match=r"^lightrag search failed \(upstream error\)$"):
        await upstream(fake_lightrag).request("search", "POST", "/query/data", 5.0, {"query": "q", "top_kk": 5})
    assert '"loc":["body","top_kk"],"msg":"Extra inputs are not permitted"' in caplog.text


async def test_upstream_detail_goes_to_the_log_only(fake_lightrag, caplog):
    fake_lightrag.status["/query/data"] = 500
    with pytest.raises(SourceError) as exc:
        await upstream(fake_lightrag).request("search", "POST", "/query/data", 5.0, {"query": "q"})
    assert "10.0.0.5" not in str(exc.value)
    assert "10.0.0.5" in caplog.text


async def test_the_whole_call_is_bounded_by_the_timeout(fake_lightrag):
    fake_lightrag.delay = 1.0
    with pytest.raises(SourceError) as exc:
        await upstream(fake_lightrag).request("ask", "POST", "/query", 0.05, {"query": "q"})
    assert str(exc.value) == "lightrag ask failed (timeout after 0.05s)"


async def test_redirects_are_not_followed():
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx2.Response(307, headers={"location": "http://elsewhere/collect"})

    client = LightRagUpstream("http://rag:9621", "RAG-KEY", None, transport=httpx2.MockTransport(handler))
    with pytest.raises(SourceError, match=r"^lightrag search failed \(upstream error\)$"):  # 307 is no success
        await client.request("search", "POST", "/query/data", 5.0, {"query": "q"})
    assert seen == ["http://rag:9621/query/data"]


def test_contract_pins_used_operations_with_resolved_refs(fake_lightrag):
    contract = contract_from_openapi(fake_lightrag.openapi, USED)
    assert contract["server_version"] == "0344"
    assert sorted(contract["tools"]) == sorted(USED)  # /documents/upload is not used
    query = contract["tools"]["POST /query"]
    assert query["request"]["required"] == ["query"]
    assert "bypass" in query["request"]["properties"]["mode"]["enum"]
    data = contract["tools"]["POST /query/data"]["response"]
    assert data["properties"] == {"status": {"type": "string", "enum": ["success", "failure"]}}  # sibling wins
    docs = contract["tools"]["POST /documents/paginated"]["response"]
    assert docs["properties"]["documents"]["items"]["properties"]["status"]["enum"][-1] == "failed"
    assert "$ref" not in str(contract)


def test_contract_leaves_out_missing_operations_and_keeps_cyclic_refs(fake_lightrag):
    spec = fake_lightrag.openapi
    del spec["paths"]["/query"]
    spec["components"]["schemas"]["DocStatusResponse"]["properties"]["parent"] = {
        "$ref": "#/components/schemas/DocStatusResponse"
    }
    contract = contract_from_openapi(spec, USED)
    assert "POST /query" not in contract["tools"]
    item = contract["tools"]["POST /documents/paginated"]["response"]["properties"]["documents"]["items"]
    assert item["properties"]["parent"] == {"$ref": "#/components/schemas/DocStatusResponse"}


async def test_contract_fetches_openapi_with_the_key(fake_lightrag):
    contract = await upstream(fake_lightrag).contract(USED, 5.0)
    assert sorted(contract["tools"]) == sorted(USED)
    request = fake_lightrag.requests[-1]
    assert (request.method, request.url.path) == ("GET", "/openapi.json")
    assert request.headers["x-api-key"] == "RAG-KEY"
