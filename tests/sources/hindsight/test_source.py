import asyncio
import copy
from types import SimpleNamespace

import pytest
from fastmcp.utilities.tests import asgi_client

import knowledge_proxy.sources.hindsight as hindsight
from knowledge_proxy.core.auth import ClientRegistry, hash_token
from knowledge_proxy.core.config import AppConfig, ClientConfig, ConfigError, ServerConfig
from knowledge_proxy.core.drift import HasContract, write_lock
from knowledge_proxy.core.observability import CallLog
from knowledge_proxy.core.registry import build_sources
from knowledge_proxy.core.source import Source
from knowledge_proxy.interfaces.mcp.server import build_server
from knowledge_proxy.sources.hindsight import HindsightSource, build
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
    assert source.used_by == {
        "recall": ["hindsight_recall", "hindsight_explore"],
        "reflect": ["hindsight_reflect", "hindsight_explore"],
    }


async def test_drift_without_lock_adds_no_warning(hindsight_server, tmp_path):
    url, _ = await hindsight_server()
    source = make_source(url, tmp_path)
    report = await source.check_drift()
    assert report.no_lock
    assert source.warnings() == []


async def test_changed_upstream_adds_a_warning(hindsight_server, tmp_path):
    url, _ = await hindsight_server()
    source = make_source(url, tmp_path)
    lock = copy.deepcopy(await source.contract())
    lock["tools"]["recall"]["description"] = "old description"
    write_lock(source.lock_path, lock)
    await source.check_drift()
    assert [n.code for n in source.warnings()] == ["upstream_drift"]
    recall = next(c for c in source.capabilities() if c.name == "hindsight_recall")
    env = await recall.handler(query="q")
    assert env.warnings[0].code == "upstream_drift"
    assert "kp upstream diff hindsight" in env.warnings[0].message


async def test_missing_upstream_tool_adds_a_warning_and_hides_no_tool(hindsight_server, tmp_path):
    url, _ = await hindsight_server(include_reflect=False)
    source = make_source(url, tmp_path)
    await source.check_drift()
    registry = ClientRegistry(
        {"hermes": ClientConfig(token_sha256=hash_token("client-token"), scopes=["hindsight:read"])}
    )
    mcp = build_server([source], registry, CallLog(tmp_path / "calls.jsonl"))
    async with asgi_client(mcp, auth="client-token") as client:
        listed = sorted(t.name for t in await client.list_tools())
        recall = await client.call_tool("hindsight_recall", {"query": "q"})
        reflect = await client.call_tool("hindsight_reflect", {"question": "q"}, raise_on_error=False)
    assert listed == ["hindsight_explore", "hindsight_recall", "hindsight_reflect"]
    assert recall.structured_content["warnings"] == [
        {
            "code": "upstream_drift",
            "message": "Upstream tools changed (reflect): facade update due – kp upstream diff hindsight",
        }
    ]
    assert reflect.is_error
    assert "hindsight reflect failed" in reflect.content[0].text


async def test_smoke_ok_with_lock(hindsight_server, tmp_path):
    url, _ = await hindsight_server()
    source = make_source(url, tmp_path)
    write_lock(source.lock_path, await source.contract())
    result = await source.smoke()
    assert result.ok
    assert result.warnings == []
    assert "recall ok (1 results)" in result.detail


async def test_smoke_warns_without_lock(hindsight_server, tmp_path):
    url, _ = await hindsight_server()
    result = await make_source(url, tmp_path).smoke()
    assert result.ok
    assert "no contract lock" in result.warnings[0]


async def test_smoke_fails_when_unreachable(tmp_path):
    result = await make_source("http://127.0.0.1:9/mcp", tmp_path).smoke()
    assert not result.ok


async def test_start_and_stop_do_not_hang(hindsight_server, tmp_path):
    url, _ = await hindsight_server()
    source = make_source(url, tmp_path)
    await source.start()
    await source.stop()
    assert source._task is None


@pytest.mark.parametrize("interval,retry", [("10m", 60.0), ("5s", 5.0)])
async def test_drift_loop_waits_the_interval_after_success_and_retries_sooner_after_failure(
    monkeypatch, tmp_path, interval, retry
):
    source = make_source("http://unused/mcp", tmp_path, drift_check_interval=interval)
    outcomes = iter([None, RuntimeError("down"), None])

    async def check_drift():
        if (outcome := next(outcomes)) is not None:
            raise outcome

    delays = []

    async def sleep(delay):
        delays.append(delay)
        if len(delays) == 3:
            raise asyncio.CancelledError  # stops the endless loop

    monkeypatch.setattr(source, "check_drift", check_drift)
    monkeypatch.setattr(hindsight, "asyncio", SimpleNamespace(sleep=sleep))  # not asyncio.sleep itself
    with pytest.raises(asyncio.CancelledError):
        await source._drift_loop()
    assert delays == [source.config.drift_check_interval, retry, source.config.drift_check_interval]


async def test_unreadable_lock_fails_the_check_and_the_loop_retries(hindsight_server, monkeypatch, tmp_path, caplog):
    url, _ = await hindsight_server()
    source = make_source(url, tmp_path)
    source.lock_path.write_text("{broken")
    with pytest.raises(ConfigError):
        await source.check_drift()
    delays = []

    async def sleep(delay):
        delays.append(delay)
        raise asyncio.CancelledError

    monkeypatch.setattr(hindsight, "asyncio", SimpleNamespace(sleep=sleep))
    with pytest.raises(asyncio.CancelledError):
        await source._drift_loop()
    assert delays == [hindsight.RETRY_AFTER_FAILURE]
    assert "drift check failed" in caplog.text
    assert source.warnings() == []


def test_build_reads_token_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("KP_TEST_HS_TOKEN", "secret")
    section = {"type": "hindsight", "purpose": "p", "url": "http://h/mcp/", "token_env": "KP_TEST_HS_TOKEN"}
    source = build("hindsight", section, app(tmp_path, {"hindsight": section}))
    assert isinstance(source, HindsightSource)


def test_build_fails_without_token(monkeypatch, tmp_path):
    monkeypatch.delenv("KP_TEST_HS_TOKEN", raising=False)
    section = {"type": "hindsight", "purpose": "p", "url": "http://h/mcp/", "token_env": "KP_TEST_HS_TOKEN"}
    with pytest.raises(ConfigError):
        build("hindsight", section, app(tmp_path, {}))


def test_build_rejects_invalid_section(tmp_path):
    with pytest.raises(ConfigError) as exc:
        build("hindsight", {"type": "hindsight", "url": "u", "token_env": "X"}, app(tmp_path, {}))
    assert "purpose" in str(exc.value)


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


async def test_smoke_fails_on_missing_upstream_tools(hindsight_server, tmp_path):
    url, _ = await hindsight_server(include_reflect=False)
    result = await make_source(url, tmp_path).smoke()
    assert not result.ok
    assert "upstream tools missing: ['reflect']" in result.detail


def test_build_token_error_names_the_source(monkeypatch, tmp_path):
    monkeypatch.delenv("KP_TEST_HS_TOKEN", raising=False)
    section = {"type": "hindsight", "purpose": "p", "url": "http://h/mcp/", "token_env": "KP_TEST_HS_TOKEN"}
    with pytest.raises(ConfigError) as exc:
        build("hindsight", section, app(tmp_path, {}))
    assert "source 'hindsight'" in str(exc.value)
