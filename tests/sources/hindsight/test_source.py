import copy

import pytest
from fastmcp.utilities.tests import asgi_client

from knowledge_proxy.core.auth import ClientRegistry, hash_token
from knowledge_proxy.core.config import AppConfig, ClientConfig, ConfigError, ServerConfig
from knowledge_proxy.core.drift import HasContract, load_lock, write_lock
from knowledge_proxy.core.observability import CallLog
from knowledge_proxy.core.registry import build_sources
from knowledge_proxy.core.search_all import Searchable
from knowledge_proxy.core.source import Source
from knowledge_proxy.interfaces.mcp.server import build_server
from knowledge_proxy.sources.hindsight import LOCK_PATH, HindsightSource, build
from knowledge_proxy.sources.hindsight.capabilities import USED_BY
from knowledge_proxy.sources.hindsight.config import HindsightConfig
from knowledge_proxy.sources.hindsight.upstream import HindsightUpstream


def make_source(url, tmp_path, **overrides):
    cfg = HindsightConfig(type="hindsight", purpose="Long-term memory.", url=url, timeout="3s", **overrides)
    source = HindsightSource("hindsight", cfg, HindsightUpstream(url, "UPSTREAM-SECRET", cfg.timeout))
    source.lock_path = tmp_path / "contract.lock.json"
    return source


def app(tmp_path, sources):
    return AppConfig(server=ServerConfig(), clients={}, sources=sources, data_dir=tmp_path)


def test_source_satisfies_protocols(tmp_path):
    source = make_source("http://unused/mcp", tmp_path)
    assert isinstance(source, Source)
    assert isinstance(source, HasContract)
    assert isinstance(source, Searchable)
    assert source.used_by == {
        "recall": ["hindsight_recall", "hindsight_explore"],
        "reflect": ["hindsight_reflect", "hindsight_explore"],
        "get_knowledge_base_tree": ["hindsight_pages_tree"],
        "search_knowledge_base": ["hindsight_pages_search"],
        "get_knowledge_page": ["hindsight_pages_read"],
    }


async def test_changed_upstream_adds_a_warning(hindsight_server, tmp_path):
    url, _ = await hindsight_server()
    source = make_source(url, tmp_path)
    lock = copy.deepcopy(await source.contract())
    lock["tools"]["recall"]["description"] = "old description"
    write_lock(source.lock_path, lock)
    await source.drift.check()
    assert [n.code for n in source.drift.notices()] == ["upstream_drift"]
    recall = next(c for c in source.capabilities() if c.name == "hindsight_recall")
    env = await recall.handler(query="q")
    assert env.warnings[0].code == "upstream_drift"
    assert "kp upstream diff hindsight" in env.warnings[0].message


async def test_missing_upstream_tool_adds_a_warning_and_hides_no_tool(hindsight_server, tmp_path):
    url, _ = await hindsight_server(include_reflect=False)
    source = make_source(url, tmp_path)
    await source.drift.check()
    registry = ClientRegistry(
        {"hermes": ClientConfig(token_sha256=hash_token("client-token"), scopes=["hindsight:read"])}
    )
    mcp = build_server([source], registry, CallLog(tmp_path / "calls.jsonl"))
    async with asgi_client(mcp, auth="client-token") as client:
        listed = sorted(t.name for t in await client.list_tools())
        recall = await client.call_tool("hindsight_recall", {"query": "q"})
        reflect = await client.call_tool("hindsight_reflect", {"question": "q"}, raise_on_error=False)
    assert listed == [
        "hindsight_explore",
        "hindsight_pages_read",
        "hindsight_pages_search",
        "hindsight_pages_tree",
        "hindsight_recall",
        "hindsight_reflect",
    ]
    assert recall.structured_content["warnings"] == [
        {
            "code": "upstream_drift",
            "message": "Upstream tools changed (reflect): facade update due – kp upstream diff hindsight",
        }
    ]
    assert reflect.is_error
    assert "hindsight reflect failed" in reflect.content[0].text


async def test_smoke_warns_without_lock_and_is_clean_with_one(hindsight_server, tmp_path):
    url, _ = await hindsight_server()
    source = make_source(url, tmp_path)
    result = await source.smoke()
    assert result.ok
    assert "no contract lock" in result.warnings[0]
    write_lock(source.lock_path, await source.contract())
    result = await source.smoke()
    assert result.ok
    assert result.warnings == []
    assert "recall ok (1 results)" in result.detail


async def test_smoke_fails_when_unreachable(tmp_path):
    result = await make_source("http://127.0.0.1:9/mcp", tmp_path).smoke()
    assert not result.ok
    assert result.detail == "RuntimeError: Client failed to connect: All connection attempts failed"


async def test_start_and_stop_do_not_hang(hindsight_server, tmp_path):
    url, _ = await hindsight_server()
    source = make_source(url, tmp_path)
    await source.start()
    assert source.drift.running
    await source.stop()
    assert not source.drift.running


def test_build_reads_token_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("KP_TEST_HS_TOKEN", "secret")
    section = {"type": "hindsight", "purpose": "p", "url": "http://h/mcp/", "token_env": "KP_TEST_HS_TOKEN"}
    source = build("hindsight", section, app(tmp_path, {"hindsight": section}))
    assert isinstance(source, HindsightSource)


def test_build_rejects_invalid_section(tmp_path):
    with pytest.raises(ConfigError) as exc:
        build("hindsight", {"type": "hindsight", "url": "u", "token_env": "X"}, app(tmp_path, {}))
    assert "purpose" in str(exc.value)


@pytest.mark.parametrize("url", ["http://bank:SECRET@h/mcp/", "http:///SECRET@h/mcp/"])
def test_build_rejects_credentials_in_the_url_without_echoing_them(monkeypatch, tmp_path, url):
    monkeypatch.setenv("KP_TEST_HS_TOKEN", "secret")
    section = {"type": "hindsight", "purpose": "p", "url": url, "token_env": "KP_TEST_HS_TOKEN"}
    with pytest.raises(ConfigError) as exc:
        build("hindsight", section, app(tmp_path, {"hindsight": section}))
    assert "url" in str(exc.value)
    assert "SECRET" not in str(exc.value)


def test_registry_knows_hindsight(monkeypatch, tmp_path):
    monkeypatch.setenv("KP_TEST_HS_TOKEN", "secret")
    section = {"type": "hindsight", "purpose": "p", "url": "http://h/mcp/", "token_env": "KP_TEST_HS_TOKEN"}
    sources = build_sources(app(tmp_path, {"hindsight": section}))
    assert [type(s).__name__ for s in sources] == ["HindsightSource"]


async def test_smoke_reports_a_bad_result_shape_instead_of_raising(hindsight_server, tmp_path):
    url, _ = await hindsight_server(memories=lambda q: None)
    source = make_source(url, tmp_path)
    write_lock(source.lock_path, await source.contract())
    result = await source.smoke()
    assert not result.ok
    assert result.detail == "SourceError: hindsight recall returned no result list"


async def test_smoke_fails_on_missing_upstream_tools(hindsight_server, tmp_path):
    url, _ = await hindsight_server(include_reflect=False)
    result = await make_source(url, tmp_path).smoke()
    assert not result.ok
    assert "upstream tools missing: ['reflect']" in result.detail


async def test_smoke_fails_without_the_knowledge_base_tools(hindsight_server, tmp_path):
    url, _ = await hindsight_server(include_pages=False)
    source = make_source(url, tmp_path)
    result = await source.smoke()
    assert not result.ok
    assert (
        "upstream tools missing: ['get_knowledge_base_tree', 'get_knowledge_page', 'search_knowledge_base']"
        in result.detail
    )
    await source.drift.check()
    recall = next(c for c in source.capabilities() if c.name == "hindsight_recall")
    env = await recall.handler(query="q")
    assert env.items and env.warnings[0].code == "upstream_drift"  # recall keeps working


def test_build_token_error_names_the_source(monkeypatch, tmp_path):
    monkeypatch.delenv("KP_TEST_HS_TOKEN", raising=False)
    section = {"type": "hindsight", "purpose": "p", "url": "http://h/mcp/", "token_env": "KP_TEST_HS_TOKEN"}
    with pytest.raises(ConfigError) as exc:
        build("hindsight", section, app(tmp_path, {}))
    assert "source 'hindsight'" in str(exc.value)


def test_the_shipped_lock_pins_the_used_tools():
    lock = load_lock(LOCK_PATH)
    assert lock is not None
    assert sorted(lock["tools"]) == sorted(USED_BY)
    assert "server_version" in lock  # any version, even none: accept may change it


async def test_search_hits_recall_mid_with_a_smaller_budget(hindsight_server, tmp_path):
    url, state = await hindsight_server()
    env = await make_source(url, tmp_path).search_hits("ports")
    assert (env.source, env.items[0].ref, env.items[0].meta["date"]) == ("hindsight", "m-ports", "2026-06-06")
    assert (state["calls"][-1], state["recall_tokens"][-1]) == (("recall", "ports", "mid"), 2000)
    assert state["observations"] == [False]  # sent explicitly, not left to the bank's default


async def test_search_hits_carry_the_new_memory_fields(hindsight_server, tmp_path):
    memory = {
        "id": "m",
        "text": "t",
        "fact_type": "world",
        "occurred_start": "2026-07-01T00:00:00Z",
        "occurred_end": "2026-10-14T00:00:00Z",
        "mentioned_at": "2026-07-09T00:00:00Z",
        "context": "a test",
    }
    url, _ = await hindsight_server(memories=lambda q: [memory])
    meta = (await make_source(url, tmp_path).search_hits("q")).items[0].meta
    assert (meta["until"], meta["mentioned"], meta["context"]) == ("2026-10-14", "2026-07-09", "a test")
