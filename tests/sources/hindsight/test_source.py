import copy
from datetime import UTC, datetime

import pytest
from fastmcp.utilities.tests import asgi_client

from fakes import app, serve
from thalamus.core.config import ConfigError
from thalamus.core.drift import HasContract, load_lock, write_lock
from thalamus.core.registry import build_source
from thalamus.core.resolve import SourceSpec
from thalamus.core.search_all import Searchable
from thalamus.core.source import Source, SourceStatus
from thalamus.sources.hindsight import LOCK_PATH, HindsightSource, build
from thalamus.sources.hindsight.capabilities import USED_BY
from thalamus.sources.hindsight.config import HindsightConfig
from thalamus.sources.hindsight.upstream import HindsightUpstream


def make_source(url, tmp_path, **overrides):
    cfg = HindsightConfig(purpose="Long-term memory.", url=url, timeout="3s", **overrides)
    source = HindsightSource("hindsight", cfg, HindsightUpstream(url, "UPSTREAM-SECRET", cfg.timeout))
    source.lock_path = tmp_path / "contract.lock.json"
    return source


def test_source_satisfies_protocols(tmp_path):
    source = make_source("http://unused/mcp", tmp_path)
    assert isinstance(source, Source)
    assert isinstance(source, HasContract)
    assert isinstance(source, Searchable)
    assert source.used_by == {
        "recall": ["hindsight_recall", "hindsight_explore"],
        "reflect": ["hindsight_reflect", "hindsight_explore"],
        "get_page_tree": ["hindsight_pages_tree"],
        "search_pages": ["hindsight_pages_search"],
        "get_page": ["hindsight_pages_read"],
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
    assert "thalamus upstream diff hindsight" in env.warnings[0].message


async def test_missing_upstream_tool_adds_a_warning_and_hides_no_tool(hindsight_server, tmp_path):
    url, _ = await hindsight_server(include_reflect=False)
    source = make_source(url, tmp_path)
    await source.drift.check()
    async with serve([source], tmp_path / "calls.jsonl", {"hermes": ["hindsight"]}) as mcp, asgi_client(
        mcp, auth="tok-hermes"
    ) as client:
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
        "memory_guide",
    ]
    assert recall.structured_content["warnings"] == [
        {
            "code": "upstream_drift",
            "message": "Upstream tools changed (reflect): facade update due – thalamus upstream diff hindsight",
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


async def test_build_sends_the_token_from_the_environment(hindsight_server, monkeypatch, tmp_path):
    url, state = await hindsight_server()
    monkeypatch.setenv("KP_TEST_HS_TOKEN", "hs-secret")
    section = {"purpose": "p", "url": url, "token_env": "KP_TEST_HS_TOKEN"}
    await build("hindsight", section, app(tmp_path, {"hindsight": section})).search_hits("q")
    assert state["headers"][-1]["authorization"] == "Bearer hs-secret"


async def test_build_without_a_token_sends_none(hindsight_server, tmp_path):
    url, state = await hindsight_server()
    section = {"purpose": "p", "url": url}  # Spine may leave a Hindsight endpoint open
    await build("hindsight", section, app(tmp_path)).search_hits("q")
    assert "authorization" not in state["headers"][-1]


def test_build_rejects_invalid_section(tmp_path):
    with pytest.raises(ConfigError) as exc:
        build("hindsight", {"purpose": "", "url": "u", "token_env": "X"}, app(tmp_path, {}))
    assert "purpose" in str(exc.value)


@pytest.mark.parametrize("url", ["http://bank:SECRET@h/mcp/", "http:///SECRET@h/mcp/"])
def test_build_rejects_credentials_in_the_url_without_echoing_them(monkeypatch, tmp_path, url):
    monkeypatch.setenv("KP_TEST_HS_TOKEN", "secret")
    section = {"purpose": "p", "url": url, "token_env": "KP_TEST_HS_TOKEN"}
    with pytest.raises(ConfigError) as exc:
        build("hindsight", section, app(tmp_path, {"hindsight": section}))
    assert "url" in str(exc.value)
    assert "SECRET" not in str(exc.value)


def test_registry_knows_hindsight(monkeypatch, tmp_path):
    monkeypatch.setenv("KP_TEST_HS_TOKEN", "secret")
    section = {"purpose": "p", "url": "http://h/mcp/", "token_env": "KP_TEST_HS_TOKEN"}
    source = build_source(SourceSpec("hindsight", "hindsight", section, None, "f"), app(tmp_path))
    assert type(source).__name__ == "HindsightSource"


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


async def test_smoke_fails_without_the_page_tools(hindsight_server, tmp_path):
    url, _ = await hindsight_server(include_pages=False)
    source = make_source(url, tmp_path)
    result = await source.smoke()
    assert not result.ok
    assert (
        "upstream tools missing: ['get_page', 'get_page_tree', 'search_pages']"
        in result.detail
    )
    await source.drift.check()
    recall = next(c for c in source.capabilities() if c.name == "hindsight_recall")
    env = await recall.handler(query="q")
    assert env.items and env.warnings[0].code == "upstream_drift"  # recall keeps working


def test_build_token_error_names_the_source(monkeypatch, tmp_path):
    monkeypatch.delenv("KP_TEST_HS_TOKEN", raising=False)
    section = {"purpose": "p", "url": "http://h/mcp/", "token_env": "KP_TEST_HS_TOKEN"}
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


@pytest.mark.parametrize("inline", [False, True])  # Hindsight from 1.3.2 on, and before
async def test_search_hits_carry_the_new_memory_fields(hindsight_server, tmp_path, inline):
    memory = {
        "id": "m",
        "text": "t",
        "fact_type": "world",
        "occurred_start": "2026-07-01T00:00:00Z",
        "occurred_end": "2026-10-14T00:00:00Z",
        "mentioned_at": "2026-07-09T00:00:00Z",
        "context": "a test",
    }
    url, _ = await hindsight_server(memories=lambda q: [memory], inline_contexts=inline)
    meta = (await make_source(url, tmp_path).search_hits("q")).items[0].meta
    assert (meta["until"], meta["mentioned"], meta["context"]) == ("2026-10-14", "2026-07-09", "a test")


async def test_hindsight_status_unreachable(tmp_path):
    source = make_source("http://unused/mcp", tmp_path)
    assert await source.status() == SourceStatus("ready")
    since = datetime(2026, 11, 26, 9, 30, tzinfo=UTC)
    source.drift.failing_since, source.drift.failure = since, "ConnectError"
    assert await source.status() == SourceStatus("unreachable", "ConnectError", since)
