import logging
import time
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from knowledge_proxy.core.envelope import Trust
from knowledge_proxy.core.source import SourceError
from knowledge_proxy.sources.hindsight.config import HindsightConfig
from knowledge_proxy.sources.hindsight.upstream import HindsightUpstream, _http_client, _payload


def test_config_defaults_and_durations():
    cfg = HindsightConfig(
        type="hindsight", purpose="p", url="http://h/mcp/", timeout="10s", explore={"timeout": "45s"}
    )
    assert cfg.trust is Trust.CONVERSATIONAL
    assert cfg.timeout == 10.0
    assert cfg.explore.timeout == 45.0
    assert cfg.explore.followup_budget == "mid"
    assert cfg.drift_check_interval == 3600.0


def test_config_rejects_unknown_keys():
    with pytest.raises(ValidationError):
        HindsightConfig(type="hindsight", purpose="p", url="http://h/mcp/", tokn_env="X")


async def test_call_returns_payload_and_sends_only_own_token(hindsight_server):
    url, state = await hindsight_server()
    upstream = HindsightUpstream(url, "UPSTREAM-SECRET", 5.0)
    data = await upstream.call("recall", {"query": "q", "budget": "low"}, timeout=5.0)
    assert data["results"][0]["id"] == "m-q"
    assert state["headers"][-1]["authorization"] == "Bearer UPSTREAM-SECRET"


async def test_proxy_settings_from_the_environment_are_ignored(hindsight_server, monkeypatch):
    url, state = await hindsight_server()
    for var in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.setenv(var, "http://127.0.0.1:9")  # nothing listens there: a call through it would fail
    for var in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(var, raising=False)
    data = await HindsightUpstream(url, "UPSTREAM-SECRET", 5.0).call("recall", {"query": "q"}, timeout=5.0)
    assert data["results"][0]["id"] == "m-q"
    assert state["headers"][-1]["authorization"] == "Bearer UPSTREAM-SECRET"


def test_http_client_follows_no_redirects_and_ignores_the_environment():
    client = _http_client(headers={}, auth=None, follow_redirects=True)  # FastMCP asks every factory for redirects
    assert client.follow_redirects is False
    assert client.trust_env is False


@pytest.mark.parametrize(
    "options,detail",
    [({"fail_recall": True}, "recall exploded"), ({"raise_recall": True}, "postgres://")],
    ids=["error-field", "is-error"],
)
async def test_upstream_errors_become_generic_source_errors(hindsight_server, caplog, options, detail):
    caplog.set_level(logging.INFO)
    url, _ = await hindsight_server(**options)
    with pytest.raises(SourceError) as exc:
        await HindsightUpstream(url, "UPSTREAM-SECRET", 5.0).call("recall", {"query": "q"}, timeout=5.0)
    assert str(exc.value) == "hindsight recall failed (upstream error)"
    assert detail not in str(exc.value)
    assert detail in caplog.text  # the upstream text goes to the log ...
    assert "UPSTREAM-SECRET" not in caplog.text  # ... the token never


async def test_unreachable_upstream_raises_source_error(caplog):
    caplog.set_level(logging.INFO)
    with pytest.raises(SourceError) as exc:
        unreachable = HindsightUpstream("http://127.0.0.1:9/mcp", "UPSTREAM-SECRET", 2.0)
        await unreachable.call("recall", {"query": "q"}, timeout=2.0)
    assert str(exc.value) == "hindsight recall call failed (RuntimeError)"  # the exception type, not its text
    assert "recall call failed" in caplog.text
    assert "UPSTREAM-SECRET" not in caplog.text


async def test_contract_lists_tools_and_version(hindsight_server):
    url, _ = await hindsight_server()
    contract = await HindsightUpstream(url, "t", 5.0).contract()
    assert contract["server_version"] == "0.10.2"
    assert set(contract["tools"]) == {
        "recall",
        "reflect",
        "get_knowledge_base_tree",
        "search_knowledge_base",
        "get_knowledge_page",
    }
    recall = contract["tools"]["recall"]
    assert recall["description"] == "Search memories."
    assert "query" in recall["input_schema"]["properties"]
    assert recall["output_schema"] == {"type": "object", "additionalProperties": True}
    assert recall["annotations"]["readOnlyHint"] is True


@pytest.mark.parametrize(
    "override", [{"timeout": "0s"}, {"drift_check_interval": 0}, {"url": "hindsight:8888"}, {"explore": {"timeout": "0s"}}]
)
def test_config_rejects_zero_durations_and_bad_urls(override):
    section = {"type": "hindsight", "purpose": "p", "url": "http://h/mcp/", **override}
    with pytest.raises(ValidationError):
        HindsightConfig(**section)


def fake_result(structured=None, text=""):
    return SimpleNamespace(structured_content=structured, content=[SimpleNamespace(text=text)])


@pytest.mark.parametrize(
    "result,expected",
    [
        (fake_result({"results": []}), {"results": []}),
        (fake_result({"result": {"results": []}}), {"results": []}),
        (fake_result({"result": '{"error": "boom", "results": []}'}), {"error": "boom", "results": []}),
        (fake_result(None, '{"text": "t"}'), {"text": "t"}),
    ],
)
def test_payload_shapes(result, expected):
    assert _payload(result) == expected


@pytest.mark.parametrize(
    "result,message",
    [
        (fake_result(None, "not json"), "hindsight returned a non-JSON result"),
        (fake_result({"result": "[1, 2]"}), "hindsight returned an unexpected result shape"),
        (fake_result(None, "[]"), "hindsight returned an unexpected result shape"),
    ],
)
def test_payload_rejects_bad_shapes(result, message):
    with pytest.raises(SourceError, match=f"^{message}$"):
        _payload(result)


async def test_call_deadline_is_enforced(hindsight_server):
    url, _ = await hindsight_server(reflect_delay=60.0)
    started = time.perf_counter()
    with pytest.raises(SourceError, match=r"^hindsight reflect call failed \(TimeoutError\)$"):
        await HindsightUpstream(url, "t", 120.0).call("reflect", {"query": "q"}, timeout=0.1)
    assert time.perf_counter() - started < 10  # long after the limit of 0.1 s, long before the delay


async def test_unknown_upstream_tool_is_a_source_error(hindsight_server):
    url, _ = await hindsight_server()
    with pytest.raises(SourceError, match=r"^hindsight retain failed \(upstream error\)$"):
        await HindsightUpstream(url, "t", 5.0).call("retain", {"content": "x"}, timeout=5.0)
